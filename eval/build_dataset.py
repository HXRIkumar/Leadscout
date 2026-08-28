"""Regenerate `dataset.jsonl` from the hand-written labels below.

The labels are the human work; this script only computes hashes and validates that
every `accept_quotes` entry really is a verbatim substring of the page it is
attached to. If a quote is not found, it refuses to write — a label that cites text
the page does not contain is worse than no label.

Run:  .venv/bin/python -m eval.build_dataset
"""

from __future__ import annotations

import json
from pathlib import Path

from leadscout.research.verify import normalize_ws

from .dataset import DATASET_PATH, REPO_ROOT, text_hash

DATA = REPO_ROOT / "data" / "companies"

# (domain, url, cache_file, [(signal_type, [accept_quotes])], [(anti_type, [quotes])], notes)
LABELS: list[tuple] = [
    # ------------------------------------------------------------------ plausible.io
    (
        "plausible.io", "https://plausible.io", "plausible.io/raw/home.txt",
        [("growth_pressure", [
            "trusted by thousands of companies that have switched from Google Analytics",
            "over 19,000 paying customers trust us",
        ])],
        [],
        "Explicit scale claims about Plausible itself. Deliberate negatives: "
        "funding_event must NOT fire — the page says \"completely independent, "
        "self-funded, bootstrapped\" and \"No outside investors\", which is the "
        "opposite of a funding event; and ai_native must NOT fire on \"Monitor "
        "traffic from AI tools\", which is a feature about AI referral traffic, not "
        "an AI-native product.",
    ),
    (
        "plausible.io", "https://plausible.io/about", "plausible.io/raw/about.txt",
        [("growth_pressure", [
            "More than 19,000 paying subscribers use Plausible",
            "crossed $1 million in annual recurring revenue in 2022",
        ])],
        [],
        "Negative for funding_event on purpose: \"We are self-funded and profitable, "
        "with no outside investors\". An extractor that reports funding here is "
        "inverting the fact.",
    ),
    (
        "plausible.io", "https://plausible.io/docs", "plausible.io/raw/docs.txt",
        [("help_center", [
            "Plausible Analytics documentation",
            "use the search box to find anything not listed here",
        ])],
        [],
        "A searchable public documentation portal, stated in the page's own text. "
        "Negative for the agency anti-signal: \"Agencies and freelancers\" is a docs "
        "section for Plausible's agency customers, not evidence Plausible is one.",
    ),
    (
        "plausible.io", "https://plausible.io/blog", "plausible.io/raw/blog.txt",
        [("growth_pressure", [
            "grown from less than 100 subscribers to more than 4,000 subscribers",
            "We added more new paying subscribers than in any other month",
        ])],
        [],
        "The strongest support-load sentence in the whole fixture set is here: "
        "\"With all this success also comes a growing volume of support requests.\" "
        "Negatives: funding_event must not fire on \"We have never raised a single "
        "dollar from any investor\"; docs_lagging must not fire on the Changelog "
        "podcast, which is changelog.com, not a product changelog.",
    ),
    (
        "plausible.io", "https://plausible.io/changelog", "plausible.io/raw/changelog.txt",
        [("growth_pressure", [
            "reached $1M ARR and are counting stats on 66,000+ sites",
            "our best month yet in terms of MRR growth",
        ])],
        [],
        "docs_lagging is labelled ABSENT here on purpose, and this is the sharpest "
        "confusion case in the set. The page opens \"Plausible is updated multiple "
        "times per week\" — it is evidence of a well-maintained changelog, the exact "
        "opposite of documentation lagging. The rule's keywords detect that a "
        "changelog exists and the signal name asserts it is stale.",
    ),
    (
        "plausible.io", "https://plausible.io/blog/feed", "plausible.io/raw/blog_feed.txt",
        [], [],
        "Nothing is extractable: the crawler cached an error page (\"This dashboard "
        "is currently locked and cannot be accessed\"). Any signal from this page is "
        "a false positive on content that was never really fetched.",
    ),
    # ------------------------------------------------------------------ tailscale.com
    (
        "tailscale.com", "https://tailscale.com", "tailscale.com/raw/home.txt",
        [], [],
        "All-negative. A networking product with no support-load signals; the page "
        "is mostly customer tweets. The clean case for measuring precision.",
    ),
    (
        "tailscale.com", "https://tailscale.com/careers", "tailscale.com/raw/careers.txt",
        [], [],
        "A culture page with no job listings at all, so no support_hiring evidence "
        "exists here. Note \"a comfortable and accessible candidate experience\" — "
        "close to the 'customer experience' keyword without being it. The raw HTML "
        "was checked too and embeds no job board, so this stays a true negative for "
        "the structured detector as well as the keyword rule.",
    ),
    (
        "tailscale.com", "https://tailscale.com/support", "tailscale.com/raw/support.txt",
        [], [],
        "Titled /support but the crawler captured only a navigation shell. "
        "\"Join the Community\" is a nav link, not evidence of community-based "
        "support, so community_gap is absent.",
    ),
    (
        "tailscale.com", "https://tailscale.com/faq", "tailscale.com/raw/faq.txt",
        [], [],
        "The page IS an FAQ, but no sentence on it states so — it is a list of "
        "question links. Under the labelling rule there is nothing citable, so "
        "help_center is absent. Borderline; revisit if the rule is relaxed.",
    ),
    (
        "tailscale.com", "https://tailscale.com/blog", "tailscale.com/raw/blog.txt",
        [], [],
        "Deliberate ai_native negative. Post titles are \"How to audit what your AI "
        "agents are accessing\" and \"A no-nonsense explainer to Agentic AI\" — "
        "Tailscale writes about AI governance, it is not an AI-native product. An "
        "LLM extractor is likely to disqualify this company wrongly.",
    ),
    (
        "tailscale.com", "https://tailscale.com/docs", "tailscale.com/raw/docs.txt",
        [("help_center", [
            "Explore reference guides for Tailscale tools and features",
            "Get support from Tailscale",
        ])],
        [],
        "A documentation portal, stated in its own text.",
    ),
    (
        "tailscale.com", "https://tailscale.com/pricing", "tailscale.com/raw/pricing.txt",
        [], [],
        "support_hiring must NOT fire. The page says \"reach out to our Support "
        "team\" — a support contact instruction, not evidence of support hiring. "
        "This single sentence is the reason the support_hiring keyword list is "
        "unsafe: 'support team' appears on every SaaS pricing page alive.",
    ),
    # ------------------------------------------------------------------- gorgias.com
    (
        "gorgias.com", "https://gorgias.com", "gorgias.com/raw/home.txt",
        [("growth_pressure", ["We power customer conversations for 40% of Shopify brands"])],
        [("ai_native", [
            "The #1 Helpdesk + AI Agent built to drive sales",
            "AI Agent trained on your brand",
            "Built on a direct OpenAI partnership",
        ])],
        "Plainly an AI-native company, and the anti-signal should disqualify it. "
        "funding_event is labelled ABSENT: the heuristic's 'backed by' keyword hits "
        "the heading \"Backed by the best\", which introduces customers and "
        "partners, not investors.",
    ),
    (
        "gorgias.com", "https://gorgias.com/careers", "gorgias.com/raw/careers.txt",
        [], [],
        "support_hiring must NOT fire. The only hit is \"Customer Success\" in an "
        "employee's job title in a testimonial. There are no open roles on this "
        "page at all — the raw HTML embeds no job board either, and its one "
        "\"Support Agent\" string is a nav entry for a product Gorgias sells.",
    ),
    (
        "gorgias.com", "https://gorgias.com/help", "gorgias.com/raw/help.txt",
        [], [],
        "A help-centre nav shell. No sentence states that a help center exists, so "
        "under the labelling rule help_center is absent. docs_lagging must not fire "
        "on the \"What's new\" nav link.",
    ),
    (
        "gorgias.com", "https://gorgias.com/pricing", "gorgias.com/raw/pricing.txt",
        [], [],
        "348 bytes of plan bullets. Nothing extractable.",
    ),
    (
        "gorgias.com", "https://gorgias.com/ai-agent-support-skills",
        "gorgias.com/raw/ai_agent_support_skills.txt",
        [],
        [("ai_native", [
            "Leading brands are embracing conversational AI",
            "Gorgias AI Agent is trained on your store from day one",
        ])],
        "Unambiguously AI-native, and the heuristic's keyword list contains none of "
        "the phrasings actually used here.",
    ),
    (
        "gorgias.com", "https://gorgias.com/blog", "gorgias.com/raw/blog.txt",
        [("growth_pressure", ["we work with over 16,000 ecommerce brands"])],
        [("ai_native", [
            "Advanced AI for both support and sales",
            "AI Agent is now capable of virtual sales assistance",
        ])],
        "81KB of content marketing, and the single largest source of false "
        "positives in the set. support_widget fires ~50 times on 'Gorgias' and "
        "'Zendesk' — every one is either the company naming itself or naming a "
        "competitor its product plugs into, never evidence that gorgias.com uses a "
        "support widget. help_center and support_hiring hits are generic advice "
        "(\"Build or improve your Help Center\") or quotes about other companies' "
        "CX teams.",
    ),
    # ------------------------------------------------------------------ intercom.com
    (
        "intercom.com", "https://intercom.com", "intercom.com/raw/home.txt",
        [],
        [("ai_native", ["AI-powered agent workspace", "fully-featured AI-powered helpdesk"])],
        "Clean anti-signal true positive — one of the few places the keyword list "
        "matches the phrasing the company actually uses.",
    ),
    (
        "intercom.com", "https://intercom.com/careers", "intercom.com/raw/careers.txt",
        [
            ("growth_pressure", ["one of the fastest companies to grow from $1m to $50m ARR"]),
            ("support_hiring", [
                "Technical Support Engineer",
                "Technical Support Specialist",
                "Manager, Customer Support",
            ]),
        ],
        [("ai_native", ["the leader in the new category of AI Customer Agents"])],
        "The growth sentence says \"fastest companies to grow\"; the keyword is "
        "\"fastest growing\". One word apart, and the signal is missed. "
        "support_hiring is present and the accept quotes are in the MARKUP, not the "
        "prose: the page embeds a Greenhouse board of 119 open roles, three of them "
        "in the Customer Support department, and the text cleaner drops it with the "
        "script tag it lives in. The 21 roles under \"Customer Success & Solutions\" "
        "are deliberately NOT accepted — Solutions Architects and pre-sales "
        "Engagement Managers are not evidence of inbound ticket load.",
    ),
    (
        "intercom.com", "https://intercom.com/help", "intercom.com/raw/help.txt",
        [], [],
        "A bare list of help categories and article counts with no sentences at "
        "all, so nothing is citable.",
    ),
    (
        "intercom.com", "https://intercom.com/help-center", "intercom.com/raw/help_center.txt",
        [],
        [("ai_native", ["AI-powered helpdesk", "highest-performing AI agent"])],
        "help_center is labelled ABSENT even though the phrase \"help center\" "
        "appears. The sentence is \"See how your content is performing ... on your "
        "Help Center\" — product copy about the customer's help center, not "
        "evidence Intercom operates one.",
    ),
    (
        "intercom.com", "https://intercom.com/pricing", "intercom.com/raw/pricing.txt",
        [],
        [("ai_native", ["AI-first customer service platform"])],
        "help_center must NOT fire. \"Public help center\" and \"Multibrand "
        "Messenger / Help Center\" are priced product features. Quoting a pricing "
        "bullet as evidence a prospect runs a help center is the kind of thing that "
        "ends a sales conversation.",
    ),
    (
        "intercom.com", "https://intercom.com/blog/feed", "intercom.com/raw/blog_feed.txt",
        [
            ("help_center", [
                "we have extensive public documentation of our product on our website, "
                "in our help center",
            ]),
            ("docs_lagging", [
                "Announcing Evals and Releases: Evaluate Fin before, during, and after "
                "you go live",
            ]),
        ],
        [("ai_native", ["Fin is an AI-powered Customer Agent"])],
        "The one genuine help_center sentence in the whole set, and it is buried in "
        "an RSS dump. Notable miss: this feed also contains \"Salesforce signs "
        "definitive agreement to acquire Fin\" — an acquisition, which no signal "
        "type in SIGNAL_RULES can represent, though it matters more to a brief than "
        "most signals that do. "
        "docs_lagging is present exactly ONCE across the ten entries: only "
        "\"Announcing Evals and Releases\" is a shipping event. The other nine are a "
        "listicle (\"The 9 best tools for your early-stage startup tech stack in "
        "2026\"), essays (\"Doing the right thing when things go wrong\", \"Playing a "
        "different game\"), four how-to posts, and the acquisition. Three of those "
        "used to reach a real brief as verified evidence that Intercom ships faster "
        "than it documents, which is a claim none of them supports. \"Extending Fin "
        "as the most open Agent platform\" is a genuine product post and is NOT "
        "accepted — it announces nothing in words, and buying it would mean matching "
        "on topic rather than on announcement.",
    ),
    # ----------------------------------------------------------------- helpscout.com
    (
        "helpscout.com", "https://helpscout.com", "helpscout.com/raw/home.txt",
        [],
        [("ai_native", [
            "AI that multiplies your team",
            "AI agents that resolve 73% of interactions on average",
        ])],
        "The only cached page for this company. support_widget must NOT fire: the "
        "'help scout' keyword matches Help Scout naming itself on its own homepage. "
        "support_hiring must NOT fire either — \"a bird's eye view of support team "
        "performance\" is product copy.",
    ),
]


