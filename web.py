"""Veb panel: foydalanuvchi kabineti va admin paneli (aiohttp).

Kirish: builder botda /panel yuboriladi -> har kimga shaxsiy doimiy havola -> cookie sessiya.
"""
import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import time
from collections import Counter
from urllib.parse import parse_qsl, quote

from aiohttp import web

import db
from db import money

log = logging.getLogger("web")
esc = html.escape

CTX: dict = {}      # setup() to'ldiradi: bot, admins, start_child, stop_child, token_re, me
SESS: dict = {}     # sid -> {"uid", "csrf", "exp"}

SESSION_TTL = int(os.environ.get("SESSION_DAYS", "90")) * 86400   # kirgandan keyin necha kun eslab qoladi
SESS_FILE = db.DATA_DIR / "sessions.json"
_last_save = 0.0


def _save_sessions():
    """Sessiyalar diskka yoziladi: server qayta ishga tushsa ham foydalanuvchi chiqib ketmaydi."""
    global _last_save
    _last_save = time.time()
    now = time.time()
    live = {k: v for k, v in SESS.items() if v["exp"] > now}
    try:
        tmp = SESS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(live), "utf-8")
        tmp.replace(SESS_FILE)
    except Exception:
        log.exception("Sessiyalarni saqlab bo'lmadi")


def _load_sessions():
    try:
        if SESS_FILE.exists():
            now = time.time()
            for k, v in json.loads(SESS_FILE.read_text("utf-8")).items():
                if v.get("exp", 0) > now:
                    SESS[k] = v
    except Exception:
        log.exception("Sessiyalarni o'qib bo'lmadi")


_load_sessions()

KINDS = {
    "kino": ("🎬", "Kino bot"),
    "anime": ("🎌", "Anime bot"),
    "mafia": ("🎭", "Mafia bot"),
    "referat": ("📝", "Referat bot"),
    "circle": ("🔵", "Yumaloq video bot"),
}


def kind_of(b: dict):
    return KINDS.get(b["type"], ("🤖", b["type"]))
NUM = {
    "price_kino": "🎬 Kino bot narxi (so'm)",
    "price_anime": "🎌 Anime bot narxi (so'm)",
    "price_mafia": "🎭 Mafia bot narxi (so'm)",
    "price_referat": "📝 Referat bot narxi (so'm)",
    "price_circle": "🔵 Yumaloq video narxi (so'm)",
    "period_days": "📅 Davr (kun)",
    "trial_days": "🎁 Sinov (kun)",
    "max_bots": "🤖 Bot limiti",
    "ref_bonus": "👥 Referal bonus (so'm)",
    "min_topup": "💳 Minimal to'lov (so'm)",
}
TXT = {"card": "💳 Karta ma'lumoti", "support": "🛟 Aloqa"}

