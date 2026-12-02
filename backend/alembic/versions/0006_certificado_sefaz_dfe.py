"""add certificados_digitais and sefaz_documentos_dfe

Revision ID: 0006_certificado_sefaz_dfe
Revises: 0005_previsoes_campos
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_certificado_sefaz_dfe"
down_revision: Union[str, None] = "0005_previsoes_campos"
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

    if not insp.has_table("certificados_digitais"):
        op.create_table(
            "certificados_digitais",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("empresa_id", sa.String(length=36), nullable=True),
            sa.Column("cnpj", sa.String(length=20), nullable=False),
            sa.Column("razao_social", sa.String(length=200), nullable=False),
            sa.Column("emissor", sa.String(length=200), nullable=True),
            sa.Column("serial_number", sa.String(length=120), nullable=True),
            sa.Column("valido_de", sa.DateTime(timezone=True), nullable=False),
            sa.Column("valido_ate", sa.DateTime(timezone=True), nullable=False),
            sa.Column("uf_autor", sa.String(length=2), nullable=False, server_default="BA"),
            sa.Column("ambiente", sa.String(length=16), nullable=False, server_default="PRODUCAO"),
            sa.Column("pfx_criptografado", sa.Text(), nullable=False),
            sa.Column("senha_criptografada", sa.Text(), nullable=False),
            sa.Column("ult_nsu_nfe", sa.String(length=15), nullable=False, server_default="000000000000000"),
            sa.Column("max_nsu_nfe", sa.String(length=15), nullable=False, server_default="000000000000000"),
            sa.Column("ult_nsu_cte", sa.String(length=15), nullable=False, server_default="000000000000000"),
            sa.Column("max_nsu_cte", sa.String(length=15), nullable=False, server_default="000000000000000"),
            sa.Column("ultima_sync_nfe", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ultima_sync_cte", sa.DateTime(timezone=True), nullable=True),
            sa.Column("ultimo_status_nfe", sa.String(length=240), nullable=True),
            sa.Column("ultimo_status_cte", sa.String(length=240), nullable=True),
            sa.Column("ativo", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["empresa_id"], ["empresas.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_certificados_digitais_tenant_id", "certificados_digitais", ["tenant_id"])
        op.create_index("ix_certificados_digitais_empresa_id", "certificados_digitais", ["empresa_id"])
        op.create_index("ix_certificados_digitais_cnpj", "certificados_digitais", ["cnpj"])

    if not insp.has_table("sefaz_documentos_dfe"):
        op.create_table(
            "sefaz_documentos_dfe",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("tenant_id", sa.String(length=36), nullable=False),
            sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
            sa.Column("certificado_id", sa.String(length=36), nullable=False),
            sa.Column("tipo_doc", sa.String(length=12), nullable=False),
            sa.Column("schema_dfe", sa.String(length=60), nullable=False),
            sa.Column("nsu", sa.String(length=15), nullable=False),
            sa.Column("chave_acesso", sa.String(length=44), nullable=False),
            sa.Column("numero_doc", sa.String(length=30), nullable=True),
            sa.Column("cnpj_emitente", sa.String(length=20), nullable=True),
            sa.Column("nome_emitente", sa.String(length=200), nullable=True),
            sa.Column("data_emissao", sa.String(length=20), nullable=True),
            sa.Column("valor_total", sa.Numeric(precision=14, scale=2), nullable=False, server_default="0.00"),
            sa.Column("xml_completo", sa.Text(), nullable=False),
            sa.Column("manifestado", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("importado_erp", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["certificado_id"], ["certificados_digitais.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("tenant_id", "tipo_doc", "chave_acesso", name="uq_sefaz_dfe_tenant_tipo_chave"),
        )
        op.create_index("ix_sefaz_documentos_dfe_tenant_id", "sefaz_documentos_dfe", ["tenant_id"])
        op.create_index("ix_sefaz_documentos_dfe_certificado_id", "sefaz_documentos_dfe", ["certificado_id"])
        op.create_index("ix_sefaz_documentos_dfe_nsu", "sefaz_documentos_dfe", ["nsu"])
        op.create_index("ix_sefaz_documentos_dfe_chave_acesso", "sefaz_documentos_dfe", ["chave_acesso"])

    if bind.dialect.name == "postgresql":
        _enable_strict_tenant_rls("certificados_digitais")
        _enable_strict_tenant_rls("sefaz_documentos_dfe")


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)

    if bind.dialect.name == "postgresql":
        if insp.has_table("sefaz_documentos_dfe"):
            _disable_strict_tenant_rls("sefaz_documentos_dfe")
        if insp.has_table("certificados_digitais"):
            _disable_strict_tenant_rls("certificados_digitais")

    if insp.has_table("sefaz_documentos_dfe"):
        op.drop_table("sefaz_documentos_dfe")
    if insp.has_table("certificados_digitais"):
        op.drop_table("certificados_digitais")
