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


def money(n: int) -> str:
    return f"{n:,}".replace(",", " ") + f" {CUR_ICON}"
