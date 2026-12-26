"""OpenAI-compatible chat client with tool calling, an on-disk response cache and token accounting.

The cache (SQLite in .cache/, git-ignored) makes evaluation reruns free and reproducible. Keys come from the
environment and are never logged.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from tw import observe
from tw.config import CACHE, load_dotenv

PROVIDERS = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    # Azure OpenAI's v1 API; the base URL is the resource's: AZURE_OPENAI_BASE_URL=https://<name>.openai.azure.com/openai/v1
    "azure": ("", "AZURE_OPENAI_API_KEY"),
}
# USD per million tokens (input, output), list prices used to report cost per tender.
PRICES = {"gpt-5-mini": (0.25, 2.00), "gpt-5-nano": (0.05, 0.40), "ministral-8b": (0.10, 0.10), "gpt-oss-120b": (0.15, 0.60)}
REASONING_MODEL = re.compile(r"^(gpt-5|o\d)")
DAILY_QUOTA = re.compile(r"per day|\(TPD\)|\(RPD\)|insufficient_quota", re.I)


class LLMError(RuntimeError):
    pass


def _retry_wait(header: str | None, fallback: float) -> float:
    """Retry-After permits seconds or an HTTP date; bad values use bounded backoff."""
    try:
        try:
            seconds = float(header) if header else fallback
        except ValueError:
            when = parsedate_to_datetime(header)
            seconds = (when - datetime.now(UTC)).total_seconds()
        if not math.isfinite(seconds):
            seconds = fallback
    except (TypeError, ValueError, OverflowError):
        seconds = fallback
    return max(0.0, min(seconds, 60.0))


def _response(body: Any, model: str, latency: float) -> Completion:
    """Validate provider output before caching it or exposing it to an agent."""
    try:
        msg = body["choices"][0]["message"]
        content = msg.get("content")
        if content is not None and not isinstance(content, str):
            raise ValueError("content must be text")
        message = {"role": "assistant", "content": content or ""}
        calls = msg.get("tool_calls") or []
        if not isinstance(calls, list):
            raise ValueError("tool_calls must be a list")
        if calls:
            for call in calls:
                if not all(isinstance(value, str) and value for value in (
                    call["id"], call["function"]["name"], call["function"]["arguments"],
                )):
                    raise ValueError("invalid tool call")
            message["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                "name": c["function"]["name"], "arguments": c["function"]["arguments"],
            }} for c in calls]
        usage = body["usage"]
        counts = [usage["prompt_tokens"], usage["completion_tokens"]]
        if any(type(n) is not int or n < 0 for n in counts):
            raise ValueError("invalid token usage")
        actual_model = body.get("model", model)
        if not isinstance(actual_model, str) or not actual_model:
            raise ValueError("invalid model")
        return Completion(message=message, model=actual_model, input_tokens=counts[0],
                          output_tokens=counts[1], latency_s=latency)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        raise LLMError("provider returned a malformed chat completion") from exc


@dataclass
class Completion:
    message: dict              # assistant message: {"role", "content", "tool_calls"?}
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    cached: bool = False


def price(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Historical list-price estimate; an unpriced model has unknown cost, not zero cost."""
    for prefix, (pin, pout) in PRICES.items():
        if model.startswith(prefix) or prefix in model:
            return round((input_tokens * pin + output_tokens * pout) / 1e6, 6)
    return None


def total_cost(rows: list[dict]) -> float | None:
    if any(row.get("cost_usd") is None for row in rows):
        return None
    return round(sum(row["cost_usd"] for row in rows), 4)


def format_cost(value: float | None) -> str:
    return "unknown" if value is None else f"${value:.4f}"


class ResponseCache(Protocol):
    """Model responses by request hash: the fields of a Completion, without `cached`."""

    def get(self, key: str) -> dict | None: ...

    def put(self, key: str, value: dict) -> None: ...


class SqliteCache:
    """The on-disk cache (.cache/llm.sqlite, git-ignored) that makes evaluation reruns free and reproducible."""

    def __init__(self, path: Path | None = None):
        if path is None:
            path = CACHE / "llm.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()  # one connection, and sections are written in parallel
        self._db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT)")

    def get(self, key: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM cache WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key: str, value: dict) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?)", (key, json.dumps(value)))
            self._db.commit()


@dataclass
class MemoryCache:
    """In-memory cache for tests."""

    entries: dict[str, dict] = field(default_factory=dict)

    def get(self, key: str) -> dict | None:
        return self.entries.get(key)

    def put(self, key: str, value: dict) -> None:
        self.entries[key] = value


