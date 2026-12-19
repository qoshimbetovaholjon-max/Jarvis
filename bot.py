import asyncio
import json
import os
import re
import time
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

BUILDER_TOKEN = os.environ["9268629223:AAERZnkkgGCPK13hJu4ILah_uN0ZQ2YDyPw"]
PROVIDER_TOKEN = os.environ.get("PROVIDER_TOKEN", "398062629:TEST:999999999_F91D8F69C042267444B74CC0B3C747757EB0E065")  # BotFather > Payments (Click/Payme)
ADMINS = {int(x) for x in os.environ.get("ADMIN_IDS", "7461154638").split(",") if x.strip()}

DB = Path("bots_v2.json")
DAY = 86400
TOKEN_RE = r"^\d{6,}:[\w-]{30,}$"

DEFAULTS = {"price": 30000, "period_days": 30, "trial_days": 3, "max_bots": 2, "max_replies": 20}
LABELS = {
    "price": "💰 Narx (so'm)",
    "period_days": "📅 Davr (kun)",
    "trial_days": "🎁 Sinov (kun)",
    "max_bots": "🤖 Bot limiti",
    "max_replies": "💬 Javob limiti",
}

data: dict = json.loads(DB.read_text()) if DB.exists() else {}
data["settings"] = {**DEFAULTS, **data.get("settings", {})}
data.setdefault("bots", {})  # token -> {owner, username, start, replies, expires, blocked}
data.setdefault("users", [])
data.setdefault("payments", [])
tasks: dict[str, asyncio.Task] = {}


def S() -> dict:
    return data["settings"]


def save():
    DB.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def active(b: dict) -> bool:
    return not b.get("blocked") and b["expires"] > time.time()


def date(ts: float) -> str:
    return time.strftime("%d.%m.%Y", time.localtime(ts))


def find(username: str):
    for token, b in data["bots"].items():
        if b["username"].lower() == username.lower().lstrip("@"):
            return token, b
    return None, None


def my_bots(uid: int) -> list:
    return [(t, b) for t, b in data["bots"].items() if b["owner"] == uid]


def reg(uid: int):
    if uid not in data["users"]:
        data["users"].append(uid)
        save()


# ================= Yaratilgan botlar =================
def child_dispatcher(token: str) -> Dispatcher:
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(m: Message):
        await m.answer(data["bots"][token]["start"])

    @dp.message(F.text)
    async def auto_reply(m: Message):
        text = m.text.lower()
        for key, answer in data["bots"][token]["replies"].items():
            if key in text:
                return await m.answer(answer)
        await m.answer("Tushunmadim 🙂")

    return dp


async def run_child(token: str):
    bot = Bot(token)
    try:
        await child_dispatcher(token).start_polling(bot, handle_signals=False)
    finally:
        await bot.session.close()


def running(token: str) -> bool:
    return token in tasks and not tasks[token].done()


async def watchdog(bot: Bot):
    """Har daqiqada muddatni tekshiradi: tugaganini to'xtatadi, to'langanini yoqadi."""
    while True:
        for token, b in list(data["bots"].items()):
            if active(b) and not running(token):
                tasks[token] = asyncio.create_task(run_child(token))
            elif not active(b) and running(token):
                tasks[token].cancel()
                try:
                    await bot.send_message(
                        b["owner"], f"⏰ @{b['username']} to'xtadi (muddat tugadi yoki bloklandi).\nTo'lash: /pay"
                    )
                except Exception:
                    pass
        await asyncio.sleep(60)


# ================= Foydalanuvchi qismi =================
user = Router()


@user.message(CommandStart())
async def u_start(m: Message):
    reg(m.from_user.id)
    s = S()
    await m.answer(
        "Salom! Men bot yasab beraman 🤖\n\n"
        "1. @BotFather da /newbot qiling\n"
        "2. Tokenni shu yerga yuboring\n\n"
        f"🎁 Sinov: {s['trial_days']} kun bepul\n"
        f"💰 Keyin: {s['price']:,} so'm / {s['period_days']} kun\n\n"
        "/mybots: botlarim va muddati\n"
        "/pay: to'lov qilish\n"
        "/setstart matn\n"
        "/addreply kalit | javob\n"
        "/delreply kalit"
    )


@user.message(F.text.regexp(TOKEN_RE))
async def u_token(m: Message):
    reg(m.from_user.id)
    token = m.text.strip()
    try:
        await m.delete()  # tokenni chatdan o'chiramiz
    except Exception:
        pass
    if token in data["bots"]:
        return await m.answer("Bu bot allaqachon ulangan.")
    if m.from_user.id not in ADMINS and len(my_bots(m.from_user.id)) >= S()["max_bots"]:
        return await m.answer(f"❌ Limit: eng ko'pi bilan {S()['max_bots']} ta bot.")
    try:
        test = Bot(token)
        me = await test.get_me()
        await test.session.close()
    except Exception:
        return await m.answer("Token noto'g'ri ❌")
    data["bots"][token] = {
        "owner": m.from_user.id,
        "username": me.username,
        "start": "Salom! Men yangi botman 👋",
        "replies": {},
        "expires": time.time() + S()["trial_days"] * DAY,
        "blocked": False,
    }
    save()
    await m.answer(f"✅ @{me.username} yaratildi. Sinov muddati: {date(data['bots'][token]['expires'])} gacha.")


