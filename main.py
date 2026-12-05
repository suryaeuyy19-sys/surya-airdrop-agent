import os
import re
import html
from urllib.parse import urlparse
from datetime import datetime, timezone

import telebot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN belum diatur di Railway Variables.")

bot = telebot.TeleBot(TOKEN, parse_mode="HTML")
TASKS = {}
NEXT_ID = 1
MAX_URL_LENGTH = 2000

def inspect_link(raw):
    raw = raw.strip()
    if len(raw) > MAX_URL_LENGTH:
        return None, "Link terlalu panjang."
    if not re.match(r"^https?://", raw, re.I):
        return None, "Kirim link lengkap yang diawali https:// atau http://."
    parsed = urlparse(raw)
    if not parsed.hostname:
        return None, "Format link tidak valid."
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        return None, "Alamat lokal tidak diizinkan."
    if parsed.username or parsed.password:
        return None, "Link yang memuat username/password ditolak."
    return raw, None

@bot.message_handler(commands=["start", "help"])
def start(message):
    bot.reply_to(
        message,
        "🤖 <b>Surya Airdrop Agent</b> aktif.\\n\\n"
        "Kirim link airdrop untuk dicatat dan diperiksa awal.\\n"
        "Perintah:\\n"
        "/status — status bot\\n"
        "/queue — daftar link yang dikirim\\n"
        "/help — bantuan\\n\\n"
        "⚠️ Versi ini belum melakukan claim atau transaksi otomatis. "
        "Bot tidak akan meminta seed phrase/private key."
    )

@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(message, "🟢 Bot aktif dan siap menerima link airdrop.")

@bot.message_handler(commands=["queue"])
def queue(message):
    user_id = message.from_user.id
    items = [(k, v) for k, v in TASKS.items() if v["user_id"] == user_id]
    if not items:
        bot.reply_to(message, "Belum ada link airdrop yang lu kirim.")
        return
    lines = ["<b>Daftar link airdrop lu:</b>"]
    for task_id, item in items[-10:]:
        lines.append(f"#{task_id} — {html.escape(item['url'])}\\nStatus: {item['status']}")
    bot.reply_to(message, "\\n\\n".join(lines), disable_web_page_preview=True)

@bot.message_handler(func=lambda m: bool(m.text) and not m.text.startswith("/"))
def receive_link(message):
    global NEXT_ID
    url, error = inspect_link(message.text)
    if error:
        bot.reply_to(message, "❌ " + error)
        return
    task_id = NEXT_ID
    NEXT_ID += 1
    TASKS[task_id] = {
        "user_id": message.from_user.id,
        "url": url,
        "status": "Menunggu pemeriksaan manual",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    safe_url = html.escape(url)
    bot.reply_to(
        message,
        f"📥 <b>Link diterima — tugas #{task_id}</b>\\n\\n"
        f"Link: {safe_url}\\n\\n"
        "Status: <b>Menunggu pemeriksaan</b>\\n"
        "Bot baru mencatat link. Belum membuka situs, menghubungkan wallet, "
        "menandatangani transaksi, atau melakukan claim.\\n\\n"
        "Jangan kirim seed phrase, private key, kode OTP, atau file wallet. "
        "Jika situs meminta biaya/approval token, periksa dulu secara manual.",
        disable_web_page_preview=True,
    )

@bot.message_handler(func=lambda m: True)
def fallback(message):
    bot.reply_to(message, "Kirim link airdrop lengkap, atau gunakan /help.")

bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
