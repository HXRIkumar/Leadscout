"""Scoring: precision / recall / F1 per signal type, and evidence-level accuracy.

The unit of evaluation is the **(page URL, signal_type) pair**. For each page, the
labels say which signal types are genuinely evidenced; the extractor says which it
found. That gives a confusion matrix per signal type across the whole fixture set.

Two levels are reported, because they answer different questions:

* **type level** — did the right signal type fire on the right page? This is what a
  ranking or filtering step consumes.
* **evidence level** — of the type-level true positives, how many cited a quote the
  label accepts? This is what a *prospect* reads. A signal that fires on the right
  page with the wrong sentence still puts a wrong sentence in the document.

The extractor is run per company over the whole corpus at once, exactly as
`research/brief.py` runs it, so what gets measured is production behaviour and not a
harness-only arrangement of it. That includes reading the raw HTML alongside the
cleaned text — see `run_heuristic` for which detectors are in scope and which are
not.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from leadscout.research.extract import (
    SIGNAL_RULES,
    HeuristicExtractor,
    SignalCandidate,
    top_per_type,
    verify_signals,
)
from leadscout.research.feeds import launches_from_feed
from leadscout.research.jobs import detect_support_hiring
from leadscout.research.verify import normalize_ws

from .dataset import Label

ALL_SIGNAL_TYPES = [r[0] for r in SIGNAL_RULES]
ANTI_SIGNAL_TYPES = {r[0] for r in SIGNAL_RULES if r[4]}


@dataclass
class Metrics:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def support(self) -> int:
        """Number of genuinely-present instances in the labels (tp + fn)."""
        return self.tp + self.fn

    @property
    def predicted(self) -> int:
        return self.tp + self.fp

    @property
    def precision(self) -> float | None:
        """None, not 0.0, when nothing was predicted — undefined is not zero."""
        return self.tp / self.predicted if self.predicted else None

    @property
    def recall(self) -> float | None:
        """None when the labels contain no instance of this type to find."""
        return self.tp / self.support if self.support else None

    @property
    def f1(self) -> float | None:
        p, r = self.precision, self.recall
        if p is None or r is None or (p + r) == 0:
            return None
        return 2 * p * r / (p + r)


@dataclass
class Confusion:
    """One disagreement between the labels and the extractor, kept for the report."""

    kind: str          # false_positive | false_negative | wrong_evidence
    signal_type: str
    url: str
    quote: str = ""
    note: str = ""


@dataclass
class Report:
    per_type: dict[str, Metrics] = field(default_factory=dict)
    overall: Metrics = field(default_factory=Metrics)
    evidence_correct: int = 0
    evidence_checked: int = 0
    shown_evidence_correct: int = 0
    shown_evidence_checked: int = 0
    confusions: list[Confusion] = field(default_factory=list)
    predictions: dict[str, list[SignalCandidate]] = field(default_factory=dict)

    @property
    def evidence_accuracy(self) -> float | None:
        if not self.evidence_checked:
            return None
        return self.evidence_correct / self.evidence_checked

    @property
    def shown_evidence_accuracy(self) -> float | None:
        """Same question, restricted to the quotes the *document* prints.

        `evidence_accuracy` asks whether the extractor found an acceptable sentence
        anywhere. This asks whether a reader ever sees it. `brief.py` prints only the
        strongest `MAX_SHOWN_PER_TYPE` candidates of each type, so a good quote that
        is found and then ranked below three weaker ones is, to a prospect, not
        found. This is the number that describes the document.
        """
        if not self.shown_evidence_checked:
            return None
        return self.shown_evidence_correct / self.shown_evidence_checked


def run_heuristic(
    corpus: dict[str, str], html_corpus: dict[str, str] | None = None
) -> list[SignalCandidate]:
    """The production offline path: extract, then fail-closed verify.

    Three sources, matching `research/brief.py`:

    * the keyword extractor over the cleaned text, verified against that text;
    * `jobs.detect_support_hiring` over the raw HTML, verified against the HTML;
    * `feeds.launches_from_feed` over any cached page that parses as an RSS/Atom
      feed, verified against that feed document.

    The last two are here because the first cannot see them. A careers page's open
    requisitions and a feed's entries both live in markup the text cleaner strips,
    and both reach real briefs. A harness that scored only the text kept reporting
    `support_hiring` as having no instances to find, when the crawl held three of
    them, and never looked at `docs_lagging` at all, while three marketing blog posts
    were being printed as evidence that a prospect ships faster than it documents.

    Feed scoring passes `recent_days=None`. Production still applies the 180-day
    window; a labelled dataset whose expected signals expire as the fixtures age
    would make the CI baseline drift with the calendar rather than with the code.

    `techstack.detect_widgets` is still *not* scored: it emits one signal per company
    rather than per page, attributed to whichever page it saw first, so it needs a
    per-company scoring unit rather than this per-(page, signal_type) one. That is a
    real gap, recorded in eval/RESULTS.md.
    """
    signals = verify_signals(HeuristicExtractor().extract(corpus), corpus)
    if not html_corpus:
        return signals

    seen = {(s.signal_type, s.evidence_quote) for s in signals}

    structured: list[SignalCandidate] = list(
        verify_signals(detect_support_hiring(html_corpus), html_corpus)
    )
    for url, html in html_corpus.items():
        structured.extend(launches_from_feed(url, html, recent_days=None))

    for s in structured:
        key = (s.signal_type, s.evidence_quote)
        if key not in seen:
            seen.add(key)
            signals.append(s)
    return signals


def _quote_accepted(quote: str, accept: tuple[str, ...]) -> bool:
    """A label with no accept_quotes accepts any quote (type-level label only)."""
    if not accept:
        return True
    flat = normalize_ws(quote)
    return any(normalize_ws(a) in flat for a in accept)


def score_extraction(
    labels: list[Label],
    corpora: dict[str, dict[str, str]],
    extractor=run_heuristic,
    html_corpora: dict[str, dict[str, str]] | None = None,
) -> Report:
    report = Report(per_type={t: Metrics() for t in ALL_SIGNAL_TYPES})
    by_url = {label.url: label for label in labels}

    for domain, corpus in corpora.items():
        candidates = extractor(corpus, (html_corpora or {}).get(domain))
        report.predictions[domain] = candidates

        # What the brief would actually print, decided per company exactly as
        # `research/brief.py` decides it. Identity, not equality: two candidates can
        # carry the same quote for different types.
        shown = {id(c) for c in top_per_type(candidates)}

        predicted: dict[str, list[SignalCandidate]] = {}
        for c in candidates:
            predicted.setdefault(c.source_url, []).append(c)

        for url in corpus:
            label = by_url[url]
            expected = label.expected_types()
            found = {c.signal_type for c in predicted.get(url, [])}

            for stype in sorted(expected | found):
                m = report.per_type.setdefault(stype, Metrics())
                if stype in expected and stype in found:
                    m.tp += 1
                    report.overall.tp += 1
                    accept = label.accept_quotes_for(stype)
                    if accept:
                        cands = [c for c in predicted[url] if c.signal_type == stype]
                        ok = any(_quote_accepted(c.evidence_quote, accept) for c in cands)
                        report.evidence_checked += 1
                        if ok:
                            report.evidence_correct += 1
                        else:
                            report.confusions.append(Confusion(
                                "wrong_evidence", stype, url,
                                quote=cands[0].evidence_quote if cands else "",
                                note="right page and right signal type, but the quote "
                                     "cited is not the sentence that evidences it",
                            ))

                        printed = [c for c in cands if id(c) in shown]
                        report.shown_evidence_checked += 1
                        if any(_quote_accepted(c.evidence_quote, accept) for c in printed):
                            report.shown_evidence_correct += 1
                        elif ok:
                            report.confusions.append(Confusion(
                                "unshown_evidence", stype, url,
                                quote=next(c.evidence_quote for c in cands
                                           if _quote_accepted(c.evidence_quote, accept)),
                                note="found by the extractor and then ranked out of the "
                                     "document by weaker candidates of the same type",
                            ))
                elif stype in found:
                    m.fp += 1
                    report.overall.fp += 1
                    q = next(c.evidence_quote for c in predicted[url] if c.signal_type == stype)
                    report.confusions.append(Confusion(
                        "false_positive", stype, url, quote=q, note=label.notes,
                    ))
                else:
                    m.fn += 1
                    report.overall.fn += 1
                    accept = label.accept_quotes_for(stype)
                    report.confusions.append(Confusion(
                        "false_negative", stype, url,
                        quote=accept[0] if accept else "",
                        note="present in the page and never extracted",
                    ))
    return report
