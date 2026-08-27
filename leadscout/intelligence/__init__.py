"""Lead scoring (B5).

`scorer.py` holds the explainable opportunity score used by `leadscout rank`.

The Category C mining modules (C1 win/loss, C2 price-to-win, C3 pattern discovery,
C4 relationship intelligence) were removed in favour of an honest surface: they were
`NotImplementedError` stubs, and none of them can exist until capture (A10/A11) has
accumulated real outcomes. The capture substrate they will read — the `outcomes`,
`interactions`, `contacts` and `patterns` tables — is built and live, so they can be
added back additively at their triggers. See docs/ROADMAP_PROGRESS.md.
"""
