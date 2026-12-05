
import os
import re
import html
from urllib.parse import urlparse
from datetime import datetime, timezone

import telebot
import psycopg2
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN belum diatur di Railway Variables.")

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")

TASKS = {}
NEXT_ID = 1
MAX_URL_LENGTH = 2000
MAX_LINKS_PER_MESSAGE = 10
def init_db():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL belum diatur.")

    conn = psycopg2.connect(
        database_url,
        sslmode="require"
    )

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

    conn.commit()
    cur.close()
    conn.close()

def extract_links(text):
    """Mencari URL di mana pun dalam pesan."""
    found = re.findall(r'https?://[^\s<>"\']+', text, re.I)

    links = []
    for url in found:
        url = url.rstrip(".,!?;:)]}")

        if url and url not in links:
            links.append(url)

    return links


def inspect_link(raw):
    raw = raw.strip()

    if len(raw) > MAX_URL_LENGTH:
        return None, "Link terlalu panjang."

    try:
        parsed = urlparse(raw)

        if parsed.scheme.lower() not in ("http", "https"):
            return None, "Protokol link tidak valid."

        if not parsed.hostname:
            return None, "Format link tidak valid."

        host = parsed.hostname.lower()

        if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
            return None, "Alamat lokal tidak diizinkan."

        if parsed.username or parsed.password:
            return None, "Link yang memuat username/password ditolak."

        return raw, None

    except ValueError:
        return None, "Format link tidak valid."


@bot.message_handler(commands=["start", "help"])
def start(message):
    bot.reply_to(
        message,
        "🤖 <b>Surya Airdrop Agent</b> aktif.\n\n"
        "Kirim link airdrop untuk dicatat dan diperiksa awal.\n"
        "Link bisa dikirim bersama teks atau beberapa link sekaligus.\n\n"
        "<b>Perintah:</b>\n"
        "/status — status bot\n"
        "/queue — daftar link yang dikirim\n"
        "/help — bantuan\n\n"
        "⚠️ Bot belum melakukan claim atau transaksi otomatis. "
        "Bot tidak akan meminta seed phrase/private key."
    )


@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(
        message,
        "🟢 Bot aktif dan siap menerima link airdrop."
    )


@bot.message_handler(commands=["queue"])
def queue(message):
    user_id = message.from_user.id

    items = [
        (k, v) for k, v in TASKS.items()
        if v["user_id"] == user_id
    ]

    if not items:
        bot.reply_to(
            message,
            "Belum ada link airdrop yang kamu kirim."
        )
        return

    lines = ["<b>Daftar link airdrop kamu:</b>"]

    for task_id, item in items[-10:]:
        lines.append(
            f"#{task_id} — {html.escape(item['url'])}\n"
            f"Status: {item['status']}"
        )

    bot.reply_to(
        message,
        "\n\n".join(lines),
        disable_web_page_preview=True
    )


@bot.message_handler(
    func=lambda m: bool(m.text) and not m.text.startswith("/")
)
def receive_link(message):
    global NEXT_ID

    links = extract_links(message.text)

    if not links:
        bot.reply_to(
            message,
            "❌ Tidak menemukan link.\n\n"
            "Pastikan link diawali https:// atau http://."
        )
        return

    if len(links) > MAX_LINKS_PER_MESSAGE:
        links = links[:MAX_LINKS_PER_MESSAGE]

    accepted = []
    rejected = []

    for raw_url in links:
        url, error = inspect_link(raw_url)

        if error:
            rejected.append(f"❌ {html.escape(raw_url)}: {error}")
            continue

        task_id = NEXT_ID
        NEXT_ID += 1

        TASKS[task_id] = {
            "user_id": message.from_user.id,
            "url": url,
            "status": "Menunggu pemeriksaan manual",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        accepted.append(
            f"📥 <b>Tugas #{task_id}</b>\n"
            f"Link: {html.escape(url)}\n"
            "Status: Menunggu pemeriksaan"
        )

    response = []

    if accepted:
        response.append(
            "✅ <b>Link berhasil ditemukan dan dicatat!</b>\n\n"
            + "\n\n".join(accepted)
        )

    if rejected:
        response.append(
            "<b>Link yang ditolak:</b>\n"
            + "\n".join(rejected)
        )

    response.append(
        "ℹ️ Bot baru mencatat link. Belum membuka situs, "
        "menghubungkan wallet, menandatangani transaksi, "
        "atau melakukan claim.\n\n"
        "Jangan kirim seed phrase, private key, kode OTP, "
        "atau file wallet."
    )

    bot.reply_to(
        message,
        "\n\n".join(response),
        disable_web_page_preview=True
    )


@bot.message_handler(func=lambda m: True)
def fallback(message):
    bot.reply_to(
        message,
        "Kirim link airdrop lengkap atau gunakan /help."
    )

init_db()
print("Surya Airdrop Agent berjalan...")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
)

