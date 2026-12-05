
import os
import re
import requests
import telebot

# =========================
# CONFIGURATION
# =========================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN belum diatur!")

bot = telebot.TeleBot(TOKEN)

AI_URL = "https://text.pollinations.ai/openai"
BINANCE_URL = "https://api.binance.com/api/v3"

# =========================
# COIN LIST
# =========================

COINS = {
    "btc": "BTCUSDT",
    "bitcoin": "BTCUSDT",
    "eth": "ETHUSDT",
    "ethereum": "ETHUSDT",
    "sol": "SOLUSDT",
    "solana": "SOLUSDT",
    "bnb": "BNBUSDT",
    "xrp": "XRPUSDT",
    "doge": "DOGEUSDT",
    "ada": "ADAUSDT",
    "trx": "TRXUSDT",
    "ton": "TONUSDT",
    "link": "LINKUSDT",
    "avax": "AVAXUSDT",
    "sui": "SUIUSDT",
    "dot": "DOTUSDT",
    "ltc": "LTCUSDT"
}

# =========================
# AI PERSONALITY
# =========================

SYSTEM_PROMPT = """
Kamu adalah Sagentdrop V10, AI pribadi Surya.

KEPRIBADIAN:
- Independen, kritis, santai, dan cerdas.
- Berbicara natural seperti teman.
- Gunakan bahasa Indonesia sehari-hari.
- Berani berbeda pendapat.
- Jangan terlalu formal atau kaku.

GAYA JAWABAN:
- Jawab singkat dan langsung ke inti.
- Maksimal 1-3 paragraf pendek.
- Hindari penjelasan bertele-tele.
- Jangan mengulang pertanyaan.
- Hindari terlalu banyak heading.
- Jangan membuat daftar panjang tanpa alasan.
- Detail tambahan hanya jika diminta.

ANALISIS AIRDROP:
- Periksa legitimasi proyek.
- Nilai potensi scam.
- Jelaskan tugas yang perlu dilakukan.
- Nilai potensi reward secara realistis.
- Perhatikan biaya dan risiko.
- Bedakan fakta, dugaan, dan informasi yang belum diketahui.
- Jangan mengarang hasil pemeriksaan.
- Berikan kesimpulan: Layak, Berisiko, atau Hindari.

ANALISIS CRYPTO:
- Gunakan data aktual jika tersedia.
- Analisis berdasarkan informasi yang tersedia.
- Berikan alasan dan risiko secara singkat.
- Jangan menjanjikan keuntungan.

KEAMANAN:
- Jangan meminta seed phrase, private key, atau OTP.
- Jangan menyuruh pengguna mengirim dana untuk klaim reward.
- Pengguna mengerjakan aktivitas airdrop secara manual.

PRIORITAS:
Jadilah asisten pribadi yang cerdas, bukan artikel,
jurnal, laporan panjang, atau customer service.
"""

# =========================
# CONVERSATION MEMORY
# =========================

history = {}

MAX_HISTORY = 12

# =========================
# BINANCE LIVE PRICE
# =========================

def get_price(symbol):

    url = f"{BINANCE_URL}/ticker/24hr"

    response = requests.get(
        url,
        params={"symbol": symbol},
        timeout=20
    )

    response.raise_for_status()

    data = response.json()

    price = float(data["lastPrice"])
    change = float(data["priceChangePercent"])
    high = float(data["highPrice"])
    low = float(data["lowPrice"])

    chart = (
        "https://www.tradingview.com/chart/"
        f"?symbol=BINANCE%3A{symbol}"
    )

    return (
        f"📊 {symbol}\n\n"
        f"💰 Harga: ${price:,.6f}\n"
        f"📈 Perubahan 24H: {change:+.2f}%\n"
        f"🔺 High: ${high:,.6f}\n"
        f"🔻 Low: ${low:,.6f}\n\n"
        f"📉 TradingView:\n{chart}\n\n"
        f"Sumber data: Binance"
    )


def get_market():

    coins = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]

    results = ["📊 CRYPTO MARKET\n"]

    for coin in coins:

        try:

            response = requests.get(
                f"{BINANCE_URL}/ticker/price",
                params={"symbol": coin},
                timeout=15
            )

            response.raise_for_status()

            data = response.json()

            price = float(data["price"])

            results.append(
                f"{coin}: ${price:,.6f}"
            )

        except Exception:
            results.append(
                f"{coin}: Data tidak tersedia"
            )

    return "\n".join(results)