CSS = """
:root{--bg:#f3f5fa;--card:#fff;--text:#1a2133;--mut:#69738a;--pri:#2f6bff;--ok:#12a150;--bad:#d92d3a;--line:#e3e7f0}
@media(prefers-color-scheme:dark){:root{--bg:#0d1220;--card:#161d2f;--text:#e7ebf5;--mut:#95a1bb;--pri:#5b8cff;--ok:#34d399;--bad:#f87171;--line:#252f47}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between;padding:12px 16px;background:var(--card);border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
nav{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center}
a{color:var(--pri);text-decoration:none}
main{max-width:980px;margin:0 auto;padding:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px;margin-bottom:16px}
.grid .card{margin:0}
.card h3{margin:0 0 10px;font-size:1.05rem}
.big{font-size:1.5rem;font-weight:700}
.mut,small{color:var(--mut)}
.scroll{overflow-x:auto}
table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:top;font-size:.95rem}
input,select,textarea{width:100%;padding:10px 12px;margin:4px 0 10px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--text);font:inherit}
button{padding:9px 14px;border:0;border-radius:10px;background:var(--pri);color:#fff;font:inherit;cursor:pointer}
button.bad{background:var(--bad)}
button.ok{background:var(--ok)}
button.link{background:none;color:var(--pri);padding:0}
form{margin:0}
.act{display:flex;flex-wrap:wrap;gap:6px}
.act form{display:inline-flex;gap:6px}
.act input{width:90px;margin:0}
.flash{background:var(--card);border:1px solid var(--pri);border-radius:12px;padding:10px 14px;margin-bottom:16px}
.tabs{display:flex;flex-wrap:wrap;gap:8px 16px;margin-bottom:16px}
.cols{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}
.card,.flash{animation:up .45s ease both}
.grid .card:nth-child(2){animation-delay:.06s}.grid .card:nth-child(3){animation-delay:.12s}
.grid .card:nth-child(4){animation-delay:.18s}.grid .card:nth-child(5){animation-delay:.24s}
@keyframes up{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
header{background:linear-gradient(120deg,#2f6bff,#8a3ffc,#ff4f81);background-size:220% 220%;animation:flow 9s ease infinite;color:#fff;border:0}
header a,header b,button.link{color:#fff}
@keyframes flow{0%,100%{background-position:0 50%}50%{background-position:100% 50%}}
.card{transition:transform .2s,box-shadow .2s}.card:hover{transform:translateY(-3px);box-shadow:0 10px 26px #2f6bff26}
.grid .card:nth-child(1){border-top:3px solid #2f6bff}.grid .card:nth-child(2){border-top:3px solid #12a150}
.grid .card:nth-child(3){border-top:3px solid #ff9f1c}.grid .card:nth-child(4){border-top:3px solid #8a3ffc}
.grid .card:nth-child(5){border-top:3px solid #ff4f81}
.big{background:linear-gradient(90deg,#2f6bff,#8a3ffc);-webkit-background-clip:text;background-clip:text;color:transparent}
button{background:linear-gradient(135deg,#2f6bff,#6a5cff);transition:transform .15s,box-shadow .15s,filter .15s}
button:hover{transform:translateY(-2px);box-shadow:0 8px 18px #2f6bff40;filter:brightness(1.08)}
button:active{transform:scale(.97)}
button.ok{background:linear-gradient(135deg,#12a150,#2bd37b)}
button.bad{background:linear-gradient(135deg,#d92d3a,#ff6b6b)}
button.link{background:none;box-shadow:none}
.tabs a{padding:6px 14px;border-radius:999px;background:var(--card);border:1px solid var(--line);transition:.2s}
.tabs a:hover{background:var(--pri);color:#fff;transform:translateY(-2px)}
tr{transition:background .2s}tr:hover td{background:#2f6bff10}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
"""

TG_SCRIPT = (
    '<script src="https://telegram.org/js/telegram-web-app.js"></script>'
    "<script>try{Telegram.WebApp.ready();Telegram.WebApp.expand()}catch(e){}</script>"
)

LOGIN_HELP = (
    '<div class="card"><h3>🔐 Kirish</h3>'
    "<p>Telegramdagi builder botga <b>/panel</b> yuboring. Bot sizga <b>shaxsiy doimiy havola</b> beradi. "
    "Har kim o'z paneliga o'z havolasi orqali kiradi.</p></div>"
)
ADMIN_TABS = (
    '<div class="tabs"><a href="/admin">📊 Umumiy</a><a href="/admin/bots">🤖 Botlar</a>'
    '<a href="/admin/users">👥 Foydalanuvchilar</a><a href="/admin/settings">⚙️ Sozlamalar</a></div>'
)


# ---------------- Yordamchilar ----------------
def base_url() -> str:
    url = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")
    if not url:
        url = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")  # Render o'zi beradi
    if not url:
        dom = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip()  # Railway o'zi beradi
        if dom:
            url = "https://" + dom
    return url


def user_key(uid: int) -> str:
    """Har bir foydalanuvchining shaxsiy doimiy kaliti (bazada saqlanadi)."""
    u = db.user(uid)
    if not u.get("web_key"):
        u["web_key"] = secrets.token_urlsafe(32)
        db.save()
    return u["web_key"]


def reset_key(uid: int) -> None:
    """Havolani yangilaydi: eski havola va eski sessiyalar ishlamay qoladi."""
    db.user(uid)["web_key"] = secrets.token_urlsafe(32)
    for sid in [k for k, v in SESS.items() if v["uid"] == uid]:
        del SESS[sid]
    db.save()
    _save_sessions()


def login_link(uid: int):
    base = base_url()
    if not base:
        return None
    return f"{base}/login?k={uid}.{user_key(uid)}"


async def set_menu_button(bot, uid: int):
    """Chatdagi pastki tugmani shu foydalanuvchining shaxsiy veb paneliga bog'laydi."""
    link = login_link(uid)
    if not link or not link.startswith("https://"):
        return
    from aiogram.types import MenuButtonWebApp, WebAppInfo

    try:
        await bot.set_chat_menu_button(
            chat_id=uid, menu_button=MenuButtonWebApp(text="🌐 Veb panel", web_app=WebAppInfo(url=link))
        )
    except Exception:
        log.warning("Menyu tugmasini o'rnatib bo'lmadi (uid=%s)", uid)


