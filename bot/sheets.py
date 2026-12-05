from __future__ import annotations

import re
import threading
import time
from typing import Any, Optional

import google_auth_httplib2
import httplib2
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from bot.google_auth import get_credentials

# Статусы, при которых имеет смысл повторить запрос
RETRYABLE_STATUSES = {429, 500, 502, 503}

# Транзиентные сетевые ошибки: таймаут чтения, обрыв соединения, протухший
# keep-alive сокет. socket.timeout / ConnectionError / ssl.SSLError — подклассы
# OSError; httplib2 поверх кидает свой HttpLib2Error
TRANSIENT_NET_ERRORS = (OSError, httplib2.HttpLib2Error)

# Без таймаута httplib2 повисший сетевой вызов держит глобальный lock вечно
# и стопорит весь пул потоков — именно это однажды подвесило бота
HTTP_TIMEOUT = 30

MAX_ATTEMPTS = 4


def extract_spreadsheet_id(text: str) -> Optional[str]:
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", text)
    if match:
        return match.group(1)
    candidate = text.strip()
    # Реальные id таблиц длинные (~44 символа); короткие слова не считаем за id
    if len(candidate) >= 20 and re.fullmatch(r"[a-zA-Z0-9-_]+", candidate):
        return candidate
    return None


def spreadsheet_url(spreadsheet_id: str) -> str:
    # Суффикс /edit обязателен: приложение Google Sheets на iOS перехватывает
    # через universal links только путь /spreadsheets/d/*/edit, а голый
    # /spreadsheets/d/<id> открывается в браузере вместо приложения
    return f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"


def _sheet_range(sheet_name: str, cells: str) -> str:
    # Апостроф в имени листа экранируется удвоением: O'Hara -> 'O''Hara'
    return "'" + sheet_name.replace("'", "''") + "'!" + cells


class SheetsClient:
    def __init__(self) -> None:
        credentials = get_credentials()
        self._http = httplib2.Http(timeout=HTTP_TIMEOUT)
        authed_http = google_auth_httplib2.AuthorizedHttp(
            credentials, http=self._http
        )
        self.service = build("sheets", "v4", http=authed_http, cache_discovery=False)
        # googleapiclient/httplib2 не потокобезопасны — сериализуем запросы
        self._lock = threading.Lock()

    def _reset_connections(self) -> None:
        # Сбрасываем кэш keep-alive соединений: протухший сокет — частая
        # причина серии таймаутов подряд, новый запрос откроет свежее соединение
        try:
            self._http.connections.clear()
        except Exception:
            pass

    def _execute(self, request: Any) -> Any:
        for attempt in range(MAX_ATTEMPTS):
            last = attempt == MAX_ATTEMPTS - 1
            try:
                with self._lock:
                    return request.execute()
            except HttpError as exc:
                if exc.resp.status in RETRYABLE_STATUSES and not last:
                    time.sleep(min(5 * (attempt + 1), 15))
                    continue
                raise
            except TRANSIENT_NET_ERRORS:
                # Транзиентный сбой сети — сбрасываем соединение и пробуем снова
                with self._lock:
                    self._reset_connections()
                if last:
                    raise
                time.sleep(1 + attempt)

    def get_sheet_title(self, spreadsheet_id: str) -> str:
        meta = self._execute(
            self.service.spreadsheets()
            .get(spreadsheetId=spreadsheet_id, fields="properties.title")
        )
        return meta["properties"]["title"]

    def list_sheet_names(self, spreadsheet_id: str) -> list[str]:
        meta = self._execute(
            self.service.spreadsheets()
            .get(spreadsheetId=spreadsheet_id, fields="sheets.properties.title")
        )
        return [sheet["properties"]["title"] for sheet in meta.get("sheets", [])]

    def get_filled_row_counts(
        self, spreadsheet_id: str, sheet_names: list[str]
    ) -> dict[str, int]:
        if not sheet_names:
            return {}

        result = self._execute(
            self.service.spreadsheets()
            .values()
            .batchGet(
                spreadsheetId=spreadsheet_id,
                ranges=[_sheet_range(name, "A:A") for name in sheet_names],
                majorDimension="ROWS",
            )
        )

        counts: dict[str, int] = {}
        for sheet_name, value_range in zip(
            sheet_names, result.get("valueRanges", [])
        ):
            counts[sheet_name] = len(value_range.get("values", []))
        return counts

    def get_row_count(self, spreadsheet_id: str, sheet_name: str) -> int:
        result = self._execute(
            self.service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                range=_sheet_range(sheet_name, "A:A"),
                majorDimension="ROWS",
            )
        )
        values = result.get("values", [])
        return len(values)

    def get_rows(
        self, spreadsheet_id: str, sheet_name: str, start_row: int, end_row: int
    ) -> list[list[Any]]:
        if start_row > end_row:
            return []
        result = self._execute(
            self.service.spreadsheets()
            .values()
            .get(
                spreadsheetId=spreadsheet_id,
                # Диапазон по строкам целиком — без него ответы из колонок
                # дальше Z (форма с 26+ вопросами) терялись бы
                range=_sheet_range(sheet_name, f"{start_row}:{end_row}"),
            )
        )
        return result.get("values", [])
