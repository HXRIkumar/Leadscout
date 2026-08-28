"""Tests for the extraction evaluation harness.

Split deliberately into two halves:

* **Fixture-independent** — the scoring maths, the perturbations and the LLM guard,
  all against synthetic corpora built inline. These run everywhere, including CI,
  where `data/companies/` is absent because it is gitignored.
* **Fixture-dependent** — the real dataset against the real cached crawls. These
  `skip` when the crawls are missing rather than passing vacuously.
"""

from __future__ import annotations

import pytest

from eval.dataset import (
    REPO_ROOT,
    Expectation,
    Label,
    build_corpus,
    build_html_corpus,
    load_dataset,
    text_hash,
)
from eval.report import write_results
from eval.runner import check_baseline, current_numbers, main
from eval.scoring import Metrics, _quote_accepted, run_heuristic, score_extraction
from eval.verifier import PERTURBATIONS, evaluate_verifier
from leadscout.research.verify import normalize_ws

FIXTURES = REPO_ROOT / "data" / "companies"
needs_fixtures = pytest.mark.skipif(
    not FIXTURES.exists(), reason="cached crawls (data/companies/) are gitignored"
)


# --------------------------------------------------------------------- metrics


def test_precision_recall_f1_arithmetic():
    m = Metrics(tp=3, fp=1, fn=1)
    assert m.precision == 0.75
    assert m.recall == 0.75
    assert m.f1 == pytest.approx(0.75)
    assert m.support == 4


def test_undefined_metrics_are_none_not_zero():
    """A type nothing was predicted for has undefined precision, not 0%.

    Reporting 0.0 there would drag the macro numbers down for types that were never
    exercised, which is the most common way an eval harness lies.
    """
    assert Metrics().precision is None
    assert Metrics().recall is None
    assert Metrics().f1 is None
    assert Metrics(tp=0, fp=0, fn=2).precision is None
    assert Metrics(tp=0, fp=2, fn=0).recall is None


def test_quote_acceptance_is_whitespace_insensitive_and_substring_based():
    assert _quote_accepted("the quick   brown fox", ("quick brown",))
    assert not _quote_accepted("the quick brown fox", ("lazy dog",))
    # no accept list means the label only asserts the type
    assert _quote_accepted("anything at all", ())


# --------------------------------------------------------------------- scoring


def _synthetic():
    """One page that should yield help_center, one that should yield nothing."""
    good = (
        "Welcome to our site. "
        "Browse articles in our help center to find answers fast. "
        "We are a normal company."
    )
    empty = "We sell boots. Boots are good. Nothing here is a support signal at all."
    labels = [
        Label("acme.test", "https://acme.test/help", "x", text_hash(good),
              expected_signals=[Expectation("help_center", ("Browse articles",))]),
        Label("acme.test", "https://acme.test/boots", "y", text_hash(empty)),
    ]
    corpora = {"acme.test": {"https://acme.test/help": good, "https://acme.test/boots": empty}}
    return labels, corpora


def test_scoring_counts_a_true_positive_and_leaves_the_empty_page_clean():
    labels, corpora = _synthetic()
    report = score_extraction(labels, corpora)
    assert report.per_type["help_center"].tp == 1
    assert report.per_type["help_center"].fn == 0
    assert report.overall.fp == 0
    assert report.evidence_accuracy == 1.0


def test_scoring_records_a_false_positive_when_the_label_says_nothing():
    good = "Our help center has hundreds of help articles for you to read."
    labels = [Label("acme.test", "https://acme.test/x", "x", text_hash(good))]
    corpora = {"acme.test": {"https://acme.test/x": good}}
    report = score_extraction(labels, corpora)
    assert report.per_type["help_center"].fp == 1
    assert report.per_type["help_center"].tp == 0
    assert report.overall.precision == 0.0
    assert [c.kind for c in report.confusions] == ["false_positive"]


def test_scoring_records_a_false_negative_for_evidence_never_extracted():
    text = "We have grown enormously this year and our team is stretched thin."
    labels = [Label("acme.test", "https://acme.test/x", "x", text_hash(text),
                    expected_signals=[Expectation("growth_pressure", ("grown enormously",))])]
    corpora = {"acme.test": {"https://acme.test/x": text}}
    report = score_extraction(labels, corpora)
    assert report.per_type["growth_pressure"].fn == 1
    assert report.overall.recall == 0.0


def test_right_type_wrong_quote_is_reported_separately():
    """Firing on the right page for the wrong reason is not a clean win.

    Both sentences trigger `help_center`, but only one is the labelled evidence. The
    type-level score is a TP either way; evidence-level accuracy is what catches it.
    """
    text = (
        "Search our knowledge base for billing questions. "
        "A competitor's help center is not evidence about us."
    )
    labels = [Label("acme.test", "https://acme.test/x", "x", text_hash(text),
                    expected_signals=[Expectation("help_center", ("no such sentence here",))])]
    corpora = {"acme.test": {"https://acme.test/x": text}}
    report = score_extraction(labels, corpora)
    assert report.per_type["help_center"].tp == 1
    assert report.evidence_accuracy == 0.0
    assert any(c.kind == "wrong_evidence" for c in report.confusions)


