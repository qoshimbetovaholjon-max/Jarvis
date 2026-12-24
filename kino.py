"""Zamonaviy ko'p qismli KINO bot moduli."""
import html
from aiogram import Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder
import common, db
from common import bot_rec, is_admin

class K(StatesGroup):
    code = State(); poster = State(); title = State(); desc = State(); video = State(); epnum = State(); addcode = State(); delcode = State()

def _normalize(mv):
    if 'episodes' not in mv:
        mv['episodes'] = [{'file_id': mv['file_id'], 'kind': mv.get('kind', 'video')}] if mv.get('file_id') else []
    for i, ep in enumerate(mv['episodes'], 1): ep.setdefault('number', i)
    mv.setdefault('poster', None); mv.setdefault('desc', ''); mv.setdefault('views', 0)
    return mv

def menu(b, uid):
    rows = [[KeyboardButton(text='🔍 Qidirish'), KeyboardButton(text='🔥 Top kinolar')], [KeyboardButton(text='💎 VIP')]]
    if is_admin(b, uid): rows.append([KeyboardButton(text='⚙️ Admin panel')])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)

def panel(b):
    eps = sum(len(_normalize(x)['episodes']) for x in b['movies'].values())
    kb = InlineKeyboardBuilder(); kb.button(text='➕ Kino qoʻshish', callback_data='k:add'); kb.button(text='🎞 Qism qoʻshish', callback_data='k:ep'); kb.button(text='🗑 Kino oʻchirish', callback_data='k:del'); common.common_buttons(kb); kb.adjust(2)
    return (f'⚙️ <b>KINO BOT — boshqaruv</b>\n\n🎬 Kinolar: {len(b["movies"])}\n🎞 Qismlar: {eps}\n👥 Foydalanuvchilar: {len(b["users"])}', kb.as_markup())

def card(code, mv):
    return f'🎬 <b>{html.escape(mv["title"])}</b>\n\n{html.escape(mv.get("desc", ""))}\n\n🔢 Kod: <code>{code}</code>\n🎞 Qismlar: {len(mv["episodes"])}\n👁 Koʻrishlar: {mv["views"]}'

def eps_kb(code, episodes, page=0):
    episodes=sorted(episodes,key=lambda ep:int(ep.get('number',1)))
    total=len(episodes); start=page*20; end=min(total,start+20); rows=[]
    for i in range(start,end,5): rows.append([InlineKeyboardButton(text=f'▶️ {int(episodes[n].get("number",n+1))}-qism',callback_data=f'kep:{code}:{int(episodes[n].get("number",n+1))}') for n in range(i,min(i+5,end))])
    nav=[]
    if page: nav.append(InlineKeyboardButton(text='⬅️', callback_data=f'kepp:{code}:{page-1}'))
    if end<total: nav.append(InlineKeyboardButton(text='➡️', callback_data=f'kepp:{code}:{page+1}'))
    if nav: rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def show(bot, chat_id, b, code):
    mv=_normalize(b['movies'][code]); mv['views']+=1; db.touch()
    kb=eps_kb(code,mv['episodes'])
    if mv.get('poster'): await bot.send_photo(chat_id,mv['poster'],caption=card(code,mv),reply_markup=kb)
    else: await bot.send_message(chat_id,card(code,mv),reply_markup=kb)

