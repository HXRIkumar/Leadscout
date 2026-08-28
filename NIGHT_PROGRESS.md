# NIGHT_PROGRESS

Ledger for unattended run.


## Task 1 — Fix the fabricated headcount — DONE
Pass: 1  Time: 03:21
What changed: `_infer_headcount` now requires an explicit "N <support role>" / "support team of N" phrase with a left-boundary guard that rejects numbers glued to another token (24/7, 24x7, 9-5, $49, 95%, 2019, 1,200); when no headcount is found the estimate is flagged `headcount_observed=False` and the caveat is appended inline to `cost.headline`, so the brief markdown and the cold email both carry it instead of a footnote.
Files: leadscout/diagnose/cost.py, leadscout/research/brief.py, tests/test_headcount_inference.py
Verify: 100 passed in 1.15s (baseline 75 + 25 new); ruff check clean
Commit: 2e1d1c8
Note: `leadscout brief <domain>` makes live calls to api.github.com (github_enrichment defaults True) and live-fetches any uncached candidate path. Verification for this task was done through respx-mocked pytest only; do not run the CLI brief command against the fixtures.

## Task 2 — Real company names — DONE
Pass: 1  Time: 03:25
What changed: `_company_name` now resolves og:site_name -> a domain-matching `<title>` segment -> schema.org Organization name -> domain root, reading only the `<head>` for titles (helpscout.com has `<title>Follow us on X / Twitter</title>` inside body SVGs) and strips corporate suffixes. Title segments must match the domain root so a tagline is never shipped as a company name; declared fields are trusted as-is. Call site now passes the real HTML corpus instead of `{}`.
Files: leadscout/research/brief.py, tests/test_company_name.py
Verify: 116 passed in 1.27s; ruff check clean
Commit: 94c5451
Improvement on the five cached crawls: plausible.io Plausible -> "Plausible Analytics", helpscout.com Helpscout -> "Help Scout"; tailscale.com/intercom.com/gorgias.com were already correct and are now pinned against regression. The fixture-backed tests `pytest.skip` when data/companies/ is absent (it is gitignored), so they will skip in CI rather than pass falsely.
Note: `outreach/draft.py` still derives the email's company name with its own `domain.split(".")[0].capitalize()`. Left alone as out of task 2's scope, but it means the cold email still says "Helpscout" — the persisted `Company.name` is now correct and available to it.

## Task 3 — CI — DONE
Pass: 1  Time: 03:26
What changed: Added `.github/workflows/ci.yml` — checkout, setup-uv, `uv python install 3.12`, `.venv` cached on `hashFiles('uv.lock','pyproject.toml')`, `uv sync --frozen --extra dev`, `uv run ruff check leadscout tests`, `uv run pytest -q`. Read-only permissions, concurrency cancel-in-progress, no deploy/secrets/network steps.
Files: .github/workflows/ci.yml
Verify: every step reproduced locally in a throwaway venv (ruff clean, 116 passed); a fresh `git clone` run shows what CI sees — 109 passed, 7 skipped
Commit: 796c0fd
The 7 skips are the company-name tests that read the gitignored `data/companies/` crawls. `uv lock --check` confirms the lock is current, so `--frozen` will not fail.

## Task 4 — Kill the dead code and the false claims — DONE
Pass: 2  Time: 04:41
What changed: **Deleted** rather than stubbed. `sources/careers.py` (imported nowhere) and all five Category C / B6 stubs — `intelligence/{winloss,pricing,patterns,relgraph}.py` and `sources/edgar.py`, each a bare `raise NotImplementedError` — are gone, with no CLI registrations left behind (verified by grep: no runtime reference to any of them survives). `docs/ROADMAP_PROGRESS.md` was rewritten with a 7-state legend (works / template / partial / written-never-executed / seam-only / reserved / removed); every "✅ LIVE" is gone. A7 and A9 are now marked 📝 template, B7 🧊 never-executed, A2/A4/A5/A6/A11 🟡 partial, and the file opens by stating that no LLM path in the repo has ever run against a live key. Two docs that still advertised `careers.py` as an existing building block were corrected.
Files: leadscout/sources/careers.py (deleted), leadscout/sources/edgar.py (deleted), leadscout/intelligence/{winloss,pricing,patterns,relgraph}.py (deleted), leadscout/sources/__init__.py, leadscout/intelligence/__init__.py, docs/ROADMAP_PROGRESS.md, docs/NEXT_STEPS.md, docs/HANDOFF.md
Verify: 116 passed in 1.23s (unchanged — nothing imported the deleted modules); ruff check clean
Commit: b954b00 (docs); the deletions and the roadmap rewrite landed earlier in 0c8415a, an unscoped end-of-pass-1 autosave

**Decision recorded: delete, not "not implemented".** A keyword CLI wearing five fake intelligence modules reads worse than a small honest one, and the stubs were not even seams — `sources/base.Source` is the whole interface a real EDGAR adapter needs, and C1-C4 cannot be written before there are closed outcomes to mine. What actually matters is the substrate, and that is built and live: the `outcomes`, `interactions`, `contacts` and `patterns` tables all exist and are written by A10/A11. Each removal is recorded with its re-add trigger in the Category C table of `docs/ROADMAP_PROGRESS.md` and in the two package docstrings, so deleting cost no design information.
Note: `PROJECT_AUDIT.md` was deliberately left untouched. It is a point-in-time audit, dated and pinned to commit `0df8129` in its own header, and its "what is broken" list is the record of what this night build is fixing. Rewriting it would erase that record rather than make it honest.
