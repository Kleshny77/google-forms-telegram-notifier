from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import bot.handlers as h

BOT_ID, BOT_USER = 42, "googleSheetsPushBot"


class _Msg:
    def __init__(self, text, reply_to_bot=False):
        self.text = text
        self.reply_to_message = (
            SimpleNamespace(from_user=SimpleNamespace(id=BOT_ID)) if reply_to_bot else None
        )
        self.html = []
        self.texts = []

    async def reply_html(self, t, **k):
        self.html.append(t)

    async def reply_text(self, t, **k):
        self.texts.append(t)


def _update(text, chat_id=-1009999, user=5, reply_to_bot=False):
    msg = _Msg(text, reply_to_bot)
    chat = SimpleNamespace(
        type="supergroup", id=chat_id,
        PRIVATE="private", GROUP="group", SUPERGROUP="supergroup",
    )
    upd = SimpleNamespace(
        effective_chat=chat,
        effective_user=SimpleNamespace(id=user),
        message=msg,
        callback_query=None,
    )
    return upd, msg


@pytest.fixture
def ctx(db):
    return SimpleNamespace(
        bot_data={"db": db, "sheets": None},
        bot=SimpleNamespace(username=BOT_USER, id=BOT_ID),
        user_data={},
    )


def test_mention_remainder_strips_at(ctx):
    upd, _ = _update(f"@{BOT_USER} add https://x")
    assert h._mention_remainder(upd, ctx) == "add https://x"


def test_mention_remainder_ignores_plain_text(ctx):
    upd, _ = _update("просто болтаем в чате")
    assert h._mention_remainder(upd, ctx) is None


def test_reply_to_bot_is_not_a_command(ctx):
    # Реплай на сообщение бота болтовнёй НЕ должен триггерить команду
    upd, _ = _update("блять я сначала прочитал карапетян", reply_to_bot=True)
    assert h._mention_remainder(upd, ctx) is None


def test_reply_to_bot_in_group_is_silent(monkeypatch, ctx, db):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    db.allow_chat(-1009999, 777)
    upd, msg = _update("ахаха ну ты даёшь", user=5, reply_to_bot=True)
    asyncio.run(h.handle_text(upd, ctx))
    assert msg.html == [] and msg.texts == []


def test_mention_remainder_case_insensitive(ctx):
    upd, _ = _update(f"@{BOT_USER.upper()} list")
    assert h._mention_remainder(upd, ctx) == "list"


def test_mention_allow_activates_group(monkeypatch, ctx, db):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    upd, _ = _update(f"@{BOT_USER} allow", user=777)
    asyncio.run(h.handle_text(upd, ctx))
    assert db.is_chat_allowed(-1009999) is True


def test_mention_unauthorized_is_silent(monkeypatch, ctx, db):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    upd, msg = _update(f"@{BOT_USER} list", user=5)  # группа не активирована
    asyncio.run(h.handle_text(upd, ctx))
    assert msg.html == [] and msg.texts == []


def test_mention_empty_shows_help(monkeypatch, ctx, db):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    db.allow_chat(-1009999, 777)
    upd, msg = _update(f"@{BOT_USER}", user=5)
    asyncio.run(h.handle_text(upd, ctx))
    assert msg.html and f"@{BOT_USER}" in msg.html[0]


def test_group_chatter_ignored(monkeypatch, ctx, db):
    # С выключенным privacy mode бот видит болтовню — и молчит на неё
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    db.allow_chat(-1009999, 777)
    upd, msg = _update("ребят когда созвон", user=5)
    asyncio.run(h.handle_text(upd, ctx))
    assert msg.html == [] and msg.texts == []
