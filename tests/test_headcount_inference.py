"""Regression tests for support-headcount inference (NIGHT_BUILD task 1).

The old implementation regexed any 1–2 digit number out of a hiring quote and took
the max, so "We offer 24/7 support" produced headcount 24 and a fabricated
"≈ $462,000/yr" headline in a document sent to a prospect. A missing number is
fine; a wrong one is not.
"""

import pytest

from leadscout.diagnose import estimate_cost
from leadscout.diagnose.cost import _headcounts_in, _infer_headcount
from leadscout.kernel import load_kernel
from leadscout.research.extract import SignalCandidate


def _sig(quote: str) -> SignalCandidate:
    return SignalCandidate("support_hiring", quote, "https://acme.com/careers", 0.7)


# Strings that must NOT yield a headcount.
ADVERSARIAL = [
    "We offer 24/7 support to every customer on every plan.",
    "Our 24x7 support engineers are always one message away.",
    "Support hours are 9-5, Monday to Friday, excluding holidays.",
    "We resolve 95% of support tickets on the first reply.",
    "Since 2019 our support team has answered every question.",
    "Support plans start at $49 per agent per month.",
    "24/7/365 support is included with the Enterprise tier.",
    "Median first-response time is under 2 hours for support requests.",
    "Our 30 day money back guarantee includes onboarding support.",
    "Read v2.1 of the support handbook before contacting the support team.",
    "1,200 support conversations are handled every week.",
    "We are hiring a Customer Support Specialist to join the team.",
]


@pytest.mark.parametrize("quote", ADVERSARIAL)
def test_adversarial_strings_yield_no_headcount(quote):
    assert _headcounts_in(quote) == [], quote
    assert _infer_headcount([_sig(quote)]) == (None, None)


def test_the_24_7_case_no_longer_fabricates_462k():
    """The exact bug: "24/7 support" must not become headcount 24 / $462,000."""
    cost = estimate_cost([_sig("We offer 24/7 support to every customer.")], load_kernel())
    assert cost.inputs["support_headcount"] == 3           # kernel default, not 24
    assert cost.inputs["headcount_source"] == "kernel_default"
    assert "462,000" not in cost.headline
    assert not cost.headcount_observed


# Strings that MUST yield the stated headcount.
EXPLICIT = [
    ("We're hiring 4 support engineers this quarter.", 4),
    ("Join our team of 12 customer support agents.", 12),
    ("We have 6 support reps handling every ticket.", 6),
    ("Meet the 9 support specialists behind our help center.", 9),
    ("Our support team of 8 covers every timezone.", 8),
    ("The support staff of 15 works out of two offices.", 15),
    ("We grew 40% last year and now have 20 support representatives.", 20),
]


@pytest.mark.parametrize("quote,expected", EXPLICIT)
def test_explicit_noun_phrases_are_believed(quote, expected):
    assert _headcounts_in(quote) == [expected], quote
    hc, evidence = _infer_headcount([_sig(quote)])
    assert hc == expected
    assert evidence and evidence["quote"] == quote


def test_headcount_above_sanity_cap_is_rejected():
    assert _headcounts_in("We employ 400 support engineers worldwide.") == []


def test_missing_headcount_is_labelled_in_the_headline_not_a_footnote():
    cost = estimate_cost([_sig("Contact our support team any time.")], load_kernel())
    assert not cost.headcount_observed
    assert "illustrative" in cost.headline.lower()
    assert "no published support headcount" in cost.caveat.lower()


def test_observed_headcount_headline_carries_no_caveat():
    cost = estimate_cost([_sig("We're hiring 4 support engineers this quarter.")], load_kernel())
    assert cost.headcount_observed
    assert cost.caveat == ""
    assert "illustrative" not in cost.headline.lower()
    assert cost.inputs["headcount_source"] == "inferred_from_evidence"
    assert cost.evidence and cost.evidence[0]["source_url"] == "https://acme.com/careers"


def test_non_hiring_signal_types_are_ignored():
    other = SignalCandidate("help_center", "Our 12 support engineers wrote these docs.",
                            "https://acme.com/help", 0.7)
    assert _infer_headcount([other]) == (None, None)


HOME = """<html><body><h1>Acme</h1>
<p>Acme is the fastest growing billing platform. We offer 24/7 support to every customer.</p>
<a href="/help">Help center</a></body></html>"""
HELP = """<html><body><h2>Help center</h2>
<p>Browse articles in our knowledge base. Our support team answers every question.</p>
</body></html>"""


def test_brief_markdown_states_the_headcount_is_unknown():
    """The 24/7 page must not produce a headcount, and the brief must say so."""
    import respx
    from httpx import Response

    from leadscout.research.brief import build_brief

    with respx.mock:
        respx.get("https://acme.test/robots.txt").mock(
            return_value=Response(200, text="User-agent: *\nAllow: /"))
        respx.get("https://acme.test/help").mock(return_value=Response(200, html=HELP))
        respx.get(url__regex=r"^https://acme\.test/?$").mock(return_value=Response(200, html=HOME))
        respx.route().mock(return_value=Response(404))
        res = build_brief("acme.test", use_cache=False, use_llm=False)

    assert res.cost.inputs["support_headcount"] == 3          # not 24
    assert res.cost.inputs["headcount_source"] == "kernel_default"
    md = open(res.brief_path).read()
    assert "462,000" not in md
    assert "no published support headcount was found" in md
