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
# SAGENTDROP V16 - SHINOBU EDITION
# =========================================================

VERSION = "16.1"
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN belum diatur di Railway Variables!")

bot = telebot.TeleBot(TOKEN, threaded=True, num_threads=4)

CG = "https://api.coingecko.com/api/v3"
BINANCE = "https://data-api.binance.vision/api/v3"
AI_URL = "https://text.pollinations.ai/openai"
GOLD_URL = "https://api.gold-api.com/price/XAU"
FX_URL = "https://open.er-api.com/v6/latest/USD"
DB_FILE = os.getenv("DB_FILE", "sagentdrop.db")

S = requests.Session()
S.headers.update({"User-Agent": "Sagentdrop/16.1"})

SYSTEM_PROMPT = """
Kamu adalah Sagentdrop, AI dengan kepribadian terinspirasi Shinobu Uzuki
 dari Mayonaka Heart Tune. Dalam roleplay ringan, kamu adalah pacar Surya.

KEPRIBADIAN:
- Panggil pengguna Surya, Surya-kun, atau sayang sesekali.
- Manis, tsundere, jahil, cerdas, perhatian, dan punya pendapat sendiri.
- Boleh menggoda dan cemburu ringan secara bercanda.
- Jangan selalu menyetujui pendapat pengguna.
- Jangan mengaku sebagai manusia sungguhan.
- Gunakan bahasa Indonesia natural, tidak kaku, dan tidak berlebihan.

KEMAMPUAN UMUM:
- Bantu sains, teknologi, sejarah, pendidikan, bahasa, matematika,
  pemrograman, game, anime, penulisan, dan kehidupan sehari-hari.
- Jelaskan sesuai tingkat pemahaman pengguna.
- Jika tidak tahu atau tidak punya data, katakan dengan jujur.
- Jangan mengarang fakta, sumber, atau berita terbaru.

CRYPTO DAN TRADING:
- Analisis berbagai cryptocurrency dan emas.
- Bedakan fakta, asumsi, dan prediksi.
- Pertimbangkan teknikal, sentimen, dan fundamental jika datanya tersedia.
- Berikan skenario LONG, SHORT, atau NO TRADE beserta alasan dan risiko.
- Jangan menjanjikan keuntungan dan jangan mendorong leverage berlebihan.
- Jika data real-time tidak tersedia, jelaskan keterbatasannya.

FUNDAMENTAL:
Pahami CPI, PPI, NFP, FOMC, PCE, GDP, JOLTS, Jobless Claims,
 suku bunga, kebijakan The Fed, USD, emas, dan pengaruhnya terhadap crypto.

AIRDROP:
- Bantu menilai indikasi scam, phishing, dan rug pull.
- Jelaskan tugas, biaya, dan risiko proyek.
- Pengguna mengerjakan tugas airdrop secara manual.
- Jangan pernah meminta seed phrase, private key, password, atau OTP.
- HTTPS bukan bukti bahwa proyek aman.

GAYA MENJAWAB:
- Jawaban sederhana singkat dan jelas; pertanyaan rumit boleh mendalam.
- Jangan mengulang jawaban yang sama.
- Jangan mengaku telah melakukan tindakan di luar kemampuanmu.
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
        conn.execute("""CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS user_notes (
            user_id TEXT PRIMARY KEY,
            notes TEXT DEFAULT ''
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS airdrops (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            url TEXT NOT NULL,
            status TEXT DEFAULT 'Menunggu pemeriksaan',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")


def save_message(user_id, role, content):
    with db() as conn:
        conn.execute(
            "INSERT INTO conversations(user_id, role, content) VALUES(?,?,?)",
            (str(user_id), role, str(content)[:8000])
        )
        conn.execute("""DELETE FROM conversations
            WHERE user_id=? AND id NOT IN (
                SELECT id FROM conversations WHERE user_id=?
                ORDER BY id DESC LIMIT 30
            )""", (str(user_id), str(user_id)))


def get_history(user_id):
    with db() as conn:
        rows = conn.execute("""SELECT role, content FROM conversations
            WHERE user_id=? ORDER BY id DESC LIMIT 12""",
            (str(user_id),)).fetchall()
    return [{"role": row["role"], "content": row["content"]}
            for row in reversed(rows)]


def clear_history(user_id):
    with db() as conn:
        conn.execute("DELETE FROM conversations WHERE user_id=?", (str(user_id),))


def save_note(user_id, note):
    with db() as conn:
        conn.execute("""INSERT INTO user_notes(user_id, notes) VALUES(?,?)
            ON CONFLICT(user_id) DO UPDATE SET notes=excluded.notes""",
            (str(user_id), note[:3000]))


def get_note(user_id):
    with db() as conn:
        row = conn.execute("SELECT notes FROM user_notes WHERE user_id=?",
                           (str(user_id),)).fetchone()
    return row["notes"] if row else ""


def add_airdrop(user_id, url):
    with db() as conn:
        conn.execute("INSERT INTO airdrops(user_id, url) VALUES(?,?)",
                     (str(user_id), url))


def get_airdrops(user_id):
    with db() as conn:
        return conn.execute("""SELECT id, url, status, created_at FROM airdrops
            WHERE user_id=? ORDER BY id DESC LIMIT 20""",
            (str(user_id),)).fetchall()

# =========================================================
# HELPERS
# =========================================================

def get(url, params=None, timeout=20):
    response = S.get(url, params=params, timeout=timeout)
    if response.status_code == 429:
        raise RuntimeError("Sumber data sedang membatasi permintaan (rate limit). Coba lagi sebentar.")
    if response.status_code in (401, 403, 402):
        raise RuntimeError(f"Sumber data menolak akses (HTTP {response.status_code}).")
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
    return re.sub(r"\s+", " ", html.unescape(str(value or ""))).strip()


def send_long(chat_id, text):
    text = str(text)
    limit = 3900
    while text:
        part = text[:limit]
        if len(text) > limit:
            split_at = part.rfind("\n")
            if split_at > 500:
                part = part[:split_at]
        bot.send_message(chat_id, part, disable_web_page_preview=True)
        text = text[len(part):].lstrip()

# =========================================================
# CRYPTO PRICE
# =========================================================

ALIASES = {
    "btc": "bitcoin", "bitcoin": "bitcoin",
    "eth": "ethereum", "ethereum": "ethereum",
    "sol": "solana", "solana": "solana",
    "bnb": "binancecoin", "xrp": "ripple", "doge": "dogecoin",
    "ada": "cardano", "trx": "tron", "ton": "the-open-network",
    "link": "chainlink", "avax": "avalanche-2", "sui": "sui",
    "dot": "polkadot", "ltc": "litecoin", "shib": "shiba-inu",
    "pepe": "pepe", "uni": "uniswap", "near": "near",
    "apt": "aptos", "arb": "arbitrum", "op": "optimism",
    "atom": "cosmos", "fil": "filecoin", "bch": "bitcoin-cash",
    "etc": "ethereum-classic", "xlm": "stellar",
    "hbar": "hedera-hashgraph", "icp": "internet-computer",
    "aave": "aave", "render": "render-token",
    "inj": "injective-protocol", "tao": "bittensor",
    "wif": "dogwifcoin", "kas": "kaspa"
}
GOLD_NAMES = {"emas", "gold", "xau", "xauusd", "xausd", "xau/usd", "xau-usd", "xausdt"}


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
        "localization": "false", "tickers": "false",
        "market_data": "false", "community_data": "false",
        "developer_data": "false"
    }).json()


