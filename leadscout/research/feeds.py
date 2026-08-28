"""Product-launch detection via RSS/Atom feeds (compliant — the site's own feed).

Shipping outpaces documentation, documentation gaps land on support. A recent feed
entry that **announces something the company shipped** becomes a dated `docs_lagging`
signal (title as the verbatim quote, feed URL as source, recency in days), verified
against the raw feed XML (fail-closed). Stdlib XML parsing (no new deps); tries a few
common feed paths and stops at the first hit.

Most `/feed` URLs point at a marketing blog rather than a changelog, so "recent entry"
and "shipping event" are not the same thing — see `is_shipping_event`, which exists
because `eval/` caught the difference reaching a real brief.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

from ..logging import get_logger
from .extract import RAG, SignalCandidate
from .fetch import canonical_url, normalize_domain, polite_fetch

log = get_logger(__name__)

_FEED_PATHS = ["/feed", "/rss.xml", "/blog/rss.xml", "/feed.xml", "/atom.xml", "/blog/feed", "/changelog.xml"]
_RECENT_DAYS = 180

# A recent feed entry is not, by itself, evidence that a company ships faster than it
# documents. Most companies point `/feed` at a marketing blog, and `eval/` measured
# what taking every entry costs: on intercom.com/blog/feed the detector emitted five
# `docs_lagging` signals, of which one was a product announcement and the other four
# were "The 9 best tools for your early-stage startup tech stack in 2026", "Doing the
# right thing when things go wrong", "How to measure the customer experience as AI
# scales" and a how-to about release processes. Three of them reached a real brief as
# verified evidence that Intercom's docs lag its product.
#
# Same rule as the funding guard in extract.py, for the same reason: the claim needs a
# word that can only mean the thing. `docs_lagging` claims a *shipping event*, so the
# title has to announce one. "introduction" is not "introducing" and "every time you
# ship" is not "shipped" — the boundaries are deliberate.
_SHIPPING_ANNOUNCEMENT = re.compile(
    r"\b(announcing|announces|announced|introducing|introduces|"
    r"launching|launches|launched|releasing|releases|released|release notes|"
    r"now available|generally available|out now|rolling out|"
    r"now in (?:beta|preview|early access|general availability)|"
    r"what'?s new|new in|shipped|ships today|v\d+\.\d+)\b",
    re.IGNORECASE,
)


def is_shipping_event(title: str) -> bool:
    """True when a feed entry's title announces something the company shipped.

    Deliberately misses announcements phrased without an announcing word —
    "Extending Fin as the most open Agent platform" is a product post and does not
    match. That is recall left on the table on purpose: a missed signal costs one
    opportunity, while a marketing listicle quoted in a brief as evidence about the
    prospect's engineering velocity costs the brief.
    """
    return bool(_SHIPPING_ANNOUNCEMENT.search(title or ""))


def launches_from_feed(
    feed_url: str,
    xml_text: str,
    *,
    max_entries: int = 5,
    recent_days: int | None = _RECENT_DAYS,
) -> list[SignalCandidate]:
    """Dated `docs_lagging` candidates from one already-fetched feed document.

    Split out from `detect_product_launches` so it can be scored without a fetch
    layer: `eval/` calls it directly on the cached feed XML.

    `recent_days=None` disables the recency filter. The harness passes None on
    purpose — a labelled dataset whose expected signals expire as the fixtures age
    would make the CI baseline drift with the calendar rather than with the code.
    What is measured is which entries the detector treats as shipping evidence; when
    it runs for real, recency still applies.
    """
    from .extract import verify_signals

    candidates: list[SignalCandidate] = []
    for title, date in parse_feed(xml_text)[:max_entries]:
        recency = days_ago(date)
        if recent_days is not None and recency is not None and recency > recent_days:
            continue
        if not is_shipping_event(title):
            log.info("feeds: not a shipping announcement, skipped: %s", title[:80])
            continue
        candidates.append(SignalCandidate(
            signal_type="docs_lagging", evidence_quote=title, source_url=feed_url,
            confidence=0.5, mapped_project=RAG, recency_days=recency,
        ))
    return verify_signals(candidates, {feed_url: xml_text})


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed(xml_text: str) -> list[tuple[str, str]]:
    """Return [(title, date_str)] for RSS <item> and Atom <entry> elements."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out: list[tuple[str, str]] = []
    for el in root.iter():
        if _localname(el.tag) not in ("item", "entry"):
            continue
        title, date = "", ""
        for child in el:
            ln = _localname(child.tag)
            if ln == "title" and child.text:
                title = child.text.strip()
            elif ln in ("pubdate", "published", "updated", "date") and child.text and not date:
                date = child.text.strip()
        if title:
            out.append((title, date))
    return out


def days_ago(date_str: str) -> int | None:
    if not date_str:
        return None
    dt = None
    try:
        dt = parsedate_to_datetime(date_str)   # RFC-822 (RSS pubDate)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))  # ISO-8601 (Atom)
        except ValueError:
            return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return (datetime.now(UTC) - dt).days


def detect_product_launches(
    domain: str,
    *,
    max_entries: int = 5,
    use_cache: bool = True,
    max_age: timedelta | None = None,
    offline: bool = False,
) -> list[SignalCandidate]:
    """Fetch the company's feed and emit dated docs_lagging signals for recent entries."""
    domain = normalize_domain(domain)
    base = canonical_url(domain)
    feed_url, xml_text, entries = "", "", []
    for path in _FEED_PATHS:
        r = polite_fetch(base + path, use_cache=use_cache, max_age=max_age, offline=offline)
        if r.status == 200 and ("<item" in r.html.lower() or "<entry" in r.html.lower()):
            parsed = parse_feed(r.html)
            if parsed:
                feed_url, xml_text, entries = r.url, r.html, parsed
                break
    if not entries:
        return []

    verified = launches_from_feed(feed_url, xml_text, max_entries=max_entries)
    log.info("feeds: %d recent launch entries for %s", len(verified), domain)
    return verified
