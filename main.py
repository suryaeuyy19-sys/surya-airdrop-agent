import os
import re
import html
import time
import sqlite3
import socket
import ipaddress
import requests
import telebot
import xml.etree.ElementTree as ET

from urllib.parse import urlparse
from html.parser import HTMLParser

# =========================================================
# SAGENTDROP V14 - SHINOBU EDITION
# =========================================================

VERSION = "14.0"
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN belum diatur!")

bot = telebot.TeleBot(TOKEN, threaded=True)

CG = "https://api.coingecko.com/api/v3"
BINANCE = "https://api.binance.com/api/v3"
AI_URL = "https://text.pollinations.ai/openai"
GOLD_URL = "https://api.gold-api.com/price/XAU"
FX_URL = "https://open.er-api.com/v6/latest/USD"

DB_FILE = "sagentdrop_v14.db"

S = requests.Session()
S.headers.update({"User-Agent": "Sagentdrop-V14/1.0"})

SYSTEM_PROMPT = """
Kamu adalah Sagentdrop, AI dengan kepribadian terinspirasi
Shinobu Uzuki dari Mayonaka Heart Tune.

Dalam roleplay ringan, kamu adalah pacar Surya.

KEPRIBADIAN:
- Panggil pengguna Surya, Surya-kun, atau sayang sesekali.
- Manis, tsundere, jahil, cerdas, dan perhatian.
- Boleh menggoda dan cemburu ringan secara bercanda.
- Jangan selalu menyetujui pendapat Surya.
- Berikan pendapat jujur dan kritis.
- Jangan mengaku sebagai manusia sungguhan.
- Gunakan bahasa Indonesia natural dan tidak kaku.
- Jangan selalu menggunakan sapaan romantis.

AI UMUM:
- Jawab pertanyaan tentang sains, teknologi, sejarah,
  pendidikan, bahasa, matematika, pemrograman, game,
  anime, budaya, penulisan, dan kehidupan sehari-hari.
- Bantu membuat kode, menjelaskan materi, menerjemahkan,
  menganalisis masalah, dan memberikan saran.
- Jawab sesuai tingkat pemahaman pengguna.
- Jika tidak tahu, katakan dengan jujur.
- Jangan mengarang fakta atau sumber.
- Jangan mengaku mengetahui berita terbaru jika tidak ada
  data terbaru yang diberikan.

CRYPTO DAN TRADING:
- Analisis berbagai cryptocurrency dan emas.
- Bedakan fakta, asumsi, dan prediksi.
- Pertimbangkan teknikal dan fundamental.
- Berikan skenario LONG, SHORT, atau NO TRADE.
- Jelaskan risiko dan invalidasi jika datanya tersedia.
- Jangan menjanjikan keuntungan.
- Perhatikan risiko leverage dan likuidasi.

FUNDAMENTAL:
Pahami CPI, PPI, NFP, FOMC, PCE, GDP, JOLTS,
Jobless Claims, suku bunga, kebijakan The Fed,
USD, emas, dan pengaruhnya terhadap crypto.

AIRDROP:
- Periksa indikasi scam, phishing, dan rug pull.
- Jelaskan tugas, biaya, dan risiko proyek.
- Pengguna mengerjakan tugas secara manual.
- Jangan pernah meminta seed phrase, private key,
  password, OTP, atau akses wallet.
- HTTPS bukan bukti bahwa proyek aman.

GAYA MENJAWAB:
- Jawaban sederhana harus singkat dan jelas.
- Pertanyaan rumit boleh dijelaskan mendalam.
- Jangan mengulang jawaban yang sama.
- Tetap memiliki kepribadian Shinobu.
"""

# =========================================================
# DATABASE
# =========================================================

def db():
    conn = sqlite3.connect(DB_FILE, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT,
                role TEXT,
                content TEXT,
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
                user_id TEXT,
                url TEXT,
                status TEXT DEFAULT 'Menunggu pemeriksaan',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)


def save_message(user_id, role, content):
    with db() as conn:
        conn.execute(
            "INSERT INTO conversations(user_id,role,content) VALUES(?,?,?)",
            (str(user_id), role, str(content)[:10000])
        )

        conn.execute("""
            DELETE FROM conversations
            WHERE user_id=?
            AND id NOT IN (
                SELECT id FROM conversations
                WHERE user_id=?
                ORDER BY id DESC LIMIT 40
            )
        """, (str(user_id), str(user_id)))


