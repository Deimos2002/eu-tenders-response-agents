"""Provider boundary tests: no network or credentials needed."""
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from tw.llm import ChatLLM, LLMError, MemoryCache, SqliteCache, _retry_wait, format_cost, price, total_cost


@pytest.mark.parametrize("header,expected", [
    ("5", 5), ("-3", 0), ("999", 60), ("nan", 2), ("inf", 2), ("broken", 2), (None, 2),
])
def test_retry_after_is_bounded(header, expected):
    assert _retry_wait(header, 2) == expected


def test_retry_after_accepts_http_dates():
    future = format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    assert 28 <= _retry_wait(future, 2) <= 30


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    return ChatLLM("openai", "test-model", cache=MemoryCache(), max_retries=0)


@pytest.mark.parametrize("body", [
    {}, [], {"choices": []}, {"choices": [{"message": {"content": ["bad"]}}]},
    {"choices": [{"message": {"content": "ok"}}]},
    {"choices": [{"message": {"tool_calls": [{}]}}]},
    {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": -1}},
    {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": True}},
])
def test_malformed_completions_are_errors_and_never_cached(client, monkeypatch, body):
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, json=body))
    with pytest.raises(LLMError, match="malformed"):
        client.complete([])
    assert not client.cache.entries


def test_invalid_json_is_a_provider_error(client, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, text="not JSON"))
    with pytest.raises(LLMError, match="invalid JSON"):
        client.complete([])


def test_errors_do_not_echo_provider_response(client, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(400, text="test-key secret prompt"))
    with pytest.raises(LLMError, match="HTTP 400") as error:
        client.complete([])
    assert "test-key" not in str(error.value) and "secret prompt" not in str(error.value)


def test_valid_completion_is_cached_and_replayed(client, monkeypatch):
    body = {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 2, "completion_tokens": 1}}
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: httpx.Response(200, json=body))
    assert client.complete([]).input_tokens == 2
    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("cache hit called network"))
    assert client.complete([]).cached


def test_nested_cache_directory_is_created(tmp_path):
    cache = SqliteCache(tmp_path / "nested" / "cache.sqlite")
    cache.put("key", {"content": "ok"})
    assert cache.get("key") == {"content": "ok"}


@pytest.mark.parametrize("options", [{"timeout": 0}, {"timeout": float("inf")}, {"max_retries": -1}])
def test_invalid_retry_configuration_is_rejected(monkeypatch, options):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    with pytest.raises(LLMError, match="timeout"):
        ChatLLM("openai", "test-model", **options)


def test_unknown_pricing_is_not_reported_as_free():
    assert price("unpriced-model", 100, 100) is None
    assert format_cost(None) == "unknown"
    assert total_cost([{"cost_usd": 0.01}, {"cost_usd": None}]) is None
    assert price("gpt-5-mini", 1_000_000, 1_000_000) == 2.25


def test_unknown_cost_survives_summary_and_is_not_sent_as_a_zero_score():
    from tw.agents.baseline import RunResult
    from tw.evals.langfuse_sync import row_scores
    from tw.evals.run import load_gold, score, summarise

    row = score(RunResult(tender_id="450105-2026"), load_gold("450105-2026"), 0)
    summary = summarise([row])
    assert summary["cost_usd_total"] is None and summary["cost_usd_mean"] is None
    assert "cost_usd" not in {name for name, *_ in row_scores(row)}


def test_the_disk_cache_serves_threads_at_the_same_time(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    cache = SqliteCache(tmp_path / "cache.sqlite")
    for i in range(50):
        cache.put(str(i), {"n": i})
    with ThreadPoolExecutor(8) as pool:  # the sections of a draft are written in parallel
        assert list(pool.map(lambda i: cache.get(str(i % 50)), range(4000))) == [{"n": i % 50} for i in range(4000)]
