"""Retry, backoff and Retry-After for the LLM provider layer.

Every request here is mocked with respx. Nothing in this file touches a real
endpoint, and `time.sleep` is patched out so the suite stays fast — the *durations*
tenacity computes are asserted directly instead of being waited through.
"""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
import respx
from httpx import Response

from leadscout.config import get_settings
from leadscout.db import init_db
from leadscout.llm import llm_complete
from leadscout.llm import providers as P

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"


@pytest.fixture(autouse=True)
def no_real_sleeping(monkeypatch):
    """Assert on the backoff schedule instead of living through it."""
    slept: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", slept.append)
    return slept


def _ok_body(text: str = "hello") -> dict:
    return {
        "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 3},
    }


# ------------------------------------------------------------------ 429 retry


@respx.mock
def test_429_is_retried_and_then_succeeds(no_real_sleeping):
    route = respx.post(GROQ_URL).mock(side_effect=[
        Response(429, text="slow down"),
        Response(429, text="slow down"),
        Response(200, json=_ok_body("recovered")),
    ])
    res = P.groq_complete("k", "sys", "prompt")
    assert res.text == "recovered"
    assert route.call_count == 3
    assert len(no_real_sleeping) == 2


@respx.mock
def test_429_retry_after_seconds_is_respected_exactly(no_real_sleeping):
    respx.post(GROQ_URL).mock(side_effect=[
        Response(429, headers={"Retry-After": "7"}),
        Response(200, json=_ok_body()),
    ])
    P.groq_complete("k", "sys", "prompt")
    assert no_real_sleeping == [7.0]


@respx.mock
def test_retry_after_is_capped_so_a_hostile_header_cannot_hang_a_run(no_real_sleeping):
    respx.post(GROQ_URL).mock(side_effect=[
        Response(429, headers={"Retry-After": "86400"}),
        Response(200, json=_ok_body()),
    ])
    P.groq_complete("k", "sys", "prompt")
    assert no_real_sleeping == [P._MAX_RETRY_AFTER]


@respx.mock
def test_429_without_retry_after_uses_jittered_exponential_backoff(no_real_sleeping):
    respx.post(GROQ_URL).mock(side_effect=[
        Response(429),
        Response(429),
        Response(200, json=_ok_body()),
    ])
    P.groq_complete("k", "sys", "prompt")
    assert len(no_real_sleeping) == 2
    # full jitter: every wait is in [0, multiplier * 2**attempt], capped
    for wait in no_real_sleeping:
        assert 0.0 <= wait <= P._BACKOFF_MAX


@respx.mock
def test_429_gives_up_after_the_free_attempt_limit(no_real_sleeping):
    route = respx.post(GROQ_URL).mock(return_value=Response(429, text="nope"))
    with pytest.raises(P.ProviderError) as exc:
        P.groq_complete("k", "sys", "prompt")
    assert route.call_count == P._MAX_ATTEMPTS_FREE
    assert "429" in str(exc.value)


# ------------------------------------------------------------------ 5xx retry


@respx.mock
def test_500_is_retried_once_then_succeeds(no_real_sleeping):
    route = respx.post(OPENAI_URL).mock(side_effect=[
        Response(500, text="boom"),
        Response(200, json=_ok_body("second try")),
    ])
    assert P.openai_complete("k", "sys", "prompt").text == "second try"
    assert route.call_count == 2


@respx.mock
def test_500_is_retried_fewer_times_than_429_because_it_may_be_billable(no_real_sleeping):
    """A 5xx can arrive after the model already generated tokens.

    `router.py` records spend only after a call returns, so a retried billable
    failure is spend the budget guard never sees. Hence the tighter limit.
    """
    route = respx.post(OPENAI_URL).mock(return_value=Response(503, text="unavailable"))
    with pytest.raises(P.ProviderError):
        P.openai_complete("k", "sys", "prompt")
    assert route.call_count == P._MAX_ATTEMPTS_BILLABLE
    assert P._MAX_ATTEMPTS_BILLABLE < P._MAX_ATTEMPTS_FREE


@respx.mock
def test_5xx_also_respects_retry_after(no_real_sleeping):
    respx.post(OPENAI_URL).mock(side_effect=[
        Response(502, headers={"Retry-After": "3"}),
        Response(200, json=_ok_body()),
    ])
    P.openai_complete("k", "sys", "prompt")
    assert no_real_sleeping == [3.0]