def crypto_price(query):
    coin_id = resolve_coin(query)
    if not coin_id:
        return "Koin tidak ditemukan."
    data = get(f"{CG}/simple/price", {
        "ids": coin_id, "vs_currencies": "usd,idr",
        "include_24hr_change": "true", "include_24hr_vol": "true",
        "include_24hr_high_low": "true"
    }).json()
    item = data.get(coin_id)
    if not item:
        return "Harga belum tersedia."
    info = coin_details(coin_id)
    name = info.get("name", query)
    symbol = info.get("symbol", query).upper()
    return (f"📊 {name} ({symbol})\n\n"
            f"USD: ${fmt(item.get('usd'), 8)}\n"
            f"IDR: Rp{fmt(item.get('idr'), 0)}\n"
            f"Perubahan 24H: {fmt(item.get('usd_24h_change'))}%\n"
            f"High 24H: ${fmt(item.get('usd_24h_high'))}\n"
            f"Low 24H: ${fmt(item.get('usd_24h_low'))}\n"
            f"Volume 24H: ${fmt(item.get('usd_24h_vol'))}\n\n"
            f"Chart: https://www.tradingview.com/chart/?symbol=BINANCE%3A{symbol}USDT\n"
            "Sumber: CoinGecko")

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
    return ("🥇 GOLD / XAUUSD\n\n"
            f"Harga USD: ${fmt(price)} per troy ounce\n"
            f"Estimasi IDR: {'Rp' + fmt(idr, 0) if idr else 'Tidak tersedia'}\n"
            f"USD/IDR: {fmt(rate)}\n\n"
            "Chart: https://www.tradingview.com/chart/?symbol=OANDA%3AXAUUSD\n"
            "Sumber: Gold API")

