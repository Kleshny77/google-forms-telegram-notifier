from __future__ import annotations

import asyncio

import bot.monitor as monitor
from bot.monitor import poll_sheets
from bot.quiet import quiet_key

from .conftest import FakeSheets, make_context


def _basic_rows():
    return {
        "Form Responses 1": [
            ["Отметка времени", "Кто ты?", "Телефон"],
            ["11.06 1:00", "Егор", "+7999"],
        ]
    }


def test_new_row_sends_message_and_advances_counter(db):
    db.add_sheet("ss", "Форма", 42, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    assert len(ctx.bot.sent) == 1
    chat_id, text, kwargs = ctx.bot.sent[0]
    assert chat_id == 42
    assert "Егор" in text and "Кто ты?" in text
    assert kwargs["reply_markup"].inline_keyboard[0][0].url.endswith("/ss/edit")
    assert db.list_all_sheets()[0].last_row_count == 2


def test_paused_form_is_silent(db):
    db.add_sheet("ss", "Форма", 42, sheet_name="Form Responses 1", last_row_count=1)
    db.set_paused("ss", 42, True)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    assert ctx.bot.sent == []
    assert db.list_all_sheets()[0].last_row_count == 1


def test_bulk_rows_collapse_to_summary(db):
    rows = {"S": [["h"]] + [[f"r{i}"] for i in range(30)]}
    db.add_sheet("ss", "Форма", 42, sheet_name="S", last_row_count=1)
    ctx = make_context(db, FakeSheets(rows))

    asyncio.run(poll_sheets(ctx))

    assert len(ctx.bot.sent) == 1
    assert "+30 новых ответов" in ctx.bot.sent[0][1]
    assert db.list_all_sheets()[0].last_row_count == 31


def test_quiet_hours_disable_notification(db, monkeypatch):
    db.set_setting(quiet_key(42), "1")
    monkeypatch.setattr(monitor, "is_quiet_now", lambda: True)
    db.add_sheet("ss", "Форма", 42, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    assert ctx.bot.sent[0][2]["disable_notification"] is True


def test_quiet_toggle_off_keeps_sound(db, monkeypatch):
    db.set_setting(quiet_key(42), "0")
    monkeypatch.setattr(monitor, "is_quiet_now", lambda: True)
    db.add_sheet("ss", "Форма", 42, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    assert ctx.bot.sent[0][2]["disable_notification"] is False


def test_quiet_is_per_chat(db, monkeypatch):
    # Тихо у владельца в личке, но не в группе — каждый чат сам по себе
    monkeypatch.setattr(monitor, "is_quiet_now", lambda: True)
    db.set_setting(quiet_key(42), "1")
    db.allow_chat(-100500, 42)
    db.add_sheet("ss", "Форма", 42, sheet_name="Form Responses 1", last_row_count=1)
    db.add_sheet("ss", "Форма", -100500, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    by_chat = {chat: kw["disable_notification"] for chat, _t, kw in ctx.bot.sent}
    assert by_chat[42] is True
    assert by_chat[-100500] is False


def test_inactive_group_gets_no_push(db):
    # Группа без /allow не опрашивается и не получает уведомлений
    db.add_sheet("ss", "Форма", -100777, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    assert ctx.bot.sent == []
    assert db.list_all_sheets()[0].last_row_count == 1


def test_allowed_group_gets_push(db):
    db.allow_chat(-100777, 42)
    db.add_sheet("ss", "Форма", -100777, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    assert len(ctx.bot.sent) == 1
    assert ctx.bot.sent[0][0] == -100777


def test_sync_failure_still_polls_known_sheets(db):
    # Метаданные (list_sheet_names) флапают, но значения читаются —
    # уведомление о новом ответе всё равно должно прийти
    class FlakyMeta(FakeSheets):
        def list_sheet_names(self, sid):
            raise RuntimeError('HttpError 500 "Internal error encountered."')

    db.add_sheet("ss", "Команда HR", 42, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FlakyMeta(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    assert len(ctx.bot.sent) == 1
    assert "Егор" in ctx.bot.sent[0][1]
    # и это НЕ алерт об ошибке
    assert "Не получается" not in ctx.bot.sent[0][1]


def test_heartbeat_job_beats(monkeypatch):
    # Пульс-джоба отмечает бота живым независимо от опроса
    import bot.health as health
    health._last_beat = 0.0
    asyncio.run(monitor.heartbeat(None))
    import time
    assert time.monotonic() - health._last_beat < 1.0


def test_hidden_field_not_in_message(db):
    db.toggle_hidden_field("ss", 42, "Телефон")
    db.add_sheet("ss", "Форма", 42, sheet_name="Form Responses 1", last_row_count=1)
    ctx = make_context(db, FakeSheets(_basic_rows()))

    asyncio.run(poll_sheets(ctx))

    text = ctx.bot.sent[0][1]
    assert "Телефон" not in text and "+7999" not in text
    assert "Кто ты?" in text
