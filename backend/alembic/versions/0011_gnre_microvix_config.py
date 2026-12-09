"""add gnre_microvix_configs table for Linx Microvix B2C integration

Revision ID: 0011_gnre_microvix_config
Revises: 0010_gnre_guias
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_gnre_microvix_config"
down_revision: Union[str, None] = "0010_gnre_guias"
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

    if not insp.has_table("gnre_microvix_configs"):
        op.create_table(
            "gnre_microvix_configs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("microvix_user", sa.String(length=120), nullable=False, server_default="linx_b2c"),
            sa.Column("microvix_password_enc", sa.Text(), nullable=True),
            sa.Column("microvix_chave", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("microvix_cnpj", sa.String(length=20), nullable=False, server_default=""),
            sa.Column("ultima_sync", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ultimo_status", sa.String(length=240), nullable=True),
            sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", name="uq_gnre_microvix_config_tenant"),
        )
        op.create_index("ix_gnre_microvix_configs_tenant_id", "gnre_microvix_configs", ["tenant_id"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("gnre_microvix_configs")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _disable_strict_tenant_rls("gnre_microvix_configs")
    op.drop_table("gnre_microvix_configs")
