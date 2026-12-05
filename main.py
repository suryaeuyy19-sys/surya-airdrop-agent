
import os
import re
import html
import time
import requests
import telebot
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# ==================================================
# SAGENTDROP V12
# CRYPTO + GOLD + TECHNICAL + FUNDAMENTAL + AI
# ==================================================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN belum diatur!")

bot = telebot.TeleBot(TOKEN)

CG = "https://api.coingecko.com/api/v3"
BINANCE = "https://api.binance.com/api/v3"
AI_URL = "https://text.pollinations.ai/openai"
GOLD_URL = "https://api.gold-api.com/price/XAU"
FX_URL = "https://open.er-api.com/v6/latest/USD"

S = requests.Session()
S.headers.update({"User-Agent": "Sagentdrop-V12/1.0"})

history = {}
cache = {}

SYSTEM_PROMPT = """
Kamu adalah Sagentdrop V12, asisten pribadi Surya.

Kepribadian:
Independen, kritis, santai, cerdas dan jujur.
Gunakan bahasa Indonesia sehari-hari.

Tugas:
- Teman diskusi pribadi.
- Analisis cryptocurrency dan emas.
- Analisis teknikal dan fundamental.
- Analisis berita ekonomi.
- Analisis airdrop dan potensi scam.

Trading:
- Jangan mengarang harga atau data.
- Bedakan fakta, asumsi dan prediksi.
- Jangan menjanjikan keuntungan.
- Jangan memaksakan LONG atau SHORT.
- NO TRADE adalah pilihan yang valid.

Airdrop:
- Periksa risiko dan legitimasi.
- Jangan meminta seed phrase, private key atau OTP.
- Pengguna mengerjakan tugas airdrop secara manual.

Jawab singkat, jelas dan tidak kaku.
"""

ALIASES = {
    "btc": "bitcoin",
    "bitcoin": "bitcoin",
    "xbt": "bitcoin",
    "eth": "ethereum",
    "ethereum": "ethereum",
    "sol": "solana",
    "solana": "solana",
    "bnb": "binancecoin",
    "xrp": "ripple",
    "doge": "dogecoin",
    "ada": "cardano",
    "trx": "tron",
    "ton": "the-open-network",
    "link": "chainlink",
    "avax": "avalanche-2",
    "sui": "sui",
    "dot": "polkadot",
    "ltc": "litecoin",
    "shib": "shiba-inu",
    "pepe": "pepe",
    "uni": "uniswap",
    "near": "near",
    "apt": "aptos",
    "arb": "arbitrum",
    "op": "optimism",
    "atom": "cosmos",
    "fil": "filecoin",
    "bch": "bitcoin-cash",
    "etc": "ethereum-classic",
    "xlm": "stellar",
    "hbar": "hedera-hashgraph",
    "icp": "internet-computer",
    "aave": "aave",
    "render": "render-token",
    "inj": "injective-protocol",
    "tao": "bittensor",
    "wif": "dogwifcoin",
    "kas": "kaspa"
}

GOLD_NAMES = {
    "emas", "gold", "xau", "xauusd",
    "xausdt", "xaut", "xauu", "emas dunia"
}

MACRO_TERMS = [
    "CPI", "PPI", "NFP", "FOMC",
    "PCE", "GDP", "JOLTS",
    "JOBLESS CLAIMS", "FED",
    "INFLATION", "INFLASI",
    "INTEREST RATE", "SUKU BUNGA",
    "PAYROLLS", "UNEMPLOYMENT"
]

# ==================================================
# BASIC HELPERS
# ==================================================

def get(url, params=None, timeout=20):
    r = S.get(url, params=params, timeout=timeout)
    r.raise_for_status()
    return r


def fmt(value, digits=2):
    if value is None:
        return "Tidak tersedia"

    if abs(value) < 0.0001 and value != 0:
        return f"{value:.10f}"

    return f"{value:,.{digits}f}"


def get_rate():
    try:
        data = get(FX_URL).json()
        return data.get("rates", {}).get("IDR")
    except Exception:
        return None


def normalize(text):
    return re.sub(r"\s+", " ", text.lower().strip())


# ==================================================
# CRYPTO SEARCH
# ==================================================

