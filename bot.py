"""Bot yasovchi platforma: Kino bot va Anime bot shablonlari, balans, referal, admin panel."""
import asyncio
import html
import logging
import os
import re
import time

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove
from aiogram.utils.keyboard import InlineKeyboardBuilder

import anime
import circle
import db
import kino
from db import money

# Qoʻshimcha botlar uchun Google Gemini (google-genai paketi)
try:
    from google import genai
except Exception:
    genai = None

BUILDER_TOKEN = os.environ["BUILDER_TOKEN"]
ADMINS = {int(x) for x in os.environ.get("ADMIN_IDS", "7461154638").split(",") if x.strip()}
TOKEN_RE = r"^\d{6,}:[\w-]{30,}$"
HTML = DefaultBotProperties(parse_mode=ParseMode.HTML)
TYPES = {
    "kino": ("🎬", "Kino bot"), "anime": ("🎌", "Anime bot"),
    "referat": ("📚", "Referat bot"), "mafia": ("🎭", "Mafia bot"),
    "demo": ("🧾", "Demo chek bot"), "circle": ("🔵", "Yumaloq video bot"),
}
DEFAULT_PRICES = {"kino": 30000, "anime": 40000, "referat": 35000, "mafia": 25000, "demo": 15000, "circle": 20000}
def bot_price(settings: dict, kind: str) -> int:
    return int(settings.get(f"price_{kind}", DEFAULT_PRICES.get(kind, 0)))

# db.py eski bo'lsa ham yangi botlar narxini shu faylning o'zida ta'minlaymiz.
for _kind, _price in DEFAULT_PRICES.items():
    db.S().setdefault(f"price_{_kind}", _price)
db.save()

BTN_NEW = "➕ Yangi bot"
BTN_MY = "🤖 Botlarim"
BTN_TOPUP = "💳 Pul kiritish"
BTN_ACC = "👤 Kabinet"
BTN_REF = "🎁 Bonuslar"
BTN_HELP = "ℹ️ Qo'llanma"
BTN_SUP = "❔ Murojaat"
BTN_ADMIN = "⚙️ Admin panel"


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

class ExtraBot:
    """Yangi bot turlari uchun Dispatcher quruvchi yengil shablon."""

