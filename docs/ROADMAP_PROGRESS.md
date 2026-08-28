# Roadmap Progress (against SPEC §3 module registry)

Legend:
- ✅ **works** — real logic, exercised by tests, and run at least once for real
- 📝 **template** — the command runs, but the output is a fixed string template with
  values substituted in. Useful, not intelligent. Say so.
- 🟡 **partial** — some of the claim is code, some of it is not
- 🧊 **written, never executed** — the code exists and has never run in this repo
- 🌱 **seam only** — a table, a constant or a template file; no behaviour
- ⛔ **reserved** — deliberately not started (trigger not fired)
- ❌ **removed** — was a `NotImplementedError` stub; deleted rather than left standing

Two facts that qualify every row below:

1. **No LLM path in this repo has ever run against a live API key.** Every
   `use_llm=True` branch is mock-tested only (`docs/KNOWN_LIMITATIONS.md` #1). Where
   a row says "LLM polish", read "LLM polish, untested against a real provider".
2. The offline path — crawl → verify → diagnose → cost → brief, plus the demo
   builder — is the part that has actually been run end-to-end, on the five cached
   crawls under `data/companies/`.

## Category A — Core MVP

| Module | Status | Notes |
|---|---|---|
| A1 Niche & Offer Kernel | ✅ | `kernel/niche.yaml` locked + typed loader + `leadscout kernel` |
| A2 Discovery Lite | 🟡 | HN + YC adapters are real HTTP code, **mock-tested only, never run live**; YC scrapes a rotating Algolia key and per its own docstring "often fails → returns []". `prefilter` + manual `add` do work. `search` needs an absent `SEARCH_API_KEY`. |
| A3 Account Research Engine | ✅ | polite crawl → corpus → verified signals; artifact store; fail-closed evidence rule. Company naming reads og:site_name / `<title>` / schema.org rather than capitalising the domain. The verifier's false-drop rate on genuine claims is **0%** (was 37.6%), measured in `eval/RESULTS.md`; `--offline` runs the whole path with no socket opened, and every brief states its crawl date. |
| A4 Pain Detection & Diagnosis | 🟡 | The deterministic path is real keyword-anchored extraction plus pattern matching and disqualification, and it is what runs. It is now **measured**, not asserted: 92.3% precision / 60.0% recall / F1 72.7% against 26 hand-labelled pages (`eval/RESULTS.md`) — tuned against that same set, so optimistic. "Diagnosis" is still assembled from templates keyed on which signals matched — it is not reasoning. The LLM path is untested. |
| A5 ROI / Cost-of-Problem | 🟡 | Kernel cost model is real arithmetic. Headcount is inferred only from an explicit "N support engineers" / "support team of N" phrase; when absent the figure rests on the kernel default of 3 reps and **says so inline in the headline**. It is a defensible estimate, not a measurement. |
| A6 Micro-Demo Generator | 🟡 | `leadscout demo <domain>` is real: BM25 from scratch, corpus chunking, extractive answers with sources, a runnable dependency-free demo folder, `demos` persisted. Verified live on plausible.io. Two caveats: the "deflection rate" is a **BM25-score proxy, not a measured deflection outcome**, and the question list is padded with 8 generic questions when the docs yield few real ones. |
| A7 Outreach Drafting | 📝 | `leadscout draft <domain>` fills one fixed f-string template with a verified quote, the bottleneck line, the cost headline and a region-appropriate compliance footer. The send-gate and the compliance footer logic are real. The message itself is a template; LLM polish is untested. |
| A8 Warm Network Manager | ✅ | `warm-add`, `warm-import <csv>`, `warm` reactivation digest, `log_touch` cadence — real DB operations over `contacts`/`interactions`. The table is empty: populating it needs the operator's own network (`DECISIONS_NEEDED.md` D4). |
| A9 Content Engine Lite | 📝 | `leadscout post <domain>` emits **two hardcoded posts** with one substituted phrase (and the demo's proxy rate if present), then appends them to a cadence log. The redaction is real — no company name reaches the post. Calling this a "content engine" oversells a two-string template. |
| A10 Pipeline CRM-lite | ✅ | Real lifecycle operations: `promote`, `advance`, `record_send` (sets a +4-business-day follow-up), `follow_ups_due`, funnel counts, `leadscout pipeline` digest. Referral-ask reminders and a richer interactive flow are not built. |
| A11 Knowledge Capture Substrate | 🟡 | Pattern library seeded (8 patterns, stable IDs) and `leadscout capture` really does sync it into the `patterns` table. Outcome/interaction capture has no flow yet — the tables exist and are written only by A10. |

## Category B — Architecture Reserved (interfaces/schema now)

| Module | Status | Trigger |
|---|---|---|
| B1 Dashboard (web UI) | ⛔ | After First Client / pipeline >15 |
| B2 Proposal Generator | 🌱 a template file | After First Client. The `proposals` table was dropped from `models.py` — it was empty and unreferenced. Alembic makes re-adding it one additive revision. |
| B3 Case Study Engine | ⛔ | After First Client |
| B4 Discovery-Call Assistant | 🌱 `call_notes.md` template + interactions table | After First Client |
| B5 Lead Scoring | ✅ | Activated early: `opportunity_score` + `leadscout rank` — explainable, deterministic, cited, persisted per brief. C5 reweighting from outcomes is deferred. |
| B6 Buying-Trigger Monitor (EDGAR) | ❌ removed | Was a `NotImplementedError` stub. `sources/base.Source` is the only interface a real adapter needs. |
| B7 Browser Agent (Playwright) | 🧊 | `research/browser.py` is written and wired into `polite_fetch` for thin/JS pages behind a default-off `USE_BROWSER_FALLBACK`, dependency-guarded. **Chromium is not installed and this function has never executed.** |
| B8 Follow-up sequencing | 🌱 CRM constants | After First Client |
| B9 Sending infrastructure | ⛔ by design — nothing in this repo sends mail | After 10 clients / >25 sends/day |
| B10 AI-Readiness Scoring (quantified) | ⛔ (a qualitative label ships in A4) | After 10 clients |

## Category C — Future Intelligence

The four Category C mining modules were deleted. Each was a single function raising
`NotImplementedError`, and none of them can be written before there are real outcomes
to mine. Keeping them made the repo claim five intelligence capabilities it did not
have.

The same test was then applied to the tables. `contacts`, `interactions` and
`patterns` are real substrate — commands write them today. `engagements`, `outcomes`
and `proposals` were not: grep found no reader and no writer for any of the three, so
they were empty schema claiming to be an architecture, and they were dropped from
`models.py` too. Existing databases keep them as unmapped orphans; nothing drops a
table. Alembic (task 5) means each comes back as one additive revision at the trigger
that earns it, which is what "reserved seam" was supposed to buy in the first place.

| Module | Status | Trigger | Substrate that exists today |
|---|---|---|---|
| C1 Win/Loss | ❌ removed | ≥5-10 closed outcomes | none — needs an `outcomes` table, which was also dropped as unwritten |
| C2 Pricing model | ❌ removed | After 10 clients | none — needs `outcomes` + C1 |
| C3 Pattern Discovery | ❌ removed | After 10 clients | `patterns` table + `data/pattern_library/` (8 patterns, stable IDs) |
| C4 Relationship Intelligence | ❌ removed | After 10 / 50 | `contacts` + `interactions` (`warmth`, `source`, intro edges) |
| C5 Learned Scoring | ⛔ | After 50 clients | B5 formula + persisted `Score` rows |
| C6 Portfolio Generator | ⛔ | ≥3 case studies | — |
| C7 Knowledge Graph | ⛔ | After 50 / Product | stable pattern IDs make the library graph-liftable |
| C8 Outcome Benchmarks | ⛔ | Product Phase | none — needs an `outcomes` table |

## Never Build (§3.5)

Mass automated outreach · automated LinkedIn scraping. Not implemented, by design.

## Milestones (§5.2)

- **W1** ✅ `brief <url>` → evidence-verified diagnosis + costed pain, run end-to-end
  on five real companies offline. This is the milestone that is genuinely met.
- **W2** 🟡 `demo <domain>` scaffolds a working artifact (verified on plausible.io).
  Outreach drafting and the warm-network commands run, but the draft is a template
  and the warm table is empty. No real demo has been sent to anyone.
- **W3** 🟡 Pipeline CRM-lite and capture are functional. The content repurposer is a
  two-string template. Nothing has been run on a real conversation, because there
  have been none.

**Honest summary.** The research → verify → cost → brief → demo path is real,
offline, and tested. The distribution surface (A7/A9) is templates. Category B is
seams and one never-executed function. Category C is deleted until there is data to
mine. Nothing here has been run against a live LLM key or sent to a prospect.
