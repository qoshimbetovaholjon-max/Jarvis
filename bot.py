"""
Builder bot (1-bosqich): foydalanuvchi o'z Telegram botini yaratadi.

Oqim:
  /start -> menyu -> "🤖 Bot yaratish" -> tur tanlash -> BotFather tokenini yuborish
  -> token tekshiriladi (getMe) -> shifrlanib saqlanadi -> child bot ishga tushadi.

Child botlar bu jarayonda ishlaydi (polling). Shablonlar TEMPLATES ro'yxatida.
"""
import asyncio
import logging
import os
import re
import sqlite3
import time
from contextlib import closing

from cryptography.fernet import Fernet
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, Update
from telegram.error import InvalidToken, TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("builder")

BUILDER_TOKEN = os.getenv("TELEGRAM_TOKEN", "9268629223:AAFrGCQ8iaVcip2xx2oUP26lijZ5y0kcNz4")
FERNET_KEY = os.getenv("BUILDER_KEY", "")          # Fernet.generate_key() natijasi
DB_PATH = os.getenv("DB_PATH", "builder.db")
MAX_BOTS_PER_USER = int(os.getenv("MAX_BOTS_PER_USER", "3"))
TOKEN_RE = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,}$")

# ---------------- Shablonlar ----------------
# Har bir shablon: nom, tavsif, handler-builder funksiyasi. Child bot shablon bo'yicha ishlaydi.
TEMPLATES = {
    "kino_code": {"title": "🎬 Kodli kino bot", "desc": "Kod yozsa, kino yuboradi."},
    "inline_kino": {"title": "🔎 Inline kino", "desc": "Istalgan chatda @botname nom bilan qidirish."},
    "dumaloq": {"title": "⭕ Dumaloq video bot", "desc": "Video yuborsangiz, dumaloq video qaytaradi."},
}

