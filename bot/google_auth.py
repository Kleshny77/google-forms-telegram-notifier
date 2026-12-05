from __future__ import annotations

from pathlib import Path
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from bot.config import GOOGLE_CLIENT_SECRETS_PATH, GOOGLE_TOKEN_PATH, SCOPES


def get_credentials() -> Credentials:
    creds: Optional[Credentials] = None

    if GOOGLE_TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(GOOGLE_TOKEN_PATH), SCOPES)

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save_token(creds)

    if creds and creds.valid:
        return creds

    raise RuntimeError(
        "Google не авторизован. Сначала выполни: python auth_google.py"
    )


def authorize_interactive() -> Credentials:
    if not GOOGLE_CLIENT_SECRETS_PATH.exists():
        raise FileNotFoundError(
            f"Не найден {GOOGLE_CLIENT_SECRETS_PATH}. "
            "Скачай OAuth client JSON из Google Cloud Console."
        )

    flow = InstalledAppFlow.from_client_secrets_file(
        str(GOOGLE_CLIENT_SECRETS_PATH),
        SCOPES,
    )
    creds = flow.run_local_server(port=0)
    _save_token(creds)
    return creds


def _save_token(creds: Credentials) -> None:
    GOOGLE_TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