def build_extra_bot(kind: str) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    router = Router()
    sessions: dict[int, set[int]] = {}

    @router.message(CommandStart())
    async def extra_start(m: Message):
        if kind == "referat":
            await m.answer("📚 Referat botiga xush kelibsiz! Mavzu va kerakli tilni yozing. Masalan: 'Quyosh tizimi, o'zbek tilida'.")
        elif kind == "mafia":
            await m.answer("🎭 Mafia o'yini guruhda o'ynaladi. Guruhga qo'shing: /mafia — xona ochish, /join — qo'shilish, /startgame — o'yinni boshlash.")
        else:
            await m.answer("🧾 DEMO CHEK YARATUVCHI\nBu bot faqat namuna ko'rsatadi. Haqiqiy to'lov tasdig'i yoki foydalanish mumkin bo'lgan chek yaratmaydi. /demo buyrug'ini yuboring.")

    if kind == "referat":
        @router.message(F.text & ~F.text.startswith("/"))
        async def make_report(m: Message):
            api_key = os.getenv("GEMINI_API_KEY", "").strip()
            if not api_key:
                return await m.answer("⚠️ Gemini API kaliti topilmadi. Railway → Variables bo'limiga GEMINI_API_KEY qo'shing.")
            if genai is None:
                return await m.answer("⚠️ google-genai kutubxonasi o'rnatilmagan. requirements.txt ga google-genai qo'shing.")
            wait = await m.answer("⏳ Referat tayyorlanmoqda...")
            try:
                client = genai.Client(api_key=api_key)
                prompt = (
                    "Write a well-structured educational report in the same language as the user's request. "
                    "If the user names a language, use that language. Include title, introduction, 3-5 sections, "
                    "conclusion and a short list of suggested sources. Do not invent exact citations. "
                    "Make it original, clear and age-appropriate. Topic/request: " + m.text.strip()
                )
                result = await asyncio.to_thread(
                    client.models.generate_content,
                    model="gemini-3.5-flash-lite",
                    contents=prompt,
                )
                answer = (getattr(result, "text", None) or "").strip()
                if not answer:
                    answer = "Javob bo'sh qaytdi. Mavzuni boshqacha yozib ko'ring."
                # Telegram xabar chegarasi
                for i in range(0, len(answer), 3900):
                    await m.answer(answer[i:i+3900])
                await wait.delete()
            except Exception as e:
                logging.exception("Gemini referat xatosi")
                await wait.edit_text("❌ Referat yaratishda xatolik. API kaliti, model nomi va limitlarni tekshiring.\n" + html.escape(str(e)[:700]))

    elif kind == "mafia":
        @router.message(Command("mafia"))
        async def mafia_room(m: Message):
            if m.chat.type == "private":
                return await m.answer("Bu buyruqni guruhda ishlating.")
            sessions[m.chat.id] = {m.from_user.id}
            await m.answer("🎭 Mafia xonasi ochildi! O'yinchilar /join orqali qo'shilsin. Kamida 4 kishi kerak.")
        @router.message(Command("join"))
        async def mafia_join(m: Message):
            if m.chat.id not in sessions:
                return await m.answer("Avval /mafia buyrug'i bilan xona oching.")
            sessions[m.chat.id].add(m.from_user.id)
            await m.answer(f"✅ {html.escape(m.from_user.full_name)} qo'shildi. O'yinchilar: {len(sessions[m.chat.id])}")
        @router.message(Command("startgame"))
        async def mafia_start_game(m: Message):
            players = sessions.get(m.chat.id)
            if not players:
                return await m.answer("Avval /mafia buyrug'i bilan xona oching.")
            if len(players) < 4:
                return await m.answer("O'yinni boshlash uchun kamida 4 o'yinchi kerak.")
            await m.answer("🎭 O'yin boshlandi! Moderator rollarni ishtirokchilarga alohida va xavfsiz tarzda taqsimlashi mumkin. Ushbu oddiy versiyada rollar avtomatik tarqatilmaydi.")

    else:  # demo chek bot
        @router.message(Command("demo"))
        async def demo_receipt(m: Message):
            await m.answer(
                "<b>══════ DEMO / NAMUNA ══════</b>\n"
                "🧾 TEST HUJJATI — HAQIQIY CHEK EMAS\n"
                "Holat: NAMUNA\nSumma: 0 so'm\nTranzaksiya: DEMO-000000\n"
                "Sana: faqat sinov uchun\n\n"
                "<b>Bu hujjat to'lovni tasdiqlamaydi va moliyaviy dalil sifatida ishlatilmaydi.</b>"
            )
        @router.message(F.text & ~F.text.startswith("/"))
        async def demo_help(m: Message):
            await m.answer("Demo namuna olish uchun /demo yuboring. Haqiqiy chek yoki soxta to'lov tasdig'i yaratilmaydi.")

    dp.include_router(router)
    return dp


tasks: dict[str, asyncio.Task] = {}


def is_running(token: str) -> bool:
    return token in tasks and not tasks[token].done()


async def run_child(token: str):
    b = db.data["bots"][token]
    kind = b["type"]
    module = kino if kind == "kino" else anime if kind == "anime" else circle if kind == "circle" else None
    bot = Bot(token, default=HTML)
    try:
        if module:
            dp = module.build(token)
        else:
            dp = build_extra_bot(kind)
        await dp.start_polling(bot, handle_signals=False)
    except asyncio.CancelledError:
        raise
    except Exception:
        logging.exception("Bot xatosi: @%s", b["username"])
    finally:
        await bot.session.close()


def start_child(token: str):
    if not is_running(token):
        tasks[token] = asyncio.create_task(run_child(token))


