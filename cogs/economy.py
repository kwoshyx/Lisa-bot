import random
import time
import discord
from discord import app_commands
from discord.ext import commands, tasks
import cards
import config
import services
import settings
from config import money
from db import progress


class SendModal(discord.ui.Modal, title="Перевод Коготков"):
    amount = discord.ui.TextInput(label="Сумма", min_length=1, max_length=7)

    def __init__(self, bot, guild, sender):
        super().__init__()
        self.bot, self.guild, self.sender = bot, guild, sender
        self.target = discord.ui.UserSelect(placeholder="Кому перевести")
        self.add_item(discord.ui.Label(text="Получатель", component=self.target))

    async def on_submit(self, i: discord.Interaction):
        v = self.amount.value.replace(" ", "")
        if not v.isdigit() or not 1 <= int(v) <= 1_000_000:
            return await i.response.send_message(
                embed=cards.card("Перевод", "Сумма — число от 1 до 1 000 000.", colour=cards.RED), ephemeral=True)
        user = self.target.values[0]
        member = self.guild.get_member(user.id)
        if member is None:
            return await i.response.send_message(
                embed=cards.card("Перевод", "Получателя нет на сервере.", colour=cards.RED), ephemeral=True)
        await i.response.send_message(embed=await services.transfer(self.bot, self.guild, self.sender, member, int(v)))


