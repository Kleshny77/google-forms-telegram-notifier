from telegram import InlineKeyboardButton, InlineKeyboardMarkup

# В кнопках reply-клавиатуры анимированные эмодзи невозможны — только статичные
BTN_ADD = "➕ Добавить форму"
BTN_LIST = "📋 Мои формы"
BTN_REMOVE = "🗑 Удалить форму"
BTN_SETTINGS = "⚙️ Настройки"
BTN_HELP = "❓ Помощь"
BTN_CANCEL = "❌ Отмена"

# Подписи из предыдущих версий: у пользователя может остаться старая клавиатура
LEGACY_LABELS = {
    "Добавить форму": BTN_ADD,
    "Мои формы": BTN_LIST,
    "Удалить форму": BTN_REMOVE,
    "Помощь": BTN_HELP,
    "Отмена": BTN_CANCEL,
}

MODE_WAITING_ADD_URL = "waiting_add_url"
MODE_WAITING_RENAME = "waiting_rename"


def sheet_link_keyboard(url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Открыть таблицу", url=url)]]
    )