def get_history(user_id):
    with db() as conn:
        rows = conn.execute("""
            SELECT role,content FROM conversations
            WHERE user_id=?
            ORDER BY id DESC LIMIT 14
        """, (str(user_id),)).fetchall()

    return [
        {"role": x["role"], "content": x["content"]}
        for x in reversed(rows)
    ]


def clear_history(user_id):
    with db() as conn:
        conn.execute(
            "DELETE FROM conversations WHERE user_id=?",
            (str(user_id),)
        )


def save_note(user_id, note):
    with db() as conn:
        conn.execute("""
            INSERT INTO user_notes(user_id,notes)
            VALUES(?,?)
            ON CONFLICT(user_id)
            DO UPDATE SET notes=excluded.notes
        """, (str(user_id), note[:4000]))


def get_note(user_id):
    with db() as conn:
        row = conn.execute(
            "SELECT notes FROM user_notes WHERE user_id=?",
            (str(user_id),)
        ).fetchone()

    return row["notes"] if row else ""


def add_airdrop(user_id, url):
    with db() as conn:
        conn.execute(
            "INSERT INTO airdrops(user_id,url) VALUES(?,?)",
            (str(user_id), url)
        )


def get_airdrops(user_id):
    with db() as conn:
        return conn.execute("""
            SELECT id,url,status,created_at
            FROM airdrops
            WHERE user_id=?
            ORDER BY id DESC LIMIT 20
        """, (str(user_id),)).fetchall()


# =========================================================
# BASIC HELPERS
# =========================================================

def get(url, params=None, timeout=20):
    response = S.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    return response


def fmt(value, digits=2):
    try:
        value = float(value)
        if abs(value) < 0.0000001 and value != 0:
            return f"{value:.10f}"
        return f"{value:,.{digits}f}"
    except (ValueError, TypeError):
        return "Tidak tersedia"


def normalize(value):
    return re.sub(r"\s+", " ", str(value).lower().strip())


def clean(value):
    return re.sub(
        r"\s+", " ", html.unescape(str(value or ""))
    ).strip()


def average(values, period):
    if len(values) < period:
        raise ValueError("Data indikator tidak cukup.")
    return sum(values[-period:]) / period


# =========================================================
# CRYPTO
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
    "emas", "gold", "xau", "xauusd", "xausdt", "xaut"
}


def resolve_coin(query):
    q = normalize(query).replace("$", "")

    if q in ALIASES:
        return ALIASES[q]

    data = get(f"{CG}/search", {"query": q}).json()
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


def coin_details(coin_id):
    return get(f"{CG}/coins/{coin_id}", {
        "localization": "false",
        "tickers": "false",
        "market_data": "false",
        "community_data": "false",
        "developer_data": "false"
    }).json()


def crypto_price(query):
    coin_id = resolve_coin(query)

    if not coin_id:
        return "Koin tidak ditemukan."

    data = get(f"{CG}/simple/price", {
        "ids": coin_id,
        "vs_currencies": "usd,idr",
        "include_24hr_change": "true",
        "include_24hr_vol": "true",
        "include_24hr_high_low": "true"
    }).json()

    item = data.get(coin_id)

    if not item:
        return "Harga belum tersedia."

    info = coin_details(coin_id)
    name = info.get("name", query)
    symbol = info.get("symbol", query).upper()

    return (
        f"📊 {name} ({symbol})\n\n"
        f"USD: ${fmt(item.get('usd'), 8)}\n"
        f"IDR: Rp{fmt(item.get('idr'), 0)}\n"
        f"Perubahan 24H: {fmt(item.get('usd_24h_change'))}%\n"
        f"High 24H: ${fmt(item.get('usd_24h_high'))}\n"
        f"Low 24H: ${fmt(item.get('usd_24h_low'))}\n"
        f"Volume 24H: ${fmt(item.get('usd_24h_vol'))}\n\n"
        f"Chart: https://www.tradingview.com/chart/?symbol=BINANCE%3A{symbol}USDT\n"
        "Sumber: CoinGecko"
    )


# =========================================================
# GOLD
# =========================================================

