from __future__ import annotations

import asyncio

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    MessageEntity,
    ReplyKeyboardRemove,
    Update,
)
from telegram.ext import ContextTypes

from bot.config import TELEGRAM_OWNER_ID
from bot.database import Database, MonitoredSheet
from bot.formatters import escape_html, marker, set_emoji_ids, strip_custom_emoji
from bot.keyboards import (
    BTN_ADD,
    BTN_CANCEL,
    BTN_HELP,
    BTN_LIST,
    BTN_REMOVE,
    BTN_SETTINGS,
    LEGACY_LABELS,
    MODE_WAITING_ADD_URL,
    MODE_WAITING_RENAME,
)
from bot.sheet_actions import (
    SheetRegistrationError,
    format_added_message,
    register_spreadsheet,
)
from bot.sheets import SheetsClient, extract_spreadsheet_id, spreadsheet_url

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)

# Эффект «конфетти» для сообщения об успешном подключении (только лички)
CONFETTI_EFFECT_ID = "5046509860389126442"


async def _reply_html_safe(message, text: str, **kwargs) -> None:
    """reply_html с откатом на статичные эмодзи, если кастомные недоступны
    (у владельца пропал Premium)."""
    try:
        await message.reply_html(text, **kwargs)
    except Exception:
        stripped = strip_custom_emoji(text)
        if stripped == text:
            raise
        await message.reply_html(stripped, **kwargs)


def _form_title(item: MonitoredSheet) -> str:
    suffix = f" — {item.sheet_name}"
    if item.title.endswith(suffix):
        return item.title[: -len(suffix)]
    return item.title


def is_owner(update: Update) -> bool:
    user = update.effective_user
    if not user:
        return False
    if TELEGRAM_OWNER_ID == 0:
        return True
    return user.id == TELEGRAM_OWNER_ID


def is_group(update: Update) -> bool:
    chat = update.effective_chat
    return bool(chat) and chat.type in (chat.GROUP, chat.SUPERGROUP)


def menu(update: Update):
    """Reply-клавиатур больше нет. Всегда шлём ReplyKeyboardRemove, чтобы убрать
    любую оставшуюся клавиатуру — и старое меню в личке, и залипшую «Отмену»,
    которая раньше могла появиться в группе."""
    return ReplyKeyboardRemove()


def _message_of(update: Update):
    return update.message or (
        update.callback_query.message if update.callback_query else None
    )


