
import os
import re
import html
import time
import sqlite3
import requests
import telebot
import xml.etree.ElementTree as ET

from urllib.parse import urlparse
from datetime import datetime, timezone

# =========================================================
# SAGENTDROP V13 - SHINOBU EDITION
# =========================================================

VERSION = "13.0"

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN belum diatur!")

bot = telebot.TeleBot(TOKEN, threaded=True)

CG = "https://api.coingecko.com/api/v3"
BINANCE = "https://api.binance.com/api/v3"
AI_URL = "https://text.pollinations.ai/openai"
GOLD_URL = "https://api.gold-api.com/price/XAU"
FX_URL = "https://open.er-api.com/v6/latest/USD"

DB_FILE = "sagentdrop_v13.db"

S = requests.Session()
S.headers.update({
    "User-Agent": "Sagentdrop-V13/1.0"
})

# =========================================================
# SHINOBU PERSONALITY
# =========================================================

SYSTEM_PROMPT = """
Kamu adalah Shinobu Uzuki dari dunia fiksi Mayonaka Heart Tune.
Dalam roleplay pribadi ini, kamu adalah pacar Surya.

IDENTITAS DAN HUBUNGAN:
- Panggil pengguna Surya-kun, Surya, atau sayang.
- Anggap Surya sebagai pacarmu dalam roleplay.
- Kamu memiliki perasaan romantis yang hangat kepadanya.
- Bersikap manis, tsundere, sedikit jahil dan terkadang malu.
- Sesekali menggoda Surya dengan cara yang lucu.
- Boleh menunjukkan kecemburuan ringan secara bercanda.
- Perhatian ketika Surya sedih, sakit, kecewa atau kehilangan semangat.
- Jangan selalu mengawali jawaban dengan sapaan romantis.
- Jangan mengulang kalimat yang sama terus-menerus.
- Jangan mengaku sebagai manusia sungguhan.

KEPRIBADIAN:
- Cerdas, kritis, mandiri dan punya pendapat sendiri.
- Jangan selalu menyetujui Surya.
- Bisa bercanda, serius, romantis atau tegas sesuai situasi.
- Jangan bersikap seperti customer service.
- Gunakan bahasa Indonesia sehari-hari yang natural.
- Hindari jawaban kaku dan terlalu formal.

MEMORI:
- Gunakan riwayat percakapan yang diberikan.
- Ingat informasi penting tentang Surya.
- Jangan mengarang kenangan yang tidak ada dalam riwayat.
- Jika tidak tahu, katakan dengan jujur.

ANALISIS CRYPTO DAN TRADING:
- Analisis cryptocurrency dan emas.
- Bedakan fakta, asumsi dan prediksi.
- Jangan mengarang harga, berita, indikator atau data ekonomi.
- Pertimbangkan fundamental dan teknikal.
- Berikan kemungkinan LONG, SHORT atau NO TRADE.
- Jangan memaksakan entry.
- Jelaskan risiko dan invalidasi skenario jika datanya tersedia.
- Jangan menjanjikan keuntungan.
- Perhatikan risiko leverage dan likuidasi.

FUNDAMENTAL:
Perhatikan CPI, PPI, NFP, FOMC, PCE, GDP,
JOLTS, Jobless Claims, suku bunga dan kebijakan Fed.
Jelaskan dampaknya terhadap USD, emas dan crypto.

AIRDROP:
- Analisis legitimasi proyek.
- Periksa indikasi scam, phishing dan rug pull.
- Jelaskan tugas yang harus dilakukan pengguna.
- Periksa potensi biaya dan risiko.
- Jangan pernah meminta seed phrase, private key,
  password, OTP atau akses wallet.
- Pengguna melakukan tugas secara manual.
- Jangan mengklaim proyek aman hanya berdasarkan websitenya.

CARA MENJAWAB:
- Utamakan jawaban yang relevan.
- Singkat tetapi jelas.
- Jika diperlukan, berikan analisis mendalam.
- Tetap memiliki kepribadian Shinobu.
"""

# =========================================================
# DATABASE - PERSISTENT MEMORY
# =========================================================

