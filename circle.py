"""YUMALOQ VIDEO BOT shabloni: oddiy videoni Telegram'dagi yumaloq videoga (video note) aylantiradi.

Foydalanuvchi video, GIF yoki video-fayl yuboradi -> bot uni kvadratga keltiradi (markazdan kesadi yoki
butun kadrni sig'diradi), 640x640 gacha kichraytiradi, 60 soniyadan oshsa kesadi va yumaloq video qilib qaytaradi.
Server talabi: ffmpeg (Dockerfile'da o'rnatilgan).
"""
import asyncio
import html
import itertools
import json
import logging
import os
import shutil
import tempfile
import time
from collections import OrderedDict

from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, FSInputFile, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

import common
import db
import ui
from common import bot_rec, is_admin, is_vip
import stickers

log = logging.getLogger("circle")

MAX_DOWNLOAD = 20 * 1024 * 1024  # Telegram Bot API: botlar 20 MB gacha fayl yuklab oladi
MAX_SECONDS = 60                 # yumaloq video eng ko'pi bilan 1 daqiqa
SIZE = 640                       # yumaloq video tomoni (Telegram tavsiyasi)
SEM = asyncio.Semaphore(int(os.environ.get("CIRCLE_PARALLEL", "2")))  # server yuklanmasligi uchun

HINT = "🎥 Menga <b>video</b> yuboring: men uni yumaloq videoga aylantiraman."


class CR(StatesGroup):
    limit = State()


# ---------- ffmpeg ----------
class ConvertError(Exception):
    pass


async def _run(*cmd: str, timeout: int):
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise ConvertError("timeout")
    return proc.returncode, out, err


async def probe(path: str):
    """(kenglik, balandlik, davomiylik soniyada, fps)."""
    try:
        code, out, _ = await _run(
            "ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path, timeout=30
        )
    except FileNotFoundError:
        raise ConvertError("noffmpeg")
    if code != 0:
        raise ConvertError("probe")
    info = json.loads(out or b"{}")
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        raise ConvertError("novideo")
    dur = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
    try:
        n, d = (v.get("r_frame_rate") or "30/1").split("/")
        fps = float(n) / float(d)
    except Exception:
        fps = 30.0
    return int(v.get("width") or 0), int(v.get("height") or 0), dur, fps


def video_filter(mode: str) -> str:
    if mode == "pad":  # butun kadr, atrofi qora
        base = (
            f"scale={SIZE}:{SIZE}:force_original_aspect_ratio=decrease,"
            f"pad={SIZE}:{SIZE}:(ow-iw)/2:(oh-ih)/2:color=black"
        )
    else:  # markazdan kvadrat qirqish
        base = f"crop='trunc(min(iw,ih)/2)*2':'trunc(min(iw,ih)/2)*2',scale='min({SIZE},iw)':-2"
    return base + ",setsar=1"


async def to_circle(src: str, dst: str, mode: str = "crop") -> dict:
    """src videoni dst (mp4) yumaloq-video formatiga o'tkazadi. Natija haqida ma'lumot qaytaradi."""
    w, h, dur, fps = await probe(src)
    if w <= 0 or h <= 0:
        raise ConvertError("novideo")
    cmd = [
        "ffmpeg", "-y", "-i", src, "-t", str(MAX_SECONDS),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", video_filter(mode),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-profile:v", "main",
        "-c:a", "aac", "-b:a", "96k", "-ac", "1",
        "-movflags", "+faststart", "-max_muxing_queue_size", "1024",
    ]
    if fps > 30.5:
        cmd += ["-r", "30"]
    cmd.append(dst)
    code, _, err = await _run(*cmd, timeout=240)
    if code != 0 or not os.path.exists(dst) or os.path.getsize(dst) == 0:
        log.warning("ffmpeg xatosi: %s", (err or b"")[-300:].decode("utf-8", "ignore"))
        raise ConvertError("ffmpeg")
    side = SIZE if mode == "pad" else min(SIZE, (min(w, h) // 2) * 2)
    return {"duration": int(min(dur, MAX_SECONDS)) or 1, "side": side, "trimmed": dur > MAX_SECONDS + 0.5}


# ---------- limit ----------
def today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 5 * 3600))


def used(b: dict, uid: int) -> int:
    rec = b.get("usage", {}).get(str(uid))
    return rec[1] if rec and rec[0] == today() else 0


def bump(b: dict, uid: int, delta: int):
    b.setdefault("usage", {})[str(uid)] = [today(), max(0, used(b, uid) + delta)]
    db.touch()


def left(b: dict, uid: int):
    if is_admin(b, uid) or is_vip(b, uid):
        return None
    return max(0, int(b.get("daily_limit", 10)) - used(b, uid))


