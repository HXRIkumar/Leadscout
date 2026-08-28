"""LLM provider calls over a single httpx interface (SPEC §4.1).

One uniform HTTP layer for all providers keeps the budget tool boring and cheap
(the primary path is Groq/Gemini free tiers; OpenAI is the frontier default). Each
function returns a `ProviderResponse` or raises `ProviderError`. Callers (router.py)
own routing, caching, and budget. Provider-agnostic by design: switching the frontier
provider is a config change, not a code change (FRONTIER_PROVIDER / FRONTIER_MODEL).

NOTE (see docs/KNOWN_LIMITATIONS.md #1): uniform httpx is a deliberate deviation
from per-vendor SDKs. The OpenAI call uses the Chat Completions wire format; the
Anthropic call (retained, for FRONTIER_PROVIDER=anthropic) uses the Messages API
wire format. Swapping either to its official SDK later is isolated to this file.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    wait_random_exponential,
)

from ..logging import get_logger

log = get_logger(__name__)

# Provider default models (verify against current provider docs before first paid use).
GROQ_MODEL = "llama-3.1-8b-instant"      # V1 primary extraction model (bulk, free)
GEMINI_MODEL = "gemini-flash-lite-latest"  # schema fallback (bulk, free)
OPENAI_MODEL = "gpt-5-mini"              # default frontier model (lightweight GPT-5 reasoning)

_ANTHROPIC_VERSION = "2023-06-01"
_TIMEOUT = 60.0

# Reasoning-model families (OpenAI) reject a non-default `temperature` on Chat Completions.
_REASONING_PREFIXES = ("gpt-5", "o1", "o3", "o4")

# --- Retry policy -----------------------------------------------------------
#
# Retries are asymmetric on purpose, because a retry can cost money.
# `router.py` records spend only *after* a call returns (`guard.record_frontier`
# runs at step 4, after step 3 succeeds), so an attempt that fails part-way is
# never counted against the budget. Retrying a request the provider may already
# have billed therefore overspends silently, and the budget guard cannot see it.
#
# So: retry freely where the provider certainly did no billable work, and
# grudgingly where it might have.
#
#   429 Too Many Requests  -> rejected before inference. Free. Retry.
#   connect error/timeout  -> never reached the provider. Free. Retry.
#   5xx                    -> may have generated tokens before failing. Retry once.
#   read/write timeout     -> the request is very likely still being served, and
#                             billed. NOT retried; surfaced instead.
#   other 4xx              -> a bug in our request. Retrying cannot fix it.
_MAX_ATTEMPTS_FREE = 4        # 1 initial + 3 retries, for 429 / connect failures
_MAX_ATTEMPTS_BILLABLE = 2    # 1 initial + 1 retry, for 5xx
_MAX_RETRY_AFTER = 60.0       # cap: a hostile or broken header must not hang a run
_BACKOFF_MULTIPLIER = 0.5
_BACKOFF_MAX = 8.0


class ProviderError(RuntimeError):
    """A provider call failed and retrying will not help."""


class RetryableProviderError(ProviderError):
    """A transient failure. Subclasses ProviderError so `router.py` still catches it
    after the retries are exhausted and moves on to the next provider."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
        billable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.billable = billable


def _is_reasoning_model(model: str) -> bool:
    return model.lower().startswith(_REASONING_PREFIXES)


@dataclass
class ProviderResponse:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""


def parse_retry_after(value: str | None) -> float | None:
    """RFC 7231 `Retry-After`: either delta-seconds or an HTTP date.

    Returns None for anything unparseable, so a malformed header falls back to
    exponential backoff instead of failing the call. Negative values (a date in the
    past) clamp to 0.
    """
    if not value:
        return None
    raw = value.strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


_backoff = wait_random_exponential(multiplier=_BACKOFF_MULTIPLIER, max=_BACKOFF_MAX)


def _wait(retry_state: RetryCallState) -> float:
    """Honour `Retry-After` when the provider sent one; otherwise exponential
    backoff with full jitter (`wait_random_exponential`), so a fleet of retries
    does not resynchronise into a second thundering herd."""
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    after = getattr(exc, "retry_after", None)
    if after is not None:
        return min(float(after), _MAX_RETRY_AFTER)
    return _backoff(retry_state)


def _stop(retry_state: RetryCallState) -> bool:
    """Fewer attempts for failures the provider may already have charged for."""
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    limit = _MAX_ATTEMPTS_BILLABLE if getattr(exc, "billable", False) else _MAX_ATTEMPTS_FREE
    return retry_state.attempt_number >= limit


def _log_retry(retry_state: RetryCallState) -> None:
    exc = retry_state.outcome.exception() if retry_state.outcome else None
    log.warning(
        "provider call attempt %d failed (%s); retrying in %.1fs",
        retry_state.attempt_number, exc, retry_state.next_action.sleep if retry_state.next_action else 0.0,
    )