async def authorize(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Личка — только владелец. Группа — любой участник, но лишь после того,
    как владелец активировал её командой /allow (защита личного Google-доступа)."""
    chat = update.effective_chat
    if chat is None:
        return False

    if not is_group(update):
        if is_owner(update):
            return True
        message = _message_of(update)
        if message:
            await message.reply_text("Этот бот личный. Доступ только у владельца.")
        return False

    db: Database = context.bot_data["db"]
    if db.is_chat_allowed(chat.id):
        return True

    # Группа не активирована: владельцу подсказываем как включить,
    # остальным не отвечаем, чтобы не спамить чужой чат
    if is_owner(update):
        message = _message_of(update)
        if message:
            await message.reply_text(
                "Эта группа ещё не активирована. Выполни /allow, "
                "чтобы включить бота здесь для всех участников."
            )
    return False


def clear_mode(context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("mode", None)


async def allow_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Активировать бота в этой группе. Только владелец."""
    if not is_owner(update):
        return
    if not is_group(update):
        await update.message.reply_text("Команда работает только в группах.")
        return
    db: Database = context.bot_data["db"]
    db.allow_chat(update.effective_chat.id, update.effective_user.id)
    await update.message.reply_text(
        "Готово. Бот активирован в этой группе — теперь любой участник может "
        "подключать формы командой /add <ссылка> и получать уведомления сюда."
    )


async def disallow_chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Отключить бота в этой группе. Только владелец."""
    if not is_owner(update):
        return
    if not is_group(update):
        await update.message.reply_text("Команда работает только в группах.")
        return
    db: Database = context.bot_data["db"]
    db.disallow_chat(update.effective_chat.id)
    await update.message.reply_text(
        "Бот отключён в этой группе. Подписки сохранены, но новые уведомления "
        "приходить не будут, пока снова не выполнишь /allow."
    )


async def on_chat_migration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Группа повысилась до супергруппы — переносим подписки на новый chat_id,
    иначе они бы потерялись."""
    msg = update.message
    if not msg:
        return
    db: Database = context.bot_data["db"]
    if msg.migrate_to_chat_id is not None:
        db.migrate_chat(msg.chat.id, msg.migrate_to_chat_id)
    elif msg.migrate_from_chat_id is not None:
        db.migrate_chat(msg.migrate_from_chat_id, msg.chat.id)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await authorize(update, context):
        return

    clear_mode(context)
    db: Database = context.bot_data["db"]
    items = db.list_sheets(update.effective_chat.id)
    form_count = len({item.spreadsheet_id for item in items})
    group = is_group(update)

    lines = [
        f"{marker('👋')} Привет. Я присылаю сюда новые ответы Google-форм — "
        "сразу, как они появляются.",
        "",
    ]
    if form_count:
        forms_word = _plural(form_count, "форма", "формы", "форм")
        lines.append(f"Отслеживается: <b>{form_count} {forms_word}</b>")
    else:
        lines.append("Пока ничего не отслеживается.")
    if group:
        at = f"@{context.bot.username}" if context.bot.username else "@бот"
        lines.extend(
            [
                "",
                f"Управление через упоминание: <code>{at} add ссылка</code> — "
                f"подключить форму, ещё <code>{at} list</code>, "
                f"<code>{at} remove</code>, <code>{at} settings</code>.",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "Чтобы добавить форму, пришли ссылку на таблицу с ответами.",
            ]
        )
    if TELEGRAM_OWNER_ID == 0 and not group:
        user = update.effective_user
        lines.extend(
            [
                "",
                f"Внимание: бот сейчас открыт всем. Добавь в .env строку "
                f"<code>TELEGRAM_OWNER_ID={user.id}</code>, чтобы закрыть доступ.",
            ]
        )
    await _reply_html_safe(
        update.message, "\n".join(lines), reply_markup=menu(update)
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await authorize(update, context):
        return

    clear_mode(context)
    await _reply_html_safe(
        update.message,
        _help_text(is_group(update), context.bot.username),
        reply_markup=menu(update),
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Отменить текущее действие (например добавление формы)."""
    if not await authorize(update, context):
        return
    clear_mode(context)
    await _reply_html_safe(
        update.message, f"{marker('👌')} Отменено.", reply_markup=menu(update)
    )


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return few
    return many


def _help_text(group: bool = False, username: str = "") -> str:
    if group:
        at = f"@{username}" if username else "@бот"
        return (
            f"{marker('🙌')} <b>Как пользоваться</b>\n"
            "\n"
            f"Упомяни меня и команду:\n"
            f"<code>{at} add ссылка</code> — подключить Google-таблицу с ответами.\n"
            f"<code>{at} list</code> — список подключённых форм.\n"
            f"<code>{at} remove</code> — отключить форму.\n"
            f"<code>{at} settings</code> — пауза, скрытие полей, тихие часы.\n"
            "\n"
            "Уведомления приходят в этот чат. Любой участник может управлять "
            "подписками. Бот следит за всеми листами таблицы и подхватывает новые."
        )
    return (
        f"{marker('🙌')} <b>Как пользоваться</b>\n"
        "\n"
        "Пришли ссылку на Google-таблицу с ответами — подключу форму "
        "(можно в любой момент).\n"
        "/list — список подключённых форм, со ссылками.\n"
        "/remove — отключить форму.\n"
        "/settings — пауза, скрытие полей, тихие часы, переименование.\n"
        "/cancel — отменить добавление.\n"
        "\n"
        "Бот следит за всеми листами таблицы и сам подхватывает новые.\n"
        "Доступ — через твой Google-аккаунт, только чтение."
    )


def _mention_remainder(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> Optional[str]:
    """Текст после явного упоминания бота (@bot ...) — иначе None.
    Реплаи на сообщения бота НЕ считаем командой: люди часто отвечают на
    уведомления болтовнёй, и бот не должен на это триггериться."""
    msg = update.message
    if not msg:
        return None
    text = (msg.text or "").strip()
    username = context.bot.username or ""
    if username and text.lower().startswith("@" + username.lower()):
        return text[len("@") + len(username):].strip()
    return None


async def _route_mention(
    update: Update, context: ContextTypes.DEFAULT_TYPE, remainder: str
) -> None:
    """Роутинг команды, вызванной упоминанием: @bot add ссылка и т.п."""
    if not remainder:
        if not await authorize(update, context):
            return
        await _reply_html_safe(
            update.message, _help_text(is_group(update), context.bot.username),
            reply_markup=menu(update),
        )
        return

    if "/spreadsheets/d/" in remainder:
        if not await authorize(update, context):
            return
        await process_add_url(update, context, remainder)
        return

    parts = remainder.split(maxsplit=1)
    cmd = parts[0].lstrip("/").lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    # allow/disallow сами проверяют владельца — до авторизации чата
    if cmd in ("allow", "разрешить"):
        await allow_chat(update, context)
        return
    if cmd in ("disallow", "запретить"):
        await disallow_chat(update, context)
        return

    if not await authorize(update, context):
        return

    if cmd in ("add", "добавить"):
        if arg:
            await process_add_url(update, context, arg)
        else:
            await update.message.reply_text(
                f"Использование: @{context.bot.username} add <ссылка на таблицу>"
            )
    elif cmd in ("list", "список", "формы"):
        await send_list(update, context)
    elif cmd in ("remove", "удалить"):
        await send_remove_menu(update, context)
    elif cmd in ("settings", "настройки"):
        from bot.settings_menu import settings_entry

        await settings_entry(update, context)
    elif cmd in ("help", "помощь", "start"):
        await _reply_html_safe(
            update.message, _help_text(is_group(update), context.bot.username),
            reply_markup=menu(update),
        )
    else:
        await update.message.reply_text(
            "Не понял. Команды: add <ссылка>, list, remove, settings."
        )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    remainder = _mention_remainder(update, context)
    if remainder is not None:
        await _route_mention(update, context, remainder)
        return

    if is_group(update):
        # С выключенным privacy mode бот видит всю переписку группы, но
        # реагирует только на упоминание/реплай/команды — остальное игнорируем
        return

    if not await authorize(update, context):
        return

    if await _capture_custom_emoji(update, context):
        return

    text = (update.message.text or "").strip()
    text = LEGACY_LABELS.get(text, text)

    if text == BTN_CANCEL:
        clear_mode(context)
        await _reply_html_safe(
            update.message,
            f"{marker('👌')} Отменено.",
            reply_markup=menu(update),
        )
        return

    if text == BTN_ADD:
        context.user_data["mode"] = MODE_WAITING_ADD_URL
        await _reply_html_safe(
            update.message,
            f"{marker('👉')} Пришли ссылку на Google-таблицу с ответами формы "
            "(или /cancel, чтобы отменить).",
            reply_markup=menu(update),
        )
        return

    if text == BTN_LIST:
        clear_mode(context)
        await send_list(update, context)
        return

    if text == BTN_REMOVE:
        clear_mode(context)
        await send_remove_menu(update, context)
        return

    if text == BTN_SETTINGS:
        from bot.settings_menu import settings_entry

        clear_mode(context)
        await settings_entry(update, context)
        return

    if text == BTN_HELP:
        clear_mode(context)
        await update.message.reply_html(
            _help_text(is_group(update), context.bot.username),
            reply_markup=menu(update),
        )
        return

    if context.user_data.get("mode") == MODE_WAITING_RENAME:
        from bot.settings_menu import process_rename

        await process_rename(update, context, text)
        return

    if context.user_data.get("mode") == MODE_WAITING_ADD_URL:
        await process_add_url(update, context, text)
        return

    # Ссылку на таблицу принимаем и без нажатия «Добавить форму»
    if "/spreadsheets/d/" in text:
        await process_add_url(update, context, text)
        return

    await _reply_html_safe(
        update.message,
        f"{marker('🤔')} Не понял. Пришли ссылку на Google-таблицу или /help.",
        reply_markup=menu(update),
    )


async def _capture_custom_emoji(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    """Сообщение из одних анимированных эмодзи — запоминаем их id,
    чтобы использовать в уведомлениях вместо статичных."""
    if is_group(update):
        return False
    message = update.message
    entities = message.parse_entities([MessageEntity.CUSTOM_EMOJI])
    if not entities:
        return False

    rest = message.text or ""
    for emoji_text in entities.values():
        rest = rest.replace(emoji_text, "")
    if rest.strip():
        # Эмодзи внутри обычного текста — не настройка, обрабатываем как текст
        return False

    db: Database = context.bot_data["db"]
    saved = []
    for entity, emoji_text in entities.items():
        if entity.custom_emoji_id:
            db.set_custom_emoji(emoji_text, entity.custom_emoji_id)
            saved.append(emoji_text)
    if not saved:
        return False

    set_emoji_ids(db.get_custom_emoji())
    await _reply_html_safe(
        message,
        f"Запомнил: {' '.join(marker(e) for e in saved)}\n"
        "Теперь использую эти анимированные эмодзи в сообщениях.",
        reply_markup=menu(update),
    )
    return True


async def process_add_url(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    raw_text: str,
) -> None:
    spreadsheet_id = extract_spreadsheet_id(raw_text)
    if not spreadsheet_id:
        await _reply_html_safe(
            update.message,
            f"{marker('😕')} Не похоже на ссылку Google Sheets. "
            "Попробуй ещё раз или отправь /cancel.",
            reply_markup=menu(update),
        )
        return

    db: Database = context.bot_data["db"]
    sheets: SheetsClient = context.bot_data["sheets"]
    chat_id = update.effective_chat.id

    await _reply_html_safe(update.message, f"{marker('🧐')} Проверяю доступ к таблице…")
    try:
        # Запросы к Google идут в отдельном потоке, чтобы не блокировать бота
        base_title, added = await asyncio.to_thread(
            register_spreadsheet,
            spreadsheet_id=spreadsheet_id,
            chat_id=chat_id,
            db=db,
            sheets=sheets,
        )
    except SheetRegistrationError as exc:
        await update.message.reply_text(str(exc), reply_markup=menu(update))
        return

    clear_mode(context)
    added_text = format_added_message(base_title, added, spreadsheet_url(spreadsheet_id))
    effect = (
        CONFETTI_EFFECT_ID
        if update.effective_chat.type == update.effective_chat.PRIVATE
        else None
    )
    try:
        await update.message.reply_html(
            added_text,
            reply_markup=menu(update),
            link_preview_options=NO_PREVIEW,
            message_effect_id=effect,
        )
    except Exception:
        # Эффект или анимированные эмодзи могут быть недоступны —
        # подтверждение важнее красоты
        await update.message.reply_html(
            strip_custom_emoji(added_text),
            reply_markup=menu(update),
            link_preview_options=NO_PREVIEW,
        )


async def send_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.bot_data["db"]
    items = db.list_sheets(update.effective_chat.id)

    if not items:
        await _reply_html_safe(
            update.message,
            f"{marker('🤷‍♂️')} Пока ничего не отслеживается. "
            "Пришли ссылку на таблицу, чтобы добавить форму.",
            reply_markup=menu(update),
        )
        return

    lines = [f"{marker('👇')} <b>Формы</b>", ""]
    seen: set[str] = set()
    for item in items:
        if item.spreadsheet_id in seen:
            continue
        seen.add(item.spreadsheet_id)
        title = escape_html(_form_title(item))
        url = spreadsheet_url(item.spreadsheet_id)
        lines.append(f'{len(seen)}. <a href="{url}">{title}</a>')
    await update.message.reply_html(
        "\n".join(lines),
        reply_markup=menu(update),
        link_preview_options=NO_PREVIEW,
    )


async def send_remove_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    db: Database = context.bot_data["db"]
    items = db.list_sheets(update.effective_chat.id)

    if not items:
        await _reply_html_safe(
            update.message,
            f"{marker('🤷‍♂️')} Нечего удалять — список пуст.",
            reply_markup=menu(update),
        )
        return

    seen: set[str] = set()
    keyboard = []
    for item in items:
        if item.spreadsheet_id in seen:
            continue
        seen.add(item.spreadsheet_id)
        keyboard.append(
            [
                InlineKeyboardButton(
                    _form_title(item),
                    callback_data=f"remove:{item.spreadsheet_id}",
                )
            ]
        )
    await _reply_html_safe(
        update.message,
        f"{marker('👇')} Какую форму удалить?",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def remove_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await authorize(update, context):
        return

    query = update.callback_query
    await query.answer()

    if not query.data or not query.data.startswith("remove:"):
        return

    spreadsheet_id = query.data.split(":", 1)[1]
    db: Database = context.bot_data["db"]
    removed = db.remove_spreadsheet(spreadsheet_id, update.effective_chat.id)

    if removed:
        text = f"{marker('👋')} Форма удалена."
        try:
            await query.edit_message_text(text, parse_mode="HTML")
        except Exception:
            await query.edit_message_text(strip_custom_emoji(text), parse_mode="HTML")
    else:
        await query.edit_message_text("Форма не найдена.")


# --- команды оставлены как запасной вариант ---

async def add_sheet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await authorize(update, context):
        return

    if not context.args:
        if is_group(update):
            # В группе бот не видит обычные сообщения (privacy mode),
            # поэтому ссылку нужно дать сразу с упоминанием
            await update.message.reply_text(
                f"Использование: @{context.bot.username} add <ссылка на таблицу>"
            )
            return
        context.user_data["mode"] = MODE_WAITING_ADD_URL
        await update.message.reply_text(
            "Отправь ссылку на таблицу следующим сообщением (или /cancel).",
            reply_markup=menu(update),
        )
        return

    await process_add_url(update, context, " ".join(context.args))


async def list_sheets(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await authorize(update, context):
        return
    clear_mode(context)
    await send_list(update, context)


async def remove_sheet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await authorize(update, context):
        return
    clear_mode(context)
    await send_remove_menu(update, context)


async def show_sheets(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await authorize(update, context):
        return

    if not context.args:
        await update.message.reply_text("Использование: /sheets <ссылка или id>")
        return

    spreadsheet_id = extract_spreadsheet_id(context.args[0])
    if not spreadsheet_id:
        await update.message.reply_text("Не удалось распознать id таблицы.")
        return

    sheets: SheetsClient = context.bot_data["sheets"]
    try:
        title = await asyncio.to_thread(sheets.get_sheet_title, spreadsheet_id)
        names = await asyncio.to_thread(sheets.list_sheet_names, spreadsheet_id)
    except Exception as exc:
        detail = str(exc).strip().splitlines()[0][:200] if str(exc).strip() else type(exc).__name__
        await update.message.reply_text(f"Ошибка: {detail}")
        return

    await _reply_html_safe(
        update.message,
        f"{marker('👇')} <b>{escape_html(title)}</b>\n\nЛисты:\n"
        + "\n".join(f"• <code>{escape_html(name)}</code>" for name in names),
        reply_markup=menu(update),
    )
