"""Store stable relationship keys and graph selection metadata.

Revision ID: 20261215_02
Revises: 20261215_01
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261215_02"
down_revision: str | None = "20261215_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "correlation_runs",
        sa.Column(
            "graph_metadata",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
    )
    op.add_column(
        "correlations",
        sa.Column("relationship_key", sa.String(length=64), nullable=True),
    )
    op.execute(
        "UPDATE correlations SET relationship_key = md5("
        "relationship_type || ':' || source_evidence_id::text || ':' || target_evidence_id::text)"
    )
    op.alter_column("correlations", "relationship_key", nullable=False)
    op.create_unique_constraint(
        "uq_correlation_run_key", "correlations", ["run_id", "relationship_key"]
    )
    op.create_index(
        "ix_correlations_run_rank",
        "correlations",
        ["run_id", "strength", "relationship_type"],
    )


def downgrade() -> None:
    op.drop_index("ix_correlations_run_rank", table_name="correlations")
    op.drop_constraint("uq_correlation_run_key", "correlations", type_="unique")
    op.drop_column("correlations", "relationship_key")
    op.drop_column("correlation_runs", "graph_metadata")
