# PROJECT_AUDIT — LeadScout v2

*2026-08-28 · read-only audit at `0df8129`. 12 commits, all 2026-07-06/07; untouched 7 weeks; clean tree, one branch.*

## 1. IDENTITY

**LeadScout v2** — a single-operator, local-first CLI for AI-consulting lead generation. Give it a domain; it politely crawls ~8 public pages, extracts "this company has a support-load problem" signals by keyword or LLM, **drops any claim whose quote is not verbatim in the fetched text**, and writes a markdown brief with a diagnosis, a dollar cost-of-problem, and an opportunity score. Other commands scaffold a BM25 RAG demo on the prospect's docs, draft a compliance-footered email, and track leads in a CRM-lite. The user is one person — the author — running a consulting funnel from a laptop. The README is honest; `docs/ROADMAP_PROGRESS.md` oversells several "✅ LIVE" modules that are string templates.

## 2. STACK & ARCHITECTURE

Python 3.12 (uv), Typer + Rich CLI (`leadscout/cli.py`, sole entry point). SQLAlchemy 2.x over SQLite (`db.py`; 17 tables in `models.py`, ~8 empty "reserved seams"). httpx + trafilatura + tenacity; pydantic-settings for `.env`. No web framework, Docker, CI, or Alembic.

Flow: `cli` → `research/fetch.crawl_company` (robots binding, 2s/domain throttle, disk cache under `data/companies/<domain>/raw/`) → `research/extract` → `research/verify.verify_quote` (fail-closed substring check) → `diagnose/{cost,diagnosis}` → `intelligence/scorer` → markdown + SQLite. LLM traffic goes through one router (`llm/router.py`) over a hand-rolled httpx layer (`llm/providers.py`) for Groq/Gemini/OpenAI/Anthropic, with a SQLite response cache and file-backed budget counters. External: Brave Search, GitHub API, HN Algolia/Firebase, YC Algolia, Hunter (declared, never called).

## 3. WHAT ACTUALLY WORKS

