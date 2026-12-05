
import os
import re
import time
import html
import logging
import requests
import telebot
import psycopg2

from datetime import datetime, timezone
from collections import defaultdict

# ==================================================
# SAGENTDROP V6 - CRYPTO MARKET ANALYST
# No personal API key required
# ==================================================

TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
DATABASE_URL = os.getenv("DATABASE_URL")

if not TOKEN or not DATABASE_URL:
    raise RuntimeError("BOT_TOKEN atau DATABASE_URL belum diatur.")

bot = telebot.TeleBot(TOKEN)

CG = "https://api.coingecko.com/api/v3"
HEADERS = {"User-Agent": "Sagentdrop/6.0"}

session = requests.Session()
session.headers.update(HEADERS)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

logger = logging.getLogger("Sagentdrop")

COIN_CACHE = {}
REQUEST_CACHE = {}
COOLDOWN = 2


# ==================================================
# HTTP
# ==================================================

def get_json(url, params=None):
    try:
        response = session.get(
            url,
            params=params,
            timeout=25
        )

        if response.status_code == 429:
            raise RuntimeError(
                "CoinGecko membatasi permintaan (HTTP 429). "
                "Tunggu sebentar lalu coba kembali."
            )

        response.raise_for_status()
        return response.json()

    except requests.exceptions.Timeout:
        raise RuntimeError("Koneksi ke penyedia data mengalami timeout.")

    except requests.exceptions.ConnectionError:
        raise RuntimeError("Railway gagal terhubung ke penyedia data.")

    except requests.exceptions.HTTPError as error:
        raise RuntimeError(
            f"Server data mengembalikan HTTP "
            f"{response.status_code}: {str(error)[:200]}"
        )


# ==================================================
# DATABASE
# ==================================================

def db():
    return psycopg2.connect(
        DATABASE_URL,
        connect_timeout=15,
        application_name="SagentdropV6"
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

    query("""
        CREATE INDEX IF NOT EXISTS idx_chat_history
        ON chat_history (chat_id, id DESC)
    """)


def save_chat(chat_id, role, content):
    query("""
        INSERT INTO chat_history (chat_id, role, content)
        VALUES (%s, %s, %s)
    """, (chat_id, role, content[:10000]))


def get_history(chat_id, limit=10):
    return query("""
        SELECT role, content
        FROM chat_history
        WHERE chat_id = %s
        ORDER BY id DESC
        LIMIT %s
    """, (chat_id, limit), True)


# ==================================================
# GENERAL UTILITIES
# ==================================================

def money(value):
    if value is None:
        return "N/A"

    return f"${float(value):,.2f}"


def compact(value):
    if value is None:
        return "N/A"

    value = float(value)

    if abs(value) >= 1_000_000_000:
        return f"${value / 1_000_000_000:.2f}B"

    if abs(value) >= 1_000_000:
        return f"${value / 1_000_000:.2f}M"

    if abs(value) >= 1_000:
        return f"${value / 1_000:.2f}K"

    return f"${value:,.2f}"


def clean_symbol(text):
    symbol = text.upper().strip()
    symbol = symbol.replace("$", "")
    symbol = symbol.replace("/", "")

    if symbol.endswith("USDT"):
        symbol = symbol[:-4]

    if not re.fullmatch(r"[A-Z0-9]{2,15}", symbol):
        raise ValueError("Simbol coin tidak valid.")

    return symbol


# ==================================================
# COINGECKO COIN IDENTIFICATION
# ==================================================

def get_coin_id(symbol):
    symbol = clean_symbol(symbol)

    if symbol in COIN_CACHE:
        return COIN_CACHE[symbol]

    data = get_json(
        CG + "/search",
        {"query": symbol}
    )

    coins = data.get("coins", [])

    matches = [
        coin for coin in coins
        if coin.get("symbol", "").upper() == symbol
    ]

    if not matches:
        raise ValueError(
            f"Coin {symbol} tidak ditemukan di CoinGecko."
        )

    matches.sort(
        key=lambda coin: coin.get("market_cap_rank") or 999999
    )

    selected = matches[0]["id"]
    COIN_CACHE[symbol] = selected

    return selected


# ==================================================
# MARKET DATA
# ==================================================

def get_market_coin(symbol):
    symbol = clean_symbol(symbol)
    cid = get_coin_id(symbol)

    data = get_json(
        CG + "/coins/markets",
        {
            "vs_currency": "usd",
            "ids": cid,
            "price_change_percentage": "24h,7d,30d"
        }
    )

    if not data:
        raise ValueError("Data market tidak ditemukan.")

    coin = data[0]

    return {
        "id": cid,
        "name": coin.get("name"),
        "symbol": coin.get("symbol", "").upper(),
        "price": coin.get("current_price"),
        "change24": coin.get("price_change_percentage_24h"),
        "change7": coin.get("price_change_percentage_7d_in_currency"),
        "change30": coin.get("price_change_percentage_30d_in_currency"),
        "high24": coin.get("high_24h"),
        "low24": coin.get("low_24h"),
        "volume": coin.get("total_volume"),
        "market_cap": coin.get("market_cap"),
        "rank": coin.get("market_cap_rank"),
        "circulating": coin.get("circulating_supply"),
        "total": coin.get("total_supply"),
        "maximum": coin.get("max_supply"),
        "ath": coin.get("ath"),
        "ath_change": coin.get("ath_change_percentage"),
        "atl": coin.get("atl")
    }


def get_history_prices(coin_id):
    data = get_json(
        CG + f"/coins/{coin_id}/market_chart",
        {
            "vs_currency": "usd",
            "days": 30
        }
    )

    prices = data.get("prices", [])
    volumes = data.get("total_volumes", [])

    if len(prices) < 30:
        raise ValueError("Data historis belum mencukupi.")

    return prices, volumes


# ==================================================
# PRICE COMMAND DATA
# ==================================================

def price_report(symbol):
    coin = get_market_coin(symbol)

    return (
        f"💰 MARKET PRICE\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Coin: {coin['name']} ({coin['symbol']})\n"
        f"Price: {money(coin['price'])}\n\n"
        f"24H: {coin['change24'] or 0:+.2f}%\n"
        f"7D: {coin['change7'] or 0:+.2f}%\n"
        f"30D: {coin['change30'] or 0:+.2f}%\n\n"
        f"High 24H: {money(coin['high24'])}\n"
        f"Low 24H: {money(coin['low24'])}\n"
        f"Volume 24H: {compact(coin['volume'])}\n"
        f"Market Cap: {compact(coin['market_cap'])}\n"
        f"Rank: #{coin['rank'] or 'N/A'}\n\n"
        f"Source: CoinGecko"
    )


# ==================================================
# TECHNICAL INDICATORS
# ==================================================

def ema(values, period):
    if len(values) < period:
        return None

    result = sum(values[:period]) / period
    multiplier = 2 / (period + 1)

    for value in values[period:]:
        result = (
            value * multiplier
            + result * (1 - multiplier)
        )

    return result


def rsi(values, period=14):
    if len(values) < period + 1:
        return None

    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]

    gains = [max(x, 0) for x in changes]
    losses = [max(-x, 0) for x in changes]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(gains)):
        avg_gain = (
            avg_gain * (period - 1) + gains[i]
        ) / period

        avg_loss = (
            avg_loss * (period - 1) + losses[i]
        ) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss

    return 100 - (100 / (1 + rs))