class Economy(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.lottery_loop.start()

    async def cog_unload(self):
        self.lottery_loop.cancel()

    @commands.Cog.listener()
    async def on_interaction(self, i: discord.Interaction):
        if i.type != discord.InteractionType.component or i.guild is None:
            return
        cid = i.data.get("custom_id", "")
        if cid.startswith("ui:send:"):
            await i.response.send_modal(SendModal(self.bot, i.guild, i.user))
        elif cid.startswith("ui:tx:"):
            if i.user.id != int(cid.split(":")[2]):
                return await i.response.send_message(
                    embed=cards.card("Транзакции", "Транзакции видеть может только владелец баланса.", colour=cards.RED),
                    ephemeral=True)
            rows = await self.bot.db.tx_list(i.guild.id, i.user.id)
            lines = [f"`{'+' if r['delta'] > 0 else ''}{r['delta']}` — {r['reason'] or '—'} (<t:{int(r['ts'])}:R>)" for r in rows]
            await i.response.send_message(
                embed=cards.card("Последние транзакции", "\n".join(lines) or "Пока пусто."), ephemeral=True)
        elif cid.startswith("shop:"):
            await self.buy(i, cid.split(":")[1])

    async def buy(self, i, key):
        item = settings.SHOP.get(key)
        if item is None:
            return
        db = self.bot.db
        if not await db.take(i.guild.id, i.user.id, item["price"], f"Магазин: {item['title']}"):
            return await i.response.send_message(
                embed=cards.card("Магазин", "Не хватает Коготков.", colour=cards.RED), ephemeral=True)
        until = await db.add_boost(i.guild.id, i.user.id, key, item["mult"], item["seconds"])
        await i.response.send_message(embed=cards.card(
            "Покупка совершена",
            fields=[("Предмет:", cards.box(item["title"]), True), ("Цена:", cards.box(services.num(item["price"])), True),
                    ("Действует до:", f"<t:{int(until)}:R>")],
            thumb=i.user.display_avatar.url, colour=cards.GREEN), ephemeral=True)

    @app_commands.command(name="balance", description="Баланс Коготков")
    @app_commands.describe(member="Участник (необязательно)")
    async def balance(self, i: discord.Interaction, member: discord.User | None = None):
        r = await services.resolve(self.bot, i, member)
        if r:
            await i.response.send_message(embed=await services.balance_embed(self.bot, *r),
                                          view=services.balance_view(r[1].id))

    @app_commands.command(name="daily", description="Ежедневная награда")
    async def daily(self, i: discord.Interaction):
        r = await services.resolve(self.bot, i)
        if r:
            await i.response.send_message(embed=await services.daily_embed(self.bot, *r))

    @app_commands.command(name="give", description="Передать Коготки")
    @app_commands.describe(member="Кому", amount="Сколько")
    async def give(self, i: discord.Interaction, member: discord.User, amount: app_commands.Range[int, 1, 1_000_000]):
        a = await services.resolve(self.bot, i)
        b = await services.resolve(self.bot, i, member) if a else None
        if a and b:
            await i.response.send_message(embed=await services.transfer(self.bot, a[0], a[1], b[1], amount))

    @app_commands.command(name="admin_give", description="Выдать или забрать Коготки (админы)")
    @app_commands.describe(member="Кому", amount="Сумма (минус — забрать)")
    @app_commands.guild_only()
    async def admin_give(self, i: discord.Interaction, member: discord.Member,
                         amount: app_commands.Range[int, -1_000_000, 1_000_000]):
        if not services.is_staff(i.user):
            return await i.response.send_message(
                embed=cards.card("Ошибка", "Команда для администрации.", colour=cards.RED), ephemeral=True)
        await self.bot.db.add_coins(i.guild.id, member.id, amount, f"Админ: {i.user.display_name}")
        await i.response.send_message(embed=cards.card(
            "Изменение баланса", member.mention,
            fields=[("Изменение:", cards.box(f"{amount:+}"))], thumb=member.display_avatar.url))
        await self.bot.notify(member, embed=cards.card("Администратор изменил твой баланс", f"{amount:+} {config.CUR_ICON}"))

    @app_commands.command(name="admin_level", description="Добавить или убрать уровни (админы)")
    @app_commands.describe(member="Кому", levels="Сколько уровней (минус — забрать)")
    @app_commands.guild_only()
    async def admin_level(self, i: discord.Interaction, member: discord.Member,
                          levels: app_commands.Range[int, -100, 100]):
        if not services.is_staff(i.user):
            return await i.response.send_message(
                embed=cards.card("Ошибка", "Команда для администрации.", colour=cards.RED), ephemeral=True)
        u = await self.bot.db.get(i.guild.id, member.id)
        old = progress(u["xp"])[0]
        new = max(0, old + levels)
        await self.bot.db.set_level(i.guild.id, member.id, new)
        await i.response.send_message(embed=cards.card(
            "Изменение уровня", member.mention,
            fields=[("Было:", cards.box(old), True), ("Стало:", cards.box(new), True)],
            thumb=member.display_avatar.url, colour=cards.GREEN))

    @app_commands.command(name="shop", description="Магазин бустов")
    async def shop(self, i: discord.Interaction):
        r = await services.resolve(self.bot, i)
        if not r:
            return
        guild, m = r
        u = await self.bot.db.get(guild.id, m.id)
        fields = [(f"{it['emoji']} {it['title']}", f"{it['desc']}\nЦена: {money(it['price'])}") for it in settings.SHOP.values()]
        fields.append(("Твой баланс:", cards.box(services.num(u["coins"]))))
        view = discord.ui.View(timeout=None)
        for key, it in settings.SHOP.items():
            view.add_item(discord.ui.Button(label=it["title"], emoji=it["emoji"], custom_id=f"shop:{key}"))
        await i.response.send_message(embed=cards.card("Магазин", fields=fields, thumb=m.display_avatar.url), view=view)

    @app_commands.command(name="work", description="Вылазка за Коготками (раз в 4 часа)")
    async def work(self, i: discord.Interaction):
        r = await services.resolve(self.bot, i)
        if not r:
            return
        guild, m = r
        key = f"work:{guild.id}:{m.id}"
        now = time.time()
        left = float(await self.bot.db.kv_get(key) or 0) + settings.WORK_COOLDOWN - now
        if left > 0:
            return await i.response.send_message(embed=cards.card(
                "Вылазка", f"⏳ Следующая вылазка через **{int(left // 3600)} ч {int(left % 3600 // 60)} мин**.",
                thumb=m.display_avatar.url), ephemeral=True)
        coin_mult, _ = await self.bot.mults(guild.id, m)
        reward = int(random.randint(*settings.WORK_RANGE) * coin_mult)
        await self.bot.db.add_coins(guild.id, m.id, reward, "Вылазка")
        await self.bot.db.kv_set(key, str(now))
        await i.response.send_message(embed=cards.card(
            "Вылазка", f"{m.mention}, {random.choice(settings.WORK_EVENTS)}",
            fields=[("Награда:", cards.box(f"+{services.num(reward)}"))], thumb=m.display_avatar.url,
            colour=cards.GREEN))

    @app_commands.command(name="gift", description="Подарить подарок участнику")
    @app_commands.describe(member="Кому", item="Подарок")
    @app_commands.choices(item=[app_commands.Choice(name=f"{e} {n} — {p}", value=k) for k, (e, n, p) in settings.GIFTS.items()])
    @app_commands.guild_only()
    async def gift(self, i: discord.Interaction, member: discord.Member, item: app_commands.Choice[str]):
        if member.bot or member.id == i.user.id:
            return await i.response.send_message(
                embed=cards.card("Подарок", "Нужен другой получатель.", colour=cards.RED), ephemeral=True)
        emoji, name, price = settings.GIFTS[item.value]
        if not await self.bot.db.take(i.guild.id, i.user.id, price, f"Подарок: {name} → {member.display_name}"):
            return await i.response.send_message(
                embed=cards.card("Подарок", "Не хватает Коготков.", colour=cards.RED), ephemeral=True)
        e = cards.card(f"{emoji} Подарок", f"{i.user.mention} дарит {member.mention}: **{name}**",
                       fields=[("Цена:", cards.box(services.num(price)))], thumb=member.display_avatar.url,
                       colour=discord.Colour.pink())
        await i.response.send_message(embed=e)
        await self.bot.notify(member, embed=e)

    @app_commands.command(name="lottery", description="Лотерея: купить билеты или посмотреть банк")
    @app_commands.describe(tickets="Сколько билетов купить (необязательно)")
    @app_commands.guild_only()
    async def lottery(self, i: discord.Interaction, tickets: app_commands.Range[int, 1, settings.LOTTERY_MAX] | None = None):
        db, g = self.bot.db, i.guild.id
        if tickets:
            have = await db.lottery_get(g, i.user.id)
            if have + tickets > settings.LOTTERY_MAX:
                return await i.response.send_message(embed=cards.card(
                    "Лотерея", f"Максимум {settings.LOTTERY_MAX} билетов на розыгрыш, у тебя уже {have}.", colour=cards.RED), ephemeral=True)
            if not await db.take(g, i.user.id, tickets * settings.LOTTERY_TICKET, "Лотерея: билеты"):
                return await i.response.send_message(
                    embed=cards.card("Лотерея", "Не хватает Коготков.", colour=cards.RED), ephemeral=True)
            await db.lottery_add(g, i.user.id, tickets)
        rows = await db.lottery_all(g)
        total = sum(r["tickets"] for r in rows)
        mine = await db.lottery_get(g, i.user.id)
        nxt = float(await db.kv_get(f"lottery_next:{g}") or time.time() + settings.LOTTERY_HOURS * 3600)
        await i.response.send_message(embed=cards.card(
            "Лотерея",
            f"Билет — {money(settings.LOTTERY_TICKET)}. Розыгрыш <t:{int(nxt)}:R>, победитель забирает банк минус {int(settings.LOTTERY_FEE * 100)}%.",
            fields=[("Банк:", cards.box(services.num(total * settings.LOTTERY_TICKET)), True),
                    ("Всего билетов:", cards.box(total), True),
                    ("Твои билеты:", cards.box(mine), True)],
            thumb=i.user.display_avatar.url))

    @tasks.loop(minutes=5)
    async def lottery_loop(self):
        db, now = self.bot.db, time.time()
        for g in self.bot.guilds:
            key = f"lottery_next:{g.id}"
            nxt = float(await db.kv_get(key) or 0)
            if nxt == 0:
                await db.kv_set(key, str(now + settings.LOTTERY_HOURS * 3600))
                continue
            if now < nxt:
                continue
            await db.kv_set(key, str(now + settings.LOTTERY_HOURS * 3600))
            rows = await db.lottery_all(g.id)
            if not rows:
                continue
            pot = sum(r["tickets"] for r in rows) * settings.LOTTERY_TICKET
            await db.lottery_clear(g.id)
            if len(rows) == 1:
                await db.add_coins(g.id, rows[0]["user_id"], pot, "Лотерея: возврат")
                m = g.get_member(rows[0]["user_id"])
                if m:
                    await self.bot.notify(m, embed=cards.card("Лотерея", "Ты был единственным участником, билеты возвращены."))
                continue
            winner = random.choices([r["user_id"] for r in rows], [r["tickets"] for r in rows])[0]
            prize = int(pot * (1 - settings.LOTTERY_FEE))
            await db.add_coins(g.id, winner, prize, "Лотерея: выигрыш")
            for r in rows:
                m = g.get_member(r["user_id"])
                if not m:
                    continue
                if r["user_id"] == winner:
                    e = cards.card("🎉 Лотерея", "Ты выиграл!", fields=[("Приз:", cards.box(services.num(prize)))], colour=cards.GREEN)
                else:
                    e = cards.card("Лотерея", f"Победил <@{winner}>, приз {money(prize)}. Повезёт в следующий раз!")
                await self.bot.notify(m, embed=e)

    @lottery_loop.before_loop
    async def _wait(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Economy(bot))