async def stop_child(token: str):
    """Child bot pollingni to'liq to'xtatib, task tugashini kutadi."""
    task = tasks.get(token)
    if task is None:
        return
    if not task.done():
        task.cancel()
        try:
            await asyncio.wait_for(task, timeout=10)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
        except Exception:
            logging.exception("Botni to'xtatishda xato: %s", token[:8])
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
                price = bot_price(s, b["type"])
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
                start_child(token)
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
    "🤖 <b>Bot yasash platformasiga xush kelibsiz!</b>\n\n"
    "Bu yerda o'z <b>Kino bot</b> yoki <b>Anime bot</b>ingizni bir necha daqiqada yaratasiz.\n\n"
    "🚀 <b>Nega aynan biz?</b>\n"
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
    await m.answer(WELCOME, reply_markup=menu(uid))


@menu_r.message(Command("cancel"))
async def cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Bekor qilindi.", reply_markup=menu(m.from_user.id))


@menu_r.message(F.text == BTN_NEW)
async def new_bot(m: Message, state: FSMContext):
    await state.clear()
    s = db.S()
    kb = InlineKeyboardBuilder()
    kb.button(text=f"🎬 Kino bot · {money(bot_price(s, 'kino'))}", callback_data="new:kino")
    kb.button(text=f"🎌 Anime bot · {money(bot_price(s, 'anime'))}", callback_data="new:anime")
    kb.button(text=f"📚 Referat bot · {money(bot_price(s, 'referat'))}", callback_data="new:referat")
    kb.button(text=f"🎭 Mafia bot · {money(bot_price(s, 'mafia'))}", callback_data="new:mafia")
    kb.button(text=f"🧾 Demo chek bot · {money(bot_price(s, 'demo'))}", callback_data="new:demo")
    kb.button(text=f"🔵 Yumaloq video bot · {money(bot_price(s, 'circle'))}", callback_data="new:circle")
    kb.button(text="⬅️ Bekor qilish", callback_data="new:cancel")
    kb.adjust(1)
    await m.answer(
        "🚀 <b>Yangi bot yaratish</b>\n\n"
        "Shablonni tanlang:\n\n"
        "🎬 <b>Kino bot:</b> kino kodi yoki nomi bilan qidiruv, top kinolar, majburiy obuna, admin panel.\n"
        "🎌 <b>Anime bot:</b> poster, tavsif va qismlar.\n"
        "📚 <b>Referat bot:</b> Gemini AI yordamida turli tillarda referat yozadi.\n"
        "🎭 <b>Mafia bot:</b> guruhda Mafia o'yinini tashkil qiladi.\n"
        "🧾 <b>Demo chek bot:</b> faqat DEMO deb belgilangan namuna yaratadi.\n"
        "🔵 <b>Yumaloq video bot:</b> oddiy video, GIF va video-fayllarni Telegram yumaloq videosiga aylantiradi.\n\n"
        f"🎁 Kino va Anime botlarda dastlabki <b>{s['trial_days']} kun bepul</b>.\n"
        f"💳 Referat, Mafia va Demo chek botlarda sinov muddati yo'q — birinchi {s['period_days']} kunlik to'lov yaratishda balansdan yechiladi.",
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
        f"👥 Referallar: {u['refs']}"
    )


@menu_r.message(F.text == BTN_TOPUP)
async def topup(m: Message, state: FSMContext):
    await state.clear()
    await state.set_state(T.amount)
    await m.answer(
        "💳 <b>Pul kiritish</b>\n\n"
        f"Kiritmoqchi bo'lgan summani yuboring (so'mda).\nMinimal: {money(db.S()['min_topup'])}\n\n"
        "Bekor qilish: /cancel"
    )


@menu_r.message(F.text == BTN_REF)
async def referral(m: Message, state: FSMContext):
    await state.clear()
    uid = m.from_user.id
    me = await m.bot.get_me()
    await m.answer(
        "👥 <b>Referal tizimi</b>\n\n"
        f"Taklif qilingan har bir do'stingiz uchun <b>{money(db.S()['ref_bonus'])}</b> olasiz.\n\n"
        f"🔗 Sizning havolangiz:\n<code>https://t.me/{me.username}?start=ref_{uid}</code>\n\n"
        f"👥 Takliflaringiz: {db.user(uid)['refs']}"
    )


