"""Labelled dataset: schema, loading, and corpus assembly from the cached crawls.

One record per unique cached page. The file is JSONL so a line-level diff shows
exactly which label changed when a number moves.

Record schema
-------------
    domain              str   company the page belongs to
    url                 str   the URL the crawler fetched (verbatim, hand-checked
                              against the `artifacts` table where one exists)
    cache_file          str   path under data/companies/ holding the cleaned text
    page_text_hash      str   sha256 of the cleaned text at labelling time; a
                              mismatch means the fixture changed and the labels
                              must be re-read, not silently re-scored
    expected_signals    list  [{signal_type, accept_quotes: [substring, ...]}]
    expected_anti_signals list same shape, for disqualifying signals
    notes               str   why it is labelled this way, especially for negatives

Labelling rule, applied mechanically to every page
--------------------------------------------------
A signal is *expected* on a page if and only if the page **explicitly states the
fact, about this company**, in a form a careful analyst would paste into a brief as
evidence. Product marketing describing a feature the company *sells* does not count
(Intercom's pricing page lists "Public help center" as a feature; that is not
evidence Intercom runs one). Nor does generic advice content, nor a fact about
someone else's company quoted in a blog post.

"The page" is the page as fetched — its prose *and* its markup. Intercom's careers
page states three open Customer Support requisitions in an embedded job-board
payload, and the text cleaner drops them along with the script tag they live in;
that is a fact about the cleaner, not about the page. `build_dataset.py` validates a
markup-sourced quote against the saved `.html` with the same refuse-to-write check it
applies to prose, so the widened rule is not a widened licence.

`accept_quotes` are substrings of the sentence a correct extraction should cite.
They let the harness separate "fired on the right page for the right reason" from
"fired on the right page by accident", which is the difference between a brief that
holds up in front of a prospect and one that does not.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = Path(__file__).resolve().parent / "dataset.jsonl"


@dataclass(frozen=True)
class Expectation:
    signal_type: str
    accept_quotes: tuple[str, ...] = ()


@dataclass
class Label:
    domain: str
    url: str
    cache_file: str
    page_text_hash: str
    expected_signals: list[Expectation] = field(default_factory=list)
    expected_anti_signals: list[Expectation] = field(default_factory=list)
    notes: str = ""

    @property
    def all_expected(self) -> list[Expectation]:
        return [*self.expected_signals, *self.expected_anti_signals]

    def expected_types(self) -> set[str]:
        return {e.signal_type for e in self.all_expected}

    def accept_quotes_for(self, signal_type: str) -> tuple[str, ...]:
        for e in self.all_expected:
            if e.signal_type == signal_type:
                return e.accept_quotes
        return ()

    def text_path(self, data_root: Path | None = None) -> Path:
        root = data_root or (REPO_ROOT / "data" / "companies")
        return root / self.cache_file

    def read_text(self, data_root: Path | None = None) -> str:
        return self.text_path(data_root).read_text(encoding="utf-8", errors="ignore")

    def html_path(self, data_root: Path | None = None) -> Path:
        """The raw HTML the same crawl saved beside the cleaned text.

        Structured detectors read it — job-board payloads and widget fingerprints
        live in markup the text cleaner strips. The crawler writes `<page>.html` and
        `<page>.txt` together, so the path is derived rather than labelled.
        """
        root = data_root or (REPO_ROOT / "data" / "companies")
        return root / (self.cache_file[: -len(".txt")] + ".html")

    def read_html(self, data_root: Path | None = None) -> str:
        p = self.html_path(data_root)
        if not p.exists():
            return ""
        return p.read_text(encoding="utf-8", errors="ignore")


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _expectations(raw: list) -> list[Expectation]:
    out = []
    for item in raw or []:
        out.append(Expectation(item["signal_type"], tuple(item.get("accept_quotes", ()))))
    return out


def load_dataset(path: Path | None = None) -> list[Label]:
    p = path or DATASET_PATH
    labels: list[Label] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        raw = json.loads(line)
        labels.append(Label(
            domain=raw["domain"],
            url=raw["url"],
            cache_file=raw["cache_file"],
            page_text_hash=raw["page_text_hash"],
            expected_signals=_expectations(raw.get("expected_signals")),
            expected_anti_signals=_expectations(raw.get("expected_anti_signals")),
            notes=raw.get("notes", ""),
        ))
    return labels


class FixtureDrift(Exception):
    """A cached page changed since it was labelled."""


def build_corpus(
    labels: list[Label], data_root: Path | None = None, *, check_hashes: bool = True
) -> dict[str, dict[str, str]]:
    """Assemble {domain: {url: clean_text}} from the cache, exactly as the extractor
    sees it in production.

    Deliberately does NOT call `crawl_company`: that would try to fetch any path
    missing from the cache, which means live network traffic. It also deduplicates
    pages whose text is byte-identical — the crawler fetches `/careers` and `/jobs`
    separately and gets the same page from four of the five sites, and scoring the
    same text twice would charge the extractor a false negative for its own
    de-duplication. The duplicate URLs are reported as a crawl-quality finding
    instead of being folded into the extraction numbers.
    """
    corpora: dict[str, dict[str, str]] = {}
    for label in labels:
        text = label.read_text(data_root)
        if check_hashes and text_hash(text) != label.page_text_hash:
            raise FixtureDrift(
                f"{label.cache_file} changed since it was labelled "
                f"(expected {label.page_text_hash}, got {text_hash(text)}). "
                "Re-read the page and re-label it; do not just update the hash."
            )
        corpora.setdefault(label.domain, {})[label.url] = text
    return corpora


def build_html_corpus(
    labels: list[Label], data_root: Path | None = None
) -> dict[str, dict[str, str]]:
    """{domain: {url: raw_html}} for the same pages `build_corpus` returns.

    Not hash-pinned the way the text is, and deliberately so: the labels are read
    off the *text*, and the only thing the HTML contributes is machine-readable
    markup the text cleaner drops. A page missing its `.html` yields "" rather than
    an error — the structured detectors then find nothing there, which is the
    correct answer, not a crash.
    """
    corpora: dict[str, dict[str, str]] = {}
    for label in labels:
        corpora.setdefault(label.domain, {})[label.url] = label.read_html(data_root)
    return corpora


def duplicate_pages(data_root: Path | None = None) -> dict[str, list[str]]:
    """{sha256: [cache_file, ...]} for cached pages whose text is byte-identical.

    Not part of the score. Reported because it is a real inefficiency: the crawler
    spends its 8-page budget fetching the same page twice.
    """
    root = data_root or (REPO_ROOT / "data" / "companies")
    by_hash: dict[str, list[str]] = {}
    for p in sorted(root.glob("*/raw/*.txt")):
        h = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        by_hash.setdefault(h, []).append(str(p.relative_to(root)))
    return {h: files for h, files in by_hash.items() if len(files) > 1}