# ---------- menyu / panel ----------
def menu(b: dict, uid: int):
    rows = [[KeyboardButton(text="Limitim"), KeyboardButton(text="Yordam")]]
    if is_admin(b, uid):
        rows.append([KeyboardButton(text="Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def panel(b: dict):
    text = (
        "<b>Yumaloq video bot boshqaruvi</b>\n\n"
        f"🔵 Aylantirilgan videolar: {b.get('converted', 0)}\n"
        f"Foydalanuvchilar: {len(b['users'])}\n"
        f"🔢 Kunlik bepul limit: {b.get('daily_limit', 10)}"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🔢 Kunlik limit", callback_data="cr:limit")
    common.common_buttons(kb)
    kb.adjust(2)
    return text, kb.as_markup()


ERRORS = {
    "noffmpeg": "⚠️ Serverda ffmpeg o'rnatilmagan. Bot egasiga xabar bering.",
    "novideo": "Bu fayl video emas yoki buzilgan.",
    "probe": "Videoni o'qib bo'lmadi. Boshqa fayl yuboring.",
    "ffmpeg": "😔 Videoni aylantirib bo'lmadi. Boshqa video yuborib ko'ring.",
    "timeout": "⏱ Video juda uzoq aylantirildi va to'xtatildi. Qisqaroq video yuboring.",
}


def build(token: str) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    busy: set = set()
    jobs: set = set()
    sources: "OrderedDict[int, tuple]" = OrderedDict()  # src_id -> (file_id, file_size)
    counter = itertools.count(1)

    # ----- Admin -----
    admin_r = Router()
    only_admin = lambda e: bool(e.from_user) and is_admin(bot_rec(token), e.from_user.id)  # noqa: E731
    admin_r.message.filter(only_admin)
    admin_r.callback_query.filter(only_admin)

    @admin_r.callback_query(F.data == "adm:stats")
    async def stats(c: CallbackQuery):
        b = bot_rec(token)
        await c.message.edit_text(
            ui.stats_text(b, f"🔵 Aylantirilgan videolar: {b.get('converted', 0)}"), reply_markup=common.back_kb()
        )
        await c.answer()

    common.add_admin(admin_r, token, panel)

    @admin_r.callback_query(F.data == "cr:limit")
    async def ask_limit(c: CallbackQuery, state: FSMContext):
        await state.set_state(CR.limit)
        await c.message.answer("🔢 Bir foydalanuvchi uchun kunlik bepul videolar sonini yuboring (1–200).\nBekor: /cancel")
        await c.answer()

    @admin_r.message(CR.limit, F.text.regexp(r"^\d+$"))
    async def set_limit(m: Message, state: FSMContext):
        n = int(m.text)
        if not 1 <= n <= 200:
            return await m.answer("1 dan 200 gacha son yuboring.")
        bot_rec(token)["daily_limit"] = n
        db.save()
        await state.clear()
        await m.answer(f"✅ Kunlik limit: {n}")

    # ----- Foydalanuvchi -----
    user_r = Router()
    common.add_user(user_r, token, menu)

    async def allowed(m: Message) -> bool:
        b = bot_rec(token)
        common.register(b, m.from_user.id)
        return await common.gate(m.bot, b, m.from_user.id, m)

    @user_r.message(Command("cancel"))
    async def cancel(m: Message, state: FSMContext):
        await state.clear()
        await m.answer("Bekor qilindi.", reply_markup=menu(bot_rec(token), m.from_user.id))

    @user_r.message(CommandStart())
    async def start(m: Message, state: FSMContext):
        await stickers.send(m.bot, m.chat.id, "video")
        await state.clear()
        if not await allowed(m):
            return
        b = bot_rec(token)
        await ui.answer_fx(m, f"{b['greeting']}\n\n{HINT}\n\n✨ <b>v3.5V</b>", "fire", reply_markup=menu(b, m.from_user.id))

    @user_r.message(F.text == "Yordam")
    async def help_(m: Message):
        await m.answer(
            "<b>Yordam</b>\n\n"
            f"{HINT}\n\n"
            f"• Video <b>{MAX_SECONDS} soniya</b> bo'lishi kerak (uzunroq bo'lsa, boshidan {MAX_SECONDS} soniyasi olinadi)\n"
            "• Fayl hajmi <b>20 MB</b> gacha (Telegram cheklovi)\n"
            "• Video markazdan kvadratga kesiladi. Butun kadr kerak bo'lsa, natijadagi «🔲 Butun kadr» tugmasini bosing\n"
            "• GIF va video-fayllar ham qabul qilinadi"
        )

    @user_r.message(F.text == "Limitim")
    async def my_limit(m: Message):
        b = bot_rec(token)
        lf = left(b, m.from_user.id)
        if lf is None:
            return await m.answer("♾ Sizda cheksiz limit.")
        lim = int(b.get("daily_limit", 10))
        await m.answer(f"Bugungi limit: <b>{lim - lf}/{lim}</b> ishlatilgan. Qolgan: <b>{lf}</b>")

    @user_r.message(F.video_note)
    async def already_circle(m: Message):
        await m.answer("🔵 Bu allaqachon yumaloq video! Oddiy video yuboring.")

    @user_r.message(F.video | F.animation | F.document)
    async def on_video(m: Message):
        if not await allowed(m):
            return
        media = m.video or m.animation or m.document
        if m.document and not (m.document.mime_type or "").startswith("video/"):
            return await m.answer("Iltimos, <b>video</b> yuboring.")
        if (media.file_size or 0) > MAX_DOWNLOAD:
            mb = (media.file_size or 0) // (1024 * 1024)
            return await m.answer(
                f"📦 Video katta ({mb} MB). Telegram botlarga <b>20 MB</b> gacha fayl yuklashga ruxsat beradi.\n"
                "Qisqaroq yoki siqilgan video yuboring."
            )
        await start_job(m, media.file_id, media.file_size or 0, "crop")

    async def start_job(m: Message, file_id: str, size: int, mode: str, src_id: int = 0):
        b = bot_rec(token)
        uid = m.from_user.id
        if uid in busy:
            return await m.answer("⏳ Oldingi videongiz hali aylantirilmoqda. Biroz kuting.")
        lf = left(b, uid)
        if lf == 0:
            return await m.answer(
                f"😔 Bugungi bepul limit tugadi ({b.get('daily_limit', 10)} ta). Ertaga qayta urinib ko'ring yoki VIP oling."
            )
        if not src_id:
            src_id = next(counter)
            sources[src_id] = (file_id, size)
            while len(sources) > 300:
                sources.popitem(last=False)
        busy.add(uid)
        bump(b, uid, +1)
        status = await m.answer("📥 Video yuklab olinmoqda...")
        task = asyncio.create_task(convert(m.bot, m.chat.id, uid, status, file_id, mode, src_id))
        jobs.add(task)
        task.add_done_callback(jobs.discard)

    async def convert(bot, chat_id: int, uid: int, status, file_id: str, mode: str, src_id: int):
        b = bot_rec(token)
        tmp = tempfile.mkdtemp(prefix="circle_")
        try:
            async with SEM:
                src, dst = os.path.join(tmp, "in"), os.path.join(tmp, "circle.mp4")
                try:
                    await bot.download(file_id, destination=src)
                except Exception:
                    raise ConvertError("download")
                try:
                    await status.edit_text(f"<b>Aylantirilmoqda...</b>\n{ui.bar(1, 3)}")
                except Exception:
                    pass
                info = await to_circle(src, dst, mode)
            try:
                await status.edit_text(f"📤 <b>Yuborilmoqda...</b>\n{ui.bar(2, 3)}")
            except Exception:
                pass
            kb = InlineKeyboardBuilder()
            if mode == "crop":
                kb.button(text="🔲 Butun kadr", callback_data=f"cm:pad:{src_id}")
            else:
                kb.button(text="✂️ Markazdan kesish", callback_data=f"cm:crop:{src_id}")
            await bot.send_video_note(
                chat_id, FSInputFile(dst), duration=info["duration"], length=info["side"], reply_markup=kb.as_markup()
            )
            try:
                note = f"\n✂️ Video {MAX_SECONDS} soniyagacha qisqartirildi." if info["trimmed"] else ""
                await status.edit_text(f"✅ <b>Tayyor!</b>\n{ui.bar(3, 3)}{note}")
            except Exception:
                pass
            b["converted"] = b.get("converted", 0) + 1
            db.touch()
        except ConvertError as e:
            bump(b, uid, -1)  # limit qaytariladi
            text = "📦 Videoni yuklab bo'lmadi. Hajmi 20 MB dan oshmasligi kerak." if str(e) == "download" else \
                ERRORS.get(str(e), ERRORS["ffmpeg"])
            try:
                await status.edit_text(text)
            except Exception:
                pass
        except Exception:
            log.exception("Yumaloq video xatosi")
            bump(b, uid, -1)
            try:
                await status.edit_text("😔 Xatolik yuz berdi. Birozdan keyin qayta urinib ko'ring (limit qaytarildi).")
            except Exception:
                pass
        finally:
            busy.discard(uid)
            shutil.rmtree(tmp, ignore_errors=True)

    @user_r.callback_query(F.data.startswith("cm:"))
    async def remake(c: CallbackQuery):
        _, mode, sid = c.data.split(":")
        src = sources.get(int(sid))
        if mode not in ("crop", "pad") or not src:
            return await c.answer("Eskirgan. Videoni qaytadan yuboring.", show_alert=True)
        await c.answer()
        m = c.message
        m.from_user = c.from_user  # xabar egasi emas, tugmani bosgan odam hisobga olinadi
        await start_job(m, src[0], src[1], mode, int(sid))

    dp.include_router(admin_r)
    dp.include_router(user_r)
    return dp