def resolve_coin(query):
    q = normalize(query)

    if q in ALIASES:
        return ALIASES[q]

    data = get(
        f"{CG}/search",
        {"query": q}
    ).json()

    coins = data.get("coins", [])

    if not coins:
        return None

    for coin in coins:
        if coin.get("symbol", "").lower() == q:
            return coin["id"]

    for coin in coins:
        if coin.get("name", "").lower() == q:
            return coin["id"]

    return coins[0]["id"]


def coin_data(coin_id):
    data = get(
        f"{CG}/simple/price",
        {
            "ids": coin_id,
            "vs_currencies": "usd,idr",
            "include_24hr_change": "true",
            "include_24hr_vol": "true",
            "include_24hr_high_low": "true"
        }
    ).json()

    return data.get(coin_id)


def crypto_price(query):
    coin_id = resolve_coin(query)

    if not coin_id:
        return "Koin tidak ditemukan."

    info = coin_data(coin_id)

    if not info or info.get("usd") is None:
        return "Harga koin belum tersedia."

    coin = get(
        f"{CG}/coins/{coin_id}",
        {"localization": "false", "tickers": "false",
         "market_data": "false", "community_data": "false",
         "developer_data": "false"}
    ).json()

    symbol = coin.get("symbol", query).upper()
    name = coin.get("name", query)

    usd = info["usd"]
    idr = info.get("idr")
    change = info.get("usd_24h_change")
    high = info.get("usd_24h_high")
    low = info.get("usd_24h_low")
    volume = info.get("usd_24h_vol")

    chart = (
        "https://www.tradingview.com/chart/"
        f"?symbol=BINANCE%3A{symbol}USDT"
    )

    return (
        f"📊 {name} ({symbol})\n\n"
        f"💰 USD: ${fmt(usd, 8)}\n"
        f"💵 IDR: {'Rp'+fmt(idr, 0) if idr is not None else 'Tidak tersedia'}\n"
        f"📈 Perubahan 24H: {fmt(change)}%\n"
        f"🔺 High 24H: ${fmt(high)}\n"
        f"🔻 Low 24H: ${fmt(low)}\n"
        f"📊 Volume 24H: ${fmt(volume)}\n\n"
        f"📉 TradingView:\n{chart}\n\n"
        "Sumber: CoinGecko"
    )


# ==================================================
# GOLD PRICE
# ==================================================

def gold_price():
    data = get(GOLD_URL).json()
    price = data.get("price")

    if price is None:
        raise ValueError("Harga emas tidak tersedia")

    rate = get_rate()

    idr = price * rate if rate else None

    return (
        "🥇 XAUUSD / GOLD\n\n"
        f"💰 USD: ${price:,.2f}\n"
        f"💵 IDR: {'Rp'+fmt(idr, 0) if idr else 'Tidak tersedia'}\n"
        "⚖️ Satuan: Troy Ounce\n"
        f"💱 Kurs USD/IDR: {fmt(rate)}\n\n"
        "📉 TradingView:\n"
        "https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD\n\n"
        "Sumber: Gold API"
    )


# ==================================================
# BINANCE TECHNICAL DATA
# ==================================================

def get_klines(symbol, interval="1h", limit=150):
    data = get(
        f"{BINANCE}/klines",
        {
            "symbol": symbol,
            "interval": interval,
            "limit": limit
        }
    ).json()

    if not isinstance(data, list) or len(data) < 50:
        raise ValueError("Candle tidak cukup")

    return [
        {
            "open": float(x[1]),
            "high": float(x[2]),
            "low": float(x[3]),
            "close": float(x[4]),
            "volume": float(x[5])
        }
        for x in data
    ]


def average(values, period):
    return sum(values[-period:]) / period


