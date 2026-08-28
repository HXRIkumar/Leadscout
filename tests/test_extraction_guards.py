"""Guards that took extraction precision from 10.5% to 91.7%.

Each guard exists because `eval/` reported a specific false positive from a real
page. The comment on each test names the sentence that motivated it, so a future
reader can tell a deliberate rule from an accident.

The guards are written as general rules about English, not as patches for
individual sentences — the *your* test, the hiring-word test and the
funding-word test would each fire the same way on text nobody has seen.
"""

from __future__ import annotations

import pytest

from leadscout.research.extract import (
    SIGNAL_RULES,
    HeuristicExtractor,
    passes_guard,
    top_per_type,
)

TYPES = {r[0] for r in SIGNAL_RULES}


def _types(text: str) -> set[str]:
    corpus = {"https://acme.test/x": text}
    return {c.signal_type for c in HeuristicExtractor().extract(corpus)}


# ------------------------------------------------------- addressing the reader


@pytest.mark.parametrize("sentence", [
    # tailscale.com/pricing — a support contact instruction in a pricing footer
    "Choose your plan on the Billing page and reach out to our Support team.",
    # gorgias.com — marketing copy about what the product shows you
    "See exactly how much revenue your support team generates.",
    # gorgias.com/blog — a definition in an explainer article
    "Ticket volume is the total number of inquiries your support team receives.",
])
def test_support_hiring_ignores_sentences_aimed_at_the_reader(sentence):
    assert "support_hiring" not in _types(sentence)


def test_help_center_ignores_a_pricing_feature_bullet():
    """intercom.com/pricing — "- Public help center" is a thing being sold.

    Quoting a price-list bullet in a brief as evidence the prospect runs a help
    centre is the kind of thing that ends a sales conversation.
    """
    assert "help_center" not in _types("Public help center and multilingual Help Center.")


def test_help_center_ignores_generic_advice():
    """gorgias.com/blog — advice to the reader, not a fact about Gorgias."""
    text = ("A Help Center that directly addresses your most common ticket types "
            "is the highest-leverage tool for sustained volume reduction.")
    assert "help_center" not in _types(text)


def test_help_center_still_fires_when_the_company_claims_it():
    text = ("To make things easy for customers, we have extensive public "
            "documentation of our product in our help center.")
    assert "help_center" in _types(text)


# --------------------------------------------------------------- hiring words


def test_a_job_title_in_a_testimonial_is_not_a_hiring_signal():
    """gorgias.com/careers — an employee's job title under their quote."""
    assert "support_hiring" not in _types(
        "Aleksandra Pavic - Customer Success - Belgrade, a great teammate."
    )


def test_support_hiring_fires_on_an_actual_opening():
    text = "We are hiring a Customer Support Specialist and 3 support engineers."
    assert "support_hiring" in _types(text)


@pytest.mark.parametrize("phrasing", [
    "We're looking for a support engineer to join our team.",
    "Open roles: technical support representative, remote.",
    "Now hiring a head of support in Berlin.",
])
def test_support_hiring_recognises_the_common_ways_of_saying_it(phrasing):
    assert "support_hiring" in _types(phrasing)


# -------------------------------------------------------------- funding words


def test_backed_by_the_best_is_not_a_funding_event():
    """gorgias.com — the heading introduces customers and partners, not investors."""
    assert "funding_event" not in _types(
        "Backed by the best. The most trusted names in ecommerce choose us."
    )


def test_funding_still_fires_when_investors_are_named():
    assert "funding_event" in _types(
        "We are backed by Sequoia and closed our Series A funding round last month."
    )


def test_a_declaration_of_no_funding_is_not_a_funding_event():
    """plausible.io — "self-funded" must never be read as "funded"."""
    text = ("We're a completely independent, self-funded, bootstrapped and "
            "profitable team of 10.")
    assert "funding_event" not in _types(text)


# ------------------------------------------------- rules deleted, not patched


def test_the_keyword_widget_rule_is_gone():
    """A company naming a vendor in prose is not evidence it uses that vendor.

    gorgias.com says "Gorgias" constantly; helpscout.com says "Help Scout". The
    keyword rule made every support vendor its own prospect. `techstack.detect_widgets`
    owns this signal now, from script fingerprints in the page HTML.
    """
    assert "support_widget" not in {r[0] for r in SIGNAL_RULES}
    assert "support_widget" not in _types(
        "Get to know Gorgias. See our head-to-head pages for Zendesk and Intercom."
    )


def test_the_keyword_changelog_rule_is_gone():
    """It fired on evidence of the opposite of the signal it claimed.

    plausible.io/changelog opens "Plausible is updated multiple times per week" —
    a well-maintained changelog — and the rule read that as docs lagging. It also
    fired on the *Changelog podcast*. `feeds.detect_product_launches` owns dated
    release signals now.
    """
    assert "docs_lagging" not in {r[0] for r in SIGNAL_RULES}
    assert "docs_lagging" not in _types(
        "What's new in Plausible Analytics. Plausible is updated multiple times per week."
    )


