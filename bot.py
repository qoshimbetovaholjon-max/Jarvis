import asyncio
import base64
import hashlib
import html
import io
import logging
import os
import random
import re
import urllib.parse
import wave
import zipfile
from collections import defaultdict

import edge_tts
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

# ====== TOKENLAR: Railway'da Variables'ga qo'ying, bu yerda bo'sh qoldiring ======
API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
# ==================================================================================

CHAT_MODEL = "gemini-3.5-flash-lite"
IMAGE_MODEL = "gemini-3.1-flash-image"

# (model, yangi_format) - Gemini TTS sinab ko'riladigan variantlar
GEMINI_TTS_TRIES = [
    ("gemini-2.5-flash-preview-tts", False),
    ("gemini-3.1-flash-tts-preview", False),
    ("gemini-3.8-flash-tts", True),
]
GEMINI_VOICES = {"f": "Kore", "m": "Puck"}

# edge-tts ovozlari (bepul, kalitsiz): f = qiz/ayol, m = o'g'il/erkak
EDGE_VOICES = {
    "uz": {"f": "uz-UZ-MadinaNeural", "m": "uz-UZ-SardorNeural"},
    "en": {"f": "en-US-AriaNeural", "m": "en-US-GuyNeural"},
    "ru": {"f": "ru-RU-SvetlanaNeural", "m": "ru-RU-DmitryNeural"},
    "tr": {"f": "tr-TR-EmelNeural", "m": "tr-TR-AhmetNeural"},
    "ar": {"f": "ar-SA-ZariyahNeural", "m": "ar-SA-HamedNeural"},
    "de": {"f": "de-DE-KatjaNeural", "m": "de-DE-ConradNeural"},
    "fr": {"f": "fr-FR-DeniseNeural", "m": "fr-FR-HenriNeural"},
    "es": {"f": "es-ES-ElviraNeural", "m": "es-ES-AlvaroNeural"},
}
# Ovoz tembri: yoshroq (bolaga yaqinroq) eshitilishi uchun biroz balandlatilgan.
# Oddiy ovoz kerak bo'lsa ikkalasini ham "+0Hz" qiling.
PITCH = {"f": "+12Hz", "m": "+18Hz"}

# /tts va /voice'da ishlatiladigan so'zlar -> jins
VOICE_WORDS = {
    "qiz": "f", "qizcha": "f", "qizbola": "f", "ayol": "f", "girl": "f", "f": "f",
    "ogil": "m", "ogilbola": "m", "bola": "m", "erkak": "m", "boy": "m", "m": "m",
}
VOICE_TITLES = {"f": "qiz", "m": "o'g'il"}

DEFAULT_SYSTEM = (
    "Sen foydali yordamchisan. Foydalanuvchi qaysi tilda yozsa, shu tilda javob ber. "
    "Formulalarni LaTeX ($...$) bilan yozma; oddiy Unicode ishlat (H₂O, x², →, ≡). "
    "Jadval ishlatma, ro'yxat va **qalin** matn ishlatsang bo'ladi."
)
MAX_HISTORY = 20

# ---------- Fayl qayta ishlash sozlamalari ----------
TG_MAX_DOWNLOAD = 20 * 1024 * 1024  # Telegram bot yuklab olish limiti (Telegram qo'ygan)
TG_MAX_UPLOAD = 49 * 1024 * 1024    # Telegram bot yuborish limiti (Telegram qo'ygan)
CHUNK_CHARS = 8000                  # oddiy matnli fayllar uchun bo'lak hajmi

# ---------- Subtitr sozlamalari ----------
SUB_EXTS = {".ass", ".ssa", ".srt", ".vtt"}
LINE_WIDTH = 42     # bir qatorga mo'ljallangan belgilar
BATCH_LINES = 60    # bir so'rovdagi subtitr qatorlari
BATCH_CHARS = 6000
PARALLEL = 3        # bir vaqtdagi so'rovlar soni (429 chiqsa 1-2 ga tushiring)