@menu_r.message(F.text == BTN_HELP)
async def guide(m: Message, state: FSMContext):
    await state.clear()
    s = db.S()
    await m.answer(
        "📖 <b>Qo'llanma</b>\n\n"
        "1️⃣ @BotFather ga kirib, /newbot orqali yangi bot oching va tokenni oling.\n"
        f"2️⃣ «{BTN_NEW}» → shablonni tanlang → tokenni yuboring.\n"
        "3️⃣ Botingizga kirib /admin yozing: kino yoki anime qo'shing, majburiy obuna va adminlarni sozlang.\n\n"
        f"💰 Kino va Anime botlarda dastlabki {s['trial_days']} kun bepul. Referat, Mafia va Demo chek botlarda sinov muddati yo'q; birinchi davr to'lovi bot yaratilganda olinadi.\n"
        f"Keyin har {s['period_days']} kunda narx avtomatik yechiladi (Kino: {money(bot_price(s, 'kino'))}, Anime: {money(bot_price(s, 'anime'))}, Referat: {money(bot_price(s, 'referat'))}, Mafia: {money(bot_price(s, 'mafia'))}, Demo: {money(bot_price(s, 'demo'))}).\n"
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
        f"💰 Narx: {money(bot_price(s, b['type']))} / {s['period_days']} kun\n"
        f"👥 Foydalanuvchilar: {len(b['users'])}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🔄 Uzaytirish", callback_data=f"ext:{b['username']}")
    kb.button(text="🗑 O'chirish", callback_data=f"rm:{b['username']}")
    kb.button(text="⬅️ Orqaga", callback_data="mb:list")
    kb.adjust(2, 1)
    return text, kb.as_markup()