def test_evidence_as_printed_catches_what_evidence_accuracy_misses():
    """A quote can be found and still never reach the reader.

    Six pages each evidence growth_pressure, the label accepts the sentence on each,
    and the extractor finds all six — so evidence-level accuracy is 100%. The brief
    prints three per type, so two of the six true positives cite nothing a reader
    sees. Only the second metric can tell.
    """
    pages = {
        f"https://acme.test/{i}": f"Our team is rapidly growing, page {i} of many."
        for i in range(5)
    }
    labels = [
        Label("acme.test", url, "x", text_hash(text),
              expected_signals=[Expectation("growth_pressure", ("rapidly growing",))])
        for url, text in pages.items()
    ]
    report = score_extraction(labels, {"acme.test": pages})

    assert report.evidence_accuracy == 1.0
    assert report.shown_evidence_correct == 3
    assert report.shown_evidence_checked == 5
    assert [c.kind for c in report.confusions] == ["unshown_evidence"] * 2


def test_evidence_as_printed_matches_evidence_accuracy_when_nothing_is_cut():
    labels, corpora = _synthetic()
    report = score_extraction(labels, corpora)
    assert report.shown_evidence_accuracy == report.evidence_accuracy == 1.0


# -------------------------------------------------------------------- verifier


def test_identity_perturbation_never_drops_a_genuine_quote():
    """The control. If this fails the harness is measuring its own bug."""
    text = "We have grown from 100 to 4000 subscribers since April 2020."
    labels = [Label("acme.test", "https://acme.test/x", "x", text_hash(text),
                    expected_signals=[Expectation("growth_pressure", ("grown from 100 to 4000",))])]
    corpora = {"acme.test": {"https://acme.test/x": text}}
    report = evaluate_verifier(labels, corpora)
    assert report.per_perturbation["identity (control)"].dropped == 0


def test_a_trailing_ellipsis_no_longer_costs_the_evidence():
    """Regression test for a defect this harness found and priced.

    An LLM asked to quote concisely appends an ellipsis constantly. The strictly
    literal matcher rejected 100% of such quotes, discarding real evidence. The
    verifier now trims truncation markers from the candidate quote before matching.
    """
    text = "We have grown from 100 to 4000 subscribers since April 2020."
    labels = [Label("acme.test", "https://acme.test/x", "x", text_hash(text),
                    expected_signals=[Expectation("growth_pressure", ("grown from 100 to 4000",))])]
    corpora = {"acme.test": {"https://acme.test/x": text}}
    report = evaluate_verifier(labels, corpora)
    assert report.per_perturbation["trailing ellipsis"].dropped == 0


def test_the_verifier_no_longer_drops_a_quote_over_letter_case():
    """`verify_quote` used to compare case-sensitively, losing 100% of quotes whose
    first letter a model had capitalised. Matching now folds case; the *stored*
    quote is snapped back to the source's own characters."""
    text = "Our team has grown from 100 to 4000 subscribers since April 2020."
    labels = [Label("acme.test", "https://acme.test/x", "x", text_hash(text),
                    expected_signals=[Expectation("growth_pressure", ("grown from 100 to 4000",))])]
    corpora = {"acme.test": {"https://acme.test/x": text}}
    report = evaluate_verifier(labels, corpora)
    assert report.per_perturbation["first letter capitalised"].dropped == 0


def test_a_paraphrase_is_still_rejected():
    """Leniency is about transcription, not substance. Reworded text must fail."""
    from leadscout.research.verify import verify_quote

    text = "We have grown from 100 to 4000 subscribers since April 2020."
    corpus = {"https://acme.test/x": text}
    assert not verify_quote("We grew to four thousand subscribers", "https://acme.test/x", corpus).ok
    assert not verify_quote("We have shrunk from 100 to 4000 subscribers", "https://acme.test/x", corpus).ok
    assert not verify_quote("We have grown from 100 to 9000 subscribers", "https://acme.test/x", corpus).ok


def test_perturbation_that_changes_nothing_scores_na_not_zero():
    """A no-op perturbation must not report a flattering 0% false-drop rate."""
    text = "A plain ascii sentence with no smart quotes anywhere in it at all."
    labels = [Label("acme.test", "https://acme.test/x", "x", text_hash(text),
                    expected_signals=[Expectation("growth_pressure", ("plain ascii sentence",))])]
    corpora = {"acme.test": {"https://acme.test/x": text}}
    report = evaluate_verifier(labels, corpora)
    straighten = report.per_perturbation["smart quotes straightened"]
    assert straighten.applied == 0
    assert straighten.false_drop_rate is None


