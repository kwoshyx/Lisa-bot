import random
import discord
from discord import app_commands
from discord.ext import commands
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
                return await i.response.send_message("Это не твоя игра.", ephemeral=True)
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
                await self.bot.db.add_coins(self.guild_id, self.user.id, prize)
                text = f"🎉 Угадал! Выигрыш: {money(prize)}"
            else:
                text = f"😿 Мимо! Потеряно: {money(self.amount)}"
            self.stop()
            await i.response.edit_message(content=text, view=self)
        return cb

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.message:
            try:
                await self.message.edit(content="⌛ Время вышло, ставка сгорела.", view=self)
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
            return await i.response.send_message("Вызов не для тебя.", ephemeral=True)
        if self.done:
            return
        self.done = True
        self.stop()
        db = self.bot.db
        if not await db.take(self.guild_id, self.c.id, self.amount):
            return await i.response.edit_message(content="У вызвавшего не хватает Коготков.", view=None)
        if not await db.take(self.guild_id, self.o.id, self.amount):
            await db.add_coins(self.guild_id, self.c.id, self.amount)
            return await i.response.edit_message(content="У соперника не хватает Коготков.", view=None)
        winner = random.choice([self.c, self.o])
        await db.add_coins(self.guild_id, winner.id, self.amount * 2)
        await i.response.edit_message(
            content=f"⚔️ Победитель дуэли — {winner.mention}! Выигрыш: {money(self.amount * 2)}", view=None)

    @discord.ui.button(label="Отказаться", style=discord.ButtonStyle.danger)
    async def decline(self, i: discord.Interaction, _):
        if i.user.id not in (self.o.id, self.c.id):
            return await i.response.send_message("Это не твоя дуэль.", ephemeral=True)
        if self.done:
            return
        self.done = True
        self.stop()
        await i.response.edit_message(content="Дуэль отменена.", view=None)

    async def on_timeout(self):
        if self.message and not self.done:
            try:
                await self.message.edit(content="⌛ Вызов не принят.", view=None)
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
        if not await self.bot.db.take(guild.id, m.id, amount):
            return await i.response.send_message("Не хватает Коготков.", ephemeral=True)
        result = random.choice(["Орёл", "Решка"])
        if result == side.value:
            await self.bot.db.add_coins(guild.id, m.id, amount * 2)
            await i.response.send_message(f"🪙 {result}! Ты выиграл {money(amount)}")
        else:
            await i.response.send_message(f"🪙 {result}. Ты проиграл {money(amount)}")

    @app_commands.command(name="duel", description="Дуэль на Коготки")
    @app_commands.guild_only()
    async def duel(self, i: discord.Interaction, opponent: discord.Member, amount: BET):
        if opponent.bot or opponent.id == i.user.id:
            return await i.response.send_message("Нужен другой соперник.", ephemeral=True)
        db = self.bot.db
        a = await db.get(i.guild.id, i.user.id)
        b = await db.get(i.guild.id, opponent.id)
        if a["coins"] < amount or b["coins"] < amount:
            return await i.response.send_message("У одного из вас не хватает Коготков.", ephemeral=True)
        view = DuelView(self.bot, i.guild.id, i.user, opponent, amount)
        await i.response.send_message(
            f"⚔️ {i.user.mention} вызывает {opponent.mention} на дуэль за {money(amount)}!", view=view)
        view.message = await i.original_response()

    @app_commands.command(name="thimbles", description="Найди шарик под напёрстком")
    async def thimbles(self, i: discord.Interaction, amount: BET):
        r = await services.resolve(self.bot, i)
        if not r:
            return
        guild, m = r
        if not await self.bot.db.take(guild.id, m.id, amount):
            return await i.response.send_message("Не хватает Коготков.", ephemeral=True)
        view = ThimblesView(self.bot, guild.id, i.user, amount)
        await i.response.send_message(
            f"🥤 Ставка {money(amount)}. Где шарик? (выигрыш ×{config.THIMBLES_MULT})", view=view)
        view.message = await i.original_response()


async def setup(bot):
    await bot.add_cog(Games(bot))