def current(request):
    s = SESS.get(request.cookies.get("sid", ""))
    if s and s["exp"] > time.time():
        s["exp"] = time.time() + SESSION_TTL
        if time.time() - _last_save > 600:
            _save_sessions()
        return s
    return None


def csrf(s: dict) -> str:
    return f'<input type="hidden" name="csrf" value="{s["csrf"]}">'


def status(b: dict) -> str:
    if b.get("blocked"):
        return "⛔"
    return "🟢" if b["expires"] > time.time() else "🔴"


def active(b: dict) -> bool:
    return not b.get("blocked") and b["expires"] > time.time()


def go(path: str, msg: str = ""):
    sep = "&" if "?" in path else "?"
    raise web.HTTPSeeOther(path + (f"{sep}m={quote(msg)}" if msg else ""))


def render(request, s, title: str, body: str):
    msg = request.query.get("m", "")
    flash = f'<div class="flash">{esc(msg)}</div>' if msg else ""
    nav = ""
    if s:
        nav = '<a href="/">🏠 Kabinet</a><a href="/topup">💳 Pul kiritish</a>'
        if s["uid"] in CTX["admins"]:
            nav += '<a href="/admin">⚙️ Admin</a>'
    doc = (
        '<!doctype html><html lang="uz"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title><style>{CSS}</style></head><body>"
        f"<header><b>🤖 Bot platforma</b><nav>{nav}</nav></header>"
        f"<main>{flash}{body}</main>" + TG_SCRIPT + "</body></html>"
    )
    return web.Response(text=doc, content_type="text/html")


def auth(admin: bool = False):
    def deco(fn):
        async def wrapper(request):
            s = current(request)
            if not s:
                return render(request, None, "Kirish", LOGIN_HELP)
            if admin and s["uid"] not in CTX["admins"]:
                raise web.HTTPForbidden(text="Ruxsat yo'q")
            if request.method == "POST":
                form = await request.post()
                if not secrets.compare_digest(str(form.get("csrf", "")).encode(), s["csrf"].encode()):
                    raise web.HTTPForbidden(text="CSRF xatosi. Sahifani yangilab qayta urinib ko'ring.")
                return await fn(request, s, form)
            return await fn(request, s)

        return wrapper

    return deco


async def notify(uid, text: str):
    try:
        await CTX["bot"].send_message(int(uid), text)
    except Exception:
        pass


def money_(n) -> str:
    return esc(money(n))


# ---------------- Kirish ----------------
async def login(request):
    k = request.query.get("k", "")
    uid_s, _, secret = k.partition(".")
    u = db.data["users"].get(uid_s) if uid_s.isdigit() else None
    ok = bool(u and secret and secrets.compare_digest(str(u.get("web_key", "")).encode(), secret.encode()))
    if not ok:
        if current(request):  # allaqachon kirgan bo'lsa, kabinetga o'tkazamiz
            raise web.HTTPSeeOther("/")
        return render(
            request, None, "Kirish",
            '<div class="card">❌ Havola noto\'g\'ri yoki yangilangan.</div>' + LOGIN_HELP,
        )
    sid = secrets.token_urlsafe(32)
    SESS[sid] = {"uid": int(uid_s), "csrf": secrets.token_urlsafe(16), "exp": time.time() + SESSION_TTL}
    _save_sessions()
    resp = web.HTTPSeeOther("/")
    secure = base_url().startswith("https")
    resp.set_cookie("sid", sid, httponly=True, samesite="None" if secure else "Lax", secure=secure, max_age=SESSION_TTL)
    raise resp


# ---------------- Telegram Mini App (BotFather uchun bitta umumiy havola) ----------------
def verify_init_data(init_data: str, bot_token: str, max_age: int = 7 * 86400):
    """Telegram Mini App initData imzosini tekshiradi. To'g'ri bo'lsa foydalanuvchi ID'sini qaytaradi."""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True))
        got = pairs.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not got or not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(pairs.get("auth_date", "0")) > max_age:
            return None
        return int(json.loads(pairs["user"])["id"])
    except Exception:
        return None