- `brief <url>` end-to-end, offline, zero keys — **[WORKS]** (`tests/test_brief_e2e.py`; real output at `data/companies/plausible.io/brief.md`).
- Verbatim evidence verification, fail-closed — **[WORKS]** (`research/verify.py`). Best code here.
- Polite crawler: robots, throttle, disk cache, honest UA — **[WORKS]** (`research/fetch.py`).
- LLM router: cache-first, budget-gated, degrades to heuristics — **[PARTIAL]**; mock-tested, **never run against live keys** (`KNOWN_LIMITATIONS.md` #1).
- `demo <domain>` → dependency-free BM25 `answer.py` — **[WORKS]**; artifact in `data/companies/plausible.io/demo/`.
- `draft`/`post`/`warm`/`promote`/`advance`/`pipeline`/`capture`/`rank` — **[PARTIAL]**: they run and persist, but output is templates plus optional LLM polish. `pipeline/crm.py` has a real validated state machine.
- Compliance region map + suppression gate — **[WORKS]** as a checklist (`outreach/compliance.py`); legally unreviewed.
- `scout` (HN/YC) — **[PARTIAL]**: YC scrapes a rotating Algolia key and per the repo's own docs "often fails → returns []". Never run live.
- `search`, `expand`, GitHub enrichment — **[PARTIAL]**, mock-tested only.
- B/C intelligence (`winloss`, `pricing`, `patterns`, `relgraph`, `edgar`) — **[UI ONLY — no backend]**: bare `raise NotImplementedError`.

## 4. WHAT IS BROKEN OR MISSING

1. **Cost estimator can invent an absurd headline.** `diagnose/cost.py:_infer_headcount` regexes *any* 1–2 digit number from a hiring quote and takes the max. Verified: `"We offer 24/7 support…"` → headcount 24 → *"≈ $462,000/yr in deflectable support load"* in a document sent to a prospect.
2. **No live-key validation of any paid path.** GPT-5 wire format and all model IDs are written-to-docs, never called. First real run may 400.
3. **No migrations.** `db._ensure_sqlite_columns` is an ADD-COLUMN shim; drops/renames/type changes break an existing DB.
4. **`sources/careers.py` is dead code** — imported nowhere.
5. **Naming is `domain.split(".")[0].capitalize()`** (`research/brief.py:_company_name`).
6. **Discovery is effectively manual.** `SEARCH_API_KEY` absent, so `search` no-ops; YC fragile by design.
7. **No CI, lint gate, Dockerfile, or release artifact.**
8. **`.env` holds live keys in plaintext**; no auth or secret management (defensible for a local CLI).
9. `llm/cache.py:get_cached` commits a `hit_count` write on every read.
10. Demo "deflection rate" is a BM25 proxy — labelled as such, easy to misread as measured.

## 5. COMPLETION ESTIMATE

- **Data model — 90%.** 17 tables, sensible keys; only migrations missing.
- **Backend/API — n/a (none); CLI surface 95%:** all 19 commands wired and reachable.
- **Core logic — 75%.** Extraction/verification solid; cost inference and naming crude.
- **Frontend — 0%** (intentional; Rich tables only).
- **Auth — n/a**, correctly absent for a single-user CLI.
- **Error handling — 70%.** Adapters fail closed; 6 broad `except Exception`; no 429/backoff.
- **Tests — 65%.** 75 tests green in 0.99s, every module touched, all network respx-mocked — zero live-integration coverage.
- **Deployment — 10%.** `uv pip install -e .` and nothing else.

## 6. PATH TO DEPLOYABLE

**MUST-HAVE-FOR-V1**
1. Fix headcount inference (require "N support engineer/rep/agent", exclude `24/7`) — `diagnose/cost.py`, `tests/test_extract_diagnose.py`. **2h**
2. Live smoke-test each provider; pin verified model IDs — `llm/providers.py`, `llm/router.py`. **3h**
3. Real company name from `<title>`/og:site_name — `research/brief.py`. **2h**
4. Alembic or a documented DB-reset path — `db.py`, `migrations/`. **3h**
5. CI: ruff + pytest on push — `.github/workflows/ci.yml`. **1h**
6. Live-run `scout`/`search`/`expand`/GitHub once each; fix breakage — `leadscout/sources/*`. **4h**
7. Delete or wire `sources/careers.py`; fix the "✅ LIVE" claims in `docs/ROADMAP_PROGRESS.md`. **1h**

**NICE-TO-HAVE**
8. Retry/backoff + 429 handling — `llm/providers.py`. **2h**
9. Vector retrieval instead of BM25 — `demo/rag.py`. **6h**
10. Fetch-cache TTL / `--max-age` — `research/fetch.py`. **2h**
11. `leadscout report` HTML export — new module. **4h**

## 7. AUTONOMOUS WORK PLAN

**(a) SAFE UNATTENDED** — items 1, 3, 5, 7, 8, 10 plus their tests: local, mock-tested, no network, no credentials, no destructive schema work. Item 4 qualifies *only* if scoped to Alembic plus one autogenerated revision stamped against the current schema — no downgrade, no data migration.

**(b) NEEDS HUMAN INPUT**
- Item 2 — *"Are the keys in `.env` live, and may an agent spend against the ₹1,000/mo frontier cap — up to what amount?"*
- Item 6 — needs a Brave `SEARCH_API_KEY` (absent) and permission to hit HN/YC/GitHub live.
- Item 9 — which local embedding model, and is a multi-hundred-MB download acceptable?
- **D4 warm network** (`docs/DECISIONS_NEEDED.md`) — the contacts CSV is personal knowledge; no agent can produce it.
- Legal sign-off on `compliance/region_rules.md` before anything is sent.

## 8. BLOCKERS FOR OVERNIGHT RUN

| Requirement | Status |
|---|---|
| OpenAI / Groq / Gemini / Anthropic keys | **Present** in `.env`, validity unverified |
| `GITHUB_TOKEN`, `HUNTER_API_KEY` | **Present**, unverified; Hunter never called |
| `SEARCH_API_KEY` (Brave) | **ABSENT** — `search` returns `[]` |
| Operator identity vars | Present |
| `.venv` with deps | **Present**; pytest green (75 passed) |
| DB + seed data | `data/leadscout.sqlite`; cached crawls for plausible.io, tailscale.com, intercom.com, gorgias.com, helpscout.com — enough to run the pipeline offline |
| Third-party accounts | LLM + GitHub assumed active; Brave **not set up** |
| Paid services | OpenAI frontier (metered); Brave free tier |
| Playwright/Chromium | **Not installed**; `USE_BROWSER_FALLBACK=false` |
| Alembic / Docker / CI | **Absent** |

Verdict: a run limited to items 1/3/5/7/8/10 succeeds on cached fixtures alone. Anything touching live discovery or live LLMs dies or silently no-ops.

## 9. RISKS

- **Metered spend.** Any `brief`/`demo`/`draft` without `--no-llm` bills OpenAI. The cap in `llm/budget.py` is a self-reported token estimate written *after* each call — a retry loop can overshoot before it registers.
- **Rate limits.** `scout` pulls HN Firebase items one request at a time (`limit*3`); Algolia and GitHub are unauthenticated-limited.
- **Secrets on disk.** `.env` holds six live-looking keys in plaintext — correctly gitignored and untracked (verified), but any agent that echoes it leaks them.
- **DB.** `init_db()` runs ALTER TABLE on every command; no backup, no rollback if a model edit corrupts the file.
- **Reputation, not just code.** This tool writes documents sent to real companies; bug #1 puts a fabricated $462k figure in one.
- Enabling `USE_BROWSER_FALLBACK` pulls ~300MB of Chromium.

## 10. STANDOUT POTENTIAL

What impresses: the **fail-closed evidence layer**. `research/verify.py` is 67 lines that solve the actual hard problem in LLM-generated business documents — every claim must be a verbatim substring of fetched text, and a genuine quote attributed to the wrong fetched URL is re-attributed rather than discarded. `extract.anti_signal_confirmed` extends that discipline to the *classification*, so an LLM mislabel can't disqualify a prospect on its own. Add a router that degrades paid frontier → free tier → deterministic heuristics so nothing hard-fails on a missing key, a zero-dependency BM25 demo, robots.txt treated as binding, and 75 fully-mocked tests in under a second: this author thought about cost, trust, and legal exposure before writing code.

What looks generic: a keyword-matching CLI wearing 17 database tables and three "Category C intelligence" modules that are one-line `NotImplementedError`s. Roughly a third of the code is scaffolding for a business that doesn't exist yet, and the docs directory — 7 files plus three copies of the spec — outweighs the thinking in several modules. It has never run against a live API key, `_company_name` is `domain.capitalize()`, and there is no consumer but the author.

**Highest-credibility addition:** an **evaluation harness for the extraction layer** — ~30 labelled real company pages, reporting precision/recall for heuristic vs. LLM extraction and the verifier's false-drop rate, in CI. That turns "I built a fail-closed evidence system" from a claim into a number — exactly what a senior engineer asks for when someone says their LLM pipeline doesn't hallucinate.
