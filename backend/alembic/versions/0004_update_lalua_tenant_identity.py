"""update lalua tenant and empresa identity

Revision ID: 0004_update_lalua_tenant_identity
Revises: 0003_enterprise_phase1_hardening
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_update_lalua_tenant_identity"
down_revision: Union[str, None] = "0003_enterprise_phase1_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LALUA_TENANT_ID = "ef33e28a-b324-47d2-8520-2b86e476589e"
LALUA_EMPRESA_ID = "361ca50e-a93b-43fe-af32-dd11390d6b4d"
LALUA_NOME = "LALUA COMERCIO DE MODAS LTDA"
LALUA_CNPJ = "10436619000105"


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(
            sa.text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": LALUA_TENANT_ID},
        )

    bind.execute(
        sa.text(
            "UPDATE tenants SET nome_fantasia = :nome, documento = :doc "
            "WHERE id = :tid"
        ),
        {"nome": LALUA_NOME, "doc": LALUA_CNPJ, "tid": LALUA_TENANT_ID},
    )
    bind.execute(
        sa.text(
            "UPDATE empresas SET razao_social = :nome, nome_fantasia = :nome, cnpj = :doc "
            "WHERE id = :eid AND tenant_id = :tid"
        ),
        {
            "nome": LALUA_NOME,
            "doc": LALUA_CNPJ,
            "eid": LALUA_EMPRESA_ID,
            "tid": LALUA_TENANT_ID,
        },
    )


def downgrade() -> None:
    pass
