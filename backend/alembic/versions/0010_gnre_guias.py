"""add gnre_guias table for GNRE, DUA-ES, and DARE-SP tax guide issuance

Revision ID: 0010_gnre_guias
Revises: 0009_marketing_inbox
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_gnre_guias"
down_revision: Union[str, None] = "0009_marketing_inbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _enable_strict_tenant_rls(table_name: str) -> None:
    op.execute(f'ALTER TABLE public."{table_name}" ENABLE ROW LEVEL SECURITY;')
    op.execute(f'ALTER TABLE public."{table_name}" FORCE ROW LEVEL SECURITY;')
    op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON public."{table_name}";')
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon', '{table_name}');
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                EXECUTE format('REVOKE ALL ON TABLE public.%I FROM authenticated', '{table_name}');
            END IF;
            EXECUTE format(
                'CREATE POLICY tenant_isolation ON public.%I FOR ALL TO %I USING (tenant_id = current_setting(''app.current_tenant_id'', true)) WITH CHECK (tenant_id = current_setting(''app.current_tenant_id'', true))',
                '{table_name}',
                current_user
            );
        END $$;
        """
    )


def _disable_strict_tenant_rls(table_name: str) -> None:
    op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON public."{table_name}";')
    op.execute(f'ALTER TABLE public."{table_name}" NO FORCE ROW LEVEL SECURITY;')
    op.execute(f'ALTER TABLE public."{table_name}" DISABLE ROW LEVEL SECURITY;')


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("gnre_guias"):
        op.create_table(
            "gnre_guias",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("chave_nfe", sa.String(length=64), nullable=False),
            sa.Column("numero_nf", sa.String(length=30), nullable=False),
            sa.Column("serie_nf", sa.String(length=10), nullable=False, server_default="1"),
            sa.Column("data_emissao_nf", sa.String(length=20), nullable=True),
            sa.Column("uf_favorecida", sa.String(length=2), nullable=False),
            sa.Column("tipo_guia", sa.String(length=20), nullable=False, server_default="GNRE"),
            sa.Column("codigo_receita", sa.String(length=20), nullable=False, server_default="100102"),
            sa.Column("emit_cnpj", sa.String(length=20), nullable=True),
            sa.Column("emit_razao", sa.String(length=200), nullable=True),
            sa.Column("emit_endereco", sa.String(length=200), nullable=True),
            sa.Column("emit_municipio", sa.String(length=20), nullable=True),
            sa.Column("emit_uf", sa.String(length=2), nullable=True),
            sa.Column("emit_cep", sa.String(length=12), nullable=True),
            sa.Column("dest_nome", sa.String(length=200), nullable=True),
            sa.Column("dest_doc", sa.String(length=20), nullable=True),
            sa.Column("dest_tipo_doc", sa.String(length=8), nullable=True),
            sa.Column("dest_municipio", sa.String(length=120), nullable=True),
            sa.Column("dest_ibge", sa.String(length=10), nullable=True),
            sa.Column("valor_difal", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("valor_fcp", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("valor_total", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("dt_vencimento", sa.String(length=20), nullable=True),
            sa.Column("dt_pagamento", sa.String(length=20), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="PENDENTE_EMISSAO"),
            sa.Column("ambiente", sa.String(length=16), nullable=False, server_default="PRODUCAO"),
            sa.Column("recibo_lote", sa.String(length=60), nullable=True),
            sa.Column("numero_controle", sa.String(length=80), nullable=True),
            sa.Column("codigo_barras", sa.String(length=80), nullable=True),
            sa.Column("linha_digitavel", sa.String(length=100), nullable=True),
            sa.Column("mensagem_sefaz", sa.Text(), nullable=True),
            sa.Column("pdf_b64", sa.Text(), nullable=True),
            sa.Column("html_espelho", sa.Text(), nullable=True),
            sa.Column("titulo_id", sa.String(length=36), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["titulo_id"], ["titulos.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "chave_nfe", "codigo_receita", name="uq_gnre_guia_tenant_chave_receita"),
        )
        op.create_index("ix_gnre_guias_tenant_id", "gnre_guias", ["tenant_id"])
        op.create_index("ix_gnre_guias_chave_nfe", "gnre_guias", ["chave_nfe"])
        op.create_index("ix_gnre_guias_uf_favorecida", "gnre_guias", ["uf_favorecida"])
        op.create_index("ix_gnre_guias_status", "gnre_guias", ["status"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("gnre_guias")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _disable_strict_tenant_rls("gnre_guias")
    op.drop_table("gnre_guias")
