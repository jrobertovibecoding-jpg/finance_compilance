from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
from itertools import combinations
import io
import os
from pathlib import Path
import re
from typing import Any, List, Optional, Union
import unicodedata
import uuid

import ofxparse
import requests
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ...core import config
from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...core.cnab240_multibanco import (
    BANCOS_CNAB240,
    classificar_titulos_cnab,
    gerar_cnab240_multibanco,
    obter_perfil_banco,
    parse_dados_conta_bancaria,
    parse_pdf_consulta_pagamentos_itau,
)
from ...core.colaboradores_filial import resolver_filial_colaborador
from ...core.domingos_feriados_parser import (
    calcular_regra_domingo_feriado,
    mesclar_fontes_domingos_feriados,
    normalizar_equipe_filial,
    parse_pdf_registros_ponto,
    parse_texto_email_domingos_feriados,
)
from ...core.folha_dp_parser import parse_pacote_folha_dp, parse_relatorio_movimentos_dp_pdf
from ...core.itau_sispag import filtrar_titulos_cnab_validos, gerar_cnab240_sispag_itau
from ...core.mtlog_parser import CAT_LOJAS_PADRAO, parse_pacote_mtlog
from ...core.security import gerar_hash_senha, verificar_senha
from ...core.validators import limpar_documento, validar_documento
from ...db.models import (
    Adiantamento,
    AdiantamentoComprovante,
    CentroCusto,
    ConciliacaoItem,
    ContaBancaria,
    DespesaRecorrente,
    DocumentoAnexo,
    Empresa,
    ExtratoBancario,
    ExtratoTransacao,
    Fornecedor,
    PlanoConta,
    Titulo,
    TituloImposto,
    TituloItem,
    TituloRateio,
)
from ...db.session import get_db
from .auth_workspaces import LoginV2Request, login_v2
from .deps import extrair_ip, garantir_seed_plano_contas_padrao, registrar_audit_v2, slugify, to_dec

router = APIRouter(tags=["JR FinCloud v2 - Ponte Compatibilidade ERP"])

MAX_OFX_BYTES = 10 * 1024 * 1024


class AlterarSenhaV2Request(BaseModel):
    senha_atual: str
    nova_senha: str


class FornecedorCompatRequest(BaseModel):
    id: Optional[str] = None
    razao_social: str
    nome_fantasia: Optional[str] = ""
    cnpj_cpf: Optional[str] = ""
    tipo: Optional[str] = "FORNECEDOR"
    categoria: Optional[str] = ""
    ccusto: Optional[str] = ""
    responsavel: Optional[str] = ""
    forma_pgto: Optional[str] = ""
    pix_chave: Optional[str] = ""
    dados_banco: Optional[str] = ""
    cod_operacao: Optional[str] = ""
    cnae: Optional[str] = ""
    item_lc116: Optional[str] = ""
    optante_simples: Optional[bool] = False
    regime_tributario: Optional[str] = None
    ativo: Optional[int] = 1


class ImpostoCompatItem(BaseModel):
    tipo: str
    aliquota: Optional[float] = 0.0
    valor: float
    dt_venc_imp: Optional[str] = None
    historico: Optional[str] = None


class ItemNFCompatItem(BaseModel):
    numero_item: Optional[int] = 1
    codigo_produto: Optional[str] = ""
    descricao: str
    ncm: Optional[str] = ""
    cfop: Optional[str] = ""
    unidade: Optional[str] = "UN"
    quantidade: float = 1.0
    valor_unitario: float = 0.0
    valor_total: float = 0.0


class ParcelaCompatItem(BaseModel):
    numero: Optional[str] = ""
    vencimento: str
    valor: float
    linha_dig: Optional[str] = ""
    forma_pgto: Optional[str] = ""


class RateioCompatItem(BaseModel):
    loja: Optional[str] = ""
    categoria: Optional[str] = ""
    rubrica: Optional[str] = ""
    valor: float = 0.0
    percentual: Optional[float] = 0.0
    observacao: Optional[str] = ""


class DocumentoCompatEntrada(BaseModel):
    tipo_doc: str = Field(..., description="NFSE, NFE, RECIBO, CONTRATO, FATURA, DESPESA_INTERNA")
    numero_doc: str
    favorecido: str
    cnpj: str
    data_emissao: str
    data_entrada: Optional[str] = None
    vencimento: str
    valor_bruto: float
    historico: Optional[str] = ""
    descricao: Optional[str] = ""
    ccusto: Optional[str] = "Geral"
    solicitante: Optional[str] = ""
    contrato: Optional[str] = ""
    forma_pgto: Optional[str] = "PIX"
    pix_chave: Optional[str] = ""
    dados_banco: Optional[str] = ""
    linha_dig: Optional[str] = ""
    cod_operacao: Optional[str] = "1.933 - Aquisição de serviço tributado pelo ISSQN"
    cnae: Optional[str] = ""
    item_lc116: Optional[str] = ""
    impostos: Optional[List[ImpostoCompatItem]] = []
    itens: Optional[List[ItemNFCompatItem]] = []
    parcelas: Optional[List[ParcelaCompatItem]] = []
    modo_retencao_parcelas: Optional[str] = "PROPORCIONAL"
    rateios: Optional[List[RateioCompatItem]] = []
    forcar_duplicidade: Optional[bool] = False


_TIPOS_DOC_FISCAL_UNICOS = ("NFE", "NFSE", "CTE")


def _checar_duplicidade_documento(db: Session, tenant_id: str, doc: "DocumentoCompatEntrada") -> None:
    """Bloqueia NF-e/NFS-e/CT-e duplicada (mesmo CNPJ + mesmo número) e boleto/linha digitável já lançada.

    Ignora títulos cancelados/reprovados. Pode ser liberado conscientemente com
    `forcar_duplicidade=True` (ex.: séries diferentes com mesmo número).
    """
    # 1. Bloqueio de linha digitável / código de barras duplicado (qualquer tipo de documento)
    linhas_candidatas: list[str] = []
    if doc.linha_dig:
        dig = re.sub(r"\D+", "", doc.linha_dig)
        if len(dig) >= 36 and not doc.linha_dig.strip().startswith("000201"):
            linhas_candidatas.append(dig)
    for p in (doc.parcelas or []):
        if p.linha_dig and not p.linha_dig.strip().startswith("000201"):
            dig_p = re.sub(r"\D+", "", p.linha_dig)
            if len(dig_p) >= 36:
                linhas_candidatas.append(dig_p)

    if linhas_candidatas:
        ativos_com_barras = (
            db.query(Titulo)
            .filter(
                Titulo.tenant_id == tenant_id,
                Titulo.tipo_movimento == "PAGAR",
                Titulo.cod_barras.isnot(None),
                Titulo.cod_barras != "",
                ~Titulo.status.in_(["CANCELADO", "REPROVADO"]),
            )
            .all()
        )
        mapa_barras = {
            re.sub(r"\D+", "", t.cod_barras or ""): t
            for t in ativos_com_barras
            if len(re.sub(r"\D+", "", t.cod_barras or "")) >= 36
        }
        for dig_cand in linhas_candidatas:
            dup_b = mapa_barras.get(dig_cand)
            if dup_b:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"DUPLICIDADE: esta linha digitável / código de barras já está lançada no documento "
                        f"{dup_b.numero_documento} ({dup_b.favorecido_nome}, venc. {dup_b.dt_vencimento.strftime('%d/%m/%Y')}, status {dup_b.status})."
                    ),
                )

    # 2. Bloqueio de documento fiscal (NF-e / NFS-e / CT-e) por CNPJ + número
    if (doc.tipo_doc or "").strip().upper() not in _TIPOS_DOC_FISCAL_UNICOS:
        return
    cnpj_limpo = limpar_documento(doc.cnpj) if doc.cnpj else ""
    numero = (doc.numero_doc or "").strip()
    if not cnpj_limpo or not numero:
        return
    existente = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.favorecido_doc == cnpj_limpo,
            Titulo.tipo_documento.in_(_TIPOS_DOC_FISCAL_UNICOS),
            ~Titulo.status.in_(["CANCELADO", "REPROVADO"]),
            or_(Titulo.numero_documento == numero, Titulo.numero_documento.like(f"{numero} (%")),
        )
        .order_by(Titulo.criado_em.asc())
        .first()
    )
    if existente:
        raise HTTPException(
            status_code=409,
            detail=(
                f"DUPLICIDADE: o documento {numero} de {existente.favorecido_nome} já está lançado "
                f"(vencimento {existente.dt_vencimento.strftime('%d/%m/%Y')}, status {existente.status})."
            ),
        )


class TituloCompatEdicao(BaseModel):
    numero_doc: Optional[str] = None
    tipo_doc: Optional[str] = None
    favorecido: Optional[str] = None
    cnpj: Optional[str] = None
    cod_operacao: Optional[str] = None
    cnae: Optional[str] = None
    item_lc116: Optional[str] = None
    categoria: Optional[str] = None
    descricao: Optional[str] = None
    historico: Optional[str] = None
    ccusto: Optional[str] = None
    solicitante: Optional[str] = None
    vencimento: Optional[str] = None
    data_emissao: Optional[str] = None
    valor: Optional[float] = None
    forma_pgto: Optional[str] = None
    linha_dig: Optional[str] = None
    pix_chave: Optional[str] = None
    dados_banco: Optional[str] = None
    impostos: Optional[List[ImpostoCompatItem]] = None


class PrevisaoCompatEntrada(BaseModel):
    loteRecorrencia: Optional[str] = ""
    nome: str
    favorecido: str
    cnpj: Optional[str] = ""
    mesRef: str
    vencimento: str
    valor: float
    tipoValor: Optional[str] = "FIXO"
    ccusto: Optional[str] = "Administrativo"
    obs: Optional[str] = ""


class PrevisaoLoteCompatEntrada(BaseModel):
    itens: List[PrevisaoCompatEntrada]


class PrevisaoEfetivarCompatEntrada(BaseModel):
    valor_real: Optional[float] = None
    titulo_id: Optional[str] = ""


class AdiantamentoCompatEntrada(BaseModel):
    solicitante: str
    ccusto: Optional[str] = "Geral"
    data: str
    valor: float
    forma: Optional[str] = "PIX"
    motivo: Optional[str] = "Adiantamento para despesas operacionais"


class ComprovanteCompatEntrada(BaseModel):
    adiantamento_id: Union[str, int]
    data: str
    tipo: str
    descricao: str
    valor: float


class FechamentoCompatEntrada(BaseModel):
    tipo_fechamento: str = Field(..., description="DEVOLUCAO, REEMBOLSO, EXATO")
    saldo: float
    gerar_reembolso_cp: Optional[bool] = False


class ConciliacaoGrupoCompatRequest(BaseModel):
    titulo_ids: List[Union[str, int]] = Field(..., description="IDs dos títulos no banco a vincular")
    extrato_tx_id: Optional[str] = None
    extrato_fitid: Optional[str] = ""
    extrato_valor: float = Field(..., description="Valor do débito no extrato bancário")
    extrato_data: Optional[str] = ""
    extrato_memo: Optional[str] = ""
    tipo_diferenca: Optional[str] = Field(None, description="JUROS, MULTA, DESCONTO, ARREDONDAMENTO")
    operador: Optional[str] = "Sistema"


def _parse_date(raw_str: Optional[str], default: Optional[date] = None) -> Optional[date]:
    txt = (raw_str or "").strip()
    if not txt:
        return default
    if "T" in txt:
        txt = txt.split("T", 1)[0]
    if "/" in txt and len(txt) >= 10:
        parts = txt[:10].split("/")
        if len(parts) == 3 and len(parts[2]) == 4:
            txt = f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
    try:
        return date.fromisoformat(txt[:10])
    except ValueError:
        return default


def _strip_ref_id(id_ref: str) -> tuple[str, str]:
    raw = (id_ref or "").strip()
    if raw.startswith("IMP_"):
        return "IMPOSTO", raw[4:].strip()
    if raw.startswith("NOTA_"):
        return "NOTA", raw[5:].strip()
    return "NOTA", raw