APP_PAGE = (
    "<!doctype html><html lang=\"uz\"><head><meta charset=\"utf-8\">"
    "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Yuklanmoqda...</title>"
    "<style>body{font:16px system-ui,sans-serif;display:grid;place-items:center;height:100vh;margin:0;"
    "background:#0d1220;color:#e7ebf5}.s{width:42px;height:42px;border:4px solid #2f6bff33;border-top-color:#2f6bff;"
    "border-radius:50%;animation:r 1s linear infinite;margin:0 auto 14px}@keyframes r{to{transform:rotate(360deg)}}</style>"
    "<script src=\"https://telegram.org/js/telegram-web-app.js\"></script></head><body>"
    "<div style=\"text-align:center\"><div class=\"s\"></div><div id=\"m\">Kirilmoqda...</div></div><script>"
    "var t=window.Telegram&&Telegram.WebApp;function e(x){document.getElementById('m').textContent=x}"
    "if(t&&t.initData){t.ready();t.expand();fetch('/auth',{method:'POST',headers:{'Content-Type':'application/json'},"
    "body:JSON.stringify({initData:t.initData})}).then(function(r){return r.json()}).then(function(j){"
    "if(j.ok){location.replace('/')}else{e(j.error||'Xatolik')}}).catch(function(){e('Aloqa xatosi')})}"
    "else{e('Bu sahifani Telegram ichidan oching: botga /panel yuboring.')}</script></body></html>"
)


async def app_page(request):
    return web.Response(text=APP_PAGE, content_type="text/html")


async def auth_telegram(request):
    try:
        data = await request.json()
    except Exception:
        return web.json_response({"ok": False, "error": "Noto'g'ri so'rov"}, status=400)
    uid = verify_init_data(str(data.get("initData", "")), CTX["bot"].token)
    if not uid:
        return web.json_response({"ok": False, "error": "Telegram imzosi tasdiqlanmadi"}, status=403)
    db.user(uid)
    sid = secrets.token_urlsafe(32)
    SESS[sid] = {"uid": uid, "csrf": secrets.token_urlsafe(16), "exp": time.time() + SESSION_TTL}
    _save_sessions()
    resp = web.json_response({"ok": True})
    secure = base_url().startswith("https")
    resp.set_cookie("sid", sid, httponly=True, samesite="None" if secure else "Lax", secure=secure, max_age=SESSION_TTL)
    return resp


# ---------------- Foydalanuvchi kabineti ----------------
@auth()
async def index(request, s):
    uid = s["uid"]
    u = db.user(uid)
    st = db.S()
    mine = db.bots_of(uid)
    rows = ""
    for _, b in mine:
        emoji, name = kind_of(b)
        un = esc(b["username"])
        price = money_(st.get("price_" + b["type"], 0))
        rows += (
            f'<tr><td>{status(b)} {emoji} <a href="https://t.me/{un}" target="_blank" rel="noopener">@{un}</a>'
            f"<br><small>{name}</small></td>"
            f'<td>{db.date(b["expires"])}</td><td>{len(b["users"])}</td>'
            f'<td class="act"><form method="post" action="/bot/extend">{csrf(s)}'
            f'<input type="hidden" name="u" value="{un}"><button>🔄 Uzaytirish · {price}</button></form>'
            f'<form method="post" action="/bot/delete" onsubmit="return confirm(\'Bot butunlay o\u02bbchiriladi. Davom etasizmi?\')">'
            f'{csrf(s)}<input type="hidden" name="u" value="{un}"><button class="bad">🗑</button></form></td></tr>'
        )
    table = (
        '<div class="scroll"><table><tr><th>Bot</th><th>Muddat</th><th>Foydalanuvchi</th><th></th></tr>'
        + rows + "</table></div>"
        if rows else '<p class="mut">Hali bot yo\'q. Pastdan yarating.</p>'
    )
    kind_options = "".join(
        f'<option value="{k}">{KINDS[k][0]} {KINDS[k][1]} · {money_(st.get("price_" + k, 0))}</option>'
        for k in CTX["types"]
    )
    me = esc(CTX.get("me", ""))
    ref = f"https://t.me/{me}?start=ref_{uid}" if me else ""
    body = (
        '<div class="grid">'
        f'<div class="card"><small>💰 Balans</small><div class="big">{money_(u["balance"])}</div></div>'
        f'<div class="card"><small>🤖 Botlar</small><div class="big">{len(mine)}</div></div>'
        f'<div class="card"><small>👥 Referallar</small><div class="big">{u["refs"]}</div></div></div>'
        f'<div class="card"><h3>📂 Botlarim</h3>{table}</div>'
        f'<div class="card"><h3>➕ Yangi bot</h3><form method="post" action="/bot/create">{csrf(s)}'
        f'<select name="kind">{kind_options}</select>'
        '<input name="token" type="password" placeholder="@BotFather bergan token" required autocomplete="off">'
        f"<button>Yaratish</button><br><small>🎁 Dastlabki {st['trial_days']} kun bepul, keyin {st['period_days']} kunlik narx balansdan yechiladi.</small></form></div>"
        + (f'<div class="card"><h3>🎁 Referal havolangiz</h3><input readonly value="{esc(ref)}" onclick="this.select()">'
           f'<small>Har bir taklif uchun {money_(st["ref_bonus"])} olasiz.</small></div>' if ref else "")
    )
    return render(request, s, "Kabinet", body)


