from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, utc_now


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tenants"

    nome_fantasia: Mapped[str] = mapped_column(String(180), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    documento: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    plano: Mapped[str] = mapped_column(String(40), default="PRO", nullable=False)
    status_assinatura: Mapped[str] = mapped_column(String(30), default="ACTIVE", nullable=False)
    trial_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    asaas_subscription_id: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    is_bpo_partner: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    parent_bpo_tenant_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True
    )
    config_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    empresas: Mapped[list["Empresa"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")


class Empresa(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "empresas"

    razao_social: Mapped[str] = mapped_column(String(200), nullable=False)
    nome_fantasia: Mapped[str] = mapped_column(String(180), nullable=False)
    cnpj: Mapped[str] = mapped_column(String(20), nullable=False)
    regime_tributario: Mapped[str] = mapped_column(String(40), default="LUCRO_PRESUMIDO", nullable=False)
    inscricao_municipal: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    cidade: Mapped[str] = mapped_column(String(100), default="SALVADOR", nullable=False)
    uf: Mapped[str] = mapped_column(String(2), default="BA", nullable=False)
    cep: Mapped[str] = mapped_column(String(10), default="40000000", nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    tenant: Mapped["Tenant"] = relationship(back_populates="empresas")
    centros_custo: Mapped[list["CentroCusto"]] = relationship(back_populates="empresa", cascade="all, delete-orphan")
    contas_bancarias: Mapped[list["ContaBancaria"]] = relationship(back_populates="empresa", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("tenant_id", "cnpj", name="uq_empresa_tenant_cnpj"),
        Index("ix_empresas_tenant_ativo", "tenant_id", "ativo"),
    )


class CentroCusto(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "centros_custo"

    empresa_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    codigo: Mapped[str] = mapped_column(String(30), nullable=False)
    nome: Mapped[str] = mapped_column(String(150), nullable=False)
    tipo_unidade: Mapped[str] = mapped_column(String(40), default="LOJA_SHOPPING", nullable=False)
    bloco: Mapped[str] = mapped_column(String(40), default="LOJAS_CANAIS", nullable=False)
    orcamento_mensal: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    responsavel: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    empresa: Mapped["Empresa"] = relationship(back_populates="centros_custo")

    __table_args__ = (
        UniqueConstraint("tenant_id", "empresa_id", "codigo", name="uq_ccusto_tenant_emp_cod"),
    )


class Usuario(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "usuarios"

    nome: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(180), unique=True, nullable=False, index=True)
    senha_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ultimo_login: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    roles: Mapped[list["UsuarioTenantRole"]] = relationship(back_populates="usuario", cascade="all, delete-orphan")


class UsuarioTenantRole(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "usuario_tenant_roles"

    usuario_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(40), default="FINANCEIRO", nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    usuario: Mapped["Usuario"] = relationship(back_populates="roles")

    __table_args__ = (
        UniqueConstraint("usuario_id", "tenant_id", name="uq_usuario_tenant_role"),
    )


class RefreshToken(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "refresh_tokens"

    usuario_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tenant_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    family_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_token_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ip_origem: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class PlanoConta(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "plano_contas"

    codigo: Mapped[str] = mapped_column(String(30), nullable=False)
    nome: Mapped[str] = mapped_column(String(180), nullable=False)
    macro_grupo: Mapped[str] = mapped_column(String(100), nullable=False)
    tipo: Mapped[str] = mapped_column(String(20), default="DESPESA", nullable=False)
    dre_grupo: Mapped[str] = mapped_column(String(60), default="DESPESAS_OPERACIONAIS", nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "codigo", name="uq_planoconta_tenant_cod"),
    )


class ContaBancaria(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "contas_bancarias"

    empresa_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    banco_codigo: Mapped[str] = mapped_column(String(10), default="341", nullable=False)
    banco_nome: Mapped[str] = mapped_column(String(80), default="Banco Itaú", nullable=False)
    agencia: Mapped[str] = mapped_column(String(10), nullable=False)
    conta: Mapped[str] = mapped_column(String(20), nullable=False)
    dac: Mapped[str] = mapped_column(String(2), default="0", nullable=False)
    convenio_sispag: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    chave_pix_padrao: Mapped[Optional[str]] = mapped_column(String(140), nullable=True)
    saldo_inicial: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    empresa: Mapped["Empresa"] = relationship(back_populates="contas_bancarias")


class Fornecedor(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "fornecedores"

    razao_social: Mapped[str] = mapped_column(String(200), nullable=False)
    nome_fantasia: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    cnpj_cpf: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    tipo: Mapped[str] = mapped_column(String(30), default="FORNECEDOR", nullable=False)
    regime_tributario: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    optante_simples: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    categoria_padrao: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    forma_pgto_padrao: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    pix_chave: Mapped[Optional[str]] = mapped_column(String(140), nullable=True)
    dados_banco: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cod_operacao: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    cnae: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    item_lc116: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "cnpj_cpf", name="uq_fornecedor_tenant_doc"),
        Index("ix_fornecedores_tenant_razao", "tenant_id", "razao_social"),
    )


class Titulo(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "titulos"

    empresa_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fornecedor_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("fornecedores.id", ondelete="SET NULL"), nullable=True, index=True
    )
    centro_custo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("centros_custo.id", ondelete="SET NULL"), nullable=True, index=True
    )
    plano_conta_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("plano_contas.id", ondelete="SET NULL"), nullable=True
    )
    conta_bancaria_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("contas_bancarias.id", ondelete="SET NULL"), nullable=True
    )
    tipo_movimento: Mapped[str] = mapped_column(String(16), default="PAGAR", nullable=False)
    tipo_documento: Mapped[str] = mapped_column(String(30), default="NFSE", nullable=False)
    numero_tx: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    numero_documento: Mapped[str] = mapped_column(String(60), nullable=False)
    favorecido_nome: Mapped[str] = mapped_column(String(200), nullable=False)
    favorecido_doc: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    dt_emissao: Mapped[date] = mapped_column(Date, nullable=False)
    dt_vencimento: Mapped[date] = mapped_column(Date, nullable=False)
    dt_competencia: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    dt_pagamento: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    valor_bruto: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    valor_liquido: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    valor_pago: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    juros_multa: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    desconto: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="PENDENTE", nullable=False)
    forma_pgto: Mapped[str] = mapped_column(String(30), default="PIX", nullable=False)
    cod_barras: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    pix_chave: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    cod_operacao: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    cnae: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    item_lc116: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    descricao: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    observacao: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    solicitante: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    conciliado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    exportado_microvix_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    impostos: Mapped[list["TituloImposto"]] = relationship(back_populates="titulo", cascade="all, delete-orphan")
    itens: Mapped[list["TituloItem"]] = relationship(back_populates="titulo", cascade="all, delete-orphan")
    rateios: Mapped[list["TituloRateio"]] = relationship(back_populates="titulo", cascade="all, delete-orphan")
    aprovacoes: Mapped[list["TituloAprovacao"]] = relationship(back_populates="titulo", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_titulos_tenant_venc_status", "tenant_id", "dt_vencimento", "status"),
        Index("ix_titulos_tenant_empresa", "tenant_id", "empresa_id"),
    )


class TituloImposto(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "titulo_impostos"

    titulo_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tipo: Mapped[str] = mapped_column(String(20), nullable=False)  # ISS, IRRF, PIS, COFINS, CSLL, INSS, IBS, CBS
    aliquota: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.0000"), nullable=False)
    valor: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    dt_vencimento: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDENTE", nullable=False)
    codigo_receita: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    titulo: Mapped["Titulo"] = relationship(back_populates="impostos")


class TituloItem(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "titulo_itens"

    titulo_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    numero_item: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    codigo_produto: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    descricao: Mapped[str] = mapped_column(String(300), nullable=False)
    ncm: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    cfop: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    unidade: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    quantidade: Mapped[Decimal] = mapped_column(Numeric(15, 4), default=Decimal("1.0000"), nullable=False)
    valor_unitario: Mapped[Decimal] = mapped_column(Numeric(15, 4), default=Decimal("0.0000"), nullable=False)
    valor_total: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    fornecedor_nome: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    numero_nf: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    dt_emissao: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    titulo: Mapped["Titulo"] = relationship(back_populates="itens")

    __table_args__ = (
        Index("ix_titulo_itens_tenant_titulo", "tenant_id", "titulo_id"),
    )


class TituloRateio(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "titulo_rateios"

    titulo_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    centro_custo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("centros_custo.id", ondelete="SET NULL"), nullable=True
    )
    plano_conta_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("plano_contas.id", ondelete="SET NULL"), nullable=True
    )
    rubrica: Mapped[str] = mapped_column(String(60), nullable=False)
    valor: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    percentual: Mapped[Decimal] = mapped_column(Numeric(7, 4), nullable=False)
    observacao: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    titulo: Mapped["Titulo"] = relationship(back_populates="rateios")


class TituloAprovacao(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "titulo_aprovacoes"

    titulo_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    aprovador_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("usuarios.id", ondelete="RESTRICT"), nullable=False
    )
    decisao: Mapped[str] = mapped_column(String(20), nullable=False)  # APROVADO | REPROVADO
    canal: Mapped[str] = mapped_column(String(20), default="WEB", nullable=False)  # WEB | WHATSAPP
    justificativa: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decidido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    titulo: Mapped["Titulo"] = relationship(back_populates="aprovacoes")


class DespesaRecorrente(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "despesas_recorrentes"

    empresa_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fornecedor_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("fornecedores.id", ondelete="SET NULL"), nullable=True
    )
    centro_custo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("centros_custo.id", ondelete="SET NULL"), nullable=True
    )
    plano_conta_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("plano_contas.id", ondelete="SET NULL"), nullable=True
    )
    nome: Mapped[str] = mapped_column(String(180), nullable=False)
    tipo_valor: Mapped[str] = mapped_column(String(20), default="FIXO", nullable=False)
    valor_estimado: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    periodicidade: Mapped[str] = mapped_column(String(20), default="MENSAL", nullable=False)
    dia_vencimento: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    indice_reajuste: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    lote_recorrencia: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    favorecido_nome: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    favorecido_cnpj: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    mes_ref: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    data_vencimento: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    ccusto_nome: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    obs: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="PREVISAO", nullable=False)
    titulo_efetivado_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Adiantamento(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "adiantamentos"

    empresa_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    centro_custo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("centros_custo.id", ondelete="SET NULL"), nullable=True
    )
    solicitante: Mapped[str] = mapped_column(String(150), nullable=False)
    data_liberacao: Mapped[date] = mapped_column(Date, nullable=False)
    valor_concedido: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    forma: Mapped[str] = mapped_column(String(30), default="PIX", nullable=False)
    motivo: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="ABERTO", nullable=False)
    data_fechamento: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    comprovantes: Mapped[list["AdiantamentoComprovante"]] = relationship(
        back_populates="adiantamento", cascade="all, delete-orphan"
    )


