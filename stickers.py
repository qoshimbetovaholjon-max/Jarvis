"""Mano Builder v3.5V: Telegram'dagi haqiqiy animatsiyali sticker setlaridan yuborish.

Bot API orqali public sticker set olinadi va mos animatsiyali/video sticker
file_id si yuboriladi. Telegram seti vaqtincha ishlamasa, lokal WEBM sticker
zaxira sifatida ishlatiladi.
"""
from pathlib import Path
import logging

from aiogram.types import FSInputFile

ROOT = Path(__file__).resolve().parent / "assets" / "stickers"

# Public Telegram sticker-set short names. These are fetched at runtime via
# getStickerSet; no user-supplied sticker files or file_id values are needed.
# The selected set contains native Telegram animated/video stickers.
TELEGRAM_SETS = {
    "robot": "RoboEmojiPack",
    "profile": "animatedemoji",
    "gift": "DMJGiftStars",
    "wallet": "CreditCredit",
    "help": "animatedemoji",
    "info": "animatedemoji",
    "gear": "animatedemoji",
    "movie": "RickMortyAnimated",
    "anime": "RickMortyAnimated",
    "vip": "DMJGiftStars",
    "mafia": "Cyclops",
    "document": "animatedemoji",
    "video": "animatedemoji",
}

# Prefer a sticker whose associated emoji matches the requested section.
PREFERRED_EMOJI = {
    "robot": {"🤖"}, "profile": {"👤", "🙂", "😎"},
    "gift": {"🎁", "🎉"}, "wallet": {"💳", "💰", "💵"},
    "help": {"❓", "🆘", "🙋"}, "info": {"ℹ️", "💡"},
    "gear": {"⚙️", "🛠"}, "movie": {"🎬", "🍿"},
    "anime": {"🎌", "✨", "😎"}, "vip": {"👑", "💎", "⭐"},
    "mafia": {"🕶", "😈", "🔫"}, "document": {"📄", "📚", "✍️"},
    "video": {"🎥", "📹", "▶️"},
}

# Local fallback stickers are retained so a temporary Telegram/API outage does
# not break the menus. The primary path always attempts a Telegram-native set.
LOCAL_FALLBACK = {
    name: f"{name}.webm" for name in TELEGRAM_SETS
}

async def _telegram_sticker(bot, name: str):
    set_name = TELEGRAM_SETS.get(name)
    if not set_name:
        return None
    try:
        sticker_set = await bot.get_sticker_set(set_name)
        stickers = [s for s in sticker_set.stickers if s.is_animated or s.is_video]
        if not stickers:
            return None
        preferred = PREFERRED_EMOJI.get(name, set())
        for sticker in stickers:
            if sticker.emoji in preferred:
                return sticker.file_id
        # Deterministic selection keeps the same visual for each section.
        index = list(TELEGRAM_SETS).index(name) % len(stickers)
        return stickers[index].file_id
    except Exception as exc:
        logging.debug("Telegram sticker set %s olinmadi: %s", set_name, exc)
        return None

async def send(bot, chat_id: int, name: str):
    """Avval Telegram sticker pack'dan haqiqiy animatsiyani, keyin fallback yuboradi."""
    try:
        file_id = await _telegram_sticker(bot, name)
        if file_id:
            return await bot.send_sticker(chat_id, file_id)
    except Exception as exc:
        logging.debug("Telegram animatsiyali sticker yuborilmadi (%s): %s", name, exc)

    filename = LOCAL_FALLBACK.get(name)
    path = ROOT / filename if filename else None
    if path and path.is_file():
        try:
            return await bot.send_sticker(chat_id, FSInputFile(path))
        except Exception as exc:
            logging.debug("Zaxira sticker yuborilmadi (%s): %s", name, exc)
    return None
