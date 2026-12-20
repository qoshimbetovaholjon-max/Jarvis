"""MAFIA BOT shabloni: Telegram guruhida mafia o'yini.

Guruhda /game -> ro'yxat ochiladi -> o'yinchilar «✅ Qo'shilish» orqali botga o'tib ro'yxatdan o'tadi ->
tun (mafiya, komissar, shifokor shaxsiy chatda tanlaydi) -> kun (muhokama va ovoz berish) -> g'olib aniqlanadi.
"""
import asyncio
import html
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import common
import db
import mafia_game as mg
from common import bot_rec, is_admin

log = logging.getLogger("mafia")

REG_SECONDS = 60
NIGHT_SECONDS = 40
DISCUSS_SECONDS = 30
VOTE_SECONDS = 40
MAX_PLAYERS = 20

RULES = (
    "📖 <b>Mafia qoidalari</b>\n\n"
    "👥 O'yin guruhda o'ynaladi. Guruhga botni qo'shing va <b>/game</b> yozing.\n\n"
    "🕴 <b>Mafiya</b>: har tuni bitta odamni o'ldiradi.\n"
    "🕵️ <b>Komissar</b>: har tuni bittasini tekshiradi (mafiyami yoki yo'qmi).\n"
    "👨‍⚕️ <b>Shifokor</b>: har tuni bittasini o'limdan saqlaydi.\n"
    "👨‍🌾 <b>Tinch aholi</b>: kunduzi mafiyani topib, ovoz bilan haydaydi.\n\n"
    "🌙 <b>Tun</b>: maxsus rollar bot bilan shaxsiy chatda tanlov qiladi.\n"
    "☀️ <b>Kun</b>: hamma muhokama qiladi, so'ng ovoz beradi. Eng ko'p ovoz olgan o'yinchi o'yindan chiqadi.\n\n"
    "🏆 Mafiya soni qolganlarga tenglashsa mafiya yutadi; barcha mafiya topilsa shahar yutadi.\n\n"
    "Buyruqlar (guruhda): /game · /stop · /extend"
)


class MF(StatesGroup):
    minp = State()


@dataclass
class Ctl:
    game: mg.Game
    deadline: float = 0.0
    reg_msg: int = 0
    vote_msg: int = 0
    start_now: asyncio.Event = field(default_factory=asyncio.Event)
    night_ev: asyncio.Event = field(default_factory=asyncio.Event)
    vote_ev: asyncio.Event = field(default_factory=asyncio.Event)
    dm: dict = field(default_factory=dict)
    fails: int = 0
    task: Optional[asyncio.Task] = None


