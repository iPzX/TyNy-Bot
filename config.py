"""Settings loaded from environment variables (.env file)."""
import logging
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    telegram_token: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    allowed_user_ids: frozenset
    timezone: str
    proxy_url: str | None
    history_limit: int
    max_tool_steps: int
    db_path: str


def _parse_ids(value: str) -> frozenset:
    ids = set()
    for part in value.replace(" ", "").split(","):
        if part:
            ids.add(int(part))
    return frozenset(ids)


def load_settings() -> Settings:
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    api_key = os.getenv("LLM_API_KEY", "").strip()

    missing = [name for name, value in (("TELEGRAM_TOKEN", token), ("LLM_API_KEY", api_key)) if not value]
    if missing:
        raise SystemExit("Missing values in .env: " + ", ".join(missing))

    allowed = _parse_ids(os.getenv("ALLOWED_USER_IDS", ""))
    if not allowed:
        logging.warning(
            "ALLOWED_USER_IDS is empty: the bot will only answer /id until you add your Telegram user id."
        )

    return Settings(
        telegram_token=token,
        llm_api_key=api_key,
        llm_base_url=os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/").strip(),
        llm_model=os.getenv("LLM_MODEL", "gemini-3.8-flash").strip(),
        allowed_user_ids=allowed,
        timezone=os.getenv("TIMEZONE", "Asia/Tehran").strip(),
        proxy_url=os.getenv("PROXY_URL", "").strip() or None,
        history_limit=int(os.getenv("HISTORY_LIMIT", "24")),
        max_tool_steps=int(os.getenv("MAX_TOOL_STEPS", "5")),
        db_path=os.getenv("DB_PATH", "agent.db").strip(),
    )