def _resolver_empresa_padrao(db: Session, tenant_id: str) -> Empresa:
    emp = (
        db.query(Empresa)
        .filter(Empresa.tenant_id == tenant_id, Empresa.ativo.is_(True))
        .order_by(Empresa.criado_em.asc())
        .first()
    )
    if not emp:
        emp = db.query(Empresa).filter(Empresa.tenant_id == tenant_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Nenhuma empresa configurada para este workspace.")
    return emp


def _resolver_plano_e_ccusto(
    db: Session, tenant_id: str, empresa_id: str, texto_ref: Optional[str]
) -> tuple[Optional[CentroCusto], Optional[PlanoConta]]:
    raw = (texto_ref or "").strip()
    if not raw:
        return None, None

    prefixo = raw.split("-", 1)[0].strip() if "-" in raw else raw
    nome_parte = raw.split("-", 1)[1].strip() if "-" in raw else raw
    tem_codigo_num = prefixo.isdigit() and len(prefixo) in (4, 5)
    pc = None
    if tem_codigo_num:
        pc = (
            db.query(PlanoConta)
            .filter(
                PlanoConta.tenant_id == tenant_id,
                PlanoConta.codigo == prefixo,
            )
            .first()
        )
        if not pc:
            pc = PlanoConta(
                tenant_id=tenant_id,
                codigo=prefixo[:30],
                nome=(nome_parte or raw)[:150],
                macro_grupo="DESPESAS OPERACIONAIS",
                tipo="DESPESA",
                dre_grupo="DESPESAS_OPERACIONAIS",
                ativo=True,
            )
            db.add(pc)
            db.flush()
    else:
        pc = (
            db.query(PlanoConta)
            .filter(
                PlanoConta.tenant_id == tenant_id,
                or_(
                    PlanoConta.codigo == prefixo,
                    PlanoConta.nome.ilike(raw),
                    PlanoConta.nome.ilike(nome_parte),
                ),
            )
            .first()
        )

    cod_cc = slugify(prefixo or raw).upper()[:30]
    cc = (
        db.query(CentroCusto)
        .filter(
            CentroCusto.tenant_id == tenant_id,
            or_(
                CentroCusto.id == raw,
                CentroCusto.codigo == raw[:30],
                CentroCusto.codigo == cod_cc,
                CentroCusto.nome.ilike(raw[:150]),
            ),
        )
        .first()
    )
    if not cc:
        raw_up = "".join(
            ch for ch in unicodedata.normalize("NFKD", raw.upper()) if not unicodedata.combining(ch)
        )
        alias_cc_rules = [
            (("ONLINE", "ECOMMERCE", "E-COMMERCE", "VNDA", "DIRECT"), "106", ("E-COMMERCE", "ONLINE", "VNDA")),
            (("BARRA",), "101", ("BARRA",)),
            (("SDB", "SALVADOR SHOPPING"), "102", ("SDB",)),
            (("PASEO",), "103", ("PASEO",)),
            (("VILAS",), "104", ("VILAS",)),
            (("HORTO",), "105", ("HORTO",)),
            (("SOLAR",), "107", ("SOLAR",)),
            (("ATELIER", "ATELIE", "PRODUCAO"), "204", ("ATELIER", "PRODUCAO")),
            (("MATRIZ", "CORPORATIVO", "GERAL"), "307", ("MATRIZ", "CORPORATIVO")),
        ]
        for chaves_in, cod_alvo, chaves_nome in alias_cc_rules:
            if any(k in raw_up for k in chaves_in):
                ativos_cc = (
                    db.query(CentroCusto)
                    .filter(CentroCusto.tenant_id == tenant_id, CentroCusto.ativo.is_(True))
                    .all()
                )
                ativos_reais = [
                    c for c in ativos_cc if not (c.codigo and c.codigo.isdigit() and len(c.codigo) == 5)
                ]
                cc = next((c for c in ativos_reais if c.codigo == cod_alvo), None)
                if not cc:
                    cc = next(
                        (
                            c
                            for c in ativos_reais
                            if any(
                                kn
                                in "".join(
                                    ch
                                    for ch in unicodedata.normalize("NFKD", (c.nome or "").upper())
                                    if not unicodedata.combining(ch)
                                )
                                for kn in chaves_nome
                            )
                        ),
                        None,
                    )
                if cc:
                    break
    if not cc:
        cc = CentroCusto(
            tenant_id=tenant_id,
            empresa_id=empresa_id,
            codigo=cod_cc,
            nome=raw[:150],
            tipo_unidade="OPERACIONAL",
            ativo=True,
        )
        db.add(cc)
        db.flush()
    return cc, pc


def _upsert_fornecedor_v2(
    db: Session,
    tenant_id: str,
    razao_social: str,
    nome_fantasia: Optional[str] = None,
    cnpj_cpf: Optional[str] = None,
    tipo: str = "FORNECEDOR",
    categoria: Optional[str] = None,
    forma_pgto: Optional[str] = None,
    pix_chave: Optional[str] = None,
    dados_banco: Optional[str] = None,
    cod_operacao: Optional[str] = None,
    cnae: Optional[str] = None,
    item_lc116: Optional[str] = None,
    optante_simples: Optional[bool] = None,
    regime_tributario: Optional[str] = None,
) -> Fornecedor:
    razao = razao_social.strip()[:200]
    doc_raw = (cnpj_cpf or "").strip()
    doc_limpo: Optional[str] = None
    if doc_raw:
        if not validar_documento(doc_raw):
            raise HTTPException(status_code=422, detail=f"CPF/CNPJ inválido: {doc_raw}")
        doc_limpo = limpar_documento(doc_raw)

    forn = None
    if doc_limpo:
        forn = (
            db.query(Fornecedor)
            .filter(Fornecedor.tenant_id == tenant_id, Fornecedor.cnpj_cpf == doc_limpo)
            .first()
        )
    if not forn:
        forn = (
            db.query(Fornecedor)
            .filter(Fornecedor.tenant_id == tenant_id, func.lower(Fornecedor.razao_social) == razao.lower())
            .first()
        )

    if forn:
        eh_emp_grupo_forn = bool(doc_limpo and doc_limpo.startswith(("10436619", "26607445"))) or any(
            k in (forn.razao_social or "").upper() for k in ("SOLAR SERV", "LALUA COMERCIO", "BOAH")
        )
        if not eh_emp_grupo_forn:
            forn.razao_social = razao or forn.razao_social
            if nome_fantasia:
                forn.nome_fantasia = nome_fantasia.strip()[:200]
        if doc_limpo and not forn.cnpj_cpf:
            forn.cnpj_cpf = doc_limpo
        if categoria:
            eh_colab_fil = forn.tipo == "COLABORADOR" and (forn.categoria_padrao or "").startswith(("Boah -", "Solar -"))
            eh_emp_grupo = bool(doc_limpo and doc_limpo.startswith(("10436619", "26607445"))) or any(
                k in razao.upper() for k in ("SOLAR SERV", "LALUA COMERCIO", "BOAH")
            )
            # Não sobrescreve lotação do colaborador nem trava empresas do grupo (ex.: Solar) em uma única categoria como 22701 Mútuo
            if not eh_colab_fil and (not eh_emp_grupo or not (forn.categoria_padrao or "").strip()):
                forn.categoria_padrao = categoria.strip()[:120]
        if forma_pgto:
            forn.forma_pgto_padrao = forma_pgto.strip()[:30]
        if pix_chave:
            forn.pix_chave = pix_chave.strip()[:140]
        if dados_banco:
            forn.dados_banco = dados_banco.strip()
        if cod_operacao:
            forn.cod_operacao = cod_operacao.strip()[:120]
        if cnae:
            forn.cnae = cnae.strip()[:40]
        if item_lc116:
            forn.item_lc116 = item_lc116.strip()[:20]
        if optante_simples is not None:
            forn.optante_simples = optante_simples
        if regime_tributario:
            forn.regime_tributario = regime_tributario.strip()[:40]
    else:
        forn = Fornecedor(
            tenant_id=tenant_id,
            razao_social=razao,
            nome_fantasia=(nome_fantasia or razao).strip()[:200],
            cnpj_cpf=doc_limpo,
            tipo=(tipo or "FORNECEDOR").strip().upper()[:30],
            regime_tributario=regime_tributario.strip()[:40] if regime_tributario else None,
            optante_simples=bool(optante_simples),
            categoria_padrao=categoria.strip()[:120] if categoria else None,
            forma_pgto_padrao=forma_pgto.strip()[:30] if forma_pgto else None,
            pix_chave=pix_chave.strip()[:140] if pix_chave else None,
            dados_banco=dados_banco.strip() if dados_banco else None,
            cod_operacao=cod_operacao.strip()[:120] if cod_operacao else None,
            cnae=cnae.strip()[:40] if cnae else None,
            item_lc116=item_lc116.strip()[:20] if item_lc116 else None,
            ativo=True,
        )
        try:
            with db.begin_nested():
                db.add(forn)
                db.flush()
        except IntegrityError:
            if doc_limpo:
                forn = (
                    db.query(Fornecedor)
                    .filter(Fornecedor.tenant_id == tenant_id, Fornecedor.cnpj_cpf == doc_limpo)
                    .first()
                )
            if not forn:
                forn = (
                    db.query(Fornecedor)
                    .filter(Fornecedor.tenant_id == tenant_id, func.lower(Fornecedor.razao_social) == razao.lower())
                    .first()
                )
            if not forn:
                raise
    db.flush()
    return forn


def _to_cents(val: Any) -> int:
    return int((to_dec(val) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _ratear_cents_titulos(titulos: list[Titulo], extrato_valor: Decimal) -> list[dict]:
    ext_cents = _to_cents(extrato_valor)
    nominais_cents = [max(0, _to_cents(t.valor_liquido)) for t in titulos]
    soma_cents = sum(nominais_cents)
    diff_cents = ext_cents - soma_cents
    n = len(titulos)

    pagos_cents: list[int] = []
    if soma_cents > 0:
        alocado = 0
        for idx, nom in enumerate(nominais_cents):
            if idx == n - 1:
                pagos_cents.append(ext_cents - alocado)
            else:
                parc = int(round((Decimal(ext_cents) * Decimal(nom)) / Decimal(soma_cents)))
                pagos_cents.append(parc)
                alocado += parc
    else:
        base = ext_cents // n
        resto = ext_cents - base * n
        pagos_cents = [base + (1 if idx == n - 1 else 0) * resto for idx in range(n)]

    resultados = []
    for idx, t in enumerate(titulos):
        p_c = pagos_cents[idx]
        n_c = nominais_cents[idx]
        d_c = p_c - n_c if abs(diff_cents) > 5 else 0
        resultados.append({
            "titulo": t,
            "valor_pago": Decimal(p_c) / Decimal(100),
            "juros_multa": Decimal(d_c) / Decimal(100) if d_c > 0 else Decimal("0.00"),
            "desconto": Decimal(abs(d_c)) / Decimal(100) if d_c < 0 else Decimal("0.00"),
        })
    return resultados


def _obter_ou_criar_conta_ofx(db: Session, tenant_id: str) -> ContaBancaria:
    conta = (
        db.query(ContaBancaria)
        .filter(ContaBancaria.tenant_id == tenant_id, ContaBancaria.ativo.is_(True))
        .order_by(ContaBancaria.criado_em.asc())
        .first()
    )
    if conta:
        return conta
    emp = _resolver_empresa_padrao(db, tenant_id)
    conta = ContaBancaria(
        tenant_id=tenant_id,
        empresa_id=emp.id,
        banco_codigo="341",
        banco_nome="Banco Itaú",
        agencia=(config.ITAU_AGENCIA or "0000")[:10],
        conta=(config.ITAU_CONTA or "00000")[:20],
        dac=(config.ITAU_DAC or "0")[:2],
        saldo_inicial=Decimal("0.00"),
        ativo=True,
    )
    db.add(conta)
    db.flush()
    return conta


# ---------------------------------------------------------------------------
# AUTH COMPATÍVEL COM O PORTAL ERP
# ---------------------------------------------------------------------------

@router.post("/auth/login")
def compat_login(
    req: LoginV2Request,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    res = login_v2(req=req, request=request, response=response, db=db)
    usuario = dict(res.get("usuario") or {})
    usuario["perfil"] = res.get("role")
    usuario["role"] = res.get("role")
    if res.get("tenant"):
        usuario["tenant_id"] = res["tenant"]["id"]
    res["usuario"] = usuario
    return res


@router.get("/auth/me")
def compat_me(ctx: TenantContext = Depends(get_tenant_context)):
    return {
        "success": True,
        "usuario": {
            "id": ctx.usuario.id,
            "nome": ctx.usuario.nome,
            "email": ctx.usuario.email,
            "perfil": ctx.role,
            "role": ctx.role,
            "tenant_id": ctx.tenant_id,
        },
    }


@router.post("/auth/alterar-senha")
def compat_alterar_senha(
    dados: AlterarSenhaV2Request,
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    if len(dados.nova_senha or "") < 8:
        raise HTTPException(status_code=400, detail="A nova senha deve ter no mínimo 8 caracteres.")
    if not verificar_senha(dados.senha_atual, ctx.usuario.senha_hash):
        raise HTTPException(status_code=400, detail="Senha atual incorreta.")

    ctx.usuario.senha_hash = gerar_hash_senha(dados.nova_senha)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SENHA_ALTERADA_V2",
        "usuarios",
        ctx.usuario.id,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "message": "Senha alterada com sucesso!"}


# ---------------------------------------------------------------------------
# FORNECEDORES
# ---------------------------------------------------------------------------

@router.get("/fornecedores")
def compat_listar_fornecedores(
    busca: Optional[str] = Query(None),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    q = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.ativo.is_(True))
    if busca and busca.strip():
        termo = f"%{busca.strip()}%"
        q = q.filter(
            or_(
                Fornecedor.razao_social.ilike(termo),
                Fornecedor.nome_fantasia.ilike(termo),
                Fornecedor.cnpj_cpf.ilike(termo),
            )
        )
    itens = q.order_by(Fornecedor.razao_social.asc()).all()
    return {
        "success": True,
        "total": len(itens),
        "fornecedores": [
            {
                "id": f.id,
                "razao_social": f.razao_social,
                "nome_fantasia": f.nome_fantasia or f.razao_social,
                "cnpj_cpf": f.cnpj_cpf or "",
                "tipo": f.tipo,
                "filial": (f.categoria_padrao or "") if (f.categoria_padrao or "").startswith(("Boah -", "Solar -")) else "",
                "categoria": "" if (f.tipo == "COLABORADOR" and (f.categoria_padrao or "").startswith(("Boah -", "Solar -"))) else (f.categoria_padrao or ""),
                "ccusto": "",
                "responsavel": "",
                "forma_pgto": f.forma_pgto_padrao or "",
                "pix_chave": f.pix_chave or "",
                "dados_banco": f.dados_banco or "",
                "cod_operacao": f.cod_operacao or "",
                "cnae": f.cnae or "",
                "item_lc116": f.item_lc116 or "",
                "optante_simples": f.optante_simples,
                "regime_tributario": f.regime_tributario,
                "ativo": 1 if f.ativo else 0,
            }
            for f in itens
        ],
    }


@router.post("/fornecedores")
def compat_salvar_fornecedor(
    f: FornecedorCompatRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not (f.razao_social or "").strip():
        raise HTTPException(status_code=400, detail="Razão Social é obrigatória.")

    forn = _upsert_fornecedor_v2(
        db=db,
        tenant_id=ctx.tenant_id,
        razao_social=f.razao_social,
        nome_fantasia=f.nome_fantasia,
        cnpj_cpf=f.cnpj_cpf,
        tipo=f.tipo or "FORNECEDOR",
        categoria=f.categoria,
        forma_pgto=f.forma_pgto,
        pix_chave=f.pix_chave,
        dados_banco=f.dados_banco,
        cod_operacao=f.cod_operacao,
        cnae=f.cnae,
        item_lc116=f.item_lc116,
        optante_simples=f.optante_simples,
        regime_tributario=f.regime_tributario,
    )
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_FORNECEDOR_ERP",
        "fornecedores",
        forn.id,
        dados_depois={"razao_social": forn.razao_social, "cnpj_cpf": forn.cnpj_cpf},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": forn.id}


# ---------------------------------------------------------------------------
# TÍTULOS A PAGAR & IMPOSTOS RETIDOS
# ---------------------------------------------------------------------------

_RUBRICA_PLANO_FALLBACK = {
    "ALUGUEL": ("21101", "21101 - Aluguel"),
    "ALUGUEL_PERCENTUAL": ("22205", "22205 - Aluguel Percentual"),
    "CONDOMINIO": ("21102", "21102 - Condominio"),
    "AGUA": ("21103", "21103 - Agua E Esgotos"),
    "AGUA_E_ESGOTOS": ("21103", "21103 - Agua E Esgotos"),
    "ENERGIA": ("21104", "21104 - Energia Eletrica"),
    "ENERGIA_ELETRICA": ("21104", "21104 - Energia Eletrica"),
    "FPP": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "FUNDO_PROMOCAO": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "FUNDO_DE_PROMOCAO": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "PROMOCAO": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "SEGURO": ("21109", "21109 - Seguros Loja/Imóvel"),
    "SEGUROS": ("21109", "21109 - Seguros Loja/Imóvel"),
    "IPTU": ("21901", "21901 - IPTU"),
}


def _norm_rubrica_key(texto: str) -> str:
    sem_acento = "".join(
        ch for ch in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(ch)
    )
    return re.sub(r"[^A-Z0-9]+", "_", sem_acento.upper()).strip("_")


def _rotulo_categoria_rateio(
    r: TituloRateio,
    pc_map: dict[str, str],
    pc_by_code: dict[str, str],
    cc_map: dict[str, str],
    cc_fallback: str,
) -> str:
    if r.plano_conta_id and r.plano_conta_id in pc_map:
        return pc_map[r.plano_conta_id]

    obs_first = (r.observacao or "").split(" • ", 1)[0].strip()
    if obs_first:
        m_obs = re.match(r"^(\d{3,6})\s*-\s*(.+)$", obs_first)
        if m_obs:
            cod_obs = m_obs.group(1).strip()
            return pc_by_code.get(cod_obs) or obs_first

    rub_raw = (r.rubrica or "").strip()
    if rub_raw:
        rub_norm = _norm_rubrica_key(rub_raw)
        if rub_norm in _RUBRICA_PLANO_FALLBACK:
            cod_map, label_padrao = _RUBRICA_PLANO_FALLBACK[rub_norm]
            return pc_by_code.get(cod_map) or label_padrao

        m_rub = re.match(r"^(\d{3,6})\b", rub_raw)
        if m_rub and m_rub.group(1) in pc_by_code:
            return pc_by_code[m_rub.group(1)]

        cc_nome = (cc_map.get(r.centro_custo_id or "") or "").strip()
        if rub_raw.upper() not in ("RATEIO", "OUTROS") and rub_raw.lower() != cc_nome.lower():
            return rub_raw

    return cc_fallback


@router.get("/titulos")
def compat_listar_titulos(
    status: Optional[str] = Query(None),
    filtro_data: Optional[str] = Query(None),
    busca: Optional[str] = Query(None),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    hoje_date = date.today()
    semana_date = hoje_date + timedelta(days=7)
    mes_atual_str = hoje_date.strftime("%Y-%m")

    titulos_db = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "PAGAR")
        .order_by(Titulo.dt_vencimento.asc())
        .all()
    )
    tit_ids = [t.id for t in titulos_db]

    impostos_map: dict[str, list[TituloImposto]] = {}
    itens_map: dict[str, list[TituloItem]] = {}
    rateios_map: dict[str, list[TituloRateio]] = {}
    anexos_count: dict[str, int] = {}
    if tit_ids:
        for imp in (
            db.query(TituloImposto)
            .filter(TituloImposto.tenant_id == ctx.tenant_id, TituloImposto.titulo_id.in_(tit_ids))
            .all()
        ):
            impostos_map.setdefault(imp.titulo_id, []).append(imp)
        for it in (
            db.query(TituloItem)
            .filter(TituloItem.tenant_id == ctx.tenant_id, TituloItem.titulo_id.in_(tit_ids))
            .order_by(TituloItem.numero_item.asc())
            .all()
        ):
            itens_map.setdefault(it.titulo_id, []).append(it)
        for rat in (
            db.query(TituloRateio)
            .filter(TituloRateio.tenant_id == ctx.tenant_id, TituloRateio.titulo_id.in_(tit_ids))
            .order_by(TituloRateio.id.asc())
            .all()
        ):
            rateios_map.setdefault(rat.titulo_id, []).append(rat)
        for tid, cnt in (
            db.query(DocumentoAnexo.entidade_id, func.count(DocumentoAnexo.id))
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO",
                DocumentoAnexo.entidade_id.in_(tit_ids),
            )
            .group_by(DocumentoAnexo.entidade_id)
            .all()
        ):
            anexos_count[tid] = cnt

    colab_item_ids = [
        it.id
        for lista_it in itens_map.values()
        for it in lista_it
        if str(it.unidade or "").upper() == "FOLHA_COLAB"
    ]
    comprovante_colab_map: dict[str, tuple[str, str]] = {}
    if colab_item_ids:
        for ax in (
            db.query(DocumentoAnexo)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO_COLAB",
                DocumentoAnexo.entidade_id.in_(colab_item_ids),
            )
            .order_by(DocumentoAnexo.criado_em.asc())
            .all()
        ):
            comprovante_colab_map[ax.entidade_id] = (ax.id, ax.nome_original)

    primeiro_anexo_map: dict[str, tuple[str, str]] = {}
    if tit_ids:
        for ax in (
            db.query(DocumentoAnexo)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO",
                DocumentoAnexo.entidade_id.in_(tit_ids),
            )
            .order_by(DocumentoAnexo.criado_em.asc())
            .all()
        ):
            primeiro_anexo_map[ax.entidade_id] = (ax.id, ax.nome_original)

    garantir_seed_plano_contas_padrao(db, ctx.tenant_id)
    cc_map = {
        c.id: c.nome
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    }
    planos_db = db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()
    pc_map = {p.id: f"{p.codigo} - {p.nome}" for p in planos_db}
    pc_by_code = {str(p.codigo).strip(): f"{p.codigo} - {p.nome}" for p in planos_db}

    saida = []
    for t in titulos_db:
        is_pago = bool(t.conciliado) or t.status in ("PAGO", "CONCILIADO")
        n_status = "CONCILIADO" if is_pago else "PENDENTE"
        n_situacao = "BAIXADO" if is_pago else "ABERTO"
        cc_label = pc_map.get(t.plano_conta_id or "") or cc_map.get(t.centro_custo_id or "") or "Geral"
        rats_t = rateios_map.get(t.id, [])
        itens_t = itens_map.get(t.id, [])
        itens_colab_t = [it for it in itens_t if str(it.unidade or "").upper() == "FOLHA_COLAB"]
        fav_exibir = t.favorecido_nome
        if (t.tipo_documento or "").upper() == "FOLHA_LOTE" and len(itens_colab_t) >= 2:
            fav_norm = _norm_nome_forn(fav_exibir or "")
            nomes_col = {_norm_nome_forn(it.descricao or "") for it in itens_colab_t if (it.descricao or "").strip()}
            eh_op_ext = any(op in (fav_exibir or "").upper() for op in ("TICKET", "SALVADOR", "TRANSCARD", "METROPASSE", "CAIXA", "FGTS", "INSS", "DARF", "SIND", "SST", "RIOMED"))
            if not eh_op_ext and fav_norm and fav_norm in nomes_col:
                desc_base = (t.descricao or "").split("•")[0].split("|")[0].strip()
                fav_exibir = desc_base or f"Lote Multi-Beneficiários ({len(itens_colab_t)} ganhadores)"

        saida.append({
            "id": f"NOTA_{t.id}",
            "db_id": t.id,
            "v2_id": t.id,
            "empresa_id": t.empresa_id,
            "centro_custo_id": t.centro_custo_id,
            "plano_conta_id": t.plano_conta_id,
            "rateios_count": len(rats_t),
            "rateios": [
                {
                    "id": r.id,
                    "centro_custo_id": r.centro_custo_id,
                    "plano_conta_id": r.plano_conta_id,
                    "loja": cc_map.get(r.centro_custo_id or "") or "",
                    "categoria": _rotulo_categoria_rateio(r, pc_map, pc_by_code, cc_map, cc_label),
                    "rubrica": r.rubrica or "",
                    "valor": float(to_dec(r.valor)),
                    "percentual": float(r.percentual or 0),
                    "observacao": r.observacao or "",
                }
                for r in rats_t
            ],
            "anexos_count": anexos_count.get(t.id, 0),
            "primeiro_anexo_id": (primeiro_anexo_map.get(t.id) or ("", ""))[0],
            "primeiro_anexo_nome": (primeiro_anexo_map.get(t.id) or ("", ""))[1],
            "origem": "NOTA",
            "tipo": "FORNECEDOR",
            "tipo_doc": t.tipo_documento or "NFSE",
            "numero_doc": t.numero_documento or t.numero_tx,
            "cod_operacao": t.cod_operacao or "1.933 - Aquisição de serviço tributado pelo ISSQN",
            "cnae": t.cnae or "",
            "item_lc116": t.item_lc116 or "",
            "favorecido": fav_exibir,
            "cnpj": t.favorecido_doc or "",
            "vencimento": t.dt_vencimento.isoformat(),
            "valor": float(to_dec(t.valor_liquido)),
            "valor_bruto": float(to_dec(t.valor_bruto)),
            "total_retencoes": float(sum((to_dec(im.valor) for im in impostos_map.get(t.id, [])), Decimal("0.00"))),
            "impostos": [
                {
                    "id": im.id,
                    "tipo": im.tipo,
                    "aliquota": float(im.aliquota or 0),
                    "valor": float(to_dec(im.valor)),
                    "dt_venc_imp": im.dt_vencimento.isoformat() if im.dt_vencimento else t.dt_vencimento.isoformat(),
                    "status": im.status or "PENDENTE",
                }
                for im in impostos_map.get(t.id, [])
            ],
            "historico": t.observacao or "",
            "descricao": t.descricao or "",
            "ccusto": cc_label,
            "solicitante": t.solicitante or "",
            "forma_pgto": t.forma_pgto or "PIX",
            "linha_dig": t.cod_barras or "",
            "pix_chave": t.pix_chave or "",
            "status": n_status,
            "status_aprovacao": t.status,
            "situacao": n_situacao,
            "conciliada": is_pago,
            "data_baixa": t.dt_pagamento.isoformat() if t.dt_pagamento else None,
            "loteId": t.numero_tx,
            "valor_pago": float(to_dec(t.valor_pago)) if t.valor_pago else 0.0,
            "juros_multa": float(to_dec(t.juros_multa)),
            "desconto": float(to_dec(t.desconto)),
            "data_emissao": t.dt_emissao.isoformat() if t.dt_emissao else None,
            "itens": [
                {
                    "id": it.id,
                    "numero_item": it.numero_item,
                    "codigo": it.codigo_produto or "",
                    "descricao": it.descricao,
                    "ncm": it.ncm or "",
                    "cfop": it.cfop or "",
                    "unidade": it.unidade or "UN",
                    "quantidade": float(it.quantidade or 0),
                    "valor_unitario": float(it.valor_unitario or 0),
                    "valor_total": float(it.valor_total or 0),
                    "comprovante_id": (comprovante_colab_map.get(it.id) or ("", ""))[0],
                    "comprovante_nome": (comprovante_colab_map.get(it.id) or ("", ""))[1],
                }
                for it in itens_map.get(t.id, [])
            ],
        })

        for imp in impostos_map.get(t.id, []):
            venc_imp = imp.dt_vencimento or t.dt_vencimento
            imp_pago = imp.status in ("PAGO", "CONCILIADO")
            saida.append({
                "id": f"IMP_{imp.id}",
                "db_id": imp.id,
                "v2_id": imp.id,
                "nota_pai_id": t.id,
                "origem": "IMPOSTO",
                "tipo": f"IMPOSTO_{imp.tipo}",
                "tipo_doc": "GUIA_TRIBUTO",
                "numero_doc": t.numero_documento or t.numero_tx,
                "favorecido": f"Guia de Retenção - {imp.tipo} ({t.favorecido_nome})",
                "cnpj": t.favorecido_doc or "",
                "vencimento": venc_imp.isoformat(),
                "valor": float(to_dec(imp.valor)),
                "valor_bruto": float(to_dec(t.valor_bruto)),
                "historico": f"Vlr. ref. retenção de {imp.tipo} s/ doc {t.numero_documento} de {t.favorecido_nome}",
                "descricao": f"Retenção Tributária {imp.tipo}",
                "ccusto": cc_label,
                "solicitante": t.solicitante or "",
                "forma_pgto": "BOLETO",
                "status": "CONCILIADO" if imp_pago else "PENDENTE",
                "status_aprovacao": imp.status,
                "situacao": "BAIXADO" if imp_pago else "ABERTO",
                "conciliada": imp_pago,
                "loteId": t.numero_tx,
            })

    if status:
        saida = [x for x in saida if x["status"].upper() == status.upper()]
    if filtro_data:
        filtrados = []
        for x in saida:
            vd = _parse_date(x.get("vencimento"))
            if not vd:
                continue
            if filtro_data == "vencidos" and vd < hoje_date and x["status"] == "PENDENTE":
                filtrados.append(x)
            elif filtro_data == "hoje" and vd == hoje_date:
                filtrados.append(x)
            elif filtro_data == "semana" and hoje_date <= vd <= semana_date:
                filtrados.append(x)
            elif filtro_data == "mes" and x["vencimento"][:7] == mes_atual_str:
                filtrados.append(x)
        saida = filtrados
    if busca:
        b_low = busca.lower()
        saida = [
            x
            for x in saida
            if b_low in str(x["favorecido"]).lower() or b_low in str(x["numero_doc"]).lower()
        ]

    saida.sort(key=lambda x: x.get("vencimento") or "9999-99-99")
    return {"success": True, "total": len(saida), "titulos": saida}


@router.post("/gravar-documento")
def compat_gravar_documento(
    doc: DocumentoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    if doc.cnpj and doc.cnpj.strip() and not validar_documento(doc.cnpj):
        raise HTTPException(status_code=422, detail=f"CNPJ/CPF inválido: {doc.cnpj}")

    if not doc.forcar_duplicidade:
        _checar_duplicidade_documento(db, ctx.tenant_id, doc)

    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    ccusto_obj, plano_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, doc.ccusto)

    dados_banco_raw = (doc.dados_banco or "").strip()
    linha_dig_raw = (doc.linha_dig or "").strip()
    pix_titulo = (doc.pix_chave or "").strip()
    if not pix_titulo and (
        dados_banco_raw.startswith("000201")
        or ("PIX" in (doc.forma_pgto or "").upper() and dados_banco_raw)
    ):
        pix_titulo = dados_banco_raw
    if linha_dig_raw.startswith("000201"):
        if not pix_titulo:
            pix_titulo = linha_dig_raw
        linha_dig_raw = ""

    cat_upper_doc = (doc.ccusto or "").upper()
    tipo_doc_up = (doc.tipo_doc or "").strip().upper()
    cat_forn_upsert = None if (tipo_doc_up in ("RECIBO", "DESPESA_INTERNA") and "MUTUO" not in cat_upper_doc) else doc.ccusto
    forn = _upsert_fornecedor_v2(
        db=db,
        tenant_id=ctx.tenant_id,
        razao_social=doc.favorecido,
        cnpj_cpf=doc.cnpj,
        tipo="PRESTADOR" if tipo_doc_up == "NFSE" else "FORNECEDOR",
        categoria=cat_forn_upsert,
        forma_pgto=doc.forma_pgto,
        dados_banco=None if dados_banco_raw.startswith("000201") else doc.dados_banco,
        cod_operacao=doc.cod_operacao,
        cnae=doc.cnae,
        item_lc116=doc.item_lc116,
    )

    bruto = to_dec(doc.valor_bruto)
    if bruto <= Decimal("0.00"):
        raise HTTPException(status_code=422, detail="O valor bruto deve ser maior que zero.")

    impostos_lista = doc.impostos or []
    total_impostos = sum((to_dec(i.valor) for i in impostos_lista), Decimal("0.00"))
    valor_liquido = max(Decimal("0.00"), bruto - total_impostos)

    dt_emissao = _parse_date(doc.data_emissao, date.today()) or date.today()
    dt_venc = _parse_date(doc.vencimento, dt_emissao) or dt_emissao

    parcelas_lista = [p for p in (doc.parcelas or []) if to_dec(p.valor) > Decimal("0.00")]
    itens_lista = doc.itens or []
    lote_tx = f"TX_{datetime.now().strftime('%Y%m%d%H%M%S')}"
    titulos_criados: list[Titulo] = []

    if len(parcelas_lista) > 1:
        total_parc = len(parcelas_lista)
        soma_parcelas = sum((to_dec(p.valor) for p in parcelas_lista), Decimal("0.00"))
        modo_ret = (doc.modo_retencao_parcelas or "PROPORCIONAL").strip().upper()
        if modo_ret not in ("PROPORCIONAL", "PRIMEIRA_PARCELA", "PARCELAS_JA_LIQUIDAS"):
            modo_ret = "PROPORCIONAL"
        # Auto-detecção: se as parcelas já foram informadas pelo valor líquido, evita dupla dedução
        if (
            total_impostos > Decimal("0.00")
            and modo_ret != "PRIMEIRA_PARCELA"
            and abs(soma_parcelas - valor_liquido) <= Decimal("0.05")
            and abs(soma_parcelas - bruto) > Decimal("0.05")
        ):
            modo_ret = "PARCELAS_JA_LIQUIDAS"

        # Rateio exato de cada imposto entre as parcelas (fechando centavos na última)
        impostos_por_parc: list[list[tuple[ImpostoCompatItem, Decimal]]] = [[] for _ in range(total_parc)]
        if modo_ret == "PRIMEIRA_PARCELA":
            for imp in impostos_lista:
                v_imp = to_dec(imp.valor)
                if v_imp > Decimal("0.00"):
                    impostos_por_parc[0].append((imp, v_imp))
        else:
            for imp in impostos_lista:
                v_imp_total = to_dec(imp.valor)
                if v_imp_total <= Decimal("0.00"):
                    continue
                acum_imp = Decimal("0.00")
                for i_p, parc_it in enumerate(parcelas_lista):
                    if i_p == total_parc - 1:
                        v_imp_p = max(Decimal("0.00"), v_imp_total - acum_imp)
                    else:
                        peso = (to_dec(parc_it.valor) / soma_parcelas) if soma_parcelas > Decimal("0.00") else (Decimal("1") / Decimal(total_parc))
                        v_imp_p = (v_imp_total * peso).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        acum_imp += v_imp_p
                    if v_imp_p > Decimal("0.00"):
                        impostos_por_parc[i_p].append((imp, v_imp_p))

        for idx, parc in enumerate(parcelas_lista, start=1):
            v_parc_in = to_dec(parc.valor)
            tot_imp_p = sum((v for _, v in impostos_por_parc[idx - 1]), Decimal("0.00"))
            if modo_ret == "PARCELAS_JA_LIQUIDAS":
                v_parc_liq = v_parc_in
                v_parc_bruto = v_parc_in + tot_imp_p
            elif modo_ret == "PRIMEIRA_PARCELA":
                v_parc_bruto = v_parc_in
                v_parc_liq = max(Decimal("0.00"), v_parc_bruto - total_impostos) if idx == 1 else v_parc_bruto
            else:
                v_parc_bruto = v_parc_in
                v_parc_liq = max(Decimal("0.00"), v_parc_bruto - tot_imp_p)

            dt_venc_parc = _parse_date(parc.vencimento, dt_venc) or dt_venc
            num_doc_parc = f"{doc.numero_doc.strip()} ({idx}/{total_parc})"[:60]
            parc_linha = (parc.linha_dig or (linha_dig_raw if idx == 1 else "") or "").strip()
            t_parc = Titulo(
                tenant_id=ctx.tenant_id,
                empresa_id=emp.id,
                fornecedor_id=forn.id,
                centro_custo_id=ccusto_obj.id if ccusto_obj else None,
                plano_conta_id=plano_obj.id if plano_obj else None,
                tipo_movimento="PAGAR",
                tipo_documento=(doc.tipo_doc or "NFSE").strip().upper()[:30],
                numero_tx=lote_tx,
                numero_documento=num_doc_parc,
                favorecido_nome=doc.favorecido.strip()[:200],
                favorecido_doc=limpar_documento(doc.cnpj) if doc.cnpj else None,
                dt_emissao=dt_emissao,
                dt_vencimento=dt_venc_parc,
                valor_bruto=v_parc_bruto,
                valor_liquido=v_parc_liq,
                status="PENDENTE",
                forma_pgto=(parc.forma_pgto or doc.forma_pgto or "PIX").strip().upper()[:30],
                cod_barras=(None if parc_linha.startswith("000201") else (parc_linha[:80] or None)),
                pix_chave=(parc_linha if parc_linha.startswith("000201") else (pix_titulo if idx == 1 and pix_titulo else None)),
                cod_operacao=doc.cod_operacao[:120] if doc.cod_operacao else None,
                cnae=doc.cnae[:40] if doc.cnae else None,
                item_lc116=doc.item_lc116[:20] if doc.item_lc116 else None,
                descricao=doc.descricao,
                observacao=(f"[Parcela {idx}/{total_parc} • Total Doc: R$ {bruto:,.2f}] {doc.historico or ''}").strip(),
                solicitante=doc.solicitante[:120] if doc.solicitante else None,
            )
            db.add(t_parc)
            titulos_criados.append(t_parc)
        db.flush()
        titulo = titulos_criados[0]

        for i_p, t_p in enumerate(titulos_criados):
            for imp_item, v_imp_p in impostos_por_parc[i_p]:
                db.add(
                    TituloImposto(
                        tenant_id=ctx.tenant_id,
                        titulo_id=t_p.id,
                        tipo=imp_item.tipo.strip().upper()[:20],
                        aliquota=Decimal(str(imp_item.aliquota or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                        valor=v_imp_p,
                        dt_vencimento=_parse_date(imp_item.dt_venc_imp, t_p.dt_vencimento),
                        status="PENDENTE",
                    )
                )
    else:
        titulo = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            fornecedor_id=forn.id,
            centro_custo_id=ccusto_obj.id if ccusto_obj else None,
            plano_conta_id=plano_obj.id if plano_obj else None,
            tipo_movimento="PAGAR",
            tipo_documento=(doc.tipo_doc or "NFSE").strip().upper()[:30],
            numero_tx=lote_tx,
            numero_documento=doc.numero_doc.strip()[:60],
            favorecido_nome=doc.favorecido.strip()[:200],
            favorecido_doc=limpar_documento(doc.cnpj) if doc.cnpj else None,
            dt_emissao=dt_emissao,
            dt_vencimento=dt_venc,
            valor_bruto=bruto,
            valor_liquido=valor_liquido,
            status="PENDENTE",
            forma_pgto=(doc.forma_pgto or "PIX").strip().upper()[:30],
            cod_barras=linha_dig_raw[:80] if linha_dig_raw else None,
            pix_chave=pix_titulo or None,
            cod_operacao=doc.cod_operacao[:120] if doc.cod_operacao else None,
            cnae=doc.cnae[:40] if doc.cnae else None,
            item_lc116=doc.item_lc116[:20] if doc.item_lc116 else None,
            descricao=doc.descricao,
            observacao=doc.historico,
            solicitante=doc.solicitante[:120] if doc.solicitante else None,
        )
        db.add(titulo)
        db.flush()
        titulos_criados.append(titulo)

        for imp in impostos_lista:
            if to_dec(imp.valor) <= Decimal("0.00"):
                continue
            db.add(
                TituloImposto(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    tipo=imp.tipo.strip().upper()[:20],
                    aliquota=Decimal(str(imp.aliquota or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                    valor=to_dec(imp.valor),
                    dt_vencimento=_parse_date(imp.dt_venc_imp, dt_venc),
                    status="PENDENTE",
                )
            )

    for idx_it, it in enumerate(itens_lista, start=1):
        desc_it = (it.descricao or "").strip()[:300]
        if not desc_it:
            continue
        db.add(
            TituloItem(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                numero_item=it.numero_item or idx_it,
                codigo_produto=(it.codigo_produto or "").strip()[:60] or None,
                descricao=desc_it,
                ncm=(it.ncm or "").strip()[:16] or None,
                cfop=(it.cfop or "").strip()[:10] or None,
                unidade=(it.unidade or "UN").strip()[:16] or "UN",
                quantidade=Decimal(str(it.quantidade or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                valor_unitario=Decimal(str(it.valor_unitario or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                valor_total=to_dec(it.valor_total),
                fornecedor_nome=doc.favorecido.strip()[:200],
                numero_nf=doc.numero_doc.strip()[:60],
                dt_emissao=dt_emissao,
            )
        )

    rateios_lista = [r for r in (doc.rateios or []) if to_dec(r.valor) > Decimal("0.00")]
    if rateios_lista:
        soma_rateio = sum((to_dec(r.valor) for r in rateios_lista), Decimal("0.00"))
        if abs(soma_rateio - bruto) > Decimal("0.05"):
            raise HTTPException(
                status_code=422,
                detail=f"A soma do rateio (R$ {soma_rateio}) deve bater com o valor bruto do documento (R$ {bruto}).",
            )
        for r_item in rateios_lista:
            val_r = to_dec(r_item.valor)
            loja_txt = (r_item.loja or "").strip()
            cat_txt = (r_item.categoria or "").strip()
            cc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, loja_txt)[0] if loja_txt else ccusto_obj
            pc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, cat_txt)[1] if cat_txt else plano_obj
            pct_r = ((val_r / bruto) * Decimal("100")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            rubrica_txt = (r_item.rubrica or loja_txt or cat_txt or "RATEIO").strip()[:60]
            obs_parts = [p for p in [cat_txt, (r_item.observacao or "").strip()] if p]
            db.add(
                TituloRateio(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    centro_custo_id=cc_r.id if cc_r else None,
                    plano_conta_id=pc_r.id if pc_r else None,
                    rubrica=rubrica_txt,
                    valor=val_r,
                    percentual=pct_r,
                    observacao=" • ".join(obs_parts)[:255] or None,
                )
            )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "GRAVAR_DOCUMENTO_ERP",
        "titulos",
        titulo.id,
        dados_depois={
            "numero_documento": titulo.numero_documento,
            "valor_bruto": str(bruto),
            "qtd_impostos": len(impostos_lista),
            "qtd_itens": len(itens_lista),
            "qtd_parcelas": len(titulos_criados),
            "qtd_rateios": len(rateios_lista),
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "nota_id": titulo.id,
        "lote_tx": titulo.numero_tx,
        "valor_liquido_fornecedor": float(valor_liquido),
        "impostos_gravados": len(impostos_lista),
        "itens_gravados": len(itens_lista),
        "parcelas_geradas": len(titulos_criados),
        "rateios_gravados": len(rateios_lista),
    }


@router.put("/titulos/{id_ref}/editar")
@router.post("/titulos/{id_ref}/editar")
def compat_editar_titulo(
    id_ref: str,
    dados: TituloCompatEdicao,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if dados.cnpj is not None and dados.cnpj.strip() and not validar_documento(dados.cnpj):
        raise HTTPException(status_code=422, detail=f"CNPJ/CPF inválido: {dados.cnpj}")

    tipo_ref, obj_id = _strip_ref_id(id_ref)
    if tipo_ref == "IMPOSTO":
        imp = (
            db.query(TituloImposto)
            .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
            .first()
        )
        if not imp:
            raise HTTPException(status_code=404, detail="Imposto não localizado.")
        if dados.valor is not None:
            imp.valor = to_dec(dados.valor)
        if dados.vencimento:
            imp.dt_vencimento = _parse_date(dados.vencimento, imp.dt_vencimento)
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "EDITAR_IMPOSTO_ERP",
            "titulo_impostos",
            imp.id,
            ip=extrair_ip(request),
        )
        db.commit()
        return {
            "success": True,
            "message": "Guia tributária atualizada com sucesso!",
            "valor_bruto": float(to_dec(imp.valor)),
            "valor_liquido": float(to_dec(imp.valor)),
        }

    titulo = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            or_(Titulo.id == obj_id, Titulo.numero_documento == id_ref, Titulo.numero_tx == id_ref),
        )
        .first()
    )
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não localizado.")

    if dados.numero_doc:
        titulo.numero_documento = dados.numero_doc.strip()[:60]
    if dados.favorecido:
        titulo.favorecido_nome = dados.favorecido.strip()[:200]
    if dados.cnpj is not None and dados.cnpj.strip():
        titulo.favorecido_doc = limpar_documento(dados.cnpj)
    if dados.vencimento:
        dt_v = _parse_date(dados.vencimento)
        if dt_v:
            titulo.dt_vencimento = dt_v
    if dados.data_emissao:
        dt_e = _parse_date(dados.data_emissao)
        if dt_e:
            titulo.dt_emissao = dt_e
    if dados.cod_operacao is not None:
        titulo.cod_operacao = dados.cod_operacao[:120]
    if dados.cnae is not None:
        titulo.cnae = dados.cnae[:40]
    if dados.item_lc116 is not None:
        titulo.item_lc116 = dados.item_lc116[:20]
    if dados.tipo_doc and dados.tipo_doc.strip():
        titulo.tipo_documento = dados.tipo_doc.strip().upper()[:30]
    if dados.descricao is not None:
        titulo.descricao = dados.descricao.strip()
    if dados.historico is not None:
        titulo.observacao = dados.historico.strip()
    elif dados.descricao is not None:
        titulo.observacao = dados.descricao.strip()
    if dados.solicitante is not None:
        titulo.solicitante = dados.solicitante[:120]
    if dados.forma_pgto:
        titulo.forma_pgto = dados.forma_pgto.strip().upper()[:30]
    if dados.linha_dig is not None:
        titulo.cod_barras = dados.linha_dig.strip()[:80]
    if dados.pix_chave is not None:
        titulo.pix_chave = dados.pix_chave.strip() or None
    cat_ou_cc = (dados.ccusto or dados.categoria or "").strip()
    cc_resolvido_label = ""
    if cat_ou_cc:
        cc_obj, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, titulo.empresa_id, cat_ou_cc)
        if cc_obj:
            titulo.centro_custo_id = cc_obj.id
            cc_resolvido_label = cc_obj.nome
        if pc_obj:
            titulo.plano_conta_id = pc_obj.id
            cc_resolvido_label = f"{pc_obj.codigo} - {pc_obj.nome}"
            # Propaga nova categoria para eventuais rateios do título (reflete em Relatórios, DRE e Orçamento)
            db.query(TituloRateio).filter(
                TituloRateio.tenant_id == ctx.tenant_id,
                TituloRateio.titulo_id == titulo.id,
            ).update({"plano_conta_id": pc_obj.id}, synchronize_session=False)
        elif cc_obj:
            titulo.plano_conta_id = None
        if not cc_resolvido_label:
            cc_resolvido_label = cat_ou_cc

    if dados.impostos is not None:
        impostos_existentes = (
            db.query(TituloImposto)
            .filter(TituloImposto.titulo_id == titulo.id, TituloImposto.tenant_id == ctx.tenant_id)
            .all()
        )
        for imp_ex in impostos_existentes:
            if (imp_ex.status or "").upper() != "PAGO":
                db.delete(imp_ex)
        db.flush()
        for imp_novo in dados.impostos:
            v_imp = to_dec(imp_novo.valor)
            if v_imp <= Decimal("0.00"):
                continue
            db.add(
                TituloImposto(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    tipo=(imp_novo.tipo or "IRRF").strip().upper()[:20],
                    aliquota=Decimal(str(imp_novo.aliquota or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                    valor=v_imp,
                    dt_vencimento=_parse_date(imp_novo.dt_venc_imp, titulo.dt_vencimento),
                    status="PENDENTE",
                )
            )
        db.flush()

    impostos_atuais = (
        db.query(TituloImposto)
        .filter(TituloImposto.titulo_id == titulo.id, TituloImposto.tenant_id == ctx.tenant_id)
        .all()
    )
    tot_imp = sum((to_dec(i.valor) for i in impostos_atuais), Decimal("0.00"))
    if dados.valor is not None:
        titulo.valor_bruto = to_dec(dados.valor)
    if dados.valor is not None or dados.impostos is not None:
        titulo.valor_liquido = max(Decimal("0.00"), to_dec(titulo.valor_bruto) - tot_imp)

    if dados.favorecido:
        eh_emv = bool((dados.pix_chave or "").strip().startswith("000201"))
        _upsert_fornecedor_v2(
            db=db,
            tenant_id=ctx.tenant_id,
            razao_social=dados.favorecido,
            cnpj_cpf=dados.cnpj,
            categoria=dados.categoria or dados.ccusto,
            forma_pgto=dados.forma_pgto,
            pix_chave=None if eh_emv else dados.pix_chave,
            dados_banco=dados.dados_banco,
            cod_operacao=dados.cod_operacao,
            cnae=dados.cnae,
            item_lc116=dados.item_lc116,
        )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EDITAR_TITULO_ERP",
        "titulos",
        titulo.id,
        dados_depois={"valor_bruto": str(titulo.valor_bruto), "valor_liquido": str(titulo.valor_liquido)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "message": "Título atualizado com sucesso!",
        "valor_bruto": float(to_dec(titulo.valor_bruto)),
        "valor_liquido": float(to_dec(titulo.valor_liquido)),
        "total_retencoes": float(tot_imp),
        "impostos": [
            {
                "id": im.id,
                "tipo": im.tipo,
                "aliquota": float(im.aliquota or 0),
                "valor": float(to_dec(im.valor)),
                "dt_venc_imp": im.dt_vencimento.isoformat() if im.dt_vencimento else titulo.dt_vencimento.isoformat(),
                "status": im.status or "PENDENTE",
            }
            for im in impostos_atuais
        ],
        "numero_doc": titulo.numero_documento or "",
        "tipo_doc": titulo.tipo_documento or "",
        "favorecido": titulo.favorecido_nome or "",
        "cnpj": titulo.favorecido_doc or "",
        "vencimento": titulo.dt_vencimento.isoformat() if titulo.dt_vencimento else "",
        "forma_pgto": titulo.forma_pgto or "",
        "descricao": titulo.descricao or "",
        "historico": titulo.observacao or "",
        "ccusto": cc_resolvido_label or (dados.ccusto or dados.categoria or ""),
    }


@router.post("/titulos/{id_ref}/baixa")
def compat_baixar_titulo(
    id_ref: str,
    request: Request,
    forcar_baixa: bool = Query(False),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tipo_ref, obj_id = _strip_ref_id(id_ref)
    hoje = date.today()

    if tipo_ref == "IMPOSTO":
        imp = (
            db.query(TituloImposto)
            .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
            .first()
        )
        if not imp:
            raise HTTPException(status_code=404, detail="Imposto não encontrado.")
        novo_status = "PAGO" if (forcar_baixa or imp.status != "PAGO") else "PENDENTE"
        imp.status = novo_status
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "BAIXAR_IMPOSTO_ERP",
            "titulo_impostos",
            imp.id,
            dados_depois={"status": novo_status},
            ip=extrair_ip(request),
        )
        db.commit()
        return {"success": True, "status": "CONCILIADO" if novo_status == "PAGO" else "PENDENTE"}

    titulo = (
        db.query(Titulo)
        .filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id)
        .first()
    )
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    ja_pago = bool(titulo.conciliado) or titulo.status in ("PAGO", "CONCILIADO")
    liquidar = True if forcar_baixa else (not ja_pago)
    if liquidar:
        titulo.status = "PAGO"
        titulo.conciliado = True
        titulo.dt_pagamento = hoje
        titulo.valor_pago = to_dec(titulo.valor_liquido)
    else:
        titulo.status = "PENDENTE"
        titulo.conciliado = False
        titulo.dt_pagamento = None
        titulo.valor_pago = Decimal("0.00")

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "BAIXAR_TITULO_ERP" if liquidar else "ESTORNAR_BAIXA_ERP",
        "titulos",
        titulo.id,
        dados_depois={"status": titulo.status, "conciliado": titulo.conciliado},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "status": "CONCILIADO" if liquidar else "PENDENTE"}


@router.delete("/titulos/{id_ref}")
def compat_excluir_titulo(
    id_ref: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tipo_ref, obj_id = _strip_ref_id(id_ref)
    if tipo_ref == "IMPOSTO":
        imp = (
            db.query(TituloImposto)
            .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
            .first()
        )
        if not imp:
            raise HTTPException(status_code=404, detail="Guia tributária não localizada.")
        db.delete(imp)
        registrar_audit_v2(db, ctx.tenant_id, ctx.usuario, "EXCLUIR_IMPOSTO_ERP", "titulo_impostos", obj_id, ip=extrair_ip(request))
        db.commit()
        return {"success": True, "message": "Guia tributária excluída com sucesso."}

    titulo = db.query(Titulo).filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não localizado.")

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_TITULO_ERP",
        "titulos",
        titulo.id,
        dados_antes={"numero_documento": titulo.numero_documento, "valor_bruto": str(titulo.valor_bruto)},
        ip=extrair_ip(request),
    )
    _reverter_previsoes_por_titulos(db, ctx.tenant_id, [titulo.id])
    db.delete(titulo)
    db.commit()
    return {"success": True, "message": "Título excluído com sucesso."}


@router.post("/titulos/excluir-lote")
def compat_excluir_titulos_lote(
    payload: dict[str, Any],
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw_ids = payload.get("ids") or payload.get("id_refs") or []
    if not isinstance(raw_ids, list):
        raise HTTPException(status_code=400, detail="Lista de IDs inválida.")

    ids_unicos: list[str] = []
    vistos: set[str] = set()
    for item in raw_ids:
        val = str(item or "").strip()
        if val and val not in vistos:
            vistos.add(val)
            ids_unicos.append(val)

    if not ids_unicos:
        raise HTTPException(status_code=400, detail="Informe ao menos 1 título para excluir em lote.")
    if len(ids_unicos) > 500:
        raise HTTPException(status_code=400, detail="Limite máximo de 500 títulos por exclusão em lote.")

    excluidos_titulos: list[str] = []
    excluidos_impostos: list[str] = []
    amostra_docs: list[str] = []
    nao_encontrados = 0

    for id_ref in ids_unicos:
        tipo_ref, obj_id = _strip_ref_id(id_ref)
        if tipo_ref == "IMPOSTO":
            imp = (
                db.query(TituloImposto)
                .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
                .first()
            )
            if not imp:
                nao_encontrados += 1
                continue
            excluidos_impostos.append(imp.id)
            if len(amostra_docs) < 20:
                amostra_docs.append(f"IMP:{imp.tipo_imposto or imp.numero_documento or imp.id}")
            db.delete(imp)
        else:
            titulo = (
                db.query(Titulo)
                .filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id)
                .first()
            )
            if not titulo:
                nao_encontrados += 1
                continue
            excluidos_titulos.append(titulo.id)
            if len(amostra_docs) < 20:
                amostra_docs.append(str(titulo.numero_documento or titulo.id))
            db.delete(titulo)

    total_excluidos = len(excluidos_titulos) + len(excluidos_impostos)
    if excluidos_titulos:
        _reverter_previsoes_por_titulos(db, ctx.tenant_id, excluidos_titulos)
    if total_excluidos > 0:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "EXCLUIR_TITULOS_LOTE_ERP",
            "titulos",
            f"lote:{total_excluidos}",
            dados_antes={
                "qtd_titulos": len(excluidos_titulos),
                "qtd_impostos": len(excluidos_impostos),
                "amostra_docs": amostra_docs[:20],
            },
            ip=extrair_ip(request),
        )
    db.commit()
    return {
        "success": True,
        "excluidos": total_excluidos,
        "nao_encontrados": nao_encontrados,
    }


@router.post("/titulos/alterar-lote")
def compat_alterar_titulos_lote(
    payload: dict[str, Any],
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw_ids = payload.get("ids") or payload.get("id_refs") or []
    if not isinstance(raw_ids, list):
        raise HTTPException(status_code=400, detail="Lista de IDs inválida.")

    ids_unicos: list[str] = []
    vistos: set[str] = set()
    for item in raw_ids:
        val = str(item or "").strip()
        if val and val not in vistos:
            vistos.add(val)
            ids_unicos.append(val)

    if not ids_unicos:
        raise HTTPException(status_code=400, detail="Selecione ao menos 1 título para alterar em lote.")
    if len(ids_unicos) > 500:
        raise HTTPException(status_code=400, detail="Limite máximo de 500 títulos por alteração em lote.")

    dt_venc_raw = str(payload.get("dt_vencimento") or "").strip()
    dt_emis_raw = str(payload.get("dt_emissao") or "").strip()
    forma_pgto = str(payload.get("forma_pgto") or "").strip().upper()[:30]
    ccusto_raw = str(payload.get("centro_custo") or "").strip()
    solicitante = str(payload.get("solicitante") or "").strip()[:120]
    obs_anexar = str(payload.get("observacao_anexar") or "").strip()

    dt_venc = _parse_date(dt_venc_raw) if dt_venc_raw else None
    dt_emis = _parse_date(dt_emis_raw) if dt_emis_raw else None

    if not any([dt_venc, dt_emis, forma_pgto, ccusto_raw, solicitante, obs_anexar]):
        raise HTTPException(status_code=400, detail="Informe ao menos um campo para alterar em lote.")

    alterados = 0
    nao_encontrados = 0
    amostra_docs: list[str] = []

    for id_ref in ids_unicos:
        tipo_ref, obj_id = _strip_ref_id(id_ref)
        if tipo_ref == "IMPOSTO":
            imp = (
                db.query(TituloImposto)
                .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
                .first()
            )
            if not imp:
                nao_encontrados += 1
                continue
            if dt_venc:
                imp.dt_vencimento = dt_venc
            alterados += 1
            if len(amostra_docs) < 20:
                amostra_docs.append(f"IMP:{imp.tipo_imposto or imp.numero_documento or imp.id}")
        else:
            titulo = (
                db.query(Titulo)
                .filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id)
                .first()
            )
            if not titulo:
                nao_encontrados += 1
                continue
            if dt_venc:
                titulo.dt_vencimento = dt_venc
            if dt_emis:
                titulo.dt_emissao = dt_emis
            if forma_pgto:
                titulo.forma_pgto = forma_pgto
            if solicitante:
                titulo.solicitante = solicitante
            if ccusto_raw:
                cc_obj, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, titulo.empresa_id, ccusto_raw)
                if cc_obj:
                    titulo.centro_custo_id = cc_obj.id
                if pc_obj:
                    titulo.plano_conta_id = pc_obj.id
                    db.query(TituloRateio).filter(
                        TituloRateio.tenant_id == ctx.tenant_id,
                        TituloRateio.titulo_id == titulo.id,
                    ).update({"plano_conta_id": pc_obj.id}, synchronize_session=False)
                elif cc_obj:
                    titulo.plano_conta_id = None
            if obs_anexar:
                titulo.observacao = f"{titulo.observacao} | {obs_anexar}".strip(" |") if titulo.observacao else obs_anexar
            alterados += 1
            if len(amostra_docs) < 20:
                amostra_docs.append(str(titulo.numero_documento or titulo.id))

    if alterados > 0:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "ALTERAR_TITULOS_LOTE_ERP",
            "titulos",
            f"lote:{alterados}",
            dados_depois={
                "alterados": alterados,
                "dt_vencimento": dt_venc.isoformat() if dt_venc else None,
                "dt_emissao": dt_emis.isoformat() if dt_emis else None,
                "forma_pgto": forma_pgto or None,
                "centro_custo": ccusto_raw or None,
                "solicitante": solicitante or None,
                "amostra_docs": amostra_docs,
            },
            ip=extrair_ip(request),
        )
    db.commit()
    return {
        "success": True,
        "alterados": alterados,
        "nao_encontrados": nao_encontrados,
    }


@router.get("/titulos/duplicados")
def compat_listar_titulos_duplicados(
    dt_vencimento: Optional[str] = Query(None),
    modo: str = Query(default="EXATO"),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    q = db.query(Titulo).filter(
        Titulo.tenant_id == ctx.tenant_id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.conciliado.is_(False),
        ~Titulo.status.in_(["PAGO", "CONCILIADO", "CANCELADO"]),
    )
    if dt_vencimento:
        dt_f = _parse_date(dt_vencimento)
        if dt_f:
            q = q.filter(Titulo.dt_vencimento == dt_f)

    rows = q.order_by(Titulo.dt_vencimento.asc(), Titulo.criado_em.asc(), Titulo.id.asc()).all()

    def _norm_fav(nome: str, doc: str) -> str:
        n = re.sub(r"[^A-Z0-9]+", " ", (nome or "").upper()).strip()
        if n:
            return " ".join(n.split()[:3])
        return limpar_documento(doc or "")

    def _norm_doc(num: str) -> str:
        s = re.sub(r"\(\s*1\s*/\s*1\s*\)", "", (num or "").upper())
        return re.sub(r"[^A-Z0-9]+", "", s)

    modo_flex = (modo or "EXATO").strip().upper() == "FLEXIVEL"
    lojas_disc = ("HORTO", "SDB", "BARRA", "PASEO", "VILAS", "MATRIZ", "SOLAR", "ATELIER")
    grupos_map: dict[tuple, list[Titulo]] = {}
    for t in rows:
        fav_key = _norm_fav(t.favorecido_nome or "", t.favorecido_doc or "")
        num_key = "*" if modo_flex else _norm_doc(t.numero_documento or "")
        if not fav_key or (not modo_flex and not num_key):
            continue
        desc_disc = ""
        if (t.tipo_documento or "").strip().upper() in ("FATURA", "CONTRATO"):
            txt_u = f"{t.descricao or ''} {t.observacao or ''}".upper()
            achadas = [lj for lj in lojas_disc if lj in txt_u]
            if achadas:
                desc_disc = "|".join(sorted(achadas))
            else:
                desc_disc = re.sub(r"[^A-Z0-9]+", " ", (t.descricao or "").upper()).strip()[:40]
        chave = (fav_key, num_key, t.dt_vencimento.isoformat() if t.dt_vencimento else "", round(float(t.valor_liquido or 0), 2), desc_disc)
        grupos_map.setdefault(chave, []).append(t)

    grupos_out = []
    ids_remover: list[str] = []
    total_remover = 0.0
    for (_, _, dt_iso, val_num, _), lista in grupos_map.items():
        if len(lista) < 2:
            continue
        manter = lista[0]
        extras = lista[1:]
        for ex in extras:
            ids_remover.append(f"NOTA_{ex.id}")
            total_remover += val_num
        docs_list = [str(x.numero_documento or "-") for x in lista]
        grupos_out.append({
            "fornecedor": manter.favorecido_nome,
            "cnpj": manter.favorecido_doc or "",
            "numero_doc": " | ".join(dict.fromkeys(docs_list)),
            "dt_vencimento": dt_iso,
            "valor": val_num,
            "qtd_total": len(lista),
            "qtd_remover": len(extras),
            "manter_id": f"NOTA_{manter.id}",
            "remover_ids": [f"NOTA_{x.id}" for x in extras],
        })

    return {
        "grupos": grupos_out,
        "qtd_grupos": len(grupos_out),
        "qtd_remover": len(ids_remover),
        "total_remover": round(total_remover, 2),
        "ids_remover": ids_remover,
    }


MICROVIX_FATURAS_HEADERS = [
    "Empresa",
    "Fornecedor",
    "Número documento",
    "Série documento",
    "Emissão",
    "Vencimento",
    "Lançamento",
    "Número da parcela",
    "Total de parcelas",
    "Valor da fatura",
    "Observação",
    "Histórico contábil",
    "Conta Fluxo",
    "Fatura origem importação",
    "Centro de custo",
    "Código Microvix",
    "Forma de Pagamento",
    "Categoria Financeira",
]


class MicrovixExportRequest(BaseModel):
    titulo_ids: List[str] = []
    empresa_override: Optional[str] = ""
    serie_padrao: Optional[str] = ""
    historico_contabil: Optional[str] = ""
    conta_fluxo: Optional[str] = ""
    modo_centro_custo: str = "BRANCO"  # BRANCO | JR | FIXO
    centro_custo_fixo: Optional[str] = ""
    modo_forma_pgto: str = "BRANCO"  # BRANCO | JR | FIXO
    forma_pgto_fixa: Optional[str] = ""
    modo_categoria: str = "BRANCO"  # BRANCO | JR | FIXO
    categoria_fixa: Optional[str] = ""
    preencher_origem: bool = False
    expandir_rateios: bool = False
    usar_valor_bruto: bool = False


def _formatar_doc_microvix(doc: Optional[str]) -> str:
    digits = limpar_documento(doc or "")
    if len(digits) == 14:
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    if len(digits) == 11:
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"
    return (doc or "").strip()


_MICROVIX_MAX_DOC_NUM = 2_147_483_647


def _extrair_parcela_microvix(numero_doc: Optional[str]) -> tuple[str, int, int]:
    raw = (numero_doc or "").strip()
    m = re.match(r"^(.*?)\s*\((\d+)\s*/\s*(\d+)\)$", raw)
    if m:
        base = m.group(1).strip() or raw
        return base, max(1, int(m.group(2))), max(1, int(m.group(3)))
    return raw, 1, 1


def _normalizar_numero_doc_microvix(
    base_doc: str,
    dt_ref: date,
    fallback_seed: str,
    chave_dup: tuple[str, str, str, int],
    usados: set[tuple[str, str, str, int, int]],
) -> tuple[int, bool]:
    """Converte o documento para inteiro positivo <= 2.147.483.647 e único por fornecedor/série/parcela."""
    raw = (base_doc or "").strip()
    digs = re.sub(r"\D", "", raw)
    alterado = not (raw.isdigit() and 1 <= int(raw) <= _MICROVIX_MAX_DOC_NUM)

    if digs:
        digs_trunc = digs[-9:] if len(digs) > 9 else digs
        n = int(digs_trunc)
        if n <= 0 or n > _MICROVIX_MAX_DOC_NUM:
            n = int(digs[-8:] or "1") or 1
    else:
        digest = int(hashlib.sha1(fallback_seed.encode("utf-8")).hexdigest()[:4], 16) % 900 + 100
        n = int(f"{dt_ref.strftime('%y%m%d')}{digest}")
        alterado = True

    n = max(1, min(n, _MICROVIX_MAX_DOC_NUM))
    while (chave_dup[0], chave_dup[1], chave_dup[2], chave_dup[3], n) in usados:
        alterado = True
        n = 1 if n >= _MICROVIX_MAX_DOC_NUM else n + 1

    usados.add((chave_dup[0], chave_dup[1], chave_dup[2], chave_dup[3], n))
    return n, alterado


@router.post("/titulos/exportar-microvix")
def compat_exportar_microvix_xlsx(
    req: MicrovixExportRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    ids_limpos: list[str] = []
    vistos: set[str] = set()
    for ref in req.titulo_ids or []:
        tipo_ref, obj_id = _strip_ref_id(str(ref or "").strip())
        if tipo_ref == "IMPOSTO" or not obj_id or obj_id in vistos:
            continue
        vistos.add(obj_id)
        ids_limpos.append(obj_id)

    if not ids_limpos:
        raise HTTPException(status_code=400, detail="Selecione ao menos 1 título válido para exportar.")

    titulos_db = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(ids_limpos))
        .all()
    )
    if not titulos_db:
        raise HTTPException(status_code=404, detail="Nenhum título encontrado neste workspace para exportar.")

    by_id = {t.id: t for t in titulos_db}
    titulos_ord = [by_id[tid] for tid in ids_limpos if tid in by_id]

    emp_map = {
        e.id: e
        for e in db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id).all()
    }
    cc_map = {
        c.id: c.nome
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    }
    planos_db = db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()
    pc_map = {p.id: f"{p.codigo} - {p.nome}" for p in planos_db}
    pc_by_code = {str(p.codigo).strip(): f"{p.codigo} - {p.nome}" for p in planos_db}

    rateios_map: dict[str, list[TituloRateio]] = {}
    if req.expandir_rateios:
        for r in (
            db.query(TituloRateio)
            .filter(TituloRateio.tenant_id == ctx.tenant_id, TituloRateio.titulo_id.in_(ids_limpos))
            .all()
        ):
            rateios_map.setdefault(r.titulo_id, []).append(r)

    wb = Workbook()
    ws = wb.active
    ws.title = "Faturas"

    header_font = Font(bold=True, color="0F172A")
    header_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    ws.append(MICROVIX_FATURAS_HEADERS)
    for col_idx in range(1, len(MICROVIX_FATURAS_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    emp_override = (req.empresa_override or "").strip()
    serie_val = (req.serie_padrao or "").strip()
    hist_val = (req.historico_contabil or "").strip()
    conta_fluxo_val = (req.conta_fluxo or "").strip()
    if not hist_val or not conta_fluxo_val:
        faltando = []
        if not conta_fluxo_val:
            faltando.append("Conta Fluxo")
        if not hist_val:
            faltando.append("Histórico contábil")
        raise HTTPException(
            status_code=422,
            detail=f"O Linx Microvix exige o preenchimento obrigatório de: {', '.join(faltando)}.",
        )
    modo_cc = (req.modo_centro_custo or "BRANCO").strip().upper()
    cc_fixo = (req.centro_custo_fixo or "").strip()
    modo_forma = (req.modo_forma_pgto or "BRANCO").strip().upper()
    forma_fixa = (req.forma_pgto_fixa or "").strip()
    modo_cat = (req.modo_categoria or "BRANCO").strip().upper()
    cat_fixa = (req.categoria_fixa or "").strip()

    usados_doc: set[tuple[str, str, str, int, int]] = set()
    row_num = 2
    for t in titulos_ord:
        emp = emp_map.get(t.empresa_id or "")
        empresa_doc = emp_override or _formatar_doc_microvix(emp.cnpj if emp else "")
        fornecedor_doc = _formatar_doc_microvix(t.favorecido_doc) or (t.favorecido_nome or "").strip()
        base_doc, num_parc, tot_parc = _extrair_parcela_microvix(t.numero_documento or t.numero_tx)

        dt_emissao_ref = t.dt_emissao or date.today()
        dt_emissao_str = dt_emissao_ref.strftime("%d/%m/%Y")
        dt_venc_str = (t.dt_vencimento or dt_emissao_ref).strftime("%d/%m/%Y")
        criado_dt = getattr(t, "criado_em", None)
        dt_lanc = criado_dt.date() if isinstance(criado_dt, datetime) else dt_emissao_ref
        dt_lanc_str = dt_lanc.strftime("%d/%m/%Y")

        num_doc_int, doc_alterado = _normalizar_numero_doc_microvix(
            base_doc=base_doc,
            dt_ref=dt_emissao_ref,
            fallback_seed=f"{t.id}:{base_doc}",
            chave_dup=(empresa_doc, fornecedor_doc, serie_val, num_parc),
            usados=usados_doc,
        )

        cat_jr = pc_map.get(t.plano_conta_id or "") or cc_map.get(t.centro_custo_id or "") or ""
        cc_jr = cc_map.get(t.centro_custo_id or "") or ""
        forma_jr = (t.forma_pgto or "").strip()
        obs_base = (t.descricao or t.observacao or "").strip()
        if doc_alterado and base_doc and f"[Doc: {base_doc}]" not in obs_base:
            obs_base = f"{obs_base} [Doc: {base_doc}]".strip()
        obs_base = obs_base[:300]
        origem_val = (t.numero_tx or f"NOTA_{t.id}") if req.preencher_origem else ""

        rats_t = rateios_map.get(t.id, []) if req.expandir_rateios else []
        if rats_t:
            slices = []
            for r in rats_t:
                cat_r = _rotulo_categoria_rateio(r, pc_map, pc_by_code, cc_map, cat_jr)
                cc_r = cc_map.get(r.centro_custo_id or "") or cc_jr
                extra_obs = (r.observacao or r.rubrica or "").strip()
                obs_r = f"{obs_base} | {extra_obs}".strip(" |")[:300] if extra_obs else obs_base
                slices.append((to_dec(r.valor), obs_r, cc_r, cat_r))
        else:
            val_t = to_dec(t.valor_bruto) if req.usar_valor_bruto else to_dec(t.valor_liquido)
            slices = [(val_t, obs_base, cc_jr, cat_jr)]

        for val_dec, obs_item, cc_item, cat_item in slices:
            if val_dec <= Decimal("0.00"):
                continue
            cc_final = cc_fixo if modo_cc == "FIXO" else (cc_item if modo_cc == "JR" else "")
            forma_final = forma_fixa if modo_forma == "FIXO" else (forma_jr if modo_forma == "JR" else "")
            cat_final = cat_fixa if modo_cat == "FIXO" else (cat_item if modo_cat == "JR" else "")

            val_float = float(val_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            ws.append([
                empresa_doc,
                fornecedor_doc,
                num_doc_int,
                serie_val,
                dt_emissao_str,
                dt_venc_str,
                dt_lanc_str,
                num_parc,
                tot_parc,
                val_float,
                obs_item,
                hist_val,
                conta_fluxo_val,
                origem_val,
                cc_final,
                "",
                forma_final,
                cat_final,
            ])
            ws.cell(row=row_num, column=3).number_format = "0"
            ws.cell(row=row_num, column=10).number_format = "#,##0.00"
            row_num += 1

    # Ajuste automático de largura das colunas para facilitar conferência antes de importar
    for idx_col, hdr in enumerate(MICROVIX_FATURAS_HEADERS, start=1):
        col_letter = ws.cell(row=1, column=idx_col).coordinate[:-1]
        max_len = len(hdr)
        for r_i in range(2, row_num):
            v = ws.cell(row=r_i, column=idx_col).value
            if v is not None:
                max_len = max(max_len, min(len(str(v)), 48))
        ws.column_dimensions[col_letter].width = max(max_len + 3, 14)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_MICROVIX_XLSX",
        "titulos",
        f"lote:{row_num - 2}",
        dados_depois={"qtd_titulos": len(titulos_ord), "qtd_linhas": row_num - 2},
        ip=extrair_ip(request),
    )
    db.commit()

    fname = f"Importacao_Faturas_Microvix_{date.today().isoformat()}.xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ---------------------------------------------------------------------------
# DESPESAS FIXAS / PREVISÕES
# ---------------------------------------------------------------------------

def _reverter_previsoes_por_titulos(db: Session, tenant_id: str, titulo_ids: list[str]) -> int:
    ids_limpos = [str(tid).strip() for tid in titulo_ids if tid and str(tid).strip()]
    if not ids_limpos:
        return 0
    recs = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.tenant_id == tenant_id,
            DespesaRecorrente.ativo.is_(True),
            DespesaRecorrente.titulo_efetivado_id.in_(ids_limpos),
        )
        .all()
    )
    for rec in recs:
        rec.status = "PREVISAO"
        rec.titulo_efetivado_id = None
    return len(recs)