class AdiantamentoComprovante(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "adiantamento_comprovantes"

    adiantamento_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("adiantamentos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    data_gasto: Mapped[date] = mapped_column(Date, nullable=False)
    tipo_doc: Mapped[str] = mapped_column(String(40), nullable=False)
    descricao: Mapped[str] = mapped_column(String(255), nullable=False)
    valor: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)

    adiantamento: Mapped["Adiantamento"] = relationship(back_populates="comprovantes")


class ExtratoBancario(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "extratos_bancarios"

    conta_bancaria_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("contas_bancarias.id", ondelete="CASCADE"), nullable=False, index=True
    )
    origem: Mapped[str] = mapped_column(String(30), default="OFX", nullable=False)
    arquivo_nome: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    periodo_inicio: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    periodo_fim: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    transacoes: Mapped[list["ExtratoTransacao"]] = relationship(
        back_populates="extrato", cascade="all, delete-orphan"
    )


class ExtratoTransacao(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "extrato_transacoes"

    extrato_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extratos_bancarios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conta_bancaria_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("contas_bancarias.id", ondelete="CASCADE"), nullable=False, index=True
    )
    fitid: Mapped[str] = mapped_column(String(120), nullable=False)
    data_movimento: Mapped[date] = mapped_column(Date, nullable=False)
    tipo: Mapped[str] = mapped_column(String(16), nullable=False)  # DEBIT | CREDIT
    valor: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    memo: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    conciliado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    extrato: Mapped["ExtratoBancario"] = relationship(back_populates="transacoes")

    __table_args__ = (
        UniqueConstraint("conta_bancaria_id", "fitid", name="uq_extrato_conta_fitid"),
    )


class ConciliacaoItem(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "conciliacao_itens"

    extrato_transacao_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extrato_transacoes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    titulo_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="CASCADE"), nullable=False, index=True
    )
    valor_alocado: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    juros_alocado: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    desconto_alocado: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    metodo: Mapped[str] = mapped_column(String(30), default="MANUAL", nullable=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class DocumentoAnexo(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "documentos_anexos"

    empresa_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="SET NULL"), nullable=True
    )
    entidade_tipo: Mapped[str] = mapped_column(String(40), nullable=False)  # TITULO | ADIANTAMENTO | EXTRATO
    entidade_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)
    nome_original: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    tamanho_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(36), nullable=False)


