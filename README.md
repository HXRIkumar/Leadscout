# LeadScout v2

> **Engineering walkthrough:** this version adds a
> tested `leadscout architecture` command and a concise
> [`docs/INTERVIEW_GUIDE.md`](docs/INTERVIEW_GUIDE.md) for understanding the pipeline,
> evidence boundary, SQLite state, and offline behavior.

[![CI](https://github.com/HXRIkumar/Leadscout/actions/workflows/ci.yml/badge.svg)](https://github.com/HXRIkumar/Leadscout/actions/workflows/ci.yml)

**Portfolio case study:** [hxri.dev/work/leadscout](https://hxri.dev/work/leadscout)

Give it a company domain and it politely crawls about eight public pages, pulls out
the sentences that suggest a support-load problem, **drops every claim whose quote
it cannot find verbatim in the fetched text**, and writes a markdown or HTML brief
with a diagnosis, a dollar cost-of-problem and an explainable opportunity score.
Other commands scaffold a runnable BM25 demo over the prospect's own docs, draft a
compliance-footered 1:1 email, and track leads in a CRM-lite. It is a single-operator
local CLI: one person, one laptop, one SQLite file. Nothing here sends mail.

Niche is locked in `kernel/niche.yaml`: support-deflection for seed–Series-A B2B SaaS
(15–80 people, not AI-native), offering ~35% ticket deflection on a $2,500 / 3-week
pilot. `SPEC.md` is the authoritative architecture.

## Quickstart

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
uv run pytest -q                 # 255 tests, no network, no keys
uv run leadscout initdb
uv run leadscout kernel          # the locked niche
```

That much works on a fresh clone with **no API keys and no network**. No `.env` is
needed; every LLM path degrades to a deterministic heuristic when no key is present.

### The offline demo

If you have the cached crawls under `data/companies/` — five real companies
(plausible.io, tailscale.com, intercom.com, gorgias.com, helpscout.com) — the whole
research pipeline runs against them with **zero keys and zero network**:

```bash
uv run leadscout brief plausible.io --offline --no-llm
uv run leadscout report plausible.io          # standalone HTML, no scripts or fonts
uv run leadscout demo plausible.io --offline --no-llm
uv run python -m eval                         # score the extractor against labels
```

`--offline` is a hard guarantee rather than a preference: an uncached page is
reported as a miss and no socket is opened, not even for `robots.txt`, and GitHub
enrichment is skipped. Verified by replacing `socket.connect` and
`socket.getaddrinfo` with a raising stub and running the brief anyway — it completes
with 5 pages, 11 verified signals and a 44/100 score, having opened nothing.

Before the extraction fixes below, that same command surfaced three signals and all
three were false positives. It now finds eleven genuine ones and prints three
quantified sentences from three different pages — *"trusted by thousands of companies
that have switched from Google Analytics"*, *"We added more new paying subscribers
than in any other month in our seven-year history"*, *"More than 19,000 paying
subscribers use Plausible"*. Until the display budget was spread across pages it
printed three quotes from the homepage alone, one of which was the bare table row
*"- Paying subscribers"*.

> **`data/` is gitignored, so a fresh clone does not have the crawls.** The five
> cached companies live on the author's machine. Whether to commit ~380KB of scraped
> third-party page text so that CI and new clones can run the demo is an open
> decision — see "CI cannot run the gate" in [`eval/RESULTS.md`](eval/RESULTS.md).
> Without them, `--offline` correctly reports every page as a miss and produces an
> empty brief, and the eval harness's fixture-backed tests skip rather than pass.

To crawl a company yourself you need network but still no keys:

```bash
uv run leadscout brief stripe.com --no-llm
```

Every claim in the output carries a verbatim quote and a source URL. Anything that
cannot be matched against the fetched text is dropped and logged, never shown.

## How good is the extraction, actually?

`eval/` is a labelled dataset and a scorer, so this is a number rather than a claim.
26 hand-labelled pages across the five cached crawls, 20 expected signals, and 11
pages deliberately labelled with nothing at all — because that is where precision is
measured. Full write-up in [`eval/RESULTS.md`](eval/RESULTS.md).

| Metric | First measurement | After acting on it |
|---|---|---|
| Precision | 10.5% | **92.3%** (12 correct of 13 emitted) |
| Recall | 10.5% | **60.0%** (12 found of 20 present) |
| F1 | 10.5% | **72.7%** |
| Evidence-level accuracy | 50% | **83.3%** — did the true positive cite the right sentence |
| Evidence as printed | not measured | **66.7%** — did a reader actually see that sentence |
| Verifier false-drop rate | 37.6% | **0.0%** |

The first column is what the harness found the day it was written, and it is the
more useful number: it is what the tool scored before anyone tuned it. The failures
were specific, so the fixes could be too.

- **Five of the ten signal rules produced nothing but false positives** across five
  real companies. `support_hiring` fired seven times and was wrong every time, mostly
  on "reach out to our Support team" in a pricing footer and on a job title in an
  employee testimonial. `support_widget` matched "Gorgias" on gorgias.com, so every
  support vendor identified itself as its own prospect. `docs_lagging` fired on
  plausible.io's changelog, whose first line is "Plausible is updated multiple times
  per week" — evidence of the exact opposite of the signal.

  Fixed by three general rules rather than three patches: a sentence that says *your*
  is addressing the reader, not describing the company; a role name is not a hiring
  event without a hiring word; funding needs a word that can only mean funding. The
  two rules that duplicated a structured detector — widget fingerprints in HTML, RSS
  changelog entries — were deleted, because a company mentioning "Zendesk" in prose is
  not evidence it uses Zendesk, while a Zendesk script tag is.
- **The fail-closed verifier was brittle in one specific way: it did no case
  folding.** A trailing ellipsis lost 100% of genuine quotes, a prepended list marker
  100%, and capitalising a mid-sentence quote's first letter 100% of the quotes it
  applied to. Matching now folds whitespace, case, curly quotes, dash width and
  truncation markers — and nothing else, so a paraphrase is still rejected. On a
  match the **exact source substring is recovered and replaces the quote**, so
  leniency in matching never becomes a paraphrase in a document.
- **The 3-per-signal-type cap was applied during extraction**, across the whole
  corpus, so a genuine "AI-powered helpdesk" on Intercom's help-centre page scored as
  a miss purely because three earlier pages had used up the type's budget. Extraction
  is now uncapped and the *document* prints the strongest few of each type.
- **`support_hiring` had zero true positives available anywhere in the corpus —
  and that turned out to be wrong.** It is the primary ICP trigger, and every cached
  careers page reads as a culture page with no job listings. But Intercom's careers
  page is 2.4 MB of HTML that cleans down to 2 KB of prose, and the 119 open roles —
  three of them in the Customer Support department — were sitting in a Greenhouse
  payload inside a script tag the whole time. `research/jobs.py` now reads embedded
  job boards out of the raw HTML, the same way widget fingerprints are read, and the
  signal is measured rather than unmeasurable. It scores 1/1, which is a
  demonstration that the signal can be found at all, not a rate.

The last of those is the newest and the least flattering. The first four describe
the extractor; a brief prints only the strongest few candidates per signal type, so a
good sentence found and then ranked below weaker ones is, to a prospect, not found.
Measuring it moved it: spreading the display budget across source pages instead of
spending it all on whichever page was crawled first took it from 41.7% to 66.7%,
without touching precision or recall, because ranking is presentation and the two
metrics are deliberately separate. The residual is the cap itself — Intercom
evidences `ai_native` on five pages and a brief shows three.

**These numbers are optimistic and the report says so.** The rules were tuned against
the same 26 pages that measured them, and 26 is too few to hold out a split. The
first honest test is the sixth company labelled.

CI runs the harness and fails the build if precision, recall, evidence accuracy or
the false-drop rate regresses past `eval/baseline.json` — with the caveat about
fixtures above.

## Commands

| Command | What it does |
|---|---|
| `leadscout brief <url>` | Research → verify → diagnose → cost → `data/companies/<domain>/brief.md` (A3–A5) |
| `leadscout report <domain>` | Standalone HTML brief — no scripts, fonts or analytics; the file you send |
| `leadscout demo <domain>` | Runnable BM25 demo over the company's public docs (A6) |
| `leadscout draft <domain>` | 1:1 outreach draft anchored on a verified fact + region compliance footer (A7) |
| `leadscout post <domain>` | Repurpose a redacted brief/demo into niche posts + cadence log (A9) |
| `leadscout scout` / `add` / `companies` | Discovery Lite: candidate list (HN/YC + manual) (A2) |
| `leadscout search <query>` | Search-based discovery (needs `SEARCH_API_KEY`) |
| `leadscout expand <domain>` | Suggest + verify similar in-niche companies (needs an LLM key) |
| `leadscout warm` / `warm-add` / `warm-import` | Warm-network reactivation + import (A8) |
| `leadscout promote` / `advance` / `pipeline` | CRM-lite: lead lifecycle + follow-ups digest (A10) |
| `leadscout rank` | Rank briefed companies by explainable opportunity score (B5) |
| `leadscout capture` | Sync the pattern library into the DB (A11 substrate) |
| `leadscout kernel` / `budget` / `initdb` | Show the kernel · budget counters · init the DB |

Useful flags: `--offline` (open no sockets), `--no-llm` (deterministic path),
`--max-age 7d` (re-fetch cached pages older than this — a live request),
`--no-cache` (bypass the cache entirely).

Honest per-module status, including which of these are string templates rather than
intelligence, is in [`docs/ROADMAP_PROGRESS.md`](docs/ROADMAP_PROGRESS.md).

## Limitations

Read this section before trusting any output.

1. **No LLM path in this repo has ever run against a live API key.** Every
   `use_llm=True` branch is mock-tested only. The wire formats and model IDs are
   written from documentation and have never received a real response, so the first
   real call may simply 400. Everything measured above is the deterministic path.
2. **Extraction precision is 92.3% on 26 pages that the extractor was tuned
   against**, which is the only labelled data that exists. Recall is 60.0%, so
   two in five real signals are still missed. Read the evidence quotes, not the
   signal labels. Two of the four offline signal sources — the widget detector and
   the feed detector — are not scored at all, because both emit one signal per
   company rather than per page and this harness scores per page.
3. **The cost-of-problem figure is an estimate, not a measurement.** It comes from
   the kernel's cost model. When no support headcount is published it rests on a
   default of 3 reps and says so inline in the headline; it does not guess a number
   out of the page.
4. **The demo's "deflection rate" is retrieval coverage** — the share of test
   questions whose top BM25 score cleared a threshold. It says an answer exists in
   the public docs. It does not say a ticket was deflected. Every surface that shows
   the number states the method next to it.
5. **Discovery is effectively manual.** The HN and YC adapters are real HTTP code
   that has never been run live; YC scrapes a rotating Algolia key and, per its own
   docstring, often fails and returns `[]`. `SEARCH_API_KEY` is absent, so `search`
   no-ops.
6. **Briefs can be built from a stale crawl.** The cache does not expire by default,
   because a silent TTL would overwrite the only offline fixtures this project has.
   Every brief states its crawl date in the header and warns loudly past 30 days.
7. **Nothing has been sent to anyone.** No email has been sent, no demo delivered, no
   conversation had. The compliance layer is a checklist and has had no legal review.
8. **The browser fallback has never executed.** `research/browser.py` is written and
   wired behind a default-off flag; Chromium is not installed.

## Database and migrations

Single SQLite file at `data/leadscout.sqlite` (override with `DATABASE_URL`). Schema
changes go through Alembic, **forward-only and additive**: new tables, new nullable or
defaulted columns, new indexes. No column drops, no renames, no data migrations, and
`downgrade()` deliberately raises — there is one database file and the only backup is
a copy you make yourself, so an automated downgrade would be a way to lose data
rather than a safety net.

```bash
uv run alembic current                       # which revision this database is at
uv run alembic upgrade head                  # apply pending revisions
uv run alembic revision --autogenerate -m "add <thing>"
```

`leadscout initdb` still creates missing tables and back-fills missing columns, so
day-to-day use needs no Alembic commands at all.

**Adopting a database created before Alembic** (anything predating revision
`0001_baseline`): do *not* run `upgrade head` on it — the tables already exist and the
create statements will fail. Adopt it instead, which writes only the version marker
and touches no row:

```bash
cp data/leadscout.sqlite data/leadscout.sqlite.bak
uv run alembic stamp 0001_baseline
```

### Resetting the database

Nothing in this project drops a table or a column, so a reset is a file operation you
perform deliberately:

```bash
# 1. Always keep the old file. This is the only rollback that exists.
cp data/leadscout.sqlite data/leadscout.sqlite.bak

# 2. Remove it and rebuild from the migrations.
rm data/leadscout.sqlite
uv run alembic upgrade head

# 3. Re-seed what is derived rather than entered by hand.
uv run leadscout capture        # pattern library -> patterns table
```

What you lose and cannot regenerate: `contacts` and `interactions` (your warm
network, typed in by hand), `leads`/`outreach` pipeline state, and `opt_outs` —
**re-import your suppression list before sending anything.** What you can rebuild:
`companies`, `artifacts`, `signals`, `briefs`, `demos` and `scores`, by re-running
`leadscout brief <domain> --offline` against the cached crawls.

To roll back instead of reset, restore the backup:

```bash
cp data/leadscout.sqlite.bak data/leadscout.sqlite
```

## LLM providers

| Tier | Provider (default) | Used for |
|---|---|---|
| Bulk (free) | **Groq** → **Gemini Flash-Lite** | outreach & content polish; free fallback for frontier |
| Frontier (paid, budget-capped) | **OpenAI** (`gpt-5-mini`) | extraction, diagnosis, demo generation, proposal reasoning |

The router is provider-agnostic, cache-first and budget-gated, and degrades to
heuristics when no provider is usable. To switch the frontier provider to Anthropic,
set `FRONTIER_PROVIDER=anthropic` and `FRONTIER_MODEL=<claude model>` — no code
change. Provider calls retry on 429 and 5xx with exponential backoff and jitter,
honouring `Retry-After`; retries are limited more tightly for failures the provider
may already have billed. See limitation 1 before enabling any of this.

## Status

The research → verify → cost → brief → demo path is real, offline, tested and
measured. The distribution surface (`draft`, `post`) is string templates. Category B
is seams plus one never-executed function; Category C was deleted rather than left
as `NotImplementedError` stubs.

Docs: [`docs/HANDOFF.md`](docs/HANDOFF.md) first, then
[`docs/ROADMAP_PROGRESS.md`](docs/ROADMAP_PROGRESS.md),
[`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md),
[`docs/NEXT_STEPS.md`](docs/NEXT_STEPS.md),
[`docs/DECISIONS_NEEDED.md`](docs/DECISIONS_NEEDED.md).
