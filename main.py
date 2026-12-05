
import os
import re
import time
import html
import requests
import telebot
import psycopg2

from datetime import datetime

# =====================================
# SAGENTDROP CRYPTO ASSISTANT
# VERSION 5.0
# =====================================

TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")

if not TOKEN or not DATABASE_URL:
    raise RuntimeError("BOT_TOKEN atau DATABASE_URL belum diatur.")

bot = telebot.TeleBot(TOKEN)

BINANCE = "https://api.binance.com"
COINGECKO = "https://api.coingecko.com/api/v3"

HEADERS = {
    "User-Agent": "Sagentdrop-Crypto-Assistant/5.0"
}

session = requests.Session()
session.headers.update(HEADERS)


# =====================================
# DATABASE
# =====================================

def db():
    return psycopg2.connect(
        DATABASE_URL,
        connect_timeout=15,
        application_name="SagentdropV5"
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
        CREATE TABLE IF NOT EXISTS chat_history (
            id SERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)


def save_chat(chat_id, role, content):
    query("""
        INSERT INTO chat_history (chat_id, role, content)
        VALUES (%s, %s, %s)
    """, (chat_id, role, content))


# =====================================
# HTTP
# =====================================

def get_json(url, params=None):
    response = session.get(
        url,
        params=params,
        timeout=20
    )
    response.raise_for_status()
    return response.json()


def money(value):
    if value is None:
        return "Tidak tersedia"

    return f"${value:,.2f}"


def number(value):
    if value is None:
        return "Tidak tersedia"

    return f"{value:,.0f}"


def get_symbol(text):
    text = text.upper().strip()

    text = text.replace("$", "")
    text = text.replace("/", "")

    if text.endswith("USDT"):
        text = text[:-4]

    if not re.fullmatch(r"[A-Z0-9]{2,12}", text):
        raise ValueError("Simbol coin tidak valid.")

    return text + "USDT"


# =====================================
# BINANCE MARKET DATA
# =====================================

def get_price(symbol):
    symbol = get_symbol(symbol)

    data = get_json(
        BINANCE + "/api/v3/ticker/24hr",
        {"symbol": symbol}
    )

    return {
        "symbol": symbol,
        "price": float(data["lastPrice"]),
        "change": float(data["priceChangePercent"]),
        "high": float(data["highPrice"]),
        "low": float(data["lowPrice"]),
        "volume": float(data["volume"]),
        "quote_volume": float(data["quoteVolume"])
    }


def get_candles(symbol, interval="1h", limit=100):
    symbol = get_symbol(symbol)

    data = get_json(
        BINANCE + "/api/v3/klines",
        {
            "symbol": symbol,
            "interval": interval,
            "limit": limit
        }
    )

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


def get_top():
    data = get_json(
        BINANCE + "/api/v3/ticker/24hr"
    )

    coins = [
        x for x in data
        if x["symbol"].endswith("USDT")
        and float(x["quoteVolume"]) > 1000000
    ]

    coins.sort(
        key=lambda x: float(x["quoteVolume"]),
        reverse=True
    )

    return coins[:10]


# =====================================
# TECHNICAL INDICATORS
# =====================================

def ema(values, period):
    if len(values) < period:
        return None

    multiplier = 2 / (period + 1)

    result = values[0]

    for value in values[1:]:
        result = (
            value * multiplier
            + result * (1 - multiplier)
        )

    return result


def ema_series(values, period):
    multiplier = 2 / (period + 1)
    result = [values[0]]

    for value in values[1:]:
        result.append(
            value * multiplier
            + result[-1] * (1 - multiplier)
        )

    return result


def rsi(values, period=14):
    if len(values) < period + 1:
        return None

    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [
        max(change, 0)
        for change in changes[-period:]
    ]

    losses = [
        max(-change, 0)
        for change in changes[-period:]
    ]

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


def macd(values):
    if len(values) < 35:
        return None

    fast = ema_series(values, 12)
    slow = ema_series(values, 26)

    line = [
        fast[i] - slow[i]
        for i in range(len(values))
    ]

    signal = ema_series(line, 9)

    return {
        "line": line[-1],
        "signal": signal[-1],
        "histogram": line[-1] - signal[-1]
    }


# =====================================
# TECHNICAL ANALYSIS
# =====================================

def analyze_market(symbol):
    price = get_price(symbol)
    candles = get_candles(symbol, "1h", 100)

    closes = [x["close"] for x in candles]
    highs = [x["high"] for x in candles]
    lows = [x["low"] for x in candles]
    volumes = [x["volume"] for x in candles]

    current = closes[-1]

    rsi_value = rsi(closes)
    ema20 = ema(closes[-20:], 20)
    ema50 = ema(closes[-50:], 50)
    macd_value = macd(closes)

    support = min(lows[-20:])
    resistance = max(highs[-20:])

    avg_volume = sum(volumes[-21:-1]) / 20
    current_volume = volumes[-1]

    volume_ratio = (
        current_volume / avg_volume
        if avg_volume else 0
    )

    if ema20 > ema50:
        trend = "BULLISH"
    elif ema20 < ema50:
        trend = "BEARISH"
    else:
        trend = "NETRAL"

    if rsi_value is None:
        rsi_signal = "Data tidak cukup"
    elif rsi_value >= 70:
        rsi_signal = "Overbought"
    elif rsi_value <= 30:
        rsi_signal = "Oversold"
    else:
        rsi_signal = "Netral"

    if macd_value:
        if macd_value["histogram"] > 0:
            macd_signal = "Momentum positif"
        elif macd_value["histogram"] < 0:
            macd_signal = "Momentum negatif"
        else:
            macd_signal = "Netral"
    else:
        macd_signal = "Data tidak cukup"

    return {
        "symbol": price["symbol"],
        "price": price["price"],
        "change": price["change"],
        "high": price["high"],
        "low": price["low"],
        "trend": trend,
        "rsi": rsi_value,
        "rsi_signal": rsi_signal,
        "ema20": ema20,
        "ema50": ema50,
        "macd": macd_value,
        "macd_signal": macd_signal,
        "support": support,
        "resistance": resistance,
        "volume_ratio": volume_ratio
    }


def format_analysis(data):
    rsi_text = (
        f"{data['rsi']:.2f}"
        if data["rsi"] is not None
        else "Tidak tersedia"
    )

    macd_text = (
        f"{data['macd']['line']:.4f}"
        if data["macd"]
        else "Tidak tersedia"
    )

    histogram = (
        f"{data['macd']['histogram']:.4f}"
        if data["macd"]
        else "Tidak tersedia"
    )

    return (
        f"📊 ANALISIS SAGENTDROP\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Coin: {data['symbol']}\n"
        f"Harga: {money(data['price'])}\n"
        f"Perubahan 24H: {data['change']:+.2f}%\n\n"

        f"📈 TEKNIKAL (1 JAM)\n"
        f"Trend: {data['trend']}\n"
        f"RSI 14: {rsi_text}\n"
        f"Sinyal RSI: {data['rsi_signal']}\n"
        f"EMA 20: {money(data['ema20'])}\n"
        f"EMA 50: {money(data['ema50'])}\n"
        f"MACD: {macd_text}\n"
        f"Histogram: {histogram}\n"
        f"Sinyal MACD: {data['macd_signal']}\n\n"

        f"🎯 LEVEL MARKET\n"
        f"Support: {money(data['support'])}\n"
        f"Resistance: {money(data['resistance'])}\n"
        f"Volume relatif: {data['volume_ratio']:.2f}x\n\n"

        f"📌 RINGKASAN\n"
        f"High 24H: {money(data['high'])}\n"
        f"Low 24H: {money(data['low'])}\n\n"

        f"⚠️ Data teknikal berdasarkan candle 1H. "
        f"Bukan jaminan arah harga atau sinyal "
        f"untuk langsung melakukan transaksi."
    )


# =====================================
# FUNDAMENTAL ANALYSIS
# =====================================

def fundamental_analysis(symbol):
    symbol = symbol.upper().replace("USDT", "")

    search = get_json(
        COINGECKO + "/search",
        {"query": symbol}
    )

    candidates = search.get("coins", [])

    if not candidates:
        raise ValueError("Coin tidak ditemukan di CoinGecko.")

    coin = next(
        (
            x for x in candidates
            if x.get("symbol", "").upper() == symbol
        ),
        candidates[0]
    )

    coin_id = coin["id"]

    data = get_json(
        COINGECKO + f"/coins/{coin_id}",
        {
            "localization": "false",
            "tickers": "false",
            "market_data": "true",
            "community_data": "true",
            "developer_data": "true",
            "sparkline": "false"
        }
    )

    market = data.get("market_data") or {}

    circulating = market.get("circulating_supply")
    total = market.get("total_supply")
    maximum = market.get("max_supply")

    description = (
        data.get("description", {}).get("en", "")
    )

    description = re.sub(
        r"<[^>]+>",
        " ",
        description
    )

    description = html.unescape(description)
    description = re.sub(r"\s+", " ", description).strip()

    return {
        "name": data.get("name"),
        "symbol": data.get("symbol", "").upper(),
        "rank": data.get("market_cap_rank"),
        "market_cap": market.get("market_cap", {}).get("usd"),
        "volume": market.get("total_volume", {}).get("usd"),
        "change": market.get("price_change_percentage_24h"),
        "fdv": market.get("fully_diluted_valuation", {}).get("usd"),
        "circulating": circulating,
        "total": total,
        "maximum": maximum,
        "description": description[:1000]
    }


def format_fundamental(data):
    return (
        f"🔎 FUNDAMENTAL ANALYSIS\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Project: {data['name']}\n"
        f"Ticker: {data['symbol']}\n"
        f"Market Cap Rank: #{data['rank'] or '-'}\n\n"

        f"💰 MARKET DATA\n"
        f"Market Cap: {money(data['market_cap'])}\n"
        f"FDV: {money(data['fdv'])}\n"
        f"Volume 24H: {money(data['volume'])}\n"
        f"Perubahan 24H: "
        f"{data['change'] if data['change'] is not None else 'N/A'}%\n\n"

        f"🪙 TOKENOMICS\n"
        f"Circulating Supply: {number(data['circulating'])}\n"
        f"Total Supply: {number(data['total'])}\n"
        f"Max Supply: {number(data['maximum'])}\n\n"

        f"📖 DESKRIPSI PROYEK\n"
        f"{data['description'] or 'Deskripsi tidak tersedia.'}\n\n"

        f"⚠️ Data bersumber dari CoinGecko. "
        f"Market cap dan supply bukan penilaian "
        f"otomatis bahwa token layak dibeli."
    )


# =====================================
# TELEGRAM COMMANDS
# =====================================

@bot.message_handler(commands=["start"])
def start(message):
    text = (
        "🤖 SAGENTDROP V5 AKTIF\n\n"
        "Crypto Assistant dan Market Analyst.\n\n"
        "/price BTC - Harga coin\n"
        "/analyze BTC - Analisis teknikal\n"
        "/fund BTC - Fundamental proyek\n"
        "/top - Top volume USDT\n"
        "/status - Status sistem\n"
        "/help - Panduan\n\n"
        "Contoh:\n"
        "/analyze BTC\n"
        "/fund ETH\n\n"
        "Kamu juga bisa mengirim pesan biasa."
    )

    bot.reply_to(message, text)
    save_chat(message.chat.id, "assistant", text)


@bot.message_handler(commands=["help"])
def help_command(message):
    bot.reply_to(
        message,
        "📚 PANDUAN SAGENTDROP\n\n"
        "/price BTC\n"
        "/analyze BTC\n"
        "/fund BTC\n"
        "/top\n"
        "/status\n\n"
        "Market data: Binance\n"
        "Fundamental: CoinGecko\n"
        "API Key pribadi: Tidak diperlukan."
    )


@bot.message_handler(commands=["status"])
def status_command(message):
    try:
        query("SELECT 1")

        bot.reply_to(
            message,
            "🟢 SAGENTDROP ONLINE\n"
            "Database: Terhubung\n"
            "Binance: Siap diperiksa\n"
            "CoinGecko: Siap diperiksa\n"
            "Engine teknikal: Aktif\n"
            "AI generatif: Belum terhubung"
        )

    except Exception as error:
        bot.reply_to(
            message,
            f"❌ Database bermasalah: {str(error)[:300]}"
        )


@bot.message_handler(commands=["price"])
def price_command(message):
    parts = message.text.split()

    if len(parts) != 2:
        bot.reply_to(message, "Gunakan /price BTC")
        return

    try:
        data = get_price(parts[1])

        text = (
            f"💰 {data['symbol']}\n\n"
            f"Harga: {money(data['price'])}\n"
            f"Perubahan 24H: {data['change']:+.2f}%\n"
            f"High: {money(data['high'])}\n"
            f"Low: {money(data['low'])}\n"
            f"Volume: {data['volume']:,.2f}"
        )

        bot.reply_to(message, text)

    except Exception as error:
        bot.reply_to(message, f"❌ Gagal mengambil harga:\n{str(error)[:500]}")


@bot.message_handler(commands=["analyze"])
def analyze_command(message):
    parts = message.text.split()

    if len(parts) < 2:
        bot.reply_to(message, "Gunakan /analyze BTC")
        return

    bot.send_chat_action(message.chat.id, "typing")

    try:
        data = analyze_market(parts[1])
        text = format_analysis(data)

        bot.reply_to(message, text)
        save_chat(message.chat.id, "assistant", text)

    except Exception as error:
        bot.reply_to(
            message,
            f"❌ Analisis gagal:\n{str(error)[:700]}"
        )


@bot.message_handler(commands=["fund"])
def fund_command(message):
    parts = message.text.split()

    if len(parts) < 2:
        bot.reply_to(message, "Gunakan /fund BTC")
        return

    bot.send_chat_action(message.chat.id, "typing")

    try:
        data = fundamental_analysis(parts[1])
        text = format_fundamental(data)

        bot.reply_to(message, text)
        save_chat(message.chat.id, "assistant", text)

    except Exception as error:
        bot.reply_to(
            message,
            f"❌ Fundamental gagal:\n{str(error)[:700]}"
        )


@bot.message_handler(commands=["top"])
def top_command(message):
    try:
        coins = get_top()

        output = "🔥 TOP 10 VOLUME USDT\n\n"

        for i, coin in enumerate(coins, 1):
            output += (
                f"{i}. {coin['symbol']}\n"
                f"Harga: ${float(coin['lastPrice']):,.6f}\n"
                f"24H: {float(coin['priceChangePercent']):+.2f}%\n"
                f"Volume: ${float(coin['quoteVolume']):,.0f}\n\n"
            )

        bot.reply_to(message, output[:4000])

    except Exception as error:
        bot.reply_to(
            message,
            f"❌ Gagal mengambil market: {str(error)[:500]}"
        )


# =====================================
# NORMAL CONVERSATION
# =====================================

@bot.message_handler(
    content_types=["text"],
    func=lambda m: not m.text.startswith("/")
)
def normal_chat(message):
    text = message.text.strip()
    lower = text.lower()

    save_chat(message.chat.id, "user", text)

    if any(x in lower for x in [
        "halo", "hai", "hello", "hi", "pagi",
        "siang", "sore", "malam"
    ]):
        answer = (
            "Halo! Saya Sagentdrop.\n\n"
            "Saya siap menemani percakapan dan "
            "membantu analisis market crypto.\n\n"
            "Coba /help untuk melihat kemampuan saya."
        )

    elif any(x in lower for x in [
        "terima kasih", "makasih", "thanks"
    ]):
        answer = "Sama-sama! Ada hal lain yang ingin kamu bahas?"

    elif any(x in lower for x in [
        "siapa kamu", "kamu siapa"
    ]):
        answer = (
            "Saya Sagentdrop, Crypto Assistant "
            "yang membantu membaca data market, "
            "analisis teknikal, dan fundamental."
        )

    elif any(x in lower for x in [
        "analisis", "analisa", "harga", "chart",
        "market", "bitcoin", "btc", "ethereum", "eth"
    ]):
        answer = (
            "Saya bisa membantu analisis market.\n\n"
            "Gunakan:\n"
            "/price BTC\n"
            "/analyze BTC\n"
            "/fund BTC\n\n"
            "Kirim simbol coin yang ingin dianalisis."
        )

    else:
        answer = (
            "Pesan kamu sudah saya terima.\n\n"
            "Saat ini mode percakapan saya masih "
            "berbasis aturan, belum menggunakan "
            "model AI generatif seperti ChatGPT.\n\n"
            "Namun saya bisa membantu membaca "
            "data dan menganalisis market crypto.\n\n"
            "Ketik /help untuk melihat perintah."
        )

    save_chat(message.chat.id, "assistant", answer)
    bot.reply_to(message, answer)


# =====================================
# START SYSTEM
# =====================================

if __name__ == "__main__":
    init_db()

    print("SAGENTDROP V5 STARTED")

    while True:
        try:
            bot.infinity_polling(
                timeout=30,
                long_polling_timeout=30,
                skip_pending=True
            )

        except Exception as error:
            print("BOT ERROR:", error)
            time.sleep(5)
    
