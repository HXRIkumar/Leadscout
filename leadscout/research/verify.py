"""Evidence verification — the anti-hallucination rule (SPEC §4.1, §9).

> Every factual claim carries a verbatim quote + source URL, programmatically
> verified against fetched text; failures are dropped and logged.

This is the single rule that makes the whole system trustworthy. It FAILS CLOSED:
a quote that cannot be found in the fetched text is rejected — never surfaced.
Applies identically to heuristic and LLM output.

Matching is *lenient about transcription, strict about substance*
--------------------------------------------------------------

`eval/` measured the cost of the old strictly-literal match: **37.6% of genuine,
verbatim-correct claims were rejected** once the quote picked up the ordinary damage
a real extractor inflicts. A trailing ellipsis lost 100% of them. A prepended list
marker lost 100%. Capitalising the first letter of a mid-sentence quote lost 100%,
because the comparison was case-sensitive. Those are not hallucinations; they are a
model quoting tidily, and dropping them silently discards real evidence.

So the comparison now folds exactly five kinds of transcription noise — whitespace,
letter case, curly vs straight quotes, dash width, and truncation markers — and
nothing else. It does **not** fold punctuation, digits, word order or stemming,
because every one of those could let a materially different sentence match.

The important part: on a match, the **exact source text is recovered** and replaces
the candidate's quote. So the lenient match never puts a paraphrase in a document.
The quote a prospect reads is always character-identical to their own page, and it
is now *more* likely to be than under the strict matcher, which either passed the
model's transcription through unchanged or dropped the evidence entirely.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIN_QUOTE_CHARS = 12  # reject trivially-short "quotes" that match by accident

# Characters folded to a canonical form before comparison. Every entry is a
# typographic variant of the same character, never a change of meaning.
_FOLD_MAP = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",   # single quotes
    "“": '"', "”": '"', "„": '"', "‟": '"',   # double quotes
    "–": "-", "—": "-", "‒": "-", "―": "-",   # dashes
    " ": " ", " ": " ", " ": " ", " ": " ",   # spaces
    "﻿": "", "​": "",                                    # zero-width
}

# Truncation and list markers a model adds around a quote. Stripped from the
# *needle* only — never from the source text.
_TRIM_LEADING = re.compile(r"^[\s\-\*•·⁃>]+")
_TRIM_TRAILING = re.compile(r"[\s.…]+$")


def normalize_ws(text: str) -> str:
    """Whitespace-normalized form. Kept public: callers outside this module use it."""
    return re.sub(r"\s+", " ", text or "").strip()


def _fold(text: str) -> tuple[str, list[int]]:
    """Canonical comparison form, plus a map from folded index -> original index.

    The index map is what lets a lenient match recover the exact source substring,
    so leniency never leaks a paraphrase into a document.
    """
    out: list[str] = []
    index: list[int] = []
    prev_space = True  # leading whitespace is dropped, as with .strip()
    for i, ch in enumerate(text or ""):
        folded = _FOLD_MAP.get(ch, ch)
        if not folded:
            continue
        if folded.isspace():
            if prev_space:
                continue
            out.append(" ")
            index.append(i)
            prev_space = True
            continue
        out.append(folded.lower())
        index.append(i)
        prev_space = False
    while out and out[-1] == " ":
        out.pop()
        index.pop()
    return "".join(out), index


def _fold_needle(quote: str) -> str:
    """Fold a candidate quote and strip the markers a model wraps around it."""
    trimmed = _TRIM_TRAILING.sub("", _TRIM_LEADING.sub("", quote or ""))
    folded, _ = _fold(trimmed)
    return folded


@dataclass
class VerificationResult:
    ok: bool
    source_url: str | None = None  # corrected URL if re-attributed
    reason: str = ""
    matched_text: str | None = None  # the exact source substring the quote matched


def _find(needle: str, haystack: str) -> str | None:
    """Return the exact `haystack` substring matching `needle`, or None."""
    folded_hay, index = _fold(haystack)
    at = folded_hay.find(needle)
    if at < 0:
        return None
    start = index[at]
    end = index[at + len(needle) - 1] + 1
    return haystack[start:end]


def verify_quote(quote: str, claimed_url: str, corpus: dict[str, str]) -> VerificationResult:
    """Verify a quote against the corpus of {source_url: clean_text} actually fetched.

    - Pass if the quote appears in the claimed source's text.
    - If the quote is genuine but attributed to the wrong fetched URL, re-attribute
      (the evidence is real, only the citation was off) — still not a fabrication.
    - Fail closed otherwise.

    On success, `matched_text` holds the exact source substring; callers should
    prefer it over the candidate's own wording.
    """
    needle = _fold_needle(quote)
    if len(needle) < MIN_QUOTE_CHARS:
        return VerificationResult(False, reason="quote_too_short")

    # 1) claimed source
    claimed_text = corpus.get(claimed_url)
    if claimed_text is not None:
        # Fast path: the quote is already an exact substring of the claimed source.
        # Every heuristic quote is, by construction, and so is every job title read
        # out of an embedded payload — folding a multi-megabyte page character by
        # character to discover that costs a third of a second per call. An exact
        # match is also the *strictest* possible one, and it returns the source's own
        # characters rather than whichever earlier occurrence folding happened to hit.
        if quote and quote in claimed_text:
            return VerificationResult(True, source_url=claimed_url, matched_text=quote)
        found = _find(needle, claimed_text)
        if found is not None:
            return VerificationResult(True, source_url=claimed_url, matched_text=found)

    # 2) re-attribution: genuine quote, wrong URL
    for url, text in corpus.items():
        found = _find(needle, text)
        if found is not None:
            return VerificationResult(True, source_url=url, reason="reattributed",
                                      matched_text=found)

    # 3) not found anywhere -> fabricated / paraphrased -> drop
    if claimed_url not in corpus:
        return VerificationResult(False, reason="url_not_in_corpus")
    return VerificationResult(False, reason="quote_not_found")


def find_verbatim(needle: str, corpus: dict[str, str]) -> str | None:
    """Return the source_url whose text contains `needle`, else None."""
    folded = _fold_needle(needle)
    if len(folded) < MIN_QUOTE_CHARS:
        return None
    for url, text in corpus.items():
        if _find(folded, text) is not None:
            return url
    return None
