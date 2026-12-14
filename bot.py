import io
import logging
import os
import wave
from collections import defaultdict

from google import genai
from google.genai import types
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ====== TOKENLAR (Railway'da Variables'ga qo'ysangiz, shu yerga yozish shart emas) ======
API_KEY = os.getenv("GEMINI\_API\_KEY")\`
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "9268629223:AAFtnYpIPmHKwcf01TGpqGUnqET-GhjCAtQ")
# =====================================================================================

CHAT_MODEL = "gemini-2.5-flash"
IMAGE_MODEL = "gemini-2.5-flash-image"
TTS_MODEL = "gemini-2.5-flash-preview-tts"
TTS_VOICE = "Kore"

DEFAULT_SYSTEM = "Sen foydali yordamchisan. Foydalanuvchi qaysi tilda yozsa, shu tilda javob ber."
MAX_HISTORY = 20

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

client = genai.Client(api_key=API_KEY)

history = defaultdict(list)  # uid -> [types.Content]
system_prompts = defaultdict(lambda: DEFAULT_SYSTEM)
models = defaultdict(lambda: CHAT_MODEL)


async def send_long(update: Update, text: str):
    for i in range(0, len(text), 4000):
        await update.message.reply_text(text[i : i + 4000])


async def ask_gemini(uid: int, parts: list) -> str:
    h = history[uid]
    h.append(types.Content(role="user", parts=parts))
    try:
        resp = await client.aio.models.generate_content(
            model=models[uid],
            contents=h,
            config=types.GenerateContentConfig(system_instruction=system_prompts[uid]),
        )
    except Exception:
        h.pop()  # xato bo'lsa tarixni buzmaslik uchun
        raise
    answer = resp.text or "(javob olinmadi)"
    h.append(types.Content(role="model", parts=[types.Part.from_text(text=answer)]))
    del h[:-MAX_HISTORY]
    while h and h[0].role != "user":
        h.pop(0)
    return answer


def pcm_to_wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(pcm)
    return buf.getvalue()


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Salom! Men Gemini asosidagi AI yordamchiman.\n\n"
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
            f"Joriy model: {models[uid]}\nMasalan: /model gemini-2.5-pro"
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
        resp = await client.aio.models.generate_content(
            model=IMAGE_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
        )
        sent = False
        for part in resp.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                await update.message.reply_photo(io.BytesIO(part.inline_data.data))
                sent = True
        if not sent:
            await update.message.reply_text("Rasm yaratilmadi. Tavsifni o'zgartirib ko'ring.")
    except Exception as e:
        log.exception("image error")
        await update.message.reply_text(f"Rasm yaratish ishlamadi: {e}")


async def tts_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = " ".join(ctx.args)
    if not text:
        await update.message.reply_text("Masalan: /tts Salom, qalaysiz?")
        return
    await update.message.chat.send_action(ChatAction.RECORD_VOICE)
    try:
        resp = await client.aio.models.generate_content(
            model=TTS_MODEL,
            contents=text,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=TTS_VOICE)
                    )
                ),
            ),
        )
        pcm = resp.candidates[0].content.parts[0].inline_data.data
        wav = io.BytesIO(pcm_to_wav(pcm))
        wav.name = "speech.wav"
        await update.message.reply_audio(wav)
    except Exception as e:
        log.exception("tts error")
        await update.message.reply_text(f"Ovozga aylantirish ishlamadi: {e}")


async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        answer = await ask_gemini(
            update.effective_user.id, [types.Part.from_text(text=update.message.text)]
        )
        await send_long(update, answer)
    except Exception as e:
        log.exception("chat error")
        await update.message.reply_text(f"Xato: {e}")


async def on_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        file = await update.message.photo[-1].get_file()
        data = bytes(await file.download_as_bytearray())
        caption = update.message.caption or "Bu rasmda nima bor? Batafsil tushuntir."
        parts = [
            types.Part.from_bytes(data=data, mime_type="image/jpeg"),
            types.Part.from_text(text=caption),
        ]
        answer = await ask_gemini(update.effective_user.id, parts)
        await send_long(update, answer)
    except Exception as e:
        log.exception("vision error")
        await update.message.reply_text(f"Xato: {e}")


async def on_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        file = await update.message.voice.get_file()
        data = bytes(await file.download_as_bytearray())
        tr = await client.aio.models.generate_content(
            model=CHAT_MODEL,
            contents=[
                types.Part.from_bytes(data=data, mime_type="audio/ogg"),
                "Bu audioni so'zma-so'z matnga o'gir. Faqat matnning o'zini yoz.",
            ],
        )
        text = (tr.text or "").strip()
        if not text:
            await update.message.reply_text("Ovozni tushunib bo'lmadi.")
            return
        await update.message.reply_text(f"🎤 {text}")
        answer = await ask_gemini(update.effective_user.id, [types.Part.from_text(text=text)])
        await send_long(update, answer)
    except Exception as e:
        log.exception("voice error")
        await update.message.reply_text(f"Xato: {e}")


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
        task = update.message.caption or "Shu fayl mazmunini qisqacha xulosa qil."
        if name.endswith(".pdf"):
            parts = [
                types.Part.from_bytes(data=data, mime_type="application/pdf"),
                types.Part.from_text(text=task),
            ]
        else:
            text = data.decode("utf-8", errors="ignore")[:100000]
            parts = [types.Part.from_text(text=f"{task}\n\n--- FAYL ---\n{text}")]
        answer = await ask_gemini(update.effective_user.id, parts)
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
