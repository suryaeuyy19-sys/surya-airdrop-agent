
import os
import re
import html
import socket
import ipaddress
from urllib.parse import urlparse, urljoin
from datetime import datetime, timezone

import requests
import telebot
import psycopg2
from psycopg2.extras import Json
from bs4 import BeautifulSoup

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")

if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN belum diatur.")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL belum diatur.")

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

MAX_URL_LENGTH = 2000
MAX_LINKS = 10
MAX_PAGE_SIZE = 1_000_000
TIMEOUT = 15

session = requests.Session()
session.trust_env = False
session.headers.update({
    "User-Agent": "SuryaAirdropAgent/1.0"
})


def db():
    return psycopg2.connect(DATABASE_URL, sslmode="require")


def init_db():
    conn = db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS airdrop_tasks (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            url TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
    """)

    cur.execute("""
        ALTER TABLE airdrop_tasks
        ADD COLUMN IF NOT EXISTS title TEXT,
        ADD COLUMN IF NOT EXISTS summary TEXT,
        ADD COLUMN IF NOT EXISTS tasks JSONB,
        ADD COLUMN IF NOT EXISTS checked_at TIMESTAMPTZ
    """)

    conn.commit()
    cur.close()
    conn.close()


def validate_url(url):
    try:
        if len(url) > MAX_URL_LENGTH:
            return False

        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.hostname:
            return False

        if parsed.username or parsed.password:
            return False

        host = parsed.hostname.lower()

        if host == "localhost" or host.endswith(".local"):
            return False

        addresses = socket.getaddrinfo(
            host, parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM
        )

        if not addresses:
            return False

        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])
            if not ip.is_global:
                return False

        return True

    except Exception:
        return False


def safe_fetch(url):
    current = url

    for _ in range(4):
        if not validate_url(current):
            raise ValueError("Alamat website tidak aman atau tidak valid.")

        response = session.get(
            current,
            timeout=TIMEOUT,
            allow_redirects=False,
            stream=True
        )

        if response.is_redirect:
            location = response.headers.get("Location")
            response.close()

            if not location:
                raise ValueError("Redirect tidak valid.")

            current = urljoin(current, location)
            continue

        if response.status_code >= 400:
            response.close()
            raise ValueError(
                f"Website memberikan HTTP {response.status_code}."
            )

        content_type = response.headers.get("Content-Type", "").lower()

        if "text/html" not in content_type:
            response.close()
            raise ValueError("Halaman bukan dokumen HTML.")

        data = bytearray()

        for chunk in response.iter_content(16384):
            data.extend(chunk)

            if len(data) > MAX_PAGE_SIZE:
                response.close()
                raise ValueError("Ukuran halaman terlalu besar.")

        encoding = response.encoding or "utf-8"
        response.close()

        return data.decode(encoding, errors="replace"), current

    raise ValueError("Terlalu banyak pengalihan website.")


def analyze_page(url):
    page, final_url = safe_fetch(url)
    soup = BeautifulSoup(page, "html.parser")

    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    title = soup.title.get_text(" ", strip=True) if soup.title else "Tanpa judul"

    description = soup.find(
        "meta", attrs={"name": re.compile("^description$", re.I)}
    )

    if description:
        summary = description.get("content", "")
    else:
        summary = soup.get_text(" ", strip=True)

    summary = re.sub(r"\s+", " ", summary).strip()[:2500]

    text = soup.get_text(" ", strip=True).lower()

    keywords = {
        "Connect Wallet": ["connect wallet", "connect your wallet"],
        "Join Telegram": ["join telegram", "telegram community"],
        "Join Discord": ["join discord", "discord community"],
        "Follow X": ["follow us on x", "follow on twitter", "follow us on twitter"],
        "Testnet": ["testnet", "faucet", "test tokens"],
        "Quest": ["complete quest", "complete tasks", "quests"],
        "Referral": ["invite friends", "referral", "refer friends"],
        "Claim": ["claim reward", "claim tokens", "claim now"]
    }

    detected = []

    for task, words in keywords.items():
        if any(word in text for word in words):
            detected.append(task)

    return {
        "title": title[:300],
        "summary": summary,
        "tasks": detected,
        "final_url": final_url
    }


def extract_links(text):
    found = re.findall(r'https?://[^\s<>"\']+', text, re.I)

    result = []

    for url in found:
        url = url.rstrip(".,!?;:)]}")

        if url not in result:
            result.append(url)

    return result[:MAX_LINKS]


def save_task(user_id, url):
    conn = db()
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO airdrop_tasks (user_id, url, status)
        VALUES (%s, %s, %s)
        RETURNING id
    """, (user_id, url, "Menunggu pemeriksaan"))

    task_id = cur.fetchone()[0]

    conn.commit()
    cur.close()
    conn.close()

    return task_id


