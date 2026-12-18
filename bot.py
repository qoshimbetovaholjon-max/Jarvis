import asyncio
import base64
import hashlib
import html
import io
import logging
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import wave
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import edge_tts
import httpx
from google import genai
from google.genai import types
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, Forbidden, RetryAfter
from telegram.ext import (
    ApplicationBuilder,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

try:  # Minus uchun katta fayllar (MTProto). O'rnatilmagan bo'lsa, funksiya o'chiq turadi.
    from telethon import TelegramClient, events
    from telethon.tl.types import DocumentAttributeAudio
    TELETHON_OK = True
except ImportError:
    TELETHON_OK = False

# ====== TOKENLAR: Railway'da Variables'ga qo'ying, bu yerda bo'sh qoldiring ======
API_KEY = os.getenv("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
# Minus (1 GB gacha fayl) uchun: my.telegram.org → API development tools
API_ID = int(os.getenv("API_ID") or 0)
API_HASH = os.getenv("API_HASH")
# ==================================================================================

# ---------- Admin sozlamalari (Railway Variables) ----------
ADMIN_IDS = {int(x) for x in re.findall(r"\d+", os.getenv("ADMIN_IDS", "7461154638"))}
DB_PATH = os.getenv("DB_PATH", "bot.db")          # Volume bilan: /data/bot.db
TZ_OFFSET = int(os.getenv("TZ_OFFSET_HOURS", "5"))  # O'zbekiston: UTC+5

# ---------- Standart joylashuv (ob-havo va boshqa joriy ma'lumotlar uchun) ----------
DEFAULT_CITY = "Qoraqalpog'iston Respublikasi, Ellikqala tumani, Beruniy shahri"

# ---------- Tugmalar: rang va animatsiya ----------
# Rangli tugmalar yangi Telegram ilovasida ko'rinadi. Xato bersa Railway'da STYLE_BUTTONS=0 qiling.
STYLE_BUTTONS = os.getenv("STYLE_BUTTONS", "1") == "1"
# Harakatlanuvchi custom emoji (faqat bot egasida Telegram Premium bo'lsa ishlaydi).
# Masalan: {"weather": "5368324170671202286"}; kalit nomlari btn(..., icon="weather") da ishlatiladi.
CUSTOM_ICONS = {}

CHAT_MODEL = "gemini-3.5-flash-lite"
IMAGE_MODEL = "gemini-3.1-flash-image"

# (model, yangi_format) - Gemini TTS sinab ko'riladigan variantlar
GEMINI_TTS_TRIES = [
    ("gemini-3.1-flash-tts-preview", False),
    ("gemini-3.8-flash-tts", True),
    ("gemini-2.5-flash-preview-tts", False),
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
# Asosiy ovoz tembri (Hz): yoshroq eshitilishi uchun biroz balandlatilgan (oddiy uchun 0)
BASE_PITCH = {"f": 12, "m": 18}

VOICE_WORDS = {
    "qiz": "f", "qizcha": "f", "qizbola": "f", "ayol": "f", "girl": "f", "f": "f",
    "ogil": "m", "ogilbola": "m", "bola": "m", "erkak": "m", "boy": "m", "m": "m",
}
VOICE_TITLES = {"f": "qiz", "m": "o'g'il"}

# ---------- His-tuyg'ular: his -> (tezlik %, ton Hz, ovoz kuchi %) ----------
EMOTIONS = {
    "oddiy":   (0, 0, 0),
    "xursand": (20, 20, 15),
    "hayajon": (35, 28, 30),
    "xafa":    (-35, -25, -25),
    "jahl":    (15, -15, 50),
    "hayron":  (10, 40, 20),
    "qorqish": (30, 30, -10),
    "sokin":   (-25, -12, -20),
    "pichir":  (-20, -10, -60),
    "mehr":    (-20, 8, -15),
    "savol":   (0, 15, 0),
}
EMO_TITLES = {
    "oddiy": "oddiy", "xursand": "xursand", "hayajon": "hayajonli", "xafa": "xafa",
    "jahl": "jahldor", "hayron": "hayron", "qorqish": "qo'rqib", "sokin": "sokin",
    "pichir": "pichirlab", "mehr": "mehribon", "savol": "savol",
}
EN_STYLE = {
    "xursand": "cheerfully", "hayajon": "excitedly", "xafa": "sadly", "jahl": "angrily",
    "hayron": "in a surprised way", "qorqish": "fearfully", "sokin": "calmly",
    "pichir": "in a whisper", "mehr": "warmly and tenderly",
}
# Gemini 3.x TTS audio teglari
EN_TAG = {
    "xursand": "cheerful", "hayajon": "excited", "xafa": "sad", "jahl": "angry",
    "hayron": "surprised", "qorqish": "scared", "sokin": "calm",
    "pichir": "whispering", "mehr": "warm",
}
EMO_ALIASES = {
    "avto": "auto", "auto": "auto", "avtomatik": "auto",
    "oddiy": "oddiy", "tabiiy": "oddiy",
    "xursand": "xursand", "quvnoq": "xursand", "shod": "xursand", "kulib": "xursand",
    "hayajon": "hayajon", "hayajonli": "hayajon",
    "xafa": "xafa", "gamgin": "xafa", "qaygu": "xafa", "yigilab": "xafa", "yigi": "xafa",
    "jahl": "jahl", "jahldor": "jahl", "gazab": "jahl", "jahlli": "jahl",
    "hayron": "hayron", "taajjub": "hayron",
    "qorqish": "qorqish", "qorquv": "qorqish", "qorqib": "qorqish",
    "sokin": "sokin", "osoyishta": "sokin", "xotirjam": "sokin",
    "pichir": "pichir", "pichirlab": "pichir",
    "mehr": "mehr", "mehribon": "mehr", "yumshoq": "mehr",
}
EMO_SYSTEM = (
    "You label the emotion of each sentence for expressive text-to-speech. "
    "Allowed labels: oddiy, xursand, hayajon, xafa, jahl, hayron, qorqish, sokin, pichir, "
    "mehr, savol. Choose 'oddiy' when the sentence is neutral. Reply only with lines in the "
    "format 'number|label', one per sentence, and nothing else."
)

DEFAULT_SYSTEM = (
    "Sen foydali yordamchisan. Foydalanuvchi qaysi tilda yozsa, shu tilda javob ber. "
    "Formulalarni LaTeX ($...$) bilan yozma; oddiy Unicode ishlat (H₂O, x², →, ≡). "
    "Jadval ishlatma, ro'yxat va **qalin** matn ishlatsang bo'ladi."
)
MAX_HISTORY = 20

# ---------- Fayl qayta ishlash sozlamalari ----------
TG_MAX_DOWNLOAD = 20 * 1024 * 1024  # oddiy Bot API yuklab olish limiti (Telegram qo'ygan)
TG_MAX_UPLOAD = 49 * 1024 * 1024    # oddiy Bot API yuborish limiti (Telegram qo'ygan)
CHUNK_CHARS = 8000

# ---------- Subtitr sozlamalari ----------
SUB_EXTS = {".ass", ".ssa", ".srt", ".vtt"}
LINE_WIDTH = 42
BATCH_LINES = 60
BATCH_CHARS = 6000
PARALLEL = 3        # 429 chiqsa 1-2 ga tushiring

# ---------- Minus ajratish sozlamalari (ffmpeg, yengil: ~512 MB RAM ga sig'adi) ----------
MINUS_MAX_MB = int(os.getenv("MINUS_MAX_MB", "1024"))   # fayl hajmi chegarasi: 1 GB
MINUS_MAX_MIN = int(os.getenv("MINUS_MAX_MIN", "60"))   # davomiylik chegarasi: 60 daqiqa
MINUS_MAX_BYTES = MINUS_MAX_MB * 1024 * 1024
MINUS_MAX_SECONDS = MINUS_MAX_MIN * 60
BASS_HZ = int(os.getenv("BASS_HZ", "100"))              # shu chastotadan pastini (bas) saqlaydi
MP3_BITRATE = os.getenv("MP3_BITRATE", "320k")
AIR_HZ = int(os.getenv("AIR_HZ", "12000"))              # shundan yuqorisini (tarelka, havo) asl holida qaytaradi
HISS_CUT_DB = float(os.getenv("HISS_CUT_DB", "6"))       # 7 kHz dan yuqorisini yumshoq pasaytirish (shivir)
AIR_GAIN = float(os.getenv("AIR_GAIN", "0"))             # 0 = o'chiq (shivir/sibilant qaytmasin)
MINUS_TOP_HZ = int(os.getenv("MINUS_TOP_HZ", "12000"))   # shundan yuqorisi kesiladi (shivir)
VOCAL_CUT_DB = float(os.getenv("VOCAL_CUT_DB", "5"))     # vokal qoldig'i diapazonida yumshoq pasaytirish
DENOISE_NR = float(os.getenv("DENOISE_NR", "20"))        # shivirni kamaytirish kuchi (0 = o'chiq)
GATE_ON = os.getenv("MINUS_GATE", "1") == "1"            # reverb "dumi"ni qisqartiradi
# AI dvigatel (Demucs): vokalni haqiqatan ajratadi. Kamida ~2-3 GB RAM kerak; 512 MB da ishlamaydi.
# MINUS_ENGINE=demucs qilinsa yoqiladi; xato yoki RAM yetmasa avtomatik ffmpeg usuliga qaytadi.
MINUS_ENGINE = os.getenv("MINUS_ENGINE", "ffmpeg").lower()
DEMUCS_MODEL = os.getenv("DEMUCS_MODEL", "htdemucs")      # yengilroq: mdx_extra_q
DEMUCS_SEGMENT = int(os.getenv("DEMUCS_SEGMENT", "7"))    # kichik = kam RAM (htdemucs uchun eng ko'pi 7)
DEMUCS_MAX_MIN = int(os.getenv("DEMUCS_MAX_MIN", "12"))   # CPU da sekin: shundan uzun bo'lsa ffmpeg
MINUS_MAX_QUEUE = int(os.getenv("MAX_QUEUE", "10"))
MINUS_ROOT = Path(os.getenv("WORK_DIR", "/tmp/minus"))
TELE_SESSION = os.getenv("SESSION_PATH", "/tmp/minus_session")
MINUS_WAIT_TTL = 15 * 60                                  # tugma bosilgach fayl kutish vaqti
MINUS_EXTS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".amr", ".aiff",
}
VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".3gp", ".ts"}

# ---------- Minus filtrlari (512 MB RAM uchun yengil, oqimli ishlov) ----------
# Ko'p diapazonli usul (vokal stereo markazida bo'ladi):
#  1) Past chastotalar (bas, kik) asl stereo holida saqlanadi.
#  2) O'rta diapazonda markaz (bosh vokal) to'liq ayiriladi (L-R). Natija ikkala kanalga BIR XIL
#     fazada beriladi: telefon/mono dinamikda ham, quloqchinda ham tabiiy eshitiladi
#     (oldingi usulda L va R qarama-qarshi fazada bo'lib, tovush bo'g'iq chiqardi).
#  3) Yuqori chastotalar (tarelka, havo) asl stereo holida qisman qaytariladi.
#  4) Balandlik 2 o'tishda STATIK gain bilan tenglanadi (loudnorm "nafas olish"i yo'q, dinamika saqlanadi).
# Graf "[mix]" bilan tugaydi; gain va limiter minus_final_filter() da qo'shiladi.
def _lr4(kind: str, hz: int) -> str:
    """4-tartibli (Linkwitz-Riley) kesim: ikki ketma-ket Butterworth. Yig'indi tekis, qiyalik tik."""
    return f"{kind}=f={hz}:poles=2,{kind}=f={hz}:poles=2"


def _clean_chain() -> str:
    """Faqat o'rta (vokalsiz) qism uchun: shivir, reverb dumi va vokal qoldig'ini kamaytiradi.
    Balandlik tenglangandan keyingi darajada ishlaydi (gain graf boshida qo'llanadi)."""
    parts = [_lr4("lowpass", MINUS_TOP_HZ)]
    if HISS_CUT_DB > 0:    # MP3/AAC kodek shovqini L-R da ochilib qoladi: yuqori chastotani yumshatamiz
        parts.append(f"highshelf=f=7000:g=-{HISS_CUT_DB}")
    if VOCAL_CUT_DB > 0:   # keng, yumshoq cho'qqi pasaytirish (vokal formantalari ~1-4 kHz)
        parts.append(f"equalizer=f=2000:width_type=q:w=0.6:g=-{VOCAL_CUT_DB}")
    if DENOISE_NR > 0:
        parts.append(f"afftdn=nr={DENOISE_NR}:nf=-38:tn=1")
    if GATE_ON:            # yumshoq gate: jimlikdagi reverb/akis sado dumini bosadi
        parts.append("agate=threshold=0.01:ratio=1.6:attack=15:release=150:range=0.3")
    return ",".join(parts)


def _mid_ops(bal) -> str:
    """Markazni ayirish: kanallar balansi (g) va kechikishi (lag_ms) hisobga olinadi.
    Vokal chap/o'ngda bir xil balandlik va bir vaqtda bo'lmasa, oddiy L-R to'liq ayirmaydi."""
    g, lag_ms = bal
    ops = []
    if abs(lag_ms) > 0.01:
        ops.append(f"adelay={lag_ms:.4f}|0" if lag_ms > 0 else f"adelay=0|{-lag_ms:.4f}")
    ops.append(f"pan=stereo|c0=0.5*c0-{0.5 * g:.4f}*c1|c1=0.5*c0-{0.5 * g:.4f}*c1")
    return ",".join(ops)


MB_SPLITS = (300, 700, 1500, 3000)   # vokal diapazonini bo'laklarga bo'lish (Hz)


def minus_graph(kind: str, gain_db: float = 0.0, est=None) -> str:
    """Filtr grafi ('[mix]' bilan tugaydi). kind: 'mb' (ko'p diapazonli, eng yaxshi),
    'hq' (bitta balans), 'simple' (zaxira). Gain kirishda qo'llanadi, shuning uchun
    gate/denoise haqiqiy (tenglangan) darajada ishlaydi."""
    est = est or {}
    wide = est.get("wide", (1.0, 0.0))
    head = f"[0:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,volume={gain_db:.2f}dB,"
    if kind == "simple":
        return (
            head + "asplit=2[o1][o2];"
            f"[o1]{_lr4('lowpass', BASS_HZ)}[bass];"
            f"[o2]{_lr4('highpass', BASS_HZ)},{_lr4('lowpass', MINUS_TOP_HZ)},{_mid_ops((1.0, 0.0))}[mid];"
            "[bass][mid]amix=inputs=2:duration=longest,volume=2[mix]"
        )
    if kind == "mb":
        bands = est.get("bands") or [wide] * (len(MB_SPLITS) + 1)
        n = len(MB_SPLITS) + 1
        outs = "".join(f"[m{i}]" for i in range(n))
        parts = [
            "asplit=2[o1][o2]",
            f"[o1]{_lr4('lowpass', BASS_HZ)}[bass]",
            f"[o2]{_lr4('highpass', BASS_HZ)},"
            f"acrossover=split='{' '.join(map(str, MB_SPLITS))}':order=4th{outs}",
        ]
        for i in range(n):
            parts.append(f"[m{i}]{_mid_ops(bands[i])}[c{i}]")
        cs = "".join(f"[c{i}]" for i in range(n))
        parts.append(
            f"{cs}amix=inputs={n}:duration=longest:dropout_transition=0,volume={n},{_clean_chain()}[mid]"
        )
        parts.append("[bass][mid]amix=inputs=2:duration=longest:dropout_transition=0,volume=2[mix]")
        return head + ";".join(parts)
    mid = _mid_ops(wide)
    if AIR_GAIN > 0:
        return (
            head + "asplit=3[o1][o2][o3];"
            f"[o1]{_lr4('lowpass', BASS_HZ)}[bass];"
            f"[o2]{_lr4('highpass', BASS_HZ)},{_lr4('lowpass', AIR_HZ)},{mid},{_clean_chain()}[mid];"
            f"[o3]{_lr4('highpass', AIR_HZ)},volume={AIR_GAIN}[air];"
            "[bass][mid][air]amix=inputs=3:duration=longest:dropout_transition=0,volume=3[mix]"
        )
    return (
        head + "asplit=2[o1][o2];"
        f"[o1]{_lr4('lowpass', BASS_HZ)}[bass];"
        f"[o2]{_lr4('highpass', BASS_HZ)},{mid},{_clean_chain()}[mid];"
        "[bass][mid]amix=inputs=2:duration=longest:dropout_transition=0,volume=2[mix]"
    )


def minus_final_filter(graph: str) -> str:
    return f"{graph};[mix]alimiter=limit=0.95:level=0[out]"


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
user_voice = defaultdict(lambda: "f")        # "f" (qiz) yoki "m" (o'g'il)
user_emotion = defaultdict(lambda: "auto")   # "auto" yoki his nomi
user_city = defaultdict(lambda: DEFAULT_CITY)  # uid -> joylashuv
SEARCH_TOOL = types.Tool(google_search=types.GoogleSearch())

# ---------- Minus holati (Telethon + PTB o'rtasida umumiy) ----------
MINUS_READY = TELETHON_OK and bool(API_ID) and bool(API_HASH)
tele = None            # Telethon klienti (post_init'da yaratiladi)
PTB_BOT = None         # PTB bot obyekti (holat xabarlarini tahrirlash uchun)
minus_slot = None      # bir vaqtda faqat bitta fayl ishlanadi
MINUS_WAIT = {}        # uid -> kutish muddati (tugma bosilgan)
MINUS_RECENT = {}      # uid -> oxirgi marta Telethon fayl ushlagan vaqt
minus_jobs = {}        # job_id -> MinusJob
minus_active = {}      # uid -> MinusJob
minus_waiting = []     # navbatdagi job_id lar
_minus_tasks = set()


# =====================================================================
#                         MA'LUMOTLAR BAZASI
# =====================================================================
_dir = os.path.dirname(DB_PATH)
if _dir:
    os.makedirs(_dir, exist_ok=True)
_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row
_db_lock = threading.Lock()
with _db_lock:
    _db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            first_seen INTEGER, last_seen INTEGER,
            msg_count INTEGER DEFAULT 0, blocked INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, ts INTEGER,
            role TEXT, kind TEXT, text TEXT);
        CREATE INDEX IF NOT EXISTS idx_msg_uid ON messages(uid, id);
        CREATE INDEX IF NOT EXISTS idx_msg_ts ON messages(ts);
        CREATE TABLE IF NOT EXISTS vip_access(
            uid INTEGER NOT NULL, feature TEXT NOT NULL,
            expires_at INTEGER NOT NULL DEFAULT 0,
            granted_by INTEGER, updated_at INTEGER NOT NULL,
            PRIMARY KEY(uid, feature));
        CREATE TABLE IF NOT EXISTS bot_settings(
            key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS vip_payments(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid INTEGER NOT NULL,
            feature TEXT NOT NULL,
            amount INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL,
            reviewed_by INTEGER,
            reviewed_at INTEGER);
        CREATE INDEX IF NOT EXISTS idx_vip_payments_status ON vip_payments(status, id);
        """
    )
    _db.commit()


def q(sql: str, args: tuple = ()) -> list:
    with _db_lock:
        cur = _db.execute(sql, args)
        rows = cur.fetchall()
        _db.commit()
    return rows


def one(sql: str, args: tuple = ()):
    rows = q(sql, args)
    return rows[0][0] if rows else 0


VIP_FEATURES = {
    "tts": "🎙 Matnni ovozlashtirish",
    "files": "📝 SRT yaratish va fayllarni tahrirlash",
    "minus": "🎹 Minusovka ajratish",
}
VIP_ALIASES = {
    "tts": "tts", "voice": "tts", "ovoz": "tts", "audio": "tts",
    "files": "files", "file": "files", "srt": "files", "fayl": "files",
    "minus": "minus", "minusovka": "minus",
}


def get_setting(key: str, default: str = "") -> str:
    rows = q("SELECT value FROM bot_settings WHERE key=?", (key,))
    return str(rows[0][0]) if rows else default


def set_setting(key: str, value: str) -> None:
    q("INSERT INTO bot_settings(key,value) VALUES(?,?) "
      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def vip_active(uid: int, feature: str) -> bool:
    if is_admin(uid):
        return True
    row = q("SELECT expires_at FROM vip_access WHERE uid=? AND feature=?", (uid, feature))
    if not row:
        return False
    expires = int(row[0][0] or 0)
    return expires == 0 or expires > now_ts()


def vip_expiry_text(uid: int, feature: str) -> str:
    row = q("SELECT expires_at FROM vip_access WHERE uid=? AND feature=?", (uid, feature))
    if not row:
        return "Faol emas"
    expires = int(row[0][0] or 0)
    return "Muddatsiz" if expires == 0 else fmt_ts(expires)


def vip_offer_text(uid: int, feature: str) -> str:
    price = get_setting("price_" + feature, "Belgilanmagan")
    card = get_setting("card_details", "Admin hali karta ma'lumotini kiritmagan.")
    return (
        f"🔒 {VIP_FEATURES[feature]} — VIP xizmati\n\n"
        f"💳 Narx: {price} so'm\n"
        f"💳 Karta: {card}\n\n"
        "To'lovni amalga oshirgach, quyidagi tugmani bosing va chek rasmini yoki faylini "
        "shu botga yuboring. Bot chekni administratorga yetkazadi. Admin tasdiqlagandan "
        "keyin VIP avtomatik faollashadi.\n"
        "VIP holatini /vip orqali tekshirishingiz mumkin."
    )


def vip_buy_kb(feature: str = None) -> InlineKeyboardMarkup:
    rows = []
    keys = [feature] if feature in VIP_FEATURES else list(VIP_FEATURES)
    for key in keys:
        rows.append([btn("🧾 " + VIP_FEATURES[key] + " uchun to'lov", f"p:buy:{key}", "success")])
    rows.append([btn("⬅️ Menyu", "m:home", "primary")])
    return InlineKeyboardMarkup(rows)


def vip_access_text(uid: int) -> str:
    lines = ["💎 VIP XIZMATLARI", ""]
    for key, title in VIP_FEATURES.items():
        price = get_setting("price_" + key, "Belgilanmagan")
        state = "✅ Faol" if vip_active(uid, key) else "🔒 VIP kerak"
        lines.append(f"{title}\n   Narx: {price} so'm · {state}")
    lines += ["", "💳 To'lov kartasi:",
              get_setting("card_details", "Admin karta ma'lumotini hali kiritmagan."), "",
              "Xizmat uchun to'lov qiling, so'ng tugmani bosib chekni shu botga yuboring. "
              "Admin tasdiqlagach VIP faollashadi."]
    return "\n".join(lines)


async def require_vip(message, uid: int, feature: str) -> bool:
    if vip_active(uid, feature):
        return True
    await message.reply_text(vip_offer_text(uid, feature), reply_markup=vip_buy_kb(feature))
    return False


def now_ts() -> int:
    return int(datetime.now(timezone.utc).timestamp())


def day_start_ts(days_back: int = 0) -> int:
    n = datetime.now(timezone(timedelta(hours=TZ_OFFSET)))
    start = n.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back)
    return int(start.timestamp())


def fmt_ts(ts: int) -> str:
    return datetime.fromtimestamp(ts, timezone(timedelta(hours=TZ_OFFSET))).strftime("%d.%m %H:%M")


def clip(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def upsert_user(u):
    now = now_ts()
    q(
        "INSERT INTO users(id,username,first_name,first_seen,last_seen,msg_count) "
        "VALUES(?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET "
        "username=excluded.username, first_name=excluded.first_name, "
        "last_seen=excluded.last_seen, msg_count=msg_count+1, blocked=0",
        (u.id, u.username or "", u.first_name or "", now, now),
    )


def log_msg(uid: int, role: str, kind: str, text: str):
    try:
        q(
            "INSERT INTO messages(uid,ts,role,kind,text) VALUES(?,?,?,?,?)",
            (uid, now_ts(), role, kind, (text or "")[:4000]),
        )
    except Exception:
        log.exception("log_msg failed")


def msg_kind(m):
    if m.text:
        return ("command" if m.text.startswith("/") else "text"), m.text
    if m.photo:
        return "photo", m.caption or "[rasm]"
    if m.voice:
        return "voice", "[ovozli xabar]"
    if m.document:
        return "document", f"[{m.document.file_name}] {m.caption or ''}".strip()
    if m.audio:
        return "audio", f"[{m.audio.file_name or 'audio'}] {m.caption or ''}".strip()
    if m.video:
        return "video", f"[{m.video.file_name or 'video'}] {m.caption or ''}".strip()
    return "other", m.caption or "[boshqa]"


def display_name(r) -> str:
    name = r["first_name"] or "Noma'lum"
    return name + (f" @{r['username']}" if r["username"] else "")


# =====================================================================
#              TUGMALAR (RANGLI) VA ANIMATSIYA YORDAMCHILARI
# =====================================================================
def btn(text: str, data: str, style: str = "primary", icon: str = None) -> InlineKeyboardButton:
    """Rangli tugma. style: primary (ko'k), success (yashil), danger (qizil)."""
    kw = {}
    if STYLE_BUTTONS and style:
        kw["style"] = style
    if STYLE_BUTTONS and icon and CUSTOM_ICONS.get(icon):
        kw["icon_custom_emoji_id"] = CUSTOM_ICONS[icon]
    return InlineKeyboardButton(text, callback_data=data, api_kwargs=kw or None)


SPIN = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
WEATHER_FRAMES = ["🌤", "⛅", "🌥", "☁️", "🌦", "🌧", "⛈", "🌈"]
IMG_FRAMES = ["🎨", "🖌", "🖼", "✨"]
VOICE_FRAMES = ["🎙", "🔊", "🎵", "🎶"]
BRAIN_FRAMES = ["🧠", "💭", "🔍", "💡"]


class Busy:
    """Uzoq ish paytida xabarda aylanuvchi emoji animatsiyasini ko'rsatadi."""

    def __init__(self, message, label, frames=SPIN, existing=None):
        self.message, self.label, self.frames, self.existing = message, label, frames, existing
        self.msg = None
        self.stop = asyncio.Event()
        self.task = None

    async def __aenter__(self):
        first = f"{self.frames[0]} {self.label}"
        try:
            if self.existing is not None:
                self.msg = self.existing
                await self.msg.edit_text(first)
            else:
                self.msg = await self.message.reply_text(first)
            self.task = asyncio.create_task(self._run())
        except Exception:
            self.msg = None
        return self

    async def _run(self):
        i = 1
        while not self.stop.is_set():
            try:
                await asyncio.wait_for(self.stop.wait(), 1.2)
            except asyncio.TimeoutError:
                pass
            if self.stop.is_set():
                break
            try:
                await self.msg.edit_text(f"{self.frames[i % len(self.frames)]} {self.label}")
            except Exception:
                pass
            i += 1

    async def __aexit__(self, *exc):
        self.stop.set()
        if self.task:
            try:
                await self.task
            except Exception:
                pass
        if self.msg is not None and self.existing is None:
            try:
                await self.msg.delete()
            except Exception:
                pass
        return False


def bar(i: int, n: int, w: int = 10) -> str:
    filled = int(w * i / max(n, 1))
    return "▰" * filled + "▱" * (w - filled)


async def edit(qy, text: str, kb=None):
    try:
        await qy.edit_message_text(text[:4000], reply_markup=kb)
    except BadRequest as e:
        if "not modified" not in str(e).lower():
            raise


async def anim_edit(qy, text: str, kb=None):
    """Menyular orasida qisqa o'tish animatsiyasi (▰▱▱ → ▰▰▱), keyin kontent."""
    for frame in ("▰▱▱▱", "▰▰▰▱"):
        try:
            await qy.edit_message_text(frame)
        except Exception:
            break
        await asyncio.sleep(0.18)
    await edit(qy, text, kb)


# =====================================================================
#                      MATNNI TELEGRAM UCHUN TOZALASH
# =====================================================================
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


async def send_long_to(message, text: str):
    for i in range(0, len(text), 3500):
        chunk = text[i : i + 3500]
        try:
            await message.reply_text(to_telegram_html(chunk), parse_mode=ParseMode.HTML)
        except Exception:
            await message.reply_text(clean_latex(chunk))


async def send_long(update: Update, text: str):
    await send_long_to(update.message, text)


# =====================================================================
#                        GEMINI BILAN SUHBAT
# =====================================================================
def build_system(uid: int) -> str:
    now = datetime.now(timezone(timedelta(hours=TZ_OFFSET)))
    s = system_prompts[uid]
    s += (
        f"\n\nBugungi sana va vaqt: {now:%d.%m.%Y %H:%M} (UTC+{TZ_OFFSET}). "
        "Ob-havo, yangiliklar, valyuta kursi, sport natijalari kabi joriy ma'lumot "
        "so'ralsa, Google qidiruvidan foydalanib aniq javob ber; «internetga ulana olmayman» "
        f"dema. Foydalanuvchining joylashuvi: {user_city[uid]}. «Bugungi ob-havo», «havo qanday» "
        "kabi savollarda joy aytilmasa, shu joy uchun javob ber."
    )
    return s


async def ask_gemini(uid: int, parts: list) -> str:
    h = history[uid]
    h.append(types.Content(role="user", parts=parts))
    system_text = build_system(uid)
    resp = None
    try:
        for tools in ([SEARCH_TOOL], None):  # avval qidiruv bilan, bo'lmasa qidiruvsiz
            try:
                resp = await client.aio.models.generate_content(
                    model=models[uid],
                    contents=h,
                    config=types.GenerateContentConfig(
                        system_instruction=system_text, tools=tools
                    ),
                )
                break
            except Exception as e:
                if tools is None:
                    raise
                log.warning("qidiruv bilan so'rov xato, qidiruvsiz urinaman: %s", str(e)[:200])
    except Exception:
        h.pop()  # xato bo'lsa tarixni buzmaslik uchun
        raise
    answer = resp.text or "(javob olinmadi)"
    h.append(types.Content(role="model", parts=[types.Part.from_text(text=answer)]))
    del h[:-MAX_HISTORY]
    while h and h[0].role != "user":
        h.pop(0)
    log_msg(uid, "bot", "text", answer)
    return answer


# =====================================================================
#                       BOSH MENYU (RANGLI TUGMALAR)
# =====================================================================
HELP_TEXT = (
    "ℹ️ YORDAM\n\n"
    "• Matn yozing — javob beraman (ob-havo, yangilik, kurs — internetdan qidiraman)\n"
    "• Rasm yuboring — tahlil qilaman\n"
    "• Ovozli xabar yuboring — matnga o'girib javob beraman\n"
    "• Subtitr (ASS, SRT, VTT) yuboring — o'zbekchaga tarjima qilib, 2 qatorli SRT qaytaraman\n"
    "• Boshqa fayl (ZIP, TXT, PDF, BIN...) yuboring — izohga nima qilishni yozing\n"
    "• Qo'shiqdan minus (vokalsiz musiqa) olish — /minus yoki menyudagi 🎹 tugma\n\n"
    "Buyruqlar:\n"
    "/menu — tugmali menyu\n"
    "/image <tavsif> — rasm yaratish\n"
    "/tts <matn> — ovozga aylantirish\n"
    "   /tts qiz Salom! · /tts ogil xafa Hammasi tugadi...\n"
    "   /tts gemini qiz xursand Ura! — Gemini ovozi\n"
    "/voice qiz | ogil — doimiy ovoz\n"
    "/emotion avto | xursand | xafa | jahl | hayajon | hayron | qorqish | sokin | pichir | "
    "mehr | oddiy — doimiy his\n"
    "/minus — qo'shiqdan minus olish (audio fayl)\n"
    "/minuscheck — minus tizimini tekshirish\n"
    "/city <joy> — ob-havo uchun joy (hozirgi: standart)\n"
    "/persona <matn> — bot xarakteri\n"
    "/model <nom> — modelni almashtirish\n"
    "/reset — suhbatni tozalash\n\n"
    "Xabarlaringiz bot sifatini yaxshilash va statistika uchun saqlanadi."
)


def home_kb(uid: int) -> InlineKeyboardMarkup:
    rows = [
        [btn("🌤 Ob-havo", "m:weather", "primary", "weather"),
         btn("🎨 Rasm yaratish", "m:image", "success", "image")],
        [btn("🎙 Ovoz", "m:voice", "primary", "voice"),
         btn("📁 Fayl / Subtitr", "m:files", "success", "files")],
        [btn("🎹 Minus ajratish", "m:minus", "success", "minus")],
        [btn("💎 VIP xizmatlari", "m:vip", "success")],
        [btn("📍 Joylashuv", "m:city", "primary", "city"),
         btn("❓ Yordam", "m:help", "primary", "help")],
        [btn("🗑 Suhbatni tozalash", "m:reset", "danger", "reset")],
    ]
    if is_admin(uid):
        rows.append([btn("🛠 Admin panel", "adm:menu", "danger", "admin")])
    return InlineKeyboardMarkup(rows)


def home_text(uid: int) -> str:
    return (
        "Salom, men Sunnatullo tomonidan yaratilgan Ai botman. 🤖\n\n"
        "Savolingizni yozing yoki tugmalardan birini tanlang 👇"
    )


def nav_kb(back: str = "m:home", label: str = "⬅️ Menyu", style: str = "primary") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[btn(label, back, style)]])


