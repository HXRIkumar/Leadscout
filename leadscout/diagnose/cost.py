"""A5 — Cost-of-Problem Estimator.

Puts a defensible dollar figure on the wedge problem using the kernel's cost model.
Overrides the default support headcount whenever a verified signal lets us infer a
better number (e.g. "hiring 4 support engineers"). The number is what makes the
brief sell (SPEC §3.1 A5).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..kernel import Kernel
from ..research.extract import SignalCandidate

_HEADCOUNT_CAP = 50  # sanity ceiling for inferred support headcount

# A headcount is only believed when the quote names the people explicitly:
# "4 support engineers", "12 customer support agents", "a support team of 8".
# Everything else — "24/7 support", "9-5", "95% of tickets", "$49/agent",
# "since 2019" — must yield nothing. A missing number is fine; a wrong one is not.
_ROLE = (
    r"(?:customer[\s-]+)?support\s+"
    r"(?:engineer|representative|rep|agent|specialist|associate|advisor|technician|analyst)s?"
)
# The digits must not be glued to another token: excludes 24/7, 24x7, 9-5, $49,
# 95%, 2019, 1,200 and version-like strings.
_NOT_GLUED_LEFT = r"(?<![\w$.,%/x-])"

_HEADCOUNT_PATTERNS: tuple[re.Pattern, ...] = (
    # "hiring 4 support engineers", "our 12 customer support agents"
    re.compile(rf"{_NOT_GLUED_LEFT}(\d{{1,3}})\s+{_ROLE}\b", re.I),
    # "a support team of 8", "support staff of 12"
    re.compile(
        r"support\s+(?:team|staff|org|organisation|organization|department)\s+of\s+(\d{1,3})\b",
        re.I,
    ),
)


def _headcounts_in(quote: str) -> list[int]:
    """Every explicitly-stated support headcount in a quote, within the sanity cap."""
    found: list[int] = []
    for pat in _HEADCOUNT_PATTERNS:
        for m in pat.finditer(quote):
            val = int(m.group(1))
            if 1 <= val <= _HEADCOUNT_CAP:
                found.append(val)
    return found


def _infer_headcount(signals: list[SignalCandidate]) -> tuple[int | None, dict | None]:
    """Pull a support headcount from support-hiring quotes, or return None.

    Only explicit "N <support role>" / "support team of N" phrasings count. When
    several quotes state a headcount we take the largest, since each is now an
    explicit claim about the team and the largest is the best-attested size.
    """
    best: tuple[int, dict] | None = None
    for s in signals:
        if s.signal_type != "support_hiring":
            continue
        for val in _headcounts_in(s.evidence_quote):
            if best is None or val > best[0]:
                best = (val, {"signal_type": s.signal_type, "quote": s.evidence_quote,
                              "source_url": s.source_url})
    if best:
        return best[0], best[1]
    return None, None


@dataclass
class CostEstimate:
    value_usd_per_year: float
    headline: str
    method: str
    inputs: dict
    evidence: list[dict] = field(default_factory=list)  # quotes supporting the inputs
    headcount_observed: bool = False  # False -> the figure rests on the kernel default

    @property
    def caveat(self) -> str:
        """Non-empty whenever the dollar figure is not grounded in a published headcount."""
        if self.headcount_observed:
            return ""
        return (
            "Illustrative only — no published support headcount was found for this company, "
            f"so the figure assumes the kernel default of {self.inputs.get('support_headcount')} "
            "support rep(s). Confirm the real team size before quoting this number."
        )


def estimate_cost(signals: list[SignalCandidate], kernel: Kernel) -> CostEstimate:
    primary = kernel.problem.cost_logic.primary
    defaults = primary.defaults
    loaded = float(defaults.get("loaded_annual_cost_per_rep", 55000))
    deflectable = float(defaults.get("deflectable_fraction", 0.35))
    default_hc = int(defaults.get("support_headcount", 3))

    inferred, evidence_row = _infer_headcount(signals)
    headcount = inferred if inferred else default_hc

    value = headcount * loaded * deflectable
    headline = f"≈ ${value:,.0f}/yr in deflectable support load"
    if not inferred:
        # The headline travels into the brief and the cold email verbatim, so the
        # caveat rides along with it rather than sitting in a footnote.
        headline += f" (illustrative — assumes the default {headcount}-rep support team, none published)"

    evidence = [evidence_row] if evidence_row else []
    method = (
        f"{headcount} support rep(s) × ${loaded:,.0f}/yr loaded × {deflectable:.0%} deflectable"
        + ("" if inferred else " (headcount is the kernel default — no explicit support headcount was stated on the site)")
    )
    return CostEstimate(
        value_usd_per_year=round(value, 0),
        headline=headline,
        method=method,
        inputs={
            "support_headcount": headcount,
            "headcount_source": "inferred_from_evidence" if inferred else "kernel_default",
            "loaded_annual_cost_per_rep": loaded,
            "deflectable_fraction": deflectable,
        },
        evidence=evidence,
        headcount_observed=bool(inferred),
    )
