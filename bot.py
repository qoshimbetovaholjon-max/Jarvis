import asyncio
import hashlib
import html
import io
import logging
import os
import re
import urllib.parse
import wave
import zipfile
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

# ====== TOKENLAR: Railway'da Variables'ga qo'ying, bu yerda bo'sh qoldiring ======
API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
# ==================================================================================

CHAT_MODEL = "gemini-3.5-flash-lite"
IMAGE_MODEL = "gemini-3.1-flash-image"
TTS_VOICE = "Kore"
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

# ---------- Fayl qayta ishlash sozlamalari ----------
TG_MAX_DOWNLOAD = 20 * 1024 * 1024  # Telegram bot yuklab olish limiti
TG_MAX_UPLOAD = 49 * 1024 * 1024    # Telegram bot yuborish limiti
CHUNK_CHARS = 8000                  # har bir so'rovga yuboriladigan matn bo'lagi
MAX_TEXT_CHARS = 300_000            # bitta so'rovda qayta ishlanadigan maksimal matn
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
        "• Istalgan fayl yuboring (ZIP, SRT, TXT, PDF, BIN...) — izohga nima "
        "qilishni yozing, men qayta ishlab qaytaraman\n\n"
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

    try:
        img = await free_image(prompt)
        await update.message.reply_photo(io.BytesIO(img))
    except Exception:
        log.exception("fallback image error")
        await update.message.reply_text("Rasm yaratib bo'lmadi, birozdan keyin urinib ko'ring.")


# ---------- Matnni ovozga aylantirish ----------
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


# ---------- Istalgan faylni qabul qilish va qayta ishlash ----------
def decode_text(data: bytes):
    """Matnli fayl bo'lsa matnni, aks holda None qaytaradi."""
    if b"\x00" in data[:8192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def strip_fence(s: str) -> str:
    s = s.strip()
    m = re.match(rf"^{FENCE}[^\n]*\n(.*)\n{FENCE}$", s, flags=re.S)
    return m.group(1) if m else s


def chunk_text(text: str, limit: int = CHUNK_CHARS) -> list:
    """Matnni bo'sh qatorlar bo'yicha bo'laklarga ajratadi (SRT bloklari buzilmaydi)."""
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


async def llm_process(uid: int, instruction: str, fname: str, chunk: str) -> str:
    prompt = f"Fayl nomi: {fname}\nKo'rsatma: {instruction}\n\n--- FAYL BO'LAGI ---\n{chunk}"
    out = ""
    for attempt in range(3):
        try:
            resp = await client.aio.models.generate_content(
                model=models[uid],
                contents=prompt,
                config=types.GenerateContentConfig(system_instruction=PROC_SYSTEM),
            )
            out = resp.text or ""
            break
        except Exception as e:
            if "429" in str(e) and attempt < 2:
                await asyncio.sleep(15 * (attempt + 1))
                continue
            raise
    out = strip_fence(out)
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
    if len(text) > MAX_TEXT_CHARS:
        await update.message.reply_text(
            f"Fayl juda katta ({len(text):,} belgi). Maksimum: {MAX_TEXT_CHARS:,} belgi."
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
        await update.message.reply_text("Natija fayli 50 MB dan katta, yuborib bo'lmaydi.")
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
    if len(infos) > 300 or total > 100 * 1024 * 1024:
        await update.message.reply_text("Arxiv juda katta (300 tagacha fayl, 100 MB gacha).")
        return

    if not caption:
        lines = [f"{i.filename} ({i.file_size:,} bayt)" for i in infos[:40]]
        msg = (
            f"📦 {name}: {len(infos)} ta fayl, jami {total:,} bayt\n\n"
            + "\n".join(lines)
            + ("\n..." if len(infos) > 40 else "")
            + "\n\nQayta ishlash uchun ZIP'ni izoh bilan yuboring, masalan: "
            "«hamma .srt fayllarni o'zbekchaga tarjima qil»."
        )
        await update.message.reply_text(msg[:4000])
        return

    status = await update.message.reply_text("⏳ Arxiv qayta ishlanmoqda...")
    out_buf = io.BytesIO()
    budget = MAX_TEXT_CHARS
    done = skipped = 0
    with zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zo:
        for idx, info in enumerate(infos, 1):
            try:
                await status.edit_text(f"⏳ {idx}/{len(infos)}: {info.filename}"[:200])
            except Exception:
                pass
            raw = zf.read(info)
            text = decode_text(raw) if info.file_size <= 2_000_000 else None
            if text is not None and text.strip() and len(text) <= budget:
                budget -= len(text)
                try:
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
        await update.message.reply_text("Natija arxivi 50 MB dan katta, yuborib bo'lmaydi.")
        return
    bio = io.BytesIO(result)
    bio.name = out_filename(name)
    await update.message.reply_document(
        bio,
        filename=bio.name,
        caption=f"✅ Qayta ishlandi: {done} ta fayl. O'zgartirilmadi (matn emas yoki limit): {skipped} ta.",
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
        await update.message.reply_text("Fayl 20 MB dan katta. Telegram botlar bunday faylni yuklab ololmaydi.")
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        file = await doc.get_file()
        data = bytes(await file.download_as_bytearray())

        if ext == ".zip":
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