def voice_menu(uid: int):
    g, e = user_voice[uid], user_emotion[uid]
    e_title = "avto (gaplarga qarab)" if e == "auto" else EMO_TITLES[e]
    text = (
        "🎙 OVOZ SOZLAMALARI\n\n"
        f"Ovoz: {VOICE_TITLES[g]}\nHis: {e_title}\n\n"
        "Buyruqlar bilan ham boshqarish mumkin:\n"
        "/tts <matn> — ovozga aylantirish\n"
        "   /tts qiz Salom! · /tts ogil xafa Hammasi tugadi...\n"
        "   /tts gemini qiz xursand Ura! — Gemini ovozi\n"
        "/voice qiz | ogil — doimiy ovoz\n"
        "/emotion avto | xursand | xafa | jahl | hayajon | hayron | qorqish | sokin | pichir | "
        "mehr | oddiy — doimiy his\n\n"
        "Yoki ovoz va hisni tugmalardan tanlang, so'ng «Matn yuborish» tugmasini bosing 👇"
    )

    def sel(cond, t):
        return ("✅ " + t) if cond else t

    kb = InlineKeyboardMarkup([
        [btn(sel(g == "f", "👧 Qiz"), "v:f", "success"),
         btn(sel(g == "m", "👦 O'g'il"), "v:m", "primary")],
        [btn(sel(e == "auto", "🤖 Avto"), "e:auto", "primary"),
         btn(sel(e == "oddiy", "😐 Oddiy"), "e:oddiy", "primary")],
        [btn(sel(e == "xursand", "😊 Xursand"), "e:xursand", "success"),
         btn(sel(e == "hayajon", "🤩 Hayajon"), "e:hayajon", "success")],
        [btn(sel(e == "xafa", "😢 Xafa"), "e:xafa", "primary"),
         btn(sel(e == "mehr", "🤗 Mehr"), "e:mehr", "success")],
        [btn(sel(e == "jahl", "😠 Jahl"), "e:jahl", "danger"),
         btn(sel(e == "hayron", "😲 Hayron"), "e:hayron", "primary")],
        [btn(sel(e == "qorqish", "😨 Qo'rqish"), "e:qorqish", "danger"),
         btn(sel(e == "pichir", "🤫 Pichir"), "e:pichir", "primary")],
        [btn("🎙 Matn yuborish", "t:go", "success")],
        [btn("⬅️ Menyu", "m:home", "primary")],
    ])
    return text, kb


