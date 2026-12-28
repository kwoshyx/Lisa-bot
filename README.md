# Lisa Bot

Discord-бот для дружеского сервера (Python, discord.py). Валюта — Коготки.

## Запуск
1. https://discord.com/developers/applications -> New Application -> Bot -> Reset Token.
2. В разделе Bot включите Privileged Intents: Server Members Intent и Message Content Intent.
3. Пригласите бота (OAuth2 -> URL Generator): scopes bot + applications.commands; права: Manage Roles, Manage Nicknames, Manage Channels, View Channels, Send Messages, Embed Links.
4. Роль бота в настройках сервера поднимите выше ролей, которыми он управляет.
5. Скопируйте .env.example в .env и впишите DISCORD_TOKEN.
6. pip install -r requirements.txt, затем python bot.py

Канал бота по умолчанию называется lisa-bot (создаётся автоматически, если его нет). Команды работают только в нём и в ЛС с ботом. Уведомления об уровнях, переводах и продажах ролей приходят только в ЛС.

Команды: /ping /stats /top /balance /daily /give /admin_give /coinflip /duel /thimbles /role_create /market /market_buy /role_price /role_remove /setup_anketa /setup_region /setup_roles. В ЛС также работают текстовые: ping, stats, balance, daily, top.

Настройки (награды, регионы, лимиты) — в config.py.
