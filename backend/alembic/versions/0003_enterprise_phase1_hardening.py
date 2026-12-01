"""enterprise phase 1 hardening: titulo_itens + idempotency_keys + rls

Revision ID: 0003_enterprise_phase1_hardening
Revises: 0002_postgres_rls_policies
Create Date: 2026-12-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_enterprise_phase1_hardening"
down_revision: Union[str, None] = "0002_postgres_rls_policies"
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

    if not insp.has_table("titulo_itens"):
        op.create_table(
            "titulo_itens",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("titulo_id", sa.String(length=36), nullable=False),
            sa.Column("numero_item", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("codigo_produto", sa.String(length=60), nullable=True),
            sa.Column("descricao", sa.String(length=300), nullable=False),
            sa.Column("ncm", sa.String(length=16), nullable=True),
            sa.Column("cfop", sa.String(length=10), nullable=True),
            sa.Column("unidade", sa.String(length=16), nullable=True),
            sa.Column("quantidade", sa.Numeric(precision=15, scale=4), nullable=False, server_default="1.0000"),
            sa.Column("valor_unitario", sa.Numeric(precision=15, scale=4), nullable=False, server_default="0.0000"),
            sa.Column("valor_total", sa.Numeric(precision=15, scale=2), nullable=False, server_default="0.00"),
            sa.Column("fornecedor_nome", sa.String(length=200), nullable=True),
            sa.Column("numero_nf", sa.String(length=60), nullable=True),
            sa.Column("dt_emissao", sa.Date(), nullable=True),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["titulo_id"], ["titulos.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_titulo_itens_tenant_id", "titulo_itens", ["tenant_id"])
        op.create_index("ix_titulo_itens_titulo_id", "titulo_itens", ["titulo_id"])
        op.create_index("ix_titulo_itens_tenant_titulo", "titulo_itens", ["tenant_id", "titulo_id"])

    if not insp.has_table("idempotency_keys"):
        op.create_table(
            "idempotency_keys",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("idem_key", sa.String(length=128), nullable=False),
            sa.Column("method", sa.String(length=10), nullable=False),
            sa.Column("path", sa.String(length=255), nullable=False),
            sa.Column("request_hash", sa.String(length=64), nullable=False),
            sa.Column("status_code", sa.Integer(), nullable=False),
            sa.Column("response_body", sa.Text(), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "idem_key", "method", "path", name="uq_idempotency_tenant_key_route"),
        )
        op.create_index("ix_idempotency_keys_tenant_id", "idempotency_keys", ["tenant_id"])
        op.create_index("ix_idempotency_tenant_expires", "idempotency_keys", ["tenant_id", "expires_at"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("titulo_itens")
        _enable_strict_tenant_rls("idempotency_keys")


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if bind.dialect.name == "postgresql":
        if insp.has_table("idempotency_keys"):
            _disable_strict_tenant_rls("idempotency_keys")
        if insp.has_table("titulo_itens"):
            _disable_strict_tenant_rls("titulo_itens")

    if insp.has_table("idempotency_keys"):
        op.drop_index("ix_idempotency_tenant_expires", table_name="idempotency_keys")
        op.drop_index("ix_idempotency_keys_tenant_id", table_name="idempotency_keys")
        op.drop_table("idempotency_keys")