def test_every_perturbation_returns_a_string():
    for name, fn in PERTURBATIONS.items():
        assert isinstance(fn("some quote text here"), str), name


# --------------------------------------------------------------------- runner


def test_with_llm_refuses_to_run_and_costs_nothing():
    """Hard rule: no paid API call. The flag exists so the comparison is documented."""
    with pytest.raises(SystemExit) as exc:
        main(["--with-llm"])
    assert exc.value.code == 2


def test_baseline_check_reports_a_regression(tmp_path, monkeypatch):
    import eval.runner as runner

    baseline = tmp_path / "baseline.json"
    baseline.write_text('{"floors": {"overall_precision": 0.9}}')
    monkeypatch.setattr(runner, "BASELINE_PATH", baseline)
    assert runner.check_baseline({"overall_precision": 0.5})
    assert not runner.check_baseline({"overall_precision": 0.95})


def test_false_drop_ceiling_is_a_maximum_not_a_minimum(tmp_path, monkeypatch):
    import eval.runner as runner

    baseline = tmp_path / "baseline.json"
    baseline.write_text('{"floors": {"verifier_realistic_false_drop_rate": 0.40}}')
    monkeypatch.setattr(runner, "BASELINE_PATH", baseline)
    assert not runner.check_baseline({"verifier_realistic_false_drop_rate": 0.30})
    assert runner.check_baseline({"verifier_realistic_false_drop_rate": 0.55})


# ------------------------------------------------------------ the real dataset


def test_dataset_parses_and_is_not_empty():
    labels = load_dataset()
    assert len(labels) >= 20
    assert {x.domain for x in labels} == {
        "plausible.io", "tailscale.com", "gorgias.com", "intercom.com", "helpscout.com",
    }


def test_dataset_has_negatives_and_they_outnumber_nothing():
    """A dataset of only positives cannot measure precision."""
    labels = load_dataset()
    empty = [x for x in labels if not x.all_expected]
    assert len(empty) >= 8, "need pages labelled with nothing to measure precision"


def test_every_label_has_a_note():
    """A label without a stated reason is not reviewable."""
    for label in load_dataset():
        assert label.notes.strip(), f"{label.url} has no note"


@needs_fixtures
def test_fixture_hashes_still_match_the_labels():
    """Fails loudly if a cached crawl changed under the labels."""
    build_corpus(load_dataset(), check_hashes=True)


@needs_fixtures
def test_every_accept_quote_is_verbatim_in_its_page():
    """The verifier metric is meaningless if the 'genuine' quotes are not genuine.

    A quote may be evidenced by the cleaned prose or by the markup saved beside it —
    open requisitions live in an embedded job-board payload the text cleaner strips.
    Both are the page as fetched. Neither is a licence to cite text the page does
    not contain, so a quote in neither is still a failure.
    """
    labels = load_dataset()
    corpora = build_corpus(labels)
    for label in labels:
        page = normalize_ws(corpora[label.domain][label.url])
        markup = normalize_ws(label.read_html())
        for expectation in label.all_expected:
            for quote in expectation.accept_quotes:
                flat = normalize_ws(quote)
                assert flat in page or flat in markup, f"{label.url}: {quote!r}"


@needs_fixtures
def test_harness_runs_end_to_end_and_meets_the_committed_baseline():
    labels = load_dataset()
    corpora = build_corpus(labels)
    report = score_extraction(labels, corpora, html_corpora=build_html_corpus(labels))
    verifier = evaluate_verifier(labels, corpora)
    numbers = current_numbers(report, verifier)
    assert check_baseline(numbers) == [], "extraction regressed below eval/baseline.json"


@needs_fixtures
def test_report_renders(tmp_path):
    labels = load_dataset()
    corpora = build_corpus(labels)
    report = score_extraction(labels, corpora)
    verifier = evaluate_verifier(labels, corpora)
    out = write_results(labels, corpora, report, verifier,
                        current_numbers(report, verifier), {}, path=tmp_path / "R.md")
    text = out.read_text()
    assert "Overall precision" in text
    assert "Verifier false-drop rate" in text


@needs_fixtures
def test_heuristic_output_always_verifies():
    """Every heuristic quote is a literal substring, so nothing should fail-close.

    If this ever fails, `split_sentences` has started transforming text rather than
    slicing it, and the offline guarantee in `extract.py`'s docstring is false.
    """
    labels = load_dataset()
    corpora = build_corpus(labels)
    for corpus in corpora.values():
        for candidate in run_heuristic(corpus):
            assert candidate.verification in {"verbatim", "reattributed"}