@auth()
async def bot_create(request, s, form):
    uid = s["uid"]
    kind = str(form.get("kind", ""))
    token = str(form.get("token", "")).strip()
    if kind not in CTX["types"]:
        go("/", "Noto'g'ri bot turi")
    if not re.match(CTX["token_re"], token):
        go("/", "Token noto'g'ri ko'rinishda")
    if token in db.data["bots"]:
        go("/", "Bu bot allaqachon ulangan")
    if uid not in CTX["admins"] and len(db.bots_of(uid)) >= db.S()["max_bots"]:
        go("/", f"Limit: eng ko'pi bilan {db.S()['max_bots']} ta bot")
    from aiogram import Bot

    try:
        test = Bot(token)
        try:
            me = await test.get_me()
        finally:
            await test.session.close()
    except Exception:
        go("/", "Token noto'g'ri yoki bot topilmadi")
    db.user(uid)
    db.data["bots"][token] = db.make_bot(uid, kind, me.username)
    db.save()
    CTX["start_child"](token)
    go("/", f"✅ @{me.username} yaratildi va ishga tushdi")


@auth()
async def bot_extend(request, s, form):
    token, b = db.find(str(form.get("u", "")))
    if not b or b["owner"] != s["uid"]:
        go("/", "Bot topilmadi")
    price = db.S()["price_" + b["type"]]
    u = db.user(s["uid"])
    if u["balance"] < price:
        go("/", f"Balans yetarli emas. Kerak: {money(price)}, bor: {money(u['balance'])}")
    u["balance"] -= price
    b["expires"] = max(time.time(), b["expires"]) + db.S()["period_days"] * db.DAY
    b["notified"] = b["warned"] = False
    db.save()
    CTX["start_child"](token)
    go("/", f"✅ @{b['username']} {db.date(b['expires'])} gacha uzaytirildi")


@auth()
async def bot_delete(request, s, form):
    token, b = db.find(str(form.get("u", "")))
    if not b or b["owner"] != s["uid"]:
        go("/", "Bot topilmadi")
    CTX["stop_child"](token)
    db.data["bots"].pop(token, None)
    db.save()
    go("/", "🗑 Bot o'chirildi")


# ---------------- Pul kiritish ----------------
@auth()
async def topup_page(request, s):
    st = db.S()
    hist = ""
    mine = [(k, t) for k, t in db.data["topups"].items() if t["user"] == s["uid"]][-10:]
    labels = {"pending": "⏳ Kutilmoqda", "ok": "✅ Tasdiqlandi", "no": "❌ Rad etildi"}
    for k, t in reversed(mine):
        hist += f"<tr><td>#{esc(k)}</td><td>{money_(t['amount'])}</td><td>{labels.get(t['status'], '')}</td></tr>"
    hist_html = (
        f'<div class="card"><h3>🧾 So\'nggi to\'lovlar</h3><div class="scroll"><table>{hist}</table></div></div>' if hist else ""
    )
    body = (
        '<div class="card"><h3>💳 Pul kiritish</h3>'
        f'<p>To\'lov ma\'lumotlari:</p><div class="card" style="white-space:pre-wrap">{esc(str(st["card"]))}</div>'
        f'<form method="post" action="/topup" enctype="multipart/form-data">{csrf(s)}'
        f'<label>Summa (so\'m), minimal {money_(st["min_topup"])}'
        '<input name="amount" type="number" inputmode="numeric" required></label>'
        '<label>To\'lov cheki (rasm)<input name="check" type="file" accept="image/*" required></label>'
        "<button>Yuborish</button></form>"
        "<small>Chekni admin ko'rib chiqadi. Tasdiqlansa balansingiz avtomatik to'ldiriladi.</small></div>"
        + hist_html
    )
    return render(request, s, "Pul kiritish", body)