def last_bot(uid: int):
    mine = my_bots(uid)
    return mine[-1] if mine else (None, None)


@user.message(Command("setstart"))
async def u_setstart(m: Message, command):
    token, b = last_bot(m.from_user.id)
    if not b:
        return await m.answer("Avval bot tokenini yuboring.")
    if not command.args:
        return await m.answer("Misol: /setstart Xush kelibsiz!")
    b["start"] = command.args
    save()
    await m.answer("Saqlandi ✅")


@user.message(Command("addreply"))
async def u_addreply(m: Message, command):
    token, b = last_bot(m.from_user.id)
    if not b:
        return await m.answer("Avval bot tokenini yuboring.")
    if not command.args or "|" not in command.args:
        return await m.answer("Misol: /addreply narx | Narx 100 000 so'm")
    if len(b["replies"]) >= S()["max_replies"] and m.from_user.id not in ADMINS:
        return await m.answer(f"❌ Limit: bitta botda {S()['max_replies']} ta javob.")
    key, answer = (x.strip() for x in command.args.split("|", 1))
    b["replies"][key.lower()] = answer
    save()
    await m.answer(f"Qo'shildi ✅ «{key}»")


@user.message(Command("delreply"))
async def u_delreply(m: Message, command):
    token, b = last_bot(m.from_user.id)
    if b and command.args and b["replies"].pop(command.args.lower(), None):
        save()
        return await m.answer("O'chirildi ✅")
    await m.answer("Topilmadi.")


@user.message(Command("mybots"))
async def u_mybots(m: Message):
    lines = []
    for _, b in my_bots(m.from_user.id):
        mark = "⛔" if b.get("blocked") else ("🟢" if active(b) else "🔴")
        lines.append(f"{mark} @{b['username']}: {date(b['expires'])} gacha")
    await m.answer("\n".join(lines) or "Hali botingiz yo'q.")


@user.message(Command("pay"))
async def u_pay(m: Message):
    mine = my_bots(m.from_user.id)
    if not mine:
        return await m.answer("Avval bot yarating.")
    kb = InlineKeyboardBuilder()
    for _, b in mine:
        kb.button(text=f"@{b['username']}", callback_data=f"pay:{b['username']}")
    kb.adjust(1)
    s = S()
    await m.answer(
        f"Qaysi bot uchun to'laysiz?\n{s['price']:,} so'm = {s['period_days']} kun",
        reply_markup=kb.as_markup(),
    )


@user.callback_query(F.data.startswith("pay:"))
async def u_pay_cb(c: CallbackQuery):
    username = c.data.split(":", 1)[1]
    token, b = find(username)
    if not b or b["owner"] != c.from_user.id:
        return await c.answer("Topilmadi", show_alert=True)
    if not PROVIDER_TOKEN:
        return await c.answer("To'lov tizimi hali ulanmagan. Admin bilan bog'laning.", show_alert=True)
    s = S()
    await c.bot.send_invoice(
        chat_id=c.from_user.id,
        title=f"@{b['username']} serveri",
        description=f"{s['period_days']} kunlik server to'lovi",
        payload=b["username"],
        provider_token=PROVIDER_TOKEN,
        currency="UZS",
        prices=[LabeledPrice(label="Server", amount=s["price"] * 100)],  # tiyinlarda
    )
    await c.answer()


@user.pre_checkout_query()
async def u_precheckout(q: PreCheckoutQuery):
    await q.answer(ok=True)


