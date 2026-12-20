"""Mafia o'yini: guruhda lobby, shaxsiy xabarda rol va tungi harakat, guruhda kunduzgi ovoz."""
import asyncio
import logging
import os

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.error import Forbidden, TelegramError
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

import mafia_logic as L
from mafia_logic import Game

log = logging.getLogger("mafia")
LOBBY_SEC = int(os.getenv("MAFIA_LOBBY_SEC", "180"))
NIGHT_SEC = int(os.getenv("MAFIA_NIGHT_SEC", "60"))
DAY_SEC = int(os.getenv("MAFIA_DAY_SEC", "90"))
GROUP_TYPES = ("group", "supergroup")


def lobby_text(g: Game) -> str:
    names = "\n".join(f"• {n}" for n in g.players.values()) or "— hali hech kim yo'q"
    return (f"🎭 <b>Mafia</b>\nO'yinchilar ({len(g.players)}/{L.MIN_PLAYERS}+):\n{names}\n\n"
            f"Qo'shilish uchun tugmani bosing. Boshlash uchun kamida {L.MIN_PLAYERS} kishi kerak.")


def lobby_kb(chat_id):
    return M([[B("🎮 Qo'shilish", callback_data=f"m:join:{chat_id}")],
              [B("▶️ Boshlash", callback_data=f"m:start:{chat_id}"),
               B("🛑 To'xtatish", callback_data=f"m:stop:{chat_id}")]])


def alive_kb(chat_id, act, targets, names):
    return M([[B(names[u], callback_data=f"m:{act}:{chat_id}:{u}")] for u in sorted(targets)])