@auth()
async def topup_send(request, s, form):
    st = db.S()
    digits = re.sub(r"\D", "", str(form.get("amount", "")))
    if not digits or int(digits) < st["min_topup"]:
        go("/topup", f"Summa kamida {money(st['min_topup'])} bo'lishi kerak")
    amount = int(digits)
    f = form.get("check")
    if not isinstance(f, web.FileField) or not (f.content_type or "").startswith("image/"):
        go("/topup", "Chekni rasm sifatida yuklang")
    data = f.file.read(8 * 1024 * 1024 + 1)
    if not data or len(data) > 8 * 1024 * 1024:
        go("/topup", "Rasm bo'sh yoki 8 MB dan katta")
    db.user(s["uid"])
    db.data["seq"] += 1
    tid = str(db.data["seq"])
    db.data["topups"][tid] = {"user": s["uid"], "amount": amount, "status": "pending", "ts": time.time()}
    db.save()
    from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"top:ok:{tid}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"top:no:{tid}"),
    ]])
    caption = f"💳 <b>Yangi to'lov #{tid}</b> (veb panel)\n👤 <code>{s['uid']}</code>\n💰 {money_(amount)}"
    for admin in CTX["admins"]:
        try:
            await CTX["bot"].send_photo(
                admin, BufferedInputFile(data, filename=f"check_{tid}.jpg"), caption=caption, reply_markup=kb
            )
        except Exception:
            log.exception("Chekni adminga yuborib bo'lmadi")
    go("/topup", "✅ Chek yuborildi. Admin tasdiqlashini kuting.")


# ---------------- Admin ----------------
async def process_topup(tid: str, act: str) -> str:
    t = db.data["topups"].get(tid)
    if not t or t["status"] != "pending":
        return "Bu to'lov allaqachon ko'rib chiqilgan"
    if act == "ok":
        t["status"] = "ok"
        db.user(t["user"])["balance"] += t["amount"]
        db.data["revenue"] += t["amount"]
        db.save()
        await notify(t["user"], f"✅ To'lov tasdiqlandi! Balansingizga {money(t['amount'])} qo'shildi.")
        return f"✅ #{tid} tasdiqlandi"
    t["status"] = "no"
    db.save()
    await notify(t["user"], "❌ To'lovingiz rad etildi. Savol bo'lsa, qo'llab-quvvatlashga yozing.")
    return f"❌ #{tid} rad etildi"


@auth(admin=True)
async def admin_home(request, s):
    bots = list(db.data["bots"].values())
    pend = [(k, t) for k, t in db.data["topups"].items() if t["status"] == "pending"]
    rows = ""
    for k, t in pend[-30:]:
        rows += (
            f"<tr><td>#{esc(k)}</td><td><code>{t['user']}</code></td><td>{money_(t['amount'])}</td>"
            f'<td class="act"><form method="post" action="/admin/topup">{csrf(s)}<input type="hidden" name="id" value="{esc(k)}">'
            '<button class="ok" name="act" value="ok">✅</button><button class="bad" name="act" value="no">❌</button></form></td></tr>'
        )
    pend_html = (
        f'<div class="scroll"><table><tr><th>ID</th><th>Foydalanuvchi</th><th>Summa</th><th></th></tr>{rows}</table></div>'
        "<small>Chek rasmi adminlarga Telegramda yuborilgan.</small>" if rows else '<p class="mut">Kutilayotgan to\'lov yo\'q.</p>'
    )
    type_cards = "".join(
        f'<div class="card"><small>{KINDS[k][0]} {KINDS[k][1]}</small>'
        f'<div class="big">{sum(b["type"] == k for b in bots)}</div></div>'
        for k in CTX["types"]
    )
    body = (
        ADMIN_TABS
        + '<div class="grid">'
        f'<div class="card"><small>👥 Foydalanuvchilar</small><div class="big">{len(db.data["users"])}</div></div>'
        + type_cards +
        f'<div class="card"><small>🟢 Faol</small><div class="big">{sum(active(b) for b in bots)}</div></div>'
        f'<div class="card"><small>💰 Jami kiritilgan</small><div class="big">{money_(db.data["revenue"])}</div></div></div>'
        f'<div class="card"><h3>💳 Kutilayotgan to\'lovlar</h3>{pend_html}</div>'
        f'<div class="card"><h3>📣 Rassilka</h3><form method="post" action="/admin/cast" '
        f'onsubmit="return confirm(\'Hamma foydalanuvchilarga yuborilsinmi?\')">{csrf(s)}'
        '<textarea name="text" rows="4" maxlength="4000" placeholder="Xabar matni" required></textarea>'
        "<button>Yuborish</button></form></div>"
    )
    return render(request, s, "Admin", body)