def _norm_fav_prev(nome: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", (nome or "").upper()).split()[:3])


def _serializar_previsao_erp(
    r: DespesaRecorrente,
    cc_map: dict[str, str],
    hoje: date,
    titulo_vinc: Optional[Titulo] = None,
) -> dict:
    dia = min(max(1, r.dia_vencimento), 28)
    dt_venc = r.data_vencimento or date(hoje.year, hoje.month, dia)
    status_norm = "EFETIVADA" if (r.status or "").strip().upper() == "EFETIVADA" else "PREVISAO"
    if titulo_vinc is not None:
        pago = bool(titulo_vinc.conciliado) or titulo_vinc.status in ("PAGO", "CONCILIADO")
        tit_status = "CONCILIADO" if pago else "ABERTO"
        tit_venc = titulo_vinc.dt_vencimento.isoformat() if titulo_vinc.dt_vencimento else ""
        tit_existe = True
    else:
        tit_status = ""
        tit_venc = ""
        tit_existe = False

    return {
        "id": r.id,
        "loteRecorrencia": r.lote_recorrencia or "",
        "nome": r.nome,
        "favorecido": r.favorecido_nome or r.nome,
        "cnpj": r.favorecido_cnpj or "",
        "mesRef": r.mes_ref or f"{dt_venc.month:02d}/{dt_venc.year}",
        "vencimento": dt_venc.isoformat(),
        "valor": float(to_dec(r.valor_estimado)),
        "tipoValor": r.tipo_valor,
        "ccusto": r.ccusto_nome or cc_map.get(r.centro_custo_id or "") or "Geral",
        "status": status_norm,
        "obs": r.obs or r.indice_reajuste or "",
        "titulo_efetivado_id": (titulo_vinc.id if titulo_vinc else (r.titulo_efetivado_id or "")),
        "titulo_existe": tit_existe,
        "titulo_vencimento": tit_venc,
        "titulo_status": tit_status,
    }


@router.get("/previsoes")
def compat_listar_previsoes(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    recs = (
        db.query(DespesaRecorrente)
        .filter(DespesaRecorrente.tenant_id == ctx.tenant_id, DespesaRecorrente.ativo.is_(True))
        .order_by(DespesaRecorrente.data_vencimento.asc(), DespesaRecorrente.dia_vencimento.asc())
        .all()
    )
    garantir_seed_plano_contas_padrao(db, ctx.tenant_id)
    cc_map = {c.id: c.nome for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()}

    tits_all = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "PAGAR")
        .all()
    )
    tits_by_id: dict[str, Titulo] = {t.id: t for t in tits_all}
    consumidos: set[str] = set()
    vinculos_por_prev: dict[str, Optional[Titulo]] = {}

    # 1ª passada: vínculo direto por titulo_efetivado_id
    for r in recs:
        if (r.status or "").strip().upper() != "EFETIVADA":
            continue
        tid = (r.titulo_efetivado_id or "").strip()
        if tid and tid in tits_by_id:
            vinculos_por_prev[r.id] = tits_by_id[tid]
            consumidos.add(tid)

    # 2ª passada: fallback 1-para-1 para previsões efetivadas sem titulo_efetivado_id gravado
    hoje = date.today()
    for r in recs:
        if (r.status or "").strip().upper() != "EFETIVADA" or r.id in vinculos_por_prev:
            continue
        dia = min(max(1, r.dia_vencimento), 28)
        dt_r = r.data_vencimento or date(hoje.year, hoje.month, dia)
        r_cnpj = limpar_documento(r.favorecido_cnpj or "")
        r_fav = _norm_fav_prev(r.favorecido_nome or r.nome or "")
        r_val = float(to_dec(r.valor_estimado))
        r_nome_up = (r.nome or "").strip().upper()

        melhor_t: Optional[Titulo] = None
        melhor_score = -1
        for t in tits_all:
            if t.id in consumidos:
                continue
            t_val = float(to_dec(t.valor_liquido or t.valor_bruto))
            if abs(t_val - r_val) > 0.05:
                continue
            if not t.dt_vencimento or (t.dt_vencimento.year, t.dt_vencimento.month) != (dt_r.year, dt_r.month):
                continue
            t_cnpj = limpar_documento(t.favorecido_doc or "")
            t_fav = _norm_fav_prev(t.favorecido_nome or "")
            cnpj_ok = bool(r_cnpj and t_cnpj and r_cnpj == t_cnpj)
            fav_ok = bool(r_fav and t_fav and (r_fav == t_fav or r_fav.split()[0] == t_fav.split()[0]))
            if not (cnpj_ok or fav_ok):
                continue
            score = 1
            if r_nome_up and r_nome_up in f"{t.descricao or ''} {t.observacao or ''}".upper():
                score += 10
            if t.dt_vencimento == dt_r:
                score += 2
            if score > melhor_score:
                melhor_score = score
                melhor_t = t

        if melhor_t is not None:
            consumidos.add(melhor_t.id)
        vinculos_por_prev[r.id] = melhor_t

    previsoes = [_serializar_previsao_erp(r, cc_map, hoje, vinculos_por_prev.get(r.id)) for r in recs]
    previsoes.sort(key=lambda p: p.get("vencimento") or "9999-99-99")
    return {"success": True, "total": len(previsoes), "previsoes": previsoes}


def _criar_registro_previsao(
    db: Session,
    tenant_id: str,
    emp_id: str,
    prev: PrevisaoCompatEntrada,
) -> DespesaRecorrente:
    cc_obj, pc_obj = _resolver_plano_e_ccusto(db, tenant_id, emp_id, prev.ccusto)
    dt_v = _parse_date(prev.vencimento, date.today()) or date.today()
    cnpj_clean = limpar_documento(prev.cnpj) if prev.cnpj else ""
    return DespesaRecorrente(
        tenant_id=tenant_id,
        empresa_id=emp_id,
        centro_custo_id=cc_obj.id if cc_obj else None,
        plano_conta_id=pc_obj.id if pc_obj else None,
        nome=prev.nome.strip()[:180],
        tipo_valor=(prev.tipoValor or "FIXO").strip().upper()[:20],
        valor_estimado=to_dec(prev.valor),
        periodicidade="MENSAL",
        dia_vencimento=dt_v.day,
        indice_reajuste=(prev.obs or "")[:20] or None,
        lote_recorrencia=(prev.loteRecorrencia or "")[:64] or None,
        favorecido_nome=(prev.favorecido or prev.nome).strip()[:200],
        favorecido_cnpj=(cnpj_clean or prev.cnpj or "").strip()[:20] or None,
        mes_ref=(prev.mesRef or f"{dt_v.month:02d}/{dt_v.year}").strip()[:16],
        data_vencimento=dt_v,
        ccusto_nome=(prev.ccusto or "Geral").strip()[:150],
        obs=(prev.obs or "").strip()[:300] or None,
        status="PREVISAO",
        ativo=True,
    )