@flow_r.callback_query(F.data.startswith("new:"))
async def new_cb(c: CallbackQuery, state: FSMContext):
    kind = c.data[4:]
    if kind == "cancel":
        await state.clear()
        await c.message.edit_text("Bekor qilindi.")
        return await c.answer()
    uid = c.from_user.id
    limit = db.S()["max_bots"]
    if uid not in ADMINS and len(db.bots_of(uid)) >= limit:
        return await c.answer(f"❌ Limit: eng ko'pi bilan {limit} ta bot yaratish mumkin.", show_alert=True)
    await state.set_state(B.token)
    await state.update_data(kind=kind)
    emoji, name = TYPES[kind]
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Bekor qilish", callback_data="new:cancel")
    await c.message.edit_text(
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
    kind = (await state.get_data())["kind"]
    if token in db.data["bots"]:
        return await m.answer("Bu bot allaqachon ulangan.")
    no_trial = kind in {"referat", "demo", "mafia", "circle"}
    price = bot_price(db.S(), kind)
    owner = db.user(m.from_user.id)
    if no_trial and owner["balance"] < price:
        return await m.answer(
            f"❌ Bu bot turida sinov muddati yo'q. Yaratish uchun balansingizda kamida {money(price)} bo'lishi kerak.\n"
            f"Hozirgi balans: {money(owner['balance'])}.\n"
            f"«{BTN_TOPUP}» bo'limidan hisobingizni to'ldiring, so'ng tokenni qayta yuboring."
        )
    try:
        await m.delete()  # tokenni chatdan o'chiramiz
    except Exception:
        pass
    try:
        test = Bot(token)
        try:
            me = await test.get_me()
        finally:
            await test.session.close()
    except Exception:
        return await m.answer("❌ Token noto'g'ri. Qayta yuboring yoki /cancel")
    b = db.make_bot(m.from_user.id, kind, me.username)
    if no_trial:
        # Referat, demo-chek va Mafia botlarda bepul sinov yo'q:
        # birinchi davr haqi oldindan olinadi.
        owner["balance"] -= price
        b["expires"] = time.time() + db.S()["period_days"] * db.DAY
    db.data["bots"][token] = b
    db.save()
    start_child(token)
    await state.clear()
    emoji, name = TYPES[kind]
    period_info = (
        f"💳 Sinov muddati yo'q. Birinchi {db.S()['period_days']} kunlik to'lov: {money(price)} (balansdan yechildi).\n"
        f"📅 Keyingi to'lov sanasi: {db.date(b['expires'])}."
        if no_trial else f"🎁 Bepul muddat: {db.date(b['expires'])} gacha."
    )
    await m.answer(
        f"✅ {emoji} <b>@{me.username}</b> tayyor!\n\n"
        f"{period_info}\n\n"
        f"Endi @{me.username} ga kiring va <b>/admin</b> yozing: "
        f"{'kinolarni' if kind == 'kino' else 'animelarni'} qo'shing.",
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
    price = bot_price(s, b["type"])
    u = db.user(c.from_user.id)
    if u["balance"] < price:
        return await c.answer(
            f"❌ Balans yetarli emas.\nKerak: {money(price)}\nBalansingiz: {money(u['balance'])}", show_alert=True
        )
    u["balance"] -= price
    b["expires"] = max(time.time(), b["expires"]) + s["period_days"] * db.DAY
    b["notified"] = b["warned"] = False
    db.save()
    start_child(token)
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
    kb.button(text="⬅️ Yo'q", callback_data=f"mb:{b['username']}")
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
    await c.message.edit_text("🗑 O'chirildi.\n\n" + text, reply_markup=kb)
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
        "💳 <b>To'lov ma'lumotlari</b>\n\n"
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
        f"💳 <b>Yangi to'lov #{tid}</b>\n"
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
    "price_kino": "🎬 Kino bot narxi",
    "price_anime": "🎌 Anime bot narxi",
    "price_referat": "📚 Referat bot narxi",
    "price_mafia": "🎭 Mafia bot narxi",
    "price_demo": "🧾 Demo chek bot narxi",
    "price_circle": "🔵 Yumaloq video bot narxi",
    "period_days": "📅 Davr (kun)",
    "trial_days": "🎁 Sinov (kun)",
    "max_bots": "🤖 Bot limiti",
    "ref_bonus": "👥 Referal bonus",
    "min_topup": "💳 Minimal to'lov",
}
TXT = {"card": "💳 Karta ma'lumoti", "support": "🛟 Aloqa"}


def admin_panel():
    s = db.S()
    lines = [f"{label}: <b>{s[k]}</b>" for k, label in NUM.items()]
    lines += [f"{label}: <b>{html.escape(str(s[k]))}</b>" for k, label in TXT.items()]
    kb = InlineKeyboardBuilder()
    for k, label in NUM.items():
        kb.button(text=label, callback_data=f"set:{k}")
    for k, label in TXT.items():
        kb.button(text=label, callback_data=f"sets:{k}")
    kb.button(text="📊 Statistika", callback_data="adm:stats")
    kb.button(text="📋 Botlar", callback_data="adm:bots")
    kb.button(text="💰 Balans berish", callback_data="adm:give")
    kb.button(text="📣 Rassilka", callback_data="adm:cast")
    kb.button(text="💎 VIP boshqaruvi", callback_data="adm:vip")
    kb.button(text="🎬 Kino adminlari", callback_data="adm:kind:kino")
    kb.button(text="🎌 Anime adminlari", callback_data="adm:kind:anime")
    kb.button(text="📚 Referat botlari", callback_data="adm:kind:referat")
    kb.button(text="🎭 Mafia botlari", callback_data="adm:kind:mafia")
    kb.button(text="🧾 Demo botlari", callback_data="adm:kind:demo")
    kb.adjust(2)
    return "⚙️ <b>Boshqaruv paneli</b>\n\n" + "\n".join(lines), kb.as_markup()


def back_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Orqaga", callback_data="adm:home")
    return kb.as_markup()


@admin_r.message(Command("admin"))
@admin_r.message(F.text == BTN_ADMIN)
async def a_panel(m: Message, state: FSMContext):
    await state.clear()
    kb = ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="📊 Statistika"), KeyboardButton(text="📋 Botlar")],
        [KeyboardButton(text="💎 VIP boshqaruvi"), KeyboardButton(text="🎬 Kino adminlari")],
        [KeyboardButton(text="🎌 Anime adminlari"), KeyboardButton(text="📚 Referat botlari")],
        [KeyboardButton(text="🎭 Mafia botlari"), KeyboardButton(text="🧾 Demo botlari")],
        [KeyboardButton(text="⚙️ Sozlamalar")],
        [KeyboardButton(text="⬅️ Asosiy menyu")]
    ], resize_keyboard=True)
    await m.answer("⁠", reply_markup=kb)