@auth(admin=True)
async def admin_topup(request, s, form):
    msg = await process_topup(str(form.get("id", "")), str(form.get("act", "")))
    go("/admin", msg)


@auth(admin=True)
async def admin_cast(request, s, form):
    text = str(form.get("text", "")).strip()[:4000]
    if not text:
        go("/admin", "Matn bo'sh")

    async def run():
        for uid in list(db.data["users"]):
            try:
                await CTX["bot"].send_message(int(uid), text, parse_mode=None)
            except Exception:
                pass
            await asyncio.sleep(0.05)

    asyncio.create_task(run())
    go("/admin", f"📣 {len(db.data['users'])} ta foydalanuvchiga yuborilmoqda...")


@auth(admin=True)
async def admin_bots(request, s):
    rows = ""
    for _, b in list(db.data["bots"].items())[-100:]:
        emoji, _name = kind_of(b)
        un = esc(b["username"])
        hid = f'{csrf(s)}<input type="hidden" name="u" value="{un}">'
        rows += (
            f'<tr><td>{status(b)} {emoji} <a href="https://t.me/{un}" target="_blank" rel="noopener">@{un}</a>'
            f'<br><small>egasi: <code>{b["owner"]}</code> · {len(b["users"])} ta user</small></td>'
            f'<td>{db.date(b["expires"])}</td><td class="act">'
            f'<form method="post" action="/admin/bot">{hid}<button name="act" value="toggle">'
            f'{"✅ Ochish" if b.get("blocked") else "⛔ Bloklash"}</button></form>'
            f'<form method="post" action="/admin/bot">{hid}<input type="hidden" name="act" value="days">'
            '<input name="days" type="number" placeholder="+kun" required><button>➕</button></form>'
            f'<form method="post" action="/admin/bot" onsubmit="return confirm(\'O\u02bbchirilsinmi?\')">{hid}'
            '<button class="bad" name="act" value="delete">🗑</button></form></td></tr>'
        )
    body = (
        ADMIN_TABS
        + '<div class="card"><h3>🤖 Botlar</h3><div class="scroll"><table><tr><th>Bot</th><th>Muddat</th><th></th></tr>'
        + rows + "</table></div></div>"
    )
    return render(request, s, "Botlar", body)


@auth(admin=True)
async def admin_bot(request, s, form):
    token, b = db.find(str(form.get("u", "")))
    if not b:
        go("/admin/bots", "Bot topilmadi")
    act = str(form.get("act", ""))
    if act == "toggle":
        b["blocked"] = not b.get("blocked", False)
        if b["blocked"]:
            CTX["stop_child"](token)
        db.save()
        go("/admin/bots", "Saqlandi")
    if act == "days":
        d = str(form.get("days", "")).strip()
        if not re.match(r"^-?\d+$", d):
            go("/admin/bots", "Kun sonini raqam bilan yozing")
        b["expires"] = max(time.time(), b["expires"]) + int(d) * db.DAY
        b["notified"] = b["warned"] = False
        db.save()
        go("/admin/bots", f"✅ Muddat: {db.date(b['expires'])}")
    if act == "delete":
        CTX["stop_child"](token)
        db.data["bots"].pop(token, None)
        db.save()
        go("/admin/bots", "🗑 O'chirildi")
    go("/admin/bots")


@auth(admin=True)
async def admin_users(request, s):
    q = request.query.get("q", "").strip()
    owners = Counter(b["owner"] for b in db.data["bots"].values())
    items = sorted(db.data["users"].items(), key=lambda kv: kv[1].get("joined", 0), reverse=True)
    if q:
        items = [(k, v) for k, v in items if q in k]
    rows = "".join(
        f"<tr><td><code>{esc(k)}</code></td><td>{money_(v['balance'])}</td><td>{owners.get(int(k), 0)}</td><td>{v['refs']}</td></tr>"
        for k, v in items[:100]
    )
    body = (
        ADMIN_TABS
        + f'<div class="cols"><div class="card"><h3>💰 Balans berish</h3><form method="post" action="/admin/balance">{csrf(s)}'
        '<input name="uid" placeholder="Foydalanuvchi ID" required inputmode="numeric">'
        '<input name="amount" placeholder="Summa (manfiy bo\'lsa ayiriladi)" required>'
        "<button>Saqlash</button></form></div>"
        '<div class="card"><h3>🔎 Qidirish</h3><form method="get" action="/admin/users">'
        f'<input name="q" placeholder="ID" value="{esc(q)}"><button>Qidirish</button></form></div></div>'
        '<div class="card"><h3>👥 Foydalanuvchilar</h3><div class="scroll"><table>'
        "<tr><th>ID</th><th>Balans</th><th>Botlar</th><th>Referal</th></tr>" + rows + "</table></div></div>"
    )
    return render(request, s, "Foydalanuvchilar", body)