def technical_analysis(query):
    coin_id = resolve_coin(query)

    if not coin_id:
        return "Koin tidak ditemukan."

    coin = get(
        f"{CG}/coins/{coin_id}",
        {
            "localization": "false",
            "tickers": "false",
            "market_data": "false",
            "community_data": "false",
            "developer_data": "false"
        }
    ).json()

    symbol = coin.get("symbol", "").upper()
    name = coin.get("name", query)

    pair = symbol + "USDT"

    candles = get_klines(pair)

    closes = [x["close"] for x in candles]
    highs = [x["high"] for x in candles]
    lows = [x["low"] for x in candles]
    volumes = [x["volume"] for x in candles]

    price = closes[-1]
    ema20 = average(closes[-20:], 20)
    ema50 = average(closes[-50:], 50)

    previous = closes[-15]
    momentum = ((price - previous) / previous) * 100

    support = min(lows[-24:])
    resistance = max(highs[-24:])

    avg_volume = average(volumes[-20:], 20)
    volume_ratio = (
        volumes[-1] / avg_volume
        if avg_volume else 0
    )

    score = 0

    if price > ema20:
        score += 1
    else:
        score -= 1

    if ema20 > ema50:
        score += 1
    else:
        score -= 1

    if momentum > 0.5:
        score += 1
    elif momentum < -0.5:
        score -= 1

    if score >= 2:
        bias = "BULLISH"
        decision = "Potensi LONG"
    elif score <= -2:
        bias = "BEARISH"
        decision = "Potensi SHORT"
    else:
        bias = "NETRAL"
        decision = "NO TRADE / TUNGGU KONFIRMASI"

    if volume_ratio < 0.5:
        warning = "Volume relatif rendah."
    else:
        warning = "Perhatikan konfirmasi volume."

    return (
        f"📊 ANALISIS {name} ({symbol}USDT)\n"
        "Timeframe: 1H\n\n"
        f"💰 Harga candle: ${price:,.8f}\n"
        f"EMA 20: ${ema20:,.8f}\n"
        f"EMA 50: ${ema50:,.8f}\n"
        f"Momentum 14 candle: {momentum:+.2f}%\n"
        f"Volume relatif: {volume_ratio:.2f}x\n\n"
        f"🟢 Support: ${support:,.8f}\n"
        f"🔴 Resistance: ${resistance:,.8f}\n\n"
        f"📈 Bias: {bias}\n"
        f"🎯 Skenario: {decision}\n\n"
        f"⚠️ {warning}\n\n"
        "Ini analisis indikator sederhana, bukan sinyal "
        "pasti atau rekomendasi entry."
    )


# ==================================================
# GOLD TECHNICAL DATA - YAHOO FINANCE
# ==================================================

def gold_technical():
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        "XAUUSD=X"
    )

    data = get(
        url,
        {"range": "1mo", "interval": "1h"}
    ).json()

    result = data["chart"]["result"][0]
    closes = [
        x for x in result["indicators"]["quote"][0]["close"]
        if x is not None
    ]

    if len(closes) < 50:
        raise ValueError("Data candle emas tidak cukup")

    price = closes[-1]
    ema20 = average(closes[-20:], 20)
    ema50 = average(closes[-50:], 50)
    momentum = ((price - closes[-15]) / closes[-15]) * 100

    highs = result["indicators"]["quote"][0]["high"]
    lows = result["indicators"]["quote"][0]["low"]

    highs = [x for x in highs[-24:] if x is not None]
    lows = [x for x in lows[-24:] if x is not None]

    score = (
        (1 if price > ema20 else -1)
        + (1 if ema20 > ema50 else -1)
        + (1 if momentum > 0.5 else
           -1 if momentum < -0.5 else 0)
    )

    if score >= 2:
        bias = "BULLISH - POTENSI LONG"
    elif score <= -2:
        bias = "BEARISH - POTENSI SHORT"
    else:
        bias = "NETRAL - NO TRADE"

    return (
        "🥇 XAUUSD TECHNICAL ANALYSIS\n"
        "Timeframe: 1H\n\n"
        f"Harga: ${price:,.2f}\n"
        f"EMA20: ${ema20:,.2f}\n"
        f"EMA50: ${ema50:,.2f}\n"
        f"Momentum: {momentum:+.2f}%\n"
        f"Support: ${min(lows):,.2f}\n"
        f"Resistance: ${max(highs):,.2f}\n\n"
        f"📈 Bias: {bias}\n\n"
        "Indikator sederhana. Tunggu konfirmasi sebelum entry."
    )


# ==================================================
# ECONOMIC NEWS RSS
# ==================================================

