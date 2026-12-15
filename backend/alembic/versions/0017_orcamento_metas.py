"""add orcamento_metas table for budget by manager/area

Revision ID: 0017_orcamento_metas
Revises: 0016_ccusto_orcamento_blocos
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0017_orcamento_metas"
down_revision: Union[str, None] = "0016_ccusto_orcamento_blocos"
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

    if not insp.has_table("orcamento_metas"):
        op.create_table(
            "orcamento_metas",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ano", sa.Integer(), nullable=False),
            sa.Column("gestor_area", sa.String(length=80), nullable=False),
            sa.Column("grupo_codigo", sa.String(length=20), nullable=False),
            sa.Column("grupo_nome", sa.String(length=160), nullable=False),
            sa.Column("subcategoria_codigo", sa.String(length=20), nullable=False, server_default=""),
            sa.Column("tipo_despesa", sa.String(length=20), nullable=False, server_default="FIXA"),
            sa.Column("orcamento_mensal", sa.Numeric(15, 2), nullable=False, server_default="0.00"),
            sa.Column("observacao", sa.String(length=240), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "tenant_id", "ano", "gestor_area", "grupo_codigo", "subcategoria_codigo",
                name="uq_orcamento_meta_tenant_ano_grp_sub",
            ),
        )
        op.create_index("ix_orcamento_metas_tenant_id", "orcamento_metas", ["tenant_id"])
        op.create_index("ix_orcamento_metas_ano", "orcamento_metas", ["ano"])
        op.create_index("ix_orcamento_metas_gestor_area", "orcamento_metas", ["gestor_area"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("orcamento_metas")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _disable_strict_tenant_rls("orcamento_metas")
    op.drop_table("orcamento_metas")