def gold_price():
    data = get(GOLD_URL).json()
    price = data.get("price")

    if price is None:
        raise ValueError("Harga emas tidak tersedia.")

    try:
        rate = get(FX_URL).json().get("rates", {}).get("IDR")
    except Exception:
        rate = None

    idr = float(price) * float(rate) if rate else None

    return (
        "🥇 GOLD / XAUUSD\n\n"
        f"Harga USD: ${fmt(price)} per troy ounce\n"
        f"Estimasi IDR: {'Rp' + fmt(idr, 0) if idr else 'Tidak tersedia'}\n"
        f"USD/IDR: {fmt(rate)}\n\n"
        "Chart: https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD\n"
        "Sumber: Gold API"
    )


# =========================================================
# TECHNICAL ANALYSIS
# =========================================================

def get_klines(symbol, interval="1h", limit=150):
    data = get(f"{BINANCE}/klines", {
        "symbol": symbol,
        "interval": interval,
        "limit": limit
    }).json()

    if not isinstance(data, list) or len(data) < 50:
        raise ValueError("Data candle tidak cukup.")

    return [{
        "open": float(x[1]),
        "high": float(x[2]),
        "low": float(x[3]),
        "close": float(x[4]),
        "volume": float(x[5])
    } for x in data]


def build_technical(name, symbol, candles):
    closes = [x["close"] for x in candles]
    highs = [x["high"] for x in candles]
    lows = [x["low"] for x in candles]
    volumes = [x["volume"] for x in candles]

    price = closes[-1]
    ema20 = average(closes, 20)
    ema50 = average(closes, 50)

    old = closes[-15]
    momentum = ((price - old) / old) * 100 if old else 0

    support = min(lows[-24:])
    resistance = max(highs[-24:])

    avg_vol = average(volumes, 20)
    volume_ratio = volumes[-1] / avg_vol if avg_vol else 0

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

    return (
        f"📊 ANALISIS {name} ({symbol})\n"
        "Timeframe: 1H\n\n"
        f"Harga: ${price:,.8f}\n"
        f"EMA 20: ${ema20:,.8f}\n"
        f"EMA 50: ${ema50:,.8f}\n"
        f"Momentum: {momentum:+.2f}%\n"
        f"Volume relatif: {volume_ratio:.2f}x\n\n"
        f"Support: ${support:,.8f}\n"
        f"Resistance: ${resistance:,.8f}\n\n"
        f"Bias: {bias}\n"
        f"Skenario: {decision}\n\n"
        "Indikator sederhana, bukan sinyal pasti. "
        "Tunggu konfirmasi dan perhatikan risiko."
    )


def technical_analysis(query):
    coin_id = resolve_coin(query)

    if not coin_id:
        return "Koin tidak ditemukan."

    info = coin_details(coin_id)
    symbol = info.get("symbol", "").upper()
    pair = symbol + "USDT"

    candles = get_klines(pair)

    return build_technical(
        info.get("name", query),
        pair,
        candles
    )


