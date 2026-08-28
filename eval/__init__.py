"""Extraction evaluation harness.

The repo claims a fail-closed evidence layer. Without this package that claim is an
assertion; with it, it is a number that moves when the code changes.

Three things are measured, all offline against the cached crawls in
`data/companies/`, with no network and no LLM call:

1. **Extraction quality** — precision, recall and F1 per signal type for the
   heuristic extractor, against hand-written labels in `dataset.jsonl`.
2. **Verifier false-drop rate** — of genuine, verbatim-correct claims, what fraction
   does `verify_quote` reject once realistic whitespace, unicode and truncation
   damage is applied to the quote? A fail-closed layer that drops real evidence is
   not free, and this is the cost.
3. **Baseline regression** — `baseline.json` holds the committed numbers; CI fails
   if precision or recall drops below them.

The LLM extractor path is wired but skipped by default. `--with-llm` exists and is
off; running it costs money, and nothing in this repo has ever been run against a
live key.
"""

from .dataset import Label, load_dataset  # noqa: F401
from .scoring import Metrics, score_extraction  # noqa: F401
