import asyncio
import io
import logging
import discord
from discord import app_commands
from discord.ext import commands
import config
from cogs.gameroles import norm
from cogs.ranks import RANK_NAMES

log = logging.getLogger("lisa")

OWNER = "Королева лис"
DEPUTY = "Хранитель карты"
MODER = "Страж костра"
MUTED = "muted"
WARNS = ["warn 1", "warn 2"]
SERVICE_IDS = {config.UNVERIFIED_ROLE_ID, config.VERIFIED_ROLE_ID, *config.GENDER_ROLE_IDS.values()}

VALID = {n for n, _ in discord.Permissions()}

DANGEROUS = [
    "administrator", "manage_guild", "manage_roles", "manage_channels", "manage_webhooks",
    "manage_expressions", "kick_members", "ban_members", "moderate_members", "manage_messages",
    "manage_nicknames", "manage_threads", "manage_events", "view_audit_log", "view_guild_insights",
    "mention_everyone", "move_members", "mute_members", "deafen_members",
]
DEPUTY_ON = [
    "kick_members", "ban_members", "moderate_members", "manage_messages", "manage_nicknames",
    "manage_threads", "manage_roles", "manage_events", "view_audit_log", "mention_everyone",
    "move_members", "mute_members", "deafen_members",
]
DEPUTY_OFF = [
    "administrator", "manage_guild", "manage_channels", "manage_webhooks", "manage_expressions",
    "view_guild_insights",
]
MOD_ON = ["kick_members", "moderate_members", "manage_messages", "mute_members", "manage_roles"]
MOD_OFF = [p for p in DANGEROUS if p not in MOD_ON]

KIND_TITLES = {
    "everyone": "@everyone", "owner": "Владелец", "deputy": "Зам/главный админ",
    "mod": "Админ/модератор", "plain": "Без прав (игры/пол/страна/ранги/служебные)",
    "other": "Обычная роль",
}


def flags(names):
    return [n for n in names if n in VALID]


def diff(old, new):
    o, n = dict(old), dict(new)
    return [("+" if n[k] else "-") + k for k in n if o.get(k) != n[k]]


