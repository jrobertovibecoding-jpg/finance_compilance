"""add xml_nfe column to gnre_guias

Revision ID: 0013_gnre_xml_nfe
Revises: 0012_faccao_inteligencia
Create Date: 2026-12-11
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0013_gnre_xml_nfe"
down_revision: Union[str, None] = "0012_faccao_inteligencia"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    insp = sa.inspect(op.get_bind())
    cols = {c["name"] for c in insp.get_columns(table_name)}
    return column_name in cols


def upgrade() -> None:
    if not _has_column("gnre_guias", "xml_nfe"):
        op.add_column("gnre_guias", sa.Column("xml_nfe", sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_column("gnre_guias", "xml_nfe"):
        op.drop_column("gnre_guias", "xml_nfe")