def weather_prompt(uid: int) -> str:
    return (
        f"Hozir {user_city[uid]} uchun ob-havo qanday? Harorat, his qilinishi, osmon holati, "
        "shamol, yog'ingarchilik va ertangi prognozni qisqa va aniq ayt. Google qidiruvidan foydalan."
    )


def minus_text() -> str:
    return (
        "🎹 MINUS AJRATISH\n\n"
        "Qo'shiqni audio fayl (MP3, M4A, WAV, FLAC...) qilib shu yerga yuboring. "
        "Men undan vokalni olib tashlab, minus (musiqa) qaytaraman.\n\n"
        f"📏 Hajm: {MINUS_MAX_MB} MB gacha\n"
        f"⏱ Uzunlik: {MINUS_MAX_MIN} daqiqagacha\n\n"
        "ℹ️ Natija taxminiy: vokal stereoda o'rtada turgan qo'shiqlarda yaxshi ishlaydi. "
        "Mono (bitta kanalli) qo'shiqlarda ishlamaydi. Bas saqlanadi, lekin ba'zan vokal "
        "aks sadosi eshitilib qolishi mumkin.\n\n"
        "Faylni 15 daqiqa ichida yuboring."
    )


async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    m = await update.message.reply_text("👋")
    for t in (
        "👋 Sal",
        "👋 Salom,",
        "👋 Salom, men Sunnatullo",
        "👋 Salom, men Sunnatullo tomonidan",
        "✨ Salom, men Sunnatullo tomonidan yaratilgan Ai botman",
    ):
        await asyncio.sleep(0.45)
        try:
            await m.edit_text(t)
        except Exception:
            pass
    await asyncio.sleep(0.3)
    try:
        await m.edit_text(home_text(uid), reply_markup=home_kb(uid))
    except Exception:
        await update.message.reply_text(home_text(uid), reply_markup=home_kb(uid))


async def menu_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    await update.message.reply_text(home_text(uid), reply_markup=home_kb(uid))


async def help_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP_TEXT, reply_markup=nav_kb())


async def menu_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qy = update.callback_query
    uid = qy.from_user.id
    data = qy.data
    toast = None
    if data in ("v:f", "v:m"):
        toast = f"✅ Ovoz: {VOICE_TITLES[data[2]]}"
    elif data.startswith("e:"):
        toast = "✅ His tanlandi"
    elif data == "m:reset":
        toast = "🗑 Suhbat tozalandi"
    await qy.answer(toast)

    try:
        if data == "m:home":
            ctx.user_data.pop("wait", None)
            MINUS_WAIT.pop(uid, None)
            await anim_edit(qy, home_text(uid), home_kb(uid))
        elif data == "m:cancel":
            ctx.user_data.pop("wait", None)
            MINUS_WAIT.pop(uid, None)
            await edit(qy, home_text(uid), home_kb(uid))
        elif data == "m:help":
            await anim_edit(qy, HELP_TEXT, nav_kb())
        elif data == "m:vip":
            await anim_edit(qy, vip_access_text(uid), vip_buy_kb())
        elif data == "m:files":
            await anim_edit(
                qy,
                "📁 FAYL VA SUBTITR\n\n"
                "• Subtitr (.ass .srt .vtt) yuboring — o'zbekchaga tarjima qilib, ko'pi bilan 2 qatorli "
                ".srt qaytaraman.\n"
                "• Boshqa fayl (ZIP, TXT, PDF, BIN...) yuboring va izohga nima qilishni yozing, masalan: "
                "«o'zbekchaga tarjima qil».\n\n"
                "Oddiy fayllar 20 MB gacha. Qo'shiqdan minus olish uchun menyudagi "
                "🎹 tugmasidan foydalaning (1 GB gacha).",
                nav_kb(),
            )
        elif data == "m:city":
            await anim_edit(
                qy,
                f"📍 Joylashuvingiz:\n{user_city[uid]}\n\n"
                "Ob-havo shu joy uchun aytiladi. O'zgartirish: /city Nukus\n"
                "Standartga qaytarish: /city Beruniy",
                nav_kb(),
            )
        elif data == "m:reset":
            history[uid].clear()
        elif data == "m:weather":
            async with Busy(qy.message, "Ob-havo aniqlanmoqda...", WEATHER_FRAMES):
                try:
                    answer = await ask_gemini(uid, [types.Part.from_text(text=weather_prompt(uid))])
                except Exception as e:
                    answer = f"Ob-havoni aniqlab bo'lmadi: {str(e)[:200]}"
            await send_long_to(qy.message, answer)
        elif data == "m:minus":
            if not vip_active(uid, "minus"):
                await anim_edit(qy, vip_offer_text(uid, "minus"), nav_kb())
            elif tele is None:
                await anim_edit(
                    qy,
                    "🎹 Minus funksiyasi hozir ishlamayapti.\n\n"
                    "Railway Variables'da API_ID va API_HASH (my.telegram.org dan) bo'lishi va "
                    "telethon o'rnatilgan bo'lishi kerak. Tekshirish: /minuscheck",
                    nav_kb(),
                )
            else:
                ctx.user_data.pop("wait", None)
                MINUS_WAIT[uid] = time.time() + MINUS_WAIT_TTL
                await anim_edit(qy, minus_text(), nav_kb("m:cancel", "❌ Bekor qilish", "danger"))
        elif data == "m:image":
            ctx.user_data["wait"] = "image"
            await anim_edit(
                qy,
                "🎨 Qanday rasm chizay?\n\nTavsifni shu yerga yozing (o'zbekcha bo'ladi). Masalan:\n"
                "«Tog'lar ustida quyosh botishi, old planda qizil mashina»",
                nav_kb("m:cancel", "❌ Bekor qilish", "danger"),
            )
        elif data == "m:voice":
            text, kb = voice_menu(uid)
            await anim_edit(qy, text, kb)
        elif data in ("v:f", "v:m"):
            user_voice[uid] = data[2]
            text, kb = voice_menu(uid)
            await edit(qy, text, kb)
        elif data.startswith("e:"):
            user_emotion[uid] = data[2:]
            text, kb = voice_menu(uid)
            await edit(qy, text, kb)
        elif data == "t:go":
            ctx.user_data["wait"] = "tts"
            await anim_edit(
                qy,
                "🎙 Ovozga aylantirish uchun matnni shu yerga yozing.\n\n"
                f"Ovoz: {VOICE_TITLES[user_voice[uid]]} · His: "
                f"{'avto' if user_emotion[uid] == 'auto' else EMO_TITLES[user_emotion[uid]]}",
                nav_kb("m:cancel", "❌ Bekor qilish", "danger"),
            )
    except Exception:
        log.exception("menu callback error")