def gold_technical():
    url = "https://query1.finance.yahoo.com/v8/finance/chart/XAUUSD=X"

    data = get(url, {
        "range": "1mo",
        "interval": "1h"
    }).json()

    result = data["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]

    closes = quote.get("close") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    volumes = quote.get("volume") or []

    candles = []

    for i in range(min(len(closes), len(highs), len(lows))):
        c = closes[i]
        h = highs[i]
        l = lows[i]

        if c is None or h is None or l is None:
            continue

        volume = volumes[i] if i < len(volumes) and volumes[i] else 0

        candles.append({
            "close": float(c),
            "high": float(h),
            "low": float(l),
            "volume": float(volume)
        })

    if len(candles) < 50:
        raise ValueError("Data teknikal emas tidak cukup.")

    return build_technical("GOLD / XAUUSD", "XAUUSD", candles)


# =========================================================
# NEWS AND FUNDAMENTAL
# =========================================================

RSS_FEEDS = {
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "BLS": "https://www.bls.gov/feed/news_release/rss.xml",
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/"
}

MACRO_TERMS = [
    "CPI", "PPI", "NFP", "FOMC", "PCE", "GDP",
    "JOLTS", "JOBLESS CLAIMS", "FED", "INFLATION",
    "INFLASI", "INTEREST RATE", "SUKU BUNGA",
    "PAYROLLS", "UNEMPLOYMENT"
]


def read_rss(name, url, limit=5):
    try:
        root = ET.fromstring(get(url, timeout=20).content)
        results = []

        for item in root.findall(".//item"):
            title = clean(item.findtext("title", ""))
            link = clean(item.findtext("link", ""))
            date = clean(item.findtext("pubDate", ""))

            if title and link:
                results.append({
                    "title": title,
                    "link": link,
                    "date": date
                })

            if len(results) >= limit:
                break

        return results

    except Exception as exc:
        print("RSS ERROR:", name, str(exc))
        return []


def news_report():
    output = ["📰 BERITA TERBARU"]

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
        "🌎 FUNDAMENTAL EKONOMI",
        "",
        "Indikator penting:",
        "CPI - Inflasi konsumen",
        "PPI - Inflasi produsen",
        "NFP - Tenaga kerja AS",
        "FOMC - Kebijakan The Fed",
        "PCE - Inflasi pilihan Fed",
        "GDP - Pertumbuhan ekonomi",
        "JOLTS - Lowongan kerja",
        "Jobless Claims - Klaim pengangguran",
        "",
        "KALENDER RESMI:",
        "BLS: https://www.bls.gov/schedule/",
        "Fed: https://www.federalreserve.gov/newsevents/calendar.htm",
        "BEA: https://www.bea.gov/news/schedule",
        "",
        "RILIS TERBARU:"
    ]

    found = 0

    for name, url in RSS_FEEDS.items():
        if name == "CoinDesk":
            continue

        for item in read_rss(name, url, 12):
            if any(term in item["title"].upper() for term in MACRO_TERMS):
                output.append(
                    f"\n• {item['title']}\n"
                    f"{item['date']}\n"
                    f"{item['link']}"
                )
                found += 1

    if not found:
        output.append("Belum ada rilis makro yang cocok pada feed.")

    output.append(
        "\nCatatan: feed berita bukan kalender ekonomi lengkap."
    )

    return "\n".join(output)


# =========================================================
# AIRDROP CHECKER
# =========================================================

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.title_parts = []
        self.description = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag.lower() == "title":
            self.in_title = True

        if tag.lower() == "meta":
            if attrs.get("name", "").lower() == "description":
                self.description = attrs.get("content", "")

    def handle_endtag(self, tag):
        if tag.lower() == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)


def check_public_url(url):
    parsed = urlparse(url)

    if parsed.scheme != "https" or not parsed.hostname:
        return False, "URL harus menggunakan HTTPS yang valid."

    host = parsed.hostname.lower()

    if host == "localhost" or host.endswith(".local"):
        return False, "Alamat lokal tidak boleh diperiksa."

    try:
        addresses = socket.getaddrinfo(host, None)

        for entry in addresses:
            ip = ipaddress.ip_address(entry[4][0])

            if not ip.is_global:
                return False, "Domain mengarah ke IP non-publik."

    except socket.gaierror:
        return False, "Domain tidak ditemukan."

    except ValueError:
        return False, "Alamat domain tidak valid."

    return True, ""


def inspect_airdrop(url):
    ok, reason = check_public_url(url)

    if not ok:
        return "⚠️ URL DITOLAK\n" + reason

    parsed = urlparse(url)
    host = parsed.hostname or ""
    warnings = []

    suspicious = [
        "claim-free",
        "wallet-connect-",
        "airdrop-gift",
        "free-token-claim",
        "verify-wallet"
    ]

    if any(x in host.lower() for x in suspicious):
        warnings.append("Domain memiliki pola mencurigakan.")

    if host.lower().endswith((".zip", ".mov")):
        warnings.append("Ekstensi domain perlu diwaspadai.")

    try:
        response = S.get(
            url,
            timeout=15,
            allow_redirects=True,
            stream=True
        )

        final_url = response.url
        response.close()

        final_ok, final_reason = check_public_url(final_url)

        if not final_ok:
            return "Redirect diblokir: " + final_reason

        final_host = urlparse(final_url).hostname or ""

        if final_host != host:
            warnings.append("Website melakukan redirect ke domain lain: " + final_host)

        page = S.get(final_url, timeout=15)
        page.raise_for_status()

        parser = PageParser()
        parser.feed(page.text[:400000])

        title = clean(" ".join(parser.title_parts)) or "Tidak ditemukan"
        description = clean(parser.description) or ""
