import logging
import re
import discord
from discord.ext import commands
import config

log = logging.getLogger("lisa")
TITLE = "Выбери роли игр"
LINE = re.compile(r"^(.+?) — <@&(\d+)>$")
FALLBACK = {
    "dota 2": "🛡️", "minecraft": "⛏️", "roblox": "🧱", "apex": "🎯",
    "cs": "🔫", "phasmophobia": "👻", "valorant": "⚔️",
}
POOL = ["🎮", "🕹️", "🎲", "🧩", "🏆", "🚀", "🌟", "💥", "🎳", "🎸", "🎨", "🍕"]


def norm(text):
    return " ".join(re.sub(r"[^\w\s]|_", "", text).lower().split())


def key(emoji):
    return str(emoji).replace("\ufe0f", "")


def name_emoji(name):
    prefix = re.split(r"\w", name, maxsplit=1)[0]
    tokens = prefix.replace("✧", " ").split()
    return tokens[0] if tokens else None


class GameRoles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.done = False
        self.maps = {}

    @commands.Cog.listener()
    async def on_ready(self):
        if self.done:
            return
        self.done = True
        for guild in self.bot.guilds:
            try:
                await self.setup_guild(guild)
            except discord.HTTPException:
                log.exception("Не удалось настроить канал ролей на %s", guild.name)

    async def setup_guild(self, guild):
        view_only = discord.PermissionOverwrite(
            view_channel=True, read_message_history=True, send_messages=False,
            send_messages_in_threads=False, create_public_threads=False,
            create_private_threads=False, add_reactions=False, use_application_commands=True)
        overwrites = {
            guild.default_role: view_only,
            guild.me: discord.PermissionOverwrite(
                view_channel=True, read_message_history=True, send_messages=True, embed_links=True,
                add_reactions=True, manage_messages=True),
        }
        for name in config.ROLE_ADMINS + config.BOT_ROLES:
            role = discord.utils.find(lambda r, n=name: norm(r.name) == norm(n), guild.roles)
            if role:
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=True, read_message_history=True, send_messages=True)
            else:
                log.warning("Роль %s не найдена на %s", name, guild.name)
        category = guild.get_channel(config.ROLE_CATEGORY_ID)
        if not isinstance(category, discord.CategoryChannel):
            log.warning("Категория %s не найдена на %s", config.ROLE_CATEGORY_ID, guild.name)
            category = None
        channel = discord.utils.get(guild.text_channels, name=config.ROLE_CHANNEL)
        if channel is None:
            channel = await guild.create_text_channel(
                config.ROLE_CHANNEL, category=category, overwrites=overwrites, reason="Канал выбора ролей")
        else:
            await channel.edit(category=category or channel.category, overwrites=overwrites)

        roles = []
        for keyword in config.GAME_ROLES[:20]:
            role = discord.utils.find(lambda r: norm(r.name) == norm(keyword), guild.roles)
            if role is None or role.managed or role.permissions.administrator:
                log.warning("Игровая роль %s не найдена на %s", keyword, guild.name)
                continue
            roles.append(role)
        if not roles:
            return

        msg = None
        async for m in channel.history(limit=50):
            if m.author == guild.me and m.embeds and m.embeds[0].title == TITLE:
                msg = m
                break
        old_reactions = list(msg.reactions) if msg else []
        if msg is None:
            msg = await channel.send(embed=discord.Embed(title=TITLE, description="...", colour=discord.Colour.purple()))

        used, pairs = set(), []
        for r in roles:
            cands = [name_emoji(r.name), FALLBACK.get(norm(r.name)), *POOL]
            for cand in cands:
                if not cand or key(cand) in used:
                    continue
                try:
                    await msg.add_reaction(cand)
                except discord.HTTPException:
                    continue
                used.add(key(cand))
                pairs.append((cand, r))
                break
        for reaction in old_reactions:
            if key(reaction.emoji) not in used:
                try:
                    await msg.clear_reaction(reaction.emoji)
                except discord.HTTPException:
                    pass
        lines = [f"{e} — {r.mention}" for e, r in pairs]
        embed = discord.Embed(
            title=TITLE,
            description="Поставь реакцию, чтобы получить роль игры. Сними реакцию — роль снимется.\n\n" + "\n".join(lines),
            colour=discord.Colour.purple())
        await msg.edit(embed=embed, view=None)
        self.maps[msg.id] = {key(e): r.id for e, r in pairs}

    async def mapping(self, payload):
        if payload.message_id in self.maps:
            return self.maps[payload.message_id]
        channel = self.bot.get_channel(payload.channel_id)
        if channel is None or getattr(channel, "name", None) != config.ROLE_CHANNEL:
            return None
        try:
            msg = await channel.fetch_message(payload.message_id)
        except discord.HTTPException:
            return None
        if msg.author != self.bot.user or not msg.embeds or msg.embeds[0].title != TITLE:
            return None
        mp = {}
        for line in (msg.embeds[0].description or "").splitlines():
            m = LINE.match(line)
            if m:
                mp[key(m.group(1))] = int(m.group(2))
        self.maps[msg.id] = mp
        return mp

    async def handle(self, payload, add):
        if payload.guild_id is None or payload.user_id == self.bot.user.id:
            return
        mp = await self.mapping(payload)
        if not mp:
            return
        rid = mp.get(key(payload.emoji))
        guild = self.bot.get_guild(payload.guild_id)
        if rid is None or guild is None:
            return
        member = guild.get_member(payload.user_id)
        role = guild.get_role(rid)
        if member is None or member.bot or role is None:
            return
        try:
            if add:
                await member.add_roles(role, reason="Роль по реакции")
            else:
                await member.remove_roles(role, reason="Роль по реакции")
        except discord.HTTPException:
            log.warning("Не удалось изменить роль %s у %s", role.name, member)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        await self.handle(payload, True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload):
        await self.handle(payload, False)


async def setup(bot):
    await bot.add_cog(GameRoles(bot))