MEDIA_MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".gif": "image/gif",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg",
    ".m4a": "audio/mp4", ".flac": "audio/flac",
    ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
}
MAGIC = [
    (b"PK\x03\x04", "ZIP (yoki DOCX/XLSX/APK/JAR)"),
    (b"%PDF", "PDF"),
    (b"\x7fELF", "ELF (Linux dastur)"),
    (b"MZ", "Windows EXE/DLL"),
    (b"\x89PNG", "PNG rasm"),
    (b"\xff\xd8\xff", "JPEG rasm"),
    (b"GIF8", "GIF rasm"),
    (b"Rar!", "RAR arxiv"),
    (b"7z\xbc\xaf", "7-Zip arxiv"),
    (b"\x1f\x8b", "GZIP"),
    (b"RIFF", "RIFF (WAV/AVI/WEBP)"),
    (b"SQLite format 3", "SQLite baza"),
]
FENCE = "`" * 3
PROC_SYSTEM = (
    "Sen fayl qayta ishlovchi vositasan. Foydalanuvchi ko'rsatmasiga ko'ra berilgan fayl "
    "bo'lagini qayta ishla va FAQAT natijaviy fayl mazmunini qaytar: hech qanday izoh, "
    "tushuntirish, kirish so'zi yoki kod belgilarisiz. Fayl formatini (masalan SRT tartib "
    "raqamlari va vaqt kodlari, ustunlar, kalitlar, tuzilma) aynan saqlab qol. Agar ko'rsatma "
    "bu faylga tegishli bo'lmasa, mazmunni o'zgartirmasdan aynan qaytar."
)
SUB_SYSTEM = (
    "Sen professional subtitr tarjimonisan (anime, kino, seriallar). Berilgan raqamlangan "
    "qatorlarni ko'rsatmaga ko'ra tarjima qil. Tarjima aniq, tabiiy va og'zaki nutqqa mos "
    "bo'lsin, ma'noni buzma, personaj ismlarini saqla. Har bir qator raqamini aynan saqla "
    "va faqat 'raqam|tarjima' formatida, har birini alohida qatorda qaytar. Hech qanday "
    "izoh yoki qo'shimcha matn yozma. Qatorlarni birlashtirma va tashlab ketma."
)
IMG_SYSTEM = (
    "You convert a user's image description (in any language) into one detailed English "
    "prompt for an image generator. Keep EVERY detail the user mentioned (subjects, colors, "
    "counts, clothing, setting, style, mood) and do not add new subjects. Output only the "
    "English prompt, nothing else."
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

client = genai.Client(api_key=API_KEY, http_options=types.HttpOptions(timeout=180_000))

history = defaultdict(list)  # uid -> [types.Content]
system_prompts = defaultdict(lambda: DEFAULT_SYSTEM)
models = defaultdict(lambda: CHAT_MODEL)
user_voice = defaultdict(lambda: "f")  # uid -> "f" (qiz) yoki "m" (o'g'il)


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
        rf"{FENCE}[^\n]*\n?(.*?){FENCE}",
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
        "• Subtitr (ASS, SRT, VTT) yuboring — o'zbekchaga tarjima qilib, 2 qatorli SRT "
        "qaytaraman\n"
        "• Boshqa fayl (ZIP, TXT, PDF, BIN...) yuboring — izohga nima qilishni yozing\n\n"
        "/image <tavsif> — rasm yaratish (o'zbekcha yozsangiz ham bo'ladi)\n"
        "/tts <matn> — matnni ovozga aylantirish\n"
        "   /tts qiz Salom — qiz ovozida\n"
        "   /tts ogil Salom — o'g'il ovozida\n"
        "   /tts ogil en Hello — til bilan\n"
        "/voice qiz yoki /voice ogil — doimiy ovozni tanlash\n"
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
async def to_english_prompt(text: str) -> str:
    """O'zbekcha (yoki boshqa tildagi) tavsifni batafsil inglizcha promptga aylantiradi."""
    try:
        resp = await client.aio.models.generate_content(
            model=CHAT_MODEL,
            contents=text,
            config=types.GenerateContentConfig(system_instruction=IMG_SYSTEM),
        )
        out = (resp.text or "").strip().strip('"')
        return out or text
    except Exception as e:
        log.warning("prompt translate failed: %s", str(e)[:200])
        return text


async def free_image(prompt: str) -> bytes:
    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt[:1500])
    params = {
        "width": 1024,
        "height": 1024,
        "nologo": "true",
        "model": "flux",
        "seed": random.randint(1, 10_000_000),
    }
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as http:
        r = await http.get(url, params=params)
        r.raise_for_status()
        return r.content