class Permissions(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def kind(self, role):
        if role.is_default():
            return "everyone"
        if role.managed:
            return "skip"
        n = norm(role.name)
        if n in {norm(x) for x in config.BOT_ROLES}:
            return "skip"
        if n == norm(OWNER):
            return "owner"
        if n == norm(DEPUTY):
            return "deputy"
        if n == norm(MODER):
            return "mod"
        plain = {norm(x) for x in config.GAME_ROLES}
        plain |= {norm(x) for x in RANK_NAMES.values()}
        plain |= {norm(x) for x in (MUTED, *WARNS)}
        flags_ = [f for _, f, _ in config.REGIONS]
        if role.id in SERVICE_IDS or n in plain or any(f in role.name for f in flags_):
            return "plain"
        return "other"

    def target(self, kind, role, everyone_new):
        p = discord.Permissions(role.permissions.value)
        if kind in ("everyone", "other"):
            p.update(**{k: False for k in flags(DANGEROUS)})
        elif kind == "plain":
            p.update(**{k: False for k in flags(DANGEROUS)})
            p = discord.Permissions(p.value & everyone_new.value)
        elif kind == "owner":
            p.update(administrator=True)
        elif kind == "deputy":
            p.update(**{k: True for k in flags(DEPUTY_ON)}, **{k: False for k in flags(DEPUTY_OFF)})
        elif kind == "mod":
            p.update(**{k: True for k in flags(MOD_ON)}, **{k: False for k in flags(MOD_OFF)})
        return p

    async def lock_muted(self, guild, role):
        changed = 0
        for ch in guild.channels:
            ow = ch.overwrites_for(role)
            if ow.send_messages is False and ow.speak is False:
                continue
            ow.update(send_messages=False, send_messages_in_threads=False, add_reactions=False,
                      create_public_threads=False, create_private_threads=False, speak=False)
            try:
                await ch.set_permissions(role, overwrite=ow, reason="Роль muted")
                changed += 1
            except discord.HTTPException:
                log.warning("Не удалось настроить muted в %s", ch.name)
            await asyncio.sleep(0.4)
        return changed

    @app_commands.command(name="setup_permissions", description="Настроить права ролей (только владелец)")
    @app_commands.describe(apply="False — только показать план, True — применить")
    @app_commands.guild_only()
    async def setup_permissions(self, i: discord.Interaction, apply: bool = False):
        guild = i.guild
        n_owner = norm(OWNER)
        is_owner = i.user.id == guild.owner_id or any(norm(r.name) == n_owner for r in i.user.roles)
        if not is_owner:
            return await i.response.send_message("Эта команда только для владельца.", ephemeral=True)
        await i.response.defer(ephemeral=True, thinking=True)
        everyone = guild.default_role
        every_new = self.target("everyone", everyone, None)
        roles = sorted(guild.roles, key=lambda r: r.position, reverse=True)
        lines, done, failed, skipped = [], 0, 0, 0
        for role in roles:
            kind = self.kind(role)
            if kind == "skip":
                skipped += 1
                lines.append(f"[пропуск] {role.name} — роль бота")
                continue
            new = every_new if kind == "everyone" else self.target(kind, role, every_new)
            d = diff(role.permissions, new)
            if not d:
                lines.append(f"[ок] {role.name} ({KIND_TITLES[kind]})")
                continue
            status = "план"
            if apply:
                if role >= guild.me.top_role and not role.is_default():
                    status = "нет прав: роль выше роли бота"
                    failed += 1
                else:
                    try:
                        await role.edit(permissions=new, reason=f"Настройка прав: {i.user}")
                        status = "применено"
                        done += 1
                    except discord.HTTPException:
                        status = "ошибка"
                        failed += 1
                    await asyncio.sleep(0.5)
            lines.append(f"[{status}] {role.name} ({KIND_TITLES[kind]}): {' '.join(d)}")

        notes = []
        deputy = discord.utils.find(lambda r: norm(r.name) == norm(DEPUTY), guild.roles)
        mod = discord.utils.find(lambda r: norm(r.name) == norm(MODER), guild.roles)
        for name in config.BOT_ROLES:
            br = discord.utils.find(lambda r, n=norm(name): norm(r.name) == n, guild.roles)
            if br is None:
                continue
            for staff in (deputy, mod):
                if staff and br.position < staff.position:
                    notes.append(f"Роль бота «{br.name}» ниже «{staff.name}»: эти админы смогут кикнуть этого бота. Поднимите роль бота выше.")
        for name in (OWNER, DEPUTY, MODER):
            r = discord.utils.find(lambda x, n=norm(name): norm(x.name) == n, guild.roles)
            if r is None:
                notes.append(f"Роль «{name}» не найдена.")
        for rid in SERVICE_IDS:
            if guild.get_role(rid) is None:
                notes.append(f"Роль с ID {rid} не найдена на сервере.")
        muted = discord.utils.find(lambda r: norm(r.name) == norm(MUTED), guild.roles)
        if muted is None:
            notes.append("Роль muted не найдена, бот её не создаёт.")
        for w in WARNS:
            if not discord.utils.find(lambda r, x=norm(w): norm(r.name) == x, guild.roles):
                notes.append(f"Роль {w} не найдена, бот её не создаёт.")
        if apply and muted is not None:
            n = await self.lock_muted(guild, muted)
            notes.append(f"Muted: запрет писать и говорить выставлен в {n} каналах/категориях.")
        head = (f"Режим: {'ПРИМЕНЕНИЕ' if apply else 'ТОЛЬКО ПЛАН (ничего не изменено)'}\n"
                f"Ролей: {len(roles)}, пропущено: {skipped}, применено: {done}, не удалось: {failed}\n")
        text = head + "\n".join(notes) + "\n\n" + "\n".join(lines)
        file = discord.File(io.BytesIO(text.encode("utf-8")), filename="permissions.txt")
        await i.followup.send(head + ("\n".join(notes) or ""), file=file, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Permissions(bot))
