"""
Child bot (builder yaratadigan bot) ichidagi mantiq.
Shablonlar: kino, anime, ai.
Admin paneli faqat bot egasiga (owner_id) ko'rinadi.
Har bir child bot ma'lumotlari bot_id bilan alohida saqlanadi.
"""
import html
import logging
import os
import sqlite3
import time
from contextlib import closing

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

log = logging.getLogger("child")
DB_PATH = os.getenv("DB_PATH", "builder.db")
PAGE = 5
AI_URL = os.getenv("AI_API_URL", "")        # OpenAI-mos chat/completions manzili
AI_KEY = os.getenv("AI_API_KEY", "")
AI_MODEL = os.getenv("AI_MODEL", "gpt-4o-mini")
KIND_LABEL = {"kino": "🎬 Kino", "anime": "🇯🇵 Anime"}


# ---------------- Ma'lumotlar bazasi (bot_id bo'yicha ajratilgan) ----------------
def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with closing(db()) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS child_items(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bot_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            year INTEGER,
            genre TEXT,
            rating REAL,
            description TEXT,
            file_id TEXT NOT NULL,
            file_type TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_child_items ON child_items(bot_id, kind);
        CREATE TABLE IF NOT EXISTS child_users(
            bot_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            PRIMARY KEY(bot_id, user_id)
        );
        """)
        c.commit()


def add_item(bot_id, kind, title, year, genre, rating, desc, file_id, ftype) -> int:
    with closing(db()) as c:
        cur = c.execute(
            "INSERT INTO child_items(bot_id,kind,title,year,genre,rating,description,file_id,file_type,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (bot_id, kind, title, year, genre, rating, desc, file_id, ftype, int(time.time())),
        )
        c.commit()
        return cur.lastrowid


def delete_item(bot_id, item_id) -> bool:
    with closing(db()) as c:
        cur = c.execute("DELETE FROM child_items WHERE bot_id=? AND id=?", (bot_id, item_id))
        c.commit()
        return cur.rowcount > 0


def get_item(bot_id, item_id):
    with closing(db()) as c:
        return c.execute("SELECT * FROM child_items WHERE bot_id=? AND id=?", (bot_id, item_id)).fetchone()


def list_items(bot_id, kind=None, page=0):
    w, args = "bot_id=?", [bot_id]
    if kind:
        w += " AND kind=?"; args.append(kind)
    with closing(db()) as c:
        total = c.execute(f"SELECT COUNT(*) FROM child_items WHERE {w}", args).fetchone()[0]
        rows = c.execute(
            f"SELECT * FROM child_items WHERE {w} ORDER BY created_at DESC LIMIT ? OFFSET ?",
            args + [PAGE, page * PAGE],
        ).fetchall()
    return rows, max(1, -(-total // PAGE))


def search_items(bot_id, q, limit=10):
    with closing(db()) as c:
        return c.execute(
            "SELECT * FROM child_items WHERE bot_id=? AND title LIKE ? ORDER BY title LIMIT ?",
            (bot_id, f"%{q.strip()}%", limit),
        ).fetchall()


def bump_views(bot_id, item_id):
    with closing(db()) as c:
        c.execute("UPDATE child_items SET views=views+1 WHERE bot_id=? AND id=?", (bot_id, item_id))
        c.commit()


def track_user(bot_id, uid):
    with closing(db()) as c:
        c.execute("INSERT OR IGNORE INTO child_users(bot_id,user_id) VALUES(?,?)", (bot_id, uid))
        c.commit()


def all_users(bot_id):
    with closing(db()) as c:
        return [r[0] for r in c.execute("SELECT user_id FROM child_users WHERE bot_id=?", (bot_id,)).fetchall()]


def stats(bot_id):
    with closing(db()) as c:
        return {
            "users": c.execute("SELECT COUNT(*) FROM child_users WHERE bot_id=?", (bot_id,)).fetchone()[0],
            "items": c.execute("SELECT COUNT(*) FROM child_items WHERE bot_id=?", (bot_id,)).fetchone()[0],
            "views": c.execute("SELECT COALESCE(SUM(views),0) FROM child_items WHERE bot_id=?", (bot_id,)).fetchone()[0],
        }


# ---------------- Yordamchi ----------------
def can_admin(uid: int, owner_id: int) -> bool:
    """Admin paneliga faqat bot egasi kira oladi."""
    return uid == owner_id


def parse_caption(text: str) -> dict:
    """'Nomi | yil | janr | reyting | tavsif' -> dict. Xato bo'lsa ValueError."""
    parts = [p.strip() for p in (text or "").split("|")]
    if not parts or not parts[0]:
        raise ValueError("Format: Nomi | yil | janr | reyting | tavsif")
    year = None
    if len(parts) > 1 and parts[1]:
        if not parts[1].isdigit() or not (1900 <= int(parts[1]) <= 2100):
            raise ValueError("Yil noto'g'ri (masalan 2024).")
        year = int(parts[1])
    genre = parts[2] if len(parts) > 2 else ""
    rating = None
    if len(parts) > 3 and parts[3]:
        try:
            rating = float(parts[3].replace(",", "."))
        except ValueError:
            raise ValueError("Reyting raqam bo'lishi kerak (masalan 8.1).")
        if not 0 <= rating <= 10:
            raise ValueError("Reyting 0 dan 10 gacha bo'lishi kerak.")
    desc = " | ".join(parts[4:]) if len(parts) > 4 else ""
    return {"title": parts[0], "year": year, "genre": genre, "rating": rating, "desc": desc}


def item_caption(row) -> str:
    lines = [f"<b>{html.escape(row['title'])}</b>", KIND_LABEL.get(row["kind"], "")]
    if row["year"]:
        lines.append(f"📅 {row['year']}")
    if row["genre"]:
        lines.append(f"🏷 {html.escape(row['genre'])}")
    if row["rating"] is not None:
        lines.append(f"⭐ {row['rating']:.1f}/10")
    lines.append(f"👁 {row['views']} ko'rildi")
    if row["description"]:
        lines.append("\n" + html.escape(row["description"][:700]))
    return "\n".join(l for l in lines if l)


def user_menu(kind_label: str):
    return M([
        [B(f"{KIND_LABEL.get('kino')}", callback_data="c:list:kino:0"),
         B(f"{KIND_LABEL.get('anime')}", callback_data="c:list:anime:0")],
        [B("🔎 Qidirish", callback_data="c:search")],
    ])


def admin_menu(tpl: str):
    rows = [[B("📊 Statistika", callback_data="a:stats")]]
    if tpl in KIND_LABEL:
        rows.append([B("➕ Kontent qo'shish", callback_data="a:add"),
                     B("🗑 O'chirish", callback_data="a:del")])
        rows.append([B("📋 Ro'yxat", callback_data="a:list:0")])
    rows.append([B("📢 Xabar yuborish", callback_data="a:bc")])
    return M(rows)


def list_kb(kind, page, pages, rows, prefix="c"):
    buttons = [[B(f"{KIND_LABEL.get(r['kind'], '')} {r['title']}"
                  + (f" ({r['year']})" if r["year"] else ""),
                  callback_data=f"{prefix}:item:{r['id']}")] for r in rows]
    nav = []
    if page > 0:
        nav.append(B("⬅️", callback_data=f"{prefix}:list:{kind or 'all'}:{page-1}"))
    nav.append(B(f"{page+1}/{pages}", callback_data="c:noop"))
    if page + 1 < pages:
        nav.append(B("➡️", callback_data=f"{prefix}:list:{kind or 'all'}:{page+1}"))
    buttons.append(nav)
    buttons.append([B("🏠 Menyu", callback_data="c:menu")])
    return M(buttons)


# ---------------- Child ilovasi ----------------
def make_child_app(token: str, template: str, owner_id: int, bot_id: int) -> Application:
    init_db()
    app = Application.builder().token(token).build()

    # Maxsus shablonlar: o'z handlerlari bilan
    if template == "mafia":
        from mafia_bot import mafia_handlers
        from telegram.ext import CommandHandler as _CH

        async def _start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
            await update.message.reply_text(
                "🎭 Mafia botiga xush kelibsiz!\n\n"
                "1) Botni guruhga qo'shing.\n"
                "2) Guruhda /mafia yozing va o'yinchilar qo'shilsin.\n"
                "3) Rollarni shaxsiy xabarda oling: avval shu botga /start yozing.\n"
                "Kamida 4 o'yinchi kerak.")
        app.add_handler(_CH("start", _start))
        mafia_handlers(app, bot_id)
        return app

    if template == "referat":
        from referat_bot import referat_handlers
        referat_handlers(app, "📝 Referat bot. Mavzu bo'yicha matn yozib beraman, .txt fayl shaklida.")
        return app
    is_media_tpl = template in KIND_LABEL

    async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        track_user(bot_id, uid)
        ctx.user_data.clear()
        if can_admin(uid, owner_id):
            await update.message.reply_text(
                f"🛠 <b>Admin paneli</b>\nShablon: {template}", parse_mode=ParseMode.HTML,
                reply_markup=admin_menu(template))
            return
        if template == "ai":
            await update.message.reply_text("🤖 Salom! Savolingizni yozing, javob beraman.")
        else:
            await update.message.reply_text("🎬 Xush kelibsiz! Kino yoki anime tanlang yoki nomini yozing.",
                                            reply_markup=user_menu(template))

    async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        ctx.user_data.clear()
        await update.message.reply_text("❌ Bekor qilindi.")

    async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        uid = q.from_user.id
        parts = q.data.split(":")
        scope, action = parts[0], parts[1]

        if scope == "a":
            if not can_admin(uid, owner_id):
                await q.answer("Bu bo'lim faqat egasi uchun.", show_alert=True)
                return
            if action == "stats":
                s = stats(bot_id)
                await q.edit_message_text(
                    f"📊 <b>Statistika</b>\n👥 Foydalanuvchilar: {s['users']}\n"
                    f"🎞 Kontent: {s['items']}\n👁 Ko'rishlar: {s['views']}",
                    parse_mode=ParseMode.HTML, reply_markup=admin_menu(template))
            elif action == "add":
                if not is_media_tpl:
                    return
                ctx.user_data["mode"] = "add"
                await q.edit_message_text(
                    "📥 Video yoki hujjat yuboring.\nIzohi:\n<code>Nomi | yil | janr | reyting | tavsif</code>\n"
                    "Bekor qilish: /cancel", parse_mode=ParseMode.HTML)
            elif action == "del":
                ctx.user_data["mode"] = "del"
                await q.edit_message_text("🗑 O'chiriladigan kontent ID sini yozing (masalan 12). /cancel bekor qiladi.")
            elif action == "bc":
                ctx.user_data["mode"] = "bc"
                await q.edit_message_text("📢 Foydalanuvchilarga yuboriladigan xabarni yozing. /cancel bekor qiladi.")
            elif action == "list":
                rows, pages = list_items(bot_id, None, int(parts[2]))
                if not rows:
                    await q.edit_message_text("Hozircha kontent yo'q.", reply_markup=admin_menu(template))
                    return
                await q.edit_message_text("📋 Kontentlar", reply_markup=list_kb(None, int(parts[2]), pages, rows, prefix="a"))
            elif action == "item":
                row = get_item(bot_id, int(parts[2]))
                if row:
                    await q.edit_message_text(
                        item_caption(row) + f"\n\nID: {row['id']}", parse_mode=ParseMode.HTML,
                        reply_markup=admin_menu(template))
            return

        # foydalanuvchi tugmalari (c:)
        if action == "noop":
            return
        if action == "menu":
            await q.edit_message_text("🏠 Menyu", reply_markup=user_menu(template))
        elif action == "search":
            ctx.user_data["mode"] = "search"
            await q.edit_message_text("🔎 Nomini yozing:")
        elif action == "list":
            kind = None if parts[2] == "all" else parts[2]
            page = int(parts[3])
            rows, pages = list_items(bot_id, kind, page)
            if not rows:
                await q.edit_message_text("Hozircha bo'sh.", reply_markup=user_menu(template))
                return
            await q.edit_message_text(f"{KIND_LABEL.get(kind, '📚')} — {page+1}/{pages}",
                                      reply_markup=list_kb(kind, page, pages, rows))
        elif action == "item":
            row = get_item(bot_id, int(parts[2]))
            if not row:
                await q.answer("Topilmadi", show_alert=True)
                return
            bump_views(bot_id, row["id"])
            row = get_item(bot_id, row["id"])
            try:
                await q.message.delete()
            except Exception:
                pass
            send = ctx.bot.send_video if row["file_type"] == "video" else ctx.bot.send_document
            await send(q.message.chat_id, row["file_id"], caption=item_caption(row),
                       parse_mode=ParseMode.HTML, reply_markup=user_menu(template))

    async def on_media(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        if not can_admin(uid, owner_id) or ctx.user_data.get("mode") != "add" or not is_media_tpl:
            return
        m = update.message
        if m.video:
            fid, ft = m.video.file_id, "video"
        elif m.document:
            fid, ft = m.document.file_id, "document"
        else:
            await m.reply_text("Faqat video yoki hujjat yuboring.")
            return
        try:
            d = parse_caption(m.caption or "")
        except ValueError as e:
            await m.reply_text(f"⚠️ {e}")
            return
        item_id = add_item(bot_id, template, d["title"], d["year"], d["genre"], d["rating"], d["desc"], fid, ft)
        ctx.user_data.clear()
        await m.reply_text(f"✅ Qo'shildi: #{item_id} {d['title']}", reply_markup=admin_menu(template))

    async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        text = (update.message.text or "").strip()
        track_user(bot_id, uid)
        mode = ctx.user_data.pop("mode", None)

        if mode and can_admin(uid, owner_id):
            if mode == "del":
                ok = text.isdigit() and delete_item(bot_id, int(text))
                await update.message.reply_text("🗑 O'chirildi." if ok else "Topilmadi.", reply_markup=admin_menu(template))
                return
            if mode == "bc":
                sent = failed = 0
                for u in all_users(bot_id):
                    try:
                        await ctx.bot.send_message(u, text)
                        sent += 1
                    except Exception:
                        failed += 1
                await update.message.reply_text(f"📢 Yuborildi: {sent}, xato: {failed}", reply_markup=admin_menu(template))
                return
            if mode == "search":
                pass  # pastda qidiruv bajariladi

        if template == "ai":
            await ai_reply(update, text)
            return

        if mode == "search" or len(text) >= 2:
            rows = search_items(bot_id, text)
            if not rows:
                await update.message.reply_text(f"😔 «{text}» bo'yicha topilmadi.", reply_markup=user_menu(template))
                return
            await update.message.reply_text(f"🔎 «{text}» — {len(rows)} ta natija:",
                                            reply_markup=list_kb(None, 0, 1, rows))

    async def ai_reply(update: Update, text: str):
        if not AI_URL or not AI_KEY:
            await update.message.reply_text("⚠️ AI hali sozlanmagan. Egasi AI_API_URL va AI_API_KEY ni kiritishi kerak.")
            return
        await update.effective_chat.send_action("typing")
        try:
            import httpx
            async with httpx.AsyncClient(timeout=60) as cli:
                r = await cli.post(
                    AI_URL,
                    headers={"Authorization": f"Bearer {AI_KEY}"},
                    json={"model": AI_MODEL, "messages": [{"role": "user", "content": text}]},
                )
                r.raise_for_status()
                answer = r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            log.warning("AI xato: %s", str(e)[:200])
            await update.message.reply_text("⚠️ AI javob bera olmadi. Keyinroq urinib ko'ring.")
            return
        await update.message.reply_text(answer[:4000])

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("admin", cmd_start))
    app.add_handler(CallbackQueryHandler(on_callback, pattern=r"^[ac]:"))
    app.add_handler(MessageHandler((filters.VIDEO | filters.Document.ALL) & ~filters.COMMAND, on_media))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    return app