async def image_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    prompt = " ".join(ctx.args)
    if not prompt:
        await update.message.reply_text(
            "Masalan: /image tog'lar ustida quyosh botishi, old planda qizil mashina"
        )
        return
    await update.message.chat.send_action(ChatAction.UPLOAD_PHOTO)
    en_prompt = await to_english_prompt(prompt)
    caption = ("🎨 " + en_prompt)[:900]

    # 1) Gemini rasm modeli
    try:
        resp = await client.aio.models.generate_content(
            model=IMAGE_MODEL,
            contents=en_prompt,
            config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
        )
        for part in resp.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                await update.message.reply_photo(io.BytesIO(part.inline_data.data), caption=caption)
                return
    except Exception as e:
        log.warning("gemini image failed: %s", str(e)[:200])

    # 2) Bepul zaxira (inglizcha prompt bilan)
    try:
        img = await free_image(en_prompt)
        await update.message.reply_photo(io.BytesIO(img), caption=caption)
    except Exception:
        log.exception("fallback image error")
        await update.message.reply_text("Rasm yaratib bo'lmadi, birozdan keyin urinib ko'ring.")


# ---------- Matnni ovozga aylantirish (qiz / o'g'il ovozi) ----------
def to_wav(data: bytes) -> bytes:
    if data[:4] == b"RIFF":
        return data
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(data)
    return buf.getvalue()


def norm_word(w: str) -> str:
    """'O'g'il', 'ögʻil', 'Qiz' kabi yozuvlarni 'ogil', 'qiz' ko'rinishiga keltiradi."""
    w = w.lower().replace("ö", "o")
    return re.sub(r"[\'’ʻʼ`´‘]", "", w)


async def edge_tts_bytes(text: str, voice: str, pitch: str) -> bytes:
    try:
        comm = edge_tts.Communicate(text, voice, pitch=pitch)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
    except Exception:
        # pitch ishlamasa, odatiy tembrda qayta urinadi
        comm = edge_tts.Communicate(text, voice)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
    if not buf:
        raise RuntimeError("bo'sh audio")
    return bytes(buf)


