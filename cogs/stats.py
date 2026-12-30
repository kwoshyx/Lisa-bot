import random
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
import cards
import config
import services

KIND_ALIASES = {"сообщения": "msg", "msg": "msg", "messages": "msg", "войс": "voice", "voice": "voice",
                "коготки": "coins", "coins": "coins", "уровень": "level", "level": "level"}
HELP = "Команды в ЛС: ping, profile, balance, daily, top [сообщения|войс|коготки|уровень]"


class Stats(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.sessions = {}
        self.last_xp = {}
        self.ready_done = False

    async def cog_load(self):
        self.flush_loop.start()

    async def cog_unload(self):
        self.flush_loop.cancel()

    async def _credit(self, key, now):
        ch, start = self.sessions[key]
        secs = int(now - start)
        if secs > 0:
            await self.bot.db.add_voice(key[0], key[1], ch, secs)
            guild = self.bot.get_guild(key[0])
            member = guild.get_member(key[1]) if guild else None
            if member:
                await self.bot.give_xp(member, secs * config.XP_VOICE_PER_MIN // 60)
        self.sessions[key] = (ch, now)

    @tasks.loop(minutes=1)
    async def flush_loop(self):
        now = time.time()
        for key in list(self.sessions):
            await self._credit(key, now)

    @flush_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_ready(self):
        if self.ready_done:
            return
        self.ready_done = True
        now = time.time()
        for g in self.bot.guilds:
            for vc in list(g.voice_channels) + list(g.stage_channels):
                if vc == g.afk_channel:
                    continue
                for m in vc.members:
                    if not m.bot:
                        self.sessions.setdefault((g.id, m.id), (vc.id, now))

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if member.bot or before.channel == after.channel:
            return
        key = (member.guild.id, member.id)
        now = time.time()
        if key in self.sessions:
            await self._credit(key, now)
            del self.sessions[key]
        if after.channel and after.channel != member.guild.afk_channel:
            self.sessions[key] = (after.channel.id, now)

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot:
            return
        if message.guild is None:
            return await self.handle_dm(message)
        await self.bot.db.add_message(message.guild.id, message.author.id, message.channel.id)
        key = (message.guild.id, message.author.id)
        now = time.time()
        if now - self.last_xp.get(key, 0) >= config.XP_COOLDOWN:
            self.last_xp[key] = now
            await self.bot.give_xp(message.author, random.randint(*config.XP_MSG))

    async def handle_dm(self, message):
        guild = self.bot.main_guild()
        member = guild.get_member(message.author.id) if guild else None
        send = message.channel.send
        if member is None:
            return await send("Я не вижу тебя на сервере.")
        parts = message.content.strip().lstrip("/!").lower().split()
        cmd = parts[0] if parts else ""
        if cmd == "ping":
            await send(embed=cards.card("Понг!", f"🏓 {round(self.bot.latency * 1000)} мс"))
        elif cmd in ("stats", "profile"):
            await send(embed=await services.profile_embed(self.bot, guild, member))
        elif cmd == "balance":
            await send(embed=await services.balance_embed(self.bot, guild, member))
        elif cmd == "daily":
            await send(embed=await services.daily_embed(self.bot, guild, member))
        elif cmd == "top":
            kind = KIND_ALIASES.get(parts[1], "msg") if len(parts) > 1 else "msg"
            await send(embed=await services.top_embed(self.bot, guild, kind))
        else:
            await send(HELP)

    @app_commands.command(name="ping", description="Проверка связи")
    async def ping(self, i: discord.Interaction):
        await i.response.send_message(embed=cards.card("Понг!", f"🏓 {round(self.bot.latency * 1000)} мс"))

    async def _profile(self, i, member):
        r = await services.resolve(self.bot, i, member)
        if r:
            await i.response.send_message(embed=await services.profile_embed(self.bot, *r),
                                          view=services.profile_view())

    @app_commands.command(name="profile", description="Профиль: уровень, баланс, брак, анкета")
    @app_commands.describe(member="Участник (необязательно)")
    async def profile(self, i: discord.Interaction, member: discord.User | None = None):
        await self._profile(i, member)

    @app_commands.command(name="stats", description="Профиль и статистика")
    @app_commands.describe(member="Участник (необязательно)")
    async def stats(self, i: discord.Interaction, member: discord.User | None = None):
        await self._profile(i, member)

    @app_commands.command(name="top", description="Рейтинг участников")
    @app_commands.describe(kind="Что сравнивать")
    @app_commands.choices(kind=[app_commands.Choice(name="Сообщения", value="msg"),
                                app_commands.Choice(name="Войс", value="voice"),
                                app_commands.Choice(name="Коготки", value="coins"),
                                app_commands.Choice(name="Уровень", value="level")])
    async def top(self, i: discord.Interaction, kind: app_commands.Choice[str]):
        guild = self.bot.guild_of(i)
        if guild is None:
            return await i.response.send_message("Не нашёл сервер.", ephemeral=True)
        await i.response.send_message(embed=await services.top_embed(self.bot, guild, kind.value))


async def setup(bot):
    await bot.add_cog(Stats(bot))
