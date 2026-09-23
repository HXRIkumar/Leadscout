# LeadScout interview guide

## 30-second explanation

LeadScout is a local Python research pipeline. It collects a small set of public company pages, extracts possible business signals, rejects any claim that cannot be matched to a source quote, calculates an explainable score, and writes a reviewable brief. It uses SQLite for local state and can run without an LLM or network by using deterministic rules and cached pages.

## Architecture in one minute

Run `leadscout architecture` to print the five stages:

1. Discover a company domain.
2. Research a bounded set of public pages.
3. Verify every extracted claim against the source text.
4. Diagnose the opportunity with deterministic, explainable rules.
5. Present a Markdown/HTML brief and store pipeline state in SQLite.

The important boundary is that generation and action are separate. The system may draft a brief or email, but it never sends anything automatically.

## Files to know

- `leadscout/research/fetch.py`: network and cache behavior.
- `leadscout/research/extract.py`: signal extraction.
- `leadscout/research/verify.py`: evidence gate.
- `leadscout/diagnosis.py`: bottleneck and readiness reasoning.
- `leadscout/db.py`: SQLite models and initialization.
- `leadscout/architecture.py`: concise system map added for onboarding.
- `tests/test_architecture.py`: verifies that the map and CLI command remain stable.

## Likely interview questions

### Why keep a deterministic path?

It makes the tool useful without an API key, reproducible in tests, and easier to debug. The LLM is an optional enhancement rather than a single point of failure.

### How does the evidence gate reduce hallucination?

The pipeline keeps an extracted claim only when its supporting quotation can be recovered from the fetched source text. Unsupported paraphrases are rejected before scoring or presentation.

### Why SQLite?

The product is designed for one operator on one laptop. SQLite avoids an unnecessary server while still providing queries, constraints, and migrations. A shared deployment would need a client-server database.

### What would you improve next?

Create a held-out evaluation dataset, improve recall without sacrificing precision, add stronger browser coverage for JavaScript-heavy sites, and add an explicit review queue before any draft can leave the machine.

### What did this learning edition add?

It added the tested `leadscout architecture` command and this interview walkthrough so a new contributor can understand the pipeline before running network or LLM paths.

## Five-minute revision checklist

- Recite the five pipeline stages.
- Explain the difference between extraction and verification.
- Explain why offline mode is a contract, not just a preference.
- Name SQLite's role.
- State the limitation: evaluation data is small and no message is sent automatically.
