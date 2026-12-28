import logging
import re
import discord
from discord.ext import commands
import config

log = logging.getLogger("lisa")
TITLE = "Выбери роли игр"


def norm(text):
    return " ".join(re.sub(r"[^\w\s]|_", "", text).lower().split())


class GameRoles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.done = False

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
                view_channel=True, read_message_history=True, send_messages=True, embed_links=True),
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
        for keyword in config.GAME_ROLES[:25]:
            role = discord.utils.find(lambda r: norm(r.name) == norm(keyword), guild.roles)
            if role is None or role.managed or role.permissions.administrator:
                log.warning("Игровая роль %s не найдена на %s", keyword, guild.name)
                continue
            roles.append(role)
        if not roles:
            return
        view = discord.ui.View(timeout=None)
        for r in roles:
            view.add_item(discord.ui.Button(label=r.name, custom_id=f"selfrole:{r.id}"))
        embed = discord.Embed(
            title=TITLE,
            description="Нажми на кнопку, чтобы получить роль игры. Нажми ещё раз, чтобы снять её.",
            colour=discord.Colour.purple())
        async for m in channel.history(limit=50):
            if m.author == guild.me and m.embeds and m.embeds[0].title == TITLE:
                await m.edit(embed=embed, view=view)
                return
        await channel.send(embed=embed, view=view)


async def setup(bot):
    await bot.add_cog(GameRoles(bot))
