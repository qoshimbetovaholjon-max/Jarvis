"""Bot yasovchi platforma: Kino bot va Anime bot shablonlari, balans, referal, admin panel."""
import asyncio
import html
import logging
import os
import re
import sys
import time
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import MenuButtonDefault, FSInputFile
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove
from aiogram.utils.keyboard import InlineKeyboardBuilder

import anime
import importlib
import db
import kino
import ui
from db import money

BUILDER_TOKEN = os.environ["BUILDER_TOKEN"]
ADMINS = {int(x) for x in os.environ.get("ADMIN_IDS", "7461154638").split(",") if x.strip()}
TOKEN_RE = r"^\d{6,}:[\w-]{30,}$"
HTML = DefaultBotProperties(parse_mode=ParseMode.HTML)
TYPES = {"kino": ("🎬", "Kino bot"), "anime": ("🎌", "Anime bot")}
MODULES = {"kino": kino, "anime": anime}
DESC = {
    "kino": "<b>Kino bot:</b> kino kodi yoki nomi bilan qidiruv, top kinolar, majburiy obuna, admin panel.",
    "anime": "<b>Anime bot:</b> poster, tavsif, qismlar, keyingi/oldingi qism, majburiy obuna, admin panel.",
    "mafia": "🎭 <b>Mafia bot:</b> guruhda mafia o'yini: rollar, tun va kun, ovoz berish, g'olib.",
    "referat": "<b>Referat bot:</b> mavzu bo'yicha sun'iy intellekt referat yozib, Word fayl qilib beradi.",
    "circle": "🔵 <b>Yumaloq video bot:</b> oddiy videoni Telegram'dagi yumaloq videoga aylantiradi.",
    "vipbot": "<b>VIP bot:</b> ko'p kanalli VIP obuna, chekni admin tasdiqlashi, shaxsiy kanal taklif havolalari va tariflar.",
}
for _name, _emoji, _title in (("mafia", "🎭", "Mafia bot"), ("referat", "📝", "Referat bot"), ("circle", "🔵", "Yumaloq video bot"), ("vipbot", "💎", "VIP bot")):
    try:
        MODULES[_name] = importlib.import_module(_name)
        TYPES[_name] = (_emoji, _title)
    except Exception:
        logging.exception("Shablon yuklanmadi: %s.py (GitHub'da bormi?)", _name)


def type_counts(bots) -> str:
    return "".join(f"{e} {n}: {sum(b['type'] == k for b in bots)}\n" for k, (e, n) in TYPES.items())


BTN_NEW = "Yangi bot"
BTN_MY = "Botlarim"
BTN_TOPUP = "Pul kiritish"
BTN_ACC = "Kabinet"
BTN_REF = "Bonuslar"
BTN_HELP = "Qo'llanma"
BTN_SUP = "Murojaat"
BTN_ADMIN = "Admin panel"


def menu(uid: int) -> ReplyKeyboardMarkup:
    # Telegram reply-keyboard: katta birinchi tugma va ikki ustunli asosiy bo'limlar.
    rows = [[BTN_NEW], [BTN_MY, BTN_ACC], [BTN_REF, BTN_TOPUP], [BTN_SUP, BTN_HELP]]
    if uid in ADMINS:
        rows.append([BTN_ADMIN])
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t) for t in r] for r in rows], resize_keyboard=True
    )


async def notify(bot: Bot, uid: int, text: str):
    try:
        await bot.send_message(uid, text)
    except Exception:
        pass


def active(b: dict) -> bool:
    return not b.get("blocked") and b["expires"] > time.time()


def icon(b: dict) -> str:
    return "⛔" if b.get("blocked") else ("🟢" if active(b) else "🔴")


# ================= Yaratilgan botlarni ishga tushirish =================
tasks: dict[str, asyncio.Task] = {}


def is_running(token: str) -> bool:
    task = tasks.get(token)
    return task is not None and not task.done()


async def run_child(token: str):
    current = asyncio.current_task()
    bot = None
    try:
        # Har safar aynan shu tokenning joriy yozuvi va turini tekshiramiz.
        b = db.data["bots"].get(token)
        if not b:
            logging.info("Bot yozuvdan o'chirilgan; ishga tushirish bekor qilindi.")
            return
        kind = b.get("type")
        module = MODULES.get(kind)
        if module is None:
            logging.error("@%s uchun modul topilmadi: %s; boshqa modulga yo'naltirilmadi.", b.get("username"), kind)
            return
        if b.get("blocked") or b.get("expires", 0) <= time.time():
            logging.info("@%s faol emas; polling boshlanmadi.", b.get("username"))
            return

        logging.info("Child bot ishga tushmoqda: @%s (type=%s)", b.get("username"), kind)
        bot = Bot(token, default=HTML)
        ui.install(bot)
        await module.build(token).start_polling(bot, handle_signals=False)
    except asyncio.CancelledError:
        logging.info("Child bot to'xtatish so'rovi oldi: token=%s", token[:8])
        raise
    except Exception:
        username = db.data["bots"].get(token, {}).get("username", "noma'lum")
        logging.exception("Bot xatosi: @%s", username)
    finally:
        if bot is not None:
            try:
                await bot.session.close()
            except Exception:
                logging.exception("Bot session yopilishida xato: token=%s", token[:8])
        # Eski task yangi task ro'yxatini tasodifan o'chirib yubormasin.
        if tasks.get(token) is current:
            tasks.pop(token, None)
        logging.info("Child bot jarayoni yakunlandi: token=%s", token[:8])


