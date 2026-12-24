"""VIP obuna boti: chekni admin tasdiqlaydi, foydalanuvchiga har kanal uchun shaxsiy join-request havolasi beriladi."""
import asyncio
import html
import time
from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
import db
import common
import stickers

class V(StatesGroup):
    channel = State()
    tier = State()
    card = State()
    check = State()


def _admin_kb():
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="Tariflar"), KeyboardButton(text="Tarif qo'shish")],
        [KeyboardButton(text="Kanal qo'shish"), KeyboardButton(text="Kanallar")],
        [KeyboardButton(text="Karta sozlash"), KeyboardButton(text="Kutilayotgan cheklar")],
        [KeyboardButton(text="Panelni yopish")],
    ], resize_keyboard=True)


def _plans(b):
    return b.setdefault("vip_tiers", {})


def _channels(b):
    return b.setdefault("vip_channels", [])


def build(token):
    dp = Dispatcher(storage=MemoryStorage())
    admin, user = Router(), Router()
    b = common.bot_rec(token)
    is_admin = lambda uid: common.is_admin(b, uid)
    admin.message.filter(lambda m: bool(m.from_user) and is_admin(m.from_user.id))
    admin.callback_query.filter(lambda c: bool(c.from_user) and is_admin(c.from_user.id))

    @admin.message(Command("admin"))
    @admin.message(F.text == "Admin panel")
    async def admin_panel(m, state):
        await stickers.send(m.bot, m.chat.id, "gear")
        await state.clear()
        await m.answer(
            "<b>VIP BOT BOSHQARUVI</b> · <code>v3.5V</code>\n\n"
            f"Kanallar: {len(_channels(b))}\n"
            f"Tariflar: {len(_plans(b))}\n"
            f"Kutilayotgan cheklar: {sum(x.get('status') == 'pending' for x in b.setdefault('vip_payments', {}).values())}",
            reply_markup=_admin_kb())

    @admin.message(F.text == "Kanal qo'shish")
    async def add_channel(m, state):
        await state.set_state(V.channel)
        await m.answer(
            "🔒 <b>Maxfiy VIP kanal qo'shish</b>\n\n"
            "1. VIP botni maxfiy kanalingizga administrator qiling.\n"
            "2. Botga <b>Taklif havolalarini yaratish</b> va <b>Obunachilarni bloklash</b> huquqlarini bering.\n"
            "3. Kanal ichidagi istalgan postni shu botga forward qiling.\n\n"
            "Yoki kanal ID sini yuboring (masalan: <code>-1001234567890</code>).\n"
            "Ommaviy @username qabul qilinmaydi.")

    @admin.message(V.channel)
    async def save_channel(m, state):
        raw = (m.text or "").strip()
        chat_ref = None
        origin = getattr(m, "forward_origin", None)
        if origin is not None and getattr(origin, "type", None) == "channel":
            chat_ref = origin.chat.id
        elif getattr(m, "forward_from_chat", None) is not None:
            chat_ref = m.forward_from_chat.id
        elif raw and raw.startswith("-100") and raw[1:].isdigit():
            chat_ref = raw
        elif raw:
            return await m.answer("❌ Maxfiy kanal uchun @username emas, kanal postini forward qiling yoki -100... ID yuboring.")
        else:
            return await m.answer("❌ Kanal postini forward qiling yoki -100... ID yuboring.")

        try:
            chat = await m.bot.get_chat(chat_ref)
            if chat.type != "channel":
                return await m.answer("❌ Bu Telegram kanali emas. Maxfiy kanal postini forward qiling.")
            if getattr(chat, "username", None):
                return await m.answer("❌ Bu ommaviy kanal. Iltimos, username'siz maxfiy kanalni ulang.")
            me = await m.bot.get_me()
            member = await m.bot.get_chat_member(chat.id, me.id)
            if member.status not in ("administrator", "creator"):
                return await m.answer("❌ VIP bot avval maxfiy kanalga administrator qilib qo'shilishi kerak.")
            if not getattr(member, "can_invite_users", False) and member.status != "creator":
                return await m.answer("❌ Botga 'Taklif havolalarini yaratish' huquqini bering.")
            if not getattr(member, "can_restrict_members", False) and member.status != "creator":
                return await m.answer("⚠️ Botda 'Obunachilarni bloklash' huquqi yo'q. VIP muddati tugaganda kanalga kirish avtomatik yopilmasligi mumkin. Huquqni berib, qayta ulang.")
        except Exception as e:
            return await m.answer("Maxfiy kanalni tekshirib bo'lmadi. Bot kanalga admin qilinganini va ID to'g'riligini tekshiring: " + html.escape(str(e)[:220]))
        cid = str(chat.id)
        if cid not in _channels(b):
            _channels(b).append(cid)
            db.save()
        await state.clear()
        await m.answer(f"✅ Maxfiy kanal ulandi: <b>{html.escape(chat.title or cid)}</b>\n🔒 Kanal ID: <code>{cid}</code>", reply_markup=_admin_kb())

    @admin.message(F.text == "Kanallar")
    async def list_channels(m):
        channels = _channels(b)
        if not channels:
            return await m.answer("Hali kanal qo'shilmagan.", reply_markup=_admin_kb())
        kb = InlineKeyboardBuilder()
        for cid in channels:
            kb.button(text=f"{cid}", callback_data=f"vch:del:{cid}")
        kb.adjust(1)
        await m.answer("<b>VIP kanallar</b>\n" + "\n".join(f"• <code>{x}</code>" for x in channels), reply_markup=kb.as_markup())

    @admin.callback_query(F.data.startswith("vch:del:"))
    async def delete_channel(c):
        cid = c.data.split(":", 2)[2]
        if cid in _channels(b):
            _channels(b).remove(cid)
            db.save()
        await c.answer("Kanal olib tashlandi")
        await c.message.edit_text("Kanal ro'yxati yangilandi.")

    @admin.message(F.text == "Tarif qo'shish")
    async def add_tier(m, state):
        await state.set_state(V.tier)
        await m.answer("Tarifni quyidagi shaklda yuboring:\n<b>Nomi | kun | narx</b>\nMasalan: 30 kunlik | 30 | 25000")

    @admin.message(V.tier, F.text)
    async def save_tier(m, state):
        parts = [x.strip() for x in m.text.split("|")]
        if len(parts) != 3 or not parts[0] or len(parts[0].encode("utf-8")) > 45 or not parts[1].isdigit() or not parts[2].isdigit() or int(parts[1]) < 1 or int(parts[2]) < 1:
            return await m.answer("Format xato. Masalan: 30 kunlik | 30 | 25000")
        name, days, price = parts[0], int(parts[1]), int(parts[2])
        _plans(b)[name] = {"days": days, "price": price}
        db.save(); await state.clear()
        await m.answer(f"✅ Tarif saqlandi: <b>{html.escape(name)}</b> — {days} kun / {db.money(price)}", reply_markup=_admin_kb())

    @admin.message(F.text == "Tariflar")
    async def list_tiers(m):
        plans = _plans(b)
        if not plans:
            return await m.answer("Tarif yo'q. «Tarif qo'shish» tugmasini bosing.", reply_markup=_admin_kb())
        kb = InlineKeyboardBuilder()
        lines = []
        for name, item in plans.items():
            lines.append(f"<b>{html.escape(name)}</b> — {item['days']} kun / {db.money(item['price'])}")
            kb.button(text=f"{name[:30]}", callback_data="vtier:del:" + name[:40])
        kb.adjust(1)
        await m.answer("<b>Tariflar</b>\n\n" + "\n".join(lines), reply_markup=kb.as_markup())

    @admin.callback_query(F.data.startswith("vtier:del:"))
    async def delete_tier(c):
        name = c.data[len("vtier:del:"):]
        if name in _plans(b):
            del _plans(b)[name]
            db.save()
        await c.answer("Tarif o'chirildi")
        await c.message.edit_text("Tariflar ro'yxati yangilandi.")

    @admin.message(F.text == "Karta sozlash")
    async def set_card(m, state):
        await state.set_state(V.card)
        await m.answer("To'lov uchun karta raqami va egasining ismini yuboring:")

    @admin.message(V.card, F.text)
    async def save_card(m, state):
        b["vip_card"] = m.text.strip()
        db.save(); await state.clear()
        await m.answer("✅ Karta ma'lumoti saqlandi.", reply_markup=_admin_kb())

    @admin.message(F.text == "Kutilayotgan cheklar")
    async def pending(m):
        items = [(pid, p) for pid, p in b.setdefault("vip_payments", {}).items() if p.get("status") == "pending"]
        if not items:
            return await m.answer("Kutilayotgan chek yo'q.", reply_markup=_admin_kb())
        await m.answer(f"Kutilayotgan cheklar: {len(items)}")
        for pid, p in items[-20:]:
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"vpay:ok:{pid}"), InlineKeyboardButton(text="❌ Rad etish", callback_data=f"vpay:no:{pid}")]])
            try:
                await m.bot.send_photo(m.chat.id, p["file_id"], caption=f"VIP to'lov #{pid}\n👤 <code>{p['user']}</code>\n{html.escape(p['tier'])}\n💰 {db.money(p['price'])}", reply_markup=kb)
            except Exception:
                await m.answer(f"#{pid} — user {p['user']} — {p['tier']} — {db.money(p['price'])}", reply_markup=kb)

    @admin.callback_query(F.data.startswith("vpay:"))
    async def review_payment(c):
        _, action, pid = c.data.split(":", 2)
        payment = b.setdefault("vip_payments", {}).get(pid)
        if not payment or payment.get("status") != "pending":
            return await c.answer("Bu chek avval ko'rib chiqilgan.", show_alert=True)
        if action == "no":
            payment["status"] = "rejected"
            db.save()
            await common_notify(c.bot, int(payment["user"]), "❌ VIP to'lovingiz admin tomonidan rad etildi. Qo'llab-quvvatlash xizmatiga murojaat qiling.")
            await c.message.edit_caption((c.message.caption or "") + "\n\n❌ RAD ETILDI")
            return await c.answer("Rad etildi")
        if not _channels(b):
            return await c.answer("Avval VIP kanal qo'shing.", show_alert=True)
        links = {}
        try:
            for cid in _channels(b):
                invite = await c.bot.create_chat_invite_link(int(cid), creates_join_request=True, expire_date=int(time.time() + 86400), name=f"VIP-{payment['user']}-{pid}")
                links[cid] = invite.invite_link
        except Exception as e:
            for cid, link in links.items():
                try: await c.bot.revoke_chat_invite_link(int(cid), link)
                except Exception: pass
            return await c.answer("Havola yaratilmadi. Botning kanal huquqlarini tekshiring: " + str(e)[:100], show_alert=True)
        payment["status"] = "approved"
        payment["approved_at"] = time.time()
        payment["invite_links"] = links
        payment["expires"] = time.time() + int(payment["days"]) * db.DAY
        db.save()
        uid = int(payment["user"])
        payment["link_messages"] = {}
        intro = (
            "✅ <b>To'lov tasdiqlandi!</b>\\n\\n"
            "Maxfiy kanalga kirish uchun quyidagi <b>Kanal</b> yozuvini bosing. "
            "Havola nusxalash va ulashishdan himoyalangan. "
            "Kanalga muvaffaqiyatli kirganingizdan so'ng bu xabar avtomatik o'chiriladi.\\n\\n"
        )
        for cid, link in links.items():
            sent = await c.bot.send_message(
                uid,
                intro + f'🔒 <a href="{html.escape(link, quote=True)}">Kanal</a>'
                + f"\\n\\nTarif: {html.escape(payment['tier'])}"
                + f"\\n📅 Amal qilish muddati: {db.date(payment['expires'])} gacha.",
                disable_web_page_preview=True,
                protect_content=True,
            )
            payment["link_messages"][cid] = sent.message_id
        db.save()
        await c.message.edit_caption((c.message.caption or "") + "\n\n✅ TASDIQLANDI")
        await c.answer("Tasdiqlandi; shaxsiy havolalar yuborildi")

    @user.message(CommandStart())
    async def start(m):
        await stickers.send(m.bot, m.chat.id, "vip")
        common.register(b, m.from_user.id)
        plans = _plans(b)
        if not plans:
            return await m.answer("<b>VIP obuna</b> · <code>v3.5V</code>\nTariflar hozircha sozlanmagan.")
        kb = InlineKeyboardBuilder()
        for name, item in plans.items():
            kb.button(text=f"{name} · {db.money(item['price'])}", callback_data="vbuy:" + name[:45])
        kb.adjust(1)
        await m.answer("<b>VIP obunani tanlang</b> · <code>v3.5V</code>\n\nTarifni tanlang, to'lov qiling va chek rasmini yuboring.", reply_markup=kb.as_markup())

    @user.callback_query(F.data.startswith("vbuy:"))
    async def buy(c, state):
        name = c.data[5:]
        item = _plans(b).get(name)
        if not item:
            return await c.answer("Tarif topilmadi. /start ni qayta bosing.", show_alert=True)
        await state.update_data(vip_tier=name)
        card = b.get("vip_card") or "Karta ma'lumoti hali admin tomonidan sozlanmagan."
        await c.message.answer(f"<b>{html.escape(name)}</b>\n📅 {item['days']} kun\n💰 {db.money(item['price'])}\n\nTo'lov ma'lumoti:\n{html.escape(card)}\n\nTo'lovdan keyin chek rasmini yuboring.")
        await state.set_state(V.check)
        await c.answer()

    @user.message(V.check, F.photo)
    async def receive_check(m, state):
        data = await state.get_data(); name = data.get("vip_tier")
        item = _plans(b).get(name)
        if not item:
            await state.clear()
            return await m.answer("Tarif o'chirilgan. /start orqali qayta tanlang.")
        db.data["seq"] = int(db.data.get("seq", 0)) + 1
        pid = str(db.data["seq"])
        b.setdefault("vip_payments", {})[pid] = {
            "user": m.from_user.id, "tier": name, "days": int(item["days"]),
            "price": int(item["price"]), "file_id": m.photo[-1].file_id,
            "status": "pending", "created_at": time.time()
        }
        db.save(); await state.clear()
        await m.answer("✅ Chekingiz adminga yuborildi. Tasdiqlangach, VIP kanal havolalari yuboriladi.")
        for aid in [int(b.get("owner", 0)), *[int(x) for x in b.get("admins", [])]]:
            try:
                kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"vpay:ok:{pid}"), InlineKeyboardButton(text="❌ Rad etish", callback_data=f"vpay:no:{pid}")]])
                await m.bot.send_photo(aid, m.photo[-1].file_id, caption=f"VIP to'lov #{pid}\n👤 <code>{m.from_user.id}</code>\n{html.escape(name)}\n💰 {db.money(item['price'])}", reply_markup=kb)
            except Exception:
                pass

    @user.chat_join_request()
    async def approve_join(req):
        uid = req.from_user.id
        link = req.invite_link.invite_link if req.invite_link else None
        found = None
        for payment in b.setdefault("vip_payments", {}).values():
            if payment.get("status") == "approved" and str(payment.get("user")) == str(uid) and link in payment.get("invite_links", {}).values():
                found = payment; break
        if found:
            await req.bot.approve_chat_join_request(req.chat.id, uid)
            try:
                await req.bot.revoke_chat_invite_link(req.chat.id, link)
            except Exception:
                pass
            cid = str(req.chat.id)
            found.setdefault("joined_channels", []).append(cid)
            # Foydalanuvchiga yuborilgan himoyalangan "Kanal" xabarini o'chirish.
            message_id = found.setdefault("link_messages", {}).pop(cid, None)
            if message_id:
                try:
                    await req.bot.delete_message(uid, int(message_id))
                except Exception:
                    pass
            db.save()
        else:
            await req.bot.decline_chat_join_request(req.chat.id, uid)

    async def expiry_worker(bot):
        while True:
            now = time.time()
            for payment in b.setdefault("vip_payments", {}).values():
                if payment.get("status") != "approved" or payment.get("expired") or float(payment.get("expires", 0)) > now:
                    continue
                uid = int(payment["user"])
                another_active = any(
                    other is not payment and other.get("status") == "approved"
                    and int(other.get("user", 0)) == uid
                    and not other.get("expired") and float(other.get("expires", 0)) > now
                    for other in b.setdefault("vip_payments", {}).values()
                )
                if not another_active:
                    for cid in payment.get("joined_channels", []):
                        try:
                            await bot.ban_chat_member(int(cid), uid)
                            await bot.unban_chat_member(int(cid), uid, only_if_banned=True)
                        except Exception:
                            pass
                for cid, link in payment.get("invite_links", {}).items():
                    try:
                        await bot.revoke_chat_invite_link(int(cid), link)
                    except Exception:
                        pass
                payment["expired"] = True
                db.save()
                try:
                    await bot.send_message(uid, "⏰ VIP obunangiz muddati tugadi.")
                except Exception:
                    pass
            await asyncio.sleep(60)

    expiry_task = None
    async def on_startup(bot):
        nonlocal expiry_task
        expiry_task = asyncio.create_task(expiry_worker(bot))
    async def on_shutdown(bot):
        if expiry_task:
            expiry_task.cancel()
            try: await expiry_task
            except asyncio.CancelledError: pass
    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    @user.message(Command("cancel"))
    async def cancel(m, state):
        await state.clear(); await m.answer("Bekor qilindi. /start orqali qayta boshlang.")

    dp.include_router(admin)
    dp.include_router(user)
    return dp


async def common_notify(bot, uid, text):
    try:
        await bot.send_message(uid, text, disable_web_page_preview=True)
    except Exception:
        pass
