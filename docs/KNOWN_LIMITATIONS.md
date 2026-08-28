# Known Limitations & Technical Debt

Intentional shortcuts and rough edges from the Week-1 build. None block the W1
deliverable; each has a note on when/how to address it.

## Engineering decisions worth revisiting

1. **Uniform httpx LLM layer (not per-vendor SDKs).** `leadscout/llm/providers.py`
   calls Groq/Gemini/OpenAI/Anthropic over one httpx interface. Rationale: the
   primary path is Groq/Gemini free tiers, the SPEC mandates a "deliberately boring,
   cheap" tool, and one HTTP shape is simpler than four SDKs. OpenAI (Chat Completions)
   is the default frontier; the Anthropic (Messages API) adapter is retained for
   re-enable. **Swapping either to its official SDK later is isolated to that one
   file.** Not yet exercised against real keys (none configured this session) — in
   particular the GPT-5 call path (no `temperature`, `response_format` json_object)
   is written to the documented API but unverified live.

2. **Provider model IDs are best-effort defaults.** `GROQ_MODEL=llama-3.1-8b-instant`,
   `GEMINI_MODEL=gemini-flash-lite-latest`, frontier `OPENAI_MODEL=gpt-5-mini`. Verify
   against current provider docs before first paid use (model names churn). Frontier
   defaults to **gpt-5-mini** for the ₹1,000/mo cap (D7); bump to `gpt-5` if diagnosis
   quality needs it, or `gpt-5-nano` for cheapest, via `FRONTIER_MODEL`.

3. **Discovery adapters are fragile by design (A2).** HN depends on Algolia+Firebase
   shape; YC depends on scraping a rotating Algolia key from the site (often fails →
   returns []). Both fail closed. Manual `leadscout add <domain>` is the reliable
   path. Not yet run against live HN/YC in this session (offline-safe).

4. **Heuristic extractor precision — now measured, not guessed.** `eval/` scores it
   against 26 hand-labelled pages: **92.3% precision, 60.0% recall, F1 72.7%**
   (`eval/RESULTS.md`). The shape is the opposite of what this entry used to claim:
   precision is high and recall is the weak side, so two in five real signals are
   still missed. Three caveats that matter more than the numbers:
   - The rules were tuned against the same 26 pages that measured them, so the
     figures are optimistic. There is no held-out split; 26 pages is too few to carve
     one out. The first honest test is the sixth company labelled.
   - `support_hiring` — the primary ICP trigger — is measured on **one page**. It
     had no true positives at all until `research/jobs.py` started reading embedded
     job-board payloads out of the raw HTML, where Intercom's three open Customer
     Support requisitions had been sitting all along. One page is a demonstration,
     not a rate; the other four companies load their listings with JavaScript this
     crawler does not execute.
   - Only two of the four offline signal sources are scored. `techstack` and `feeds`
     are not, because both emit one signal per company rather than per page, and
     this harness's scoring unit is the (page, signal type) pair.

   A fifth number, **evidence as printed: 66.7%**, describes the document rather
   than the extractor: of the true positives that cited an acceptable sentence, that
   share had it survive the strongest-three-per-type cut a reader actually sees. It
   was 41.7% before the display budget was spread across source pages. The residual
   is the cap itself, not bad ranking — Intercom evidences `ai_native` on five pages
   and a brief prints three.

   Anti-signal disqualification still fires on a single match ≥0.6 confidence.
   `ai_native` recall is deliberately capped below what it could be: bare "ai agent"
   is excluded because it fires on a networking company that merely governs other
   people's agents, and a false disqualification silently drops a real prospect.

5. ~~**Company name derivation is crude.**~~ **Fixed.** `brief._company_name`
   resolves `og:site_name` → a `<title>` segment that provably matches the domain →
   schema.org Organization → domain root. "Helpscout" is now "Help Scout";
   "Plausible" is "Plausible Analytics". A title segment is believed only when it
   matches the domain root, so a tagline is never shipped as a company name.

6. **Sentence splitter is regex-based** — occasionally splits awkwardly on lists.
   Fine for evidence quotes (they stay verbatim); cosmetic only.