RSS_FEEDS = {
    "Federal Reserve":
        "https://www.federalreserve.gov/feeds/press_all.xml",

    "BLS":
        "https://www.bls.gov/feed/news_release/rss.xml",

    "BEA":
        "https://www.bea.gov/news/current-releases",

    "CoinDesk":
        "https://www.coindesk.com/arc/outboundfeeds/rss/"
}


def read_rss(name, url, limit=5):
    try:
        root = ET.fromstring(get(url, timeout=20).content)

        results = []

        for item in root.findall(".//item"):
            title = item.findtext("title", "")
            link = item.findtext("link", "")
            pub = item.findtext("pubDate", "")

            if title and link:
                results.append({
                    "title": title.strip(),
                    "link": link.strip(),
                    "date": pub.strip()
                })

            if len(results) >= limit:
                break

        return results

    except Exception:
        return []


def news_report():
    output = ["📰 BERITA TERBARU\n"]

    for name, url in list(RSS_FEEDS.items()):
        if name == "BEA":
            continue

        articles = read_rss(name, url, 3)

        if not articles:
            continue

        output.append(f"\n📌 {name}")

        for item in articles:
            output.append(
                f"\n• {item['title']}\n{item['link']}"
            )

    if len(output) == 1:
        return "Berita sedang tidak dapat diakses."

    return "\n".join(output)


def macro_report():
    output = [
        "🌎 FUNDAMENTAL & EKONOMI\n",
        "Pantau data berikut:\n",
        "CPI - Inflasi konsumen",
        "PPI - Inflasi produsen",
        "NFP - Tenaga kerja AS",
        "FOMC - Kebijakan The Fed",
        "PCE - Inflasi pilihan Fed",
        "GDP - Pertumbuhan ekonomi",
        "JOLTS - Lowongan kerja",
        "Jobless Claims - Klaim pengangguran",
        "\n📅 KALENDER RESMI:",
        "BLS: https://www.bls.gov/schedule/",
        "Fed: https://www.federalreserve.gov/newsevents/calendar.htm",
        "BEA: https://www.bea.gov/news/schedule",
        "\n📰 BERITA DAN RILIS TERBARU:"
    ]

    for name, url in list(RSS_FEEDS.items()):
        if name == "BEA":
            continue

        articles = read_rss(name, url, 4)

        for item in articles:
            title = item["title"].upper()

            if any(term in title for term in MACRO_TERMS):
                output.append(
                    f"\n• {item['title']}\n{item['link']}"
                )

    return "\n".join(output)


# ==================================================
# AI CHAT
# ==================================================

def ask_ai(user_id, question):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT}
    ]

    messages += history.get(user_id, [])[-10:]

    messages.append({
        "role": "user",
        "content": question
    })

    try:
        response = S.post(
            AI_URL,
            json={
                "model": "openai",
                "messages": messages,
                "temperature": 0.6
            },
            timeout=60
        )

        response.raise_for_status()

        answer = response.json()["choices"][0]["message"]["content"]

        if not answer:
            raise ValueError("Jawaban kosong")

        history.setdefault(user_id, []).extend([
            {"role": "user", "content": question},
            {"role": "assistant", "content": answer}
        ])

        history[user_id] = history[user_id][-20:]

        return answer

    except Exception:
        return (
            "Layanan AI percakapan sedang tidak tersedia. "
            "Fitur harga, berita, dan analisis teknikal "
            "tetap bisa digunakan."
        )


# ==================================================
# PRICE DETECTOR
# ==================================================

def detect_asset(text):
    q = normalize(text)

    for name in GOLD_NAMES:
        if re.search(
            r"(?<![a-z0-9])" + re.escape(name) +
            r"(?![a-z0-9])", q
        ):
            return "gold"

    words = sorted(ALIASES.keys(), key=len, reverse=True)

    for name in words:
        if re.search(
            r"(?<![a-z0-9])" + re.escape(name) +
            r"(?![a-z0-9])", q
        ):
            return name

    return None


def wants_price(text):
    q = normalize(text)

    return any(x in q for x in [
        "harga", "price", "berapa",
        "sekarang", "cek", "nilai",
        "market", "berapa sih"
    ])


