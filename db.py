"""Doimiy ma'lumotlar ombori (JSON fayl)."""
import json
import os
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "."))
DATA_DIR.mkdir(parents=True, exist_ok=True)
FILE = DATA_DIR / "data.json"
DAY = 86400

DEFAULTS = {
    "price_kino": 30000,
    "price_anime": 40000,
    "price_mafia": 25000,
    "price_referat": 50000,
    "price_circle": 20000,
    "price_vipbot": 30000,
    "period_days": 30,
    "trial_days": 3,
    "max_bots": 3,
    "ref_bonus": 1000,
    "min_topup": 5000,
    "card": "Karta raqami admin tomonidan kiritilmagan",
    "support": "@admin",
}

data: dict = {}
if FILE.exists():
    try:
        data = json.loads(FILE.read_text("utf-8"))
    except Exception:
        data = {}
data["settings"] = {**DEFAULTS, **data.get("settings", {})}
for _k in ("users", "bots", "topups"):
    data.setdefault(_k, {})
data.setdefault("revenue", 0)
data.setdefault("seq", 0)

_dirty = False


def save():
    global _dirty
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    tmp.replace(FILE)
    _dirty = False


def touch():
    """Tez-tez o'zgaradigan narsalar (ko'rishlar, yangi userlar): keyinroq saqlanadi."""
    global _dirty
    _dirty = True


def flush():
    if _dirty:
        save()


def S() -> dict:
    return data["settings"]


def user(uid: int) -> dict:
    key = str(uid)
    if key not in data["users"]:
        data["users"][key] = {"balance": 0, "refs": 0, "ref_by": None, "joined": time.time()}
        save()
    return data["users"][key]


def money(n) -> str:
    return f"{int(n):,}".replace(",", " ") + " so'm"


def date(ts: float) -> str:
    return time.strftime("%d.%m.%Y", time.gmtime(ts + 5 * 3600))  # Toshkent vaqti


def bots_of(uid: int) -> list:
    return [(t, b) for t, b in data["bots"].items() if b["owner"] == uid]


def find(username: str):
    name = username.lower().lstrip("@")
    for token, b in data["bots"].items():
        if b["username"].lower() == name:
            return token, b
    return None, None


def make_bot(owner: int, kind: str, username: str) -> dict:
    return {
        "owner": owner,
        "type": kind,  # "kino" yoki "anime"
        "username": username,
        # Faqat Kino va Anime uchun sinov muddati; boshqa botlar birinchi davr uchun darhol to'lanadi.
        "expires": time.time() + (S()["trial_days"] * DAY if kind in ("kino", "anime") else S()["period_days"] * DAY),
        "blocked": False,
        "notified": False,
        "warned": False,
        "admins": [],
        "channels": [],
        "users": [],
        "greeting": "Salom! Botimizga xush kelibsiz 👋",
        "next_code": 1,
        "movies": {},
        "animes": {},
        "vip_channels": [],
        "vip_tiers": {},
        "vip_payments": {},
    }
