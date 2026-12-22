"""add exportado_microvix_em timestamp on titulos

Revision ID: 0020_microvix_export_flag
Revises: 0019_p0_indexes_constraints
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0020_microvix_export_flag"
down_revision: Union[str, None] = "0019_p0_indexes_constraints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("titulos"):
        cols = {c["name"] for c in insp.get_columns("titulos")}
        if "exportado_microvix_em" not in cols:
            op.add_column(
                "titulos",
                sa.Column("exportado_microvix_em", sa.DateTime(timezone=True), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("titulos"):
        cols = {c["name"] for c in insp.get_columns("titulos")}
        if "exportado_microvix_em" in cols:
            op.drop_column("titulos", "exportado_microvix_em")
