"""ANIME BOT shabloni: poster, tavsif, qismlar, keyingi/oldingi qism, majburiy obuna, admin panel."""
import html

from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

import common
import db
from common import bot_rec, is_admin, rows_of

PER_PAGE = 20  # bir sahifada qismlar soni


class A(StatesGroup):
    title = State()
    poster = State()
    desc = State()
    epcode = State()
    episodes = State()
    delcode = State()


def menu(b: dict, uid: int):
    rows = [
        [KeyboardButton(text="🔍 Qidirish"), KeyboardButton(text="🔥 Top animelar")],
        [KeyboardButton(text="📚 Barcha animelar")],
    ]
    if is_admin(b, uid):
        rows.append([KeyboardButton(text="⚙️ Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def panel(b: dict):
    eps = sum(len(a["episodes"]) for a in b["animes"].values())
    text = (
        "⚙️ <b>Anime bot boshqaruvi</b>\n\n"
        f"🎌 Animelar: {len(b['animes'])}\n"
        f"🎞 Qismlar: {eps}\n"
        f"👥 Foydalanuvchilar: {len(b['users'])}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Anime qo'shish", callback_data="a:add")
    kb.button(text="🎞 Qism qo'shish", callback_data="a:ep")
    kb.button(text="🗑 Anime o'chirish", callback_data="a:del")
    common.common_buttons(kb)
    kb.adjust(2)
    return text, kb.as_markup()


def card_text(code: str, a: dict) -> str:
    text = f"🎌 <b>{html.escape(a['title'])}</b>\n\n"
    if a["desc"]:
        text += f"{html.escape(a['desc'])}\n\n"
    text += f"🔢 Kod: <code>{code}</code>\n🎞 Qismlar: {len(a['episodes'])}\n👁 Ko'rishlar: {a['views']}"
    return text


def ep_markup(code: str, total: int, page: int = 0) -> InlineKeyboardMarkup:
    start, end = page * PER_PAGE, min(total, page * PER_PAGE + PER_PAGE)
    buttons = [InlineKeyboardButton(text=str(i + 1), callback_data=f"ep:{code}:{i}") for i in range(start, end)]
    rows = rows_of(buttons, 5)
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"epp:{code}:{page - 1}"))
    if end < total:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"epp:{code}:{page + 1}"))
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def all_markup(b: dict, page: int) -> InlineKeyboardMarkup:
    items = sorted(b["animes"].items(), key=lambda kv: int(kv[0]))
    chunk = items[page * 10: page * 10 + 10]
    rows = [[InlineKeyboardButton(text=f"🎌 {a['title'][:40]}", callback_data=f"an:{code}")] for code, a in chunk]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"all:{page - 1}"))
    if (page + 1) * 10 < len(items):
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"all:{page + 1}"))
    if nav:
        rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show(bot, chat_id: int, b: dict, code: str):
    a = b["animes"][code]
    a["views"] += 1
    db.touch()
    kb = ep_markup(code, len(a["episodes"]))
    if a.get("poster"):
        await bot.send_photo(chat_id, a["poster"], caption=card_text(code, a), reply_markup=kb)
    else:
        await bot.send_message(chat_id, card_text(code, a), reply_markup=kb)


