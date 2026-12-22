"""add alcada_regras and pedidos_compra tables (Procure-to-Pay)

Revision ID: 0022_alcadas_pedidos_compra
Revises: 0021_periodos_contabeis
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0022_alcadas_pedidos_compra"
down_revision: Union[str, None] = "0021_periodos_contabeis"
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
                'CREATE POLICY tenant_isolation ON public.%I FOR ALL TO PUBLIC USING (tenant_id = current_setting(''app.current_tenant_id'', true)) WITH CHECK (tenant_id = current_setting(''app.current_tenant_id'', true))',
                '{table_name}'
            );
        END $$;
        """
    )


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if not insp.has_table("alcada_regras"):
        op.create_table(
            "alcada_regras",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("centro_custo_id", sa.String(length=36), nullable=True),
            sa.Column("valor_min", sa.Numeric(15, 2), nullable=False, server_default="0.00"),
            sa.Column("valor_max", sa.Numeric(15, 2), nullable=True),
            sa.Column("role_aprovador", sa.String(length=30), nullable=False, server_default="DIRETOR_APROVADOR"),
            sa.Column("descricao", sa.String(length=200), nullable=True),
            sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["centro_custo_id"], ["centros_custo.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_alcada_regras_tenant_id", "alcada_regras", ["tenant_id"])
        op.create_index("ix_alcada_regras_tenant_cc_ativo", "alcada_regras", ["tenant_id", "centro_custo_id", "ativo"])

    if not insp.has_table("pedidos_compra"):
        op.create_table(
            "pedidos_compra",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("numero_po", sa.String(length=40), nullable=False),
            sa.Column("empresa_id", sa.String(length=36), nullable=True),
            sa.Column("centro_custo_id", sa.String(length=36), nullable=True),
            sa.Column("fornecedor_nome", sa.String(length=200), nullable=False),
            sa.Column("fornecedor_doc", sa.String(length=20), nullable=True),
            sa.Column("descricao", sa.Text(), nullable=False),
            sa.Column("valor_previsto", sa.Numeric(15, 2), nullable=False),
            sa.Column("dt_prevista_entrega", sa.Date(), nullable=True),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="AGUARDANDO_APROVACAO"),
            sa.Column("role_aprovador_exigido", sa.String(length=30), nullable=False, server_default="DIRETOR_APROVADOR"),
            sa.Column("solicitante_id", sa.String(length=36), nullable=True),
            sa.Column("solicitante_email", sa.String(length=180), nullable=True),
            sa.Column("aprovado_por_email", sa.String(length=180), nullable=True),
            sa.Column("aprovado_em", sa.DateTime(timezone=True), nullable=True),
            sa.Column("titulo_id", sa.String(length=36), nullable=True),
            sa.Column("observacao", sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["empresa_id"], ["empresas.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["centro_custo_id"], ["centros_custo.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["titulo_id"], ["titulos.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_pedidos_compra_tenant_id", "pedidos_compra", ["tenant_id"])
        op.create_index("ix_pedidos_compra_numero_po", "pedidos_compra", ["numero_po"])
        op.create_index("ix_pedidos_compra_tenant_status", "pedidos_compra", ["tenant_id", "status"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("alcada_regras")
        _enable_strict_tenant_rls("pedidos_compra")


def downgrade() -> None:
    bind = op.get_bind()
    for tbl in ("pedidos_compra", "alcada_regras"):
        if bind.dialect.name == "postgresql":
            op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON public."{tbl}";')
            op.execute(f'ALTER TABLE public."{tbl}" NO FORCE ROW LEVEL SECURITY;')
            op.execute(f'ALTER TABLE public."{tbl}" DISABLE ROW LEVEL SECURITY;')
        op.drop_table(tbl)
