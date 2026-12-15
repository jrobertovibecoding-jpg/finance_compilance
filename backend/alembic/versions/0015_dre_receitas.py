"""add dre_receitas_mensais table for CFO DRE revenues

Revision ID: 0015_dre_receitas
Revises: 0014_vnda_auditoria
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0015_dre_receitas"
down_revision: Union[str, None] = "0014_vnda_auditoria"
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

    if not insp.has_table("dre_receitas_mensais"):
        op.create_table(
            "dre_receitas_mensais",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("competencia", sa.String(length=7), nullable=False),
            sa.Column("canal_loja", sa.String(length=120), nullable=False),
            sa.Column("origem", sa.String(length=30), nullable=False, server_default="MANUAL"),
            sa.Column("receita_bruta", sa.Numeric(15, 2), nullable=False, server_default="0.00"),
            sa.Column("deducoes_devolucoes", sa.Numeric(15, 2), nullable=False, server_default="0.00"),
            sa.Column("taxas_adquirente", sa.Numeric(15, 2), nullable=False, server_default="0.00"),
            sa.Column("observacao", sa.String(length=300), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "competencia", "canal_loja", name="uq_dre_receita_tenant_comp_canal"),
        )
        op.create_index("ix_dre_receitas_mensais_tenant_id", "dre_receitas_mensais", ["tenant_id"])
        op.create_index("ix_dre_receitas_mensais_competencia", "dre_receitas_mensais", ["competencia"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("dre_receitas_mensais")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _disable_strict_tenant_rls("dre_receitas_mensais")
    op.drop_table("dre_receitas_mensais")