class AuditLog(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "audit_logs"

    usuario_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    usuario_email: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    acao: Mapped[str] = mapped_column(String(60), nullable=False)
    entidade: Mapped[str] = mapped_column(String(60), nullable=False)
    entidade_id: Mapped[str] = mapped_column(String(64), nullable=False)
    dados_antes: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    dados_depois: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    ip_origem: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        Index("ix_audit_logs_tenant_criado", "tenant_id", "criado_em"),
    )


class IdempotencyRecord(UUIDPrimaryKeyMixin, TenantMixin, Base):
    __tablename__ = "idempotency_keys"

    idem_key: Mapped[str] = mapped_column(String(128), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[str] = mapped_column(Text, nullable=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "idem_key", "method", "path", name="uq_idempotency_tenant_key_route"),
        Index("ix_idempotency_tenant_expires", "tenant_id", "expires_at"),
    )


class CertificadoDigital(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "certificados_digitais"

    empresa_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="SET NULL"), nullable=True, index=True
    )
    cnpj: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    razao_social: Mapped[str] = mapped_column(String(200), nullable=False)
    emissor: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    serial_number: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    valido_de: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valido_ate: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    uf_autor: Mapped[str] = mapped_column(String(2), default="BA", nullable=False)
    ambiente: Mapped[str] = mapped_column(String(16), default="PRODUCAO", nullable=False)
    pfx_criptografado: Mapped[str] = mapped_column(Text, nullable=False)
    senha_criptografada: Mapped[str] = mapped_column(Text, nullable=False)
    ult_nsu_nfe: Mapped[str] = mapped_column(String(15), default="000000000000000", nullable=False)
    max_nsu_nfe: Mapped[str] = mapped_column(String(15), default="000000000000000", nullable=False)
    ult_nsu_cte: Mapped[str] = mapped_column(String(15), default="000000000000000", nullable=False)
    max_nsu_cte: Mapped[str] = mapped_column(String(15), default="000000000000000", nullable=False)
    ult_nsu_nfse: Mapped[str] = mapped_column(String(20), default="0", nullable=False)
    max_nsu_nfse: Mapped[str] = mapped_column(String(20), default="0", nullable=False)
    ultima_sync_nfe: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultima_sync_cte: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultima_sync_nfse: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_status_nfe: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    ultimo_status_cte: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    ultimo_status_nfse: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SefazDocumentoDFe(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "sefaz_documentos_dfe"

    certificado_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("certificados_digitais.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tipo_doc: Mapped[str] = mapped_column(String(12), nullable=False)
    schema_dfe: Mapped[str] = mapped_column(String(60), nullable=False)
    nsu: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    chave_acesso: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    numero_doc: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    cnpj_emitente: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    nome_emitente: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    data_emissao: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    valor_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    xml_completo: Mapped[str] = mapped_column(Text, nullable=False)
    manifestado: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    importado_erp: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "tipo_doc", "chave_acesso", name="uq_sefaz_dfe_tenant_tipo_chave"),
    )


