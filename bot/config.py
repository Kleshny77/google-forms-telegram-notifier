import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_OWNER_ID = int(os.getenv("TELEGRAM_OWNER_ID", "0"))
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "")
GOOGLE_CLIENT_SECRETS_PATH = Path(
    os.getenv("GOOGLE_CLIENT_SECRETS_PATH", str(BASE_DIR / "client_secret.json"))
)
GOOGLE_TOKEN_PATH = Path(
    os.getenv("GOOGLE_TOKEN_PATH", str(BASE_DIR / "token.json"))
)
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "30"))
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(BASE_DIR / "bot_data.db")))

# Тихие часы: в этом диапазоне (по TZ_NAME) уведомления приходят без звука,
# если тоггл включён в настройках бота
QUIET_HOURS = os.getenv("QUIET_HOURS", "23-8")
TZ_NAME = os.getenv("TZ", "Europe/Moscow")

SCOPES = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
