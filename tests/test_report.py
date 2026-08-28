"""`leadscout report <domain>` — the standalone HTML brief sent to a prospect.

Two things matter here and are tested hardest: the file must be inert (it loads
nothing when opened, so opening it cannot report back to anyone), and every
evidence quote must be one click from the page it was verified against.
"""

from __future__ import annotations

import re

import pytest

from leadscout.db import init_db, session_scope
from leadscout.models import Brief, Company, Score, Signal
from leadscout.report import NoBriefError, build_report

DOMAIN = "acme.test"


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/r.sqlite")
    monkeypatch.setattr("leadscout.db._engine", None)
    monkeypatch.setattr("leadscout.db._SessionFactory", None)
    from leadscout.config import get_settings

    get_settings.cache_clear()
    init_db()
    yield tmp_path
    monkeypatch.setattr("leadscout.db._engine", None)
    monkeypatch.setattr("leadscout.db._SessionFactory", None)
    get_settings.cache_clear()


def _seed(*, quote: str = "We are hiring 4 support engineers this quarter.", anti: bool = False):
    with session_scope() as s:
        s.add(Company(domain=DOMAIN, name="Acme Billing"))
        s.add(Brief(
            domain=DOMAIN,
            bottleneck="Support volume is growing faster than the team.",
            wedge="A RAG bot over the public help centre.",
            cost_estimate="≈ $57,750/yr in deflectable support load",
            readiness_qualitative="high",
        ))
        s.add(Score(domain=DOMAIN, total=72,
                    factor_breakdown='{"signal_strength": 0.8, "docs": 0.6}',
                    estimated_value_band="$5k-15k"))
        s.add(Signal(
            domain=DOMAIN, signal_type="support_hiring", evidence_quote=quote,
            source_url=f"https://{DOMAIN}/careers", confidence=0.75,
            verification="verbatim",
        ))
        s.add(Signal(
            domain=DOMAIN, signal_type="help_center",
            evidence_quote="Browse articles in our knowledge base.",
            source_url=f"https://{DOMAIN}/help", confidence=0.7, verification="verbatim",
        ))
        if anti:
            s.add(Signal(
                domain=DOMAIN, signal_type="ai_native",
                evidence_quote="Our AI-powered platform does it all.",
                source_url=f"https://{DOMAIN}/", confidence=0.6, verification="verbatim",
            ))


# ------------------------------------------------------------------- basics


def test_report_requires_a_brief_first():
    with pytest.raises(NoBriefError, match="Run `leadscout brief"):
        build_report(DOMAIN)


def test_report_writes_a_single_html_file(db):
    _seed()
    res = build_report(DOMAIN)
    assert res.html_path.endswith("brief.html")
    doc = open(res.html_path, encoding="utf-8").read()
    assert doc.startswith("<!doctype html>")
    assert doc.rstrip().endswith("</html>")
    assert res.company_name == "Acme Billing"
    assert res.n_signals == 2


def test_report_honours_an_explicit_out_path(db, tmp_path):
    _seed()
    target = tmp_path / "sub" / "custom.html"
    res = build_report(DOMAIN, out_path=target)
    assert res.html_path == str(target)
    assert target.exists()


# ------------------------------------------------- the file must be inert


def test_the_document_loads_nothing_from_the_network(db):
    """No scripts, no stylesheets, no fonts, no images, no analytics.

    A document that reports on someone's company should not also report on them
    reading it, and it has to render on a laptop with no connectivity.
    """
    _seed()
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read().lower()

    assert "<script" not in doc
    assert "<link" not in doc
    assert "<img" not in doc
    assert "<iframe" not in doc
    assert "@import" not in doc
    assert "src=" not in doc
    assert "url(" not in doc, "no remote or embedded resource fetches in CSS"
    assert "@font-face" not in doc


def test_every_href_is_an_evidence_source_not_a_subresource(db):
    _seed(anti=True)
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()
    hrefs = re.findall(r'href="([^"]+)"', doc)
    assert hrefs, "expected the evidence links"
    for href in hrefs:
        assert href.startswith(f"https://{DOMAIN}"), href


def test_the_style_is_inlined_not_linked(db):
    _seed()
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()
    assert "<style>" in doc
    assert "font-family:" in doc.replace(" ", "").replace("font-family :", "font-family:")


# --------------------------------------------------------- content fidelity


def test_the_brief_content_is_all_there(db):
    _seed()
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()
    assert "Acme Billing" in doc
    assert "Support volume is growing faster than the team." in doc
    assert "A RAG bot over the public help centre." in doc
    assert "57,750" in doc
    assert "high" in doc
    assert "72" in doc
    assert "$5k-15k" in doc


def test_each_quote_links_to_the_page_it_was_verified_against(db):
    _seed()
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()
    assert "We are hiring 4 support engineers this quarter." in doc
    assert f'href="https://{DOMAIN}/careers"' in doc
    assert "Browse articles in our knowledge base." in doc
    assert f'href="https://{DOMAIN}/help"' in doc


def test_anti_signals_are_shown_separately(db):
    _seed(anti=True)
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()
    assert "Anti-signals" in doc
    assert "Our AI-powered platform does it all." in doc
    # the anti-signal must not be counted as a positive claim
    assert build_report(DOMAIN).n_signals == 2


def test_a_brief_with_no_signals_says_so_rather_than_looking_empty(db):
    with session_scope() as s:
        s.add(Company(domain=DOMAIN, name="Acme"))
        s.add(Brief(domain=DOMAIN, bottleneck="Nothing verified.", wedge="",
                    cost_estimate="", readiness_qualitative="low"))
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()
    assert "No positive support-deflection signals passed verification." in doc


# ------------------------------------------------------------------ escaping


def test_html_in_a_crawled_quote_cannot_restructure_the_page(db):
    """Quotes are third-party text. A stray tag must render as text, not markup."""
    _seed(quote='We use <script>alert("x")</script> & "smart" tooling for support.')
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()

    assert "<script>" not in doc
    assert "&lt;script&gt;" in doc
    assert "&amp;" in doc
    assert doc.count("<html") == 1


def test_a_company_name_with_markup_is_escaped_in_the_title(db):
    with session_scope() as s:
        s.add(Company(domain=DOMAIN, name="<b>Acme</b>"))
        s.add(Brief(domain=DOMAIN, bottleneck="x", wedge="y",
                    cost_estimate="", readiness_qualitative="low"))
    doc = open(build_report(DOMAIN).html_path, encoding="utf-8").read()
    assert "<b>Acme</b>" not in doc
    assert "&lt;b&gt;Acme&lt;/b&gt;" in doc


def test_a_missing_company_name_falls_back_to_the_domain(db):
    with session_scope() as s:
        s.add(Brief(domain=DOMAIN, bottleneck="x", wedge="y",
                    cost_estimate="", readiness_qualitative="low"))
    assert build_report(DOMAIN).company_name == DOMAIN


# --------------------------------------------------------------- no crawling


def test_building_a_report_makes_no_http_request(db):
    """The document a prospect receives must not be able to trigger a crawl."""
    import respx

    _seed()
    with respx.mock(assert_all_called=False) as mock:
        catch_all = mock.route().mock(side_effect=AssertionError("report made a request"))
        build_report(DOMAIN)
        assert catch_all.call_count == 0