async def start_child(token: str):
    # O'chirilgan yozuvni qayta ishga tushirishga yo'l qo'ymaymiz.
    if token not in db.data["bots"]:
        return
    task = tasks.get(token)
    if task is not None and not task.done():
        return
    tasks.pop(token, None)
    tasks[token] = asyncio.create_task(run_child(token), name=f"child-bot-{token[:8]}")


async def stop_child(token: str):
    """Child pollingni bekor qilib, session yopilguncha to'liq kutadi."""
    task = tasks.get(token)
    if task is None:
        return
    if not task.done():
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    if tasks.get(token) is task:
        tasks.pop(token, None)


async def watchdog(bot: Bot):
    """Har 30 soniyada: muddatni tekshiradi, balansdan avtomatik uzaytiradi, botlarni yoqadi/o'chiradi."""
    while True:
        try:
            now = time.time()
            s = db.S()
            for token, b in list(db.data["bots"].items()):
                if b.get("blocked"):
                    await stop_child(token)
                    continue
                price = s[f"price_{b['type']}"]
                owner = db.user(b["owner"])
                if b["expires"] <= now:
                    if owner["balance"] >= price:
                        owner["balance"] -= price
                        b["expires"] = now + s["period_days"] * db.DAY
                        b["notified"] = b["warned"] = False
                        db.save()
                        if price > 0:
                            await notify(
                                bot,
                                b["owner"],
                                f"✅ @{b['username']} avtomatik uzaytirildi.\n💸 Balansdan yechildi: {money(price)}",
                            )
                    else:
                        await stop_child(token)
                        if not b.get("notified"):
                            b["notified"] = True
                            db.save()
                            await notify(
                                bot,
                                b["owner"],
                                f"⏰ @{b['username']} muddati tugadi va bot to'xtadi.\n"
                                f"Uzaytirish uchun hisobingizni kamida {money(price)} ga to'ldiring: «{BTN_TOPUP}».",
                            )
                        continue
                elif b["expires"] - now < db.DAY and not b.get("warned") and owner["balance"] < price:
                    b["warned"] = True
                    db.save()
                    await notify(
                        bot,
                        b["owner"],
                        f"⚠️ @{b['username']} ertaga to'xtaydi. Balansingiz yetarli emas "
                        f"(kerak: {money(price)}). «{BTN_TOPUP}» orqali to'ldiring.",
                    )
                await start_child(token)
            db.flush()
        except Exception:
            logging.exception("watchdog")
        await asyncio.sleep(30)


# ================= Holatlar =================
class B(StatesGroup):
    token = State()


class T(StatesGroup):
    amount = State()
    check = State()


class Adm(StatesGroup):
    num = State()
    text = State()
    give = State()
    cast = State()
    vip_bot = State()
    vip_user = State()
    vip_days = State()


# ================= 1) Asosiy menyu (har qanday holatni bekor qiladi) =================
menu_r = Router()

WELCOME = (
    "<b>MANO BUILDER BOT</b> <code>v3.5V</code>\n"
    "<i>Zamonaviy botlar boshqaruv platformasi</i>\n\n"
    "Bu yerda o'z <b>Kino bot</b> yoki <b>Anime bot</b>ingizni bir necha daqiqada yaratasiz.\n\n"
    "<b>Nega aynan biz?</b>\n"
    "• <b>Tezkorlik:</b> tayyor shablon, bir zumda ishga tushadi.\n"
    "• <b>Qulaylik:</b> barcha botlar bir joydan boshqariladi.\n"
    "• <b>Ishonchlilik:</b> server doim ishlab turadi.\n\n"
    "╰━━━━━━━━━━━━━━━━━━━━━━╯\n\n👇 <b>Kerakli bo'limni tanlang:</b>"
)


