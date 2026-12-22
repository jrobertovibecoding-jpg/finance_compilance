"""add p0 composite performance indexes and integrity constraints

Revision ID: 0019_p0_indexes_constraints
Revises: 0018_background_jobs
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0019_p0_indexes_constraints"
down_revision: Union[str, None] = "0018_background_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEXES = [
    ("ix_titulos_tenant_mov_status_venc", "titulos", ["tenant_id", "tipo_movimento", "status", "dt_vencimento"]),
    ("ix_titulos_tenant_mov_conc_status", "titulos", ["tenant_id", "tipo_movimento", "conciliado", "status"]),
    ("ix_titulos_tenant_dt_pagamento", "titulos", ["tenant_id", "dt_pagamento"]),
    ("ix_titulos_tenant_favdoc_numdoc", "titulos", ["tenant_id", "favorecido_doc", "numero_documento"]),
    ("ix_titulo_rateios_tenant_titulo", "titulo_rateios", ["tenant_id", "titulo_id"]),
    ("ix_titulo_rateios_tenant_ccusto", "titulo_rateios", ["tenant_id", "centro_custo_id"]),
    ("ix_titulo_impostos_tenant_titulo", "titulo_impostos", ["tenant_id", "titulo_id"]),
    ("ix_doc_anexos_tenant_ent_criado", "documentos_anexos", ["tenant_id", "entidade_tipo", "entidade_id", "criado_em"]),
    ("ix_extrato_tx_tenant_conta_data", "extrato_transacoes", ["tenant_id", "conta_bancaria_id", "data_movimento"]),
    ("ix_extrato_tx_tenant_conc_data", "extrato_transacoes", ["tenant_id", "conciliado", "data_movimento"]),
    ("ix_audit_logs_tenant_ent_id_dt", "audit_logs", ["tenant_id", "entidade", "entidade_id", "criado_em"]),
]


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    for idx_name, table_name, cols in INDEXES:
        if not insp.has_table(table_name):
            continue
        existing = {ix["name"] for ix in insp.get_indexes(table_name)}
        if idx_name not in existing:
            op.create_index(idx_name, table_name, cols)

    # Constraints NOT VALID no PostgreSQL para garantir integridade em todas as novas gravações
    # sem quebrar deploy caso exista dado legado atípico.
    if bind.dialect.name == "postgresql":
        checks = [
            ("titulos", "ck_titulos_valores_nao_negativos", "valor_bruto >= 0 AND valor_liquido >= 0 AND valor_pago >= 0"),
            ("titulo_rateios", "ck_titulo_rateios_valor_positivo", "valor > 0 AND percentual > 0 AND percentual <= 100"),
            ("conciliacao_itens", "ck_conciliacao_itens_valor_positivo", "valor_alocado > 0"),
        ]
        for table_name, ck_name, expr in checks:
            if not insp.has_table(table_name):
                continue
            op.execute(
                f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint WHERE conname = '{ck_name}'
                    ) THEN
                        ALTER TABLE public."{table_name}"
                        ADD CONSTRAINT "{ck_name}" CHECK ({expr}) NOT VALID;
                    END IF;
                END $$;
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if bind.dialect.name == "postgresql":
        for table_name, ck_name in [
            ("conciliacao_itens", "ck_conciliacao_itens_valor_positivo"),
            ("titulo_rateios", "ck_titulo_rateios_valor_positivo"),
            ("titulos", "ck_titulos_valores_nao_negativos"),
        ]:
            if insp.has_table(table_name):
                op.execute(f'ALTER TABLE public."{table_name}" DROP CONSTRAINT IF EXISTS "{ck_name}";')

    for idx_name, table_name, _ in reversed(INDEXES):
        if not insp.has_table(table_name):
            continue
        existing = {ix["name"] for ix in insp.get_indexes(table_name)}
        if idx_name in existing:
            op.drop_index(idx_name, table_name=table_name)