# ---------------- Ma'lumotlar bazasi ----------------
def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with closing(db()) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS child_bots(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            template TEXT NOT NULL,
            username TEXT NOT NULL,
            bot_user_id INTEGER NOT NULL UNIQUE,
            token_enc TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at INTEGER NOT NULL
        );
        """)
        c.commit()


KEY_PATH = os.getenv("BUILDER_KEY_PATH", os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "builder.key"))
_fernet_cache: Fernet | None = None


def load_or_create_key() -> str:
    """BUILDER_KEY env berilgan bo'lsa shuni oladi. Aks holda kalit faylidan o'qiydi,
    fayl yo'q bo'lsa yangi kalit yaratib, faylga yozadi (faqat egasi o'qiy oladi)."""
    if FERNET_KEY:
        return FERNET_KEY
    if os.path.exists(KEY_PATH):
        with open(KEY_PATH, "r", encoding="utf-8") as f:
            key = f.read().strip()
        if key:
            return key
    key = Fernet.generate_key().decode()
    os.makedirs(os.path.dirname(os.path.abspath(KEY_PATH)), exist_ok=True)
    fd = os.open(KEY_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key)
    log.warning("Yangi shifrlash kaliti yaratildi: %s. Bu faylni yo'qotmang!", KEY_PATH)
    return key


def fernet() -> Fernet:
    global _fernet_cache
    if _fernet_cache is None:
        _fernet_cache = Fernet(load_or_create_key().encode())
    return _fernet_cache


def save_child(owner_id, template, username, bot_user_id, token) -> int:
    enc = fernet().encrypt(token.encode()).decode()
    with closing(db()) as c:
        cur = c.execute(
            "INSERT INTO child_bots(owner_id,template,username,bot_user_id,token_enc,created_at)"
            " VALUES(?,?,?,?,?,?)",
            (owner_id, template, username, bot_user_id, enc, int(time.time())),
        )
        c.commit()
        return cur.lastrowid


def owner_bots(owner_id):
    with closing(db()) as c:
        return c.execute("SELECT * FROM child_bots WHERE owner_id=? ORDER BY id", (owner_id,)).fetchall()


def count_owner_bots(owner_id) -> int:
    with closing(db()) as c:
        return c.execute("SELECT COUNT(*) FROM child_bots WHERE owner_id=?", (owner_id,)).fetchone()[0]


def bot_exists(bot_user_id) -> bool:
    with closing(db()) as c:
        return c.execute("SELECT 1 FROM child_bots WHERE bot_user_id=?", (bot_user_id,)).fetchone() is not None


def load_active_children():
    with closing(db()) as c:
        return c.execute("SELECT * FROM child_bots WHERE active=1").fetchall()


def decrypt_token(enc: str) -> str:
    return fernet().decrypt(enc.encode()).decode()


# ---------------- Tekshiruv ----------------
def looks_like_token(text: str) -> bool:
    return bool(TOKEN_RE.match(text.strip()))


async def check_token(token: str):
    """Tokenni Telegram'da tekshiradi. (bot_user_id, username) yoki ValueError."""
    try:
        me = await Bot(token).get_me()
    except InvalidToken:
        raise ValueError("Token noto'g'ri yoki bekor qilingan. BotFather'dan yangi token oling.")
    except TelegramError as e:
        raise ValueError(f"Tekshirib bo'lmadi: {e.message if hasattr(e, 'message') else e}")
    return me.id, me.username


# ---------------- Klaviaturalar ----------------
def main_menu():
    return ReplyKeyboardMarkup(
        [["🤖 Bot yaratish", "📂 Botlarim"], ["ℹ️ Qo'llanma", "💬 Yordam"]],
        resize_keyboard=True,
    )


def template_kb():
    rows = [[InlineKeyboardButton(t["title"], callback_data=f"t:{key}")] for key, t in TEMPLATES.items()]
    rows.append([InlineKeyboardButton("⬅️ Ortga", callback_data="t:back")])
    return InlineKeyboardMarkup(rows)


def cancel_kb():
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Bekor qilish", callback_data="t:cancel")]])


# ---------------- Child botlar (ishga tushirish) ----------------
RUNNING: dict[int, Application] = {}   # bot_user_id -> Application


def make_child_app(token: str, template: str) -> Application:
    app = Application.builder().token(token).build()

    async def start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        await update.message.reply_text(f"👋 Salom! Bu bot «{TEMPLATES[template]['title']}» shabloni asosida ishlaydi.")

    async def fallback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if template == "kino_code" and update.message.text and update.message.text.strip().isdigit():
            await update.message.reply_text("🎬 Kod qabul qilindi. Kino tez orada qo'shiladi.")
        else:
            await update.message.reply_text("Buyruqni tushunmadim. /start ni bosing.")

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, fallback))
    return app


async def start_child(token: str, bot_user_id: int, template: str):
    if bot_user_id in RUNNING:
        return
    app = make_child_app(token, template)
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    RUNNING[bot_user_id] = app
    log.info("child bot ishga tushdi: %s", bot_user_id)


async def stop_child(bot_user_id: int):
    app = RUNNING.pop(bot_user_id, None)
    if app:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()


async def restore_children():
    for row in load_active_children():
        try:
            await start_child(decrypt_token(row["token_enc"]), row["bot_user_id"], row["template"])
        except Exception:
            log.exception("child bot tiklanmadi: %s", row["bot_user_id"])


# ---------------- Builder handlerlari ----------------
WELCOME = (
    "👋 Assalomu alaykum!\n\n"
    "Bu bot orqali o'zingizga Telegram bot yaratishingiz mumkin.\n\n"
    "1️⃣ «🤖 Bot yaratish» ni bosing\n"
    "2️⃣ Bot turini tanlang\n"
    "3️⃣ BotFather'dan olingan tokenni yuboring"
)


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await update.message.reply_text(WELCOME, reply_markup=main_menu())


async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    ctx.user_data.clear()
    await update.message.reply_text("❌ Bekor qilindi.", reply_markup=main_menu())