@menu_r.message(CommandStart())
async def start(m: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    uid = m.from_user.id
    is_new = str(uid) not in db.data["users"]
    db.user(uid)
    arg = command.args or ""
    if is_new and arg.startswith("ref_") and arg[4:].isdigit():
        ref = int(arg[4:])
        if ref != uid and str(ref) in db.data["users"]:
            bonus = db.S()["ref_bonus"]
            db.data["users"][str(uid)]["ref_by"] = ref
            r = db.user(ref)
            r["refs"] += 1
            r["balance"] += bonus
            db.save()
            await notify(m.bot, ref, f"🎉 Yangi referal! Hisobingizga {money(bonus)} qo'shildi.")
    await ui.answer_fx(m, WELCOME, "fire", reply_markup=menu(uid))


@menu_r.message(Command("cancel"))
async def cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Bekor qilindi.", reply_markup=menu(m.from_user.id))


@menu_r.message(F.text == BTN_NEW)
async def new_bot(m: Message, state: FSMContext):
    await state.clear()
    s = db.S()
    kb = InlineKeyboardBuilder()
    kb.button(text=f"Kino bot · {money(s['price_kino'])}", callback_data="new:kino", style="primary")
    kb.button(text=f"Anime bot · {money(s['price_anime'])}", callback_data="new:anime", style="success")
    for k in TYPES:
        if k not in ("kino", "anime"):
            kb.button(text=f"{TYPES[k][0]} {TYPES[k][1]} · {money(s['price_' + k])}", callback_data=f"new:{k}", style="success" if k in ("referat", "vipbot") else "primary")
    kb.button(text="Bekor qilish", callback_data="new:cancel", style="danger")
    kb.adjust(1)
    caption = (
        f"🎁 Kino va Anime botlar uchun dastlabki <b>{s['trial_days']} kun bepul</b>. "
        f"Boshqa botlar yaratishda birinchi davr to'lovi darhol balansdan yechiladi ({s['period_days']} kun)."
    )
    panel_path = Path(__file__).parent / "assets" / "bot_templates_panel.png"
    if panel_path.exists():
        await m.answer_photo(
            FSInputFile(panel_path),
            caption=caption,
            reply_markup=kb.as_markup(),
        )
    else:
        await m.answer(
            "🚀 <b>Yangi bot yaratish</b>\n\nShablonni tanlang:\n\n"
            + "\n".join(DESC[k] for k in TYPES) + "\n\n" + caption,
            reply_markup=kb.as_markup(),
        )


@menu_r.message(F.text == BTN_MY)
async def my_bots(m: Message, state: FSMContext):
    await state.clear()
    text, kb = my_list(m.from_user.id)
    await m.answer(text, reply_markup=kb)


@menu_r.message(F.text == BTN_ACC)
async def account(m: Message, state: FSMContext):
    await state.clear()
    uid = m.from_user.id
    u = db.user(uid)
    await m.answer(
        "👤 <b>Hisobim</b>\n\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"💰 Balans: <b>{money(u['balance'])}</b>\n"
        f"🤖 Botlar: {len(db.bots_of(uid))}\n"
        f"Referallar: {u['refs']}"
    )


@menu_r.message(F.text == BTN_TOPUP)
async def topup(m: Message, state: FSMContext):
    await state.clear()
    await state.set_state(T.amount)
    await m.answer(
        "<b>Pul kiritish</b>\n\n"
        f"Kiritmoqchi bo'lgan summani yuboring (so'mda).\nMinimal: {money(db.S()['min_topup'])}\n\n"
        "Bekor qilish: /cancel"
    )


@menu_r.message(F.text == BTN_REF)
async def referral(m: Message, state: FSMContext):
    await state.clear()
    uid = m.from_user.id
    me = await m.bot.get_me()
    await m.answer(
        "<b>Referal tizimi</b>\n\n"
        f"Taklif qilingan har bir do'stingiz uchun <b>{money(db.S()['ref_bonus'])}</b> olasiz.\n\n"
        f"🔗 Sizning havolangiz:\n<code>https://t.me/{me.username}?start=ref_{uid}</code>\n\n"
        f"Takliflaringiz: {db.user(uid)['refs']}"
    )


@menu_r.message(F.text == BTN_HELP)
async def guide(m: Message, state: FSMContext):
    await state.clear()
    s = db.S()
    await m.answer(
        "📖 <b>Qo'llanma</b>\n\n"
        "1️⃣ @BotFather ga kirib, /newbot orqali yangi bot oching va tokenni oling.\n"
        f"2️⃣ «{BTN_NEW}» → shablonni tanlang → tokenni yuboring.\n"
        "3️⃣ Botingizga kirib /admin yozing va sozlang: kontent, majburiy obuna, adminlar.\n\n"
        f"💰 Kino va Anime uchun {s['trial_days']} kun sinov muddati. Boshqa botlar birinchi davr uchun oldindan to'lanadi. "
        f"Keyin har {s['period_days']} kunda narx balansdan yechiladi (" + ", ".join(f"{n}: {money(s['price_' + k])}" for k, (e, n) in TYPES.items()) + ").\n"
        f"Hisob yetarli bo'lmasa bot to'xtaydi; to'ldirsangiz avtomatik qayta ishga tushadi."
    )


@menu_r.message(F.text == BTN_SUP)
async def support(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(f"🛟 Savol va takliflar uchun: {html.escape(str(db.S()['support']))}")


# ================= 2) Foydalanuvchi oqimlari =================
flow_r = Router()


def my_list(uid: int):
    mine = db.bots_of(uid)
    if not mine:
        return f"📂 Sizda hali bot yo'q.\n\n«{BTN_NEW}» tugmasini bosing.", None
    kb = InlineKeyboardBuilder()
    for _, b in mine:
        kb.button(text=f"{icon(b)} {TYPES[b['type']][0]} @{b['username']}", callback_data=f"mb:{b['username']}")
    kb.adjust(1)
    return "📂 <b>Botlarim</b>\n\n🟢 faol  🔴 muddati tugagan  ⛔ bloklangan", kb.as_markup()


def bot_card(b: dict):
    emoji, name = TYPES[b["type"]]
    s = db.S()
    text = (
        f"{emoji} <b>@{b['username']}</b>\n\n"
        f"Turi: {name}\n"
        f"Holat: {icon(b)}\n"
        f"📅 Muddat: {db.date(b['expires'])} gacha\n"
        f"💰 Narx: {money(s['price_' + b['type']])} / {s['period_days']} kun\n"
        f"Foydalanuvchilar: {len(b['users'])}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🔄 Uzaytirish", callback_data=f"ext:{b['username']}")
    kb.button(text="O'chirish", callback_data=f"rm:{b['username']}")
    kb.button(text="Orqaga", callback_data="mb:list")
    kb.adjust(2, 1)
    return text, kb.as_markup()


@flow_r.callback_query(F.data.startswith("new:"))
async def new_cb(c: CallbackQuery, state: FSMContext):
    kind = c.data[4:]

    async def show(text, **kw):
        # Menyu rasm bilan yuborilgan: rasmli xabarda edit_text ishlamaydi.
        if c.message.photo:
            await c.message.edit_reply_markup(reply_markup=None)
            return await c.message.answer(text, **kw)
        return await c.message.edit_text(text, **kw)

    if kind == "cancel":
        await state.clear()
        await show("Bekor qilindi.")
        return await c.answer()
    uid = c.from_user.id
    limit = db.S()["max_bots"]
    if uid not in ADMINS and len(db.bots_of(uid)) >= limit:
        return await c.answer(f"❌ Limit: eng ko'pi bilan {limit} ta bot yaratish mumkin.", show_alert=True)
    await state.set_state(B.token)
    await state.update_data(kind=kind)
    emoji, name = TYPES[kind]
    kb = InlineKeyboardBuilder()
    kb.button(text="Bekor qilish", callback_data="new:cancel")
    await show(
        f"🚀 <b>Yangi bot yaratish: «{name}»</b>\n\n"
        "Token olish uchun @BotFather ga kiring:\n"
        "1. @BotFather → /newbot\n"
        "2. Botga nom va @username bering\n"
        "3. Berilgan tokenni menga yuboring",
        reply_markup=kb.as_markup(),
    )
    await c.answer()


@flow_r.message(B.token, F.text)
async def got_token(m: Message, state: FSMContext):
    token = m.text.strip()
    if not re.match(TOKEN_RE, token):
        return await m.answer("❌ Bu token emas. @BotFather bergan tokenni yuboring yoki /cancel")
    try:
        await m.delete()  # tokenni chatdan o'chiramiz
    except Exception:
        pass
    if token in db.data["bots"]:
        return await m.answer("Bu bot allaqachon ulangan.")
    kind = (await state.get_data())["kind"]
    status = await m.answer("🔎 Token tekshirilmoqda...")
    try:
        test = Bot(token)
        try:
            me = await test.get_me()
        finally:
            await test.session.close()
    except Exception:
        return await status.edit_text("❌ Token noto'g'ri. Qayta yuboring yoki /cancel")
    # Kino/Anime sinov bilan; boshqa shablonlar uchun birinchi davr to'lovi oldindan olinadi.
    price = int(db.S()[f"price_{kind}"])
    owner = db.user(m.from_user.id)
    if kind not in ("kino", "anime") and m.from_user.id not in ADMINS and owner["balance"] < price:
        await state.clear()
        return await status.edit_text(
            f"❌ {TYPES[kind][1]} yaratish uchun balans yetarli emas.\n"
            f"Kerak: {money(price)}\nBalansingiz: {money(owner['balance'])}\n\n"
            f"Avval «{BTN_TOPUP}» orqali balansni to'ldiring, keyin botni qayta ulang."
        )
    b = db.make_bot(m.from_user.id, kind, me.username)
    if kind not in ("kino", "anime") and m.from_user.id not in ADMINS:
        owner["balance"] -= price
        b["first_period_paid"] = True
    db.data["bots"][token] = b
    db.save()
    await start_child(token)
    await state.clear()
    await ui.animate(status, ["🔌 Telegramga ulanmoqda...", "Bot sozlanmoqda...", "🚀 Ishga tushirilmoqda..."], 0.7)
    emoji, name = TYPES[kind]
    todo = {
        "kino": "kinolarni qo'shing",
        "anime": "animelarni qo'shing",
        "mafia": "sozlamalarni ko'ring, so'ng botni guruhga qo'shib /game yozing",
        "referat": "kunlik limit va Gemini kalitini sozlang",
        "circle": "kunlik limitni sozlang",
        "vipbot": "kanallarni ulang va tariflarni yarating",
    }.get(kind, "botni sozlang")
    await ui.answer_fx(
        m,
        (f"✅ {emoji} <b>@{me.username}</b> tayyor!\n\n" +
         (f"🎁 Sinov muddati: {db.date(b['expires'])} gacha.\n\n" if kind in ("kino", "anime") else f"Birinchi {db.S()['period_days']} kunlik to'lov olindi: {money(price) if m.from_user.id not in ADMINS else 'Admin uchun bepul'}.\n\n") +
         f"Endi @{me.username} ga kiring va <b>/admin</b> yozing: {todo}."),
        "party",
        reply_markup=menu(m.from_user.id),
    )


@flow_r.callback_query(F.data.startswith("mb:"))
async def mb_cb(c: CallbackQuery):
    arg = c.data[3:]
    if arg == "list":
        text, kb = my_list(c.from_user.id)
        await c.message.edit_text(text, reply_markup=kb)
        return await c.answer()
    _, b = db.find(arg)
    if not b or b["owner"] != c.from_user.id:
        return await c.answer("Topilmadi", show_alert=True)
    text, kb = bot_card(b)
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


@flow_r.callback_query(F.data.startswith("ext:"))
async def ext_cb(c: CallbackQuery):
    token, b = db.find(c.data[4:])
    if not b or b["owner"] != c.from_user.id:
        return await c.answer("Topilmadi", show_alert=True)
    s = db.S()
    price = s[f"price_{b['type']}"]
    u = db.user(c.from_user.id)
    if u["balance"] < price:
        return await c.answer(
            f"❌ Balans yetarli emas.\nKerak: {money(price)}\nBalansingiz: {money(u['balance'])}", show_alert=True
        )
    u["balance"] -= price
    b["expires"] = max(time.time(), b["expires"]) + s["period_days"] * db.DAY
    b["notified"] = b["warned"] = False
    db.save()
    await start_child(token)
    text, kb = bot_card(b)
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer("✅ Uzaytirildi")


@flow_r.callback_query(F.data.startswith("rm:"))
async def rm_cb(c: CallbackQuery):
    _, b = db.find(c.data[3:])
    if not b or b["owner"] != c.from_user.id:
        return await c.answer("Topilmadi", show_alert=True)
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Ha, o'chirish", callback_data=f"rmy:{b['username']}")
    kb.button(text="Yo'q", callback_data=f"mb:{b['username']}")
    kb.adjust(1)
    await c.message.edit_text(
        f"⚠️ <b>@{b['username']}</b> butunlay o'chiriladi (barcha kontent va foydalanuvchilar bilan). Ishonchingiz komilmi?",
        reply_markup=kb.as_markup(),
    )
    await c.answer()


@flow_r.callback_query(F.data.startswith("rmy:"))
async def rmy_cb(c: CallbackQuery):
    token, b = db.find(c.data[4:])
    if not b or b["owner"] != c.from_user.id:
        return await c.answer("Topilmadi", show_alert=True)
    await stop_child(token)
    db.data["bots"].pop(token, None)
    db.save()
    text, kb = my_list(c.from_user.id)
    await c.message.edit_text("O'chirildi.\n\n" + text, reply_markup=kb)
    await c.answer()


# ----- Pul kiritish -----
@flow_r.message(T.amount, F.text)
async def topup_amount(m: Message, state: FSMContext):
    digits = re.sub(r"\D", "", m.text)
    minimum = db.S()["min_topup"]
    if not digits or int(digits) < minimum:
        return await m.answer(f"❌ Summa kamida {money(minimum)} bo'lishi kerak. Qayta yuboring yoki /cancel")
    amount = int(digits)
    await state.update_data(amount=amount)
    await state.set_state(T.check)
    await m.answer(
        "<b>To'lov ma'lumotlari</b>\n\n"
        f"{html.escape(str(db.S()['card']))}\n\n"
        f"💰 Summa: <b>{money(amount)}</b>\n\n"
        "To'lovni amalga oshirgach, <b>chek skrinshotini</b> shu yerga yuboring 📸\n"
        "Bekor qilish: /cancel"
    )


@flow_r.message(T.check, F.photo)
async def topup_check(m: Message, state: FSMContext):
    uid = m.from_user.id
    amount = (await state.get_data())["amount"]
    db.data["seq"] += 1
    tid = str(db.data["seq"])
    db.data["topups"][tid] = {"user": uid, "amount": amount, "status": "pending", "ts": time.time()}
    db.save()
    kb = InlineKeyboardBuilder()
    kb.button(text="✅ Tasdiqlash", callback_data=f"top:ok:{tid}")
    kb.button(text="❌ Rad etish", callback_data=f"top:no:{tid}")
    caption = (
        f"<b>Yangi to'lov #{tid}</b>\n"
        f"👤 {html.escape(m.from_user.full_name)} (<code>{uid}</code>)\n"
        f"💰 {money(amount)}"
    )
    for admin in ADMINS:
        try:
            await m.bot.send_photo(admin, m.photo[-1].file_id, caption=caption, reply_markup=kb.as_markup())
        except Exception:
            pass
    await state.clear()
    await m.answer(
        "✅ Chek yuborildi. Admin tasdiqlashi bilan balansingiz to'ldiriladi.", reply_markup=menu(uid)
    )


@flow_r.message(T.check)
async def topup_check_bad(m: Message):
    await m.answer("📸 Iltimos, to'lov chekini <b>rasm</b> sifatida yuboring yoki /cancel")


# ================= 3) Admin panel =================
admin_r = Router()
only_admin = lambda e: bool(e.from_user) and e.from_user.id in ADMINS  # noqa: E731
admin_r.message.filter(only_admin)
admin_r.callback_query.filter(only_admin)

NUM = {
    "price_kino": "Kino bot narxi",
    "price_anime": "Anime bot narxi",
    "price_mafia": "🎭 Mafia bot narxi",
    "price_referat": "Referat bot narxi",
    "price_circle": "🔵 Yumaloq video narxi",
    "price_vipbot": "VIP bot narxi",
    "period_days": "📅 Davr (kun)",
    "trial_days": "🎁 Sinov (kun)",
    "max_bots": "🤖 Bot limiti",
    "ref_bonus": "Referal bonus",
    "min_topup": "Minimal to'lov",
}
TXT = {"card": "Karta ma'lumoti", "support": "🛟 Aloqa"}


def admin_panel():
    s = db.S()
    lines = [f"{label}: <b>{s[k]}</b>" for k, label in NUM.items()]
    lines += [f"{label}: <b>{html.escape(str(s[k]))}</b>" for k, label in TXT.items()]
    kb = InlineKeyboardBuilder()
    for k, label in NUM.items():
        kb.button(text=label, callback_data=f"set:{k}")
    for k, label in TXT.items():
        kb.button(text=label, callback_data=f"sets:{k}")
    kb.button(text="Statistika", callback_data="adm:stats")
    kb.button(text="Botlar", callback_data="adm:bots")
    kb.button(text="💰 Balans berish", callback_data="adm:give")
    kb.button(text="Rassilka", callback_data="adm:cast")
    kb.button(text="VIP boshqaruvi", callback_data="adm:vip")
    kb.button(text="Kino adminlari", callback_data="adm:kind:kino")
    kb.button(text="Anime adminlari", callback_data="adm:kind:anime")
    for k in TYPES:
        if k not in ("kino", "anime"):
            kb.button(text=f"{TYPES[k][0]} {TYPES[k][1]} adminlari", callback_data=f"adm:kind:{k}")
    kb.adjust(2)
    return "<b>Boshqaruv paneli</b>\n\n" + "\n".join(lines), kb.as_markup()


def back_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="Orqaga", callback_data="adm:home")
    return kb.as_markup()


@admin_r.message(Command("admin"))
@admin_r.message(F.text == BTN_ADMIN)
async def a_panel(m: Message, state: FSMContext):
    await state.clear()
    kb = ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="Statistika"), KeyboardButton(text="Botlar")],
        [KeyboardButton(text="VIP boshqaruvi"), KeyboardButton(text="Kino adminlari")],
        [KeyboardButton(text="Anime adminlari"), KeyboardButton(text="Sozlamalar")],
        [KeyboardButton(text="Asosiy menyu")]
    ], resize_keyboard=True)
    await m.answer("⁠", reply_markup=kb)


