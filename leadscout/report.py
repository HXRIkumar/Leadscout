"""`leadscout report <domain>` — the standalone HTML brief that goes to a prospect.

Rendered from what was persisted by `leadscout brief`: the `briefs` row, the
verified `signals`, the latest opportunity `score`, and the fetch cache's own
timestamps. It never crawls, so producing the document a prospect receives cannot
make a network request or silently refresh a page under `data/companies/`.

The output is deliberately inert. One file, no `<script>`, no `<link>`, no
`@import`, no `<img>`, no web fonts, no analytics — nothing that phones anywhere
when opened. A document that reports on someone's company should not also report
on them reading it, and half the recipients will open it on a laptop with no
network anyway. `test_report.py` asserts the absence of every subresource form.

Evidence quotes link to the page they were verified against, which is the point of
the format: a claim in this document is one click from the sentence that supports
it.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .config import get_settings
from .db import init_db, session_scope
from .models import Brief, Company, Score, Signal
from .research.brief import _describe_crawl_age
from .research.extract import SIGNAL_RULES
from .research.fetch import cache_fetched_at, normalize_domain

ANTI_SIGNAL_TYPES = {r[0] for r in SIGNAL_RULES if r[4]}


class NoBriefError(RuntimeError):
    """No brief has been generated for this domain yet."""


@dataclass
class ReportResult:
    domain: str
    company_name: str
    html_path: str
    n_signals: int
    crawl_note: str = ""
    crawl_stale: bool = False
    sources: list[str] = field(default_factory=list)


def _esc(value: object) -> str:
    """Escape everything. Quotes come from crawled third-party HTML, so a stray
    `<` in someone's marketing copy must not be able to restructure the page."""
    return html.escape(str(value or ""), quote=True)


