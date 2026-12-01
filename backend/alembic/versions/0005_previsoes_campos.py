"""add previsoes lifecycle columns to despesas_recorrentes

Revision ID: 0005_previsoes_campos
Revises: 0004_lalua_tenant_identity
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_previsoes_campos"
down_revision: Union[str, None] = "0004_lalua_tenant_identity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_NEW_COLS = [
    ("lote_recorrencia", sa.String(length=64), True, None),
    ("favorecido_nome", sa.String(length=200), True, None),
    ("favorecido_cnpj", sa.String(length=20), True, None),
    ("mes_ref", sa.String(length=16), True, None),
    ("data_vencimento", sa.Date(), True, None),
    ("ccusto_nome", sa.String(length=150), True, None),
    ("obs", sa.String(length=300), True, None),
    ("status", sa.String(length=24), False, "PREVISAO"),
    ("titulo_efetivado_id", sa.String(length=36), True, None),
]


def upgrade() -> None:
    bind = op.get_bind()
    existing = {c["name"] for c in sa.inspect(bind).get_columns("despesas_recorrentes")}
    for name, col_type, nullable, default_val in _NEW_COLS:
        if name not in existing:
            kwargs = {"nullable": nullable}
            if default_val is not None:
                kwargs["server_default"] = default_val
            op.add_column("despesas_recorrentes", sa.Column(name, col_type, **kwargs))


def downgrade() -> None:
    bind = op.get_bind()
    existing = {c["name"] for c in sa.inspect(bind).get_columns("despesas_recorrentes")}
    for name, _, _, _ in reversed(_NEW_COLS):
        if name in existing:
            op.drop_column("despesas_recorrentes", name)
