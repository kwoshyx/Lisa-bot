import logging
import discord
from discord import app_commands
from discord.ext import commands
import cards
import config
import settings
from config import money
from db import DB
import cogs.ranks as ranks_mod
from cogs.ranks import mult_for

ranks_mod.VET_ALT_LEVEL = settings.VET_ALT_LEVEL

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("lisa")


class LisaTree(app_commands.CommandTree):
    async def interaction_check(self, interaction):
        if interaction.guild is None:
            return True
        if getattr(interaction.channel, "name", None) == config.BOT_CHANNEL:
            return True
        await interaction.response.send_message(
            f"Я работаю только в канале #{config.BOT_CHANNEL} и в ЛС.", ephemeral=True)
        return False

    async def on_error(self, interaction, error):
        log.exception("command error", exc_info=error)
        msg = "Недостаточно прав." if isinstance(error, app_commands.MissingPermissions) else "Что-то пошло не так."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(msg, ephemeral=True)
            else:
                await interaction.response.send_message(msg, ephemeral=True)
        except discord.HTTPException:
            pass


class LisaBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        intents.message_content = True
        intents.voice_states = True
        super().__init__(command_prefix=commands.when_mentioned, intents=intents,
                         tree_cls=LisaTree, help_command=None)
        self.db = DB(config.DB_PATH)

    async def setup_hook(self):
        await self.db.init()
        for ext in ("stats", "economy", "games", "roles", "profile", "gameroles", "verification",
                    "ranks", "permissions", "marriage"):
            await self.load_extension(f"cogs.{ext}")
        await self.tree.sync()

    def main_guild(self):
        if config.GUILD_ID:
            return self.get_guild(config.GUILD_ID)
        return self.guilds[0] if self.guilds else None

    def guild_of(self, interaction):
        return interaction.guild or self.main_guild()

    async def notify(self, user, text=None, embed=None):
        try:
            await user.send(text, embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    async def mults(self, guild_id, member):
        rank_coins, rank_xp = mult_for(member)
        boost_coins = await self.db.boost_mult(guild_id, member.id, "coins")
        boost_xp = await self.db.boost_mult(guild_id, member.id, "xp")
        return rank_coins * boost_coins, rank_xp * boost_xp

    async def give_xp(self, member, xp):
        coin_mult, xp_mult = await self.mults(member.guild.id, member)
        xp = int(xp * xp_mult)
        if xp <= 0:
            return
        old, new = await self.db.add_xp(member.guild.id, member.id, xp)
        if new > old:
            reward = int(sum(config.LEVEL_REWARD * lv for lv in range(old + 1, new + 1)) * coin_mult)
            await self.db.add_coins(member.guild.id, member.id, reward, "Награда за уровень")
            await self.notify(member, embed=cards.card(
                "🎉 Новый уровень!",
                fields=[("Уровень:", cards.box(new), True), ("Награда:", cards.box(money(reward)), True)],
                thumb=member.display_avatar.url, colour=cards.GREEN))

    async def on_ready(self):
        log.info("Logged in as %s", self.user)
        for g in self.guilds:
            if not discord.utils.get(g.text_channels, name=config.BOT_CHANNEL):
                try:
                    await g.create_text_channel(config.BOT_CHANNEL, reason="Канал Lisa Bot")
                except discord.HTTPException:
                    log.warning("Не удалось создать канал #%s на %s", config.BOT_CHANNEL, g.name)


if __name__ == "__main__":
    if not config.TOKEN:
        raise SystemExit("Впишите DISCORD_TOKEN в файл .env")
    LisaBot().run(config.TOKEN)