async def gemini_tts_rest(model: str, text: str, new_format: bool, voice: str) -> bytes:
    """SDK'siz, to'g'ridan-to'g'ri REST so'rov (SDK'dagi speechConfig xatosini chetlab o'tadi)."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    if new_format:
        speech = {"voiceConfig": {"voice": voice}}
    else:
        speech = {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": speech},
    }
    async with httpx.AsyncClient(timeout=120) as http:
        r = await http.post(url, json=body, headers={"x-goog-api-key": API_KEY})
    if r.status_code != 200:
        raise RuntimeError(f"{r.status_code} {r.text[:150]}")
    data = r.json()
    b64 = data["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
    return base64.b64decode(b64)


async def voice_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    g = VOICE_WORDS.get(norm_word(ctx.args[0])) if ctx.args else None
    if g is None:
        await update.message.reply_text(
            f"Joriy ovoz: {VOICE_TITLES[user_voice[uid]]}\n"
            "O'zgartirish: /voice qiz yoki /voice ogil"
        )
        return
    user_voice[uid] = g
    await update.message.reply_text(f"✅ Endi /tts {VOICE_TITLES[g]} ovozida gapiradi.")


async def tts_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    args = list(ctx.args)
    lang, gender = None, None

    # Boshidagi 2 tagacha so'zdan til va ovoz (qiz/ogil) ni ajratib oladi
    for _ in range(2):
        if not args:
            break
        w = norm_word(args[0])
        if w in EDGE_VOICES and lang is None:
            lang = w
            args.pop(0)
        elif w in VOICE_WORDS and gender is None:
            gender = VOICE_WORDS[w]
            args.pop(0)
        else:
            break

    text = " ".join(args)
    if not text:
        await update.message.reply_text(
            "Masalan:\n/tts qiz Salom, qalaysiz?\n/tts ogil Salom, qalaysiz?\n"
            "/tts ogil en Hello\n\nDoimiy ovoz: /voice qiz yoki /voice ogil"
        )
        return
    gender = gender or user_voice[uid]
    if lang is None:
        lang = "ru" if re.search(r"[а-яё]", text.lower()) else "uz"
    await update.message.chat.send_action(ChatAction.RECORD_VOICE)
    errors = []
    title = VOICE_TITLES[gender]

    # 1) edge-tts (bepul, o'zbekcha qiz va o'g'il ovozlari bor)
    try:
        mp3 = await edge_tts_bytes(text, EDGE_VOICES[lang][gender], PITCH[gender])
        bio = io.BytesIO(mp3)
        bio.name = "speech.mp3"
        await update.message.reply_audio(bio, caption=f"🎙 {title} ovozi")
        return
    except Exception as e:
        errors.append(f"edge-tts: {str(e)[:140]}")
        log.warning("edge-tts failed: %s", str(e)[:200])

    # 2) Gemini TTS (SDK'siz)
    for model, new_format in GEMINI_TTS_TRIES:
        try:
            data = await gemini_tts_rest(model, text, new_format, GEMINI_VOICES[gender])
            wav = io.BytesIO(to_wav(data))
            wav.name = "speech.wav"
            await update.message.reply_audio(wav, caption=f"🎙 {title} ovozi")
            return
        except Exception as e:
            errors.append(f"{model}: {str(e)[:140]}")
            log.warning("tts %s failed: %s", model, str(e)[:200])

    await update.message.reply_text("Ovozga aylantirib bo'lmadi:\n" + "\n".join(errors)[:3500])


# ---------- Oddiy xabar turlari ----------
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


# ---------- Umumiy matnli fayllar ----------
def decode_text(data: bytes):
    """Matnli fayl bo'lsa matnni, aks holda None qaytaradi."""
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def decode_any(data: bytes) -> str:
    """Subtitr fayllari uchun: turli kodirovkalarni tanib oladi."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251", errors="replace")


def strip_fence(s: str) -> str:
    s = s.strip()
    m = re.match(rf"^{FENCE}[^\n]*\n(.*)\n{FENCE}$", s, flags=re.S)
    return m.group(1) if m else s


def chunk_text(text: str, limit: int = CHUNK_CHARS) -> list:
    """Matnni bo'sh qatorlar bo'yicha bo'laklarga ajratadi."""
    chunks, cur = [], ""
    for p in re.split(r"(\n\s*\n)", text):
        if len(p) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            buf = ""
            for ln in p.splitlines(keepends=True):
                while len(ln) > limit:
                    if buf:
                        chunks.append(buf)
                        buf = ""
                    chunks.append(ln[:limit])
                    ln = ln[limit:]
                if len(buf) + len(ln) > limit and buf:
                    chunks.append(buf)
                    buf = ""
                buf += ln
            if buf:
                chunks.append(buf)
            continue
        if len(cur) + len(p) > limit and cur:
            chunks.append(cur)
            cur = ""
        cur += p
    if cur:
        chunks.append(cur)
    return chunks


async def retry_call(fn, tries: int = 4):
    for attempt in range(tries):
        try:
            return await fn()
        except Exception as e:
            s = str(e)
            if attempt < tries - 1 and any(c in s for c in ("429", "500", "503", "504")):
                await asyncio.sleep(10 * (attempt + 1))
                continue
            raise


async def llm_process(uid: int, instruction: str, fname: str, chunk: str) -> str:
    prompt = f"Fayl nomi: {fname}\nKo'rsatma: {instruction}\n\n--- FAYL BO'LAGI ---\n{chunk}"

    async def call():
        return await client.aio.models.generate_content(
            model=models[uid],
            contents=prompt,
            config=types.GenerateContentConfig(system_instruction=PROC_SYSTEM),
        )

    resp = await retry_call(call)
    out = strip_fence(resp.text or "")
    if not out.strip():
        return chunk
    tail = chunk[len(chunk.rstrip()):]
    return out.rstrip() + tail


