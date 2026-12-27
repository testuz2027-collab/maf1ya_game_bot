import asyncio, json, os, random, secrets, sqlite3, sys, time
import chat
from aiohttp import web, WSMsgType
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher
from aiogram.utils.web_app import safe_parse_webapp_init_data

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
TOKEN = os.environ["BOT_TOKEN"]
URL = os.getenv("WEBAPP_URL", "").rstrip("/")  # empty = chat only
bot = None
LINKS = [os.getenv("CHANNEL_URL", ""), os.getenv("YOUTUBE_URL", "")]
T = 40

db = sqlite3.connect(os.getenv("DB", "mafia.db"))
db.executescript("""create table if not exists users(id integer primary key,lang text default 'uz',games int default 0,wins int default 0);
create table if not exists rooms(code text primary key,data text);""")
rooms = {c: json.loads(d) for c, d in db.execute("select * from rooms")}
socks = {}  # (code, uid) -> websocket

def save(r):
    with db:
        db.execute("replace into rooms values(?,?)", (r["code"], json.dumps(r)))

def new_room(code, host):
    return dict(code=code, host=host, phase="lobby", p={}, end=0, acts={}, night=0,
                heal=None, check=None, log=[], speaker=None, cand=[], revote=False, win=None)

def alive(r, role=None):
    return [u for u, p in r["p"].items() if p["alive"] and (role is None or p["role"] == role)]

def phase(r, name):
    r.update(phase=name, end=time.time() + T, acts={})

def start(r):
    roles = ["mafia", "mafia", "cop", "doc"] + ["town"] * (len(r["p"]) - 4)
    random.SystemRandom().shuffle(roles)
    for p, role in zip(r["p"].values(), roles):
        p.update(role=role, alive=True)
    r.update(night=1, heal=None, check=None, log=[["rules"]], win=None)
    phase(r, "night")

def finished(r):
    m = len(alive(r, "mafia"))
    if m and m < len(alive(r)) - m:
        return False
    r.update(phase="end", end=0, win="mafia" if m else "town", speaker=None)
    with db:
        for u, p in r["p"].items():
            won = (p["role"] == "mafia") == bool(m)
            db.execute("insert or ignore into users(id) values(?)", (int(u),))
            db.execute("update users set games=games+1,wins=wins+? where id=?", (won, int(u)))
    for p in r["p"].values():
        p["stat"] = db.execute("select games,wins from users where id=?", (int(p["id"]),)).fetchone()
    return True

def resolve_night(r):
    picks = [r["acts"].get(u) for u in alive(r, "mafia")]
    target = picks[0] if picks and len(set(picks)) == 1 else None
    doc = alive(r, "doc")
    r["heal"] = r["acts"].get(doc[0]) if doc else None
    if target and target != r["heal"]:
        r["p"][target]["alive"] = False
        r["log"] = [["killed", r["p"][target]["name"]]]
    else:
        r["log"] = [["saved" if target else "quiet"]]
    if not finished(r):
        phase(r, "day")
        r["speaker"] = alive(r)[0]

def next_speaker(r):
    order = list(r["p"])
    rest = [u for u in order[order.index(r["speaker"]) + 1:] if r["p"][u]["alive"]]
    if rest:
        r.update(speaker=rest[0], end=time.time() + T)
    else:
        r.update(speaker=None, cand=alive(r), revote=False)
        phase(r, "vote")

def resolve_vote(r):
    votes = list(r["acts"].values())
    top = [u for u in r["cand"] if votes and votes.count(u) == max(map(votes.count, r["cand"]))]
    if len(top) > 1 and not r["revote"]:
        r.update(cand=top, revote=True, log=[["tie"]])
        return phase(r, "vote")
    if len(top) == 1:
        r["p"][top[0]]["alive"] = False
        r["log"] = [["out", r["p"][top[0]]["name"]]]
    else:
        r["log"] = [["noout"]]
    if not finished(r):
        r["night"] += 1
        r["check"] = None
        phase(r, "night")

def targets(r, u):
    me = r["p"][u]
    if not me["alive"]:
        return []
    if r["phase"] == "vote" and u not in r["acts"]:
        return [x for x in r["cand"] if x != u]
    if r["phase"] != "night" or u in r["acts"]:
        return []
    role = me["role"]
    if role == "mafia":
        return [x for x in alive(r) if r["p"][x]["role"] != "mafia"]
    if role == "cop":
        return [x for x in alive(r) if x != u]
    if role == "doc":
        return [x for x in alive(r) if x != r["heal"]]
    return []

