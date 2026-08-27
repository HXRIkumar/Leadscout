# NIGHT_BUILD.md — LeadScout v2

Unattended overnight run. Nobody is awake. Work the queue in order.

## MISSION

This tool writes documents that go to real companies, and it currently has a bug
that can put a fabricated $462,000 figure in one. Fix the credibility bugs
first, then build the thing that makes the project's central claim provable: an
evaluation harness for the extraction layer.

## HARD RULES

1. **Zero paid API calls.** The `.env` holds live-looking OpenAI, Groq, Gemini
   and Anthropic keys and there is roughly $1.30 of credit total. Every command
   you run must pass `--no-llm`. Never set `LLM_ENABLED` true, never call
   `llm/router.py` against a real endpoint. The budget counter in
   `llm/budget.py` is written *after* each call, so a retry loop overspends
   before it notices.
2. **Never print, cat, echo, log or commit `.env`.** It contains six live keys.
   If you need to know whether a variable exists, test for its presence, never
   its value.
3. **No live network calls to HN, YC, Brave, GitHub or Hunter.** Discovery
   adapters stay mock-tested. `SEARCH_API_KEY` is absent anyway.
4. **Do not enable `USE_BROWSER_FALLBACK`** — it pulls ~300 MB of Chromium.
5. **Do not write a downgrade migration or any data migration.** `init_db()`
   runs ALTER TABLE on every command and there is no backup of
   `data/leadscout.sqlite`. Back it up before task 5 and never drop a column.
6. **Do not delete or modify the cached crawls** under `data/companies/` —
   plausible.io, tailscale.com, intercom.com, gorgias.com and helpscout.com are
   the only offline fixtures that let the pipeline run at all.
7. **Do not send any email, ever.** No SMTP, no API, not even to a test address.

## VERIFY COMMAND

```
.venv/bin/python -m pytest -q
```
Baseline is 75 passed in ~1s. Never let it drop.

## QUEUE

### 1. Fix the fabricated headcount — highest priority in the repo
`diagnose/cost.py:_infer_headcount` regexes any 1–2 digit number out of a hiring
quote and takes the max, so "We offer 24/7 support" yields headcount 24 and a
headline of "≈ $462,000/yr in deflectable support load" in a document sent to a
prospect. Rewrite it to require an explicit noun phrase — "N support engineers",
"N support reps", "N customer support agents" — and explicitly exclude time
patterns (`24/7`, `9-5`, `24x7`), percentages, years, and money. When no
confident headcount is found, return None and have the brief say so rather than
guessing. **A missing number is fine; a wrong one is not.** Add regression tests
covering the 24/7 case and at least six other adversarial strings.

### 2. Real company names
`research/brief.py:_company_name` is `domain.split(".")[0].capitalize()`. Extract
from `og:site_name`, then `<title>` with common suffixes stripped ("| Pricing",
"- Home"), then the schema.org Organization name, then fall back to the current
behaviour. Test against the five cached crawls and assert the improvement.

### 3. CI
`.github/workflows/ci.yml`: Python 3.12, `uv` install, `ruff check`, `pytest -q`.
Cache the venv. No deploy, no secrets, no network-dependent steps.

### 4. Kill the dead code and the false claims
`sources/careers.py` is imported nowhere — delete it. Then go through
`docs/ROADMAP_PROGRESS.md` and change every "✅ LIVE" that describes a string
template or a `NotImplementedError` to an honest status. The README is already
honest; make the docs match it. Also decide the fate of the Category C
intelligence stubs (`winloss`, `pricing`, `patterns`, `relgraph`, `edgar`):
either delete the modules and their CLI registrations, or leave them and have
the CLI print "not implemented" instead of raising. Deleting is the stronger
signal — a keyword CLI wearing five fake intelligence modules reads worse than a
small honest one. Record which you chose and why.