@auth(admin=True)
async def admin_balance(request, s, form):
    uid, amount = str(form.get("uid", "")).strip(), str(form.get("amount", "")).strip()
    if not uid.isdigit() or not re.match(r"^-?\d+$", amount):
        go("/admin/users", "ID va summani raqam bilan yozing")
    if uid not in db.data["users"]:
        go("/admin/users", "Bunday foydalanuvchi yo'q")
    u = db.user(int(uid))
    u["balance"] += int(amount)
    db.save()
    sign = "+" if int(amount) >= 0 else ""
    await notify(uid, f"💰 Balansingiz o'zgardi: {sign}{money(int(amount))}")
    go("/admin/users", f"✅ Yangi balans: {money(u['balance'])}")


@auth(admin=True)
async def admin_settings(request, s):
    st = db.S()
    fields = "".join(
        f'<label>{esc(label)}<input name="{k}" type="number" min="0" value="{esc(str(st[k]))}"></label>'
        for k, label in NUM.items()
    )
    fields += "".join(
        f'<label>{esc(label)}<textarea name="{k}" rows="3">{esc(str(st[k]))}</textarea></label>' for k, label in TXT.items()
    )
    body = (
        ADMIN_TABS
        + f'<div class="card"><h3>⚙️ Sozlamalar</h3><form method="post" action="/admin/settings">{csrf(s)}{fields}'
        "<button>Saqlash</button></form></div>"
    )
    return render(request, s, "Sozlamalar", body)


@auth(admin=True)
async def admin_settings_save(request, s, form):
    st = db.S()
    for k in NUM:
        v = str(form.get(k, "")).strip()
        if v.isdigit():
            st[k] = int(v)
    for k in TXT:
        if k in form:
            st[k] = str(form.get(k)).strip()
    db.save()
    go("/admin/settings", "✅ Saqlandi")


# ---------------- Server ----------------
async def _headers(request, response):
    response.headers["Content-Security-Policy"] = "frame-ancestors 'self' https://*.telegram.org https://web.telegram.org"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"


async def health(request):
    return web.Response(text="ok")


def make_app() -> web.Application:
    app = web.Application(client_max_size=10 * 1024 * 1024)
    app.on_response_prepare.append(_headers)
    app.add_routes([
        web.get("/health", health),
        web.get("/login", login),
        web.get("/app", app_page),
        web.post("/auth", auth_telegram),
        web.get("/", index),
        web.post("/bot/create", bot_create),
        web.post("/bot/extend", bot_extend),
        web.post("/bot/delete", bot_delete),
        web.get("/topup", topup_page),
        web.post("/topup", topup_send),
        web.get("/admin", admin_home),
        web.post("/admin/topup", admin_topup),
        web.post("/admin/cast", admin_cast),
        web.get("/admin/bots", admin_bots),
        web.post("/admin/bot", admin_bot),
        web.get("/admin/users", admin_users),
        web.post("/admin/balance", admin_balance),
        web.get("/admin/settings", admin_settings),
        web.post("/admin/settings", admin_settings_save),
    ])
    return app


def setup(bot, admins, start_child, stop_child, token_re, types=None):
    avail = [k for k in (types or ("kino", "anime")) if k in KINDS]
    CTX.update(bot=bot, admins=set(admins), start_child=start_child, stop_child=stop_child,
               token_re=token_re, types=avail)


async def start():
    """Veb serverni yoqadi. Xato bo'lsa botlarni to'xtatmaydi."""
    try:
        port = int(os.environ.get("PORT", "8080"))
        runner = web.AppRunner(make_app())
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", port).start()
        CTX["me"] = (await CTX["bot"].get_me()).username
        log.info("Veb panel ishga tushdi: port %s, manzil: %s", port, base_url() or "(domen sozlanmagan)")
    except Exception:
        log.exception("Veb panel yoqilmadi")
