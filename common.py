"""Kino va anime botlar uchun umumiy qismlar: obuna, adminlar, rassilka, kanallar."""
import asyncio
import time

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

import db


class C(StatesGroup):
    cast = State()
    channel = State()
    admin = State()
    greet = State()


def bot_rec(token: str) -> dict:
    return db.data["bots"][token]


def is_admin(b: dict, uid: int) -> bool:
    return uid == b["owner"] or uid in b["admins"]


def vip_until(b: dict, uid: int) -> float:
    """VIP tugash vaqti (0 = VIP yo'q yoki muddati tugagan)."""
    try:
        exp = float(b.get("vip_users", {}).get(str(uid), 0) or 0)
    except (TypeError, ValueError):
        return 0
    return exp if exp > time.time() else 0


def is_vip(b: dict, uid: int) -> bool:
    return vip_until(b, uid) > 0


def register(b: dict, uid: int):
    if uid not in b["users"]:
        b["users"].append(uid)
        db.touch()


def rows_of(buttons: list, n: int) -> list:
    return [buttons[i:i + n] for i in range(0, len(buttons), n)]


def common_buttons(kb: InlineKeyboardBuilder):
    kb.button(text="📊 Statistika", callback_data="adm:stats")
    kb.button(text="📣 Xabar yuborish", callback_data="adm:cast")
    kb.button(text="📢 Majburiy obuna", callback_data="adm:ch")
    kb.button(text="👤 Adminlar", callback_data="adm:adm")
    kb.button(text="👋 Salomlashuv matni", callback_data="adm:greet")


def back_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Orqaga", callback_data="adm:home")
    return kb.as_markup()


# ---------- Majburiy obuna ----------
async def missing_channels(bot, b: dict, uid: int) -> list:
    miss = []
    for ch in b["channels"]:
        try:
            m = await bot.get_chat_member(ch["chat"], uid)
            if m.status in ("left", "kicked"):
                miss.append(ch)
        except Exception:
            pass  # bot kanalda admin bo'lmasa, foydalanuvchini to'smaymiz
    return miss


def sub_markup(miss: list):
    kb = InlineKeyboardBuilder()
    for ch in miss:
        kb.button(text=f"📢 {ch['chat']}", url=ch["link"])
    kb.button(text="✅ Tekshirish", callback_data="check_sub")
    kb.adjust(1)
    return kb.as_markup()


async def gate(bot, b: dict, uid: int, target: Message) -> bool:
    """True: davom etish mumkin. False: obuna talab qilindi."""
    if is_admin(b, uid) or is_vip(b, uid):  # VIP majburiy obunadan ozod
        return True
    miss = await missing_channels(bot, b, uid)
    if not miss:
        return True
    await target.answer("❗️ Botdan foydalanish uchun avval kanallarga obuna bo'ling:", reply_markup=sub_markup(miss))
    return False


def add_user(r: Router, token: str, menu):
    @r.message(Command("vip"))
    async def vip_status(m: Message):
        exp = vip_until(bot_rec(token), m.from_user.id)
        if exp:
            await m.answer(f"💎 Sizda VIP bor: <b>{db.date(exp)}</b> gacha.\nMajburiy obunasiz foydalanasiz.")
        else:
            await m.answer("💎 Sizda VIP yo'q. VIP olish uchun bot egasiga murojaat qiling.")

    @r.callback_query(F.data == "check_sub")
    async def check_sub(c: CallbackQuery):
        b = bot_rec(token)
        if await missing_channels(c.bot, b, c.from_user.id):
            return await c.answer("❗️ Hali hamma kanalga obuna bo'lmadingiz", show_alert=True)
        try:
            await c.message.delete()
        except Exception:
            pass
        await c.message.answer(b["greeting"], reply_markup=menu(b, c.from_user.id))
        await c.answer()


