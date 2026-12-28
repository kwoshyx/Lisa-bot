import re
import discord
from discord import app_commands
from discord.ext import commands
import regions


class AnketaModal(discord.ui.Modal, title="Анкета"):
    name = discord.ui.TextInput(label="Имя", min_length=1, max_length=20)
    age = discord.ui.TextInput(label="Возраст", min_length=1, max_length=2)
    about = discord.ui.TextInput(label="О себе", style=discord.TextStyle.paragraph, required=False, max_length=500)
    games = discord.ui.TextInput(label="Игры, в которые играешь", style=discord.TextStyle.paragraph,
                                 required=False, max_length=300)

    def __init__(self, bot, row, selected=None):
        super().__init__()
        self.bot = bot
        if row and row["name"]:
            self.name.default = row["name"]
            self.age.default = str(row["age"])
            self.about.default = row["about"]
            self.games.default = row["games"]
        self.region = discord.ui.Select(placeholder="Выбери регион", options=regions.options(selected))
        self.add_item(discord.ui.Label(text="Регион", component=self.region))

    async def on_submit(self, i: discord.Interaction):
        if not self.age.value.isdigit() or not 5 <= int(self.age.value) <= 99:
            return await i.response.send_message("Возраст — число от 5 до 99.", ephemeral=True)
        name = self.name.value.strip().replace("(", "").replace(")", "")
        if not name:
            return await i.response.send_message("Введи имя.", ephemeral=True)
        await self.bot.db.set_profile(i.guild.id, i.user.id, name, int(self.age.value),
                                      self.about.value.strip(), self.games.value.strip())
        base = re.sub(r"\s*\([^()]*\)\s*$", "", i.user.display_name)
        nick = base[:max(1, 32 - len(name) - 2)] + f"({name})"
        note = "Анкета сохранена!"
        try:
            await i.user.edit(nick=nick, reason="Анкета")
            note += f" Твой ник: {nick}"
        except discord.Forbidden:
            note += " Ник изменить не смог (у тебя роль выше моей или ты владелец)."
        if self.region.values:
            key = self.region.values[0]
            _, flag, country = regions.BY_KEY[key]
            try:
                await regions.set_region(i.guild, i.user, key)
                note += f" Регион: {flag} {country}."
            except discord.Forbidden:
                note += " Роль региона выдать не смог (проверь права и позицию моей роли)."
        await i.response.send_message(note, ephemeral=True)


class Profile(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_interaction(self, i: discord.Interaction):
        if i.type == discord.InteractionType.component and i.guild and i.data.get("custom_id") == "anketa:open":
            row = await self.bot.db.get(i.guild.id, i.user.id)
            await i.response.send_modal(AnketaModal(self.bot, row, regions.current_key(i.user)))

    @app_commands.command(name="setup_anketa", description="Сообщение с кнопкой анкеты (админ)")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.guild_only()
    async def setup_anketa(self, i: discord.Interaction):
        await regions.ensure_roles(i.guild)
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Заполнить анкету", emoji="📝", style=discord.ButtonStyle.primary,
                                        custom_id="anketa:open"))
        await i.channel.send(embed=discord.Embed(
            title="Анкета",
            description="Имя, возраст, регион, о себе и игры. Имя автоматически добавится к нику: Ник(Имя), "
                        "а за регион выдаётся роль с флагом страны.",
            colour=discord.Colour.purple()), view=view)
        await i.response.send_message("Готово.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Profile(bot))