def mafia_handlers(app, bot_id: int):
    games: dict[int, Game] = {}

    async def cmd_mafia(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        if chat.type not in GROUP_TYPES:
            await update.message.reply_text("🎭 Mafia guruhda o'ynaladi. Botni guruhga qo'shing va /mafia yozing.")
            return
        if chat.id in games:
            await update.message.reply_text("Bu guruhda o'yin allaqachon bor.")
            return
        g = Game(chat.id, update.effective_user.id)
        g.started = asyncio.Event()
        games[chat.id] = g
        g.add_player(update.effective_user.id, update.effective_user.full_name)
        msg = await update.message.reply_text(lobby_text(g), parse_mode="HTML", reply_markup=lobby_kb(chat.id))
        g.lobby_msg_id = msg.message_id
        asyncio.create_task(run_game(g, ctx.bot, games))

    async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        parts = q.data.split(":")
        if parts[0] != "m" or len(parts) < 3:
            return
        act, chat_id = parts[1], int(parts[2])
        g = games.get(chat_id)
        uid = q.from_user.id
        if g is None or g.phase == "ended":
            await q.answer("O'yin topilmadi yoki tugagan.", show_alert=True)
            return

        if act == "join":
            if g.add_player(uid, q.from_user.full_name):
                await q.answer("✅ Qo'shildingiz")
                await ctx.bot.edit_message_text(lobby_text(g), chat_id=chat_id, message_id=g.lobby_msg_id,
                                                parse_mode="HTML", reply_markup=lobby_kb(chat_id))
            else:
                await q.answer("Siz allaqachon qo'shilgansiz yoki o'yin boshlangan.")
        elif act == "start":
            if uid != g.host_id:
                await q.answer("Faqat o'yin yaratuvchisi boshlay oladi.", show_alert=True)
            elif len(g.players) < L.MIN_PLAYERS:
                await q.answer(f"Kamida {L.MIN_PLAYERS} kishi kerak.", show_alert=True)
            else:
                await q.answer("Boshlanmoqda...")
                g.started.set()
        elif act == "stop":
            if uid != g.host_id:
                await q.answer("Faqat yaratuvchi to'xtata oladi.", show_alert=True)
                return
            g.cancelled = True
            g.started.set()
            await q.answer("To'xtatildi")
        elif act == "kill" and g.phase == "night" and g.role_of_alive(uid, L.MAFIA):
            tgt = int(parts[3])
            if tgt in g.alive and g.roles.get(tgt) != L.MAFIA:
                g.mafia_votes[uid] = tgt
                await q.answer("✅ Nishon tanlandi")
        elif act == "save" and g.phase == "night" and g.role_of_alive(uid, L.DOCTOR):
            tgt = int(parts[3])
            if tgt in g.alive:
                g.doctor_pick = tgt
                await q.answer("✅ Saqlash tanlandi")
        elif act == "check" and g.phase == "night" and g.role_of_alive(uid, L.DETECTIVE):
            tgt = int(parts[3])
            if tgt in g.alive and tgt != uid:
                g.detective_pick = tgt
                await q.answer("✅ Tekshiruv tanlandi")
        elif act == "vote" and g.phase == "day" and uid in g.alive:
            tgt = int(parts[3])
            if tgt in g.alive and tgt != uid:
                g.day_votes[uid] = tgt
                await q.answer(f"🗳 Ovoz berildi: {g.players.get(tgt, '')}")
        else:
            await q.answer("Hozir bu amal mumkin emas.", show_alert=True)

    async def cmd_stop(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        g = games.get(update.effective_chat.id)
        if g and update.effective_user.id == g.host_id:
            g.cancelled = True
            g.started.set()
            await update.message.reply_text("🛑 O'yin to'xtatildi.")

    app.add_handler(CommandHandler("mafia", cmd_mafia))
    app.add_handler(CommandHandler("mafiastop", cmd_stop))
    app.add_handler(CallbackQueryHandler(on_callback, pattern=r"^m:"))
    return games


async def run_game(g: Game, bot, games: dict, lobby_sec=LOBBY_SEC, night_sec=NIGHT_SEC, day_sec=DAY_SEC):
    """O'yin tsikli. Har bir o'yin uchun bitta asyncio vazifa."""
    chat = g.chat_id
    try:
        try:
            await asyncio.wait_for(g.started.wait(), timeout=lobby_sec)
        except asyncio.TimeoutError:
            await bot.send_message(chat, "⌛ Vaqt tugadi, o'yin bekor qilindi.")
            return
        if g.cancelled or len(g.players) < L.MIN_PLAYERS:
            await bot.send_message(chat, "🛑 O'yin bekor qilindi.")
            return

        g.begin()
        # rollarni shaxsiy xabarda yuborish
        blocked = []
        for uid, role in g.roles.items():
            extra = ""
            if role == L.MAFIA:
                mates = [g.players[u] for u, r in g.roles.items() if r == L.MAFIA and u != uid]
                extra = "\nHamkasblar: " + (", ".join(mates) if mates else "yo'q")
            try:
                await bot.send_message(uid, f"Sizning rolingiz: {L.ROLE_TITLE[role]}{extra}")
            except (Forbidden, TelegramError):
                blocked.append(g.players[uid])
        if blocked:
            await bot.send_message(chat, "⚠️ Quyidagilar avval botga shaxsiy xabar yozmagan, o'yin boshlanmadi:\n"
                                         + "\n".join(f"• {n}" for n in blocked)
                                         + "\nBotga shaxsiy yozing (/start) va qayta /mafia yozing.")
            return
        await bot.send_message(chat, f"🎲 O'yin boshlandi! {len(g.players)} o'yinchi. Rollar shaxsiy xabarda.")

        n = 0
        while True:
            n += 1
            # ---- TUN ----
            g.phase = "night"
            g.reset_night()
            await bot.send_message(chat, f"🌙 {n}-tun. Shahar uxlamoqda...")
            names = {u: g.players[u] for u in g.alive}
            for uid in list(g.alive):
                role = g.roles[uid]
                try:
                    if role == L.MAFIA:
                        targets = [u for u in g.alive if g.roles[u] != L.MAFIA]
                        await bot.send_message(uid, "🔪 Kimni o'ldirasiz?",
                                               reply_markup=alive_kb(chat, "kill", targets, names))
                    elif role == L.DOCTOR:
                        await bot.send_message(uid, "💉 Kimni saqlaysiz?",
                                               reply_markup=alive_kb(chat, "save", g.alive, names))
                    elif role == L.DETECTIVE:
                        targets = [u for u in g.alive if u != uid]
                        await bot.send_message(uid, "🔍 Kimni tekshirasiz?",
                                               reply_markup=alive_kb(chat, "check", targets, names))
                except TelegramError:
                    pass
            await asyncio.sleep(night_sec)

            dead, check = g.resolve_night()
            if check and check[1] is not None:
                tgt, role = check
                for uid in g.alive:
                    if g.roles[uid] == L.DETECTIVE:
                        await bot.send_message(uid, f"🔍 {g.players[tgt]} — {L.ROLE_TITLE[role]}")
            if dead is None:
                await bot.send_message(chat, "☀️ Tong. Bu tun hech kim o'lmadi.")
            else:
                await bot.send_message(chat, f"☀️ Tong. {g.players[dead]} o'ldirildi. "
                                             f"Rol: {L.ROLE_TITLE[g.roles[dead]]}")
            w = L.winner(g.alive_roles())
            if w:
                await finish(bot, chat, g, w)
                return

            # ---- KUN ----
            g.phase = "day"
            g.day_votes = {}
            names = {u: g.players[u] for u in g.alive}
            await bot.send_message(chat, f"☀️ {n}-kun. Kim mafia? Ovoz bering ({day_sec} soniya).",
                                   reply_markup=alive_kb(chat, "vote", g.alive, names))
            await asyncio.sleep(day_sec)
            target = g.resolve_day()
            if target is None:
                await bot.send_message(chat, "🗳 Ovoz teng chiqdi, hech kim chiqarilmadi.")
            else:
                await bot.send_message(chat, f"🗳 Ovoz bilan chiqarildi: {g.players[target]} "
                                             f"({L.ROLE_TITLE[g.roles[target]]})")
            w = L.winner(g.alive_roles())
            if w:
                await finish(bot, chat, g, w)
                return
    except Exception:
        log.exception("mafia o'yinida xato")
        try:
            await bot.send_message(chat, "⚠️ O'yinda texnik xato yuz berdi, o'yin to'xtatildi.")
        except TelegramError:
            pass
    finally:
        g.phase = "ended"
        games.pop(chat, None)


async def finish(bot, chat, g: Game, w: str):
    g.phase = "ended"
    title = "🔪 Mafia g'alaba qozondi!" if w == "mafia" else "🙂 Tinch aholi g'alaba qozondi!"
    lines = [f"{title}\n\nRollar:"]
    lines += [f"• {g.players[u]} — {L.ROLE_TITLE[r]}" for u, r in g.roles.items()]
    await bot.send_message(chat, "\n".join(lines))
