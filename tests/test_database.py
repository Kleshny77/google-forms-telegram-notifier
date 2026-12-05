from __future__ import annotations

import sqlite3

from bot.database import Database


def test_migration_adds_paused_to_old_schema(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE monitored_sheets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            spreadsheet_id TEXT NOT NULL,
            sheet_name TEXT NOT NULL DEFAULT 'Form Responses 1',
            title TEXT NOT NULL,
            last_row_count INTEGER NOT NULL DEFAULT 0,
            chat_id INTEGER NOT NULL,
            UNIQUE(spreadsheet_id, sheet_name, chat_id)
        )
        """
    )
    conn.execute(
        "INSERT INTO monitored_sheets (spreadsheet_id, sheet_name, title, last_row_count, chat_id) "
        "VALUES ('ss', 'S1', 'Старая', 7, 42)"
    )
    conn.commit()
    conn.close()

    db = Database(path)
    items = db.list_all_sheets()
    assert len(items) == 1
    assert items[0].title == "Старая"
    assert items[0].last_row_count == 7
    assert items[0].paused is False

    # Повторная инициализация не падает и ничего не ломает
    Database(path)
    assert len(db.list_all_sheets()) == 1


def test_settings_get_set(db):
    assert db.get_setting("quiet_enabled", "0") == "0"
    db.set_setting("quiet_enabled", "1")
    assert db.get_setting("quiet_enabled") == "1"
    db.set_setting("quiet_enabled", "0")
    assert db.get_setting("quiet_enabled") == "0"


def test_toggle_hidden_field(db):
    assert db.toggle_hidden_field("ss", 42, "Телефон") is True
    assert db.hidden_fields("ss", 42) == {"Телефон"}
    assert db.toggle_hidden_field("ss", 42, "Телефон") is False
    assert db.hidden_fields("ss", 42) == set()
    # Чужой чат не видит чужих настроек
    db.toggle_hidden_field("ss", 42, "Имя")
    assert db.hidden_fields("ss", 99) == set()


def test_set_paused_scoped_to_chat(db):
    db.add_sheet("ss", "T", 42, sheet_name="A")
    db.add_sheet("ss", "T", 42, sheet_name="B")
    db.add_sheet("ss", "T", 99, sheet_name="A")

    assert db.set_paused("ss", 42, True) == 2
    items = {(i.chat_id, i.sheet_name): i.paused for i in db.list_by_spreadsheet("ss")}
    assert items[(42, "A")] and items[(42, "B")]
    assert not items[(99, "A")]


def test_rename_survives_upsert(db):
    sheet_id = db.add_sheet("ss", "Из Google", 42, sheet_name="A", last_row_count=3)
    db.rename_spreadsheet("ss", 42, "Моё имя")

    # Повторное добавление (или автосинк) не должно затирать кастомное имя
    db.add_sheet("ss", "Из Google", 42, sheet_name="A", last_row_count=5)
    item = db.get_sheet_by_id(sheet_id)
    assert item.title == "Моё имя"
    assert item.last_row_count == 5


def test_get_sheet_by_id_missing(db):
    assert db.get_sheet_by_id(12345) is None


def test_allowed_chats(db):
    assert db.is_chat_allowed(-100) is False
    db.allow_chat(-100, 777)
    assert db.is_chat_allowed(-100) is True
    assert db.disallow_chat(-100) is True
    assert db.is_chat_allowed(-100) is False
    assert db.disallow_chat(-100) is False


def test_migrate_chat_moves_everything(db):
    old, new = -100, -100500
    db.allow_chat(old, 777)
    db.add_sheet("ss", "Форма", old, sheet_name="A", last_row_count=3)
    db.toggle_hidden_field("ss", old, "Телефон")
    db.set_setting(f"quiet:{old}", "1")

    db.migrate_chat(old, new)

    assert db.is_chat_allowed(new) and not db.is_chat_allowed(old)
    rows = db.list_sheets(new)
    assert len(rows) == 1 and rows[0].chat_id == new
    assert db.list_sheets(old) == []
    assert db.hidden_fields("ss", new) == {"Телефон"}
    assert db.hidden_fields("ss", old) == set()
    assert db.get_setting(f"quiet:{new}") == "1"