class MarketingConfig(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "marketing_configs"

    imap_host: Mapped[str] = mapped_column(String(120), default="outlook.office365.com", nullable=False)
    imap_port: Mapped[int] = mapped_column(Integer, default=993, nullable=False)
    imap_user: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    imap_password_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    imap_pasta: Mapped[str] = mapped_column(String(120), default="INBOX", nullable=False)
    coordenador_emails: Mapped[str] = mapped_column(Text, default="", nullable=False)
    remetentes_marketing: Mapped[str] = mapped_column(Text, default="", nullable=False)
    palavras_aprovacao: Mapped[str] = mapped_column(
        Text,
        default="podemos seguir,aprovado,aprovada,autorizado,autorizada,de acordo,pode seguir,pode pagar,ok pode,liberado",
        nullable=False,
    )
    palavras_reprovacao: Mapped[str] = mapped_column(
        Text,
        default="reprovado,reprovada,nao aprovo,não aprovo,cancelar,cancelado,recusado,segurar",
        nullable=False,
    )
    orcamento_mensal: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    ultima_sync: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_status: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_marketing_config_tenant"),
    )


class MarketingSolicitacao(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "marketing_solicitacoes"

    thread_key: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    message_id: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    assunto: Mapped[str] = mapped_column(String(300), nullable=False)
    remetente_nome: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    remetente_email: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    corpo_resumo: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data_email: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    fornecedor_sugerido: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    valor_sugerido: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    dt_vencimento_sugerida: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    codigo_barras_sugerido: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    pix_sugerido: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    filial_sugerida: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)

    status: Mapped[str] = mapped_column(String(32), default="AGUARDANDO_APROVACAO", nullable=False, index=True)
    aprovador_nome: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    aprovador_email: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    data_aprovacao: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    texto_aprovacao: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    titulo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="SET NULL"), nullable=True
    )
    qtd_anexos: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    anexos = relationship("MarketingAnexo", back_populates="solicitacao", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("tenant_id", "thread_key", name="uq_marketing_solicitacao_tenant_thread"),
    )