@router.post("/previsoes")
def compat_criar_previsao(
    prev: PrevisaoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    rec = _criar_registro_previsao(db, ctx.tenant_id, emp.id, prev)
    db.add(rec)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_depois={"nome": rec.nome, "mes_ref": rec.mes_ref, "valor": str(rec.valor_estimado)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id}


@router.post("/previsoes/lote")
def compat_criar_previsoes_lote(
    lote: PrevisaoLoteCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not lote.itens:
        raise HTTPException(status_code=400, detail="Informe ao menos uma previsão no lote.")
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    criados = []
    for item in lote.itens:
        rec = _criar_registro_previsao(db, ctx.tenant_id, emp.id, item)
        db.add(rec)
        db.flush()
        criados.append(rec.id)

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_PREVISOES_LOTE_ERP",
        "despesas_recorrentes",
        criados[0],
        dados_depois={"qtd": len(criados), "nome": lote.itens[0].nome, "ids": criados},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "qtd": len(criados), "ids": criados}


@router.post("/previsoes/{prev_id}/efetivar")
def compat_efetivar_previsao(
    prev_id: str,
    req: PrevisaoEfetivarCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    rec = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.id == prev_id,
            DespesaRecorrente.tenant_id == ctx.tenant_id,
            DespesaRecorrente.ativo.is_(True),
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Previsão não localizada neste workspace.")

    antes = {"status": rec.status, "valor_estimado": str(rec.valor_estimado)}
    rec.status = "EFETIVADA"
    if req.valor_real is not None and req.valor_real > 0:
        rec.valor_estimado = to_dec(req.valor_real)
    if req.titulo_id and req.titulo_id.strip():
        rec.titulo_efetivado_id = req.titulo_id.strip()[:36]

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EFETIVAR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_antes=antes,
        dados_depois={
            "status": rec.status,
            "valor_estimado": str(rec.valor_estimado),
            "titulo_efetivado_id": rec.titulo_efetivado_id,
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id, "status": rec.status, "valor": float(to_dec(rec.valor_estimado))}


@router.post("/previsoes/{prev_id}/reabrir")
def compat_reabrir_previsao(
    prev_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    rec = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.id == prev_id,
            DespesaRecorrente.tenant_id == ctx.tenant_id,
            DespesaRecorrente.ativo.is_(True),
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Previsão não localizada neste workspace.")

    antes = {"status": rec.status, "titulo_efetivado_id": rec.titulo_efetivado_id}
    rec.status = "PREVISAO"
    rec.titulo_efetivado_id = None

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "REABRIR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_antes=antes,
        dados_depois={"status": "PREVISAO"},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id, "status": rec.status}


@router.delete("/previsoes/{prev_id}")
def compat_excluir_previsao(
    prev_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    rec = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.id == prev_id,
            DespesaRecorrente.tenant_id == ctx.tenant_id,
            DespesaRecorrente.ativo.is_(True),
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Previsão não localizada neste workspace.")

    rec.ativo = False
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_antes={"nome": rec.nome, "mes_ref": rec.mes_ref, "status": rec.status},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id}


@router.delete("/previsoes")
def compat_limpar_previsoes(
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    recs = (
        db.query(DespesaRecorrente)
        .filter(DespesaRecorrente.tenant_id == ctx.tenant_id, DespesaRecorrente.ativo.is_(True))
        .all()
    )
    qtd = len(recs)
    for rec in recs:
        rec.ativo = False
    if qtd > 0:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "LIMPAR_PREVISOES_ERP",
            "despesas_recorrentes",
            ctx.tenant_id,
            dados_antes={"qtd": qtd},
            ip=extrair_ip(request),
        )
    db.commit()
    return {"success": True, "removidas": qtd}


# ---------------------------------------------------------------------------
# ADIANTAMENTOS
# ---------------------------------------------------------------------------

@router.get("/adiantamentos")
def compat_listar_adiantamentos(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    ads = (
        db.query(Adiantamento)
        .filter(Adiantamento.tenant_id == ctx.tenant_id)
        .order_by(Adiantamento.data_liberacao.desc())
        .all()
    )
    comps = (
        db.query(AdiantamentoComprovante)
        .filter(AdiantamentoComprovante.tenant_id == ctx.tenant_id)
        .all()
    )
    comps_map: dict[str, list] = {}
    for c in comps:
        comps_map.setdefault(c.adiantamento_id, []).append(c)

    garantir_seed_plano_contas_padrao(db, ctx.tenant_id)
    cc_map = {c.id: c.nome for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()}
    lista = []
    for a in ads:
        gastos = comps_map.get(a.id, [])
        tot_gastos = sum((to_dec(g.valor) for g in gastos), Decimal("0.00"))
        saldo = to_dec(a.valor_concedido) - tot_gastos
        lista.append({
            "id": a.id,
            "solicitante": a.solicitante,
            "ccusto": cc_map.get(a.centro_custo_id or "") or "Geral",
            "dataLib": a.data_liberacao.isoformat(),
            "valor": float(to_dec(a.valor_concedido)),
            "forma": a.forma,
            "motivo": a.motivo or "",
            "status": a.status,
            "dataFechamento": a.data_fechamento.isoformat() if a.data_fechamento else None,
            "totalComprovado": float(tot_gastos),
            "saldo": float(saldo),
            "gastos": [
                {
                    "id": g.id,
                    "data": g.data_gasto.isoformat(),
                    "tipo": g.tipo_doc,
                    "desc": g.descricao,
                    "valor": float(to_dec(g.valor)),
                }
                for g in gastos
            ],
        })
    return {"success": True, "total": len(lista), "adiantamentos": lista}


@router.post("/adiantamentos")
def compat_criar_adiantamento(
    ad: AdiantamentoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    cc_obj, _ = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, ad.ccusto)
    dt_lib = _parse_date(ad.data, date.today()) or date.today()
    novo = Adiantamento(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        centro_custo_id=cc_obj.id if cc_obj else None,
        solicitante=ad.solicitante.strip()[:150],
        data_liberacao=dt_lib,
        valor_concedido=to_dec(ad.valor),
        forma=(ad.forma or "PIX").strip().upper()[:30],
        motivo=ad.motivo,
        status="ABERTO",
    )
    db.add(novo)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_ADIANTAMENTO_ERP",
        "adiantamentos",
        novo.id,
        dados_depois={"solicitante": novo.solicitante, "valor": str(novo.valor_concedido)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": novo.id}


@router.post("/adiantamentos/comprovantes")
def compat_lancar_comprovante(
    comp: ComprovanteCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    ad = (
        db.query(Adiantamento)
        .filter(Adiantamento.id == str(comp.adiantamento_id), Adiantamento.tenant_id == ctx.tenant_id)
        .first()
    )
    if not ad:
        raise HTTPException(status_code=404, detail="Adiantamento não encontrado.")
    novo = AdiantamentoComprovante(
        tenant_id=ctx.tenant_id,
        adiantamento_id=ad.id,
        data_gasto=_parse_date(comp.data, date.today()) or date.today(),
        tipo_doc=comp.tipo.strip().upper()[:40],
        descricao=comp.descricao.strip()[:255],
        valor=to_dec(comp.valor),
    )
    db.add(novo)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LANCAR_COMPROVANTE_ERP",
        "adiantamento_comprovantes",
        novo.id,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": novo.id}


@router.post("/adiantamentos/{ad_id}/fechar")
def compat_fechar_adiantamento(
    ad_id: str,
    fechamento: FechamentoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    ad = (
        db.query(Adiantamento)
        .filter(Adiantamento.id == ad_id, Adiantamento.tenant_id == ctx.tenant_id)
        .first()
    )
    if not ad:
        raise HTTPException(status_code=404, detail="Adiantamento não encontrado.")
    hoje = date.today()
    status_final = f"QUITADO_{fechamento.tipo_fechamento.upper()}"[:30]
    ad.status = status_final
    ad.data_fechamento = hoje

    if fechamento.gerar_reembolso_cp and fechamento.saldo < 0:
        dif = to_dec(abs(fechamento.saldo))
        db.add(
            Titulo(
                tenant_id=ctx.tenant_id,
                empresa_id=ad.empresa_id,
                centro_custo_id=ad.centro_custo_id,
                tipo_movimento="PAGAR",
                tipo_documento="DESPESA_INTERNA",
                numero_tx=f"REEMB_{ad.id[:8]}",
                numero_documento=f"REEMB-{ad.id[:6].upper()}",
                favorecido_nome=ad.solicitante,
                dt_emissao=hoje,
                dt_vencimento=hoje,
                valor_bruto=dif,
                valor_liquido=dif,
                status="PENDENTE",
                forma_pgto="PIX",
                observacao=f"Reembolso de saldo complementar do adiantamento #{ad.id[:8]}",
            )
        )
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "FECHAR_ADIANTAMENTO_ERP",
        "adiantamentos",
        ad.id,
        dados_depois={"status": status_final},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "status": status_final}


# ---------------------------------------------------------------------------
# CONCILIAÇÃO BANCÁRIA (GRUPO & OFX)
# ---------------------------------------------------------------------------

@router.post("/conciliar-grupo")
def compat_conciliar_grupo(
    req: ConciliacaoGrupoCompatRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not req.titulo_ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos um título para conciliar.")

    ids_limpos = list(dict.fromkeys(_strip_ref_id(str(x))[1] for x in req.titulo_ids))
    titulos = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(ids_limpos))
        .all()
    )
    if len(titulos) != len(ids_limpos):
        raise HTTPException(status_code=404, detail="Um ou mais títulos não foram encontrados neste workspace.")

    extrato_val = to_dec(req.extrato_valor)
    soma = sum((to_dec(t.valor_liquido) for t in titulos), Decimal("0.00"))
    dif = float(extrato_val - soma)
    dt_pgto = _parse_date(req.extrato_data, date.today()) or date.today()
    rateados = _ratear_cents_titulos(titulos, extrato_val)

    tx_id_req = (req.extrato_tx_id or "").strip()[:36]
    fitid = (req.extrato_fitid or "").strip()[:120]
    memo_norm_req = _normalizar_memo_ofx(req.extrato_memo)
    tx_db = None

    if tx_id_req:
        tx_db = (
            db.query(ExtratoTransacao)
            .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.id == tx_id_req)
            .first()
        )
    if not tx_db and fitid:
        tx_db = (
            db.query(ExtratoTransacao)
            .filter(
                ExtratoTransacao.tenant_id == ctx.tenant_id,
                or_(ExtratoTransacao.fitid == fitid, ExtratoTransacao.id == fitid),
            )
            .first()
        )
    if not tx_db:
        cands_tx = (
            db.query(ExtratoTransacao)
            .filter(
                ExtratoTransacao.tenant_id == ctx.tenant_id,
                ExtratoTransacao.data_movimento == dt_pgto,
                ExtratoTransacao.valor == extrato_val,
            )
            .all()
        )
        exatos_memo = [
            c for c in cands_tx
            if memo_norm_req and _normalizar_memo_ofx(c.memo) == memo_norm_req
        ]
        if exatos_memo:
            exatos_memo.sort(key=lambda c: (bool(c.conciliado), c.id))
            tx_db = exatos_memo[0]
        else:
            abertos = [c for c in cands_tx if not c.conciliado]
            if len(abertos) == 1:
                tx_db = abertos[0]

    if not tx_db and (fitid or req.extrato_memo):
        fitid_final = fitid or _gerar_fitid_deterministico(dt_pgto, extrato_val, req.extrato_memo, 1)
        conta = _obter_ou_criar_conta_ofx(db, ctx.tenant_id)
        extrato = ExtratoBancario(
            tenant_id=ctx.tenant_id,
            conta_bancaria_id=conta.id,
            origem="OFX_MANUAL",
            arquivo_nome="conciliacao-grupo",
        )
        db.add(extrato)
        db.flush()
        tx_db = ExtratoTransacao(
            tenant_id=ctx.tenant_id,
            extrato_id=extrato.id,
            conta_bancaria_id=conta.id,
            fitid=fitid_final,
            data_movimento=dt_pgto,
            tipo="DEBIT",
            valor=extrato_val,
            memo=(req.extrato_memo or "")[:255],
            conciliado=True,
        )
        db.add(tx_db)
        db.flush()
    elif tx_db:
        tx_db.conciliado = True

    itens_resp = []
    for item in rateados:
        t = item["titulo"]
        t.status = "PAGO"
        t.conciliado = True
        t.dt_pagamento = dt_pgto
        t.valor_pago = item["valor_pago"]
        t.juros_multa = item["juros_multa"]
        t.desconto = item["desconto"]
        if tx_db:
            ja_link = (
                db.query(ConciliacaoItem)
                .filter(
                    ConciliacaoItem.tenant_id == ctx.tenant_id,
                    ConciliacaoItem.extrato_transacao_id == tx_db.id,
                    ConciliacaoItem.titulo_id == t.id,
                )
                .first()
            )
            if not ja_link:
                db.add(
                    ConciliacaoItem(
                        tenant_id=ctx.tenant_id,
                        extrato_transacao_id=tx_db.id,
                        titulo_id=t.id,
                        valor_alocado=item["valor_pago"],
                        juros_alocado=item["juros_multa"],
                        desconto_alocado=item["desconto"],
                        metodo="MANUAL_N1",
                    )
                )
        itens_resp.append({
            "id": t.id,
            "fornecedor": t.favorecido_nome,
            "numero_nf": t.numero_documento,
            "valor_pago_rateado": float(item["valor_pago"]),
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CONCILIAR_GRUPO_ERP",
        "titulos",
        ids_limpos[0] if ids_limpos else "LOTE",
        dados_depois={
            "qtd_titulos": len(titulos),
            "valor_extrato": str(extrato_val),
            "titulo_ids": ids_limpos,
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "qtd_titulos": len(titulos),
        "soma_titulos": float(soma),
        "valor_extrato": float(extrato_val),
        "diferenca": dif,
        "titulos": itens_resp,
    }


def _normalizar_memo_ofx(memo: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(memo or "").strip().upper())


def _assinatura_tx_ofx(data_mov: Optional[date], valor: Decimal, memo: Optional[str]) -> tuple[str, str, str]:
    dt_str = data_mov.isoformat() if data_mov else ""
    return (dt_str, f"{to_dec(valor):.2f}", _normalizar_memo_ofx(memo))


def _gerar_fitid_deterministico(data_mov: date, valor: Decimal, memo: Optional[str], occ: int) -> str:
    base = f"{data_mov.isoformat()}|{to_dec(valor):.2f}|{_normalizar_memo_ofx(memo)}|{occ}"
    return f"OFX_{hashlib.sha1(base.encode('utf-8')).hexdigest()[:24]}"


def _parse_debitos_ofx(conteudo: bytes) -> list[dict]:
    debitos = []
    try:
        ofx = ofxparse.OfxParser.parse(io.BytesIO(conteudo))
        for account in ofx.accounts:
            for tx in account.statement.transactions:
                if tx.amount < 0:
                    debitos.append({
                        "data": tx.date.date() if isinstance(tx.date, datetime) else tx.date,
                        "valor": to_dec(abs(tx.amount)),
                        "descricao": (tx.memo or tx.payee or "Débito em Extrato")[:255],
                        "fitid": str(tx.id or "").strip()[:120],
                    })
        return debitos
    except Exception:
        pass

    # Fallback resiliente para arquivos OFX de bancos brasileiros sem <FITID> ou com SGML irregular
    texto = conteudo.decode("latin-1", errors="ignore")
    blocos = re.split(r"<STMTTRN>", texto, flags=re.IGNORECASE)[1:]
    for b in blocos:
        corpo = re.split(r"</STMTTRN>", b, maxsplit=1, flags=re.IGNORECASE)[0]
        m_amt = re.search(r"<TRNAMT>([^<\r\n]+)", corpo, re.IGNORECASE)
        if not m_amt:
            continue
        try:
            amt_val = Decimal(m_amt.group(1).strip().replace(",", "."))
        except Exception:
            continue
        m_tp = re.search(r"<TRNTYPE>([^<\r\n]+)", corpo, re.IGNORECASE)
        eh_debito = amt_val < 0 or (m_tp and m_tp.group(1).strip().upper() == "DEBIT")
        if not eh_debito or amt_val == 0:
            continue
        m_dt = re.search(r"<DTPOSTED>(\d{4})(\d{2})(\d{2})", corpo, re.IGNORECASE)
        if m_dt:
            try:
                dt_mov = date(int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3)))
            except ValueError:
                dt_mov = date.today()
        else:
            dt_mov = date.today()
        m_fit = re.search(r"<FITID>([^<\r\n]+)", corpo, re.IGNORECASE)
        m_memo = re.search(r"<MEMO>([^<\r\n]+)", corpo, re.IGNORECASE) or re.search(r"<NAME>([^<\r\n]+)", corpo, re.IGNORECASE)
        debitos.append({
            "data": dt_mov,
            "valor": to_dec(abs(amt_val)),
            "descricao": (m_memo.group(1).strip() if m_memo else "Débito em Extrato")[:255],
            "fitid": (m_fit.group(1).strip()[:120] if m_fit else ""),
        })
    return debitos


@router.post("/conciliar-ofx")
async def compat_conciliar_ofx(
    request: Request,
    arquivo: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    conteudo = await arquivo.read()
    if len(conteudo) > MAX_OFX_BYTES:
        raise HTTPException(status_code=413, detail="Arquivo OFX excede o limite máximo de 10 MB.")

    debitos = await run_in_threadpool(_parse_debitos_ofx, conteudo)
    conta = _obter_ou_criar_conta_ofx(db, ctx.tenant_id)

    datas_ofx = [d["data"] for d in debitos if d.get("data")]
    extrato = ExtratoBancario(
        tenant_id=ctx.tenant_id,
        conta_bancaria_id=conta.id,
        origem="OFX",
        arquivo_nome=(arquivo.filename or "extrato.ofx")[:200],
        periodo_inicio=min(datas_ofx) if datas_ofx else None,
        periodo_fim=max(datas_ofx) if datas_ofx else None,
    )
    db.add(extrato)
    db.flush()

    existentes_rows = (
        db.query(ExtratoTransacao.fitid, ExtratoTransacao.data_movimento, ExtratoTransacao.valor, ExtratoTransacao.memo)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.conta_bancaria_id == conta.id)
        .all()
    )
    fitids_existentes: set[str] = {r[0] for r in existentes_rows if r[0]}
    contagem_sig_db: dict[tuple[str, str, str], int] = {}
    for _, dt_r, val_r, memo_r in existentes_rows:
        sig_r = _assinatura_tx_ofx(dt_r, val_r, memo_r)
        contagem_sig_db[sig_r] = contagem_sig_db.get(sig_r, 0) + 1

    pendentes = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            Titulo.status.in_(["PENDENTE", "APROVADO"]),
        )
        .all()
    )

    usados: set[str] = set()
    baixados = []
    baixados_soma = []
    baixados_juros = []
    ja_conciliados = []
    nao_localizados = []
    contagem_sig_ofx: dict[tuple[str, str, str], int] = {}
    novas_transacoes = 0

    for idx, deb in enumerate(debitos):
        val_dec = deb["valor"]
        dt_deb = deb["data"] or date.today()
        sig = _assinatura_tx_ofx(dt_deb, val_dec, deb["descricao"])
        occ = contagem_sig_ofx.get(sig, 0) + 1
        contagem_sig_ofx[sig] = occ

        fitid = deb["fitid"] or _gerar_fitid_deterministico(dt_deb, val_dec, deb["descricao"], occ)
        if fitid in fitids_existentes or occ <= contagem_sig_db.get(sig, 0):
            ja_conciliados.append({"data": dt_deb.isoformat(), "valor": float(val_dec), "fitid": fitid})
            continue
        fitids_existentes.add(fitid)
        contagem_sig_db[sig] = max(contagem_sig_db.get(sig, 0), occ)
        novas_transacoes += 1

        tx_row = ExtratoTransacao(
            tenant_id=ctx.tenant_id,
            extrato_id=extrato.id,
            conta_bancaria_id=conta.id,
            fitid=fitid,
            data_movimento=dt_deb,
            tipo="DEBIT",
            valor=val_dec,
            memo=deb["descricao"],
            conciliado=False,
        )
        db.add(tx_row)
        db.flush()

        # 1) Exato
        cands = [
            p
            for p in pendentes
            if p.id not in usados and abs(to_dec(p.valor_liquido) - val_dec) <= Decimal("0.05")
        ]
        if cands:
            cands.sort(key=lambda t: abs((dt_deb - t.dt_vencimento).days))
            alvo = cands[0]
            alvo.status = "PAGO"
            alvo.conciliado = True
            alvo.dt_pagamento = dt_deb
            alvo.valor_pago = val_dec
            tx_row.conciliado = True
            db.add(
                ConciliacaoItem(
                    tenant_id=ctx.tenant_id,
                    extrato_transacao_id=tx_row.id,
                    titulo_id=alvo.id,
                    valor_alocado=val_dec,
                    metodo="AUTO_OFX_EXATO",
                )
            )
            usados.add(alvo.id)
            baixados.append({"id": alvo.id, "fornecedor": alvo.favorecido_nome, "valor": float(val_dec)})
            continue

        # 2) N:1 até 3 títulos
        disps = [
            p for p in pendentes if p.id not in usados and Decimal("0.00") < to_dec(p.valor_liquido) <= val_dec + Decimal("0.10")
        ]
        disps.sort(key=lambda t: abs((dt_deb - t.dt_vencimento).days))
        disps = disps[:30]
        achou_combo = False
        for n in (2, 3):
            if achou_combo or len(disps) < n:
                break
            for combo in combinations(disps, n):
                soma_c = sum((to_dec(c.valor_liquido) for c in combo), Decimal("0.00"))
                if abs(soma_c - val_dec) <= Decimal("0.10"):
                    combo_list = list(combo)
                    for item in _ratear_cents_titulos(combo_list, val_dec):
                        tit = item["titulo"]
                        tit.status = "PAGO"
                        tit.conciliado = True
                        tit.dt_pagamento = dt_deb
                        tit.valor_pago = item["valor_pago"]
                        tit.juros_multa = item["juros_multa"]
                        tit.desconto = item["desconto"]
                        usados.add(tit.id)
                        db.add(
                            ConciliacaoItem(
                                tenant_id=ctx.tenant_id,
                                extrato_transacao_id=tx_row.id,
                                titulo_id=tit.id,
                                valor_alocado=item["valor_pago"],
                                juros_alocado=item["juros_multa"],
                                desconto_alocado=item["desconto"],
                                metodo="AUTO_OFX_N1",
                            )
                        )
                    tx_row.conciliado = True
                    baixados_soma.append({"titulo_ids": [c.id for c in combo_list], "valor": float(val_dec)})
                    achou_combo = True
                    break
        if achou_combo:
            continue

        # 3) Tolerância 5% + proximidade temporal/fornecedor
        memo_up = (deb["descricao"] or "").upper()
        matched_juros = False
        for p in pendentes:
            if p.id in usados:
                continue
            v_ref = to_dec(p.valor_liquido)
            if v_ref <= Decimal("0.00"):
                continue
            diff = val_dec - v_ref
            pct = (abs(diff) / v_ref) * Decimal("100")
            if abs(diff) > Decimal("0.05") and pct <= Decimal("5.00"):
                perto_data = abs((dt_deb - p.dt_vencimento).days) <= 45
                tokens = [tok for tok in re.split(r"\W+", (p.favorecido_nome or "").upper()) if len(tok) >= 4]
                if not (perto_data or any(tok in memo_up for tok in tokens)):
                    continue
                p.status = "PAGO"
                p.conciliado = True
                p.dt_pagamento = dt_deb
                p.valor_pago = val_dec
                p.juros_multa = diff if diff > 0 else Decimal("0.00")
                p.desconto = abs(diff) if diff < 0 else Decimal("0.00")
                tx_row.conciliado = True
                db.add(
                    ConciliacaoItem(
                        tenant_id=ctx.tenant_id,
                        extrato_transacao_id=tx_row.id,
                        titulo_id=p.id,
                        valor_alocado=val_dec,
                        juros_alocado=p.juros_multa,
                        desconto_alocado=p.desconto,
                        metodo="AUTO_OFX_JUROS",
                    )
                )
                usados.add(p.id)
                baixados_juros.append({"id": p.id, "fornecedor": p.favorecido_nome, "valor": float(val_dec)})
                matched_juros = True
                break
        if not matched_juros:
            nao_localizados.append({"data": dt_deb.isoformat(), "valor": float(val_dec), "fitid": fitid})

    if novas_transacoes == 0:
        db.delete(extrato)
    else:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "CONCILIAR_OFX_ERP",
            "extratos_bancarios",
            extrato.id,
            dados_depois={
                "novas_transacoes": novas_transacoes,
                "duplicadas_ignoradas": len(ja_conciliados),
                "conciliados": len(baixados) + len(baixados_soma) + len(baixados_juros),
            },
            ip=extrair_ip(request),
        )
    db.commit()
    return {
        "success": True,
        "total_debitos_ofx": len(debitos),
        "novas_transacoes": novas_transacoes,
        "duplicadas_ignoradas": len(ja_conciliados),
        "total_conciliados": len(baixados) + len(baixados_soma) + len(baixados_juros),
        "total_conciliados_exato": len(baixados),
        "total_conciliados_soma": len(baixados_soma),
        "total_conciliados_juros": len(baixados_juros),
        "total_ja_conciliados": len(ja_conciliados),
        "titulos_baixados": baixados,
        "titulos_baixados_soma": baixados_soma,
        "titulos_baixados_juros": baixados_juros,
        "ja_conciliados": ja_conciliados,
        "nao_localizados": nao_localizados,
    }


@router.get("/extrato-transacoes")
def compat_listar_extrato_transacoes(
    data_ini: Optional[str] = Query(None),
    data_fim: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    busca: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    q = db.query(ExtratoTransacao).filter(ExtratoTransacao.tenant_id == ctx.tenant_id)

    d_ini = _parse_date(data_ini) if data_ini else None
    d_fim = _parse_date(data_fim) if data_fim else None
    if d_ini:
        q = q.filter(ExtratoTransacao.data_movimento >= d_ini)
    if d_fim:
        q = q.filter(ExtratoTransacao.data_movimento <= d_fim)

    st_up = (status or "").strip().upper()
    if st_up == "PENDENTE":
        q = q.filter(ExtratoTransacao.conciliado.is_(False))
    elif st_up == "CONCILIADO":
        q = q.filter(ExtratoTransacao.conciliado.is_(True))

    rows = (
        q.order_by(ExtratoTransacao.data_movimento.desc(), ExtratoTransacao.id.desc())
        .limit(1000)
        .all()
    )
    tx_ids = [r.id for r in rows]
    vinculos_por_tx: dict[str, list[str]] = {tid: [] for tid in tx_ids}
    titulo_ids_unicos: set[str] = set()
    if tx_ids:
        for ci in (
            db.query(ConciliacaoItem)
            .filter(
                ConciliacaoItem.tenant_id == ctx.tenant_id,
                ConciliacaoItem.extrato_transacao_id.in_(tx_ids),
            )
            .all()
        ):
            vinculos_por_tx.setdefault(ci.extrato_transacao_id, []).append(ci.titulo_id)
            titulo_ids_unicos.add(ci.titulo_id)

    doc_por_titulo_id: dict[str, str] = {}
    if titulo_ids_unicos:
        for t_id, n_tx, n_doc in (
            db.query(Titulo.id, Titulo.numero_tx, Titulo.numero_documento)
            .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(list(titulo_ids_unicos)))
            .all()
        ):
            doc_por_titulo_id[t_id] = str(n_tx or n_doc or "")

    q_busca = (busca or "").strip().lower()
    itens = []
    for tx in rows:
        memo = tx.memo or ""
        is_tarifa = bool(
            re.search(r"\b(tar|tarifa|tarifas|iof|cesta|pacote)\b", memo, re.IGNORECASE)
            and not re.search(r"boleto\s+pago|pix\s+enviado", memo, re.IGNORECASE)
        )
        if st_up == "TARIFA" and (tx.conciliado or not is_tarifa):
            continue
        gids = vinculos_por_tx.get(tx.id, [])
        primeiro_tid = gids[0] if gids else None
        titulo_num_id = doc_por_titulo_id.get(primeiro_tid, "") if primeiro_tid else None
        val_num = float(tx.valor or 0)

        if q_busca:
            val_fmt_pt = f"{val_num:.2f}".replace(".", ",")
            val_fmt_en = f"{val_num:.2f}"
            alvo_busca = f"{memo} {tx.fitid or ''} {titulo_num_id or ''} {val_fmt_pt} {val_fmt_en}".lower()
            if q_busca not in alvo_busca:
                continue

        itens.append({
            "id": tx.id,
            "fitid": tx.fitid,
            "data": tx.data_movimento.isoformat() if tx.data_movimento else "",
            "memo": memo,
            "valor": val_num,
            "conciliado": bool(tx.conciliado),
            "titulo_id": primeiro_tid,
            "titulo_numero_id": titulo_num_id,
            "grupo_ids": gids,
            "tipo": "TARIFA" if is_tarifa else "DEBITO",
        })
    return {"itens": itens}


