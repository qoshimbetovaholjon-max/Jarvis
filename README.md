# Builder bot (1-bosqich)

## Sozlash (Railway Variables)
- `BUILDER_TOKEN` — builder botning o'z tokeni (@BotFather)
- `BUILDER_KEY` — shifrlash kaliti. Bir marta yarating:
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
  Kalitni yo'qotmang: u bo'lmasa saqlangan tokenlarni ochib bo'lmaydi.
- `MAX_BOTS_PER_USER` — har foydalanuvchi uchun bot limiti (standart 3)
- `DB_PATH` — ixtiyoriy, standart `builder.db`

Kutubxonalar: `python-telegram-bot==20.8`, `cryptography`

## Oqim
1. `/start` → menyu
2. «🤖 Bot yaratish» → shablon tanlash
3. BotFather tokenini yuborish (xabar darhol o'chiriladi)
4. Token Telegram'da tekshiriladi, shifrlanib saqlanadi, child bot ishga tushadi
5. «📂 Botlarim» → yaratilgan botlar ro'yxati

## Shablonlar
- `kino_code` — kod yozsa javob beradi (hozircha namunaviy)
- `inline_kino` — hozircha faqat /start (inline rejim keyingi bosqich)
- `dumaloq` — hozircha faqat /start (video qayta ishlash keyingi bosqich)
