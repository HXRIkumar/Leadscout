"""Open-role detection from job-board payloads embedded in a site's own HTML.

Why this module exists
----------------------
`support_hiring` is the primary ICP trigger in `kernel/icp_signals.md` — a company
that is hiring support staff is a company whose ticket volume is outrunning its
team. When `eval/` first measured the extractor it reported that this signal had
**zero true positives available anywhere in the fixture set**: every cached careers
page is a culture page, and the keyword rule had nothing real to find.

That turned out to be a fact about the *cleaned text*, not about the crawl. Intercom's
careers page is 2.4 MB of HTML that reduces to 2 KB of prose, and the 119 open roles
— titles, departments, locations, application URLs — live in a Greenhouse job-board
payload embedded in a script tag. The text cleaner drops script tags, correctly for
prose and expensively for this. The evidence was in the cache the whole time.

So this reads the raw HTML we already fetched, exactly like `techstack.detect_widgets`
does, and for the same reason: where a structured field exists, parsing it beats
guessing at prose. No new network call is made — the same cached page is read twice.

What counts as support hiring
-----------------------------
The **department** decides, when the payload declares one. Intercom lists 4 roles
under `Customer Support` and 21 under `Customer Success & Solutions`, and the second
group is Solutions Architects, Solutions Engineers, pre-sales Engagement Managers and
AI Deployment Consultants. That is an implementation and pre-sales function, not
inbound ticket handling. Counting it would put "Senior Solutions Engineer- LATAM" in
a brief as evidence that a prospect's support load is growing, which is the same
class of error as the fabricated headcount: confident, specific, and wrong.

Only when a listing declares no department at all does the title decide, and then
only against an explicit support-role phrase.

Evidence
--------
The evidence quote is the job title, which is a verbatim substring of the fetched
HTML, so it passes the same fail-closed verifier as every other claim (SPEC §4.1).
A title shorter than the verifier's minimum is dropped rather than padded.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .extract import RAG, SignalCandidate

# Hosted job boards whose listing JSON is routinely embedded in the company's own
# careers page. The URL is the anchor: it is the one field that identifies an object
# as a job listing regardless of how the page's framework reshaped the rest.
JOB_BOARD_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com")

_LISTING_URL = re.compile(
    r'"absolute_url"\s*:\s*"https?://[^"]*(?:' +
    "|".join(re.escape(h) for h in JOB_BOARD_HOSTS) +
    r')[^"]*"'
)

# A department that fields inbound customer contacts. "Customer Success" is
# deliberately absent — see the module docstring.
_SUPPORT_DEPARTMENT = re.compile(
    r"\b(support|customer service|customer care|customer experience|help ?desk)\b",
    re.IGNORECASE,
)

# Used only when a listing declares no department. Narrower than the department
# test, because a bare title carries no context to disambiguate it.
_SUPPORT_TITLE = re.compile(
    r"\b(customer support|technical support|product support|support engineer|"
    r"support specialist|support agent|support advocate|support representative|"
    r"support rep|head of support|director of support|customer service|"
    r"help ?desk (agent|specialist|analyst))\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class JobListing:
    title: str
    url: str
    department: str = ""
    location: str = ""

    @property
    def is_support_role(self) -> bool:
        if self.department:
            return bool(_SUPPORT_DEPARTMENT.search(self.department))
        return bool(_SUPPORT_TITLE.search(self.title))


def _enclosing_object(text: str, index: int) -> str | None:
    """Return the smallest `{...}` in `text` that contains `index`, or None.

    Scanning braces rather than matching one big regex means the parser does not
    care what order a board emits its fields in, or which extra fields it adds.
    """
    depth = 0
    start = index
    while start >= 0:
        ch = text[start]
        if ch == "}":
            depth += 1
        elif ch == "{":
            if depth == 0:
                break
            depth -= 1
        start -= 1
    if start < 0:
        return None

    depth = 0
    for end in range(start, len(text)):
        ch = text[end]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:end + 1]
    return None


def _name_of(value) -> str:
    """Greenhouse nests `location` and `departments` as `{"name": ...}` objects."""
    if isinstance(value, dict):
        return str(value.get("name") or "")
    if isinstance(value, list) and value:
        return _name_of(value[0])
    if isinstance(value, str):
        return value
    return ""


def parse_job_listings(html: str) -> list[JobListing]:
    """Every job listing embedded in `html`, deduplicated by (title, url).

    Returns [] for a page with no embedded board — which is most pages, and is not
    an error. A listing whose title is not verbatim in the original HTML is dropped:
    the parse ran against an unescaped copy, and a quote that cannot be found in the
    page as fetched must never reach a document.
    """
    if not html or not any(host in html for host in JOB_BOARD_HOSTS):
        return []

    # Frameworks that server-render a payload into a script tag emit it as a JSON
    # string *inside* a JS string, so every quote arrives as `\"`. Unescaping once
    # makes the payload parseable. Indices shift, which is why nothing is quoted from
    # this copy — titles are re-checked against the original HTML before use.
    blob = html.replace('\\"', '"')
    listings: list[JobListing] = []
    seen: set[tuple[str, str]] = set()

    for match in _LISTING_URL.finditer(blob):
        raw = _enclosing_object(blob, match.start())
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        title = str(obj.get("title") or "").strip()
        url = str(obj.get("absolute_url") or "").strip()
        if not title or not url or title not in html:
            continue

        key = (title, url)
        if key in seen:
            continue
        seen.add(key)
        listings.append(JobListing(
            title=title,
            url=url,
            department=_name_of(obj.get("departments") or obj.get("department")),
            location=_name_of(obj.get("location") or obj.get("locations")),
        ))
    return listings


def support_roles(html: str) -> list[JobListing]:
    """The support-facing subset of `parse_job_listings`, deduplicated by title.

    Two Technical Support Engineer reqs in two cities are one piece of evidence for
    a brief, not two, so the duplicate title is folded away here rather than in the
    document layer.
    """
    out: list[JobListing] = []
    seen: set[str] = set()
    for listing in parse_job_listings(html):
        if not listing.is_support_role or listing.title in seen:
            continue
        seen.add(listing.title)
        out.append(listing)
    return out


def detect_support_hiring(html_by_url: dict[str, str]) -> list[SignalCandidate]:
    """Emit one support_hiring SignalCandidate per distinct open support role.

    Takes the same `{url: raw_html}` map the widget detector is verified against, so
    it operates only on pages already fetched compliantly — no new network call.
    """
    out: list[SignalCandidate] = []
    seen: set[str] = set()
    for url, html in html_by_url.items():
        roles = support_roles(html or "")
        for role in roles:
            if role.title in seen:
                continue
            seen.add(role.title)
            out.append(SignalCandidate(
                signal_type="support_hiring",
                evidence_quote=role.title,
                source_url=url,
                # A posted requisition is a stronger and far more specific claim
                # than a keyword in marketing prose, and it is dated by definition.
                confidence=0.85,
                mapped_project=RAG,
                meta={
                    "job_url": role.url,
                    "department": role.department,
                    "location": role.location,
                    "open_support_roles": len(roles),
                },
            ))
    return out
