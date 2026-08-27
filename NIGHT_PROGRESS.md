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