# ---------- Admin: umumiy funksiyalar ----------
def add_admin(r: Router, token: str, panel):
    """panel(b) -> (matn, klaviatura). Bosh admin menyusini turga qarab beradi."""

    @r.message(Command("cancel"))
    async def cancel(m: Message, state: FSMContext):
        await state.clear()
        await m.answer("Bekor qilindi. /admin")

    @r.message(Command("admin"))
    @r.message(F.text == "⚙️ Admin panel")
    async def open_panel(m: Message, state: FSMContext):
        await state.clear()
        text, kb = panel(bot_rec(token))
        await m.answer(text, reply_markup=kb)

    @r.callback_query(F.data == "adm:home")
    async def home(c: CallbackQuery, state: FSMContext):
        await state.clear()
        text, kb = panel(bot_rec(token))
        await c.message.edit_text(text, reply_markup=kb)
        await c.answer()

    # --- statistika ---
    @r.callback_query(F.data == "adm:stats")
    async def stats(c: CallbackQuery):
        b = bot_rec(token)
        if b["type"] == "kino":
            items = f"🎬 Kinolar: {len(b['movies'])}"
        else:
            eps = sum(len(a["episodes"]) for a in b["animes"].values())
            items = f"🎌 Animelar: {len(b['animes'])}\n🎞 Qismlar: {eps}"
        text = (
            "📊 <b>Statistika</b>\n\n"
            f"👥 Foydalanuvchilar: {len(b['users'])}\n"
            f"💎 VIP: {sum(1 for u in b.get('vip_users', {}) if vip_until(b, int(u)))}\n"
            f"{items}\n"
            f"📢 Kanallar: {len(b['channels'])}\n"
            f"👤 Adminlar: {len(b['admins']) + 1}\n"
            f"📅 Obuna: {db.date(b['expires'])} gacha"
        )
        await c.message.edit_text(text, reply_markup=back_kb())
        await c.answer()

    # --- rassilka ---
    @r.callback_query(F.data == "adm:cast")
    async def cast(c: CallbackQuery, state: FSMContext):
        await state.set_state(C.cast)
        await c.message.answer("📣 Yuboriladigan xabarni yuboring (matn, rasm yoki video).\nBekor: /cancel")
        await c.answer()

    @r.message(C.cast)
    async def cast_do(m: Message, state: FSMContext):
        await state.clear()
        b = bot_rec(token)
        note = await m.answer("⏳ Yuborilmoqda...")
        ok = 0
        for uid in list(b["users"]):
            try:
                await m.copy_to(uid)
                ok += 1
            except Exception:
                pass
            await asyncio.sleep(0.05)
        await note.edit_text(f"📣 Yuborildi: {ok}/{len(b['users'])}")

    # --- salomlashuv ---
    @r.callback_query(F.data == "adm:greet")
    async def greet(c: CallbackQuery, state: FSMContext):
        await state.set_state(C.greet)
        await c.message.answer("👋 Yangi salomlashuv (/start) matnini yuboring.\nBekor: /cancel")
        await c.answer()

    @r.message(C.greet, F.text)
    async def greet_do(m: Message, state: FSMContext):
        bot_rec(token)["greeting"] = m.html_text
        db.save()
        await state.clear()
        await m.answer("✅ Saqlandi.")

    # --- majburiy obuna kanallari ---
    def channels_view(b: dict):
        kb = InlineKeyboardBuilder()
        for i, ch in enumerate(b["channels"]):
            kb.button(text=f"🗑 {ch['chat']}", callback_data=f"ch:del:{i}")
        kb.button(text="➕ Kanal qo'shish", callback_data="ch:add")
        kb.button(text="⬅️ Orqaga", callback_data="adm:home")
        kb.adjust(1)
        head = "📢 <b>Majburiy obuna</b>\n\n"
        head += "Kanalni bosing: o'chirish." if b["channels"] else "Hozircha kanal yo'q."
        return head, kb.as_markup()

    @r.callback_query(F.data == "adm:ch")
    async def ch_view(c: CallbackQuery):
        text, kb = channels_view(bot_rec(token))
        await c.message.edit_text(text, reply_markup=kb)
        await c.answer()

    @r.callback_query(F.data == "ch:add")
    async def ch_add(c: CallbackQuery, state: FSMContext):
        await state.set_state(C.channel)
        await c.message.answer(
            "Kanal username'ini yuboring (masalan @kanal).\n"
            "⚠️ Avval botni o'sha kanalga <b>admin</b> qiling.\nBekor: /cancel"
        )
        await c.answer()

    @r.message(C.channel, F.text)
    async def ch_save(m: Message, state: FSMContext):
        name = m.text.strip()
        if not name.startswith("@"):
            return await m.answer("❌ @username ko'rinishida yuboring.")
        try:
            chat = await m.bot.get_chat(name)
            me = await m.bot.get_me()
            mem = await m.bot.get_chat_member(chat.id, me.id)
        except Exception:
            return await m.answer("❌ Kanal topilmadi yoki bot u yerda yo'q.")
        if mem.status not in ("administrator", "creator"):
            return await m.answer("❌ Bot bu kanalda admin emas. Avval admin qiling.")
        b = bot_rec(token)
        b["channels"].append({"chat": name, "link": f"https://t.me/{name.lstrip('@')}"})
        db.save()
        await state.clear()
        text, kb = channels_view(b)
        await m.answer("✅ Kanal qo'shildi.\n\n" + text, reply_markup=kb)

    @r.callback_query(F.data.startswith("ch:del:"))
    async def ch_del(c: CallbackQuery):
        b = bot_rec(token)
        i = int(c.data.split(":")[2])
        if 0 <= i < len(b["channels"]):
            b["channels"].pop(i)
            db.save()
        text, kb = channels_view(b)
        await c.message.edit_text(text, reply_markup=kb)
        await c.answer("O'chirildi")

    # --- adminlar ---
    def admins_view(b: dict):
        kb = InlineKeyboardBuilder()
        for i, uid in enumerate(b["admins"]):
            kb.button(text=f"🗑 {uid}", callback_data=f"ad:del:{i}")
        kb.button(text="➕ Admin qo'shish", callback_data="ad:add")
        kb.button(text="⬅️ Orqaga", callback_data="adm:home")
        kb.adjust(1)
        head = f"👤 <b>Adminlar</b>\n\n👑 Egasi: <code>{b['owner']}</code>\n"
        head += "Qo'shimcha adminni bosing: o'chirish." if b["admins"] else "Qo'shimcha admin yo'q."
        return head, kb.as_markup()

    @r.callback_query(F.data == "adm:adm")
    async def ad_view(c: CallbackQuery):
        text, kb = admins_view(bot_rec(token))
        await c.message.edit_text(text, reply_markup=kb)
        await c.answer()

    @r.callback_query(F.data == "ad:add")
    async def ad_add(c: CallbackQuery, state: FSMContext):
        await state.set_state(C.admin)
        await c.message.answer("Yangi adminning Telegram ID raqamini yuboring (ID: @userinfobot orqali).\nBekor: /cancel")
        await c.answer()

    @r.message(C.admin, F.text.regexp(r"^\d+$"))
    async def ad_save(m: Message, state: FSMContext):
        b = bot_rec(token)
        uid = int(m.text)
        if uid != b["owner"] and uid not in b["admins"]:
            b["admins"].append(uid)
            db.save()
        await state.clear()
        text, kb = admins_view(b)
        await m.answer("✅ Qo'shildi.\n\n" + text, reply_markup=kb)

    @r.callback_query(F.data.startswith("ad:del:"))
    async def ad_del(c: CallbackQuery):
        b = bot_rec(token)
        i = int(c.data.split(":")[2])
        if 0 <= i < len(b["admins"]):
            b["admins"].pop(i)
            db.save()
        text, kb = admins_view(b)
        await c.message.edit_text(text, reply_markup=kb)
        await c.answer("O'chirildi")
