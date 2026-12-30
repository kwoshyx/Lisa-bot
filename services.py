import time
import discord
import cards
import config
import settings
from config import money
from db import progress
from cogs.gameroles import norm
from cogs.ranks import current_rank, RANK_NAMES

MEDALS = ["🥇", "🥈", "🥉"]
KIND_TITLES = {"msg": "Сообщения", "voice": "Войс", "coins": config.CUR, "level": "Уровень"}


def num(n):
    return f"{n:,}".replace(",", " ")


def fmt_hours(sec: int) -> str:
    return f"{sec / 3600:.1f} ч"


def bar(cur, need, n=10):
    filled = int(n * cur / need) if need else 0
    return "█" * filled + "░" * (n - filled)


def is_staff(member, names=None):
    if member.guild_permissions.administrator:
        return True
    wanted = {norm(x) for x in (names or settings.LEVEL_ADMINS)}
    return any(norm(r.name) in wanted for r in member.roles)


async def resolve(bot, inter, member=None):
    guild = bot.guild_of(inter)
    target = member or inter.user
    m = guild.get_member(target.id) if guild else None
    if m is None:
        await inter.response.send_message(
            embed=cards.card("Ошибка", "Не нашёл участника на сервере.", colour=cards.RED), ephemeral=True)
        return None
    return guild, m


def balance_view(uid):
    v = discord.ui.View(timeout=None)
    v.add_item(discord.ui.Button(label="Перевод", custom_id=f"ui:send:{uid}"))
    v.add_item(discord.ui.Button(label="Транзакции", custom_id=f"ui:tx:{uid}"))
    return v


def profile_view():
    v = discord.ui.View(timeout=None)
    v.add_item(discord.ui.Button(label="Моя анкета", emoji="📝", custom_id="anketa:open"))
    return v


async def balance_embed(bot, guild, member):
    u = await bot.db.get(guild.id, member.id)
    return cards.card(
        f"Баланс пользователя — {member.display_name}",
        fields=[(f"{config.CUR_ICON} {config.CUR}:", cards.box(num(u["coins"]))),
                ("Уровень:", cards.box(progress(u["xp"])[0]))],
        thumb=member.display_avatar.url)


async def profile_embed(bot, guild, member):
    u = await bot.db.get(guild.id, member.id)
    lvl, cur, need = progress(u["xp"])
    key = current_rank(member)
    fields = [
        ("Уровень:", cards.box(f"{lvl}  {bar(cur, need)}  {cur}/{need} XP")),
        (f"{config.CUR_ICON} {config.CUR}:", cards.box(num(u["coins"])), True),
        ("💬 Сообщений:", cards.box(u["messages"]), True),
        ("🎙 Войс:", cards.box(fmt_hours(u["voice_sec"])), True),
        ("Ранг:", cards.box(RANK_NAMES[key] if key else "—"), True),
    ]
    p = await bot.db.partner(guild.id, member.id)
    fields.append(("💍 Брак:", f"<@{p[0]}> с <t:{int(p[1])}:D>" if p else cards.box("—"), True))
    boosts = await bot.db.boosts_active(guild.id, member.id)
    if boosts:
        lines = [f"{settings.SHOP[b['kind']]['emoji']} {settings.SHOP[b['kind']]['title']} до <t:{int(b['until'])}:R>"
                 for b in boosts]
        fields.append(("Бусты:", "\n".join(lines)))
    if u["name"]:
        fields.append(("Имя и возраст:", cards.box(f"{u['name']}, {u['age']}"), True))
    if u["about"]:
        fields.append(("О себе:", cards.box(u["about"][:900])))
    if u["games"]:
        fields.append(("Игры:", cards.box(u["games"][:900])))
    tm = await bot.db.top_channels(guild.id, member.id, "msg")
    tv = await bot.db.top_channels(guild.id, member.id, "voice")
    if tm:
        fields.append(("Активные чаты:", "\n".join(f"<#{r[0]}> — {r[1]}" for r in tm), True))
    if tv:
        fields.append(("Активные войсы:", "\n".join(f"<#{r[0]}> — {fmt_hours(r[1])}" for r in tv), True))
    roles = [r.mention for r in reversed(member.roles) if not r.is_default()]
    fields.append(("Роли:", (" ".join(roles) or "—")[:1000]))
    colour = member.colour if member.colour.value else None
    return cards.card(f"Профиль — {member.display_name}", fields=fields,
                      thumb=member.display_avatar.url, colour=colour)


stats_embed = profile_embed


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
    return cards.card(f"Топ: {KIND_TITLES[kind]}", "\n".join(lines) or "Пока пусто.", colour=discord.Colour.gold())


async def daily_embed(bot, guild, member):
    u = await bot.db.get(guild.id, member.id)
    now = time.time()
    left = u["last_daily"] + 86400 - now
    thumb = member.display_avatar.url
    if left > 0:
        return cards.card("Ежедневная награда",
                          f"⏳ Следующая награда через **{int(left // 3600)} ч {int(left % 3600 // 60)} мин**.", thumb=thumb)
    streak = u["streak"] + 1 if now - u["last_daily"] < 172800 else 1
    ladder = settings.DAILY_LADDER
    idx = (streak - 1) % len(ladder)
    coin_mult, _ = await bot.mults(guild.id, member)
    reward = int(ladder[idx] * coin_mult)
    await bot.db.add_coins(guild.id, member.id, reward, "Ежедневная награда")
    await bot.db.set_daily(guild.id, member.id, now, streak)
    fields = [("Награда:", cards.box(f"+{num(reward)}"), True),
              ("Серия:", cards.box(f"{idx + 1}/{len(ladder)}"), True),
              ("Баланс:", cards.box(num(u["coins"] + reward)), True)]
    footer = f"Бонус ×{coin_mult:g}" if coin_mult != 1 else None
    return cards.card("Ежедневная награда", fields=fields, thumb=thumb, footer=footer, colour=cards.GREEN)


async def transfer(bot, guild, sender, target, amount):
    if target.id == sender.id or target.bot:
        return cards.card("Перевод", "Так нельзя.", colour=cards.RED)
    if not await bot.db.take(guild.id, sender.id, amount, f"Перевод → {target.display_name}"):
        return cards.card("Перевод", "Не хватает Коготков.", colour=cards.RED)
    await bot.db.add_coins(guild.id, target.id, amount, f"Перевод от {sender.display_name}")
    await bot.notify(target, embed=cards.card("Вам перевели Коготки", f"{sender.display_name} отправил тебе {money(amount)}"))
    return cards.card("Перевод", f"{sender.mention} → {target.mention}",
                      fields=[("Сумма:", cards.box(num(amount)))], thumb=sender.display_avatar.url,
                      colour=cards.GREEN)
