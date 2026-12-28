import time
import discord
import config
from config import money
from db import progress
from cogs.ranks import mult_for

MEDALS = ["🥇", "🥈", "🥉"]
KIND_TITLES = {"msg": "Сообщения", "voice": "Войс", "coins": config.CUR, "level": "Уровень"}


def fmt_hours(sec: int) -> str:
    return f"{sec / 3600:.1f} ч"


async def resolve(bot, inter, member=None):
    guild = bot.guild_of(inter)
    target = member or inter.user
    m = guild.get_member(target.id) if guild else None
    if m is None:
        await inter.response.send_message("Не нашёл участника на сервере.", ephemeral=True)
        return None
    return guild, m


async def stats_embed(bot, guild, member):
    u = await bot.db.get(guild.id, member.id)
    lvl, cur, need = progress(u["xp"])
    colour = member.colour if member.colour.value else discord.Colour.purple()
    e = discord.Embed(title=f"Профиль — {member.display_name}", colour=colour)
    e.set_thumbnail(url=member.display_avatar.url)
    e.add_field(name="Уровень", value=f"{lvl} ({cur}/{need} XP)")
    e.add_field(name=config.CUR, value=money(u["coins"]))
    e.add_field(name="Сообщений", value=str(u["messages"]))
    e.add_field(name="Часов в войсе", value=fmt_hours(u["voice_sec"]))
    tm = await bot.db.top_channels(guild.id, member.id, "msg")
    tv = await bot.db.top_channels(guild.id, member.id, "voice")
    e.add_field(name="Активные чаты", value="\n".join(f"<#{r[0]}> — {r[1]}" for r in tm) or "—", inline=False)
    e.add_field(name="Активные войсы", value="\n".join(f"<#{r[0]}> — {fmt_hours(r[1])}" for r in tv) or "—", inline=False)
    roles = [r.mention for r in reversed(member.roles) if not r.is_default()]
    e.add_field(name="Роли", value=(" ".join(roles) or "—")[:1000], inline=False)
    if u["name"]:
        e.add_field(name="Имя", value=u["name"])
        e.add_field(name="Возраст", value=str(u["age"]))
    if u["about"]:
        e.add_field(name="О себе", value=u["about"][:1000], inline=False)
    if u["games"]:
        e.add_field(name="Игры", value=u["games"][:1000], inline=False)
    return e


async def top_embed(bot, guild, kind):
    rows = await bot.db.top(guild.id, kind)
    lines = []
    for i, r in enumerate(rows):
        v = r["v"]
        if kind == "voice":
            v = fmt_hours(v)
        elif kind == "coins":
            v = money(v)
        elif kind == "level":
            v = f"ур. {r['level']}"
        lines.append(f"{MEDALS[i] if i < 3 else str(i + 1) + '.'} <@{r['user_id']}> — {v}")
    return discord.Embed(title=f"Топ: {KIND_TITLES[kind]}", description="\n".join(lines) or "Пока пусто.",
                         colour=discord.Colour.gold())


async def balance_text(bot, guild, member):
    u = await bot.db.get(guild.id, member.id)
    return f"{member.display_name}: {money(u['coins'])}"


async def daily_text(bot, guild, member):
    u = await bot.db.get(guild.id, member.id)
    now = time.time()
    left = u["last_daily"] + 86400 - now
    if left > 0:
        return f"⏳ Следующая ежедневка через {int(left // 3600)} ч {int(left % 3600 // 60)} мин."
    streak = u["streak"] + 1 if now - u["last_daily"] < 172800 else 1
    reward = config.DAILY_BASE + config.DAILY_STREAK_BONUS * (min(streak, config.DAILY_STREAK_MAX) - 1)
    coin_mult, _ = mult_for(member)
    reward = int(reward * coin_mult)
    await bot.db.add_coins(guild.id, member.id, reward)
    await bot.db.set_daily(guild.id, member.id, now, streak)
    bonus = f", бонус ранга ×{coin_mult}" if coin_mult != 1 else ""
    return f"🎁 Ежедневка: +{money(reward)} (серия: {streak}{bonus})"
