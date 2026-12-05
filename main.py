
import os
import re
import requests
import telebot

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN belum diatur!")

bot = telebot.TeleBot(TOKEN)

AI_URL = "https://text.pollinations.ai/openai"
CG_URL = "https://api.coingecko.com/api/v3"

COINS = {
    "btc": ("bitcoin", "BTCUSDT"),
    "bitcoin": ("bitcoin", "BTCUSDT"),
    "eth": ("ethereum", "ETHUSDT"),
    "ethereum": ("ethereum", "ETHUSDT"),
    "sol": ("solana", "SOLUSDT"),
    "solana": ("solana", "SOLUSDT"),
    "bnb": ("binancecoin", "BNBUSDT"),
    "xrp": ("ripple", "XRPUSDT"),
    "doge": ("dogecoin", "DOGEUSDT"),
    "ada": ("cardano", "ADAUSDT"),
    "trx": ("tron", "TRXUSDT"),
    "ton": ("the-open-network", "TONUSDT"),
    "link": ("chainlink", "LINKUSDT"),
    "avax": ("avalanche-2", "AVAXUSDT"),
    "sui": ("sui", "SUIUSDT"),
    "dot": ("polkadot", "DOTUSDT"),
    "ltc": ("litecoin", "LTCUSDT")
}

history = {}

SYSTEM_PROMPT = """
Kamu adalah Sagentdrop V10, AI pribadi Surya.

Kepribadian:
- Independen, kritis, santai dan cerdas.
- Gunakan bahasa Indonesia sehari-hari.
- Berbicara seperti teman, bukan customer service.

Gaya jawaban:
- Singkat, padat dan langsung ke inti.
- Maksimal 1-3 paragraf pendek.
- Hindari penjelasan bertele-tele.
- Jangan membuat daftar panjang tanpa alasan.
- Detail tambahan hanya jika diminta.

Analisis airdrop:
- Periksa legitimasi proyek.
- Nilai potensi scam dan risiko.
- Jelaskan tugas dan potensi reward.
- Bedakan fakta dan dugaan.
- Jangan mengarang hasil pemeriksaan.
- Kesimpulan: Layak, Berisiko atau Hindari.

Analisis crypto:
- Gunakan data aktual jika tersedia.
- Berikan alasan dan risiko secara singkat.
- Jangan menjanjikan keuntungan.

Keamanan:
- Jangan meminta seed phrase, private key atau OTP.
- Jangan menjanjikan keuntungan.
- Pengguna mengerjakan airdrop secara manual.

Jadilah asisten pribadi yang kritis dan tidak cerewet.
"""

def get_price(coin):

    coin_id, symbol = COINS[coin]

    response = requests.get(
        f"{CG_URL}/simple/price",
        params={
            "ids": coin_id,
            "vs_currencies": "usd,idr",
            "include_24hr_change": "true"
        },
        timeout=20
    )

    response.raise_for_status()
    data = response.json()

    if coin_id not in data:
        return "Data harga belum tersedia."

    info = data[coin_id]

    usd = info.get("usd")
    idr = info.get("idr")
    change = info.get("usd_24h_change")

    if usd is None:
        return "Harga belum tersedia."

    chart = (
        "https://www.tradingview.com/chart/"
        f"?symbol=BINANCE%3A{symbol}"
    )

    change_text = (
        f"{change:+.2f}%"
        if change is not None else "Tidak tersedia"
    )

    return (
        f"📊 {symbol}\n\n"
        f"💰 USD: ${usd:,.4f}\n"
        f"💵 IDR: Rp{idr:,.0f}\n"
        f"📈 Perubahan 24H: {change_text}\n\n"
        f"📉 Grafik TradingView:\n{chart}\n\n"
        f"Sumber harga: CoinGecko"
    )


def ask_ai(user_id, question):

    if user_id not in history:
        history[user_id] = []

    history[user_id].append({
        "role": "user",
        "content": question
    })

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT}
    ] + history[user_id][-12:]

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
        answer = response.json()["choices"][0]["message"]["content"]

        history[user_id].append({
            "role": "assistant",
            "content": answer
        })

        return answer

    except Exception:
        return "AI sedang tidak tersedia. Coba lagi nanti."


@bot.message_handler(commands=["start"])
def start(message):

    bot.reply_to(
        message,
        "🤖 Sagentdrop V10 AKTIF\n\n"
        "AI Assistant\n"
        "Analisis Airdrop\n"
        "Deteksi Scam\n"
        "Crypto Market\n"
        "TradingView Chart\n\n"
        "/price btc\n"
        "/price eth\n"
        "/price sol\n"
        "/reset\n"
        "/about"
    )


@bot.message_handler(commands=["price"])
def price_command(message):

    args = message.text.split()
    coin = args[1].lower() if len(args) > 1 else "btc"

    if coin not in COINS:
        bot.reply_to(message, "Koin belum tersedia.")
        return

    bot.send_chat_action(message.chat.id, "typing")

    try:
        bot.reply_to(message, get_price(coin))
    except Exception:
        bot.reply_to(
            message,
            "Gagal mengambil harga. API sedang sibuk atau tidak dapat diakses."
        )


@bot.message_handler(commands=["reset"])
def reset(message):

    history[message.from_user.id] = []
    bot.reply_to(message, "Riwayat percakapan direset.")


@bot.message_handler(commands=["about"])
def about(message):

    bot.reply_to(
        message,
        "Sagentdrop V10\n"
        "AI: Free endpoint\n"
        "Harga: CoinGecko\n"
        "Grafik: TradingView\n"
        "Mode: Independent"
    )


@bot.message_handler(func=lambda message: True)
def chat(message):

    if not message.text:
        return

    question = message.text.strip()

    match = re.search(
        r"(?:harga|price)\s+(btc|bitcoin|eth|ethereum|sol|solana|bnb|xrp|doge|ada|trx|ton|link|avax|sui|dot|ltc)\b",
        question.lower()
    )

    if match:
        coin = match.group(1)

        bot.send_chat_action(message.chat.id, "typing")

        try:
            bot.reply_to(message, get_price(coin))
        except Exception:
            bot.reply_to(
                message,
                "Gagal mengambil harga. Coba beberapa saat lagi."
            )

        return

    bot.send_chat_action(message.chat.id, "typing")

    answer = ask_ai(
        message.from_user.id,
        question
    )

    for i in range(0, len(answer), 4000):
        bot.send_message(
            message.chat.id,
            answer[i:i + 4000]
        )


print("Sagentdrop V10 running...")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
)
