"""The migrations must stay in step with `models.py`, and must stay additive.

Everything here runs against a throwaway database in tmp_path. Nothing touches
`data/leadscout.sqlite`.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from leadscout.models import Base

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS = REPO_ROOT / "migrations" / "versions"


def _config(db_path: Path) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    """A database built only by running the migrations."""
    db_path = tmp_path / "fresh.sqlite"
    # env.py reads the URL from leadscout.config, which reads DATABASE_URL.
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setattr("leadscout.db._engine", None, raising=False)
    monkeypatch.setattr("leadscout.db._SessionFactory", None, raising=False)
    from leadscout.config import get_settings

    get_settings.cache_clear()
    command.upgrade(_config(db_path), "head")
    get_settings.cache_clear()
    return db_path


def test_migrations_build_the_same_schema_as_the_models(fresh_db):
    """`alembic upgrade head` on an empty file must reproduce models.py exactly.

    This is the drift guard: change a model without writing a revision and this
    fails, rather than a user discovering it against their own database.
    """
    engine = create_engine(f"sqlite:///{fresh_db}", future=True)
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        diff = compare_metadata(ctx, Base.metadata)
    engine.dispose()
    assert diff == [], f"migrations have drifted from models.py: {diff}"


def test_every_mapped_table_exists_after_upgrade(fresh_db):
    engine = create_engine(f"sqlite:///{fresh_db}", future=True)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert set(Base.metadata.tables) <= tables


def test_there_is_exactly_one_head():
    """Two heads mean a branched history; merge before adding more."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory(str(REPO_ROOT / "migrations"))
    assert len(script.get_heads()) == 1


def test_no_revision_drops_anything():
    """Policy, enforced: additive only (NIGHT_BUILD.md hard rule 5).

    `drop_table`/`drop_column` in a revision would destroy data on a database that
    has no automated backup, so no revision is allowed to contain one.
    """
    forbidden = re.compile(r"op\.(drop_table|drop_column|alter_column)\b")
    offenders = [
        f"{path.name}: {m.group(1)}"
        for path in VERSIONS.glob("*.py")
        for m in forbidden.finditer(path.read_text())
    ]
    assert offenders == [], f"non-additive operations in migrations: {offenders}"


def test_downgrade_is_refused():
    """There is no downgrade path; restoring the backup is the rollback."""
    from alembic.script import ScriptDirectory

    script = ScriptDirectory(str(REPO_ROOT / "migrations"))
    for rev in script.walk_revisions():
        module = rev.module
        with pytest.raises(NotImplementedError):
            module.downgrade()
