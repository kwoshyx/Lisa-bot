import discord
import config

FLAGS = {r[1] for r in config.REGIONS}
BY_KEY = {r[0]: r for r in config.REGIONS}


def current_key(member):
    for key, flag, _ in config.REGIONS:
        if any(r.name == flag for r in member.roles):
            return key
    return None


def options(selected=None):
    return [discord.SelectOption(label=name, value=key, emoji=flag, default=(key == selected))
            for key, flag, name in config.REGIONS]


async def ensure_roles(guild):
    for _, flag, _ in config.REGIONS:
        if not discord.utils.get(guild.roles, name=flag):
            await guild.create_role(name=flag, reason="Регион")


async def set_region(guild, member, key):
    _, flag, _ = BY_KEY[key]
    role = discord.utils.get(guild.roles, name=flag) or await guild.create_role(name=flag, reason="Регион")
    old = [r for r in member.roles if r.name in FLAGS and r != role]
    if old:
        await member.remove_roles(*old)
    if role not in member.roles:
        await member.add_roles(role)
    return role