def build(token: str) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())

    # ----- Admin -----
    admin_r = Router()
    only_admin = lambda e: bool(e.from_user) and is_admin(bot_rec(token), e.from_user.id)  # noqa: E731
    admin_r.message.filter(only_admin)
    admin_r.callback_query.filter(only_admin)
    common.add_admin(admin_r, token, panel)

    @admin_r.callback_query(F.data == "a:add")
    async def add(c: CallbackQuery, state: FSMContext):
        await state.set_state(A.title)
        await c.message.answer("📝 Anime nomini yozing:\nBekor: /cancel")
        await c.answer()

    @admin_r.message(A.title, F.text)
    async def got_title(m: Message, state: FSMContext):
        await state.update_data(title=m.text.strip())
        await state.set_state(A.poster)
        await m.answer("🖼 Poster rasmini yuboring.\nO'tkazib yuborish: /skip")

    async def ask_desc(m: Message, state: FSMContext, poster):
        await state.update_data(poster=poster)
        await state.set_state(A.desc)
        await m.answer("📄 Qisqa tavsif yozing.\nO'tkazib yuborish: /skip")

    @admin_r.message(A.poster, F.photo)
    async def got_poster(m: Message, state: FSMContext):
        await ask_desc(m, state, m.photo[-1].file_id)

    @admin_r.message(A.poster, Command("skip"))
    async def skip_poster(m: Message, state: FSMContext):
        await ask_desc(m, state, None)

    async def create(m: Message, state: FSMContext, desc: str):
        b = bot_rec(token)
        d = await state.get_data()
        code = str(b["next_code"])
        b["next_code"] += 1
        b["animes"][code] = {
            "title": d["title"],
            "poster": d.get("poster"),
            "desc": desc[:600],
            "episodes": [],
            "views": 0,
        }
        db.save()
        await state.set_state(A.episodes)
        await state.update_data(code=code)
        await m.answer(
            f"✅ Anime qo'shildi! Kod: <code>{code}</code>\n\n"
            "🎞 Endi qismlarni ketma-ket yuboring (1-qism, 2-qism, ...).\n"
            "Tugatgach: /done"
        )

    @admin_r.message(A.desc, Command("skip"))
    async def skip_desc(m: Message, state: FSMContext):
        await create(m, state, "")

    @admin_r.message(A.desc, F.text)
    async def got_desc(m: Message, state: FSMContext):
        await create(m, state, m.text.strip())

    @admin_r.callback_query(F.data == "a:ep")
    async def add_ep(c: CallbackQuery, state: FSMContext):
        await state.set_state(A.epcode)
        await c.message.answer("🎞 Qism qo'shiladigan anime kodini yuboring.\nBekor: /cancel")
        await c.answer()

    @admin_r.message(A.epcode, F.text)
    async def got_epcode(m: Message, state: FSMContext):
        b = bot_rec(token)
        code = m.text.strip()
        if code not in b["animes"]:
            return await m.answer("Bunday kod yo'q. Qayta yuboring yoki /cancel")
        await state.set_state(A.episodes)
        await state.update_data(code=code)
        a = b["animes"][code]
        await m.answer(
            f"🎌 <b>{html.escape(a['title'])}</b>: hozir {len(a['episodes'])} qism bor.\n"
            "Yangi qismlarni ketma-ket yuboring. Tugatgach: /done"
        )

    @admin_r.message(A.episodes, Command("done"))
    async def done(m: Message, state: FSMContext):
        d = await state.get_data()
        n = len(bot_rec(token)["animes"][d["code"]]["episodes"])
        await state.clear()
        await m.answer(f"✅ Tayyor! Jami {n} qism.")

    @admin_r.message(A.episodes, F.video | F.document)
    async def got_episode(m: Message, state: FSMContext):
        b = bot_rec(token)
        d = await state.get_data()
        a = b["animes"].get(d["code"])
        if not a:
            await state.clear()
            return await m.answer("Anime topilmadi.")
        if m.video:
            a["episodes"].append({"file_id": m.video.file_id, "kind": "video"})
        else:
            a["episodes"].append({"file_id": m.document.file_id, "kind": "document"})
        db.save()
        await m.answer(f"✅ {len(a['episodes'])}-qism qo'shildi. Yana yuboring yoki /done")

    @admin_r.callback_query(F.data == "a:del")
    async def delete(c: CallbackQuery, state: FSMContext):
        await state.set_state(A.delcode)
        await c.message.answer("🗑 O'chiriladigan anime kodini yuboring.\nBekor: /cancel")
        await c.answer()

    @admin_r.message(A.delcode, F.text)
    async def delete_do(m: Message, state: FSMContext):
        b = bot_rec(token)
        if b["animes"].pop(m.text.strip(), None):
            db.save()
            await state.clear()
            await m.answer("🗑 O'chirildi.")
        else:
            await m.answer("Bunday kod yo'q. Qayta yuboring yoki /cancel")

    # ----- Foydalanuvchi -----
    user_r = Router()
    common.add_user(user_r, token, menu)

    async def allowed(m: Message) -> bool:
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        return await common.gate(m.bot, b, m.from_user.id, m)

    @user_r.message(CommandStart())
    async def start(m: Message):
        if not await allowed(m):
            return
        b = bot_rec(token)
        await m.answer(b["greeting"], reply_markup=menu(b, m.from_user.id))

    @user_r.message(F.text == "🔍 Qidirish")
    async def ask(m: Message):
        await m.answer("🔎 Anime <b>kodini</b> yoki <b>nomini</b> yuboring:")

    @user_r.message(F.text == "🔥 Top animelar")
    async def top(m: Message):
        if not await allowed(m):
            return
        b = bot_rec(token)
        best = sorted(b["animes"].items(), key=lambda kv: kv[1]["views"], reverse=True)[:10]
        if not best:
            return await m.answer("Hozircha animelar yo'q.")
        kb = InlineKeyboardBuilder()
        for code, a in best:
            kb.button(text=f"🎌 {a['title'][:40]} · {a['views']}👁", callback_data=f"an:{code}")
        kb.adjust(1)
        await m.answer("🔥 <b>Top animelar</b>", reply_markup=kb.as_markup())

    @user_r.message(F.text == "📚 Barcha animelar")
    async def all_list(m: Message):
        if not await allowed(m):
            return
        b = bot_rec(token)
        if not b["animes"]:
            return await m.answer("Hozircha animelar yo'q.")
        await m.answer("📚 <b>Barcha animelar</b>", reply_markup=all_markup(b, 0))

    @user_r.callback_query(F.data.startswith("all:"))
    async def all_page(c: CallbackQuery):
        b = bot_rec(token)
        await c.message.edit_reply_markup(reply_markup=all_markup(b, int(c.data[4:])))
        await c.answer()

    @user_r.message(F.text.regexp(r"^\d+$"))
    async def by_code(m: Message):
        if not await allowed(m):
            return
        b = bot_rec(token)
        if m.text in b["animes"]:
            await show(m.bot, m.chat.id, b, m.text)
        else:
            await m.answer("❌ Bunday kodli anime topilmadi.")

    @user_r.callback_query(F.data.startswith("an:"))
    async def an_cb(c: CallbackQuery):
        b = bot_rec(token)
        if not await common.gate(c.bot, b, c.from_user.id, c.message):
            return await c.answer()
        code = c.data[3:]
        if code in b["animes"]:
            await show(c.bot, c.from_user.id, b, code)
        await c.answer()

    @user_r.callback_query(F.data.startswith("epp:"))
    async def ep_page(c: CallbackQuery):
        _, code, page = c.data.split(":")
        a = bot_rec(token)["animes"].get(code)
        if a:
            await c.message.edit_reply_markup(reply_markup=ep_markup(code, len(a["episodes"]), int(page)))
        await c.answer()

    @user_r.callback_query(F.data.startswith("ep:"))
    async def ep_cb(c: CallbackQuery):
        b = bot_rec(token)
        if not await common.gate(c.bot, b, c.from_user.id, c.message):
            return await c.answer()
        _, code, i = c.data.split(":")
        i = int(i)
        a = b["animes"].get(code)
        if not a or not (0 <= i < len(a["episodes"])):
            return await c.answer("Qism topilmadi", show_alert=True)
        ep = a["episodes"][i]
        nav = []
        if i > 0:
            nav.append(InlineKeyboardButton(text="⏮ Oldingi", callback_data=f"ep:{code}:{i - 1}"))
        if i + 1 < len(a["episodes"]):
            nav.append(InlineKeyboardButton(text="Keyingi ⏭", callback_data=f"ep:{code}:{i + 1}"))
        kb = InlineKeyboardMarkup(inline_keyboard=[nav]) if nav else None
        send = c.bot.send_document if ep["kind"] == "document" else c.bot.send_video
        await send(
            c.from_user.id,
            ep["file_id"],
            caption=f"🎌 <b>{html.escape(a['title'])}</b>\n🎞 {i + 1}-qism",
            reply_markup=kb,
        )
        await c.answer()

    @user_r.message(F.text & ~F.text.startswith("/"))
    async def search(m: Message):
        if not await allowed(m):
            return
        b = bot_rec(token)
        q = m.text.lower().strip()
        found = [(c, a) for c, a in b["animes"].items() if q in a["title"].lower()][:10]
        if not found:
            return await m.answer("😔 Hech narsa topilmadi. Boshqa nom yoki kod bilan urinib ko'ring.")
        kb = InlineKeyboardBuilder()
        for code, a in found:
            kb.button(text=f"🎌 {a['title'][:40]}", callback_data=f"an:{code}")
        kb.adjust(1)
        await m.answer("🔎 <b>Natijalar:</b>", reply_markup=kb.as_markup())

    dp.include_router(admin_r)
    dp.include_router(user_r)
    return dp
