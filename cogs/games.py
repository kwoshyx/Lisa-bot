import random
import discord
from discord import app_commands
from discord.ext import commands
import cards
import config
from config import money
import services

BET = app_commands.Range[int, 10, 10_000]


class ThimblesView(discord.ui.View):
    def __init__(self, bot, guild_id, user, amount):
        super().__init__(timeout=30)
        self.bot, self.guild_id, self.user, self.amount = bot, guild_id, user, amount
        self.win = random.randrange(3)
        self.message = None
        for n in range(3):
            b = discord.ui.Button(label=f"Напёрсток {n + 1}", emoji="🥤")
            b.callback = self.make_cb(n)
            self.add_item(b)

    def make_cb(self, n):
        async def cb(i: discord.Interaction):
            if i.user.id != self.user.id:
                return await i.response.send_message(
                    embed=cards.card("Напёрстки", "Это не твоя игра.", colour=cards.RED), ephemeral=True)
            won = n == self.win
            for idx, b in enumerate(self.children):
                b.disabled = True
                if idx == self.win:
                    b.style = discord.ButtonStyle.success
                    b.emoji = "💰"
                elif idx == n:
                    b.style = discord.ButtonStyle.danger
            if won:
                prize = int(self.amount * config.THIMBLES_MULT)
                await self.bot.db.add_coins(self.guild_id, self.user.id, prize, "Напёрстки: выигрыш")
                line = f"• Вы выиграли: `{prize}` {config.CUR_ICON}"
            else:
                line = f"• Вы проиграли: `{self.amount}` {config.CUR_ICON}"
            self.stop()
            await i.response.edit_message(embed=cards.card(
                "Напёрстки", f"{self.user.mention}, {'угадал!' if won else 'мимо!'}\n{line}",
                thumb=self.user.display_avatar.url), view=self)
        return cb

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.message:
            try:
                await self.message.edit(embed=cards.card("Напёрстки", "⌛ Время вышло, ставка сгорела."), view=self)
            except discord.HTTPException:
                pass


class DuelView(discord.ui.View):
    def __init__(self, bot, guild_id, challenger, opponent, amount):
        super().__init__(timeout=60)
        self.bot, self.guild_id, self.c, self.o, self.amount = bot, guild_id, challenger, opponent, amount
        self.message = None
        self.done = False

    @discord.ui.button(label="Принять", style=discord.ButtonStyle.success)
    async def accept(self, i: discord.Interaction, _):
        if i.user.id != self.o.id:
            return await i.response.send_message(
                embed=cards.card("Дуэль", "Вызов не для тебя.", colour=cards.RED), ephemeral=True)
        if self.done:
            return
        self.done = True
        self.stop()
        db = self.bot.db
        if not await db.take(self.guild_id, self.c.id, self.amount, "Дуэль: ставка"):
            return await i.response.edit_message(
                embed=cards.card("Дуэль", "У вызвавшего не хватает Коготков.", colour=cards.RED), view=None)
        if not await db.take(self.guild_id, self.o.id, self.amount, "Дуэль: ставка"):
            await db.add_coins(self.guild_id, self.c.id, self.amount, "Дуэль: возврат")
            return await i.response.edit_message(
                embed=cards.card("Дуэль", "У соперника не хватает Коготков.", colour=cards.RED), view=None)
        winner = random.choice([self.c, self.o])
        await db.add_coins(self.guild_id, winner.id, self.amount * 2, "Дуэль: выигрыш")
        await i.response.edit_message(embed=cards.card(
            "⚔️ Дуэль", f"Победитель — {winner.mention}!\n• Выигрыш: `{self.amount * 2}` {config.CUR_ICON}",
            thumb=winner.display_avatar.url, colour=cards.GREEN), view=None)

    @discord.ui.button(label="Отказаться", style=discord.ButtonStyle.danger)
    async def decline(self, i: discord.Interaction, _):
        if i.user.id not in (self.o.id, self.c.id):
            return await i.response.send_message(
                embed=cards.card("Дуэль", "Это не твоя дуэль.", colour=cards.RED), ephemeral=True)
        if self.done:
            return
        self.done = True
        self.stop()
        await i.response.edit_message(embed=cards.card("Дуэль", "Дуэль отменена."), view=None)

    async def on_timeout(self):
        if self.message and not self.done:
            try:
                await self.message.edit(embed=cards.card("Дуэль", "⌛ Вызов не принят."), view=None)
            except discord.HTTPException:
                pass


