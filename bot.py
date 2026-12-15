import html
import io
import logging
import os
import re
import urllib.parse
import wave
from collections import defaultdict

import httpx
from google import genai
from google.genai import types
from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ====== TOKENLAR (Railway'da Variables'ga qo'ysangiz, shu yerga yozish shart emas) ======
API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", ""9268629223:AAFtnYpIPmHKwcf01TGpqGUnqET-GhjCAt")
# =====================================================================================

CHAT_MODEL = "gemini-3.5-flash-lite"
IMAGE_MODEL = "gemini-3.1-flash-image"
TTS_VOICE = "Kore"
# Ketma-ket sinab ko'riladi, birinchi ishlagani ishlatiladi
TTS_MODELS = [
    "gemini-3.8-flash-tts",
    "gemini-3.1-flash-tts-preview",
    "gemini-2.5-flash-preview-tts",
]

DEFAULT_SYSTEM = (
    "Sen foydali yordamchisan. Foydalanuvchi qaysi tilda yozsa, shu tilda javob ber. "
    "Formulalarni LaTeX ($...$) bilan yozma; oddiy Unicode ishlat (H₂O, x², →, ≡). "
    "Jadval ishlatma, ro'yxat va **qalin** matn ishlatsang bo'ladi."
)
MAX_HISTORY = 20

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

client = genai.Client(api_key=API_KEY)

history = defaultdict(list)  # uid -> [types.Content]
system_prompts = defaultdict(lambda: DEFAULT_SYSTEM)
models = defaultdict(lambda: CHAT_MODEL)


# ---------- Matnni Telegram uchun tozalash ----------
SUB = str.maketrans("0123456789+-=()nxmk", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₙₓₘₖ")
SUP = str.maketrans("0123456789+-n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ")
LATEX_SYMBOLS = {
    r"\rightarrow": "→", r"\leftarrow": "←", r"\to": "→", r"\equiv": "≡",
    r"\approx": "≈", r"\neq": "≠", r"\leq": "≤", r"\geq": "≥",
    r"\times": "×", r"\cdot": "·", r"\pm": "±", r"\Delta": "Δ",
    r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\pi": "π",
    r"\infty": "∞", r"\circ": "°", r"\sqrt": "√", r"\%": "%",
}


def latex_to_text(s: str) -> str:
    s = re.sub(r"\\(?:text|mathrm|mathbf|textbf|ce)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", s)
    for k in sorted(LATEX_SYMBOLS, key=len, reverse=True):
        s = s.replace(k, LATEX_SYMBOLS[k])
    s = re.sub(r"_\{([^{}]*)\}", lambda m: m.group(1).translate(SUB), s)
    s = re.sub(r"_([0-9a-z])", lambda m: m.group(1).translate(SUB), s)
    s = re.sub(r"\^\{([^{}]*)\}", lambda m: m.group(1).translate(SUP), s)
    s = re.sub(r"\^([0-9n+\-])", lambda m: m.group(1).translate(SUP), s)
    s = s.replace("\\,", " ").replace("\\ ", " ").replace("{", "").replace("}", "")
    return s


def clean_latex(text: str) -> str:
    text = re.sub(r"\$\$(.+?)\$\$", lambda m: latex_to_text(m.group(1)), text, flags=re.S)
    text = re.sub(r"\\\[(.+?)\\\]", lambda m: latex_to_text(m.group(1)), text, flags=re.S)
    text = re.sub(r"\\\((.+?)\\\)", lambda m: latex_to_text(m.group(1)), text, flags=re.S)
    text = re.sub(r"\$([^\$\n]+?)\$", lambda m: latex_to_text(m.group(1)), text)
    return text


def to_telegram_html(text: str) -> str:
    text = clean_latex(text)
    stash = []

    def keep(h: str) -> str:
        stash.append(h)
        return f"\x00{len(stash) - 1}\x00"

    text = re.sub(
        r"```[^\n]*\n?(.*?)```",
        lambda m: keep(f"<pre>{html.escape(m.group(1).strip(chr(10)))}</pre>"),
        text,
        flags=re.S,
    )
    text = re.sub(
        r"`([^`\n]+)`", lambda m: keep(f"<code>{html.escape(m.group(1))}</code>"), text
    )
    text = html.escape(text, quote=False)
    text = re.sub(r"^(\s*)[\*\-]\s+", r"\1• ", text, flags=re.M)
    text = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", text, flags=re.M)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text, flags=re.S)
    text = re.sub(r"(?<![\*\w])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\*\w])", r"<i>\1</i>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], text)
    return text


async def send_long(update: Update, text: str):
    for i in range(0, len(text), 3500):
        chunk = text[i : i + 3500]
        try:
            await update.message.reply_text(to_telegram_html(chunk), parse_mode=ParseMode.HTML)
        except Exception:
            await update.message.reply_text(clean_latex(chunk))


# ---------- Gemini bilan suhbat ----------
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


# ---------- Buyruqlar ----------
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
            f"Joriy model: {models[uid]}\nMasalan: /model gemini-3.6-flash"
        )
        return
    models[uid] = ctx.args[0]
    await update.message.reply_text(f"Model: {ctx.args[0]}")


# ---------- Rasm yaratish ----------
async def free_image(prompt: str) -> bytes:
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt)
    async with httpx.AsyncClient(timeout=90, follow_redirects=True) as http:
        r = await http.get(url, params={"width": 1024, "height": 1024, "nologo": "true"})
        r.raise_for_status()
        return r.content


