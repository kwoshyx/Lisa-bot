import re
import discord
from discord import app_commands
from discord.ext import commands
import cards
import config
import regions
import services
import settings
from config import money
from cogs.ranks import RANK_NAMES, find_role as rank_role

PRICE = app_commands.Range[int, 1, 1_000_000]


def base_position(guild):
    pos = [r.position for r in (rank_role(guild, n) for n in RANK_NAMES.values()) if r]
    return max(pos) if pos else None


async def place_above_ranks(guild, role):
    base = base_position(guild)
    if base is None or role.position > base:
        return True
    try:
        await role.edit(position=base, reason="Роль участника выше рангов")
        return True
    except discord.HTTPException:
        return False


async def strip_role(guild, role):
    try:
        if role.permissions.value != 0:
            await role.edit(permissions=discord.Permissions.none(), reason="Роль с рынка без прав")
        for ch in guild.channels:
            if role in ch.overwrites:
                await ch.set_permissions(role, overwrite=None, reason="Роль с рынка без прав")
        return True
    except discord.HTTPException:
        return False


class Roles(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.fixed = False

    @commands.Cog.listener()
    async def on_ready(self):
        if self.fixed:
            return
        self.fixed = True
        for guild in self.bot.guilds:
            for item in await self.bot.db.market_list(guild.id):
                role = guild.get_role(item["role_id"])
                if role is not None:
                    await strip_role(guild, role)
                    await place_above_ranks(guild, role)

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

    async def pick_region(self, i, key):
        if key not in regions.BY_KEY:
            return await i.response.send_message("Неизвестный регион.", ephemeral=True)
        await regions.set_region(i.guild, i.user, key)
        _, flag, country = regions.BY_KEY[key]
        await i.response.send_message(f"Регион: {flag} {country}", ephemeral=True)

    def _safe(self, guild, role):
        return not (role.is_default() or role.managed or role.permissions.administrator
                    or role >= guild.me.top_role)

    @app_commands.command(name="role_create", description=f"Создать свою роль ({settings.ROLE_PRICE:,} Коготков) и выставить на рынок")
    @app_commands.describe(name="Название", color="Цвет #RRGGBB", price="Цена на рынке в Коготках")
    @app_commands.guild_only()
    async def role_create(self, i: discord.Interaction, name: app_commands.Range[str, 2, 20],
                          color: str = "#9b59b6", price: PRICE = 500):
        db = self.bot.db
        if not re.fullmatch(r"#?[0-9a-fA-F]{6}", color):
            return await i.response.send_message(
                embed=cards.card("Создание роли", "Цвет должен быть вида #RRGGBB.", colour=cards.RED), ephemeral=True)
        if await db.market_count(i.guild.id, i.user.id) >= config.MAX_ROLES_PER_USER:
            return await i.response.send_message(embed=cards.card(
                "Создание роли", f"Можно иметь не больше {config.MAX_ROLES_PER_USER} своих ролей.", colour=cards.RED), ephemeral=True)
        if not await db.take(i.guild.id, i.user.id, settings.ROLE_PRICE, "Создание роли"):
            return await i.response.send_message(embed=cards.card(
                "Создание роли", f"Нужно {money(settings.ROLE_PRICE)}.", colour=cards.RED), ephemeral=True)
        await i.response.defer()
        try:
            role = await i.guild.create_role(name=name, colour=discord.Colour(int(color.lstrip("#"), 16)),
                                             permissions=discord.Permissions.none(),
                                             reason=f"role_create от {i.user}")
            await i.user.add_roles(role)
        except discord.HTTPException:
            await db.add_coins(i.guild.id, i.user.id, settings.ROLE_PRICE, "Возврат: роль не создана")
            return await i.followup.send(embed=cards.card(
                "Создание роли", "Не получилось создать роль, Коготки возвращены.", colour=cards.RED), ephemeral=True)
        placed = await place_above_ranks(i.guild, role)
        await db.market_add(role.id, i.guild.id, i.user.id, price)
        await i.followup.send(embed=cards.card(
            "✨ Роль создана", f"{role.mention} выставлена на рынок.",
            fields=[("Списано:", cards.box(services.num(settings.ROLE_PRICE)), True),
                    ("Цена на рынке:", cards.box(services.num(price)), True)],
            thumb=i.user.display_avatar.url, colour=role.colour,
            footer=None if placed else "Роль не удалось поднять выше рангов: поднимите роль бота"))

    @app_commands.command(name="market", description="Рынок ролей")
    @app_commands.guild_only()
    async def market(self, i: discord.Interaction):
        rows = await self.bot.db.market_list(i.guild.id)
        lines = [f"<@&{r['role_id']}> — {money(r['price'])}, автор <@{r['author_id']}>" for r in rows[:25]]
        await i.response.send_message(embed=cards.card("Рынок ролей", "\n".join(lines) or "Пока пусто."))

    @app_commands.command(name="market_buy", description="Купить роль")
    @app_commands.guild_only()
    async def market_buy(self, i: discord.Interaction, role: discord.Role):
        item = await self.bot.db.market_get(role.id)
        if item is None:
            return await i.response.send_message(
                embed=cards.card("Рынок", "Этой роли нет на рынке.", colour=cards.RED), ephemeral=True)
        if role in i.user.roles:
            return await i.response.send_message(
                embed=cards.card("Рынок", "Эта роль у тебя уже есть.", colour=cards.RED), ephemeral=True)
        price, db, g = item["price"], self.bot.db, i.guild.id
        if not await db.take(g, i.user.id, price, f"Покупка роли {role.name}"):
            return await i.response.send_message(
                embed=cards.card("Рынок", "Не хватает Коготков.", colour=cards.RED), ephemeral=True)
        try:
            await i.user.add_roles(role)
        except discord.HTTPException:
            await db.add_coins(g, i.user.id, price, "Возврат: роль не выдана")
            return await i.response.send_message(
                embed=cards.card("Рынок", "Не получилось выдать роль, Коготки возвращены.", colour=cards.RED), ephemeral=True)
        await db.add_coins(g, item["author_id"], price, f"Продажа роли {role.name}")
        await i.response.send_message(embed=cards.card(
            "🛒 Покупка роли", f"{i.user.mention} купил {role.mention}",
            fields=[("Цена:", cards.box(services.num(price)))], thumb=i.user.display_avatar.url, colour=role.colour))
        seller = i.guild.get_member(item["author_id"])
        if seller and seller.id != i.user.id:
            await self.bot.notify(seller, embed=cards.card("💰 Твою роль купили", f"«{role.name}» купил {i.user.display_name}: +{money(price)}"))

    @app_commands.command(name="role_price", description="Изменить цену своей роли")
    @app_commands.guild_only()
    async def role_price(self, i: discord.Interaction, role: discord.Role, price: PRICE):
        item = await self.bot.db.market_get(role.id)
        if item is None or item["author_id"] != i.user.id:
            return await i.response.send_message(
                embed=cards.card("Рынок", "Это не твоя роль.", colour=cards.RED), ephemeral=True)
        await self.bot.db.market_price(role.id, price)
        await i.response.send_message(embed=cards.card(
            "Цена изменена", role.mention, fields=[("Новая цена:", cards.box(services.num(price)))]))

    @app_commands.command(name="role_remove", description="Удалить роль с рынка и сервера")
    @app_commands.guild_only()
    async def role_remove(self, i: discord.Interaction, role: discord.Role):
        item = await self.bot.db.market_get(role.id)
        if item is None:
            return await i.response.send_message(
                embed=cards.card("Рынок", "Этой роли нет на рынке.", colour=cards.RED), ephemeral=True)
        if item["author_id"] != i.user.id and not services.is_staff(i.user):
            return await i.response.send_message(
                embed=cards.card("Рынок", "Нужно быть автором или администратором.", colour=cards.RED), ephemeral=True)
        name = role.name
        try:
            await role.delete(reason=f"role_remove от {i.user}")
        except discord.Forbidden:
            return await i.response.send_message(
                embed=cards.card("Рынок", "У меня нет права удалить эту роль.", colour=cards.RED), ephemeral=True)
        await self.bot.db.market_del(role.id)
        await i.response.send_message(embed=cards.card("🗑 Роль удалена", f"«{name}» удалена."))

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
        await regions.ensure_roles(i.guild)
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Select(custom_id="region:pick", placeholder="Выбери свой регион",
                                        options=regions.options()))
        await i.channel.send(embed=discord.Embed(title="Регион", description="Выбери, откуда ты.",
                                                 colour=discord.Colour.purple()), view=view)
        await i.response.send_message("Готово.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Roles(bot))
