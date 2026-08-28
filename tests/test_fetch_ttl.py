"""Fetch-cache freshness: `--max-age`, and the brief stating when it crawled.

Every network request is respx-mocked. The tests that matter most here are the
ones asserting that a *stale* cache is NOT silently re-fetched by default —
that default is what protects the cached crawls under data/companies/ from being
overwritten by an ordinary `leadscout brief` run.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
import respx
from httpx import Response

from leadscout.config import get_settings
from leadscout.research import fetch as F

PAGE = "<html><head><title>Acme</title></head><body>" + ("Acme runs a help center. " * 40) + "</body></html>"


@pytest.fixture()
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    F._robots_cache.clear()
    F._last_fetch_at.clear()
    yield tmp_path
    get_settings.cache_clear()


def _write_cache(url: str, *, age: timedelta) -> None:
    raw, txt = F.page_paths(url)
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_text("<html>cached</html>", encoding="utf-8")
    txt.write_text("cached body text that is definitely long enough", encoding="utf-8")
    when = (datetime.now(UTC) - age).timestamp()
    for p in (raw, txt):
        os.utime(p, (when, when))


# ------------------------------------------------------------ parse_max_age


@pytest.mark.parametrize(("value", "expected"), [
    ("30m", timedelta(minutes=30)),
    ("24h", timedelta(hours=24)),
    ("7d", timedelta(days=7)),
    ("2w", timedelta(weeks=2)),
    ("90", timedelta(seconds=90)),
    ("0", timedelta(0)),
    ("1.5d", timedelta(days=1.5)),
])
def test_parse_max_age_accepts_the_documented_forms(value, expected):
    assert F.parse_max_age(value) == expected


@pytest.mark.parametrize("value", ["", "   ", "never", "forever", "inf", None])
def test_no_max_age_means_keep_forever(value):
    """None is 'serve any cached page and label its age' — the default."""
    assert F.parse_max_age(value) is None


@pytest.mark.parametrize("value", ["soon", "7x", "-3d", "d", "--"])
def test_parse_max_age_rejects_nonsense(value):
    with pytest.raises(ValueError, match="invalid --max-age"):
        F.parse_max_age(value)


# ------------------------------------------------------------- cache serving


@respx.mock
def test_a_fresh_cache_entry_is_served_without_a_request(cache_dir):
    url = "https://acme.test/help"
    _write_cache(url, age=timedelta(hours=1))
    route = respx.get(url).mock(return_value=Response(200, text=PAGE))

    r = F.polite_fetch(url, max_age=timedelta(days=7))

    assert r.from_cache
    assert route.call_count == 0
    assert r.fetched_at is not None


@respx.mock
def test_a_stale_entry_is_kept_by_default_and_never_refetched(cache_dir):
    """The load-bearing test for HARD RULE 6.

    With no `--max-age`, a two-year-old cached page is still served. If this ever
    starts re-fetching, an ordinary `leadscout brief plausible.io` would overwrite
    the only offline fixtures this project has.
    """
    url = "https://acme.test/help"
    _write_cache(url, age=timedelta(days=730))
    route = respx.get(url).mock(return_value=Response(200, text=PAGE))

    r = F.polite_fetch(url)

    assert r.from_cache
    assert route.call_count == 0, "default max_age must never trigger a live request"
    assert r.is_stale
    assert r.age is not None and r.age > timedelta(days=700)


@respx.mock
def test_a_stale_entry_is_refetched_when_max_age_is_given(cache_dir):
    url = "https://acme.test/help"
    _write_cache(url, age=timedelta(days=90))
    respx.get("https://acme.test/robots.txt").mock(return_value=Response(404))
    route = respx.get(url).mock(return_value=Response(200, text=PAGE))

    r = F.polite_fetch(url, max_age=timedelta(days=7))

    assert route.call_count == 1
    assert not r.from_cache
    assert r.fetched_at is not None
    assert r.age < timedelta(minutes=1)


@respx.mock
def test_max_age_zero_always_refetches(cache_dir):
    url = "https://acme.test/help"
    _write_cache(url, age=timedelta(seconds=1))
    respx.get("https://acme.test/robots.txt").mock(return_value=Response(404))
    route = respx.get(url).mock(return_value=Response(200, text=PAGE))

    F.polite_fetch(url, max_age=timedelta(0))

    assert route.call_count == 1


@respx.mock
def test_cache_fetched_at_reports_the_crawl_time(cache_dir):
    url = "https://acme.test/help"
    _write_cache(url, age=timedelta(days=3))
    stamp = F.cache_fetched_at(url)
    assert stamp is not None
    assert timedelta(days=2, hours=23) < datetime.now(UTC) - stamp < timedelta(days=3, hours=1)


def test_cache_fetched_at_is_none_for_an_uncached_page(cache_dir):
    assert F.cache_fetched_at("https://never-crawled.test/") is None


# ------------------------------------------------------- brief states the date


def _fetched(days_ago: int) -> dict:
    return {"https://acme.test/": datetime.now(UTC) - timedelta(days=days_ago)}


def test_a_recent_crawl_is_dated_but_not_warned_about():
    from leadscout.research.brief import _describe_crawl_age

    note, warning = _describe_crawl_age(_fetched(3))
    assert "crawled" in note
    assert "3 days ago" in note
    assert warning is None


def test_a_stale_crawl_produces_an_unmissable_warning():
    from leadscout.research.brief import _describe_crawl_age

    note, warning = _describe_crawl_age(_fetched(120))
    assert "120 days ago" in note
    assert warning is not None
    assert "120 days old" in warning
    assert "--max-age" in warning, "the warning must say how to fix it"


def test_a_crawl_today_says_today():
    from leadscout.research.brief import _describe_crawl_age

    note, warning = _describe_crawl_age(_fetched(0))
    assert "today" in note
    assert warning is None


def test_a_crawl_spanning_days_reports_the_range():
    from leadscout.research.brief import _describe_crawl_age

    now = datetime.now(UTC)
    note, _ = _describe_crawl_age({
        "a": now - timedelta(days=5),
        "b": now - timedelta(days=2),
    })
    assert " to " in note


def test_undated_pages_do_not_crash_the_brief():
    from leadscout.research.brief import _describe_crawl_age

    note, warning = _describe_crawl_age({"a": None})
    assert note == "crawl date unknown"
    assert warning is None


# ------------------------------------------------------------- offline mode


@respx.mock
def test_offline_serves_a_cached_page(cache_dir):
    url = "https://acme.test/help"
    _write_cache(url, age=timedelta(days=400))
    route = respx.get(url).mock(return_value=Response(200, text=PAGE))

    r = F.polite_fetch(url, offline=True)

    assert r.ok and r.from_cache
    assert route.call_count == 0


@respx.mock
def test_offline_reports_a_miss_instead_of_fetching(cache_dir):
    """The guarantee: an uncached page opens no socket, not even for robots.txt."""
    catch_all = respx.route().mock(
        side_effect=AssertionError("offline mode made a request")
    )

    r = F.polite_fetch("https://acme.test/never-cached", offline=True)

    assert not r.ok
    assert r.error == "not cached (offline)"
    assert catch_all.call_count == 0


@respx.mock
def test_offline_beats_max_age_rather_than_refetching(cache_dir):
    """`--offline --max-age 1d` must not become a live fetch by the back door.

    Offline is a hard guarantee; max-age is a preference. When they disagree, the
    guarantee wins and the stale page is served with its age reported.
    """
    url = "https://acme.test/help"
    _write_cache(url, age=timedelta(days=90))
    route = respx.get(url).mock(return_value=Response(200, text=PAGE))

    r = F.polite_fetch(url, max_age=timedelta(days=1), offline=True)

    assert r.from_cache
    assert r.is_stale
    assert route.call_count == 0


@respx.mock
def test_crawl_company_offline_opens_no_sockets_at_all(cache_dir):
    _write_cache("https://acme.test", age=timedelta(days=10))
    _write_cache("https://acme.test/help", age=timedelta(days=10))
    catch_all = respx.route().mock(
        side_effect=AssertionError("offline crawl made a request")
    )

    results = F.crawl_company("acme.test", offline=True)

    assert catch_all.call_count == 0
    assert {r.url for r in results} == {"https://acme.test", "https://acme.test/help"}
    assert all(r.from_cache for r in results)


@respx.mock
def test_build_brief_offline_skips_github_enrichment(cache_dir, monkeypatch):
    """GitHub enrichment is a live api.github.com call, so offline must skip it."""
    monkeypatch.setenv("GITHUB_ENRICHMENT", "true")
    from leadscout.config import get_settings

    get_settings.cache_clear()

    _write_cache("https://acme.test", age=timedelta(days=2))
    catch_all = respx.route().mock(
        side_effect=AssertionError("offline brief made a request")
    )

    from leadscout.research.brief import build_brief

    res = build_brief("acme.test", use_llm=False, offline=True)

    assert catch_all.call_count == 0
    assert res.github is None
    get_settings.cache_clear()
