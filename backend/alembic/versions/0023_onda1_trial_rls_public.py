"""onda 1: trial_ends_at, asaas_subscription_id e unificacao RLS TO PUBLIC

Revision ID: 0023_onda1_trial_rls_public
Revises: 0022_alcadas_pedidos_compra
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0023_onda1_trial_rls_public"
down_revision: Union[str, None] = "0022_alcadas_pedidos_compra"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("tenants")}

    if "trial_ends_at" not in cols:
        op.add_column("tenants", sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=True))
    if "asaas_subscription_id" not in cols:
        op.add_column("tenants", sa.Column("asaas_subscription_id", sa.String(length=80), nullable=True))

    if bind.dialect.name == "postgresql":
        # Garante que TODAS as tabelas com tenant_id tenham policy tenant_isolation TO PUBLIC
        # para que a role dedicada jr_app_user (NOBYPASSRLS) funcione sem patch manual pós-deploy.
        op.execute(
            """
            DO $$
            DECLARE
                rec RECORD;
            BEGIN
                FOR rec IN
                    SELECT table_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND column_name = 'tenant_id'
                LOOP
                    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', rec.table_name);
                    EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', rec.table_name);
                    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON public.%I', rec.table_name);
                    EXECUTE format(
                        'CREATE POLICY tenant_isolation ON public.%I FOR ALL TO PUBLIC '
                        'USING (tenant_id = current_setting(''app.current_tenant_id'', true)) '
                        'WITH CHECK (tenant_id = current_setting(''app.current_tenant_id'', true))',
                        rec.table_name
                    );
                END LOOP;
            END $$;
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    cols = {c["name"] for c in insp.get_columns("tenants")}
    if "asaas_subscription_id" in cols:
        op.drop_column("tenants", "asaas_subscription_id")
    if "trial_ends_at" in cols:
        op.drop_column("tenants", "trial_ends_at")
