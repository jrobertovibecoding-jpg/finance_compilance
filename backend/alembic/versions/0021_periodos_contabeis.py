"""add periodos_contabeis table and titulos.dt_competencia

Revision ID: 0021_periodos_contabeis
Revises: 0020_microvix_export_flag
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0021_periodos_contabeis"
down_revision: Union[str, None] = "0020_microvix_export_flag"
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


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if insp.has_table("titulos"):
        cols = {c["name"] for c in insp.get_columns("titulos")}
        if "dt_competencia" not in cols:
            op.add_column("titulos", sa.Column("dt_competencia", sa.Date(), nullable=True))

    if not insp.has_table("periodos_contabeis"):
        op.create_table(
            "periodos_contabeis",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ano", sa.Integer(), nullable=False),
            sa.Column("mes", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="ABERTO"),
            sa.Column("fechado_por_id", sa.String(length=36), nullable=True),
            sa.Column("fechado_por_email", sa.String(length=180), nullable=True),
            sa.Column("fechado_em", sa.DateTime(timezone=True), nullable=True),
            sa.Column("observacao", sa.String(length=500), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "ano", "mes", name="uq_periodo_contabil_tenant_ano_mes"),
        )
        op.create_index("ix_periodos_contabeis_tenant_id", "periodos_contabeis", ["tenant_id"])
        op.create_index("ix_periodos_contabeis_tenant_status", "periodos_contabeis", ["tenant_id", "status"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("periodos_contabeis")


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table("periodos_contabeis"):
        if bind.dialect.name == "postgresql":
            op.execute('DROP POLICY IF EXISTS tenant_isolation ON public."periodos_contabeis";')
            op.execute('ALTER TABLE public."periodos_contabeis" NO FORCE ROW LEVEL SECURITY;')
            op.execute('ALTER TABLE public."periodos_contabeis" DISABLE ROW LEVEL SECURITY;')
        op.drop_table("periodos_contabeis")
    if insp.has_table("titulos"):
        cols = {c["name"] for c in insp.get_columns("titulos")}
        if "dt_competencia" in cols:
            op.drop_column("titulos", "dt_competencia")