@router.delete("/extrato-transacoes")
def compat_limpar_extrato_transacoes(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    db.query(ExtratoTransacao).filter(ExtratoTransacao.tenant_id == ctx.tenant_id).delete(synchronize_session=False)
    db.query(ExtratoBancario).filter(ExtratoBancario.tenant_id == ctx.tenant_id).delete(synchronize_session=False)
    db.commit()
    return {"ok": True}


@router.post("/extrato-transacoes/deduplicar")
def compat_deduplicar_extrato_transacoes(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Remove transações duplicadas causadas por reimportações repetidas de OFX
    sem FITID ou com FITID renumerado pelo banco, mantendo registros conciliados
    e repetições legítimas ocorridas dentro de um mesmo arquivo OFX.
    """
    rows = (
        db.query(ExtratoTransacao)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id)
        .all()
    )
    if not rows:
        return {"ok": True, "removidas": 0, "restantes": 0}

    links_count: dict[str, int] = dict(
        db.query(ConciliacaoItem.extrato_transacao_id, func.count(ConciliacaoItem.id))
        .filter(ConciliacaoItem.tenant_id == ctx.tenant_id)
        .group_by(ConciliacaoItem.extrato_transacao_id)
        .all()
    )

    grupos: dict[tuple[str, str, str, str], list[ExtratoTransacao]] = {}
    for tx in rows:
        dt_s, val_s, memo_s = _assinatura_tx_ofx(tx.data_movimento, tx.valor, tx.memo)
        chave = (tx.conta_bancaria_id, dt_s, val_s, memo_s)
        grupos.setdefault(chave, []).append(tx)

    ids_remover: list[str] = []
    for grp in grupos.values():
        if len(grp) <= 1:
            continue
        por_extrato = Counter(tx.extrato_id for tx in grp)
        max_por_extrato = max(por_extrato.values()) if por_extrato else 1
        qtd_conciliados = sum(
            1 for tx in grp if tx.conciliado or links_count.get(tx.id, 0) > 0
        )
        manter = max(1, max_por_extrato, qtd_conciliados)
        grp_ord = sorted(
            grp,
            key=lambda tx: (1 if tx.conciliado else 0, links_count.get(tx.id, 0), tx.id),
            reverse=True,
        )
        for tx_excedente in grp_ord[manter:]:
            if not tx_excedente.conciliado and links_count.get(tx_excedente.id, 0) == 0:
                ids_remover.append(tx_excedente.id)

    if ids_remover:
        db.query(ExtratoTransacao).filter(
            ExtratoTransacao.tenant_id == ctx.tenant_id,
            ExtratoTransacao.id.in_(ids_remover),
        ).delete(synchronize_session=False)

        ids_com_tx = {
            r[0]
            for r in db.query(ExtratoTransacao.extrato_id)
            .filter(ExtratoTransacao.tenant_id == ctx.tenant_id)
            .distinct()
            .all()
        }
        extratos_todos = (
            db.query(ExtratoBancario.id)
            .filter(ExtratoBancario.tenant_id == ctx.tenant_id)
            .all()
        )
        extratos_vazios = [r[0] for r in extratos_todos if r[0] not in ids_com_tx]
        if extratos_vazios:
            db.query(ExtratoBancario).filter(
                ExtratoBancario.tenant_id == ctx.tenant_id,
                ExtratoBancario.id.in_(extratos_vazios),
            ).delete(synchronize_session=False)

    db.commit()
    return {
        "ok": True,
        "removidas": len(ids_remover),
        "restantes": len(rows) - len(ids_remover),
    }


@router.post("/extrato-transacoes/{tx_id}/desvincular")
def compat_desvincular_extrato_transacao(
    tx_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tx = (
        db.query(ExtratoTransacao)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.id == tx_id)
        .first()
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Transação do extrato não encontrada.")

    links = (
        db.query(ConciliacaoItem)
        .filter(
            ConciliacaoItem.tenant_id == ctx.tenant_id,
            ConciliacaoItem.extrato_transacao_id == tx.id,
        )
        .all()
    )
    titulo_ids = [lk.titulo_id for lk in links if lk.titulo_id]
    reabertos: list[str] = []
    if titulo_ids:
        tits = (
            db.query(Titulo)
            .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(titulo_ids))
            .all()
        )
        for t in tits:
            t.status = "PENDENTE"
            t.conciliado = False
            t.dt_pagamento = None
            t.valor_pago = Decimal("0.00")
            t.juros_multa = Decimal("0.00")
            t.desconto = Decimal("0.00")
            reabertos.append(t.id)

    for lk in links:
        db.delete(lk)

    tx.conciliado = False
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "DESVINCULAR_CONCILIACAO_ERP",
        "extrato_transacoes",
        tx.id,
        dados_depois={"titulos_reabertos": reabertos},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True, "titulos_reabertos": reabertos}


# ---------------------------------------------------------------------------
# CNAB 240 ITAÚ & WHATSAPP DIRETORIA
# ---------------------------------------------------------------------------

@router.get("/exportar-lote-itau")
@router.post("/exportar-lote-itau")
def compat_exportar_lote_itau(
    request: Request,
    data_pagamento: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    conta = (
        db.query(ContaBancaria)
        .filter(ContaBancaria.tenant_id == ctx.tenant_id, ContaBancaria.empresa_id == emp.id, ContaBancaria.ativo.is_(True))
        .first()
    )
    agencia = conta.agencia if conta else config.ITAU_AGENCIA
    num_conta = conta.conta if conta else config.ITAU_CONTA
    dac = conta.dac if conta else (config.ITAU_DAC or "0")
    if not agencia or not num_conta:
        raise HTTPException(
            status_code=400,
            detail="Cadastre uma Conta Bancária da empresa na Central SaaS v2 (ou defina ITAU_AGENCIA/ITAU_CONTA) para gerar remessa CNAB 240.",
        )

    q = db.query(Titulo).filter(
        Titulo.tenant_id == ctx.tenant_id,
        Titulo.empresa_id == emp.id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.conciliado.is_(False),
        Titulo.status.in_(["PENDENTE", "APROVADO"]),
    )
    if data_pagamento:
        dt_alvo = _parse_date(data_pagamento)
        if dt_alvo:
            q = q.filter(Titulo.dt_vencimento == dt_alvo)

    candidatos = [
        {
            "id": t.id,
            "numero_nf": t.numero_documento,
            "numero_tx": t.numero_tx,
            "fornecedor": t.favorecido_nome,
            "dt_vencimento": t.dt_vencimento.isoformat(),
            "valor_liquido": str(to_dec(t.valor_liquido)),
            "valor_bruto": str(to_dec(t.valor_bruto)),
            "cod_barras": t.cod_barras or "",
        }
        for t in q.all()
    ]
    validos, _ = filtrar_titulos_cnab_validos(candidatos)
    if not validos:
        raise HTTPException(status_code=404, detail="Nenhum título pendente com código de barras válido encontrado.")

    dt_pgto = (data_pagamento or date.today().isoformat())[:10]
    try:
        remessa = gerar_cnab240_sispag_itau(
            validos,
            cnpj_empresa=emp.cnpj,
            razao_social=emp.razao_social,
            agencia=agencia,
            conta=num_conta,
            dac=dac,
            data_pagamento=dt_pgto,
            cidade=emp.cidade,
            cep=emp.cep,
            uf=emp.uf,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    nome_arquivo = f"R{dt_pgto[8:10]}{dt_pgto[5:7]}{datetime.now().strftime('%M')}.REM"
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_CNAB_ERP",
        "titulos",
        nome_arquivo,
        dados_depois={"qtd_titulos": len(validos)},
        ip=extrair_ip(request),
    )
    db.commit()
    return Response(
        content=remessa,
        media_type="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/disparar-whatsapp-diretoria")
def compat_disparar_whatsapp(
    request: Request,
    numero: Optional[str] = Query(None),
    data_pagamento: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not config.WHATSAPP_API_URL:
        raise HTTPException(
            status_code=503,
            detail="Integração WhatsApp não configurada. Defina WHATSAPP_API_URL no ambiente.",
        )
    destino = (numero or config.WHATSAPP_DEFAULT_NUMBER or "").strip()
    if not destino:
        raise HTTPException(status_code=400, detail="Número de destino do WhatsApp não informado.")

    dt_alvo = _parse_date(data_pagamento, date.today()) or date.today()
    titulos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            Titulo.status.in_(["PENDENTE", "APROVADO", "AGUARDANDO_APROVACAO"]),
            Titulo.dt_vencimento == dt_alvo,
        )
        .all()
    )
    total = sum((to_dec(t.valor_liquido) for t in titulos), Decimal("0.00"))
    msg = (
        f"*{config.COMPANY_DISPLAY_NAME} - AUTORIZAÇÃO DE PAGAMENTOS*\n"
        f"Data: {dt_alvo.isoformat()}\n\n"
        f"Total a Pagar: R$ {float(total):,.2f}\n"
        f"Quantidade de Títulos: {len(titulos)}\n\n"
        f"Acesse o painel para conferência e aprovação:\n"
        f"{config.APP_PUBLIC_URL}\n"
    )
    headers = {"Content-Type": "application/json"}
    if config.WHATSAPP_API_TOKEN:
        headers["Authorization"] = f"Bearer {config.WHATSAPP_API_TOKEN}"
    resp = requests.post(config.WHATSAPP_API_URL, json={"number": destino, "message": msg}, headers=headers, timeout=10)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "DISPARAR_WHATSAPP_ERP",
        "notificacoes",
        destino,
        dados_depois={"qtd_titulos": len(titulos), "total": str(total)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": resp.status_code < 400,
        "mensagem_enviada": msg,
        "whatsapp_status": resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text,
    }


def _diretorio_anexos_base() -> Path:
    base = Path("/app/data/anexos") if Path("/app/data").exists() else Path(__file__).resolve().parents[3] / "data" / "anexos"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _supabase_storage_cfg() -> tuple[str, str, str]:
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    bucket = (os.getenv("SUPABASE_STORAGE_BUCKET") or "dossie-anexos").strip()
    return url, key, bucket


@router.get("/titulos/{id_ref}/anexos")
def compat_listar_anexos_titulo(
    id_ref: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    _, raw_id = _strip_ref_id(id_ref)
    anexos = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id == raw_id,
        )
        .order_by(DocumentoAnexo.criado_em.desc())
        .all()
    )
    return {
        "success": True,
        "anexos": [
            {
                "id": a.id,
                "nome_original": a.nome_original,
                "mime_type": a.mime_type,
                "tamanho_bytes": a.tamanho_bytes,
                "criado_em": a.criado_em.isoformat() if a.criado_em else "",
            }
            for a in anexos
        ],
    }


def _salvar_bytes_anexo(rel_key: str, conteudo: bytes, mime_final: str) -> None:
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        up_resp = requests.post(
            f"{sb_url}/storage/v1/object/{sb_bucket}/{rel_key}",
            headers={
                "Authorization": f"Bearer {sb_key}",
                "apikey": sb_key,
                "Content-Type": mime_final,
                "x-upsert": "true",
            },
            data=conteudo,
            timeout=25,
        )
        if up_resp.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"Falha ao gravar no Supabase Storage: {up_resp.text[:200]}")
    else:
        dest = _diretorio_anexos_base() / rel_key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(conteudo)


def _match_texto_comprovante(txt: str, digs: str, txt_norm: str, txt_toks: set[str], doc_limpo: str, nome_norm: str, toks: list[str]) -> bool:
    if doc_limpo and len(doc_limpo) >= 11 and doc_limpo in digs:
        return True
    if nome_norm and len(nome_norm) >= 8 and nome_norm in txt_norm:
        return True
    if nome_norm and len(nome_norm) >= 10:
        nome_comp = nome_norm.replace(" ", "")
        txt_comp = txt_norm.replace(" ", "")
        if len(nome_comp) >= 8 and nome_comp in txt_comp:
            return True
    # Remove sufixos societários (LTDA, SA, ME, EPP, EIRELI) que podem ser truncados nos boletos Itaú (ex: 'LT')
    toks_sig = [t for t in toks if t not in {"LTDA", "LT", "SA", "S", "A", "ME", "EPP", "EIRELI", "CIA"}]
    if len(toks_sig) >= 2 and all(t in txt_toks for t in toks_sig[:3]) and len(toks_sig[0]) >= 2:
        if len(toks_sig) <= 3 or toks_sig[-1] in txt_toks:
            return True
    # Match por primeiros 2 tokens contíguos (ex: "LUANA SILVEIRA" no PDF vs "LUANA SILVEIRA SANTOS" na folha)
    if len(toks_sig) >= 2 and len(toks_sig[0]) >= 3 and len(toks_sig[1]) >= 3:
        p2_sp = f"{toks_sig[0]} {toks_sig[1]}"
        p2_cp = f"{toks_sig[0]}{toks_sig[1]}"
        txt_comp = txt_norm.replace(" ", "")
        if p2_sp in txt_norm or p2_cp in txt_comp:
            if len(toks_sig) == 2 or toks_sig[2] in txt_toks or p2_sp != "JULIANA SOUZA":
                return True
    if len(toks) >= 2 and toks[0] in txt_toks and toks[-1] in txt_toks and len(toks[0]) >= 3 and len(toks[-1]) >= 3:
        if len(toks) == 2 or toks[1] in txt_toks:
            return True
    return False


def _extrair_datas_pagina_comprovante(txt: str) -> tuple[Optional[date], Optional[date]]:
    """Extrai (data_vencimento, data_pagamento) de páginas de comprovante Itaú."""
    def _to_d(m):
        if not m:
            return None
        try:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            return date(y, mo, d)
        except Exception:
            return None

    m_venc = re.search(r"Data de vencimento:\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
    m_pgto = (
        re.search(r"Data de pagamento:\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
        or re.search(r"data da transfer[êe]ncia:\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
        or re.search(r"Opera[çc][ãa]o efetuada em\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
    )
    return _to_d(m_venc), _to_d(m_pgto)


def _valor_no_texto(txt: str, valor_dec: Decimal) -> bool:
    val_f = float(valor_dec or 0)
    if val_f <= 0:
        return False
    s_dot = f"{val_f:.2f}"
    s_comma = s_dot.replace(".", ",")
    int_part, dec_part = s_dot.split(".")
    s_br = f"{int(int_part):,}".replace(",", ".") + "," + dec_part
    return s_br in txt or s_comma in txt or s_dot in txt


def _vincular_comprovantes_pdf_folha(
    db: Session,
    ctx: TenantContext,
    titulo: Titulo,
    pdf_bytes: bytes,
) -> list[dict[str, Any]]:
    """Separa páginas de um PDF multi-comprovantes e vincula automaticamente a colaboradores (FOLHA_COLAB) e títulos (Boletos/PIX/Guias)."""
    from pypdf import PdfReader, PdfWriter

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception:
        return []
    if len(reader.pages) == 0:
        return []

    pages_cache = []
    datas_pgto_pdf: set[date] = set()
    datas_venc_pdf: set[date] = set()
    for p_idx, page in enumerate(reader.pages):
        try:
            txt_layout = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            txt_layout = ""
        txt = (txt_layout + "\n" + (page.extract_text() or "")).strip()
        if not txt:
            continue
        digs = re.sub(r"\D", "", txt)
        txt_esp = re.sub(r"(\d)([A-Za-zÀ-ÿ])", r"\1 \2", txt)
        txt_esp = re.sub(r"([a-zà-ÿ])([A-ZÀ-Ÿ])", r"\1 \2", txt_esp)
        txt_norm = _norm_nome_forn(txt_esp)
        txt_toks = set(txt_norm.split())
        dv_p, dp_p = _extrair_datas_pagina_comprovante(txt)
        if dv_p:
            datas_venc_pdf.add(dv_p)
        if dp_p:
            datas_pgto_pdf.add(dp_p)
        pages_cache.append((p_idx, txt, digs, txt_norm, txt_toks, dv_p, dp_p))
    if not pages_cache:
        return []

    vinculados: list[dict[str, Any]] = []
    pages_usadas_colab: set[int] = set()

    # 1) Colaboradores em lote (FOLHA_COLAB) do próprio título e dos demais lotes da mesma data
    itens_proprios = (
        db.query(TituloItem)
        .filter(
            TituloItem.tenant_id == ctx.tenant_id,
            TituloItem.titulo_id == titulo.id,
            TituloItem.unidade == "FOLHA_COLAB",
        )
        .all()
    )
    datas_folha = {titulo.dt_vencimento} | datas_venc_pdf | datas_pgto_pdf
    itens_mesma_data = (
        db.query(TituloItem)
        .join(Titulo, TituloItem.titulo_id == Titulo.id)
        .filter(
            TituloItem.tenant_id == ctx.tenant_id,
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.dt_vencimento.in_(list(datas_folha)),
            TituloItem.titulo_id != titulo.id,
            TituloItem.unidade == "FOLHA_COLAB",
        )
        .all()
    )
    itens_colab = itens_proprios + itens_mesma_data
    if itens_colab:
        alvos_c = []
        for it in itens_colab:
            cpf_it = limpar_documento(it.codigo_produto or "")
            nome_norm = _norm_nome_forn(it.descricao or "")
            alvos_c.append((it, cpf_it if len(cpf_it) == 11 else "", nome_norm, nome_norm.split()))

        paginas_por_item: dict[str, list[int]] = {}
        for p_idx, txt, digs, txt_norm, txt_toks, _, _ in pages_cache:
            for it, cpf_it, nome_norm, toks in alvos_c:
                if _match_texto_comprovante(txt, digs, txt_norm, txt_toks, cpf_it, nome_norm, toks):
                    paginas_por_item.setdefault(it.id, []).append(p_idx)
                    pages_usadas_colab.add(p_idx)

        itens_by_id = {it.id: it for it in itens_colab}
        for it_id, page_idxs in paginas_por_item.items():
            it = itens_by_id[it_id]
            writer = PdfWriter()
            for p_idx in page_idxs:
                writer.add_page(reader.pages[p_idx])
            buf = io.BytesIO()
            writer.write(buf)
            indiv_bytes = buf.getvalue()
            if not indiv_bytes:
                continue

            indiv_uid = str(uuid.uuid4())
            safe_colab = re.sub(r"[^A-Za-z0-9._-]+", "_", (it.descricao or "COLABORADOR").strip())[:70]
            nome_indiv = f"COMPROVANTE_{safe_colab}.pdf"
            rel_key_indiv = f"{ctx.tenant_id}/{it.titulo_id}/colab/{it.id}/{indiv_uid}_{nome_indiv}"
            _salvar_bytes_anexo(rel_key_indiv, indiv_bytes, "application/pdf")

            db.add(DocumentoAnexo(
                id=indiv_uid,
                tenant_id=ctx.tenant_id,
                empresa_id=titulo.empresa_id,
                entidade_tipo="TITULO_COLAB",
                entidade_id=it.id,
                storage_key=rel_key_indiv,
                nome_original=nome_indiv,
                mime_type="application/pdf",
                tamanho_bytes=len(indiv_bytes),
                sha256=hashlib.sha256(indiv_bytes).hexdigest(),
                uploaded_by=ctx.usuario.id,
            ))
            vinculados.append({
                "item_id": it.id,
                "titulo_id": it.titulo_id,
                "nome": it.descricao,
                "anexo_id": indiv_uid,
                "paginas": len(page_idxs),
            })

    # 2) Títulos do tenant (Boletos, PIX, Recibos, Guias, Ticket, Salvadorcard, Metropasse)
    # Busca títulos pagos/pendentes em janela ampla para cobrir títulos vencidos pagos no mesmo lote
    ref_dt = max([titulo.dt_vencimento] + list(datas_venc_pdf) + list(datas_pgto_pdf))
    tits_cand = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.id != titulo.id,
            Titulo.dt_vencimento >= ref_dt - timedelta(days=120),
            Titulo.dt_vencimento <= ref_dt + timedelta(days=60),
        )
        .all()
    )
    if tits_cand:
        shas_existentes = {
            (r[0], r[1])
            for r in db.query(DocumentoAnexo.entidade_id, DocumentoAnexo.sha256)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO",
                DocumentoAnexo.entidade_id.in_([tx.id for tx in tits_cand]),
            )
            .all()
        }
        alvos_t = []
        for tx in tits_cand:
            doc_tx = limpar_documento(tx.favorecido_doc or "")
            nome_tx = _norm_nome_forn(tx.favorecido_nome or "")
            barras_tx = re.sub(r"\D", "", tx.cod_barras or "")
            alvos_t.append((tx, doc_tx, nome_tx, nome_tx.split(), barras_tx))

        paginas_por_titulo: dict[str, list[int]] = {}
        for p_idx, txt, digs, txt_norm, txt_toks, dv_p, dp_p in pages_cache:
            if p_idx in pages_usadas_colab:
                continue
            melhores_barras = []
            melhores_exatos = []
            for tx, doc_tx, nome_tx, toks_tx, barras_tx in alvos_t:
                if barras_tx and len(barras_tx) >= 20 and barras_tx[:20] in digs:
                    melhores_barras.append(tx)
                    continue
                val_ok = _valor_no_texto(txt, tx.valor_liquido) or (tx.valor_pago and _valor_no_texto(txt, tx.valor_pago))
                if not val_ok:
                    continue
                if _match_texto_comprovante(txt, digs, txt_norm, txt_toks, doc_tx, nome_tx, toks_tx):
                    score = 0
                    if dv_p and tx.dt_vencimento == dv_p:
                        score += 10
                    if dp_p and tx.dt_pagamento == dp_p:
                        score += 5
                    melhores_exatos.append((score, tx))

            escolhido = None
            if melhores_barras:
                escolhido = melhores_barras[0]
            elif melhores_exatos:
                melhores_exatos.sort(key=lambda x: -x[0])
                escolhido = melhores_exatos[0][1]
            elif dv_p:
                # Fallback para guias/tributos sem nome no comprovante: mesmo vencimento + valor exato não-inteiro único
                iguais_val = [
                    tx for tx, _, _, _, _ in alvos_t
                    if tx.dt_vencimento == dv_p and _valor_no_texto(txt, tx.valor_liquido)
                ]
                if len(iguais_val) == 1:
                    escolhido = iguais_val[0]

            if escolhido:
                paginas_por_titulo.setdefault(escolhido.id, []).append(p_idx)
            else:
                # Fallback para pagamento consolidado (soma de várias NFs/romaneios do mesmo fornecedor ou faccionista)
                mesmo_fav = [
                    tx for tx, doc_tx, nome_tx, toks_tx, _ in alvos_t
                    if _match_texto_comprovante(txt, digs, txt_norm, txt_toks, doc_tx, nome_tx, toks_tx)
                ]
                if mesmo_fav:
                    m_val = (
                        re.search(r"(?:Valor do pagamento|valor|Valor do documento)\s*(?:\(R\$\))?\s*[:\r\n\s]*(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2})", txt, re.IGNORECASE)
                    )
                    vals_pag = []
                    if m_val:
                        vals_pag.append(round(float(m_val.group(1).replace(".", "").replace(",", ".")), 2))
                    else:
                        vals_pag = [
                            round(float(v.replace(".", "").replace(",", ".")), 2)
                            for v in re.findall(r"(?<!\d)\d{1,3}(?:\.\d{3})*,\d{2}", txt)
                        ]
                        vals_pag = [v for v in vals_pag if v > 0]
                    if vals_pag:
                        mesmo_fav.sort(key=lambda tx: (0 if (dp_p and tx.dt_pagamento == dp_p) else 1, abs((tx.dt_vencimento - (dv_p or titulo.dt_vencimento)).days)))
                        cand_sub = mesmo_fav[:16]
                        achado_sub = []
                        alvos_soma = list(vals_pag)
                        # Se o comprovante foi anexado dentro de uma das NFs da soma, também testa (valor_recibo - valor_titulo_atual)
                        fav_pai_ok = _match_texto_comprovante(
                            txt, digs, txt_norm, txt_toks,
                            limpar_documento(titulo.favorecido_doc or ""),
                            _norm_nome_forn(titulo.favorecido_nome or ""),
                            _norm_nome_forn(titulo.favorecido_nome or "").split(),
                        )
                        if fav_pai_ok:
                            v_pai = round(float(titulo.valor_liquido or 0), 2)
                            for vp in vals_pag:
                                if vp > v_pai + 0.01:
                                    alvos_soma.append(round(vp - v_pai, 2))
                        for alvo_v in alvos_soma:
                            if achado_sub:
                                break
                            max_k = min(8, len(cand_sub))
                            for k in range(1 if fav_pai_ok else 2, max_k + 1):
                                for comb in combinations(cand_sub, k):
                                    soma_c = round(sum(float(x.valor_liquido or 0) for x in comb), 2)
                                    if abs(soma_c - alvo_v) <= 0.02:
                                        achado_sub = list(comb)
                                        break
                                if achado_sub:
                                    break
                        for tx in achado_sub:
                            paginas_por_titulo.setdefault(tx.id, []).append(p_idx)

        tits_by_id = {tx.id: tx for tx in tits_cand}
        for tx_id, page_idxs in paginas_por_titulo.items():
            tx = tits_by_id[tx_id]
            writer = PdfWriter()
            for p_idx in page_idxs:
                writer.add_page(reader.pages[p_idx])
            buf = io.BytesIO()
            writer.write(buf)
            indiv_bytes = buf.getvalue()
            if not indiv_bytes:
                continue
            sha_ind = hashlib.sha256(indiv_bytes).hexdigest()
            if (tx.id, sha_ind) in shas_existentes:
                continue

            indiv_uid = str(uuid.uuid4())
            safe_fav = re.sub(r"[^A-Za-z0-9._-]+", "_", (tx.favorecido_nome or "FAVORECIDO").strip())[:55]
            nome_indiv = f"COMPROVANTE_{safe_fav}.pdf"
            rel_key_indiv = f"{ctx.tenant_id}/{tx.id}/{indiv_uid}_{nome_indiv}"
            _salvar_bytes_anexo(rel_key_indiv, indiv_bytes, "application/pdf")

            db.add(DocumentoAnexo(
                id=indiv_uid,
                tenant_id=ctx.tenant_id,
                empresa_id=tx.empresa_id,
                entidade_tipo="TITULO",
                entidade_id=tx.id,
                storage_key=rel_key_indiv,
                nome_original=nome_indiv,
                mime_type="application/pdf",
                tamanho_bytes=len(indiv_bytes),
                sha256=sha_ind,
                uploaded_by=ctx.usuario.id,
            ))
            vinculados.append({
                "titulo_id": tx.id,
                "nome": tx.favorecido_nome,
                "anexo_id": indiv_uid,
                "paginas": len(page_idxs),
            })

    return vinculados


@router.post("/titulos/{id_ref}/anexos")
async def compat_upload_anexo_titulo(
    id_ref: str,
    request: Request,
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    nome_orig = (file.filename or "documento.pdf").strip()[:255]
    ext = Path(nome_orig).suffix.lower()
    if ext not in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".xml"):
        raise HTTPException(status_code=422, detail="Formato não permitido. Use PDF, JPG, PNG, WEBP ou XML.")

    conteudo = await file.read()
    if not conteudo:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")
    if len(conteudo) > 10 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="Arquivo excede o limite de 10 MB.")

    sha = hashlib.sha256(conteudo).hexdigest()
    anexo_uid = str(uuid.uuid4())
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", nome_orig)[:120]
    rel_key = f"{ctx.tenant_id}/{titulo.id}/{anexo_uid}_{safe_name}"
    mime_final = (file.content_type or "application/octet-stream").lower()[:120]

    _salvar_bytes_anexo(rel_key, conteudo, mime_final)

    anexo = DocumentoAnexo(
        id=anexo_uid,
        tenant_id=ctx.tenant_id,
        empresa_id=titulo.empresa_id,
        entidade_tipo="TITULO",
        entidade_id=titulo.id,
        storage_key=rel_key,
        nome_original=nome_orig,
        mime_type=mime_final,
        tamanho_bytes=len(conteudo),
        sha256=sha,
        uploaded_by=ctx.usuario.id,
    )
    db.add(anexo)

    vinculados = _vincular_comprovantes_pdf_folha(db, ctx, titulo, conteudo) if ext == ".pdf" else []

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "UPLOAD_ANEXO_TITULO",
        "documentos_anexos",
        anexo.id,
        dados_depois={
            "titulo_id": titulo.id,
            "nome_original": nome_orig,
            "tamanho_bytes": len(conteudo),
            "comprovantes_vinculados": len(vinculados),
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "comprovantes_vinculados": len(vinculados),
        "colaboradores_vinculados": vinculados,
        "anexo": {
            "id": anexo.id,
            "nome_original": anexo.nome_original,
            "mime_type": anexo.mime_type,
            "tamanho_bytes": anexo.tamanho_bytes,
            "criado_em": anexo.criado_em.isoformat() if anexo.criado_em else "",
        },
    }


def _baixar_bytes_anexo(anexo: DocumentoAnexo) -> Optional[bytes]:
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        dl_resp = requests.get(
            f"{sb_url}/storage/v1/object/{sb_bucket}/{anexo.storage_key}",
            headers={"Authorization": f"Bearer {sb_key}", "apikey": sb_key},
            timeout=25,
        )
        if dl_resp.status_code >= 400:
            return None
        return dl_resp.content
    arq = _diretorio_anexos_base() / anexo.storage_key
    if not arq.exists():
        return None
    return arq.read_bytes()


@router.post("/titulos/{id_ref}/anexos/revincular")
def compat_revincular_anexos_titulo(
    id_ref: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    """Reprocessa os PDFs já anexados no Dossiê do título para vincular comprovantes individuais aos colaboradores/títulos."""
    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    anexos_pdf = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id == titulo.id,
        )
        .order_by(DocumentoAnexo.criado_em.desc())
        .all()
    )
    vinculados_total = []
    for ax in anexos_pdf:
        if not (ax.nome_original or "").lower().endswith(".pdf"):
            continue
        raw_bytes = _baixar_bytes_anexo(ax)
        if not raw_bytes:
            continue
        vinculados_total.extend(_vincular_comprovantes_pdf_folha(db, ctx, titulo, raw_bytes))
    db.commit()
    return {
        "success": True,
        "comprovantes_vinculados": len(vinculados_total),
        "colaboradores_vinculados": vinculados_total,
    }


@router.post("/titulos/{id_ref}/anexos/baixar-titulos-pdf")
def compat_baixar_titulos_pdf_anexos(
    id_ref: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Dá baixa automática nos títulos pendentes encontrados nos PDFs de comprovante anexados ao Dossiê."""
    from pypdf import PdfReader

    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    anexos_pdf = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id == titulo.id,
        )
        .order_by(DocumentoAnexo.criado_em.desc())
        .all()
    )
    dt_pgto_map: dict[str, date] = {}
    tits_alvo_ids: set[str] = {titulo.id}

    for ax in anexos_pdf:
        if not (ax.nome_original or "").lower().endswith(".pdf"):
            continue
        raw_bytes = _baixar_bytes_anexo(ax)
        if not raw_bytes:
            continue
        vinc = _vincular_comprovantes_pdf_folha(db, ctx, titulo, raw_bytes)
        for v in vinc:
            if v.get("titulo_id"):
                tits_alvo_ids.add(v["titulo_id"])
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            for page in reader.pages:
                _, dp_p = _extrair_datas_pagina_comprovante(page.extract_text() or "")
                if dp_p:
                    dt_pgto_map.setdefault(titulo.id, dp_p)
                    for v in vinc:
                        if v.get("titulo_id"):
                            dt_pgto_map.setdefault(v["titulo_id"], dp_p)
        except Exception:
            pass

    tits_db = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(list(tits_alvo_ids)))
        .all()
    )
    baixados = []
    hoje = date.today()
    for tx in tits_db:
        if tx.conciliado and tx.status in ("PAGO", "CONCILIADO"):
            continue
        dt_bx = dt_pgto_map.get(tx.id) or hoje
        tx.conciliado = True
        tx.status = "PAGO"
        tx.dt_pagamento = dt_bx
        tx.valor_pago = tx.valor_liquido
        baixados.append({
            "id": tx.id,
            "numero_doc": tx.numero_documento,
            "favorecido": tx.favorecido_nome,
            "valor": float(to_dec(tx.valor_liquido)),
            "dt_pagamento": dt_bx.isoformat(),
        })

    if baixados:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "BAIXA_AUTOMATICA_COMPROVANTE_PDF",
            "titulos",
            titulo.id,
            dados_depois={"qtd_baixados": len(baixados), "titulos": [b["numero_doc"] for b in baixados]},
            ip=extrair_ip(request),
        )
    db.commit()
    return {"success": True, "qtd_baixados": len(baixados), "baixados": baixados}


class FechamentoZipRequest(BaseModel):
    data_ini: Optional[str] = None
    data_fim: Optional[str] = None
    filial: Optional[str] = None


