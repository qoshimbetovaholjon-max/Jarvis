Builder bot (1-bosqich)

Sozlash (Railway Variables)

• BUILDER_TOKEN — builder botning o'z tokeni (@BotFather)
• BUILDER_KEY — ixtiyoriy. Berilmasa, bot kalitni o'zi yaratadi va builder.key faylida saqlaydi
(joylashuvi DB_PATH bilan bir papkada; BUILDER_KEY_PATH bilan o'zgartirish mumkin).
Muhim: bu fayl yo'qolsa, saqlangan tokenlar ochilmaydi. Railway'da DB_PATH ni Volume ichiga qo'ying
(masalan /data/builder.db), shunda konteyner yangilanganda ham kalit va baza saqlanib qoladi.
• MAX_BOTS_PER_USER — har foydalanuvchi uchun bot limiti (standart 3)
• DB_PATH — ixtiyoriy, standart builder.db

Kutubxonalar: python-telegram-bot==20.8, cryptography

Oqim

1. /start → menyu
2. «🤖 Bot yaratish» → shablon tanlash
3. BotFather tokenini yuborish (xabar darhol o'chiriladi)
4. Token Telegram'da tekshiriladi, shifrlanib saqlanadi, child bot ishga tushadi
5. «📂 Botlarim» → yaratilgan botlar ro'yxati

Fayllar (yangilangan)

• builder_bot.py — builder (bot yaratish oqimi, shablonlar ro'yxati)
• child_app.py — kino, anime, AI shablonlari va admin paneli; mafia/referat shu yerdan ulanadi
• mafia_logic.py — mafia qoidalari (rollar, ovoz, g'olib), Telegram'siz sinaladi
• mafia_bot.py — mafia Telegram qismi (lobby, shaxsiy rollar, tun/kun)
• referat_bot.py — referat yozish oqimi
• ai_client.py — umumiy AI chaqiruvi (AI_API_URL, AI_API_KEY, AI_MODEL)

Mafia

• Guruhda /mafia yozing. Qo'shilish tugmasi, kamida 4 o'yinchi, yaratuvchi «Boshlash» bosadi.
• Rollar shaxsiy xabarda. Har bir o'yinchi avval botga shaxsiy /start yozishi shart.
• Tun: mafia o'ldiradi, doktor saqlaydi, komissar tekshiradi. Kun: guruhda ovoz beriladi.
• Vaqtlar: MAFIA_LOBBY_SEC (180), MAFIA_NIGHT_SEC (60), MAFIA_DAY_SEC (90).
• Bot guruhda admin bo'lishi yoki privacy mode o'chiq bo'lishi tavsiya etiladi.
• /mafiastop — yaratuvchi o'yinni to'xtatadi.

Referat

• /start, mavzuni yozing, sahifa sonini tanlang (3, 5, 10, 15). Bot .txt fayl yuboradi.
• AI_API_KEY kerak. Bot soxta manba va statistika yozmaslikka undaydi, lekin tekshirish talab qilinadi.

Shablonlar

• kino_code — kod yozsa javob beradi (hozircha namunaviy)
• inline_kino — hozircha faqat /start (inline rejim keyingi bosqich)
• dumaloq — hozircha faqat /start (video qayta ishlash keyingi bosqich)
