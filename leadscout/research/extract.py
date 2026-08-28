"""Signal extraction (SPEC §9, A3).

Two extractors behind one interface:
- HeuristicExtractor: no LLM. Keyword-anchored sentence matching. Its evidence
  quotes are literal substrings of the fetched text, so they always verify —
  this is what makes `brief <url>` work fully offline with zero API keys.
- LLMExtractor: Groq/Gemini via the router with a rubric prompt; higher recall.

Both produce SignalCandidates; `verify_signals()` drops anything whose quote is
not verbatim in the fetched text (SPEC §4.1, fail-closed).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache

from ..kernel import Kernel
from ..logging import RunLog, get_logger
from .verify import normalize_ws, verify_quote

log = get_logger(__name__)

RAG = "rag_support_bot"

# signal_type -> (keywords, mapped_project, base_confidence, is_anti_signal)
SIGNAL_RULES: list[tuple[str, list[str], str | None, float, bool]] = [
    ("support_hiring", [
        "support engineer", "customer support specialist", "support specialist",
        "customer success manager", "customer success", "technical support",
        "support representative", "support agent", "head of support", "support team",
        "customer experience", "cx team",
    ], RAG, 0.7, False),
    ("help_center", [
        "help center", "help centre", "knowledge base", "support center",
        "browse articles", "find answers", "help articles", "documentation portal",
    ], RAG, 0.7, False),
    ("support_complaints", [
        "slow response", "waiting for support", "no response from support",
        "poor support", "support is slow", "slow to respond",
        "long wait", "still waiting", "never heard back", "unhelpful support",
        # NOT "response time": that is the name of a metric, not a complaint. It
        # matched a vendor blog post about measuring CX, which is the opposite of
        # evidence that their own support is slow.
    ], RAG, 0.75, False),
    ("growth_pressure", [
        "fastest growing", "rapidly growing", "growing customer base",
        "scaling quickly", "thousands of customers", "onboarding new customers",
        "millions of users",
        # Added after eval/ measured 0/7 recall on this type. General phrasings a
        # company uses about its own scale, not phrases lifted from the fixtures.
        "thousands of companies", "paying customers", "paying subscribers",
        "annual recurring revenue", "grown from", "growing volume",
    ], RAG, 0.5, False),
    ("community_gap", [
        "community forum", "discourse", "ask the community", "community support",
    ], RAG, 0.5, False),
    ("funding_event", [
        "raised funding", "raised a round", "series a funding", "seed round",
        "seed funding", "million in funding", "backed by", "venture funding",
        "closed our round", "our funding round",
    ], None, 0.4, False),
    # anti-signals -> feed disqualification
    ("ai_native", [
        "ai-powered", "powered by ai", "large language model", "our ai agent",
        "generative ai", "ai copilot", "built on gpt", "llm-powered",
        # Added after eval/ measured 22% recall here. Deliberately only phrases a
        # company uses to claim it IS an AI product. Bare "ai agent" is NOT in this
        # list: it would fire on tailscale.com/support ("AI governance for AI agents
        # and users"), disqualifying a networking company that merely governs
        # somebody else's agents. A missed disqualification wastes an email; a false
        # one silently drops a real prospect and nobody ever finds out.
        "ai-first", "ai-native", "conversational ai", "ai-driven", "ai company",
        "ai platform", "artificial intelligence",
    ], None, 0.6, True),
    ("agency", [
        "we build software for", "development agency", "software agency",
        "digital agency", "software consultancy", "we help companies build",
        "dev shop", "we are an agency", "we're an agency", "for our clients",
    ], None, 0.6, True),
]


# --- Match guards ------------------------------------------------------------
#
# A keyword hit says a phrase appeared. It does not say the sentence is *about this
# company*. `eval/` measured what that costs: five of the ten rules produced nothing
# but false positives across five real companies, and the failures were not random.
# They fell into three shapes, and these guards address each one.

# 1. The sentence addresses the reader, not the company.
#    "reach out to our Support team" in a pricing footer, "See how much revenue your
#    support team generates" in marketing copy, "- Public help center" in a feature
#    list. The phrase is real; the subject is you, not them.
_READER_ADDRESS = re.compile(r"\byour\b|\byou\b|\byours\b")

# The mirror image: a signal about the company's own surface is marked in English by
# first-person possession. "our help center" is evidence; "A Help Center that
# addresses your ticket types" is advice, and "- Public help center" is a price list.
_SELF_REFERENCE = re.compile(r"\bour\b|\bwe\b|\bus\b|\bmy\b")

# 2. A role name is not a hiring signal. "Aleksandra Pavic - Customer Success" is an
#    employee's job title in a testimonial; "your support team receives N tickets" is
#    a definition in a blog post. Support hiring needs an actual hiring word.
_HIRING_CONTEXT = re.compile(
    r"\b(hiring|hire[sd]?|recruit\w*|join(ing)? (our|the) team|open (role|position)s?|"
    r"job openings?|now hiring|we(?:'re| are) looking for|apply now|vacanc\w+|"
    r"add(ing)? to the team|new hires?|grow(ing)? (our|the) (support )?team)\b"
)

# 3. "Backed by the best" introduces customers and partners, not investors. Funding
#    needs a word that can only mean funding.
_INVESTOR_CONTEXT = re.compile(
    r"\b(investor|investors|investment|funding|funded|round|raised|capital|"
    r"ventures?|vc|seed|series [a-e]|valuation)\b"
)


def _mentions_reader(keyword: str, sentence_low: str) -> bool:
    """True when the keyword is possessed by the reader ("your help center").

    Scoped to the few words immediately before the keyword so an unrelated "you"
    elsewhere in a long sentence does not suppress a genuine signal.
    """
    for m in _kw_pattern(keyword).finditer(sentence_low):
        window = sentence_low[max(0, m.start() - 40): m.start()]
        if _READER_ADDRESS.search(window):
            return True
    return False


def _guard_support_hiring(sentence_low: str, hits: list[str]) -> bool:
    if all(_mentions_reader(k, sentence_low) for k in hits):
        return False
    return bool(_HIRING_CONTEXT.search(sentence_low))


def _mentions_self(keyword: str, sentence_low: str) -> bool:
    """True when the company claims the thing ("our help center", "we have ... in our
    help center"). Looks backward only, so "our" must precede the noun it owns."""
    for m in _kw_pattern(keyword).finditer(sentence_low):
        window = sentence_low[max(0, m.start() - 60): m.start()]
        if _SELF_REFERENCE.search(window):
            return True
    return False


def _guard_help_center(sentence_low: str, hits: list[str]) -> bool:
    """A help centre counts only when the company says it is theirs.

    Without this the rule fires on generic advice ("A Help Center that directly
    addresses your most common ticket types...") and on pricing bullets ("- Public
    help center"), both of which would be quoted in a brief as though the prospect
    had told us something about themselves.
    """
    if all(_mentions_reader(k, sentence_low) for k in hits):
        return False
    return any(_mentions_self(k, sentence_low) for k in hits)


def _guard_funding_event(sentence_low: str, hits: list[str]) -> bool:
    return bool(_INVESTOR_CONTEXT.search(sentence_low))


# signal_type -> (sentence_lower, matched_keywords) -> keep?
GUARDS: dict[str, object] = {
    "support_hiring": _guard_support_hiring,
    "help_center": _guard_help_center,
    "funding_event": _guard_funding_event,
}


def passes_guard(signal_type: str, sentence_low: str, hits: list[str]) -> bool:
    guard = GUARDS.get(signal_type)
    return True if guard is None else bool(guard(sentence_low, hits))


@dataclass
class SignalCandidate:
    signal_type: str
    evidence_quote: str
    source_url: str
    confidence: float
    mapped_project: str | None = None
    recency_days: int | None = None
    is_anti_signal: bool = False
    verification: str = ""            # set by verify_signals: "verbatim" | "reattributed"
    meta: dict = field(default_factory=dict)


@lru_cache(maxsize=1024)
def _kw_pattern(kw: str) -> re.Pattern:
    """Word-boundary matcher so 'our clients' never matches inside 'your clients'."""
    return re.compile(r"\b" + re.escape(kw) + r"\b")


def _kw_hits(keywords: list[str], text_low: str) -> list[str]:
    return [k for k in keywords if _kw_pattern(k).search(text_low)]


def split_sentences(text: str) -> list[str]:
    # split on sentence enders and newlines/bullets; keep chunks of reasonable length
    parts = re.split(r"(?<=[.!?])\s+|\n+|•|·|•", text)
    out = []
    for p in parts:
        p = p.strip()
        if 12 <= len(p) <= 400:
            out.append(p)
    return out


# How many candidates of one type a *document* shows. This is a presentation limit,
# applied in `research/brief.py`, not an extraction limit.
#
# It used to live in the extractor, capped at three across the whole corpus, and
# `eval/` showed what that cost: a genuine "AI-powered helpdesk" on intercom.com's
# help-centre page was scored a false negative purely because three other pages had
# already used up the type's budget. Extraction now finds everything and the brief
# decides what to print, so the number measured is the extractor's and a later page
# is no longer penalised for being later.
MAX_SHOWN_PER_TYPE = 3


class HeuristicExtractor:
    """Deterministic, offline. Every quote is a literal substring -> always verifies."""

    def extract(self, corpus: dict[str, str]) -> list[SignalCandidate]:
        candidates: list[SignalCandidate] = []
        seen: set[tuple[str, str]] = set()
        for url, text in corpus.items():
            for sentence in split_sentences(text):
                low = sentence.lower()
                for stype, keywords, mapped, base_conf, is_anti in SIGNAL_RULES:
                    hits = _kw_hits(keywords, low)
                    if not hits:
                        continue
                    if not passes_guard(stype, low, hits):
                        continue
                    key = (stype, normalize_ws(sentence)[:120])
                    if key in seen:
                        continue
                    seen.add(key)
                    conf = min(0.9, base_conf + 0.05 * (len(hits) - 1))
                    candidates.append(SignalCandidate(
                        signal_type=stype,
                        evidence_quote=sentence,
                        source_url=url,
                        confidence=round(conf, 2),
                        mapped_project=mapped,
                        is_anti_signal=is_anti,
                    ))
        return candidates


class LLMExtractor:
    """Higher-recall extraction via the LLM router. Output is still verified."""

    def extract(self, corpus: dict[str, str], kernel: Kernel) -> list[SignalCandidate]:
        from ..llm import NoLLMAvailable, llm_complete  # lazy import
        from ..prompts import load_prompt

        system = load_prompt("researcher")
        # keep prompt bounded; concatenate sources with URL markers
        blocks = []
        for url, text in corpus.items():
            blocks.append(f"### SOURCE: {url}\n{text[:6000]}")
        corpus_text = "\n\n".join(blocks)[:24000]
        signal_types = [r[0] for r in SIGNAL_RULES]
        prompt = (
            f"NICHE PROBLEM: {kernel.problem.name}\n"
            f"Allowed signal_type values: {', '.join(signal_types)}\n\n"
            "From the SOURCES below, extract company facts and signals relevant to the niche. "
            "Return STRICT JSON: {\"signals\": [{\"signal_type\": ..., \"evidence_quote\": "
            "\"verbatim substring copied EXACTLY from a source\", \"source_url\": ..., "
            "\"confidence\": 0.0-1.0}]}. The evidence_quote MUST be an exact substring of the "
            "source text — do not paraphrase. Return an empty list if nothing qualifies.\n\n"
            f"SOURCES:\n{corpus_text}"
        )
        try:
            result = llm_complete(prompt, task="extraction", system=system, json_mode=True)
        except NoLLMAvailable:
            return []

        candidates: list[SignalCandidate] = []
        for sig in _parse_signals_json(result.text):
            stype = sig.get("signal_type", "").strip()
            rule = next((r for r in SIGNAL_RULES if r[0] == stype), None)
            # The guards apply to LLM output too. A model is, if anything, more prone
            # to reading "your support team" in marketing copy as a fact about the
            # company, and a confident mislabel is worse than a keyword one.
            quote_low = sig.get("evidence_quote", "").lower()
            if rule and not passes_guard(stype, quote_low, _kw_hits(rule[1], quote_low)):
                log.info("dropped guarded LLM signal (%s): %s", stype, quote_low[:80])
                continue
            candidates.append(SignalCandidate(
                signal_type=stype or "other",
                evidence_quote=sig.get("evidence_quote", ""),
                source_url=sig.get("source_url", ""),
                confidence=float(sig.get("confidence", 0.6) or 0.6),
                mapped_project=(rule[2] if rule else None),
                is_anti_signal=(rule[4] if rule else False),
            ))
        return candidates


def _parse_signals_json(text: str) -> list[dict]:
    text = text.strip()
    # tolerate code fences
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", text).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # try to locate the first {...} object
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError:
            return []
    sigs = data.get("signals", []) if isinstance(data, dict) else []
    return [s for s in sigs if isinstance(s, dict)]


# Disqualifying keywords per anti-signal type — used to gate LLM classifications.
_ANTI_KEYWORDS: dict[str, list[str]] = {r[0]: r[1] for r in SIGNAL_RULES if r[4]}


def anti_signal_confirmed(signal_type: str, quote: str) -> bool:
    """An anti-signal (ai_native/agency) is trusted only if its own quote contains a
    real disqualifying keyword. Prevents an LLM mislabel (e.g. tagging an "open source"
    quote as ai_native) from wrongly disqualifying a prospect — "evidence or it didn't
    happen" applied to the *classification*, not just the quote's existence.
    """
    kws = _ANTI_KEYWORDS.get(signal_type)
    if not kws:
        return True  # not an anti-signal we gate
    return bool(_kw_hits(kws, quote.lower()))


def verify_signals(
    candidates: list[SignalCandidate], corpus: dict[str, str], runlog: RunLog | None = None
) -> list[SignalCandidate]:
    """Drop any candidate whose quote is not verbatim in the corpus (fail-closed),
    and any anti-signal whose quote doesn't contain a real disqualifying keyword."""
    verified: list[SignalCandidate] = []
    for c in candidates:
        vr = verify_quote(c.evidence_quote, c.source_url, corpus)
        if not vr.ok:
            log.info("dropped unverified signal (%s): %s", vr.reason, c.evidence_quote[:80])
            if runlog:
                runlog.signals_rejected_unverified += 1
            continue
        if c.is_anti_signal and not anti_signal_confirmed(c.signal_type, c.evidence_quote):
            log.info("dropped mislabeled anti-signal (%s, no keyword): %s",
                     c.signal_type, c.evidence_quote[:80])
            if runlog:
                runlog.signals_rejected_unverified += 1
            continue
        if vr.source_url and vr.source_url != c.source_url:
            c.source_url = vr.source_url
        # Snap the quote to the exact source text. Matching tolerates transcription
        # noise (case, curly quotes, a trailing ellipsis); the document must not.
        # This is what keeps a lenient match from ever putting a paraphrase in front
        # of a prospect — the displayed quote is always their own characters.
        if vr.matched_text and vr.matched_text != c.evidence_quote:
            c.evidence_quote = vr.matched_text
        c.verification = "reattributed" if vr.reason == "reattributed" else "verbatim"
        verified.append(c)
        if runlog:
            runlog.signals_extracted += 1
    verified.sort(key=lambda s: s.confidence, reverse=True)
    return verified


def top_per_type(
    signals: list[SignalCandidate], limit: int = MAX_SHOWN_PER_TYPE
) -> list[SignalCandidate]:
    """The strongest `limit` candidates of each type, spread across source pages.

    Used where a human reads the output. Everything extracted is still persisted;
    this only decides what a document prints.

    Confidence orders the candidates, and then the budget is spread: every source
    page contributes one quote of a type before any page contributes two. `eval/`
    measured what the previous confidence-only rule cost. On plausible.io all eleven
    growth_pressure candidates score 0.5, so the three the brief printed were simply
    the first three found — all from the homepage, one of them the table row
    "- Paying subscribers" — while "We added more new paying subscribers than in any
    other month in our seven-year history" sat on the blog, extracted and never
    shown. Three quotes from one page is a worse brief than one quote from each of
    three, and it is also a worse *argument*: repeated evidence from a single page
    reads as one observation, not three.

    This is a presentation rule, so it moves `shown_evidence_accuracy` and leaves
    precision and recall untouched — that separation is the point of having both.
    """
    by_type: dict[str, list[SignalCandidate]] = {}
    for s in sorted(signals, key=lambda x: x.confidence, reverse=True):
        by_type.setdefault(s.signal_type, []).append(s)

    kept: list[SignalCandidate] = []
    for candidates in by_type.values():
        # nth appearance of this source page within this type: 0 for its first
        # candidate, 1 for its second, and so on
        seen_per_url: dict[str, int] = {}
        ranked = []
        for s in candidates:
            rank = seen_per_url.get(s.source_url, 0)
            seen_per_url[s.source_url] = rank + 1
            ranked.append((rank, s))
        ranked.sort(key=lambda pair: (pair[0], -pair[1].confidence))
        kept.extend(s for _, s in ranked[:limit])

    kept.sort(key=lambda x: x.confidence, reverse=True)
    return kept


def extract_signals(
    corpus: dict[str, str], kernel: Kernel, runlog: RunLog | None = None, *, prefer_llm: bool = True
) -> list[SignalCandidate]:
    """Extract + verify signals. LLM if available, else/also heuristic backfill."""
    from ..config import get_settings

    candidates: list[SignalCandidate] = []
    used_llm = False
    if prefer_llm and get_settings().has_any_llm():
        candidates = LLMExtractor().extract(corpus, kernel)
        used_llm = bool(candidates)

    verified = verify_signals(candidates, corpus, runlog)

    # Heuristic backfill: always run when LLM produced nothing verified, or wasn't used.
    if not verified:
        heur = HeuristicExtractor().extract(corpus)
        verified = verify_signals(heur, corpus, runlog)
        if runlog and used_llm:
            runlog.note("LLM yielded no verified signals; used heuristic backfill")
    return verified
