from __future__ import annotations

import asyncio
import logging
from typing import Optional

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from bot.database import Database, MonitoredSheet
from bot.formatters import escape_html, marker, strip_custom_emoji, truncate
from bot.keyboards import MODE_WAITING_RENAME
from bot.quiet import parse_quiet_hours, quiet_key
from bot.config import QUIET_HOURS
from bot.sheets import SheetsClient

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 80
MAX_BUTTON_LABEL = 32


def _anchor(items: list[MonitoredSheet]) -> MonitoredSheet:
    return min(items, key=lambda item: item.id)


def _form_rows(db: Database, item: MonitoredSheet) -> list[MonitoredSheet]:
    return [
        row
        for row in db.list_by_spreadsheet(item.spreadsheet_id)
        if row.chat_id == item.chat_id
    ]


async def _edit(query, text: str, keyboard: InlineKeyboardMarkup) -> None:
    """edit_message_text с откатом на статичные эмодзи и подавлением
    BadRequest «Message is not modified» при повторном клике."""
    try:
        await query.edit_message_text(
            text, parse_mode="HTML", reply_markup=keyboard
        )
    except BadRequest as exc:
        if "is not modified" in str(exc):
            return
        stripped = strip_custom_emoji(text)
        if stripped == text:
            raise
        await query.edit_message_text(
            stripped, parse_mode="HTML", reply_markup=keyboard
        )
    except Exception:
        stripped = strip_custom_emoji(text)
        if stripped == text:
            raise
        await query.edit_message_text(
            stripped, parse_mode="HTML", reply_markup=keyboard
        )


def _render_root(db: Database, chat_id: int) -> tuple:
    items = db.list_sheets(chat_id)
    if not items:
        return (
            f"{marker('🤷‍♂️')} Пока нечего настраивать — сначала добавь форму.",
            InlineKeyboardMarkup([]),
        )

    quiet_on = db.get_setting(quiet_key(chat_id)) == "1"
    hours = parse_quiet_hours(QUIET_HOURS)
    hours_note = (
        f"с {hours[0]:02d}:00 до {hours[1]:02d}:00" if hours else "диапазон не настроен"
    )
    text = (
        f"{marker('👇')} <b>Настройки</b>\n\n"
        f"Выбери форму. Тихие часы действуют на всё: {hours_note} по Москве "
        "уведомления приходят без звука."
    )

    keyboard = []
    seen: dict[str, MonitoredSheet] = {}
    for item in items:
        if item.spreadsheet_id not in seen:
            seen[item.spreadsheet_id] = item
    for spreadsheet_id, item in seen.items():
        rows = [i for i in items if i.spreadsheet_id == spreadsheet_id]
        anchor = _anchor(rows)
        prefix = "⏸ " if all(i.paused for i in rows) else ""
        keyboard.append(
            [
                InlineKeyboardButton(
                    f"{prefix}{truncate(item.title, MAX_BUTTON_LABEL)}",
                    callback_data=f"st:o:{anchor.id}",
                )
            ]
        )
    keyboard.append(
        [
            InlineKeyboardButton(
                f"🌙 Тихие часы: {'вкл' if quiet_on else 'выкл'}",
                callback_data="st:q",
            )
        ]
    )
    return text, InlineKeyboardMarkup(keyboard)


def _render_form_menu(
    db: Database, item: MonitoredSheet, note: str = "", allow_rename: bool = True
) -> tuple:
    rows = _form_rows(db, item)
    paused = all(row.paused for row in rows) if rows else False
    hidden_count = len(db.hidden_fields(item.spreadsheet_id, item.chat_id))

    lines = [
        f"{marker('👇')} <b>{escape_html(item.title)}</b>",
        f"Мониторинг: {'на паузе' if paused else 'активен'}",
        f"Листов: {len(rows)}"
        + (f" · Скрыто полей: {hidden_count}" if hidden_count else ""),
    ]
    if note:
        lines.extend(["", note])

    anchor = _anchor(rows) if rows else item
    buttons = [
        [
            InlineKeyboardButton(
                "▶️ Возобновить" if paused else "⏸ Пауза",
                callback_data=f"st:p:{anchor.id}",
            )
        ],
        [InlineKeyboardButton("👁 Поля уведомлений", callback_data=f"st:f:{anchor.id}")],
    ]
    if allow_rename:
        # Переименование требует ввода текста — в группе бот его не увидит
        # из-за privacy mode, поэтому кнопку показываем только в личке
        buttons.append(
            [InlineKeyboardButton("✏️ Переименовать", callback_data=f"st:r:{anchor.id}")]
        )
    buttons.append([InlineKeyboardButton("← Назад", callback_data="st:root")])
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