### 5. Alembic, additively only
Back up `data/leadscout.sqlite` to `data/leadscout.sqlite.bak` first. Add
Alembic, autogenerate exactly one revision, and `alembic stamp head` against the
current schema so existing databases are adopted rather than rebuilt. No
downgrade path, no data migration, no column drops. Then document the reset
procedure in the README. Also drop the ~8 empty "reserved seam" tables from
`models.py` **only if** nothing references them — verify by grep and record it.

### 6. THE BIG ONE — extraction evaluation harness
This is the single highest-credibility addition to the project. The repo claims
a fail-closed evidence layer; right now that is an assertion, not a number.

Build `eval/`:
- A labelled dataset format: a JSONL of `{url, page_text_hash, expected_signals,
  expected_anti_signals, notes}`. Seed it from the five cached crawls by
  hand-labelling every extractable claim in them — read the actual cached HTML
  and label honestly, including the negatives.
- A runner that scores the heuristic extractor against the labels and reports
  precision, recall and F1 per signal type.
- A separate metric for the verifier: the false-drop rate, meaning genuine
  claims that `verify_quote` rejected because of whitespace, unicode or
  truncation differences. This number is the one a senior engineer will ask for.
- A markdown report written to `eval/RESULTS.md` with the numbers and the
  confusion cases.
- A CI job that runs the harness and fails if precision or recall regresses
  below the committed baseline.
Keep the LLM extractor path in the harness but **skip it** — leave a documented
`--with-llm` flag that is off, so the comparison can be run later with real keys.

### 7. Retry and backoff
`llm/providers.py` has no 429 handling and six broad `except Exception` blocks.
Add tenacity-based retry with exponential backoff and jitter, respecting
`Retry-After`. Narrow the broad excepts to the specific exceptions actually
raised. Test with respx-mocked 429s and 500s — never a live endpoint.

### 8. Fetch cache TTL
`research/fetch.py` caches to disk forever. Add a `--max-age` flag and a default
TTL so a brief on a stale crawl is either refreshed or clearly labelled with the
crawl date. The brief output must state when the pages were fetched.

### 9. Fix the read-path write
`llm/cache.py:get_cached` commits a `hit_count` update on every read. Make it
either batched or optional — a cache read should not write.

### 10. Label the deflection proxy
The demo's "deflection rate" is a BM25 proxy that is easy to misread as a
measured outcome. Make the label unmissable in both the CLI output and the
generated artifact: state the method inline, not in a footnote.

### 11. HTML report export
Add `leadscout report <domain>` producing a standalone HTML brief — no external
CSS, no fonts, no analytics — that renders the same content as the markdown with
the evidence quotes linked to their source URLs. This is what actually gets sent
to a prospect.

### 12. README rewrite
One paragraph on what it does, the offline quickstart against the cached
fixtures (zero keys required — this is a genuinely strong demo), the evaluation
numbers from task 6, an honest limitations section stating the tool has never
run against a live LLM key, and the CI badge.

### 13. Onwards
Extend the eval dataset, tighten extraction precision against it, add tests.
Never call a paid API. Never send an email. Prefer stopping over inventing work.

## LEDGER FORMAT

Append to `NIGHT_PROGRESS.md`:

```
## Task N — <title> — DONE | BLOCKED
Pass: <n>  Time: <HH:MM>
What changed: <one or two sentences>
Files: <paths>
Verify: <pytest line>
Commit: <sha>
Blocked because: <exact question for the human, only if BLOCKED>
```

## KNOWN BLOCKED — do not attempt

- Live provider smoke tests and model ID verification — needs spend approval.
- Live discovery runs (HN/YC/Brave/GitHub) — needs a Brave key and permission.
- Vector retrieval instead of BM25 — needs a decision on a multi-hundred-MB
  embedding model download.
- The warm-contacts CSV (`docs/DECISIONS_NEEDED.md` D4) — personal knowledge.
- Legal sign-off on `compliance/region_rules.md` — needs a human.
