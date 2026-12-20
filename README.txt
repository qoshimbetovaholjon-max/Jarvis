MANO BUILDER BOT — YANGILANGAN LOYIHA

Yangi bot turlari:
- Referat bot: Google Gemini API yordamida istalgan tilda referat yaratadi va DOCX yuboradi.
- Mafia bot: guruhda ro'yxatdan o'tish, rollar, muhokama va ovoz berish.
- Chek DEMO bot: faqat DEMO / HAQIQIY TO'LOV EMAS deb belgilangan namuna TXT fayl yaratadi.

O'RNATISH
1. Python 3.11+ o'rnating.
2. pip install -r requirements.txt
3. Muhit o'zgaruvchilarini kiriting:
   BUILDER_TOKEN=asosiy_bot_tokeni
   ADMIN_IDS=telegram_id1,telegram_id2
   GEMINI_API_KEY=Google_AI_Studio_API_kaliti
   GEMINI_MODEL=gemini-2.5-flash  (ixtiyoriy)
4. python bot.py

Har bir yaratiladigan bot uchun @BotFather tokenini Mano Builder Bot ichiga yuboring.
Referat bot uchun GEMINI_API_KEY majburiy. Kalitni kodga yozmang va boshqalarga bermang.

MAFIA BUYRUQLARI (guruhda)
/mafia_open — ro'yxatdan o'tishni ochish
/join — qatnashish
/mafia_start — rollarni tarqatish (kamida 4 o'yinchi)
/vote TELEGRAM_ID — ovoz berish
/mafia_result — ovoz natijasi
/mafia_status — o'yinchilar ro'yxati

ESLATMA
DEMO chek bot haqiqiy bank cheki, to'lov tasdig'i yoki tranzaksiya hujjati yaratmaydi.
U faqat ko'zga tashlanadigan DEMO ogohlantirishi bilan test namunasi beradi.

MAVJUD FUNKSIYALAR
Kino va Anime botlarining mavjud modullari saqlangan. Anime botda kanal sozlash va kanalga post yuborish tugmalari ham saqlangan.
