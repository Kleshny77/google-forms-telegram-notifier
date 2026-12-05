from __future__ import annotations

from bot.formatters import (
    escape_html,
    format_new_response,
    marker,
    set_emoji_ids,
    strip_custom_emoji,
    truncate,
)


def setup_function(_func):
    set_emoji_ids({})


def test_timestamp_goes_to_subheader():
    msg = format_new_response(
        "Форма",
        ["Отметка времени", "Кто ты?"],
        ["11.06.2026 1:27:24", "Егор"],
        12,
    )
    assert "11.06.2026 1:27:24 · строка 12" in msg
    body = msg.split("\n\n", 1)[1]
    assert "Отметка времени" not in body
    assert "<b>Кто ты?</b>\nЕгор" in body


def test_hidden_labels_excluded():
    msg = format_new_response(
        "Форма",
        ["Отметка времени", "Кто ты?", "Телефон"],
        ["11.06", "Егор", "+7999"],
        2,
        hidden_labels={"Телефон"},
    )
    assert "Телефон" not in msg
    assert "+7999" not in msg
    assert "Кто ты?" in msg
    assert "…и ещё" not in msg


def _visible(msg: str) -> str:
    import re

    from bot.formatters import strip_custom_emoji

    text = re.sub(r"<[^>]+>", "", strip_custom_emoji(msg))
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def test_html_escaped_and_full_value_shown():
    # Поле в 500 символов больше не режется на 400 — места навалом
    msg = format_new_response("T <b>", ["В<опрос"], ["x" * 500], 2)
    assert "T &lt;b&gt;" in msg
    assert "В&lt;опрос" in msg
    assert "x" * 500 in msg
    assert "…и ещё" not in msg


def test_packs_many_fields_up_to_limit():
    from bot.formatters import _tg_len

    msg = format_new_response("t", [f"q{i}" for i in range(80)], ["y" * 300] * 80, 3)
    assert "…и ещё" in msg              # часть полей не влезла
    assert msg.count("y" * 300) >= 10   # но набили сильно больше прежних ~400
    assert _tg_len(_visible(msg)) <= 4096
    for line in msg.split("\n"):
        assert line.count("<b>") == line.count("</b>")


def test_single_huge_field_truncated():
    from bot.formatters import _tg_len

    msg = format_new_response("t", ["Эссе"], ["z" * 9000], 2)
    assert "…" in msg
    assert _tg_len(_visible(msg)) <= 4096
    # показали как можно больше: не жалкие 400, а тысячи символов
    assert msg.count("z") >= 3000


def test_marker_default_override_and_strip():
    animated = marker("✍️")
    assert animated.startswith("<tg-emoji emoji-id=")
    assert strip_custom_emoji(animated) == "✍️"

    set_emoji_ids({"✍️": "42"})
    assert 'emoji-id="42"' in marker("✍️")

    set_emoji_ids({})
    assert marker("📋") == "📋"  # нет анимированной версии


def test_truncate_and_escape():
    assert truncate("абв", 3) == "абв"
    assert truncate("абвг", 3) == "аб…"
    assert escape_html("<&>") == "&lt;&amp;&gt;"
