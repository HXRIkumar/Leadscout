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

## Task 6 — Extraction evaluation harness — DONE
Pass: 2  Time: 07:58
What changed: Built `eval/` — a labelled dataset, a scorer, a separate verifier metric, a generated report and a CI gate. All offline: no network call, no LLM call, no key. `eval/dataset.jsonl` holds 26 hand-labelled pages (the 34 cached files deduplicated) across all five crawls, carrying 10 expected signals and 9 expected anti-signals. **11 of the 26 pages are labelled with nothing at all** — they are not filler, they are where precision is actually measured. Every page is pinned by a `page_text_hash`, so a changed fixture raises `FixtureDrift` rather than being silently re-scored, and `build_dataset.py` refuses to write the dataset if any `accept_quotes` entry is not a verbatim substring of its page.
Files: eval/{__init__,__main__,dataset,build_dataset,scoring,verifier,report,runner}.py, eval/dataset.jsonl, eval/baseline.json, eval/RESULTS.md, tests/test_eval_harness.py, .github/workflows/ci.yml, .gitignore
Verify: 144 passed in 3.95s (121 + 23 new); ruff check leadscout tests migrations eval clean; fresh `git clone` (no fixtures, what CI sees) — 132 passed, 12 skipped, 0 failed
Commit: a05773f

**The numbers, heuristic extractor, 26 pages / 5 companies.** Overall precision **10.5%**, recall **10.5%**, F1 10.5% (2 TP, 17 FP, 17 FN). Evidence-level accuracy **50%** — of the true positives, half cited a sentence the label accepts. `ai_native` is the only rule that works: 100% precision, 22% recall. `growth_pressure` has 7 genuine instances and the extractor found **zero**.

**Five of the ten rules produced nothing but false positives across five real companies** — `support_hiring` (7 FP / 0 TP), `support_widget` (3/0), `docs_lagging` (2/0), `support_complaints` (1/0), `funding_event` (1/0). The failures are structural, not incidental: `support_hiring` fires on "reach out to our Support team" in a pricing footer and on a job title in an employee testimonial; `support_widget` matches "Gorgias" on gorgias.com and "Help Scout" on helpscout.com, i.e. every support vendor self-identifies as its own prospect; `docs_lagging` fires on plausible.io/changelog, whose first line is "Plausible is updated multiple times per week" — evidence of the exact opposite of the signal it claims — and on a mention of the *Changelog podcast*; `funding_event` fires on the heading "Backed by the best", which introduces customers, not investors.

**Verifier false-drop rate: 37.6%** of genuine, verbatim-correct claims are rejected once the quote takes ordinary damage. Breakdown: a trailing ellipsis drops **100%**, a prepended list marker **100%**, and capitalising the first letter of a mid-sentence quote drops **100%** of the 13 quotes it applies to — `verify_quote` does no case folding. Whitespace damage (newlines, double spaces, padding, non-breaking spaces) and truncation to 70% are absorbed cleanly at 0%. Perturbations that found nothing to change in this dataset report `n/a`, not a flattering 0%; the identity control is asserted at 0% and caught a bad label of mine on the first run (an accept-quote shorter than `MIN_QUOTE_CHARS`).

**NEEDS A HUMAN — the CI gate cannot score anything yet.** The `eval` job in `.github/workflows/ci.yml` runs the harness against `eval/baseline.json` and fails the build on a regression, but the fixtures it needs are under `data/companies/`, which `.gitignore` excludes. On a fresh checkout the job emits a GitHub warning annotation stating that precision and recall were **not** measured and runs the harness's own unit tests instead — it does not pass silently, because a green check that measured nothing is exactly the kind of claim task 4 existed to delete. Making it real means committing ~380KB of cleaned text scraped from five third-party marketing sites into a repo that has a GitHub remote (`github.com/HXRIkumar/Leadscout`). **The question: may the 26 labelled pages be committed under `eval/fixtures/`?** That is a redistribution decision, and it turns on whether that remote is public — which I could not check, because HARD RULE 3 forbids live calls to GitHub. The three options are written up in the "CI cannot run the gate" section of eval/RESULTS.md.
Note: `--with-llm` is wired into the harness (`score_extraction` takes an `extractor` callable that `LLMExtractor` satisfies) and refuses to run with exit code 2, asserted by a test. Zero paid calls were made.
Note: RESULTS.md is generated by `--report` and never hand-edited, so its numbers cannot drift from the harness. Its "what this harness does not tell you" section records the honest limits: five companies, one labeller, no adjudication; three of the five fixtures are support-tooling vendors, which over-represents self-referential false positives; and `support_hiring` — the primary ICP trigger in `kernel/icp_signals.md` — has **zero true positives available anywhere in the corpus**, because every cached careers page is a culture page with no job listings on it. That is a gap in the fixtures, not a result about the extractor, and it is the first thing task 13 should fix.

