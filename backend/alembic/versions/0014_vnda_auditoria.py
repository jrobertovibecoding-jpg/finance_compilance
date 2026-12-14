"""add vnda_configs and vnda_auditorias tables

Revision ID: 0014_vnda_auditoria
Revises: 0013_gnre_xml_nfe
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0014_vnda_auditoria"
down_revision: Union[str, None] = "0013_gnre_xml_nfe"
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

    if not insp.has_table("vnda_configs"):
        op.create_table(
            "vnda_configs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("api_url", sa.String(length=240), nullable=False, server_default="https://api.vnda.com.br"),
            sa.Column("shop_host", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("api_token_enc", sa.Text(), nullable=True),
            sa.Column("mensalidade_contratada", sa.Numeric(12, 2), nullable=False, server_default="299.00"),
            sa.Column("aliquota_comissao_pct", sa.Numeric(6, 4), nullable=False, server_default="1.0000"),
            sa.Column("base_calculo_frete", sa.String(length=30), nullable=False, server_default="AUTO"),
            sa.Column("tolerancia_reais", sa.Numeric(10, 2), nullable=False, server_default="1.00"),
            sa.Column("ultima_sync", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ultimo_status", sa.String(length=240), nullable=True),
            sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", name="uq_vnda_config_tenant"),
        )
        op.create_index("ix_vnda_configs_tenant_id", "vnda_configs", ["tenant_id"])

    if not insp.has_table("vnda_auditorias"):
        op.create_table(
            "vnda_auditorias",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("numero_nfse", sa.String(length=40), nullable=False),
            sa.Column("chave_nfse", sa.String(length=80), nullable=True),
            sa.Column("competencia", sa.String(length=20), nullable=True),
            sa.Column("dt_emissao", sa.String(length=20), nullable=True),
            sa.Column("periodo_inicio", sa.String(length=20), nullable=True),
            sa.Column("periodo_fim", sa.String(length=20), nullable=True),
            sa.Column("prestador_cnpj", sa.String(length=20), nullable=True),
            sa.Column("prestador_nome", sa.String(length=200), nullable=True),
            sa.Column("tomador_cnpj", sa.String(length=20), nullable=True),
            sa.Column("mensalidade_nf", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("aliquota_nf_pct", sa.Numeric(6, 4), nullable=False, server_default="1.0000"),
            sa.Column("comissao_nf", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("valor_nfse", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("valor_liquido_nfse", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("valor_boleto", sa.Numeric(14, 2), nullable=True),
            sa.Column("dt_vencimento_boleto", sa.String(length=20), nullable=True),
            sa.Column("linha_digitavel", sa.String(length=100), nullable=True),
            sa.Column("valor_esperado_api", sa.Numeric(14, 2), nullable=True),
            sa.Column("diferenca_nf_boleto", sa.Numeric(14, 2), nullable=True),
            sa.Column("diferenca_nf_api", sa.Numeric(14, 2), nullable=True),
            sa.Column("status_auditoria", sa.String(length=30), nullable=False, server_default="PENDENTE"),
            sa.Column("consultou_api", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("descricao_servico", sa.Text(), nullable=True),
            sa.Column("detalhes_json", sa.Text(), nullable=True),
            sa.Column("titulo_id", sa.String(length=36), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["titulo_id"], ["titulos.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "numero_nfse", name="uq_vnda_auditoria_tenant_nf"),
        )
        op.create_index("ix_vnda_auditorias_tenant_id", "vnda_auditorias", ["tenant_id"])
        op.create_index("ix_vnda_auditorias_numero_nfse", "vnda_auditorias", ["numero_nfse"])
        op.create_index("ix_vnda_auditorias_status_auditoria", "vnda_auditorias", ["status_auditoria"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("vnda_configs")
        _enable_strict_tenant_rls("vnda_auditorias")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _disable_strict_tenant_rls("vnda_auditorias")
        _disable_strict_tenant_rls("vnda_configs")
    op.drop_table("vnda_auditorias")
    op.drop_table("vnda_configs")