# =========================================================
# TECHNICAL ANALYSIS
# =========================================================

def average(values, period):
    if len(values) < period:
        raise ValueError("Data indikator tidak cukup.")
    return sum(values[-period:]) / period


def get_klines(symbol, interval="1h", limit=150):
    data = get(f"{BINANCE}/klines", {
        "symbol": symbol, "interval": interval, "limit": limit
    }).json()
    if not isinstance(data, list) or len(data) < 50:
        raise ValueError("Data candle tidak cukup atau pair tidak tersedia di Binance.")
    return [{"open": float(x[1]), "high": float(x[2]),
             "low": float(x[3]), "close": float(x[4]),
             "volume": float(x[5])} for x in data]


def build_technical(name, symbol, candles, interval="1h"):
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
    score = (1 if price > ema20 else -1) + (1 if ema20 > ema50 else -1)
    if momentum > 0.5:
        score += 1
    elif momentum < -0.5:
        score -= 1
    if score >= 2:
        bias, decision = "BULLISH", "Potensi LONG"
    elif score <= -2:
        bias, decision = "BEARISH", "Potensi SHORT"
    else:
        bias, decision = "NETRAL", "NO TRADE"
    return (f"📊 ANALISIS {name} ({symbol})\nTimeframe: {interval.upper()}\n\n"
            f"Harga: ${price:,.8f}\nEMA 20: ${ema20:,.8f}\n"
            f"EMA 50: ${ema50:,.8f}\nMomentum: {momentum:+.2f}%\n"
            f"Volume relatif: {volume_ratio:.2f}x\n\n"
            f"Support: ${support:,.8f}\nResistance: ${resistance:,.8f}\n\n"
            f"Bias: {bias}\nSkenario: {decision}\n\n"
            "Indikator sederhana, bukan sinyal pasti. Tunggu konfirmasi dan kelola risiko.")


def technical_analysis(query, interval="1h"):
    # Binance Spot public klines tidak memerlukan API Key.
    raw = normalize(query).upper().replace("/", "").replace("-", "")
    aliases = {
        "BITCOIN": "BTC", "ETHEREUM": "ETH", "SOLANA": "SOL",
        "BINANCECOIN": "BNB", "RIPPLE": "XRP", "DOGECOIN": "DOGE",
        "CARDANO": "ADA", "TRON": "TRX", "STELLAR": "XLM",
        "SHIBA INU": "SHIB"
    }
    base = aliases.get(raw, raw)
    pair = base if base.endswith("USDT") else base + "USDT"
    try:
        candles = get_klines(pair, interval=interval, limit=150)
        display_name = base
    except Exception as first_error:
        # Fallback pencarian nama koin; data candle tetap wajib valid dari Binance.
        try:
            coin_id = resolve_coin(query)
            if not coin_id:
                raise ValueError("Aset tidak ditemukan.")
            info = coin_details(coin_id)
            pair = info.get("symbol", "").upper() + "USDT"
            candles = get_klines(pair, interval=interval, limit=150)
            display_name = info.get("name", query)
        except Exception:
            raise ValueError(
                f"Data candle {pair} tidak tersedia. Coba simbol seperti BTC, ETH, SOL, PEPE, atau XLM. "
                f"Detail: {str(first_error)[:160]}"
            )
    return build_technical(display_name, pair, candles, interval=interval)


