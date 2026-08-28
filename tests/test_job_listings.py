"""Tests for `research/jobs.py` — open support roles from embedded job boards.

Split the same way as the eval harness tests:

* **Fixture-independent** — synthetic payloads built inline, so the parser and the
  support/not-support decision are covered in CI, where `data/companies/` is absent.
* **Fixture-dependent** — the real Intercom crawl, which is the reason this module
  exists. These `skip` when the crawls are missing rather than passing vacuously.
"""

from __future__ import annotations

import json

import pytest

from leadscout.research.extract import verify_signals
from leadscout.research.jobs import (
    JobListing,
    detect_support_hiring,
    parse_job_listings,
    support_roles,
)


def _fixtures_root():
    from eval.dataset import REPO_ROOT
    return REPO_ROOT / "data" / "companies"


needs_fixtures = pytest.mark.skipif(
    not _fixtures_root().exists(), reason="cached crawls (data/companies/) are gitignored"
)


def _greenhouse(jobs: list[dict], *, escaped: bool) -> str:
    """A page embedding a Greenhouse board payload, as a framework would emit it."""
    payload = json.dumps({"jobs": jobs})
    if escaped:
        # server-rendered into a JS string: every quote arrives as \"
        payload = payload.replace('"', '\\"')
    return f"<html><body><script>self.__data.push([1,\"{payload}\"])</script></body></html>"


def _job(title: str, *, dept: str | None = "Customer Support", jid: int = 1) -> dict:
    job = {
        "id": jid,
        "title": title,
        "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{jid}",
        "location": {"name": "Berlin, Germany"},
    }
    if dept is not None:
        job["departments"] = [{"id": 7, "name": dept}]
    return job


# ------------------------------------------------------------------- parsing


@pytest.mark.parametrize("escaped", [True, False])
def test_parses_both_escaped_and_plain_payloads(escaped):
    html = _greenhouse([_job("Technical Support Engineer")], escaped=escaped)
    listings = parse_job_listings(html)
    assert [listing.title for listing in listings] == ["Technical Support Engineer"]
    assert listings[0].department == "Customer Support"
    assert listings[0].location == "Berlin, Germany"
    assert listings[0].url.startswith("https://job-boards.greenhouse.io/")


def test_field_order_does_not_matter():
    """The parser walks braces rather than matching one fixed-order regex, so a
    board that reorders or adds fields still parses."""
    job = {
        "departments": [{"name": "Customer Support"}],
        "extra": {"nested": {"noise": True}},
        "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/9",
        "title": "Customer Support Advocate",
    }
    listings = parse_job_listings(_greenhouse([job], escaped=True))
    assert [listing.title for listing in listings] == ["Customer Support Advocate"]


def test_page_with_no_job_board_yields_nothing():
    assert parse_job_listings("<html><body><h1>We are hiring!</h1></body></html>") == []
    assert parse_job_listings("") == []


def test_listing_whose_title_is_not_in_the_html_is_dropped():
    """The parse runs against an unescaped copy of the page. A title that is not
    verbatim in the page *as fetched* must never become an evidence quote."""
    html = _greenhouse([_job("Technical Support Engineer")], escaped=True)
    html = html.replace("Technical Support Engineer", "Technical Supp\\u0000rt Engineer")
    assert parse_job_listings(html) == []


def test_duplicate_requisitions_collapse_to_one_role():
    """Two reqs for the same title in two cities are one piece of evidence."""
    html = _greenhouse([
        _job("Technical Support Engineer", jid=1),
        _job("Technical Support Engineer", jid=2),
    ], escaped=True)
    assert len(parse_job_listings(html)) == 2      # two distinct requisitions
    assert len(support_roles(html)) == 1           # one piece of evidence


# ------------------------------------------------- what counts as support hiring


@pytest.mark.parametrize("dept", [
    "Customer Support", "Support", "Technical Support", "Customer Service",
    "Customer Experience", "Customer Care", "Helpdesk",
])
def test_support_departments_count(dept):
    assert JobListing("Some Role Title", "u", department=dept).is_support_role


@pytest.mark.parametrize("dept", [
    "Customer Success & Solutions", "Sales", "Engineering", "AI Group",
    "Marketing", "Product Design", "Revenue Operations",
])
def test_non_support_departments_do_not_count(dept):
    """Customer Success is the one that costs precision: Intercom files Solutions
    Architects and pre-sales Engagement Managers under it, and none of them are
    evidence that inbound ticket volume is growing."""
    assert not JobListing("Senior Solutions Engineer", "u", department=dept).is_support_role


