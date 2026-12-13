"""Offline tests: no Telegram, no real LLM, no internet."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

import tools
from agent import Agent
from bot import split_message
from config import Settings
from store import Store


def make_settings(tmp_path) -> Settings:
    return Settings(
        telegram_token="123456:TEST",
        llm_api_key="key",
        llm_base_url="http://localhost",
        llm_model="test-model",
        allowed_user_ids=frozenset({1}),
        timezone="Asia/Tehran",
        proxy_url=None,
        history_limit=24,
        max_tool_steps=5,
        db_path=str(tmp_path / "test.db"),
    )


@pytest.fixture
def ctx(tmp_path):
    settings = make_settings(tmp_path)
    return tools.ToolContext(chat_id=42, store=Store(settings.db_path), settings=settings)


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- tools
def test_calculator_basic():
    assert tools.calculator("(12.5 * 3) / 4")["result"] == 9.375
    assert tools.calculator("2 ** 10")["result"] == 1024
    assert tools.calculator("sqrt(16) + abs(-3)")["result"] == 7


@pytest.mark.parametrize(
    "bad",
    ["__import__('os').system('echo hi')", "open('x')", "9 ** 9999", "a + 1", "[1, 2]", "x" * 300],
)
def test_calculator_rejects_unsafe_input(bad):
    with pytest.raises(Exception):
        tools.calculator(bad)


def test_current_time_has_jalali(ctx):
    data = tools.current_time(ctx)
    assert data["timezone"] == "Asia/Tehran"
    assert data["jalali"][:2] in ("13", "14")


def test_reminders_roundtrip(ctx):
    created = tools.set_reminder(ctx, "drink water", 10)
    pending = tools.list_reminders(ctx)["reminders"]
    assert [r["id"] for r in pending] == [created["id"]]
    assert tools.cancel_reminder(ctx, created["id"])["cancelled"] is True
    assert tools.list_reminders(ctx)["reminders"] == []
    with pytest.raises(ValueError):
        tools.set_reminder(ctx, "too soon", 0)


def test_run_tool_returns_errors_as_json(ctx):
    result = json.loads(run(tools.run_tool("calculator", json.dumps({"expression": "1/0"}), ctx)))
    assert "error" in result
    result = json.loads(run(tools.run_tool("nope", "{}", ctx)))
    assert "unknown tool" in result["error"]


def test_web_search_formats_results(ctx, monkeypatch):
    def fake_search(query, kind, max_results, proxy):
        return [{"title": "T", "snippet": "S", "url": "http://x", "date": ""}]

    monkeypatch.setattr(tools, "_search_sync", fake_search)
    out = json.loads(run(tools.run_tool("web_search", json.dumps({"query": "test", "kind": "news"}), ctx)))
    assert out["kind"] == "news" and out["results"][0]["url"] == "http://x"


# --------------------------------------------------------------- memory
def test_memory_history_starts_with_user(ctx):
    store = ctx.store
    store.add_message(1, "assistant", "orphan")
    store.add_message(1, "user", "hi")
    store.add_message(1, "assistant", "hello")
    history = store.history(1, 10)
    assert history[0]["role"] == "user" and len(history) == 2
    store.reset(1)
    assert store.history(1, 10) == []


# ---------------------------------------------------------- agent loop
class FakeLLM:
    """Pretends to be the OpenAI client: first asks for a tool, then answers."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        step = self.script.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=step)])


class Msg:
    def __init__(self, content=None, tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls

    def model_dump(self, exclude_none=True):
        data = {"role": "assistant"}
        if self.content is not None:
            data["content"] = self.content
        if self.tool_calls:
            data["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}}
                for c in self.tool_calls
            ]
        return data


def tool_call(call_id, name, args):
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def test_agent_uses_tool_then_answers_and_remembers(tmp_path):
    settings = make_settings(tmp_path)
    store = Store(settings.db_path)
    llm = FakeLLM(
        [
            Msg(tool_calls=[tool_call("c1", "calculator", {"expression": "6*7"})]),
            Msg(content="جواب میشه ۴۲"),
        ]
    )
    agent = Agent(settings, store, client=llm)

    answer = run(agent.reply(7, "Ali", "شش ضرب در هفت؟"))

    assert answer == "جواب میشه ۴۲"
    # second LLM call must contain the tool result
    tool_messages = [m for m in llm.calls[1]["messages"] if m["role"] == "tool"]
    assert json.loads(tool_messages[0]["content"])["result"] == 42
    # only plain user/assistant turns are stored
    assert [m["role"] for m in store.history(7, 10)] == ["user", "assistant"]


def test_agent_stops_after_max_tool_steps(tmp_path):
    settings = make_settings(tmp_path)
    store = Store(settings.db_path)
    endless = [Msg(tool_calls=[tool_call(f"c{i}", "current_time", {})]) for i in range(10)]
    agent = Agent(settings, store, client=FakeLLM(endless))
    answer = run(agent.reply(7, "Ali", "loop"))
    assert "ابزار" in answer
    assert store.history(7, 10) == []  # failed turns are not remembered


# -------------------------------------------------------------- helpers
def test_split_message():
    text = "\n".join(["x" * 100] * 100)
    chunks = split_message(text, limit=1000)
    assert all(len(c) <= 1000 for c in chunks)
    assert "\n".join(chunks) == text
    assert split_message("short") == ["short"]
    assert all(len(c) <= 50 for c in split_message("y" * 175, limit=50))
