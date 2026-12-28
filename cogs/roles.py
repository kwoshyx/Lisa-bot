import re
import discord
from discord import app_commands
from discord.ext import commands
import config
from config import money

PRICE = app_commands.Range[int, 1, 1_000_000]


class Roles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.bot.db.market_del(role.id)

    @commands.Cog.listener()
    async def on_interaction(self, i: discord.Interaction):
        if i.type != discord.InteractionType.component or i.guild is None:
            return
        cid = i.data.get("custom_id", "")
        try:
            if cid.startswith("selfrole:"):
                await self.toggle(i, int(cid.split(":")[1]))
            elif cid == "region:pick":
                await self.pick_region(i, i.data["values"][0])
        except discord.Forbidden:
            if not i.response.is_done():
                await i.response.send_message("У меня нет прав на эту роль.", ephemeral=True)

    async def toggle(self, i, rid):
        role = i.guild.get_role(rid)
        if role is None:
            return await i.response.send_message("Роль не найдена.", ephemeral=True)
        if role in i.user.roles:
            await i.user.remove_roles(role)
            await i.response.send_message(f"Роль {role.name} снята.", ephemeral=True)
        else:
            await i.user.add_roles(role)
            await i.response.send_message(f"Роль {role.name} выдана.", ephemeral=True)

    async def pick_region(self, i, name):
        if name not in config.REGIONS:
            return await i.response.send_message("Неизвестный регион.", ephemeral=True)
        role = discord.utils.get(i.guild.roles, name=name) or await i.guild.create_role(name=name)
        old = [r for r in i.user.roles if r.name in config.REGIONS and r != role]
        if old:
            await i.user.remove_roles(*old)
        await i.user.add_roles(role)
        await i.response.send_message(f"Регион: {name}", ephemeral=True)

    def _safe(self, guild, role):
        return not (role.is_default() or role.managed or role.permissions.administrator
                    or role >= guild.me.top_role)

    @app_commands.command(name="role_create", description="Создать свою роль и выставить на рынок")
    @app_commands.describe(name="Название", color="Цвет #RRGGBB", price="Цена в Коготках")
    @app_commands.guild_only()
    async def role_create(self, i: discord.Interaction, name: app_commands.Range[str, 2, 20],
                          color: str = "#9b59b6", price: PRICE = 500):
        if not re.fullmatch(r"#?[0-9a-fA-F]{6}", color):
            return await i.response.send_message("Цвет должен быть вида #RRGGBB.", ephemeral=True)
        if await self.bot.db.market_count(i.guild.id, i.user.id) >= config.MAX_ROLES_PER_USER:
            return await i.response.send_message(
                f"Можно иметь не больше {config.MAX_ROLES_PER_USER} своих ролей.", ephemeral=True)
        try:
            role = await i.guild.create_role(name=name, colour=discord.Colour(int(color.lstrip("#"), 16)),
                                             reason=f"role_create от {i.user}")
            await i.user.add_roles(role)
        except discord.Forbidden:
            return await i.response.send_message("У меня нет права управлять ролями.", ephemeral=True)
        await self.bot.db.market_add(role.id, i.guild.id, i.user.id, price)
        await i.response.send_message(f"✨ Роль {role.mention} создана и выставлена за {money(price)}")

    @app_commands.command(name="market", description="Рынок ролей")
    @app_commands.guild_only()
    async def market(self, i: discord.Interaction):
        rows = await self.bot.db.market_list(i.guild.id)
        lines = [f"<@&{r['role_id']}> — {money(r['price'])}, автор <@{r['author_id']}>" for r in rows[:25]]
        await i.response.send_message(embed=discord.Embed(
            title="Рынок ролей", description="\n".join(lines) or "Пока пусто.", colour=discord.Colour.purple()))

    @app_commands.command(name="market_buy", description="Купить роль")
    @app_commands.guild_only()
    async def market_buy(self, i: discord.Interaction, role: discord.Role):
        item = await self.bot.db.market_get(role.id)
        if item is None:
            return await i.response.send_message("Этой роли нет на рынке.", ephemeral=True)
        if role in i.user.roles:
            return await i.response.send_message("Эта роль у тебя уже есть.", ephemeral=True)
        price, db, g = item["price"], self.bot.db, i.guild.id
        if not await db.take(g, i.user.id, price):
            return await i.response.send_message("Не хватает Коготков.", ephemeral=True)
        try:
            await i.user.add_roles(role)
        except discord.HTTPException:
            await db.add_coins(g, i.user.id, price)
            return await i.response.send_message("Не получилось выдать роль, Коготки возвращены.", ephemeral=True)
        await db.add_coins(g, item["author_id"], price)
        await i.response.send_message(f"🛒 {i.user.display_name} купил роль {role.mention} за {money(price)}")
        seller = i.guild.get_member(item["author_id"])
        if seller and seller.id != i.user.id:
            await self.bot.notify(seller, f"💰 Твою роль «{role.name}» купил {i.user.display_name}: +{money(price)}")

    @app_commands.command(name="role_price", description="Изменить цену своей роли")
    @app_commands.guild_only()
    async def role_price(self, i: discord.Interaction, role: discord.Role, price: PRICE):
        item = await self.bot.db.market_get(role.id)
        if item is None or item["author_id"] != i.user.id:
            return await i.response.send_message("Это не твоя роль.", ephemeral=True)
        await self.bot.db.market_price(role.id, price)
        await i.response.send_message(f"Цена роли {role.mention}: {money(price)}")

    @app_commands.command(name="role_remove", description="Удалить роль с рынка и сервера")
    @app_commands.guild_only()
    async def role_remove(self, i: discord.Interaction, role: discord.Role):
        item = await self.bot.db.market_get(role.id)
        if item is None:
            return await i.response.send_message("Этой роли нет на рынке.", ephemeral=True)
        if item["author_id"] != i.user.id and not i.permissions.manage_roles:
            return await i.response.send_message("Нужно быть автором или управлять ролями.", ephemeral=True)
        name = role.name
        try:
            await role.delete(reason=f"role_remove от {i.user}")
        except discord.Forbidden:
            return await i.response.send_message("У меня нет права удалить эту роль.", ephemeral=True)
        await self.bot.db.market_del(role.id)
        await i.response.send_message(f"🗑 Роль «{name}» удалена.")

    @app_commands.command(name="setup_roles", description="Сообщение с выбором ролей (админ)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def setup_roles(self, i: discord.Interaction, title: app_commands.Range[str, 1, 100],
                          role1: discord.Role, role2: discord.Role | None = None, role3: discord.Role | None = None,
                          role4: discord.Role | None = None, role5: discord.Role | None = None):
        roles = [r for r in (role1, role2, role3, role4, role5) if r]
        bad = [r.name for r in roles if not self._safe(i.guild, r)]
        if bad:
            return await i.response.send_message(
                "Эти роли выдавать нельзя (выше моей, служебные или с админ-правами): " + ", ".join(bad),
                ephemeral=True)
        view = discord.ui.View(timeout=None)
        for r in roles:
            view.add_item(discord.ui.Button(label=r.name, custom_id=f"selfrole:{r.id}"))
        await i.channel.send(embed=discord.Embed(title=title, description="Нажми кнопку, чтобы взять или снять роль.",
                                                 colour=discord.Colour.purple()), view=view)
        await i.response.send_message("Готово.", ephemeral=True)

    @app_commands.command(name="setup_region", description="Сообщение с выбором региона (админ)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def setup_region(self, i: discord.Interaction):
        for name in config.REGIONS:
            if not discord.utils.get(i.guild.roles, name=name):
                await i.guild.create_role(name=name)
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Select(custom_id="region:pick", placeholder="Выбери свой регион",
                                        options=[discord.SelectOption(label=r, value=r) for r in config.REGIONS]))
        await i.channel.send(embed=discord.Embed(title="Регион", description="Выбери, откуда ты.",
                                                 colour=discord.Colour.purple()), view=view)
        await i.response.send_message("Готово.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Roles(bot))
