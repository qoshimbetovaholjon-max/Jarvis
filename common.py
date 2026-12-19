"""Kino/Anime botlari uchun umumiy admin, obuna va VIP funksiyalari."""
import time
from aiogram import F
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
import db

class VipState(StatesGroup):
    user_id = State()
    days = State()

def bot_rec(token: str) -> dict:
    b = db.data["bots"][token]
    b.setdefault("users", [])
    b.setdefault("admins", [])
    b.setdefault("channels", [])
    b.setdefault("vip_users", {})
    return b

def is_admin(b: dict, uid: int) -> bool:
    return uid == int(b.get("owner", 0)) or uid in [int(x) for x in b.get("admins", [])]

def rows_of(items, size=2):
    return [items[i:i+size] for i in range(0, len(items), size)]

def register(b: dict, uid: int):
    if uid not in b["users"]:
        b["users"].append(uid)
        db.save()

def vip_until(b: dict, uid: int) -> float:
    try:
        return float(b.get("vip_users", {}).get(str(uid), 0))
    except (TypeError, ValueError):
        return 0

def is_vip(b: dict, uid: int) -> bool:
    return vip_until(b, uid) > time.time()

def common_buttons(kb: InlineKeyboardBuilder):
    kb.button(text="💎 VIP berish", callback_data="common:vip")

def add_admin(router, token, panel):
    @router.message(Command("admin"))
    @router.message(F.text == "⚙️ Admin panel")
    async def open_panel(m):
        b = bot_rec(token)
        text, markup = panel(b)
        await m.answer(text, reply_markup=markup)

    @router.callback_query(F.data == "common:vip")
    async def vip_start(c, state):
        await state.set_state(VipState.user_id)
        await c.message.answer("💎 VIP bermoqchi bo‘lgan foydalanuvchining Telegram ID raqamini yuboring.\nBekor: /cancel")
        await c.answer()

    @router.message(VipState.user_id, F.text)
    async def vip_user(m, state):
        if not m.text.strip().isdigit():
            return await m.answer("ID faqat raqamlardan iborat bo‘lsin.")
        await state.update_data(vip_uid=int(m.text.strip()))
        await state.set_state(VipState.days)
        await m.answer("VIP necha kunga berilsin? Masalan: 30")

    @router.message(VipState.days, F.text)
    async def vip_days(m, state):
        if not m.text.strip().isdigit() or int(m.text.strip()) < 1:
            return await m.answer("Kun sonini 1 yoki undan katta butun son qilib yuboring.")
        d = await state.get_data(); uid = d["vip_uid"]; days = int(m.text.strip())
        b = bot_rec(token); b.setdefault("vip_users", {})
        expiry = max(vip_until(b, uid), time.time()) + days * db.DAY
        b["vip_users"][str(uid)] = expiry
        db.save(); await state.clear()
        await m.answer(f"✅ <code>{uid}</code> foydalanuvchiga VIP {days} kunga berildi.\nTugash sanasi: {db.date(expiry)}")
        try:
            await m.bot.send_message(uid, f"💎 Sizga VIP {days} kunga faollashtirildi!")
        except Exception:
            pass

    @router.message(Command("cancel"))
    async def cancel_vip(m, state):
        if await state.get_state() in (VipState.user_id.state, VipState.days.state):
            await state.clear(); await m.answer("Bekor qilindi.")


def add_user(router, token, menu):
    @router.callback_query(F.data == "common:check")
    async def check_subscription(c):
        b = bot_rec(token)
        ok = await gate(c.bot, b, c.from_user.id, c.message)
        await c.answer("✅ Obuna tasdiqlandi" if ok else "Avval barcha kanallarga obuna bo‘ling", show_alert=not ok)
        if ok:
            await c.message.answer(b.get("greeting", "Xush kelibsiz!"), reply_markup=menu(b, c.from_user.id))

    @router.message(F.text == "💎 VIP")
    async def vip_info(m):
        b = bot_rec(token); register(b, m.from_user.id)
        until = vip_until(b, m.from_user.id)
        if until > time.time():
            await m.answer(f"💎 <b>Siz VIP foydalanuvchisiz!</b>\n📅 Amal qilish muddati: {db.date(until)} gacha.\n\nVIP obuna tekshiruvini chetlab o'tish imkonini beradi.")
        else:
            await m.answer("💎 <b>VIP bo‘limi</b>\nHozir sizda faol VIP yo‘q. VIP olish uchun bot egasiga murojaat qiling.")

async def gate(bot, b, uid, message=None) -> bool:
    register(b, uid)
    if is_admin(b, uid) or is_vip(b, uid):
        return True
    channels = b.get("channels", [])
    missing = []
    for channel in channels:
        try:
            member = await bot.get_chat_member(channel, uid)
            if member.status not in ("creator", "administrator", "member") and not (member.status == "restricted" and member.is_member):
                missing.append(channel)
        except Exception:
            missing.append(channel)
    if not missing:
        return True
    kb = InlineKeyboardBuilder()
    for ch in missing:
        label = str(ch)
        if label.startswith("-"):
            label = "Kanalga o'tish"
        else:
            label = "📢 " + label.lstrip("@")
        username = str(ch).lstrip("@")
        if not str(ch).startswith("-"):
            kb.button(text=label, url=f"https://t.me/{username}")
    kb.button(text="✅ Tekshirish", callback_data="common:check")
    kb.adjust(1)
    text = "🔒 Botdan foydalanish uchun quyidagi kanal(lar)ga obuna bo‘ling, so‘ng tekshiring.\n\n💎 VIP foydalanuvchilar uchun obuna tekshiruvi talab qilinmaydi."
    if message:
        await message.answer(text, reply_markup=kb.as_markup())
    return False
