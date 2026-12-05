from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import bot.handlers as h


class FakeMsg:
    def __init__(self):
        self.replies: list[str] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)


def _update(chat_type: str, chat_id: int, user_id: int):
    chat = SimpleNamespace(
        type=chat_type,
        id=chat_id,
        PRIVATE="private",
        GROUP="group",
        SUPERGROUP="supergroup",
    )
    msg = FakeMsg()
    upd = SimpleNamespace(
        effective_chat=chat,
        effective_user=SimpleNamespace(id=user_id),
        message=msg,
        callback_query=None,
    )
    return upd, msg


@pytest.fixture
def ctx(db):
    return SimpleNamespace(bot_data={"db": db})


def test_is_group_and_menu():
    from telegram import ReplyKeyboardRemove

    grp, _ = _update("supergroup", -100, 1)
    priv, _ = _update("private", 5, 5)
    assert h.is_group(grp) is True
    assert h.is_group(priv) is False
    # Reply-клавиатур больше нет — везде шлём ReplyKeyboardRemove
    assert isinstance(h.menu(grp), ReplyKeyboardRemove)
    assert isinstance(h.menu(priv), ReplyKeyboardRemove)


def test_private_owner_allowed(monkeypatch, ctx):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    upd, msg = _update("private", 777, 777)
    assert asyncio.run(h.authorize(upd, ctx)) is True
    assert msg.replies == []


def test_private_stranger_denied(monkeypatch, ctx):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    upd, msg = _update("private", 999, 999)
    assert asyncio.run(h.authorize(upd, ctx)) is False
    assert "личный" in msg.replies[0]


def test_group_not_allowed_owner_gets_hint(monkeypatch, ctx):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    upd, msg = _update("supergroup", -100, 777)
    assert asyncio.run(h.authorize(upd, ctx)) is False
    assert "/allow" in msg.replies[0]


def test_group_not_allowed_stranger_silent(monkeypatch, ctx):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    upd, msg = _update("supergroup", -100, 5)
    assert asyncio.run(h.authorize(upd, ctx)) is False
    assert msg.replies == []  # не спамим чужой чат


def test_allowed_group_any_member(monkeypatch, ctx, db):
    monkeypatch.setattr(h, "TELEGRAM_OWNER_ID", 777)
    db.allow_chat(-100, 777)
    upd, _ = _update("supergroup", -100, 5)  # не владелец
    assert asyncio.run(h.authorize(upd, ctx)) is True