def wants_analysis(text):
    q = normalize(text)

    return any(x in q for x in [
        "long", "short", "analisis",
        "analisa", "entry", "buy",
        "sell", "trading", "arah",
        "bagusnya", "bullish", "bearish",
        "support", "resistance"
    ])


# ==================================================
# TELEGRAM HELPERS
# ==================================================

def send_long(chat_id, text):
    for i in range(0, len(text), 4000):
        bot.send_message(chat_id, text[i:i + 4000])


def process_price(message, asset):
    bot.send_chat_action(message.chat.id, "typing")

    try:
        result = (
            gold_price()
            if asset == "gold"
            else crypto_price(asset)
        )

        bot.reply_to(message, result)

    except Exception as e:
        print("PRICE ERROR:", str(e))

        bot.reply_to(
            message,
            "Data harga gagal diambil. "
            "Silakan coba lagi beberapa saat."
        )


def process_analysis(message, asset):
    bot.send_chat_action(message.chat.id, "typing")

    try:
        result = (
            gold_technical()
            if asset == "gold"
            else technical_analysis(asset)
        )

        bot.reply_to(message, result)

    except Exception as e:
        print("ANALYSIS ERROR:", str(e))

        bot.reply_to(
            message,
            "Data candle tidak tersedia untuk aset ini. "
            "Pasangan USDT mungkin tidak tersedia di Binance. "
            "Coba aset lain atau gunakan /price."
        )


# ==================================================
# COMMANDS
# ==================================================

@bot.message_handler(commands=["start"])
def start(message):
    bot.reply_to(
        message,
        "🤖 SAGENTDROP V12 AKTIF\n\n"
        "CRYPTO + GOLD ANALYST\n\n"
        "Fitur:\n"
        "• Harga seluruh koin CoinGecko\n"
        "• XAUUSD\n"
        "• Analisis LONG / SHORT\n"
        "• Technical Analysis\n"
        "• Fundamental Economics\n"
        "• Berita terbaru\n"
        "• Analisis Airdrop\n"
        "• AI Assistant\n\n"
        "PERINTAH:\n"
        "/price btc\n"
        "/price xau\n"
        "/analyze btc\n"
        "/analyze sol\n"
        "/analyze xau\n"
        "/news\n"
        "/macro\n"
        "/reset\n"
        "/about\n\n"
        "Kirim pertanyaan langsung juga bisa."
    )


@bot.message_handler(commands=["price"])
def price_command(message):
    args = message.text.split(maxsplit=1)
    asset = args[1] if len(args) > 1 else "btc"

    asset = normalize(asset)

    if asset in GOLD_NAMES:
        process_price(message, "gold")
    else:
        process_price(message, asset)


@bot.message_handler(commands=["analyze"])
def analyze_command(message):
    args = message.text.split(maxsplit=1)
    asset = args[1] if len(args) > 1 else "btc"

    asset = normalize(asset)

    if asset in GOLD_NAMES:
        process_analysis(message, "gold")
    else:
        process_analysis(message, asset)


@bot.message_handler(commands=["news"])
def news_command(message):
    bot.send_chat_action(message.chat.id, "typing")
    send_long(message.chat.id, news_report())


@bot.message_handler(commands=["macro"])
def macro_command(message):
    bot.send_chat_action(message.chat.id, "typing")
    send_long(message.chat.id, macro_report())


@bot.message_handler(commands=["reset"])
def reset_command(message):
    history[message.from_user.id] = []
    bot.reply_to(message, "Riwayat AI berhasil direset.")


@bot.message_handler(commands=["about"])
def about_command(message):
    bot.reply_to(
        message,
        "SAGENTDROP V12\n\n"
        "Crypto: CoinGecko\n"
        "Gold: Gold API\n"
        "Technical: Binance + Yahoo Finance\n"
        "News: RSS publik\n"
        "Macro: BLS + Federal Reserve + BEA\n"
        "AI: Pollinations public endpoint\n\n"
        "Mode: Independent\n"
        "API key pribadi: Tidak digunakan"
    )


# ==================================================
# MAIN CHAT HANDLER
# ==================================================

@bot.message_handler(
    content_types=["text"],
    func=lambda m: True
)
def chat(message):
    if not message.text:
        return

    q = message.text.strip()
    asset = detect_asset(q)

    i
