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

## Task 5 — Alembic, additively only — DONE
Pass: 2  Time: 06:35
What changed: Backed up `data/leadscout.sqlite` -> `.bak` (integrity_check ok; the pre-existing 03:13 backup was preserved as `.bak.20260828-0313` rather than clobbered). Added Alembic with one revision, `0001_baseline`, autogenerated **against an empty database** so `upgrade()` is a pure create of 13 tables and builds a fresh DB from nothing — it is not a diff against anyone's file and contains no drop. The live database was then adopted with `alembic stamp 0001_baseline`: all 16 row counts identical before and after, only `alembic_version` added. `env.py` reads the URL from `leadscout.config` so alembic and the CLI can never disagree about which database they are pointed at. `leadscout initdb` re-run afterwards is a clean no-op.
Files: alembic.ini, migrations/{env.py,script.py.mako,README}, migrations/versions/0001_baseline_schema.py, tests/test_migrations.py, leadscout/models.py, leadscout/intelligence/__init__.py, docs/ROADMAP_PROGRESS.md, README.md, pyproject.toml, uv.lock, .gitignore, .github/workflows/ci.yml
Verify: 121 passed in 3.46s (116 + 5 new migration tests); ruff check leadscout tests migrations clean; `alembic upgrade head` on a fresh file then `alembic check` -> "No new upgrade operations detected"
Commit: 97bb9c8

**Forward-only, enforced not just asserted.** `downgrade()` raises `NotImplementedError` and the script template ships that way, so every future revision inherits it. `tests/test_migrations.py` fails the build if any revision contains `drop_table`, `drop_column` or `alter_column`, and separately rebuilds a throwaway database from the migrations and diffs it against `models.py`, so a model change without a matching revision is caught by pytest instead of by a user. That drift guard was mutation-tested: adding a probe model made 2 of the 5 tests fail, and it was reverted.

**Seam tables — grep evidence.** Task 5 expected ~8; only 3 qualify. Referenced, therefore kept: `scores` (rank.py, brief.py), `demos` (scaffold.py, content.py), `contacts` + `interactions` (warm.py), `patterns` (capture.py), `opt_outs` (compliance.py, discovery.py), `outreach` (crm.py), plus the V1 spine. Zero readers and zero writers, therefore dropped from `models.py`: `engagements`, `outcomes`, `proposals` (the single "Proposal" hit is the literal string "**Proposal outline.**" in brief markdown, not the model). Existing databases keep all three as empty unmapped orphans — nothing drops a table. This is task 4's decision applied consistently: an empty table nothing writes is not architecture, and now that Alembic exists it comes back as one additive revision at its trigger, which is what "reserved seam" was supposed to buy.

**NEEDS A HUMAN — a real defect found, deliberately not fixed.** `alembic check` against the long-lived `data/leadscout.sqlite` reports, besides the three expected orphans, that `demos.brief_id` is `NOT NULL` on disk but nullable in `models.py`. `demo/scaffold.py:87` inserts `brief_id=None` when a company has no brief yet, so **`leadscout demo <domain>` raises IntegrityError against that database** for any company without a brief. It went unnoticed because `db.py`'s ADD-COLUMN shim can add a column but can never relax a constraint — precisely the gap Alembic was adopted to close. Not fixed here: relaxing NOT NULL in SQLite means rebuilding the table, which is a data migration, and HARD RULE 5 forbids one. The question for the human: **accept a batch-mode revision that rebuilds `demos` (backup first), or reset the database per the new README section, which rebuilds it from `models.py` correctly?** Fresh databases are unaffected — the baseline has it nullable. Written up in migrations/README.
Note: `alembic check` is expected to FAIL on an adopted legacy database and to pass on a fresh one; both behaviours are documented in migrations/README so the failure is not mistaken for breakage.
