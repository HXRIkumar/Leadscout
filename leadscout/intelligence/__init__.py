"""Lead scoring (B5).

`scorer.py` holds the explainable opportunity score used by `leadscout rank`.

The Category C mining modules (C1 win/loss, C2 price-to-win, C3 pattern discovery,
C4 relationship intelligence) were removed in favour of an honest surface: they were
`NotImplementedError` stubs, and none of them can exist until capture (A10/A11) has
accumulated real outcomes. Of the substrate they will read, `interactions`,
`contacts` and `patterns` are built and written today; `outcomes` was an empty
unreferenced table and was dropped with them. Alembic is wired up, so each returns as
one additive revision at its trigger. See docs/ROADMAP_PROGRESS.md.
"""
