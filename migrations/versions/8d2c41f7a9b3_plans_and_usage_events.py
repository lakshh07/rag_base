"""tenant plan + usage_events

Revision ID: 8d2c41f7a9b3
Revises: 650dec6c0231
Create Date: 2026-12-12 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8d2c41f7a9b3"
down_revision: str | Sequence[str] | None = "650dec6c0231"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing tenants become "free".
    op.add_column(
        "tenants", sa.Column("plan", sa.String(length=20), server_default="free", nullable=False)
    )
    op.create_table(
        "usage_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("collection_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=18, scale=10), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_usage_events_tenant_kind_created",
        "usage_events",
        ["tenant_id", "kind", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_usage_events_tenant_kind_created", table_name="usage_events")
    op.drop_table("usage_events")
    op.drop_column("tenants", "plan")