async def process_text(uid, instruction, fname, text, progress=None) -> str:
    chunks = chunk_text(text)
    result = []
    for i, ch in enumerate(chunks, 1):
        if progress:
            await progress(i, len(chunks))
        result.append(await llm_process(uid, instruction, fname, ch))
    return "".join(result)


def out_filename(name: str) -> str:
    stem, ext = os.path.splitext(name)
    return f"{stem}_processed{ext}"


# ---------- Subtitr: ASS/SSA/SRT/VTT -> o'zbekcha SRT ----------
def ass_time(s: str):
    m = re.match(r"\s*(\d+):(\d+):(\d+)[.:](\d+)", s)
    if not m:
        return None
    h, mi, se, cs = m.groups()
    return ((int(h) * 60 + int(mi)) * 60 + int(se)) * 1000 + int(cs.ljust(3, "0")[:3])


def parse_ass(text: str) -> list:
    """Faqat haqiqiy dialog matnlarini ajratadi: [start_ms, end_ms, matn]."""
    events, fmt, in_events = [], None, False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_events = line.lower() == "[events]"
            continue
        if not in_events:
            continue
        low = line.lower()
        if low.startswith("format:"):
            fmt = [c.strip().lower() for c in line.split(":", 1)[1].split(",")]
        elif low.startswith("dialogue:") and fmt:
            vals = line.split(":", 1)[1].lstrip().split(",", len(fmt) - 1)
            if len(vals) < len(fmt):
                continue
            row = dict(zip(fmt, vals))
            start, end = ass_time(row.get("start", "")), ass_time(row.get("end", ""))
            if start is None or end is None:
                continue
            t = row.get("text", "")
            if re.search(r"\\p[1-9]", t):  # vektor chizma, matn emas
                continue
            t = re.sub(r"\{[^}]*\}", "", t)
            t = t.replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
            t = re.sub(r"\s+", " ", t).strip()
            if not re.search(r"\w", t):
                continue
            events.append([start, end, t])
    return events


TIME_RE = re.compile(
    r"((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})"
)


def srt_time(s: str) -> int:
    parts = s.replace(",", ".").split(":")
    if len(parts) == 2:
        parts = ["0"] + parts
    h, m, sec = parts
    whole, _, frac = sec.partition(".")
    return ((int(h) * 60 + int(m)) * 60 + int(whole)) * 1000 + int(frac.ljust(3, "0")[:3])


def parse_srt(text: str) -> list:
    events = []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n\s*\n", text):
        lines = block.strip().split("\n")
        for i, ln in enumerate(lines):
            m = TIME_RE.search(ln)
            if m:
                body = " ".join(x.strip() for x in lines[i + 1 :])
                body = re.sub(r"<[^>]+>|\{[^}]*\}", "", body)
                body = re.sub(r"\s+", " ", body).strip()
                if body:
                    events.append([srt_time(m.group(1)), srt_time(m.group(2)), body])
                break
    return events


def merge_dupes(events: list) -> list:
    """Bir xil matnli ketma-ket (effekt/karaoke) qatorlarni birlashtiradi."""
    events = sorted(events, key=lambda e: (e[0], e[1]))
    out, last = [], {}
    for ev in events:
        key = ev[2].lower()
        j = last.get(key)
        if j is not None and ev[0] <= out[j][1] + 500:
            out[j][1] = max(out[j][1], ev[1])
            continue
        last[key] = len(out)
        out.append(ev)
    return out