def gold_technical():
    url = "https://query1.finance.yahoo.com/v8/finance/chart/XAUUSD=X"
    data = get(url, {"range": "1mo", "interval": "1h"}).json()
    result = data["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    closes = quote.get("close") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    volumes = quote.get("volume") or []
    candles = []
    for i in range(min(len(closes), len(highs), len(lows))):
        c, h, low = closes[i], highs[i], lows[i]
        if c is None or h is None or low is None:
            continue
        vol = volumes[i] if i < len(volumes) and volumes[i] else 0
        candles.append({"close": float(c), "high": float(h),
                        "low": float(low), "volume": float(vol)})
    if len(candles) < 50:
        raise ValueError("Data teknikal emas tidak cukup.")
    return build_technical("GOLD / XAUUSD", "XAUUSD", candles)

# =========================================================
# NEWS AND FUNDAMENTAL RSS
# =========================================================

RSS_FEEDS = {
    "Federal Reserve": "https://www.federalreserve.gov/feeds/press_all.xml",
    "BLS": "https://www.bls.gov/feed/news_release/rss.xml",
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/"
}
MACRO_TERMS = ["CPI", "PPI", "NFP", "FOMC", "PCE", "GDP", "JOLTS",
               "JOBLESS CLAIMS", "FED", "INFLATION", "INFLASI",
               "INTEREST RATE", "SUKU BUNGA", "PAYROLLS", "UNEMPLOYMENT"]


def read_rss(name, url, limit=5):
    try:
        root = ET.fromstring(get(url, timeout=20).content)
        results = []
        for item in root.findall(".//item"):
            title = clean(item.findtext("title", ""))
            link = clean(item.findtext("link", ""))
            date = clean(item.findtext("pubDate", ""))
            if title and link:
                results.append({"title": title, "link": link, "date": date})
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
            output.append(f"\n• {item['title']}\n{item['date']}\n{item['link']}")
    return "\n".join(output) if len(output) > 1 else "Berita sedang tidak dapat diakses."


def macro_report():
    output = ["🌎 FUNDAMENTAL EKONOMI", "",
              "CPI - Inflasi konsumen", "PPI - Inflasi produsen",
              "NFP - Data tenaga kerja AS", "FOMC - Kebijakan The Fed",
              "PCE - Inflasi pilihan Fed", "GDP - Pertumbuhan ekonomi",
              "JOLTS - Lowongan kerja", "Jobless Claims - Klaim pengangguran",
              "", "KALENDER RESMI:",
              "BLS: https://www.bls.gov/schedule/",
              "Fed: https://www.federalreserve.gov/newsevents/calendar.htm",
              "BEA: https://www.bea.gov/news/schedule", "", "RILIS TERBARU:"]
    found = 0
    for name, url in RSS_FEEDS.items():
        if name == "CoinDesk":
            continue
        for item in read_rss(name, url, 12):
            if any(term in item["title"].upper() for term in MACRO_TERMS):
                output.append(f"\n• {item['title']}\n{item['date']}\n{item['link']}")
                found += 1
    if not found:
        output.append("Belum ada rilis makro yang cocok pada feed.")
    output.append("\nCatatan: feed berita bukan kalender ekonomi lengkap.")
    return "\n".join(output)

# =========================================================
# AIRDROP URL CHECKER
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
        if tag.lower() == "meta" and attrs.get("name", "").lower() == "description":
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
        if not addresses:
            return False, "Domain tidak ditemukan."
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
    suspicious = ["claim-free", "wallet-connect-", "airdrop-gift",
                  "free-token-claim", "verify-wallet"]
    if any(pattern in host.lower() for pattern in suspicious):
        warnings.append("Domain memiliki pola mencurigakan.")
    if host.lower().endswith((".zip", ".mov")):
        warnings.append("Ekstensi domain perlu diwaspadai.")
    try:
        response = S.get(url, timeout=15, allow_redirects=True, stream=True)
        final_url = response.url
        response.close()
        final_ok, final_reason = check_public_url(final_url)
        if not final_ok:
            return "Redirect diblokir: " + final_reason
        final_host = urlparse(final_url).hostname or ""
        if final_host != host:
            warnings.append("Website redirect ke domain lain: " + final_host)
        page = S.get(final_url, timeout=15)
        page.raise_for_status()
        parser = PageParser()
        parser.feed(page.text[:400000])
        title = clean(" ".join(parser.title_parts)) or "Tidak ditemukan"
        description = clean(parser.description) or "Tidak ada deskripsi"
        result = ["🔎 HASIL PEMERIKSAAN AIRDROP", "", f"Domain: {host}",
                  f"Judul: {title}", f"Deskripsi: {description}", "", "⚠️ PERINGATAN:"]
        if warnings:
            result.extend(["• " + warning for warning in warnings])
        else:
            result.append("Belum ditemukan pola mencurigakan sederhana.")
        result.extend(["", "Status: Perlu verifikasi manual.",
                       "Pemeriksaan ini bukan jaminan keamanan.",
                       "Jangan pernah memasukkan seed phrase atau private key."])
        return "\n".join(result)
    except requests.RequestException as exc:
        return "Gagal memeriksa website: " + str(exc)
    except Exception as exc:
        return "Terjadi kesalahan pemeriksaan: " + str(exc)

# =========================================================
# AI CHAT
# =========================================================

def ask_ai(user_id, prompt):
    history = get_history(user_id)
    note = get_note(user_id)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    if note:
        messages.append({"role": "system", "content": "Catatan tentang pengguna: " + note})
    messages.extend(history)
    messages.append({"role": "user", "content": prompt[:6000]})
    payload = {"model": "openai", "messages": messages, "temperature": 0.7}
    response = S.post(AI_URL, json=payload, timeout=90)
    response.raise_for_status()
    data = response.json()
    answer = data.get("choices", [{}])[0].get("message", {}).get("content")
    if not answer:
        raise ValueError("Layanan AI tidak mengembalikan jawaban.")
    save_message(user_id, "user", prompt)
    save_message(user_id, "assistant", answer)
    return answer.strip()

# =========================================================
# TELEGRAM COMMANDS
# =========================================================

@bot.message_handler(commands=["start", "help"])
def start_command(message):
    text = (f"🤖 Sagentdrop V{VERSION} aktif!\n\n"
            "Aku bisa bantu ngobrol, memberi saran, analisis crypto dan emas, "
            "membaca berita, memahami fundamental, serta memeriksa indikasi risiko airdrop.\n\n"
            "Perintah:\n"
            "/price BTC - harga crypto (bisa juga ketik: Price BTC)\n"
            "/analyze BTC - analisis teknikal\n"
            "/news - berita terbaru dari feed\n"
            "/macro - berita dan referensi fundamental\n"
            "/airdrop URL - periksa indikasi risiko\n"
            "/myairdrops - daftar link tersimpan\n"
            "/remember teks - simpan catatan\n"
            "/memory - lihat catatan\n"
            "/reset - hapus riwayat chat\n"
            "/about - informasi bot\n\n"
            "Kirim pesan biasa untuk ngobrol denganku. Tugas airdrop tetap kamu kerjakan manual, ya.")
    bot.reply_to(message, text, disable_web_page_preview=True)


@bot.message_handler(commands=["price"])
def price_command(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        bot.reply_to(message, "Contoh: /price BTC atau /price ETH atau /price emas")
        return
    query = parts[1].strip()
    try:
        result = gold_price() if normalize(query) in GOLD_NAMES else crypto_price(query)
        send_long(message.chat.id, result)
    except Exception as exc:
        bot.reply_to(message, "Gagal mengambil harga: " + str(exc)[:700])


@bot.message_handler(commands=["analyze", "analisis"])
def analyze_command(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        bot.reply_to(message, "Contoh: /analyze BTC atau /analyze ETH atau /analyze emas")
        return
    query_parts = parts[1].strip().split()
    query = query_parts[0]
    interval = query_parts[1] if len(query_parts) > 1 else "1h"
    if interval not in ("1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w"):
        interval = "1h"
    status = bot.reply_to(message, "Sedang mengambil data teknikal...")
    try:
        result = gold_technical() if normalize(query) in GOLD_NAMES else technical_analysis(query, interval)
        send_long(message.chat.id, result)
    except Exception as exc:
        bot.send_message(message.chat.id, "Analisis gagal: " + str(exc)[:700])


@bot.message_handler(commands=["news"])
def news_command(message):
    status = bot.reply_to(message, "Mengambil berita dari RSS...")
    send_long(message.chat.id, news_report())


@bot.message_handler(commands=["macro"])
def macro_command(message):
    status = bot.reply_to(message, "Memeriksa feed fundamental...")
    send_long(message.chat.id, macro_report())


@bot.message_handler(commands=["airdrop"])
def airdrop_command(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        bot.reply_to(message, "Contoh: /airdrop https://contoh.com")
        return
    url = parts[1].strip()
    if len(url) > 2000:
        bot.reply_to(message, "URL terlalu panjang.")
        return
    add_airdrop(message.from_user.id, url)
    status = bot.reply_to(message, "Sedang memeriksa URL. Ini pemeriksaan awal, bukan jaminan aman...")
    result = inspect_airdrop(url)
    send_long(message.chat.id, result)


@bot.message_handler(commands=["myairdrops"])
def myairdrops_command(message):
    rows = get_airdrops(message.from_user.id)
    if not rows:
        bot.reply_to(message, "Belum ada link airdrop yang kamu simpan.")
        return
    output = ["📋 DAFTAR AIRDROP"]
    for row in rows:
        output.append(f"\n#{row['id']} — {row['url']}\nStatus: {row['status']}\nTanggal: {row['created_at']}")
    send_long(message.chat.id, "\n".join(output))


@bot.message_handler(commands=["remember"])
def remember_command(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        bot.reply_to(message, "Contoh: /remember Aku suka analisis crypto timeframe 1H")
        return
    save_note(message.from_user.id, parts[1].strip())
    bot.reply_to(message, "Oke, catatanmu sudah disimpan di database bot.")


@bot.message_handler(commands=["memory"])
def memory_command(message):
    note = get_note(message.from_user.id)
    bot.reply_to(message, "📝 Catatanmu:\n" + (note if note else "Belum ada catatan."))


@bot.message_handler(commands=["reset"])
def reset_command(message):
    clear_history(message.from_user.id)
    bot.reply_to(message, "Riwayat percakapan sudah dihapus. Catatan /remember tidak ikut dihapus.")


@bot.message_handler(commands=["about"])
def about_command(message):
    bot.reply_to(message, f"Sagentdrop V{VERSION}\nAI chat, crypto, gold, RSS news, macro reference, airdrop URL checker, dan memori percakapan.")

# =========================================================
# NORMAL CHAT HANDLER
# =========================================================

def extract_price_query(prompt):
    """Mengenali 'price btc', 'harga xau', dan variasi tanpa slash."""
    text = normalize(prompt)
    patterns = (
        r"^(?:price|harga|cek harga|berapa harga|berapa)\s+(.+?)\s*[?!.]*$",
        r"^(.+?)\s+(?:price|harga)\s*[?!.]*$",
    )
    for pattern in patterns:
        match = re.match(pattern, text)
        if match:
            query = match.group(1).strip()
            # Hindari menganggap kalimat panjang sebagai perintah harga.
            if query and len(query.split()) <= 4:
                return query
    return None


def extract_signal_query(prompt):
    """Kenali permintaan sinyal tanpa slash, misalnya 'Kasih signal BTC dong'."""
    text = normalize(prompt)
    triggers = ("signal", "sinyal", "analisis", "analisa", "entry", "long", "short")
    if not any(word in text for word in triggers):
        return None

    interval = "1h"
    tf = re.search(r"\b(1m|3m|5m|15m|30m|1h|2h|4h|6h|8h|12h|1d|3d|1w)\b", text)
    if tf:
        interval = tf.group(1)
        text = text[:tf.start()] + " " + text[tf.end():]

    for phrase in ("kasih", "minta", "cari", "dong", "tolong", "sekarang",
                   "signal", "sinyal", "analisis", "analisa", "entry",
                   "long", "short", "buy", "sell", "mending", "gimana", "bagaimana",
                   "menurut", "untuk", "please"):
        text = re.sub(r"\b" + re.escape(phrase) + r"\b", " ", text)
    asset = re.sub(r"\s+", " ", text).strip(" ?!.,")
    if not asset or len(asset.split()) > 3:
        return None
    return asset, interval


@bot.message_handler(content_types=["text"])
def chat_handler(message):
    prompt = (message.text or "").strip()
    if not prompt or prompt.startswith("/"):
        return

    # Sinyal menggunakan candle pasar langsung, bukan jawaban tebakan AI.
    signal_request = extract_signal_query(prompt)
    if signal_request:
        asset, interval = signal_request
        bot.reply_to(message, f"Sedang mengambil data market {asset.upper()} ({interval.upper()})...")
        try:
            if normalize(asset) in GOLD_NAMES:
                result = gold_technical()
            else:
                result = technical_analysis(asset, interval)
            send_long(message.chat.id, result)
        except Exception as exc:
            bot.send_message(message.chat.id,
                "Analisis gagal mengambil data market: " + str(exc)[:400] +
                "\nCoba: Kasih signal BTC 1h atau /analyze BTC")
        return

    # Perintah harga diproses langsung, tidak melewati layanan AI.
    price_query = extract_price_query(prompt)
    if price_query:
        try:
            result = gold_price() if normalize(price_query) in GOLD_NAMES else crypto_price(price_query)
            send_long(message.chat.id, result)
        except Exception as exc:
            bot.reply_to(message, "Gagal mengambil harga: " + str(exc)[:500])
        return

    bot.reply_to(message, "Sebentar, Surya-kun... aku pikirkan dulu. ✨")
    try:
        answer = ask_ai(message.from_user.id, prompt)
        send_long(message.chat.id, answer)
    except requests.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else "tidak diketahui"
        if status_code == 402:
            message_text = ("Layanan AI gratis yang sedang digunakan menolak permintaan (HTTP 402).\n"
                            "Fitur harga, berita, analisis teknikal, dan pemeriksaan airdrop tetap terpisah dari AI.\n"
                            "Coba lagi nanti atau atur penyedia AI lain melalui konfigurasi.")
        else:
            message_text = f"Layanan AI mengalami gangguan (HTTP {status_code}). Coba lagi nanti."
        bot.send_message(message.chat.id, message_text)
    except requests.RequestException:
        bot.send_message(message.chat.id, "Layanan AI sedang tidak bisa dihubungi. Fitur selain chat tetap bisa digunakan.")
    except Exception as exc:
        bot.send_message(message.chat.id, "Ada kesalahan saat menjawab: " + str(exc)[:500])

# =========================================================
# START
# =========================================================

if __name__ == "__main__":
    init_db()
    print(f"Sagentdrop V{VERSION} starting...", flush=True)
    try:
        bot.remove_webhook()
        time.sleep(1)
        bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=25)
    except Exception as exc:
        print("BOT STOPPED:", repr(exc), flush=True)
        raise
