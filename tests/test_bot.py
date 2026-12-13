"""Offline test of the Telegram handlers using a fake network session."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import Update

from bot import build_dispatcher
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
        self.sent.append((type(method).__name__, getattr(method, "text", None)))
        return {"message_id": 1, "date": 0, "chat": {"id": 1, "type": "private"}} if type(method).__name__ == "SendMessage" else True


class FakeAgent:
    def __init__(self):
        self.calls = []

    async def reply(self, chat_id, user_name, text):
        self.calls.append((chat_id, user_name, text))
        return "پاسخ تست"


def update(update_id, user_id, text):
    return Update.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 0,
                "chat": {"id": user_id, "type": "private"},
                "from": {"id": user_id, "is_bot": False, "first_name": "Tester"},
                "text": text,
                **({"entities": [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]} if text.startswith("/") else {}),
            },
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
    texts = [text for name, text in session.sent if name == "SendMessage"]
    assert texts[0] == "پاسخ تست"
    assert any("999" in t for t in texts)
    assert any("پاک شد" in t for t in texts)
    assert len(texts) == 3  # nothing was sent to the stranger except the /id answer
