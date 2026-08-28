"""Brief composer — the Week-1 deliverable (SPEC §5.2 W1).

`brief <url>` -> evidence-verified diagnosis + costed pain. Every claim carries a
verbatim quote + source URL that fails closed. Persists company, artifacts,
verified signals, and the brief to SQLite, and writes data/companies/<domain>/brief.md.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from ..db import init_db, session_scope
from ..diagnose import CostEstimate, Diagnosis, diagnose, estimate_cost
from ..intelligence.scorer import ScoreResult, opportunity_score
from ..kernel import Kernel, load_kernel
from ..logging import RunLog, get_logger
from ..models import Artifact, Brief, Company, Score, Signal
from .docquality import DocQuality, assess_docs
from .extract import SignalCandidate, extract_signals, top_per_type, verify_signals
from .feeds import detect_product_launches
from .fetch import STALE_AFTER, FetchResult, crawl_company, normalize_domain, page_paths
from .github import GitHubProfile
from .github import enrich as enrich_github
from .jobs import detect_support_hiring
from .links import research_links
from .techstack import detect_widgets

log = get_logger(__name__)


@dataclass
class BriefResult:
    domain: str
    company_name: str
    brief_path: str
    diagnosis: Diagnosis
    cost: CostEstimate
    signals: list[SignalCandidate]
    score: ScoreResult | None = None
    doc_quality: DocQuality | None = None
    github: GitHubProfile | None = None
    pages: list[str] = field(default_factory=list)
    runlog: RunLog | None = None
    crawl_note: str = ""          # e.g. "crawled 2026-07-06 (53 days ago)"
    crawl_stale: bool = False     # older than fetch.STALE_AFTER


# --- company naming -------------------------------------------------------
# A prospect-facing document must not address a company by a mangled name
# ("Helpscout"). Preference order: the site's own declared og:site_name, then a
# <title> segment that provably matches the domain, then a schema.org
# Organization name, then the domain root. Titles mix the brand with a tagline
# ("The Conversational AI platform for Ecommerce | Gorgias"), so a title segment
# is only believed when it matches the domain root — otherwise we would ship a
# tagline as the company name. Declared fields (og:site_name, schema.org) need no
# such check: the site stated them itself.

_TITLE_SEPARATORS = re.compile(r"\s*[|\u2013\u2014\u00b7\u2022:\u00bb>]\s*|\s+-\s+")
_CORP_SUFFIX = re.compile(
    r"[,\s]+(?:inc|inc\.|llc|l\.l\.c\.|ltd|ltd\.|limited|gmbh|b\.v\.|bv|oy|ab|plc|corp|corp\.|"
    r"corporation|co\.|s\.a\.|pty|pte)\.?$",
    re.I,
)
# Domain roots are often prefixed for availability; strip before matching.
_DOMAIN_PREFIXES = ("get", "try", "use", "join", "my", "the", "go")


def _clean_name(raw: str) -> str:
    name = html_lib.unescape(raw or "").strip().strip("\u00ab\u00bb\"'\u2018\u2019\u201c\u201d")
    name = re.sub(r"\s+", " ", name)
    name = _CORP_SUFFIX.sub("", name).strip(" ,-\u2013\u2014")
    return name if 1 < len(name) <= 60 else ""


def _domain_roots(domain: str) -> set[str]:
    root = re.sub(r"[^a-z0-9]", "", domain.split(".")[0].lower())
    roots = {root}
    for pre in _DOMAIN_PREFIXES:
        if root.startswith(pre) and len(root) > len(pre) + 2:
            roots.add(root[len(pre):])
    return {r for r in roots if len(r) >= 3}


def _matches_domain(name: str, roots: set[str]) -> bool:
    squashed = re.sub(r"[^a-z0-9]", "", name.lower())
    return bool(squashed) and any(r in squashed or squashed in r for r in roots)


def _head_html(html: str) -> str:
    """Only the <head>. helpscout.com has <title>Follow us on X / Twitter</title>
    inside inline SVGs in the body, which would otherwise win."""
    low = html.lower()
    end = low.find("</head>")
    return html[:end] if end != -1 else html[:20000]


def _og_site_name(html: str) -> str:
    for pat in (
        r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:site_name["\']',
    ):
        m = re.search(pat, html, re.I)
        if m:
            return _clean_name(m.group(1))
    return ""


def _title_name(html: str, roots: set[str]) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", _head_html(html), re.I | re.S)
    if not m:
        return ""
    for segment in _TITLE_SEPARATORS.split(html_lib.unescape(m.group(1))):
        name = _clean_name(segment)
        if name and len(name.split()) <= 5 and _matches_domain(name, roots):
            return name
    return ""


def _schema_org_name(html: str) -> str:
    for m in re.finditer(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.I | re.S
    ):
        try:
            data = json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            continue
        for node in _ld_nodes(data):
            types = node.get("@type") or ""
            types = types if isinstance(types, list) else [types]
            if any(str(t).lower() == "organization" for t in types):
                name = _clean_name(str(node.get("name") or ""))
                if name:
                    return name
    return ""


def _ld_nodes(data) -> list[dict]:
    if isinstance(data, dict):
        nodes = [data]
        for key in ("@graph", "publisher", "author", "provider"):
            nodes += _ld_nodes(data.get(key))
        return nodes
    if isinstance(data, list):
        return [n for item in data for n in _ld_nodes(item)]
    return []


def _company_name(domain: str, html_by_url: dict[str, str]) -> str:
    """Best available company name, homepage first. Never fabricates: falls back
    to the domain root when nothing on the site states a name we can trust."""
    roots = _domain_roots(domain)
    # homepage first: shortest path is the closest thing to "/"
    pages = sorted(html_by_url.items(), key=lambda kv: len(urlparse(kv[0]).path.rstrip("/")))
    for _url, html in pages:
        if not html:
            continue
        for candidate in (_og_site_name(html), _title_name(html, roots), _schema_org_name(html)):
            if candidate:
                return candidate
    return domain.split(".")[0].capitalize()


def build_brief(
    url: str,
    *,
    use_cache: bool = True,
    use_llm: bool = True,
    kernel: Kernel | None = None,
    max_age: timedelta | None = None,
    offline: bool = False,
) -> BriefResult:
    init_db()
    kernel = kernel or load_kernel()
    domain = normalize_domain(url)
    runlog = RunLog(run=f"brief_{domain}")

    # 1) research: polite crawl
    results: list[FetchResult] = crawl_company(
        domain, use_cache=use_cache, max_age=max_age, offline=offline
    )
    runlog.pages_fetched = sum(1 for r in results if not r.from_cache)
    runlog.pages_from_cache = sum(1 for r in results if r.from_cache)
    if not results:
        runlog.error("no pages fetched (site unreachable, blocked, or JS-only)")

    corpus: dict[str, str] = {r.url: r.clean_text for r in results if r.clean_text}
    # when each page was actually retrieved, so the brief can date its own evidence
    fetched_at: dict[str, datetime | None] = {
        r.url: r.fetched_at for r in results if r.clean_text
    }

    # 2) extract + verify signals (fail-closed)
    signals = extract_signals(corpus, kernel, runlog, prefer_llm=use_llm)

    # 2b) tech-stack detection from raw HTML (compliant; verified against the HTML)
    html_corpus = {r.url: r.html for r in results if r.html}
    widget_signals = verify_signals(detect_widgets(results), html_corpus, runlog)
    seen = {(s.signal_type, s.evidence_quote) for s in signals}
    for w in widget_signals:
        if (w.signal_type, w.evidence_quote) not in seen:
            seen.add((w.signal_type, w.evidence_quote))
            signals.append(w)

    # 2bb) open support roles from job-board payloads embedded in the same HTML.
    # The cleaned text drops script tags, so a careers page reads as a culture page
    # and the keyword rule finds nothing; the requisitions are in the markup.
    for hs in verify_signals(detect_support_hiring(html_corpus), html_corpus, runlog):
        key = (hs.signal_type, hs.evidence_quote)
        if key not in seen:
            seen.add(key)
            signals.append(hs)

    # 2c) product-launch detection via RSS/Atom feed (compliant; dated signals)
    for ls in detect_product_launches(domain, use_cache=use_cache, max_age=max_age,
                                      offline=offline):
        key = (ls.signal_type, ls.evidence_quote)
        if key not in seen:
            seen.add(key)
            signals.append(ls)
    signals.sort(key=lambda s: s.confidence, reverse=True)

    # 3) cost-of-problem (A5) — computed first so the diagnosis can cite ROI
    cost = estimate_cost(signals, kernel)

    # 4) diagnose (A4) — consultant-grade, grounded in verified signals + cost
    company_name = _company_name(domain, html_corpus)
    dx = diagnose(signals, kernel, company_name=company_name, cost=cost, use_llm=use_llm)

    # 5) opportunity score (explainable, deterministic) for triage/ranking
    score = opportunity_score(signals, kernel.offer.archetype, disqualified=dx.disqualified)

    # 5b) documentation coverage (RAG deflection potential), from fetched docs
    doc_quality = assess_docs(corpus)

    # 5c) GitHub engineering-context enrichment (compliant official API; facts-only)
    from ..config import get_settings as _gs
    # GitHub enrichment is a live api.github.com call, so offline means skip it.
    github = (
        enrich_github(domain, company_name)
        if (_gs().github_enrichment and not offline) else None
    )

    # 6) compose markdown (the crawl age is surfaced to the CLI too, not just the file)
    crawl_note, stale_warning = _describe_crawl_age(fetched_at)
    crawl_stale = stale_warning is not None
    md = _compose_markdown(domain, company_name, kernel, dx, cost, score, doc_quality, github,
                           signals, list(corpus.keys()), runlog, fetched_at)
    from ..config import get_settings
    brief_path = get_settings().data_path / "companies" / domain / "brief.md"
    brief_path.parent.mkdir(parents=True, exist_ok=True)
    brief_path.write_text(md, encoding="utf-8")

    # 7) persist
    _persist(domain, company_name, kernel, dx, cost, score, signals, results, str(brief_path))

    runlog.write()
    return BriefResult(
        domain=domain, company_name=company_name, brief_path=str(brief_path),
        diagnosis=dx, cost=cost, signals=signals, score=score, doc_quality=doc_quality,
        github=github, pages=list(corpus.keys()), runlog=runlog,
        crawl_note=crawl_note, crawl_stale=crawl_stale,
    )


def _persist(domain, company_name, kernel, dx, cost, score, signals, results, brief_path) -> None:
    now = datetime.now(UTC)
    with session_scope() as s:
        company = s.get(Company, domain)
        if company is None:
            company = Company(domain=domain, first_seen=now)
            s.add(company)
        company.name = company_name
        company.last_crawled = now
        company.disqualified_reason = dx.disqualify_reason or None
        sources = ",".join(sorted({"site"}))
        company.sources_seen = sources

        # artifacts (idempotent-ish: replace by url within this run is overkill; add fresh)
        existing_urls = {a.url for a in s.query(Artifact).filter(Artifact.domain == domain).all()}
        for r in results:
            if r.url in existing_urls:
                continue
            raw_p, txt_p = page_paths(r.url)
            s.add(Artifact(domain=domain, source="site", url=r.url,
                           raw_path=str(raw_p), clean_text_path=str(txt_p), fetched_at=now))

        # scores: keep one latest opportunity score per domain (for ranking)
        for old_sc in s.query(Score).filter(Score.domain == domain).all():
            s.delete(old_sc)
        s.add(Score(domain=domain, total=score.total,
                    factor_breakdown=json.dumps(score.factor_breakdown),
                    estimated_value_band=score.estimated_value_band, scored_at=now))

        # signals: clear prior signals for this domain and rewrite verified set
        for old in s.query(Signal).filter(Signal.domain == domain).all():
            s.delete(old)
        for sig in signals:
            s.add(Signal(
                domain=domain, signal_type=sig.signal_type, evidence_quote=sig.evidence_quote,
                source_url=sig.source_url, confidence=sig.confidence,
                mapped_project=sig.mapped_project, verification=sig.verification, extracted_at=now,
            ))

        # brief row
        s.add(Brief(
            domain=domain, bottleneck=dx.bottleneck, wedge=dx.wedge,
            cost_estimate=cost.headline, readiness_qualitative=dx.readiness_qualitative,
            brief_path=brief_path, created_at=now,
        ))


def _describe_crawl_age(fetched_at: dict) -> tuple[str, str | None]:
    """(inline sentence for the header, warning line or None).

    The crawl date goes in the header, next to the generation date, because those
    two being months apart is the single most misleading thing a brief can hide:
    the document looks like today's research and the evidence in it may not be.
    """
    stamps = [t for t in fetched_at.values() if t is not None]
    if not stamps:
        return "crawl date unknown", None

    oldest, newest = min(stamps), max(stamps)
    now = datetime.now(UTC)
    age = now - oldest
    days = age.days

    if oldest.date() == newest.date():
        when = f"crawled {oldest.strftime('%Y-%m-%d')}"
    else:
        when = (f"crawled {oldest.strftime('%Y-%m-%d')} to "
                f"{newest.strftime('%Y-%m-%d')}")

    if days == 0:
        return f"{when} (today)", None
    ago = f"{days} day{'s' if days != 1 else ''} ago"
    if age <= STALE_AFTER:
        return f"{when} ({ago})", None

    old = f"{days} day{'s' if days != 1 else ''} old"
    return (
        f"{when} — **{ago}**",
        f"> ⚠️ **The evidence below is {old}.** Every quote was verified against "
        f"pages crawled on {oldest.strftime('%Y-%m-%d')}, not against the site as "
        f"it stands today. Headcount, pricing, job postings and product claims may "
        f"all have changed since. Re-run with `--max-age {max(1, days // 2)}d` to "
        f"refresh the crawl before sending this to anyone.",
    )


def _compose_markdown(domain, company_name, kernel, dx, cost, score, doc_quality, github, signals, pages, runlog, fetched_at=None) -> str:
    # Everything extracted is persisted; a document prints the strongest few of each
    # type so it stays readable (extract.MAX_SHOWN_PER_TYPE).
    signals = top_per_type(signals)
    today = datetime.now(UTC).strftime("%Y-%m-%d")
    fetched_at = fetched_at or {}
    crawl_note, stale_warning = _describe_crawl_age(fetched_at)
    positives = [s for s in signals if not s.is_anti_signal]
    anti = [s for s in signals if s.is_anti_signal]

    lines: list[str] = []
    lines.append(f"# Brief — {company_name} (`{domain}`)")
    lines.append("")
    lines.append(f"*Generated {today} · sources {crawl_note} · LeadScout v2 · "
                 f"niche: support-deflection · "
                 f"offer: {kernel.offer.headline_number}, {kernel.offer.pilot.price}/{kernel.offer.pilot.weeks}wk*")
    lines.append("")
    if stale_warning:
        lines.append(stale_warning)
        lines.append("")

    if dx.disqualified:
        lines.append("## ⛔ Disqualified")
        lines.append("")
        lines.append(f"> **{dx.disqualify_reason}**")
        lines.append("")
        lines.append(dx.bottleneck)
        lines.append("")

    lines.append("## Diagnosis")
    lines.append("")
    lines.append(f"**Bottleneck.** {dx.bottleneck}")
    lines.append("")
    lines.append(f"**Wedge.** {dx.wedge}")
    lines.append("")
    lines.append(f"**AI-readiness (qualitative).** `{dx.readiness_qualitative}` — {dx.readiness_reason}")
    lines.append("")
    lines.append(f"*Diagnosis confidence: {dx.confidence:.0%} · source: {dx.source}*")
    lines.append("")

    if not dx.disqualified and dx.business_summary:
        lines.append("## Consultant analysis")
        lines.append("")
        lines.append(f"**Business summary.** {dx.business_summary}")
        lines.append("")
        if dx.pain_points:
            lines.append("**Pain points.**")
            lines += [f"- {p}" for p in dx.pain_points]
            lines.append("")
        if dx.ai_opportunities:
            lines.append("**AI opportunities.**")
            lines += [f"- {p}" for p in dx.ai_opportunities]
            lines.append("")
        if dx.automation_opportunities:
            lines.append("**Automation opportunities.**")
            lines += [f"- {p}" for p in dx.automation_opportunities]
            lines.append("")
        lines.append(f"**Recommended project.** `{dx.recommended_project}` · "
                     f"**Implementation complexity:** {dx.implementation_complexity}")
        lines.append("")
        lines.append(f"**Estimated ROI.** {dx.estimated_roi}")
        lines.append("")
        lines.append(f"**Outreach angle.** {dx.outreach_angle}")
        lines.append("")
        if dx.proposal_outline:
            lines.append("**Proposal outline.**")
            lines += [f"{i}. {p}" for i, p in enumerate(dx.proposal_outline, 1)]
            lines.append("")

    lines.append("## Cost of the problem")
    lines.append("")
    lines.append(f"**{cost.headline}**")
    lines.append("")
    if cost.caveat:
        lines.append(f"> ⚠️ **{cost.caveat}**")
        lines.append("")
    lines.append(f"- Method: {cost.method}")
    if cost.evidence:
        for e in cost.evidence:
            lines.append(f"- Headcount evidence: “{e['quote']}” — <{e['source_url']}>")
    lines.append("")

    lines.append("## Opportunity score")
    lines.append("")
    band = f" · value band {score.estimated_value_band}" if score.estimated_value_band else ""
    lines.append(f"**{score.total}/100**{band}")
    if score.factor_breakdown:
        lines.append("")
        lines.append("- Factors: " + " · ".join(f"{k} {v:g}" for k, v in score.factor_breakdown.items()))
    lines.append("")

    lines.append("## Documentation coverage")
    lines.append("")
    lines.append(f"**{doc_quality.score}/100 ({doc_quality.band})** — {doc_quality.doc_pages} "
                 f"help/doc page(s), ~{doc_quality.total_chars:,} chars of trainable content "
                 f"(RAG deflection potential).")
    if doc_quality.sources:
        lines.append("")
        for u in doc_quality.sources[:6]:
            lines.append(f"- <{u}>")
    lines.append("")

    if github:
        lines.append("## Engineering (GitHub)")
        lines.append("")
        langs = ", ".join(github.top_languages) or "n/a"
        lines.append(
            f"**github.com/{github.login}** — {github.public_repos} public repos; "
            f"top languages: {langs}; ML/AI repos: {'yes' if github.has_ml_ai_repos else 'no'}; "
            f"recently active: {'yes' if github.recently_active else 'no'}."
        )
        lines.append(f"  <br>↳ source: <{github.url}>")
        if github.has_ml_ai_repos and github.ml_evidence:
            lines.append(f"  <br>↳ ML/AI repo: <{github.ml_evidence}>")
        lines.append("")

    if dx.matched_patterns:
        lines.append("## Matched pain patterns")
        lines.append("")
        for p in dx.matched_patterns:
            lines.append(f"- `{p['id']}` — {p['name']} (confidence {p['confidence']:.0%})")
        lines.append("")

    lines.append("## Evidence (every claim is verbatim-verified)")
    lines.append("")
    if positives:
        for s in positives:
            v = f" · ✓ {s.verification}" if s.verification else ""
            lines.append(f"- **{s.signal_type}** ({s.confidence:.0%}{v}): “{s.evidence_quote}”")
            lines.append(f"  <br>↳ source: <{s.source_url}>")
    else:
        lines.append("_No positive support-deflection signals passed verification._")
    lines.append("")

    if anti:
        lines.append("### Anti-signals (toward disqualification)")
        lines.append("")
        for s in anti:
            lines.append(f"- **{s.signal_type}**: “{s.evidence_quote}” — <{s.source_url}>")
        lines.append("")

    lines.append("## Sources fetched")
    lines.append("")
    lines.append(f"Every quote above was verified against these pages as they were "
                 f"{crawl_note}, not against the live site.")
    lines.append("")
    for u in pages:
        stamp = fetched_at.get(u)
        when = stamp.strftime("%Y-%m-%d") if stamp else "date unknown"
        lines.append(f"- <{u}> — fetched {when}")
    if not pages:
        lines.append("_No sources fetched._")
    lines.append("")

    lines.append("## Manual research (decision makers + restricted sources)")
    lines.append("")
    lines.append("_Open in a browser — compliant manual research only; LeadScout never "
                 "scrapes these sources (SPEC §3.5/§7.7, decision D8)._")
    lines.append("")
    for label, url in research_links(domain, company_name).items():
        lines.append(f"- [{label}]({url})")
    lines.append("")

    lines.append("---")
    lines.append(
        f"*Fail-closed evidence: {runlog.signals_extracted} claim(s) verified, "
        f"{runlog.signals_rejected_unverified} rejected as unverifiable. "
        f"Pages: {len(pages)} used. No claim without a verbatim quote + source URL.*"
    )
    lines.append("")
    return "\n".join(lines)