def get_task(user_id, task_id):
    conn = db()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, url, status, title, summary, tasks
        FROM airdrop_tasks
        WHERE id = %s AND user_id = %s
    """, (task_id, user_id))

    result = cur.fetchone()

    cur.close()
    conn.close()

    return result


def check_task(user_id, task_id):
    item = get_task(user_id, task_id)

    if not item:
        return None, "Tugas tidak ditemukan."

    try:
        result = analyze_page(item[1])

        conn = db()
        cur = conn.cursor()

        cur.execute("""
            UPDATE airdrop_tasks
            SET status = %s,
                title = %s,
                summary = %s,
                tasks = %s,
                checked_at = NOW()
            WHERE id = %s AND user_id = %s
        """, (
            "Pemeriksaan selesai",
            result["title"],
            result["summary"],
            Json(result["tasks"]),
            task_id,
            user_id
        ))

        conn.commit()
        cur.close()
        conn.close()

        return result, None

    except Exception as error:
        conn = db()
        cur = conn.cursor()

        cur.execute("""
            UPDATE airdrop_tasks
            SET status = %s
            WHERE id = %s AND user_id = %s
        """, ("Pemeriksaan gagal", task_id, user_id))

        conn.commit()
        cur.close()
        conn.close()

        return None, str(error)[:300]


@bot.message_handler(commands=["start", "help"])
def start(message):
    bot.reply_to(
        message,
        "🤖 <b>Surya Airdrop Agent v2</b>\n\n"
        "Kirim link airdrop untuk disimpan dan diperiksa.\n\n"
        "<b>Perintah:</b>\n"
        "/status - Status bot\n"
        "/queue - Daftar airdrop\n"
        "/check ID - Periksa website\n"
        "/help - Bantuan\n\n"
        "Contoh: <code>/check 1</code>\n\n"
        "Bot tidak meminta seed phrase atau private key."
    )


@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(
        message,
        "🟢 <b>Surya Airdrop Agent aktif.</b>\n"
        "Database terhubung dan siap menerima tugas."
    )


@bot.message_handler(commands=["queue"])
def queue(message):
    conn = db()
    cur = conn.cursor()

    cur.execute("""
        SELECT id, url, status
        FROM airdrop_tasks
        WHERE user_id = %s
        ORDER BY id DESC
        LIMIT 10
    """, (message.from_user.id,))

    rows = cur.fetchall()

    cur.close()
    conn.close()

    if not rows:
        bot.reply_to(message, "Belum ada link airdrop.")
        return

    lines = ["<b>Daftar airdrop kamu:</b>"]

    for task_id, url, state in rows:
        lines.append(
            f"\n#{task_id} — {html.escape(url)}\n"
            f"Status: {html.escape(state)}"
        )

    bot.reply_to(
        message,
        "\n".join(lines),
        disable_web_page_preview=True
    )


@bot.message_handler(commands=["check"])
def check_command(message):
    parts = message.text.split()

    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Gunakan: <code>/check 1</code>")
        return

    task_id = int(parts[1])

    bot.reply_to(message, f"🔍 Memeriksa website tugas #{task_id}...")

    result, error = check_task(message.from_user.id, task_id)

    if error:
        bot.send_message(
            message.chat.id,
            "❌ <b>Pemeriksaan gagal</b>\n"
            + html.escape(error)
        )
        return

    tasks = result["tasks"]

    task_text = (
        "\n".join("• " + html.escape(t) for t in tasks)
        if tasks else "Belum ditemukan tugas umum."
    )

    bot.send_message(
        message.chat.id,
        "✅ <b>Pemeriksaan selesai!</b>\n\n"
        f"<b>Website:</b> {html.escape(result['title'])}\n\n"
        f"<b>Ringkasan:</b>\n{html.escape(result['summary'][:1800])}\n\n"
        f"<b>Indikasi tugas:</b>\n{task_text}\n\n"
        "⚠️ Ini pemeriksaan awal, bukan verifikasi resmi proyek.",
        disable_web_page_preview=True
    )


@bot.message_handler(
    func=lambda m: bool(m.text) and not m.text.startswith("/")
)
def receive_link(message):
    links = extract_links(message.text)

    if not links:
        bot.reply_to(message, "Kirim link dengan awalan https://")
        return

    accepted = []

    for url in links:
        if not validate_url(url):
            continue

        task_id = save_task(message.from_user.id, url)

        accepted.append(
            f"📥 Tugas #{task_id}\n{html.escape(url)}"
        )

    if accepted:
        bot.reply_to(
            message,
            "✅ <b>Link berhasil disimpan!</b>\n\n"
            + "\n\n".join(accepted)
            + "\n\nUntuk memeriksa, gunakan:\n"
            "<code>/check ID</code>",
            disable_web_page_preview=True
        )
    else:
        bot.reply_to(
            message,
            "❌ Tidak ada link valid atau alamat website tidak aman."
        )


@bot.message_handler(func=lambda m: True)
def fallback(message):
    bot.reply_to(message, "Gunakan /help untuk melihat perintah.")


init_db()

print("Surya Airdrop Agent v2 berjalan...")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
)