def _render_sheet_picker(db: Database, item: MonitoredSheet) -> tuple:
    rows = _form_rows(db, item)
    text = (
        f"{marker('👇')} <b>{escape_html(item.title)}</b>\n\n"
        "В таблице несколько листов — выбери, какой настроить."
    )
    keyboard = [
        [
            InlineKeyboardButton(
                truncate(row.sheet_name, MAX_BUTTON_LABEL),
                callback_data=f"st:fs:{row.id}",
            )
        ]
        for row in rows
    ]
    anchor = _anchor(rows) if rows else item
    keyboard.append(
        [InlineKeyboardButton("← Назад", callback_data=f"st:o:{anchor.id}")]
    )
    return text, InlineKeyboardMarkup(keyboard)


def _render_fields(
    db: Database, item: MonitoredSheet, headers: list[str]
) -> tuple:
    hidden = db.hidden_fields(item.spreadsheet_id, item.chat_id)
    text = (
        f"{marker('👇')} <b>{escape_html(item.title)}</b> — поля уведомлений\n\n"
        "Нажми на поле, чтобы скрыть его или вернуть."
    )
    if not headers:
        text = (
            f"{marker('🤷‍♂️')} <b>{escape_html(item.title)}</b>\n\n"
            "На листе пока нет заголовков — нечего настраивать."
        )

    keyboard = []
    for index, header in enumerate(headers):
        label = header.strip() or f"Поле {index + 1}"
        mark = "✗" if label in hidden else "✓"
        keyboard.append(
            [
                InlineKeyboardButton(
                    f"{mark} {truncate(label, MAX_BUTTON_LABEL)}",
                    callback_data=f"st:t:{item.id}:{index}",
                )
            ]
        )
    anchor = _anchor(_form_rows(db, item) or [item])
    keyboard.append(
        [InlineKeyboardButton("← Назад", callback_data=f"st:o:{anchor.id}")]
    )
    return text, InlineKeyboardMarkup(keyboard)


async def _fetch_headers(
    context: ContextTypes.DEFAULT_TYPE, item: MonitoredSheet
) -> list[str]:
    sheets: SheetsClient = context.bot_data["sheets"]
    header_rows = await asyncio.to_thread(
        sheets.get_rows, item.spreadsheet_id, item.sheet_name, 1, 1
    )
    headers = [str(cell) for cell in header_rows[0]] if header_rows else []
    context.user_data.setdefault("st_headers", {})[item.id] = headers
    return headers


async def settings_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers import authorize, _reply_html_safe, menu

    if not await authorize(update, context):
        return
    context.user_data.pop("mode", None)
    db: Database = context.bot_data["db"]
    text, keyboard = _render_root(db, update.effective_chat.id)
    if not keyboard.inline_keyboard:
        await _reply_html_safe(update.message, text, reply_markup=menu(update))
        return
    await _reply_html_safe(update.message, text, reply_markup=keyboard)


