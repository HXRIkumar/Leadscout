"""Company-name extraction against the five cached crawls (NIGHT_BUILD task 2).

The old implementation was `domain.split(".")[0].capitalize()`, which addressed
Help Scout as "Helpscout" in a document sent to them.
"""

from pathlib import Path

import pytest

from leadscout.research.brief import _company_name

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "data" / "companies"

# domain -> (old naive result, correct name)
CACHED = {
    "plausible.io": ("Plausible", "Plausible Analytics"),
    "tailscale.com": ("Tailscale", "Tailscale"),
    "intercom.com": ("Intercom", "Intercom"),
    "gorgias.com": ("Gorgias", "Gorgias"),
    "helpscout.com": ("Helpscout", "Help Scout"),
}
# The two the old code got wrong.
IMPROVED = {"plausible.io", "helpscout.com"}


def _cached_pages(domain: str) -> dict[str, str]:
    raw = FIXTURES / domain / "raw"
    if not raw.is_dir():
        pytest.skip(f"cached crawl for {domain} not present")
    pages = {}
    for f in sorted(raw.glob("*.html")):
        url = f"https://{domain}/" if f.stem == "home" else f"https://{domain}/{f.stem}"
        pages[url] = f.read_text(errors="replace")
    return pages


@pytest.mark.parametrize("domain", sorted(CACHED))
def test_cached_crawls_yield_the_real_company_name(domain):
    _old, expected = CACHED[domain]
    assert _company_name(domain, _cached_pages(domain)) == expected


@pytest.mark.parametrize("domain", sorted(IMPROVED))
def test_improvement_over_the_naive_domain_split(domain):
    old, expected = CACHED[domain]
    name = _company_name(domain, _cached_pages(domain))
    assert name != old
    assert name == expected


def test_og_site_name_wins():
    html = ('<html><head><meta property="og:site_name" content="Plausible Analytics"/>'
            "<title>Something Else Entirely</title></head><body/></html>")
    assert _company_name("plausible.io", {"https://plausible.io/": html}) == "Plausible Analytics"


def test_title_suffixes_are_stripped():
    for title, expected in [
        ("Acme | Pricing", "Acme"),
        ("Acme - Home", "Acme"),
        ("Pricing | Acme", "Acme"),
        ("Acme: Customer Service Software", "Acme"),
        ("Acme — the better way", "Acme"),
    ]:
        html = f"<html><head><title>{title}</title></head><body/></html>"
        assert _company_name("acme.com", {"https://acme.com/": html}) == expected, title


def test_title_tagline_is_never_mistaken_for_the_company():
    """No segment matches the domain, so we fall back rather than ship a tagline."""
    html = "<html><head><title>The best way to talk to customers</title></head><body/></html>"
    assert _company_name("acme.com", {"https://acme.com/": html}) == "Acme"


def test_schema_org_organization_used_when_title_is_unusable():
    html = (
        "<html><head><title>The best way to talk to customers</title>"
        '<script type="application/ld+json">'
        '{"@context":"https://schema.org","@graph":['
        '{"@type":"WebSite","name":"Website"},'
        '{"@type":"Organization","name":"Acme Software"}]}'
        "</script></head><body/></html>"
    )
    assert _company_name("acme.com", {"https://acme.com/": html}) == "Acme Software"


def test_body_svg_titles_are_ignored():
    """helpscout.com has <title>Follow us on X / Twitter</title> inside body SVGs."""
    html = (
        "<html><head><title>Help Scout: Customer Service Software</title></head>"
        "<body><svg><title>Follow us on X / Twitter</title></svg></body></html>"
    )
    assert _company_name("helpscout.com", {"https://helpscout.com/": html}) == "Help Scout"


def test_homepage_is_preferred_over_deep_pages():
    deep = "<html><head><title>Careers at Acme Robotics</title></head><body/></html>"
    home = "<html><head><title>Acme Robotics | Warehouse automation</title></head><body/></html>"
    pages = {"https://acme.com/careers/openings": deep, "https://acme.com/": home}
    assert _company_name("acme.com", pages) == "Acme Robotics"


def test_corporate_suffix_stripped():
    html = ('<html><head><meta property="og:site_name" content="Intercom, Inc."/></head>'
            "<body/></html>")
    assert _company_name("intercom.com", {"https://intercom.com/": html}) == "Intercom"


def test_prefixed_domain_still_matches_the_brand():
    html = "<html><head><title>Calendly | Scheduling automation</title></head><body/></html>"
    assert _company_name("getcalendly.com", {"https://getcalendly.com/": html}) == "Calendly"


def test_no_html_falls_back_to_domain_root():
    assert _company_name("acme.com", {}) == "Acme"
    assert _company_name("acme.com", {"https://acme.com/": ""}) == "Acme"
