"""Kino/Anime botlari uchun umumiy admin, obuna va VIP funksiyalari."""
import time
from aiogram import F
from aiogram.filters import Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, KeyboardButton, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
import db

BOT_VERSION = "3.5V"
VERSION_LABEL = "✨ <b>Jarvis v3.5V</b>"

class VipState(StatesGroup):
    user_id = State()
    days = State()
class AdminState(StatesGroup):
    add_admin = State()
    add_channel = State()
    remove_channel = State()

def bot_rec(token: str) -> dict:
    b = db.data["bots"][token]
    b.setdefault("users", [])
    b.setdefault("admins", [])
    b.setdefault("channels", [])
    b.setdefault("vip_users", {})
    b.setdefault("movies", {})
    b.setdefault("animes", {})
    b.setdefault("vip_channels", [])
    b.setdefault("vip_tiers", {})
    b.setdefault("vip_payments", {})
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

def admin_keyboard():
    rows = [
        [KeyboardButton(text="📊 Statistika"), KeyboardButton(text="👥 Foydalanuvchilar")],
        [KeyboardButton(text="📢 Majburiy obuna"), KeyboardButton(text="➕ Admin qoʻshish")],
        [KeyboardButton(text="💎 VIP berish"), KeyboardButton(text="⬅️ Panelni yopish")],
    ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)

def common_buttons(kb: InlineKeyboardBuilder):
    # Inline panel ishlatiladigan eski versiyalar uchun saqlangan.
    kb.button(text="💎 VIP berish", callback_data="common:vip")

def add_admin(router, token, panel, keyboard_factory=None):
    get_admin_keyboard = keyboard_factory or admin_keyboard
    @router.message(Command("admin"))
    @router.message(F.text == "⚙️ Admin panel")
    async def open_panel(m):
        b = bot_rec(token)
        text, markup = panel(b)
        text = f"{text}\n\n{VERSION_LABEL}"
        await m.answer(text, reply_markup=markup)
        await m.answer("🛠 <b>Amallar paneli</b> · v3.5V", reply_markup=get_admin_keyboard())

    @router.message(F.text == "📊 Statistika")
    async def admin_stats(m):
        b = bot_rec(token)
        kind = b.get("type")
        content_key = "movies" if kind == "kino" else "animes" if kind == "anime" else None
        content = b.get(content_key, {}) if content_key else {}
        episodes = sum(len(x.get("episodes", [])) for x in content.values())
        label = "KINO" if kind == "kino" else "ANIME" if kind == "anime" else str(kind or "BOT").upper()
        extra = f"\n📚 Kontent: {len(content)}\n🎞 Qismlar: {episodes}" if content_key else ""
        await m.answer(
            f"📊 <b>{label} STATISTIKASI</b>\n\n"
            f"👥 Foydalanuvchilar: {len(b.get('users', []))}{extra}\n"
            f"💎 VIP: {sum(1 for v in b.get('vip_users', {}).values() if float(v or 0) > time.time())}",
            reply_markup=get_admin_keyboard())

    @router.message(F.text == "👥 Foydalanuvchilar")
    async def admin_users(m):
        users = bot_rec(token).get("users", [])
        if not users:
            return await m.answer("Hozircha foydalanuvchilar yoʻq.", reply_markup=get_admin_keyboard())
        lines = [f"{i+1}. <code>{uid}</code>" for i, uid in enumerate(users[-100:])]
        await m.answer("👥 <b>Oxirgi foydalanuvchilar</b>\n\n" + "\n".join(lines), reply_markup=get_admin_keyboard())

    @router.message(F.text == "📢 Majburiy obuna")
    async def channel_menu(m, state):
        b = bot_rec(token)
        channels = b.get("channels", [])
        current = "\n".join(str(x) for x in channels) or "Hozircha kanal ulanmagan."
        await state.set_state(AdminState.add_channel)
        await m.answer("📢 <b>Majburiy obuna kanallari</b>\n" + current +
                        "\n\nYangi kanal username yoki ID sini yuboring.\n"
                        "Oʻchirish uchun /delchannel, bekor qilish uchun /cancel.", reply_markup=get_admin_keyboard())

    @router.message(Command("addchannel"))
    async def channel_add_start(m, state):
        await state.set_state(AdminState.add_channel)
        await m.answer("Kanal username yoki ID sini yuboring. Masalan: @kanal yoki -1001234567890")

    @router.message(AdminState.add_channel, F.text)
    async def channel_add_save(m, state):
        channel = m.text.strip()
        if not (channel.startswith("@") or channel.startswith("-100")):
            return await m.answer("@username yoki -100... ID yuboring.")
        b = bot_rec(token)
        if channel not in b.setdefault("channels", []):
            b["channels"].append(channel); db.save()
        await state.clear()
        await m.answer(f"✅ Majburiy obuna kanali qoʻshildi: {channel}", reply_markup=get_admin_keyboard())

    @router.message(Command("delchannel"))
    async def channel_del_start(m, state):
        await state.set_state(AdminState.remove_channel)
        await m.answer("Oʻchiriladigan kanal username yoki ID sini yuboring:")

    @router.message(AdminState.remove_channel, F.text)
    async def channel_del_save(m, state):
        b = bot_rec(token); channel = m.text.strip()
        if channel not in b.setdefault("channels", []):
            return await m.answer("Bu kanal roʻyxatda yoʻq.")
        b["channels"].remove(channel); db.save(); await state.clear()
        await m.answer(f"🗑 Kanal olib tashlandi: {channel}", reply_markup=get_admin_keyboard())

    @router.message(F.text == "➕ Admin qoʻshish")
    async def admin_add_start(m, state):
        await state.set_state(AdminState.add_admin)
        await m.answer("Qoʻshiladigan adminning Telegram ID sini yuboring:")

    @router.message(AdminState.add_admin, F.text)
    async def admin_add_save(m, state):
        if not m.text.strip().isdigit():
            return await m.answer("ID faqat raqam boʻlsin.")
        b = bot_rec(token); uid = int(m.text.strip())
        if uid == int(b.get("owner", 0)):
            await state.clear(); return await m.answer("Bot egasi allaqachon admin.")
        admins = [int(x) for x in b.setdefault("admins", [])]
        if uid not in admins: admins.append(uid)
        b["admins"] = admins; db.save(); await state.clear()
        await m.answer(f"✅ <code>{uid}</code> admin qilib qoʻshildi.", reply_markup=get_admin_keyboard())

    @router.message(F.text == "💎 VIP berish")
    async def vip_keyboard_start(m, state):
        await state.set_state(VipState.user_id)
        await m.answer("VIP beriladigan foydalanuvchi Telegram ID sini yuboring:")

    @router.message(F.text == "⬅️ Panelni yopish")
    async def close_panel(m):
        from aiogram.types import ReplyKeyboardRemove
        await m.answer("Admin panel yopildi.", reply_markup=ReplyKeyboardRemove())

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
        # Bitta /cancel barcha shablonlarning (Kino, Anime, VIP va boshqalar) FSM holatini bekor qiladi.
        if await state.get_state() is not None:
            await state.clear()
            await m.answer("❎ Amal bekor qilindi.")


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