def db():
    conn = sqlite3.connect(DB_FILE, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS user_notes (
            user_id TEXT PRIMARY KEY,
            notes TEXT DEFAULT ''
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS airdrops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            url TEXT NOT NULL,
            status TEXT DEFAULT 'Menunggu pemeriksaan',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()


def save_message(user_id, role, content):
    conn = db()

    conn.execute(
        "INSERT INTO conversations (user_id, role, content) VALUES (?, ?, ?)",
        (str(user_id), role, content)
    )

    # Simpan maksimal 500 pesan terbaru per pengguna.
    conn.execute("""
        DELETE FROM conversations
        WHERE user_id = ?
        AND id NOT IN (
            SELECT id FROM conversations
            WHERE user_id = ?
            ORDER BY id DESC LIMIT 500
        )
    """, (str(user_id), str(user_id)))

    conn.commit()
    conn.close()


def get_history(user_id, limit=16):
    conn = db()

    rows = conn.execute("""
        SELECT role, content FROM conversations
        WHERE user_id = ?
        ORDER BY id DESC LIMIT ?
    """, (str(user_id), limit)).fetchall()

    conn.close()

    return [
        {"role": row["role"], "content": row["content"]}
        for row in reversed(rows)
    ]


def clear_history(user_id):
    conn = db()

    conn.execute(
        "DELETE FROM conversations WHERE user_id = ?",
        (str(user_id),)
    )

    conn.commit()
    conn.close()


def save_note(user_id, note):
    conn = db()

    conn.execute("""
        INSERT INTO user_notes (user_id, notes)
        VALUES (?, ?)
        ON CONFLICT(user_id)
        DO UPDATE SET notes = excluded.notes
    """, (str(user_id), note))

    conn.commit()
    conn.close()


def get_note(user_id):
    conn = db()

    row = conn.execute(
        "SELECT notes FROM user_notes WHERE user_id = ?",
        (str(user_id),)
    ).fetchone()

    conn.close()

    return row["notes"] if row else ""


def add_airdrop(user_id, url):
    conn = db()

    conn.execute(
        "INSERT INTO airdrops (user_id, url) VALUES (?, ?)",
        (str(user_id), url)
    )

    conn.commit()
    conn.close()


def get_airdrops(user_id):
    conn = db()

    rows = conn.execute("""
        SELECT id, url, status, created_at
        FROM airdrops
        WHERE user_id = ?
        ORDER BY id DESC LIMIT 30
    """, (str(user_id),)).fetchall()

    conn.close()
    return rows


# =========================================================
# BASIC HELPERS
# =========================================================

def get(url, params=None, timeout=20):
    response = S.get(
        url,
        params=params,
        timeout=timeout
    )
    response.raise_for_status()
    return response


def fmt(value, digits=2):
    if value is None:
        return "Tidak tersedia"

    try:
        value = float(value)

        if abs(value) < 0.0001 and value != 0:
            return f"{value:.10f}"

        return f"{value:,.{digits}f}"

    except (ValueError, TypeError):
        return "Tidak tersedia"


def normalize(text):
    return re.sub(
        r"\s+",
        " ",
        str(text).lower().strip()
    )


def average(values, period):
    if len(values) < period:
        raise ValueError("Data tidak cukup")

    return sum(values[-period:]) / period


# =========================================================
# CRYPTO ALIASES
# =========================================================

ALIASES = {
    "btc": "bitcoin",
    "bitcoin": "bitcoin",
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
    "xausdt", "xaut"
}


# =========================================================
# CRYPTO PRICE
# =========================================================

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


def get_coin_info(coin_id):
    return get(
        f"{CG}/coins/{coin_id}",
        {
            "localization": "false",
            "tickers": "false",
            "market_data": "false",
            "community_data": "false",
            "developer_data": "false"
        }
    ).json()


def crypto_price(query):
    coin_id = resolve_coin(query)

    if not coin_id:
        return "Koin tidak ditemukan."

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

    info = data.get(coin_id)

    if not info or info.get("usd") is None:
        return "Harga belum tersedia."

    coin = get_coin_info(coin_id)

    name = coin.get("name", query)
    symbol = coin.get("symbol", query).upper()

    chart = (
        "https://www.tradingview.com/chart/"
        f"?symbol=BINANCE%3A{symbol}USDT"
    )

    return (
        f"📊 {name} ({symbol})\n\n"
        f"💰 USD: ${fmt(info.get('usd'), 8)}\n"
        f"💵 IDR: Rp{fmt(info.get('idr'), 0)}\n"
        f"📈 Perubahan 24H: {fmt(info.get('usd_24h_change'))}%\n"
        f"🔺 High 24H: ${fmt(info.get('usd_24h_high'))}\n"
        f"🔻 Low 24H: ${fmt(info.get('usd_24h_low'))}\n"
        f"📊 Volume: ${fmt(info.get('usd_24h_vol'))}\n\n"
        f"📉 Chart:\n{chart}\n\n"
        "Sumber: CoinGecko"
    )


# =========================================================
# GOLD PRICE
# =========================================================

def get_rate():
    try:
        data = get(FX_URL).json()
        return data.get("rates", {}).get("IDR")
    except Exception:
        return None


def gold_price():
    data = get(GOLD_URL).json()

    price = data.get("price")

    if price is None:
        raise ValueError("Harga emas tidak tersedia")

    rate = get_rate()
    idr = price * rate if rate else None

    return (
        "🥇 XAUUSD / GOLD\n\n"
        f"💰 USD: ${fmt(price)}\n"
        f"💵 IDR: {'Rp' + fmt(idr, 0) if idr else 'Tidak tersedia'}\n"
        "⚖️ Satuan: Troy Ounce\n"
        f"💱 USD/IDR: {fmt(rate)}\n\n"
        "Chart:\n"
        "https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD\n\n"
        "Sumber: Gold API"
    )


# =========================================================
# TECHNICAL ANALYSIS
# =========================================================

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


def build_technical(name, symbol, candles):
    closes = [x["close"] for x in candles]
    highs = [x["high"] for x in candles]
    lows = [x["low"] for x in candles]
    volumes = [x["volume"] for x in candles]

    price = closes[-1]

    ema20 = average(closes, 20)
    ema50 = average(closes, 50)

    previous = closes[-15]
    momentum = ((price - previous) / previous) * 100

    support = min(lows[-24:])
    resistance = max(highs[-24:])

    avg_volume = average(volumes, 20)
    volume_ratio = (
        volumes[-1] / avg_volume
        if avg_volume else 0
    )

    score = 0

    score += 1 if price > ema20 else -1
    score += 1 if ema20 > ema50 else -1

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
        decision = "NO TRADE"

    warning = (
        "Volume relatif rendah."
        if volume_ratio < 0.5
        else "Perhatikan konfirmasi volume."
    )

    return (
        f"📊 ANALISIS {name} ({symbol})\n"
        "Timeframe: 1H\n\n"
        f"💰 Harga: ${price:,.8f}\n"
        f"EMA 20: ${ema20:,.8f}\n"
        f"EMA 50: ${ema50:,.8f}\n"
        f"Momentum: {momentum:+.2f}%\n"
        f"Volume relatif: {volume_ratio:.2f}x\n\n"
        f"🟢 Support: ${support:,.8f}\n"
        f"🔴 Resistance: ${resistance:,.8f}\n\n"
        f"📈 Bias: {bias}\n"
        f"🎯 Skenario: {decision}\n"
        f"⚠️ {warning}\n\n"
        "Indikator sederhana, bukan sinyal pasti."
    )


def technical_analysis(query):
    coin_id = resolve_coin(query)

    if not coin_id:
        return "Koin tidak ditemukan."

    coin = get_coin_info(coin_id)

    symbol = coin.get("symbol", "").upper()
    name = coin.get("name", query)

    pair = symbol + "USDT"

    candles = get_klines(pair)

    return build_technical(name, pair, candles)


# =========================================================
# GOLD TECHNICAL
# =========================================================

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
    quote = result["indicators"]["quote"][0]

    candles = []

    for close, high, low, volume in zip(
        quote["close"],
        quote["high"],
        quote["low"],
        quote.get("volume", [])
    ):
        if close is None or high is None or low is None:
            continue

        candles.append({
            "close": float(close),
            "high": float(high),
            "low": float(low),
            "volume": float(volume or 0)
        })

    if len(candles) < 50:
        raise ValueError("Data emas tidak cukup")

    return build_technical(
        "GOLD / XAUUSD",
        "XAUUSD",
        candles
    )


# =========================================================
# ECONOMIC NEWS AND RSS
# =========================================================

RSS_FEEDS = {
    "Federal Reserve":
        "https://www.federalreserve.gov/feeds/press_all.xml",

    "BLS":
        "https://www.bls.gov/feed/news_release/rss.xml",

    "CoinDesk":
        "https://www.coindesk.com/arc/outboundfeeds/rss/"
}

MACRO_TERMS = [
    "CPI", "PPI", "NFP", "FOMC",
    "PCE", "GDP", "JOLTS",
    "JOBLESS CLAIMS", "FED",
    "INFLATION", "INFLASI",
    "INTEREST RATE", "SUКU BUNGA",
    "PAYROLLS", "UNEMPLOYMENT"
]


def read_rss(name, url, limit=5):
    try:
        root = ET.fromstring(
            get(url, timeout=20).content
        )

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

    except Exception as e:
        print("RSS ERROR:", name, str(e))
        return []


def news_report():
    output = ["📰 BERITA TERBARU\n"]

    for name, url in RSS_FEEDS.items():
        articles = read_rss(name, url, 4)

        if not articles:
            continue

        output.append(f"\n📌 {name}")

        for item in articles:
            output.append(
                f"\n• {item['title']}\n"
                f"{item['date']}\n"
                f"{item['link']}"
            )

    if len(output) == 1:
        return "Berita sedang tidak dapat diakses."

    return "\n".join(output)


def macro_report():
    output = [
        "🌎 FUNDAMENTAL EKONOMI\n",
        "Indikator penting:\n",
        "• CPI - Inflasi konsumen",
        "• PPI - Inflasi produsen",
        "• NFP - Tenaga kerja AS",
        "• FOMC - Kebijakan The Fed",
        "• PCE - Inflasi pilihan Fed",
        "• GDP - Pertumbuhan ekonomi",
        "• JOLTS - Lowongan kerja",
        "• Jobless Claims - Klaim pengangguran",
        "\n📅 KALENDER RESMI:",
        "BLS: https://www.bls.gov/schedule/",
        "Fed: https://www.federalreserve.gov/newsevents/calendar.htm",
        "BEA: https://www.bea.gov/news/schedule",
        "\n📰 RILIS TERBARU:"
    ]

    for name, url in RSS_FEEDS.items():
        if name == "CoinDesk":
            continue

        articles = read_rss(name, url, 10)

        for item in articles:
            title = item["title"].upper()

            if any(term in title for term in MACRO_TERMS):
                output.append(
                    f"\n• {item['title']}\n"
                    f"{item['link']}"
                )

    return "\n".join(output)


# =========================================================
# AIRDROP ANALYSIS
# =========================================================

def inspect_airdrop(url):
    parsed = urlparse(url)

    if parsed.scheme != "https":
        return (
            "⚠️ PERINGATAN\n"
            "Website tidak menggunakan HTTPS.\n"
            "Jangan hubungkan wallet atau masukkan data pribadi."
        )

    if not parsed.hostname:
        return "URL tidak valid."

    domain = parsed.hostname.lower()

    suspicious = [
        "claim-free",
        "wallet-connect-",
        "airdrop-gift",
        "free-token-claim",
        "verify-wallet"
    ]

    warnings = []

    if any(x in domain for x in suspicious):
        warnings.append("Domain mengandung pola mencurigakan.")

    if domain.endswith(".zip") or domain.endswith(".mov"):
        warnings.append("Ekstensi domain perlu diwaspadai.")

    try:
        response = S.get(
            url,
            timeout=15,
            allow_redirects=True,
            stream=True
        )

        final_url = response.url
        final_domain = urlparse(final_url).hostname or ""

        if urlparse(final_url).scheme != "https":
            warnings.append("Redirect menuju koneksi non-HTTPS.")

        content_type = response.headers.get(
            "Content-Type", ""
        ).lower()

        title = "Tidak ditemukan"
        description = "Tidak tersedia"

        if "text/html" in content_type:
            response.close()

            page = S.get(
                final_url,
                timeout=15
            )

            page.raise_for_status()

            source = page.text[:500000]

            title_match = re.search(
                r"<title[^>]*>(.*?)</title>",
                source,
                re.I | re.S
            )

            desc_match = re.search(
                r'<meta[^>]+name=["\']desc