class MarketingAnexo(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "marketing_anexos"

    solicitacao_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("marketing_solicitacoes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    nome_arquivo: Mapped[str] = mapped_column(String(240), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), default="application/octet-stream", nullable=False)
    tamanho_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conteudo_b64: Mapped[str] = mapped_column(Text, nullable=False)

    solicitacao = relationship("MarketingSolicitacao", back_populates="anexos")


class GnreGuia(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "gnre_guias"

    chave_nfe: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    numero_nf: Mapped[str] = mapped_column(String(30), nullable=False)
    serie_nf: Mapped[str] = mapped_column(String(10), default="1", nullable=False)
    data_emissao_nf: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    uf_favorecida: Mapped[str] = mapped_column(String(2), nullable=False, index=True)
    tipo_guia: Mapped[str] = mapped_column(String(20), default="GNRE", nullable=False)
    codigo_receita: Mapped[str] = mapped_column(String(20), default="100102", nullable=False)

    emit_cnpj: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    emit_razao: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    emit_endereco: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    emit_municipio: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    emit_uf: Mapped[Optional[str]] = mapped_column(String(2), nullable=True)
    emit_cep: Mapped[Optional[str]] = mapped_column(String(12), nullable=True)

    dest_nome: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    dest_doc: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    dest_tipo_doc: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
    dest_municipio: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    dest_ibge: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)

    valor_difal: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    valor_fcp: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    valor_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    dt_vencimento: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    dt_pagamento: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    status: Mapped[str] = mapped_column(String(32), default="PENDENTE_EMISSAO", nullable=False, index=True)
    ambiente: Mapped[str] = mapped_column(String(16), default="PRODUCAO", nullable=False)
    recibo_lote: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    numero_controle: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    codigo_barras: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    linha_digitavel: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    mensagem_sefaz: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pdf_b64: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    html_espelho: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    xml_nfe: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    titulo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "chave_nfe", "codigo_receita", name="uq_gnre_guia_tenant_chave_receita"),
    )


