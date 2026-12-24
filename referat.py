"""Gemini asosidagi ko'p tilli referat bot."""
import os
from io import BytesIO
from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, BufferedInputFile
from google import genai
from docx import Document
import common
import stickers

class R(StatesGroup):
    topic = State()
    length = State()


def menu(is_admin=False):
    rows = [[KeyboardButton(text="Referat yozish")], [KeyboardButton(text="Yordam")]]
    if is_admin:
        rows.append([KeyboardButton(text="Admin panel")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def build(token):
    dp = Dispatcher(storage=MemoryStorage())
    ar, ur = Router(), Router()
    b = common.bot_rec(token)
    is_admin = lambda uid: common.is_admin(b, uid)
    ar.message.filter(lambda m: bool(m.from_user) and is_admin(m.from_user.id))
    ar.callback_query.filter(lambda c: bool(c.from_user) and is_admin(c.from_user.id))
    common.add_admin(ar, token, lambda rec: ("<b>REFERAT BOT ADMIN PANELI</b>", None))

    @ur.message(CommandStart())
    async def start(m):
        common.register(b, m.from_user.id)
        await stickers.send(m.bot, m.chat.id, "document")
        await m.answer("<b>Ko'p tilli Referat bot</b> · <code>v3.5V</code>\n\nMavzuni yuboring — Gemini AI referatni mavzu tilida tayyorlaydi.", reply_markup=menu(is_admin(m.from_user.id)))

    @ur.message(F.text == "Yordam")
    async def help_(m):
        await m.answer("Referat yozish tugmasini bosing, mavzuni kiriting va hajmini tanlang. Til avtomatik aniqlanadi.")

    @ur.message(F.text == "Referat yozish")
    async def begin(m, state: FSMContext):
        await state.set_state(R.topic)
        await m.answer("Referat mavzusini yuboring. Istalgan tilda yozishingiz mumkin:")

    @ur.message(R.topic, F.text)
    async def topic(m, state: FSMContext):
        await state.update_data(topic=m.text.strip())
        await state.set_state(R.length)
        await m.answer("📄 Hajmini tanlang: 1 — qisqa, 2 — o'rtacha, 3 — batafsil.")

    @ur.message(R.length, F.text)
    async def length(m, state: FSMContext):
        sizes = {"1": "taxminan 500 so'z", "2": "taxminan 1000 so'z", "3": "taxminan 1800 so'z"}
        key = m.text.strip()
        if key not in sizes:
            return await m.answer("1, 2 yoki 3 raqamini yuboring.")
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            await state.clear()
            return await m.answer("⚠️ Gemini API kaliti serverda sozlanmagan. GEMINI_API_KEY muhit o'zgaruvchisini kiriting.")
        data = await state.get_data(); await state.clear()
        wait = await m.answer("⏳ Gemini referat tayyorlamoqda...")
        try:
            client = genai.Client(api_key=api_key)
            prompt = (
                "Write an original, well-structured academic-style school report. "
                "Detect the language of the topic and write the entire report in that same language. "
                "Include title, plan, introduction, logically divided main sections, conclusion, and a short bibliography suggestion. "
                "Do not invent precise citations or claim sources were consulted. "
                f"Length: {sizes[key]}. Topic: {data['topic']}"
            )
            model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
            response = await client.aio.models.generate_content(model=model, contents=prompt)
            result = (response.text or "").strip()
            if not result:
                raise RuntimeError("Gemini bo'sh javob qaytardi")
            doc = Document(); doc.add_heading("Referat", 0)
            for para in result.split("\n"):
                if para.strip(): doc.add_paragraph(para)
            bio = BytesIO(); doc.save(bio); bio.seek(0)
            filename = "referat.docx"
            await m.answer_document(BufferedInputFile(bio.read(), filename=filename), caption="✅ Referatingiz tayyor. Matn mavzu tilida yaratildi.")
            b["referat_requests"] = int(b.get("referat_requests", 0)) + 1
        except Exception as e:
            await m.answer(f"❌ Referat yaratishda xatolik: {str(e)[:350]}\nKeyinroq qayta urinib ko'ring.")
        finally:
            try: await wait.delete()
            except Exception: pass

    @ur.message(Command("cancel"))
    async def cancel(m, state: FSMContext):
        await state.clear(); await m.answer("Bekor qilindi.")

    dp.include_router(ar); dp.include_router(ur)
    return dp