def ema_series(values, period):
    if len(values) < period:
        return []

    result = [None] * (period - 1)

    current = sum(values[:period]) / period
    result.append(current)

    multiplier = 2 / (period + 1)

    for value in values[period:]:
        current = (
            value * multiplier
            + current * (1 - multiplier)
        )

        result.append(current)

    return result


def macd(values):
    if len(values) < 35:
        return None

    fast = ema_series(values, 12)
    slow = ema_series(values, 26)

    line = [
        fast[i] - slow[i]
        if fast[i] is not None and slow[i] is not None
        else None
        for i in range(len(values))
    ]

    valid = [x for x in line if x is not None]

    if len(valid) < 9:
        return None

    signal_values = ema_series(valid, 9)

    macd_line = valid[-1]
    signal = signal_values[-1]

    return {
        "line": macd_line,
        "signal": signal,
        "histogram": macd_line - signal
    }


# ==================================================
# HISTORICAL PRICE RESAMPLING
# ==================================================

def build_bars(prices, hours):
    buckets = defaultdict(list)
    duration = hours * 3600 * 1000

    for timestamp, price in prices:
        bucket = int(timestamp // duration)
        buckets[bucket].append(float(price))

    bars = []

    for bucket in sorted(buckets):
        values = buckets[bucket]

        bars.append({
            "open": values[0],
            "high": max(values),
            "low": min(values),
            "close": values[-1]
        })

    return bars


def timeframe_analysis(prices, hours):
    bars = build_bars(prices, hours)

    closes = [bar["close"] for bar in bars]

    if len(closes) < 15:
        return None

    current = closes[-1]

    support = min(
        bar["low"] for bar in bars[-20:]
    )

    resistance = max(
        bar["high"] for bar in bars[-20:]
    )

    rsi_value = rsi(closes)
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    ema200 = ema(closes, 200)
    macd_value = macd(closes)

    if ema20 is not None and ema50 is not None:
        if current > ema20 > ema50:
            trend = "BULLISH KUAT"
        elif current > ema20:
            trend = "BULLISH LEMAH"
        elif current < ema20 < ema50:
            trend = "BEARISH KUAT"
        elif current < ema20:
            trend = "BEARISH LEMAH"
        else:
            trend = "NETRAL"
    else:
        trend = "DATA TERBATAS"

    if rsi_value is None:
        rsi_signal = "N/A"
    elif rsi_value >= 70:
        rsi_signal = "OVERBOUGHT"
    elif rsi_value <= 30:
        rsi_signal = "OVERSOLD"
    else:
        rsi_signal = "NETRAL"

    if macd_value is None:
        macd_signal = "N/A"
    elif macd_value["histogram"] > 0:
        macd_signal = "MOMENTUM POSITIF"
    elif macd_value["histogram"] < 0:
        macd_signal = "MOMENTUM NEGATIF"
    else:
        macd_signal = "NETRAL"

    return {
        "bars": len(bars),
        "price": current,
        "trend": trend,
        "rsi": rsi_value,
        "rsi_signal": rsi_signal,
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
        "macd": macd_value,
        "macd_signal": macd_signal,
        "support": support,
        "resistance": resistance
    }


def analyze_market(symbol, timeframe="1h"):
    intervals = {
        "1h": 1,
        "4h": 4,
        "1d": 24
    }

    if timeframe not in intervals:
        raise ValueError("Timeframe tersedia: 1h, 4h, 1d.")

    coin = get_market_coin(symbol)
    prices, volumes = get_history_prices(coin["id"])

    result = timeframe_analysis(
        prices,
        intervals[timeframe]
    )

    if not result:
        raise ValueError("Data historis tidak cukup.")

    result["coin"] = coin
    result["timeframe"] = timeframe
    result["sample_count"] = len(prices)

    return result


def format_analysis(data):
    rsi_text = (
        f"{data['rsi']:.2f}"
        if data["rsi"] is not None
        else "N/A"
    )

    macd_data = data["macd"]

    macd_text = (
        f"{macd_data['line']:.4f}"
        if macd_data else "N/A"
    )

    histogram = (
        f"{macd_data['histogram']:.4f}"
        if macd_data else "N/A"
    )

    coin = data["coin"]

    return (
        f"📊 SAGENTDROP TECHNICAL ANALYSIS\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Coin: {coin['name']} ({coin['symbol']})\n"
        f"Price: {money(coin['price'])}\n"
        f"24H Change: {coin['change24'] or 0:+.2f}%\n"
        f"Timeframe: {data['timeframe']}\n\n"

        f"📈 MARKET TREND\n"
        f"Trend: {data['trend']}\n"
        f"RSI 14: {rsi_text}\n"
        f"RSI Signal: {data['rsi_signal']}\n"
        f"MACD: {macd_text}\n"
        f"MACD Histogram: {histogram}\n"
        f"MACD Signal: {data['macd_signal']}\n\n"

        f"📉 MOVING AVERAGES\n"
        f"EMA 20: {money(data['ema20'])}\n"
        f"EMA 50: {money(data['ema50'])}\n"
        f"EMA 200: {money(data['ema200'])}\n\n"

        f"🎯 PRICE LEVELS\n"
        f"Support sample: {money(data['support'])}\n"
        f"Resistance sample: {money(data['resistance'])}\n\n"

        f"📊 MARKET DATA\n"
        f"Market Cap: {compact(coin['market_cap'])}\n"
        f"Volume 24H: {compact(coin['volume'])}\n"
        f"Historical samples: {data['sample_count']}\n\n"

        f"⚠️ Historical price samples are not "
        f"exchange OHLC candles. Support and resistance "
        f"are approximate sample ranges. "
        f"Not financial advice."
    )


# ==================================================
# FUNDAMENTAL ANALYSIS
# ==================================================

def fundamental_analysis(symbol):
    coin = get_market_coin(symbol)

    data = get_json(
        CG + f"/coins/{coin['id']}",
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
    community = data.get("community_data") or {}
    developer = data.get("developer_data") or {}

    description = (
        data.get("description", {}).get("en", "")
    )

    description = re.sub(
        r"<[^>]+>", " ", description
    )

    description = html.unescape(description)
    description = re.sub(r"\s+", " ", description).strip()

    links = data.get("links") or {}

    return {
        "name": data.get("name"),
        "symbol": data.get("symbol", "").upper(),
        "rank": coin["rank"],
        "market_cap": coin["market_cap"],
        "fdv": market.get("fully_diluted_valuation", {}).get("usd"),
        "volume": coin["volume"],
        "circulating": coin["circulating"],
        "total": coin["total"],
        "maximum": coin["maximum"],
        "ath": coin["ath"],
        "ath_change": coin["ath_change"],
        "price": coin["price"],
        "description": description[:800],
        "twitter": links.get("twitter_screen_name"),
        "reddit": links.get("subreddit_url"),
        "github_stars": developer.get("stars"),
        "github_forks": developer.get("forks"),
        "twitter_followers": community.get("twitter_followers"),
        "reddit_subscribers": community.get("reddit_subscribers")
    }


def format_fundamental(data):
    return (
        f"🔎 FUNDAMENTAL ANALYSIS\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Project: {data['name']}\n"
        f"Symbol: {data['symbol']}\n"
        f"Market Cap Rank: #{data['rank'] or 'N/A'}\n\n"

        f"💰 VALUATION\n"
        f"Price: {money(data['price'])}\n"
        f"Market Cap: {compact(data['market_cap'])}\n"
        f"FDV: {compact(data['fdv'])}\n"
        f"Volume 24H: {compact(data['volume'])}\n\n"

        f"🪙 TOKENOMICS\n"
        f"Circulating: {number(data['circulating'])}\n"
        f"Total Supply: {number(data['total'])}\n"
        f"Max Supply: {number(data['maximum'])}\n\n"

        f"📊 HISTORICAL VALUATION\n"
        f"ATH: {money(data['ath'])}\n"
        f"Distance from ATH: "
        f"{data['ath_change'] if data['ath_change'] is not None else 'N/A'}%\n\n"

        f"👥 COMMUNITY / DEVELOPMENT\n"
        f"Twitter followers: {number(data['twitter_followers'])}\n"
        f"Reddit subscribers: {number(data['reddit_subscribers'])}\n"
        f"GitHub stars: {number(data['github_stars'])}\n"
        f"GitHub forks: {number(data['github_forks'])}\n\n"

        f"📖 PROJECT DESCRIPTION\n"
        f"{data['description'] or 'Description unavailable.'}\n\n"

        f"Source: CoinGecko\n"
        f"⚠️ Community and GitHub data may be incomplete. "
        f"Market data alone does not establish project quality."
    )


# ==================================================
# TOP MARKET
# ==================================================

def top_market():
    data = get_json(
        CG + "/coins/markets",
        {
            "vs_currency": "usd",
            "order": "volume_desc",
            "per_page": 10,
            "page": 1,
            "sparkline": "false"
        }
    )

    output = "🔥 TOP 10 VOLUME CRYPTO\n━━━━━━━━━━━━━━━━━━\n\n"

    for index, coin in enumerate(data, 1):
        output += (
            f"{index}. {coin['name']} ({coin['symbol'].upper()})\n"
            f"Price: {money(coin['current_price'])}\n"
            f"24H: {coin.get('price_change_percentage_24h') or 0:+.2f}%\n"
            f"Volume: {compact(coin.get('total_volume'))}\n\n"
        )

    return output


# ==================================================
# BITCOIN DOMINANCE
# ==================================================

def btc_dominance():
    data = get_json(CG + "/global")
    global_data = data.get("data", {})

    market_cap = global_data.get("total_market_cap", {})
    percentages = global_data.get("market_cap_percentage", {})

    btc = percentages.get("btc")
    eth = percentages.get("eth")

    return (
        f"🌐 CRYPTO MARKET OVERVIEW\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Total Market Cap: {compact(market_cap.get('usd'))}\n"
        f"BTC Dominance: {btc:.2f}%\n"
        f"ETH Dominance: {eth:.2f}%\n"
        f"Active Cryptocurrencies: "
        f"{number(global_data.get('active_cryptocurrencies'))}\n"
        f"Markets: {number(global_data.get('markets'))}\n\n"
        f"Source: CoinGecko"
        if btc is not None and eth is not None
        else "Data dominance belum tersedia."
    )


# ==================================================
# TELEGRAM RESPONSE HELPERS
# ==================================================

def send_long(chat_id, text):
    for i in range(0, len(text), 3900):
        bot.send_message(
            chat_id,
            text[i:i + 3900]
        )


def typing(chat_id):
    try:
        bot.send_chat_action(chat_id, "typing")
    except Exception:
        pass


def error_reply(message, error):
    logger.exception("Command failed: %s", error)

    bot.reply_to(
        message,
        "❌ Permintaan gagal.\n\n"
        + str(error)[:700]
    )


# ==================================================
# START AND HELP
# ==================================================

@bot.message_handler(commands=["start"])
def start(message):
    text = (
        "🤖 SAGENTDROP V6 AKTIF\n\n"
        "Crypto Market Analyst.\n\n"
        "COMMANDS:\n"
        "
