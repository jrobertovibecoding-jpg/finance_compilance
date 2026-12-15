"""add bloco, orcamento_mensal and responsavel to centros_custo

Revision ID: 0016_ccusto_orcamento_blocos
Revises: 0015_dre_receitas
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0016_ccusto_orcamento_blocos"
down_revision: Union[str, None] = "0015_dre_receitas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns(table_name)}
    return column_name in cols


def upgrade() -> None:
    if not _has_column("centros_custo", "bloco"):
        op.add_column(
            "centros_custo",
            sa.Column("bloco", sa.String(length=40), nullable=False, server_default="LOJAS_CANAIS"),
        )
    if not _has_column("centros_custo", "orcamento_mensal"):
        op.add_column(
            "centros_custo",
            sa.Column("orcamento_mensal", sa.Numeric(15, 2), nullable=False, server_default="0.00"),
        )
    if not _has_column("centros_custo", "responsavel"):
        op.add_column(
            "centros_custo",
            sa.Column("responsavel", sa.String(length=120), nullable=True),
        )


def downgrade() -> None:
    if _has_column("centros_custo", "responsavel"):
        op.drop_column("centros_custo", "responsavel")
    if _has_column("centros_custo", "orcamento_mensal"):
        op.drop_column("centros_custo", "orcamento_mensal")
    if _has_column("centros_custo", "bloco"):
        op.drop_column("centros_custo", "bloco")
