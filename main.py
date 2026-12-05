
import os
import re
import requests
import telebot
from urllib.parse import quote

# ==============================
# CONFIGURATION
# ==============================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN belum diatur!")

bot = telebot.TeleBot(TOKEN)

AI_URL = "https://text.pollinations.ai/openai"
CG_URL = "https://api.coingecko.com/api/v3"
GOLD_URL = "https://api.gold-api.com/price/XAU"
FX_URL = "https://open.er-api.com/v6/latest/USD"

session = requests.Session()
session.headers.update({
    "User-Agent": "Sagentdrop-V11/1.0"
})

history = {}

# ==============================
# COIN ALIASES
# ==============================

COINS = {
    "btc": "bitcoin",
    "bitcoin": "bitcoin",
    "xbt": "bitcoin",

    "eth": "ethereum",
    "ethereum": "ethereum",

    "sol": "solana",
    "solana": "solana",

    "bnb": "binancecoin",
    "binance coin": "binancecoin",

    "xrp": "ripple",
    "ripple": "ripple",

    "doge": "dogecoin",
    "dogecoin": "dogecoin",

    "ada": "cardano",
    "cardano": "cardano",

    "trx": "tron",
    "tron": "tron",

    "ton": "the-open-network",

    "link": "chainlink",
    "chainlink": "chainlink",

    "avax": "avalanche-2",
    "avalanche": "avalanche-2",

    "sui": "sui",
    "dot": "polkadot",
    "polkadot": "polkadot",

    "ltc": "litecoin",
    "litecoin": "litecoin",

    "shib": "shiba-inu",
    "shiba": "shiba-inu",

    "pepe": "pepe",
    "uni": "uniswap",
    "uniswap": "uniswap",

    "near": "near",
    "apt": "aptos",
    "aptos": "aptos",

    "arb": "arbitrum",
    "arbitrum": "arbitrum",

    "op": "optimism",
    "optimism": "optimism",

    "atom": "cosmos",
    "cosmos": "cosmos",

    "fil": "filecoin",
    "filecoin": "filecoin",

    "bch": "bitcoin-cash",
    "bitcoin cash": "bitcoin-cash",

    "etc": "ethereum-classic",
    "ethereum classic": "ethereum-classic",

    "xlm": "stellar",
    "stellar": "stellar",

    "hbar": "hedera-hashgraph",
    "icp": "internet-computer",
    "aave": "aave",
    "render": "render-token",
    "inj": "injective-protocol",
    "kas": "kaspa",
    "tao": "bittensor",
    "wif": "dogwifcoin"
}

GOLD_ALIASES = [
    "xauusd",
    "xau",
    "gold",
    "emas",
    "emas dunia"
]

SYSTEM_PROMPT = """
Kamu adalah Sagentdrop V11, AI pribadi Surya.

KEPRIBADIAN:
- Independen, kritis, santai dan cerdas.
- Gunakan bahasa Indonesia sehari-hari.
- Berbicara seperti teman.
- Tidak terlalu formal atau kaku.

GAYA JAWABAN:
- Singkat, padat dan langsung ke inti.
- Maksimal 1-3 paragraf pendek.
- Hindari penjelasan bertele-tele.
- Detail tambahan hanya jika diminta.

ANALISIS AIRDROP:
- Periksa legitimasi proyek.
- Nilai potensi scam dan risiko.
- Jelaskan tugas dan potensi reward.
- Bedakan fakta dan dugaan.
- Jangan mengarang hasil pemeriksaan.
- Kesimpulan: Layak, Berisiko atau Hindari.

ANALISIS CRYPTO:
- Gunakan data aktual jika tersedia.
- Berikan alasan dan risiko secara singkat.
- Jangan menjanjikan keuntungan.
- Jangan mengarang harga pasar.

KEAMANAN:
- Jangan meminta seed phrase.
- Jangan meminta private key atau OTP.
- Jangan menjanjikan keuntungan.
- Pengguna mengerjakan airdrop secara manual.

Jadilah asisten pribadi yang kritis dan independen.
"""

# ==============================
# HELPER
# ==============================

def money(value):
    if value is None:
        return "Tidak tersedia"

    if value == 0:
        return "0"

    if abs(value) < 0.0001:
        return f"{value:.10f}"

    if abs(value) < 1:
        return f"{value:.6f}"

    if abs(value) < 1000:
        return f"{value:,.4f}"

    return f"{value:,.2f}"


def get_exchange_rate():
    try:
        response = session.get(FX_URL, timeout=15)
        response.raise_for_status()

        data = response.json()
        return data.get("rates", {}).get("IDR")

    except Exception:
        return None


