"""REFERAT BOT shabloni: mavzu bo'yicha AI yordamida referat yozib, Word (.docx) fayl qilib yuboradi.

Gemini kaliti: bot egasi admin panelda o'z kalitini kiritishi mumkin; kiritmasa platforma kaliti
(GEMINI_API_KEY) ishlatiladi. Kunlik bepul limit admin panelda belgilanadi; VIP va adminlar cheksiz.
"""
import asyncio
import html
import io
import logging
import os
import re
import time

from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BufferedInputFile, CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import common
import db
import ui
from common import bot_rec, is_admin, is_vip

log = logging.getLogger("referat")

MODEL = os.environ.get("REFERAT_MODEL", "gemini-3.5-flash-lite")
WORDS_PER_PAGE = 250
PAGES = (5, 10, 15, 20)
PARALLEL = 3

L10N = {
    "uz": {"label": "🇺🇿 O'zbekcha", "name": "Uzbek (Latin alphabet)", "title": "REFERAT", "topic": "Mavzu",
           "plan": "REJA", "refs": "FOYDALANILGAN ADABIYOTLAR", "intro": "Kirish", "outro": "Xulosa"},
    "ru": {"label": "🇷🇺 Русский", "name": "Russian", "title": "РЕФЕРАТ", "topic": "Тема",
           "plan": "ПЛАН", "refs": "СПИСОК ЛИТЕРАТУРЫ", "intro": "Введение", "outro": "Заключение"},
    "en": {"label": "🇬🇧 English", "name": "English", "title": "ESSAY", "topic": "Topic",
           "plan": "OUTLINE", "refs": "REFERENCES", "intro": "Introduction", "outro": "Conclusion"},
}


class R(StatesGroup):
    topic = State()
    limit = State()
    key = State()


# ---------- limit hisobi ----------
def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 5 * 3600))


def used(b: dict, uid: int) -> int:
    rec = b.get("usage", {}).get(str(uid))
    return rec[1] if rec and rec[0] == today() else 0


def bump(b: dict, uid: int, delta: int):
    usage = b.setdefault("usage", {})
    usage[str(uid)] = [today(), max(0, used(b, uid) + delta)]
    db.touch()


def unlimited(b: dict, uid: int) -> bool:
    return is_admin(b, uid) or is_vip(b, uid)


def left(b: dict, uid: int):
    if unlimited(b, uid):
        return None
    return max(0, int(b.get("daily_limit", 3)) - used(b, uid))


