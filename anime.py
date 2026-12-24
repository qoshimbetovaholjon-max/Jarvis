"""Zamonaviy ko'p qismli ANIME bot moduli."""
import html
from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
import common, db
from common import bot_rec, is_admin, rows_of
PER_PAGE=20
class A(StatesGroup):
    code=State(); poster=State(); title=State(); desc=State(); video=State(); epnum=State(); addcode=State(); delcode=State()
    channel=State(); postcode=State()
def menu(b,uid):
    rows=[[KeyboardButton(text='🔍 Qidirish'),KeyboardButton(text='🔥 Top animelar')],[KeyboardButton(text='📚 Barcha animelar')],[KeyboardButton(text='💎 VIP')]]
    if is_admin(b,uid): rows.append([KeyboardButton(text='⚙️ Admin panel')])
    return ReplyKeyboardMarkup(keyboard=rows,resize_keyboard=True)
def panel(b):
    eps=sum(len(x['episodes']) for x in b['animes'].values()); kb=InlineKeyboardBuilder()
    kb.button(text='➕ Anime qoʻshish',callback_data='a:add'); kb.button(text='🎞 Qism qoʻshish',callback_data='a:ep'); kb.button(text='🗑 Anime oʻchirish',callback_data='a:del'); kb.button(text='📡 Kanalni sozlash',callback_data='a:channel'); kb.button(text='📣 Kanalga post',callback_data='a:post'); common.common_buttons(kb); kb.adjust(2)
    return (f'⚙️ <b>ANIME BOT — boshqaruv</b>\n\n🎌 Animelar: {len(b["animes"])}\n🎞 Qismlar: {eps}\n👥 Foydalanuvchilar: {len(b["users"])}',kb.as_markup())
def card(code,a): return f'🎌 <b>{html.escape(a["title"])}</b>\n\n{html.escape(a.get("desc",""))}\n\n🔢 Kod: <code>{code}</code>\n🎞 Qismlar: {len(a["episodes"])}\n👁 Koʻrishlar: {a["views"]}'
def ep_markup(code,episodes,page=0):
    episodes=sorted(episodes,key=lambda ep:int(ep.get('number',1)))
    total=len(episodes); start=page*PER_PAGE; end=min(total,start+PER_PAGE); rows=[]
    for i in range(start,end,5): rows.append([InlineKeyboardButton(text=f'▶️ {int(episodes[n].get("number",n+1))}-qism',callback_data=f'ep:{code}:{int(episodes[n].get("number",n+1))}') for n in range(i,min(i+5,end))])
    nav=[]
    if page: nav.append(InlineKeyboardButton(text='⬅️',callback_data=f'epp:{code}:{page-1}'))
    if end<total: nav.append(InlineKeyboardButton(text='➡️',callback_data=f'epp:{code}:{page+1}'))
    if nav: rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)
def all_markup(b,page):
    items=sorted(b['animes'].items(),key=lambda kv:kv[0]); chunk=items[page*10:page*10+10]
    rows=[[InlineKeyboardButton(text=f'🎌 {a["title"][:40]}',callback_data=f'an:{code}')] for code,a in chunk]; nav=[]
    if page: nav.append(InlineKeyboardButton(text='⬅️',callback_data=f'all:{page-1}'))
    if (page+1)*10<len(items): nav.append(InlineKeyboardButton(text='➡️',callback_data=f'all:{page+1}'))
    if nav: rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)
async def show(bot,chat_id,b,code):
    a=b['animes'][code]; a['views']+=1; db.touch(); kb=ep_markup(code,a['episodes'])
    if a.get('poster'): await bot.send_photo(chat_id,a['poster'],caption=card(code,a),reply_markup=kb)
    else: await bot.send_message(chat_id,card(code,a),reply_markup=kb)