def build(token):
    dp=Dispatcher(storage=MemoryStorage()); ar=Router()
    only_admin=lambda e: bool(e.from_user) and is_admin(bot_rec(token),e.from_user.id)
    ar.message.filter(only_admin); ar.callback_query.filter(only_admin)
    def kino_admin_keyboard():
        from aiogram.types import KeyboardButton, ReplyKeyboardMarkup
        return ReplyKeyboardMarkup(keyboard=[
            [KeyboardButton(text="📊 Statistika"), KeyboardButton(text="👥 Foydalanuvchilar")],
            [KeyboardButton(text="📢 Majburiy obuna"), KeyboardButton(text="➕ Admin qoʻshish")],
            [KeyboardButton(text="➕ Kino qoʻshish"), KeyboardButton(text="🎞 Qism qoʻshish")],
            [KeyboardButton(text="🗑 Kino oʻchirish")],
            [KeyboardButton(text="💎 VIP berish"), KeyboardButton(text="⬅️ Panelni yopish")],
        ], resize_keyboard=True)
    common.add_admin(ar,token,panel,kino_admin_keyboard)
    @ar.message(F.text == '➕ Kino qoʻshish')
    async def add_from_keyboard(m,state):
        await state.set_state(K.code); await m.answer('🔢 Yangi kino kodi:')
    @ar.message(F.text == '🎞 Qism qoʻshish')
    async def add_episode_from_keyboard(m,state):
        await state.set_state(K.addcode); await m.answer('🎞 Qism qoʻshiladigan kino kodini yuboring:')
    @ar.message(F.text == '🗑 Kino oʻchirish')
    async def delete_from_keyboard(m,state):
        await state.set_state(K.delcode); await m.answer('🗑 Oʻchiriladigan kino kodini yuboring:')

    @ar.callback_query(F.data=='k:add')
    async def add(c,state):
        await state.set_state(K.code); await c.message.answer('🔢 Yangi kino uchun takrorlanmagan kodni yuboring.\nBekor: /cancel'); await c.answer()
    @ar.message(K.code,F.text)
    async def code(m,state):
        b=bot_rec(token); v=m.text.strip()
        if not v.isdigit(): return await m.answer('Kod faqat raqamlardan iborat boʻlsin.')
        if v in b['movies']: return await m.answer('Bu kod band. Boshqa kod yuboring.')
        await state.update_data(code=v); await state.set_state(K.poster); await m.answer('🖼 Endi kino posterini yuboring yoki /skip bosing.')
    @ar.message(K.poster,F.photo)
    async def poster(m,state): await state.update_data(poster=m.photo[-1].file_id); await state.set_state(K.title); await m.answer('✍️ Kino nomini yozing:')
    @ar.message(K.poster,Command('skip'))
    async def no_poster(m,state): await state.update_data(poster=None); await state.set_state(K.title); await m.answer('✍️ Kino nomini yozing:')
    @ar.message(K.title,F.text)
    async def title(m,state): await state.update_data(title=m.text.strip()); await state.set_state(K.desc); await m.answer('📝 Kino haqida qisqacha tavsif yozing yoki /skip:')
    @ar.message(K.desc, F.text)
    async def desc(m,state): await begin_video(m,state,m.text.strip())
    @ar.message(K.desc,Command('skip'))
    async def desc_skip(m,state): await begin_video(m,state,'')
    async def begin_video(m,state,description):
        await state.update_data(desc=description); await state.set_state(K.video); await m.answer('🎬 Birinchi qism videosini yuboring (video yoki MP4 fayl).')
    @ar.message(K.video,F.video|F.document)
    async def video(m,state):
        if m.document and m.document.mime_type and not m.document.mime_type.startswith('video/'): return await m.answer('Faqat video yoki video fayl yuboring.')
        fid=m.video.file_id if m.video else m.document.file_id; kind='video' if m.video else 'document'
        await state.update_data(fid=fid,kind=kind); await state.set_state(K.epnum); await m.answer('🔢 Bu videoning qism raqamini kiriting (masalan, 1):')
    @ar.message(K.epnum,F.text)
    async def epnum(m,state):
        if not m.text.strip().isdigit() or int(m.text.strip())<1: return await m.answer('Qism raqamini musbat butun son qilib yuboring.')
        d=await state.get_data(); b=bot_rec(token); code=d['code']
        mv=b['movies'].get(code)
        if mv is None:
            mv={'title':d['title'],'poster':d.get('poster'),'desc':d.get('desc',''),'episodes':[],'views':0}
            b['movies'][code]=mv
        else:
            mv.setdefault('episodes',[])
        num=int(m.text.strip()); mv['episodes']=[x for x in mv['episodes'] if x.get('number')!=num]
        mv['episodes'].append({'number':num,'file_id':d['fid'],'kind':d['kind']}); mv['episodes'].sort(key=lambda x:x.get('number',0)); db.save()
        await state.clear(); await m.answer(f'✅ <b>{html.escape(mv["title"])}</b> saqlandi.\n🔢 Kino kodi: <code>{code}</code>\n🎞 {num}-qism qoʻshildi.\n\nYana qism: ⚙️ Admin panel → 🎞 Qism qoʻshish')
    @ar.callback_query(F.data=='k:ep')
    async def add_ep(c,state): await state.set_state(K.addcode); await c.message.answer('🎞 Qism qoʻshiladigan kino kodini yuboring:'); await c.answer()
    @ar.message(K.addcode,F.text)
    async def add_ep_code(m,state):
        b=bot_rec(token); code=m.text.strip()
        if code not in b['movies']: return await m.answer('Bunday kino kodi topilmadi.')
        await state.update_data(code=code); await state.set_state(K.video); await m.answer(f'🎬 <b>{html.escape(b["movies"][code]["title"])}</b> uchun yangi video yuboring:')
    @ar.callback_query(F.data=='k:del')
    async def delete(c,state): await state.set_state(K.delcode); await c.message.answer('🗑 Oʻchiriladigan kino kodini yuboring:'); await c.answer()
    @ar.message(K.delcode,F.text)
    async def delete_do(m,state):
        b=bot_rec(token)
        if b['movies'].pop(m.text.strip(),None): db.save(); await state.clear(); await m.answer('🗑 Kino oʻchirildi.')
        else: await m.answer('Bunday kod topilmadi. /cancel')
    ur=Router(); common.add_user(ur,token,menu)
    async def allowed(m):
        b=bot_rec(token); common.register(b,m.from_user.id); return await common.gate(m.bot,b,m.from_user.id,m)
    @ur.message(CommandStart())
    async def start(m):
        if await allowed(m): b=bot_rec(token); await m.answer(f"{b['greeting']}\n\n✨ <b>v3.5V</b>",reply_markup=menu(b,m.from_user.id))
    @ur.message(F.text=='🔍 Qidirish')
    async def ask(m): await m.answer('🔎 Kino kodini yoki nomini yuboring:')
    @ur.message(F.text=='🔥 Top kinolar')
    async def top(m):
        if not await allowed(m): return
        b=bot_rec(token); best=sorted(b['movies'].items(),key=lambda kv:kv[1].get('views',0),reverse=True)[:10]
        if not best: return await m.answer('Hozircha kinolar yoʻq.')
        kb=InlineKeyboardBuilder()
        for code,mv in best: kb.button(text=f'🎬 {mv["title"][:35]} · {mv.get("views",0)}👁',callback_data=f'mv:{code}')
        kb.adjust(1); await m.answer('🔥 <b>TOP KINOLAR</b>',reply_markup=kb.as_markup())
    @ur.callback_query(F.data.startswith('mv:'))
    async def movie(c):
        b=bot_rec(token)
        if not await common.gate(c.bot,b,c.from_user.id,c.message): return await c.answer()
        code=c.data[3:]
        if code in b['movies']: await show(c.bot,c.from_user.id,b,code)
        await c.answer()
    @ur.callback_query(F.data.startswith('kepp:'))
    async def ep_page(c):
        _,code,page=c.data.split(':'); mv=bot_rec(token)['movies'].get(code)
        if mv: await c.message.edit_reply_markup(reply_markup=eps_kb(code,_normalize(mv)['episodes'],int(page)))
        await c.answer()
    @ur.callback_query(F.data.startswith('kep:'))
    async def episode(c):
        b=bot_rec(token)
        if not await common.gate(c.bot,b,c.from_user.id,c.message): return await c.answer()
        _,code,num=c.data.split(':'); mv=b['movies'].get(code); num=int(num)
        if not mv: return await c.answer('Kino topilmadi',show_alert=True)
        ep=sorted(_normalize(mv)['episodes'],key=lambda x:int(x.get('number',1)))
        idx=next((i for i,x in enumerate(ep) if int(x.get('number',i+1))==num),-1)
        if idx<0: return await c.answer('Qism topilmadi',show_alert=True)
        item=ep[idx]; nav=[]
        if idx>0: nav.append(InlineKeyboardButton(text='⏮ Oldingi',callback_data=f'kep:{code}:{int(ep[idx-1].get("number",idx))}'))
        if idx+1<len(ep): nav.append(InlineKeyboardButton(text='Keyingi ⏭',callback_data=f'kep:{code}:{int(ep[idx+1].get("number",idx+2))}'))
        send=c.bot.send_document if item['kind']=='document' else c.bot.send_video
        await send(c.from_user.id,item['file_id'],caption=f'🎬 <b>{html.escape(mv["title"])}</b>\n🎞 {num}-qism',reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav]) if nav else None); await c.answer()
    @ur.message(F.text.regexp(r'^\d+$'))
    async def by_code(m):
        if not await allowed(m): return
        b=bot_rec(token)
        if m.text in b['movies']: await show(m.bot,m.chat.id,b,m.text)
        else: await m.answer('❌ Bunday kodli kino topilmadi.')
    @ur.message(F.text & ~F.text.startswith('/'))
    async def search(m):
        if not await allowed(m): return
        b=bot_rec(token); q=m.text.lower().strip(); found=[(c,x) for c,x in b['movies'].items() if q in x['title'].lower()][:10]
        if not found: return await m.answer('😔 Kino topilmadi.')
        kb=InlineKeyboardBuilder()
        for code,mv in found: kb.button(text=f'🎬 {mv["title"][:40]}',callback_data=f'mv:{code}')
        kb.adjust(1); await m.answer('🔎 <b>Qidiruv natijalari</b>',reply_markup=kb.as_markup())
    @ar.message(Command('cancel'))
    async def cancel(m,state):
        await state.clear()
        await m.answer('❎ Amal bekor qilindi.')

    dp.include_router(ar); dp.include_router(ur); return dp
