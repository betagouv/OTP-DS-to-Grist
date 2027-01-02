"""Livraisons des webhooks DN

Ajoute la table dn_webhook_deliveries : notifications webhook reçues de DN,
gardées brutes quelques jours pour les tests de réception. Nouvelle table
seulement : la version précédente du code l'ignore.

Revision ID: d4e7b2a91f05
Revises: c3f1a9d27b64
Create Date: 2026-12-11 11:30:00.000000

"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e7b2a91f05"
down_revision: str | Sequence[str] | None = "c3f1a9d27b64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dn_webhook_deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("delivery_id", sa.Text(), nullable=False),
        sa.Column("timestamp", sa.Text(), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dn_webhook_deliveries_received_at"),
        "dn_webhook_deliveries",
        ["received_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_dn_webhook_deliveries_received_at"),
        table_name="dn_webhook_deliveries",
    )
    op.drop_table("dn_webhook_deliveries")