@admin_r.message(F.text == "⬅️ Asosiy menyu")
async def admin_back_main(m: Message):
    await m.answer("Asosiy menyu", reply_markup=menu(m.from_user.id))

@admin_r.message(F.text == "📊 Statistika")
async def admin_stats_keyboard(m: Message):
    bots = list(db.data["bots"].values())
    pending = sum(1 for t in db.data["topups"].values() if t["status"] == "pending")
    await m.answer("📊 <b>Statistika</b>\n\n"
        f"👥 Foydalanuvchilar: {len(db.data['users'])}\n"
        f"🎬 Kino botlar: {sum(b['type']=='kino' for b in bots)}\n"
        f"🎌 Anime botlar: {sum(b['type']=='anime' for b in bots)}\n"
        f"📚 Referat botlar: {sum(b['type']=='referat' for b in bots)}\n"
        f"🎭 Mafia botlar: {sum(b['type']=='mafia' for b in bots)}\n"
        f"🧾 Demo botlar: {sum(b['type']=='demo' for b in bots)}\n"
        f"🔵 Yumaloq video botlar: {sum(b['type']=='circle' for b in bots)}\n"
        f"🟢 Faol botlar: {sum(active(b) for b in bots)}\n"
        f"💳 Kutilayotgan toʻlovlar: {pending}\n💰 Jami tushum: {money(db.data['revenue'])}")

@admin_r.message(F.text == "📋 Botlar")
async def admin_bots_keyboard(m: Message):
    bots = list(db.data["bots"].values())
    lines = [f"{icon(b)} {TYPES[b['type']][0]} @{b['username']} — egasi <code>{b['owner']}</code>" for b in bots[-50:]]
    await m.answer("📋 <b>Botlar</b>\n\n" + ("\n".join(lines) if lines else "Hozircha bot yoʻq."))

@admin_r.message(F.text == "💎 VIP boshqaruvi")
async def admin_vip_keyboard(m: Message):
    kb = InlineKeyboardBuilder()
    for b in list(db.data["bots"].values())[-50:]:
        kb.button(text=f"{'🎬' if b['type']=='kino' else '🎌'} @{b['username']}", callback_data=f"avbot:{b['username']}")
    kb.adjust(1)
    await m.answer("VIP beriladigan botni tanlang:", reply_markup=kb.as_markup())

@admin_r.message(F.text == "🎬 Kino adminlari")
async def admin_kino_keyboard(m: Message):
    await m.answer("🎬 Kino botlarining admin, statistika, foydalanuvchi va majburiy obuna boshqaruvi har bir Kino botining ⚙️ Admin panelida mavjud.")

@admin_r.message(F.text == "🎌 Anime adminlari")
async def admin_anime_keyboard(m: Message):
    await m.answer("🎌 Anime botlarining admin, statistika, foydalanuvchi va majburiy obuna boshqaruvi har bir Anime botining ⚙️ Admin panelida mavjud.")

@admin_r.message(F.text == "📚 Referat botlari")
@admin_r.message(F.text == "🎭 Mafia botlari")
@admin_r.message(F.text == "🧾 Demo botlari")
@admin_r.message(F.text == "🔵 Yumaloq video botlari")
async def admin_extra_bots_keyboard(m: Message):
    kind = {"📚 Referat botlari": "referat", "🎭 Mafia botlari": "mafia", "🧾 Demo botlari": "demo", "🔵 Yumaloq video botlari": "circle"}[m.text]
    found = [b for b in db.data["bots"].values() if b["type"] == kind]
    lines = [f"{icon(b)} @{b['username']}" for b in found]
    await m.answer(TYPES[kind][1] + "\n\n" + ("\n".join(lines) if lines else "Hozircha yo'q."))

