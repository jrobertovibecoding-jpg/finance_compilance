"""Central de Integrações Externas (Pagar.me API v5, Getnet, etc.) + RLS.

Revision ID: 0025_integracoes_externas
Revises: 0024_onda3_soft_delete_titulos
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa

revision = "0025_integracoes_externas"
down_revision = "0024_onda3_soft_delete_titulos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "integracoes_externas_config" not in insp.get_table_names():
        op.create_table(
            "integracoes_externas_config",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("provedor", sa.String(length=40), nullable=False),
            sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("ambiente", sa.String(length=20), nullable=False, server_default="PRODUCAO"),
            sa.Column("api_key_enc", sa.Text(), nullable=True),
            sa.Column("client_id", sa.String(length=160), nullable=True),
            sa.Column("client_secret_enc", sa.Text(), nullable=True),
            sa.Column("seller_id", sa.String(length=120), nullable=True),
            sa.Column("centro_custo_id", sa.String(length=36), nullable=True),
            sa.Column("ultimo_sync_em", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ultimo_status", sa.String(length=30), nullable=False, server_default="DESCONECTADO"),
            sa.Column("ultimo_erro", sa.String(length=500), nullable=True),
            sa.Column("qtd_ultimo_sync", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_ultimo_sync", sa.Numeric(15, 2), nullable=False, server_default="0.00"),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["centro_custo_id"], ["centros_custo.id"], ondelete="SET NULL"),
            sa.UniqueConstraint("tenant_id", "provedor", name="uq_integracao_externa_tenant_provedor"),
        )
        op.create_index("ix_integracoes_externas_tenant", "integracoes_externas_config", ["tenant_id"])

    if bind.dialect.name == "postgresql":
        op.execute("ALTER TABLE integracoes_externas_config ENABLE ROW LEVEL SECURITY")
        op.execute("DROP POLICY IF EXISTS rls_integracoes_externas_config ON integracoes_externas_config")
        op.execute(
            """
            CREATE POLICY rls_integracoes_externas_config ON integracoes_externas_config
            FOR ALL TO PUBLIC
            USING (
                current_setting('app.current_tenant_id', true) IS NULL
                OR current_setting('app.current_tenant_id', true) = ''
                OR tenant_id = current_setting('app.current_tenant_id', true)
            )
            WITH CHECK (
                current_setting('app.current_tenant_id', true) IS NULL
                OR current_setting('app.current_tenant_id', true) = ''
                OR tenant_id = current_setting('app.current_tenant_id', true)
            )
            """
        )


def downgrade() -> None:
    op.drop_table("integracoes_externas_config")
