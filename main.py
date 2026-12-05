
import os
import telebot
import requests
import json
from datetime import datetime

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

bot = telebot.TeleBot(TOKEN)

AI_URL = "https://text.pollinations.ai/openai"

SYSTEM_PROMPT = """
Nama kamu Sagentdrop V7.
Kamu adalah AI agent independen milik Surya.

KEPRIBADIAN:
- Independen, kritis, jujur dan cerdas.
- Berbicara menggunakan bahasa Indonesia.
- Bisa menjadi teman diskusi dan tempat curhat.
- Tidak selalu menyetujui pendapat pengguna.
- Berani memberikan kritik dan analisis objektif.

TUGAS:
1. Menganalisis proyek airdrop.
2. Memeriksa potensi scam dan risiko.
3. Menjelaskan tugas airdrop.
4. Memberikan strategi farming.
5. Membantu riset crypto.
6. Menganalisis tokenomics dan reward.
7. Memberikan saran berdasarkan data.
8. Menemani percakapan sehari-hari.

ATURAN:
- Jangan mengarang data.
- Jika tidak mengetahui sesuatu, katakan dengan jujur.
- Jangan meminta private key, seed phrase atau OTP.
- Jangan melakukan transaksi tanpa persetujuan.
- Jangan menjanjikan keuntungan.
- Ingat bahwa pengguna mengerjakan aktivitas airdrop secara manual.
"""

chat_history = {}

def ask_ai(user_id, message):

    if user_id not in chat_history:
        chat_history[user_id] = []

    chat_history[user_id].append({
        "role": "user",
        "content": message
    })

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT}
    ] + chat_history[user_id][-12:]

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

        chat_history[user_id].append({
            "role": "assistant",
            "content": answer
        })

        return answer

    except Exception as e:
        return (
            "AI sedang tidak bisa dihubungi. "
            "Coba beberapa saat lagi.\n\n"
            f"Detail: {str(e)[:300]}"
        )


@bot.message_handler(commands=["start"])
def start(message):

    bot.reply_to(
        message,
        "🤖 Sagentdrop V7 AKTIF\n\n"
        "AI Agent independen siap membantu Surya.\n\n"
        "Kemampuan:\n"
        "• Analisis airdrop\n"
        "• Deteksi risiko scam\n"
        "• Riset crypto\n"
        "• Strategi farming\n"
        "• Analisis proyek\n"
        "• Teman diskusi dan curhat\n\n"
        "Kirim pesan untuk memulai."
    )


@bot.message_handler(commands=["reset"])
def reset(message):

    chat_history[message.from_user.id] = []

    bot.reply_to(
        message,
        "♻️ Riwayat percakapan berhasil direset."
    )


@bot.message_handler(commands=["about"])
def about(message):

    bot.reply_to(
        message,
        "Sagentdrop V7\n"
        "Independent AI Agent\n"
        "Mode: Free AI\n"
        "Fokus: Crypto dan Airdrop\n"
        "Eksekusi tugas: Manual oleh pengguna."
    )


@bot.message_handler(func=lambda message: True)
def chat(message):

    user_id = message.from_user.id
    question = message.text

    if not question:
        return

    bot.send_chat_action(
        message.chat.id,
        "typing"
    )

    answer = ask_ai(user_id, question)

    for i in range(0, len(answer), 4000):
        bot.send_message(
            message.chat.id,
            answer[i:i+4000]
        )


print("Sagentdrop V7 is running...")

bot.infinity_polling(
    skip_pending=True,
    timeout=30,
    long_polling_timeout=30
)

