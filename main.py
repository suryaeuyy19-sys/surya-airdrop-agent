
import os
import re
import time
import socket
import ipaddress
from urllib.parse import urlparse, urljoin

import telebot
import psycopg2
import requests
from bs4 import BeautifulSoup


# =========================
# KONFIGURASI
# =========================

BOT_TOKEN = (
    os.getenv("BOT_TOKEN")
    or os.getenv("TELEGRAM_BOT_TOKEN")
)

DATABASE_URL = os.getenv("DATABASE_URL")

if not BOT_TOKEN:
    raise RuntimeError(
        "BOT_TOKEN atau TELEGRAM_BOT_TOKEN belum diatur di Railway."
    )

if not DATABASE_URL:
    raise RuntimeError(
        "DATABASE_URL belum diatur di Railway."
    )

bot = telebot.TeleBot(BOT_TOKEN)


# =========================
# DATABASE
# =========================

def get_db():
    return psycopg2.connect(DATABASE_URL)


def init_db():
    conn = get_db()

    try:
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

        conn.commit()
        cur.close()

    finally:
        conn.close()


def save_link(chat_id, url):
    conn = get_db()

    try:
        cur = conn.cursor()

        cur.execute(
            """
            INSERT INTO airdrops (chat_id, url)
            VALUES (%s, %s)
            RETURNING id
            """,
            (chat_id, url)
        )

        task_id = cur.fetchone()[0]

        conn.commit()
        cur.close()

        return task_id

    finally:
        conn.close()


def get_tasks(chat_id):
    conn = get_db()

    try:
        cur = conn.cursor()

        cur.execute(
            """
            SELECT id, url, status
            FROM airdrops
            WHERE chat_id = %s
            ORDER BY id DESC
            LIMIT 20
            """,
            (chat_id,)
        )

        rows = cur.fetchall()
        cur.close()

        return rows

    finally:
        conn.close()


def get_task(chat_id, task_id):
    conn = get_db()

    try:
        cur = conn.cursor()

        cur.execute(
            """
            SELECT id, url, status, result
            FROM airdrops
            WHERE chat_id = %s AND id = %s
            """,
            (chat_id, task_id)
        )

        row = cur.fetchone()
        cur.close()

        return row

    finally:
        conn.close()


def update_task(task_id, status, result):
    conn = get_db()

    try:
        cur = conn.cursor()

        cur.execute(
            """
            UPDATE airdrops
            SET status = %s, result = %s
            WHERE id = %s
            """,
            (status, result, task_id)
        )

        conn.commit()
        cur.close()

    finally:
        conn.close()


# =========================
# VALIDASI WEBSITE
# =========================

