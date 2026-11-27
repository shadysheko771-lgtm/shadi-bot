# شادي بوت — Telegram MVP
# aiogram 3 + Gemini free tier + SQLite (trial + referrals)
import os, sqlite3, time, logging, asyncio
from contextlib import closing

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command, CommandObject
from aiogram.types import Message, BufferedInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder
from google import genai
from google.genai import types

TOKEN = os.environ["BOT_TOKEN"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))  # Shady's Telegram user id
BASE_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
PORT = int(os.environ.get("PORT", "8080"))
BOT_USERNAME = os.environ.get("BOT_USERNAME", "ShadiSheko_bot")

TRIAL_DAYS = 5
INVITEE_DAYS = 7      # friend who joins via a link
REFERRER_BONUS = 2    # days the inviter earns per friend
BONUS_CAP = 30
HISTORY_KEEP = 20

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN)
dp = Dispatcher()
gclient = genai.Client(api_key=GEMINI_KEY)

DB = "shadi_bot.db"

def db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS users(
        tg_id INTEGER PRIMARY KEY, username TEXT, first_seen REAL,
        bonus_days INTEGER DEFAULT 0, referrer INTEGER)""")
    con.execute("""CREATE TABLE IF NOT EXISTS history(
        tg_id INTEGER, role TEXT, text TEXT, ts REAL)""")
    return con

SYSTEM = (
    "انت شادي بوت: مساعد ذكي مصري. بترد بالعامية المصرية البسيطة، مختصر وودود. "
    "بتفتكر اللي المستخدم قاله في المحادثة. لو مش عارف حاجة قول إنك مش متأكد. "
    "متتكلمش في السياسة ولا الفتاوى، وقول للمستخدم يسأل متخصص."
)

MODEL_CANDIDATES = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-2.0-flash"]
_model_name = None
def model_name():
    global _model_name
    if _model_name is None:
        for name in MODEL_CANDIDATES:
            try:
                gclient.models.generate_content(model=name, contents="تمام")
                _model_name = name
                logging.info("using model %s", name)
                break
            except Exception as e:
                logging.warning("model %s failed: %s", name, e)
        if _model_name is None:
            _model_name = MODEL_CANDIDATES[-1]
    return _model_name

def get_user(tg_id):
    with closing(db()) as con:
        return con.execute("SELECT tg_id, username, first_seen, bonus_days, referrer FROM users WHERE tg_id=?",
                           (tg_id,)).fetchone()def days_left(u):
    if not u:
        return 0
    total = TRIAL_DAYS + (u[3] or 0)
    left = total - (time.time() - u[2]) / 86400
    return max(0, int(left + 0.999))

def invite_link(tg_id):
    return f"https://t.me/{BOT_USERNAME}?start=ref_{tg_id}"

WELCOME = (
    "أهلا بيك في شادي بوت 🤖\n"
    "أنا مساعدك الذكي بالمصري. اسألني أي حاجة وأنا معاك.\n"
    "معاك {days} يوم مجانا من غير كارت.\n\n"
    "🎁 لينك الدعوة بتاعك:\n{link}\n"
    "أي صاحب يدخل منه ياخد 7 أيام، وانت تاخد يومين زيادة على كل صاحب."
)

@dp.message(CommandStart())
async def start(m: Message, command: CommandObject):
    u = get_user(m.from_user.id)
    with closing(db()) as con:
        if not u:
            ref = None
            if command.args and command.args.startswith("ref_"):
                try:
                    cand = int(command.args[4:])
                    if cand != m.from_user.id and get_user(cand):
                        ref = cand
                except ValueError:
                    pass
            con.execute("INSERT INTO users(tg_id, username, first_seen, referrer) VALUES(?,?,?,?)",
                        (m.from_user.id, m.from_user.username or "", time.time(), ref))
            if ref:
                con.execute("UPDATE users SET bonus_days = MIN(?, bonus_days + ?) WHERE tg_id=?",
                            (BONUS_CAP, REFERRER_BONUS, ref))
                con.commit()
                try:
                    await bot.send_message(ref, "🎉 صاحبك دخل بلينك الدعوة بتاعك، اتضافلك يومين مجانا. عاش يا بطل!")
                except Exception:
                    pass
                await m.answer(WELCOME.format(days=INVITEE_DAYS, link=invite_link(m.from_user.id)) +
                               "\n\nوعشان دخلت بلينك دعوة، معاك يومين زيادة 🎁")
                # note: invitee bonus handled as extended initial grant
                con.execute("UPDATE users SET bonus_days = bonus_days + ? WHERE tg_id=?",
                            (INVITEE_DAYS - TRIAL_DAYS, m.from_user.id))
            else:
                con.commit()
                await m.answer(WELCOME.format(days=TRIAL_DAYS, link=invite_link(m.from_user.id)))
            con.commit()
            return
    await m.answer(f"نورت تاني! فاضلك {days_left(u)} يوم مجانا.\n\n🎁 لينك الدعوة بتاعك:\n{invite_link(m.from_user.id)}")

@dp.message(Command("mydays"))
async def mydays(m: Message):
    u = get_user(m.from_user.id)
    await m.answer(f"فاضلك {days_left(u)} يوم في التجربة المجانية." if u else "ابعت /start الأول.")

@dp.message(Command("invite"))
async def invite(m: Message):
    await m.answer(f"🎁 لينك الدعوة بتاعك:\n{invite_link(m.from_user.id)}\nابعته لصحابك، كل صاحب = يومين زيادة ليك.")@dp.message(Command("grant"))
async def grant(m: Message, command: CommandObject):
    if m.from_user.id != ADMIN_ID or not command.args:
        return
    parts = command.args.split()
    if len(parts) == 2 and parts[0].isdigit() and parts[1].lstrip("-").isdigit():
        with closing(db()) as con:
            con.execute("UPDATE users SET bonus_days = MAX(0, bonus_days + ?) WHERE tg_id=?",
                        (int(parts[1]), int(parts[0])))
            con.commit()
        await m.answer(f"تم، اتعدلت أيام {parts[0]} بمقدار {parts[1]}.")

@dp.message(Command("whoami"))
async def whoami(m: Message):
    await m.answer(f"الـ ID بتاعك: {m.from_user.id}")

@dp.message(F.text)
async def chat(m: Message):
    u = get_user(m.from_user.id)
    if not u:
        await m.answer("ابعت /start الأول عشان نبدأ.")
        return
    if days_left(u) <= 0 and m.from_user.id != ADMIN_ID:
        await m.answer("التجربة المجانية خلصت 🤍 لو عجبك شادي بوت، الاشتراك قريب جدا بـ 5 دولار بس في الشهر. ادعُ صحابك بلينكك واكسب أيام زيادة:\n" + invite_link(m.from_user.id))
        return
    with closing(db()) as con:
        con.execute("INSERT INTO history VALUES(?,?,?,?)", (m.from_user.id, "user", m.text, time.time()))
        con.commit()
        rows = con.execute("SELECT role, text FROM history WHERE tg_id=? ORDER BY ts DESC LIMIT ?",
                           (m.from_user.id, HISTORY_KEEP)).fetchall()
    convo = [types.Content(role=("user" if r == "user" else "model"), parts=[types.Part.from_text(text=t)]) for r, t in reversed(rows[:-1])]
    try:
        chat_session = gclient.chats.create(
            model=model_name(),
            history=convo,
            config=types.GenerateContentConfig(system_instruction=SYSTEM))
        resp = await asyncio.to_thread(chat_session.send_message, m.text)
        answer = (resp.text or "").strip() or "معلش، مش قادر أرد دلوقتي. جرب تاني."
    except Exception as e:
        logging.warning("gemini error: %s", e)
        answer = "معلش، في ضغط دلوقتي. جرب تاني بعد شوية 🙏"
    with closing(db()) as con:
        con.execute("INSERT INTO history VALUES(?,?,?,?)", (m.from_user.id, "model", answer, time.time()))
        con.commit()
    await m.answer(answer)

# ---- webhook server for Render ----
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

async def on_startup(app):
    if BASE_URL:
        await bot.set_webhook(f"{BASE_URL}/webhook", drop_pending_updates=True)
    logging.info("shadi bot up")

def main():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="shadi bot ok"))
    dp.startup.register(on_startup)
    SimpleRequestHandler(dp, bot).register(app, path="/webhook")
    setup_application(app, dp, bot=bot)
    web.run_app(app, host="0.0.0.0", port=PORT)

if __name__ == "__main__":
    main()
