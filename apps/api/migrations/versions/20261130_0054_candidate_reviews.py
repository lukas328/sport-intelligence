"""every answer to a shot or goal candidate, kept

Fast reviewing in Prüfen (30.11.2026): the candidate holds only its last answer. The log keeps
each one with how long the question was on the screen and how it was given (key, tap, swipe,
«Rest verwerfen»): the labels for training and the seconds per suggestion.

Revision ID: 0054
Revises: 0053
Create Date: 2026-11-30 12:00:00.000000+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "candidate_reviews",
        sa.Column("candidate_id", sa.UUID(), nullable=False),
        sa.Column("match_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=True),
        sa.Column("outcome", sa.String(length=10), nullable=True),
        sa.Column("via", sa.String(length=10), nullable=True),
        sa.Column("shown_ms", sa.Integer(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f("fk_candidate_reviews_organization_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["goal_candidates.id"],
            name=op.f("fk_candidate_reviews_candidate_id_goal_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["match_id"],
            ["matches.id"],
            name=op.f("fk_candidate_reviews_match_id_matches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_candidate_reviews_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_candidate_reviews")),
    )
    op.create_index(
        op.f("ix_candidate_reviews_organization_id"), "candidate_reviews", ["organization_id"]
    )
    op.create_index(op.f("ix_candidate_reviews_candidate_id"), "candidate_reviews", ["candidate_id"])
    op.create_index(op.f("ix_candidate_reviews_match_id"), "candidate_reviews", ["match_id"])
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON candidate_reviews TO handball_app")
    op.execute("ALTER TABLE candidate_reviews ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE candidate_reviews FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_isolation ON candidate_reviews "
        "USING (app_bypass_rls() OR organization_id = app_current_org()) "
        "WITH CHECK (app_bypass_rls() OR organization_id = app_current_org())"
    )


def downgrade() -> None:
    op.drop_table("candidate_reviews")