def view(r, u):
    """Each player receives only what they are allowed to know."""
    me = r["p"][u]
    mafia = me.get("role") == "mafia"
    players = []
    for x, p in r["p"].items():
        show = x == u or r["phase"] == "end" or (mafia and p["role"] == "mafia")
        players.append(dict(id=x, name=p["name"], photo=p["photo"], alive=p["alive"],
                            role=p.get("role") if show and r["phase"] != "lobby" else None,
                            stat=p.get("stat") if r["phase"] == "end" else None))
    mate = {x: t for x, t in r["acts"].items() if mafia and r["phase"] == "night" and r["p"][x]["role"] == "mafia"}
    return dict(me=u, host=r["host"], code=r["code"], phase=r["phase"], night=r["night"], players=players,
                left=max(0, r["end"] - time.time()), speaker=r["speaker"], log=r["log"],
                targets=targets(r, u), check=r["check"] if me.get("role") == "cop" else None,
                mate=mate, win=r["win"], links=LINKS)

async def push(r):
    save(r)
    for u in list(r["p"]):
        ws = socks.get((r["code"], u))
        if ws and not ws.closed:
            try:
                await ws.send_json(view(r, u))
            except ConnectionError:
                pass
    if bot:
        await chat.notify(r, bot)

def act(r, u, a, t):
    ph = r["phase"]
    if a == "start" and ph == "lobby" and u == r["host"] and 6 <= len(r["p"]) <= 12:
        start(r)
    elif a == "again" and ph == "end" and u == r["host"]:
        players = r["p"]
        r.update(new_room(r["code"], u), p=players)
    elif a == "skip" and ph == "day" and u == r["speaker"]:
        next_speaker(r)
    elif a == "pick" and t in targets(r, u):
        r["acts"][u] = t
        if ph == "night" and r["p"][u]["role"] == "cop":
            r["check"] = [t, r["p"][t]["role"] == "mafia", r["night"]]
    else:
        return

async def ws_handler(req):
    ws = web.WebSocketResponse(heartbeat=25)
    await ws.prepare(req)
    key = None
    async for msg in ws:
        if msg.type != WSMsgType.TEXT:
            continue
        try:
            d = json.loads(msg.data)
            if key is None:
                user = safe_parse_webapp_init_data(TOKEN, d["init"]).user
                u = str(user.id)
                code = str(d.get("room") or secrets.token_hex(3))[:8]
                r = rooms.setdefault(code, new_room(code, u))
                if u not in r["p"]:
                    if r["phase"] != "lobby" or len(r["p"]) >= 12:
                        await ws.send_json({"error": "full"})
                        break
                    r["p"][u] = dict(id=u, name=user.first_name, photo=user.photo_url or "", alive=True)
                r["p"][u]["photo"] = user.photo_url or ""
                key = (code, u)
                socks[key] = ws
            else:
                r = rooms[key[0]]
                act(r, key[1], d.get("a"), d.get("t"))
            await push(r)
        except (ValueError, KeyError, TypeError):
            break
    return ws

async def ticker():
    while True:
        await asyncio.sleep(1)
        for r in list(rooms.values()):
            ph = r["phase"]
            if ph not in ("night", "day", "vote"):
                continue
            late = time.time() >= r["end"]
            if ph == "day" and late:
                next_speaker(r)
            elif ph == "night" and (late or all(u in r["acts"] for u in alive(r) if r["p"][u]["role"] != "town")):
                # keep a short pause so the detective can see the result
                if not late and r["end"] - time.time() > 6:
                    r["end"] = time.time() + 6
                elif late:
                    resolve_night(r)
                else:
                    continue
            elif ph == "vote" and (late or len(r["acts"]) == len(alive(r))):
                resolve_vote(r)
            else:
                continue
            await push(r)

dp = Dispatcher()

def lang_of(uid):
    row = db.execute("select lang from users where id=?", (uid,)).fetchone()
    return row[0] if row else "uz"

async def main():
    global bot
    chat.setup(sys.modules[__name__], dp)
    app = web.Application()
    here = os.path.dirname(os.path.abspath(__file__))
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/", lambda _: web.FileResponse(os.path.join(here, "index.html")))
    async def config(_):
        me = await bot.me()
        return web.json_response({"bot": me.username})
    app.router.add_get("/config", config)
    bot = Bot(TOKEN)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080))).start()
    tick = asyncio.create_task(ticker())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