# -------------------------------------------------------------- no retry cases


@respx.mock
def test_401_is_not_retried(no_real_sleeping):
    """A bad key is not transient. Retrying it just burns wall clock."""
    route = respx.post(OPENAI_URL).mock(return_value=Response(401, text="bad key"))
    with pytest.raises(P.ProviderError) as exc:
        P.openai_complete("k", "sys", "prompt")
    assert route.call_count == 1
    assert no_real_sleeping == []
    assert "401" in str(exc.value)


@respx.mock
def test_400_is_not_retried(no_real_sleeping):
    route = respx.post(OPENAI_URL).mock(return_value=Response(400, text="bad request"))
    with pytest.raises(P.ProviderError):
        P.openai_complete("k", "sys", "prompt")
    assert route.call_count == 1


@respx.mock
def test_read_timeout_is_not_retried_because_the_request_may_be_billed(no_real_sleeping):
    route = respx.post(OPENAI_URL).mock(side_effect=httpx.ReadTimeout("timed out"))
    with pytest.raises(P.ProviderError) as exc:
        P.openai_complete("k", "sys", "prompt")
    assert route.call_count == 1
    assert not isinstance(exc.value, P.RetryableProviderError)


@respx.mock
def test_connect_error_is_retried_because_nothing_reached_the_provider(no_real_sleeping):
    route = respx.post(OPENAI_URL).mock(side_effect=[
        httpx.ConnectError("no route"),
        Response(200, json=_ok_body("connected")),
    ])
    assert P.openai_complete("k", "sys", "prompt").text == "connected"
    assert route.call_count == 2


@respx.mock
def test_a_200_that_is_not_json_is_not_retried(no_real_sleeping):
    route = respx.post(OPENAI_URL).mock(return_value=Response(200, text="<html>oops</html>"))
    with pytest.raises(P.ProviderError) as exc:
        P.openai_complete("k", "sys", "prompt")
    assert route.call_count == 1
    assert "non-JSON" in str(exc.value)


# ------------------------------------------------------------ Retry-After parsing


def test_parse_retry_after_delta_seconds():
    assert P.parse_retry_after("12") == 12.0
    assert P.parse_retry_after(" 4 ") == 4.0


def test_parse_retry_after_http_date():
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    future = datetime.now(UTC) + timedelta(seconds=30)
    parsed = P.parse_retry_after(format_datetime(future))
    assert parsed is not None
    assert 25 <= parsed <= 31


def test_parse_retry_after_date_in_the_past_clamps_to_zero():
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    past = datetime.now(UTC) - timedelta(hours=1)
    assert P.parse_retry_after(format_datetime(past)) == 0.0


def test_parse_retry_after_garbage_falls_back_to_backoff():
    """None means 'no instruction', which sends `_wait` to exponential backoff."""
    assert P.parse_retry_after("soon please") is None
    assert P.parse_retry_after("") is None
    assert P.parse_retry_after(None) is None


def test_negative_delta_seconds_clamps_to_zero():
    assert P.parse_retry_after("-5") == 0.0


# --------------------------------------------------------------- router impact


def test_retryable_error_is_a_provider_error():
    """The router catches `ProviderError` to move on to the next provider.

    If `RetryableProviderError` did not subclass it, exhausting the retries on one
    provider would escape the router entirely instead of falling through to the free
    tier — turning a rate limit into a failed run.
    """
    assert issubclass(P.RetryableProviderError, P.ProviderError)


@respx.mock
def test_router_falls_through_to_gemini_after_groq_exhausts_its_retries(
    monkeypatch, no_real_sleeping
):
    monkeypatch.setenv("GROQ_API_KEY", "g-test")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    get_settings.cache_clear()
    init_db()

    groq = respx.post(GROQ_URL).mock(return_value=Response(429, text="rate limited"))
    respx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{P.GEMINI_MODEL}"
        ":generateContent"
    ).mock(return_value=Response(200, json={
        "candidates": [{"content": {"parts": [{"text": "fallback answer"}]}}],
        "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2},
    }))

    # unique prompt: the router is cache-first, and a cache hit would skip the
    # provider call this test is about
    res = llm_complete(f"a bulk polish prompt {uuid4()}", task="polish")

    assert res.text == "fallback answer"
    assert res.provider == "gemini"
    assert groq.call_count == P._MAX_ATTEMPTS_FREE, "groq should exhaust its retries first"
    get_settings.cache_clear()
