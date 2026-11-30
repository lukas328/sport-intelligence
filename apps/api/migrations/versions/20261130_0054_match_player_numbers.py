"""read the shirt numbers of a match on a CPU worker

Plan «Rückennummern auf der CPU aus» (30.11.2026): on a CPU worker the shirt numbers cost about as
much as the rest of the analysis; sides, possession, team purity and the candidates stay the same
without them. A match asks for them on its own (the option «Spieler automatisch erkennen»); a GPU
worker always reads them. Additive, false for every match so far (their analyses are done).

Revision ID: 0054
Revises: 0053
Create Date: 2026-11-30 10:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "matches",
        sa.Column("player_numbers", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("matches", "player_numbers")