@admin_r.message(F.text == "Asosiy menyu")
async def admin_back_main(m: Message):
    await m.answer("Asosiy menyu", reply_markup=menu(m.from_user.id))

@admin_r.message(F.text == "Statistika")
async def admin_stats_keyboard(m: Message):
    bots = list(db.data["bots"].values())
    pending = sum(1 for t in db.data["topups"].values() if t["status"] == "pending")
    msg = await m.answer(f"Hisoblanmoqda {ui.bar(0, 5)}")
    await ui.animate(msg, [f"Hisoblanmoqda {ui.bar(i, 5)}" for i in (2, 4, 5)], 0.3)
    await msg.edit_text("<b>Statistika</b>\n\n"
        f"Foydalanuvchilar: {len(db.data['users'])}\n"
        f"{type_counts(bots)}"
        f"🟢 Faol botlar: {sum(active(b) for b in bots)}\n"
        f"Kutilayotgan toʻlovlar: {pending}\n💰 Jami tushum: {money(db.data['revenue'])}")

@admin_r.message(F.text == "Botlar")
async def admin_bots_keyboard(m: Message):
    bots = list(db.data["bots"].values())
    lines = [f"{icon(b)} {TYPES[b['type']][0]} @{b['username']} — egasi <code>{b['owner']}</code>" for b in bots[-50:]]
    await m.answer("<b>Botlar</b>\n\n" + ("\n".join(lines) if lines else "Hozircha bot yoʻq."))

