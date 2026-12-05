import asyncio
import logging
from collections import defaultdict

from telegram import LinkPreviewOptions
from telegram.ext import ContextTypes

from bot.config import TELEGRAM_OWNER_ID
from bot.database import Database, MonitoredSheet
from bot.formatters import (
    escape_html,
    format_new_response,
    marker,
    strip_custom_emoji,
)
from bot.health import beat
from bot.keyboards import sheet_link_keyboard
from bot.quiet import is_quiet_now, quiet_key
from bot.sheets import SheetsClient, spreadsheet_url
from bot.spreadsheet_sync import sync_spreadsheet_sheets

logger = logging.getLogger(__name__)

# После скольких неудачных опросов подряд предупредить владельца.
# Каждый опрос уже ретраит сетевые сбои, так что столько неудач подряд —
# это настоящая длительная пропажа доступа, а не сетевая рябь
FAIL_NOTIFY_THRESHOLD = 8
# Если новых строк больше — шлём одно сводное сообщение вместо спама
MAX_DETAILED_ROWS = 10

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)


def _chat_active(db: Database, chat_id: int) -> bool:
    """Личные чаты (положительный id) всегда активны; группы (отрицательный id) —
    только после активации владельцем через /allow."""
    if chat_id >= 0:
        return True
    return db.is_chat_allowed(chat_id)


def _chat_quiet(db: Database, chat_id: int, quiet_now: bool) -> bool:
    return quiet_now and db.get_setting(quiet_key(chat_id)) == "1"


