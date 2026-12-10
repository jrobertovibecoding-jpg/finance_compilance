"""add faccao_remessas, faccao_remessa_itens, faccao_modelos_catalogo and faccao_insumo_depara tables

Revision ID: 0012_faccao_producao_inteligencia
Revises: 0011_gnre_microvix_config
Create Date: 2026-12-10
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012_faccao_producao_inteligencia"
down_revision: Union[str, None] = "0011_gnre_microvix_config"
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

    if not insp.has_table("faccao_remessas"):
        op.create_table(
            "faccao_remessas",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("titulo_id", sa.String(length=36), nullable=True),
            sa.Column("numero_nf", sa.String(length=30), nullable=False),
            sa.Column("serie", sa.String(length=10), nullable=True),
            sa.Column("chave_acesso", sa.String(length=64), nullable=True),
            sa.Column("data_emissao", sa.String(length=20), nullable=True),
            sa.Column("cfop_principal", sa.String(length=10), nullable=True),
            sa.Column("origem", sa.String(length=30), nullable=True),
            sa.Column("modelo", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("faccionista_nome", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("qtd_pecas", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
            sa.Column("vlr_mao_obra_peca", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
            sa.Column("valor_nf_mp", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
            sa.Column("custo_esperado_peca", sa.Numeric(precision=12, scale=2), nullable=True),
            sa.Column("extras_cmv_peca", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
            sa.Column("preco_venda_peca", sa.Numeric(precision=12, scale=2), nullable=True),
            sa.Column("status_auditoria", sa.String(length=20), nullable=False, server_default="CONFORME"),
            sa.Column("qtd_criticos", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("qtd_atencoes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("inf_cpl", sa.Text(), nullable=True),
            sa.Column("observacoes_romaneio", sa.Text(), nullable=True),
            sa.Column("itens_faltantes_json", sa.Text(), nullable=True),
            sa.Column("auditoria_resumo_json", sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["titulo_id"], ["titulos.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "numero_nf", name="uq_faccao_remessa_tenant_nf"),
        )
        op.create_index("ix_faccao_remessas_tenant_id", "faccao_remessas", ["tenant_id"])
        op.create_index("ix_faccao_remessas_titulo_id", "faccao_remessas", ["titulo_id"])
        op.create_index("ix_faccao_remessas_numero_nf", "faccao_remessas", ["numero_nf"])
        op.create_index("ix_faccao_remessas_modelo", "faccao_remessas", ["modelo"])

    if not insp.has_table("faccao_remessa_itens"):
        op.create_table(
            "faccao_remessa_itens",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("remessa_id", sa.String(length=36), nullable=False),
            sa.Column("numero_item", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("codigo_produto", sa.String(length=60), nullable=True),
            sa.Column("descricao", sa.String(length=300), nullable=False, server_default=""),
            sa.Column("ncm", sa.String(length=16), nullable=True),
            sa.Column("cfop", sa.String(length=10), nullable=True),
            sa.Column("unidade", sa.String(length=16), nullable=True),
            sa.Column("categoria", sa.String(length=30), nullable=True),
            sa.Column("quantidade", sa.Numeric(precision=15, scale=4), nullable=False, server_default="0.0000"),
            sa.Column("consumo_por_peca", sa.Numeric(precision=15, scale=4), nullable=False, server_default="0.0000"),
            sa.Column("valor_unitario", sa.Numeric(precision=15, scale=4), nullable=False, server_default="0.0000"),
            sa.Column("valor_total", sa.Numeric(precision=15, scale=2), nullable=False, server_default="0.00"),
            sa.Column("romaneio_status", sa.String(length=30), nullable=False, server_default="OK"),
            sa.Column("romaneio_codigo", sa.String(length=60), nullable=True),
            sa.Column("romaneio_qtd", sa.Numeric(precision=15, scale=4), nullable=True),
            sa.Column("severidade", sa.String(length=20), nullable=False, server_default="OK"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["remessa_id"], ["faccao_remessas.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_faccao_remessa_itens_tenant_id", "faccao_remessa_itens", ["tenant_id"])
        op.create_index("ix_faccao_remessa_itens_remessa_id", "faccao_remessa_itens", ["remessa_id"])
        op.create_index("ix_faccao_remessa_itens_codigo_produto", "faccao_remessa_itens", ["codigo_produto"])
        op.create_index("ix_faccao_rem_itens_tenant_cod", "faccao_remessa_itens", ["tenant_id", "codigo_produto"])

    if not insp.has_table("faccao_modelos_catalogo"):
        op.create_table(
            "faccao_modelos_catalogo",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("modelo_chave", sa.String(length=200), nullable=False),
            sa.Column("modelo_nome", sa.String(length=200), nullable=False),
            sa.Column("referencia_acabado", sa.String(length=60), nullable=True),
            sa.Column("colecao", sa.String(length=80), nullable=True),
            sa.Column("extras_cmv_peca", sa.Numeric(precision=12, scale=2), nullable=False, server_default="0.00"),
            sa.Column("cmv_planejado_peca", sa.Numeric(precision=12, scale=2), nullable=True),
            sa.Column("preco_venda", sa.Numeric(precision=12, scale=2), nullable=True),
            sa.Column("meta_markup", sa.Numeric(precision=8, scale=2), nullable=False, server_default="3.50"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "modelo_chave", name="uq_faccao_modelo_tenant_chave"),
        )
        op.create_index("ix_faccao_modelos_catalogo_tenant_id", "faccao_modelos_catalogo", ["tenant_id"])
        op.create_index("ix_faccao_modelos_catalogo_modelo_chave", "faccao_modelos_catalogo", ["modelo_chave"])

    if not insp.has_table("faccao_insumo_depara"):
        op.create_table(
            "faccao_insumo_depara",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("codigo_microvix", sa.String(length=60), nullable=False),
            sa.Column("descricao_microvix", sa.String(length=200), nullable=True),
            sa.Column("codigo_fornecedor", sa.String(length=80), nullable=True),
            sa.Column("termo_busca_compra", sa.String(length=160), nullable=True),
            sa.Column("fator_conversao", sa.Numeric(precision=12, scale=4), nullable=False, server_default="1.0000"),
            sa.Column("observacao", sa.String(length=240), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "codigo_microvix", name="uq_faccao_depara_tenant_cod"),
        )
        op.create_index("ix_faccao_insumo_depara_tenant_id", "faccao_insumo_depara", ["tenant_id"])
        op.create_index("ix_faccao_insumo_depara_codigo_microvix", "faccao_insumo_depara", ["codigo_microvix"])

    if bind.dialect.name == "postgresql":
        for tb in ("faccao_remessas", "faccao_remessa_itens", "faccao_modelos_catalogo", "faccao_insumo_depara"):
            _enable_strict_tenant_rls(tb)


def downgrade() -> None:
    bind = op.get_bind()
    for tb in ("faccao_insumo_depara", "faccao_modelos_catalogo", "faccao_remessa_itens", "faccao_remessas"):
        if bind.dialect.name == "postgresql":
            _disable_strict_tenant_rls(tb)
        op.drop_table(tb)
