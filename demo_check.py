"""Faqat aniq DEMO belgili namuna chek generatori."""
from io import BytesIO
from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, BufferedInputFile
import common

class C(StatesGroup):
    title = State(); amount = State()

def build(token):
    dp = Dispatcher(storage=MemoryStorage()); ar, ur = Router(), Router()
    b = common.bot_rec(token)
    is_admin = lambda uid: common.is_admin(b, uid)
    ar.message.filter(lambda m: bool(m.from_user) and is_admin(m.from_user.id))
    ar.callback_query.filter(lambda c: bool(c.from_user) and is_admin(c.from_user.id))
    common.add_admin(ar, token, lambda rec: ("🧾 <b>DEMO CHEK BOT ADMIN PANELI</b>", None))
    kb = lambda: ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🧾 Namuna chek yaratish")],[KeyboardButton(text="ℹ️ Bu nima?")]], resize_keyboard=True)

    @ur.message(CommandStart())
    async def start(m):
        common.register(b, m.from_user.id)
        await m.answer("🧾 <b>DEMO chek generatori</b>\nFaqat dizayn va test uchun namuna hujjat yaratadi. Har bir faylda HAQIQIY TO'LOV EMAS degan belgi bo'ladi.", reply_markup=kb())

    @ur.message(F.text == "ℹ️ Bu nima?")
    async def info(m):
        await m.answer("Bu bot bank yoki to'lov tizimi cheki emas. Haqiqiy to'lov isboti, qalbaki kvitansiya yoki tranzaksiya tasdig'i yaratmaydi.")

    @ur.message(F.text == "🧾 Namuna chek yaratish")
    async def begin(m, state: FSMContext):
        await state.set_state(C.title); await m.answer("Test loyihasi yoki mahsulot nomini kiriting:")

    @ur.message(C.title, F.text)
    async def title(m, state: FSMContext):
        await state.update_data(title=m.text[:80]); await state.set_state(C.amount)
        await m.answer("Namuna summasini kiriting (faqat dizayn testi uchun):")

    @ur.message(C.amount, F.text)
    async def amount(m, state: FSMContext):
        clean = m.text.strip().replace(" ", "")
        if not clean.isdigit() or int(clean) > 999999999: return await m.answer("Summani raqam bilan kiriting.")
        d = await state.get_data(); await state.clear()
        amt = f"{int(clean):,}".replace(",", " ")
        content = (
            "==================================================\n"
            "          DEMO / NAMUNA — HAQIQIY TO'LOV EMAS\n"
            "==================================================\n\n"
            "                 TEST HUJJATI\n"
            f"Nomi: {d['title']}\n"
            f"Namuna summa: {amt}\n"
            "Holat: DEMO — TRANZAKSIYA BAJARILMAGAN\n"
            "Sana: test ma'lumoti\n\n"
            "Bu hujjat faqat interfeysni sinash uchun yaratilgan.\n"
            "To'lov tasdig'i yoki moliyaviy hujjat sifatida yaroqsiz.\n"
            "==================================================\n"
            "       DEMO ONLY • NOT A PAYMENT RECEIPT\n"
        )
        file = BufferedInputFile(content.encode("utf-8"), filename="DEMO_namuna_chek.txt")
        await m.answer_document(file, caption="⚠️ DEMO — haqiqiy to'lov cheki emas.")

    @ur.message(Command("cancel"))
    async def cancel(m, state: FSMContext):
        await state.clear(); await m.answer("Bekor qilindi.")

    dp.include_router(ar); dp.include_router(ur); return dp