class GnreMicrovixConfig(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "gnre_microvix_configs"

    microvix_user: Mapped[str] = mapped_column(String(120), default="linx_b2c", nullable=False)
    microvix_password_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    microvix_chave: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    microvix_cnpj: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    ultima_sync: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_status: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_gnre_microvix_config_tenant"),
    )


class FaccaoRemessa(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "faccao_remessas"

    titulo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="SET NULL"), nullable=True, index=True
    )
    numero_nf: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    serie: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    chave_acesso: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    data_emissao: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    cfop_principal: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    origem: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    modelo: Mapped[str] = mapped_column(String(200), default="", nullable=False, index=True)
    faccionista_nome: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    qtd_pecas: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    vlr_mao_obra_peca: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    valor_nf_mp: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    custo_esperado_peca: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    extras_cmv_peca: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    preco_venda_peca: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    status_auditoria: Mapped[str] = mapped_column(String(20), default="CONFORME", nullable=False)
    qtd_criticos: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    qtd_atencoes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    inf_cpl: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    observacoes_romaneio: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    itens_faltantes_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    auditoria_resumo_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    itens: Mapped[list["FaccaoRemessaItem"]] = relationship(
        back_populates="remessa", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "numero_nf", name="uq_faccao_remessa_tenant_nf"),
    )


class FaccaoRemessaItem(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "faccao_remessa_itens"

    remessa_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("faccao_remessas.id", ondelete="CASCADE"), nullable=False, index=True
    )
    numero_item: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    codigo_produto: Mapped[Optional[str]] = mapped_column(String(60), nullable=True, index=True)
    descricao: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    ncm: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    cfop: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    unidade: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    categoria: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)
    quantidade: Mapped[Decimal] = mapped_column(Numeric(15, 4), default=Decimal("0.0000"), nullable=False)
    consumo_por_peca: Mapped[Decimal] = mapped_column(Numeric(15, 4), default=Decimal("0.0000"), nullable=False)
    valor_unitario: Mapped[Decimal] = mapped_column(Numeric(15, 4), default=Decimal("0.0000"), nullable=False)
    valor_total: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    romaneio_status: Mapped[str] = mapped_column(String(30), default="OK", nullable=False)
    romaneio_codigo: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    romaneio_qtd: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4), nullable=True)
    severidade: Mapped[str] = mapped_column(String(20), default="OK", nullable=False)

    remessa: Mapped["FaccaoRemessa"] = relationship(back_populates="itens")

    __table_args__ = (
        Index("ix_faccao_rem_itens_tenant_cod", "tenant_id", "codigo_produto"),
    )


class FaccaoModeloCatalogo(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "faccao_modelos_catalogo"

    modelo_chave: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    modelo_nome: Mapped[str] = mapped_column(String(200), nullable=False)
    referencia_acabado: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    colecao: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    extras_cmv_peca: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
    cmv_planejado_peca: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    preco_venda: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2), nullable=True)
    meta_markup: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("3.50"), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "modelo_chave", name="uq_faccao_modelo_tenant_chave"),
    )


class FaccaoInsumoDePara(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "faccao_insumo_depara"

    codigo_microvix: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    descricao_microvix: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    codigo_fornecedor: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    termo_busca_compra: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    fator_conversao: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("1.0000"), nullable=False)
    observacao: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "codigo_microvix", name="uq_faccao_depara_tenant_cod"),
    )