async def settings_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from bot.handlers import authorize, is_group

    if not await authorize(update, context):
        return

    query = update.callback_query
    await query.answer()
    db: Database = context.bot_data["db"]
    chat_id = update.effective_chat.id
    group = is_group(update)
    parts = (query.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""

    if action == "root":
        text, keyboard = _render_root(db, chat_id)
        await _edit(query, text, keyboard)
        return

    if action == "q":
        key = quiet_key(chat_id)
        quiet_on = db.get_setting(key) == "1"
        db.set_setting(key, "0" if quiet_on else "1")
        text, keyboard = _render_root(db, chat_id)
        await _edit(query, text, keyboard)
        return

    item = _resolve_item(db, parts, chat_id)
    if item is None:
        await _edit(
            query,
            "Форма не найдена — открой настройки заново.",
            InlineKeyboardMarkup([]),
        )
        return

    if action == "o":
        text, keyboard = _render_form_menu(db, item, allow_rename=not group)
        await _edit(query, text, keyboard)
        return

    if action == "p":
        await _toggle_pause(query, context, db, item, group)
        return

    if action == "r":
        if group:
            return
        context.user_data["mode"] = MODE_WAITING_RENAME
        context.user_data["rename_id"] = item.id
        await query.message.reply_html(
            f"{marker('👉')} Пришли новое название формы (или /cancel).",
            reply_markup=ReplyKeyboardRemove(),
        )
        return

    if action == "f":
        rows = _form_rows(db, item)
        if len(rows) > 1:
            text, keyboard = _render_sheet_picker(db, item)
            await _edit(query, text, keyboard)
            return
        target = rows[0] if rows else item
        headers = await _fetch_headers(context, target)
        text, keyboard = _render_fields(db, target, headers)
        await _edit(query, text, keyboard)
        return

    if action == "fs":
        headers = await _fetch_headers(context, item)
        text, keyboard = _render_fields(db, item, headers)
        await _edit(query, text, keyboard)
        return

    if action == "t":
        await _toggle_field(query, context, db, item, parts)
        return


def _resolve_item(
    db: Database, parts: list, chat_id: int
) -> Optional[MonitoredSheet]:
    if len(parts) < 3:
        return None
    try:
        row_id = int(parts[2])
    except ValueError:
        return None
    item = db.get_sheet_by_id(row_id)
    if item is None or item.chat_id != chat_id:
        return None
    return item


async def _toggle_pause(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    item: MonitoredSheet,
    group: bool = False,
) -> None:
    rows = _form_rows(db, item)
    paused = all(row.paused for row in rows) if rows else False

    if not paused:
        db.set_paused(item.spreadsheet_id, item.chat_id, True)
        note = "Уведомления выключены, ответы продолжают копиться в таблице."
        text, keyboard = _render_form_menu(db, item, note, allow_rename=not group)
        await _edit(query, text, keyboard)
        return

    # Возобновление: счётчики выставляются в текущие значения, чтобы
    # накопившийся бэклог не хлынул построчно
    db.set_paused(item.spreadsheet_id, item.chat_id, False)
    sheets: SheetsClient = context.bot_data["sheets"]
    try:
        counts = await asyncio.to_thread(
            sheets.get_filled_row_counts,
            item.spreadsheet_id,
            [row.sheet_name for row in rows],
        )
        missed = 0
        for row in rows:
            current = counts.get(row.sheet_name, row.last_row_count)
            missed += max(0, current - row.last_row_count)
            db.update_row_count(row.id, current)
        note = (
            f"За время паузы: +{missed} ответов."
            if missed
            else "Новых ответов за время паузы не было."
        )
    except Exception:
        logger.exception("Failed to refresh counts on resume")
        note = (
            "Не получилось свериться с таблицей — "
            "накопившееся придёт со следующей проверкой."
        )
    text, keyboard = _render_form_menu(db, item, note, allow_rename=not group)
    await _edit(query, text, keyboard)


async def _toggle_field(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    db: Database,
    item: MonitoredSheet,
    parts: list,
) -> None:
    if len(parts) < 4:
        return
    try:
        index = int(parts[3])
    except ValueError:
        return

    headers = context.user_data.get("st_headers", {}).get(item.id)
    if headers is None:
        # Кэш потерян (рестарт бота) — перечитываем заголовки
        headers = await _fetch_headers(context, item)
    if index >= len(headers):
        return

    label = str(headers[index]).strip() or f"Поле {index + 1}"
    db.toggle_hidden_field(item.spreadsheet_id, item.chat_id, label)
    text, keyboard = _render_fields(db, item, headers)
    await _edit(query, text, keyboard)


async def process_rename(
    update: Update, context: ContextTypes.DEFAULT_TYPE, text: str
) -> None:
    from bot.handlers import _reply_html_safe

    db: Database = context.bot_data["db"]
    title = text.strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        await _reply_html_safe(
            update.message,
            f"{marker('🤔')} Нужно название до {MAX_TITLE_LENGTH} символов. "
            "Попробуй ещё раз или /cancel.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return

    row_id = context.user_data.pop("rename_id", None)
    context.user_data.pop("mode", None)
    item = db.get_sheet_by_id(row_id) if row_id else None
    if item is None or item.chat_id != update.effective_chat.id:
        await _reply_html_safe(
            update.message,
            "Форма не найдена — открой настройки заново.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return

    db.rename_spreadsheet(item.spreadsheet_id, item.chat_id, title)
    await _reply_html_safe(
        update.message,
        f"{marker('👌')} Готово, теперь форма называется «{escape_html(title)}».",
        reply_markup=ReplyKeyboardRemove(),
    )
