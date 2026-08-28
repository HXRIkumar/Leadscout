"""The "deflection rate" is a BM25 retrieval proxy, and every surface must say so.

The number goes into a Loom script an operator reads aloud to a prospect and into
a README that lands in their inbox. "We deflect 60% of your tickets" is a claim
someone can hold you to on day one of a pilot; "60% of your test questions have an
answer in your docs" is not the same claim. These tests pin the wording so the
distinction cannot quietly erode.
"""

from __future__ import annotations

import pytest

from leadscout.demo import rag as R
from leadscout.demo.scaffold import _loom_script, _readme

CORPUS = {
    "https://acme.test/help": (
        "How do I reset my password? Open Settings, choose Security, then Reset password. "
        "You will get an email with a reset link that expires in one hour. "
        "How do I invite a teammate? Go to Settings, Team, then Invite. "
        "What payment methods do you accept? We accept all major credit cards. "
    ) * 4,
}


@pytest.fixture()
def result():
    return R.build_rag(CORPUS, use_llm=False)


# ------------------------------------------------------------ the vocabulary


def test_the_canonical_strings_say_what_the_number_is_and_is_not():
    assert "retrieval coverage" == R.COVERAGE_LABEL
    assert "BM25" in R.COVERAGE_METHOD
    assert "not a measured deflection rate" in R.describe_coverage(0.5, 4)
    assert "No real ticket has been deflected" in R.COVERAGE_CAVEAT


def test_the_method_string_names_the_actual_threshold():
    """If the threshold moves, the published method statement must move with it."""
    assert str(R._DEFLECT_THRESHOLD) in R.COVERAGE_METHOD


def test_describe_coverage_states_the_number_and_the_method_together():
    text = R.describe_coverage(0.62, 12)
    assert "62%" in text
    assert "12 test questions" in text
    assert "BM25" in text


# ------------------------------------------------------- the sent artifacts


def test_the_readme_labels_the_number_inline_not_in_a_footnote(result):
    md = _readme("acme.test", result)
    heading = next(line for line in md.splitlines() if line.startswith("## ") and "%" in line)
    assert R.COVERAGE_LABEL in heading, "the label belongs in the heading with the number"

    assert "How that number is produced" in md
    assert R.COVERAGE_METHOD in md
    assert R.COVERAGE_CAVEAT in md

    # the caveat must come before the "run it" instructions, not be trailing matter
    assert md.index(R.COVERAGE_CAVEAT) < md.index("## Run it")


def test_the_loom_script_does_not_put_a_false_claim_in_the_operators_mouth(result):
    script = _loom_script("acme.test", result, "rag_support_bot")
    beat3 = script.split("## Beat 3")[1].split("## Beat 4")[0]

    # the old line was: "it confidently handles ~X% — that's support load off your
    # team's plate", which states a deflection outcome that was never measured
    assert "support load off your team's plate" not in beat3
    assert "confidently handles" not in beat3

    assert "in your own documentation" in beat3
    assert "what the pilot would measure" in beat3
    assert R.COVERAGE_LABEL in beat3, "the director's note must name the metric"


def test_the_loom_directors_note_warns_before_the_spoken_line(result):
    script = _loom_script("acme.test", result, "rag_support_bot")
    beat3 = script.split("## Beat 3")[1].split("## Beat 4")[0]
    note_at = beat3.index("Say this, not more")
    spoken_at = beat3.index('"I tested it against')
    assert note_at < spoken_at


# --------------------------------------------------------------- public post


def test_the_public_post_carries_the_method_with_the_number(tmp_path, monkeypatch):
    """A post is permanent and context-free. The number cannot travel alone."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/c.sqlite")
    monkeypatch.setattr("leadscout.db._engine", None)
    monkeypatch.setattr("leadscout.db._SessionFactory", None)
    from leadscout.config import get_settings

    get_settings.cache_clear()

    from leadscout.db import init_db, session_scope
    from leadscout.distribution.content import repurpose_brief
    from leadscout.models import Brief, Company, Demo

    init_db()
    with session_scope() as s:
        s.add(Company(domain="acme.com", name="Acme"))
        s.add(Brief(domain="acme.com", bottleneck="Support volume is growing."))
        s.add(Demo(domain="acme.com", template_family="rag_support_bot", deflection_rate=0.42))

    joined = "\n".join(repurpose_brief("acme.com", use_llm=False).posts)

    assert "42%" in joined
    assert "retrieval coverage" in joined
    assert "not a measured deflection rate" in joined

    get_settings.cache_clear()
    monkeypatch.setattr("leadscout.db._engine", None)
    monkeypatch.setattr("leadscout.db._SessionFactory", None)