class ChatLLM:
    def __init__(self, provider: str, model: str, *, cache: ResponseCache | None = None, cache_only: bool = False,
                 timeout: float = 300, max_retries: int = 4):
        """cache_only replays past runs and never calls the API: a cache miss is an error, not a paid call."""
        if provider not in PROVIDERS:
            raise LLMError(f"unknown provider {provider!r}; choose from {sorted(PROVIDERS)}")
        if not math.isfinite(timeout) or timeout <= 0 or type(max_retries) is not int or max_retries < 0:
            raise LLMError("timeout must be positive and finite; max_retries must be a non-negative integer")
        self.provider, self.model = provider, model
        self.base_url, key_var = PROVIDERS[provider]
        if provider == "azure":
            self.base_url = os.environ.get("AZURE_OPENAI_BASE_URL", "").rstrip("/")
            if not self.base_url and not cache_only:
                raise LLMError("AZURE_OPENAI_BASE_URL is not set (add it to .env)")
        self._key = os.environ.get(key_var, "")
        self.cache, self.cache_only = cache, cache_only
        if cache_only and cache is None:
            raise LLMError("cache-only mode needs the response cache")
        if not self._key and not cache_only:
            raise LLMError(f"{key_var} is not set (add it to .env)")
        self.timeout, self.max_retries = timeout, max_retries

    def complete(self, messages: list[dict], *, tools: list[dict] | None = None, max_tokens: int = 4000,
                 force_tool: str | None = None, effort: str | None = None) -> Completion:
        """force_tool: name of the tool the model must call (structured output for a graph node). effort: how much a
        reasoning model thinks, when this call deserves more than the default.

        With Langfuse configured, each call is one generation (messages, answer, tokens, cost, cache hit)."""
        with observe.observation(f"{self.provider}.chat", as_type="generation", model=self.model, input=messages,
                                 model_parameters={"max_tokens": max_tokens}) as gen:
            comp = self._complete(messages, tools=tools, max_tokens=max_tokens, force_tool=force_tool, effort=effort)
            cost = price(comp.model, comp.input_tokens, comp.output_tokens)
            observe.update(gen, output=comp.message, model=comp.model,
                           usage_details={"input": comp.input_tokens, "output": comp.output_tokens},
                           cost_details={"total": cost} if cost is not None else {},
                           metadata={"cached": comp.cached, "original_latency_s": comp.latency_s,
                                     "tools": [t["function"]["name"] for t in tools or []], "force_tool": force_tool})
            return comp

    def _complete(self, messages: list[dict], *, tools: list[dict] | None, max_tokens: int,
                  force_tool: str | None, effort: str | None = None) -> Completion:
        payload: dict[str, Any] = {"model": self.model, "messages": messages}
        if self.provider in ("openai", "azure") and REASONING_MODEL.match(self.model):
            payload |= {"max_completion_tokens": max_tokens,
                        "reasoning_effort": effort or os.environ.get("TW_REASONING_EFFORT", "low")}
        else:
            payload |= {"max_tokens": max_tokens, "temperature": 0.0}
        if tools:
            payload |= {"tools": tools,
                        "tool_choice": {"type": "function", "function": {"name": force_tool}} if force_tool else "auto"}
        key = hashlib.sha256(json.dumps([self.provider, payload], sort_keys=True).encode()).hexdigest()
        hit = self.cache.get(key) if self.cache is not None else None
        if hit is not None:
            return Completion(**hit | {"cached": True})
        if self.cache_only:
            raise LLMError("cache miss in cache-only mode (TW_CACHE_ONLY=1): this call was never made before")
        t0, delay = time.monotonic(), 2.0
        for attempt in range(self.max_retries + 1):
            try:
                r = httpx.post(f"{self.base_url}/chat/completions", json=payload, timeout=self.timeout,
                               headers={"Authorization": f"Bearer {self._key}"})
            except httpx.TransportError as exc:
                if attempt == self.max_retries:
                    raise LLMError(f"{self.provider} unreachable") from exc
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code == 429 and DAILY_QUOTA.search(r.text):
                raise LLMError(f"{self.provider} quota exhausted")
            if r.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                wait = _retry_wait(r.headers.get("retry-after"), delay)
                print(f"  [{self.provider}] HTTP {r.status_code}, retrying in {wait:.0f}s", file=sys.stderr, flush=True)
                time.sleep(wait)
                delay *= 2
                continue
            if r.status_code >= 400:
                raise LLMError(f"{self.provider} HTTP {r.status_code}")
            try:
                body = r.json()
            except ValueError as exc:
                raise LLMError("provider returned invalid JSON") from exc
            comp = _response(body, self.model, round(time.monotonic() - t0, 2))
            if self.cache is not None:
                self.cache.put(key, {k: v for k, v in comp.__dict__.items() if k != "cached"})
            return comp
        raise LLMError(f"{self.provider}: retries exhausted")


@dataclass
class ScriptedLLM:
    """Offline stand-in for tests: ``respond(messages, tools) -> assistant message``."""

    respond: Callable[[list[dict], list[dict] | None], dict]
    provider: str = "fake"
    model: str = "fake-1"
    calls: list = field(default_factory=list)

    def complete(self, messages: list[dict], *, tools: list[dict] | None = None, max_tokens: int = 4000,
                 force_tool: str | None = None, effort: str | None = None) -> Completion:
        self.calls.append(messages)
        return Completion(message=self.respond(messages, tools), model=self.model, input_tokens=100, output_tokens=50)


def from_env() -> ChatLLM:
    load_dotenv()
    return ChatLLM(os.environ.get("TW_PROVIDER", "openai"), os.environ.get("TW_MODEL", "gpt-5-mini"),
                   cache=SqliteCache(), cache_only=os.environ.get("TW_CACHE_ONLY", "") == "1")