# =====================================================================
#                             BUYRUQLAR
# =====================================================================
async def reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    history[update.effective_user.id].clear()
    await update.message.reply_text("🗑 Suhbat tozalandi.")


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


async def myid_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"Sizning Telegram ID'ingiz: {update.effective_user.id}")


async def city_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    city = " ".join(ctx.args).strip()[:100]
    if not city:
        await update.message.reply_text(
            f"📍 Joylashuvingiz: {user_city[uid]}\n\n"
            "O'zgartirish: /city Nukus\nStandartga qaytarish: /city Beruniy"
        )
        return
    if norm_word(city) in ("beruniy", "default", "standart", "reset"):
        user_city[uid] = DEFAULT_CITY
        await update.message.reply_text(f"✅ Standart joy qaytarildi:\n{DEFAULT_CITY}")
        return
    user_city[uid] = city
    await update.message.reply_text(f"✅ Joylashuv saqlandi: {city}\nEndi «bugungi ob-havo» desangiz yetadi.")


async def minus_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not await require_vip(update.message, uid, "minus"):
        return
    if tele is None:
        await update.message.reply_text(
            "🎹 Minus funksiyasi hozir ishlamayapti.\n"
            "Railway Variables'da API_ID va API_HASH bo'lishi kerak. Tekshirish: /minuscheck",
            reply_markup=nav_kb(),
        )
        return
    ctx.user_data.pop("wait", None)
    MINUS_WAIT[uid] = time.time() + MINUS_WAIT_TTL
    await update.message.reply_text(minus_text(), reply_markup=nav_kb("m:cancel", "❌ Bekor qilish", "danger"))


async def minuscheck_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Minus tizimi nimasi ishlamayotganini ko'rsatadi."""
    msg = await update.message.reply_text("🔎 Tekshirilmoqda...")
    lines = [f"Python: {sys.version.split()[0]}"]
    for tool in ("ffmpeg", "ffprobe"):
        lines.append(f"{tool}: {'✅' if shutil.which(tool) else '❌ topilmadi'}")
    if shutil.which("ffmpeg"):
        try:
            r = await asyncio.to_thread(
                subprocess.run, ["ffmpeg", "-version"], capture_output=True, text=True, timeout=20
            )
            first = (r.stdout.splitlines() or ["?"])[0]
            lines.append(f"ffmpeg versiyasi: {first[:60]}")
        except Exception as e:
            lines.append(f"ffmpeg: ❌ {str(e)[:120]}")
    lines.append(f"Telethon: {'✅ ishlayapti' if tele is not None else '❌ o‘chiq (API_ID/API_HASH?)'}")
    try:
        mem = {}
        for ln in open("/proc/meminfo"):
            k, v = ln.split(":")
            mem[k] = int(v.split()[0]) // 1024
        lines.append(f"RAM: {mem.get('MemAvailable', 0)} MB bo'sh / {mem.get('MemTotal', 0)} MB")
    except Exception:
        pass
    try:
        MINUS_ROOT.mkdir(parents=True, exist_ok=True)
        du = shutil.disk_usage(str(MINUS_ROOT))
        lines.append(f"Disk: {du.free // 1024 // 1024} MB bo'sh")
    except Exception:
        pass
    try:
        await msg.edit_text("\n".join(lines))
    except Exception:
        await update.message.reply_text("\n".join(lines))


# =====================================================================
#                          RASM YARATISH
# =====================================================================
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


async def do_image(message, prompt: str):
    await message.chat.send_action(ChatAction.UPLOAD_PHOTO)
    async with Busy(message, "Rasm chizilmoqda...", IMG_FRAMES):
        en_prompt = await to_english_prompt(prompt)
        caption = ("🎨 " + en_prompt)[:900]

        try:
            resp = await client.aio.models.generate_content(
                model=IMAGE_MODEL,
                contents=en_prompt,
                config=types.GenerateContentConfig(response_modalities=["TEXT", "IMAGE"]),
            )
            for part in resp.candidates[0].content.parts:
                if part.inline_data and part.inline_data.data:
                    await message.reply_photo(io.BytesIO(part.inline_data.data), caption=caption)
                    return
        except Exception as e:
            log.warning("gemini image failed: %s", str(e)[:200])

        try:
            img = await free_image(en_prompt)
            await message.reply_photo(io.BytesIO(img), caption=caption)
        except Exception:
            log.exception("fallback image error")
            await message.reply_text("Rasm yaratib bo'lmadi, birozdan keyin urinib ko'ring.")


async def image_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    prompt = " ".join(ctx.args)
    if not prompt:
        await update.message.reply_text(
            "Masalan: /image tog'lar ustida quyosh botishi, old planda qizil mashina\n"
            "Yoki /menu → 🎨 Rasm yaratish",
        )
        return
    await do_image(update.message, prompt)


# =====================================================================
#              MATNNI OVOZGA AYLANTIRISH (QIZ/O'G'IL + HIS)
# =====================================================================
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


def split_sentences(text: str) -> list:
    parts = re.split(r"(?<=[.!?…])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def heuristic_emotion(s: str) -> str:
    s = s.strip()
    if s.endswith("?!") or s.endswith("!?"):
        return "hayron"
    if s.endswith("?"):
        return "savol"
    if s.endswith("!!"):
        return "hayajon"
    if s.endswith("!"):
        return "jahl" if (s.isupper() and len(s) > 3) else "xursand"
    if s.endswith("...") or s.endswith("…"):
        return "xafa"
    return "oddiy"


async def label_emotions(sents: list) -> list:
    """Har bir gapning hissini Gemini orqali aniqlaydi; xato bo'lsa belgilarga qarab taxmin qiladi."""
    labels = {}
    try:
        payload = "\n".join(f"{i}|{s}" for i, s in enumerate(sents))
        resp = await client.aio.models.generate_content(
            model=CHAT_MODEL,
            contents=payload,
            config=types.GenerateContentConfig(system_instruction=EMO_SYSTEM),
        )
        for ln in (resp.text or "").lower().splitlines():
            m = re.match(r"^\s*(\d+)\s*\|\s*([a-z]+)", ln)
            if m and m.group(2) in EMOTIONS:
                labels[int(m.group(1))] = m.group(2)
    except Exception as e:
        log.warning("emotion label failed: %s", str(e)[:200])
    return [labels.get(i) or heuristic_emotion(s) for i, s in enumerate(sents)]


async def edge_tts_bytes(text: str, voice: str, pitch: str, rate: str, volume: str):
    """(audio, his_sozlamasi_qabul_qilindimi) qaytaradi. Sozlama rad etilsa, oddiy ovozda o'qiydi."""
    async def run(**kw):
        comm = edge_tts.Communicate(text, voice, **kw)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
        return bytes(buf)

    try:
        out = await run(pitch=pitch, rate=rate, volume=volume)
        if out:
            return out, True
        log.warning("prosody bo'sh audio berdi (%s %s %s)", pitch, rate, volume)
    except Exception as e:
        log.warning("prosody rad etildi (%s %s %s): %s", pitch, rate, volume, str(e)[:150])
    out = await run()
    if not out:
        raise RuntimeError("bo'sh audio")
    return out, False


async def edge_expressive(sents: list, labels: list, voice: str, gender: str):
    """Har bir gapni o'z hissi bilan o'qiydi. (audio, hammasi_his_bilan_o'qildimi) qaytaradi."""
    sem = asyncio.Semaphore(4)
    applied = []

    async def one_sentence(s: str, emo: str) -> bytes:
        rate, pitch, vol = EMOTIONS[emo]
        p = BASE_PITCH[gender] + pitch
        try:
            async with sem:
                data, ok = await edge_tts_bytes(s, voice, f"{p:+d}Hz", f"{rate:+d}%", f"{vol:+d}%")
            applied.append(ok)
            return data
        except Exception as e:
            log.warning("sentence tts failed: %s", str(e)[:120])
            return b""

    parts = await asyncio.gather(*(one_sentence(s, e) for s, e in zip(sents, labels)))
    out = b"".join(parts)
    if not out:
        raise RuntimeError("audio hosil bo'lmadi")
    return out, bool(applied) and all(applied)


def gemini_text(sents: list, labels: list, use_tags: bool) -> str:
    if use_tags:
        out = []
        for s, e in zip(sents, labels):
            tag = EN_TAG.get(e)
            out.append(f"[{tag}] {s}" if tag else s)
        return " ".join(out)
    dominant = Counter(labels).most_common(1)[0][0]
    style = EN_STYLE.get(dominant)
    joined = " ".join(sents)
    return f"Say {style}: {joined}" if style else joined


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
            "O'zgartirish: /voice qiz yoki /voice ogil\nYoki /menu → 🎙 Ovoz"
        )
        return
    user_voice[uid] = g
    await update.message.reply_text(f"✅ Endi /tts {VOICE_TITLES[g]} ovozida gapiradi.")


async def emotion_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    e = EMO_ALIASES.get(norm_word(ctx.args[0])) if ctx.args else None
    if e is None:
        cur = user_emotion[uid]
        title = "avto (gaplarga qarab)" if cur == "auto" else EMO_TITLES[cur]
        await update.message.reply_text(
            f"Joriy his: {title}\n\nO'zgartirish: /emotion avto, xursand, hayajon, xafa, "
            "jahl, hayron, qorqish, sokin, pichir, mehr, oddiy"
        )
        return
    user_emotion[uid] = e
    title = "avto (gaplarga qarab)" if e == "auto" else EMO_TITLES[e]
    await update.message.reply_text(f"✅ Endi /tts shu his bilan gapiradi: {title}")


async def do_tts(message, uid: int, text: str, lang=None, gender=None, emo=None, engine=None):
    if not await require_vip(message, uid, "tts"):
        return
    text = text[:1500]
    gender = gender or user_voice[uid]
    emo = emo or user_emotion[uid]
    if lang is None:
        lang = "ru" if re.search(r"[а-яё]", text.lower()) else "uz"
    await message.chat.send_action(ChatAction.RECORD_VOICE)

    async with Busy(message, "Ovoz tayyorlanmoqda...", VOICE_FRAMES):
        sents = split_sentences(text) or [text]
        if emo == "auto":
            labels = await label_emotions(sents)
        else:
            labels = [emo] * len(sents)
        used = ", ".join(dict.fromkeys(EMO_TITLES[x] for x in labels))
        base_caption = f"🎙 {VOICE_TITLES[gender]} ovozi · his: {used}"
        errors = []

        order = ["gemini", "edge"] if engine == "gemini" else ["edge", "gemini"]
        for eng in order:
            if eng == "edge":
                try:
                    mp3, ok = await edge_expressive(sents, labels, EDGE_VOICES[lang][gender], gender)
                    bio = io.BytesIO(mp3)
                    bio.name = "speech.mp3"
                    cap = base_caption + ("" if ok else "\n⚠️ his sozlamasi qabul qilinmadi, oddiy ovozda o'qildi")
                    await message.reply_audio(bio, caption=cap)
                    return
                except Exception as e:
                    errors.append(f"edge-tts: {str(e)[:140]}")
                    log.warning("edge-tts failed: %s", str(e)[:200])
            else:
                for model, new_format in GEMINI_TTS_TRIES:
                    try:
                        gtext = gemini_text(sents, labels, model.startswith("gemini-3"))
                        data = await gemini_tts_rest(model, gtext, new_format, GEMINI_VOICES[gender])
                        wav = io.BytesIO(to_wav(data))
                        wav.name = "speech.wav"
                        await message.reply_audio(wav, caption=base_caption + " · Gemini")
                        return
                    except Exception as e:
                        errors.append(f"{model}: {str(e)[:140]}")
                        log.warning("tts %s failed: %s", model, str(e)[:200])

        await message.reply_text("Ovozga aylantirib bo'lmadi:\n" + "\n".join(errors)[:3500])


async def tts_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    args = list(ctx.args)
    lang = gender = emo = engine = None

    # Boshidagi 4 tagacha so'zdan: til, ovoz (qiz/ogil), his va 'gemini' ni ajratib oladi
    for _ in range(4):
        if not args:
            break
        w = norm_word(args[0])
        if w in EDGE_VOICES and lang is None:
            lang = w
            args.pop(0)
        elif w in VOICE_WORDS and gender is None:
            gender = VOICE_WORDS[w]
            args.pop(0)
        elif w in EMO_ALIASES and emo is None:
            emo = EMO_ALIASES[w]
            args.pop(0)
        elif w in ("gemini", "jemini") and engine is None:
            engine = "gemini"
            args.pop(0)
        else:
            break

    text = " ".join(args)
    if not text:
        await update.message.reply_text(
            "Masalan:\n/tts qiz Salom! Qalaysiz?\n/tts ogil xafa Hammasi tugadi...\n"
            "/tts qiz pichir Jim, hamma uxlayapti\n/tts gemini qiz xursand Ura, g'alaba!\n"
            "/tts ogil en Hello\n\nYoki /menu → 🎙 Ovoz"
        )
        return
    await do_tts(update.message, uid, text, lang, gender, emo, engine)


