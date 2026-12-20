"""Referat bot: mavzu va sahifa soni bo'yicha matn yozadi, .txt fayl qaytaradi."""
import asyncio
import io
import logging
import re

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from ai_client import AIError, ai_call

log = logging.getLogger("referat")
PAGE_CHOICES = [3, 5, 10, 15]
MAX_TOPIC = 200
WORDS_PER_PAGE = 300   # taxminiy: 14 kegl, 1.5 interval


def build_prompt(topic: str, pages: int) -> str:
    words = pages * WORDS_PER_PAGE
    return (
        f"Quyidagi mavzuda o'zbek tilida ilmiy-ommabop referat yozing.\n"
        f"Mavzu: {topic}\n"
        f"Hajm: taxminan {words} so'z ({pages} sahifa).\n"
        "Tuzilma: 1) Kirish, 2) bir nechta mantiqiy bo'limlar (har birida sarlavha), "
        "3) Xulosa, 4) Foydalanilgan adabiyotlar.\n"
        "Qoidalar: aniq raqam, sana, statistika yoki manba o'ylab topmang. "
        "Ishonchli manba bilmasangiz, adabiyotlar bo'limida faqat umumiy tavsiya yozing "
        "(masalan: 'darsliklar va ilmiy maqolalar'), soxta kitob yoki muallif nomi yozmang."
    )


def safe_filename(topic: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", topic, flags=re.UNICODE).strip().replace(" ", "_")
    return (s[:40] or "referat") + ".txt"


def pages_kb():
    rows = [[B(f"{p} sahifa", callback_data=f"r:pages:{p}") for p in PAGE_CHOICES[:2]],
            [B(f"{p} sahifa", callback_data=f"r:pages:{p}") for p in PAGE_CHOICES[2:]],
            [B("❌ Bekor qilish", callback_data="r:cancel")]]
    return M(rows)


def referat_handlers(app, start_text: str):
    async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        ctx.user_data.clear()
        await update.message.reply_text(start_text + "\n\n📝 Mavzuni yozing (masalan: «Iqlim o'zgarishi»).")
        ctx.user_data["mode"] = "topic"

    async def cmd_cancel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        ctx.user_data.clear()
        await update.message.reply_text("❌ Bekor qilindi.")

    async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if ctx.user_data.get("mode") != "topic":
            await update.message.reply_text("Referat uchun /start bosing va mavzuni yozing.")
            return
        topic = (update.message.text or "").strip()
        if len(topic) < 3:
            await update.message.reply_text("Mavzu juda qisqa, kamida 3 ta belgi yozing.")
            return
        if len(topic) > MAX_TOPIC:
            await update.message.reply_text(f"Mavzu {MAX_TOPIC} belgidan oshmasin.")
            return
        ctx.user_data["topic"] = topic
        ctx.user_data["mode"] = "pages"
        await update.message.reply_text(f"📚 Mavzu: {topic}\nNecha sahifa kerak?", reply_markup=pages_kb())

    async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        if q.data == "r:cancel":
            ctx.user_data.clear()
            await q.edit_message_text("❌ Bekor qilindi.")
            return
        if not q.data.startswith("r:pages:") or ctx.user_data.get("mode") != "pages":
            return
        pages = int(q.data.split(":")[2])
        topic = ctx.user_data.get("topic", "")
        ctx.user_data.clear()
        await q.edit_message_text(f"✍️ «{topic}» ({pages} sahifa) yozilmoqda...")

        # animatsiya: nuqtalar bilan holat ko'rsatish
        stop = asyncio.Event()

        async def animate():
            frames = ["⏳ Yozilmoqda.", "⏳ Yozilmoqda..", "⏳ Yozilmoqda..."]
            i = 0
            while not stop.is_set():
                try:
                    await q.edit_message_text(frames[i % 3] + f"\n📚 {topic}")
                except Exception:
                    pass
                i += 1
                try:
                    await asyncio.wait_for(stop.wait(), timeout=2)
                except asyncio.TimeoutError:
                    pass

        anim = asyncio.create_task(animate())
        try:
            text = await ai_call(build_prompt(topic, pages), max_tokens=min(12000, pages * 700))
        except AIError as e:
            stop.set(); await anim
            await q.edit_message_text(f"⚠️ {e}")
            return
        except Exception as e:
            log.warning("referat AI xato: %s", str(e)[:200])
            stop.set(); await anim
            await q.edit_message_text("⚠️ Referat yozib bo'lmadi. Keyinroq urinib ko'ring.")
            return
        stop.set()
        await anim

        bio = io.BytesIO(text.encode("utf-8"))
        bio.name = safe_filename(topic)
        await ctx.bot.send_document(q.message.chat_id, bio,
                                    caption=f"📝 {topic}\n📄 ~{pages} sahifa")
        await q.edit_message_text("✅ Referat tayyor. Yangi mavzu uchun /start bosing.")

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CallbackQueryHandler(on_callback, pattern=r"^r:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