# ==============================
# COINGECKO SEARCH
# ==============================

def resolve_coin(query):

    query = query.strip().lower()

    coin_id = COINS.get(query)

    if coin_id:
        return coin_id

    response = session.get(
        f"{CG_URL}/search",
        params={"query": query},
        timeout=20
    )

    response.raise_for_status()

    results = response.json().get("coins", [])

    if not results:
        return None

    for coin in results:

        if coin.get("symbol", "").lower() == query:
            return coin["id"]

        if coin.get("name", "").lower() == query:
            return coin["id"]

    return results[0]["id"]


# ==============================
# CRYPTO PRICE
# ==============================

def get_crypto_price(query):

    coin_id = resolve_coin(query)

    if not coin_id:
        return "Koin tidak ditemukan di CoinGecko."

    response = session.get(
        f"{CG_URL}/simple/price",
        params={
            "ids": coin_id,
            "vs_currencies": "usd,idr",
            "include_24hr_change": "true",
            "include_24hr_vol": "true",
            "include_24hr_high_low": "true"
        },
        timeout=25
    )

    response.raise_for_status()

    data = response.json()

    if coin_id not in data:
        return "Data harga koin belum tersedia."

    info = data[coin_id]

    usd = info.get("usd")
    idr = info.get("idr")
    change = info.get("usd_24h_change")
    high = info.get("usd_24h_high")
    low = info.get("usd_24h_low")
    volume = info.get("usd_24h_vol")

    if usd is None:
        return "Harga belum tersedia."

    symbol = query.upper()

    if coin_id == "bitcoin":
        symbol = "BTC"
    elif coin_id == "ethereum":
        symbol = "ETH"
    elif coin_id == "solana":
        symbol = "SOL"

    if change is None:
        change_text = "Tidak tersedia"
    else:
        change_text = f"{change:+.2f}%"

    if idr is not None:
        idr_text = f"Rp{idr:,.0f}"
    else:
        idr_text = "Tidak tersedia"

    chart_symbol = re.sub(
        r"[^A-Z0-9]",
        "",
        symbol
    )

    chart = (
        "https://www.tradingview.com/chart/"
        f"?symbol=BINANCE%3A{chart_symbol}USDT"
    )

    return (
        f"📊 {symbol} / USDT\n\n"
        f"💰 USD: ${money(usd)}\n"
        f"💵 IDR: {idr_text}\n"
        f"📈 Perubahan 24H: {change_text}\n"
        f"🔺 High 24H: ${money(high)}\n"
        f"🔻 Low 24H: ${money(low)}\n"
        f"📊 Volume 24H: ${money(volume)}\n\n"
        f"📉 Grafik TradingView:\n{chart}\n\n"
        f"🛰 Sumber: CoinGecko"
    )


# ==============================
# GOLD PRICE XAUUSD
# ==============================

def get_gold_price():

    response = session.get(
        GOLD_URL,
        timeout=20
    )

    response.raise_for_status()

    data = response.json()

    usd = data.get("price")

    if usd is None:
        raise ValueError("Harga emas tidak ditemukan.")

    rate = get_exchange_rate()

    if rate is not None:
        idr = usd * rate
        idr_text = f"Rp{idr:,.0f}"
        rate_text = f"Rp{rate:,.2f}"
    else:
        idr_text = "Tidak tersedia"
        rate_text = "Tidak tersedia"

    chart = (
        "https://www.tradingview.com/chart/"
        "?symbol=OANDA%3AXAUUSD"
    )

    return (
        "🥇 XAUUSD / GOLD\n\n"
        f"💰 USD: ${usd:,.2f}\n"
        f"💵 IDR: {idr_text}\n"
        "⚖️ Satuan: 1 Troy Ounce\n"
        f"💱 Kurs USD/IDR: {rate_text}\n\n"
        f"📉 Grafik TradingView:\n{chart}\n\n"
        "🛰 Sumber: Gold API"
    )


# ==============================
# PRICE DETECTOR
# ==============================

def detect_price_request(question):

    text = question.lower().strip()

    # Deteksi emas

    for alias in GOLD_ALIASES:

        pattern = (
            r"(?<![a-z0-9])"
            + re.escape(alias)
            + r"(?![a-z0-9])"
        )

        if re.search(pattern, text):
            return "gold"

    # Deteksi cryptocurrency

    aliases = sorted(
        COINS.keys(),
        key=len,
        reverse=True
    )

    for alias in aliases:

        pattern = (
            r"(?<![a-z0-9])"
            + re.escape(alias)
            + r"(?![a-z0-9])"
        )

        if re.search(pattern, text):

            price_words = [
                "harga",
                "price",
                "berapa",
                "sekarang",
                "kalo",
                "kalau",
                "cek",
                "berapa",
                "nilai",
                "market"
            ]

            if any(word in text for word in price_words):
                return alias

    return None


