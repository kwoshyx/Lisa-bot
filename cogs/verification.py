import datetime as dt
import logging
import discord
from discord.ext import commands, tasks
import config
from cogs.gameroles import norm

log = logging.getLogger("lisa")


def find_role(guild, name):
    low = name.lower()
    role = discord.utils.find(lambda r: r.name.lower() == low, guild.roles)
    if role is None and norm(name):
        role = discord.utils.find(lambda r: norm(r.name) == norm(name), guild.roles)
    return role


async def get_or_create(guild, name):
    return find_role(guild, name) or await guild.create_role(name=name, reason="Верификация")


def is_mod(member):
    if member.guild_permissions.administrator:
        return True
    names = {norm(n) for n in config.ROLE_ADMINS}
    return any(norm(r.name) in names for r in member.roles)


def decorate(message, colour, text):
    e = discord.Embed.from_dict(message.embeds[0].to_dict()) if message.embeds else discord.Embed()
    e.colour = colour
    e.add_field(name="Решение", value=text, inline=False)
    return e


class Verification(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.done = False

    async def cog_load(self):
        self.kick_loop.start()

    async def cog_unload(self):
        self.kick_loop.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        if self.done:
            return
        self.done = True
        for guild in self.bot.guilds:
            try:
                await self.ensure_channel(guild)
            except discord.HTTPException:
                log.exception("Не удалось создать канал верификации на %s", guild.name)

    async def ensure_channel(self, guild):
        channel = discord.utils.get(guild.text_channels, name=config.VERIFY_CHANNEL)
        if channel:
            return channel
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, embed_links=True, read_message_history=True),
        }
        for name in config.ROLE_ADMINS:
            role = find_role(guild, name)
            if role:
                overwrites[role] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True)
        return await guild.create_text_channel(
            config.VERIFY_CHANNEL, overwrites=overwrites, reason="Канал верификации")

    def request_view(self, uid):
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Девушка", emoji="♀️", style=discord.ButtonStyle.success,
                                        custom_id=f"verify:f:{uid}"))
        view.add_item(discord.ui.Button(label="Парень", emoji="♂️", style=discord.ButtonStyle.success,
                                        custom_id=f"verify:m:{uid}"))
        view.add_item(discord.ui.Button(label="Отклонить", emoji="❌", style=discord.ButtonStyle.danger,
                                        custom_id=f"verify:no:{uid}"))
        return view

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.bot:
            return
        guild = member.guild
        role = find_role(guild, config.UNVERIFIED_ROLE)
        if role:
            try:
                await member.add_roles(role, reason="Новый участник")
            except discord.Forbidden:
                log.warning("Не удалось выдать роль %s: поднимите роль бота", config.UNVERIFIED_ROLE)
        else:
            log.warning("Роль %s не найдена", config.UNVERIFIED_ROLE)
        dm_ok = True
        try:
            await member.send(config.WELCOME_DM)
        except (discord.Forbidden, discord.HTTPException):
            dm_ok = False
        channel = await self.ensure_channel(guild)
        embed = discord.Embed(title="Новый участник ждёт верификации", colour=discord.Colour.orange(),
                              description=f"{member.mention} ({member})")
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="Аккаунт создан", value=discord.utils.format_dt(member.created_at, "R"))
        embed.add_field(name="ЛС бота", value="доставлено" if dm_ok else "закрыты")
        embed.add_field(name="ID", value=str(member.id))
        mods = [r.mention for r in (find_role(guild, n) for n in config.ROLE_ADMINS) if r]
        await channel.send(" ".join(mods) or None, embed=embed, view=self.request_view(member.id),
                           allowed_mentions=discord.AllowedMentions(roles=True))

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        channel = discord.utils.get(member.guild.text_channels, name=config.VERIFY_CHANNEL)
        if channel is None:
            return
        suffix = f":{member.id}"
        async for m in channel.history(limit=100):
            if m.author != member.guild.me or not m.embeds:
                continue
            if any(getattr(c, "custom_id", "") and c.custom_id.endswith(suffix)
                   for row in m.components for c in getattr(row, "children", [])):
                await m.edit(embed=decorate(m, discord.Colour.dark_grey(), "Участник вышел с сервера"), view=None)
                return

    @commands.Cog.listener()
    async def on_interaction(self, i: discord.Interaction):
        if i.type != discord.InteractionType.component or i.guild is None:
            return
        cid = i.data.get("custom_id", "")
        if not cid.startswith("verify:"):
            return
        _, action, uid = cid.split(":")
        if not is_mod(i.user):
            return await i.response.send_message("Это меню только для модераторов.", ephemeral=True)
        guild = i.guild
        member = guild.get_member(int(uid))
        if member is None:
            return await i.response.edit_message(
                embed=decorate(i.message, discord.Colour.dark_grey(), "Участник уже вышел"), view=None)
        await i.response.defer()
        if action == "no":
            try:
                await member.send(f"К сожалению, верификация на сервере «{guild.name}» не пройдена.")
            except (discord.Forbidden, discord.HTTPException):
                pass
            try:
                await member.kick(reason=f"Верификация отклонена: {i.user}")
            except discord.Forbidden:
                return await i.followup.send("Не хватило прав, чтобы кикнуть участника.", ephemeral=True)
            return await i.edit_original_response(
                embed=decorate(i.message, discord.Colour.red(), f"❌ Отклонено, участник кикнут ({i.user.mention})"), view=None)
        if action not in config.GENDER_ROLES:
            return
        try:
            unverified = find_role(guild, config.UNVERIFIED_ROLE)
            verified = await get_or_create(guild, config.VERIFIED_ROLE)
            gender = await get_or_create(guild, config.GENDER_ROLES[action])
            if unverified and unverified in member.roles:
                await member.remove_roles(unverified, reason=f"Верификация: {i.user}")
            await member.add_roles(verified, gender, reason=f"Верификация: {i.user}")
        except discord.Forbidden:
            return await i.followup.send("Не хватило прав: поднимите роль бота выше ролей верификации.", ephemeral=True)
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Заполнить анкету", emoji="📝", style=discord.ButtonStyle.primary,
                                        custom_id=f"anketa:dm:{guild.id}"))
        try:
            await member.send(
                f"✅ Верификация на сервере «{guild.name}» пройдена! Заполни анкету: имя добавится к твоему нику на сервере: Ник(Имя).",
                view=view)
        except (discord.Forbidden, discord.HTTPException):
            pass
        await i.edit_original_response(
            embed=decorate(i.message, discord.Colour.green(), f"✅ Верифицирован ({config.GENDER_ROLES[action]}) — {i.user.mention}"), view=None)

    @tasks.loop(hours=1)
    async def kick_loop(self):
        if config.UNVERIFIED_KICK_DAYS <= 0:
            return
        limit = dt.timedelta(days=config.UNVERIFIED_KICK_DAYS)
        now = discord.utils.utcnow()
        for guild in self.bot.guilds:
            role = find_role(guild, config.UNVERIFIED_ROLE)
            if role is None:
                continue
            for m in list(role.members):
                if m.bot or is_mod(m) or not m.joined_at or now - m.joined_at < limit:
                    continue
                try:
                    try:
                        await m.send(f"Ты не прошёл верификацию на «{guild.name}» за {config.UNVERIFIED_KICK_DAYS} дн. и был исключён. Ты можешь зайти снова и написать администраторам.")
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                    await m.kick(reason="Не прошёл верификацию вовремя")
                except discord.HTTPException:
                    log.exception("Не удалось кикнуть %s", m)

    @kick_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Verification(bot))
