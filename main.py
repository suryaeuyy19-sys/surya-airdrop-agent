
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
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False


# =========================
# CONFIGURATION
# =========================

TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")

if not TOKEN:
    raise RuntimeError("Telegram token belum diatur.")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL belum diatur.")

bot = telebot.TeleBot(TOKEN)

HEADERS = {
    "User-Agent": "Mozilla/5.0 SuryaAirdropAgent/3.0"
}

MAX_PAGE_SIZE = 2_000_000


# =========================
# DATABASE
# =========================

def db():
    return psycopg2.connect(DATABASE_URL)


def init_db():
    conn = db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS airdrops (
            id SERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL,
            url TEXT NOT NULL,
            status TEXT DEFAULT 'Menunggu pemeriksaan',
            result TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cur.execute("""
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

    conn.commit()
    cur.close()
    conn.close()


def query(sql, params=(), fetch=False):
    conn = db()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)

        result = cur.fetchall() if fetch else None

        conn.commit()
        cur.close()
        return result
    finally:
        conn.close()


def save_link(chat_id, url):
    conn = db()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO airdrops (chat_id, url)
            VALUES (%s, %s)
            RETURNING id
        """, (chat_id, url))

        task_id = cur.fetchone()[0]
        conn.commit()
        cur.close()
        return task_id
    finally:
        conn.close()


def get_link(chat_id, task_id):
    rows = query("""
        SELECT id, url, status
        FROM airdrops
        WHERE chat_id = %s AND id = %s
    """, (chat_id, task_id), True)

    return rows[0] if rows else None


def save_quest(chat_id, airdrop_id, title, task_type, task_url):
    query("""
        INSERT INTO quest_tasks
        (chat_id, airdrop_id, title, task_type, task_url)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (airdrop_id, title, task_url)
        DO NOTHING
    """, (chat_id, airdrop_id, title, task_type, task_url))


def get_quests(chat_id, airdrop_id):
    return query("""
        SELECT id, title, task_type, task_url, status
        FROM quest_tasks
        WHERE chat_id = %s AND airdrop_id = %s
        ORDER BY id
    """, (chat_id, airdrop_id), True)


# =========================
# WEBSITE SECURITY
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
# WEBSITE SCANNER
# =========================

def scan_static(url):
    current = url

    for _ in range(5):
        if not valid_url(current):
            raise ValueError("URL tidak aman atau tidak valid.")

        response = requests.get(
            current,
            headers=HEADERS,
            timeout=(10, 20),
            stream=True,
            allow_redirects=False
        )

        try:
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("Location")
                if not location:
                    raise ValueError("Redirect tidak ditemukan.")

                current = urljoin(current, location)
                continue

            if response.status_code >= 400:
                raise ValueError(
                    f"HTTP {response.status_code}"
                )

            data = bytearray()

            for chunk in response.iter_content(8192):
                if chunk:
                    data.extend(chunk)

                if len(data) > MAX_PAGE_SIZE:
                    raise ValueError("Halaman terlalu besar.")

            return bytes(data), current

        finally:
            response.close()

    raise ValueError("Terlalu banyak redirect.")


def scan_javascript(url):
    if not PLAYWRIGHT_AVAILABLE:
        return None

    if not valid_url(url):
        raise ValueError("URL tidak aman.")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            executable_path="/usr/bin/chromium",
            args=["--no-sandbox"]
        )

        page = browser.new_page()

        try:
            page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=30000
            )

            page.wait_for_timeout(3000)

            title = page.title()
            text = page.locator("body").inner_text(
                timeout=10000
            )

            links = page.locator("a").evaluate_all("""
                elements => elements.map(a => ({
                    text: (a.innerText || a.getAttribute('aria-label') || '').trim(),
                    href: a.href
                }))
            """)

            return title, text, links

        finally:
            browser.close()


# =========================
# QUEST DETECTOR
# =========================

PATTERNS = {
    "Telegram Join": [
        "join telegram",
        "telegram group",
        "join our telegram",
        "telegram channel"
    ],
    "X Follow": [
        "follow on x",
        "follow us on x",
        "follow twitter",
        "follow us on twitter"
    ],
    "Social Post": [
        "tweet about",
        "post on x",
        "retweet",
        "repost",
        "share this post"
    ],
    "Website Visit": [
        "visit website",
        "visit our website",
        "explore website",
        "visit the site"
    ],
    "Wallet": [
        "connect wallet",
        "connect your wallet"
    ],
    "Claim": [
        "claim reward",
        "claim token",
        "claim your reward"
    ],
    "Referral": [
        "invite friends",
        "refer friends",
        "referral"
    ],
    "Quiz": [
        "complete quiz",
        "answer questions",
        "take the quiz"
    ]
}


def detect_type(text):
    lower = text.lower()

    for task_type, keywords in PATTERNS.items():
        if any(word in lower for word in keywords):
            return task_type

    if "complete" in lower or "quest" in lower:
        return "Other Quest"

    return None