_STYLE = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body {
  margin: 0 auto; padding: 2.5rem 1.25rem 4rem; max-width: 46rem;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica,
               Arial, sans-serif;
  line-height: 1.6; color: #1a1a1a; background: #fff;
  -webkit-text-size-adjust: 100%;
}
h1 { font-size: 1.75rem; margin: 0 0 .25rem; line-height: 1.25; }
h2 { font-size: 1.15rem; margin: 2.25rem 0 .75rem; padding-bottom: .3rem;
     border-bottom: 1px solid #e5e5e5; }
h3 { font-size: 1rem; margin: 1.5rem 0 .5rem; }
p { margin: 0 0 1rem; }
a { color: #0b5cad; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
       font-size: .875em; background: #f4f4f5; padding: .1em .35em; border-radius: 3px; }
.meta { color: #666; font-size: .8125rem; margin: 0 0 1.5rem; }
.lede { font-size: 1.0625rem; }
.callout { border-left: 3px solid #d97706; background: #fffbeb;
           padding: .85rem 1rem; margin: 1.25rem 0; font-size: .9375rem; }
.callout.stop { border-left-color: #dc2626; background: #fef2f2; }
.figure { font-size: 1.5rem; font-weight: 600; margin: .25rem 0; }
.method { color: #555; font-size: .875rem; margin: 0 0 1rem; }
.evidence { border-left: 3px solid #d4d4d8; padding: .1rem 0 .1rem 1rem;
            margin: 0 0 1.5rem; }
.evidence blockquote { margin: .35rem 0; font-size: .9375rem; }
.tag { display: inline-block; font-size: .75rem; letter-spacing: .02em;
       text-transform: uppercase; color: #444; background: #f4f4f5;
       border-radius: 3px; padding: .1rem .4rem; }
.tag.anti { background: #fef2f2; color: #991b1b; }
ul.sources { padding-left: 1.1rem; font-size: .9375rem; }
ul.sources li { margin-bottom: .3rem; }
footer { margin-top: 3rem; padding-top: 1rem; border-top: 1px solid #e5e5e5;
         color: #666; font-size: .8125rem; }
@media (prefers-color-scheme: dark) {
  body { background: #16181c; color: #e6e6e6; }
  h2, footer { border-color: #2c2f36; }
  a { color: #7cb7f0; }
  code, .tag { background: #23262d; color: #ddd; }
  .callout { background: #2a2313; border-left-color: #d97706; }
  .callout.stop { background: #2a1717; border-left-color: #dc2626; }
  .evidence { border-left-color: #3a3d45; }
  .method, .meta, footer { color: #a1a1aa; }
}
@media print {
  body { max-width: none; padding: 0; color: #000; background: #fff; }
  a { color: #000; }
  a[href^="http"]::after { content: " (" attr(href) ")"; font-size: .75em; color: #555; }
}
"""


def _load(domain: str) -> tuple[Company | None, Brief, list[Signal], Score | None]:
    with session_scope() as s:
        brief = (
            s.query(Brief).filter(Brief.domain == domain).order_by(Brief.id.desc()).first()
        )
        if brief is None:
            raise NoBriefError(
                f"No brief for {domain}. Run `leadscout brief {domain}` first."
            )
        company = s.get(Company, domain)
        signals = (
            s.query(Signal)
            .filter(Signal.domain == domain)
            .order_by(Signal.confidence.desc())
            .all()
        )
        score = (
            s.query(Score).filter(Score.domain == domain).order_by(Score.id.desc()).first()
        )
        # detach: read every attribute needed before the session closes
        data = (
            company and Company(
                domain=company.domain, name=company.name,
                disqualified_reason=company.disqualified_reason,
            ),
            Brief(
                domain=brief.domain, bottleneck=brief.bottleneck, wedge=brief.wedge,
                cost_estimate=brief.cost_estimate,
                readiness_qualitative=brief.readiness_qualitative,
                brief_path=brief.brief_path, created_at=brief.created_at,
            ),
            [
                Signal(
                    domain=x.domain, signal_type=x.signal_type,
                    evidence_quote=x.evidence_quote, source_url=x.source_url,
                    confidence=x.confidence, verification=x.verification,
                    mapped_project=x.mapped_project,
                )
                for x in signals
            ],
            score and Score(
                domain=score.domain, total=score.total,
                factor_breakdown=score.factor_breakdown,
                estimated_value_band=score.estimated_value_band,
            ),
        )
    return data


def render_html(
    company_name: str,
    domain: str,
    brief: Brief,
    signals: list[Signal],
    score: Score | None,
    crawl_note: str,
    stale_warning: str | None,
    fetched_at: dict[str, datetime | None],
) -> str:
    positives = [s for s in signals if s.signal_type not in ANTI_SIGNAL_TYPES]
    anti = [s for s in signals if s.signal_type in ANTI_SIGNAL_TYPES]
    sources = sorted({s.source_url for s in signals if s.source_url})
    generated = datetime.now(UTC).strftime("%Y-%m-%d")

    out: list[str] = []
    add = out.append

    add("<!doctype html>")
    add('<html lang="en">')
    add("<head>")
    add('<meta charset="utf-8">')
    add('<meta name="viewport" content="width=device-width, initial-scale=1">')
    add(f"<title>Brief — {_esc(company_name)}</title>")
    add(f"<style>{_STYLE}</style>")
    add("</head>")
    add("<body>")

    add(f"<h1>{_esc(company_name)}</h1>")
    add(f'<p class="meta">Support-deflection brief · <code>{_esc(domain)}</code> · '
        f"generated {generated} · sources {_esc(crawl_note)}</p>")

    if stale_warning:
        plain = stale_warning.lstrip("> ").replace("**", "").replace("`", "")
        add(f'<div class="callout">{_esc(plain)}</div>')

    if brief.readiness_qualitative == "disqualified" or (
        brief.bottleneck and brief.bottleneck.lower().startswith("disqualified")
    ):
        add('<div class="callout stop"><strong>Disqualified.</strong> '
            f"{_esc(brief.bottleneck)}</div>")

    add("<h2>Diagnosis</h2>")
    if brief.bottleneck:
        add(f'<p class="lede"><strong>Bottleneck.</strong> {_esc(brief.bottleneck)}</p>')
    if brief.wedge:
        add(f"<p><strong>Wedge.</strong> {_esc(brief.wedge)}</p>")
    if brief.readiness_qualitative:
        add("<p><strong>AI-readiness (qualitative).</strong> "
            f"<code>{_esc(brief.readiness_qualitative)}</code></p>")

    if brief.cost_estimate:
        add("<h2>Cost of the problem</h2>")
        add(f'<p class="figure">{_esc(brief.cost_estimate)}</p>')
        add('<p class="method">An estimate from the kernel cost model, not a '
            "measurement of this company's spend. The inputs it rests on are the "
            "evidence below plus published benchmark rates.</p>")

    if score is not None:
        add("<h2>Opportunity score</h2>")
        add(f'<p class="figure">{_esc(score.total)}<span style="font-size:1rem">/100</span></p>')
        if score.estimated_value_band:
            add(f"<p>Estimated value band: {_esc(score.estimated_value_band)}</p>")
        breakdown = _parse_breakdown(score.factor_breakdown)
        if breakdown:
            add("<p><strong>How it was scored.</strong></p><ul>")
            for factor, value in breakdown.items():
                add(f"<li>{_esc(factor.replace('_', ' '))}: {_esc(value)}</li>")
            add("</ul>")

    add("<h2>Evidence</h2>")
    add("<p>Every claim below carries a quote that was found verbatim in the page it "
        "links to. Anything that could not be matched was dropped rather than "
        "shown.</p>")
    if positives:
        for s in positives:
            add('<div class="evidence">')
            conf = f" · {s.confidence:.0%} confidence" if s.confidence else ""
            verified = f" · {_esc(s.verification)}" if s.verification else ""
            add(f'<span class="tag">{_esc(s.signal_type)}</span>'
                f'<span class="method">{conf}{verified}</span>')
            add(f"<blockquote>“{_esc(s.evidence_quote)}”</blockquote>")
            add(_source_line(s.source_url, fetched_at))
            add("</div>")
    else:
        add("<p><em>No positive support-deflection signals passed verification.</em></p>")

    if anti:
        add("<h3>Anti-signals (toward disqualification)</h3>")
        for s in anti:
            add('<div class="evidence">')
            add(f'<span class="tag anti">{_esc(s.signal_type)}</span>')
            add(f"<blockquote>“{_esc(s.evidence_quote)}”</blockquote>")
            add(_source_line(s.source_url, fetched_at))
            add("</div>")

    add("<h2>Sources</h2>")
    if sources:
        add('<ul class="sources">')
        for url in sources:
            stamp = fetched_at.get(url)
            when = stamp.strftime("%Y-%m-%d") if stamp else "date unknown"
            add(f'<li><a href="{_esc(url)}" rel="noopener noreferrer">{_esc(url)}</a> '
                f"— fetched {when}</li>")
        add("</ul>")
    else:
        add("<p><em>No sources recorded.</em></p>")

    add("<footer>")
    add(f"Built by LeadScout from {_esc(domain)}'s public pages only. "
        f"{len(positives)} verified claim(s). Every quote was checked against the "
        "fetched text; unverifiable claims are dropped, never shown. "
        "This file is self-contained and loads nothing from the network.")
    add("</footer>")
    add("</body>")
    add("</html>")
    return "\n".join(out) + "\n"


def _parse_breakdown(raw: str | None) -> dict:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _source_line(url: str, fetched_at: dict[str, datetime | None]) -> str:
    if not url:
        return '<p class="method">source not recorded</p>'
    stamp = fetched_at.get(url)
    when = f" · fetched {stamp.strftime('%Y-%m-%d')}" if stamp else ""
    return (f'<p class="method">↳ <a href="{_esc(url)}" rel="noopener noreferrer">'
            f"{_esc(url)}</a>{when}</p>")


def build_report(domain: str, *, out_path: str | Path | None = None) -> ReportResult:
    """Render the standalone HTML brief. Reads the database; never crawls."""
    init_db()
    domain = normalize_domain(domain)
    company, brief, signals, score = _load(domain)

    company_name = (company.name if company and company.name else domain)

    fetched_at: dict[str, datetime | None] = {}
    for s in signals:
        if s.source_url and s.source_url not in fetched_at:
            fetched_at[s.source_url] = cache_fetched_at(s.source_url)
    crawl_note, stale_warning = _describe_crawl_age(fetched_at)

    doc = render_html(company_name, domain, brief, signals, score,
                      crawl_note, stale_warning, fetched_at)

    path = Path(out_path) if out_path else (
        get_settings().data_path / "companies" / domain / "brief.html"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc, encoding="utf-8")

    return ReportResult(
        domain=domain,
        company_name=company_name,
        html_path=str(path),
        n_signals=len([s for s in signals if s.signal_type not in ANTI_SIGNAL_TYPES]),
        crawl_note=crawl_note,
        crawl_stale=stale_warning is not None,
        sources=sorted(fetched_at),
    )
