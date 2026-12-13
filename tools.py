"""Tools the agent can call: time, calculator, web search, reminders."""
import ast
import asyncio
import json
import math
import operator
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import jdatetime

from config import Settings
from store import Store


@dataclass
class ToolContext:
    chat_id: int
    store: Store
    settings: Settings


# ---------------------------------------------------------------- time
def current_time(ctx: ToolContext) -> dict:
    now = datetime.now(ZoneInfo(ctx.settings.timezone))
    jalali = jdatetime.datetime.fromgregorian(datetime=now)
    return {
        "timezone": ctx.settings.timezone,
        "gregorian": now.strftime("%Y-%m-%d %H:%M:%S"),
        "weekday_en": now.strftime("%A"),
        "jalali": jalali.strftime("%Y/%m/%d %H:%M:%S"),
        "jalali_weekday_fa": jalali.strftime("%A"),
    }


# ---------------------------------------------------------- calculator
_BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {
    "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "log": math.log, "log10": math.log10, "abs": abs, "round": round,
    "floor": math.floor, "ceil": math.ceil,
}
_CONSTANTS = {"pi": math.pi, "e": math.e}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("exponent too large")
        return _BINARY[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval(node.operand))
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _FUNCTIONS
        and not node.keywords
    ):
        return _FUNCTIONS[node.func.id](*[_eval(arg) for arg in node.args])
    raise ValueError("unsupported expression")


def calculator(expression: str) -> dict:
    if len(expression) > 200:
        raise ValueError("expression too long")
    result = _eval(ast.parse(expression.strip(), mode="eval"))
    if isinstance(result, float):
        result = round(result, 10)
    return {"expression": expression, "result": result}


# ----------------------------------------------------------- web search
def _search_sync(query: str, kind: str, max_results: int, proxy: str | None) -> list[dict]:
    from ddgs import DDGS

    client = DDGS(proxy=proxy) if proxy else DDGS()
    if kind == "news":
        items = client.news(query, max_results=max_results)
    else:
        items = client.text(query, max_results=max_results)

    results = []
    for item in items:
        results.append(
            {
                "title": (item.get("title") or "")[:200],
                "snippet": (item.get("body") or "")[:400],
                "url": item.get("href") or item.get("url") or "",
                "date": item.get("date") or "",
            }
        )
    return results


async def web_search(ctx: ToolContext, query: str, kind: str = "web", max_results: int = 5) -> dict:
    kind = "news" if kind == "news" else "web"
    max_results = max(1, min(int(max_results), 8))
    results = await asyncio.to_thread(_search_sync, query, kind, max_results, ctx.settings.proxy_url)
    return {"query": query, "kind": kind, "results": results}


# ------------------------------------------------------------ reminders
def set_reminder(ctx: ToolContext, text: str, in_minutes: float) -> dict:
    in_minutes = float(in_minutes)
    if not 1 <= in_minutes <= 60 * 24 * 365:
        raise ValueError("in_minutes must be between 1 and 525600")
    due = time.time() + in_minutes * 60
    reminder_id = ctx.store.add_reminder(ctx.chat_id, due, text.strip()[:500])
    due_local = datetime.fromtimestamp(due, ZoneInfo(ctx.settings.timezone))
    return {"id": reminder_id, "due_local": due_local.strftime("%Y-%m-%d %H:%M"), "text": text}


def list_reminders(ctx: ToolContext) -> dict:
    zone = ZoneInfo(ctx.settings.timezone)
    return {
        "reminders": [
            {"id": rid, "due_local": datetime.fromtimestamp(due, zone).strftime("%Y-%m-%d %H:%M"), "text": text}
            for rid, due, text in ctx.store.pending_reminders(ctx.chat_id)
        ]
    }


def cancel_reminder(ctx: ToolContext, reminder_id: int) -> dict:
    return {"cancelled": ctx.store.cancel_reminder(ctx.chat_id, int(reminder_id))}


# --------------------------------------------------------- tool schemas
def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


TOOLS = [
    _tool(
        "current_time",
        "Get the current date and time (Gregorian and Jalali/Persian) in the user's timezone.",
        {},
        [],
    ),
    _tool(
        "calculator",
        "Evaluate a math expression exactly. Supports + - * / // % ** parentheses, sqrt, sin, cos, tan, log, log10, abs, round, floor, ceil, pi, e.",
        {"expression": {"type": "string", "description": "For example: (12.5 * 3) / 4"}},
        ["expression"],
    ),
    _tool(
        "web_search",
        "Search the web for current information, facts or news. Use kind='news' for recent news.",
        {
            "query": {"type": "string"},
            "kind": {"type": "string", "enum": ["web", "news"]},
            "max_results": {"type": "integer", "description": "1 to 8, default 5"},
        },
        ["query"],
    ),
    _tool(
        "set_reminder",
        "Send the user a reminder message later. Convert the user's request to minutes from now (use current_time if needed).",
        {
            "text": {"type": "string", "description": "What to remind the user about"},
            "in_minutes": {"type": "number", "description": "Minutes from now"},
        },
        ["text", "in_minutes"],
    ),
    _tool("list_reminders", "List the user's pending reminders.", {}, []),
    _tool(
        "cancel_reminder",
        "Cancel a pending reminder by its id.",
        {"reminder_id": {"type": "integer"}},
        ["reminder_id"],
    ),
]


# ------------------------------------------------------------- dispatch
async def run_tool(name: str, raw_arguments: str, ctx: ToolContext) -> str:
    """Run a tool and always return a JSON string (errors included)."""
    try:
        args = json.loads(raw_arguments or "{}")
        if name == "current_time":
            result = current_time(ctx)
        elif name == "calculator":
            result = calculator(args["expression"])
        elif name == "web_search":
            result = await web_search(ctx, args["query"], args.get("kind", "web"), args.get("max_results", 5))
        elif name == "set_reminder":
            result = set_reminder(ctx, args["text"], args["in_minutes"])
        elif name == "list_reminders":
            result = list_reminders(ctx)
        elif name == "cancel_reminder":
            result = cancel_reminder(ctx, args["reminder_id"])
        else:
            result = {"error": f"unknown tool: {name}"}
    except Exception as exc:  # the model should see the error and recover
        result = {"error": f"{type(exc).__name__}: {exc}"}
    return json.dumps(result, ensure_ascii=False)
