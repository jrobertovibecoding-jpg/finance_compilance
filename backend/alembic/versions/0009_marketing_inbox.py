"""add marketing_configs, marketing_solicitacoes and marketing_anexos

Revision ID: 0009_marketing_inbox
Revises: 0008_widen_titulo_pix_chave
Create Date: 2026-12-06
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0009_marketing_inbox"
down_revision: Union[str, None] = "0008_widen_titulo_pix_chave"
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

    if not insp.has_table("marketing_configs"):
        op.create_table(
            "marketing_configs",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("imap_host", sa.String(length=120), nullable=False, server_default="outlook.office365.com"),
            sa.Column("imap_port", sa.Integer(), nullable=False, server_default="993"),
            sa.Column("imap_user", sa.String(length=180), nullable=False, server_default=""),
            sa.Column("imap_password_enc", sa.Text(), nullable=True),
            sa.Column("imap_pasta", sa.String(length=120), nullable=False, server_default="INBOX"),
            sa.Column("coordenador_emails", sa.Text(), nullable=False, server_default=""),
            sa.Column("remetentes_marketing", sa.Text(), nullable=False, server_default=""),
            sa.Column(
                "palavras_aprovacao",
                sa.Text(),
                nullable=False,
                server_default="podemos seguir,aprovado,aprovada,autorizado,autorizada,de acordo,pode seguir,pode pagar,ok pode,liberado",
            ),
            sa.Column(
                "palavras_reprovacao",
                sa.Text(),
                nullable=False,
                server_default="reprovado,reprovada,nao aprovo,não aprovo,cancelar,cancelado,recusado,segurar",
            ),
            sa.Column("orcamento_mensal", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("ultima_sync", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ultimo_status", sa.String(length=240), nullable=True),
            sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", name="uq_marketing_config_tenant"),
        )
        op.create_index("ix_marketing_configs_tenant_id", "marketing_configs", ["tenant_id"])

    if not insp.has_table("marketing_solicitacoes"):
        op.create_table(
            "marketing_solicitacoes",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("thread_key", sa.String(length=160), nullable=False),
            sa.Column("message_id", sa.String(length=240), nullable=True),
            sa.Column("assunto", sa.String(length=300), nullable=False),
            sa.Column("remetente_nome", sa.String(length=180), nullable=True),
            sa.Column("remetente_email", sa.String(length=180), nullable=True),
            sa.Column("corpo_resumo", sa.Text(), nullable=True),
            sa.Column("data_email", sa.DateTime(timezone=True), nullable=True),
            sa.Column("fornecedor_sugerido", sa.String(length=200), nullable=True),
            sa.Column("valor_sugerido", sa.Numeric(14, 2), nullable=False, server_default="0.00"),
            sa.Column("dt_vencimento_sugerida", sa.String(length=20), nullable=True),
            sa.Column("codigo_barras_sugerido", sa.String(length=120), nullable=True),
            sa.Column("pix_sugerido", sa.Text(), nullable=True),
            sa.Column("filial_sugerida", sa.String(length=80), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="AGUARDANDO_APROVACAO"),
            sa.Column("aprovador_nome", sa.String(length=180), nullable=True),
            sa.Column("aprovador_email", sa.String(length=180), nullable=True),
            sa.Column("data_aprovacao", sa.DateTime(timezone=True), nullable=True),
            sa.Column("texto_aprovacao", sa.Text(), nullable=True),
            sa.Column("titulo_id", sa.String(length=36), nullable=True),
            sa.Column("qtd_anexos", sa.Integer(), nullable=False, server_default="0"),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["titulo_id"], ["titulos.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "thread_key", name="uq_marketing_solicitacao_tenant_thread"),
        )
        op.create_index("ix_marketing_solicitacoes_tenant_id", "marketing_solicitacoes", ["tenant_id"])
        op.create_index("ix_marketing_solicitacoes_thread_key", "marketing_solicitacoes", ["thread_key"])
        op.create_index("ix_marketing_solicitacoes_status", "marketing_solicitacoes", ["status"])

    if not insp.has_table("marketing_anexos"):
        op.create_table(
            "marketing_anexos",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("solicitacao_id", sa.String(length=36), nullable=False),
            sa.Column("nome_arquivo", sa.String(length=240), nullable=False),
            sa.Column("content_type", sa.String(length=120), nullable=False, server_default="application/octet-stream"),
            sa.Column("tamanho_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("conteudo_b64", sa.Text(), nullable=False),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["solicitacao_id"], ["marketing_solicitacoes.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_marketing_anexos_tenant_id", "marketing_anexos", ["tenant_id"])
        op.create_index("ix_marketing_anexos_solicitacao_id", "marketing_anexos", ["solicitacao_id"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("marketing_configs")
        _enable_strict_tenant_rls("marketing_solicitacoes")
        _enable_strict_tenant_rls("marketing_anexos")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _disable_strict_tenant_rls("marketing_anexos")
        _disable_strict_tenant_rls("marketing_solicitacoes")
        _disable_strict_tenant_rls("marketing_configs")
    op.drop_table("marketing_anexos")
    op.drop_table("marketing_solicitacoes")
    op.drop_table("marketing_configs")
