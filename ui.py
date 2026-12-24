"""Rangli tugmalar va animatsiyalar (butun loyiha uchun umumiy).

Tugma rangi matniga qarab avtomatik tanlanadi:
  🔴 qizil  (danger)  : o'chirish, bekor qilish, bloklash, rad etish
  🟢 yashil (success) : yaratish, qo'shish, tasdiqlash, uzaytirish, saqlash, yuborish
  🔵 ko'k   (primary) : boshqa barcha asosiy tugmalar
Faqat bir marta import qilinsa kifoya: `import ui` (bot.py boshida).
O'chirish uchun Railway Variables: COLOR_BUTTONS=0 (hammasi) yoki COLOR_REPLY=0 (faqat pastki menyu).
"""
import asyncio
import logging
import os

from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardButton, KeyboardButton

log = logging.getLogger("ui")

COLOR_INLINE = os.environ.get("COLOR_BUTTONS", "1") != "0"
COLOR_REPLY = COLOR_INLINE and os.environ.get("COLOR_REPLY", "1") != "0"

_DANGER = ("🗑", "❌", "⛔", "🚫", "bekor", "o'chir", "oʻchir", "o‘chir", "rad et", "blokla", "chiqish", "yo'q", "to'xtat")
_SUCCESS = ("✅", "➕", "🔄", "tasdiq", "yarat", "uzaytir", "saqla", "yubor", "boshla", "qo'sh", "qoʻsh", "qo‘sh", "ha,", "▶️", "🎉")


def infer(text: str):
    """Tugma matniga qarab rang: 'danger' | 'success' | 'primary' | None."""
    t = (text or "").strip()
    if not t:
        return None
    low = t.lower()
    if any(k in low for k in _DANGER):
        return "danger"
    if any(k in low for k in _SUCCESS):
        return "success"
    if t.startswith(("⬅️", "➡️", "⏮")) or t.endswith("⏭"):
        return None
    if len(t) >= 4 and any(ch.isalpha() for ch in t):
        return "primary"
    return None


def _patch(cls):
    if getattr(cls, "_ui_patched", False):
        return
    orig = cls.__init__

    def __init__(self, *a, **kw):
        if "style" not in kw:
            st = infer(kw.get("text", ""))
            if st:
                kw["style"] = st
        orig(self, *a, **kw)

    cls.__init__ = __init__
    cls._ui_patched = True


try:
    if COLOR_INLINE:
        _patch(InlineKeyboardButton)
    if COLOR_REPLY:
        _patch(KeyboardButton)
except Exception:  # rang berilmasa ham bot ishlayveradi
    log.exception("Rangli tugmalarni yoqib bo'lmadi")


# ---------- Zaxira: Telegram rangli tugmani qabul qilmasa, oddiy tugma bilan qayta yuboradi ----------
def _strip(markup) -> bool:
    changed = False
    rows = getattr(markup, "inline_keyboard", None) or getattr(markup, "keyboard", None) or []
    for row in rows:
        for btn in row:
            if isinstance(btn, str):
                continue
            extra = getattr(btn, "__pydantic_extra__", None)
            if extra and extra.pop("style", None) is not None:
                changed = True
            elif getattr(btn, "style", None):
                try:
                    btn.style = None
                    changed = True
                except Exception:
                    pass
    return changed


def paint(markup) -> None:
    """Yuborishdan oldin rangi yo'q tugmalarga rang beradi."""
    for attr, enabled in (("inline_keyboard", COLOR_INLINE), ("keyboard", COLOR_REPLY)):
        if not enabled:
            continue
        for row in getattr(markup, attr, None) or []:
            for btn in row:
                if isinstance(btn, str) or getattr(btn, "style", None):
                    continue
                st = infer(btn.text)
                if st:
                    btn.style = st


class _StyleFallback(BaseRequestMiddleware):
    async def __call__(self, make_request, bot, method):
        rm = getattr(method, "reply_markup", None)
        if rm is not None:
            paint(rm)
        try:
            return await make_request(bot, method)
        except TelegramBadRequest as e:
            err = str(e).lower()
            if rm is not None and ("style" in err or "button" in err) and _strip(rm):
                log.warning("Rangli tugma rad etildi (%s): oddiy tugma bilan qayta yuborilmoqda", e)
                return await make_request(bot, method)
            raise


def install(bot):
    """Har bir Bot obyektiga zaxira himoyasini ulaydi."""
    try:
        bot.session.middleware(_StyleFallback())
    except Exception:
        log.exception("ui.install xatosi")


# ---------- Animatsiyalar ----------
SPIN = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
CLOCK = ["🕐", "🕑", "🕒", "🕓", "🕔", "🕕", "🕖", "🕗", "🕘", "🕙", "🕚", "🕛"]

# Telegram xabar effektlari (faqat shaxsiy chatda)
FX = {
    "fire": "5104841245755180586",
    "like": "5107584321108051014",
    "heart": "5044134455711629726",
    "party": "5046509860389126442",
}


def bar(done: int, total: int, width: int = 10) -> str:
    total = max(total, 1)
    n = max(0, min(width, round(width * done / total)))
    return "▰" * n + "▱" * (width - n)


async def animate(msg, frames, delay: float = 0.5, **kw):
    """Xabarni kadrma-kadr tahrirlab animatsiya qiladi."""
    for f in frames:
        try:
            await msg.edit_text(f, **kw)
        except Exception:
            pass
        await asyncio.sleep(delay)


async def answer_fx(message, text: str, effect: str = "party", **kw):
    """message.answer + effekt (konfeti, olov...). Effekt bo'lmasa oddiy yuboradi."""
    if message.chat.type == "private" and effect in FX:
        try:
            return await message.answer(text, message_effect_id=FX[effect], **kw)
        except Exception:
            pass
    return await message.answer(text, **kw)


async def send_fx(bot, chat_id: int, text: str, effect=None, **kw):
    if effect in FX:
        try:
            return await bot.send_message(chat_id, text, message_effect_id=FX[effect], **kw)
        except Exception:
            pass
    return await bot.send_message(chat_id, text, **kw)