class VndaConfig(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "vnda_configs"

    api_url: Mapped[str] = mapped_column(String(240), default="https://api.vnda.com.br", nullable=False)
    shop_host: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    api_token_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    mensalidade_contratada: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("299.00"), nullable=False)
    aliquota_comissao_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("1.0000"), nullable=False)
    base_calculo_frete: Mapped[str] = mapped_column(String(30), default="AUTO", nullable=False)
    tolerancia_reais: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("1.00"), nullable=False)
    ultima_sync: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_status: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_vnda_config_tenant"),
    )


class VndaAuditoria(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "vnda_auditorias"

    numero_nfse: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    chave_nfse: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    competencia: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    dt_emissao: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    periodo_inicio: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    periodo_fim: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    prestador_cnpj: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    prestador_nome: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    tomador_cnpj: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    mensalidade_nf: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    aliquota_nf_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("1.0000"), nullable=False)
    comissao_nf: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    valor_nfse: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    valor_liquido_nfse: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"), nullable=False)
    valor_boleto: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    dt_vencimento_boleto: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    linha_digitavel: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    valor_esperado_api: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    diferenca_nf_boleto: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    diferenca_nf_api: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2), nullable=True)
    status_auditoria: Mapped[str] = mapped_column(String(30), default="PENDENTE", nullable=False, index=True)
    consultou_api: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    descricao_servico: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    detalhes_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    titulo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "numero_nfse", name="uq_vnda_auditoria_tenant_nf"),
    )


class DreReceitaMensal(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "dre_receitas_mensais"

    competencia: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY-MM
    canal_loja: Mapped[str] = mapped_column(String(120), nullable=False)
    origem: Mapped[str] = mapped_column(String(30), default="MANUAL", nullable=False)
    receita_bruta: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    deducoes_devolucoes: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    taxas_adquirente: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    observacao: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "competencia", "canal_loja", name="uq_dre_receita_tenant_comp_canal"),
    )


class OrcamentoMeta(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "orcamento_metas"

    ano: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    gestor_area: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    grupo_codigo: Mapped[str] = mapped_column(String(20), nullable=False)
    grupo_nome: Mapped[str] = mapped_column(String(160), nullable=False)
    subcategoria_codigo: Mapped[str] = mapped_column(String(20), default="", nullable=False)
    tipo_despesa: Mapped[str] = mapped_column(String(20), default="FIXA", nullable=False)  # FIXA | VARIAVEL
    orcamento_mensal: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    observacao: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "ano", "gestor_area", "grupo_codigo", "subcategoria_codigo",
            name="uq_orcamento_meta_tenant_ano_grp_sub",
        ),
    )


class BackgroundJob(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    __tablename__ = "background_jobs"

    tipo_job: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False, index=True)
    progresso_pct: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    etapa_atual: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    criado_por_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    payload_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    resultado_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    erro_msg: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    iniciado_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finalizado_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_background_jobs_tenant_status", "tenant_id", "status", "criado_em"),
    )


class PeriodoContabil(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Trava de fechamento contábil mensal (impede alterações retroativas em meses fechados)."""

    __tablename__ = "periodos_contabeis"

    ano: Mapped[int] = mapped_column(Integer, nullable=False)
    mes: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ABERTO", nullable=False)  # ABERTO | FECHADO
    fechado_por_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    fechado_por_email: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    fechado_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    observacao: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    __table_args__ = (
        UniqueConstraint("tenant_id", "ano", "mes", name="uq_periodo_contabil_tenant_ano_mes"),
        Index("ix_periodos_contabeis_tenant_status", "tenant_id", "status"),
    )


class AlcadaRegra(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Matriz de alçadas dinâmica por Centro de Custo e faixa de valor."""

    __tablename__ = "alcada_regras"

    centro_custo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("centros_custo.id", ondelete="SET NULL"), nullable=True, index=True
    )
    valor_min: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)
    valor_max: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2), nullable=True)
    role_aprovador: Mapped[str] = mapped_column(String(30), default="DIRETOR_APROVADOR", nullable=False)
    descricao: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        Index("ix_alcada_regras_tenant_cc_ativo", "tenant_id", "centro_custo_id", "ativo"),
    )