async def on_menu_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    text = update.message.text.strip()

    MENU_BUTTONS = {"🤖 Bot yaratish", "📂 Botlarim", "ℹ️ Qo'llanma", "💬 Yordam"}
    if ctx.user_data.get("await_token"):
        if text in MENU_BUTTONS:          # token o'rniga menyu bosilsa: kutishni bekor qilamiz
            ctx.user_data.clear()
        else:
            await handle_token(update, ctx, text)
            return

    if text == "🤖 Bot yaratish":
        if count_owner_bots(uid) >= MAX_BOTS_PER_USER:
            await update.message.reply_text(f"Sizda {MAX_BOTS_PER_USER} ta bot bor. Yangisi uchun avval birini o'chiring.")
            return
        await update.message.reply_text("Bot turini tanlang:", reply_markup=template_kb())
    elif text == "📂 Botlarim":
        rows = owner_bots(uid)
        if not rows:
            await update.message.reply_text("Hozircha botlaringiz yo'q. «🤖 Bot yaratish» ni bosing.")
            return
        lines = [f"• @{r['username']} — {TEMPLATES[r['template']]['title']}" for r in rows]
        await update.message.reply_text("📂 Botlaringiz:\n" + "\n".join(lines))
    elif text == "ℹ️ Qo'llanma":
        await update.message.reply_text(WELCOME)
    elif text == "💬 Yordam":
        await update.message.reply_text("Savolingiz bo'lsa, administratorga yozing.")


async def on_template(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    key = q.data.split(":", 1)[1]
    if key == "back":
        await q.edit_message_text("Menyu.")
        return
    if key == "cancel":
        ctx.user_data.clear()
        await q.edit_message_text("❌ Bekor qilindi.")
        return
    if key not in TEMPLATES:
        return
    ctx.user_data["template"] = key
    ctx.user_data["await_token"] = True
    t = TEMPLATES[key]
    await q.edit_message_text(
        f"🚀 Yangi bot: {t['title']}\n\n"
        "Token olish uchun:\n"
        "1. @BotFather ga kiring\n"
        "2. /newbot yuboring\n"
        "3. Bot nomi va @username bering\n"
        "4. Berilgan tokenni shu yerga yuboring",
        reply_markup=cancel_kb(),
    )


async def handle_token(update: Update, ctx: ContextTypes.DEFAULT_TYPE, text: str):
    uid = update.effective_user.id
    if text in ("❌ Bekor", "/cancel"):
        ctx.user_data.clear()
        await update.message.reply_text("❌ Bekor qilindi.", reply_markup=main_menu())
        return
    if not looks_like_token(text):
        await update.message.reply_text("⚠️ Token formati noto'g'ri. Masalan: 123456789:AAE...")
        return
    # Xabarda token qolib ketmasligi uchun o'chiramiz
    try:
        await update.message.delete()
    except TelegramError:
        pass

    await update.effective_chat.send_action("typing")
    try:
        bot_user_id, username = await check_token(text)
    except ValueError as e:
        await update.effective_chat.send_message(f"⚠️ {e}\nQaytadan yuboring yoki /cancel.")
        return

    if bot_exists(bot_user_id):
        await update.effective_chat.send_message("⚠️ Bu bot allaqachon ro'yxatga olingan.")
        ctx.user_data.clear()
        return

    template = ctx.user_data.get("template")
    save_child(uid, template, username, bot_user_id, text)
    try:
        await start_child(text, bot_user_id, template)
        status = "✅ Bot ishga tushdi."
    except Exception:
        log.exception("child start")
        status = "⚠️ Saqlandi, lekin hozir ishga tushmadi. Keyinroq qayta ishga tushadi."
    ctx.user_data.clear()
    await update.effective_chat.send_message(
        f"🎉 Bot yaratildi: @{username}\n{status}", reply_markup=main_menu()
    )


# ---------------- Ishga tushirish ----------------
async def post_init(app: Application):
    await restore_children()


def build_app() -> Application:
    if not BUILDER_TOKEN:
        raise SystemExit("BUILDER_TOKEN o'rnatilmagan")
    init_db()
    fernet()  # kalit tayyorligini darhol tekshiramiz (yo'q bo'lsa yaratadi)
    app = Application.builder().token(BUILDER_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CallbackQueryHandler(on_template, pattern=r"^t:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_menu_text))
    return app


if __name__ == "__main__":
    build_app().run_polling(allowed_updates=Update.ALL_TYPES)
