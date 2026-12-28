import discord
from discord import app_commands
from discord.ext import commands
from config import money
import services


class Economy(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="balance", description="Баланс Коготков")
    @app_commands.describe(member="Участник (необязательно)")
    async def balance(self, i: discord.Interaction, member: discord.User | None = None):
        r = await services.resolve(self.bot, i, member)
        if r:
            await i.response.send_message(await services.balance_text(self.bot, *r))

    @app_commands.command(name="daily", description="Ежедневная награда")
    async def daily(self, i: discord.Interaction):
        r = await services.resolve(self.bot, i)
        if r:
            await i.response.send_message(await services.daily_text(self.bot, *r))

    @app_commands.command(name="give", description="Передать Коготки")
    @app_commands.describe(member="Кому", amount="Сколько")
    async def give(self, i: discord.Interaction, member: discord.User, amount: app_commands.Range[int, 1, 1_000_000]):
        a = await services.resolve(self.bot, i)
        b = await services.resolve(self.bot, i, member) if a else None
        if not a or not b:
            return
        guild, sender = a
        target = b[1]
        if target.id == sender.id or target.bot:
            return await i.response.send_message("Так нельзя.", ephemeral=True)
        if not await self.bot.db.take(guild.id, sender.id, amount):
            return await i.response.send_message("Не хватает Коготков.", ephemeral=True)
        await self.bot.db.add_coins(guild.id, target.id, amount)
        await i.response.send_message(f"✅ {sender.display_name} передал {target.display_name}: {money(amount)}")
        await self.bot.notify(target, f"💸 {sender.display_name} отправил тебе {money(amount)}")

    @app_commands.command(name="admin_give", description="Выдать или забрать Коготки (админ)")
    @app_commands.describe(member="Кому", amount="Сумма (минус — забрать)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def admin_give(self, i: discord.Interaction, member: discord.Member,
                         amount: app_commands.Range[int, -1_000_000, 1_000_000]):
        await self.bot.db.add_coins(i.guild.id, member.id, amount)
        sign = "+" if amount >= 0 else "−"
        await i.response.send_message(f"✅ {member.display_name}: {sign}{money(abs(amount))}")
        await self.bot.notify(member, f"🛠 Администратор изменил баланс: {sign}{money(abs(amount))}")


async def setup(bot):
    await bot.add_cog(Economy(bot))
