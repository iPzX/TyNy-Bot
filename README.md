# TyNy-Bot: private AI agent for Telegram

A small Telegram bot that talks to a language model and can use a few tools.
It is private: only the Telegram user ids listed in `.env` can use it.

**What it can do**

- Chat with memory (the last messages of each chat are stored in SQLite, `/reset` clears them)
- `current_time`: date and time, Gregorian and Jalali
- `calculator`: safe math evaluation (no `eval`)
- `web_search`: web and news search through DuckDuckGo
- Reminders: "remind me in 20 minutes to ..." (stored in SQLite, survive restarts)

The LLM is called through the OpenAI-compatible API, so the same code works with
Gemini (default), OpenAI, OpenRouter and others: only `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` change.

## Setup

1. Python 3.11 or newer.
2. Create a bot with [@BotFather](https://t.me/BotFather) and copy the token.
3. Get an API key, for example a free Gemini key from <https://aistudio.google.com/apikey>.
4. Install and configure:

```
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # Linux/macOS: cp .env.example .env
```

5. Fill `TELEGRAM_TOKEN` and `LLM_API_KEY` in `.env`, then run `python bot.py`.
6. Send `/id` to your bot, put the number in `ALLOWED_USER_IDS` (comma separated for more people) and restart.

Check the current model name in Google AI Studio and set `LLM_MODEL` if the default is not available.

If Telegram or the LLM API is blocked on your network, use a VPN that routes all traffic.
If your VPN app only exposes a local proxy, set `PROXY_URL` (for example `socks5://127.0.0.1:10808`).

## How it works

`bot.py` receives messages (aiogram 3) and drops everyone who is not on the allow-list.
In groups, it processes plain text only when it is a reply to the bot, and its answer
is sent as a reply to that message.
`agent.py` sends the conversation and the tool definitions in `tools.py` to the model.
If the model asks for a tool, the agent runs it, sends the result back and repeats
(at most `MAX_TOOL_STEPS` times) until the model gives a final answer.
`store.py` keeps the chat memory and reminders in SQLite.

## Tests

```
pip install pytest
pytest
```

The tests run offline with a fake LLM and a fake Telegram session.

## Credits

Based on TyNy-Bot by iPzX. The original group-management bot (aiogram 2) is kept in `legacy/`.
