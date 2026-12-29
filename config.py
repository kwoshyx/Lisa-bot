import os
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
BOT_CHANNEL = os.getenv("BOT_CHANNEL") or "lisa-bot"
GUILD_ID = int(os.getenv("GUILD_ID") or 0)
DB_PATH = os.getenv("DB_PATH") or "lisa.db"

CUR = "Коготки"
CUR_ICON = "🐾"
DAILY_BASE = 100
DAILY_STREAK_BONUS = 20
DAILY_STREAK_MAX = 7
XP_MSG = (15, 25)
XP_COOLDOWN = 60
XP_VOICE_PER_MIN = 5
LEVEL_REWARD = 50
MAX_ROLES_PER_USER = 3
THIMBLES_MULT = 2.7
# (ключ, флаг = название роли, название страны)
REGIONS = [
    ("ua", "🇺🇦", "Украина"),
    ("ru", "🇷🇺", "Россия"),
    ("by", "🇧🇾", "Беларусь"),
    ("kz", "🇰🇿", "Казахстан"),
    ("eu", "🇪🇺", "Европа (ЕС)"),
]

# Роли ищутся по названию без эмодзи, знаков и регистра («👑✧ Королева лис» = «Королева лис»).
# Модераторы: пишут в канале ролей, видят канал верификации и могут нажимать его кнопки.
ROLE_ADMINS = ["Королева лис", "Хранитель карты", "Страж костра"]
# Роли ботов с правами админа: им явно разрешен доступ к каналу ролей.
BOT_ROLES = ["⟡ ꜰᴏx ᴄᴀᴍᴘ ⟡ 🍂", "carl-bot", "🤖✧ Лисий дух"]

# Канал выбора игровых ролей: писать могут только ROLE_ADMINS, смотреть и ставить реакции на готовое — все.
ROLE_CHANNEL = "🧭・выбери-роль"
ROLE_CATEGORY_ID = 1586749305304125613
# Игровые роли, которые уже есть на сервере (до 20 реакций). Эмодзи берётся из названия роли, иначе по смыслу.
GAME_ROLES = ["dota 2", "minecraft", "roblox", "apex", "cs", "phasmophobia", "valorant"]

# Верификация: роли уже есть на сервере, бот ищет их по ID и ничего не создаёт.
UNVERIFIED_ROLE_ID = 1587069355739582555
VERIFIED_ROLE_ID = 1587069412198846484
GENDER_ROLE_IDS = {"f": 1586757872308588605, "m": 1586757877723570278}
GENDER_TITLES = {"f": "♀️ Девушка", "m": "♂️ Парень"}
VERIFY_CHANNEL = "✅・верификация"
UNVERIFIED_KICK_DAYS = 7  # 0 = не кикать автоматически
ADMIN_CONTACT = "kwoshka"
WELCOME_DM = (
    "Привет! Добро пожаловать на сервер 🍂\n"
    "Чтобы получить доступ, нужно пройти верификацию. Напиши администраторам сервера "
    f"или в личные сообщения пользователю {ADMIN_CONTACT}. После проверки модератор откроет тебе доступ."
)


def money(n: int) -> str:
    return f"{n:,}".replace(",", " ") + f" {CUR_ICON}"