@admin_r.message(F.text == "⚙️ Sozlamalar")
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
        "📊 <b>Statistika</b>\n\n"
        f"👥 Foydalanuvchilar: {len(db.data['users'])}\n"
        f"🎬 Kino botlar: {sum(b['type'] == 'kino' for b in bots)}\n"
        f"🎌 Anime botlar: {sum(b['type'] == 'anime' for b in bots)}\n"
        f"🟢 Faol: {sum(active(b) for b in bots)}\n"
        f"💳 Kutilayotgan to'lovlar: {pending}\n"
        f"💰 Jami kiritilgan: {money(db.data['revenue'])}"
    )
    await c.message.edit_text(text, reply_markup=back_kb())
    await c.answer()


@admin_r.callback_query(F.data == "adm:bots")
async def a_bots(c: CallbackQuery):
    kb = InlineKeyboardBuilder()
    for b in list(db.data["bots"].values())[-30:]:
        kb.button(text=f"{icon(b)} {TYPES[b['type']][0]} @{b['username']}", callback_data=f"tg:{b['username']}")
    kb.button(text="⬅️ Orqaga", callback_data="adm:home")
    kb.adjust(1)
    await c.message.edit_text(
        "📋 Botni bosing: bloklash / ochish\n🟢 faol  🔴 muddati tugagan  ⛔ bloklangan",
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
    await c.message.answer("📣 Hamma foydalanuvchilarga yuboriladigan xabarni yuboring.\nBekor: /cancel")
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
    await note.edit_text(f"📣 Yuborildi: {ok}/{len(users)}")


@admin_r.callback_query(F.data == "adm:vip")
async def a_vip_start(c: CallbackQuery, state: FSMContext):
    bots = list(db.data["bots"].items())
    if not bots:
        return await c.answer("Hali botlar yaratilmagan", show_alert=True)
    kb = InlineKeyboardBuilder()
    for token, b in bots[-50:]:
        kb.button(text=f"{'🎬' if b['type']=='kino' else '🎌'} @{b['username']}", callback_data=f"avbot:{b['username']}")
    kb.button(text="⬅️ Orqaga", callback_data="adm:home"); kb.adjust(1)
    await c.message.edit_text("💎 VIP beriladigan botni tanlang:", reply_markup=kb.as_markup())
    await c.answer()


@admin_r.callback_query(F.data.startswith("adm:kind:"))
async def a_kind(c: CallbackQuery):
    kind = c.data.rsplit(":", 1)[-1]
    kb = InlineKeyboardBuilder()
    found = [(t,b) for t,b in db.data["bots"].items() if b["type"] == kind]
    for token,b in found[-40:]:
        kb.button(text=f"@{b['username']} · {icon(b)}", url=f"https://t.me/{b['username']}")
    kb.button(text="⬅️ Orqaga", callback_data="adm:home"); kb.adjust(1)
    title = TYPES.get(kind, ("🤖", kind))[1]
    await c.message.edit_text(f"{title} botlari. Botga kirib /admin buyrug'i orqali kontent boshqaruvini ochishingiz mumkin. VIP va umumiy boshqaruv shu markaziy paneldan bajariladi.", reply_markup=kb.as_markup())
    await c.answer()


@admin_r.callback_query(F.data.startswith("avbot:"))
async def a_vip_bot(c: CallbackQuery, state: FSMContext):
    token, b = db.find(c.data.split(":",1)[1])
    if not b:
        return await c.answer("Bot topilmadi", show_alert=True)
    await state.update_data(vip_token=token)
    await state.set_state(Adm.vip_user)
    await c.message.answer(f"💎 @{b['username']} botida VIP beriladigan foydalanuvchi ID sini yuboring:")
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
        await m.bot.send_message(uid, f"💎 @{b['username']} botida sizga VIP {days} kunga faollashtirildi!")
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
    await notify(c.bot, t["user"], user_msg)
    await c.message.edit_caption(
        caption=f"{c.message.html_text}\n\n{mark} · {html.escape(c.from_user.full_name)}", reply_markup=None
    )
    await c.answer()


# ================= Ishga tushirish =================
async def main():
    logging.basicConfig(level=logging.INFO)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(menu_r)  # menyu tugmalari doim birinchi
    dp.include_router(admin_r)
    dp.include_router(flow_r)
    bot = Bot(BUILDER_TOKEN, default=HTML)
    wd = asyncio.create_task(watchdog(bot))  # noqa: F841
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
