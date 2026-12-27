"""Chat mode: the whole game through inline buttons. Shares rooms with the Web App."""
import secrets
from aiogram import F
from aiogram.filters import CommandStart, CommandObject
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup as KB, InlineKeyboardButton as B, WebAppInfo

core = None
sent = {}  # (code, uid) -> (state key, message id)

def tr(lang, uz, ru):
    return ru if lang == "ru" else uz

CARDS = {
    "mafia": ("🟥", "🕴 MAFIYA", "🕴 МАФИЯ", "Tunda sherigingiz bilan bitta nishonni tanlang.", "Ночью выберите с напарником одну цель."),
    "cop": ("🟦", "🔎 KOMISSAR", "🔎 КОМИССАР", "Har tunda bir o‘yinchini tekshiring.", "Каждую ночь проверяйте игрока."),
    "doc": ("🟩", "⚕️ DOKTOR", "⚕️ ДОКТОР", "Har tunda bir kishini qutqaring.", "Каждую ночь спасайте одного."),
    "town": ("🟨", "🏠 TINCH AHOLI", "🏠 МИРНЫЙ", "Mafiyani toping va ovoz bering.", "Найдите мафию и голосуйте."),
}

def card(role, lang):
    c, uz, ru, duz, dru = CARDS[role]
    return f"{c * 9}\n\n        {tr(lang, uz, ru)}\n\n{tr(lang, duz, dru)}\n\n{c * 9}"

def web_row(lang, code):
    if not core.URL:
        return []
    return [[B(text=tr(lang, "✨ Web App’da ochish", "✨ Открыть в Web App"),
               web_app=WebAppInfo(url=f"{core.URL}/?lang={lang}&room={code}"))]]

def render(r, u, lang, username):
    ph, p = r["phase"], r["p"]
    me, host = p[u], u == r["host"]
    logs = {"killed": ("Tunda halok bo‘ldi:", "Ночью погиб:"), "saved": ("Doktor qutqardi!", "Доктор спас!"),
            "quiet": ("Tun tinch o‘tdi.", "Ночь прошла спокойно."), "tie": ("Ovozlar teng, qayta ovoz.", "Ничья, переголосуем."),
            "out": ("Chiqarildi:", "Изгнан:"), "noout": ("Hech kim chiqarilmadi.", "Никто не изгнан.")}
    news = " ".join(f"{tr(lang, *logs[x[0]])} {' '.join(x[1:])}" for x in r["log"] if x[0] in logs)
    rows = []
    if ph == "lobby":
        names = "\n".join(f"{i}. {x['name']}" for i, x in enumerate(p.values(), 1))
        text = tr(lang, "Xona", "Комната") + f" {r['code']} ({len(p)}/12)\n{names}\n\nhttps://t.me/{username}?start={r['code']}"
        if host and len(p) >= 6:
            rows.append([B(text=tr(lang, "▶️ Boshlash", "▶️ Начать"), callback_data=f"g:{r['code']}:start")])
    elif ph == "end":
        text = news + "\n🏆 " + (tr(lang, "Mafiya g‘olib!", "Победила мафия!") if r["win"] == "mafia"
                                 else tr(lang, "Tinch aholi g‘olib!", "Победили мирные!"))
        for x in p.values():
            games, wins = x.get("stat") or (0, 0)
            text += f"\n{x['name']}: {tr(lang, *CARDS[x['role']][1:3])} ({wins}/{games})"
        if host:
            rows.append([B(text=tr(lang, "🔄 Qayta o‘ynash", "🔄 Играть снова"), callback_data=f"g:{r['code']}:again")])
        for title, link in zip(("📢 Kanal / Канал", "▶️ YouTube"), core.LINKS):
            if link:
                rows.append([B(text=title, url=link)])
    else:
        if ph == "day":
            text = news + "\n☀️ " + tr(lang, "Gapiradi", "Говорит") + f": {p[r['speaker']]['name']} (40s)"
            if u == r["speaker"]:
                rows.append([B(text=tr(lang, "Nutqni tugatish", "Закончить речь"), callback_data=f"g:{r['code']}:skip")])
        else:
            text = news + "\n" + (tr(lang, "🌙 Shahar uxlamoqda (40s)", "🌙 Город засыпает (40с)") if ph == "night"
                                  else tr(lang, "🗳 Ovoz bering (40s)", "🗳 Голосуйте (40с)"))
            for t in core.targets(r, u):
                rows.append([B(text=p[t]["name"], callback_data=f"g:{r['code']}:pick:{r['night']}{ph[0]}{int(r['revote'])}:{t}")])
        if not me["alive"]:
            text += "\n" + tr(lang, "💀 Siz o‘yindan chiqdingiz.", "💀 Вы выбыли.")
    return text.strip(), KB(inline_keyboard=rows + web_row(lang, r["code"]))

