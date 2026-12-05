"""Одноразовая авторизация через личный Google-аккаунт."""

from bot.config import GOOGLE_TOKEN_PATH
from bot.google_auth import authorize_interactive


def main() -> None:
    creds = authorize_interactive()
    print("Готово! Google-аккаунт подключён.")
    print(f"Токен сохранён в {GOOGLE_TOKEN_PATH}")
    if creds.expiry:
        print(f"Токен действует до: {creds.expiry}")


if __name__ == "__main__":
    main()
