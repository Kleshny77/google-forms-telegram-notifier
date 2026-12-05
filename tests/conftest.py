from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any

import pytest

os.environ.setdefault("DATABASE_PATH", "/tmp/forms_bot_unused.db")

from bot.database import Database  # noqa: E402


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.db")


class FakeBot:
    def __init__(self):
        self.sent: list[tuple[int, str, dict]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs: Any) -> None:
        self.sent.append((chat_id, text, kwargs))


class FakeSheets:
    """rows: dict имя_листа -> список строк (включая заголовок)."""

    def __init__(self, rows: dict):
        self.rows = rows

    def get_sheet_title(self, spreadsheet_id: str) -> str:
        return "Тестовая таблица"

    def list_sheet_names(self, spreadsheet_id: str) -> list:
        return list(self.rows)

    def get_filled_row_counts(self, spreadsheet_id: str, sheet_names: list) -> dict:
        return {name: len(self.rows[name]) for name in sheet_names if name in self.rows}

    def get_rows(self, spreadsheet_id: str, sheet_name: str, start: int, end: int) -> list:
        return self.rows[sheet_name][start - 1 : end]


def make_context(db: Database, sheets: FakeSheets) -> SimpleNamespace:
    return SimpleNamespace(
        bot=FakeBot(),
        bot_data={"db": db, "sheets": sheets},
        user_data={},
    )


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch):
    async def no_sleep(_seconds):
        return None

    import bot.monitor

    monkeypatch.setattr(bot.monitor.asyncio, "sleep", no_sleep)
