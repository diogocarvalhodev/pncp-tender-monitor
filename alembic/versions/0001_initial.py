"""Initial storage schema."""

import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        "procurement",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("control_number", sa.Text(), nullable=False, unique=True),
        sa.Column("agency_cnpj", sa.Text(), nullable=False),
        sa.Column("agency_name", sa.Text()),
        sa.Column("uf", sa.Text()),
        sa.Column("object", sa.Text(), nullable=False),
        sa.Column("modality", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("estimated_value", sa.Numeric()),
    )
    op.create_index("ix_procurement_uf", "procurement", ["uf"])
    op.create_index("ix_procurement_published_at", "procurement", ["published_at"])
    op.create_index(
        "ix_procurement_object",
        "procurement",
        ["object"],
        postgresql_using="gin",
        postgresql_ops={"object": "gin_trgm_ops"},
    )
    op.create_table(
        "item",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("procurement_id", sa.Integer(), sa.ForeignKey("procurement.id"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.UniqueConstraint("procurement_id", "number"),
    )
    op.create_table(
        "award",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("item.id"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("supplier_cnpj", sa.Text(), nullable=False),
        sa.Column("supplier_name", sa.Text()),
        sa.Column("value", sa.Numeric(), nullable=False),
        sa.Column("result_date", sa.Date()),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.UniqueConstraint("item_id", "sequence"),
        sa.CheckConstraint("kind IN ('homologado', 'contratado')", name="ck_award_kind"),
    )
    op.create_table(
        "collection_run",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("window_start", sa.Date(), nullable=False),
        sa.Column("window_end", sa.Date(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("fetched", sa.Integer(), nullable=False),
        sa.Column("inserted", sa.Integer(), nullable=False),
        sa.Column("updated", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'partial', 'failed')",
            name="ck_collection_run_status",
        ),
    )


def downgrade() -> None:
    op.drop_table("collection_run")
    op.drop_table("award")
    op.drop_table("item")
    op.drop_table("procurement")