def menu(b: dict, uid: int):
    rows = [[KeyboardButton(text="📖 Qoidalar"), KeyboardButton(text="➕ Guruhga qo'shish")]]
    if is_admin(b, uid):
        rows.append([KeyboardButton(text="⚙️ Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def panel(b: dict):
    text = (
        "⚙️ <b>Mafia bot boshqaruvi</b>\n\n"
        f"🎮 O'yinlar: {b.get('games', 0)}\n"
        f"👥 Foydalanuvchilar: {len(b['users'])}\n"
        f"👤 Minimal o'yinchilar: {b.get('min_players', 4)}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="👤 Minimal o'yinchilar", callback_data="mf:min")
    common.common_buttons(kb)
    kb.adjust(2)
    return text, kb.as_markup()


def mention(p) -> str:
    return f'<a href="tg://user?id={p.uid}">{html.escape(p.name)}</a>'


def listing(players) -> str:
    return "\n".join(f"{i}. {mention(p)}" for i, p in enumerate(players, 1))


def build(token: str) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    ctls: dict = {}

    def min_players() -> int:
        return int(bot_rec(token).get("min_players", 4))

    def username() -> str:
        return bot_rec(token)["username"]

    # ---------- yordamchilar ----------
    async def say(bot: Bot, ctl: Ctl, text: str, **kw):
        """Guruhga yozadi. Guruhga ketma-ket yozib bo'lmasa o'yin to'xtatiladi."""
        try:
            msg = await bot.send_message(ctl.game.chat_id, text, **kw)
            ctl.fails = 0
            return msg
        except Exception as e:
            ctl.fails += 1
            log.warning("Guruhga yozib bo'lmadi: %s", e)
            if ctl.fails >= 3:
                raise RuntimeError("Guruhga yozib bo'lmayapti")
            return None

    async def dm(bot: Bot, uid: int, text: str, **kw):
        try:
            return await bot.send_message(uid, text, **kw)
        except Exception:
            return None

    def join_kb(chat_id: int):
        kb = InlineKeyboardBuilder()
        kb.button(text="✅ Qo'shilish", url=f"https://t.me/{username()}?start=join_{chat_id}")
        kb.button(text="▶️ Boshlash", callback_data=f"mf:go:{chat_id}")
        kb.adjust(1)
        return kb.as_markup()

    def reg_text(ctl: Ctl) -> str:
        g = ctl.game
        left = max(0, int(ctl.deadline - time.monotonic()))
        names = listing(g.players.values()) or "—"
        return (
            "🎭 <b>Mafia: ro'yxat ochiq!</b>\n\n"
            f"👥 O'yinchilar ({len(g.players)}):\n{names}\n\n"
            f"⏳ Qolgan vaqt: <b>{left}</b> soniya\n"
            f"Kamida <b>{min_players()}</b> kishi kerak.\n\n"
            "«✅ Qo'shilish» ni bosing: bot sizni shaxsiy chatga olib boradi."
        )

    async def refresh_reg(bot: Bot, ctl: Ctl):
        try:
            await bot.edit_message_text(
                reg_text(ctl), chat_id=ctl.game.chat_id, message_id=ctl.reg_msg,
                reply_markup=join_kb(ctl.game.chat_id),
            )
        except Exception:
            pass

    def target_kb(g: mg.Game, actor: mg.Player):
        kb = InlineKeyboardBuilder()
        for p in g.alive():
            if actor.role == mg.MAFIA and p.role == mg.MAFIA:
                continue
            if actor.role == mg.KOM and p.uid == actor.uid:
                continue
            if actor.role == mg.DOC and p.uid == g.last_saved:
                continue
            kb.button(text=f"👤 {p.name[:30]}", callback_data=f"na:{g.chat_id}:{p.uid}")
        kb.adjust(1)
        return kb.as_markup()

    def vote_kb(g: mg.Game):
        counts = g.vote_counts()
        kb = InlineKeyboardBuilder()
        for p in g.alive():
            n = counts.get(p.uid, 0)
            kb.button(text=f"{p.name[:26]} · {n}" if n else p.name[:30], callback_data=f"vt:{g.chat_id}:{p.uid}")
        kb.button(text="🤐 Hech kim", callback_data=f"vt:{g.chat_id}:0")
        kb.adjust(2)
        return kb.as_markup()

    async def can_manage(bot: Bot, ctl: Ctl, uid: int) -> bool:
        if uid == ctl.game.starter or is_admin(bot_rec(token), uid):
            return True
        try:
            m = await bot.get_chat_member(ctl.game.chat_id, uid)
            return m.status in ("administrator", "creator")
        except Exception:
            return False

    # ---------- o'yin sikli ----------
    async def run_game(bot: Bot, ctl: Ctl):
        g = ctl.game
        try:
            # 1) ro'yxat
            while True:
                left = ctl.deadline - time.monotonic()
                if left <= 0 or ctl.start_now.is_set() or len(g.players) >= MAX_PLAYERS:
                    break
                try:
                    await asyncio.wait_for(ctl.start_now.wait(), timeout=min(8, left))
                except asyncio.TimeoutError:
                    pass
                await refresh_reg(bot, ctl)
            if len(g.players) < min_players():
                await say(bot, ctl, f"😔 O'yinchilar yetarli emas ({len(g.players)}/{min_players()}). O'yin bekor qilindi.\nQayta boshlash: /game")
                try:
                    await bot.edit_message_reply_markup(chat_id=g.chat_id, message_id=ctl.reg_msg, reply_markup=None)
                except Exception:
                    pass
                return

            # 2) boshlanish
            g.assign_roles()
            b = bot_rec(token)
            b["games"] = b.get("games", 0) + 1
            db.touch()
            try:
                await bot.edit_message_reply_markup(chat_id=g.chat_id, message_id=ctl.reg_msg, reply_markup=None)
            except Exception:
                pass
            plan = mg.role_plan(len(g.players))
            await say(
                bot, ctl,
                "🎬 <b>O'yin boshlandi!</b>\n\n"
                f"👥 O'yinchilar: {len(g.players)}\n"
                f"🕴 Mafiya: {plan.count(mg.MAFIA)} · 🕵️ Komissar: {plan.count(mg.KOM)} · "
                f"👨‍⚕️ Shifokor: {plan.count(mg.DOC)} · 👨‍🌾 Tinch: {plan.count(mg.CIV)}\n\n"
                "Rollar shaxsiy chatga yuborildi. Botni tekshirib chiqing!",
            )
            for p in g.players.values():
                emoji, title, desc = mg.ROLES[p.role]
                text = f"🎭 <b>Sizning rolingiz: {emoji} {title}</b>\n\n{desc}"
                if p.role == mg.MAFIA:
                    mates = [q for q in g.players.values() if q.role == mg.MAFIA and q.uid != p.uid]
                    if mates:
                        text += "\n\n🕴 Sheriklaringiz: " + ", ".join(html.escape(q.name) for q in mates)
                await dm(bot, p.uid, text)
            await asyncio.sleep(5)

            # 3) tun / kun sikli
            winner = None
            while not winner:
                await night(bot, ctl)
                winner = g.check_win()
                if winner:
                    break
                await day(bot, ctl)
                winner = g.check_win()
            await finish(bot, ctl, winner)
        except asyncio.CancelledError:
            await say(bot, ctl, "🛑 O'yin to'xtatildi.")
            raise
        except Exception:
            log.exception("Mafia o'yinida xatolik")
            try:
                await bot.send_message(g.chat_id, "⚠️ O'yinda xatolik yuz berdi, o'yin to'xtatildi. Qayta: /game")
            except Exception:
                pass
        finally:
            g.phase = "over"
            ctls.pop(g.chat_id, None)

    async def night(bot: Bot, ctl: Ctl):
        g = ctl.game
        g.start_night()
        ctl.night_ev.clear()
        ctl.dm = {}
        await say(
            bot, ctl,
            f"🌙 <b>{g.day}-tun</b>\n\nShahar uyquga ketdi... Mafiya, komissar va shifokor harakat qilmoqda.\n"
            f"⏳ {NIGHT_SECONDS} soniya.",
        )
        prompts = {
            mg.MAFIA: "🔫 <b>Mafiya:</b> kimni o'ldirasiz?",
            mg.KOM: "🔍 <b>Komissar:</b> kimni tekshirasiz?",
            mg.DOC: "💊 <b>Shifokor:</b> kimni davolaysiz?",
        }
        for p in g.night_actors():
            msg = await dm(bot, p.uid, prompts[p.role], reply_markup=target_kb(g, p))
            if msg:
                ctl.dm[p.uid] = msg
        try:
            await asyncio.wait_for(ctl.night_ev.wait(), timeout=NIGHT_SECONDS)
        except asyncio.TimeoutError:
            pass
        res = g.resolve_night()
        for uid, msg in ctl.dm.items():
            try:
                await msg.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
        if res["check"]:
            tid, is_mafia = res["check"]
            kom = next((p for p in g.players.values() if p.role == mg.KOM), None)
            if kom:
                tname = html.escape(g.players[tid].name)
                await dm(bot, kom.uid, f"🔍 Tekshiruv natijasi: <b>{tname}</b> — " + ("🕴 MAFIYA!" if is_mafia else "👨‍🌾 mafiya emas."))

        text = f"☀️ <b>{g.day}-kun boshlandi</b>\n\n"
        if res["killed"] is not None:
            p = g.players[res["killed"]]
            emoji, title, _ = mg.ROLES[p.role]
            text += f"💀 Kechasi mafiya <b>{mention(p)}</b> ni o'ldirdi.\nU {emoji} <b>{title}</b> edi."
        elif res["saved"]:
            text += "💊 Shifokor kimnidir o'limdan saqlab qoldi! Hech kim o'lmadi."
        else:
            text += "😴 Tinch tun. Hech kim o'lmadi."
        await say(bot, ctl, text)

    async def day(bot: Bot, ctl: Ctl):
        g = ctl.game
        await say(
            bot, ctl,
            f"👥 <b>Tirik o'yinchilar ({len(g.alive())}):</b>\n{listing(g.alive())}\n\n"
            f"💬 Muhokama: <b>{DISCUSS_SECONDS}</b> soniya. Kim mafiya?",
        )
        await asyncio.sleep(DISCUSS_SECONDS)
        g.start_vote()
        ctl.vote_ev.clear()
        msg = await say(
            bot, ctl, f"🗳 <b>Ovoz berish!</b> ({VOTE_SECONDS} soniya)\nKimni o'yindan chiqaramiz?",
            reply_markup=vote_kb(g),
        )
        ctl.vote_msg = msg.message_id if msg else 0
        try:
            await asyncio.wait_for(ctl.vote_ev.wait(), timeout=VOTE_SECONDS)
        except asyncio.TimeoutError:
            pass
        if ctl.vote_msg:
            try:
                await bot.edit_message_reply_markup(chat_id=g.chat_id, message_id=ctl.vote_msg, reply_markup=None)
            except Exception:
                pass
        target = g.tally()
        if target is None:
            await say(bot, ctl, "🤝 Ovozlar teng yoki hech kim tanlanmadi. Bugun hech kim chiqmaydi.")
        else:
            p = g.players[target]
            g.execute(target)
            emoji, title, _ = mg.ROLES[p.role]
            await say(bot, ctl, f"⚖️ Xalq qarori: <b>{mention(p)}</b> o'yindan chiqdi.\nU {emoji} <b>{title}</b> edi.")

    async def finish(bot: Bot, ctl: Ctl, winner: str):
        g = ctl.game
        g.phase = "over"
        head = "🏆 <b>MAFIYA g'alaba qozondi!</b> 🕴" if winner == "mafia" else "🏆 <b>SHAHAR g'alaba qozondi!</b> 🎉"
        lines = []
        for p in g.players.values():
            emoji, title, _ = mg.ROLES[p.role]
            lines.append(f"{'🟢' if p.alive else '💀'} {mention(p)} — {emoji} {title}")
        await say(bot, ctl, f"{head}\n\n" + "\n".join(lines) + "\n\n🎮 Yangi o'yin: /game")

    # ---------- Admin ----------
    admin_r = Router()
    only_admin = lambda e: bool(e.from_user) and is_admin(bot_rec(token), e.from_user.id)  # noqa: E731
    admin_r.message.filter(only_admin)
    admin_r.callback_query.filter(only_admin)
    common.add_admin(admin_r, token, panel)

    @admin_r.callback_query(F.data == "mf:min")
    async def ask_min(c: CallbackQuery, state: FSMContext):
        await state.set_state(MF.minp)
        await c.message.answer("👤 Minimal o'yinchilar sonini yuboring (3 dan 20 gacha).\nBekor: /cancel")
        await c.answer()

    @admin_r.message(MF.minp, F.text.regexp(r"^\d+$"))
    async def set_min(m: Message, state: FSMContext):
        n = int(m.text)
        if not 3 <= n <= 20:
            return await m.answer("3 dan 20 gacha son yuboring.")
        bot_rec(token)["min_players"] = n
        db.save()
        await state.clear()
        await m.answer(f"✅ Minimal o'yinchilar: {n}")

    # ---------- Foydalanuvchi ----------
    user_r = Router()
    common.add_user(user_r, token, menu)
    GROUP = F.chat.type.in_({"group", "supergroup"})
    PRIVATE = F.chat.type == "private"

    @user_r.message(CommandStart(), PRIVATE)
    async def start(m: Message, command: CommandObject):
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        arg = command.args or ""
        if arg.startswith("join_"):
            return await join(m, arg[5:])
        if not await common.gate(m.bot, b, m.from_user.id, m):
            return
        await m.answer(b["greeting"], reply_markup=menu(b, m.from_user.id))

    async def join(m: Message, chat_str: str):
        try:
            chat_id = int(chat_str)
        except ValueError:
            return await m.answer("❌ Havola noto'g'ri.")
        ctl = ctls.get(chat_id)
        if not ctl or ctl.game.phase != "reg":
            return await m.answer("😔 Bu guruhda ro'yxat hozir ochiq emas.")
        b = bot_rec(token)
        if not await common.gate(m.bot, b, m.from_user.id, m):
            return
        g = ctl.game
        if len(g.players) >= MAX_PLAYERS:
            return await m.answer("😔 O'yin to'lgan.")
        if not g.add(m.from_user.id, m.from_user.full_name):
            return await m.answer("Siz allaqachon ro'yxatdasiz ✅")
        await m.answer(
            f"✅ Siz «{html.escape(g.title)}» guruhidagi o'yinga qo'shildingiz!\n"
            "O'yin boshlanishini kuting. Rolingiz shu yerga keladi."
        )
        await refresh_reg(m.bot, ctl)

    @user_r.message(F.text == "📖 Qoidalar", PRIVATE)
    async def rules(m: Message):
        await m.answer(RULES)

    @user_r.message(F.text == "➕ Guruhga qo'shish", PRIVATE)
    async def add_to_group(m: Message):
        kb = InlineKeyboardBuilder()
        kb.button(text="➕ Guruhga qo'shish", url=f"https://t.me/{username()}?startgroup=new")
        await m.answer("Botni guruhingizga qo'shing, so'ng guruhda <b>/game</b> yozing 🎭", reply_markup=kb.as_markup())

    @user_r.message(Command("game"), GROUP)
    async def game_cmd(m: Message):
        if m.chat.id in ctls:
            return await m.reply("🎮 Bu guruhda o'yin allaqachon bor.")
        common.register(bot_rec(token), m.from_user.id)
        g = mg.Game(m.chat.id, m.from_user.id, m.chat.title or "Guruh")
        ctl = Ctl(game=g, deadline=time.monotonic() + REG_SECONDS)
        ctls[m.chat.id] = ctl
        msg = await m.answer(reg_text(ctl), reply_markup=join_kb(m.chat.id))
        ctl.reg_msg = msg.message_id
        ctl.task = asyncio.create_task(run_game(m.bot, ctl))

    @user_r.message(Command("stop"), GROUP)
    async def stop_cmd(m: Message):
        ctl = ctls.get(m.chat.id)
        if not ctl:
            return await m.reply("Hozir o'yin yo'q.")
        if not await can_manage(m.bot, ctl, m.from_user.id):
            return await m.reply("Faqat o'yinni boshlagan yoki guruh admini to'xtata oladi.")
        if ctl.task:
            ctl.task.cancel()

    @user_r.message(Command("extend"), GROUP)
    async def extend_cmd(m: Message):
        ctl = ctls.get(m.chat.id)
        if not ctl or ctl.game.phase != "reg":
            return await m.reply("Ro'yxat ochiq emas.")
        ctl.deadline += 30
        await refresh_reg(m.bot, ctl)

    @user_r.callback_query(F.data.startswith("mf:go:"))
    async def go_now(c: CallbackQuery):
        ctl = ctls.get(int(c.data.split(":")[2]))
        if not ctl or ctl.game.phase != "reg":
            return await c.answer("Ro'yxat yopilgan", show_alert=True)
        if not await can_manage(c.bot, ctl, c.from_user.id):
            return await c.answer("Faqat o'yinni boshlagan yoki guruh admini", show_alert=True)
        ctl.start_now.set()
        await c.answer("▶️ Boshlanmoqda")

    @user_r.callback_query(F.data.startswith("na:"))
    async def night_cb(c: CallbackQuery):
        _, chat_s, tgt_s = c.data.split(":")
        ctl = ctls.get(int(chat_s))
        if not ctl or ctl.game.phase != "night":
            return await c.answer("⌛ Tun tugagan.", show_alert=True)
        g = ctl.game
        ok, info = g.night_action(c.from_user.id, int(tgt_s))
        if not ok:
            reasons = {
                "done": "Siz bu kecha allaqachon tanlagansiz.",
                "repeat": "Shifokor ketma-ket ikki tun bir odamni davolay olmaydi.",
                "no": "Sizning bu tunda harakatingiz yo'q.",
                "bad": "Bu tanlov mumkin emas.",
            }
            return await c.answer(reasons.get(info, "Xatolik"), show_alert=True)
        tname = html.escape(g.players[int(tgt_s)].name)
        verbs = {mg.MAFIA: "🔫 O'ldirish uchun tanlandi", mg.KOM: "🔍 Tekshirish uchun tanlandi", mg.DOC: "💊 Davolash uchun tanlandi"}
        try:
            await c.message.edit_text(f"{verbs[info]}: <b>{tname}</b>")
        except Exception:
            pass
        if info == mg.MAFIA:
            me = html.escape(g.players[c.from_user.id].name)
            for q in g.alive():
                if q.role == mg.MAFIA and q.uid != c.from_user.id:
                    await dm(c.bot, q.uid, f"🕴 {me} tanladi: <b>{tname}</b>")
        if g.night_done():
            ctl.night_ev.set()
        await c.answer()

    @user_r.callback_query(F.data.startswith("vt:"))
    async def vote_cb(c: CallbackQuery):
        _, chat_s, tgt_s = c.data.split(":")
        ctl = ctls.get(int(chat_s))
        if not ctl or ctl.game.phase != "vote":
            return await c.answer("⌛ Ovoz berish tugagan.", show_alert=True)
        g = ctl.game
        if not g.vote(c.from_user.id, int(tgt_s)):
            return await c.answer("Faqat tirik o'yinchilar ovoz bera oladi (o'ziga emas).", show_alert=True)
        await c.answer("✅ Ovoz qabul qilindi")
        try:
            await c.message.edit_reply_markup(reply_markup=vote_kb(g))
        except Exception:
            pass
        if g.vote_done():
            ctl.vote_ev.set()

    dp.include_router(admin_r)
    dp.include_router(user_r)
    return dp
