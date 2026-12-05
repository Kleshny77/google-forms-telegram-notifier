import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from bot.config import DATABASE_PATH


@dataclass
class MonitoredSheet:
    id: int
    spreadsheet_id: str
    sheet_name: str
    title: str
    last_row_count: int
    chat_id: int
    paused: bool = False


class Database:
    def __init__(self, path: Path = DATABASE_PATH) -> None:
        self.path = path
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS monitored_sheets (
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
                """
                CREATE TABLE IF NOT EXISTS custom_emoji (
                    emoji TEXT PRIMARY KEY,
                    emoji_id TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS hidden_fields (
                    spreadsheet_id TEXT NOT NULL,
                    chat_id INTEGER NOT NULL,
                    field_label TEXT NOT NULL,
                    PRIMARY KEY (spreadsheet_id, chat_id, field_label)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS allowed_chats (
                    chat_id INTEGER PRIMARY KEY,
                    added_by INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            # Миграция существующей базы: колонка paused появилась позже
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(monitored_sheets)")
            }
            if "paused" not in columns:
                conn.execute(
                    "ALTER TABLE monitored_sheets "
                    "ADD COLUMN paused INTEGER NOT NULL DEFAULT 0"
                )

    def set_custom_emoji(self, emoji: str, emoji_id: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO custom_emoji (emoji, emoji_id) VALUES (?, ?)
                ON CONFLICT(emoji) DO UPDATE SET emoji_id = excluded.emoji_id
                """,
                (emoji, emoji_id),
            )

    def get_custom_emoji(self) -> dict[str, str]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute("SELECT emoji, emoji_id FROM custom_emoji").fetchall()
        return {row["emoji"]: row["emoji_id"] for row in rows}

    def add_sheet(
        self,
        spreadsheet_id: str,
        title: str,
        chat_id: int,
        sheet_name: str = "Form Responses 1",
        last_row_count: int = 0,
    ) -> int:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                """
                INSERT INTO monitored_sheets
                    (spreadsheet_id, sheet_name, title, last_row_count, chat_id)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(spreadsheet_id, sheet_name, chat_id) DO UPDATE SET
                    last_row_count = excluded.last_row_count
                RETURNING id
                """,
                (spreadsheet_id, sheet_name, title, last_row_count, chat_id),
            )
            return int(cursor.fetchone()[0])

    def remove_sheet(self, sheet_id: int, chat_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "DELETE FROM monitored_sheets WHERE id = ? AND chat_id = ?",
                (sheet_id, chat_id),
            )
            return cursor.rowcount > 0

    def remove_spreadsheet(self, spreadsheet_id: str, chat_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "DELETE FROM monitored_sheets WHERE spreadsheet_id = ? AND chat_id = ?",
                (spreadsheet_id, chat_id),
            )
            return cursor.rowcount > 0

    def list_sheets(self, chat_id: int) -> list[MonitoredSheet]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM monitored_sheets WHERE chat_id = ? ORDER BY id",
                (chat_id,),
            ).fetchall()
        return [self._row_to_sheet(row) for row in rows]

    def list_all_sheets(self) -> list[MonitoredSheet]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM monitored_sheets ORDER BY id"
            ).fetchall()
        return [self._row_to_sheet(row) for row in rows]

    def list_by_spreadsheet(self, spreadsheet_id: str) -> list[MonitoredSheet]:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                "SELECT * FROM monitored_sheets WHERE spreadsheet_id = ? ORDER BY id",
                (spreadsheet_id,),
            ).fetchall()
        return [self._row_to_sheet(row) for row in rows]

    def remove_sheet_by_name(
        self, spreadsheet_id: str, sheet_name: str, chat_id: int
    ) -> bool:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                """
                DELETE FROM monitored_sheets
                WHERE spreadsheet_id = ? AND sheet_name = ? AND chat_id = ?
                """,
                (spreadsheet_id, sheet_name, chat_id),
            )
            return cursor.rowcount > 0

    def update_row_count(self, sheet_id: int, row_count: int) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE monitored_sheets SET last_row_count = ? WHERE id = ?",
                (row_count, sheet_id),
            )

    def get_sheet_by_id(self, sheet_id: int) -> Optional[MonitoredSheet]:
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM monitored_sheets WHERE id = ?", (sheet_id,)
            ).fetchone()
        return self._row_to_sheet(row) if row else None

    def set_paused(self, spreadsheet_id: str, chat_id: int, paused: bool) -> int:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                """
                UPDATE monitored_sheets SET paused = ?
                WHERE spreadsheet_id = ? AND chat_id = ?
                """,
                (int(paused), spreadsheet_id, chat_id),
            )
            return cursor.rowcount

    def rename_spreadsheet(self, spreadsheet_id: str, chat_id: int, title: str) -> int:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                """
                UPDATE monitored_sheets SET title = ?
                WHERE spreadsheet_id = ? AND chat_id = ?
                """,
                (title, spreadsheet_id, chat_id),
            )
            return cursor.rowcount

    def hidden_fields(self, spreadsheet_id: str, chat_id: int) -> set:
        with closing(self._connect()) as conn, conn:
            rows = conn.execute(
                """
                SELECT field_label FROM hidden_fields
                WHERE spreadsheet_id = ? AND chat_id = ?
                """,
                (spreadsheet_id, chat_id),
            ).fetchall()
        return {row["field_label"] for row in rows}

    def toggle_hidden_field(
        self, spreadsheet_id: str, chat_id: int, label: str
    ) -> bool:
        """Переключает скрытие поля; возвращает True, если поле теперь скрыто."""
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                """
                DELETE FROM hidden_fields
                WHERE spreadsheet_id = ? AND chat_id = ? AND field_label = ?
                """,
                (spreadsheet_id, chat_id, label),
            )
            if cursor.rowcount:
                return False
            conn.execute(
                """
                INSERT INTO hidden_fields (spreadsheet_id, chat_id, field_label)
                VALUES (?, ?, ?)
                """,
                (spreadsheet_id, chat_id, label),
            )
            return True

    def allow_chat(self, chat_id: int, added_by: int) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO allowed_chats (chat_id, added_by) VALUES (?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET added_by = excluded.added_by
                """,
                (chat_id, added_by),
            )

    def disallow_chat(self, chat_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "DELETE FROM allowed_chats WHERE chat_id = ?", (chat_id,)
            )
            return cursor.rowcount > 0

    def is_chat_allowed(self, chat_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT 1 FROM allowed_chats WHERE chat_id = ?", (chat_id,)
            ).fetchone()
        return row is not None

    def migrate_chat(self, old_id: int, new_id: int) -> None:
        """Переносит все привязки чата на новый id (группа -> супергруппа)."""
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "UPDATE OR IGNORE monitored_sheets SET chat_id = ? WHERE chat_id = ?",
                (new_id, old_id),
            )
            conn.execute(
                "UPDATE OR IGNORE hidden_fields SET chat_id = ? WHERE chat_id = ?",
                (new_id, old_id),
            )
            conn.execute(
                "UPDATE OR IGNORE allowed_chats SET chat_id = ? WHERE chat_id = ?",
                (new_id, old_id),
            )
            conn.execute(
                "UPDATE OR IGNORE settings SET key = ? WHERE key = ?",
                (f"quiet:{new_id}", f"quiet:{old_id}"),
            )

    def get_setting(self, key: str, default: str = "") -> str:
        with closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    @staticmethod
    def _row_to_sheet(row: sqlite3.Row) -> MonitoredSheet:
        return MonitoredSheet(
            id=row["id"],
            spreadsheet_id=row["spreadsheet_id"],
            sheet_name=row["sheet_name"],
            title=row["title"],
            last_row_count=row["last_row_count"],
            chat_id=row["chat_id"],
            paused=bool(row["paused"]),
        )
