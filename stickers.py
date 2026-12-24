"""Mano Builder v3.5V uchun animatsiyali video-stikerlar."""
from pathlib import Path
from aiogram.types import FSInputFile

ROOT = Path(__file__).resolve().parent / "assets" / "stickers"
STICKERS = {
    "robot": "robot.webm", "profile": "profile.webm", "gift": "gift.webm",
    "wallet": "wallet.webm", "help": "help.webm", "info": "info.webm",
    "gear": "gear.webm", "movie": "movie.webm", "anime": "anime.webm",
    "vip": "vip.webm", "mafia": "mafia.webm", "document": "document.webm",
    "video": "video.webm",
}

async def send(bot, chat_id: int, name: str):
    """Mos animatsiyali WEBM stikerini yuboradi; xato bo'lsa bot ishini to'xtatmaydi."""
    filename = STICKERS.get(name)
    path = ROOT / filename if filename else None
    if not path or not path.is_file():
        return None
    try:
        return await bot.send_sticker(chat_id, FSInputFile(path))
    except Exception:
        return None