def build(token):
    dp=Dispatcher(storage=MemoryStorage()); ar=Router(); only_admin=lambda e:bool(e.from_user) and is_admin(bot_rec(token),e.from_user.id)
    ar.message.filter(only_admin); ar.callback_query.filter(only_admin)

    def anime_admin_keyboard():
        return ReplyKeyboardMarkup(keyboard=[
            [KeyboardButton(text='📊 Statistika'), KeyboardButton(text='👥 Foydalanuvchilar')],
            [KeyboardButton(text='📢 Majburiy obuna'), KeyboardButton(text='➕ Admin qoʻshish')],
            [KeyboardButton(text='➕ Anime qoʻshish'), KeyboardButton(text='🎞 Qism qoʻshish')],
            [KeyboardButton(text='🗑 Anime oʻchirish')],
            [KeyboardButton(text='📡 Kanalni sozlash'), KeyboardButton(text='📣 Kanalga post')],
            [KeyboardButton(text='💎 VIP berish'), KeyboardButton(text='⬅️ Panelni yopish')],
        ], resize_keyboard=True)

    common.add_admin(ar,token,panel,anime_admin_keyboard)

    @ar.message(F.text == '📡 Kanalni sozlash')
    async def channel_from_keyboard(m,state):
        await state.set_state(A.channel)
        await m.answer(
            '📡 Post joylanadigan kanal username yoki ID sini yuboring.\n'
            'Masalan: @my_anime_channel yoki -1001234567890\n\n'
            'Bot kanalga administrator qilib qoʻshilgan va post yuborish huquqiga ega boʻlishi kerak.'
        )

    @ar.message(F.text == '📣 Kanalga post')
    async def post_from_keyboard(m,state):
        b=bot_rec(token)
        if not b.get('channel'):
            await m.answer('Avval «📡 Kanalni sozlash» tugmasi orqali kanalni ulang.')
            return
        await state.set_state(A.postcode)
        await m.answer('📣 Kanalga joylanadigan anime kodini yuboring:')

    @ar.message(F.text == '➕ Anime qoʻshish')
    async def add_from_keyboard(m,state):
        await state.set_state(A.code); await m.answer('🔢 Yangi anime kodi:')
    @ar.message(F.text == '🎞 Qism qoʻshish')
    async def add_episode_from_keyboard(m,state):
        await state.set_state(A.addcode); await m.answer('🎞 Qism qoʻshiladigan anime kodini yuboring:')
    @ar.message(F.text == '🗑 Anime oʻchirish')
    async def delete_from_keyboard(m,state):
        await state.set_state(A.delcode); await m.answer('🗑 Oʻchiriladigan anime kodini yuboring:')

    @ar.callback_query(F.data=='a:channel')
    async def set_channel(c,state):
        await state.set_state(A.channel)
        await c.message.answer(
            "📡 Post joylanadigan kanal username yoki ID sini yuboring.\n"
            "Masalan: @my_anime_channel yoki -1001234567890\n\n"
            "Bot kanalga administrator qilib qoʻshilgan va post yuborish huquqiga ega boʻlishi kerak."
        )
        await c.answer()

    @ar.message(A.channel,F.text)
    async def save_channel(m,state):
        channel=m.text.strip()
        if not (channel.startswith('@') or channel.startswith('-100') or channel.lstrip('-').isdigit()):
            return await m.answer("Kanalni @username yoki -100... ID ko'rinishida yuboring.")
        b=bot_rec(token)
        try:
            chat=await m.bot.get_chat(channel)
            me=await m.bot.get_me()
            member=await m.bot.get_chat_member(chat.id, me.id)
            if member.status not in ("administrator", "creator"):
                return await m.answer("Botga kanalda administrator huquqini bering va qayta urinib ko'ring.")
        except Exception as e:
            return await m.answer(
                "❌ Kanalga ulanish amalga oshmadi. Bot kanalga qoʻshilganini tekshiring.\n"
                f"<code>{html.escape(str(e)[:250])}</code>"
            )
        b['channel']=str(chat.id)
        db.save()
        await state.clear()
        await m.answer(f"✅ Kanal saqlandi: <code>{chat.id}</code>\nEndi «📣 Kanalga post» tugmasidan foydalaning.")

    @ar.callback_query(F.data=='a:post')
    async def start_post(c,state):
        b=bot_rec(token)
        if not b.get('channel'):
            await c.message.answer("Avval «📡 Kanalni sozlash» orqali kanalni ulang.")
            return await c.answer()
        await state.set_state(A.postcode)
        await c.message.answer("📣 Kanalga joylanadigan anime kodini yuboring:")
        await c.answer()

    @ar.message(A.postcode,F.text)
    async def publish_anime(m,state):
        b=bot_rec(token)
        code=m.text.strip()
        a=b['animes'].get(code)
        if not a:
            return await m.answer("❌ Bunday anime kodi topilmadi. Kodni qayta yuboring yoki /cancel.")
        if not a.get('episodes'):
            return await m.answer("Bu animega hali qism qoʻshilmagan.")
        try:
            caption=card(code,a)
            markup=ep_markup(code,a['episodes'])
            if a.get('poster'):
                sent=await m.bot.send_photo(b['channel'],a['poster'],caption=caption,reply_markup=markup)
            else:
                sent=await m.bot.send_message(b['channel'],caption,reply_markup=markup)
        except Exception as e:
            return await m.answer(
                "❌ Kanalga post yuborilmadi. Bot kanal administratori ekanini va "
                "post yuborish huquqi borligini tekshiring.\n"
                f"<code>{html.escape(str(e)[:300])}</code>"
            )
        await state.clear()
        await m.answer(f"✅ <b>{html.escape(a['title'])}</b> kanalingizga joylandi.\n🆔 Post ID: <code>{sent.message_id}</code>")
    @ar.callback_query(F.data=='a:add')
    async def add(c,state): await state.set_state(A.code); await c.message.answer('🔢 Yangi anime uchun takrorlanmagan kodni yuboring.\nBekor: /cancel'); await c.answer()
    @ar.message(A.code,F.text)
    async def code(m,state):
        b=bot_rec(token); v=m.text.strip()
        if not v.isdigit(): return await m.answer('Kod faqat raqam boʻlsin.')
        if v in b['animes']: return await m.answer('Bu kod band. Boshqa kod yuboring.')
        await state.update_data(code=v); await state.set_state(A.poster); await m.answer('🖼 Anime posterini yuboring yoki /skip bosing:')
    @ar.message(A.poster,F.photo)
    async def poster(m,state): await state.update_data(poster=m.photo[-1].file_id); await state.set_state(A.title); await m.answer('✍️ Anime nomini yozing:')
    @ar.message(A.poster,Command('skip'))
    async def skip_poster(m,state): await state.update_data(poster=None); await state.set_state(A.title); await m.answer('✍️ Anime nomini yozing:')
    @ar.message(A.title,F.text)
    async def title(m,state): await state.update_data(title=m.text.strip()); await state.set_state(A.desc); await m.answer('📝 Anime tavsifini yozing yoki /skip:')
    async def start_video(m,state,desc):
        await state.update_data(desc=desc); await state.set_state(A.video); await m.answer('🎬 Birinchi qism videosini yuboring (video yoki MP4 fayl):')
    @ar.message(A.desc,F.text)
    async def desc(m,state): await start_video(m,state,m.text.strip())
    @ar.message(A.desc,Command('skip'))
    async def desc_skip(m,state): await start_video(m,state,'')
    @ar.message(A.video,F.video|F.document)
    async def video(m,state):
        if m.document and m.document.mime_type and not m.document.mime_type.startswith('video/'): return await m.answer('Faqat video yoki video fayl yuboring.')
        await state.update_data(fid=m.video.file_id if m.video else m.document.file_id,kind='video' if m.video else 'document'); await state.set_state(A.epnum); await m.answer('🔢 Bu videoning qism raqamini kiriting (masalan, 1):')
    @ar.message(A.epnum,F.text)
    async def epnum(m,state):
        if not m.text.strip().isdigit() or int(m.text.strip())<1: return await m.answer('Qism raqamini musbat butun son qilib yuboring.')
        d=await state.get_data(); b=bot_rec(token); code=d['code']; a=b['animes'].get(code)
        if a is None:
            a={'title':d['title'],'poster':d.get('poster'),'desc':d.get('desc',''),'episodes':[],'views':0}
            b['animes'][code]=a
        num=int(m.text.strip())
        a['episodes']=[x for x in a['episodes'] if x.get('number')!=num]; a['episodes'].append({'number':num,'file_id':d['fid'],'kind':d['kind']}); a['episodes'].sort(key=lambda x:x.get('number',0)); db.save(); await state.clear()
        await m.answer(f'✅ <b>{html.escape(a["title"])}</b> saqlandi.\n🔢 Anime kodi: <code>{code}</code>\n🎞 {num}-qism qoʻshildi.\nYana qism: ⚙️ Admin panel → 🎞 Qism qoʻshish')
    @ar.callback_query(F.data=='a:ep')
    async def add_ep(c,state): await state.set_state(A.addcode); await c.message.answer('🎞 Qism qoʻshiladigan anime kodini yuboring:'); await c.answer()
    @ar.message(A.addcode,F.text)
    async def add_code(m,state):
        b=bot_rec(token); code=m.text.strip()
        if code not in b['animes']: return await m.answer('Bunday anime kodi topilmadi.')
        await state.update_data(code=code); await state.set_state(A.video); await m.answer(f'🎬 <b>{html.escape(b["animes"][code]["title"])}</b> uchun yangi qism videosini yuboring:')
    @ar.callback_query(F.data=='a:del')
    async def delete(c,state): await state.set_state(A.delcode); await c.message.answer('🗑 Oʻchiriladigan anime kodini yuboring:'); await c.answer()
    @ar.message(A.delcode,F.text)
    async def delete_do(m,state):
        b=bot_rec(token)
        if b['animes'].pop(m.text.strip(),None): db.save(); await state.clear(); await m.answer('🗑 Anime oʻchirildi.')
        else: await m.answer('Bunday kod topilmadi. /cancel')
    ur=Router(); common.add_user(ur,token,menu)
    async def allowed(m):
        b=bot_rec(token); common.register(b,m.from_user.id); return await common.gate(m.bot,b,m.from_user.id,m)
    @ur.message(CommandStart())
    async def start(m):
        if await allowed(m): await m.answer(f"{bot_rec(token)['greeting']}\n\n✨ <b>v3.5V</b>",reply_markup=menu(bot_rec(token),m.from_user.id))
    @ur.message(F.text=='🔍 Qidirish')
    async def ask(m): await m.answer('🔎 Anime kodini yoki nomini yuboring:')
    @ur.message(F.text=='🔥 Top animelar')
    async def top(m):
        if not await allowed(m): return
        b=bot_rec(token); best=sorted(b['animes'].items(),key=lambda kv:kv[1]['views'],reverse=True)[:10]
        if not best: return await m.answer('Hozircha animelar yoʻq.')
        kb=InlineKeyboardBuilder()
        for code,a in best: kb.button(text=f'🎌 {a["title"][:35]} · {a["views"]}👁',callback_data=f'an:{code}')
        kb.adjust(1); await m.answer('🔥 <b>TOP ANIMELAR</b>',reply_markup=kb.as_markup())
    @ur.message(F.text=='📚 Barcha animelar')
    async def all_list(m):
        if not await allowed(m): return
        b=bot_rec(token)
        if not b['animes']: return await m.answer('Hozircha animelar yoʻq.')
        await m.answer('📚 <b>BARCHA ANIMELAR</b>',reply_markup=all_markup(b,0))
    @ur.callback_query(F.data.startswith('all:'))
    async def all_page(c): await c.message.edit_reply_markup(reply_markup=all_markup(bot_rec(token),int(c.data[4:]))); await c.answer()
    @ur.callback_query(F.data.startswith('an:'))
    async def anime(c):
        b=bot_rec(token)
        if not await common.gate(c.bot,b,c.from_user.id,c.message): return await c.answer()
        code=c.data[3:]
        if code in b['animes']: await show(c.bot,c.from_user.id,b,code)
        await c.answer()
    @ur.callback_query(F.data.startswith('epp:'))
    async def ep_page(c):
        _,code,page=c.data.split(':'); a=bot_rec(token)['animes'].get(code)
        if a: await c.message.edit_reply_markup(reply_markup=ep_markup(code,a['episodes'],int(page)))
        await c.answer()
    @ur.callback_query(F.data.startswith('ep:'))
    async def episode(c):
        b=bot_rec(token)
        if not await common.gate(c.bot,b,c.from_user.id,c.message): return await c.answer()
        _,code,num=c.data.split(':'); num=int(num); a=b['animes'].get(code)
        if not a: return await c.answer('Qism topilmadi',show_alert=True)
        eps=sorted(a['episodes'],key=lambda x:int(x.get('number',1)))
        idx=next((i for i,x in enumerate(eps) if int(x.get('number',i+1))==num),-1)
        if idx<0: return await c.answer('Qism topilmadi',show_alert=True)
        ep=eps[idx]; nav=[]
        if idx>0: nav.append(InlineKeyboardButton(text='⏮ Oldingi',callback_data=f'ep:{code}:{int(eps[idx-1].get("number",idx))}'))
        if idx+1<len(eps): nav.append(InlineKeyboardButton(text='Keyingi ⏭',callback_data=f'ep:{code}:{int(eps[idx+1].get("number",idx+2))}'))
        send=c.bot.send_document if ep['kind']=='document' else c.bot.send_video
        await send(c.from_user.id,ep['file_id'],caption=f'🎌 <b>{html.escape(a["title"])}</b>\n🎞 {num}-qism',reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav]) if nav else None); await c.answer()
    @ur.message(F.text.regexp(r'^\d+$'))
    async def by_code(m):
        if not await allowed(m): return
        b=bot_rec(token)
        if m.text in b['animes']: await show(m.bot,m.chat.id,b,m.text)
        else: await m.answer('❌ Bunday kodli anime topilmadi.')
    @ur.message(F.text & ~F.text.startswith('/'))
    async def search(m):
        if not await allowed(m): return
        b=bot_rec(token); q=m.text.lower().strip(); found=[(c,a) for c,a in b['animes'].items() if q in a['title'].lower()][:10]
        if not found: return await m.answer('😔 Anime topilmadi.')
        kb=InlineKeyboardBuilder()
        for code,a in found: kb.button(text=f'🎌 {a["title"][:40]}',callback_data=f'an:{code}')
        kb.adjust(1); await m.answer('🔎 <b>Qidiruv natijalari</b>',reply_markup=kb.as_markup())
    @ar.message(Command('cancel'))
    async def cancel(m,state):
        await state.clear()
        await m.answer('❎ Amal bekor qilindi.')

    dp.include_router(ar); dp.include_router(ur); return dp