@admin_r.message(F.text == "VIP boshqaruvi")
async def admin_vip_keyboard(m: Message):
    kb = InlineKeyboardBuilder()
    for b in list(db.data["bots"].values())[-50:]:
        kb.button(text=f"{'🎬' if b['type']=='kino' else '🎌'} @{b['username']}", callback_data=f"avbot:{b['username']}")
    kb.adjust(1)
    await m.answer("VIP beriladigan botni tanlang:", reply_markup=kb.as_markup())

@admin_r.message(F.text == "Kino adminlari")
async def admin_kino_keyboard(m: Message):
    await m.answer("Kino botlarining admin, statistika, foydalanuvchi va majburiy obuna boshqaruvi har bir Kino botining Admin panelida mavjud.")

@admin_r.message(F.text == "Anime adminlari")
async def admin_anime_keyboard(m: Message):
    await m.answer("Anime botlarining admin, statistika, foydalanuvchi va majburiy obuna boshqaruvi har bir Anime botining Admin panelida mavjud.")

@admin_r.message(F.text == "Sozlamalar")
async def admin_settings_keyboard(m: Message):
    text, kb = admin_panel()
    await m.answer(text, reply_markup=kb)

@admin_r.callback_query(F.data == "adm:home")
async def a_home(c: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = admin_panel()
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


@admin_r.callback_query(F.data == "adm:stats")
async def a_stats(c: CallbackQuery):
    bots = list(db.data["bots"].values())
    pending = sum(1 for t in db.data["topups"].values() if t["status"] == "pending")
    text = (
        "<b>Statistika</b>\n\n"
        f"Foydalanuvchilar: {len(db.data['users'])}\n"
        f"{type_counts(bots)}"
        f"🟢 Faol: {sum(active(b) for b in bots)}\n"
        f"Kutilayotgan to'lovlar: {pending}\n"
        f"💰 Jami kiritilgan: {money(db.data['revenue'])}"
    )
    await c.message.edit_text(text, reply_markup=back_kb())
    await c.answer()


@admin_r.callback_query(F.data == "adm:bots")
async def a_bots(c: CallbackQuery):
    kb = InlineKeyboardBuilder()
    for b in list(db.data["bots"].values())[-30:]:
        kb.button(text=f"{icon(b)} {TYPES[b['type']][0]} @{b['username']}", callback_data=f"tg:{b['username']}")
    kb.button(text="Orqaga", callback_data="adm:home")
    kb.adjust(1)
    await c.message.edit_text(
        "Botni bosing: bloklash / ochish\n🟢 faol  🔴 muddati tugagan  ⛔ bloklangan",
        reply_markup=kb.as_markup(),
    )
    await c.answer()


@admin_r.callback_query(F.data.startswith("tg:"))
async def a_toggle(c: CallbackQuery):
    token, b = db.find(c.data[3:])
    if b:
        b["blocked"] = not b.get("blocked", False)
        db.save()
        if b["blocked"]:
            await stop_child(token)
    await a_bots(c)


@admin_r.callback_query(F.data.startswith("set:"))
async def a_set(c: CallbackQuery, state: FSMContext):
    key = c.data[4:]
    await state.set_state(Adm.num)
    await state.update_data(key=key)
    await c.message.answer(f"{NUM[key]}\nHozir: {db.S()[key]}\n\nYangi qiymatni yozing (faqat raqam). Bekor: /cancel")
    await c.answer()


@admin_r.message(Adm.num, F.text.regexp(r"^\d+$"))
async def a_num(m: Message, state: FSMContext):
    key = (await state.get_data())["key"]
    db.S()[key] = int(m.text)
    db.save()
    await state.clear()
    text, kb = admin_panel()
    await m.answer("✅ Saqlandi\n\n" + text, reply_markup=kb)


@admin_r.message(Adm.num)
async def a_num_bad(m: Message):
    await m.answer("Faqat raqam yuboring yoki /cancel")


@admin_r.callback_query(F.data.startswith("sets:"))
async def a_sets(c: CallbackQuery, state: FSMContext):
    key = c.data[5:]
    await state.set_state(Adm.text)
    await state.update_data(key=key)
    await c.message.answer(f"{TXT[key]}\nHozir: {db.S()[key]}\n\nYangi matnni yuboring. Bekor: /cancel")
    await c.answer()


@admin_r.message(Adm.text, F.text)
async def a_text(m: Message, state: FSMContext):
    key = (await state.get_data())["key"]
    db.S()[key] = m.text.strip()
    db.save()
    await state.clear()
    text, kb = admin_panel()
    await m.answer("✅ Saqlandi\n\n" + text, reply_markup=kb)


@admin_r.callback_query(F.data == "adm:give")
async def a_give(c: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.give)
    await c.message.answer(
        "💰 Format: <code>user_id summa</code>\nMasalan: <code>123456789 50000</code>\n"
        "Manfiy summa balansdan ayiradi. Bekor: /cancel"
    )
    await c.answer()


@admin_r.message(Adm.give, F.text.regexp(r"^\d+ -?\d+$"))
async def a_give_do(m: Message, state: FSMContext):
    uid, amount = (int(x) for x in m.text.split())
    if str(uid) not in db.data["users"]:
        return await m.answer("Bunday foydalanuvchi yo'q. Qayta yuboring yoki /cancel")
    u = db.user(uid)
    u["balance"] += amount
    db.save()
    await state.clear()
    await m.answer(f"✅ Yangi balans: {money(u['balance'])}")
    await notify(m.bot, uid, f"💰 Balansingiz o'zgardi: {'+' if amount >= 0 else ''}{money(amount)}")


@admin_r.callback_query(F.data == "adm:cast")
async def a_cast(c: CallbackQuery, state: FSMContext):
    await state.set_state(Adm.cast)
    await c.message.answer("Hamma foydalanuvchilarga yuboriladigan xabarni yuboring.\nBekor: /cancel")
    await c.answer()


@admin_r.message(Adm.cast)
async def a_cast_do(m: Message, state: FSMContext):
    await state.clear()
    note = await m.answer("⏳ Yuborilmoqda...")
    ok = 0
    users = list(db.data["users"])
    for uid in users:
        try:
            await m.copy_to(int(uid))
            ok += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    await note.edit_text(f"Yuborildi: {ok}/{len(users)}")


@admin_r.callback_query(F.data == "adm:vip")
async def a_vip_start(c: CallbackQuery, state: FSMContext):
    bots = list(db.data["bots"].items())
    if not bots:
        return await c.answer("Hali botlar yaratilmagan", show_alert=True)
    kb = InlineKeyboardBuilder()
    for token, b in bots[-50:]:
        kb.button(text=f"{'🎬' if b['type']=='kino' else '🎌'} @{b['username']}", callback_data=f"avbot:{b['username']}")
    kb.button(text="Orqaga", callback_data="adm:home"); kb.adjust(1)
    await c.message.edit_text("VIP beriladigan botni tanlang:", reply_markup=kb.as_markup())
    await c.answer()


@admin_r.callback_query(F.data.startswith("adm:kind:"))
async def a_kind(c: CallbackQuery):
    kind = c.data.rsplit(":", 1)[-1]
    kb = InlineKeyboardBuilder()
    found = [(t,b) for t,b in db.data["bots"].items() if b["type"] == kind]
    for token,b in found[-40:]:
        kb.button(text=f"@{b['username']} · {icon(b)}", url=f"https://t.me/{b['username']}")
    kb.button(text="Orqaga", callback_data="adm:home"); kb.adjust(1)
    title = TYPES.get(kind, ("", kind))[1]
    await c.message.edit_text(f"{title} botlari. Botga kirib /admin buyrug'i orqali kontent boshqaruvini ochishingiz mumkin. VIP va umumiy boshqaruv shu markaziy paneldan bajariladi.", reply_markup=kb.as_markup())
    await c.answer()


@admin_r.callback_query(F.data.startswith("avbot:"))
async def a_vip_bot(c: CallbackQuery, state: FSMContext):
    token, b = db.find(c.data.split(":",1)[1])
    if not b:
        return await c.answer("Bot topilmadi", show_alert=True)
    await state.update_data(vip_token=token)
    await state.set_state(Adm.vip_user)
    await c.message.answer(f"@{b['username']} botida VIP beriladigan foydalanuvchi ID sini yuboring:")
    await c.answer()


@admin_r.message(Adm.vip_user, F.text)
async def a_vip_user(m: Message, state: FSMContext):
    if not m.text.strip().isdigit():
        return await m.answer("Foydalanuvchi ID faqat raqam bo‘lsin.")
    await state.update_data(vip_uid=int(m.text.strip()))
    await state.set_state(Adm.vip_days)
    await m.answer("VIP necha kunga berilsin? Masalan: 30")


@admin_r.message(Adm.vip_days, F.text)
async def a_vip_days(m: Message, state: FSMContext):
    if not m.text.strip().isdigit() or int(m.text.strip()) < 1:
        return await m.answer("Kun sonini 1 yoki undan katta qilib yuboring.")
    d = await state.get_data(); token = d["vip_token"]; uid = d["vip_uid"]; days = int(m.text.strip())
    b = db.data["bots"].get(token)
    if not b:
        await state.clear(); return await m.answer("Bot topilmadi.")
    b.setdefault("vip_users", {})
    old = float(b["vip_users"].get(str(uid), 0) or 0)
    expiry = max(old, time.time()) + days * db.DAY
    b["vip_users"][str(uid)] = expiry
    db.save(); await state.clear()
    await m.answer(f"✅ @{b['username']} botida <code>{uid}</code> foydalanuvchiga VIP {days} kunga berildi.\nTugash sanasi: {db.date(expiry)}")
    try:
        await m.bot.send_message(uid, f"@{b['username']} botida sizga VIP {days} kunga faollashtirildi!")
    except Exception:
        pass


@admin_r.callback_query(F.data.startswith("top:"))
async def a_topup(c: CallbackQuery):
    _, act, tid = c.data.split(":")
    t = db.data["topups"].get(tid)
    if not t or t["status"] != "pending":
        return await c.answer("Bu to'lov allaqachon ko'rib chiqilgan", show_alert=True)
    if act == "ok":
        t["status"] = "ok"
        db.user(t["user"])["balance"] += t["amount"]
        db.data["revenue"] += t["amount"]
        user_msg = f"✅ To'lov tasdiqlandi! Balansingizga {money(t['amount'])} qo'shildi."
        mark = "✅ Tasdiqlandi"
    else:
        t["status"] = "no"
        user_msg = "❌ To'lovingiz rad etildi. Savol bo'lsa, qo'llab-quvvatlashga yozing."
        mark = "❌ Rad etildi"
    db.save()
    try:
        await ui.send_fx(c.bot, t["user"], user_msg, "party" if act == "ok" else None)
    except Exception:
        pass
    await c.message.edit_caption(
        caption=f"{c.message.html_text}\n\n{mark} · {html.escape(c.from_user.full_name)}", reply_markup=None
    )
    await c.answer()


# ================= Jarvis (AI yordamchi) botini birga ishga tushirish =================
JARVIS = Path(__file__).with_name("jarvis.py")


async def run_jarvis():
    """jarvis.py ni alohida jarayon sifatida yoqadi; yiqilsa avtomatik qayta yoqadi.
    Kerak: TELEGRAM_TOKEN va GEMINI_API_KEY (Railway Variables)."""
    if os.environ.get("JARVIS_MANAGED"):  # main.py allaqachon yoqqan
        return
    if not JARVIS.exists() or not os.environ.get("TELEGRAM_TOKEN") or not os.environ.get("GEMINI_API_KEY"):
        logging.info("Jarvis o'chiq (jarvis.py, TELEGRAM_TOKEN yoki GEMINI_API_KEY yo'q).")
        return
    delay = 5
    while True:
        started = time.time()
        proc = await asyncio.create_subprocess_exec(sys.executable, "-u", str(JARVIS))
        try:
            code = await proc.wait()
        except asyncio.CancelledError:
            proc.terminate()
            raise
        logging.warning("Jarvis to'xtadi (kod %s). Qayta yoqilmoqda...", code)
        delay = 5 if time.time() - started > 60 else min(delay * 2, 120)
        await asyncio.sleep(delay)


# ----- Veb panel olib tashlangan: foydalanuvchida qolgan eski pastki tugmani o'chiramiz -----
async def reset_menu_button(bot: Bot, uid: int):
    try:
        await bot.set_chat_menu_button(chat_id=uid, menu_button=MenuButtonDefault())
    except Exception:
        pass


_menu_done: set = set()
_bg: set = set()


async def drop_web_button(handler, event, data):
    u = event.from_user
    if u and event.chat.type == "private" and u.id not in _menu_done:
        _menu_done.add(u.id)
        t = asyncio.create_task(reset_menu_button(event.bot, u.id))
        _bg.add(t)
        t.add_done_callback(_bg.discard)
    return await handler(event, data)


# ================= Ishga tushirish =================
async def main():
    logging.basicConfig(level=logging.INFO)
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(drop_web_button)
    dp.include_router(menu_r)  # menyu tugmalari doim birinchi
    dp.include_router(admin_r)
    dp.include_router(flow_r)
    bot = Bot(BUILDER_TOKEN, default=HTML)
    ui.install(bot)
    wd = asyncio.create_task(watchdog(bot))  # noqa: F841
    jv = asyncio.create_task(run_jarvis())  # noqa: F841
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
