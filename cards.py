import discord

COLOUR = discord.Colour(0x2b2d31)
RED = discord.Colour(0xed4245)
GREEN = discord.Colour(0x57f287)


def box(value):
    return f"```{value}```"


def card(title, desc=None, fields=(), thumb=None, colour=None, footer=None):
    e = discord.Embed(title=title, description=desc, colour=colour or COLOUR)
    for f in fields:
        e.add_field(name=f[0], value=f[1], inline=f[2] if len(f) > 2 else False)
    if thumb:
        e.set_thumbnail(url=thumb)
    if footer:
        e.set_footer(text=footer)
    return e
