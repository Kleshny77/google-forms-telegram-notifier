from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from bot.sheets import (
    MAX_ATTEMPTS,
    SheetsClient,
    _sheet_range,
    extract_spreadsheet_id,
    spreadsheet_url,
)


def _client_without_network():
    # Минуем __init__ (он требует token.json) — собираем объект вручную
    c = SheetsClient.__new__(SheetsClient)
    c._lock = threading.Lock()
    c._http = SimpleNamespace(connections={"google": object()})
    return c


class _Req:
    def __init__(self, fail_times: int, exc: Exception):
        self.fail_times = fail_times
        self.exc = exc
        self.calls = 0

    def execute(self):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise self.exc
        return {"ok": True}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr("bot.sheets.time.sleep", lambda *_: None)


def test_retries_transient_timeout_then_succeeds():
    c = _client_without_network()
    req = _Req(2, TimeoutError("The read operation timed out"))
    assert c._execute(req) == {"ok": True}
    assert req.calls == 3  # два таймаута + успех


def test_resets_connections_on_timeout():
    c = _client_without_network()
    req = _Req(1, TimeoutError("timed out"))
    c._execute(req)
    # Протухший keep-alive сокет сброшен перед повтором
    assert c._http.connections == {}


def test_gives_up_after_max_attempts():
    c = _client_without_network()
    req = _Req(MAX_ATTEMPTS + 1, ConnectionError("reset by peer"))
    with pytest.raises(ConnectionError):
        c._execute(req)
    assert req.calls == MAX_ATTEMPTS


def test_extract_and_range_helpers():
    assert extract_spreadsheet_id(
        "https://docs.google.com/spreadsheets/d/1AbC_d-xyz/edit"
    ) == "1AbC_d-xyz"
    assert extract_spreadsheet_id("привет") is None
    assert _sheet_range("O'Hara", "A:A") == "'O''Hara'!A:A"


def test_spreadsheet_url_has_edit_suffix():
    # /edit нужен, чтобы iOS открывал таблицу в приложении (universal link)
    assert spreadsheet_url("abc123") == "https://docs.google.com/spreadsheets/d/abc123/edit"