async def poll_sheets(context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.bot_data["db"]
    sheets: SheetsClient = context.bot_data["sheets"]
    # На паузе или в неактивной группе не опрашиваем — экономим квоту API
    monitored = [
        item
        for item in db.list_all_sheets()
        if not item.paused and _chat_active(db, item.chat_id)
    ]
    quiet_now = is_quiet_now()

    by_spreadsheet: dict[str, list[MonitoredSheet]] = defaultdict(list)
    for item in monitored:
        by_spreadsheet[item.spreadsheet_id].append(item)

    fail_counts: dict[str, int] = context.bot_data.setdefault("poll_fail_counts", {})

    for spreadsheet_id, items in by_spreadsheet.items():
        chat_ids = {item.chat_id for item in items}
        title = items[0].title
        try:
            try:
                synced = await asyncio.to_thread(
                    sync_spreadsheet_sheets, db, sheets, spreadsheet_id, items
                )
            except Exception:
                # Метаданные таблицы иногда флапают на стороне Google (500/таймаут),
                # хотя значения читаются. Не роняем опрос — берём известные листы
                # из базы, автоподхват новых листов вернётся, когда метаданные оживут
                logger.warning(
                    "Sheet sync failed for %s, polling known sheets", spreadsheet_id
                )
                synced = items
            # отсеиваем паузу и неактивные группы
            active = [
                item
                for item in synced
                if not item.paused and _chat_active(db, item.chat_id)
            ]
            if active:
                sheet_names = [item.sheet_name for item in active]
                row_counts = await asyncio.to_thread(
                    sheets.get_filled_row_counts, spreadsheet_id, sheet_names
                )
                multi_sheet = len(set(sheet_names)) > 1
                for item in active:
                    current_count = row_counts.get(item.sheet_name, 0)
                    await _check_sheet(
                        context,
                        db,
                        sheets,
                        item,
                        current_count,
                        multi_sheet,
                        _chat_quiet(db, item.chat_id, quiet_now),
                    )

            if fail_counts.pop(spreadsheet_id, 0) >= FAIL_NOTIFY_THRESHOLD:
                await _notify_chats(
                    context,
                    chat_ids,
                    f"{marker('👍')} Доступ к таблице «{escape_html(title)}» восстановлен.",
                    db,
                    quiet_now,
                )
        except Exception as exc:
            failures = fail_counts.get(spreadsheet_id, 0) + 1
            fail_counts[spreadsheet_id] = failures
            logger.exception("Failed to poll spreadsheet %s", spreadsheet_id)
            if failures == FAIL_NOTIFY_THRESHOLD:
                error_text = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
                await _notify_chats(
                    context,
                    chat_ids,
                    f"{marker('😱')} Не получается прочитать таблицу «{escape_html(title)}» "
                    f"({failures} попыток подряд).\n"
                    f"Последняя ошибка: {escape_html(error_text)}\n\n"
                    "Проверь доступ Google-аккаунта к таблице.",
                    db,
                    quiet_now,
                )

        await asyncio.sleep(1)


async def heartbeat(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Пульс для сторожа. Пока жив event loop, эта джоба тикает каждые N секунд
    и отмечает бота живым — даже если опрос медленный (он в это время ждёт
    сетевые вызовы в отдельном потоке, loop свободен). Если loop мёртв (зомби),
    тики прекращаются и сторож перезапустит процесс."""
    beat()


async def _notify_chats(
    context: ContextTypes.DEFAULT_TYPE,
    chat_ids: set,
    text: str,
    db: Database,
    quiet_now: bool = False,
) -> None:
    for chat_id in chat_ids:
        try:
            await _send_html(
                context,
                chat_id,
                text,
                disable_notification=_chat_quiet(db, chat_id, quiet_now),
            )
        except Exception:
            logger.exception("Failed to notify chat %s", chat_id)


async def notify_restart(context: ContextTypes.DEFAULT_TYPE) -> None:
    if not TELEGRAM_OWNER_ID:
        return
    try:
        await _send_html(
            context,
            TELEGRAM_OWNER_ID,
            f"{marker('🤖')} Бот перезапущен, мониторинг работает.",
            disable_notification=True,
        )
    except Exception:
        logger.exception("Failed to send restart notice")


async def _send_html(
    context: ContextTypes.DEFAULT_TYPE, chat_id: int, text: str, **kwargs
) -> None:
    """Шлёт HTML-сообщение; если анимированные эмодзи недоступны
    (у владельца кончился Premium) — повторяет со статичными."""
    try:
        await context.bot.send_message(
            chat_id=chat_id, text=text, parse_mode="HTML", **kwargs
        )
    except Exception:
        stripped = strip_custom_emoji(text)
        if stripped == text:
            raise
        logger.warning("Custom emoji send failed, retrying with plain emoji")
        await context.bot.send_message(
            chat_id=chat_id, text=stripped, parse_mode="HTML", **kwargs
        )


async def _check_sheet(
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    sheets: SheetsClient,
    item: MonitoredSheet,
    current_count: int,
    multi_sheet: bool = False,
    quiet: bool = False,
) -> None:
    if current_count < item.last_row_count:
        # Строки удалили — просто запоминаем новый размер
        db.update_row_count(item.id, current_count)
        return

    if current_count <= item.last_row_count:
        return

    url = spreadsheet_url(item.spreadsheet_id)
    data_start = 2 if item.last_row_count < 1 else item.last_row_count + 1
    new_count = current_count - data_start + 1
    if new_count <= 0:
        # Появилась только строка заголовков
        db.update_row_count(item.id, current_count)
        return

    if new_count > MAX_DETAILED_ROWS:
        sheet_note = (
            f" — лист «{escape_html(item.sheet_name)}»" if multi_sheet else ""
        )
        summary = (
            f"{marker('🔥')} <b>{escape_html(item.title)}</b>{sheet_note}\n"
            f"+{new_count} новых ответов (строки {data_start}–{current_count})"
        )
        try:
            await _send_html(
                context,
                item.chat_id,
                summary,
                link_preview_options=NO_PREVIEW,
                reply_markup=sheet_link_keyboard(url),
                disable_notification=quiet,
            )
            db.update_row_count(item.id, current_count)
        except Exception:
            # Не двигаем счётчик — попробуем в следующий цикл
            logger.exception(
                "Failed to send summary for sheet id=%s", item.id
            )
        return

    headers = await asyncio.to_thread(_get_headers, sheets, item)
    hidden = db.hidden_fields(item.spreadsheet_id, item.chat_id)
    new_rows = await asyncio.to_thread(
        sheets.get_rows,
        item.spreadsheet_id,
        item.sheet_name,
        data_start,
        current_count,
    )

    for offset, row in enumerate(new_rows):
        row_number = data_start + offset
        message = format_new_response(
            item.title,
            headers,
            row,
            row_number,
            sheet_name=item.sheet_name if multi_sheet else None,
            hidden_labels=hidden,
        )
        sent = False
        try:
            await _send_html(
                context,
                item.chat_id,
                message,
                link_preview_options=NO_PREVIEW,
                reply_markup=sheet_link_keyboard(url),
                disable_notification=quiet,
            )
            sent = True
        except Exception:
            logger.exception(
                "Failed to send row %s for sheet id=%s, trying short notice",
                row_number,
                item.id,
            )
            try:
                await context.bot.send_message(
                    chat_id=item.chat_id,
                    text=(
                        f"Новый ответ: {item.title}\n"
                        f"Строка {row_number}\n\n"
                        "Не удалось отправить полный текст — открой таблицу."
                    ),
                    reply_markup=sheet_link_keyboard(url),
                    disable_notification=quiet,
                )
                sent = True
            except Exception:
                logger.exception(
                    "Failed to send fallback for row %s sheet id=%s",
                    row_number,
                    item.id,
                )

        if not sent:
            # Telegram недоступен — выходим, не двигая счётчик,
            # чтобы в следующий цикл дослать оставшееся
            return

        # Двигаем счётчик после каждой строки: при падении между отправками
        # не будет ни дублей, ни потерянных уведомлений
        db.update_row_count(item.id, row_number)

    db.update_row_count(item.id, current_count)


def _get_headers(sheets: SheetsClient, item: MonitoredSheet) -> list[str]:
    header_rows = sheets.get_rows(item.spreadsheet_id, item.sheet_name, 1, 1)
    if not header_rows:
        return []
    return [str(cell) for cell in header_rows[0]]
