
import os
import re
import time
import socket
import ipaddress
from urllib.parse import urlparse, urljoin

import requests
import telebot
import psycopg2
from bs4 import BeautifulSoup

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


# =========================
# CONFIG
# =========================

TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")

if not TOKEN or not DATABASE_URL:
    raise RuntimeError("BOT_TOKEN atau DATABASE_URL belum diatur.")

bot = telebot.TeleBot(TOKEN)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; SuryaAirdropAgent/4.0)"
}

MAX_PAGE_SIZE = 2_000_000
MAX_REDIRECTS = 5


# =========================
# DATABASE
# =========================

def db():
    return psycopg2.connect(
        DATABASE_URL,
        connect_timeout=10,
        keepalives=1,
        keepalives_idle=30,
        keepalives_interval=10,
        keepalives_count=3,
        application_name="Sagentdrop"
    )


def query(sql, params=(), fetch=False):
    conn = db()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            result = cur.fetchall() if fetch else None
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    query("""
        CREATE TABLE IF NOT EXISTS airdrops (
            id SERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL,
            url TEXT NOT NULL,
            status TEXT DEFAULT 'Menunggu pemeriksaan',
            result TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    query("""
        CREATE TABLE IF NOT EXISTS quest_tasks (
            id SERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL,
            airdrop_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            task_type TEXT NOT NULL,
            task_url TEXT,
            status TEXT DEFAULT 'Belum selesai',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (airdrop_id, title, task_url)
        )
    """)


def save_link(chat_id, url):
    rows = query("""
        INSERT INTO airdrops (chat_id, url)
        VALUES (%s, %s)
        RETURNING id
    """, (chat_id, url), True)
    return rows[0][0]


def get_link(chat_id, airdrop_id):
    rows = query("""
        SELECT id, url, status
        FROM airdrops
        WHERE chat_id = %s AND id = %s
    """, (chat_id, airdrop_id), True)
    return rows[0] if rows else None


def save_quest(chat_id, airdrop_id, title, task_type, task_url):
    query("""
        INSERT INTO quest_tasks
        (chat_id, airdrop_id, title, task_type, task_url)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (airdrop_id, title, task_url)
        DO UPDATE SET task_type = EXCLUDED.task_type
    """, (chat_id, airdrop_id, title, task_type, task_url))


def get_quests(chat_id, airdrop_id):
    return query("""
        SELECT id, title, task_type, task_url, status
        FROM quest_tasks
        WHERE chat_id = %s AND airdrop_id = %s
        ORDER BY id
    """, (chat_id, airdrop_id), True)


# =========================
# URL SECURITY
# =========================

def valid_url(url):
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.hostname:
            return False

        if parsed.username or parsed.password:
            return False

        if parsed.port and not (1 <= parsed.port <= 65535):
            return False

        addresses = socket.getaddrinfo(
            parsed.hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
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


# =========================
# WEBSITE READER
# =========================

def scan_static(url):
    current = url

    for _ in range(MAX_REDIRECTS + 1):
        if not valid_url(current):
            raise ValueError("URL tidak aman atau tidak valid.")

        response = requests.get(
            current,
            headers=HEADERS,
            timeout=(15, 30),
            stream=True,
            allow_redirects=False
        )

        try:
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("Location")
                if not location:
                    raise ValueError("Redirect tidak memiliki tujuan.")

                current = urljoin(current, location)
                continue

            response.raise_for_status()

            content_type = response.headers.get("Content-Type", "")
            if "text/html" not in content_type.lower():
                raise ValueError("Website tidak mengirim halaman HTML.")

            data = bytearray()

            for chunk in response.iter_content(8192):
                if chunk:
                    data.extend(chunk)

                if len(data) > MAX_PAGE_SIZE:
                    raise ValueError("Ukuran halaman terlalu besar.")

            return bytes(data), current

        finally:
            response.close()

    raise ValueError("Terlalu banyak redirect.")


def scan_javascript(url):
    if sync_playwright is None:
        return None

    if not valid_url(url):
        raise ValueError("URL tidak aman.")

    browser = None

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()

            page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=30000
            )

            page.wait_for_timeout(2500)

            title = page.title()
            text = page.locator("body").inner_text(timeout=10000)

            links = page.locator("a").evaluate_all("""
                elements => elements.map(a => ({
                    text: (a.innerText ||
                           a.getAttribute('aria-label') || '').trim(),
                    href: a.href
                }))
            """)

            return title, text, links

    except Exception as error:
        print("JavaScript scan warning:", error)
        return None

    finally:
        if browser:
            try:
                browser.close()
            except Exception:
                pass


# =========================
# QUEST DETECTOR
# =========================

PATTERNS = {
    "Telegram Join": [
        "join telegram", "telegram group",
        "join our telegram", "telegram channel"
    ],
    "X Follow": [
        "follow on x", "follow us on x",
        "follow twitter", "follow us on twitter"
    ],
    "Social Post": [
        "tweet about", "post on x",
        "retweet", "repost", "share this post"
    ],
    "Website Visit": [
        "visit website", "visit our website",
        "explore website", "visit the site"
    ],
    "Wallet": [
        "connect wallet", "connect your wallet"
    ],
    "Claim": [
        "claim reward", "claim token",
        "claim your reward"
    ],
    "Referral": [
        "invite friends", "refer friends", "referral"
    ],
    "Quiz": [
        "complete quiz", "answer questions", "take the quiz"
    ],
    "Discord Join": [
        "join discord", "discord server"
    ],
    "Daily Check-in": [
        "daily check", "daily login", "check in daily"
    ]
}


def detect_type(text):
    lower = re.sub(r"\s+", " ", text.lower())

    for task_type, keywords in PATTERNS.items():
        if any(word in lower for word in keywords):
            return task_type

    if "complete" in lower or "quest" in lower:
        return "Other Quest"

    return None


def analyze_page(url):
    html_data, final_url = scan_static(url)

    soup = BeautifulSoup(html_data, "html.parser")

    title = (
        soup.title.get_text(" ", strip=True)
        if soup.title else "Tidak diketahui"
    )

    description = soup.find(
        "meta",
        attrs={"name": re.compile("^description$", re.I)}
    )

    description_text = (
        description.get("content", "")
        if description else ""
    )

    # Ambil teks dari elemen yang berpotensi berisi tugas.
    blocks = []

    for element in soup.find_all([
        "h1", "h2", "h3", "h4",
        "p", "button", "a", "li",
        "label", "article"
    ]):
        text = element.get_text(" ", strip=True)

        if text and len(text) >= 3:
            blocks.append(text)

    links = []

    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True)
        href = urljoin(final_url, a["href"])

        if label and len(label) >= 3:
            links.append({
                "text": label,
                "href": href
            })

    static_text = "\n".join(blocks)

    # Coba baca konten JavaScript jika tersedia.
    js_data = scan_javascript(final_url)

    if js_data:
        js_title, js_text, js_links = js_data

        if js_title:
            title = js_title

        if js_text:
            static_text += "\n" + js_text

        for item in js_links:
            if item.get("text") and item.get("href"):
                links.append(item)

    content = (
        title + "\n" +
        description_text + "\n" +
        static_text
    )

    return {
        "title": title,
        "url": final_url,
        "content": content,
        "links": links
    }


def extract_quests(page):
    found = []

    for link in page["links"]:
        label = link["text"].strip()
        href = link["href"]

        if len(label) < 3 or not valid_url(href):
            continue

        task_type = detect_type(label)

        if task_type:
            found.append({
                "title": label[:200],
                "type": task_type,
                "url": href
            })

    for line in re.split(r"[\n\r]+", page["content"]):
        line = re.sub(r"\s+", " ", line).strip()

        if len(line) < 5 or len(line) > 200:
            continue

        task_type = detect_type(line)

        if task_type:
            found.append({
                "title": line,
                "type": task_type,
                "url": page["url"]
            })

    unique = {}

    for item in found:
        key = (
            item["title"].lower(),
            item["url"]
        )
        unique[key] = item

    return list(unique.values())[:50]


# =========================
# TELEGRAM COMMANDS
# =========================

@bot.message_handler(commands=["start"])
def start(message):
    bot.reply_to(
        message,
        "🤖 SAGENTDROP V4 AKTIF\n\n"
        "Kirim link airdrop untuk disimpan.\n\n"
        "/status - Status bot\n"
        "/queue - Daftar airdrop\n"
        "/scan ID - Scan website\n"
        "/tasks ID - Daftar quest\n"
        "/done ID_QUEST - Catat quest selesai\n\n"
        "Bot membaca dan mengelola quest. "
        "Pengerjaan tindakan akun dan verifikasi "
        "tetap memerlukan persetujuan pengguna."
    )


@bot.message_handler(commands=["status"])
def status(message):
    try:
        query("SELECT 1")
        bot.reply_to(
            message,
            "🟢 Agent aktif\n"
            "Database: Terhubung\n"
            f"Playwright: {'Tersedia' if sync_playwright else 'Tidak tersedia'}"
        )
    except Exception as error:
        bot.reply_to(message, f"Database error: {error}")


@bot.message_handler(commands=["queue"])
def queue(message):
    rows = query("""
        SELECT id, url, status
        FROM airdrops
        WHERE chat_id = %s
        ORDER BY id DESC
        LIMIT 20
    """, (message.chat.id,), True)

    if not rows:
        bot.reply_to(message, "Belum ada link airdrop.")
        return

    output = "📋 DAFTAR AIRDROP\n\n"

    for airdrop_id, url, status_text in rows:
        output += (
            f"#{airdrop_id}\n"
            f"{url}\n"
            f"Status: {status_text}\n\n"
        )

    bot.reply_to(message, output[:4000])


@bot.message_handler(commands=["scan"])
def scan_command(message):
    parts = message.text.split()

    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Gunakan /scan ID")
        return

    airdrop_id = int(parts[1])
    link = get_link(message.chat.id, airdrop_id)

    if not link:
        bot.reply_to(message, "ID airdrop tidak ditemukan.")
        return

    bot.reply_to(message, "🔍 Sedang membaca website...")

    try:
        page = analyze_page(link[1])
        quests = extract_quests(page)

        for item in quests:
            save_quest(
                message.chat.id,
                airdrop_id,
                item["title"],
                item["type"],
                item["url"]
            )

        status_text = (
            "Quest ditemukan" if quests
            else "Quest belum terdeteksi"
        )

        query("""
            UPDATE airdrops
            SET status = %s, result = %s
            WHERE id = %s AND chat_id = %s
        """, (
            status_text,
            f"Website: {page['title']}\n"
            f"Quest terdeteksi: {len(quests)}",
            airdrop_id,
            message.chat.id
        ))

        bot.send_message(
            message.chat.id,
            f"📊 HASIL SCAN #{airdrop_id}\n\n"
            f"Website: {page['title']}\n"
            f"Quest terdeteksi: {len(quests)}\n\n"
            f"Ketik /tasks {airdrop_id} untuk melihat hasil."
        )

    except Exception as error:
        try:
            query("""
                UPDATE airdrops
                SET status = 'Gagal diperiksa', result = %s
                WHERE id = %s AND chat_id = %s
            """, (
                str(error)[:1000],
                airdrop_id,
                message.chat.id
            ))
        except Exception:
            pass

        bot.send_message(
            message.chat.id,
            f"❌ Scan gagal:\n{str(error)[:1000]}"
        )


@bot.message_handler(commands=["tasks"])
def tasks_command(message):
    parts = message.text.split()

    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Gunakan /tasks ID")
        return

    airdrop_id = int(parts[1])

    if not get_link(message.chat.id, airdrop_id):
        bot.reply_to(message, "ID airdrop tidak ditemukan.")
        return

    rows = get_quests(message.chat.id, airdrop_id)

    if not rows:
        bot.reply_to(
            message,
            "Belum ada quest. Jalankan /scan ID dahulu."
        )
        return

    output = f"📝 DAFTAR QUEST AIRDROP #{airdrop_id}\n\n"

    for task_id, title, task_type, task_url, task_status in rows:
        output += (
            f"Quest ID: {task_id}\n"
            f"Tugas: {title}\n"
            f"Jenis: {task_type}\n"
            f"Status: {task_status}\n"
            f"Link: {task_url}\n\n"
        )

    bot.reply_to(message, output[:4000])


@bot.message_handler(commands=["done"])
def done_command(message):
    parts = message.text.split()

    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Gunakan /done ID_QUEST")
        return

    quest_id = int(parts[1])

    rows = query("""
        UPDATE quest_tasks
        SET status = 'Selesai (dikonfirmasi pengguna)'
        WHERE id = %s AND chat_id = %s
        RETURNING title
    """, (quest_id, message.chat.id), True)

    if not rows:
        bot.reply_to(
            message,
            "Quest tidak ditemukan. Gunakan ID Quest dari /tasks."
        )
        return

    bot.reply_to(
        message,
        "✅ Status berhasil dicatat.\n\n"
        f"Quest: {rows[0][0]}\n\n"
        "Pastikan tugas benar-benar sudah dikerjakan "
        "dan diverifikasi oleh platform."
    )


# =========================
# RECEIVE LINKS
# =========================

@bot.message_handler(
    func=lambda m: True,
    content_types=["text"]
)
def receive_link(message):
    match = re.search(r"https?://\S+", message.text)

    if not match:
        bot.reply_to(
            message,
            "Kirim link airdrop yang ingin dianalisis."
        )
        return

    url = match.group(0).rstrip(".,!?)]}")

    if not valid_url(url):
        bot.reply_to(message, "Link tidak valid atau tidak aman.")
        return

    try:
        airdrop_id = save_link(message.chat.id, url)

        bot.reply_to(
            message,
            f"✅ Link berhasil disimpan.\n\n"
            f"ID: #{airdrop_id}\n"
            f"Link: {url}\n\n"
            f"Ketik /scan {airdrop_id} untuk memindai."
        )

    except Exception as error:
        bot.reply_to(message, f"Gagal menyimpan: {error}")


# =========================
# RUN BOT
# =========================

if __name__ == "__main__":
    init_db()

    print("Sagentdrop V4 aktif.")

    while True:
        try:
            bot.infinity_polling(
                timeout=30,
                long_polling_timeout=30
            )
        except Exception as error:
            print("Bot error:", error)
            time.sleep(5)
        
