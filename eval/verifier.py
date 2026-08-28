"""False-drop rate for `verify_quote` — the number a senior engineer asks for.

The evidence layer fails closed: a quote that cannot be found verbatim in the
fetched text is dropped rather than shown. That is the right default, and it is not
free. This measures the cost: **of claims that are genuinely true and genuinely
present in the source, what fraction does the verifier reject anyway** once the
quote has picked up the ordinary damage a real extractor inflicts on it?

Method
------
Every `accept_quotes` entry in the dataset is, by construction, a verbatim substring
of its page — `build_dataset.py` refuses to write otherwise. So each one is a known
genuine claim with a known correct answer: `verify_quote` must accept it.

Quotes evidenced by a page's *markup* rather than its prose (open requisitions
inside an embedded job-board payload) are excluded and counted, not perturbed. This
metric is about what a language model does to a sentence it retypes; a job title
lifted byte-for-byte out of a JSON field is never retyped, and including it would
dilute the denominator with a case that cannot fail.

Each quote is then perturbed in ways that an LLM, an HTML-to-text converter or a
careless prompt actually produces, and re-verified. A rejection is a **false drop**:
real evidence, silently discarded. The control perturbation is the identity, which
must score 0% — if it does not, the harness itself is broken.

The perturbations are not adversarial inventions. Smart quotes and non-breaking
spaces come straight out of the cached pages; ellipsis-truncation and list-marker
stripping are what a model does when asked to quote "concisely"; entity escaping is
what the Intercom RSS fixture already contains (`&#8217;`).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from leadscout.research.verify import MIN_QUOTE_CHARS, normalize_ws, verify_quote

from .dataset import Label


def _identity(q: str) -> str:
    return q


def _collapse_newlines(q: str) -> str:
    return q.replace("\n", " ").replace("  ", " ")


def _nbsp(q: str) -> str:
    return q.replace(" ", " ")


def _straighten_quotes(q: str) -> str:
    return (q.replace("’", "'").replace("‘", "'")
             .replace("“", '"').replace("”", '"'))


def _curl_quotes(q: str) -> str:
    return q.replace("'", "’").replace('"', "“")


def _ascii_dashes(q: str) -> str:
    return q.replace("—", "-").replace("–", "-")


def _entity_escape(q: str) -> str:
    return q.replace("’", "&#8217;").replace("&", "&amp;")


def _trailing_ellipsis(q: str) -> str:
    return q.rstrip(". ") + "…"


def _leading_list_marker(q: str) -> str:
    return "- " + q


def _strip_leading_marker(q: str) -> str:
    return re.sub(r"^[-*•·]\s*", "", q)


def _truncate_70(q: str) -> str:
    cut = max(MIN_QUOTE_CHARS, int(len(q) * 0.7))
    return q[:cut]


def _pad_whitespace(q: str) -> str:
    return f"  {q}\t\n"


def _double_spaces(q: str) -> str:
    return q.replace(" ", "  ")


def _sentence_case_start(q: str) -> str:
    """Capitalise the first letter — a model quoting mid-sentence often does."""
    return q[:1].upper() + q[1:] if q else q


PERTURBATIONS: dict[str, Callable[[str], str]] = {
    "identity (control)": _identity,
    "newlines collapsed": _collapse_newlines,
    "double spaces": _double_spaces,
    "padded whitespace": _pad_whitespace,
    "non-breaking spaces": _nbsp,
    "smart quotes straightened": _straighten_quotes,
    "straight quotes curled": _curl_quotes,
    "em/en dash to hyphen": _ascii_dashes,
    "HTML entity escaped": _entity_escape,
    "trailing ellipsis": _trailing_ellipsis,
    "list marker prepended": _leading_list_marker,
    "list marker stripped": _strip_leading_marker,
    "truncated to 70%": _truncate_70,
    "first letter capitalised": _sentence_case_start,
}


@dataclass
class PerturbationResult:
    name: str
    checked: int = 0
    applied: int = 0    # quotes this perturbation actually changed
    dropped: int = 0
    examples: list[tuple[str, str]] = field(default_factory=list)  # (url, quote)

    @property
    def is_control(self) -> bool:
        return "control" in self.name

    @property
    def denominator(self) -> int:
        """Score only the quotes the perturbation actually altered.

        A perturbation that matched nothing in the dataset — no smart quotes to
        straighten, no list markers to strip — would otherwise report a flattering
        0% false-drop rate while testing nothing at all. The control is the one case
        where "changed nothing" is the point, so it scores over everything.
        """
        return self.checked if self.is_control else self.applied

    @property
    def false_drop_rate(self) -> float | None:
        d = self.denominator
        return self.dropped / d if d else None


@dataclass
class VerifierReport:
    per_perturbation: dict[str, PerturbationResult] = field(default_factory=dict)
    total_checked: int = 0
    total_dropped: int = 0
    skipped_markup_quotes: int = 0  # accept quotes evidenced by markup, not prose

    @property
    def false_drop_rate(self) -> float | None:
        return self.total_dropped / self.total_checked if self.total_checked else None

    @property
    def realistic_false_drop_rate(self) -> float | None:
        """Over every quote that a perturbation actually altered.

        Excludes the identity control (not a real-world condition) and excludes
        perturbations that found nothing to change (they measured nothing).
        """
        applied = sum(r.applied for r in self.per_perturbation.values() if not r.is_control)
        dropped = sum(r.dropped for r in self.per_perturbation.values() if not r.is_control)
        return dropped / applied if applied else None


def evaluate_verifier(
    labels: list[Label], corpora: dict[str, dict[str, str]]
) -> VerifierReport:
    report = VerifierReport(
        per_perturbation={name: PerturbationResult(name) for name in PERTURBATIONS}
    )
    for label in labels:
        corpus = corpora[label.domain]
        page = normalize_ws(corpus[label.url])
        for expectation in label.all_expected:
            for quote in expectation.accept_quotes:
                # Some accept quotes are evidenced by the page's markup rather than
                # its prose — an open requisition inside an embedded job-board
                # payload. They are excluded here, and counted so the exclusion is
                # visible rather than silent. The reason is not convenience: this
                # metric asks what happens when a *language model retypes a
                # sentence*, and a job title copied byte-for-byte out of a JSON
                # field is never retyped. Perturbing it would measure nothing real
                # while diluting the denominator of something that does.
                if normalize_ws(quote) not in page:
                    report.skipped_markup_quotes += 1
                    continue
                for name, fn in PERTURBATIONS.items():
                    result = report.per_perturbation[name]
                    perturbed = fn(quote)
                    result.checked += 1
                    report.total_checked += 1
                    changed = perturbed != quote
                    if changed:
                        result.applied += 1
                    if not verify_quote(perturbed, label.url, corpus).ok:
                        # only a quote the perturbation actually altered can tell us
                        # anything about that perturbation
                        if changed or result.is_control:
                            result.dropped += 1
                            report.total_dropped += 1
                            if len(result.examples) < 3:
                                result.examples.append((label.url, perturbed[:110]))
    return report
