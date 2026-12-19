"""KINO BOT shabloni: kod yoki nom bilan kino topish, top ro'yxat, majburiy obuna, admin panel."""
import html

from aiogram import Dispatcher, F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import common
import db
from common import bot_rec, is_admin


class K(StatesGroup):
    video = State()
    title = State()
    delcode = State()


def menu(b: dict, uid: int):
    rows = [[KeyboardButton(text="🔍 Qidirish"), KeyboardButton(text="🔥 Top kinolar")]]
    if is_admin(b, uid):
        rows.append([KeyboardButton(text="⚙️ Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def panel(b: dict):
    text = (
        "⚙️ <b>Kino bot boshqaruvi</b>\n\n"
        f"🎬 Kinolar: {len(b['movies'])}\n"
        f"👥 Foydalanuvchilar: {len(b['users'])}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Kino qo'shish", callback_data="k:add")
    kb.button(text="🗑 Kino o'chirish", callback_data="k:del")
    common.common_buttons(kb)
    kb.adjust(2)
    return text, kb.as_markup()


def caption(b: dict, code: str) -> str:
    mv = b["movies"][code]
    return (
        f"🎬 <b>{html.escape(mv['title'])}</b>\n\n"
        f"🔢 Kod: <code>{code}</code>\n"
        f"👁 Ko'rishlar: {mv['views']}\n\n"
        f"@{b['username']}"
    )


async def send_movie(bot, chat_id: int, b: dict, code: str):
    mv = b["movies"][code]
    mv["views"] += 1
    db.touch()
    send = bot.send_document if mv["kind"] == "document" else bot.send_video
    await send(chat_id, mv["file_id"], caption=caption(b, code))


def build(token: str) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())

    # ----- Admin -----
    admin_r = Router()
    only_admin = lambda e: bool(e.from_user) and is_admin(bot_rec(token), e.from_user.id)  # noqa: E731
    admin_r.message.filter(only_admin)
    admin_r.callback_query.filter(only_admin)
    common.add_admin(admin_r, token, panel)

    @admin_r.callback_query(F.data == "k:add")
    async def add(c: CallbackQuery, state: FSMContext):
        await state.set_state(K.video)
        await c.message.answer("🎬 Kinoni yuboring (video yoki fayl).\nBekor: /cancel")
        await c.answer()

    @admin_r.message(K.video, F.video | F.document)
    async def got_video(m: Message, state: FSMContext):
        if m.video:
            fid, kind = m.video.file_id, "video"
        else:
            fid, kind = m.document.file_id, "document"
        await state.update_data(fid=fid, kind=kind)
        await state.set_state(K.title)
        await m.answer("📝 Kino nomini yozing:")

    @admin_r.message(K.title, F.text)
    async def got_title(m: Message, state: FSMContext):
        b = bot_rec(token)
        d = await state.get_data()
        code = str(b["next_code"])
        b["next_code"] += 1
        b["movies"][code] = {"title": m.text.strip(), "file_id": d["fid"], "kind": d["kind"], "views": 0}
        db.save()
        await state.clear()
        await m.answer(f"✅ Qo'shildi!\n🔢 Kod: <code>{code}</code>\n\nYana qo'shish: ⚙️ Admin panel → ➕ Kino qo'shish")

    @admin_r.callback_query(F.data == "k:del")
    async def delete(c: CallbackQuery, state: FSMContext):
        await state.set_state(K.delcode)
        await c.message.answer("🗑 O'chiriladigan kino kodini yuboring.\nBekor: /cancel")
        await c.answer()

    @admin_r.message(K.delcode, F.text)
    async def delete_do(m: Message, state: FSMContext):
        b = bot_rec(token)
        if b["movies"].pop(m.text.strip(), None):
            db.save()
            await state.clear()
            await m.answer("🗑 O'chirildi.")
        else:
            await m.answer("Bunday kod yo'q. Qayta yuboring yoki /cancel")

    # ----- Foydalanuvchi -----
    user_r = Router()
    common.add_user(user_r, token, menu)

    @user_r.message(CommandStart())
    async def start(m: Message):
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        if not await common.gate(m.bot, b, m.from_user.id, m):
            return
        await m.answer(b["greeting"], reply_markup=menu(b, m.from_user.id))

    @user_r.message(F.text == "🔍 Qidirish")
    async def ask(m: Message):
        await m.answer("🔎 Kino <b>kodini</b> yoki <b>nomini</b> yuboring:")

    @user_r.message(F.text == "🔥 Top kinolar")
    async def top(m: Message):
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        if not await common.gate(m.bot, b, m.from_user.id, m):
            return
        best = sorted(b["movies"].items(), key=lambda kv: kv[1]["views"], reverse=True)[:10]
        if not best:
            return await m.answer("Hozircha kinolar yo'q.")
        kb = InlineKeyboardBuilder()
        for code, mv in best:
            kb.button(text=f"🎬 {mv['title'][:40]} · {mv['views']}👁", callback_data=f"mv:{code}")
        kb.adjust(1)
        await m.answer("🔥 <b>Top kinolar</b>", reply_markup=kb.as_markup())

    @user_r.message(F.text.regexp(r"^\d+$"))
    async def by_code(m: Message):
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        if not await common.gate(m.bot, b, m.from_user.id, m):
            return
        if m.text in b["movies"]:
            await send_movie(m.bot, m.chat.id, b, m.text)
        else:
            await m.answer("❌ Bunday kodli kino topilmadi.")

    @user_r.callback_query(F.data.startswith("mv:"))
    async def mv_cb(c: CallbackQuery):
        b = bot_rec(token)
        if not await common.gate(c.bot, b, c.from_user.id, c.message):
            return await c.answer()
        code = c.data[3:]
        if code in b["movies"]:
            await send_movie(c.bot, c.from_user.id, b, code)
        await c.answer()

    @user_r.message(F.text & ~F.text.startswith("/"))
    async def search(m: Message):
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        if not await common.gate(m.bot, b, m.from_user.id, m):
            return
        q = m.text.lower().strip()
        found = [(c, mv) for c, mv in b["movies"].items() if q in mv["title"].lower()][:10]
        if not found:
            return await m.answer("😔 Hech narsa topilmadi. Boshqa nom yoki kod bilan urinib ko'ring.")
        kb = InlineKeyboardBuilder()
        for code, mv in found:
            kb.button(text=f"🎬 {mv['title'][:40]}", callback_data=f"mv:{code}")
        kb.adjust(1)
        await m.answer("🔎 <b>Natijalar:</b>", reply_markup=kb.as_markup())

    dp.include_router(admin_r)
    dp.include_router(user_r)
    return dp
