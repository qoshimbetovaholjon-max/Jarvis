"""Guruhlar uchun oddiy Mafia ijtimoiy deduksiya o'yini."""
import random
from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
import stickers
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
import common, db


def build(token):
    dp = Dispatcher(storage=MemoryStorage()); ar, ur = Router(), Router()
    b = common.bot_rec(token)
    is_admin = lambda uid: common.is_admin(b, uid)
    ar.message.filter(lambda m: bool(m.from_user) and is_admin(m.from_user.id))
    ar.callback_query.filter(lambda c: bool(c.from_user) and is_admin(c.from_user.id))
    common.add_admin(ar, token, lambda rec: ("🕵️ <b>MAFIA BOT ADMIN PANELI</b>", None))

    @ur.message(CommandStart())
    async def start(m):
        await stickers.send(m.bot, m.chat.id, "mafia")
        common.register(b, m.from_user.id)
        await m.answer("🕵️ <b>Mafia o'yini</b> · <code>v3.5V</code>\n\nGuruhga meni qo'shing. Guruhda /mafia_open bilan ro'yxatdan o'tishni oching, /join bilan qatnashing.")

    @ur.message(Command("mafia_open"))
    async def open_game(m):
        if m.chat.type == "private": return await m.answer("Bu buyruqni guruhda ishlating.")
        games = b.setdefault("mafia_games_active", {})
        games[str(m.chat.id)] = {"status": "joining", "players": {}, "votes": {}}
        db.save()
        await m.answer("🌙 <b>Mafia o'yini ochildi!</b>\nQatnashish uchun /join yuboring. O'yinni boshlash uchun /mafia_start (kamida 4 kishi).")

    @ur.message(Command("join"))
    async def join(m):
        game = b.setdefault("mafia_games_active", {}).get(str(m.chat.id))
        if not game or game["status"] != "joining": return await m.answer("Hozir ro'yxatdan o'tish ochiq emas. /mafia_open")
        uid = m.from_user.id
        game["players"].setdefault(str(uid), {"name": m.from_user.full_name, "role": ""})
        db.save()
        await m.answer(f"✅ {m.from_user.full_name} o'yinga qo'shildi. Jami: {len(game['players'])}")

    @ur.message(Command("mafia_start"))
    async def begin(m):
        game = b.setdefault("mafia_games_active", {}).get(str(m.chat.id))
        if not game or game["status"] != "joining": return await m.answer("Avval /mafia_open buyrug'ini yuboring.")
        players = list(game["players"].items())
        if len(players) < 4: return await m.answer("Boshlash uchun kamida 4 o'yinchi kerak.")
        roles = ["Mafia"] + ["Tinch aholi"] * (len(players)-1)
        if len(players) >= 6: roles[1] = "Komissar"
        random.shuffle(roles)
        for (uid, player), role in zip(players, roles):
            player["role"] = role
            try: await m.bot.send_message(int(uid), f"🎭 Sizning rolingiz: <b>{role}</b>\nRolingizni maxfiy saqlang.")
            except Exception: pass
        game["status"] = "day"; game["votes"] = {}
        b["mafia_games"] = int(b.get("mafia_games", 0)) + 1; db.save()
        await m.answer("☀️ <b>KUN BOSHLANDI</b>\nMuhokama qiling va /vote ID orqali ovoz bering. Ovoz berish yakuni uchun /mafia_result.")

    @ur.message(Command("vote"))
    async def vote(m):
        game = b.setdefault("mafia_games_active", {}).get(str(m.chat.id))
        if not game or game.get("status") != "day": return await m.answer("Hozir ovoz berish bosqichi emas.")
        parts = (m.text or "").split(maxsplit=1)
        if len(parts) != 2 or not parts[1].isdigit(): return await m.answer("Foydalanish: /vote 123456789")
        target = parts[1]; uid = str(m.from_user.id)
        if uid not in game["players"] or target not in game["players"]: return await m.answer("Ovoz beruvchi va tanlangan ID o'yinchilar ro'yxatida bo'lishi kerak.")
        game["votes"][uid] = target
        db.save()
        await m.answer("🗳 Ovozingiz qabul qilindi.")

    @ur.message(Command("mafia_result"))
    async def result(m):
        game = b.setdefault("mafia_games_active", {}).get(str(m.chat.id))
        if not game or game.get("status") != "day": return await m.answer("Faol ovoz berish yo'q.")
        counts = {}
        for target in game["votes"].values(): counts[target] = counts.get(target, 0) + 1
        if not counts: return await m.answer("Hali ovozlar yo'q.")
        target, count = max(counts.items(), key=lambda x: x[1])
        name = game["players"].get(target, {}).get("name", "Noma'lum")
        game["players"].pop(target, None); game["votes"] = {}
        db.save()
        mafia_left = sum(p["role"] == "Mafia" for p in game["players"].values())
        citizens = len(game["players"]) - mafia_left
        if mafia_left == 0 or mafia_left >= citizens:
            game["status"] = "finished"
            winner = "Tinch aholi" if mafia_left == 0 else "Mafia"
            await m.answer(f"📢 {name} ({count} ovoz) o'yindan chiqarildi.\n🏁 O'yin tugadi! G'olib: <b>{winner}</b>. Yangi o'yin uchun /mafia_open.")
        else:
            await m.answer(f"📢 {name} ({count} ovoz) o'yindan chiqarildi.\nQolgan o'yinchilar: {len(game['players'])}. Davom etish uchun muhokamani davom ettiring.")

    @ur.message(Command("mafia_status"))
    async def status(m):
        game = b.setdefault("mafia_games_active", {}).get(str(m.chat.id))
        if not game: return await m.answer("Faol o'yin yo'q.")
        names = [p["name"] for p in game["players"].values()]
        await m.answer(f"🎭 Holat: {game['status']}\n👥 O'yinchilar ({len(names)}):\n" + ("\n".join(names) or "—"))

    @ur.message(Command("cancel"))
    async def cancel(m): await m.answer("Mafia o'yinini boshqarish buyruqlari: /mafia_open, /join, /mafia_start, /vote ID, /mafia_result, /mafia_status")

    dp.include_router(ar); dp.include_router(ur); return dp