def fmt_time(ms: int) -> str:
    ms = max(0, int(ms))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def wrap2(text: str, width: int = LINE_WIDTH) -> str:
    """Matnni ko'pi bilan 2 qatorga, muvozanatli bo'ladi."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= width:
        return text
    words = text.split(" ")
    if len(words) == 1:
        mid = len(text) // 2
        return text[:mid] + "\n" + text[mid:]
    total, best_i, best_diff = len(text), 1, None
    for i in range(1, len(words)):
        left = len(" ".join(words[:i]))
        diff = abs(left - (total - left - 1))
        if best_diff is None or diff < best_diff:
            best_diff, best_i = diff, i
    return " ".join(words[:best_i]) + "\n" + " ".join(words[best_i:])


def parse_numbered(s: str) -> dict:
    out = {}
    for ln in s.splitlines():
        m = re.match(r"^\s*(\d+)\s*[|｜]\s*(.*)$", ln)
        if m:
            out[int(m.group(1))] = m.group(2).strip()
    return out


async def translate_batch(model: str, items: list, instruction: str, sem) -> dict:
    payload = "\n".join(f"{i}|{t}" for i, t in items)
    prompt = (
        f"{instruction}\n\nQuyidagi qatorlarni tarjima qil. Format: raqam|matn. "
        f"Har bir raqamni saqla.\n\n{payload}"
    )

    async def call():
        return await client.aio.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(system_instruction=SUB_SYSTEM),
        )

    async with sem:
        resp = await retry_call(call)
    return parse_numbered(resp.text or "")


async def translate_events(uid: int, events: list, caption: str, progress=None) -> dict:
    instruction = (
        f"Foydalanuvchi ko'rsatmasi: {caption}"
        if caption
        else "O'zbek tiliga (lotin yozuvi) aniq va tabiiy tarjima qil."
    )
    model = models[uid]
    items = [(i, e[2]) for i, e in enumerate(events)]
    batches, cur, size = [], [], 0
    for it in items:
        if cur and (len(cur) >= BATCH_LINES or size + len(it[1]) > BATCH_CHARS):
            batches.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += len(it[1]) + 8
    if cur:
        batches.append(cur)

    sem = asyncio.Semaphore(PARALLEL)
    result, done = {}, 0

    async def run(b):
        nonlocal done
        try:
            result.update(await translate_batch(model, b, instruction, sem))
        except Exception as e:
            log.warning("batch failed: %s", str(e)[:200])
        done += 1
        if progress:
            await progress(done, len(batches))

    await asyncio.gather(*(run(b) for b in batches))

    missing = [it for it in items if not result.get(it[0], "").strip()]
    for k in range(0, len(missing), 20):
        try:
            result.update(await translate_batch(model, missing[k : k + 20], instruction, sem))
        except Exception as e:
            log.warning("retry failed: %s", str(e)[:200])
    return result


def build_srt(events: list, tr: dict) -> str:
    out = []
    for i, e in enumerate(events):
        text = tr.get(i) or e[2]
        end = max(e[1], e[0] + 300)
        out.append(f"{i + 1}\n{fmt_time(e[0])} --> {fmt_time(end)}\n{wrap2(text)}\n")
    return "\n".join(out)


async def subtitle_to_srt(uid: int, text: str, ext: str, caption: str, progress=None):
    if ext in (".ass", ".ssa"):
        events = merge_dupes(parse_ass(text))
    else:
        events = sorted(parse_srt(text), key=lambda e: e[0])
    if not events:
        return None, 0
    tr = await translate_events(uid, events, caption, progress)
    return build_srt(events, tr), len(events)


async def handle_subtitle(update: Update, name: str, ext: str, data: bytes, caption: str):
    uid = update.effective_user.id
    status = await update.message.reply_text("⏳ Subtitr o'qilmoqda...")
    text = decode_any(data)

    async def progress(i, n):
        try:
            await status.edit_text(f"⏳ Tarjima qilinmoqda: {i}/{n} bo'lak")
        except Exception:
            pass

    srt, n = await subtitle_to_srt(uid, text, ext, caption, progress)
    if srt is None:
        await status.edit_text("Fayldan subtitr qatorlari topilmadi.")
        return
    bio = io.BytesIO(srt.encode("utf-8"))
    bio.name = os.path.splitext(name)[0] + ".uz.srt"
    await update.message.reply_document(
        bio, filename=bio.name, caption=f"✅ Tayyor: {n} ta subtitr qatori (har biri ko'pi bilan 2 qator)"
    )
    try:
        await status.delete()
    except Exception:
        pass


# ---------- Boshqa fayllar ----------
async def handle_text_file(update: Update, name: str, text: str, caption: str):
    uid = update.effective_user.id
    if not caption:
        answer = await ask_gemini(
            uid,
            [types.Part.from_text(
                text=f"Shu fayl mazmunini qisqacha xulosa qil.\n\n--- FAYL ({name}) ---\n{text[:100000]}"
            )],
        )
        await send_long(update, answer)
        await update.message.reply_text(
            "Faylni qayta ishlash uchun uni izoh bilan yuboring, "
            "masalan: «o'zbekchaga tarjima qil» yoki «xatolarni tuzat»."
        )
        return
    status = await update.message.reply_text("⏳ Qayta ishlanmoqda...")

    async def progress(i, n):
        if n > 1:
            try:
                await status.edit_text(f"⏳ Qayta ishlanmoqda: {i}/{n}")
            except Exception:
                pass

    result = await process_text(uid, caption, name, text, progress)
    data = result.encode("utf-8")
    if len(data) > TG_MAX_UPLOAD:
        await update.message.reply_text("Natija fayli 50 MB dan katta, Telegram yuborishga ruxsat bermaydi.")
        return
    bio = io.BytesIO(data)
    bio.name = out_filename(name)
    await update.message.reply_document(bio, filename=bio.name, caption="✅ Tayyor")


async def handle_zip(update: Update, name: str, data: bytes, caption: str):
    uid = update.effective_user.id
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        await update.message.reply_text("Bu ZIP fayl buzilgan yoki ZIP emas.")
        return
    infos = [i for i in zf.infolist() if not i.is_dir()]
    total = sum(i.file_size for i in infos)
    if total > 500 * 1024 * 1024:
        await update.message.reply_text("Arxiv ichidagi fayllar jami 500 MB dan katta (xotira xavfsizligi uchun).")
        return

    if not caption:
        lines = [f"{i.filename} ({i.file_size:,} bayt)" for i in infos[:40]]
        msg = (
            f"📦 {name}: {len(infos)} ta fayl, jami {total:,} bayt\n\n"
            + "\n".join(lines)
            + ("\n..." if len(infos) > 40 else "")
            + "\n\nQayta ishlash uchun ZIP'ni izoh bilan yuboring, masalan: "
            "«hamma subtitrlarni o'zbekchaga tarjima qil»."
        )
        await update.message.reply_text(msg[:4000])
        return

    status = await update.message.reply_text("⏳ Arxiv qayta ishlanmoqda...")
    out_buf = io.BytesIO()
    done = skipped = 0
    with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zo:
        for idx, info in enumerate(infos, 1):
            try:
                await status.edit_text(f"⏳ {idx}/{len(infos)}: {info.filename}"[:200])
            except Exception:
                pass
            raw = zf.read(info)
            iext = os.path.splitext(info.filename)[1].lower()
            try:
                if iext in SUB_EXTS:
                    srt, _ = await subtitle_to_srt(uid, decode_any(raw), iext, caption)
                    if srt:
                        zo.writestr(os.path.splitext(info.filename)[0] + ".uz.srt", srt.encode("utf-8"))
                        done += 1
                        continue
                else:
                    text = decode_text(raw)
                    if text is not None and text.strip():
                        res = await process_text(uid, caption, info.filename, text)
                        zo.writestr(info.filename, res.encode("utf-8"))
                        done += 1
                        continue
            except Exception as e:
                log.warning("zip item failed %s: %s", info.filename, str(e)[:200])
            zo.writestr(info.filename, raw)
            skipped += 1

    result = out_buf.getvalue()
    if len(result) > TG_MAX_UPLOAD:
        await update.message.reply_text("Natija arxivi 50 MB dan katta, Telegram yuborishga ruxsat bermaydi.")
        return
    bio = io.BytesIO(result)
    bio.name = out_filename(name)
    await update.message.reply_document(
        bio,
        filename=bio.name,
        caption=f"✅ Qayta ishlandi: {done} ta fayl. O'zgartirilmadi (matn emas yoki xato): {skipped} ta.",
    )


async def handle_media(update: Update, name: str, ext: str, data: bytes, caption: str):
    parts = [
        types.Part.from_bytes(data=data, mime_type=MEDIA_MIME[ext]),
        types.Part.from_text(text=caption or "Bu faylni tahlil qilib, mazmunini tushuntir."),
    ]
    resp = await client.aio.models.generate_content(
        model=models[update.effective_user.id],
        contents=[types.Content(role="user", parts=parts)],
        config=types.GenerateContentConfig(
            system_instruction=system_prompts[update.effective_user.id]
        ),
    )
    await send_long(update, resp.text or "(javob olinmadi)")


def hexdump(data: bytes) -> str:
    lines = []
    for i in range(0, len(data), 16):
        row = data[i : i + 16]
        hx = " ".join("%02x" % b for b in row)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        lines.append("%04x  %-47s  %s" % (i, hx, asc))
    return "\n".join(lines)


def describe_binary(name: str, data: bytes) -> str:
    kind = next((n for m, n in MAGIC if data.startswith(m)), "noma'lum")
    strings = re.findall(rb"[\x20-\x7e]{6,}", data[:2_000_000])[:30]
    strs = "\n".join(s.decode("ascii") for s in strings) or "(topilmadi)"
    return (
        f"Fayl: {name}\n"
        f"Hajm: {len(data):,} bayt\n"
        f"Turi (boshlang'ich baytlar bo'yicha): {kind}\n"
        f"SHA-256: {hashlib.sha256(data).hexdigest()}\n"
        f"MD5: {hashlib.md5(data).hexdigest()}\n\n"
        f"HEX (birinchi 128 bayt):\n{hexdump(data[:128])}\n\n"
        f"Matnli satrlar:\n{strs}"
    )


async def handle_binary(update: Update, name: str, data: bytes, caption: str):
    info = describe_binary(name, data)
    if caption:
        resp = await client.aio.models.generate_content(
            model=models[update.effective_user.id],
            contents=(
                f"Quyida binar fayl haqida ma'lumot. Foydalanuvchi so'rovi: {caption}\n\n"
                f"{info}\n\nShu ma'lumotga asoslanib javob ber. Aniq bilmasang, taxmin ekanini ayt."
            ),
            config=types.GenerateContentConfig(
                system_instruction=system_prompts[update.effective_user.id]
            ),
        )
        await send_long(update, resp.text or "(javob olinmadi)")
        return
    await update.message.reply_text(
        f"<pre>{html.escape(info)[:3500]}</pre>", parse_mode=ParseMode.HTML
    )
    await update.message.reply_text(
        "Bu binar fayl, uni to'g'ridan-to'g'ri o'zgartira olmayman. "
        "Nima qilmoqchi ekaningizni izohga yozib qayta yuborsangiz, tahlil qilib beraman."
    )


async def on_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    doc = update.message.document
    name = doc.file_name or "fayl"
    ext = os.path.splitext(name)[1].lower()
    caption = (update.message.caption or "").strip()

    if doc.file_size and doc.file_size > TG_MAX_DOWNLOAD:
        await update.message.reply_text(
            "Fayl 20 MB dan katta. Telegram botlarga bunday faylni yuklab olishga ruxsat bermaydi."
        )
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        file = await doc.get_file()
        data = bytes(await file.download_as_bytearray())

        if ext in SUB_EXTS:
            await handle_subtitle(update, name, ext, data, caption)
        elif ext == ".zip":
            await handle_zip(update, name, data, caption)
        elif ext in MEDIA_MIME:
            await handle_media(update, name, ext, data, caption)
        else:
            text = decode_text(data)
            if text is not None:
                await handle_text_file(update, name, text, caption)
            else:
                await handle_binary(update, name, data, caption)
    except Exception as e:
        log.exception("document error")
        await update.message.reply_text(f"Xato: {str(e)[:300]}")


def main():
    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .concurrent_updates(True)  # uzoq jarayon paytida bot boshqa xabarlarga ham javob beradi
        .read_timeout(120)
        .write_timeout(120)
        .connect_timeout(30)
        .build()
    )
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("persona", persona))
    app.add_handler(CommandHandler("model", model_cmd))
    app.add_handler(CommandHandler("image", image_cmd))
    app.add_handler(CommandHandler("tts", tts_cmd))
    app.add_handler(CommandHandler("voice", voice_cmd))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.VOICE, on_voice))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    log.info("Bot ishga tushdi")
    app.run_polling()


if __name__ == "__main__":
    main()