class PedidoCompra(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Pedido de Compra (PO) com aprovação por alçada dinâmica e 3-Way Match para Contas a Pagar."""

    __tablename__ = "pedidos_compra"

    numero_po: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    empresa_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("empresas.id", ondelete="SET NULL"), nullable=True
    )
    centro_custo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("centros_custo.id", ondelete="SET NULL"), nullable=True, index=True
    )
    fornecedor_nome: Mapped[str] = mapped_column(String(200), nullable=False)
    fornecedor_doc: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    descricao: Mapped[str] = mapped_column(Text, nullable=False)
    valor_previsto: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    dt_prevista_entrega: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="AGUARDANDO_APROVACAO", nullable=False, index=True)
    role_aprovador_exigido: Mapped[str] = mapped_column(String(30), default="DIRETOR_APROVADOR", nullable=False)
    solicitante_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    solicitante_email: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    aprovado_por_email: Mapped[Optional[str]] = mapped_column(String(180), nullable=True)
    aprovado_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    titulo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("titulos.id", ondelete="SET NULL"), nullable=True
    )
    observacao: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_pedidos_compra_tenant_status", "tenant_id", "status"),
    )


TENANT_SCOPED_TABLES = [
    "empresas",
    "centros_custo",
    "usuario_tenant_roles",
    "refresh_tokens",
    "plano_contas",
    "contas_bancarias",
    "fornecedores",
    "titulos",
    "titulo_impostos",
    "titulo_itens",
    "titulo_rateios",
    "titulo_aprovacoes",
    "despesas_recorrentes",
    "adiantamentos",
    "adiantamento_comprovantes",
    "extratos_bancarios",
    "extrato_transacoes",
    "conciliacao_itens",
    "documentos_anexos",
    "audit_logs",
    "idempotency_keys",
    "certificados_digitais",
    "sefaz_documentos_dfe",
    "marketing_configs",
    "marketing_solicitacoes",
    "marketing_anexos",
    "gnre_guias",
    "gnre_microvix_configs",
    "faccao_remessas",
    "faccao_remessa_itens",
    "faccao_modelos_catalogo",
    "faccao_insumo_depara",
    "vnda_configs",
    "vnda_auditorias",
    "dre_receitas_mensais",
    "orcamento_metas",
    "background_jobs",
    "periodos_contabeis",
    "alcada_regras",
    "pedidos_compra",
]


class IntegracaoExternaConfig(UUIDPrimaryKeyMixin, TenantMixin, TimestampMixin, Base):
    """Configuração segura de conectores externos por tenant (Pagar.me API v5, Getnet, etc.)."""

    __tablename__ = "integracoes_externas_config"

    provedor: Mapped[str] = mapped_column(String(40), nullable=False)  # PAGARME | GETNET
    ativo: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ambiente: Mapped[str] = mapped_column(String(20), default="PRODUCAO", nullable=False)
    api_key_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    client_id: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    client_secret_enc: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    seller_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    centro_custo_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("centros_custo.id", ondelete="SET NULL"), nullable=True
    )
    ultimo_sync_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ultimo_status: Mapped[str] = mapped_column(String(30), default="DESCONECTADO", nullable=False)
    ultimo_erro: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    qtd_ultimo_sync: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_ultimo_sync: Mapped[Decimal] = mapped_column(Numeric(15, 2), default=Decimal("0.00"), nullable=False)

    __table_args__ = (
        UniqueConstraint("tenant_id", "provedor", name="uq_integracao_externa_tenant_provedor"),
        Index("ix_integracoes_externas_tenant", "tenant_id"),
    )