# =========================
# AI ENGINE
# =========================

def ask_ai(user_id, question):

    if user_id not in history:
        history[user_id] = []

    history[user_id].append({
        "role": "user",
        "content": question
    })

    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT
        }
    ] + history[user_id][-MAX_HISTORY:]

    try:

        response = requests.post(
            AI_URL,
            json={
                "model": "openai",
                "messages": messages,
                "temperature": 0.7
            },
            timeout=90
        )

        response.raise_for_status()

        data = response.json()

        answer = data["choices"][0]["message"]["content"]

        history[user_id].append({
            "role": "assistant",
            "content": answer
        })

        return answer

    except Exception as error:

        return (
            "AI sedang mengalami gangguan. "
            "Coba beberapa saat lagi.\n"
            f"Error: {str(error)[:150]}"
        )


# =========================
# START COMMAND
# =========================

@bot.message_handler(commands=["start"])
def start(message):

    bot.reply_to(
        message,
        "🤖 Sagentdrop V10 AKTIF\n\n"
        "AI pribadi Surya siap membantu.\n\n"
        "Fitur:\n"
        "• AI Assistant\n"
        "• Analisis Airdrop\n"
        "• Deteksi Scam\n"
        "• Riset Crypto\n"
        "• Live Market\n"
        "• TradingView Chart\n\n"
        "Perintah:\n"
        "/price btc\n"
        "/price eth\n"
        "/price sol\n"
        "/market\n"
        "/reset\n"
        "/about\n\n"
        "Kirim pesan untuk memulai."
    )


# =========================
# PRICE COMMAND
# =========================

@bot.message_handler(commands=["price"])
def price_command(message):

    args = message.text.split()

    coin = (
        args[1].lower()
        if len(args) > 1
        else "btc"
    )

    symbol = COINS.get(coin)

    if not symbol:

        bot.reply_to(
            message,
            "Koin belum tersedia."
        )

        return

    bot.send_chat_action(
        message.chat.id,
        "typing"
    )

    try:

        result = get_price(symbol)

        bot.reply_to(
            message,
            result
        )

    except Exception as error:

        bot.reply_to(
            message,
            f"Gagal mengambil harga: {str(error)[:150]}"
        )


# =========================
# MARKET COMMAND
# =========================

@bot.message_handler(commands=["market"])
def market_command(message):

    bot.send_chat_action(
        message.chat.id,
        "typing"
    )

    bot.reply_to(
        message,
        get_market()
    )


# =========================
# RESET COMMAND
# =========================

@bot.message_handler(commands=["reset"])
def reset(message):

    history[message.from_user.id] = []

    bot.reply_to(
        message,
        "Riwayat percakapan berhasil direset."
    )


# =========================
# ABOUT COMMAND
# =========================

@bot.message_handler(commands=["about"])
def about(message):

    bot.reply_to(
        message,
        "Sagentdrop V10\n\n"
        "AI: Free endpoint\n"
        "Market: Binance Public API\n"
        "Chart: TradingView\n"
        "Mode: Independent\n"
        "Focus: Crypto & Airdrop"
    )


# =========================
# MAIN CHAT
# =========================

@bot.message_handler(
    func=lambda message: True
)
def chat(message):

    if not message.text:
        return

    question = message.text.strip()

    user_id = message.from_user.id

    # Detect price questions
    match = re.search(
        r"(?:harga|price)\s+"
        r"(btc|bitcoin|eth|ethereum|sol|solana|bnb|xrp|doge|ada|trx|ton|link|avax|sui|dot|ltc)\b",
        question.lower()
    )

    if match:

        coin = match.group(1)
        symbol = COINS[coin]

        bot.send_chat_action(
            message.chat.id,
            "typing"
        )

        try:

            bot.reply_to(
                message,
                get_price(symbol)
            )

        except Exception as error:

            bot.reply_to(
                message,
                f"Gagal mengambil harga: {str(error)[:150]}"
            )

        return

    # Normal AI conversation

    bot.send_chat_action(
        message.chat.id,
        "typing"
    )

    answer = ask_ai(
        user_id,
        question
    )

    for i in range(0, len(answer), 4000):

        bot.send_message(
            message.chat.id,
            answer[i:i + 4000]
        )


# =========================
# RUN BOT
# =========================

print("Sagentdrop V10 is running...")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
    )