def test_response_time_alone_is_not_a_complaint():
    """intercom RSS — "correlating CX Score with first response time" is a metric."""
    assert "support_complaints" not in _types(
        "We started by correlating CX Score with metrics like first response time."
    )


def test_support_complaints_still_fires_on_an_actual_complaint():
    assert "support_complaints" in _types(
        "Customers tell us the support is slow and they are still waiting for a reply."
    )


# ------------------------------------------------- cap moved to presentation


def test_extraction_is_no_longer_capped_per_type():
    """The cap used to run during extraction, across the whole corpus, so a real
    signal on the fourth page scored as a miss because three earlier pages had
    used the budget."""
    pages = {
        f"https://acme.test/{i}": f"Our team is rapidly growing, page {i} of many."
        for i in range(6)
    }
    found = HeuristicExtractor().extract(pages)
    growth = [c for c in found if c.signal_type == "growth_pressure"]
    assert len(growth) == 6, "extraction must not drop signals to keep a document short"


def test_the_document_still_shows_only_the_strongest_few():
    pages = {
        f"https://acme.test/{i}": f"Our team is rapidly growing, page {i} of many."
        for i in range(6)
    }
    shown = top_per_type(HeuristicExtractor().extract(pages))
    assert len([c for c in shown if c.signal_type == "growth_pressure"]) == 3


def test_top_per_type_keeps_the_highest_confidence_ones():
    from leadscout.research.extract import SignalCandidate

    cands = [SignalCandidate("t", f"q{i}", "u", confidence=i / 10) for i in range(6)]
    kept = top_per_type(cands, limit=2)
    assert [c.confidence for c in kept] == [0.5, 0.4]


def test_the_display_budget_is_spread_across_source_pages():
    """One quote from each of three pages beats three from one page.

    `eval/` measured this: on plausible.io every growth_pressure candidate scores the
    same 0.5, so the brief printed the first three found — all from the homepage, one
    of them the bare table row "- Paying subscribers" — while the strongest sentences
    sat on /about and /blog, extracted and never shown.
    """
    from leadscout.research.extract import SignalCandidate

    cands = [
        SignalCandidate("growth_pressure", "home a", "https://acme.test/", 0.5),
        SignalCandidate("growth_pressure", "home b", "https://acme.test/", 0.5),
        SignalCandidate("growth_pressure", "home c", "https://acme.test/", 0.5),
        SignalCandidate("growth_pressure", "about", "https://acme.test/about", 0.5),
        SignalCandidate("growth_pressure", "blog", "https://acme.test/blog", 0.5),
    ]
    shown = top_per_type(cands, limit=3)
    assert {c.source_url for c in shown} == {
        "https://acme.test/", "https://acme.test/about", "https://acme.test/blog"
    }


def test_confidence_still_outranks_page_variety_within_a_slot():
    """Spreading the budget must not promote a weak quote over a strong one.

    Each page gets its first slot before any page gets a second, but *which* quote a
    page contributes, and which pages make the cut at all, is still confidence."""
    from leadscout.research.extract import SignalCandidate

    cands = [
        SignalCandidate("growth_pressure", "weak home", "https://acme.test/", 0.4),
        SignalCandidate("growth_pressure", "strong home", "https://acme.test/", 0.9),
        SignalCandidate("growth_pressure", "weak blog", "https://acme.test/blog", 0.3),
    ]
    shown = top_per_type(cands, limit=2)
    assert [c.evidence_quote for c in shown] == ["strong home", "weak blog"]

    # and with only one slot, the strongest quote anywhere wins
    assert [c.evidence_quote for c in top_per_type(cands, limit=1)] == ["strong home"]


def test_spreading_the_budget_does_not_change_what_was_extracted():
    """It is a presentation rule. Extraction is uncapped and stays uncapped, which is
    why it moves `shown_evidence_accuracy` in eval/ and leaves precision alone."""
    pages = {
        f"https://acme.test/{i}": f"Our team is rapidly growing, page {i} of many."
        for i in range(6)
    }
    found = HeuristicExtractor().extract(pages)
    assert len(found) == 6
    assert len(top_per_type(found)) == 3


# --------------------------------------------------------------- guard basics


def test_passes_guard_is_permissive_for_unguarded_types():
    assert passes_guard("growth_pressure", "anything at all", ["rapidly growing"])


def test_every_guarded_type_still_exists_as_a_rule():
    """A guard for a deleted rule would be dead code that reads as protection."""
    from leadscout.research.extract import GUARDS

    assert set(GUARDS) <= TYPES