def valid_public_url(url):
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.hostname:
            return False

        if parsed.username or parsed.password:
            return False

        hostname = parsed.hostname

        if hostname.lower() == "localhost":
            return False

        addresses = socket.getaddrinfo(
            hostname,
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
# MENGAMBIL DATA WEBSITE
# =========================

def safe_fetch(url):
    current = url

    for _ in range(4):

        if not valid_public_url(current):
            raise ValueError(
                "Alamat website tidak aman atau tidak valid."
            )

        response = requests.get(
            current,
            headers={
                "User-Agent": "Mozilla/5.0 AirdropChecker/2.0"
            },
            timeout=(10, 20),
            stream=True,
            allow_redirects=False
        )

        try:

            if response.status_code in (301, 302, 303, 307, 308):

                location = response.headers.get("Location")

                if not location:
                    raise ValueError(
                        "Pengalihan website tidak ditemukan."
                    )

                current = urljoin(current, location)
                continue

            if response.status_code >= 400:
                raise ValueError(
                    f"Website memberikan status HTTP "
                    f"{response.status_code}."
                )

            data = bytearray()

            for chunk in response.iter_content(
                chunk_size=8192
            ):

                if not chunk:
                    continue

                data.extend(chunk)

                if len(data) > 2_000_000:
                    raise ValueError(
                        "Ukuran halaman terlalu besar."
                    )

            # Kembalikan bytes yang sudah dibaca.
            # Jangan membaca response.apparent_encoding
            # setelah stream dikonsumsi.

            return bytes(data), current

        finally:
            response.close()

    raise ValueError(
        "Terlalu banyak pengalihan website."
    )


# =========================
# ANALISIS AIRDROP
# =========================

def analyze_airdrop(url):

    html_data, final_url = safe_fetch(url)

    soup = BeautifulSoup(
        html_data,
        "html.parser"
    )

    for element in soup(
        ["script", "style", "noscript"]
    ):
        element.decompose()

    title = (
        soup.title.get_text(" ", strip=True)
        if soup.title
        else "Tidak diketahui"
    )

    description_tag = soup.find(
        "meta",
        attrs={
            "name": re.compile(
                "^description$",
                re.I
            )
        }
    )

    description = ""

    if description_tag:
        description = description_tag.get(
            "content", ""
        )

    text_content = soup.get_text(
        " ",
        strip=True
    )

    content = (
        title + " " +
        description + " " +
        text_content
    ).lower()

    keywords = [
        "airdrop",
        "claim",
        "token",
        "reward",
        "points",
        "quest",
        "campaign",
        "wallet",
        "referral",
        "testnet"
    ]

    found = [
        word
        for word in keywords
        if word in content
    ]

    warning_words = [
        "deposit",
        "pay now",
        "purchase ticket",
        "buy ticket",
        "gambling",
        "lottery",
        "seed phrase",
        "private key"
    ]

    warnings = [
        word
        for word in warning_words
        if word in content
    ]

    result = (
        f"Judul: {title}\n"
        f"URL akhir: {final_url}\n"
        f"Kata kunci ditemukan: "
        f"{', '.join(found) if found else 'Tidak ada'}\n"
        f"Indikasi risiko: "
        f"{', '.join(warnings) if warnings else 'Tidak terdeteksi dari teks halaman'}\n\n"
        "Catatan: Ini pemeriksaan awal berdasarkan "
        "teks website, bukan jaminan keamanan "
        "atau keaslian airdrop."
    )

    if warnings:
        status = "Perlu pemeriksaan manual"

    elif found:
        status = "Indikasi airdrop ditemukan"

    else:
        status = "Belum teridentifikasi"

    return status, result


# =========================
# PERINTAH START
# =========================

@bot.message_handler(commands=["start"])
def start(message):

    bot.reply_to(
        message,
        "🤖 Surya Airdrop Agent aktif.\n\n"
        "Kirim link airdrop untuk disimpan "
        "dan diperiksa.\n\n"
        "Perintah:\n"
        "/start - Memulai bot\n"
        "/status - Melihat status bot\n"
        "/queue - Melihat daftar link\n"
        "/check ID - Memeriksa link berdasarkan ID\n\n"
        "Bot melakukan pemeriksaan awal website. "
        "Bot tidak akan meminta seed phrase, "
        "private key, atau OTP."
    )


# =========================
# STATUS BOT
# =========================

@bot.message_handler(commands=["status"])
def status(message):

    try:
        conn = get_db()
        conn.close()

        bot.reply_to(
            message,
            "🟢 Surya Airdrop Agent berjalan.\n"
            "Database: Terhubung."
        )

    except Exception as error:

        bot.reply_to(
            message,
            f"🔴 Database bermasalah: {error}"
        )


# =========================
# DAFTAR LINK
# =========================

@bot.message_handler(commands=["queue"])
def queue(message):

    try:

        tasks = get_tasks(message.chat.id)

        if not tasks:
            bot.reply_to(
                message,
                "Belum ada link airdrop."
            )
            return

        output = "📋 Daftar link airdrop:\n\n"

        for task_id, url, task_status in tasks:

            output += (
                f"#{task_id}\n"
                f"Link: {url}\n"
                f"Status: {task_status}\n\n"
            )

        bot.reply_to(
            message,
            output
        )

    except Exception as error:

        bot.reply_to(
            message,
            f"Terjadi kesalahan: {error}"
        )


# =========================
# PEMERIKSAAN LINK
# =========================

@bot.message_handler(commands=["check"])
def check(message):

    parts = message.text.split()

    if len(parts) != 2 or not parts[1].isdigit():

        bot.reply_to(
            message,
            "Gunakan format: /check ID"
        )
        return

    task_id = int(parts[1])

    try:

        task = get_task(
            message.chat.id,
            task_id
        )

        if not task:

            bot.reply_to(
                message,
                "ID link tidak ditemukan."
            )
            return

        bot.reply_to(
            message,
            "🔎 Sedang memeriksa website..."
        )

        try:

            task_status, result = analyze_airdrop(
                task[1]
            )

            update_task(
                task_id,
                task_status,
                result
            )

            bot.send_message(
                message.chat.id,
                f"📊 HASIL PEMERIKSAAN #{task_id}\n\n"
                f"Status: {task_status}\n\n"
                f"{result}"
            )

        except Exception as error:

            update_task(
                task_id,
                "Gagal diperiksa",
                str(error)
            )

            bot.send_message(
                message.chat.id,
                f"❌ Pemeriksaan gagal:\n{error}"
            )

    except Exception as error:

        bot.reply_to(
            message,
            f"Terjadi kesalahan: {error}"
        )


# =========================
# MENERIMA LINK OTOMATIS
# =========================

@bot.message_handler(
    func=lambda message: True,
    content_types=["text"]
)
def receive_link(message):

    text = message.text.strip()

    match = re.search(
        r"https?://\S+",
        text
    )

    if not match:

        bot.reply_to(
            message,
            "Kirim link website airdrop "
            "yang ingin diperiksa."
        )
        return

    url = match.group(0).rstrip(
        ".,!?)]}"
    )

    try:

        task_id = save_link(
            message.chat.id,
            url
        )

        bot.reply_to(
            message,
            f"✅ Link berhasil disimpan.\n\n"
            f"ID: #{task_id}\n"
            f"Link: {url}\n"
            f"Status: Menunggu pemeriksaan\n\n"
            f"Ketik /check {task_id} "
            f"untuk memeriksanya."
        )

    except Exception as error:

        bot.reply_to(
            message,
            f"Gagal menyimpan link: {error}"
        )


# =========================
# MENJALANKAN BOT
# =========================

if __name__ == "__main__":

    init_db()

    print(
        "Surya Airdrop Agent berjalan..."
    )

    while True:

        try:

            bot.infinity_polling(
                timeout=30,
                long_polling_timeout=30
            )

        except Exception as error:

            print(
                "Bot error:",
                error
            )

            time.sleep(5)
            
