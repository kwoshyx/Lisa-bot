import datetime as dt
import logging
import random
import time
import discord
from discord.ext import commands, tasks
import config
from cogs.gameroles import norm
from db import TZ

log = logging.getLogger("lisa")

RANK_NAMES = {"young": "Юный путник", "seeker": "Искатель сокровищ", "veteran": "Бывалый странник"}
ORDER = ["young", "seeker", "veteran"]
# (множитель Коготков, множитель опыта)
MULT = {"young": (1.0, 1.0), "seeker": (1.5, 1.2), "veteran": (1.25, 1.1)}

SEEKER_DAYS = 14
SEEKER_DAY_SEC = 3 * 3600
VET_DAYS = 183
VET_VOICE_SEC = 150 * 3600
VET_MSGS = 300
# Уровень 35 ≈ 101 700 XP ≈ удвоенные нормы (300 ч войса × 300 XP/ч + 600 сообщений × ~20 XP)
VET_ALT_LEVEL = 35

TEXTS = {
    "young": [
        "🎒 Добро пожаловать в наш лагерь, {name}! Мы рады, что ты с нами. Присаживайся у костра, знакомься и путешествуй вместе с нами — надеемся, тебе тут понравится. Твоя роль: «Юный путник» 🍂",
        "🍂 Эй, {name}! На тропе появился новый след — и это твой. Лагерь встречает тебя теплом костра и горячим чаем. Впереди много историй, игр и приключений. Путешествуй с нами!",
        "🦊 Привет, {name}! Лисы одобрили: ты принят в лагерь. Рюкзак за плечами, карта в руках — осталось выбрать, куда идти первым. Мы будем рады каждому твоему шагу. Ты теперь «Юный путник»!",
    ],
    "seeker": [
        "🗺 Егегей, {name}! Самый активный искатель приключений — это ты! 14 дней подряд по три часа и больше в голосовых — лагерь это заметил. Держи роль «Искатель сокровищ»: +50% к Коготкам и +20% к опыту. Клад ждёт! 💎",
        "🧭 {name}, компас не обманешь: ты нашёл свой путь к сокровищам! Две недели без пропусков у костра — это сила. Теперь ты «Искатель сокровищ»: Коготки ×1.5, опыт ×1.2. Копай глубже! ⛏",
        "🔦 Ого, {name}! Пока другие спали, ты искал сокровища. 14 дней подряд по 3+ часа — респект! Роль «Искатель сокровищ» твоя, а с ней бонусы: Коготки ×1.5 и опыт ×1.2. Так держать, искатель! 🗺",
    ],
    "veteran": [
        "🍂 {name}, ты уже давно в нашем лагере — и ты доказал свою верность. Теперь ты «Бывалый странник»: знаешь каждую тропинку и каждый костёр. Бонусы: Коготки ×1.25, опыт ×1.1. Лагерь гордится тобой! 🔥",
        "🏕 Ветер уже знает твоё имя, {name}. Такое много часов у нашего костра и столько слов в чатах — ты настоящий старожил. «Бывалый странник» — твоя роль, а с ней Коготки ×1.25 и опыт ×1.1. 🍂",
        "🦊 {name}, лисы шепчутся: «вот он, наш бывалый!» Ты прошёл с лагерем через многое и остался верным. Принимай звание «Бывалый странник» — Коготки ×1.25 и опыт ×1.1 уже твои. 🌲",
    ],
}


def find_role(guild, name):
    n = norm(name)
    return discord.utils.find(lambda r: norm(r.name) == n, guild.roles)


def current_rank(member):
    names = {norm(r.name) for r in getattr(member, "roles", [])}
    for key in reversed(ORDER):
        if norm(RANK_NAMES[key]) in names:
            return key
    return None


def mult_for(member):
    return MULT.get(current_rank(member), (1.0, 1.0))


def eligible(member):
    if member.bot:
        return False
    un = norm(config.UNVERIFIED_ROLE)
    return all(norm(r.name) != un for r in member.roles)


class Ranks(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.sweep.start()

    async def cog_unload(self):
        self.sweep.cancel()

    async def streak(self, guild_id, user_id):
        rows = await self.bot.db.voice_days(guild_id, user_id, SEEKER_DAYS + 2)
        good = {r["day"] for r in rows if r["secs"] >= SEEKER_DAY_SEC}
        day = dt.datetime.now(TZ).date()
        if day.isoformat() not in good:
            day -= dt.timedelta(days=1)
        n = 0
        while day.isoformat() in good:
            n += 1
            day -= dt.timedelta(days=1)
        return n

    async def target_rank(self, member):
        u = await self.bot.db.get(member.guild.id, member.id)
        days_in = (discord.utils.utcnow() - member.joined_at).days if member.joined_at else 0
        by_time = days_in >= VET_DAYS and u["voice_sec"] >= VET_VOICE_SEC and u["messages"] >= VET_MSGS
        if u["level"] >= VET_ALT_LEVEL or by_time:
            return "veteran"
        if await self.streak(member.guild.id, member.id) >= SEEKER_DAYS:
            return "seeker"
        return "young"

    async def grant(self, member, key, dm):
        guild = member.guild
        role = find_role(guild, RANK_NAMES[key])
        if role is None:
            log.warning("Роль ранга %s не найдена", RANK_NAMES[key])
            return
        others = [find_role(guild, RANK_NAMES[k]) for k in ORDER if k != key]
        remove = [r for r in others if r and r in member.roles]
        try:
            if role not in member.roles:
                await member.add_roles(role, reason="Ранг")
            if remove:
                await member.remove_roles(*remove, reason="Новый ранг")
        except discord.Forbidden:
            log.warning("Не хватило прав для роли %s: поднимите роль бота", role.name)
            return
        if dm:
            await self.bot.notify(member, random.choice(TEXTS[key]).format(name=member.display_name))

    async def update_member(self, member):
        cur = current_rank(member)
        target = await self.target_rank(member)
        ci = ORDER.index(cur) if cur else -1
        if ORDER.index(target) > ci:
            await self.grant(member, target, dm=target != "young")

    @tasks.loop(minutes=10)
    async def sweep(self):
        for guild in self.bot.guilds:
            for member in list(guild.members):
                if not eligible(member):
                    continue
                try:
                    await self.update_member(member)
                except discord.HTTPException:
                    log.exception("Не удалось обновить ранг %s", member)

    @sweep.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if after.bot:
            return
        verified = find_role(after.guild, config.VERIFIED_ROLE)
        if verified and verified not in before.roles and verified in after.roles:
            target = await self.target_rank(after)
            await self.grant(after, target, dm=True)


async def setup(bot):
    await bot.add_cog(Ranks(bot))