# =====================================================================
#                          ODDIY XABARLAR
# =====================================================================
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if ctx.user_data.get("vip_receipt_feature"):
        await submit_vip_receipt(update, ctx)
        return
    wait = ctx.user_data.pop("wait", None)
    text = update.message.text
    if wait == "image":
        await do_image(update.message, text)
        return
    if wait == "tts":
        await do_tts(update.message, uid, text)
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        answer = await ask_gemini(uid, [types.Part.from_text(text=text)])
        await send_long(update, answer)
    except Exception as e:
        log.exception("chat error")
        await update.message.reply_text(f"Xato: {str(e)[:300]}")


async def on_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.user_data.get("vip_receipt_feature"):
        await submit_vip_receipt(update, ctx)
        return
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
        log_msg(update.effective_user.id, "user", "voice_text", "🎤 " + text)
        await update.message.reply_text(f"🎤 {text}")
        answer = await ask_gemini(update.effective_user.id, [types.Part.from_text(text=text)])
        await send_long(update, answer)
    except Exception as e:
        log.exception("voice error")
        await update.message.reply_text(f"Xato: {str(e)[:300]}")


# =====================================================================
#                      UMUMIY MATNLI FAYLLAR
# =====================================================================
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
    if not await require_vip(update.message, uid, "files"):
        return
    status = await update.message.reply_text("⏳ Subtitr o'qilmoqda...")
    text = decode_any(data)

    async def progress(i, n):
        try:
            await status.edit_text(f"📝 Tarjima qilinmoqda\n{bar(i, n)} {i * 100 // max(n, 1)}% ({i}/{n} bo'lak)")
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
    if caption and not await require_vip(update.message, uid, "files"):
        return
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
                await status.edit_text(f"⚙️ Qayta ishlanmoqda\n{bar(i, n)} {i * 100 // n}% ({i}/{n})")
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
    try:
        await status.delete()
    except Exception:
        pass


async def handle_zip(update: Update, name: str, data: bytes, caption: str):
    uid = update.effective_user.id
    if caption and not await require_vip(update.message, uid, "files"):
        return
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
                await status.edit_text(
                    f"📦 Arxiv\n{bar(idx, len(infos))} {idx}/{len(infos)}\n{info.filename}"[:300]
                )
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
    try:
        await status.delete()
    except Exception:
        pass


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
    answer = resp.text or "(javob olinmadi)"
    log_msg(update.effective_user.id, "bot", "text", answer)
    await send_long(update, answer)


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
        answer = resp.text or "(javob olinmadi)"
        log_msg(update.effective_user.id, "bot", "text", answer)
        await send_long(update, answer)
        return
    await update.message.reply_text(
        f"<pre>{html.escape(info)[:3500]}</pre>", parse_mode=ParseMode.HTML
    )
    await update.message.reply_text(
        "Bu binar fayl, uni to'g'ridan-to'g'ri o'zgartira olmayman. "
        "Nima qilmoqchi ekaningizni izohga yozib qayta yuborsangiz, tahlil qilib beraman."
    )


