"""Harness entry point.

    .venv/bin/python -m eval                  # score, print a summary
    .venv/bin/python -m eval --report         # also rewrite eval/RESULTS.md
    .venv/bin/python -m eval --check          # exit 1 if below eval/baseline.json
    .venv/bin/python -m eval --update-baseline

Never makes a network call and never calls an LLM. `--with-llm` exists, is off, and
refuses to run — see `_llm_unavailable`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .dataset import build_corpus, build_html_corpus, duplicate_pages, load_dataset
from .report import write_results
from .scoring import ANTI_SIGNAL_TYPES, Report, score_extraction
from .verifier import VerifierReport, evaluate_verifier

BASELINE_PATH = Path(__file__).resolve().parent / "baseline.json"


def _fmt(v: float | None) -> str:
    return "  n/a" if v is None else f"{v:5.1%}"


def print_summary(report: Report, verifier: VerifierReport) -> None:
    print("\nExtraction — heuristic extractor, per signal type")
    print(f"  {'signal_type':<20}{'prec':>8}{'recall':>9}{'F1':>8}{'TP':>5}{'FP':>5}{'FN':>5}")
    for stype in sorted(report.per_type):
        m = report.per_type[stype]
        if not (m.tp or m.fp or m.fn):
            continue
        tag = " (anti)" if stype in ANTI_SIGNAL_TYPES else ""
        print(f"  {stype + tag:<20}{_fmt(m.precision):>8}{_fmt(m.recall):>9}"
              f"{_fmt(m.f1):>8}{m.tp:>5}{m.fp:>5}{m.fn:>5}")
    o = report.overall
    print(f"  {'OVERALL':<20}{_fmt(o.precision):>8}{_fmt(o.recall):>9}"
          f"{_fmt(o.f1):>8}{o.tp:>5}{o.fp:>5}{o.fn:>5}")
    print(f"\n  evidence-level accuracy: {_fmt(report.evidence_accuracy)} "
          f"({report.evidence_correct}/{report.evidence_checked} true positives cited "
          f"a sentence the label accepts)")
    print(f"  as printed in the brief:  {_fmt(report.shown_evidence_accuracy)} "
          f"({report.shown_evidence_correct}/{report.shown_evidence_checked} of those "
          f"survived the strongest-3-per-type cut a reader actually sees)")

    print("\nVerifier — false-drop rate on genuine, verbatim-correct claims")
    for name, r in verifier.per_perturbation.items():
        if r.denominator == 0:
            print(f"  {name:<28}{'  n/a':>8}  (no quote in the dataset was altered)")
            continue
        flag = "  <-- drops real evidence" if r.dropped else ""
        print(f"  {name:<28}{_fmt(r.false_drop_rate):>8}  ({r.dropped}/{r.denominator}){flag}")
    print(f"  {'REALISTIC (excl. control)':<28}{_fmt(verifier.realistic_false_drop_rate):>8}")
    if verifier.skipped_markup_quotes:
        print(f"  ({verifier.skipped_markup_quotes} accept quotes are evidenced by page "
              "markup rather than prose and are not perturbed — see eval/verifier.py)")


def current_numbers(report: Report, verifier: VerifierReport) -> dict:
    o = report.overall
    return {
        "overall_precision": o.precision,
        "overall_recall": o.recall,
        "overall_f1": o.f1,
        "evidence_accuracy": report.evidence_accuracy,
        "shown_evidence_accuracy": report.shown_evidence_accuracy,
        "verifier_realistic_false_drop_rate": verifier.realistic_false_drop_rate,
        "per_type": {
            t: {"precision": m.precision, "recall": m.recall,
                "tp": m.tp, "fp": m.fp, "fn": m.fn}
            for t, m in sorted(report.per_type.items()) if (m.tp or m.fp or m.fn)
        },
    }


def check_baseline(numbers: dict) -> list[str]:
    """Return a list of regressions. Empty means pass.

    Only the floors are enforced. Precision and recall going UP is not a failure,
    and the baseline is not auto-updated on success — a number that improves should
    be committed deliberately, with the label change that earned it.
    """
    if not BASELINE_PATH.exists():
        return ["eval/baseline.json is missing; run --update-baseline once and commit it"]
    baseline = json.loads(BASELINE_PATH.read_text())
    floors = baseline["floors"]
    failures = []
    for key, floor in floors.items():
        actual = numbers.get(key)
        if actual is None:
            failures.append(f"{key}: not measured (expected >= {floor})")
        elif key.endswith("false_drop_rate"):
            if actual > floor:
                failures.append(f"{key}: {actual:.4f} > ceiling {floor:.4f}")
        elif actual + 1e-9 < floor:
            failures.append(f"{key}: {actual:.4f} < floor {floor:.4f}")
    return failures


def _llm_unavailable() -> None:
    print(
        "--with-llm is intentionally disabled.\n"
        "\n"
        "The LLM extractor path is wired into this harness (eval/scoring.py takes an\n"
        "`extractor` callable, and LLMExtractor satisfies it), but running it spends\n"
        "real money against the keys in .env, and no path in this repo has ever been\n"
        "run against a live provider. To enable it deliberately: pass an extractor\n"
        "that calls LLMExtractor().extract(corpus, kernel) into score_extraction as\n"
        "`extractor=lambda corpus, html=None: ...`, with a budget cap set in\n"
        "llm/budget.py first.\n",
        file=sys.stderr,
    )
    raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="eval", description=__doc__)
    ap.add_argument("--report", action="store_true", help="rewrite eval/RESULTS.md")
    ap.add_argument("--check", action="store_true", help="fail if below eval/baseline.json")
    ap.add_argument("--update-baseline", action="store_true",
                    help="rewrite eval/baseline.json from the current numbers")
    ap.add_argument("--with-llm", action="store_true",
                    help="documented and disabled; costs money, see --help")
    args = ap.parse_args(argv)

    if args.with_llm:
        _llm_unavailable()

    labels = load_dataset()
    corpora = build_corpus(labels)
    html_corpora = build_html_corpus(labels)
    report = score_extraction(labels, corpora, html_corpora=html_corpora)
    verifier = evaluate_verifier(labels, corpora)

    print(f"Scored {len(labels)} labelled pages across {len(corpora)} companies "
          f"({sum(len(c) for c in corpora.values())} corpus entries).")
    print_summary(report, verifier)

    numbers = current_numbers(report, verifier)

    if args.report:
        write_results(labels, corpora, report, verifier, numbers, duplicate_pages())
        print("\nwrote eval/RESULTS.md")

    if args.update_baseline:
        floors = {
            "overall_precision": round((numbers["overall_precision"] or 0) - 0.05, 4),
            "overall_recall": round((numbers["overall_recall"] or 0) - 0.05, 4),
            "evidence_accuracy": round((numbers["evidence_accuracy"] or 0) - 0.05, 4),
            "shown_evidence_accuracy": round(
                (numbers["shown_evidence_accuracy"] or 0) - 0.05, 4),
            "verifier_realistic_false_drop_rate": round(
                (numbers["verifier_realistic_false_drop_rate"] or 0) + 0.02, 4),
        }
        BASELINE_PATH.write_text(json.dumps({
            "_comment": (
                "Floors CI enforces. Set 5 points below the measured numbers so "
                "ordinary label edits do not break the build, but a real regression "
                "does. Ceilings (any key ending in false_drop_rate) are maxima. "
                "Raise these deliberately when the extractor genuinely improves."
            ),
            "measured": numbers,
            "floors": floors,
        }, indent=2, sort_keys=True) + "\n")
        print(f"\nwrote {BASELINE_PATH}")

    if args.check:
        failures = check_baseline(numbers)
        if failures:
            print("\nBASELINE REGRESSION:", file=sys.stderr)
            for f in failures:
                print(f"  {f}", file=sys.stderr)
            return 1
        print("\nbaseline: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