def test_department_beats_title():
    """An engineer building a helpdesk product is not a support hire, and a support
    department's non-obvious title still is."""
    assert not JobListing(
        "Engineering Manager - AI Helpdesk", "u", department="Engineering"
    ).is_support_role
    assert JobListing("Escalations Lead", "u", department="Customer Support").is_support_role


@pytest.mark.parametrize("title,expected", [
    ("Customer Support Specialist", True),
    ("Technical Support Engineer", True),
    ("Head of Support", True),
    ("Customer Service Representative", True),
    ("Help Desk Analyst", True),
    ("Senior Solutions Engineer", False),
    ("Customer Success Manager", False),
    ("Engineering Manager - AI Helpdesk", False),
    ("Account Executive, MidMarket", False),
    ("Senior Product Engineer, AI", False),
])
def test_title_decides_only_when_no_department_is_declared(title, expected):
    assert JobListing(title, "u", department="").is_support_role is expected


# ------------------------------------------------------------------- signals


def test_detect_emits_verifiable_candidates():
    html = _greenhouse([
        _job("Technical Support Engineer", jid=1),
        _job("Account Executive, MidMarket", dept="Sales", jid=2),
    ], escaped=True)
    corpus = {"https://acme.com/careers": html}

    candidates = detect_support_hiring(corpus)
    assert [c.signal_type for c in candidates] == ["support_hiring"]
    assert candidates[0].evidence_quote == "Technical Support Engineer"
    assert candidates[0].source_url == "https://acme.com/careers"
    assert candidates[0].meta["department"] == "Customer Support"
    assert candidates[0].meta["job_url"].endswith("/jobs/1")

    # and it survives the fail-closed verifier against the same HTML
    verified = verify_signals(candidates, corpus)
    assert [c.evidence_quote for c in verified] == ["Technical Support Engineer"]
    assert verified[0].verification == "verbatim"


def test_a_title_too_short_to_verify_is_dropped_not_padded():
    """MIN_QUOTE_CHARS exists so a trivially short string cannot match by accident.
    A job title below it is dropped by the verifier rather than being padded out."""
    corpus = {"u": _greenhouse([_job("Support")], escaped=True)}
    assert [c.evidence_quote for c in detect_support_hiring(corpus)] == ["Support"]
    assert verify_signals(detect_support_hiring(corpus), corpus) == []


def test_no_signals_from_a_page_with_no_board():
    assert detect_support_hiring({"u": "<html>Careers at Acme</html>"}) == []


# ------------------------------------------------------------ against the crawls


@needs_fixtures
def test_intercom_careers_yields_exactly_the_customer_support_roles():
    """The finding this module was written for: the requisitions were in the cache
    all along, inside a script tag the text cleaner strips."""
    root = _fixtures_root()
    html = (root / "intercom.com/raw/careers.html").read_text(
        encoding="utf-8", errors="ignore")
    text = (root / "intercom.com/raw/careers.txt").read_text(
        encoding="utf-8", errors="ignore")

    assert len(parse_job_listings(html)) > 50, "the embedded board should be large"
    assert sorted(role.title for role in support_roles(html)) == [
        "Manager, Customer Support",
        "Technical Support Engineer",
        "Technical Support Specialist",
    ]
    # none of them reachable from the cleaned prose, which is why this exists
    for role in support_roles(html):
        assert role.title not in text


@needs_fixtures
def test_no_other_cached_page_produces_a_support_role():
    """Precision across the whole corpus: 24 of the 26 cached pages embed no job
    board, and the detector must stay silent on every one of them."""
    root = _fixtures_root()
    noisy = {
        str(p.relative_to(root)): [role.title for role in support_roles(
            p.read_text(encoding="utf-8", errors="ignore"))]
        for p in sorted(root.glob("*/raw/*.html"))
    }
    assert {k: v for k, v in noisy.items() if v} == {
        "intercom.com/raw/careers.html": [
            "Manager, Customer Support",
            "Technical Support Engineer",
            "Technical Support Specialist",
        ],
        "intercom.com/raw/jobs.html": [
            "Manager, Customer Support",
            "Technical Support Engineer",
            "Technical Support Specialist",
        ],
    }
