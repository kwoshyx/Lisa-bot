import datetime
import time
import aiosqlite

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Kyiv")
except Exception:
    TZ = datetime.timezone(datetime.timedelta(hours=2))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 guild_id INTEGER, user_id INTEGER,
 messages INTEGER DEFAULT 0, voice_sec INTEGER DEFAULT 0,
 coins INTEGER DEFAULT 0, xp INTEGER DEFAULT 0, level INTEGER DEFAULT 0,
 last_daily REAL DEFAULT 0, streak INTEGER DEFAULT 0,
 name TEXT, age INTEGER, about TEXT, games TEXT,
 PRIMARY KEY(guild_id, user_id));
CREATE TABLE IF NOT EXISTS channel_stats(
 guild_id INTEGER, user_id INTEGER, channel_id INTEGER, kind TEXT,
 value INTEGER DEFAULT 0,
 PRIMARY KEY(guild_id, user_id, channel_id, kind));
CREATE TABLE IF NOT EXISTS market_roles(
 role_id INTEGER PRIMARY KEY, guild_id INTEGER, author_id INTEGER, price INTEGER);
CREATE TABLE IF NOT EXISTS daily_voice(
 guild_id INTEGER, user_id INTEGER, day TEXT, secs INTEGER DEFAULT 0,
 PRIMARY KEY(guild_id, user_id, day));
"""

COLS = {"msg": "messages", "voice": "voice_sec", "coins": "coins", "level": "xp"}


def day_str(ts=None):
    return datetime.datetime.fromtimestamp(ts or time.time(), TZ).strftime("%Y-%m-%d")


def xp_need(level: int) -> int:
    return 5 * level * level + 50 * level + 100


def progress(xp: int):
    level = 0
    while xp >= xp_need(level):
        xp -= xp_need(level)
        level += 1
    return level, xp, xp_need(level)


class DB:
    def __init__(self, path):
        self.path = path
        self.conn = None

    async def init(self):
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()

    async def get(self, g, u):
        await self.conn.execute("INSERT OR IGNORE INTO users(guild_id,user_id) VALUES(?,?)", (g, u))
        cur = await self.conn.execute("SELECT * FROM users WHERE guild_id=? AND user_id=?", (g, u))
        row = await cur.fetchone()
        await self.conn.commit()
        return row

    async def _chan(self, g, u, ch, kind, v):
        await self.conn.execute(
            "INSERT INTO channel_stats VALUES(?,?,?,?,?) ON CONFLICT(guild_id,user_id,channel_id,kind) "
            "DO UPDATE SET value=value+excluded.value", (g, u, ch, kind, v))

    async def add_message(self, g, u, ch):
        await self.get(g, u)
        await self.conn.execute("UPDATE users SET messages=messages+1 WHERE guild_id=? AND user_id=?", (g, u))
        await self._chan(g, u, ch, "msg", 1)
        await self.conn.commit()

    async def add_voice(self, g, u, ch, secs):
        await self.get(g, u)
        await self.conn.execute("UPDATE users SET voice_sec=voice_sec+? WHERE guild_id=? AND user_id=?", (secs, g, u))
        await self._chan(g, u, ch, "voice", secs)
        await self.conn.execute(
            "INSERT INTO daily_voice VALUES(?,?,?,?) ON CONFLICT(guild_id,user_id,day) "
            "DO UPDATE SET secs=secs+excluded.secs", (g, u, day_str(), secs))
        await self.conn.commit()

    async def voice_days(self, g, u, days):
        since = day_str(time.time() - 86400 * days)
        cur = await self.conn.execute(
            "SELECT day, secs FROM daily_voice WHERE guild_id=? AND user_id=? AND day>=?", (g, u, since))
        return await cur.fetchall()

    async def add_xp(self, g, u, xp):
        row = await self.get(g, u)
        old = row["level"]
        total = row["xp"] + xp
        new = progress(total)[0]
        await self.conn.execute("UPDATE users SET xp=?, level=? WHERE guild_id=? AND user_id=?", (total, new, g, u))
        await self.conn.commit()
        return old, new

    async def add_coins(self, g, u, amount):
        await self.get(g, u)
        await self.conn.execute(
            "UPDATE users SET coins=MAX(0, coins+?) WHERE guild_id=? AND user_id=?", (amount, g, u))
        await self.conn.commit()

    async def take(self, g, u, amount) -> bool:
        await self.get(g, u)
        cur = await self.conn.execute(
            "UPDATE users SET coins=coins-? WHERE guild_id=? AND user_id=? AND coins>=?", (amount, g, u, amount))
        await self.conn.commit()
        return cur.rowcount > 0

    async def top(self, g, kind, limit=10):
        col = COLS[kind]
        cur = await self.conn.execute(
            f"SELECT user_id, {col} AS v, level FROM users WHERE guild_id=? AND {col}>0 "
            f"ORDER BY {col} DESC LIMIT ?", (g, limit))
        return await cur.fetchall()

    async def top_channels(self, g, u, kind, limit=3):
        cur = await self.conn.execute(
            "SELECT channel_id, value FROM channel_stats WHERE guild_id=? AND user_id=? AND kind=? "
            "ORDER BY value DESC LIMIT ?", (g, u, kind, limit))
        return await cur.fetchall()

    async def set_daily(self, g, u, ts, streak):
        await self.conn.execute(
            "UPDATE users SET last_daily=?, streak=? WHERE guild_id=? AND user_id=?", (ts, streak, g, u))
        await self.conn.commit()

    async def set_profile(self, g, u, name, age, about, games):
        await self.get(g, u)
        await self.conn.execute(
            "UPDATE users SET name=?, age=?, about=?, games=? WHERE guild_id=? AND user_id=?",
            (name, age, about, games, g, u))
        await self.conn.commit()

    async def market_add(self, role_id, g, author, price):
        await self.conn.execute("INSERT OR REPLACE INTO market_roles VALUES(?,?,?,?)", (role_id, g, author, price))
        await self.conn.commit()

    async def market_get(self, role_id):
        cur = await self.conn.execute("SELECT * FROM market_roles WHERE role_id=?", (role_id,))
        return await cur.fetchone()

    async def market_list(self, g):
        cur = await self.conn.execute("SELECT * FROM market_roles WHERE guild_id=? ORDER BY price", (g,))
        return await cur.fetchall()

    async def market_count(self, g, author):
        cur = await self.conn.execute(
            "SELECT COUNT(*) FROM market_roles WHERE guild_id=? AND author_id=?", (g, author))
        return (await cur.fetchone())[0]

    async def market_price(self, role_id, price):
        await self.conn.execute("UPDATE market_roles SET price=? WHERE role_id=?", (price, role_id))
        await self.conn.commit()

    async def market_del(self, role_id):
        await self.conn.execute("DELETE FROM market_roles WHERE role_id=?", (role_id,))
        await self.conn.commit()
