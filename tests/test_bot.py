"""Offline test of the Telegram handlers using a fake network session."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramServerError
from aiogram.methods import DeleteWebhook
from aiogram.methods import TelegramMethod
from aiogram.types import Update

from bot import build_dispatcher, delete_webhook_with_retry
from store import Store
from test_agent import make_settings

TOKEN = "123456789:AAH1234567890abcdefghijklmnopqrstuv"


class RecordingSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        raise NotImplementedError

    async def make_request(self, bot, method: TelegramMethod, timeout=None):
        self.sent.append(method)
        return {"message_id": 1, "date": 0, "chat": {"id": 1, "type": "private"}} if type(method).__name__ == "SendMessage" else True


class FakeAgent:
    def __init__(self):
        self.calls = []

    async def reply(self, chat_id, user_name, text):
        self.calls.append((chat_id, user_name, text))
        return "پاسخ تست"


def update(update_id, user_id, text, *, chat_type="private", chat_id=None, reply_to=None, reply_from_id=123456789):
    chat_id = user_id if chat_id is None else chat_id
    message = {
        "message_id": update_id,
        "date": 0,
        "chat": {"id": chat_id, "type": chat_type},
        "from": {"id": user_id, "is_bot": False, "first_name": "Tester"},
        "text": text,
        **({"entities": [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]} if text.startswith("/") else {}),
    }
    if reply_to is not None:
        message["reply_to_message"] = {
            "message_id": reply_to,
            "date": 0,
            "chat": {"id": chat_id, "type": chat_type},
            "from": {"id": reply_from_id, "is_bot": True, "first_name": "Bot"},
            "text": "Bot message",
        }
    return Update.model_validate(
        {
            "update_id": update_id,
            "message": message,
        }
    )


def test_allow_list_and_handlers(tmp_path):
    settings = make_settings(tmp_path)  # allowed user id is 1
    store = Store(settings.db_path)
    agent = FakeAgent()
    session = RecordingSession()
    bot = Bot(token=TOKEN, session=session)
    dp = build_dispatcher(settings, agent, store)

    async def scenario():
        await dp.feed_update(bot, update(1, 1, "سلام"))      # allowed user chats
        await dp.feed_update(bot, update(2, 999, "سلام"))    # stranger is ignored
        await dp.feed_update(bot, update(3, 999, "/start"))  # stranger /start is ignored
        await dp.feed_update(bot, update(4, 999, "/id"))     # stranger may ask for their id
        await dp.feed_update(bot, update(5, 1, "/reset"))    # allowed user resets memory

    asyncio.run(scenario())

    assert agent.calls == [(1, "Tester", "سلام")]
    texts = [method.text for method in session.sent if type(method).__name__ == "SendMessage"]
    assert texts[0] == "پاسخ تست"
    assert any("999" in t for t in texts)
    assert any("پاک شد" in t for t in texts)
    assert len(texts) == 3  # nothing was sent to the stranger except the /id answer


def test_group_answers_only_to_replies_to_this_bot(tmp_path):
    settings = make_settings(tmp_path)
    store = Store(settings.db_path)
    agent = FakeAgent()
    session = RecordingSession()
    bot = Bot(token=TOKEN, session=session)
    dp = build_dispatcher(settings, agent, store)

    async def scenario():
        await dp.feed_update(
            bot,
            update(1, 1, "normal group message", chat_type="group", chat_id=-10042),
        )
        await dp.feed_update(
            bot,
            update(
                2,
                1,
                "reply to another bot",
                chat_type="group",
                chat_id=-10042,
                reply_to=90,
                reply_from_id=987654321,
            ),
        )
        await dp.feed_update(
            bot,
            update(3, 1, "reply to this bot", chat_type="group", chat_id=-10042, reply_to=91),
        )

    asyncio.run(scenario())

    assert agent.calls == [(-10042, "Tester", "reply to this bot")]
    send_message = next(method for method in session.sent if type(method).__name__ == "SendMessage")
    reply_parameters = getattr(send_message, "reply_parameters", None)
    reply_message_id = (
        reply_parameters.message_id if reply_parameters is not None
        else getattr(send_message, "reply_to_message_id", None)
    )
    assert reply_message_id == 3


def test_delete_webhook_retries_server_errors(monkeypatch):
    class FakeBot:
        def __init__(self):
            self.calls = 0

        async def delete_webhook(self, drop_pending_updates):
            self.calls += 1
            if self.calls < 3:
                raise TelegramServerError(method=DeleteWebhook(), message="Bad Gateway")

    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    bot = FakeBot()
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    asyncio.run(delete_webhook_with_retry(bot))

    assert bot.calls == 3
    assert delays == [1, 2]


def test_delete_webhook_reraises_after_retry_limit(monkeypatch):
    class FakeBot:
        async def delete_webhook(self, drop_pending_updates):
            raise TelegramServerError(method=DeleteWebhook(), message="Bad Gateway")

    async def fake_sleep(delay):
        pass

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    with pytest.raises(TelegramServerError):
        asyncio.run(delete_webhook_with_retry(FakeBot()))
