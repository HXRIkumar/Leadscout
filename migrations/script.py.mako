"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
${imports if imports else ""}
# revision identifiers, used by Alembic.
revision: str = ${repr(up_revision)}
down_revision: str | Sequence[str] | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """Upgrade schema. Additive changes only — see migrations/README."""
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """No downgrade path by policy.

    This project has one SQLite file and no backup discipline beyond a manual copy,
    so an automated downgrade is a way to lose data, not a safety net. Roll back by
    restoring `data/leadscout.sqlite.bak` (README: "Resetting the database").
    """
    raise NotImplementedError("LeadScout migrations are forward-only; restore from backup instead.")