# ==============================
# AI CHAT
# ==============================

def ask_ai(user_id, question):

    if user_id not in history:
        history[user_id] = []

    history[user_id].append({
        "role": "user",
        "content": question
    })

    history[user_id] = history[user_id][-20:]

    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT
        }
    ] + history[user_id]

    try:

        response = session.post(
            AI_URL,
            json={
                "model": "openai",
                "messages": messages,
                "temperature": 0.7
            },
            timeout=90
        )

        response.raise_for_status()

        result = response.json()

        answer = (
            result["choices"][0]["message"]["content"]
        )

        if not answer:
            raise ValueError("Jawaban AI kosong.")

        history[user_id].append({
            "role": "assistant",
            "content": answer
        })

        return answer

    except Exception:
        return (
            "AI sedang tidak tersedia. "
            "Fitur harga crypto dan emas tetap bisa digunakan."
        )


# ==============================
# SEND PRICE
# ==============================

def send_price(message, query):

    bot.send_chat_action(
        message.chat.id,
        "typing"
    )

    try:

        if query == "gold":
            result = get_gold_price()
        else:
            result = get_crypto_price(query)

        bot.reply_to(message, result)

    except Exception:
        bot.reply_to(
            message,
            "Gagal mengambil harga. "
            "Sumber data sedang bermasalah, coba lagi nanti."
        )


# ==============================
# START
# ==============================

@bot.message_handler(commands=["start"])
def start(message):

    bot.reply_to(
        message,
        "🤖 SAGENTDROP V11 AKTIF\n\n"

        "🥇 GOLD MARKET\n"
        "XAUUSD / EMAS\n\n"

        "₿ CRYPTO MARKET\n"
        "BTC, ETH, SOL, BNB dan semua koin CoinGecko\n\n"

        "🧠 AI ASSISTANT\n"
        "Analisis Crypto\n"
        "Analisis Airdrop\n"
        "Deteksi Scam\n"
        "Teman Diskusi\n\n"

        "📌 PERINTAH:\n"
        "/price btc\n"
        "/price xau\n"
        "/price sol\n"
        "/price pepe\n"
        "/reset\n"
        "/about\n\n"

        "Kamu juga bisa bertanya langsung:\n"
        "Berapa harga BTC sekarang?\n"
        "Kalo emas?\n"
        "Harga Solana?"
    )


# ==============================
# PRICE COMMAND
# ==============================

@bot.message_handler(commands=["price"])
def price_command(message):

    args = message.text.split(maxsplit=1)

    query = args[1].strip().lower() if len(args) > 1 else "btc"

    if query in GOLD_ALIASES:
        send_price(message, "gold")
    else:
        send_price(message, query)


# ==============================
# RESET
# ==============================

@bot.message_handler(commands=["reset"])
def reset(message):

    history[message.from_user.id] = []

    bot.reply_to(
        message,
        "Riwayat percakapan berhasil direset."
    )


# ==============================
# ABOUT
# ==============================

@bot.message_handler(commands=["about"])
def about(message):

    bot.reply_to(
        message,
        "🤖 SAGENTDROP V11\n\n"
        "AI: Pollinations\n"
        "Crypto: CoinGecko\n"
        "Gold: Gold API\n"
        "USD/IDR: ExchangeRate API\n"
        "Chart: TradingView\n\n"
        "Mode: Independent\n"
        "Market: Crypto + Gold\n"
        "Status: Active"
    )


# ==============================
# MAIN CHAT
# ==============================

@bot.message_handler(
    content_types=["text"],
    func=lambda message: True
)
def chat(message):

    if not message.text:
        return

    question = message.text.strip()

    if not question:
        return

    query = detect_price_request(question)

    if query:
        send_price(message, query)
        return

    bot.send_chat_action(
        message.chat.id,
        "typing"
    )

    answer = ask_ai(
        message.from_user.id,
        question
    )

    for i in range(0, len(answer), 4000):

        bot.send_message(
            message.chat.id,
            answer[i:i + 4000]
        )


# ==============================
# RUN BOT
# ==============================

print("Sagentdrop V11 running...")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
    )
    
