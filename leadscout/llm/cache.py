"""LLM response cache (SPEC §4.1): sha256(model + full prompt) -> response.

Backed by the `llm_cache` table so re-running a company is free.

**A cache read does not write.** `get_cached` used to `row.hit_count += 1` inside a
`session_scope`, so every lookup committed an UPDATE — a write on the read path, on
the hot path, for a counter nobody reads in a decision. Hit counts are now buffered
in memory and flushed in one transaction: when the buffer fills, when `set_cached`
next writes anyway, or at process exit.

Hit counts are telemetry, not money. If a flush is lost to a crash the counter is
low and nothing else is affected, which is why buffering them is safe in a way that
buffering the budget counters would not be.
"""

from __future__ import annotations

import atexit
import hashlib
import threading
from collections import Counter

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from ..db import session_scope
from ..logging import get_logger
from ..models import LLMCache

log = get_logger(__name__)

# Flush once this many un-recorded hits have accumulated. A single brief makes a
# handful of LLM calls, so in practice the exit hook does the work; the threshold
# only matters for a long batch run.
FLUSH_THRESHOLD = 50

_pending_hits: Counter[str] = Counter()
_lock = threading.Lock()


def cache_key(model: str, prompt: str) -> str:
    return hashlib.sha256(f"{model}\x00{prompt}".encode()).hexdigest()


def get_cached(model: str, prompt: str, *, count_hit: bool = True) -> str | None:
    """Look up a cached response. Never writes to the database.

    `count_hit=False` skips the in-memory counter as well, for callers that are
    inspecting the cache rather than using it.
    """
    key = cache_key(model, prompt)
    with session_scope() as s:
        row = s.get(LLMCache, key)
        if row is None:
            return None
        response = row.response
        # read the value out before the session closes; nothing is mutated, so the
        # commit in session_scope has no changes to write
    if count_hit:
        _record_hit(key)
    return response


def _record_hit(key: str) -> None:
    with _lock:
        _pending_hits[key] += 1
        due = sum(_pending_hits.values()) >= FLUSH_THRESHOLD
    if due:
        flush_hit_counts()


def pending_hits() -> int:
    """Hits counted in memory but not yet written. Observability and tests."""
    with _lock:
        return sum(_pending_hits.values())


def flush_hit_counts() -> int:
    """Write the buffered hit counts in one transaction. Returns the number written.

    Best-effort by design: a failure here loses telemetry, never data, so it is
    logged rather than raised — a broken counter must not take down a brief.
    """
    with _lock:
        if not _pending_hits:
            return 0
        batch = dict(_pending_hits)
        _pending_hits.clear()

    try:
        with session_scope() as s:
            for key, count in batch.items():
                row = s.get(LLMCache, key)
                if row is not None:      # entry evicted since the read; drop the count
                    row.hit_count += count
    except SQLAlchemyError as e:
        log.warning("could not flush %d cache hit counts: %s", sum(batch.values()), e)
        return 0
    return sum(batch.values())


def set_cached(model: str, prompt: str, response: str) -> None:
    # This transaction is happening anyway, so make the buffered counts durable
    # while we are here.
    flush_hit_counts()
    key = cache_key(model, prompt)
    with session_scope() as s:
        existing = s.get(LLMCache, key)
        if existing is None:
            s.add(LLMCache(key=key, model=model, response=response, hit_count=0))
        else:
            existing.response = response


def cache_size() -> int:
    with session_scope() as s:
        return len(s.execute(select(LLMCache.key)).all())


@atexit.register
def _flush_at_exit() -> None:
    try:
        flush_hit_counts()
    except Exception as e:  # noqa: BLE001 - interpreter shutdown; never raise here
        # At exit the engine, the sqlite file or even imported modules may already
        # be gone. Losing a hit count is not worth a traceback on the way out.
        log.debug("cache hit-count flush at exit failed: %s", e)