@user.message(F.successful_payment)
async def u_paid(m: Message):
    pay = m.successful_payment
    token, b = find(pay.invoice_payload)
    if not b:
        return await m.answer("To'lov qabul qilindi, lekin bot topilmadi. Admin bilan bog'laning.")
    b["expires"] = max(time.time(), b["expires"]) + S()["period_days"] * DAY
    data["payments"].append(
        {"user": m.from_user.id, "bot": b["username"], "amount": pay.total_amount // 100, "ts": time.time()}
    )
    save()
    await m.answer(f"✅ To'lov qabul qilindi! @{b['username']} {date(b['expires'])} gacha ishlaydi.")


# ================= Admin panel =================
admin = Router()
admin.message.filter(F.from_user.id.in_(ADMINS))
admin.callback_query.filter(F.from_user.id.in_(ADMINS))


class Adm(StatesGroup):
    value = State()
    give = State()
    cast = State()


def panel():
    text = "⚙️ Admin panel\n\n" + "\n".join(f"{LABELS[k]}: {S()[k]}" for k in LABELS)
    kb = InlineKeyboardBuilder()
    for k, label in LABELS.items():
        kb.button(text=label, callback_data=f"set:{k}")
    kb.button(text="📊 Statistika", callback_data="adm:stats")
    kb.button(text="📋 Botlar", callback_data="adm:bots")
    kb.button(text="➕ Muddat berish", callback_data="adm:give")
    kb.button(text="📣 Rassilka", callback_data="adm:cast")
    kb.adjust(2)
    return text, kb.as_markup()


@admin.message(Command("admin"))
async def a_panel(m: Message, state: FSMContext):
    await state.clear()
    text, kb = panel()
    await m.answer(text, reply_markup=kb)


@admin.message(Command("cancel"))
async def a_cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Bekor qilindi. /admin")


@admin.callback_query(F.data == "adm:home")
async def a_home(c: CallbackQuery):
    text, kb = panel()
    await c.message.edit_text(text, reply_markup=kb)


@admin.callback_query(F.data == "adm:stats")
async def a_stats(c: CallbackQuery):
    bots = data["bots"].values()
    revenue = sum(p["amount"] for p in data["payments"])
    text = (
        "📊 Statistika\n\n"
        f"👥 Foydalanuvchilar: {len(data['users'])}\n"
        f"🤖 Botlar: {len(data['bots'])}\n"
        f"🟢 Faol: {sum(active(b) for b in bots)}\n"
        f"🔴 Muddati tugagan: {sum(1 for b in bots if not b.get('blocked') and not active(b))}\n"
        f"⛔ Bloklangan: {sum(1 for b in bots if b.get('blocked'))}\n"
        f"💳 To'lovlar: {len(data['payments'])} ta\n"
        f"💰 Daromad: {revenue:,} so'm"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Orqaga", callback_data="adm:home")
    await c.message.edit_text(text, reply_markup=kb.as_markup())


@admin.callback_query(F.data == "adm:bots")
async def a_bots(c: CallbackQuery):
    kb = InlineKeyboardBuilder()
    for b in list(data["bots"].values())[-30:]:
        mark = "⛔" if b.get("blocked") else ("🟢" if active(b) else "🔴")
        kb.button(text=f"{mark} @{b['username']}", callback_data=f"toggle:{b['username']}")
    kb.button(text="⬅️ Orqaga", callback_data="adm:home")
    kb.adjust(1)
    await c.message.edit_text(
        "Botni bosing: bloklash / ochish\n🟢 faol  🔴 muddat tugagan  ⛔ bloklangan",
        reply_markup=kb.as_markup(),
    )


@admin.callback_query(F.data.startswith("toggle:"))
async def a_toggle(c: CallbackQuery):
    _, b = find(c.data.split(":", 1)[1])
    if b:
        b["blocked"] = not b.get("blocked", False)
        save()
    await a_bots(c)


@admin.callback_query(F.data.startswith("set:"))
async def a_set(c: CallbackQuery, state: FSMContext):
    key = c.data.split(":", 1)[1]
    await state.set_state(Adm.value)
    await state.update_data(key=key)
    await c.message.answer(f"{LABELS[key]}\nHozir: {S()[key]}\nYangi qiymatni yozing (bekor: /cancel):")
    await c.answer()


@admin.message(Adm.value, F.text.regexp(r"^\d+$"))
async def a_value(m: Message, state: FSMContext):
    key = (await state.get_data())["key"]
    S()[key] = int(m.text)
    save()
    await state.clear()
    text, kb = panel()
    await m.answer(f"✅ Saqlandi\n\n{text}", reply_markup=kb)


@admin.callback_query(F.data == "adm:give")
async def a_give(c: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.give)
    await c.message.answer("Format: bot_username kunlar\nMisol: mybot 30\n(bekor: /cancel)")
    await c.answer()


@admin.message(Adm.give, F.text.regexp(r"^@?\w+ -?\d+$"))
async def a_give_do(m: Message, state: FSMContext):
    username, days = m.text.split()
    token, b = find(username)
    if not b:
        return await m.answer("Bunday bot yo'q. Qayta yozing yoki /cancel")
    b["expires"] = max(time.time(), b["expires"]) + int(days) * DAY
    save()
    await state.clear()
    await m.answer(f"✅ @{b['username']}: {date(b['expires'])} gacha")
    try:
        await m.bot.send_message(b["owner"], f"🎁 @{b['username']} uchun {days} kun qo'shildi.")
    except Exception:
        pass


@admin.callback_query(F.data == "adm:cast")
async def a_cast(c: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.cast)
    await c.message.answer("Barcha foydalanuvchilarga yuboriladigan xabarni yozing (bekor: /cancel):")
    await c.answer()


@admin.message(Adm.cast, F.text)
async def a_cast_do(m: Message, state: FSMContext):
    await state.clear()
    ok = 0
    for uid in data["users"]:
        try:
            await m.bot.send_message(uid, m.text)
            ok += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await m.answer(f"📣 Yuborildi: {ok}/{len(data['users'])}")


# ================= Ishga tushirish =================
async def main():
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(admin)  # admin birinchi, FSM kiritishlari ustun bo'lsin
    dp.include_router(user)
    bot = Bot(BUILDER_TOKEN)
    asyncio.create_task(watchdog(bot))
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
