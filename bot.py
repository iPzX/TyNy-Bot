"""Private Telegram AI agent (aiogram 3)."""
import asyncio
import logging
import time

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramForbiddenError, TelegramServerError
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from aiogram.utils.chat_action import ChatActionSender

from agent import Agent
from config import load_settings
from store import Store

log = logging.getLogger("bot")

TELEGRAM_LIMIT = 4000


def split_message(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    """Split a long answer on line breaks so it fits in Telegram messages."""
    chunks, current = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) + 1 > limit:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)
    return chunks or [""]


class AllowedUsersOnly(BaseMiddleware):
    """Silently ignore everyone who is not on the allow-list (except /id)."""

    def __init__(self, allowed: frozenset):
        self.allowed = allowed

    async def __call__(self, handler, event: Message, data):
        user = event.from_user
        if user and user.id in self.allowed:
            return await handler(event, data)
        if event.text and event.text.split()[0].split("@")[0] == "/id":
            return await handler(event, data)
        log.warning("ignored message from user %s", user.id if user else None)
        return None


async def reminder_loop(bot: Bot, store: Store) -> None:
    while True:
        try:
            for reminder_id, chat_id, text in store.due_reminders(time.time()):
                try:
                    await bot.send_message(chat_id, f"⏰ یادآوری: {text}")
                    store.mark_done(reminder_id)
                except TelegramForbiddenError:
                    store.mark_done(reminder_id)  # user blocked the bot, do not retry forever
                except Exception:
                    log.exception("could not send reminder %s, will retry", reminder_id)
        except Exception:
            log.exception("reminder loop error")
        await asyncio.sleep(15)


async def delete_webhook_with_retry(bot: Bot) -> None:
    for attempt in range(3):
        try:
            await bot.delete_webhook(drop_pending_updates=True)
            return
        except TelegramServerError:
            if attempt == 2:
                raise
            delay = attempt + 1
            log.warning("Telegram server error while deleting webhook; retrying in %s second(s)", delay)
            await asyncio.sleep(delay)


def build_dispatcher(settings, agent: Agent, store: Store) -> Dispatcher:
    dp = Dispatcher()
    dp.message.outer_middleware(AllowedUsersOnly(settings.allowed_user_ids))
    locks: dict[int, asyncio.Lock] = {}

    @dp.message(Command("id"))
    async def cmd_id(message: Message):
        await message.answer(f"آی‌دی عددی تلگرام شما: {message.from_user.id}")

    @dp.message(CommandStart())
    async def cmd_start(message: Message):
        await message.answer(
            "سلام! من دستیار خصوصی شما هستم. هر چی خواستی بپرس.\n\n"
            "/reset حافظه‌ی این گفتگو رو پاک می‌کنه\n"
            "/id آی‌دی عددی شما رو نشون می‌ده"
        )

    @dp.message(Command("reset"))
    async def cmd_reset(message: Message):
        store.reset(message.chat.id)
        await message.answer("حافظه‌ی این گفتگو پاک شد.")

    @dp.message(Command("chatid"))
    async def cmd_chatid(message: Message):
        await message.answer(f"Group chat ID: {message.chat.id}")

    @dp.message(F.text & ~F.text.startswith("/"))
    async def on_text(message: Message):
        if message.chat.type != "private":
            reply = message.reply_to_message
            if reply is None or reply.from_user is None or reply.from_user.id != message.bot.id:
                return

        lock = locks.setdefault(message.chat.id, asyncio.Lock())
        async with lock:
            async with ChatActionSender.typing(bot=message.bot, chat_id=message.chat.id):
                try:
                    answer = await agent.reply(message.chat.id, message.from_user.first_name or "دوست من", message.text)
                except Exception:
                    log.exception("agent error")
                    answer = "یه مشکلی پیش اومد (احتمالاً اتصال یا کلید API). دوباره امتحان کن."
            for chunk in split_message(answer):
                await message.reply(chunk)

    return dp


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    store = Store(settings.db_path)
    agent = Agent(settings, store)

    session = AiohttpSession(proxy=settings.proxy_url) if settings.proxy_url else AiohttpSession()
    bot = Bot(token=settings.telegram_token, session=session)
    dp = build_dispatcher(settings, agent, store)

    reminders = asyncio.create_task(reminder_loop(bot, store))
    try:
        await delete_webhook_with_retry(bot)
        log.info("bot started")
        await dp.start_polling(bot)
    finally:
        reminders.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
