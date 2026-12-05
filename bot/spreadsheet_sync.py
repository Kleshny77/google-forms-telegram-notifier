from __future__ import annotations

import logging
from collections import defaultdict

from bot.database import Database, MonitoredSheet
from bot.sheets import SheetsClient

logger = logging.getLogger(__name__)


def sync_spreadsheet_sheets(
    db: Database,
    sheets: SheetsClient,
    spreadsheet_id: str,
    items: list[MonitoredSheet],
) -> list[MonitoredSheet]:
    if not items:
        return []

    current_names = set(sheets.list_sheet_names(spreadsheet_id))

    # Одну таблицу могут отслеживать несколько чатов — синкаем каждый отдельно
    by_chat: dict[int, dict[str, MonitoredSheet]] = defaultdict(dict)
    for item in items:
        by_chat[item.chat_id][item.sheet_name] = item

    new_per_chat = {
        chat_id: sorted(current_names - set(known))
        for chat_id, known in by_chat.items()
    }
    names_to_count = sorted({name for names in new_per_chat.values() for name in names})
    counts = (
        sheets.get_filled_row_counts(spreadsheet_id, names_to_count)
        if names_to_count
        else {}
    )

    for chat_id, known in by_chat.items():
        base_title = next(iter(known.values())).title

        for stale_name in set(known) - current_names:
            db.remove_sheet_by_name(spreadsheet_id, stale_name, chat_id)
            logger.info(
                "Removed stale sheet %s from spreadsheet %s (chat %s)",
                stale_name,
                spreadsheet_id,
                chat_id,
            )

        for sheet_name in new_per_chat[chat_id]:
            db.add_sheet(
                spreadsheet_id=spreadsheet_id,
                sheet_name=sheet_name,
                title=base_title,
                chat_id=chat_id,
                last_row_count=counts.get(sheet_name, 0),
            )
            logger.info(
                "Auto-added sheet %s to spreadsheet %s (chat %s)",
                sheet_name,
                spreadsheet_id,
                chat_id,
            )

    return db.list_by_spreadsheet(spreadsheet_id)