# ---------- menyu / panel ----------
def menu(b: dict, uid: int):
    rows = [[KeyboardButton(text="📝 Referat yozish")], [KeyboardButton(text="📊 Limitim"), KeyboardButton(text="ℹ️ Yordam")]]
    if is_admin(b, uid):
        rows.append([KeyboardButton(text="⚙️ Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def panel(b: dict):
    key = "o'z kaliti" if b.get("gemini_key") else "platforma kaliti"
    text = (
        "⚙️ <b>Referat bot boshqaruvi</b>\n\n"
        f"📝 Yozilgan referatlar: {b.get('generated', 0)}\n"
        f"👥 Foydalanuvchilar: {len(b['users'])}\n"
        f"🔢 Kunlik bepul limit: {b.get('daily_limit', 3)}\n"
        f"🔑 Gemini: {key}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🔢 Kunlik limit", callback_data="rf:limit")
    kb.button(text="🔑 Gemini kaliti", callback_data="rf:key")
    common.common_buttons(kb)
    kb.adjust(2)
    return text, kb.as_markup()


# ---------- Gemini ----------
async def ask(client, prompt: str, tries: int = 3) -> str:
    last = None
    for i in range(tries):
        try:
            resp = await client.aio.models.generate_content(model=MODEL, contents=prompt)
            text = (resp.text or "").strip()
            if text:
                return text
        except Exception as e:  # tarmoq yoki kvota xatosi
            last = e
            log.warning("Gemini xatosi (%s/%s): %s", i + 1, tries, e)
        await asyncio.sleep(2 + i * 2)
    raise RuntimeError(f"Gemini javob bermadi: {last}")


def clean(text: str) -> str:
    text = re.sub(r"[*_`#]+", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse_titles(text: str, topic: str, loc: dict) -> list:
    titles = []
    for line in text.splitlines():
        t = re.sub(r"^[\s\-\*\d\.\)\#]+", "", line).strip().strip("*").strip()
        if 2 < len(t) <= 120:
            titles.append(t)
    titles = titles[:9]
    if len(titles) < 4:
        titles = [loc["intro"], topic, loc["outro"]]
    return titles


def build_docx(topic: str, loc: dict, titles: list, bodies: list, refs: str) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = sec.bottom_margin = Cm(2)
    sec.left_margin, sec.right_margin = Cm(3), Cm(1.5)
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(14)

    def para(text, bold=False, size=14, align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent=True, space_after=6):
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        run.font.name = "Times New Roman"
        p.alignment = align
        pf = p.paragraph_format
        pf.line_spacing = 1.5
        pf.space_after = Pt(space_after)
        if indent:
            pf.first_line_indent = Cm(1.25)
        return p

    # titul varag'i
    for _ in range(7):
        doc.add_paragraph()
    para(loc["title"], bold=True, size=28, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, space_after=24)
    para(f"{loc['topic']}: {topic}", bold=True, size=18, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    doc.add_page_break()

    # reja
    para(loc["plan"], bold=True, size=16, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    for i, t in enumerate(titles, 1):
        para(f"{i}. {t}", align=WD_ALIGN_PARAGRAPH.LEFT, indent=False, space_after=2)
    para(f"{len(titles) + 1}. {loc['refs'].capitalize()}", align=WD_ALIGN_PARAGRAPH.LEFT, indent=False)
    doc.add_page_break()

    # bo'limlar
    for t, body in zip(titles, bodies):
        para(t, bold=True, size=16, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False, space_after=8)
        for chunk in [c.strip() for c in body.split("\n\n") if c.strip()]:
            para(chunk.replace("\n", " "))
    doc.add_page_break()
    para(loc["refs"], bold=True, size=16, align=WD_ALIGN_PARAGRAPH.CENTER, indent=False)
    for line in [x.strip() for x in refs.splitlines() if x.strip()]:
        para(line, align=WD_ALIGN_PARAGRAPH.LEFT, indent=False, space_after=3)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_text(topic: str, loc: dict, titles: list, bodies: list, refs: str) -> bytes:
    parts = [f"{loc['title']}\n{loc['topic']}: {topic}\n"]
    for t, b in zip(titles, bodies):
        parts.append(f"\n{t}\n\n{b}\n")
    parts.append(f"\n{loc['refs']}\n{refs}\n")
    return "\n".join(parts).encode("utf-8")


# ---------- shablon ----------
def build(token: str) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    busy: set = set()
    jobs: set = set()

    # ----- Admin -----
    admin_r = Router()
    only_admin = lambda e: bool(e.from_user) and is_admin(bot_rec(token), e.from_user.id)  # noqa: E731
    admin_r.message.filter(only_admin)
    admin_r.callback_query.filter(only_admin)
    common.add_admin(admin_r, token, panel)

    @admin_r.callback_query(F.data == "rf:limit")
    async def ask_limit(c: CallbackQuery, state: FSMContext):
        await state.set_state(R.limit)
        await c.message.answer("🔢 Bir foydalanuvchi uchun kunlik bepul referatlar sonini yuboring (1–50).\nBekor: /cancel")
        await c.answer()

    @admin_r.message(R.limit, F.text.regexp(r"^\d+$"))
    async def set_limit(m: Message, state: FSMContext):
        n = int(m.text)
        if not 1 <= n <= 50:
            return await m.answer("1 dan 50 gacha son yuboring.")
        bot_rec(token)["daily_limit"] = n
        db.save()
        await state.clear()
        await m.answer(f"✅ Kunlik limit: {n}")

    @admin_r.callback_query(F.data == "rf:key")
    async def ask_key(c: CallbackQuery, state: FSMContext):
        await state.set_state(R.key)
        await c.message.answer(
            "🔑 O'zingizning Gemini API kalitingizni yuboring (aistudio.google.com).\n"
            "Xabar darhol o'chiriladi. Platforma kalitiga qaytish: <code>-</code>\nBekor: /cancel"
        )
        await c.answer()

    @admin_r.message(R.key, F.text)
    async def set_key(m: Message, state: FSMContext):
        value = m.text.strip()
        b = bot_rec(token)
        if value == "-":
            b.pop("gemini_key", None)
            note = "✅ Platforma kalitiga qaytildi."
        else:
            b["gemini_key"] = value
            note = "✅ Kalit saqlandi."
        db.save()
        await state.clear()
        try:
            await m.delete()
        except Exception:
            pass
        await m.answer(note)

    # ----- Foydalanuvchi -----
    user_r = Router()
    common.add_user(user_r, token, menu)

    async def allowed(m: Message) -> bool:
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        return await common.gate(m.bot, b, m.from_user.id, m)

    # menyu tugmalari va buyruqlar: har qanday holatni tozalaydi (state filtrsiz, birinchi)
    @user_r.message(Command("cancel"))
    async def cancel(m: Message, state: FSMContext):
        await state.clear()
        await m.answer("Bekor qilindi.", reply_markup=menu(bot_rec(token), m.from_user.id))

    @user_r.message(CommandStart())
    async def start(m: Message, state: FSMContext):
        await state.clear()
        if not await allowed(m):
            return
        b = bot_rec(token)
        await ui.answer_fx(m, b["greeting"], "fire", reply_markup=menu(b, m.from_user.id))

    @user_r.message(F.text == "ℹ️ Yordam")
    async def help_(m: Message, state: FSMContext):
        await state.clear()
        await m.answer(
            "ℹ️ <b>Yordam</b>\n\n"
            "1️⃣ «📝 Referat yozish» tugmasini bosing\n"
            "2️⃣ Mavzuni yozing\n"
            "3️⃣ Hajm (bet) va tilni tanlang\n"
            "4️⃣ 1–3 daqiqada tayyor Word fayl keladi 📄\n\n"
            "⚠️ Matn sun'iy intellekt yordamida yoziladi. Faktlar va adabiyotlarni albatta tekshirib oling."
        )

    @user_r.message(F.text == "📊 Limitim")
    async def my_limit(m: Message, state: FSMContext):
        await state.clear()
        b = bot_rec(token)
        lf = left(b, m.from_user.id)
        if lf is None:
            await m.answer("♾ Sizda cheksiz limit (VIP).")
        else:
            lim = int(b.get("daily_limit", 3))
            await m.answer(f"📊 Bugungi limit: <b>{lim - lf}/{lim}</b> ishlatilgan. Qolgan: <b>{lf}</b>")

    @user_r.message(F.text == "📝 Referat yozish")
    async def new(m: Message, state: FSMContext):
        await state.clear()
        if not await allowed(m):
            return
        b = bot_rec(token)
        if m.from_user.id in busy:
            return await m.answer("⏳ Oldingi referatingiz hali yozilmoqda. Biroz kuting.")
        lf = left(b, m.from_user.id)
        if lf == 0:
            return await m.answer(
                f"😔 Bugungi bepul limit tugadi ({b.get('daily_limit', 3)} ta). Ertaga qayta urinib ko'ring yoki VIP oling."
            )
        await state.set_state(R.topic)
        await m.answer("✍️ <b>Referat mavzusini yuboring.</b>\n\nMasalan: <i>Global isish va uning oqibatlari</i>\n\nBekor: /cancel")

    @user_r.message(R.topic, F.text)
    async def got_topic(m: Message, state: FSMContext):
        topic = m.text.strip()
        if not 3 <= len(topic) <= 200:
            return await m.answer("Mavzu 3 dan 200 belgigacha bo'lsin. Qayta yuboring.")
        await state.update_data(topic=topic)
        kb = InlineKeyboardBuilder()
        for n in PAGES:
            kb.button(text=f"📄 {n} bet", callback_data=f"rp:{n}")
        kb.adjust(2)
        await m.answer(f"📌 Mavzu: <b>{html.escape(topic)}</b>\n\nNecha betlik bo'lsin?", reply_markup=kb.as_markup())

    @user_r.callback_query(F.data.startswith("rp:"))
    async def got_pages(c: CallbackQuery, state: FSMContext):
        d = await state.get_data()
        if "topic" not in d:
            return await c.answer("Avval mavzuni yuboring.", show_alert=True)
        pages = int(c.data[3:])
        if pages not in PAGES:
            return await c.answer()
        await state.update_data(pages=pages)
        kb = InlineKeyboardBuilder()
        for code, loc in L10N.items():
            kb.button(text=loc["label"], callback_data=f"rl:{code}")
        kb.adjust(1)
        await c.message.edit_text(f"📄 Hajm: <b>{pages} bet</b>\n\nQaysi tilda yozilsin?", reply_markup=kb.as_markup())
        await c.answer()

    @user_r.callback_query(F.data.startswith("rl:"))
    async def got_lang(c: CallbackQuery, state: FSMContext):
        d = await state.get_data()
        code = c.data[3:]
        if "topic" not in d or "pages" not in d or code not in L10N:
            return await c.answer("Qaytadan boshlang: «📝 Referat yozish»", show_alert=True)
        uid = c.from_user.id
        b = bot_rec(token)
        if uid in busy:
            return await c.answer("Oldingi referat hali yozilmoqda.", show_alert=True)
        if left(b, uid) == 0:
            return await c.answer("Bugungi limit tugagan.", show_alert=True)
        await state.clear()
        busy.add(uid)
        bump(b, uid, +1)
        msg = await c.message.edit_text("⏳ Boshlanmoqda...")
        await c.answer()
        task = asyncio.create_task(job(c.bot, c.message.chat.id, uid, msg, d["topic"], d["pages"], code))
        jobs.add(task)
        task.add_done_callback(jobs.discard)

    async def job(bot, chat_id: int, uid: int, msg, topic: str, pages: int, lang: str):
        b = bot_rec(token)
        loc = L10N[lang]
        state = {"done": 0, "total": 3, "phase": "Reja tuzilmoqda"}
        ticking = True

        async def ticker():
            i = 0
            while ticking:
                frame = ui.CLOCK[i % len(ui.CLOCK)]
                try:
                    await msg.edit_text(
                        f"{frame} <b>Referat yozilmoqda...</b>\n\n"
                        f"📌 {html.escape(topic)}\n"
                        f"{ui.bar(state['done'], state['total'])} {state['done']}/{state['total']}\n"
                        f"<i>{state['phase']}</i>"
                    )
                except Exception:
                    pass
                i += 1
                await asyncio.sleep(3)

        tick = asyncio.create_task(ticker())
        try:
            key = b.get("gemini_key") or os.environ.get("GEMINI_API_KEY")
            if not key:
                raise RuntimeError("Gemini kaliti kiritilmagan")
            from google import genai

            client = genai.Client(api_key=key)

            # 1) reja
            plan_prompt = (
                f"You are an experienced academic writer. Language: {loc['name']}.\nTopic: {topic}\n"
                f"Write ONLY the list of section titles for a {pages}-page academic essay (referat): "
                f"between 5 and 8 titles, one per line, no numbering, no markdown, no extra text. "
                f"The first title must be \"{loc['intro']}\" and the last one \"{loc['outro']}\"."
            )
            titles = parse_titles(clean(await ask(client, plan_prompt)), topic, loc)
            outline = "; ".join(titles)
            state.update(total=len(titles) + 2, done=1, phase="Bo'limlar yozilmoqda")

            # 2) bo'limlar (parallel)
            total_words = max(300, (pages - 2) * WORDS_PER_PAGE)
            per = max(150, total_words // len(titles))
            sem = asyncio.Semaphore(PARALLEL)

            async def write(title: str) -> str:
                async with sem:
                    prompt = (
                        f"You are an experienced academic writer. Write in {loc['name']}.\n"
                        f"Essay topic: {topic}\nFull outline: {outline}\n\n"
                        f"Now write ONLY the section \"{title}\" (about {per} words). Formal academic style, "
                        f"coherent paragraphs separated by blank lines. No markdown, no headings, no bullet lists, "
                        f"do not repeat the section title. Do not invent statistics, quotes or exact dates; "
                        f"rely only on well-established facts."
                    )
                    text = clean(await ask(client, prompt))
                    state["done"] += 1
                    return text

            bodies = await asyncio.gather(*[write(t) for t in titles])

            # 3) adabiyotlar
            state["phase"] = "Adabiyotlar ro'yxati"
            refs_prompt = (
                f"List 6-8 real, well-known textbooks, encyclopedias or official websites suitable for the topic "
                f"\"{topic}\". Language: {loc['name']}. One item per line, numbered like \"1.\". "
                f"Do not invent page numbers or URLs; prefer general, reliable sources."
            )
            refs = clean(await ask(client, refs_prompt))
            state.update(done=state["total"] - 1, phase="Word fayl tayyorlanmoqda")

            # 4) fayl
            try:
                data = build_docx(topic, loc, titles, list(bodies), refs)
                ext = "docx"
            except Exception:
                log.exception("docx yaratilmadi, matn fayl yuboriladi")
                data = build_text(topic, loc, titles, list(bodies), refs)
                ext = "txt"
            slug = re.sub(r"[^\w\-]+", "_", topic, flags=re.UNICODE).strip("_")[:40] or "referat"
            ticking = False
            tick.cancel()
            try:
                await msg.edit_text(f"✅ <b>Tayyor!</b>\n{ui.bar(1, 1)} 100%")
            except Exception:
                pass
            words = sum(len(x.split()) for x in bodies)
            await bot.send_document(
                chat_id,
                BufferedInputFile(data, filename=f"{slug}.{ext}"),
                caption=(
                    f"📝 <b>{html.escape(topic)}</b>\n📄 Taxminan {max(1, words // WORDS_PER_PAGE)} bet · {words} so'z\n\n"
                    "⚠️ Matn sun'iy intellekt yordamida yozilgan. Faktlar va adabiyotlarni tekshirib oling."
                ),
            )
            b["generated"] = b.get("generated", 0) + 1
            db.touch()
        except Exception as e:
            log.exception("Referat yozilmadi")
            bump(b, uid, -1)  # limit qaytariladi
            ticking = False
            tick.cancel()
            reason = "Gemini kaliti sozlanmagan. Bot egasiga xabar bering." if "kalit" in str(e) else \
                "Xizmat band yoki xatolik yuz berdi. Birozdan keyin qayta urinib ko'ring (limit qaytarildi)."
            try:
                await msg.edit_text(f"❌ {reason}")
            except Exception:
                pass
        finally:
            ticking = False
            busy.discard(uid)

    dp.include_router(admin_r)
    dp.include_router(user_r)
    return dp
