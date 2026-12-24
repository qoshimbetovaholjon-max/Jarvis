MANO BUILDER BOT v3.5V
====================
Versiya belgisi Builder, Kino, Anime, VIP va boshqa shablonlarning start/admin ekranlarida ko‘rsatiladi.

MANO BUILDER BOT — YANGILANGAN LOYIHA

Bot turlari:
- Kino bot va Anime bot: alohida kontent bazasi va alohida admin boshqaruvi.
- Mafia bot: guruhda ro'yxatdan o'tish, rollar, muhokama va ovoz berish.
- Referat bot: Google Gemini API yordamida referat yaratadi va DOCX yuboradi.
- Yumaloq video bot: videoni Telegram video-note formatiga aylantiradi.
- VIP bot: ko'p kanal, admin tasdiqlaydigan chek, shaxsiy join-request havolalari va admin boshqaradigan tariflar.

O'RNATISH
1. Python 3.11+ o'rnating.
2. pip install -r requirements.txt
3. Muhit o'zgaruvchilarini kiriting:
   BUILDER_TOKEN=asosiy_bot_tokeni
   TELEGRAM_TOKEN=Jarvis bot tokeni (agar Jarvis ham ishlatilsa)
   ADMIN_IDS=telegram_id1,telegram_id2
   GEMINI_API_KEY=Google_AI_Studio_API_kaliti
   GEMINI_MODEL=gemini-2.5-flash  (ixtiyoriy)
4. python main.py  (Builder va Jarvis alohida jarayonlarda)

Har bir yaratiladigan bot uchun @BotFather tokenini Mano Builder Bot ichiga yuboring.
Referat bot uchun GEMINI_API_KEY majburiy. Kalitni kodga yozmang va boshqalarga bermang.

MAFIA BUYRUQLARI (guruhda)
/mafia_open — ro'yxatdan o'tishni ochish
/join — qatnashish
/mafia_start — rollarni tarqatish (kamida 4 o'yinchi)
/vote TELEGRAM_ID — ovoz berish
/mafia_result — ovoz natijasi
/mafia_status — o'yinchilar ro'yxati

VIP BOTNI SOZLASH
1. VIP botga /admin yuboring.
2. «Kanal qo'shish» orqali bot administrator bo'lgan kanallarni ulang. Botga taklif havolasi yaratish huquqi kerak.
3. «Tarif qo'shish» orqali `Nomi | kun | narx` shaklida tarif kiriting.
4. «Karta sozlash» orqali to'lov ma'lumotini kiriting.
5. Foydalanuvchi tarif tanlaydi va chek rasmini yuboradi. Admin chekni tekshirib tasdiqlaydi.
6. Tasdiqdan so'ng bot har bir kanal uchun alohida shaxsiy so'rov havolasini yuboradi. Foydalanuvchi havolani bosganda uning kanalga kirish so'rovi avtomatik tasdiqlanadi.
7. VIP muddati tugaganda bot foydalanuvchini ulangan kanallardan chiqaradi.

ESLATMA
Telegram bot foydalanuvchini uning roziligisiz kanalga majburan qo'sha olmaydi. Shu sababli chek tasdiqlangach shaxsiy havola yuboriladi; foydalanuvchi havolani bosganda bot so'rovni avtomatik tasdiqlaydi.
