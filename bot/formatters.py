from __future__ import annotations

import re
from typing import Any, Optional

# Лимит Telegram — 4096 символов ПО ВИДИМОМУ тексту (UTF-16): HTML-теги и
# анимированные эмодзи в него не входят. Держим запас под хвостовую строку.
MAX_MESSAGE_LENGTH = 4000

DIVIDER = "─" * 18

# Служебная колонка Google Forms — уходит в подзаголовок, а не в список полей
TIMESTAMP_HEADERS = ("отметка времени", "timestamp", "дата и время")

# id из официального кастом-эмодзи пака «Animated Emoji» (t.me/addemoji/AnimatedEmoji)
DEFAULT_EMOJI_IDS: dict[str, str] = {
    "✍️": "5172506385329422865",  # новый ответ
    "🔥": "5170202955713872686",  # пачка новых ответов
    "🎉": "5170162552956519052",  # форма подключена
    "👍": "5172639207193051720",  # доступ восстановлен
    "😱": "5168125810745279194",  # не получается прочитать таблицу
    "👋": "5170203290721321766",  # приветствие / форма удалена
    "🧐": "5170311133055156754",  # проверяю доступ
    "🤔": "5170151231422726790",  # не понял
    "👌": "5172415143044186737",  # отменено
    "👉": "5172769263097741912",  # пришли ссылку
    "😕": "5170462573602013949",  # не похоже на ссылку
    "🤷‍♂️": "5170222145627751076",  # список пуст
    "👇": "5172653165836763657",  # заголовок списка
    "🙌": "5174768316970959482",  # помощь
    "🤖": "5172522439917175584",  # что-то пошло не так
}

# Переопределения владельца (он может прислать боту свои анимированные эмодзи)
_EMOJI_IDS: dict[str, str] = {}

_TG_EMOJI_RE = re.compile(r'<tg-emoji emoji-id="\d+">(.*?)</tg-emoji>')


def set_emoji_ids(mapping: dict[str, str]) -> None:
    _EMOJI_IDS.clear()
    _EMOJI_IDS.update(mapping)


def _lookup(emoji: str) -> str | None:
    # Один и тот же эмодзи может приходить с variation selector и без
    for key in (emoji, emoji + "️", emoji.rstrip("️")):
        if key in _EMOJI_IDS:
            return _EMOJI_IDS[key]
    for key in (emoji, emoji + "️", emoji.rstrip("️")):
        if key in DEFAULT_EMOJI_IDS:
            return DEFAULT_EMOJI_IDS[key]
    return None


def marker(emoji: str) -> str:
    """Анимированная версия эмодзи (кастом-эмодзи Telegram) со статичным фолбэком.

    Анимация работает, пока у владельца бота есть Telegram Premium —
    на случай его пропажи есть strip_custom_emoji().
    """
    emoji_id = _lookup(emoji)
    if emoji_id:
        return f'<tg-emoji emoji-id="{emoji_id}">{emoji}</tg-emoji>'
    return emoji


def strip_custom_emoji(html: str) -> str:
    return _TG_EMOJI_RE.sub(r"\1", html)


def _tg_len(text: str) -> int:
    # Telegram считает длину в UTF-16 code units (эмодзи = 2), а не в символах
    return len(text.encode("utf-16-le")) // 2


def _truncate_tg(text: str, limit: int) -> str:
    # Обрезаем по видимой (UTF-16) длине, оставляя место под многоточие
    if _tg_len(text) <= limit:
        return text
    cut = text[: limit - 1]
    while cut and _tg_len(cut) > limit - 1:
        cut = cut[:-1]
    return cut + "…"


def format_new_response(
    title: str,
    headers: list[str],
    row: list[Any],
    row_number: int,
    sheet_name: Optional[str] = None,
    hidden_labels: Optional[set] = None,
) -> str:
    hidden = hidden_labels or set()
    timestamp: Optional[str] = None
    fields: list[tuple[str, str]] = []
    for index, value in enumerate(row):
        text = str(value).strip()
        if not text:
            continue
        if index < len(headers) and str(headers[index]).strip():
            label = str(headers[index]).strip()
        else:
            label = f"Поле {index + 1}"
        if index == 0 and label.lower() in TIMESTAMP_HEADERS:
            timestamp = text
            continue
        if label in hidden:
            continue
        fields.append((label, text))  # без обрезки — режем позже и только по месту

    # Подзаголовок: plain-версия для подсчёта длины, html — для вывода
    plain_sub, html_sub = [], []
    if timestamp:
        plain_sub.append(timestamp)
        html_sub.append(escape_html(timestamp))
    plain_sub.append(f"строка {row_number}")
    html_sub.append(f"строка {row_number}")
    if sheet_name:
        plain_sub.append(f"лист «{sheet_name}»")
        html_sub.append(f"лист «{escape_html(sheet_name)}»")

    header = "\n".join(
        [
            f"{marker('✍️')} <b>{escape_html(title)}</b>",
            f"<i>{' · '.join(html_sub)}</i>",
            DIVIDER,
        ]
    )

    # Считаем по ВИДИМОМУ тексту (теги/эмодзи в лимит не входят): маркер + пробел
    # + название, перевод строки, подзаголовок, перевод строки, разделитель
    used = (
        _tg_len("✍️ " + title)
        + 1
        + _tg_len(" · ".join(plain_sub))
        + 1
        + _tg_len(DIVIDER)
    )

    # Вопрос жирным на своей строке, ответ под ним, между парами пустая строка.
    # Показываем поля целиком; обрезаем только то, что не влезает в лимит.
    blocks: list[str] = []
    shown = 0
    for label, value in fields:
        overhead = 2 + _tg_len(label) + 1  # пустая строка-разделитель + label + \n
        room = MAX_MESSAGE_LENGTH - used - overhead
        if room < 40:
            break  # места даже под осмысленный кусок значения нет
        full = _tg_len(value) <= room
        shown_value = value if full else _truncate_tg(value, room)
        blocks.append(f"<b>{escape_html(label)}</b>\n{escape_html(shown_value)}")
        used += overhead + _tg_len(shown_value)
        shown += 1
        if not full:
            break  # значение обрезано — место кончилось

    if shown < len(fields):
        blocks.append(f"<i>…и ещё {len(fields) - shown} полей — смотри в таблице</i>")

    if not blocks:
        return header
    return header + "\n\n" + "\n\n".join(blocks)


def truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