class Games(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="coinflip", description="Орёл или решка на Коготки")
    @app_commands.choices(side=[app_commands.Choice(name="Орёл", value="Орёл"),
                                app_commands.Choice(name="Решка", value="Решка")])
    async def coinflip(self, i: discord.Interaction, amount: BET, side: app_commands.Choice[str]):
        r = await services.resolve(self.bot, i)
        if not r:
            return
        guild, m = r
        if not await self.bot.db.take(guild.id, m.id, amount, "Монетка: ставка"):
            return await i.response.send_message(
                embed=cards.card("Игра в монетку", "Не хватает Коготков.", colour=cards.RED), ephemeral=True)
        result = random.choice(["Орёл", "Решка"])
        if result == side.value:
            await self.bot.db.add_coins(guild.id, m.id, amount * 2, "Монетка: выигрыш")
            line = f"• Вы выиграли: `{amount}` {config.CUR_ICON}"
        else:
            line = f"• Вы проиграли: `{amount}` {config.CUR_ICON}"
        await i.response.send_message(embed=cards.card(
            "Игра в монетку", f"{m.mention}, Вам выпало: **{result}**\n{line}", thumb=m.display_avatar.url))

    @app_commands.command(name="duel", description="Дуэль на Коготки")
    @app_commands.guild_only()
    async def duel(self, i: discord.Interaction, opponent: discord.Member, amount: BET):
        if opponent.bot or opponent.id == i.user.id:
            return await i.response.send_message(
                embed=cards.card("Дуэль", "Нужен другой соперник.", colour=cards.RED), ephemeral=True)
        db = self.bot.db
        a = await db.get(i.guild.id, i.user.id)
        b = await db.get(i.guild.id, opponent.id)
        if a["coins"] < amount or b["coins"] < amount:
            return await i.response.send_message(
                embed=cards.card("Дуэль", "У одного из вас не хватает Коготков.", colour=cards.RED), ephemeral=True)
        view = DuelView(self.bot, i.guild.id, i.user, opponent, amount)
        await i.response.send_message(
            content=opponent.mention,
            embed=cards.card("⚔️ Дуэль", f"{i.user.mention} вызывает {opponent.mention}!\n• Ставка: `{amount}` {config.CUR_ICON}",
                            thumb=i.user.display_avatar.url),
            view=view)
        view.message = await i.original_response()

    @app_commands.command(name="thimbles", description="Найди шарик под напёрстком")
    async def thimbles(self, i: discord.Interaction, amount: BET):
        r = await services.resolve(self.bot, i)
        if not r:
            return
        guild, m = r
        if not await self.bot.db.take(guild.id, m.id, amount, "Напёрстки: ставка"):
            return await i.response.send_message(
                embed=cards.card("Напёрстки", "Не хватает Коготков.", colour=cards.RED), ephemeral=True)
        view = ThimblesView(self.bot, guild.id, i.user, amount)
        await i.response.send_message(
            embed=cards.card("Напёрстки", f"{m.mention}, где шарик?\n• Ставка: `{amount}` {config.CUR_ICON}\n• Выигрыш: ×{config.THIMBLES_MULT}",
                            thumb=m.display_avatar.url),
            view=view)
        view.message = await i.original_response()


async def setup(bot):
    await bot.add_cog(Games(bot))