async def image_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    prompt = " ".join(ctx.args)
    if not prompt:
        await update.message.reply_text("Masalan: /image tog'lar ustida quyosh botishi")
        return
    await update.message.chat.send_action(ChatAction.UPLOAD_PHOTO)

    # 1) Avval Gemini
    try:
        resp = await client.aio.models.generate_content(
            model=IMAGE_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
        )
        for part in resp.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                await update.message.reply_photo(io.BytesIO(part.inline_data.data))
                return
    except Exception as e:
        log.warning("gemini image failed: %s", str(e)[:200])

    # 2) Bepul zaxira
    try:
        img = await free_image(prompt)
        await update.message.reply_photo(io.BytesIO(img))
    except Exception:
        log.exception("fallback image error")
        await update.message.reply_text("Rasm yaratib bo'lmadi, birozdan keyin urinib ko'ring.")


# ---------- Matnni ovozga aylantirish ----------
def to_wav(data: bytes) -> bytes:
    """Tayyor WAV bo'lsa o'zini, xom PCM bo'lsa WAV'ga o'rab qaytaradi."""
    if data[:4] == b"RIFF":
        return data
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(data)
    return buf.getvalue()


def tts_configs():
    new = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config={"voice_config": {"voice": TTS_VOICE}},
    )
    old = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=TTS_VOICE)
            )
        ),
    )
    return [old, new]


async def tts_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = " ".join(ctx.args)
    if not text:
        await update.message.reply_text("Masalan: /tts Salom, qalaysiz?")
        return
    await update.message.chat.send_action(ChatAction.RECORD_VOICE)
    last_error = None
    for model in TTS_MODELS:
        for cfg in tts_configs():
            try:
                resp = await client.aio.models.generate_content(
                    model=model, contents=text, config=cfg
                )
                data = resp.candidates[0].content.parts[0].inline_data.data
                wav = io.BytesIO(to_wav(data))
                wav.name = "speech.wav"
                await update.message.reply_audio(wav)
                return
            except Exception as e:
                last_error = e
                log.warning("tts %s failed: %s", model, str(e)[:200])
    await update.message.reply_text(f"Ovozga aylantirish ishlamadi: {str(last_error)[:300]}")


# ---------- Xabar turlari ----------
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        answer = await ask_gemini(
            update.effective_user.id, [types.Part.from_text(text=update.message.text)]
        )
        await send_long(update, answer)
    except Exception as e:
        log.exception("chat error")
        await update.message.reply_text(f"Xato: {str(e)[:300]}")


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
        await update.message.reply_text(f"Xato: {str(e)[:300]}")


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
        await update.message.reply_text(f"Xato: {str(e)[:300]}")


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
        await update.message.reply_text(f"Xato: {str(e)[:300]}")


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