def _post_once(url: str, *, headers: dict, json: dict, params: dict | None = None) -> dict:
    try:
        resp = httpx.post(url, headers=headers, json=json, params=params, timeout=_TIMEOUT)
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        # Never reached the provider, so nothing was billed.
        raise RetryableProviderError(f"connect failed: {e}") from e
    except httpx.HTTPError as e:
        # Read/write/pool timeouts land here. The request may still be running and
        # billable on the provider's side, so it is surfaced rather than repeated.
        raise ProviderError(f"request failed: {e}") from e

    if resp.status_code == 429:
        raise RetryableProviderError(
            f"HTTP 429 rate limited: {resp.text[:200]}",
            status_code=429,
            retry_after=parse_retry_after(resp.headers.get("Retry-After")),
        )
    if resp.status_code >= 500:
        raise RetryableProviderError(
            f"HTTP {resp.status_code}: {resp.text[:200]}",
            status_code=resp.status_code,
            retry_after=parse_retry_after(resp.headers.get("Retry-After")),
            billable=True,
        )
    if resp.status_code >= 400:
        raise ProviderError(f"HTTP {resp.status_code}: {resp.text[:300]}")

    try:
        return resp.json()
    except ValueError as e:
        # httpx raises json.JSONDecodeError, a ValueError subclass. A 200 that is not
        # JSON is a provider bug or an interception proxy; retrying will not fix it.
        raise ProviderError(f"non-JSON response from {url}: {resp.text[:200]}") from e


def _post(url: str, *, headers: dict, json: dict, params: dict | None = None) -> dict:
    """POST with retry on 429 / 5xx / connect failures. See the retry policy above."""
    for attempt in Retrying(
        retry=retry_if_exception_type(RetryableProviderError),
        stop=_stop,
        wait=_wait,
        before_sleep=_log_retry,
        reraise=True,
    ):
        with attempt:
            return _post_once(url, headers=headers, json=json, params=params)
    raise AssertionError("unreachable: Retrying always returns or raises")


def _openai_style(base_url: str, api_key: str, model: str, system: str, prompt: str, json_mode: bool) -> ProviderResponse:
    """Shared shape for OpenAI + Groq (OpenAI-compatible Chat Completions)."""
    body: dict = {
        "model": model,
        "messages": (
            ([{"role": "system", "content": system}] if system else [])
            + [{"role": "user", "content": prompt}]
        ),
    }
    # Reasoning models (gpt-5 / o-series) only accept the default temperature; others get temp 0.
    if not _is_reasoning_model(model):
        body["temperature"] = 0
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    data = _post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=body,
    )
    text = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    return ProviderResponse(
        text=text,
        input_tokens=usage.get("prompt_tokens", 0),
        output_tokens=usage.get("completion_tokens", 0),
        model=model,
    )


def groq_complete(api_key: str, system: str, prompt: str, *, json_mode: bool = False, model: str = GROQ_MODEL) -> ProviderResponse:
    return _openai_style("https://api.groq.com/openai/v1", api_key, model, system, prompt, json_mode)


def openai_complete(api_key: str, system: str, prompt: str, *, json_mode: bool = False, model: str = OPENAI_MODEL) -> ProviderResponse:
    return _openai_style("https://api.openai.com/v1", api_key, model, system, prompt, json_mode)


def gemini_complete(api_key: str, system: str, prompt: str, *, json_mode: bool = False, model: str = GEMINI_MODEL) -> ProviderResponse:
    body: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    gen_cfg: dict = {"temperature": 0}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"
    body["generationConfig"] = gen_cfg
    data = _post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"Content-Type": "application/json"},
        json=body,
        params={"key": api_key},
    )
    try:
        text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as e:
        raise ProviderError(f"unexpected Gemini response: {str(data)[:300]}") from e
    usage = data.get("usageMetadata", {})
    return ProviderResponse(
        text=text,
        input_tokens=usage.get("promptTokenCount", 0),
        output_tokens=usage.get("candidatesTokenCount", 0),
        model=model,
    )


def anthropic_complete(api_key: str, system: str, prompt: str, *, model: str, max_tokens: int = 2048, json_mode: bool = False) -> ProviderResponse:
    """Anthropic Messages API (documented REST wire format).

    RETAINED adapter — OpenAI is the default frontier provider. Re-enable Anthropic
    with FRONTIER_PROVIDER=anthropic + FRONTIER_MODEL=<claude model>. `json_mode` is
    handled by prompt instruction here (kept minimal); no thinking param is sent.
    """
    body: dict = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system:
        body["system"] = system
    data = _post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        },
        json=body,
    )
    parts = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"]
    usage = data.get("usage", {})
    return ProviderResponse(
        text="".join(parts),
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        model=model,
    )
