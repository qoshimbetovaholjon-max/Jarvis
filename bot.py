import base64
import io
import logging
from collections import defaultdict

from openai import AsyncOpenAI
from pypdf import PdfReader
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ====== SHU IKKI QATORNI O'ZGARTIRING ======
API_KEY = "xpl_978afcf5afae52a49df2e4c77cb99d51f26cafd3"
TELEGRAM_TOKEN = "9268629223:AAFtnYpIPmHKwcf01TGpqGUnqET-GhjCAtQ"
# ===========================================

BASE_URL = "https://api.experientiallabs.ai/v1"

# Modellar nomini platformadagi ro'yxatdan tekshirib, kerak bo'lsa almashtiring
CHAT_MODEL = "glm-5.3-flash"    # arzon va rasm tushunadi
IMAGE_MODEL = "gpt-image-1"     # platforma qo'llab-quvvatlasa ishlaydi
TTS_MODEL = "tts-1"             # platforma qo'llab-quvvatlasa ishlaydi
STT_MODEL = "whisper-1"         # platforma qo'llab-quvvatlasa ishlaydi

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

client = AsyncOpenAI(api_key=API_KEY, base_url=BASE_URL)

DEFAULT_SYSTEM = "Sen foydali yordamchisan. Foydalanuvchi qaysi tilda yozsa, shu tilda javob ber."
MAX_HISTORY = 20

history = defaultdict(list)
system_prompts = defaultdict(lambda: DEFAULT_SYSTEM)
models = defaultdict(lambda: CHAT_MODEL)


async def send_long(update: Update, text: str):
    for i in range(0, len(text), 4000):
        await update.message.reply_text(text[i : i + 4000])


async def ask_gpt(uid: int, user_content) -> str:
    history[uid].append({"role": "user", "content": user_content})
    history[uid] = history[uid][-MAX_HISTORY:]
    messages = [{"role": "system", "content": system_prompts[uid]}] + history[uid]
    resp = await client.chat.completions.create(model=models[uid], messages=messages)
    answer = resp.choices[0].message.content or ""
    history[uid].append({"role": "assistant", "content": answer})
    return answer


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Salom! Men AI yordamchiman.\n\n"
        "• Matn yozing — javob beraman\n"
        "• Rasm yuboring — tahlil qilaman\n"
        "• Ovozli xabar yuboring — matnga o'girib javob beraman\n"
        "• PDF/TXT yuboring — xulosa qilaman\n\n"
        "/image <tavsif> — rasm yaratish\n"
        "/tts <matn> — matnni ovozga aylantirish\n"
        "/persona <matn> — bot xarakterini o'zgartirish\n"
        "/model <nom> — modelni almashtirish\n"
        "/reset — suhbatni tozalash"
    )


async def reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    history[update.effective_user.id].clear()
    await update.message.reply_text("Suhbat tozalandi.")


async def persona(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = " ".join(ctx.args)
    system_prompts[uid] = text or DEFAULT_SYSTEM
    history[uid].clear()
    await update.message.reply_text("Xarakter yangilandi." if text else "Standart holatga qaytdi.")


async def model_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not ctx.args:
        await update.message.reply_text(
            f"Joriy model: {models[uid]}\nMasalan: /model deepseek-v4-flash"
        )
        return
    models[uid] = ctx.args[0]
    await update.message.reply_text(f"Model: {ctx.args[0]}")


async def image_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    prompt = " ".join(ctx.args)
    if not prompt:
        await update.message.reply_text("Masalan: /image tog'lar ustida quyosh botishi")
        return
    await update.message.chat.send_action(ChatAction.UPLOAD_PHOTO)
    try:
        r = await client.images.generate(model=IMAGE_MODEL, prompt=prompt, size="1024x1024")
        item = r.data[0]
        if getattr(item, "b64_json", None):
            await update.message.reply_photo(io.BytesIO(base64.b64decode(item.b64_json)))
        else:
            await update.message.reply_photo(item.url)
    except Exception as e:
        log.exception("image error")
        await update.message.reply_text(f"Rasm yaratish ishlamadi (model qo'llab-quvvatlanmasligi mumkin): {e}")


async def tts_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = " ".join(ctx.args)
    if not text:
        await update.message.reply_text("Masalan: /tts Salom, qalaysiz?")
        return
    await update.message.chat.send_action(ChatAction.RECORD_VOICE)
    try:
        r = await client.audio.speech.create(
            model=TTS_MODEL, voice="alloy", input=text, response_format="opus"
        )
        await update.message.reply_voice(io.BytesIO(r.content))
    except Exception as e:
        log.exception("tts error")
        await update.message.reply_text(f"Ovozga aylantirish ishlamadi: {e}")


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        answer = await ask_gpt(update.effective_user.id, update.message.text)
        await send_long(update, answer)
    except Exception as e:
        log.exception("chat error")
        await update.message.reply_text(f"Xato: {e}")


async def on_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        file = await update.message.photo[-1].get_file()
        data = bytes(await file.download_as_bytearray())
        b64 = base64.b64encode(data).decode()
        caption = update.message.caption or "Bu rasmda nima bor? Batafsil tushuntir."
        content = [
            {"type": "text", "text": caption},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ]
        answer = await ask_gpt(update.effective_user.id, content)
        await send_long(update, answer)
    except Exception as e:
        log.exception("vision error")
        await update.message.reply_text(f"Xato (model rasmni qo'llamasligi mumkin): {e}")


async def on_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        file = await update.message.voice.get_file()
        data = bytes(await file.download_as_bytearray())
        tr = await client.audio.transcriptions.create(model=STT_MODEL, file=("voice.ogg", data))
        await update.message.reply_text(f"🎤 {tr.text}")
        answer = await ask_gpt(update.effective_user.id, tr.text)
        await send_long(update, answer)
    except Exception as e:
        log.exception("voice error")
        await update.message.reply_text(f"Ovozni o'girish ishlamadi: {e}")


async def on_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    doc = update.message.document
    name = (doc.file_name or "").lower()
    if not name.endswith((".pdf", ".txt", ".md", ".csv", ".py", ".json")):
        await update.message.reply_text("Faqat PDF va matnli fayllar qo'llab-quvvatlanadi.")
        return
    if doc.file_size and doc.file_size > 15 * 1024 * 1024:
        await update.message.reply_text("Fayl juda katta (15 MB gacha).")
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        file = await doc.get_file()
        data = bytes(await file.download_as_bytearray())
        if name.endswith(".pdf"):
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
        else:
            text = data.decode("utf-8", errors="ignore")
        text = text[:60000]
        task = update.message.caption or "Shu fayl mazmunini qisqacha xulosa qil."
        answer = await ask_gpt(update.effective_user.id, f"{task}\n\n--- FAYL ---\n{text}")
        await send_long(update, answer)
    except Exception as e:
        log.exception("document error")
        await update.message.reply_text(f"Xato: {e}")


def main():
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("persona", persona))
    app.add_handler(CommandHandler("model", model_cmd))
    app.add_handler(CommandHandler("image", image_cmd))
    app.add_handler(CommandHandler("tts", tts_cmd))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.VOICE, on_voice))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot ishga tushdi")
    app.run_polling()


if __name__ == "__main__":
    main()
