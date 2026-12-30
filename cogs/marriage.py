import discord
from discord import app_commands
from discord.ext import commands
import cards
import settings
import services
from config import money


class ProposeView(discord.ui.View):
    def __init__(self, bot, guild_id, proposer, target):
        super().__init__(timeout=120)
        self.bot, self.guild_id, self.proposer, self.target = bot, guild_id, proposer, target
        self.message = None
        self.done = False

    @discord.ui.button(label="Согласиться", emoji="💍", style=discord.ButtonStyle.success)
    async def accept(self, i: discord.Interaction, _):
        if i.user.id != self.target.id:
            return await i.response.send_message(
                embed=cards.card("Брак", "Предложение не для тебя.", colour=cards.RED), ephemeral=True)
        if self.done:
            return
        self.done = True
        self.stop()
        db, g = self.bot.db, self.guild_id
        if await db.partner(g, self.proposer.id) or await db.partner(g, self.target.id):
            return await i.response.edit_message(
                embed=cards.card("Брак", "Кто-то из вас уже в браке.", colour=cards.RED), view=None)
        if not await db.take(g, self.proposer.id, settings.MARRY_PRICE, "Свадьба"):
            return await i.response.edit_message(
                embed=cards.card("Брак", f"У {self.proposer.mention} не хватает Коготков.", colour=cards.RED), view=None)
        await db.marry(g, self.proposer.id, self.target.id)
        await i.response.edit_message(embed=cards.card(
            "💍 Свадьба!", f"{self.proposer.mention} и {self.target.mention} теперь вместе!",
            fields=[("Стоимость:", cards.box(services.num(settings.MARRY_PRICE)))],
            thumb=self.target.display_avatar.url, colour=discord.Colour.pink()), view=None)

    @discord.ui.button(label="Отказаться", style=discord.ButtonStyle.danger)
    async def decline(self, i: discord.Interaction, _):
        if i.user.id not in (self.target.id, self.proposer.id):
            return await i.response.send_message(
                embed=cards.card("Брак", "Это не твоё предложение.", colour=cards.RED), ephemeral=True)
        if self.done:
            return
        self.done = True
        self.stop()
        await i.response.edit_message(embed=cards.card("Брак", "Предложение отклонено, списаний не было.", colour=cards.RED), view=None)

    async def on_timeout(self):
        if self.message and not self.done:
            try:
                await self.message.edit(embed=cards.card("Брак", "⌛ Предложение не принято."), view=None)
            except discord.HTTPException:
                pass


class Marriage(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="marry", description=f"Предложить брак ({settings.MARRY_PRICE:,} Коготков)")
    @app_commands.describe(member="Кому предложить")
    @app_commands.guild_only()
    async def marry(self, i: discord.Interaction, member: discord.Member):
        db, g = self.bot.db, i.guild.id
        err = None
        if member.bot or member.id == i.user.id:
            err = "Нужен другой участник."
        elif await db.partner(g, i.user.id):
            err = "Ты уже в браке."
        elif await db.partner(g, member.id):
            err = f"{member.display_name} уже в браке."
        elif (await db.get(g, i.user.id))["coins"] < settings.MARRY_PRICE:
            err = f"Нужно {money(settings.MARRY_PRICE)}."
        if err:
            return await i.response.send_message(embed=cards.card("Брак", err, colour=cards.RED), ephemeral=True)
        view = ProposeView(self.bot, g, i.user, member)
        await i.response.send_message(
            content=member.mention,
            embed=cards.card("💍 Предложение", f"{i.user.mention} зовёт {member.mention} в брак!",
                            fields=[("Стоимость:", cards.box(services.num(settings.MARRY_PRICE)))],
                            thumb=i.user.display_avatar.url, colour=discord.Colour.pink()),
            view=view)
        view.message = await i.original_response()

    @app_commands.command(name="divorce", description="Развестись (бесплатно)")
    @app_commands.guild_only()
    async def divorce(self, i: discord.Interaction):
        db, g = self.bot.db, i.guild.id
        p = await db.partner(g, i.user.id)
        if not p:
            return await i.response.send_message(
                embed=cards.card("Развод", "Ты не в браке.", colour=cards.RED), ephemeral=True)
        await db.divorce(g, i.user.id)
        await i.response.send_message(embed=cards.card("💔 Развод", f"{i.user.mention} и <@{p[0]}> больше не в браке."))
        partner = i.guild.get_member(p[0])
        if partner:
            await self.bot.notify(partner, embed=cards.card("💔 Развод", f"{i.user.display_name} развёлся с тобой."))


async def setup(bot):
    await bot.add_cog(Marriage(bot))
