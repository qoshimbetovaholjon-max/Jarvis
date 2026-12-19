LOYIHA FAYLLARI

Fayllar:
- bot.py     Asosiy bot / markaziy boshqaruv paneli
- kino.py    Kino bot moduli
- anime.py   Anime bot moduli (kanalga post yuborish bilan)
- db.py      JSON ma'lumotlar bazasi
- common.py  Kino/Anime uchun umumiy obuna va VIP funksiyalari

O'rnatish:
1. Barcha 5 ta .py faylni bitta papkaga joylang.
2. Python 3.11+ va aiogram 3 o'rnatilgan bo'lsin.
3. BUILDER_TOKEN va ADMIN_IDS environment o'zgaruvchilarini kiriting.
4. python bot.py orqali ishga tushiring.

Muhim:
- bot.py markaziy panelida botlar ro'yxati va VIP boshqaruvi bor.
- Kino/Anime kontentini qo'shish va o'chirish kabi mavjud admin amallari tegishli botning o'zida /admin orqali ochiladi. Telegram botlari bir-birining nomidan foydalanuvchi sifatida /admin ocholmaydi.
- VIP har bir yaratilgan bot uchun alohida saqlanadi; VIP foydalanuvchi majburiy obuna tekshiruvidan o'tkazilmaydi.
- Anime kanaliga post joylash uchun anime botni kanalga administrator qilib qo'shing, so'ng anime bot /admin -> Kanalni sozlash orqali kanalni ulang.
- Fayllar Python sintaksisi bo'yicha tekshirildi. Telegram tokenlari, server muhiti va real kanalga yuborish sinovi bu yerda bajarilmadi.
