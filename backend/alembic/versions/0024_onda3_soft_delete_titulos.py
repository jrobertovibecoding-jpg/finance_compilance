"""onda 3: soft delete (deleted_at) e indice (tenant_id, dt_competencia) em titulos

Revision ID: 0024_onda3_soft_delete_titulos
Revises: 0023_onda1_trial_rls_public
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0024_onda3_soft_delete_titulos"
down_revision: Union[str, None] = "0023_onda1_trial_rls_public"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("titulos")}
    if "deleted_at" not in cols:
        op.add_column("titulos", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))

    idxs = {i["name"] for i in insp.get_indexes("titulos")}
    if "ix_titulos_tenant_competencia" not in idxs:
        op.create_index("ix_titulos_tenant_competencia", "titulos", ["tenant_id", "dt_competencia"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    idxs = {i["name"] for i in insp.get_indexes("titulos")}
    if "ix_titulos_tenant_competencia" in idxs:
        op.drop_index("ix_titulos_tenant_competencia", table_name="titulos")
    cols = {c["name"] for c in insp.get_columns("titulos")}
    if "deleted_at" in cols:
        op.drop_column("titulos", "deleted_at")