async def on_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if ctx.user_data.get("vip_receipt_feature"):
        await submit_vip_receipt(update, ctx)
        return
    uid = update.effective_user.id
    # Minus rejimida bu faylni Telethon ishlaydi; bu yerda e'tibor bermaymiz
    if minus_busy(uid):
        return
    doc = update.message.document
    name = doc.file_name or "fayl"
    ext = os.path.splitext(name)[1].lower()
    caption = (update.message.caption or "").strip()

    if doc.file_size and doc.file_size > TG_MAX_DOWNLOAD:
        hint = ""
        if ext in MINUS_EXTS and tele is not None:
            hint = "\n\nQo'shiqdan minus olmoqchi bo'lsangiz, menyudan «🎹 Minus ajratish» tugmasini bosib, faylni qayta yuboring."
        await update.message.reply_text(
            "Fayl 20 MB dan katta. Oddiy fayllar uchun Telegram botlarga bunday faylni "
            "yuklab olishga ruxsat bermaydi." + hint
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


# =====================================================================
#          MINUS AJRATISH (ffmpeg, yengil + Telethon, 1 GB gacha)
# =====================================================================
class MinusCancelled(Exception):
    pass


class MinusUserError(Exception):
    pass


class MinusJob:
    def __init__(self, user_id: int):
        self.id = uuid.uuid4().hex[:8]
        self.user_id = user_id
        self.cancelled = False
        self.proc = None

    def check(self):
        if self.cancelled:
            raise MinusCancelled()

    def cancel(self):
        self.cancelled = True
        if self.proc is not None and self.proc.returncode is None:
            try:
                self.proc.kill()
            except ProcessLookupError:
                pass


class MinusStatus:
    """Holat xabarini PTB orqali (rangli tugmalar bilan) tahrirlaydi."""

    def __init__(self, chat_id: int, msg_id: int, gap: float = 3.0):
        self.chat_id, self.msg_id, self.gap = chat_id, msg_id, gap
        self.t, self.last = 0.0, ""

    async def set(self, text: str, kb=None, force: bool = False):
        now = time.monotonic()
        if (not force and now - self.t < self.gap) or text == self.last:
            return
        self.t, self.last = now, text
        try:
            await PTB_BOT.edit_message_text(
                text, chat_id=self.chat_id, message_id=self.msg_id, reply_markup=kb
            )
        except Exception:
            pass


def minus_busy(uid: int) -> bool:
    """Foydalanuvchi minus rejimidami (PTB shu faylni e'tiborsiz qoldirishi uchun)."""
    if tele is None:
        return False
    if MINUS_WAIT.get(uid, 0) > time.time():
        return True
    if uid in minus_active:
        return True
    return time.time() - MINUS_RECENT.get(uid, 0) < 60


def fmt_size(b: float) -> str:
    return f"{b / 1024 / 1024:.1f} MB"


def fmt_dur(s: float) -> str:
    s = int(s)
    h, r = divmod(s, 3600)
    m, sec = divmod(r, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def safe_name(s: str) -> str:
    return re.sub(r"[^\w\-. ]+", "_", s).strip()[:60]


def is_media(e) -> bool:
    """Telethon: audio yoki video fayl (ovozli xabar va dumaloq video emas)."""
    f = e.file
    if not f or e.photo or e.voice or e.video_note:
        return False
    mt = (f.mime_type or "").lower()
    ext = (f.ext or "").lower()
    return mt.startswith(("audio/", "video/")) or ext in MINUS_EXTS or ext in VIDEO_EXTS


def is_audio(e) -> bool:
    f = e.file
    mt = (f.mime_type or "").lower()
    ext = (f.ext or "").lower()
    if mt.startswith("video/") or ext in VIDEO_EXTS:
        return False
    return mt.startswith("audio/") or ext in MINUS_EXTS


async def sub_run(job: MinusJob, *cmd, capture: bool = False) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE if capture else asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        raise MinusUserError(f"«{cmd[0]}» serverda o'rnatilmagan (ffmpeg yo'q). Dockerfile kerak.")
    job.proc = proc
    out, err = await proc.communicate()
    job.proc = None
    if job.cancelled:
        raise MinusCancelled()
    if proc.returncode != 0:
        tail = (err or b"").decode(errors="ignore").strip()[-600:]
        if proc.returncode in (-9, 137):
            raise MinusUserError(
                "Server xotirasi (RAM) yetmadi va jarayon to'xtatildi. "
                "Servisga ko'proq RAM bering."
            )
        raise RuntimeError(f"[{cmd[0]} kod {proc.returncode}] {tail or 'xato matni yoq'}")
    return out or b""


async def probe_audio(job: MinusJob, path: Path):
    """(davomiylik_soniya, kanallar_soni) qaytaradi."""
    try:
        out = await sub_run(
            job, "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "format=duration:stream=codec_type,channels",
            "-of", "default=nw=1", str(path), capture=True,
        )
    except RuntimeError:
        raise MinusUserError("Bu fayl o'qilmadi yoki audio fayl emas.")
    text = out.decode(errors="ignore")
    if "codec_type=audio" not in text:
        raise MinusUserError("Faylda audio topilmadi.")
    md = re.search(r"duration=([\d.]+)", text)
    if not md:
        raise MinusUserError("Audio davomiyligini aniqlab bo'lmadi.")
    mc = re.search(r"channels=(\d+)", text)
    return float(md.group(1)), (int(mc.group(1)) if mc else 2)


async def ff_stderr(job: MinusJob, *cmd) -> str:
    """ffmpeg'ni ishga tushirib stderr matnini qaytaradi (o'lchovlar uchun)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError:
        raise MinusUserError("ffmpeg serverda o'rnatilmagan.")
    job.proc = proc
    _, err = await proc.communicate()
    job.proc = None
    if job.cancelled:
        raise MinusCancelled()
    text = (err or b"").decode(errors="ignore")
    if proc.returncode != 0:
        if proc.returncode in (-9, 137):
            raise MinusUserError("Server xotirasi (RAM) yetmadi. Servisga ko'proq RAM bering.")
        raise RuntimeError(f"[ffmpeg kod {proc.returncode}] {text.strip()[-400:]}")
    return text


def parse_lufs(text: str):
    m = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", text)
    if not m:
        return None
    try:
        v = float(m[-1])
    except ValueError:
        return None
    return v if v > -70 else None


def _balance_math(raw: bytes, rate: int = 8000):
    """(g, lag_ms): chap kanal ~ g * o'ng kanal (kechikish bilan) bo'lgan eng yaxshi moslik.
    200-3500 Hz (vokal diapazoni), 8 kHz, toza Python (numpy kerak emas)."""
    from array import array
    from operator import mul
    a = array("h")
    a.frombytes(raw[: len(raw) // 4 * 4])
    L, R = a[0::2], a[1::2]
    n = len(L)
    if n < 2 * rate:
        return 1.0, 0.0
    ll0 = sum(map(mul, L, L))
    rr0 = sum(map(mul, R, R))
    lr0 = sum(map(mul, L, R))
    base = ll0 + rr0 - 2 * lr0                      # oddiy L-R qoldig'i
    best = (base, 1.0, 0)
    resd = {}
    maxd = max(1, int(0.00075 * rate))
    for d in range(-maxd, maxd + 1):                 # +-0.75 ms
        if d >= 0:
            l, r = L[: n - d], R[d:]
        else:
            l, r = L[-d:], R[: n + d]
        rr = sum(map(mul, r, r))
        if rr <= 0:
            continue
        lr = sum(map(mul, l, r))
        ll = sum(map(mul, l, l))
        g = max(0.7, min(1.43, lr / rr))
        res = ll + g * g * rr - 2 * g * lr
        resd[d] = res
        if res < best[0]:
            best = (res, g, d)
    res, g, d = best
    if base <= 0 or res <= 0 or base / res < 1.12:   # < 0.5 dB yaxshilanish: oddiy usul qoladi
        return 1.0, 0.0
    if g <= 0.701 or g >= 1.429:                     # chegaraga urildi: baholash ishonchsiz
        return 1.0, 0.0
    frac = 0.0                                       # qadamlar orasidagi aniq kechikish (parabola)
    if (d - 1) in resd and (d + 1) in resd:
        r0, rm, rp = resd[d], resd[d - 1], resd[d + 1]
        den = rm - 2 * r0 + rp
        if den > 0:
            frac = max(-0.5, min(0.5, 0.5 * (rm - rp) / den))
    return g, (d + frac) * 1000.0 / rate             # sample -> ms


_EST_BANDS = ((100, 300, 8000), (300, 700, 8000), (700, 1500, 16000), (1500, 3000, 16000), (3000, 7000, 16000))


async def _estimate_one(job: MinusJob, src: Path, start: float, lo: int, hi: int, rate: int):
    flt = (f"aformat=channel_layouts=stereo,"
           f"highpass=f={lo}:poles=2,highpass=f={lo}:poles=2,"
           f"lowpass=f={hi}:poles=2,lowpass=f={hi}:poles=2,aresample={rate}")
    raw = await sub_run(
        job, "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{start:.1f}", "-t", "40",
        "-i", str(src), "-vn", "-af", flt, "-f", "s16le", "-ac", "2", "-", capture=True,
    )
    return await asyncio.to_thread(_balance_math, raw, rate)


async def estimate_center_balance(job: MinusJob, src: Path, dur: float):
    """Qo'shiq uchun markaz (vokal) balansi va kechikishini o'lchaydi: umumiy va har bir diapazon uchun."""
    est = {"wide": (1.0, 0.0), "bands": None}
    try:
        start = max(0.0, min(dur * 0.3, dur - 45))
        est["wide"] = await _estimate_one(job, src, start, 200, 3500, 8000)
        bands = []
        for lo, hi, rate in _EST_BANDS:
            bands.append(await _estimate_one(job, src, start, lo, hi, rate))
        est["bands"] = bands
        log.info("minus balans: wide=%s bands=%s", est["wide"], bands)
    except (MinusCancelled, MinusUserError):
        raise
    except Exception as e:
        log.warning("balansni baholab bo'lmadi: %s", str(e)[:200])
    return est


async def minus_gain_db(job: MinusJob, src: Path, kind: str, est=None) -> float:
    """Minus balandligini asl qo'shiq balandligiga tenglash uchun statik gain (dB)."""
    try:
        src_i = parse_lufs(await ff_stderr(
            job, "ffmpeg", "-nostdin", "-v", "info", "-threads", "1", "-i", str(src), "-vn",
            "-af", "ebur128=framelog=quiet", "-f", "null", "-",
        ))
        out_i = parse_lufs(await ff_stderr(
            job, "ffmpeg", "-nostdin", "-v", "info", "-threads", "1", "-filter_threads", "1",
            "-i", str(src), "-vn",
            "-filter_complex", f"{minus_graph(kind, 0.0, est)};[mix]ebur128=framelog=quiet[out]",
            "-map", "[out]", "-f", "null", "-",
        ))
    except RuntimeError as e:
        log.warning("balandlikni o'lchab bo'lmadi: %s", str(e)[:200])
        return 6.0
    if src_i is None or out_i is None:
        return 6.0
    target = max(-16.0, min(-9.0, src_i))     # asl balandlikka yaqin, juda past/baland bo'lmasin
    return max(0.0, min(15.0, target - out_i))   # gain chegarasi: kodek shovqini haddan tashqari kuchaymasin


async def demucs_separate(job: MinusJob, src: Path, out: Path):
    """Demucs (AI) bilan vokalni ajratib, vokalsiz musiqani `out` ga yozadi."""
    odir = src.parent / "demucs_out"
    cmd = [
        sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", DEMUCS_MODEL,
        "--segment", str(DEMUCS_SEGMENT), "-d", "cpu", "-j", "1",
        "--mp3", "--mp3-bitrate", "320", "-o", str(odir), str(src),
    ]
    await sub_run(job, *cmd)
    found = next(iter(odir.rglob("no_vocals.*")), None)
    if found is None:
        raise RuntimeError("demucs natija bermadi")
    shutil.move(str(found), str(out))
    shutil.rmtree(odir, ignore_errors=True)


async def check_fake_stereo(job: MinusJob, path: Path) -> bool:
    """Chap va o'ng kanal deyarli bir xil bo'lsa (soxta stereo) True qaytaradi: minus chiqmaydi."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-v", "info", "-t", "90", "-i", str(path), "-vn",
            "-af", "aformat=channel_layouts=stereo,pan=mono|c0=c0-c1,volumedetect",
            "-f", "null", "-",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        job.proc = proc
        _, err = await proc.communicate()
        job.proc = None
    except Exception:
        return False
    if job.cancelled:
        raise MinusCancelled()
    m = re.search(r"max_volume:\s*(-?[\d.]+)\s*dB", (err or b"").decode(errors="ignore"))
    return bool(m) and float(m.group(1)) < -55


async def minus_process(event, job: MinusJob, status_id: int):
    f = event.file
    chat_id = event.chat_id
    name = f.name or f"audio{f.ext or ''}"
    stem = safe_name(Path(name).stem) or "audio"
    ext = f.ext or ".bin"
    work = MINUS_ROOT / job.id
    work.mkdir(parents=True, exist_ok=True)

    cancel_kb = InlineKeyboardMarkup([[btn("❌ Bekor qilish", f"x:{job.id}", "danger")]])
    thr = MinusStatus(chat_id, status_id)
    acquired = False
    try:
        # 1) navbat
        minus_waiting.append(job.id)
        while True:
            job.check()
            try:
                await asyncio.wait_for(minus_slot.acquire(), timeout=5)
                acquired = True
                break
            except asyncio.TimeoutError:
                pos = minus_waiting.index(job.id) + 1 if job.id in minus_waiting else 1
                await thr.set(f"🕐 Navbatda: {pos}-o'rin\nOldingi fayl tugashini kuting...", cancel_kb, force=True)
        if job.id in minus_waiting:
            minus_waiting.remove(job.id)

        # 2) yuklab olish
        src = work / f"src{ext}"

        async def dl_progress(cur, total):
            job.check()
            await thr.set(
                f"📥 Yuklab olinmoqda\n{bar(cur, total, 12)} {cur * 100 // max(total, 1)}%\n"
                f"{fmt_size(cur)} / {fmt_size(total)}",
                cancel_kb,
            )

        await thr.set("📥 Yuklab olinmoqda...", cancel_kb, force=True)
        await tele.download_media(event.message, file=str(src), progress_callback=dl_progress)
        job.check()

        # 3) davomiylik va kanallarni tekshirish
        dur, channels = await probe_audio(job, src)
        if dur > MINUS_MAX_SECONDS + 1:
            raise MinusUserError(
                f"Audio uzunligi {fmt_dur(dur)}. Ruxsat etilgan chegara: {MINUS_MAX_MIN} daqiqa."
            )
        if channels < 2:
            raise MinusUserError(
                "Bu qo'shiq mono (bitta kanalli). Bu usulda vokal chap va o'ng kanal farqi orqali "
                "olib tashlanadi, shuning uchun mono qo'shiqdan minus chiqmaydi."
            )

        if await check_fake_stereo(job, src):
            raise MinusUserError(
                "Bu qo'shiqda chap va o'ng kanal deyarli bir xil (soxta stereo), "
                "shuning uchun bu usulda vokalni ajratib bo'lmaydi."
            )

        # 4) minus tayyorlash (ffmpeg, bir qadamda, oqim bilan: xotira kam ketadi)
        out = work / f"{stem}_minus.mp3"
        stop = asyncio.Event()

        async def ticker():
            t0, i = time.monotonic(), 0
            while not stop.is_set():
                await thr.set(
                    f"{SPIN[i % len(SPIN)]} Minus tayyorlanmoqda ({fmt_dur(dur)})\n"
                    f"⏱ {fmt_dur(time.monotonic() - t0)} o'tdi",
                    cancel_kb, force=True,
                )
                i += 1
                try:
                    await asyncio.wait_for(stop.wait(), 3)
                except asyncio.TimeoutError:
                    pass

        tick = asyncio.create_task(ticker())
        try:
            base = ["ffmpeg", "-y", "-v", "error", "-nostdin", "-threads", "1",
                    "-filter_threads", "1", "-filter_complex_threads", "1"]
            enc = ["-map", "[out]", "-c:a", "libmp3lame", "-threads", "1",
                   "-b:a", MP3_BITRATE, "-ar", "44100", "-ac", "2", str(out)]
            done = False
            if MINUS_ENGINE == "demucs" and dur <= DEMUCS_MAX_MIN * 60:
                try:
                    await demucs_separate(job, src, out)
                    done = out.exists() and out.stat().st_size > 1000
                    if done:
                        log.info("minus tayyor: usul=demucs")
                except MinusCancelled:
                    raise
                except (RuntimeError, MinusUserError, OSError) as e:
                    log.warning("demucs ishlamadi, ffmpeg usuliga o'taman: %s", str(e)[:300])
                    shutil.rmtree(src.parent / "demucs_out", ignore_errors=True)
            if not done:
                est = await estimate_center_balance(job, src, dur)
                last_err = None
                ff_done = False
                for kind in ("mb", "hq", "simple"):
                    try:
                        gain = await minus_gain_db(job, src, kind, est)
                        await sub_run(job, *base, "-i", str(src), "-vn",
                                      "-filter_complex", minus_final_filter(minus_graph(kind, gain, est)), *enc)
                        ff_done = True
                        log.info("minus tayyor: usul=%s gain=%.1f dB", kind, gain)
                        break
                    except RuntimeError as e:
                        last_err = e
                        log.warning("%s filtr ishlamadi, keyingisini sinayman: %s", kind, str(e)[:200])
                if not ff_done:
                    raise last_err
        finally:
            stop.set()
            await tick
        src.unlink(missing_ok=True)
        job.check()
        if not out.exists() or out.stat().st_size < 1000:
            raise MinusUserError("Minus tayyorlab bo'lmadi.")

        # 5) yuborish (katta fayl Telethon orqali)
        async def up_progress(cur, total):
            job.check()
            await thr.set(
                f"📤 Yuborilmoqda\n{bar(cur, total, 12)} {cur * 100 // max(total, 1)}%",
                cancel_kb,
            )

        await tele.send_file(
            chat_id,
            str(out),
            caption=f"🎹 Minus (vokalsiz musiqa)\n⏱ {fmt_dur(dur)}\nℹ️ Natija taxminiy (ffmpeg usuli)",
            attributes=[DocumentAttributeAudio(duration=int(dur), title=f"{stem} — minus", performer="Minus")],
            progress_callback=up_progress,
        )
        out.unlink(missing_ok=True)
        await thr.set("✅ Tayyor! Yana qo'shiq uchun menyudan 🎹 tugmasini bosing.", nav_kb(), force=True)

    except MinusCancelled:
        await thr.set("❌ Bekor qilindi.", nav_kb(), force=True)
    except MinusUserError as e:
        await thr.set(f"⚠️ {e}", nav_kb(), force=True)
    except Exception as e:
        log.exception("minus job failed")
        await thr.set(f"❌ Xato yuz berdi:\n{str(e)[:700]}", nav_kb(), force=True)
    finally:
        if acquired:
            minus_slot.release()
        if job.id in minus_waiting:
            minus_waiting.remove(job.id)
        minus_jobs.pop(job.id, None)
        if minus_active.get(job.user_id) is job:
            minus_active.pop(job.user_id, None)
        shutil.rmtree(work, ignore_errors=True)


async def tele_on_media(event):
    """Telethon: foydalanuvchi 🎹 tugmasini bosgandan keyin yuborgan audio faylni ushlaydi."""
    uid = event.sender_id
    if not vip_active(uid, "minus"):
        MINUS_WAIT.pop(uid, None)
        await event.reply(vip_offer_text(uid, "minus"))
        return
    if uid in minus_active:
        MINUS_RECENT[uid] = time.time()
        await event.reply("⏳ Avvalgi faylingiz hali ishlanmoqda. Tugashini kuting yoki «Bekor qilish» tugmasini bosing.")
        return
    if MINUS_WAIT.get(uid, 0) < time.time():
        return  # minus rejimi so'ralmagan, oddiy bot o'zi hal qiladi
    MINUS_RECENT[uid] = time.time()

    if not is_audio(event):
        await event.reply("⚠️ Videodan emas, audio fayl (MP3, M4A, WAV...) yuboring.")
        return

    f = event.file
    if f.size and f.size > MINUS_MAX_BYTES:
        MINUS_WAIT.pop(uid, None)
        await event.reply(f"⚠️ Fayl juda katta ({fmt_size(f.size)}). Chegara: {MINUS_MAX_MB} MB.")
        return
    if f.duration and f.duration > MINUS_MAX_SECONDS:
        MINUS_WAIT.pop(uid, None)
        await event.reply(f"⚠️ Audio juda uzun ({fmt_dur(f.duration)}). Chegara: {MINUS_MAX_MIN} daqiqa.")
        return
    if len(minus_waiting) >= MINUS_MAX_QUEUE:
        await event.reply("⚠️ Hozir navbat to'la. Birozdan keyin qayta yuboring.")
        return

    job = MinusJob(uid)
    minus_jobs[job.id] = job
    minus_active[uid] = job   # avval faol qilamiz, keyin kutishni olib tashlaymiz (poyga bo'lmasligi uchun)
    MINUS_WAIT.pop(uid, None)
    cancel_kb = InlineKeyboardMarkup([[btn("❌ Bekor qilish", f"x:{job.id}", "danger")]])
    msg = await PTB_BOT.send_message(event.chat_id, "✅ Fayl qabul qilindi.", reply_markup=cancel_kb)
    task = asyncio.create_task(minus_process(event, job, msg.message_id))
    _minus_tasks.add(task)
    task.add_done_callback(_minus_tasks.discard)


async def minus_cancel_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qy = update.callback_query
    job = minus_jobs.get(qy.data.split(":", 1)[1])
    if not job or job.user_id != qy.from_user.id:
        await qy.answer("Bu jarayon topilmadi.")
        return
    job.cancel()
    await qy.answer("Bekor qilinmoqda...")


async def post_init(app):
    global tele, PTB_BOT, minus_slot
    PTB_BOT = app.bot
    minus_slot = asyncio.Semaphore(1)
    if not MINUS_READY:
        log.info("Minus o'chiq (API_ID, API_HASH yoki telethon yo'q)")
        return
    try:
        MINUS_ROOT.mkdir(parents=True, exist_ok=True)
        t = TelegramClient(TELE_SESSION, API_ID, API_HASH)
        t.parse_mode = None
        await t.start(bot_token=TELEGRAM_TOKEN)
        t.add_event_handler(
            tele_on_media,
            events.NewMessage(incoming=True, func=lambda e: e.is_private and is_media(e)),
        )
        tele = t
        log.info("Minus yoqildi: %s MB, %s daqiqa", MINUS_MAX_MB, MINUS_MAX_MIN)
    except Exception:
        log.exception("Telethon ishga tushmadi, minus o'chiq")
        tele = None


async def post_shutdown(app):
    if tele is not None:
        try:
            await tele.disconnect()
        except Exception:
            pass


# =====================================================================
#                            ADMIN PANEL
# =====================================================================
PAGE = 8
_bg_tasks = set()


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [btn("📊 Statistika", "adm:stats", "primary", "stats")],
        [btn("📢 Hammaga xabar yuborish", "adm:bc", "success", "broadcast")],
        [btn("👥 Foydalanuvchilar", "adm:users:0", "primary", "users")],
        [btn("💬 So'nggi suhbatlar", "adm:recent", "primary", "recent")],
        [btn("💎 VIP sozlamalari", "adm:vip", "success")],
        [btn("🏠 Bosh menyu", "m:home", "danger")],
    ])


def back_kb(target: str = "adm:menu", label: str = "⬅️ Menyu") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[btn(label, target, "primary")]])


def stats_text() -> str:
    t0, t7 = day_start_ts(0), day_start_ts(6)
    total = one("SELECT COUNT(*) FROM users")
    new_today = one("SELECT COUNT(*) FROM users WHERE first_seen>=?", (t0,))
    new_week = one("SELECT COUNT(*) FROM users WHERE first_seen>=?", (t7,))
    act_today = one("SELECT COUNT(*) FROM users WHERE last_seen>=?", (t0,))
    act_week = one("SELECT COUNT(*) FROM users WHERE last_seen>=?", (t7,))
    blocked = one("SELECT COUNT(*) FROM users WHERE blocked=1")
    msgs = one("SELECT COUNT(*) FROM messages WHERE role='user'")
    msgs_today = one("SELECT COUNT(*) FROM messages WHERE role='user' AND ts>=?", (t0,))
    msgs_week = one("SELECT COUNT(*) FROM messages WHERE role='user' AND ts>=?", (t7,))
    kinds = q("SELECT kind, COUNT(*) c FROM messages WHERE role='user' GROUP BY kind ORDER BY c DESC")
    top = q("SELECT * FROM users ORDER BY msg_count DESC LIMIT 5")

    lines = [
        "📊 STATISTIKA",
        "",
        f"👥 Foydalanuvchilar: {total}",
        f"   • bugun yangi: {new_today}",
        f"   • 7 kunda yangi: {new_week}",
        f"   • bugun faol: {act_today}",
        f"   • 7 kunda faol: {act_week}",
        f"   • botni bloklaganlar: {blocked}",
        "",
        f"💬 Xabarlar: {msgs}",
        f"   • bugun: {msgs_today}",
        f"   • 7 kunda: {msgs_week}",
    ]
    if kinds:
        lines.append("   • turlari: " + ", ".join(f"{r['kind']} {r['c']}" for r in kinds))
    if top:
        lines += ["", "🏆 Eng faol foydalanuvchilar:"]
        for i, r in enumerate(top, 1):
            lines.append(f"{i}. {display_name(r)} — {r['msg_count']} xabar")
    return "\n".join(lines)


def users_page(page: int):
    total = one("SELECT COUNT(*) FROM users")
    pages = max(1, (total + PAGE - 1) // PAGE)
    page = max(0, min(page, pages - 1))
    rows = q("SELECT * FROM users ORDER BY last_seen DESC LIMIT ? OFFSET ?", (PAGE, page * PAGE))
    kb = []
    for r in rows:
        name = (r["first_name"] or "Noma'lum")[:18]
        kb.append([btn(f"👤 {name} · {r['msg_count']} xabar", f"adm:user:{r['id']}", "primary")])
    nav = []
    if page > 0:
        nav.append(btn("◀️", f"adm:users:{page - 1}", "success"))
    nav.append(btn("⬅️ Menyu", "adm:menu", "primary"))
    if page < pages - 1:
        nav.append(btn("▶️", f"adm:users:{page + 1}", "success"))
    kb.append(nav)
    return f"👥 Foydalanuvchilar: {total} ta (sahifa {page + 1}/{pages})", InlineKeyboardMarkup(kb)


def user_view(uid: int):
    rows = q("SELECT * FROM users WHERE id=?", (uid,))
    if not rows:
        return "Foydalanuvchi topilmadi.", back_kb()
    r = rows[0]
    msgs = q("SELECT * FROM messages WHERE uid=? ORDER BY id DESC LIMIT 12", (uid,))[::-1]
    lines = [
        f"👤 {display_name(r)}",
        f"ID: {r['id']}",
        f"Birinchi: {fmt_ts(r['first_seen'])} · Oxirgi: {fmt_ts(r['last_seen'])}",
        f"Xabarlar: {r['msg_count']}" + (" · 🚫 bloklagan" if r["blocked"] else ""),
        "",
        "So'nggi suhbat:",
    ]
    for m in msgs:
        icon = "👤" if m["role"] == "user" else "🤖"
        lines.append(f"{icon} {fmt_ts(m['ts'])} {clip(m['text'], 160)}")
    if not msgs:
        lines.append("(xabarlar yo'q)")
    kb = InlineKeyboardMarkup([
        [btn("🧠 Mavzu xulosasi", f"adm:sum:{uid}", "success")],
        [btn("📄 Butun suhbat (fayl)", f"adm:export:{uid}", "primary")],
        [btn("⬅️ Ro'yxat", "adm:users:0", "primary")],
    ])
    return "\n".join(lines), kb


async def user_summary(uid: int) -> str:
    rows = q(
        "SELECT text FROM messages WHERE uid=? AND role='user' "
        "AND kind IN ('text','voice_text','photo','document') AND text!='' "
        "ORDER BY id DESC LIMIT 80",
        (uid,),
    )
    if not rows:
        return "Tahlil qilish uchun xabarlar yo'q."
    joined = "\n".join(f"- {clip(r['text'], 200)}" for r in rows[::-1])
    prompt = (
        "Quyida bir foydalanuvchining botga yozgan xabarlari. Shunga asoslanib u asosan "
        "qaysi mavzularda gaplashganini va nimaga qiziqishini 3-6 ta qisqa punktda, "
        "o'zbek tilida yoz. Faqat xabarlarda bor narsalarni yoz, taxmin qilma.\n\n" + joined
    )
    resp = await client.aio.models.generate_content(model=CHAT_MODEL, contents=prompt)
    return (resp.text or "Xulosa chiqmadi.").strip()


def recent_text() -> str:
    rows = q(
        "SELECT m.*, u.first_name, u.username FROM messages m "
        "LEFT JOIN users u ON u.id=m.uid "
        "WHERE m.role='user' AND m.kind!='command' ORDER BY m.id DESC LIMIT 25"
    )
    if not rows:
        return "Hali xabarlar yo'q."
    lines = ["💬 SO'NGGI XABARLAR (kim nima yozgan)", ""]
    for r in rows:
        name = r["first_name"] or "Noma'lum"
        lines.append(f"{fmt_ts(r['ts'])} · {name} ({r['uid']}):\n{clip(r['text'], 120)}\n")
    return "\n".join(lines)


async def run_broadcast(bot, status_msg, from_chat: int, mid: int):
    ids = [r["id"] for r in q("SELECT id FROM users WHERE blocked=0")]
    total = len(ids)
    ok = fail = blocked = 0
    for i, uid in enumerate(ids, 1):
        for _ in range(3):
            try:
                await bot.copy_message(chat_id=uid, from_chat_id=from_chat, message_id=mid)
                ok += 1
                break
            except RetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except Forbidden:
                blocked += 1
                q("UPDATE users SET blocked=1 WHERE id=?", (uid,))
                break
            except Exception as e:
                log.warning("broadcast to %s failed: %s", uid, str(e)[:120])
                fail += 1
                break
        else:
            fail += 1
        await asyncio.sleep(0.05)
        if i % 20 == 0 or i == total:
            try:
                await status_msg.edit_text(f"📢 Yuborilmoqda\n{bar(i, total)} {i * 100 // max(total, 1)}% ({i}/{total})")
            except Exception:
                pass
    try:
        await status_msg.edit_text(
            "✅ Xabar yuborildi\n\n"
            f"{bar(1, 1)} 100%\n"
            f"Jami: {total}\nYetkazildi: {ok}\nBotni bloklaganlar: {blocked}\nXato: {fail}",
            reply_markup=back_kb(),
        )
    except Exception:
        pass


async def admin_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not ADMIN_IDS:
        await update.message.reply_text(
            f"Admin hali sozlanmagan.\nSizning ID'ingiz: {uid}\n\n"
            f"Railway → Variables'ga qo'shing:\nADMIN_IDS = {uid}"
        )
        return
    if not is_admin(uid):
        await update.message.reply_text("Bu buyruq faqat adminlar uchun.")
        return
    ctx.user_data["bc_wait"] = False
    await update.message.reply_text("🛠 Admin panel", reply_markup=menu_kb())


async def begin_vip_payment(qy, ctx: ContextTypes.DEFAULT_TYPE, feature: str):
    uid = qy.from_user.id
    if feature not in VIP_FEATURES:
        return
    price = get_setting("price_" + feature, "")
    card = get_setting("card_details", "")
    if not price or not price.isdigit() or int(price) <= 0:
        await qy.message.reply_text("Bu xizmat narxi admin tomonidan hali belgilanmagan.")
        return
    if not card:
        await qy.message.reply_text("To'lov kartasi admin tomonidan hali kiritilmagan.")
        return
    ctx.user_data["vip_receipt_feature"] = feature
    await qy.message.reply_text(
        f"🧾 {VIP_FEATURES[feature]} uchun to'lov\n\n"
        f"Narx: {int(price):,} so'm\nKarta: {card}\n\n"
        "To'lovni amalga oshiring va chek rasmini yoki PDF/faylini shu chatga yuboring. "
        "Chek administratorga tekshirish uchun yuboriladi. Tasdiqlanmaguncha VIP yoqilmaydi.\n\n"
        "Bekor qilish: /cancel"
    )


async def submit_vip_receipt(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> bool:
    feature = ctx.user_data.get("vip_receipt_feature")
    if not feature:
        return False
    msg = update.message
    uid = update.effective_user.id
    if not (msg.photo or msg.document):
        await msg.reply_text("Iltimos, to'lov chekini rasm yoki hujjat (PDF/JPG/PNG) ko'rinishida yuboring. Bekor qilish: /cancel")
        return True

    price = int(get_setting("price_" + feature, "0") or 0)
    rows = q(
        "INSERT INTO vip_payments(uid,feature,amount,status,created_at) VALUES(?,?,?,'pending',?) RETURNING id",
        (uid, feature, price, now_ts()),
    )
    payment_id = int(rows[0][0])
    ctx.user_data.pop("vip_receipt_feature", None)
    user = update.effective_user
    uname = f"@{user.username}" if user.username else "username yo'q"
    caption = (
        f"🧾 VIP TO'LOV CHEKI №{payment_id}\n"
        f"Foydalanuvchi: {user.full_name} ({uname})\n"
        f"Telegram ID: {uid}\n"
        f"Xizmat: {VIP_FEATURES[feature]}\n"
        f"Summa: {price:,} so'm\n"
        f"Holat: KUTILMOQDA"
    )
    kb = InlineKeyboardMarkup([[
        btn("✅ Tasdiqlash va VIP berish", f"p:approve:{payment_id}", "success"),
        btn("❌ Rad etish", f"p:reject:{payment_id}", "danger"),
    ]])
    sent = 0
    for admin_id in ADMIN_IDS:
        try:
            await ctx.bot.send_message(chat_id=admin_id, text=caption, reply_markup=kb)
            await ctx.bot.copy_message(
                chat_id=admin_id, from_chat_id=uid, message_id=msg.message_id
            )
            sent += 1
        except Exception:
            log.exception("VIP receipt forwarding failed for admin %s", admin_id)
    if sent:
        await msg.reply_text(
            f"✅ Chekingiz administratorga yuborildi.\n"
            f"Ariza raqami: #{payment_id}\n"
            "Admin tekshirib tasdiqlagach, VIP avtomatik yoqiladi."
        )
    else:
        q("UPDATE vip_payments SET status='delivery_error' WHERE id=?", (payment_id,))
        await msg.reply_text("⚠️ Chek adminlarga yetkazilmadi. Bot administratori bilan bog'laning.")
    return True


async def payment_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qy = update.callback_query
    parts = qy.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    if action == "buy":
        await qy.answer()
        await begin_vip_payment(qy, ctx, parts[2] if len(parts) > 2 else "")
        return
    if not is_admin(qy.from_user.id):
        await qy.answer("Faqat admin tasdiqlashi mumkin.", show_alert=True)
        return
    if len(parts) != 3 or not parts[2].isdigit() or action not in ("approve", "reject"):
        await qy.answer("Noto'g'ri so'rov.", show_alert=True)
        return
    payment_id = int(parts[2])
    rows = q(
        "SELECT uid,feature,amount,status FROM vip_payments WHERE id=?", (payment_id,)
    )
    if not rows:
        await qy.answer("To'lov arizasi topilmadi.", show_alert=True)
        return
    row = rows[0]
    if row["status"] != "pending":
        await qy.answer("Bu ariza oldin ko'rib chiqilgan.", show_alert=True)
        return
    status = "approved" if action == "approve" else "rejected"
    changed = q(
        "UPDATE vip_payments SET status=?,reviewed_by=?,reviewed_at=? WHERE id=? AND status='pending' RETURNING id",
        (status, qy.from_user.id, now_ts(), payment_id),
    )
    if not changed:
        await qy.answer("Ariza boshqa admin tomonidan ko'rib chiqilgan.", show_alert=True)
        return
    uid, feature = int(row["uid"]), row["feature"]
    if action == "approve":
        days = max(1, int(get_setting("vip_days", "30") or 30))
        expires = now_ts() + days * 86400
        q(
            "INSERT INTO vip_access(uid,feature,expires_at,granted_by,updated_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(uid,feature) DO UPDATE SET expires_at=excluded.expires_at, "
            "granted_by=excluded.granted_by, updated_at=excluded.updated_at",
            (uid, feature, expires, qy.from_user.id, now_ts()),
        )
        try:
            await ctx.bot.send_message(
                chat_id=uid,
                text=f"🎉 To'lovingiz tasdiqlandi!\n{VIP_FEATURES[feature]} uchun VIP {days} kunga faollashtirildi.\n/vip orqali holatni tekshiring."
            )
        except Exception:
            log.exception("VIP approval notification failed")
        await qy.answer("To'lov tasdiqlandi, VIP berildi.")
        await qy.edit_message_text(
            f"✅ TASDIQLANDI — VIP berildi\nAriza: #{payment_id}\nUser ID: {uid}\nXizmat: {VIP_FEATURES[feature]}\nMuddat: {days} kun"
        )
    else:
        try:
            await ctx.bot.send_message(chat_id=uid, text=f"❌ #{payment_id} raqamli VIP to'lov arizangiz rad etildi. Savol bo'lsa admin bilan bog'laning.")
        except Exception:
            log.exception("VIP rejection notification failed")
        await qy.answer("Ariza rad etildi.")
        await qy.edit_message_text(f"❌ RAD ETILDI\nAriza: #{payment_id}\nUser ID: {uid}\nXizmat: {VIP_FEATURES[feature]}")


async def vip_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    await update.message.reply_text(vip_access_text(uid), reply_markup=vip_buy_kb())


async def vipsettings_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Bu buyruq faqat adminlar uchun.")
        return
    await update.message.reply_text(
        "💎 VIP ADMIN SOZLAMALARI\n\n"
        "Narx belgilash: /vipprice tts 15000\n"
        " /vipprice files 20000\n"
        " /vipprice minus 25000\n\n"
        "Karta ma'lumoti: /vipcard 8600... | Ism Familiya\n"
        "Tasdiqlanganda VIP muddati: /vipdays 30\n"
        "Cheklar botga keladi; admin tugma orqali tasdiqlaydi/rad etadi.\n"
        "VIP berish: /vipgrant USER_ID tts 30\n"
        "VIP'ni muddatsiz berish: /vipgrant USER_ID all 0\n"
        "VIP bekor qilish: /viprevoke USER_ID all\n"
        "Foydalanuvchi holati: /vipstatus USER_ID\n\n"
        + vip_access_text(update.effective_user.id)
    )


async def vipprice_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(ctx.args) != 2:
        await update.message.reply_text("Format: /vipprice tts|files|minus SUMMA")
        return
    feature = VIP_ALIASES.get(norm_word(ctx.args[0]))
    amount = ctx.args[1].replace(" ", "")
    if feature not in VIP_FEATURES or not amount.isdigit() or int(amount) < 0:
        await update.message.reply_text("Xato. Masalan: /vipprice tts 15000")
        return
    set_setting("price_" + feature, str(int(amount)))
    await update.message.reply_text(f"✅ {VIP_FEATURES[feature]} narxi {int(amount):,} so'm qilib saqlandi.")


async def vipcard_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    value = " ".join(ctx.args).strip()
    if not value:
        await update.message.reply_text(
            "Hozirgi karta: " + get_setting("card_details", "Kiritilmagan") +
            "\nO'zgartirish: /vipcard 8600 1234 5678 9012 | Ism Familiya"
        )
        return
    if len(value) > 300:
        await update.message.reply_text("Karta ma'lumoti 300 belgidan oshmasin.")
        return
    set_setting("card_details", value)
    await update.message.reply_text("✅ Karta ma'lumoti saqlandi.")


async def vipdays_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not ctx.args or not ctx.args[0].isdigit() or not (1 <= int(ctx.args[0]) <= 3650):
        await update.message.reply_text("Format: /vipdays 30  (tasdiqlanganda beriladigan kun)")
        return
    set_setting("vip_days", str(int(ctx.args[0])))
    await update.message.reply_text(f"✅ Tasdiqlangan to'lov uchun VIP muddati {int(ctx.args[0])} kun qilib saqlandi.")


async def vipgrant_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(ctx.args) != 3 or not ctx.args[0].isdigit() or not ctx.args[2].isdigit():
        await update.message.reply_text("Format: /vipgrant USER_ID tts|files|minus|all KUN. 0 = muddatsiz")
        return
    uid, raw_feature, days = int(ctx.args[0]), norm_word(ctx.args[1]), int(ctx.args[2])
    features = list(VIP_FEATURES) if raw_feature == "all" else [VIP_ALIASES.get(raw_feature)]
    if not features or any(f not in VIP_FEATURES for f in features) or days > 36500:
        await update.message.reply_text("Xizmat yoki muddat noto'g'ri.")
        return
    expires = 0 if days == 0 else now_ts() + days * 86400
    for feature in features:
        q("INSERT INTO vip_access(uid,feature,expires_at,granted_by,updated_at) VALUES(?,?,?,?,?) "
          "ON CONFLICT(uid,feature) DO UPDATE SET expires_at=excluded.expires_at, "
          "granted_by=excluded.granted_by, updated_at=excluded.updated_at",
          (uid, feature, expires, update.effective_user.id, now_ts()))
    await update.message.reply_text(f"✅ {uid} foydalanuvchiga {', '.join(features)} VIP ruxsati berildi. Muddat: {'muddatsiz' if days == 0 else str(days) + ' kun'}.")


async def viprevoke_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if len(ctx.args) != 2 or not ctx.args[0].isdigit():
        await update.message.reply_text("Format: /viprevoke USER_ID tts|files|minus|all")
        return
    uid, raw_feature = int(ctx.args[0]), norm_word(ctx.args[1])
    if raw_feature == "all":
        q("DELETE FROM vip_access WHERE uid=?", (uid,))
    else:
        feature = VIP_ALIASES.get(raw_feature)
        if feature not in VIP_FEATURES:
            await update.message.reply_text("Xizmat: tts, files, minus yoki all")
            return
        q("DELETE FROM vip_access WHERE uid=? AND feature=?", (uid, feature))
    await update.message.reply_text(f"✅ {uid} foydalanuvchining VIP ruxsati bekor qilindi.")


async def vipstatus_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not ctx.args or not ctx.args[0].isdigit():
        await update.message.reply_text("Format: /vipstatus USER_ID")
        return
    uid = int(ctx.args[0])
    lines = [f"💎 VIP holati: {uid}"]
    for feature, title in VIP_FEATURES.items():
        lines.append(f"{title}: {vip_expiry_text(uid, feature)}")
    await update.message.reply_text("\n".join(lines))


async def cancel_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data["bc_wait"] = False
    ctx.user_data.pop("bc_msg", None)
    ctx.user_data.pop("wait", None)
    ctx.user_data.pop("vip_receipt_feature", None)
    MINUS_WAIT.pop(update.effective_user.id, None)
    await update.message.reply_text("Bekor qilindi.")


async def user_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not ctx.args:
        await update.message.reply_text("Masalan: /user 123456789 yoki /user @username")
        return
    a = ctx.args[0].lstrip("@")
    rows = q(
        "SELECT id FROM users WHERE id=? OR lower(username)=lower(?)",
        (int(a) if a.isdigit() else -1, a),
    )
    if not rows:
        await update.message.reply_text("Topilmadi.")
        return
    text, kb = user_view(rows[0]["id"])
    await update.message.reply_text(text[:4000], reply_markup=kb)


async def find_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    word = " ".join(ctx.args).strip()
    if not word:
        await update.message.reply_text("Masalan: /find kimyo")
        return
    rows = q(
        "SELECT m.*, u.first_name FROM messages m LEFT JOIN users u ON u.id=m.uid "
        "WHERE m.role='user' AND m.text LIKE ? ORDER BY m.id DESC LIMIT 20",
        (f"%{word}%",),
    )
    if not rows:
        await update.message.reply_text("Hech narsa topilmadi.")
        return
    lines = [f"🔎 «{word}» bo'yicha natijalar:", ""]
    for r in rows:
        lines.append(f"{fmt_ts(r['ts'])} · {r['first_name'] or 'Nomalum'} ({r['uid']}):\n{clip(r['text'], 120)}\n")
    await update.message.reply_text("\n".join(lines)[:4000])


async def admin_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    qy = update.callback_query
    if not is_admin(qy.from_user.id):
        await qy.answer("Ruxsat yo'q", show_alert=True)
        return
    parts = qy.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    await qy.answer()
    try:
        if action == "menu":
            ctx.user_data["bc_wait"] = False
            await anim_edit(qy, "🛠 Admin panel", menu_kb())
        elif action == "stats":
            await anim_edit(qy, stats_text(), back_kb())
        elif action == "users":
            text, kb = users_page(int(parts[2]))
            await anim_edit(qy, text, kb)
        elif action == "user":
            text, kb = user_view(int(parts[2]))
            await anim_edit(qy, text, kb)
        elif action == "recent":
            await anim_edit(qy, recent_text(), back_kb())
        elif action == "vip":
            await anim_edit(
                qy,
                "💎 VIP SOZLAMALARI\n\n"
                "Narx: /vipprice tts 15000\n"
                "/vipprice files 20000\n"
                "/vipprice minus 25000\n\n"
                "Karta: /vipcard 8600... | Ism Familiya\n"
                "VIP muddati: /vipdays 30\n"
                "Cheklar botga keladi; admin tasdiqlaydi yoki rad etadi.\n"
                "VIP berish: /vipgrant USER_ID tts 30\n"
                "Barchasini berish: /vipgrant USER_ID all 0\n"
                "Bekor qilish: /viprevoke USER_ID all\n"
                "Holatini ko'rish: /vipstatus USER_ID\n\n"
                + vip_access_text(qy.from_user.id),
                back_kb(),
            )
        elif action == "sum":
            uid = int(parts[2])
            async with Busy(qy.message, "Suhbat tahlil qilinmoqda...", BRAIN_FRAMES, existing=qy.message):
                try:
                    s = await user_summary(uid)
                except Exception as e:
                    s = f"Xulosa chiqmadi: {str(e)[:200]}"
            await edit(qy, "🧠 MAVZU XULOSASI\n\n" + s, back_kb(f"adm:user:{uid}", "⬅️ Foydalanuvchiga"))
        elif action == "export":
            uid = int(parts[2])
            rows = q("SELECT * FROM messages WHERE uid=? ORDER BY id ASC LIMIT 5000", (uid,))
            if not rows:
                await qy.answer("Xabarlar yo'q", show_alert=True)
                return
            lines = []
            for r in rows:
                who = "FOYDALANUVCHI" if r["role"] == "user" else "BOT"
                lines.append(f"[{fmt_ts(r['ts'])}] {who} ({r['kind']}): {r['text']}")
            bio = io.BytesIO("\n\n".join(lines).encode("utf-8"))
            bio.name = f"chat_{uid}.txt"
            await ctx.bot.send_document(chat_id=qy.message.chat_id, document=bio, filename=bio.name)
        elif action == "bc":
            ctx.user_data["bc_wait"] = True
            ctx.user_data.pop("bc_msg", None)
            await anim_edit(
                qy,
                "📢 Hammaga yuboriladigan xabarni shu yerga yuboring "
                "(matn, rasm, video, fayl — qaysi biri bo'lsa ham).\n\nBekor qilish: /cancel",
                InlineKeyboardMarkup([[btn("❌ Bekor qilish", "adm:bccancel", "danger")]]),
            )
        elif action == "bcgo":
            msg = ctx.user_data.get("bc_msg")
            if not msg:
                await edit(qy, "Xabar topilmadi. Qaytadan urinib ko'ring.", back_kb())
                return
            ctx.user_data.pop("bc_msg", None)
            await edit(qy, "📢 Yuborilmoqda\n▱▱▱▱▱▱▱▱▱▱ 0%")
            task = asyncio.create_task(run_broadcast(ctx.bot, qy.message, msg[0], msg[1]))
            _bg_tasks.add(task)
            task.add_done_callback(_bg_tasks.discard)
        elif action == "bccancel":
            ctx.user_data["bc_wait"] = False
            ctx.user_data.pop("bc_msg", None)
            await edit(qy, "🛠 Admin panel", menu_kb())
    except Exception:
        log.exception("admin callback error")


async def track(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Har bir xabarni qayd qiladi; admin 'hammaga xabar' rejimida bo'lsa, xabarni ushlab oladi."""
    m, u = update.message, update.effective_user
    if not m or not u:
        return
    if m.text and m.text.startswith("/"):
        ctx.user_data.pop("wait", None)
    if (
        is_admin(u.id)
        and ctx.user_data.get("bc_wait")
        and not (m.text and m.text.startswith("/"))
    ):
        ctx.user_data["bc_wait"] = False
        ctx.user_data["bc_msg"] = (m.chat_id, m.message_id)
        n = one("SELECT COUNT(*) FROM users WHERE blocked=0")
        kb = InlineKeyboardMarkup([[
            btn("✅ Yuborish", "adm:bcgo", "success"),
            btn("❌ Bekor", "adm:bccancel", "danger"),
        ]])
        await m.reply_text(f"👆 Shu xabar {n} ta foydalanuvchiga yuboriladi. Tasdiqlaysizmi?", reply_markup=kb)
        raise ApplicationHandlerStop
    try:
        upsert_user(u)
        kind, text = msg_kind(m)
        log_msg(u.id, "user", kind, text)
    except Exception:
        log.exception("track failed")


# =====================================================================
def main():
    if not TELEGRAM_TOKEN:
        raise RuntimeError("TELEGRAM_TOKEN Railway Variables'da sozlanmagan.")
    app = (
        ApplicationBuilder()
        .token(TELEGRAM_TOKEN)
        .concurrent_updates(True)
        .read_timeout(120)
        .write_timeout(120)
        .connect_timeout(30)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.add_handler(MessageHandler(filters.ALL, track), group=-1)

    for command, callback in [
        ("start", start), ("menu", menu_cmd), ("help", help_cmd),
        ("reset", reset), ("persona", persona), ("model", model_cmd),
        ("image", image_cmd), ("tts", tts_cmd), ("voice", voice_cmd),
        ("emotion", emotion_cmd), ("city", city_cmd), ("minus", minus_cmd),
        ("minuscheck", minuscheck_cmd), ("myid", myid_cmd), ("admin", admin_cmd),
        ("cancel", cancel_cmd), ("user", user_cmd), ("find", find_cmd),
        ("vip", vip_cmd), ("vipsettings", vipsettings_cmd),
        ("vipprice", vipprice_cmd), ("vipcard", vipcard_cmd),
        ("vipgrant", vipgrant_cmd), ("viprevoke", viprevoke_cmd), ("vipdays", vipdays_cmd),
        ("vipstatus", vipstatus_cmd),
    ]:
        app.add_handler(CommandHandler(command, callback))

    app.add_handler(CallbackQueryHandler(menu_cb, pattern=r"^(m:|v:|e:|t:)") )
    app.add_handler(CallbackQueryHandler(payment_cb, pattern=r"^p:"))
    app.add_handler(CallbackQueryHandler(admin_cb, pattern=r"^adm:"))
    app.add_handler(CallbackQueryHandler(minus_cancel_cb, pattern=r"^x:"))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.VOICE, on_voice))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))

    log.info("Bot ishga tushmoqda...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