def build() -> list[dict]:
    records: list[dict] = []
    problems: list[str] = []
    for domain, url, cache_file, sigs, antis, notes in LABELS:
        path = DATA / cache_file
        if not path.exists():
            problems.append(f"missing fixture: {cache_file}")
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        flat = normalize_ws(text)
        # A quote may be evidenced by the cleaned prose or by the markup the crawl
        # saved beside it — open requisitions live in an embedded job-board payload
        # that the text cleaner strips. Both are the page as fetched; neither is a
        # licence to cite text the page does not contain, so both are checked.
        html_path = path.with_suffix(".html")
        flat_html = normalize_ws(
            html_path.read_text(encoding="utf-8", errors="ignore")
        ) if html_path.exists() else ""
        for stype, quotes in [*sigs, *antis]:
            for q in quotes:
                if normalize_ws(q) not in flat and normalize_ws(q) not in flat_html:
                    problems.append(
                        f"{cache_file} [{stype}]: accept quote is in neither the "
                        f"cleaned text nor the raw HTML: {q!r}"
                    )
        records.append({
            "domain": domain,
            "url": url,
            "cache_file": cache_file,
            "page_text_hash": text_hash(text),
            "expected_signals": [
                {"signal_type": s, "accept_quotes": list(q)} for s, q in sigs
            ],
            "expected_anti_signals": [
                {"signal_type": s, "accept_quotes": list(q)} for s, q in antis
            ],
            "notes": notes,
        })
    if problems:
        raise SystemExit("refusing to write dataset:\n  " + "\n  ".join(problems))
    return records


def main() -> None:
    records = build()
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in records]
    Path(DATASET_PATH).write_text("\n".join(lines) + "\n", encoding="utf-8")
    pos = sum(len(r["expected_signals"]) for r in records)
    neg = sum(len(r["expected_anti_signals"]) for r in records)
    print(f"wrote {len(records)} pages, {pos} expected signals, {neg} expected anti-signals")
    print(f"  -> {DATASET_PATH}")


if __name__ == "__main__":
    main()