def analyze_page(url):
    html_data, final_url = scan_static(url)

    soup = BeautifulSoup(
        html_data,
        "html.parser"
    )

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

    static_text = soup.get_text(" ", strip=True)

    links = []

    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True)
        href = urljoin(final_url, a["href"])

        if label and valid_url(href):
            links.append({
                "text": label,
                "href": href
            })

    js_data = scan_javascript(final_url)

    if js_data:
        js_title, js_text, js_links = js_data

        if js_title:
            title = js_title

        if js_text:
            static_text += " " + js_text

        links.extend(js_links)

    content = (
        title + " " +
        description_text + " " +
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

        if len(label) < 3:
            continue

        task_type = detect_type(label)

        if task_type:
            found.append({
                "title": label[:200],
                "type": task_type,
                "url": link["href"]
            })

    lines = re.split(r"[\n\r]+", page["content"])

    for line in lines:
        line = line.strip()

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
        "🤖 SURYA AIRDROP AGENT V3\n\n"
        "Kirim link airdrop untuk dianalisis.\n\n"
        "/status - Status bot\n"
        "/queue - Daftar airdrop\n"
        "/scan ID - Scan quest\n"
        "/tasks ID - Daftar pekerjaan\n"
        "/done ID - Tandai quest selesai\n\n"
        "Bot membantu mengelola quest. "
        "Tindakan akun pribadi tetap memerlukan "
        "persetujuan dan verifikasi pengguna."
    )


@bot.message_handler(commands=["status"])
def status(message):
    try:
        query("SELECT 1")
        browser = (
            "Tersedia"
            if PLAYWRIGHT_AVAILABLE
            else "Tidak tersedia"
        )

        bot.reply_to(
            message,
            "🟢 Agent aktif\n"
            "Database: Terhubung\n"
            f"Playwright: {browser}"
        )

    except Exception as error:
        bot.reply_to(
            message,
            f"Database error: {error}"
        )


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
        bot.reply_to(message, "Belum ada link.")
        return

    output = "📋 DAFTAR AIRDROP\n\n"

    for task_id, url, status_text in rows:
        output += (
            f"#{task_id}\n"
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
        bot.reply_to(message, "ID tidak ditemukan.")
        return

    bot.reply_to(
        message,
        "🔍 Sedang membaca website dan quest..."
    )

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

        query("""
            UPDATE airdrops
            SET status = %s, result = %s
            WHERE id = %s AND chat_id = %s
        """, (
            "Quest ditemukan" if quests else "Quest belum terdeteksi",
            f"Judul: {page['title']}\nQuest ditemukan: {len(quests)}",
            airdrop_id,
            message.chat.id
        ))

        bot.send_message(
            message.chat.id,
            f"📊 HASIL SCAN #{airdrop_id}\n\n"
            f"Website: {page['title']}\n"
            f"Quest ditemukan: {len(quests)}\n\n"
            f"Ketik /tasks {airdrop_id} untuk melihat pekerjaan."
        )

    except Exception as error:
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
        bot.reply_to(message, "ID tidak ditemukan.")
        return

    rows = get_quests(message.chat.id, airdrop_id)

    if not rows:
        bot.reply_to(
            message,
            "Belum ada quest. Jalankan /scan ID dahulu."
        )
        return

    output = f"📝 DAFTAR QUEST #{airdrop_id}\n\n"

    for task_id, title, task_type, task_url, task_status in rows:
        output += (
            f"ID: {task_id}\n"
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

    task_id = int(parts[1])

    rows = query("""
        SELECT id
        FROM quest_tasks
        WHERE id = %s AND chat_id = %s
    """, (task_id, message.chat.id), True)

    if not rows:
        bot.reply_to(message, "Quest tidak ditemukan.")
        return

    query("""
        UPDATE quest_tasks
        SET status = 'Selesai (dikonfirmasi pengguna)'
        WHERE id = %s AND chat_id = %s
    """, (task_id, message.chat.id))

    bot.reply_to(
        message,
        "✅ Status quest dicatat selesai.\n"
        "Pastikan platform airdrop sudah memverifikasi tugas tersebut."
    )


# =========================
# RECEIVE AIRDROP LINKS
# =========================

@bot.message_handler(
    func=lambda m: True,
    content_types=["text"]
)
def receive_link(message):
    match = re.search(
        r"https?://\S+",
        message.text
    )

    if not match:
        bot.reply_to(
            message,
            "Kirim link airdrop yang ingin dianalisis."
        )
        return

    url = match.group(0).rstrip(".,!?)]}")

    if not valid_url(url):
        bot.reply_to(
            message,
            "Link tidak valid atau alamatnya tidak aman."
        )
        return

    try:
        task_id = save_link(
            message.chat.id,
            url
        )

        bot.reply_to(
            message,
            f"✅ Link disimpan.\n\n"
            f"ID: #{task_id}\n"
            f"Link: {url}\n\n"
            f"Ketik /scan {task_id} untuk membaca quest."
        )

    except Exception as error:
        bot.reply_to(
            message,
            f"Gagal menyimpan: {error}"
        )


# =========================
# START BOT
# =========================

if __name__ == "__main__":
    init_db()

    print("Surya Airdrop Agent V3 aktif.")

    while True:
        try:
            bot.infinity_polling(
                timeout=30,
                long_polling_timeout=30
            )
        except Exception as error:
            print("Bot error:", error)
            time.sleep(5)
    