## Task 7 — Retry and backoff — DONE
Pass: 2  Time: 08:35
What changed: `_post` in `llm/providers.py` now retries through tenacity with a policy that is **asymmetric on purpose, because a retry can cost money**. `router.py` calls `guard.record_frontier(...)` only at step 4, after step 3 returns, so an attempt that fails part-way is never counted against the budget — retrying a request the provider may already have billed overspends invisibly, which is HARD RULE 1's hazard made concrete. So: **429** (rejected before inference, free) and **connect errors/timeouts** (never reached the provider, free) get 4 attempts; **5xx** may arrive after tokens were generated and gets 2; **read/write timeouts are not retried at all**, because the request is probably still being served and billed; other **4xx** are a bug in our request that retrying cannot fix. `Retry-After` is honoured exactly — both delta-seconds and the RFC 7231 HTTP-date form — clamped to 0 for a past date and capped at 60s so a hostile or broken header cannot hang a run. Without the header, backoff is `wait_random_exponential` (full jitter). A 200 that is not JSON is now a distinct non-retryable error instead of an uncaught `JSONDecodeError`.
Files: leadscout/llm/providers.py, leadscout/llm/budget.py, leadscout/db.py, leadscout/research/browser.py, leadscout/sources/discovery.py, leadscout/sources/expand.py, tests/test_provider_retry.py
Verify: 164 passed in 5.78s (144 + 20 new); ruff check leadscout tests migrations eval clean; `--durations` confirms no test actually sleeps (tenacity's sleep is patched and the computed backoff durations are asserted directly)
Commit: a1ad69a

**Correction to the task's premise, recorded because it changed what I did.** The queue says `llm/providers.py` "has no 429 handling and six broad `except Exception` blocks". The first half was right. The second was not: `providers.py` had **zero** broad excepts (it already caught `httpx.HTTPError` and `(KeyError, IndexError)`). The six exist, but spread across the repo — `db.py`, `llm/budget.py`, `research/browser.py`, `sources/expand.py` x2, `sources/discovery.py`. I narrowed them where they live.

**Five of six narrowed; the sixth deliberately left broad.**
- `llm/budget.py` -> `(OSError, json.JSONDecodeError, TypeError)`, and it now **logs a warning** instead of silently swallowing. A corrupt budget file resetting the spend counters to zero is the one failure that should not be quiet.
- `sources/expand.py` x2 -> `(httpx.HTTPError, OSError)`. The second one is the success path for a hallucinated domain, which is the whole point of `verify=True`.
- `sources/discovery.py` -> `(httpx.HTTPError, OSError, ValueError, KeyError, IndexError)`. Adapters still must not crash discovery, but the catch is now scoped to what a remote source actually does to us: network failure, malformed JSON, changed response shape. A `TypeError` or `AttributeError` is a bug *in the adapter* and now surfaces instead of being logged and forgotten.
- `research/browser.py` -> `PlaywrightError`, imported lazily beside `sync_playwright` so the dependency guard still holds. `TimeoutError` derives from it, so launch, navigation and timeout are all still covered.
- `db.py:86` **stays broad**, with a comment explaining why. It is a transaction boundary that rolls back and re-raises — it swallows nothing — so narrowing it could only ever leave a transaction open on some exception nobody predicted. "Roll back on anything" is the correct rule there.
Note: `RetryableProviderError` subclasses `ProviderError` so the router's `except P.ProviderError` still catches it after retries are exhausted and moves to the next provider. Without that inheritance a rate limit would escape the router and fail the whole run instead of falling through to the free tier. Asserted twice — once structurally, once end-to-end (groq exhausts four attempts, gemini then answers).
Note: zero paid API calls. Every request in the new tests is respx-mocked.

## Task 8 — Fetch cache TTL — DONE
Pass: 2  Time: 09:12
What changed: `polite_fetch` and `crawl_company` take `max_age`, `FetchResult` gains `fetched_at` / `age` / `is_stale`, and `leadscout brief` takes `--max-age` (30m / 24h / 7d / 2w / bare seconds / `never`, with a parse error that names the accepted forms). Every brief now **states when its pages were fetched in the header line, next to the generation date** — not in a footnote — and again per source under "Sources fetched" ("- <url> — fetched 2026-08-28"). Crawls older than 30 days get an additional warning block naming the age, what may have changed since (headcount, pricing, job postings, product claims) and the exact flag to fix it; the CLI prints the same line in yellow directly under the diagnosis panel. `max_age` is threaded through the RSS feed probe too, so a refresh is not half-applied.
Files: leadscout/research/fetch.py, leadscout/research/brief.py, leadscout/research/feeds.py, leadscout/cli.py, tests/test_fetch_ttl.py, tests/test_brief_e2e.py
Verify: 193 passed in 5.49s (164 + 29 new); ruff check leadscout tests migrations eval clean; `leadscout brief --help` shows the flag; a brief rendered end-to-end against respx mocks in a throwaway DATA_PATH reads "*Generated 2026-08-28 · sources crawled 2026-08-28 (today) · ...*"
Commit: 359a6f3

**The default deliberately does not refresh.** The task allows "either refreshed or clearly labelled"; labelled is the safe half, and it is the one that protects HARD RULE 6. The cached crawls under `data/companies/` are dated 2026-07-06/07 — about seven weeks old today — so *any* sane default TTL (30d, even 60d) would mean that simply running `leadscout brief plausible.io` re-fetches the live site and overwrites the only offline fixtures this project has, including the ones the task 6 eval harness is pinned to by hash. So `max_age=None` keeps a cached page forever and reports its age; refreshing is an explicit `--max-age`, never a side effect of the clock. The load-bearing test asserts a **two-year-old** cache entry is still served with **zero** HTTP requests.
Verified after the change: fixture mtimes unchanged (still Jul 6/7) and all 26 `page_text_hash` values in `eval/dataset.jsonl` still match. Nothing under `data/companies/` was written.
Note: 29 new tests, every request respx-mocked. No live fetch was performed at any point in this task.

## Task 9 — Fix the read-path write — DONE
Pass: 2  Time: 09:40
What changed: `get_cached` no longer commits a `hit_count` UPDATE on every lookup. Reads are pure; hit counts accumulate in an in-memory `Counter` and reach the database in **one** transaction when the buffer fills (`FLUSH_THRESHOLD = 50`), when `set_cached` next writes anyway, or at process exit via `atexit`. Added `flush_hit_counts()`, `pending_hits()` and a `count_hit=False` flag for callers inspecting the cache rather than using it. A count whose row was evicted between the read and the flush is dropped quietly rather than resurrecting the entry.
Files: leadscout/llm/cache.py, tests/test_llm_cache.py
Verify: 205 passed in 4.23s (193 + 12 new); ruff check leadscout tests migrations eval clean
Commit: 511aec0

**Batched, not optional — and the choice matters.** Hit counts are telemetry, not money: a flush lost to a crash costs a low counter and nothing else. That is precisely why buffering *these* is safe in a way that buffering the budget counters would not be, so `flush_hit_counts` logs and returns 0 on `SQLAlchemyError` rather than raising — a broken counter must not take down a brief. The `atexit` hook is the only place that catches broadly, because at interpreter shutdown the engine, the sqlite file or the imported modules may already be gone and losing a hit count is not worth a traceback on the way out.
Note: the strongest test installs a `before_cursor_execute` listener and asserts the read path emits **no INSERT, UPDATE or DELETE at all**. That is stronger than asserting `hit_count` did not change, because it also rules out writing the same value back. Mutation-checked: reintroducing the original `row.hit_count += 1` fails **10 of the 12** tests, including that one.

## Task 10 — Label the deflection proxy — DONE
Pass: 2  Time: 10:05
What changed: `demo/rag.py` now owns the wording in three constants — `COVERAGE_LABEL` ("retrieval coverage"), `COVERAGE_METHOD` ("share of the tested questions whose top BM25 score cleared 3.0") and `COVERAGE_CAVEAT` — plus `describe_coverage()`. Every surface that shows the number uses them **inline, adjacent to the digit**, not as trailing parenthetical matter: the CLI panel puts the method on its own line and the caveat in yellow; the demo README makes it an `## 80% retrieval coverage (10 test questions)` heading followed by "How that number is produced" and "What it is not" **above** the run instructions; the public content post carries the method with the number because a post is permanent and context-free.
Files: leadscout/demo/rag.py, leadscout/demo/scaffold.py, leadscout/cli.py, leadscout/distribution/content.py, tests/test_deflection_label.py
Verify: 212 passed in 6.51s (205 + 7 new); ruff check leadscout tests migrations eval clean; README, Loom script and CLI panel all rendered and read by eye
Commit: f65bd1e

**The worst offender was the Loom script, and it had no label at all.** Beat 3 put this in the operator's mouth to read aloud to a prospect: *"On your top N questions it confidently handles ~X% — that's support load off your team's plate."* That states a deflection outcome that was never measured, in a sentence a human says to a customer, and it is a claim they can hold you to on day one of the pilot. Rewritten to *"It found a confident answer in your own documentation for ~X% of them. That's the ceiling on what's deflectable from public docs alone — what actually gets deflected on live tickets is what the pilot would measure"*, preceded by a **"Say this, not more"** director's note explaining why the line is worded that way. A test asserts the note appears before the spoken line and that the old phrasing is gone.
Note: the `demos.deflection_rate` column and the `RagResult.deflection_rate` field keep their names — HARD RULE 5 forbids renaming a column, and renaming only the field would leave the two out of step. A comment at the field says plainly what the number is not, and everything user-facing says "retrieval coverage".
Note: one test asserts `str(_DEFLECT_THRESHOLD)` appears in `COVERAGE_METHOD`, so moving the threshold cannot leave a stale published claim behind.

## Task 11 — HTML report export — DONE
Pass: 2  Time: 10:40
What changed: New `leadscout/report.py` and `leadscout report <domain>` (with `--out`). Renders a standalone HTML brief — header, diagnosis, cost, opportunity score with its factor breakdown, evidence, anti-signals, sources, footer — from what `leadscout brief` **persisted** (the `briefs` row, the verified `signals`, the latest `score`, and the fetch cache's own mtimes). It never crawls, so producing the document a prospect receives cannot make a network request or silently refresh a page under `data/companies/`. Every evidence quote sits next to a link to the page it was verified against, with that page's fetch date, and task 8's stale-crawl warning carries through into the document and the CLI.
Files: leadscout/report.py, leadscout/cli.py, tests/test_report.py
Verify: 226 passed in 2.57s (212 + 14 new); ruff check leadscout tests migrations eval clean; a rendered sample (5.0 KB) read by eye
Commit: 67e7a0c

**Inert by design, and tested that way.** No `<script>`, `<link>`, `<img>`, `<iframe>`, `@import`, `src=`, `url(` or `@font-face` anywhere in the output — a system font stack, one inlined `<style>`, and nothing else. A document that reports on someone's company should not also report on them reading it, and half the recipients will open it on a laptop with no connectivity. Tests assert the absence of every subresource form, that **every** `href` in the file points at an evidence source rather than something the page loads, and — via a respx catch-all wired to raise — that building a report issues **zero** HTTP requests. Dark mode and print styles are included; the print rule expands link URLs after the anchor text so a printed copy keeps its citations.
Note: every interpolated value goes through `html.escape`. Quotes are third-party marketing copy, so a stray `<` has to render as text; a test feeds a quote containing `<script>alert("x")</script>` and asserts the page still has exactly one `<html`.

### Bug found and fixed in my own earlier work
`tests/test_report.py`, `tests/test_fetch_ttl.py` and `tests/test_deflection_label.py` (all added by me tonight) set `DATA_PATH`, **which is not a setting** — the field is `data_dir`, env `DATA_DIR`. The isolation those lines appeared to declare was a no-op. `tests/conftest.py` has an autouse fixture that was already setting `DATA_DIR` correctly, so nothing actually leaked, but the line implied a guarantee it did not provide and would have been the wrong thing to copy. Now correct and explicit.
Separately, three preview scripts I ran by hand (outside pytest, so outside conftest) wrote `data/companies/acme.test/` into the real data directory between 06:40 and 06:51. That debris was mine and only mine — confirmed by mtime — and has been removed. The five protected fixtures were never touched: verified after every step by re-checking all 26 `page_text_hash` values from `eval/dataset.jsonl`, and a full test run now leaves `data/companies/` containing exactly those five domains and nothing else.

## Task 12 — README rewrite — DONE
Pass: 2  Time: 11:20
What changed: Rewritten around what is measured rather than what is claimed. One paragraph on what the tool does; a quickstart that works on a fresh clone with no keys and no network; the offline demo against the cached crawls; the evaluation numbers from task 6; a limitations section; the CI badge. Every command in the quickstart was **executed before being written down** — `initdb`, `kernel`, `brief --offline --no-llm`, `report`, `demo --offline --no-llm`, `rank` — against a *copy* of the real crawls, and every quoted number was re-derived from a live run.
Files: README.md (plus the `--offline` work below)
Verify: 231 passed in 2.59s; ruff clean; all six internal doc links resolve; eval numbers re-checked against `python -m eval` output; the five real fixtures verified byte-identical after the run
Commit: 30bd263 (README), 7d71e77 (`--offline`)

**I had to build the offline path before I could document it.** The task says to write "the offline quickstart against the cached fixtures (zero keys required — this is a genuinely strong demo)". There was no such quickstart: `leadscout brief plausible.io` fetches robots.txt, then **ten** live URLs for candidate paths that were never cached (/careers, /jobs, /careers/, /company/careers, /pricing, /help, /support, /faq, /help-center, /knowledge-base), then api.github.com for enrichment. Writing that quickstart down as-is would have been exactly the kind of false claim task 4 existed to delete. So `--offline` came first: a **hard guarantee, not a preference** — an uncached page is a miss, no socket is opened, not even for robots.txt, and GitHub enrichment is skipped. Where it disagrees with `--max-age` the guarantee wins and the stale page is served with its age reported, so a stale-refresh cannot become a live fetch by the back door. `--offline` with `--no-cache` is rejected as contradictory. Proven by replacing `socket.connect` and `socket.getaddrinfo` with a raising stub and running the real pipeline anyway: `build_brief("plausible.io", offline=True)` completes with 5 pages, 3 verified signals and a 38/100 score, having opened nothing. Five tests pin it with respx catch-alls wired to fail on any request.

**The eval numbers are published as-is, and the README says they are bad.** Precision 10.5%, recall 10.5%, F1 10.5%, evidence-level accuracy 50%, verifier false-drop rate 37.6%, with the three concrete failures named underneath: five of ten rules produced nothing but false positives, `verify_quote` does no case folding, and `support_hiring` has zero true positives available anywhere in the corpus. The offline demo run makes this vivid without any prompting — the three signals `brief plausible.io --offline` actually surfaces are all `docs_lagging`, and all three are false positives the eval dataset labels as such.
Note: the quickstart is explicit that **`data/` is gitignored, so a fresh clone does not have the crawls** — `--offline` then correctly reports every page as a miss and produces an empty brief, and the fixture-backed tests skip rather than pass. It links the open redistribution decision in `eval/RESULTS.md` rather than glossing over it.
Note: limitations lead with "no LLM path in this repo has ever run against a live API key", stated as the first item, with the consequence spelled out (the wire formats and model IDs have never received a real response, so the first real call may simply 400).

## Task 13 — Onwards: tighten extraction against the eval — DONE
Pass: 2  Time: 12:30
What changed: Acted on what task 6 measured. Every change below was motivated by a specific failure the harness reported and is re-measured by it.
Files: leadscout/research/verify.py, leadscout/research/extract.py, leadscout/research/brief.py, eval/report.py, eval/baseline.json, eval/RESULTS.md, tests/test_extraction_guards.py, tests/test_eval_harness.py, README.md
Verify: 255 passed in 5.29s (232 + 23 new); ruff check leadscout tests migrations eval clean; `python -m eval --check` -> baseline OK
Commit: 344a7e2

| Metric | Before | After |
|---|---|---|
| Precision | 10.5% | **91.7%** |
| Recall | 10.5% | **57.9%** |
| F1 | 10.5% | **71.0%** |
| Evidence-level accuracy | 50.0% | **81.8%** |
| Verifier false-drop rate | 37.6% | **0.0%** |
| False positives | 17 | **1** |

**Verifier (37.6% -> 0%).** Matching now folds exactly five kinds of transcription noise — whitespace, letter case, curly vs straight quotes, dash width, truncation markers — and **nothing else**. Not punctuation, digits, word order or stemming, any of which could let a materially different sentence match; a test asserts three paraphrases of a true sentence are still rejected ("grew to four thousand", "shrunk from 100 to 4000", "grown from 100 to 9000"). The part that makes leniency safe: on a match the **exact source substring is recovered and replaces the candidate's quote**, so a lenient match can never put a paraphrase in a document. The quote a prospect reads is now *more* likely to be character-identical to their page than under the strict matcher, which either passed the model's transcription through unchanged or dropped the evidence entirely.

**Extraction (10.5% -> 91.7% precision).** Three general guards rather than three patches, each phrased as a rule about English so it fires the same way on text nobody has seen: a sentence saying *your* addresses the reader rather than describing the company; a role name is not a hiring event without a hiring word; funding needs a word that can only mean funding. The guards apply to **LLM output too** — a model is if anything more prone to reading "your support team" in marketing copy as a fact about the company, and a confident mislabel is worse than a keyword one.

**Two rules deleted rather than fixed**, because each duplicated a structured detector that does the job properly. The keyword `support_widget` rule matched "Gorgias" on gorgias.com and "Help Scout" on helpscout.com — every support vendor was its own prospect — while `techstack.detect_widgets` reads actual script fingerprints out of the HTML. The keyword `docs_lagging` rule fired on plausible.io/changelog, whose first line is "Plausible is updated multiple times per week" (evidence of the *opposite* of the signal it claimed) and on the *Changelog podcast*, while `feeds.detect_product_launches` emits dated release signals from RSS. Same principle as task 4: where a real detector exists, the keyword version is a redundant false-positive generator.

**A structural bug the harness exposed:** the 3-per-signal-type cap ran during *extraction*, across the whole corpus, so a genuine "AI-powered helpdesk" on Intercom's help-centre page scored as a miss purely because three earlier pages had spent the type's budget. Extraction is now uncapped and the *document* prints the strongest few of each type (`top_per_type`). That one move took recall from 21% to 42%.

**A deliberate recall sacrifice, recorded because it is the interesting decision.** `ai_native` keywords were widened to phrases a company uses to claim it *is* an AI product, which took its recall from 22% to 78%. Bare `"ai agent"` was **left out on purpose**: it fires on tailscale.com/support ("Unified AI governance for AI agents and users") and would disqualify a networking company that merely governs somebody else's agents. A missed disqualification wastes one email; a false disqualification silently drops a real prospect and nobody ever finds out. The asymmetry favours leaving recall on the table.

**These numbers are optimistic and the report now says so.** The rules were tuned against the same 26 pages that measured them, and 26 is too few to carve out a held-out split. `eval/RESULTS.md` states this as a limitation in its own right and names the remedy: **the first honest test of these numbers is the sixth company labelled.** That is the highest-value next task, ahead of any further tuning.
Note: the one remaining false positive is instructive and was left alone — "Gaia completely transformed how we manage our knowledge base" on gorgias.com/blog is a *customer testimonial*. It is first-person, so the self-reference guard passes it, but the first person is the customer's, not Gorgias's. Distinguishing those needs more than a keyword window, and inventing a rule for a single sentence would be exactly the overfitting the report warns about.
Note: the improvement is visible in the demo without any prompting. `leadscout brief plausible.io --offline` used to surface three signals, all three false positives; it now surfaces 11 genuine ones and leads with the single best sentence in the corpus — *"With all this success also comes a growing volume of support requests."* The README's offline-demo numbers were re-measured after the change rather than left stale.

---

## Pass 2 — closing state

**The queue is finished.** Tasks 1-3 landed in pass 1; tasks 4-13 landed in this pass. Nothing is BLOCKED as a whole task; two *sub-items* need a human decision and are flagged below.

Verify at close: `.venv/bin/python -m pytest -q` -> **255 passed, exit 0** (baseline was 75). `ruff check leadscout tests migrations eval` clean. `python -m eval --check` -> baseline OK. Working tree clean; 22 commits this pass, each scoped to one task.

**Hard rules, audited at close.**
- **Zero paid API calls.** `data/budget.json` still reads `frontier_inr: 3.18821675`, dated `2026-07-07` — untouched all night. Every provider test is respx-mocked; `--with-llm` refuses to run.
- **`.env` never read, printed, logged or committed.** `git log --all -- .env` is empty.
- **No live calls to HN/YC/Brave/GitHub/Hunter.** GitHub enrichment is now explicitly disabled under `--offline`.
- **`USE_BROWSER_FALLBACK` never enabled**; no Chromium downloaded.
- **No downgrade or data migration.** `downgrade()` raises, and a test fails the build on any `drop_table`/`drop_column`/`alter_column` in a revision. `data/leadscout.sqlite` backed up before task 5; integrity_check ok; every pre-existing row count identical, only `alembic_version` added.
- **Cached crawls untouched.** All 26 `page_text_hash` values still match. Verified after every task that touched fetching, and once more at close.
- **No email sent, no SMTP, no mail API.**

**What moved, measured rather than asserted.**

| | Before tonight | Now |
|---|---|---|
| Tests | 75 | **255** |
| Extraction precision | unmeasured ("moderate") | **91.7%** |
| Extraction recall | unmeasured ("good") | **57.9%** |
| Verifier false-drop rate | unmeasured | **0.0%** (37.6% when first measured) |
| Fabricated headcount risk | `24/7` -> "$462,000/yr" | fixed, caveated inline when unknown |
| CI | none | lint + tests + an extraction regression gate |
| Migrations | ADD-COLUMN shim only | Alembic, forward-only, drift-tested |
| Offline demo | impossible (10 live fetches) | `--offline` opens no socket |

**Two questions for a human. Neither blocks anything; both cap what the repo can prove.**

1. **May the 26 labelled pages be committed under `eval/fixtures/`?** (~380KB of cleaned text scraped from five third-party marketing sites, into a repo with a GitHub remote.) Until then the CI extraction gate cannot score anything on a fresh checkout — it emits a warning annotation saying so and runs the harness's unit tests instead, rather than passing green having measured nothing. It is a redistribution call, and it turns on whether that remote is public, which HARD RULE 3 stopped me checking. Options written up in "CI cannot run the gate" in `eval/RESULTS.md`. (Task 6)
2. **`demos.brief_id` is `NOT NULL` in the long-lived `data/leadscout.sqlite` but nullable in `models.py`**, so `leadscout demo <domain>` raises IntegrityError there for a company with no brief. Accept a batch-mode revision that rebuilds the table (backup first), or reset the database per the README? Not fixed here: relaxing NOT NULL in SQLite is a table rebuild, i.e. a data migration. Fresh databases are unaffected. (Task 5)

**The most valuable next task is not more tuning.** `eval/` now reports 91.7% precision, but the rules were tuned against the same 26 pages that measured them and there is no held-out split. **Label a sixth company.** Until then the number is a regression baseline, not a measurement. Second priority: the fixtures contain no job listings at all, so `support_hiring` — the primary ICP trigger in `kernel/icp_signals.md` — has zero true positives available and its recall is unmeasured rather than good.

---

## Pass 3

## Task 13 (continued) — Onwards: the fixtures did have support-hiring evidence — DONE
Pass: 3  Time: 07:29
What changed: Pass 2 closed by naming two gaps. The first — label a sixth company — needs a live fetch and stays out of reach under the hard rules. The second turned out to be false, and that is this task. `support_hiring` did not have "zero true positives available anywhere in the fixture set"; it had three, and the text cleaner was throwing them away. `research/jobs.py` now reads embedded job-board payloads out of the raw HTML the crawl already saved, the eval harness scores it, and the signal is measured instead of unmeasurable.
Files: leadscout/research/jobs.py (new), leadscout/research/brief.py, leadscout/research/verify.py, eval/dataset.py, eval/scoring.py, eval/runner.py, eval/verifier.py, eval/report.py, eval/build_dataset.py, eval/dataset.jsonl, eval/baseline.json, eval/RESULTS.md, tests/test_job_listings.py (new), tests/test_eval_harness.py, README.md, docs/KNOWN_LIMITATIONS.md, docs/ROADMAP_PROGRESS.md
Verify: 291 passed in 9.4s (255 + 36 new); ruff check leadscout tests migrations eval clean; `python -m eval --check` -> baseline OK
Commit: d8b0ac8

| Metric | Pass 2 close | Now |
|---|---|---|
| Precision | 91.7% | **92.3%** (12 of 13 emitted) |
| Recall | 57.9% | **60.0%** (12 of 20 present) |
| F1 | 71.0% | **72.7%** |
| Evidence-level accuracy | 81.8% | **83.3%** |
| `support_hiring` | undefined — no instance to find | **1 TP, 0 FP, 0 FN** |
| Verifier false-drop rate | 0.0% | **0.0%** |

**The finding.** Intercom's cached careers page is 2.4 MB of HTML that cleans down to 2 KB of prose. The prose is a culture page, which is why every pass so far concluded the corpus contained no job listings. The 119 open requisitions — title, department, location, application URL — are in a Greenhouse payload inside a script tag, and the text cleaner strips script tags, correctly for prose and expensively for this. Three of those roles are in the `Customer Support` department. **The evidence for the project's primary ICP trigger was in the cache the whole time, and the eval harness reported its absence as a fact about the fixtures rather than a fact about the cleaner.** That is the most useful kind of thing an eval finds: not that a number is low, but that a stated limitation was wrong.

**Why the department decides and not the title.** Intercom files 21 roles under `Customer Success & Solutions`: Solutions Architects, Solutions Engineers, pre-sales Engagement Managers, AI Deployment Consultants. Counting those would put "Senior Solutions Engineer- LATAM" in a brief as evidence that a prospect's ticket volume is growing — the same class of error as the fabricated headcount in task 1: confident, specific, wrong. `Customer Success` is excluded by name. A title only decides when a listing declares no department at all, and then only against an explicit support-role phrase, because a bare title carries no context: "Engineering Manager - AI Helpdesk" is somebody building the product, not answering tickets.

**The harness now measures what the brief emits, and says which parts it does not.** `run_heuristic` runs the text extractor *and* the job detector, because the first cannot see what the second finds. It still does not score `techstack.detect_widgets` or `feeds.detect_product_launches` — both emit one signal per *company* rather than per page (the widget detector attributes a vendor to whichever page it saw first), so they need a per-company scoring unit this per-(page, signal type) harness does not have. `support_widget` reaches real documents with unmeasured precision. That gap is now written into `eval/RESULTS.md` as its own limitation rather than being left for a reader to notice.

**The labelling rule was widened, and the widening was fenced.** "The page" now means the page as fetched — prose *and* markup — because a careers page states its open roles as plainly in a JSON payload as it would in a sentence. The fence is that `build_dataset.py` validates a markup-sourced quote against the saved `.html` with the same refuse-to-write check it has always applied to prose. A quote in neither is still a hard failure, and the fixture test asserts it.

**One exclusion, stated rather than hidden.** The three job titles are left out of the verifier false-drop metric and counted in the report as excluded. That metric asks what happens when a language model retypes a sentence; a job title copied byte-for-byte out of a JSON field is never retyped, so including it would pad a denominator with cases that cannot fail. The metric's denominator stays at the same 32 prose quotes it had before, so the 0.0% is comparable across passes.

**A performance fix the change forced, which is a correctness improvement too.** Verifying against a 2.4 MB page cost 0.35 s per call, because `_fold` walks a multi-megabyte string character by character. `verify_quote` now tries an exact substring match first. Every heuristic quote and every structured quote is already a literal substring, so this is the common case, and an exact match is the *strictest* possible one — it returns the source's own characters instead of whichever earlier, differently-cased occurrence folding happened to land on. Suite time went 4.1s -> 12.9s with the new coverage, then back to 9.1s with the fast path.

Note: the effect is visible in a real document, not just a metric. `leadscout brief intercom.com --offline --no-llm` used to emit three `support_hiring` signals at 70% confidence, all of them marketing prose — "Intercom has every feature your team needs to resolve queries faster…". It now emits three at 85%: *Manager, Customer Support*, *Technical Support Engineer*, *Technical Support Specialist*, each sourced to the careers page, with the requisition URL in `meta`.
Note: the other four companies' careers pages embed no job board — checked, all 26 cached HTML files, and the detector fires on exactly the two Intercom copies. Their listings are loaded by JavaScript this crawler does not execute. So `support_hiring` scores 1/1 on **one page**, which is a demonstration that the signal can be found, not a rate, and `eval/RESULTS.md` and `docs/KNOWN_LIMITATIONS.md` both say so in those words.
Note: a false claim in the README was found while verifying this and corrected. Pass 2 wrote that the plausible.io demo "leads with the best sentence in the corpus — *With all this success also comes a growing volume of support requests*". The extractor does find that sentence, but the brief prints the strongest three per type and the three it prints are chosen by extraction order, not by ranking, so the sentence is found and not shown. The README now says that. **This is the recommended next task**: the document's ranking within a signal type is entirely unmeasured — `eval/` scores whether the right type fired on the right page, and evidence-level accuracy accepts a page where *any* candidate cited an accepted quote, so nothing checks which quote a reader actually ends up seeing. Right now `- Paying subscribers` is shown and "a growing volume of support requests" is not.
Note: the pass-2 question about labelling a sixth company is unchanged and still the highest-value item after that — it needs a live fetch of a company website, which no rule in HARD RULES explicitly permits, so it was not attempted.

**Hard rules, audited at close of pass 3.** `data/budget.json` still reads `frontier_inr: 3.18821675` dated `2026-07-07`. `.env` never read, printed or committed. Every command run this pass passed `--offline --no-llm` or was pytest/ruff/`python -m eval`; no socket opened. `USE_BROWSER_FALLBACK` untouched, no Chromium. No migration written, no schema change, no column dropped. All 26 `page_text_hash` values re-verified identical at close; the `.html` fixtures are read-only in every new code path. No email, no SMTP, no mail API.

## Task 13 (continued) — Onwards: measure the evidence a reader sees — DONE
Pass: 3  Time: 07:35
What changed: The previous entry recommended this and it is now done. `eval/` gained a second evidence metric — **evidence as printed** — that applies the brief's own per-type display cut before checking the quote, so it scores the document rather than the extractor. It immediately read 41.7% against the 83.3% the old metric reported, and the cause was a ranking rule that spent the whole display budget on one page. Fixed, re-measured, and the residual is explained rather than left hanging.
Files: leadscout/research/extract.py, eval/scoring.py, eval/runner.py, eval/report.py, eval/baseline.json, eval/RESULTS.md, tests/test_extraction_guards.py, tests/test_eval_harness.py, README.md, docs/KNOWN_LIMITATIONS.md
Verify: 296 passed in 8.9s (291 + 5 new); ruff check leadscout tests migrations eval clean; `python -m eval --check` -> baseline OK
Commit: 6a3ca91

| Metric | Before | After |
|---|---|---|
| Evidence as printed | **41.7%** (newly measured) | **66.7%** |
| Precision | 92.3% | 92.3% |
| Recall | 60.0% | 60.0% |
| Evidence-level accuracy | 83.3% | 83.3% |

**The gap the metric exposed.** `top_per_type` ranked by confidence alone. On plausible.io all eleven `growth_pressure` candidates score exactly 0.5, so the three the brief printed were whichever three were found first — **all three from the homepage, one of them the bare table row "- Paying subscribers"** — while "We added more new paying subscribers than in any other month in our seven-year history" sat on the blog page, extracted, verified, and never shown. A metric that only asks "did the extractor find an acceptable sentence *anywhere* on the page" scores that as a clean win. A prospect reading the brief sees a table fragment.

**The fix is a rule about documents, not about plausible.io.** The display budget is now spread across source pages: every page contributes one quote of a type before any page contributes two, with confidence still deciding which quote a page contributes and which pages make the cut. Three quotes from one page is a worse brief than one from each of three, and it is a worse *argument* — repeated evidence from a single page reads as one observation, not three.

**The two numbers are deliberately separate and the change proves it.** Precision, recall, F1 and evidence-level accuracy did not move by a thousandth, because ranking is presentation and extraction is unchanged. If a future ranking change moves precision, something is wrong with it.

**The residual is stated, not hidden.** 66.7% and not 100% because two cases remain, and both are the cap doing its job: Intercom evidences `ai_native` on five pages and a brief prints three. `eval/RESULTS.md` names this as a ceiling on the metric rather than a failure of the ranker, so nobody later tries to "fix" it by printing everything.
Note: the pass-3 correction to the README stands but has been rewritten again, because the situation it described changed. It now says the demo prints three quantified sentences from three different pages — *"trusted by thousands of companies that have switched from Google Analytics"*, *"We added more new paying subscribers than in any other month in our seven-year history"*, *"More than 19,000 paying subscribers use Plausible"* — and records that it used to print three homepage quotes including the table row.
Note: `eval/baseline.json` now carries a `shown_evidence_accuracy` floor, so CI fails if a future ranking change quietly makes the document worse. That is the whole reason to have the number.

**Next, in order.** (1) Label a sixth company — still the only thing that turns 92.3% from a regression baseline into a measurement, and still out of reach: it needs a live fetch of a company website, which no rule in HARD RULES explicitly permits. (2) Score `techstack.detect_widgets` and `feeds.detect_product_launches`, which reach real documents with unmeasured precision; they need a per-company scoring unit because both emit one signal per company rather than per page. (3) `help_center` is the weakest scored type at 50% precision and 33% recall, and its one false positive — a customer testimonial on gorgias.com/blog whose first person belongs to the customer, not to Gorgias — is a genuinely hard case that a keyword window cannot settle.
