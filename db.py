import datetime
import time
import aiosqlite
import settings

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
CREATE TABLE IF NOT EXISTS tx(
 guild_id INTEGER, user_id INTEGER, delta INTEGER, reason TEXT, ts REAL);
CREATE INDEX IF NOT EXISTS tx_idx ON tx(guild_id, user_id, ts);
CREATE TABLE IF NOT EXISTS marriages(
 guild_id INTEGER, a INTEGER, b INTEGER, since REAL, PRIMARY KEY(guild_id, a, b));
CREATE TABLE IF NOT EXISTS boosts(
 guild_id INTEGER, user_id INTEGER, kind TEXT, mult REAL, until REAL);
CREATE TABLE IF NOT EXISTS lottery(
 guild_id INTEGER, user_id INTEGER, tickets INTEGER, PRIMARY KEY(guild_id, user_id));
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""

COLS = {"msg": "messages", "voice": "voice_sec", "coins": "coins", "level": "xp"}


def day_str(ts=None):
    return datetime.datetime.fromtimestamp(ts or time.time(), TZ).strftime("%Y-%m-%d")


def xp_need(level: int) -> int:
    return settings.XP_SCALE * (5 * level * level + 50 * level + 100)


def xp_total(level: int) -> int:
    return sum(xp_need(k) for k in range(level))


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
        cur = await self.conn.execute("PRAGMA table_info(users)")
        cols = {r["name"] for r in await cur.fetchall()}
        if "reward_level" not in cols:
            await self.conn.execute("ALTER TABLE users ADD COLUMN reward_level INTEGER DEFAULT 0")
            await self.conn.execute("UPDATE users SET reward_level=level")
        if await self.kv_get("xp_scale") != str(settings.XP_SCALE):
            cur = await self.conn.execute("SELECT guild_id, user_id, xp FROM users")
            for r in await cur.fetchall():
                await self.conn.execute("UPDATE users SET level=? WHERE guild_id=? AND user_id=?",
                                        (progress(r["xp"])[0], r["guild_id"], r["user_id"]))
            await self.kv_set("xp_scale", str(settings.XP_SCALE))
        await self.conn.execute("DELETE FROM tx WHERE ts<?", (time.time() - 90 * 86400,))
        await self.conn.commit()

    async def kv_get(self, k):
        cur = await self.conn.execute("SELECT v FROM kv WHERE k=?", (k,))
        row = await cur.fetchone()
        return row[0] if row else None

    async def kv_set(self, k, v):
        await self.conn.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, v))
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
        old = max(row["level"], row["reward_level"] or 0)
        total = row["xp"] + xp
        new = progress(total)[0]
        await self.conn.execute(
            "UPDATE users SET xp=?, level=?, reward_level=MAX(reward_level, ?) WHERE guild_id=? AND user_id=?",
            (total, new, new, g, u))
        await self.conn.commit()
        return old, new

    async def set_level(self, g, u, level):
        await self.get(g, u)
        await self.conn.execute(
            "UPDATE users SET xp=?, level=?, reward_level=MAX(reward_level, ?) WHERE guild_id=? AND user_id=?",
            (xp_total(level), level, level, g, u))
        await self.conn.commit()

    async def add_coins(self, g, u, amount, reason=""):
        await self.get(g, u)
        await self.conn.execute(
            "UPDATE users SET coins=MAX(0, coins+?) WHERE guild_id=? AND user_id=?", (amount, g, u))
        if amount:
            await self.conn.execute("INSERT INTO tx VALUES(?,?,?,?,?)", (g, u, amount, reason, time.time()))
        await self.conn.commit()

    async def take(self, g, u, amount, reason="") -> bool:
        await self.get(g, u)
        cur = await self.conn.execute(
            "UPDATE users SET coins=coins-? WHERE guild_id=? AND user_id=? AND coins>=?", (amount, g, u, amount))
        ok = cur.rowcount > 0
        if ok and amount:
            await self.conn.execute("INSERT INTO tx VALUES(?,?,?,?,?)", (g, u, -amount, reason, time.time()))
        await self.conn.commit()
        return ok

    async def tx_list(self, g, u, limit=10):
        cur = await self.conn.execute(
            "SELECT delta, reason, ts FROM tx WHERE guild_id=? AND user_id=? ORDER BY ts DESC LIMIT ?", (g, u, limit))
        return await cur.fetchall()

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

    async def marry(self, g, a, b):
        a, b = sorted((a, b))
        await self.conn.execute("INSERT OR REPLACE INTO marriages VALUES(?,?,?,?)", (g, a, b, time.time()))
        await self.conn.commit()

    async def partner(self, g, u):
        cur = await self.conn.execute(
            "SELECT a, b, since FROM marriages WHERE guild_id=? AND (a=? OR b=?)", (g, u, u))
        row = await cur.fetchone()
        if not row:
            return None
        return (row["b"] if row["a"] == u else row["a"]), row["since"]

    async def divorce(self, g, u):
        cur = await self.conn.execute("DELETE FROM marriages WHERE guild_id=? AND (a=? OR b=?)", (g, u, u))
        await self.conn.commit()
        return cur.rowcount > 0

    async def boost_mult(self, g, u, kind):
        cur = await self.conn.execute(
            "SELECT MAX(mult) FROM boosts WHERE guild_id=? AND user_id=? AND kind=? AND until>?",
            (g, u, kind, time.time()))
        return (await cur.fetchone())[0] or 1.0

    async def add_boost(self, g, u, kind, mult, seconds):
        now = time.time()
        cur = await self.conn.execute(
            "SELECT MAX(until) FROM boosts WHERE guild_id=? AND user_id=? AND kind=? AND until>?", (g, u, kind, now))
        until = ((await cur.fetchone())[0] or now) + seconds
        await self.conn.execute("DELETE FROM boosts WHERE until<=?", (now,))
        await self.conn.execute("INSERT INTO boosts VALUES(?,?,?,?,?)", (g, u, kind, mult, until))
        await self.conn.commit()
        return until

    async def boosts_active(self, g, u):
        cur = await self.conn.execute(
            "SELECT kind, MAX(mult) AS mult, MAX(until) AS until FROM boosts "
            "WHERE guild_id=? AND user_id=? AND until>? GROUP BY kind", (g, u, time.time()))
        return await cur.fetchall()

    async def lottery_add(self, g, u, n):
        await self.conn.execute(
            "INSERT INTO lottery VALUES(?,?,?) ON CONFLICT(guild_id,user_id) DO UPDATE SET tickets=tickets+excluded.tickets",
            (g, u, n))
        await self.conn.commit()

    async def lottery_get(self, g, u):
        cur = await self.conn.execute("SELECT tickets FROM lottery WHERE guild_id=? AND user_id=?", (g, u))
        row = await cur.fetchone()
        return row[0] if row else 0

    async def lottery_all(self, g):
        cur = await self.conn.execute("SELECT user_id, tickets FROM lottery WHERE guild_id=?", (g,))
        return await cur.fetchall()

    async def lottery_clear(self, g):
        await self.conn.execute("DELETE FROM lottery WHERE guild_id=?", (g,))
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
