from __future__ import annotations

from typing import Optional

from googleapiclient.errors import HttpError

from bot.database import Database
from bot.formatters import escape_html, marker
from bot.sheets import SheetsClient


class SheetRegistrationError(Exception):
    pass


def _access_error_text(exc: Exception) -> str:
    if isinstance(exc, HttpError):
        status = exc.resp.status
        if status == 403:
            return (
                "Нет доступа к таблице.\n"
                "Проверь, что она открыта твоему Google-аккаунту."
            )
        if status == 404:
            return "Таблица не найдена — проверь ссылку."
    detail = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
    return (
        f"Ошибка доступа к таблице: {detail}\n\n"
        "Проверь, что таблица доступна твоему Google-аккаунту."
    )


def register_spreadsheet(
    spreadsheet_id: str,
    chat_id: int,
    db: Database,
    sheets: SheetsClient,
    title: Optional[str] = None,
    explicit_sheet: Optional[str] = None,
) -> tuple[str, list[tuple[int, str, int]]]:
    try:
        spreadsheet_title = sheets.get_sheet_title(spreadsheet_id)
        available_sheets = sheets.list_sheet_names(spreadsheet_id)
    except Exception as exc:
        raise SheetRegistrationError(_access_error_text(exc)) from exc

    if explicit_sheet:
        if explicit_sheet not in available_sheets:
            raise SheetRegistrationError(
                f"Лист «{explicit_sheet}» не найден. "
                f"Доступные листы: {', '.join(available_sheets)}"
            )
        sheets_to_add = [explicit_sheet]
    else:
        sheets_to_add = available_sheets

    base_title = title or spreadsheet_title
    try:
        row_counts = sheets.get_filled_row_counts(spreadsheet_id, sheets_to_add)
    except Exception as exc:
        raise SheetRegistrationError(_access_error_text(exc)) from exc

    added: list[tuple[int, str, int]] = []
    for sheet_name in sheets_to_add:
        row_count = row_counts.get(sheet_name, 0)
        sheet_id = db.add_sheet(
            spreadsheet_id=spreadsheet_id,
            sheet_name=sheet_name,
            title=base_title,
            chat_id=chat_id,
            last_row_count=row_count,
        )
        added.append((sheet_id, sheet_name, row_count))

    return base_title, added


def format_added_message(
    base_title: str, added: list[tuple[int, str, int]], url: str
) -> str:
    count = len(added)
    sheets_word = "лист" if count == 1 else ("листа" if count in (2, 3, 4) else "листов")
    return (
        f'{marker("🎉")} Форма <b><a href="{url}">{escape_html(base_title)}</a></b> подключена.\n'
        f"Под наблюдением: {count} {sheets_word}."
    )