@router.post("/relatorios/exportar-fechamento-zip")
def compat_exportar_fechamento_zip(
    req: FechamentoZipRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Exporta pacote .ZIP de fechamento contábil/auditoria com resumo CSV + anexos dos títulos e comprovantes por colaborador."""
    import csv
    import zipfile

    q = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id)
    if req.data_ini:
        q = q.filter(Titulo.dt_vencimento >= _parse_date(req.data_ini, date.today()))
    if req.data_fim:
        q = q.filter(Titulo.dt_vencimento <= _parse_date(req.data_fim, date.today()))
    tits = q.order_by(Titulo.dt_vencimento.asc()).all()
    if not tits:
        raise HTTPException(status_code=404, detail="Nenhum título encontrado no período selecionado.")

    tit_ids = [t.id for t in tits]
    tits_map = {t.id: t for t in tits}
    itens_colab = (
        db.query(TituloItem)
        .filter(
            TituloItem.tenant_id == ctx.tenant_id,
            TituloItem.titulo_id.in_(tit_ids),
            TituloItem.unidade == "FOLHA_COLAB",
        )
        .all()
    )
    colab_by_id = {it.id: it for it in itens_colab}

    anexos_tit = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id.in_(tit_ids),
        )
        .all()
    )
    anexos_col = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO_COLAB",
            DocumentoAnexo.entidade_id.in_(list(colab_by_id.keys())),
        )
        .all()
        if colab_by_id
        else []
    )
    cnt_anexos_tit: dict[str, int] = {}
    for ax in anexos_tit:
        cnt_anexos_tit[ax.entidade_id] = cnt_anexos_tit.get(ax.entidade_id, 0) + 1

    buf_zip = io.BytesIO()
    with zipfile.ZipFile(buf_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        csv_io = io.StringIO()
        w = csv.writer(csv_io, delimiter=";")
        w.writerow(["Vencimento", "Data_Pagamento", "Documento", "Favorecido", "CPF_CNPJ", "Valor_Liquido", "Situacao", "Qtd_Anexos"])
        for t in tits:
            w.writerow([
                t.dt_vencimento.isoformat() if t.dt_vencimento else "",
                t.dt_pagamento.isoformat() if t.dt_pagamento else "",
                t.numero_documento or "",
                t.favorecido_nome or "",
                t.favorecido_doc or "",
                f"{float(to_dec(t.valor_liquido)):.2f}".replace(".", ","),
                "PAGO" if t.conciliado else "ABERTO",
                cnt_anexos_tit.get(t.id, 0),
            ])
        zf.writestr("00_RESUMO_FECHAMENTO.csv", ("\ufeff" + csv_io.getvalue()).encode("utf-8"))

        vistos_paths: set[str] = set()
        def _nome_seguro(s: str, lim: int = 50) -> str:
            return re.sub(r"[^A-Za-z0-9._-]+", "_", str(s or "").strip())[:lim] or "ITEM"

        for ax in anexos_tit:
            raw_b = _baixar_bytes_anexo(ax)
            if not raw_b:
                continue
            tx = tits_map.get(ax.entidade_id)
            pasta = f"Titulos/{_nome_seguro((tx.favorecido_nome if tx else '') or 'GERAL', 40)}_{_nome_seguro((tx.numero_documento if tx else '') or ax.entidade_id[:8], 25)}"
            arq_path = f"{pasta}/{_nome_seguro(ax.nome_original, 80)}"
            if arq_path in vistos_paths:
                arq_path = f"{pasta}/{ax.id[:6]}_{_nome_seguro(ax.nome_original, 70)}"
            vistos_paths.add(arq_path)
            zf.writestr(arq_path, raw_b)

        for ax in anexos_col:
            it = colab_by_id.get(ax.entidade_id)
            if not it:
                continue
            fil = (it.ncm or "Geral").strip()
            if req.filial and req.filial != "TODAS" and fil != req.filial:
                continue
            raw_b = _baixar_bytes_anexo(ax)
            if not raw_b:
                continue
            pasta = f"Colaboradores/{_nome_seguro(fil, 30)}/{_nome_seguro(it.descricao, 45)}"
            arq_path = f"{pasta}/{_nome_seguro(ax.nome_original, 80)}"
            if arq_path in vistos_paths:
                arq_path = f"{pasta}/{ax.id[:6]}_{_nome_seguro(ax.nome_original, 70)}"
            vistos_paths.add(arq_path)
            zf.writestr(arq_path, raw_b)

    buf_zip.seek(0)
    slug_ini = (req.data_ini or date.today().isoformat()).replace("-", "")
    slug_fim = (req.data_fim or date.today().isoformat()).replace("-", "")
    nome_zip = f"Fechamento_{slug_ini}_{slug_fim}.zip"
    return Response(
        content=buf_zip.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_zip}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.get("/anexos/{anexo_id}/download")
def compat_download_anexo(
    anexo_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    anexo = (
        db.query(DocumentoAnexo)
        .filter(DocumentoAnexo.id == anexo_id, DocumentoAnexo.tenant_id == ctx.tenant_id)
        .first()
    )
    if not anexo:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        dl_resp = requests.get(
            f"{sb_url}/storage/v1/object/{sb_bucket}/{anexo.storage_key}",
            headers={"Authorization": f"Bearer {sb_key}", "apikey": sb_key},
            timeout=25,
        )
        if dl_resp.status_code >= 400:
            raise HTTPException(status_code=404, detail="Arquivo não encontrado no Supabase Storage.")
        safe_dl = re.sub(r'["\\\r\n]+', "_", anexo.nome_original or "documento")
        return Response(
            content=dl_resp.content,
            media_type=anexo.mime_type or "application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{safe_dl}"'},
        )
    caminho = _diretorio_anexos_base() / anexo.storage_key
    if not caminho.exists():
        raise HTTPException(status_code=404, detail="Arquivo físico não encontrado no servidor.")
    return FileResponse(caminho, media_type=anexo.mime_type, filename=anexo.nome_original)


@router.delete("/anexos/{anexo_id}")
def compat_excluir_anexo(
    anexo_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    anexo = (
        db.query(DocumentoAnexo)
        .filter(DocumentoAnexo.id == anexo_id, DocumentoAnexo.tenant_id == ctx.tenant_id)
        .first()
    )
    if not anexo:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        try:
            requests.delete(
                f"{sb_url}/storage/v1/object/{sb_bucket}/{anexo.storage_key}",
                headers={"Authorization": f"Bearer {sb_key}", "apikey": sb_key},
                timeout=15,
            )
        except Exception:
            pass
    else:
        caminho = _diretorio_anexos_base() / anexo.storage_key
        try:
            if caminho.exists():
                os.remove(caminho)
        except OSError:
            pass
    db.delete(anexo)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_ANEXO_TITULO",
        "documentos_anexos",
        anexo_id,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True}


# ---------------------------------------------------------------------------
# REMESSA BANCÁRIA CNAB 240 MULTI-BANCO (CONTAS + PREVIEW + GERAÇÃO)
# ---------------------------------------------------------------------------

class ContaBancariaCompatRequest(BaseModel):
    banco_codigo: str = "341"
    banco_nome: Optional[str] = None
    agencia: str
    conta: str
    dac: Optional[str] = "0"
    convenio_sispag: Optional[str] = ""


class RemessaMultibancoRequest(BaseModel):
    conta_bancaria_id: Optional[str] = None
    banco_codigo: Optional[str] = None
    data_pagamento: Optional[str] = None
    todos_pendentes: bool = False
    titulo_ids: Optional[List[str]] = None
    finalidade_itau: int = 0


def _norm_nome_forn(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    sem = "".join(c for c in nfkd if not unicodedata.combining(c))
    toks = [t for t in re.sub(r"[^A-Za-z0-9\s]", " ", sem).upper().split() if t not in {"DE", "DA", "DO", "DOS", "DAS"}]
    return " ".join(toks)


def _indexar_fornecedores(forn_all: list[Fornecedor]):
    """Indexa fornecedores/colaboradores priorizando cadastros que possuem dados bancários ou PIX."""
    def _tem_pgto(f: Fornecedor) -> bool:
        return bool((f.dados_banco or "").strip() or (f.pix_chave or "").strip())

    ordenadas = sorted(forn_all, key=lambda f: (0 if _tem_pgto(f) else 1))
    by_id = {f.id: f for f in forn_all}
    by_doc: dict[str, Fornecedor] = {}
    by_nome: dict[str, Fornecedor] = {}
    lista_norm: list[tuple[str, list[str], Fornecedor]] = []
    for f in ordenadas:
        doc = limpar_documento(f.cnpj_cpf or "")
        if doc and doc not in by_doc:
            by_doc[doc] = f
        if f.razao_social:
            kn = _norm_nome_forn(f.razao_social)
            if kn:
                if kn not in by_nome:
                    by_nome[kn] = f
                lista_norm.append((kn, kn.split(), f))
    lista_norm.sort(key=lambda x: (0 if _tem_pgto(x[2]) else 1, -len(x[0])))
    return by_id, by_doc, by_nome, lista_norm


def _buscar_forn_colaborador(
    nome: str,
    cpf: str,
    by_doc: dict[str, Fornecedor],
    by_nome: dict[str, Fornecedor],
    lista_norm: list[tuple[str, list[str], Fornecedor]],
) -> Optional[Fornecedor]:
    """Busca colaborador por CPF, nome exato, prefixo/truncamento (30 chars Domínio) ou fuzzy OCR (ex.: THALANE <-> THAIANE)."""
    import difflib

    def _tem_pgto_f(f_cand: Optional[Fornecedor]) -> bool:
        return bool(f_cand and ((f_cand.dados_banco or "").strip() or (f_cand.pix_chave or "").strip()))

    cpf_limpo = limpar_documento(cpf or "")
    if cpf_limpo and validar_documento(cpf_limpo) and cpf_limpo in by_doc:
        f_doc = by_doc[cpf_limpo]
        if _tem_pgto_f(f_doc):
            return f_doc
    kn = _norm_nome_forn(nome)
    if kn and kn in by_nome:
        f_ex = by_nome[kn]
        if _tem_pgto_f(f_ex):
            return f_ex

    toks = kn.split()
    if len(toks) >= 2 and len(kn) >= 6:
        tok_set = set(toks)
        for k_norm, k_toks, f in lista_norm:
            if len(k_toks) < 2 or len(k_norm) < 6:
                continue
            # Prefixo com espaço ou corte no meio de palavra (Domínio corta em 30 caracteres: FONSE -> FONSECA, PINHEI -> PINHEIRO)
            if kn.startswith(k_norm + " ") or k_norm.startswith(kn + " "):
                return f
            if min(len(kn), len(k_norm)) >= 12 and toks[0] == k_toks[0] and (kn.startswith(k_norm) or k_norm.startswith(kn)):
                return f
            if k_toks[0] == toks[0] and (set(k_toks).issubset(tok_set) or tok_set.issubset(set(k_toks))):
                return f
            # Todos os tokens iniciais iguais + último token truncado/ruidoso (ex: MONALISA CARVALHO SOUSA RT <-> ROSA)
            n_comum = min(len(toks), len(k_toks)) - 1
            if n_comum >= 2 and toks[:n_comum] == k_toks[:n_comum]:
                ult_a, ult_b = toks[n_comum], k_toks[n_comum]
                if ult_a.startswith(ult_b) or ult_b.startswith(ult_a) or (len(" ".join(toks[:n_comum])) >= 14 and min(len(ult_a), len(ult_b)) <= 3):
                    return f

        # Match único por 1º nome + último sobrenome (ex: "ANA PAULA MELLO" <-> "ANA PAULA SANTANA MELLO")
        cands_pontas = [
            f
            for k_norm, k_toks, f in lista_norm
            if len(k_toks) >= 2 and toks[0] == k_toks[0] and (toks[-1] == k_toks[-1] or (min(len(toks[-1]), len(k_toks[-1])) >= 5 and (k_toks[-1].startswith(toks[-1]) or toks[-1].startswith(k_toks[-1]))))
        ]
        cands_pontas_pgto = [f for f in cands_pontas if _tem_pgto_f(f)]
        if len(cands_pontas_pgto) == 1:
            return cands_pontas_pgto[0]
        if len(cands_pontas) == 1 and not cands_pontas_pgto:
            return cands_pontas[0]

        # Caso OCR tenha cortado o 1º nome (ex: "SOARES OLIVEIRA SANTO" -> "ADRIANA SOARES OLIVEIRA SANTOS")
        if len(toks) >= 2 and len(kn) >= 14:
            candidatos_sufixo = []
            for k_norm, k_toks, f in lista_norm:
                if len(k_toks) > len(toks):
                    sub = k_norm
                    if kn in sub or (len(toks) >= 2 and all(any(kt.startswith(t) for kt in k_toks) for t in toks)):
                        candidatos_sufixo.append(f)
            cands_suf_pgto = [f for f in candidatos_sufixo if _tem_pgto_f(f)]
            if len(cands_suf_pgto) == 1:
                return cands_suf_pgto[0]
            if len(candidatos_sufixo) == 1:
                return candidatos_sufixo[0]

        # Fuzzy similarity para erros simples de OCR (ex: THALANE ALVES SANTOS <-> THAIANE ALVES SANTOS)
        melhor_f = None
        melhor_ratio = 0.0
        for k_norm, k_toks, f in lista_norm:
            if len(k_toks) < 2 or min(len(kn), len(k_norm)) < 10:
                continue
            if toks[0][:2] != k_toks[0][:2]:
                continue
            ratio = difflib.SequenceMatcher(None, kn, k_norm).ratio()
            if ratio >= 0.88 and ratio > melhor_ratio:
                melhor_ratio = ratio
                melhor_f = f
        if melhor_f is not None:
            return melhor_f

    if cpf_limpo and cpf_limpo in by_doc:
        return by_doc[cpf_limpo]
    return by_nome.get(kn) if kn else None


def _classificar_origem_e_finalidade_remessa(
    t: Titulo,
    pc_map: dict[str, str],
    cc_map: dict[str, str],
) -> tuple[str, str, int, str]:
    cat_label = pc_map.get(t.plano_conta_id or "") or cc_map.get(t.centro_custo_id or "") or ""
    origem_desc = (t.descricao or t.favorecido_nome or "").split("•")[0].split("|")[0].strip()
    ctx = f"{cat_label} {t.tipo_documento or ''} {t.numero_documento or ''} {t.descricao or ''} {t.favorecido_nome or ''}".upper()
    if "21410" in ctx or "RESCIS" in ctx:
        return cat_label, origem_desc, 10, "Rescisão"
    if "21416" in ctx or "13º" in ctx or "13 SAL" in ctx or "DECIMO" in ctx:
        return cat_label, origem_desc, 6, "13º Salário"
    if "21409" in ctx or "FERIAS" in ctx or "FÉRIAS" in ctx:
        return cat_label, origem_desc, 2, "Férias"
    if "21404" in ctx or "VALE TRANSPORTE" in ctx:
        return cat_label, origem_desc, 3, "Vale Transporte"
    if "21405" in ctx or "ALIMENTA" in ctx:
        return cat_label, origem_desc, 4, "Vale Alimentação"
    if "21421" in ctx or "ADIANTAMENT" in ctx:
        return cat_label, origem_desc, 9, "Adiantamento"
    if "22101" in ctx or "BONIFIC" in ctx or "CORRIDINH" in ctx or "PREMIA" in ctx:
        return cat_label, origem_desc, 14, "Bonificação"
    if "21412" in ctx or "DOMINGO" in ctx or "FERIADO" in ctx:
        return cat_label, origem_desc, 14, "Domingos / Feriados"
    if "21401" in ctx or "SALAR" in ctx or "SALÁR" in ctx:
        return cat_label, origem_desc, 1, "Salário"
    if (t.tipo_documento or "").upper() in ("FOLHA", "FOLHA_LOTE", "DOMINGO_FERIADO", "PESSOAL_DP"):
        return cat_label, origem_desc, 14, "Folha / Extras"
    return cat_label, origem_desc, 13, "Pagamento"


def _carregar_candidatos_remessa(
    db: Session,
    tenant_id: str,
    empresa_id: str,
    data_pagamento: Optional[str],
    todos_pendentes: bool,
    titulo_ids: Optional[List[str]],
) -> list[dict]:
    from ...core.validators import validar_cnpj, validar_cpf

    item_filtro_por_titulo: dict[str, set[str]] = {}
    q = db.query(Titulo).filter(
        Titulo.tenant_id == tenant_id,
        Titulo.empresa_id == empresa_id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.conciliado.is_(False),
        Titulo.status.in_(["PENDENTE", "APROVADO"]),
    )
    if titulo_ids:
        raw_ids = []
        for tid in titulo_ids:
            tid_s = str(tid or "").strip()
            item_id_sel = None
            if "::ITEM::" in tid_s:
                tid_s, item_id_sel = tid_s.split("::ITEM::", 1)
                item_id_sel = item_id_sel.strip()
            _, raw_id = _strip_ref_id(tid_s)
            if raw_id.startswith("NF_"):
                raw_id = raw_id[3:].strip()
            if raw_id:
                raw_ids.append(raw_id)
                if item_id_sel:
                    item_filtro_por_titulo.setdefault(raw_id, set()).add(item_id_sel)
        q = q.filter(Titulo.id.in_(list(dict.fromkeys(raw_ids))))
    elif data_pagamento and not todos_pendentes:
        dt_alvo = _parse_date(data_pagamento)
        if dt_alvo:
            q = q.filter(Titulo.dt_vencimento == dt_alvo)

    titulos_db = q.order_by(Titulo.dt_vencimento.asc(), Titulo.favorecido_nome.asc()).all()

    pc_map: dict[str, str] = {}
    cc_map: dict[str, str] = {}
    if titulos_db:
        pc_map = {
            p.id: f"{p.codigo} - {p.nome}"
            for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == tenant_id).all()
        }
        cc_map = {
            c.id: c.nome
            for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == tenant_id).all()
        }

    # Mapa de fornecedores/colaboradores (Chave PIX + Dados Bancários) por ID, CPF/CNPJ ou Nome
    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == tenant_id).all()
    forn_by_id, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    # Itens de lote de pessoal (unidade == 'FOLHA_COLAB') para desmembramento automático na remessa
    tit_ids_list = [t.id for t in titulos_db]
    folha_itens_map: dict[str, list[TituloItem]] = {}
    if tit_ids_list:
        for it in (
            db.query(TituloItem)
            .filter(
                TituloItem.tenant_id == tenant_id,
                TituloItem.titulo_id.in_(tit_ids_list),
                TituloItem.unidade == "FOLHA_COLAB",
            )
            .order_by(TituloItem.numero_item.asc())
            .all()
        ):
            folha_itens_map.setdefault(it.titulo_id, []).append(it)

    candidatos = []
    for t in titulos_db:
        cat_label_t, origem_desc_t, fin_auto_t, fin_rot_t = _classificar_origem_e_finalidade_remessa(t, pc_map, cc_map)
        itens_colab = folha_itens_map.get(t.id, [])
        fav_up = (t.favorecido_nome or "").upper()
        eh_operadora_ext = any(op in fav_up for op in ("TICKET", "SALVADOR", "TRANSCARD", "METROPASSE", "SST MAIS", "RIOMED", "SINDICATO", "SINDECOLF", "CAIXA ECONOMICA"))
        eh_lote_folha_cc = (
            bool(itens_colab)
            and not (t.cod_barras or "").strip()
            and not eh_operadora_ext
            and ("FOLHA" in (t.forma_pgto or "").upper() or (t.tipo_documento or "").upper() in ("FOLHA", "FOLHA_LOTE", "DOMINGO_FERIADO", "FERIAS", "RESCISAO"))
        )
        if eh_lote_folha_cc:
            itens_sel = item_filtro_por_titulo.get(t.id)
            for it in itens_colab:
                if itens_sel is not None and it.id not in itens_sel:
                    continue
                cpf_it = limpar_documento(it.codigo_produto or "")
                nome_it = (it.descricao or "").strip()
                cpf_it_valido = validar_cpf(cpf_it) or validar_cnpj(cpf_it)
                forn_c = _buscar_forn_colaborador(
                    nome_it,
                    cpf_it if cpf_it_valido else "",
                    forn_by_doc,
                    forn_by_nome,
                    forn_lista_norm,
                )
                raw_fn = (it.fornecedor_nome or "").strip()
                if raw_fn.upper().startswith("PIX:"):
                    pix_it = raw_fn[4:].strip()
                    db_it = ""
                else:
                    pix_it = ""
                    db_it = raw_fn
                db_c = (
                    (forn_c.dados_banco.strip() if forn_c and forn_c.dados_banco else "")
                    or db_it
                )
                # Nunca deixa um RG / Identidade (não-CPF) vindo do Relatório de Líquidos sobrescrever o CPF válido do cadastro
                cpf_cad = limpar_documento(forn_c.cnpj_cpf or "") if (forn_c and forn_c.cnpj_cpf) else ""
                cpf_cad_valido = validar_cpf(cpf_cad) or validar_cnpj(cpf_cad)
                doc_c = (cpf_it if cpf_it_valido else "") or (cpf_cad if cpf_cad_valido else "") or cpf_cad or cpf_it
                pix_c = pix_it or (forn_c.pix_chave.strip() if forn_c and forn_c.pix_chave else "")
                prefer_pix = bool(pix_it) or ("PIX" in (t.forma_pgto or "").upper() and bool(pix_c))
                forma_c = "PIX" if prefer_pix else ("FOLHA ITAÚ (C/C)" if (db_c or not pix_c) else "PIX")
                candidatos.append({
                    "id": f"{t.id}::ITEM::{it.id}",
                    "db_id": t.id,
                    "numero_nf": t.numero_documento,
                    "numero_doc": t.numero_documento,
                    "numero_tx": t.numero_tx,
                    "fornecedor": (forn_c.razao_social.strip() if forn_c and forn_c.razao_social and len(nome_it) < len(forn_c.razao_social.strip()) else nome_it) or t.favorecido_nome,
                    "fornecedor_tipo": "COLABORADOR",
                    "favorecido_doc": doc_c,
                    "dt_vencimento": t.dt_vencimento.isoformat(),
                    "valor_liquido": str(to_dec(it.valor_total)),
                    "valor_bruto": str(to_dec(it.valor_total)),
                    "forma_pgto": forma_c,
                    "cod_barras": "",
                    "pix_chave": pix_c,
                    "dados_banco": db_c,
                    "filial": (
                        (it.ncm or "").strip()
                        or (forn_c.categoria_padrao.strip() if forn_c and forn_c.categoria_padrao and forn_c.categoria_padrao.startswith(("Boah -", "Solar -")) else "")
                        or resolver_filial_colaborador(nome_it, fallback="")
                    ),
                    "categoria": cat_label_t,
                    "origem_titulo_id": t.id,
                    "origem_titulo_desc": origem_desc_t,
                    "finalidade_itau_auto": fin_auto_t,
                    "finalidade_itau_rotulo": fin_rot_t,
                })
            continue

        doc_tit_limpo = limpar_documento(t.favorecido_doc or "")
        forn_obj = (
            forn_by_id.get(t.fornecedor_id or "")
            or forn_by_doc.get(doc_tit_limpo)
            or _buscar_forn_colaborador(
                t.favorecido_nome or "",
                doc_tit_limpo if (validar_cpf(doc_tit_limpo) or validar_cnpj(doc_tit_limpo)) else "",
                forn_by_doc,
                forn_by_nome,
                forn_lista_norm,
            )
        )
        pix_final = (t.pix_chave or "").strip() or (forn_obj.pix_chave.strip() if forn_obj and forn_obj.pix_chave else "")
        dados_banco_final = (forn_obj.dados_banco.strip() if forn_obj and forn_obj.dados_banco else "")
        forn_tipo = (forn_obj.tipo if forn_obj else "") or ""
        doc_tit_val = doc_tit_limpo if (validar_cpf(doc_tit_limpo) or validar_cnpj(doc_tit_limpo)) else ""
        doc_cad_limpo = limpar_documento(forn_obj.cnpj_cpf or "") if (forn_obj and forn_obj.cnpj_cpf) else ""
        doc_final = doc_tit_val or doc_cad_limpo or (t.favorecido_doc or "").strip()
        candidatos.append({
            "id": t.id,
            "db_id": t.id,
            "numero_nf": t.numero_documento,
            "numero_doc": t.numero_documento,
            "numero_tx": t.numero_tx,
            "fornecedor": t.favorecido_nome,
            "fornecedor_tipo": forn_tipo,
            "favorecido_doc": doc_final,
            "dt_vencimento": t.dt_vencimento.isoformat(),
            "valor_liquido": str(to_dec(t.valor_liquido)),
            "valor_bruto": str(to_dec(t.valor_bruto)),
            "forma_pgto": t.forma_pgto or "",
            "cod_barras": t.cod_barras or "",
            "pix_chave": pix_final,
            "dados_banco": dados_banco_final,
            "categoria": cat_label_t,
            "origem_titulo_id": t.id,
            "origem_titulo_desc": origem_desc_t,
            "finalidade_itau_auto": fin_auto_t,
            "finalidade_itau_rotulo": fin_rot_t,
        })
    return candidatos


def _resolver_conta_remessa(
    db: Session,
    tenant_id: str,
    empresa_id: str,
    conta_bancaria_id: Optional[str],
    banco_codigo_override: Optional[str],
) -> tuple[Optional[ContaBancaria], dict[str, str]]:
    conta = None
    if conta_bancaria_id:
        conta = (
            db.query(ContaBancaria)
            .filter(
                ContaBancaria.tenant_id == tenant_id,
                ContaBancaria.id == conta_bancaria_id,
                ContaBancaria.ativo.is_(True),
            )
            .first()
        )
    if not conta:
        conta = (
            db.query(ContaBancaria)
            .filter(
                ContaBancaria.tenant_id == tenant_id,
                ContaBancaria.empresa_id == empresa_id,
                ContaBancaria.ativo.is_(True),
            )
            .order_by(ContaBancaria.criado_em.asc())
            .first()
        )

    cod = banco_codigo_override or (conta.banco_codigo if conta else "341")
    nome = conta.banco_nome if (conta and not banco_codigo_override) else None
    perfil = obter_perfil_banco(cod, nome)
    return conta, perfil


@router.get("/contas-bancarias")
def compat_listar_contas_bancarias(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    contas = (
        db.query(ContaBancaria)
        .filter(
            ContaBancaria.tenant_id == ctx.tenant_id,
            ContaBancaria.empresa_id == emp.id,
            ContaBancaria.ativo.is_(True),
        )
        .order_by(ContaBancaria.criado_em.asc())
        .all()
    )
    return {
        "success": True,
        "contas": [
            {
                "id": c.id,
                "banco_codigo": c.banco_codigo,
                "banco_nome": c.banco_nome,
                "agencia": c.agencia,
                "conta": c.conta,
                "dac": c.dac,
                "convenio_sispag": c.convenio_sispag or "",
            }
            for c in contas
        ],
        "bancos_suportados": [
            {"codigo": b["codigo"], "label": b["label"], "nome": b["nome"], "sigla": b["sigla"]}
            for b in BANCOS_CNAB240.values()
        ],
    }


@router.post("/contas-bancarias")
def compat_salvar_conta_bancaria(
    req: ContaBancariaCompatRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    perfil = obter_perfil_banco(req.banco_codigo, req.banco_nome)
    ag = re.sub(r"\D", "", req.agencia or "")
    cc = re.sub(r"\D", "", req.conta or "")
    dac = (req.dac or "0").strip()[:2] or "0"
    if not ag or not cc:
        raise HTTPException(status_code=422, detail="Informe Agência e Conta Corrente válidas.")

    conta = ContaBancaria(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        banco_codigo=perfil["codigo"],
        banco_nome=(req.banco_nome or perfil["nome"]).strip()[:80],
        agencia=ag[:10],
        conta=cc[:20],
        dac=dac,
        convenio_sispag=(req.convenio_sispag or "").strip()[:30] or None,
        ativo=True,
    )
    db.add(conta)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_CONTA_BANCARIA",
        "contas_bancarias",
        conta.id,
        dados_depois={"banco": conta.banco_codigo, "agencia": conta.agencia, "conta": conta.conta},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "conta": {
            "id": conta.id,
            "banco_codigo": conta.banco_codigo,
            "banco_nome": conta.banco_nome,
            "agencia": conta.agencia,
            "conta": conta.conta,
            "dac": conta.dac,
            "convenio_sispag": conta.convenio_sispag or "",
        },
    }


@router.post("/remessa/preview")
def compat_preview_remessa_multibanco(
    req: RemessaMultibancoRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    conta, perfil = _resolver_conta_remessa(
        db, ctx.tenant_id, emp.id, req.conta_bancaria_id, req.banco_codigo
    )
    candidatos = _carregar_candidatos_remessa(
        db, ctx.tenant_id, emp.id, req.data_pagamento, req.todos_pendentes, req.titulo_ids
    )
    validos, rejeitados = classificar_titulos_cnab(candidatos, banco_pagador=perfil["codigo"])

    lotes_map: dict[str, dict] = {}
    rotulos = {
        "BOLETO_MESMO_BANCO": f"Boletos Mesmo Banco ({perfil['sigla']})",
        "BOLETO_OUTRO_BANCO": "Boletos Outros Bancos",
        "ARRECADACAO": "Concessionárias / Tributos (Seg. O)",
        "PIX_CHAVE": "PIX Transferência por Chave (Seg. A+B)",
        "FOLHA_CREDITO_CC": "Folha Pagamento Crédito C/C (Seg. A+B)",
    }
    validos_out = []
    total_val = 0.0
    for v in validos:
        val_f = round(v["_valor_centavos"] / 100.0, 2)
        total_val += val_f
        tp = v["_tipo_lote"]
        if tp not in lotes_map:
            lotes_map[tp] = {"tipo": tp, "rotulo": rotulos.get(tp, tp), "qtd": 0, "valor": 0.0}
        lotes_map[tp]["qtd"] += 1
        lotes_map[tp]["valor"] = round(lotes_map[tp]["valor"] + val_f, 2)
        validos_out.append({
            "id": v["id"],
            "numero_doc": v["numero_doc"],
            "fornecedor": v["fornecedor"],
            "dt_vencimento": v["dt_vencimento"],
            "valor": val_f,
            "tipo_lote": tp,
            "rotulo_lote": rotulos.get(tp, tp),
            "identificador_pgto": v.get("_identificador_pgto", ""),
            "filial": v.get("filial", ""),
            "categoria": v.get("categoria", ""),
            "origem_titulo_id": v.get("origem_titulo_id", v["db_id"]),
            "origem_titulo_desc": v.get("origem_titulo_desc", ""),
            "finalidade_itau_auto": v.get("finalidade_itau_auto", 14),
            "finalidade_itau_rotulo": v.get("finalidade_itau_rotulo", ""),
        })

    return {
        "success": True,
        "conta_configurada": bool(conta or (config.ITAU_AGENCIA and config.ITAU_CONTA)),
        "banco": perfil,
        "conta": (
            {
                "id": conta.id,
                "banco_codigo": conta.banco_codigo,
                "banco_nome": conta.banco_nome,
                "agencia": conta.agencia,
                "conta": conta.conta,
                "dac": conta.dac,
                "convenio_sispag": conta.convenio_sispag or "",
            }
            if conta
            else None
        ),
        "lotes": list(lotes_map.values()),
        "validos": validos_out,
        "rejeitados": rejeitados,
        "totais": {
            "qtd_validos": len(validos_out),
            "qtd_rejeitados": len(rejeitados),
            "valor_total": round(total_val, 2),
        },
    }


@router.post("/remessa/gerar")
def compat_gerar_remessa_multibanco(
    req: RemessaMultibancoRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    conta, perfil = _resolver_conta_remessa(
        db, ctx.tenant_id, emp.id, req.conta_bancaria_id, req.banco_codigo
    )
    agencia = conta.agencia if conta else config.ITAU_AGENCIA
    num_conta = conta.conta if conta else config.ITAU_CONTA
    dac = conta.dac if conta else (config.ITAU_DAC or "0")
    convenio = (conta.convenio_sispag or "") if conta else ""
    if not agencia or not num_conta:
        raise HTTPException(
            status_code=400,
            detail="Cadastre uma Conta Bancária da empresa (botão '+ Nova Conta') para gerar a remessa CNAB 240.",
        )

    candidatos = _carregar_candidatos_remessa(
        db, ctx.tenant_id, emp.id, req.data_pagamento, req.todos_pendentes, req.titulo_ids
    )
    dt_pgto = (req.data_pagamento or date.today().isoformat())[:10]
    ag_norm = re.sub(r"\D", "", str(agencia or "")).lstrip("0")
    cc_norm = re.sub(r"\D", "", str(num_conta or "")).lstrip("0")
    cnpj_rem = emp.cnpj
    razao_rem = emp.razao_social
    if ag_norm == "334" and cc_norm == "98775":
        cnpj_rem = "10436619000105"
        razao_rem = "BOAH"
    elif ag_norm == "334" and cc_norm == "98936":
        cnpj_rem = "26607445000128"
        razao_rem = "SOLAR SERVICOS DE APOIO ADMINISTRATIVO LTDA"
    try:
        conteudo, resumo = gerar_cnab240_multibanco(
            candidatos,
            banco_codigo=perfil["codigo"],
            banco_nome=perfil["nome"],
            cnpj_empresa=cnpj_rem,
            razao_social=razao_rem,
            agencia=agencia,
            conta=num_conta,
            dac=dac,
            convenio=convenio,
            data_pagamento=dt_pgto,
            cidade=emp.cidade,
            cep=emp.cep,
            uf=emp.uf,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    nome_arquivo = f"R{dt_pgto[8:10]}{dt_pgto[5:7]}{datetime.now().strftime('%M')}.REM"
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_CNAB_MULTIBANCO",
        "titulos",
        nome_arquivo,
        dados_depois=resumo,
        ip=extrair_ip(request),
    )
    db.commit()
    return Response(
        content=conteudo,
        media_type="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/remessa/conferir-pdf-itau")
async def compat_conferir_pdf_itau(
    arquivo: UploadFile = File(...),
    data_pagamento: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Cruza o PDF 'consulta de pagamentos, transferências e Pix' do Itaú com os títulos em aberto no sistema."""
    raw = await arquivo.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Arquivo PDF vazio.")
    try:
        parsed = parse_pdf_consulta_pagamentos_itau(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro ao ler PDF do Itaú: {exc}")

    itens_itau = parsed.get("itens") or []
    if not itens_itau:
        raise HTTPException(status_code=400, detail="Nenhum pagamento reconhecido no PDF do Itaú.")

    dt_ini = parsed.get("periodo_ini") or (data_pagamento or date.today().isoformat())[:10]
    dt_fim = parsed.get("periodo_fim") or dt_ini

    abertos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            ~Titulo.status.in_(["PAGO", "CONCILIADO", "CANCELADO"]),
        )
        .order_by(Titulo.dt_vencimento.asc(), Titulo.valor_liquido.desc())
        .all()
    )

    def _norm_txt(s: str) -> str:
        return re.sub(r"[^A-Z0-9]+", " ", (s or "").upper()).strip()

    def _doc_bate(doc_itau_raw: str, doc_sis: str) -> bool:
        d_sis = re.sub(r"\D", "", doc_sis or "")
        if not d_sis:
            return False
        # CPF mascarado do Itaú: ***.144.215-** -> compara os 6 dígitos centrais!
        if "*" in (doc_itau_raw or "") and len(d_sis) == 11:
            miolo = re.sub(r"\D", "", doc_itau_raw)
            return len(miolo) == 6 and d_sis[3:9] == miolo
        d_itau = re.sub(r"\D", "", doc_itau_raw or "")
        return bool(d_itau and d_itau == d_sis)

    def _nome_bate(fav_itau: str, fav_sis: str) -> bool:
        a = set(_norm_txt(fav_itau).split())
        b = set(_norm_txt(fav_sis).split())
        comuns = {w for w in (a & b) if len(w) >= 3}
        return len(comuns) >= 1

    usados_sis: set[str] = set()
    batidos: list[dict[str, Any]] = []
    so_itau: list[dict[str, Any]] = []

    for it in itens_itau:
        val_it = round(float(it["valor"]), 2)
        cands = [
            t for t in abertos
            if t.id not in usados_sis and abs(round(float(t.valor_liquido or 0), 2) - val_it) < 0.02
        ]
        escolhido = None
        if cands:
            # Prioridade: (mesmo CNPJ/CPF ou nome) + (vencimento no período)
            def _score(t: Titulo) -> tuple[int, int, int]:
                s_doc = 1 if _doc_bate(it["doc"], t.favorecido_doc or "") else 0
                s_nome = 1 if _nome_bate(it["favorecido"], t.favorecido_nome or "") else 0
                dt_s = t.dt_vencimento.isoformat() if t.dt_vencimento else ""
                s_dt = 1 if (dt_ini <= dt_s <= dt_fim) else 0
                return (s_doc, s_nome, s_dt)

            cands.sort(key=_score, reverse=True)
            best = cands[0]
            if _doc_bate(it["doc"], best.favorecido_doc or "") or _nome_bate(it["favorecido"], best.favorecido_nome or ""):
                escolhido = best
            elif len(cands) == 1:
                escolhido = best

        if escolhido:
            usados_sis.add(escolhido.id)
            batidos.append({
                "itau": it,
                "sistema": {
                    "id": escolhido.id,
                    "numero_doc": escolhido.numero_documento,
                    "fornecedor": escolhido.favorecido_nome,
                    "cnpj": escolhido.favorecido_doc or "",
                    "dt_vencimento": escolhido.dt_vencimento.isoformat() if escolhido.dt_vencimento else "",
                    "valor": round(float(escolhido.valor_liquido or 0), 2),
                    "forma_pgto": escolhido.forma_pgto,
                },
            })
        else:
            so_itau.append(it)

    so_sistema = []
    for t in abertos:
        if t.id in usados_sis:
            continue
        dt_s = t.dt_vencimento.isoformat() if t.dt_vencimento else ""
        if dt_ini <= dt_s <= dt_fim:
            so_sistema.append({
                "id": t.id,
                "numero_doc": t.numero_documento,
                "fornecedor": t.favorecido_nome,
                "cnpj": t.favorecido_doc or "",
                "dt_vencimento": dt_s,
                "valor": round(float(t.valor_liquido or 0), 2),
                "forma_pgto": t.forma_pgto,
            })

    total_itau = round(sum(x["valor"] for x in itens_itau), 2)
    total_batidos = round(sum(x["itau"]["valor"] for x in batidos), 2)
    total_so_itau = round(sum(x["valor"] for x in so_itau), 2)
    total_so_sistema = round(sum(x["valor"] for x in so_sistema), 2)

    return {
        "resumo": {
            "agencia_conta": parsed.get("agencia_conta") or "",
            "periodo_ini": dt_ini,
            "periodo_fim": dt_fim,
            "qtd_itau": len(itens_itau),
            "qtd_declarada_pdf": parsed.get("qtd_declarada") or len(itens_itau),
            "total_itau": total_itau,
            "total_declarado_pdf": parsed.get("total_declarado") or total_itau,
            "qtd_batidos": len(batidos),
            "total_batidos": total_batidos,
            "qtd_so_itau": len(so_itau),
            "total_so_itau": total_so_itau,
            "qtd_so_sistema": len(so_sistema),
            "total_so_sistema": total_so_sistema,
        },
        "batidos": batidos,
        "so_itau": so_itau,
        "so_sistema": so_sistema,
    }