7. **The fetch cache does not expire by default, on purpose.** `--max-age 7d`
   re-fetches anything older (a live request); `--no-cache` bypasses the cache
   entirely; `--offline` opens no socket at all. The default keeps a cached page
   forever and **labels its age**, because a silent TTL would mean an ordinary
   `brief` run overwrites the cached crawls under `data/companies/` — the only
   offline fixtures this project has. Every brief states its crawl date in the header
   and warns loudly past 30 days.

8. **Browser fallback (B7) is written and has never executed.** `research/browser.py`
   is wired into `polite_fetch` for thin/JS-only pages behind a default-off
   `USE_BROWSER_FALLBACK`, dependency-guarded. Chromium is not installed, so this
   function has never run. JS-only sites still yield thin text (trafilatura →
   tag-strip fallback).

9. **Persistence on re-brief** clears and rewrites a domain's signals each run (last
   run wins) and appends a new `briefs` row (history kept). Artifacts are add-only.

10. **Demo "deflection rate" is a BM25 retrieval proxy** (share of tested questions
    with a top score above threshold), NOT measured live-ticket deflection. Every
    surface that shows the number now states the method inline beside it — the CLI
    panel, the demo README heading, the Loom script's Beat 3, and the public content
    post. It is called "retrieval coverage" everywhere user-facing; only the
    `demos.deflection_rate` column keeps the old name, because this project does not
    rename columns. Real deflection is what the 3-week pilot
    measures. The demo retriever is keyword BM25 (no embeddings) — good, not SOTA;
    swap in a local vector store in A6 hardening if recall matters.

11. **Dev migration shim, now with Alembic behind it.** `init_db` still adds missing
    (nullable) columns to existing SQLite tables (`_ensure_sqlite_columns`) so
    additive model changes need no DB wipe, and it still cannot handle
    drops/renames/type changes. Alembic is now wired up forward-only (revision
    `0001_baseline`, `downgrade()` raises) and `tests/test_migrations.py` fails the
    build on any `drop_table`/`drop_column`/`alter_column` in a revision. See
    `migrations/README`.

    **Known defect in long-lived databases:** `demos.brief_id` is `NOT NULL` on disk
    but nullable in `models.py`, and `demo/scaffold.py` inserts `brief_id=None` when
    a company has no brief yet — so `leadscout demo` raises IntegrityError there. The
    ADD-COLUMN shim can add a column but never relax a constraint, which is the gap
    Alembic was adopted to close. Not auto-fixed: relaxing NOT NULL in SQLite means
    rebuilding the table, which is a data migration. Fresh databases are unaffected.

12. **A7/A9 deterministic output is a first draft.** With no LLM keys, outreach and
    posts use templates — serviceable but generic; the operator edits before sending
    anyway. With a (free) Groq key they're polished on the bulk tier. Demo Q&A is
    extractive without keys (returns the top passage), LLM-generated with keys.

13. **Demo questions from tiny doc sets can be thin.** `derive_questions` pulls real
    "…?" sentences from the docs, falling back to a generic support set. Sites with
    little public help text yield fewer/weaker questions (and lower coverage).

14. **Widget detection sees server-HTML loaders only.** `techstack.detect_widgets`
    fingerprints support widgets (Intercom, Zendesk, Gorgias, …) in the fetched HTML.
    Verified live (Gorgias on gorgias.com). Widgets injected later by JS/GTM (e.g.
    Help Scout's beacon) won't be in the initial HTML — enable `USE_BROWSER_FALLBACK`
    (B7) to render and catch those. Precision is high (specific vendor fingerprints);
    recall is bounded by server-side rendering.

## Environment notes

- Built/tested on Python **3.12** via `uv` (system Python is 3.14; 3.12 avoids
  lxml/trafilatura wheel gaps). `requires-python = ">=3.12"`.
- Live runs write to `data/` (git-ignored). `data/pattern_library/` IS tracked
  (proprietary source of truth).
- A commit-validation git hook (pro-workflow) is active in the environment and can
  mis-fire on non-git bash commands — unrelated to this repo.
