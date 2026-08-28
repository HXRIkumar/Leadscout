"""The LLM cache read path must not write.

`get_cached` used to commit a `hit_count` UPDATE on every lookup. These tests pin
the new behaviour: reads are pure, hit counts accumulate in memory, and they reach
the database only on an explicit flush, a full buffer, the next `set_cached`, or
process exit.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from leadscout.db import init_db, session_scope
from leadscout.llm import cache as C
from leadscout.models import LLMCache

MODEL = "test-model"


@pytest.fixture(autouse=True)
def clean_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/cache.sqlite")
    monkeypatch.setattr("leadscout.db._engine", None)
    monkeypatch.setattr("leadscout.db._SessionFactory", None)
    from leadscout.config import get_settings

    get_settings.cache_clear()
    init_db()
    with C._lock:
        C._pending_hits.clear()
    yield
    with C._lock:
        C._pending_hits.clear()
    monkeypatch.setattr("leadscout.db._engine", None)
    monkeypatch.setattr("leadscout.db._SessionFactory", None)
    get_settings.cache_clear()


def _hit_count(model: str, prompt: str) -> int:
    key = C.cache_key(model, prompt)
    with session_scope() as s:
        row = s.get(LLMCache, key)
        return row.hit_count if row else -1


def test_a_read_does_not_write_the_hit_count():
    """The whole point of the task: reading must not touch the database."""
    C.set_cached(MODEL, "p", "response")
    assert _hit_count(MODEL, "p") == 0

    for _ in range(5):
        assert C.get_cached(MODEL, "p") == "response"

    assert _hit_count(MODEL, "p") == 0, "get_cached wrote to the database"
    assert C.pending_hits() == 5


def test_a_miss_writes_nothing_and_counts_nothing():
    assert C.get_cached(MODEL, "never stored") is None
    assert C.pending_hits() == 0
    with session_scope() as s:
        assert s.execute(select(LLMCache.key)).all() == []


def test_flush_writes_the_accumulated_count_in_one_go():
    C.set_cached(MODEL, "p", "response")
    for _ in range(3):
        C.get_cached(MODEL, "p")

    assert C.flush_hit_counts() == 3
    assert _hit_count(MODEL, "p") == 3
    assert C.pending_hits() == 0


def test_flush_is_idempotent():
    C.set_cached(MODEL, "p", "response")
    C.get_cached(MODEL, "p")
    C.flush_hit_counts()
    assert C.flush_hit_counts() == 0
    assert _hit_count(MODEL, "p") == 1


def test_counts_accumulate_across_flushes():
    C.set_cached(MODEL, "p", "response")
    C.get_cached(MODEL, "p")
    C.flush_hit_counts()
    C.get_cached(MODEL, "p")
    C.get_cached(MODEL, "p")
    C.flush_hit_counts()
    assert _hit_count(MODEL, "p") == 3


def test_count_hit_false_does_not_count_at_all():
    C.set_cached(MODEL, "p", "response")
    assert C.get_cached(MODEL, "p", count_hit=False) == "response"
    assert C.pending_hits() == 0
    C.flush_hit_counts()
    assert _hit_count(MODEL, "p") == 0


def test_the_buffer_auto_flushes_when_it_fills(monkeypatch):
    monkeypatch.setattr(C, "FLUSH_THRESHOLD", 4)
    C.set_cached(MODEL, "p", "response")
    for _ in range(3):
        C.get_cached(MODEL, "p")
    assert _hit_count(MODEL, "p") == 0, "should not have flushed yet"

    C.get_cached(MODEL, "p")            # the fourth trips the threshold
    assert C.pending_hits() == 0
    assert _hit_count(MODEL, "p") == 4


def test_set_cached_flushes_pending_counts_while_it_is_writing_anyway():
    C.set_cached(MODEL, "p", "response")
    C.get_cached(MODEL, "p")
    C.get_cached(MODEL, "p")
    assert _hit_count(MODEL, "p") == 0

    C.set_cached(MODEL, "other prompt", "another response")

    assert _hit_count(MODEL, "p") == 2
    assert C.pending_hits() == 0


def test_counts_are_tracked_per_key():
    C.set_cached(MODEL, "a", "ra")
    C.set_cached(MODEL, "b", "rb")
    C.get_cached(MODEL, "a")
    C.get_cached(MODEL, "a")
    C.get_cached(MODEL, "b")
    C.flush_hit_counts()
    assert _hit_count(MODEL, "a") == 2
    assert _hit_count(MODEL, "b") == 1


def test_a_count_for_a_row_deleted_since_the_read_is_dropped_quietly():
    """An evicted entry must not resurrect itself or raise on flush."""
    C.set_cached(MODEL, "p", "response")
    C.get_cached(MODEL, "p")
    with session_scope() as s:
        s.delete(s.get(LLMCache, C.cache_key(MODEL, "p")))

    assert C.flush_hit_counts() == 1     # counted as processed
    with session_scope() as s:
        assert s.get(LLMCache, C.cache_key(MODEL, "p")) is None


def test_set_cached_overwrites_the_response_without_resetting_hits():
    C.set_cached(MODEL, "p", "first")
    C.get_cached(MODEL, "p")
    C.flush_hit_counts()
    C.set_cached(MODEL, "p", "second")
    assert C.get_cached(MODEL, "p", count_hit=False) == "second"
    assert _hit_count(MODEL, "p") == 1


def test_a_read_issues_no_write_sql_at_all():
    """Stronger than checking the value: watch the actual statements.

    A commit on a clean session emits no INSERT/UPDATE/DELETE, so this asserts the
    read path is genuinely read-only rather than writing the same value back.
    """
    from sqlalchemy import event

    from leadscout.db import get_engine

    C.set_cached(MODEL, "p", "response")
    C.flush_hit_counts()

    statements: list[str] = []

    def record(conn, cursor, statement, params, context, executemany):
        statements.append(statement.strip().split()[0].upper())

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", record)
    try:
        C.get_cached(MODEL, "p")
        C.get_cached(MODEL, "p")
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert statements, "expected at least a SELECT"
    assert not any(v in statements for v in ("INSERT", "UPDATE", "DELETE")), statements
