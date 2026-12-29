"""The agent loop: send the chat to the LLM, run the tools it asks for, repeat."""
import logging

from config import Settings
from store import Store
from tools import TOOLS, ToolContext, current_time, run_tool

log = logging.getLogger(__name__)


def build_system_prompt(user_name: str, ctx: ToolContext) -> str:
    now = current_time(ctx)
    return (
        f"You are a private personal assistant chatting with {user_name} on Telegram. "
        "Reply in Persian (Farsi) in a friendly, casual and short style unless the user writes in or asks for another language. "
        "Write plain text only: no Markdown, no asterisks, no hashtags, no backticks. "
        "Use the calculator tool for any arithmetic, current_time for the date and time, "
        "web_search for news or anything that may have changed recently, and set_reminder for reminders. "
        "When you use search results, mention the source name or link. "
        "If you are not sure about something, say so instead of guessing.\n"
        f"Right now it is {now['gregorian']} ({now['weekday_en']}), Jalali {now['jalali']}, timezone {now['timezone']}."
    )


def make_client(settings: Settings):
    import httpx
    from openai import AsyncOpenAI

    http_client = httpx.AsyncClient(proxy=settings.proxy_url, timeout=60) if settings.proxy_url else None
    return AsyncOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url, http_client=http_client)


class Agent:
    def __init__(self, settings: Settings, store: Store, client=None):
        self.settings = settings
        self.store = store
        self.client = client or make_client(settings)

    async def reply(self, chat_id: int, user_name: str, text: str) -> str:
        ctx = ToolContext(chat_id=chat_id, store=self.store, settings=self.settings)
        messages = [{"role": "system", "content": build_system_prompt(user_name, ctx)}]
        messages += self.store.history(chat_id, self.settings.history_limit)
        messages.append({"role": "user", "content": text})

        for _ in range(self.settings.max_tool_steps):
            response = await self.client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                tools=TOOLS,
            )
            message = response.choices[0].message

            if not message.tool_calls:
                answer = (message.content or "").strip() or "جوابی برای این نداشتم، یه جور دیگه بپرس."
                # Only the plain conversation is remembered, not the tool traffic.
                self.store.add_message(chat_id, "user", text)
                self.store.add_message(chat_id, "assistant", answer)
                return answer

            messages.append(message.model_dump(exclude_none=True))
            for call in message.tool_calls:
                log.info("tool call: %s %s", call.function.name, call.function.arguments)
                result = await run_tool(call.function.name, call.function.arguments, ctx)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.function.name,
                        "content": result,
                    }
                )

        return "برای این سؤال بیش از حد از ابزارها استفاده شد. سؤال رو ساده‌تر یا کوتاه‌تر بپرس."
