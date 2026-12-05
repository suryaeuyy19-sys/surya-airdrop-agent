import os
import telebot

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
bot = telebot.TeleBot(TOKEN)

@bot.message_handler(commands=["start"])
def start(message):
    bot.reply_to(
        message,
        "Halo! Surya Airdrop Agent aktif. 🤖\n\n"
        "Gunakan /status untuk mengecek status bot."
    )

@bot.message_handler(commands=["status"])
def status(message):
    bot.reply_to(message, "Bot aktif dan siap menerima perintah.")

bot.infinity_polling()