async def notify(r, bot):
    username = (await bot.me()).username
    for u, p in list(r["p"].items()):
        ph, k = r["phase"], (r["code"], u)
        key = (ph, r["night"], r["speaker"], r["revote"], len(r["p"]))
        old = sent.get(k)
        if old and old[0] == key:
            continue
        sent[k] = (key, old[1] if old else None)
        lang = core.lang_of(int(u))
        text, kb = render(r, u, lang, username)
        try:
            if ph == "lobby" and old and old[0][0] == "lobby" and old[1]:
                await bot.edit_message_text(text=text, chat_id=int(u), message_id=old[1], reply_markup=kb)
                continue
            if ph == "night" and r["night"] == 1:
                mates = [x["name"] for i, x in r["p"].items() if i != u and x["role"] == "mafia"]
                extra = "\n🤝 " + ", ".join(mates) if p["role"] == "mafia" else ""
                await bot.send_message(int(u), card(p["role"], lang) + extra, protect_content=True)
            m = await bot.send_message(int(u), text, reply_markup=kb)
            sent[k] = (key, m.message_id)
        except TelegramAPIError:
            pass  # user blocked the bot

def setup(server, dp):
    global core
    core = server

    @dp.message(CommandStart())
    async def on_start(m, command: CommandObject):
        code = command.args if command.args and command.args.isalnum() else ""
        await m.answer("Tilni tanlang / Выберите язык", reply_markup=KB(inline_keyboard=[[
            B(text="🇺🇿 O‘zbekcha", callback_data=f"l:uz:{code[:8]}"),
            B(text="🇷🇺 Русский", callback_data=f"l:ru:{code[:8]}")]]))

    @dp.callback_query(F.data.startswith("l:"))
    async def on_lang(c):
        _, lang, code = c.data.split(":")
        with core.db:
            core.db.execute("insert into users(id,lang) values(?,?) on conflict(id) do update set lang=excluded.lang", (c.from_user.id, lang))
        code = code or secrets.token_hex(3)
        rows = [[B(text=tr(lang, "🎮 Chatda o‘ynash", "🎮 Играть в чате"), callback_data=f"j:{code}")]]
        await c.message.edit_text(tr(lang, "Asosiy menyu", "Главное меню"),
                                  reply_markup=KB(inline_keyboard=rows + web_row(lang, code)))
        await c.answer()

    @dp.callback_query(F.data.startswith("j:"))
    async def on_join(c):
        code, u = c.data[2:], str(c.from_user.id)
        r = core.rooms.setdefault(code, core.new_room(code, u))
        if u not in r["p"]:
            if r["phase"] != "lobby" or len(r["p"]) >= 12:
                return await c.answer("Xona band / Комната занята", show_alert=True)
            r["p"][u] = dict(id=u, name=c.from_user.first_name, photo="", alive=True)
        else:
            sent.pop((code, u), None)
        await c.answer()
        await core.push(r)

    @dp.callback_query(F.data.startswith("g:"))
    async def on_game(c):
        _, code, a, *rest = c.data.split(":")
        r, u = core.rooms.get(code), str(c.from_user.id)
        lang = core.lang_of(c.from_user.id)
        stale = tr(lang, "Hozir mumkin emas", "Сейчас нельзя")
        if not r or u not in r["p"]:
            return await c.answer(stale)
        t = None
        if a == "pick":
            stamp, t = rest
            if stamp != f"{r['night']}{r['phase'][0]}{int(r['revote'])}" or t not in core.targets(r, u):
                return await c.answer(stale)
        core.act(r, u, a, t)
        await c.answer()
        if t:
            note = f"✅ {r['p'][t]['name']}"
            role = r["p"][u]["role"]
            if r["phase"] == "night" and role == "cop":
                bad = r["p"][t]["role"] == "mafia"
                note += " " + ("🔴" if bad else "🟢") * 4
            await c.message.edit_text(f"{c.message.text}\n\n{note}")
            if r["phase"] == "night" and role == "mafia":
                for x in core.alive(r, "mafia"):
                    if x != u:
                        await c.bot.send_message(int(x), f"🤝 {r['p'][u]['name']} → {r['p'][t]['name']}")
        await core.push(r)