@router.post("/remessa/itau-planilha-salarios")
def compat_gerar_planilha_itau_salarios(
    req: RemessaMultibancoRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Gera planilha Excel (.xlsx) no layout oficial Itaú BBA 'Salários e RH - inclusão de pagamento por arquivo' (7 colunas A-G, sem cabeçalho)."""
    import openpyxl

    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    candidatos = _carregar_candidatos_remessa(
        db, ctx.tenant_id, emp.id, req.data_pagamento, req.todos_pendentes, req.titulo_ids
    )
    finalidade_fixa = req.finalidade_itau if (req.finalidade_itau and 1 <= int(req.finalidade_itau) <= 14) else None
    dt_pgto = (req.data_pagamento or date.today().isoformat())[:10]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Salarios"

    qtd_linhas = 0
    total_valor = 0.0
    for c in candidatos:
        conta_info = parse_dados_conta_bancaria(c.get("dados_banco") or "", banco_padrao="341")
        if not conta_info or conta_info.get("banco") != "341":
            continue
        val_num = round(float(c.get("valor_liquido") or c.get("valor_bruto") or 0), 2)
        if val_num <= 0:
            continue

        ag = re.sub(r"\D", "", conta_info["agencia"]).zfill(4)[-4:]
        cc = re.sub(r"\D", "", conta_info["conta"]).zfill(5)[-5:]
        dac = (re.sub(r"[^0-9Xx]", "", conta_info["dac"]) or "0")[0].upper()
        nome = re.sub(r"\s+", " ", str(c.get("fornecedor") or "")).strip()[:60]
        cpf = limpar_documento(c.get("favorecido_doc") or "").zfill(11)[-11:]
        fin_linha = finalidade_fixa if finalidade_fixa is not None else int(c.get("finalidade_itau_auto") or 14)

        qtd_linhas += 1
        total_valor = round(total_valor + val_num, 2)
        ws.append([ag, cc, dac, nome, cpf, int(fin_linha), val_num])
        r = qtd_linhas
        ws.cell(row=r, column=1).number_format = "@"
        ws.cell(row=r, column=2).number_format = "@"
        ws.cell(row=r, column=3).number_format = "@"
        ws.cell(row=r, column=5).number_format = "@"
        ws.cell(row=r, column=6).number_format = "0"
        ws.cell(row=r, column=7).number_format = "0.00"

    if qtd_linhas == 0:
        raise HTTPException(
            status_code=400,
            detail="Nenhum colaborador com agência/conta bancária encontrada para gerar a planilha Itaú Salários.",
        )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    nome_arquivo = f"ItauSalarios_{dt_pgto[8:10]}{dt_pgto[5:7]}.xlsx"
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_PLANILHA_ITAU_SALARIOS",
        "titulos",
        nome_arquivo,
        dados_depois={"qtd": qtd_linhas, "total": total_valor, "finalidade": finalidade_fixa or "AUTO"},
        ip=extrair_ip(request),
    )
    db.commit()
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/fornecedores/importar-favorecidos-itau")
async def compat_importar_favorecidos_itau(
    request: Request,
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    import csv
    import zipfile
    import xml.etree.ElementTree as ET
    from html.parser import HTMLParser

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")

    def _ler_linhas_tabular(raw_bytes: bytes) -> list[list[str]]:
        if raw_bytes[:4] == b"\xd0\xcf\x11\xe0":
            try:
                import xlrd
                wb = xlrd.open_workbook(file_contents=raw_bytes)
                sh = wb.sheet_by_index(0)
                return [
                    [str(sh.cell_value(r, c)).strip() for c in range(sh.ncols)]
                    for r in range(sh.nrows)
                ]
            except Exception as e_xls:
                raise HTTPException(
                    status_code=422,
                    detail=f"Não foi possível ler o .xls binário ({e_xls}). Abra no Excel e salve como .xlsx ou .csv.",
                )
        # 1. XLSX (ZIP OOXML) usando apenas stdlib
        if raw_bytes[:2] == b"PK":
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    shared: list[str] = []
                    if "xl/sharedStrings.xml" in zf.namelist():
                        root_ss = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                        for si in root_ss.iter():
                            if si.tag.endswith("}si") or si.tag == "si":
                                txt = "".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t")
                                shared.append(txt)
                    sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
                    if sheet_names:
                        root_sh = ET.fromstring(zf.read(sheet_names[0]))
                        rows_out: list[list[str]] = []
                        for row_el in root_sh.iter():
                            if row_el.tag.endswith("}row") or row_el.tag == "row":
                                row_vals: list[str] = []
                                for c_el in row_el:
                                    t_attr = c_el.attrib.get("t", "")
                                    v_txt = ""
                                    for ch in c_el.iter():
                                        if (ch.tag.endswith("}v") or ch.tag == "v" or ch.tag.endswith("}t") or ch.tag == "t") and ch.text:
                                            v_txt += ch.text
                                    if t_attr == "s" and v_txt.isdigit() and int(v_txt) < len(shared):
                                        v_txt = shared[int(v_txt)]
                                    row_vals.append(v_txt.strip())
                                if any(row_vals):
                                    rows_out.append(row_vals)
                        if rows_out:
                            return rows_out
            except Exception:
                pass

        # Decodifica texto para HTML (.xls) ou CSV/TXT
        texto = None
        for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                texto = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if texto is None:
            texto = raw_bytes.decode("latin-1", errors="replace")

        # 2. XLS em formato HTML (comum no Itaú)
        if "<table" in texto.lower() and "<tr" in texto.lower():
            class _TblParser(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.rows: list[list[str]] = []
                    self.cur_row: list[str] = []
                    self.cur_cell: list[str] = []
                    self.in_cell = False

                def handle_starttag(self, tag, attrs):
                    if tag in ("tr",):
                        self.cur_row = []
                    elif tag in ("td", "th"):
                        self.in_cell = True
                        self.cur_cell = []

                def handle_endtag(self, tag):
                    if tag in ("td", "th") and self.in_cell:
                        self.cur_row.append("".join(self.cur_cell).strip())
                        self.in_cell = False
                    elif tag == "tr" and self.cur_row:
                        self.rows.append(self.cur_row)

                def handle_data(self, data):
                    if self.in_cell:
                        self.cur_cell.append(data)

            p = _TblParser()
            p.feed(texto)
            if p.rows:
                return p.rows

        # 3. CSV / TXT
        linhas_txt = [ln for ln in texto.splitlines() if ln.strip()]
        delim = ";" if any(ln.count(";") > ln.count(",") for ln in linhas_txt[:15]) else ","
        return list(csv.reader(linhas_txt, delimiter=delim))

    def _extrair_registros_pdf_itau(pdf_bytes: bytes) -> list[dict[str, str]]:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        texto_pdf = "\n".join((pg.extract_text() or "") for pg in reader.pages)
        regs_pdf: list[dict[str, str]] = []
        pat_ag_cc = re.compile(
            r"(?:ag(?:[êe]ncia)?\s*[:\-]?\s*(\d{3,5})\s*[/\-|\s]*(?:c/c|cc|conta)\s*[:\-]?\s*(\d{4,12}\s*[-]?\s*[0-9Xx]?)|(\d{4})\s*/\s*(\d{4,12}-[0-9Xx]))",
            re.IGNORECASE,
        )
        pat_cpf = re.compile(r"\b(\d{3}\.?\d{3}\.?\d{3}-?\d{2})\b")
        for ln in texto_pdf.splitlines():
            ln_clean = " ".join(ln.split())
            if not ln_clean:
                continue
            m_ag = pat_ag_cc.search(ln_clean)
            if not m_ag:
                continue
            ag_val = m_ag.group(1) or m_ag.group(3) or ""
            cc_val = (m_ag.group(2) or m_ag.group(4) or "").replace(" ", "")
            if not ag_val or not cc_val:
                continue
            dados_conta = f"ag: {ag_val.zfill(4)} c/c: {cc_val}"
            m_cpf = pat_cpf.search(ln_clean)
            cpf_val = limpar_documento(m_cpf.group(1)) if m_cpf else ""
            # Extrai nome antes do CPF ou antes da agência
            corte_idx = m_cpf.start() if m_cpf else m_ag.start()
            nome_raw = ln_clean[:corte_idx].strip(" -|:\t0123456789")
            if len(nome_raw) >= 3:
                regs_pdf.append({
                    "nome do funcionário": nome_raw[:120],
                    "cpf": cpf_val,
                    "dados da conta": dados_conta,
                })
        return regs_pdf

    def _extrair_registros_arquivo(raw_bytes: bytes, nome_arq: str = "") -> list[dict[str, str]]:
        # ZIP (que não seja XLSX)
        if raw_bytes[:2] == b"PK":
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    nomes = zf.namelist()
                    if "xl/workbook.xml" not in nomes and not any(n.startswith("xl/worksheets/") for n in nomes):
                        acum: list[dict[str, str]] = []
                        for n in nomes:
                            nl = n.lower()
                            if n.endswith("/") or "__macosx" in nl:
                                continue
                            if nl.endswith((".csv", ".txt", ".xls", ".xlsx", ".pdf")):
                                sub_bytes = zf.read(n)
                                acum.extend(_extrair_registros_arquivo(sub_bytes, n))
                        return acum
            except zipfile.BadZipFile:
                pass

        # PDF
        if raw_bytes[:4] == b"%PDF" or nome_arq.lower().endswith(".pdf"):
            return _extrair_registros_pdf_itau(raw_bytes)

        # Planilha / CSV / TXT / HTML XLS
        rows_tab = _ler_linhas_tabular(raw_bytes)
        idx_hdr = None
        hdrs_norm: list[str] = []
        for i, r in enumerate(rows_tab):
            low_cells = [c.strip().lower() for c in r]
            joined = " ".join(low_cells)
            if ("nome do funcion" in joined or "favorecido" in joined or "nome" in low_cells) and (
                "dados da conta" in joined or "conta" in joined
            ):
                idx_hdr = i
                hdrs_norm = low_cells
                break
        if idx_hdr is None:
            return []
        out_regs: list[dict[str, str]] = []
        for r in rows_tab[idx_hdr + 1:]:
            norm_row = {hdrs_norm[j]: (r[j].strip() if j < len(r) else "") for j in range(len(hdrs_norm))}
            out_regs.append(norm_row)
        return out_regs

    registros = _extrair_registros_arquivo(raw, file.filename or "")
    if not registros:
        eh_pdf_ou_zip = raw[:4] == b"%PDF" or (raw[:2] == b"PK" and (file.filename or "").lower().endswith(".zip"))
        msg_detalhe = (
            "Nenhum funcionário com Agência/Conta (ag/cc) encontrado neste PDF/ZIP. "
            "Exporte a lista de Favorecidos/Funcionários do Itaú Empresas (CSV, XLS, XLSX, ZIP ou PDF com Agência e Conta)."
            if eh_pdf_ou_zip
            else "Cabeçalho 'nome do funcionário, CPF, dados da conta' não encontrado no arquivo (use CSV, TXT, XLS, XLSX, PDF ou ZIP do Itaú)."
        )
        raise HTTPException(status_code=422, detail=msg_detalhe)

    importados = 0
    atualizados = 0
    titulos_vinculados = 0

    for norm_row in registros:
        nome = (
            norm_row.get("nome do funcionário")
            or norm_row.get("nome do funcionario")
            or norm_row.get("favorecido")
            or ""
        ).strip()
        cpf = limpar_documento(norm_row.get("cpf") or norm_row.get("cpf/cnpj") or "")
        dados_conta = norm_row.get("dados da conta") or ""
        if not nome or not dados_conta:
            continue

        forn = None
        if cpf:
            forn = (
                db.query(Fornecedor)
                .filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.cnpj_cpf == cpf)
                .first()
            )
        if not forn:
            forn = (
                db.query(Fornecedor)
                .filter(Fornecedor.tenant_id == ctx.tenant_id, func.lower(Fornecedor.razao_social) == nome.lower())
                .first()
            )

        filial_colab = resolver_filial_colaborador(nome, fallback="")
        if forn:
            forn.tipo = "COLABORADOR"
            forn.dados_banco = dados_conta[:120]
            if not forn.forma_pgto_padrao:
                forn.forma_pgto_padrao = "FOLHA ITAÚ (C/C)"
            if filial_colab and not forn.categoria_padrao:
                forn.categoria_padrao = filial_colab[:100]
            if cpf and not forn.cnpj_cpf:
                forn.cnpj_cpf = cpf
            atualizados += 1
        else:
            forn = Fornecedor(
                tenant_id=ctx.tenant_id,
                razao_social=nome.upper()[:200],
                nome_fantasia=nome.upper()[:200],
                cnpj_cpf=cpf or None,
                tipo="COLABORADOR",
                forma_pgto_padrao="FOLHA ITAÚ (C/C)",
                categoria_padrao=(filial_colab[:100] if filial_colab else None),
                dados_banco=dados_conta[:120],
                ativo=True,
            )
            db.add(forn)
            db.flush()
            importados += 1

        # Vincula títulos em aberto do colaborador que ainda estejam sem fornecedor_id ou CPF
        tits = (
            db.query(Titulo)
            .filter(
                Titulo.tenant_id == ctx.tenant_id,
                Titulo.conciliado.is_(False),
                func.lower(Titulo.favorecido_nome) == nome.lower(),
            )
            .all()
        )
        for t in tits:
            if not t.fornecedor_id:
                t.fornecedor_id = forn.id
            if cpf and not t.favorecido_doc:
                t.favorecido_doc = cpf
            titulos_vinculados += 1

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "IMPORTAR_FAVORECIDOS_ITAU",
        "fornecedores",
        file.filename or "itau_funcionarios.csv",
        dados_depois={"importados": importados, "atualizados": atualizados, "titulos_vinculados": titulos_vinculados},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "importados": importados,
        "atualizados": atualizados,
        "titulos_vinculados": titulos_vinculados,
    }


# ---------------------------------------------------------------------------
# DESPESAS COM PESSOAL EM LOTE (FOLHA DP .ZIP/.PDF + LOTE MANUAL)
# ---------------------------------------------------------------------------

class PessoalColaboradorItem(BaseModel):
    nome: str
    cpf: Optional[str] = ""
    filial: Optional[str] = ""
    valor: float
    dados_banco: Optional[str] = ""
    pix_chave: Optional[str] = ""
    observacao: Optional[str] = ""


class PessoalLoteEntrada(BaseModel):
    filial: str
    ccusto: Optional[str] = ""
    categoria: str = "12201 - Salários"
    favorecido: Optional[str] = ""
    cnpj_favorecido: Optional[str] = ""
    linha_dig: Optional[str] = ""
    pix_chave: Optional[str] = ""
    numero_doc: str
    vencimento: str
    competencia: Optional[str] = ""
    forma_pgto: Optional[str] = "FOLHA ITAÚ (C/C)"
    cnpj_empresa: Optional[str] = ""
    eh_solar: bool = False
    valor_total: Optional[float] = 0.0
    descricao: Optional[str] = ""
    observacao: Optional[str] = ""
    atualizar_pix_cadastro: bool = False
    colaboradores: List[PessoalColaboradorItem] = []


class PessoalGravarLotesRequest(BaseModel):
    lotes: List[PessoalLoteEntrada]


@router.post("/lancar-despesa/parse-mtlog")
async def compat_parse_mtlog_lote(
    files: List[UploadFile] = File(...),
    categoria_lojas: Optional[str] = Form(default=CAT_LOJAS_PADRAO),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    arquivos: list[tuple[str, bytes]] = []
    for f in files:
        raw = await f.read()
        if raw:
            arquivos.append((f.filename or "arquivo.pdf", raw))
    if not arquivos:
        raise HTTPException(status_code=422, detail="Nenhum arquivo PDF/ZIP enviado.")

    cat_lojas_use = (categoria_lojas or CAT_LOJAS_PADRAO).strip() or CAT_LOJAS_PADRAO
    try:
        res = await run_in_threadpool(parse_pacote_mtlog, arquivos, cat_lojas_use)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Falha ao ler os PDFs da MT-LOG: {exc}")

    if not res.get("success"):
        raise HTTPException(
            status_code=422,
            detail="Nenhum boleto ou demonstrativo MT-LOG reconhecido nos arquivos enviados.",
        )

    doc_sug = res.get("documento") or {}
    cnpj_fav = re.sub(r"\D", "", str(doc_sug.get("cnpj") or ""))
    if cnpj_fav:
        forn_db = (
            db.query(Fornecedor)
            .filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.cnpj_cpf == cnpj_fav)
            .first()
        )
        if forn_db and forn_db.razao_social:
            doc_sug["favorecido"] = forn_db.razao_social
            if forn_db.dados_banco:
                doc_sug["dados_banco"] = forn_db.dados_banco
    return res


@router.post("/pessoal/parse-folha-dp")
async def compat_parse_folha_dp(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    import unicodedata

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")

    try:
        lotes = parse_pacote_folha_dp(raw, file.filename or "folha.zip")
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Não foi possível ler o arquivo da folha: {exc}")

    if not lotes:
        raise HTTPException(
            status_code=422,
            detail="Nenhum colaborador/valor encontrado. Envie o .ZIP ou PDF de 'Extrato Mensal' / 'Relatório de Líquidos' do DP.",
        )

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    _, forn_by_cpf, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    forn_exames_soc = next(
        (
            f
            for f in forn_all
            if (f.razao_social and ("SST MAIS" in f.razao_social.upper() or "RIOMED" in f.razao_social.upper()))
            or (f.categoria_padrao and "21414" in f.categoria_padrao)
        ),
        None,
    )

    for lote in lotes:
        if lote.get("subtipo_dp") == "EXAMES_SOC" and forn_exames_soc:
            lote["favorecido"] = forn_exames_soc.razao_social
            if forn_exames_soc.cnpj_cpf:
                lote["cnpj_favorecido"] = forn_exames_soc.cnpj_cpf
            lote["pix_chave"] = (
                forn_exames_soc.pix_chave or forn_exames_soc.cnpj_cpf or lote.get("pix_chave") or ""
            ).strip()
            fp_pad = (forn_exames_soc.forma_pgto_padrao or "").strip()
            lote["forma_pgto"] = fp_pad if ("PIX" in fp_pad.upper()) else "PIX Chave CNPJ"
        com_conta = 0
        fb_fil = "Solar - Geral" if lote.get("eh_solar") else "A Classificar"
        for colab in lote["colaboradores"]:
            cpf_limpo = limpar_documento(colab.get("cpf") or "")
            f_obj = _buscar_forn_colaborador(colab.get("nome") or "", cpf_limpo, forn_by_cpf, forn_by_nome, forn_lista_norm)
            db_txt = (f_obj.dados_banco.strip() if f_obj and f_obj.dados_banco else "")
            colab["dados_banco"] = db_txt
            colab["conta_ok"] = bool(db_txt)
            if not colab.get("filial") or colab.get("filial") in ("A Classificar", "LALUA - Matriz") and lote.get("tipo_pdf") == "BOLETO_DP":
                fil_cad = (f_obj.categoria_padrao.strip() if f_obj and f_obj.categoria_padrao and f_obj.categoria_padrao.startswith(("Boah -", "Solar -")) else "")
                colab["filial"] = fil_cad or resolver_filial_colaborador(colab.get("nome") or "", fallback=fb_fil)
            if not cpf_limpo and f_obj and f_obj.cnpj_cpf:
                colab["cpf"] = f_obj.cnpj_cpf
            if db_txt:
                com_conta += 1
        lote["qtd_com_conta"] = com_conta
        lote["qtd_total"] = len(lote["colaboradores"])

    return {"success": True, "lotes": lotes}


@router.post("/pessoal/gravar-lotes")
def compat_gravar_lotes_pessoal(
    req: PessoalGravarLotesRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not req.lotes:
        raise HTTPException(status_code=422, detail="Nenhum lote informado para gravação.")

    emp_padrao = _resolver_empresa_padrao(db, ctx.tenant_id)
    todas_emps = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).all()
    emp_solar = next((e for e in todas_emps if "26607445" in limpar_documento(e.cnpj or "") or "SOLAR" in (e.nome_fantasia or "").upper()), None)

    forn_all = (
        db.query(Fornecedor)
        .filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.ativo.is_(True))
        .all()
    )
    _, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    criados = []
    for lote in req.lotes:
        colabs_validos = [c for c in lote.colaboradores if c.valor and c.valor > 0]
        if lote.valor_total and lote.valor_total > 0:
            total_dec = to_dec(lote.valor_total)
        elif colabs_validos:
            total_dec = sum((to_dec(c.valor) for c in colabs_validos), Decimal("0.00"))
        else:
            continue

        emp_alvo = emp_solar if (lote.eh_solar and emp_solar) else emp_padrao
        dt_venc = _parse_date(lote.vencimento, date.today())
        cat_label = (lote.ccusto or lote.categoria or "Geral").strip()
        cc_obj, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, lote.categoria)
        if not cc_obj and cat_label:
            cc_obj, _ = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, cat_label)

        desc_custom = (lote.descricao or "").strip()
        fav_raw = (lote.favorecido or "").strip()[:200]
        if len(colabs_validos) >= 2 and fav_raw:
            fav_norm_chk = _norm_nome_forn(fav_raw)
            nomes_lote_chk = {_norm_nome_forn(c.nome) for c in colabs_validos if (c.nome or "").strip()}
            eh_op_ext_lote = any(op in fav_raw.upper() for op in ("TICKET", "SALVADOR", "TRANSCARD", "METROPASSE", "CAIXA", "FGTS", "INSS", "DARF", "SIND", "SST", "RIOMED"))
            if not eh_op_ext_lote and fav_norm_chk in nomes_lote_chk:
                fav_raw = ""
        fav_nome = (
            fav_raw
            or (desc_custom[:200] if desc_custom else "")
            or f"{lote.categoria.split(' - ')[-1].strip()} — {lote.filial} ({len(colabs_validos)} benef.)".strip()[:200]
        )
        num_tx = f"DP-{uuid.uuid4().hex[:8].upper()}"
        cat_upper = (lote.categoria or "").upper()
        doc_upper = (lote.numero_doc or "").strip().upper()
        tipo_doc_lote = (
            "GFD"
            if ("FGTS" in cat_upper or "GFD" in cat_upper or doc_upper.startswith("GFD"))
            else "FOLHA_LOTE"
        )

        pix_lote = (lote.pix_chave or "").strip()
        linha_raw = (lote.linha_dig or "").strip()
        if not pix_lote and linha_raw.startswith("000201"):
            pix_lote = linha_raw
            linha_raw = ""

        desc_padrao = (
            f"{lote.categoria} | {lote.filial}"
            + (f" ({lote.competencia})" if lote.competencia else "")
            + (f" — {len(colabs_validos)} beneficiário(s)" if colabs_validos else "")
        )
        if desc_custom:
            desc_final = f"{desc_custom} • {lote.categoria} ({len(colabs_validos)} benef.)"[:300]
        else:
            desc_final = desc_padrao[:300]

        motivos_resumo = [
            f"{c.nome.strip().split()[0]}: {c.observacao.strip()}"
            for c in colabs_validos
            if (c.observacao or "").strip()
        ]
        obs_partes = [f"Lote Pessoal: {lote.ccusto or lote.filial} | {len(colabs_validos)} beneficiários"]
        if (lote.observacao or "").strip():
            obs_partes.append(lote.observacao.strip())
        if motivos_resumo:
            obs_partes.append("Obs.: " + " • ".join(motivos_resumo)[:400])

        titulo = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp_alvo.id,
            centro_custo_id=cc_obj.id if cc_obj else None,
            plano_conta_id=pc_obj.id if pc_obj else None,
            tipo_movimento="PAGAR",
            tipo_documento=tipo_doc_lote,
            numero_tx=num_tx,
            numero_documento=lote.numero_doc.strip()[:60] or num_tx,
            favorecido_nome=fav_nome,
            favorecido_doc=limpar_documento(lote.cnpj_favorecido or lote.cnpj_empresa or "") or emp_alvo.cnpj,
            dt_emissao=date.today(),
            dt_vencimento=dt_venc,
            valor_bruto=total_dec,
            valor_liquido=total_dec,
            status="PENDENTE",
            forma_pgto=(lote.forma_pgto or "FOLHA ITAÚ (C/C)").strip().upper()[:30],
            cod_barras=linha_raw[:80] or None,
            pix_chave=pix_lote or None,
            descricao=desc_final,
            observacao=" | ".join(obs_partes),
            solicitante="RH",
            conciliado=False,
        )
        db.add(titulo)
        db.flush()

        prefer_pix_lote = "PIX" in (lote.forma_pgto or "").upper()
        rateio_por_filial: dict[str, Decimal] = {}
        for idx, c in enumerate(colabs_validos, start=1):
            val_c = to_dec(c.valor)
            fil_c = (c.filial or lote.filial or "Geral").strip()
            rateio_por_filial[fil_c] = rateio_por_filial.get(fil_c, Decimal("0.00")) + val_c

            cpf_c = limpar_documento(c.cpf or "")
            pix_c = (c.pix_chave or "").strip()
            db_c = (c.dados_banco or "").strip()
            forn_c = _buscar_forn_colaborador(c.nome, cpf_c, forn_by_doc, forn_by_nome, forn_lista_norm)
            if forn_c:
                if pix_c and (lote.atualizar_pix_cadastro or not (forn_c.pix_chave or "").strip()):
                    forn_c.pix_chave = pix_c[:120]
                if db_c and not (forn_c.dados_banco or "").strip():
                    forn_c.dados_banco = db_c[:200]
                if not cpf_c and forn_c.cnpj_cpf:
                    cpf_c = limpar_documento(forn_c.cnpj_cpf)
                if not db_c and forn_c.dados_banco:
                    db_c = forn_c.dados_banco.strip()
                if not pix_c and forn_c.pix_chave:
                    pix_c = forn_c.pix_chave.strip()

            if prefer_pix_lote and pix_c:
                info_pgto_item = f"PIX: {pix_c}"[:200]
            elif db_c:
                info_pgto_item = db_c[:200]
            elif pix_c:
                info_pgto_item = f"PIX: {pix_c}"[:200]
            else:
                info_pgto_item = ""

            db.add(
                TituloItem(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    numero_item=idx,
                    codigo_produto=cpf_c[:60],
                    descricao=c.nome.strip().upper()[:300],
                    ncm=fil_c[:16],
                    unidade="FOLHA_COLAB",
                    quantidade=Decimal("1.0000"),
                    valor_unitario=val_c,
                    valor_total=val_c,
                    fornecedor_nome=info_pgto_item,
                    numero_nf=titulo.numero_documento,
                    dt_emissao=date.today(),
                )
            )

        # Grava o rateio automático por filial (Matriz, Barra, Paseo, Horto, SDB, Vilas, Solar)
        if total_dec > Decimal("0.00"):
            for fil_nome, val_fil in rateio_por_filial.items():
                cc_r, pc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, fil_nome)
                pct_r = ((val_fil / total_dec) * Decimal("100.00")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                db.add(
                    TituloRateio(
                        tenant_id=ctx.tenant_id,
                        titulo_id=titulo.id,
                        centro_custo_id=cc_r.id if cc_r else None,
                        plano_conta_id=pc_r.id if pc_r else (pc_obj.id if pc_obj else None),
                        rubrica=lote.categoria[:60],
                        valor=val_fil,
                        percentual=pct_r,
                        observacao=f"Rateio Beneficiários ({fil_nome})",
                    )
                )

        criados.append({
            "id": titulo.id,
            "numero_doc": titulo.numero_documento,
            "favorecido": titulo.favorecido_nome,
            "qtd_colaboradores": len(colabs_validos),
            "valor": float(total_dec),
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "GRAVAR_LOTES_PESSOAL",
        "titulos",
        f"{len(criados)}_lotes",
        dados_depois={"lotes": criados},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "lotes_criados": len(criados), "titulos": criados}


class PessoalBeneficiariosTituloRequest(BaseModel):
    beneficiarios: List[PessoalColaboradorItem]


@router.post("/pessoal/titulos/{id_ref}/beneficiarios")
def compat_salvar_beneficiarios_titulo(
    id_ref: str,
    req: PessoalBeneficiariosTituloRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    validos = [b for b in req.beneficiarios if b.nome.strip() and b.valor and b.valor > 0]

    # Limpa beneficiários e rateios anteriores deste título
    db.query(TituloItem).filter(
        TituloItem.tenant_id == ctx.tenant_id,
        TituloItem.titulo_id == titulo.id,
        TituloItem.unidade == "FOLHA_COLAB",
    ).delete(synchronize_session=False)
    db.query(TituloRateio).filter(
        TituloRateio.tenant_id == ctx.tenant_id,
        TituloRateio.titulo_id == titulo.id,
    ).delete(synchronize_session=False)

    rateio_por_filial: dict[str, Decimal] = {}
    soma_total = Decimal("0.00")
    for idx, c in enumerate(validos, start=1):
        val_c = to_dec(c.valor)
        soma_total += val_c
        fil_c = (c.filial or "Geral").strip()
        rateio_por_filial[fil_c] = rateio_por_filial.get(fil_c, Decimal("0.00")) + val_c
        db.add(
            TituloItem(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                numero_item=idx,
                codigo_produto=limpar_documento(c.cpf or "")[:60],
                descricao=c.nome.strip().upper()[:300],
                ncm=fil_c[:16],
                unidade="FOLHA_COLAB",
                quantidade=Decimal("1.0000"),
                valor_unitario=val_c,
                valor_total=val_c,
                fornecedor_nome=(c.dados_banco or "")[:200],
                numero_nf=titulo.numero_documento,
                dt_emissao=titulo.dt_emissao or date.today(),
            )
        )

    base_pct = soma_total if soma_total > Decimal("0.00") else to_dec(titulo.valor_liquido)
    if base_pct > Decimal("0.00"):
        rubrica = titulo.tipo_documento or "Despesas com Pessoal"
        for fil_nome, val_fil in rateio_por_filial.items():
            cc_r, pc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, titulo.empresa_id, fil_nome)
            pct_r = ((val_fil / base_pct) * Decimal("100.00")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            db.add(
                TituloRateio(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    centro_custo_id=cc_r.id if cc_r else None,
                    plano_conta_id=pc_r.id if pc_r else titulo.plano_conta_id,
                    rubrica=rubrica[:60],
                    valor=val_fil,
                    percentual=pct_r,
                    observacao=f"Rateio Beneficiários ({fil_nome})",
                )
            )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_BENEFICIARIOS_TITULO",
        "titulos",
        titulo.id,
        dados_depois={"qtd_beneficiarios": len(validos), "soma": float(soma_total)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "qtd_beneficiarios": len(validos),
        "soma": float(soma_total),
        "rateios": {k: float(v) for k, v in rateio_por_filial.items()},
    }


@router.post("/pessoal/parse-lista-beneficiarios")
async def compat_parse_lista_beneficiarios(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Extrai lista de beneficiários (Nome, CPF, Filial, Valor) de PDF, CSV, TXT, XLS ou XLSX
    (ex: relatórios Ticket, Salvadorcard, FGTS Digital ou planilhas internas).
    """
    import csv
    import unicodedata
    import zipfile
    import xml.etree.ElementTree as ET
    from pypdf import PdfReader

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")

    def _norm_n(s: str) -> str:
        nfkd = unicodedata.normalize("NFKD", str(s or ""))
        sem = "".join(c for c in nfkd if not unicodedata.combining(c))
        toks = [t for t in re.sub(r"[^A-Za-z0-9\s]", " ", sem).upper().split() if t not in {"DE", "DA", "DO", "DOS", "DAS"}]
        return " ".join(toks)

    def _parse_val_br(s: str) -> float:
        limpo = re.sub(r"[^\d,\.]", "", str(s or ""))
        if not limpo:
            return 0.0
        if "," in limpo:
            limpo = limpo.replace(".", "").replace(",", ".")
        try:
            return round(float(limpo), 2)
        except Exception:
            return 0.0

    def _inferir_filial_txt(txt: str) -> str:
        up = (txt or "").upper()
        if "SOLAR" in up:
            return "Solar - Geral"
        if "BARRA" in up:
            return "Boah - Barra"
        if "PASEO" in up:
            return "Boah - Paseo"
        if "HORTO" in up:
            return "Boah - Horto"
        if "SDB" in up or "BAHIA" in up:
            return "Boah - SDB"
        if "VILAS" in up:
            return "Boah - Vilas"
        if "MATRIZ" in up:
            return "Boah - Matriz"
        return ""

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    forn_by_cpf = {limpar_documento(f.cnpj_cpf): f for f in forn_all if f.cnpj_cpf}
    forn_by_nome = {_norm_n(f.razao_social): f for f in forn_all if f.razao_social}

    fname_low = (file.filename or "").lower()
    linhas_texto: list[str] = []

    if fname_low.endswith(".pdf") or raw[:4] == b"%PDF":
        mov_dp = None
        try:
            mov_dp = parse_relatorio_movimentos_dp_pdf(raw, file.filename or "movimentos.pdf")
        except Exception:
            mov_dp = None
        if mov_dp and mov_dp.get("colaboradores"):
            benefs_mov = []
            _, idx_cpf, idx_nome, idx_lista = _indexar_fornecedores(forn_all)
            for cm in mov_dp["colaboradores"]:
                nome_m = (cm.get("nome") or "").strip().upper()
                f_m = _buscar_forn_colaborador(nome_m, "", idx_cpf, idx_nome, idx_lista) or forn_by_nome.get(_norm_n(nome_m))
                benefs_mov.append({
                    "nome": f_m.razao_social if f_m else nome_m,
                    "cpf": (f_m.cnpj_cpf or "") if f_m else "",
                    "filial": cm.get("filial") or mov_dp.get("ccusto") or "Boah - Matriz",
                    "valor": float(cm.get("liquido") or 0),
                    "dados_banco": (f_m.dados_banco or "") if f_m else "",
                })
            return {"success": True, "beneficiarios": benefs_mov, "total": len(benefs_mov)}

        reader = PdfReader(io.BytesIO(raw))
        for p in reader.pages:
            linhas_texto.extend((p.extract_text() or "").splitlines())
    elif raw[:4] == b"\xd0\xcf\x11\xe0":
        import xlrd
        wb = xlrd.open_workbook(file_contents=raw)
        sh = wb.sheet_by_index(0)
        for r in range(sh.nrows):
            linhas_texto.append(" | ".join(str(sh.cell_value(r, c)).strip() for c in range(sh.ncols)))
    elif raw[:2] == b"PK" and fname_low.endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                root_ss = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in root_ss.iter():
                    if si.tag.endswith("}si") or si.tag == "si":
                        shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
            sheets = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if sheets:
                root_sh = ET.fromstring(zf.read(sheets[0]))
                for row_el in root_sh.iter():
                    if row_el.tag.endswith("}row") or row_el.tag == "row":
                        vals = []
                        for c_el in row_el:
                            t_attr = c_el.attrib.get("t", "")
                            v_txt = "".join(ch.text for ch in c_el.iter() if (ch.tag.endswith("}v") or ch.tag == "v" or ch.tag.endswith("}t") or ch.tag == "t") and ch.text)
                            if t_attr == "s" and v_txt.isdigit() and int(v_txt) < len(shared):
                                v_txt = shared[int(v_txt)]
                            vals.append(v_txt.strip())
                        if any(vals):
                            linhas_texto.append(" | ".join(vals))
    else:
        txt = None
        for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        txt = txt or raw.decode("latin-1", errors="replace")
        linhas_texto = txt.splitlines()

    beneficiarios: list[dict] = []
    for ln in linhas_texto:
        ln_s = ln.strip()
        if not ln_s or any(k in ln_s.upper() for k in ("TOTAL", "SUBTOTAL", "VALOR DO PEDIDO", "CNPJ", "PAGINA", "EMISSAO")):
            continue
        # Extrai valores monetários na linha
        vals_br = re.findall(r"\b\d{1,3}(?:\.\d{3})*,\d{2}\b", ln_s)
        vals_dot = re.findall(r"\b\d+\.\d{2}\b", ln_s) if not vals_br else []
        valor = _parse_val_br(vals_br[-1] if vals_br else (vals_dot[-1] if vals_dot else "0"))
        if valor <= 0:
            continue

        # Extrai CPF se houver
        m_cpf = re.search(r"\b(\d{3}\.?\d{3}\.?\d{3}-?\d{2})\b", ln_s)
        cpf_ln = limpar_documento(m_cpf.group(1)) if m_cpf else ""

        # Tenta localizar colaborador cadastrado por CPF ou pelo nome normalizado
        f_obj = forn_by_cpf.get(cpf_ln) if cpf_ln else None
        if not f_obj:
            ln_norm = _norm_n(ln_s)
            for n_key, f_cand in forn_by_nome.items():
                if len(n_key) >= 8 and n_key in ln_norm:
                    f_obj = f_cand
                    break

        if f_obj:
            nome_final = f_obj.razao_social
            cpf_final = f_obj.cnpj_cpf or cpf_ln
            db_final = f_obj.dados_banco or ""
        else:
            # Extrai maior sequência alfabética como nome candidato
            m_nome = re.search(r"([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-ZÁÀÃÂÉÊÍÓÔÕÚÇa-záàãâéêíóôõúç\s]{6,60})", ln_s)
            if not m_nome:
                continue
            nome_final = re.sub(r"\s+", " ", m_nome.group(1)).strip().upper()
            cpf_final = cpf_ln
            db_final = ""

        fil_final = _inferir_filial_txt(ln_s) or "Boah - Matriz"
        beneficiarios.append({
            "nome": nome_final,
            "cpf": cpf_final,
            "filial": fil_final,
            "valor": valor,
            "dados_banco": db_final,
        })

    if not beneficiarios:
        raise HTTPException(
            status_code=422,
            detail="Não encontrei linhas com Nome + Valor neste arquivo. Você pode incluir os beneficiários manualmente na tabela.",
        )

    return {"success": True, "beneficiarios": beneficiarios, "total": len(beneficiarios)}


# ---------------------------------------------------------------------------
# CAPA DE PAGAMENTO & LANÇAMENTO INDIVIDUAL DE DOMINGOS E FERIADOS (PONTO + E-MAIL)
# ---------------------------------------------------------------------------

class DomingoFeriadoColabGravar(BaseModel):
    nome: str
    cpf: Optional[str] = ""
    filial: str = "Boah - Matriz"
    valor: float = 0.0
    forma_pgto: Optional[str] = "PIX"
    pix_chave: Optional[str] = ""
    dados_banco: Optional[str] = ""
    fornecedor_id: Optional[str] = ""
    batidas: List[str] = []
    horas_trabalhadas: Optional[str] = ""
    alerta_ponto: Optional[str] = ""
    regra_desc: Optional[str] = ""
    incluir: bool = True


class DomingosFeriadosGravarRequest(BaseModel):
    tipo_dia: str = "DOMINGO"
    data_trabalho: str
    vencimento: str
    categoria: str = "21412 - Domingos e Feriados Trabalhados"
    emitido_por: Optional[str] = ""
    observacao_geral: Optional[str] = ""
    atualizar_pix_cadastro: bool = True
    colaboradores: List[DomingoFeriadoColabGravar]


def _formatar_data_br_iso_df(raw_dt: str) -> tuple[str, str]:
    s = (raw_dt or "").strip()
    m_br = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s)
    if m_br:
        return f"{m_br.group(3)}-{m_br.group(2)}-{m_br.group(1)}", s
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        iso = f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"
        return iso, f"{m_iso.group(3)}/{m_iso.group(2)}/{m_iso.group(1)}"
    hoje = date.today()
    return hoje.isoformat(), hoje.strftime("%d/%m/%Y")


@router.post("/pessoal/parse-domingos-feriados")
async def compat_parse_domingos_feriados(
    file: Optional[UploadFile] = File(None),
    texto_email: Optional[str] = Form(None),
    tipo_dia: Optional[str] = Form(None),
    valor_vilas_domingo: float = Form(70.0),
    valor_vilas_feriado: float = Form(70.0),
    valor_demais_domingo: float = Form(33.75),
    valor_demais_feriado: float = Form(0.0),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw_pdf = await file.read() if file is not None else b""
    txt_em = (texto_email or "").strip()
    if not raw_pdf and not txt_em:
        raise HTTPException(
            status_code=422,
            detail="Envie o PDF 'Registros de ponto' ou cole o texto do e-mail de Domingo/Feriado.",
        )

    res_pdf = None
    res_email = None
    try:
        if raw_pdf:
            res_pdf = parse_pdf_registros_ponto(raw_pdf)
        if txt_em:
            res_email = parse_texto_email_domingos_feriados(txt_em)
        merged = mesclar_fontes_domingos_feriados(res_pdf, res_email)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Não foi possível interpretar o arquivo/texto: {exc}")

    colabs_raw = merged.get("colaboradores") or []
    if not colabs_raw:
        raise HTTPException(
            status_code=422,
            detail="Nenhum colaborador reconhecido no PDF ou no texto do e-mail.",
        )

    tipo_final = (
        tipo_dia.strip().upper()
        if tipo_dia and tipo_dia.strip().upper() in {"DOMINGO", "FERIADO"}
        else (merged.get("tipo_dia") or "DOMINGO")
    )
    data_iso = merged.get("data_trabalho") or date.today().isoformat()
    data_br = merged.get("data_trabalho_br") or datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    _, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    titulos_mesma_data = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_documento == "DOMINGO_FERIADO",
            Titulo.status != "CANCELADO",
            or_(
                Titulo.descricao.ilike(f"%{data_br}%"),
                Titulo.observacao.ilike(f"%{data_br}%"),
            ),
        )
        .all()
    )
    nomes_ja_lancados = {_norm_nome_forn(t.favorecido_nome or "") for t in titulos_mesma_data if t.favorecido_nome}

    colaboradores_out: list[dict[str, Any]] = []
    resumo_filiais_map: dict[str, dict[str, Any]] = {}
    total_geral = 0.0
    qtd_pagar = 0
    qtd_pago_folha = 0
    qtd_alertas_ponto = 0
    qtd_sem_dados_pgto = 0

    for col in colabs_raw:
        nome_col = (col.get("nome") or "").strip().upper()
        f_obj = _buscar_forn_colaborador(nome_col, "", forn_by_doc, forn_by_nome, forn_lista_norm)
        if not f_obj:
            f_obj = forn_by_nome.get(_norm_nome_forn(nome_col))

        cpf_col = (f_obj.cnpj_cpf or "").strip() if f_obj else ""
        pix_col = (f_obj.pix_chave or "").strip() if f_obj else ""
        banco_col = (f_obj.dados_banco or "").strip() if f_obj else ""
        forn_id = f_obj.id if f_obj else ""

        filial_orig = (col.get("filial") or "").strip()
        if not filial_orig:
            fil_cad = (f_obj.categoria_padrao.strip() if f_obj and f_obj.categoria_padrao and f_obj.categoria_padrao.startswith(("Boah -", "Solar -")) else "")
            filial_orig = fil_cad or resolver_filial_colaborador(nome_col, fallback="Boah - Matriz")

        regra = calcular_regra_domingo_feriado(
            filial=filial_orig,
            tipo_dia=tipo_final,
            valor_vilas_domingo=valor_vilas_domingo,
            valor_vilas_feriado=valor_vilas_feriado,
            valor_demais_domingo=valor_demais_domingo,
            valor_demais_feriado=valor_demais_feriado,
        )
        filial_norm = regra["filial"]
        ja_lancado = _norm_nome_forn(nome_col) in nomes_ja_lancados
        incluir_item = bool(regra["incluir"]) and not ja_lancado

        if pix_col:
            forma_pgto = "PIX"
        elif banco_col:
            forma_pgto = "FOLHA ITAÚ (C/C)"
        else:
            forma_pgto = "PIX"

        dados_pgto_ok = bool(pix_col or banco_col)
        alerta_ponto = col.get("alerta_ponto") or ""
        if alerta_ponto:
            qtd_alertas_ponto += 1

        if incluir_item:
            total_geral = round(total_geral + float(regra["valor"]), 2)
            qtd_pagar += 1
            if not dados_pgto_ok:
                qtd_sem_dados_pgto += 1
        elif regra["pago_na_folha"]:
            qtd_pago_folha += 1

        rf = resumo_filiais_map.setdefault(
            filial_norm,
            {"filial": filial_norm, "qtd_total": 0, "qtd_pagar": 0, "qtd_pago_folha": 0, "subtotal": 0.0},
        )
        rf["qtd_total"] += 1
        if incluir_item:
            rf["qtd_pagar"] += 1
            rf["subtotal"] = round(rf["subtotal"] + float(regra["valor"]), 2)
        elif regra["pago_na_folha"]:
            rf["qtd_pago_folha"] += 1

        colaboradores_out.append({
            "nome": nome_col,
            "filial": filial_norm,
            "equipe": col.get("equipe") or "",
            "eh_vilas": regra["eh_vilas"],
            "fornecedor_id": forn_id,
            "cpf": cpf_col,
            "pix_chave": pix_col,
            "dados_banco": banco_col,
            "forma_pgto": forma_pgto,
            "conta_ok": bool(banco_col),
            "pix_ok": bool(pix_col),
            "dados_pgto_ok": dados_pgto_ok,
            "batidas": col.get("batidas") or [],
            "qtd_batidas": int(col.get("qtd_batidas") or 0),
            "horas_trabalhadas_fmt": col.get("horas_trabalhadas_fmt") or "",
            "alerta_ponto": alerta_ponto,
            "origem": col.get("origem") or "",
            "valor": regra["valor"],
            "incluir": incluir_item,
            "pago_na_folha": regra["pago_na_folha"],
            "regra_desc": regra["regra_desc"],
            "ja_lancado": ja_lancado,
        })

    return {
        "success": True,
        "data_trabalho": data_iso,
        "data_trabalho_br": data_br,
        "tipo_dia": tipo_final,
        "emitido_por": merged.get("emitido_por") or "",
        "emitido_em": merged.get("emitido_em") or "",
        "equipes": merged.get("equipes") or [],
        "colaboradores": colaboradores_out,
        "resumo_filiais": list(resumo_filiais_map.values()),
        "total_geral": round(total_geral, 2),
        "qtd_total": len(colaboradores_out),
        "qtd_pagar": qtd_pagar,
        "qtd_pago_folha": qtd_pago_folha,
        "qtd_alertas_ponto": qtd_alertas_ponto,
        "qtd_sem_dados_pgto": qtd_sem_dados_pgto,
    }


@router.post("/pessoal/gravar-domingos-feriados")
def compat_gravar_domingos_feriados(
    req: DomingosFeriadosGravarRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    selecionados = [c for c in req.colaboradores if c.incluir and c.valor and c.valor > 0]
    if not selecionados:
        raise HTTPException(
            status_code=422,
            detail="Nenhum colaborador selecionado com valor maior que zero para lançamento.",
        )

    tipo_dia = "FERIADO" if (req.tipo_dia or "").strip().upper() == "FERIADO" else "DOMINGO"
    label_dia = "Feriado" if tipo_dia == "FERIADO" else "Domingo"
    prefixo_doc = "FER" if tipo_dia == "FERIADO" else "DOM"
    data_iso, data_br = _formatar_data_br_iso_df(req.data_trabalho)
    data_slug = data_iso.replace("-", "")
    dt_venc = _parse_date(req.vencimento, date.today())

    emp_padrao = _resolver_empresa_padrao(db, ctx.tenant_id)
    todas_emps = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).all()
    emp_solar = next(
        (e for e in todas_emps if "26607445" in limpar_documento(e.cnpj or "") or "SOLAR" in (e.nome_fantasia or "").upper()),
        None,
    )

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    forn_by_id, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    criados: list[dict[str, Any]] = []
    soma_total = Decimal("0.00")

    for idx, c in enumerate(selecionados, start=1):
        nome_col = (c.nome or "").strip().upper()[:200]
        if not nome_col:
            continue
        _, filial_norm, _ = normalizar_equipe_filial(c.filial)
        eh_solar = "solar" in filial_norm.lower()
        emp_alvo = emp_solar if (eh_solar and emp_solar) else emp_padrao

        _, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, req.categoria)
        cc_obj, _ = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, filial_norm)

        cpf_limpo = limpar_documento(c.cpf or "")
        forn_obj = (
            forn_by_id.get((c.fornecedor_id or "").strip())
            or _buscar_forn_colaborador(nome_col, cpf_limpo, forn_by_doc, forn_by_nome, forn_lista_norm)
            or forn_by_nome.get(_norm_nome_forn(nome_col))
        )
        pix_in = (c.pix_chave or "").strip()
        banco_in = (c.dados_banco or "").strip()

        if not forn_obj and (cpf_limpo or pix_in or banco_in):
            forn_obj = Fornecedor(
                tenant_id=ctx.tenant_id,
                razao_social=nome_col,
                cnpj_cpf=cpf_limpo or None,
                tipo="COLABORADOR",
                categoria_padrao=filial_norm,
                forma_pgto_padrao="PIX" if pix_in else ("FOLHA ITAÚ (C/C)" if banco_in else "PIX"),
                pix_chave=pix_in or None,
                dados_banco=banco_in or None,
                ativo=True,
            )
            db.add(forn_obj)
            db.flush()
            forn_by_id[forn_obj.id] = forn_obj
            forn_by_nome[_norm_nome_forn(nome_col)] = forn_obj
            if cpf_limpo:
                forn_by_doc[cpf_limpo] = forn_obj
        elif forn_obj and req.atualizar_pix_cadastro:
            if pix_in and pix_in != (forn_obj.pix_chave or "").strip():
                forn_obj.pix_chave = pix_in[:140]
            if banco_in and not (forn_obj.dados_banco or "").strip():
                forn_obj.dados_banco = banco_in

        pix_final = pix_in or ((forn_obj.pix_chave or "").strip() if forn_obj else "")
        banco_final = banco_in or ((forn_obj.dados_banco or "").strip() if forn_obj else "")
        cpf_final = cpf_limpo or (limpar_documento(forn_obj.cnpj_cpf or "") if forn_obj and forn_obj.cnpj_cpf else "")

        forma_raw = (c.forma_pgto or "").strip().upper()
        if not forma_raw:
            forma_raw = "PIX" if pix_final else ("FOLHA ITAÚ (C/C)" if banco_final else "PIX")
        if "FOLHA" in forma_raw or "C/C" in forma_raw:
            forma_norm = "FOLHA ITAÚ (C/C)"
        else:
            forma_norm = "PIX"

        val_dec = to_dec(c.valor)
        soma_total += val_dec
        num_tx = f"DF-{uuid.uuid4().hex[:8].upper()}"
        num_doc = f"{prefixo_doc}-{data_slug}-{idx:02d}"
        batidas_str = ", ".join(c.batidas[:6]) if c.batidas else ""
        desc_parts = [f"{label_dia} Trabalhado ({data_br})", filial_norm]
        if batidas_str:
            desc_parts.append(f"Ponto: {batidas_str}" + (f" ({c.horas_trabalhadas})" if c.horas_trabalhadas else ""))
        obs_parts = [f"Capa Pagamento {label_dia} {data_br}", filial_norm]
        if c.regra_desc:
            obs_parts.append(c.regra_desc)
        if req.observacao_geral:
            obs_parts.append(req.observacao_geral.strip())

        titulo = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp_alvo.id,
            fornecedor_id=forn_obj.id if forn_obj else None,
            centro_custo_id=cc_obj.id if cc_obj else None,
            plano_conta_id=pc_obj.id if pc_obj else None,
            tipo_movimento="PAGAR",
            tipo_documento="DOMINGO_FERIADO",
            numero_tx=num_tx,
            numero_documento=num_doc[:60],
            favorecido_nome=nome_col,
            favorecido_doc=cpf_final[:20] or None,
            dt_emissao=date.today(),
            dt_vencimento=dt_venc,
            valor_bruto=val_dec,
            valor_liquido=val_dec,
            status="PENDENTE",
            forma_pgto=forma_norm[:30],
            pix_chave=(pix_final if forma_norm == "PIX" else "") or None,
            descricao=" • ".join(desc_parts),
            observacao=" | ".join(obs_parts),
            solicitante=(req.emitido_por or "RH").strip()[:120] or "RH",
            conciliado=False,
        )
        db.add(titulo)
        db.flush()

        db.add(
            TituloItem(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                numero_item=1,
                codigo_produto=cpf_final[:60],
                descricao=nome_col[:300],
                ncm=filial_norm[:16],
                unidade="FOLHA_COLAB",
                quantidade=Decimal("1.0000"),
                valor_unitario=val_dec,
                valor_total=val_dec,
                fornecedor_nome=banco_final[:200],
                numero_nf=titulo.numero_documento,
                dt_emissao=date.today(),
            )
        )

        db.add(
            TituloRateio(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                centro_custo_id=cc_obj.id if cc_obj else None,
                plano_conta_id=pc_obj.id if pc_obj else None,
                rubrica=req.categoria[:60],
                valor=val_dec,
                percentual=Decimal("100.0000"),
                observacao=f"{label_dia} Trabalhado {data_br} ({filial_norm})"[:240],
            )
        )

        criados.append({
            "id": titulo.id,
            "numero_doc": titulo.numero_documento,
            "favorecido": titulo.favorecido_nome,
            "filial": filial_norm,
            "valor": float(val_dec),
            "forma_pgto": titulo.forma_pgto,
            "pix_chave": titulo.pix_chave or "",
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "GRAVAR_DOMINGOS_FERIADOS",
        "titulos",
        f"{prefixo_doc}-{data_slug}",
        dados_depois={"tipo_dia": tipo_dia, "data": data_br, "titulos_criados": len(criados), "total": float(soma_total)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "titulos_criados": len(criados),
        "total_lancado": float(soma_total),
        "data_trabalho_br": data_br,
        "tipo_dia": tipo_dia,
        "titulos": criados,
    }


# ---------------------------------------------------------------------------
# MIGRAÇÃO SEGURA DE TÍTULOS ENTRE WORKSPACES (RLS-SAFE / ATÔMICA)
# ---------------------------------------------------------------------------

class MigrarTitulosWorkspaceRequest(BaseModel):
    titulo_ids: List[str] = Field(..., min_length=1)
    destino_tenant_id: str = Field(..., min_length=10)


@router.post("/titulos/migrar-workspace")
def compat_migrar_titulos_workspace(
    req: MigrarTitulosWorkspaceRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Migra títulos selecionados (com impostos, itens, rateios e anexos) para outro workspace autorizado, sem redigitar."""
    from ...db.models import Tenant
    from ...db.session import set_rls_context
    from .auth_workspaces import _resolver_role_no_tenant

    destino_id = req.destino_tenant_id.strip()
    if destino_id == ctx.tenant_id:
        raise HTTPException(status_code=422, detail="O workspace de destino deve ser diferente do workspace atual.")

    role_dest = _resolver_role_no_tenant(db, ctx.usuario.id, destino_id)
    if role_dest not in ("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO"):
        raise HTTPException(status_code=403, detail="Sem permissão de escrita no workspace de destino.")

    tenant_dest = db.query(Tenant).filter(Tenant.id == destino_id).first()
    if not tenant_dest:
        raise HTTPException(status_code=404, detail="Workspace de destino não encontrado.")
    destino_nome = tenant_dest.nome_fantasia

    # Normaliza IDs (aceita NOTA_<uuid> ou <uuid>)
    raw_ids = []
    for raw in req.titulo_ids:
        s = str(raw or "").strip()
        if s.startswith("NOTA_"):
            s = s[5:]
        if s and not s.startswith("IMP_"):
            raw_ids.append(s)
    if not raw_ids:
        raise HTTPException(status_code=422, detail="Selecione ao menos 1 título principal (não guia avulsa) para migrar.")

    titulos_src = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(raw_ids))
        .all()
    )
    if not titulos_src:
        raise HTTPException(status_code=404, detail="Nenhum dos títulos selecionados foi encontrado neste workspace.")

    cc_src_map = {c.id: f"{c.codigo} - {c.nome}" for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()}
    pc_src_map = {p.id: f"{p.codigo} - {p.nome}" for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()}

    pacotes: list[dict] = []
    origem_ids: list[str] = []
    for t in titulos_src:
        origem_ids.append(t.id)
        imps = [
            {
                "tipo": i.tipo,
                "aliquota": i.aliquota,
                "valor": i.valor,
                "dt_vencimento": i.dt_vencimento,
                "status": i.status,
                "codigo_receita": i.codigo_receita,
            }
            for i in db.query(TituloImposto).filter(TituloImposto.tenant_id == ctx.tenant_id, TituloImposto.titulo_id == t.id).all()
        ]
        its = [
            {
                "numero_item": it.numero_item,
                "codigo_produto": it.codigo_produto,
                "descricao": it.descricao,
                "ncm": it.ncm,
                "cfop": it.cfop,
                "unidade": it.unidade,
                "quantidade": it.quantidade,
                "valor_unitario": it.valor_unitario,
                "valor_total": it.valor_total,
                "fornecedor_nome": it.fornecedor_nome,
                "numero_nf": it.numero_nf,
                "dt_emissao": it.dt_emissao,
            }
            for it in db.query(TituloItem).filter(TituloItem.tenant_id == ctx.tenant_id, TituloItem.titulo_id == t.id).all()
        ]
        rats = [
            {
                "cc_label": cc_src_map.get(r.centro_custo_id or "", ""),
                "pc_label": pc_src_map.get(r.plano_conta_id or "", ""),
                "rubrica": r.rubrica,
                "valor": r.valor,
                "percentual": r.percentual,
                "observacao": r.observacao,
            }
            for r in db.query(TituloRateio).filter(TituloRateio.tenant_id == ctx.tenant_id, TituloRateio.titulo_id == t.id).all()
        ]
        anexos_src = (
            db.query(DocumentoAnexo)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO",
                DocumentoAnexo.entidade_id == t.id,
            )
            .all()
        )
        anxs = [
            {
                "nome_arquivo": a.nome_arquivo,
                "mime_type": a.mime_type,
                "tamanho_bytes": a.tamanho_bytes,
                "storage_provider": a.storage_provider,
                "storage_key": a.storage_key,
                "sha256": a.sha256,
            }
            for a in anexos_src
        ]
        pacotes.append({
            "tipo_movimento": t.tipo_movimento,
            "tipo_documento": t.tipo_documento,
            "numero_tx": t.numero_tx,
            "numero_documento": t.numero_documento,
            "favorecido_nome": t.favorecido_nome,
            "favorecido_doc": t.favorecido_doc,
            "dt_emissao": t.dt_emissao,
            "dt_vencimento": t.dt_vencimento,
            "dt_pagamento": t.dt_pagamento,
            "valor_bruto": t.valor_bruto,
            "valor_liquido": t.valor_liquido,
            "valor_pago": t.valor_pago,
            "juros_multa": t.juros_multa,
            "desconto": t.desconto,
            "status": t.status,
            "forma_pgto": t.forma_pgto,
            "cod_barras": t.cod_barras,
            "pix_chave": t.pix_chave,
            "cod_operacao": t.cod_operacao,
            "cnae": t.cnae,
            "item_lc116": t.item_lc116,
            "descricao": t.descricao,
            "observacao": t.observacao,
            "solicitante": t.solicitante,
            "conciliado": t.conciliado,
            "cc_label": pc_src_map.get(t.plano_conta_id or "") or cc_src_map.get(t.centro_custo_id or "") or "Geral",
            "impostos": imps,
            "itens": its,
            "rateios": rats,
            "anexos": anxs,
        })
        for a in anexos_src:
            db.delete(a)
        db.delete(t)

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "MIGRAR_TITULO_OUT",
        "titulos",
        origem_ids[0],
        dados_antes={"origem_ids": origem_ids},
        dados_depois={"destino_tenant_id": destino_id, "destino_nome": destino_nome, "qtd": len(pacotes)},
        ip=extrair_ip(request),
    )
    db.flush()

    # Troca contexto RLS para o workspace de destino na mesma transação atômica
    set_rls_context(db, destino_id)
    emp_dest = _resolver_empresa_padrao(db, destino_id)
    novos_ids: list[str] = []

    for p in pacotes:
        cc_dest, pc_dest = _resolver_plano_e_ccusto(db, destino_id, emp_dest.id, p["cc_label"])
        forn_dest = _upsert_fornecedor_v2(
            db=db,
            tenant_id=destino_id,
            razao_social=p["favorecido_nome"],
            cnpj_cpf=p["favorecido_doc"] or "",
            tipo="PRESTADOR" if p["tipo_documento"] == "NFSE" else "FORNECEDOR",
            categoria=p["cc_label"],
            forma_pgto=p["forma_pgto"],
            cod_operacao=p["cod_operacao"] or "",
            cnae=p["cnae"] or "",
            item_lc116=p["item_lc116"] or "",
        )
        novo_t = Titulo(
            tenant_id=destino_id,
            empresa_id=emp_dest.id,
            fornecedor_id=forn_dest.id,
            centro_custo_id=cc_dest.id if cc_dest else None,
            plano_conta_id=pc_dest.id if pc_dest else None,
            tipo_movimento=p["tipo_movimento"],
            tipo_documento=p["tipo_documento"],
            numero_tx=p["numero_tx"],
            numero_documento=p["numero_documento"],
            favorecido_nome=p["favorecido_nome"],
            favorecido_doc=p["favorecido_doc"],
            dt_emissao=p["dt_emissao"],
            dt_vencimento=p["dt_vencimento"],
            dt_pagamento=p["dt_pagamento"],
            valor_bruto=p["valor_bruto"],
            valor_liquido=p["valor_liquido"],
            valor_pago=p["valor_pago"],
            juros_multa=p["juros_multa"],
            desconto=p["desconto"],
            status=p["status"],
            forma_pgto=p["forma_pgto"],
            cod_barras=p["cod_barras"],
            pix_chave=p["pix_chave"],
            cod_operacao=p["cod_operacao"],
            cnae=p["cnae"],
            item_lc116=p["item_lc116"],
            descricao=p["descricao"],
            observacao=p["observacao"],
            solicitante=p["solicitante"],
            conciliado=p["conciliado"],
        )
        db.add(novo_t)
        db.flush()
        novos_ids.append(novo_t.id)

        for imp in p["impostos"]:
            db.add(TituloImposto(tenant_id=destino_id, titulo_id=novo_t.id, **imp))
        for it in p["itens"]:
            db.add(TituloItem(tenant_id=destino_id, titulo_id=novo_t.id, **it))
        for r in p["rateios"]:
            cc_r, pc_r = _resolver_plano_e_ccusto(db, destino_id, emp_dest.id, r["pc_label"] or r["cc_label"] or p["cc_label"])
            db.add(
                TituloRateio(
                    tenant_id=destino_id,
                    titulo_id=novo_t.id,
                    centro_custo_id=cc_r.id if cc_r else None,
                    plano_conta_id=pc_r.id if pc_r else None,
                    rubrica=r["rubrica"],
                    valor=r["valor"],
                    percentual=r["percentual"],
                    observacao=r["observacao"],
                )
            )
        for a in p["anexos"]:
            db.add(
                DocumentoAnexo(
                    tenant_id=destino_id,
                    entidade_tipo="TITULO",
                    entidade_id=novo_t.id,
                    **a,
                )
            )

    registrar_audit_v2(
        db,
        destino_id,
        ctx.usuario,
        "MIGRAR_TITULO_IN",
        "titulos",
        novos_ids[0],
        dados_depois={"origem_tenant_id": ctx.tenant_id, "novos_ids": novos_ids, "qtd": len(novos_ids)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "qtd_migrados": len(novos_ids),
        "destino_tenant_id": destino_id,
        "destino_nome": destino_nome,
        "novos_ids": novos_ids,
    }
