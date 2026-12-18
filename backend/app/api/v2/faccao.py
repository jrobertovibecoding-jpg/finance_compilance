from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from ...core import gnre_engine
from ...core.auth_v2 import TenantContext, require_v2_roles
from ...core.faccao_auditoria import (
    auditar_remessa_faccao,
    normalizar_codigo_produto,
    normalizar_numero_nf,
    normalizar_texto_busca,
    parse_danfe_pdf_remessa,
    parse_xml_nfe_remessa,
)
from ...core.sefaz_dfe import (
    consultar_nfe_por_chave,
    descriptografar_bytes,
    descriptografar_texto,
)
from ...db.models import (
    CentroCusto,
    CertificadoDigital,
    FaccaoInsumoDePara,
    FaccaoModeloCatalogo,
    FaccaoRemessa,
    FaccaoRemessaItem,
    GnreMicrovixConfig,
    PlanoConta,
    SefazDocumentoDFe,
    Titulo,
    TituloItem,
)
from ...db.session import get_db

router = APIRouter(prefix="/faccao", tags=["Facção & Auditoria NF-e 5901"])

MAX_ARQUIVO_REMESSA_BYTES = 15 * 1024 * 1024  # 15 MB


class BuscarRemessaRequest(BaseModel):
    chave_acesso: Optional[str] = Field(default=None, max_length=80)
    numero_nf: Optional[str] = Field(default=None, max_length=40)
    data_emissao: Optional[str] = Field(default=None, max_length=20)
    data_inicial: Optional[str] = Field(default=None, max_length=20)
    data_fim: Optional[str] = Field(default=None, max_length=20)
    titulo_id_atual: Optional[str] = Field(default=None, max_length=60)


class FaccaoItemInput(BaseModel):
    numero_item: int = 1
    codigo_produto: str = ""
    descricao: str = ""
    ncm: str = ""
    cfop: str = ""
    unidade: str = "UN"
    quantidade: float = 0.0
    valor_unitario: float = 0.0
    valor_total: float = 0.0
    romaneio_status: str = "OK"
    romaneio_codigo: str = ""
    romaneio_qtd: Optional[float] = None


class RomaneioItemFaltanteInput(BaseModel):
    codigo_romaneio: str = ""
    descricao: str = ""
    unidade: str = "UN"
    quantidade_romaneio: float = 0.0


class AuditarFaccaoRequest(BaseModel):
    modelo: str = ""
    faccionista_nome: str = ""
    qtd_pecas: float = 0.0
    vlr_mao_obra_peca: float = 0.0
    custo_esperado_peca: Optional[float] = None
    extras_cmv_peca: float = 0.0
    preco_venda_peca: Optional[float] = None
    meta_markup: float = 3.5
    persistir: bool = False
    observacoes_romaneio: str = ""
    titulo_id_atual: Optional[str] = None
    origem: str = ""
    numero_nf: str = ""
    serie: str = ""
    chave_acesso: str = ""
    data_emissao: str = ""
    cfop_principal: str = ""
    emit_cnpj: str = ""
    dest_cnpj: str = ""
    inf_cpl: str = ""
    valor_nf: float = 0.0
    itens: list[FaccaoItemInput] = Field(default_factory=list)
    itens_faltantes_romaneio: list[RomaneioItemFaltanteInput] = Field(default_factory=list)


class ModeloCatalogoUpsertRequest(BaseModel):
    modelo_nome: str = Field(..., min_length=1, max_length=200)
    referencia_acabado: Optional[str] = Field(default=None, max_length=60)
    colecao: Optional[str] = Field(default=None, max_length=80)
    extras_cmv_peca: float = Field(default=0.0, ge=0.0)
    cmv_planejado_peca: Optional[float] = Field(default=None, ge=0.0)
    preco_venda: Optional[float] = Field(default=None, ge=0.0)
    meta_markup: float = Field(default=3.5, ge=1.0)


class InsumoDeParaUpsertRequest(BaseModel):
    codigo_microvix: str = Field(..., min_length=1, max_length=60)
    descricao_microvix: Optional[str] = Field(default="", max_length=200)
    codigo_fornecedor: Optional[str] = Field(default="", max_length=80)
    termo_busca_compra: Optional[str] = Field(default="", max_length=160)
    fator_conversao: float = Field(default=1.0, gt=0.0)
    observacao: Optional[str] = Field(default="", max_length=240)


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_data_iso_opt(raw: Optional[str]) -> Optional[date]:
    s = str(raw or "").strip()[:10]
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _extrair_tag_faccao_texto(texto: str) -> Optional[dict[str, str]]:
    m = re.search(r"\[FACCAO\|([^\]]+)\]", str(texto or ""))
    if not m:
        return None
    out: dict[str, str] = {}
    for par in m.group(1).split("|"):
        if "=" not in par:
            continue
        k, v = par.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _calcular_preco_compra_depara(
    db: Session,
    tenant_id: str,
    depara: FaccaoInsumoDePara,
    compras_cache: list[TituloItem],
) -> Optional[dict[str, Any]]:
    fator = float(depara.fator_conversao or Decimal("1.0")) or 1.0
    cod_forn = (depara.codigo_fornecedor or "").strip().upper()
    termo = normalizar_texto_busca(depara.termo_busca_compra or "")
    matched: list[float] = []
    ultima_nf = ""
    ultima_dt = ""
    for row in compras_cache:
        r_cod = (row.codigo_produto or "").strip().upper()
        r_desc = normalizar_texto_busca(row.descricao or "")
        ok_cod = bool(cod_forn and r_cod and (r_cod == cod_forn or normalizar_codigo_produto(r_cod) == normalizar_codigo_produto(cod_forn)))
        ok_termo = bool(termo and termo in r_desc)
        if ok_cod or ok_termo:
            vu = float(row.valor_unitario or 0)
            if vu > 0:
                matched.append(vu / fator)
                if not ultima_nf:
                    ultima_nf = str(row.numero_nf or "")
                    ultima_dt = row.dt_emissao.isoformat() if row.dt_emissao else ""
    if not matched:
        return None
    return {
        "preco_medio": round(sum(matched) / len(matched), 4),
        "ultimo_preco": round(matched[0], 4),
        "min_preco": round(min(matched), 4),
        "max_preco": round(max(matched), 4),
        "ocorrencias": len(matched),
        "ultima_nf": ultima_nf,
        "ultima_data": ultima_dt,
        "fator_conversao": round(fator, 4),
    }


def _buscar_historico_precos_tenant(
    db: Session,
    tenant_id: str,
    codigos: list[str],
    numero_nf_atual: str = "",
) -> dict[str, dict[str, Any]]:
    """
    Agrega histórico de preços unitários com prioridade:
      1. Histórico das próprias NFs 5901 salvas em faccao_remessa_itens (código interno Microvix)
      2. Histórico de compras via De/Para curado (faccao_insumo_depara -> titulo_itens)
      3. Fallback direto em titulo_itens por código
    """
    candidatos: set[str] = set()
    mapa_norm_para_chaves: dict[str, set[str]] = {}

    for c in codigos or []:
        c_raw = str(c or "").strip().upper()
        if not c_raw:
            continue
        c_norm = normalizar_codigo_produto(c_raw)
        candidatos.add(c_raw)
        if c_norm:
            candidatos.add(c_norm)
            candidatos.add(c_norm.zfill(5))
            candidatos.add(c_norm.zfill(6))
        mapa_norm_para_chaves.setdefault(c_norm or c_raw, set()).add(c_raw)

    if not candidatos:
        return {}

    nf_atual_norm = normalizar_numero_nf(numero_nf_atual)
    resultado: dict[str, dict[str, Any]] = {}

    # 1. Prioridade 1: Histórico das próprias remessas 5901 salvas no banco
    rem_rows = (
        db.query(FaccaoRemessaItem, FaccaoRemessa)
        .join(FaccaoRemessa, FaccaoRemessaItem.remessa_id == FaccaoRemessa.id)
        .filter(
            FaccaoRemessaItem.tenant_id == tenant_id,
            FaccaoRemessaItem.valor_unitario > Decimal("0"),
            FaccaoRemessaItem.codigo_produto.isnot(None),
        )
        .order_by(desc(FaccaoRemessa.data_emissao), desc(FaccaoRemessaItem.criado_em))
        .limit(1500)
        .all()
    )
    grupos_5901: dict[str, list[tuple[FaccaoRemessaItem, FaccaoRemessa]]] = {}
    for it_r, rem_r in rem_rows:
        if nf_atual_norm and normalizar_numero_nf(rem_r.numero_nf) == nf_atual_norm:
            continue
        cod_r = str(it_r.codigo_produto or "").strip().upper()
        cod_r_norm = normalizar_codigo_produto(cod_r)
        if cod_r in candidatos or cod_r_norm in candidatos:
            chave_g = cod_r_norm or cod_r
            grupos_5901.setdefault(chave_g, []).append((it_r, rem_r))

    for chave_g, lista in grupos_5901.items():
        precos = [float(it_r.valor_unitario or 0) for it_r, _ in lista if float(it_r.valor_unitario or 0) > 0]
        if not precos:
            continue
        it0, rem0 = lista[0]
        resumo = {
            "preco_medio": round(sum(precos) / len(precos), 4),
            "ultimo_preco": round(precos[0], 4),
            "min_preco": round(min(precos), 4),
            "max_preco": round(max(precos), 4),
            "ocorrencias": len(precos),
            "ultima_nf": str(rem0.numero_nf or ""),
            "ultima_data": str(rem0.data_emissao or ""),
            "origem_historico": "HISTORICO_5901",
        }
        resultado[chave_g] = resumo
        for alias in mapa_norm_para_chaves.get(chave_g, set()):
            resultado[alias] = resumo

    # Carrega TituloItem uma única vez para De/Para e fallback
    tit_rows = (
        db.query(TituloItem)
        .filter(
            TituloItem.tenant_id == tenant_id,
            TituloItem.valor_unitario > Decimal("0"),
        )
        .order_by(desc(TituloItem.dt_emissao), desc(TituloItem.criado_em))
        .limit(1500)
        .all()
    )

    # 2. Prioridade 2: De/Para curado (Top Tecidos) -> TituloItem
    deparas = (
        db.query(FaccaoInsumoDePara)
        .filter(FaccaoInsumoDePara.tenant_id == tenant_id)
        .all()
    )
    for dp in deparas:
        cod_mv = str(dp.codigo_microvix or "").strip().upper()
        cod_mv_norm = normalizar_codigo_produto(cod_mv)
        if not (cod_mv in candidatos or cod_mv_norm in candidatos):
            continue
        chave_g = cod_mv_norm or cod_mv
        res_dp = _calcular_preco_compra_depara(db, tenant_id, dp, tit_rows)
        if not res_dp:
            continue
        if chave_g in resultado:
            resultado[chave_g]["preco_compra_depara"] = res_dp["ultimo_preco"]
            resultado[chave_g]["fator_conversao"] = res_dp["fator_conversao"]
        else:
            resumo_dp = {
                **res_dp,
                "origem_historico": "COMPRA_DEPARA",
                "preco_compra_depara": res_dp["ultimo_preco"],
            }
            resultado[chave_g] = resumo_dp
            for alias in mapa_norm_para_chaves.get(chave_g, set()):
                resultado[alias] = resumo_dp

    # 3. Prioridade 3: Fallback direto em TituloItem por código
    grupos_tit: dict[str, list[TituloItem]] = {}
    for r in tit_rows:
        if not r.codigo_produto:
            continue
        cod_r = str(r.codigo_produto or "").strip().upper()
        cod_r_norm = normalizar_codigo_produto(cod_r)
        chave_g = cod_r_norm or cod_r
        if chave_g in resultado:
            continue
        if cod_r in candidatos or cod_r_norm in candidatos:
            grupos_tit.setdefault(chave_g, []).append(r)

    for chave_g, lista in grupos_tit.items():
        precos = [float(x.valor_unitario or 0) for x in lista if float(x.valor_unitario or 0) > 0]
        if not precos:
            continue
        mais_recente = lista[0]
        resumo = {
            "preco_medio": round(sum(precos) / len(precos), 4),
            "ultimo_preco": round(precos[0], 4),
            "min_preco": round(min(precos), 4),
            "max_preco": round(max(precos), 4),
            "ocorrencias": len(precos),
            "ultima_nf": str(mais_recente.numero_nf or ""),
            "ultima_data": mais_recente.dt_emissao.isoformat() if mais_recente.dt_emissao else "",
            "origem_historico": "TITULO_ITEM",
        }
        resultado[chave_g] = resumo
        for alias in mapa_norm_para_chaves.get(chave_g, set()):
            resultado[alias] = resumo

    return resultado


def _buscar_historico_modelo_tenant(
    db: Session,
    tenant_id: str,
    modelo: str,
    numero_nf_atual: str = "",
) -> Optional[dict[str, Any]]:
    chave_mod = normalizar_texto_busca(modelo)
    if not chave_mod:
        return None
    nf_atual_norm = normalizar_numero_nf(numero_nf_atual)
    rows = (
        db.query(FaccaoRemessa)
        .filter(
            FaccaoRemessa.tenant_id == tenant_id,
            FaccaoRemessa.qtd_pecas > Decimal("0"),
            FaccaoRemessa.valor_nf_mp > Decimal("0"),
        )
        .order_by(desc(FaccaoRemessa.data_emissao), desc(FaccaoRemessa.criado_em))
        .limit(300)
        .all()
    )
    anteriores = [
        r
        for r in rows
        if normalizar_texto_busca(r.modelo) == chave_mod
        and (not nf_atual_norm or normalizar_numero_nf(r.numero_nf) != nf_atual_norm)
    ]
    if not anteriores:
        return None
    mps_peca = [float(r.valor_nf_mp) / float(r.qtd_pecas) for r in anteriores if float(r.qtd_pecas or 0) > 0]
    if not mps_peca:
        return None
    ult = anteriores[0]
    return {
        "lotes_anteriores": len(mps_peca),
        "mp_media_peca": round(sum(mps_peca) / len(mps_peca), 2),
        "ultima_nf": str(ult.numero_nf or ""),
        "ultima_data": str(ult.data_emissao or ""),
    }


def _verificar_remessa_duplicada(
    db: Session,
    tenant_id: str,
    numero_nf: str,
    titulo_id_atual: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Verifica se a mesma NF-e 5901 já foi vinculada a outro título de Facção do tenant."""
    nf_norm = normalizar_numero_nf(numero_nf)
    if not nf_norm:
        return None

    q = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == tenant_id,
            Titulo.status != "CANCELADO",
            or_(
                Titulo.observacao.ilike("%[FACCAO|%"),
                Titulo.descricao.ilike("%[FACCAO|%"),
            ),
        )
        .order_by(desc(Titulo.criado_em))
    )
    if titulo_id_atual:
        q = q.filter(Titulo.id != str(titulo_id_atual))

    for t in q.limit(500).all():
        tag = _extrair_tag_faccao_texto(t.observacao or "") or _extrair_tag_faccao_texto(t.descricao or "")
        if not tag:
            continue
        rem_tag = normalizar_numero_nf(tag.get("remessa") or "")
        if rem_tag and rem_tag == nf_norm:
            return {
                "titulo_id": t.id,
                "numero_doc": t.numero_documento,
                "favorecido": t.favorecido_nome,
                "modelo": tag.get("modelo") or "",
                "dt_vencimento": t.dt_vencimento.isoformat() if t.dt_vencimento else "",
                "valor": float(t.valor_bruto or 0),
            }
    return None


def _buscar_cache_sefaz(
    db: Session,
    tenant_id: str,
    chave_limpa: str,
    nf_norm: str,
) -> Optional[dict[str, Any]]:
    """Tenta localizar XML completo da NF-e na tabela local sefaz_documentos_dfe."""
    q = db.query(SefazDocumentoDFe).filter(
        SefazDocumentoDFe.tenant_id == tenant_id,
        SefazDocumentoDFe.tipo_doc == "NFE",
    )
    candidatos: list[SefazDocumentoDFe] = []
    if chave_limpa:
        candidatos = q.filter(SefazDocumentoDFe.chave_acesso == chave_limpa).all()
    if not candidatos and nf_norm:
        rows = q.filter(SefazDocumentoDFe.numero_doc.isnot(None)).order_by(desc(SefazDocumentoDFe.criado_em)).limit(300).all()
        candidatos = [r for r in rows if normalizar_numero_nf(r.numero_doc) == nf_norm]

    for doc in candidatos:
        if not doc.xml_completo:
            continue
        try:
            parsed = parse_xml_nfe_remessa(doc.xml_completo)
            if parsed.get("itens"):
                return parsed
        except ValueError:
            continue
    return None


def _salvar_xml_cache_sefaz(
    db: Session,
    tenant_id: str,
    cert_id: str,
    doc_sefaz: dict[str, Any],
    parsed: dict[str, Any],
) -> None:
    chave = parsed.get("chave_acesso") or doc_sefaz.get("chave_acesso") or ""
    if len(chave) != 44:
        return
    existente = (
        db.query(SefazDocumentoDFe)
        .filter(
            SefazDocumentoDFe.tenant_id == tenant_id,
            SefazDocumentoDFe.tipo_doc == "NFE",
            SefazDocumentoDFe.chave_acesso == chave,
        )
        .first()
    )
    if existente:
        existente.xml_completo = doc_sefaz.get("xml_completo") or existente.xml_completo
        existente.schema_dfe = str(doc_sefaz.get("schema_dfe") or existente.schema_dfe or "procNFe_v4.00.xsd")[:60]
        existente.numero_doc = parsed.get("numero_nf") or existente.numero_doc
        existente.valor_total = Decimal(str(parsed.get("valor_nf") or 0))
    else:
        db.add(
            SefazDocumentoDFe(
                tenant_id=tenant_id,
                certificado_id=cert_id,
                tipo_doc="NFE",
                schema_dfe=str(doc_sefaz.get("schema_dfe") or "procNFe_v4.00.xsd")[:60],
                nsu=str(doc_sefaz.get("nsu") or "000000000000000")[:15],
                chave_acesso=chave,
                numero_doc=str(parsed.get("numero_nf") or "")[:30],
                cnpj_emitente=str(parsed.get("emit_cnpj") or "")[:20],
                nome_emitente=str(parsed.get("emit_nome") or "")[:200],
                data_emissao=str(parsed.get("data_emissao") or "")[:20],
                valor_total=Decimal(str(parsed.get("valor_nf") or 0)),
                xml_completo=str(doc_sefaz.get("xml_completo") or ""),
                manifestado=False,
                importado_erp=False,
            )
        )
    db.commit()


def _janela_microvix(
    chave_limpa: str,
    data_emissao: Optional[str],
    data_inicial: Optional[str],
    data_fim: Optional[str],
) -> tuple[str, str]:
    hoje = date.today()
    dt_emi = _parse_data_iso_opt(data_emissao)
    if dt_emi:
        return (dt_emi - timedelta(days=2)).isoformat(), (dt_emi + timedelta(days=2)).isoformat()

    dt_ini_req = _parse_data_iso_opt(data_inicial)
    dt_fim_req = _parse_data_iso_opt(data_fim)
    if dt_ini_req and dt_fim_req:
        return dt_ini_req.isoformat(), dt_fim_req.isoformat()
    if dt_ini_req:
        return dt_ini_req.isoformat(), min(hoje, dt_ini_req + timedelta(days=15)).isoformat()

    if len(chave_limpa) == 44:
        try:
            aa = int(chave_limpa[2:4])
            mm = int(chave_limpa[4:6])
            if 1 <= mm <= 12:
                ano = 2000 + aa
                ult_dia = calendar.monthrange(ano, mm)[1]
                ini_mes = date(ano, mm, 1)
                fim_mes = date(ano, mm, ult_dia)
                return ini_mes.isoformat(), fim_mes.isoformat()
        except ValueError:
            pass

    return (hoje - timedelta(days=20)).isoformat(), hoje.isoformat()


def _selecionar_nota_microvix(
    notas: list[dict[str, Any]],
    chave_limpa: str,
    nf_norm: str,
) -> Optional[dict[str, Any]]:
    for n_mv in notas or []:
        ch_mv = re.sub(r"\D", "", str(n_mv.get("chave_nfe") or ""))
        doc_mv = normalizar_numero_nf(str(n_mv.get("documento") or ""))
        if chave_limpa and ch_mv == chave_limpa:
            return n_mv
        if nf_norm and doc_mv == nf_norm:
            return n_mv
        if nf_norm and not doc_mv and n_mv.get("xml"):
            m_nnf = re.search(r"<(?:[a-zA-Z0-9_]+:)?nNF>(\d+)</", str(n_mv.get("xml")))
            if m_nnf and normalizar_numero_nf(m_nnf.group(1)) == nf_norm:
                return n_mv
    return None


@router.post("/buscar-remessa")
def buscar_remessa_faccao(
    req: BuscarRemessaRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    """
    Localiza a NF-e de Industrialização (5901) para quem recebeu o DANFE físico:
      1. Cache local SEFAZ DFe
      2. SEFAZ Nacional A1 (consChNFe quando chave 44 dígitos e emitente != empresa)
      3A. Linx Microvix LinxXMLDocumentos (todas as NF-es emitidas, incluindo CFOP 5901 / Série 2)
      3B. Linx Microvix B2CConsultaNFe (fallback B2C)
    """
    chave_limpa = re.sub(r"\D", "", str(req.chave_acesso or ""))
    if chave_limpa and len(chave_limpa) != 44:
        raise HTTPException(
            status_code=400,
            detail="A Chave de Acesso deve conter exatamente 44 dígitos numéricos.",
        )

    nf_norm = normalizar_numero_nf(req.numero_nf)
    if not nf_norm and len(chave_limpa) == 44:
        nf_norm = normalizar_numero_nf(chave_limpa[25:34])

    if not chave_limpa and not nf_norm:
        raise HTTPException(
            status_code=400,
            detail="Informe a Chave de Acesso (44 dígitos) ou o Nº da NF 5901 para buscar.",
        )

    tentativas: list[str] = []
    nfe_parsed: Optional[dict[str, Any]] = None
    origem = ""

    # 1. Cache SEFAZ local
    nfe_cache = _buscar_cache_sefaz(db, ctx.tenant_id, chave_limpa, nf_norm)
    if nfe_cache:
        nfe_parsed = nfe_cache
        origem = "SEFAZ_CACHE"
        tentativas.append("Cache SEFAZ local: encontrada")
    else:
        tentativas.append("Cache SEFAZ local: não encontrada")

    cert_ativo: Optional[CertificadoDigital] = (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == ctx.tenant_id, CertificadoDigital.ativo.is_(True))
        .order_by(CertificadoDigital.criado_em.desc())
        .first()
    )

    # 2. SEFAZ Nacional via Certificado A1 (consChNFe) se houver chave de 44 dígitos
    if not nfe_parsed and len(chave_limpa) == 44:
        if cert_ativo:
            valido_ate = _ensure_utc(cert_ativo.valido_ate)
            cnpj_cert = re.sub(r"\D", "", str(cert_ativo.cnpj or ""))
            cnpj_emit_chave = chave_limpa[6:20]
            if valido_ate and datetime.now(timezone.utc) > valido_ate:
                tentativas.append(f"SEFAZ A1 (consChNFe): certificado vencido em {valido_ate.strftime('%d/%m/%Y')}")
            elif cnpj_cert and cnpj_emit_chave == cnpj_cert:
                tentativas.append(
                    "SEFAZ A1: pulada (NF emitida pela própria empresa — SEFAZ bloqueia cStat=641 para o emitente)"
                )
            else:
                try:
                    pfx_bytes = descriptografar_bytes(cert_ativo.pfx_criptografado)
                    senha_cert = descriptografar_texto(cert_ativo.senha_criptografada)
                    res_sefaz = consultar_nfe_por_chave(
                        pfx_bytes=pfx_bytes,
                        senha=senha_cert,
                        cnpj=cert_ativo.cnpj,
                        chave_acesso=chave_limpa,
                        uf_autor=cert_ativo.uf_autor or "BA",
                        ambiente=cert_ativo.ambiente or "PRODUCAO",
                    )
                    for doc_s in res_sefaz.get("docs") or []:
                        xml_s = str(doc_s.get("xml_completo") or "")
                        if not xml_s:
                            continue
                        try:
                            parsed_s = parse_xml_nfe_remessa(xml_s)
                        except ValueError:
                            continue
                        if parsed_s.get("itens"):
                            nfe_parsed = parsed_s
                            origem = "SEFAZ_A1"
                            _salvar_xml_cache_sefaz(db, ctx.tenant_id, cert_ativo.id, doc_s, parsed_s)
                            tentativas.append("SEFAZ A1 (consChNFe): XML completo obtido")
                            break
                    if not nfe_parsed:
                        c_stat = str(res_sefaz.get("cStat") or "").strip()
                        x_mot = res_sefaz.get("xMotivo") or "sem XML completo"
                        if c_stat == "641":
                            tentativas.append(
                                "SEFAZ A1 (consChNFe): cStat=641 (NF-e indisponível para o próprio emitente — buscando no ERP)"
                            )
                        else:
                            tentativas.append(f"SEFAZ A1 (consChNFe): cStat={c_stat} ({x_mot})")
                except Exception as exc:
                    tentativas.append(f"SEFAZ A1 (consChNFe): erro ({str(exc)[:120]})")
        else:
            tentativas.append("SEFAZ A1 (consChNFe): certificado A1 não configurado")

    # 3. Linx Microvix WebAPI: primeiro LinxXMLDocumentos (NF-es emitidas/remessas), depois fallback B2CConsultaNFe
    if not nfe_parsed:
        cfg = (
            db.query(GnreMicrovixConfig)
            .filter(GnreMicrovixConfig.tenant_id == ctx.tenant_id)
            .first()
        )
        if cfg and cfg.microvix_chave and cfg.microvix_cnpj and cfg.microvix_password_enc:
            dt_ini, dt_fim = _janela_microvix(
                chave_limpa=chave_limpa,
                data_emissao=req.data_emissao,
                data_inicial=req.data_inicial,
                data_fim=req.data_fim,
            )
            senha_mv = descriptografar_texto(cfg.microvix_password_enc)

            # 3A. LinxXMLDocumentos
            cred_pairs: list[tuple[str, str]] = [("linx_export", "linx_export")]
            cfg_pair = (cfg.microvix_user or "linx_b2c", senha_mv)
            if cfg_pair not in cred_pairs:
                cred_pairs.append(cfg_pair)

            for u_mv, p_mv in cred_pairs:
                try:
                    try:
                        notas_xml = gnre_engine.consultar_xml_documentos_microvix(
                            user=u_mv,
                            password=p_mv,
                            chave=cfg.microvix_chave,
                            cnpj_emp=cfg.microvix_cnpj,
                            data_inicial=dt_ini,
                            data_fim=dt_fim,
                            timestamp=None,
                            chave_nfe="",
                        )
                    except Exception as exc_ts:
                        if "timestamp" in str(exc_ts).lower():
                            notas_xml = gnre_engine.consultar_xml_documentos_microvix(
                                user=u_mv,
                                password=p_mv,
                                chave=cfg.microvix_chave,
                                cnpj_emp=cfg.microvix_cnpj,
                                data_inicial=dt_ini,
                                data_fim=dt_fim,
                                timestamp=0,
                                chave_nfe="",
                            )
                        else:
                            raise
                    alvo_xml = _selecionar_nota_microvix(notas_xml, chave_limpa, nf_norm)
                    if alvo_xml and alvo_xml.get("xml"):
                        nfe_parsed = parse_xml_nfe_remessa(str(alvo_xml["xml"]))
                        origem = "MICROVIX_XML_DOCS"
                        tentativas.append(
                            f"LinxXMLDocumentos ({u_mv}, {dt_ini} a {dt_fim}): encontrada ({len(nfe_parsed.get('itens') or [])} itens)"
                        )
                        if cert_ativo:
                            try:
                                _salvar_xml_cache_sefaz(
                                    db,
                                    ctx.tenant_id,
                                    cert_ativo.id,
                                    {
                                        "chave_acesso": nfe_parsed.get("chave_acesso") or chave_limpa,
                                        "schema_dfe": "procNFe_v4.00.xsd",
                                        "xml_completo": str(alvo_xml["xml"]),
                                    },
                                    nfe_parsed,
                                )
                            except Exception:
                                pass
                        break
                    tentativas.append(
                        f"LinxXMLDocumentos ({u_mv}, {dt_ini} a {dt_fim}): {len(notas_xml)} XML(s) lido(s), nenhum bateu com NF {nf_norm or chave_limpa}"
                    )
                except Exception as exc:
                    tentativas.append(f"LinxXMLDocumentos ({u_mv}, {dt_ini} a {dt_fim}): {str(exc)[:260]}")

            # 3B. Fallback B2CConsultaNFe
            if not nfe_parsed:
                try:
                    notas_mv = gnre_engine.consultar_nfe_microvix_b2c(
                        user=cfg.microvix_user or "linx_b2c",
                        password=senha_mv,
                        chave=cfg.microvix_chave,
                        cnpj_emp=cfg.microvix_cnpj,
                        data_inicial=dt_ini,
                        data_fim=dt_fim,
                    )
                    alvo_mv = _selecionar_nota_microvix(notas_mv, chave_limpa, nf_norm)
                    if alvo_mv and alvo_mv.get("xml"):
                        nfe_parsed = parse_xml_nfe_remessa(str(alvo_mv["xml"]))
                        origem = "MICROVIX_B2C"
                        tentativas.append(
                            f"Linx Microvix B2C ({dt_ini} a {dt_fim}): encontrada ({len(nfe_parsed.get('itens') or [])} itens)"
                        )
                    else:
                        tentativas.append(
                            f"Linx Microvix B2C ({dt_ini} a {dt_fim}): {len(notas_mv)} NF(s) lida(s), nenhuma bateu com NF {nf_norm or chave_limpa}"
                        )
                except Exception as exc:
                    tentativas.append(f"Linx Microvix B2C ({dt_ini} a {dt_fim}): falha ({str(exc)[:120]})")
        else:
            tentativas.append("Linx Microvix: credenciais não configuradas")

    if not nfe_parsed:
        detalhe_tentativas = " | ".join(tentativas)
        raise HTTPException(
            status_code=404,
            detail=(
                f"NF-e {nf_norm or chave_limpa} não localizada automaticamente. "
                f"Informe a Data de Emissão da nota ou a Chave de Acesso (44 dígitos), "
                f"ou importe o XML/PDF do DANFE. ({detalhe_tentativas})"
            ),
        )

    codigos = [it.get("codigo_produto", "") for it in nfe_parsed.get("itens") or []]
    historico_precos = _buscar_historico_precos_tenant(
        db, ctx.tenant_id, codigos, numero_nf_atual=nfe_parsed.get("numero_nf") or nf_norm
    )
    remessa_duplicada = _verificar_remessa_duplicada(
        db,
        ctx.tenant_id,
        nfe_parsed.get("numero_nf") or nf_norm,
        titulo_id_atual=req.titulo_id_atual,
    )

    return {
        "ok": True,
        "origem": origem,
        "nfe": nfe_parsed,
        "historico_precos": historico_precos,
        "remessa_duplicada": remessa_duplicada,
        "tentativas": tentativas,
    }


@router.post("/importar-arquivo")
async def importar_arquivo_remessa_faccao(
    file: UploadFile = File(...),
    titulo_id_atual: Optional[str] = Form(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    """Recebe XML da NF-e 5901 ou PDF do DANFE e extrai todos os insumos para auditoria."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Arquivo vazio.")
    if len(raw) > MAX_ARQUIVO_REMESSA_BYTES:
        raise HTTPException(status_code=413, detail="Arquivo excede o limite de 15 MB.")

    nome = (file.filename or "").lower()
    if nome.endswith(".pdf") or raw[:4] == b"%PDF":
        try:
            nfe_parsed = parse_danfe_pdf_remessa(raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        origem = "PDF_DANFE"
    else:
        xml_str = raw.decode("utf-8", errors="replace")
        try:
            nfe_parsed = parse_xml_nfe_remessa(xml_str)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        origem = "XML_LOCAL"

    codigos = [it.get("codigo_produto", "") for it in nfe_parsed.get("itens") or []]
    historico_precos = _buscar_historico_precos_tenant(
        db, ctx.tenant_id, codigos, numero_nf_atual=nfe_parsed.get("numero_nf") or ""
    )
    remessa_duplicada = _verificar_remessa_duplicada(
        db,
        ctx.tenant_id,
        nfe_parsed.get("numero_nf") or "",
        titulo_id_atual=titulo_id_atual,
    )

    return {
        "ok": True,
        "origem": origem,
        "nfe": nfe_parsed,
        "historico_precos": historico_precos,
        "remessa_duplicada": remessa_duplicada,
    }


def _executar_auditoria_com_contexto(
    db: Session,
    tenant_id: str,
    req: AuditarFaccaoRequest,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], Optional[dict[str, Any]], dict[str, Any]]:
    """Executa auditoria com histórico 5901, De/Para, lotes anteriores do modelo e defaults do catálogo."""
    itens_dict = [it.model_dump() for it in req.itens]
    codigos = [it.get("codigo_produto", "") for it in itens_dict]
    historico_precos = _buscar_historico_precos_tenant(
        db, tenant_id, codigos, numero_nf_atual=req.numero_nf
    )
    historico_modelo = _buscar_historico_modelo_tenant(
        db, tenant_id, req.modelo, numero_nf_atual=req.numero_nf
    )
    remessa_duplicada = _verificar_remessa_duplicada(
        db,
        tenant_id,
        req.numero_nf,
        titulo_id_atual=req.titulo_id_atual,
    )

    extras_cmv = float(req.extras_cmv_peca or 0.0)
    pv = float(req.preco_venda_peca) if req.preco_venda_peca and float(req.preco_venda_peca) > 0 else None
    meta_mkp = float(req.meta_markup or 3.5)

    chave_mod = normalizar_texto_busca(req.modelo)
    catalogo_defaults: dict[str, Any] = {}
    if chave_mod:
        cat_row = (
            db.query(FaccaoModeloCatalogo)
            .filter(
                FaccaoModeloCatalogo.tenant_id == tenant_id,
                FaccaoModeloCatalogo.modelo_chave == chave_mod,
            )
            .first()
        )
        if cat_row:
            catalogo_defaults = {
                "extras_cmv_peca": float(cat_row.extras_cmv_peca or 0),
                "preco_venda": float(cat_row.preco_venda) if cat_row.preco_venda is not None else None,
                "meta_markup": float(cat_row.meta_markup or 3.5),
                "cmv_planejado_peca": float(cat_row.cmv_planejado_peca) if cat_row.cmv_planejado_peca is not None else None,
                "referencia_acabado": cat_row.referencia_acabado or "",
                "colecao": cat_row.colecao or "",
            }
            if extras_cmv <= 0 and float(cat_row.extras_cmv_peca or 0) > 0:
                extras_cmv = float(cat_row.extras_cmv_peca)
            if pv is None and cat_row.preco_venda is not None and float(cat_row.preco_venda) > 0:
                pv = float(cat_row.preco_venda)
            if req.meta_markup == 3.5 and cat_row.meta_markup:
                meta_mkp = float(cat_row.meta_markup)

    auditoria = auditar_remessa_faccao(
        itens=itens_dict,
        qtd_pecas=req.qtd_pecas,
        vlr_mao_obra_peca=req.vlr_mao_obra_peca,
        custo_esperado_peca=req.custo_esperado_peca,
        meta_nfe={
            "numero_nf": req.numero_nf,
            "serie": req.serie,
            "chave_acesso": req.chave_acesso,
            "data_emissao": req.data_emissao,
            "cfop_principal": req.cfop_principal,
            "emit_cnpj": req.emit_cnpj,
            "dest_cnpj": req.dest_cnpj,
            "inf_cpl": req.inf_cpl,
            "valor_nf": req.valor_nf,
        },
        modelo=req.modelo,
        faccionista_nome=req.faccionista_nome,
        historico_precos=historico_precos,
        historico_modelo=historico_modelo,
        remessa_duplicada=remessa_duplicada,
        observacoes_romaneio=req.observacoes_romaneio,
        itens_faltantes_romaneio=[f.model_dump() for f in req.itens_faltantes_romaneio],
        extras_cmv_peca=extras_cmv,
        preco_venda_peca=pv,
        meta_markup=meta_mkp,
    )
    return auditoria, historico_precos, remessa_duplicada, catalogo_defaults


def _persistir_remessa_faccao_db(
    db: Session,
    tenant_id: str,
    req: AuditarFaccaoRequest,
    auditoria: dict[str, Any],
) -> FaccaoRemessa:
    nf_norm = normalizar_numero_nf(req.numero_nf)
    if not nf_norm:
        raise HTTPException(status_code=400, detail="Número da NF 5901 é obrigatório para salvar na nuvem.")

    titulo_fk: Optional[str] = None
    if req.titulo_id_atual:
        tit_ok = (
            db.query(Titulo.id)
            .filter(Titulo.tenant_id == tenant_id, Titulo.id == str(req.titulo_id_atual))
            .first()
        )
        if tit_ok:
            titulo_fk = tit_ok[0]

    rem = (
        db.query(FaccaoRemessa)
        .filter(FaccaoRemessa.tenant_id == tenant_id, FaccaoRemessa.numero_nf == nf_norm)
        .first()
    )
    if not rem:
        rem = FaccaoRemessa(tenant_id=tenant_id, numero_nf=nf_norm)
        db.add(rem)
        db.flush()

    res = auditoria.get("resumo") or {}
    if titulo_fk:
        rem.titulo_id = titulo_fk
    rem.serie = (req.serie or "")[:10]
    rem.chave_acesso = re.sub(r"\D", "", str(req.chave_acesso or ""))[:64]
    rem.data_emissao = str(req.data_emissao or "")[:20]
    rem.cfop_principal = re.sub(r"\D", "", str(req.cfop_principal or ""))[:10]
    rem.origem = str(req.origem or rem.origem or "MANUAL")[:30]
    rem.modelo = (req.modelo or "")[:200]
    rem.faccionista_nome = (req.faccionista_nome or "")[:200]
    rem.qtd_pecas = Decimal(str(round(float(res.get("qtd_pecas") or req.qtd_pecas or 0), 2)))
    rem.vlr_mao_obra_peca = Decimal(str(round(float(res.get("vlr_mao_obra_peca") or req.vlr_mao_obra_peca or 0), 2)))
    rem.valor_nf_mp = Decimal(str(round(float(res.get("total_mp") or req.valor_nf or 0), 2)))
    rem.custo_esperado_peca = (
        Decimal(str(round(float(req.custo_esperado_peca), 2)))
        if req.custo_esperado_peca and float(req.custo_esperado_peca) > 0
        else None
    )
    rem.extras_cmv_peca = Decimal(str(round(float(res.get("extras_cmv_peca") or 0), 2)))
    pv_res = res.get("preco_venda_peca")
    rem.preco_venda_peca = Decimal(str(round(float(pv_res), 2))) if pv_res else None
    rem.status_auditoria = str(auditoria.get("status_auditoria") or "CONFORME")[:20]
    rem.qtd_criticos = int(res.get("itens_criticos") or 0)
    rem.qtd_atencoes = int(res.get("itens_atencoes") or 0)
    rem.inf_cpl = req.inf_cpl or ""
    rem.observacoes_romaneio = req.observacoes_romaneio or ""
    rem.itens_faltantes_json = json.dumps(auditoria.get("itens_faltantes_romaneio") or [], ensure_ascii=False)
    rem.auditoria_resumo_json = json.dumps(auditoria, ensure_ascii=False)

    # Recria itens vinculados
    db.query(FaccaoRemessaItem).filter(
        FaccaoRemessaItem.tenant_id == tenant_id,
        FaccaoRemessaItem.remessa_id == rem.id,
    ).delete(synchronize_session=False)

    for idx, it in enumerate(auditoria.get("itens_auditados") or [], start=1):
        db.add(
            FaccaoRemessaItem(
                tenant_id=tenant_id,
                remessa_id=rem.id,
                numero_item=int(it.get("numero_item") or idx),
                codigo_produto=str(it.get("codigo_produto") or "")[:60],
                descricao=str(it.get("descricao") or "")[:300],
                ncm=str(it.get("ncm") or "")[:16],
                cfop=str(it.get("cfop") or "")[:10],
                unidade=str(it.get("unidade") or "UN")[:16],
                categoria=str(it.get("categoria") or "")[:30],
                quantidade=Decimal(str(round(float(it.get("quantidade") or 0), 4))),
                consumo_por_peca=Decimal(str(round(float(it.get("consumo_por_peca") or 0), 4))),
                valor_unitario=Decimal(str(round(float(it.get("valor_unitario") or 0), 4))),
                valor_total=Decimal(str(round(float(it.get("valor_total") or 0), 2))),
                romaneio_status=str(it.get("romaneio_status") or "OK")[:30],
                romaneio_codigo=str(it.get("romaneio_codigo") or "")[:60],
                romaneio_qtd=(
                    Decimal(str(round(float(it["romaneio_qtd"]), 4)))
                    if it.get("romaneio_qtd") is not None
                    else None
                ),
                severidade=str(it.get("severidade") or "OK")[:20],
            )
        )

    # Atualiza catálogo do modelo caso extras/preço de venda tenham sido informados
    chave_mod = normalizar_texto_busca(req.modelo)
    if chave_mod and (float(rem.extras_cmv_peca or 0) > 0 or rem.preco_venda_peca is not None):
        cat = (
            db.query(FaccaoModeloCatalogo)
            .filter(
                FaccaoModeloCatalogo.tenant_id == tenant_id,
                FaccaoModeloCatalogo.modelo_chave == chave_mod,
            )
            .first()
        )
        if not cat:
            cat = FaccaoModeloCatalogo(
                tenant_id=tenant_id,
                modelo_chave=chave_mod,
                modelo_nome=(req.modelo or "")[:200],
            )
            db.add(cat)
        else:
            cat.modelo_nome = (req.modelo or cat.modelo_nome)[:200]
        if float(rem.extras_cmv_peca or 0) > 0:
            cat.extras_cmv_peca = rem.extras_cmv_peca
        if rem.preco_venda_peca is not None:
            cat.preco_venda = rem.preco_venda_peca

    db.flush()
    rem_dict = _serializar_remessa_db(rem)
    db.commit()
    return rem_dict


def _serializar_remessa_db(rem: FaccaoRemessa) -> dict[str, Any]:
    try:
        aud = json.loads(rem.auditoria_resumo_json) if rem.auditoria_resumo_json else None
    except Exception:
        aud = None
    try:
        faltantes = json.loads(rem.itens_faltantes_json) if rem.itens_faltantes_json else []
    except Exception:
        faltantes = []

    itens_out = []
    for it in sorted(rem.itens or [], key=lambda x: (-float(x.valor_total or 0), x.numero_item)):
        itens_out.append({
            "numero_item": it.numero_item,
            "codigo_produto": it.codigo_produto or "",
            "descricao": it.descricao or "",
            "ncm": it.ncm or "",
            "cfop": it.cfop or "",
            "unidade": it.unidade or "UN",
            "categoria": it.categoria or "",
            "quantidade": float(it.quantidade or 0),
            "consumo_por_peca": float(it.consumo_por_peca or 0),
            "valor_unitario": float(it.valor_unitario or 0),
            "valor_total": float(it.valor_total or 0),
            "romaneio_status": it.romaneio_status or "OK",
            "romaneio_codigo": it.romaneio_codigo or "",
            "romaneio_qtd": float(it.romaneio_qtd) if it.romaneio_qtd is not None else None,
            "severidade": it.severidade or "OK",
        })

    return {
        "id": rem.id,
        "titulo_id": rem.titulo_id,
        "remessa": rem.numero_nf,
        "serie": rem.serie or "",
        "chave_acesso": rem.chave_acesso or "",
        "data_emissao": rem.data_emissao or "",
        "cfop_principal": rem.cfop_principal or "",
        "origem": rem.origem or "CLOUD_DB",
        "modelo": rem.modelo or "",
        "faccionista_nome": rem.faccionista_nome or "",
        "qtd": float(rem.qtd_pecas or 0),
        "vlr_peca": float(rem.vlr_mao_obra_peca or 0),
        "mp": float(rem.valor_nf_mp or 0),
        "valor_nf": float(rem.valor_nf_mp or 0),
        "custo_esperado": float(rem.custo_esperado_peca) if rem.custo_esperado_peca is not None else 0.0,
        "extras_cmv_peca": float(rem.extras_cmv_peca or 0),
        "preco_venda_peca": float(rem.preco_venda_peca) if rem.preco_venda_peca is not None else 0.0,
        "status_auditoria": rem.status_auditoria,
        "inf_cpl": rem.inf_cpl or "",
        "obs_romaneio": rem.observacoes_romaneio or "",
        "itens": itens_out,
        "itens_faltantes_romaneio": faltantes,
        "auditoria": aud,
    }


@router.post("/auditar")
def auditar_remessa_endpoint(
    req: AuditarFaccaoRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    """Executa auditoria completa cruzando os itens da NF-e 5901 com histórico, modelo, romaneio e CMV."""
    auditoria, historico_precos, remessa_duplicada, catalogo_defaults = _executar_auditoria_com_contexto(
        db, ctx.tenant_id, req
    )
    remessa_id = None
    if req.persistir and normalizar_numero_nf(req.numero_nf):
        rem_dict = _persistir_remessa_faccao_db(db, ctx.tenant_id, req, auditoria)
        remessa_id = rem_dict["id"]
    return {
        "ok": True,
        "auditoria": auditoria,
        "historico_precos": historico_precos,
        "remessa_duplicada": remessa_duplicada,
        "catalogo_defaults": catalogo_defaults,
        "remessa_id": remessa_id,
    }


@router.post("/remessas/salvar")
def salvar_remessa_faccao_endpoint(
    req: AuditarFaccaoRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Persiste a NF-e 5901, todos os seus itens e o resultado da auditoria no banco do tenant (Camada 1)."""
    auditoria, _, _, _ = _executar_auditoria_com_contexto(db, ctx.tenant_id, req)
    rem_dict = _persistir_remessa_faccao_db(db, ctx.tenant_id, req, auditoria)
    return {
        "ok": True,
        "remessa": rem_dict,
        "auditoria": auditoria,
    }


@router.get("/remessas/{numero_nf}")
def obter_remessa_faccao_endpoint(
    numero_nf: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    """Recupera a NF-e 5901 e seu Raio-X salvo na nuvem para reabertura em qualquer computador."""
    nf_norm = normalizar_numero_nf(numero_nf)
    if not nf_norm:
        raise HTTPException(status_code=400, detail="Número da NF inválido.")
    rem = (
        db.query(FaccaoRemessa)
        .filter(FaccaoRemessa.tenant_id == ctx.tenant_id, FaccaoRemessa.numero_nf == nf_norm)
        .first()
    )
    if not rem:
        raise HTTPException(status_code=404, detail=f"Remessa {nf_norm} ainda não salva na nuvem.")
    return {"ok": True, "remessa": _serializar_remessa_db(rem)}


@router.get("/modelos")
def listar_modelos_catalogo(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(FaccaoModeloCatalogo)
        .filter(FaccaoModeloCatalogo.tenant_id == ctx.tenant_id)
        .order_by(FaccaoModeloCatalogo.modelo_nome.asc())
        .all()
    )
    return {
        "ok": True,
        "modelos": [
            {
                "id": m.id,
                "modelo_chave": m.modelo_chave,
                "modelo_nome": m.modelo_nome,
                "referencia_acabado": m.referencia_acabado or "",
                "colecao": m.colecao or "",
                "extras_cmv_peca": float(m.extras_cmv_peca or 0),
                "cmv_planejado_peca": float(m.cmv_planejado_peca) if m.cmv_planejado_peca is not None else None,
                "preco_venda": float(m.preco_venda) if m.preco_venda is not None else None,
                "meta_markup": float(m.meta_markup or 3.5),
            }
            for m in rows
        ],
    }


@router.put("/modelos")
def upsert_modelo_catalogo(
    req: ModeloCatalogoUpsertRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    chave_mod = normalizar_texto_busca(req.modelo_nome)
    if not chave_mod:
        raise HTTPException(status_code=400, detail="Nome do modelo inválido.")
    row = (
        db.query(FaccaoModeloCatalogo)
        .filter(
            FaccaoModeloCatalogo.tenant_id == ctx.tenant_id,
            FaccaoModeloCatalogo.modelo_chave == chave_mod,
        )
        .first()
    )
    if not row:
        row = FaccaoModeloCatalogo(
            tenant_id=ctx.tenant_id,
            modelo_chave=chave_mod,
            modelo_nome=req.modelo_nome.strip()[:200],
        )
        db.add(row)
    else:
        row.modelo_nome = req.modelo_nome.strip()[:200]

    row.referencia_acabado = (req.referencia_acabado or "").strip()[:60] or None
    row.colecao = (req.colecao or "").strip()[:80] or None
    row.extras_cmv_peca = Decimal(str(round(float(req.extras_cmv_peca or 0), 2)))
    row.cmv_planejado_peca = (
        Decimal(str(round(float(req.cmv_planejado_peca), 2)))
        if req.cmv_planejado_peca is not None and req.cmv_planejado_peca > 0
        else None
    )
    row.preco_venda = (
        Decimal(str(round(float(req.preco_venda), 2)))
        if req.preco_venda is not None and req.preco_venda > 0
        else None
    )
    row.meta_markup = Decimal(str(round(float(req.meta_markup or 3.5), 2)))
    db.flush()
    payload = {
        "ok": True,
        "modelo": {
            "id": row.id,
            "modelo_chave": row.modelo_chave,
            "modelo_nome": row.modelo_nome,
            "referencia_acabado": row.referencia_acabado or "",
            "colecao": row.colecao or "",
            "extras_cmv_peca": float(row.extras_cmv_peca or 0),
            "cmv_planejado_peca": float(row.cmv_planejado_peca) if row.cmv_planejado_peca is not None else None,
            "preco_venda": float(row.preco_venda) if row.preco_venda is not None else None,
            "meta_markup": float(row.meta_markup or 3.5),
        },
    }
    db.commit()
    return payload


@router.get("/depara")
def listar_depara_insumos(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(FaccaoInsumoDePara)
        .filter(FaccaoInsumoDePara.tenant_id == ctx.tenant_id)
        .order_by(FaccaoInsumoDePara.codigo_microvix.asc())
        .all()
    )
    return {
        "ok": True,
        "deparas": [
            {
                "id": dp.id,
                "codigo_microvix": dp.codigo_microvix,
                "descricao_microvix": dp.descricao_microvix or "",
                "codigo_fornecedor": dp.codigo_fornecedor or "",
                "termo_busca_compra": dp.termo_busca_compra or "",
                "fator_conversao": float(dp.fator_conversao or 1.0),
                "observacao": dp.observacao or "",
            }
            for dp in rows
        ],
    }


@router.put("/depara")
def upsert_depara_insumo(
    req: InsumoDeParaUpsertRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cod_mv = normalizar_codigo_produto(req.codigo_microvix) or req.codigo_microvix.strip().upper()
    if not cod_mv:
        raise HTTPException(status_code=400, detail="Código Microvix obrigatório.")
    row = (
        db.query(FaccaoInsumoDePara)
        .filter(
            FaccaoInsumoDePara.tenant_id == ctx.tenant_id,
            FaccaoInsumoDePara.codigo_microvix == cod_mv,
        )
        .first()
    )
    if not row:
        row = FaccaoInsumoDePara(tenant_id=ctx.tenant_id, codigo_microvix=cod_mv)
        db.add(row)
    row.descricao_microvix = (req.descricao_microvix or "").strip()[:200] or None
    row.codigo_fornecedor = (req.codigo_fornecedor or "").strip()[:80] or None
    row.termo_busca_compra = (req.termo_busca_compra or "").strip()[:160] or None
    row.fator_conversao = Decimal(str(round(float(req.fator_conversao or 1.0), 4)))
    row.observacao = (req.observacao or "").strip()[:240] or None
    db.flush()
    payload = {
        "ok": True,
        "depara": {
            "id": row.id,
            "codigo_microvix": row.codigo_microvix,
            "descricao_microvix": row.descricao_microvix or "",
            "codigo_fornecedor": row.codigo_fornecedor or "",
            "termo_busca_compra": row.termo_busca_compra or "",
            "fator_conversao": float(row.fator_conversao or 1.0),
            "observacao": row.observacao or "",
        },
    }
    db.commit()
    return payload


@router.delete("/depara/{depara_id}")
def excluir_depara_insumo(
    depara_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(FaccaoInsumoDePara)
        .filter(FaccaoInsumoDePara.tenant_id == ctx.tenant_id, FaccaoInsumoDePara.id == depara_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Mapeamento De/Para não encontrado.")
    db.delete(row)
    db.commit()
    return {"ok": True}


@router.get("/bi-producao")
def bi_producao_consolidado(
    data_ini: Optional[str] = Query(default=None),
    data_fim: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    """
    Painel BI Produção & CMV (Camadas 1–4):
      - Macro: Compras (12101/12102) × Remessas 5901 × Mão de Obra Facção (12111) + Índice de Divergência
      - Modelos (Produto Acabado): CMV Real + Extras, Preço de Venda, Markup Real & Margem Bruta
      - Top Insumos 5901 + Cruzamento De/Para Curva A contra NFs de compra
    """
    dt_ini_obj = _parse_data_iso_opt(data_ini) or (date.today().replace(day=1))
    dt_fim_obj = _parse_data_iso_opt(data_fim) or date.today()
    dt_ini_str = dt_ini_obj.isoformat()
    dt_fim_str = dt_fim_obj.isoformat()

    # 1. Títulos do período (Compras de Tecidos/Aviamentos + Facção Mão de Obra)
    tit_rows = (
        db.query(Titulo, PlanoConta, CentroCusto)
        .outerjoin(PlanoConta, Titulo.plano_conta_id == PlanoConta.id)
        .outerjoin(CentroCusto, Titulo.centro_custo_id == CentroCusto.id)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.status != "CANCELADO",
        )
        .all()
    )

    compras_tecidos = 0.0
    compras_aviamentos = 0.0
    total_mao_obra_faccao = 0.0
    mo_por_modelo: dict[str, dict[str, Any]] = {}

    for t, pc, cc in tit_rows:
        dt_ref = t.dt_vencimento or t.dt_emissao
        if dt_ref and (dt_ref < dt_ini_obj or dt_ref > dt_fim_obj):
            continue

        pc_cod = str(getattr(pc, "codigo", "") or "").strip()
        pc_nome = str(getattr(pc, "nome", "") or "").lower()
        cc_cod = str(getattr(cc, "codigo", "") or "").strip()
        cc_nome = str(getattr(cc, "nome", "") or "").lower()
        cod_op = re.sub(r"\D", "", str(t.cod_operacao or ""))
        txt_extra = f"{t.observacao or ''} {t.descricao or ''}".lower()

        val_titulo = float(t.valor_bruto or t.valor_liquido or 0)
        eh_tecido = (
            pc_cod in {"12101", "12104"}
            or cc_cod in {"12101", "12104"}
            or "tecidos" in pc_nome
            or "tecidos" in cc_nome
            or "12101 -" in txt_extra
        )
        eh_aviamento = (
            pc_cod in {"12102", "12103", "12105"}
            or cc_cod in {"12102", "12103", "12105"}
            or "aviamentos" in pc_nome
            or "aviamentos" in cc_nome
            or "12102 -" in txt_extra
        )
        tag = _extrair_tag_faccao_texto(t.observacao or "") or _extrair_tag_faccao_texto(t.descricao or "")
        eh_faccao = bool(
            tag
            or t.tipo_documento == "FACCAO_ROMANEIO"
            or cod_op.startswith(("1124", "2124"))
            or pc_cod in {"12106", "12107", "12108", "12109", "12110", "12111", "12112", "12113"}
            or cc_cod in {"12106", "12107", "12108", "12109", "12110", "12111", "12112", "12113"}
            or any(k in pc_nome or k in cc_nome for k in ("faccionista", "facção", "faccao", "lavanderia", "estamparia", "bordado"))
        )

        if eh_tecido:
            compras_tecidos += val_titulo
        elif eh_aviamento:
            compras_aviamentos += val_titulo

        if eh_faccao:
            total_mao_obra_faccao += val_titulo
            mod_nome = (tag.get("modelo") if tag else "") or ""
            if mod_nome:
                k_m = normalizar_texto_busca(mod_nome)
                bucket = mo_por_modelo.setdefault(
                    k_m, {"modelo": mod_nome, "lotes_tit": 0, "pecas_tit": 0.0, "mo_tit": 0.0, "mp_tag": 0.0}
                )
                bucket["lotes_tit"] += 1
                bucket["pecas_tit"] += float(tag.get("qtd") or 0) if tag else 0.0
                bucket["mo_tit"] += val_titulo
                bucket["mp_tag"] += float(tag.get("mp") or 0) if tag else 0.0

    # 2. Remessas 5901 persistidas no banco
    remessas_all = (
        db.query(FaccaoRemessa)
        .filter(FaccaoRemessa.tenant_id == ctx.tenant_id)
        .order_by(desc(FaccaoRemessa.data_emissao), desc(FaccaoRemessa.criado_em))
        .all()
    )
    remessas_periodo: list[FaccaoRemessa] = []
    for r in remessas_all:
        dt_r = (r.data_emissao or "")[:10] or (r.criado_em.date().isoformat() if r.criado_em else "")
        if dt_r and (dt_r < dt_ini_str or dt_r > dt_fim_str):
            continue
        remessas_periodo.append(r)

    total_mp_remessas = sum(float(r.valor_nf_mp or 0) for r in remessas_periodo)
    qtd_conf = sum(1 for r in remessas_periodo if r.status_auditoria == "CONFORME")
    qtd_aten = sum(1 for r in remessas_periodo if r.status_auditoria == "ATENCAO")
    qtd_div = sum(1 for r in remessas_periodo if r.status_auditoria == "DIVERGENTE")
    qtd_aud = len(remessas_periodo)

    total_compras_insumos = round(compras_tecidos + compras_aviamentos, 2)
    saldo_capital_insumos = round(total_compras_insumos - total_mp_remessas, 2)
    base_cmv_macro = total_mp_remessas + total_mao_obra_faccao
    pct_mp_cmv = round((total_mp_remessas / base_cmv_macro) * 100.0, 1) if base_cmv_macro > 0 else 0.0
    pct_mo_cmv = round((total_mao_obra_faccao / base_cmv_macro) * 100.0, 1) if base_cmv_macro > 0 else 0.0

    # 3. Catálogo de Modelos (Produto Acabado)
    cat_rows = (
        db.query(FaccaoModeloCatalogo)
        .filter(FaccaoModeloCatalogo.tenant_id == ctx.tenant_id)
        .all()
    )
    cat_map = {m.modelo_chave: m for m in cat_rows}

    modelos_agg: dict[str, dict[str, Any]] = {}
    for r in remessas_periodo:
        if not (r.modelo or "").strip():
            continue
        k_m = normalizar_texto_busca(r.modelo)
        b = modelos_agg.setdefault(
            k_m,
            {
                "modelo_chave": k_m,
                "modelo": r.modelo.strip(),
                "lotes": 0,
                "pecas": 0.0,
                "total_mp": 0.0,
                "total_mo": 0.0,
                "divergentes": 0,
                "extras_rem": 0.0,
                "pv_rem": None,
            },
        )
        b["lotes"] += 1
        q_r = float(r.qtd_pecas or 0)
        b["pecas"] += q_r
        b["total_mp"] += float(r.valor_nf_mp or 0)
        b["total_mo"] += q_r * float(r.vlr_mao_obra_peca or 0)
        if r.status_auditoria == "DIVERGENTE":
            b["divergentes"] += 1
        if float(r.extras_cmv_peca or 0) > 0:
            b["extras_rem"] = float(r.extras_cmv_peca)
        if r.preco_venda_peca is not None and float(r.preco_venda_peca) > 0:
            b["pv_rem"] = float(r.preco_venda_peca)

    # Complementa modelos que só vieram por Título [FACCAO|...] sem FaccaoRemessa salva
    for k_m, mt in mo_por_modelo.items():
        if k_m not in modelos_agg:
            modelos_agg[k_m] = {
                "modelo_chave": k_m,
                "modelo": mt["modelo"],
                "lotes": mt["lotes_tit"],
                "pecas": mt["pecas_tit"],
                "total_mp": mt["mp_tag"],
                "total_mo": mt["mo_tit"],
                "divergentes": 0,
                "extras_rem": 0.0,
                "pv_rem": None,
            }

    modelos_out: list[dict[str, Any]] = []
    for k_m, b in modelos_agg.items():
        cat = cat_map.get(k_m)
        pecas = b["pecas"]
        mp_peca = round(b["total_mp"] / pecas, 2) if pecas > 0 else 0.0
        mo_peca = round(b["total_mo"] / pecas, 2) if pecas > 0 else 0.0
        extras_p = float(cat.extras_cmv_peca or 0) if cat and float(cat.extras_cmv_peca or 0) > 0 else b["extras_rem"]
        cmv_real = round(mp_peca + mo_peca + extras_p, 2)
        pv = (
            float(cat.preco_venda)
            if cat and cat.preco_venda is not None and float(cat.preco_venda) > 0
            else b["pv_rem"]
        )
        cmv_plan = (
            float(cat.cmv_planejado_peca)
            if cat and cat.cmv_planejado_peca is not None and float(cat.cmv_planejado_peca) > 0
            else None
        )
        meta_mkp = float(cat.meta_markup or 3.5) if cat else 3.5
        desvio_plan = round(cmv_real - cmv_plan, 2) if cmv_plan is not None else None
        mkp_real = round(pv / cmv_real, 2) if (pv and cmv_real > 0) else None
        margem_pct = round(((pv - cmv_real) / pv) * 100.0, 1) if (pv and pv > 0) else None
        lucro_lote = round((pv - cmv_real) * pecas, 2) if (pv and pecas > 0) else None

        if mkp_real is not None:
            status_margem = "SAUDAVEL" if mkp_real >= meta_mkp else ("ATENCAO" if mkp_real >= (meta_mkp * 0.85) else "CRITICO")
        else:
            status_margem = "SEM_PV"

        modelos_out.append({
            "modelo_chave": k_m,
            "modelo": cat.modelo_nome if cat else b["modelo"],
            "referencia_acabado": (cat.referencia_acabado or "") if cat else "",
            "colecao": (cat.colecao or "") if cat else "",
            "lotes": b["lotes"],
            "pecas": round(pecas, 2),
            "mp_media_peca": mp_peca,
            "mo_media_peca": mo_peca,
            "extras_cmv_peca": round(extras_p, 2),
            "cmv_real_peca": cmv_real,
            "cmv_planejado_peca": round(cmv_plan, 2) if cmv_plan is not None else None,
            "desvio_cmv_peca": desvio_plan,
            "preco_venda": round(pv, 2) if pv is not None else None,
            "meta_markup": round(meta_mkp, 2),
            "markup_real": mkp_real,
            "margem_bruta_pct": margem_pct,
            "lucro_bruto_lote": lucro_lote,
            "divergentes": b["divergentes"],
            "status_margem": status_margem,
        })
    modelos_out.sort(key=lambda x: (-(x["pecas"] * x["cmv_real_peca"]), x["modelo"]))

    # 4. Top Insumos da Produção (Camada 1 + Camada 4 De/Para)
    rem_ids = [r.id for r in remessas_periodo]
    depara_rows = (
        db.query(FaccaoInsumoDePara)
        .filter(FaccaoInsumoDePara.tenant_id == ctx.tenant_id)
        .all()
    )
    depara_map = {
        (normalizar_codigo_produto(dp.codigo_microvix) or dp.codigo_microvix.strip().upper()): dp
        for dp in depara_rows
    }
    tit_itens_cache = (
        db.query(TituloItem)
        .filter(TituloItem.tenant_id == ctx.tenant_id, TituloItem.valor_unitario > Decimal("0"))
        .order_by(desc(TituloItem.dt_emissao), desc(TituloItem.criado_em))
        .limit(1500)
        .all()
    )

    insumos_agg: dict[str, dict[str, Any]] = {}
    if rem_ids:
        rem_itens = (
            db.query(FaccaoRemessaItem)
            .filter(
                FaccaoRemessaItem.tenant_id == ctx.tenant_id,
                FaccaoRemessaItem.remessa_id.in_(rem_ids),
            )
            .all()
        )
        for it in rem_itens:
            cod = (it.codigo_produto or "").strip().upper()
            cod_k = normalizar_codigo_produto(cod) or cod or it.descricao[:40]
            b = insumos_agg.setdefault(
                cod_k,
                {
                    "codigo_produto": cod or cod_k,
                    "descricao": it.descricao or "",
                    "unidade": it.unidade or "UN",
                    "categoria": it.categoria or "OUTRO",
                    "remessas_ids": set(),
                    "qtd_total": 0.0,
                    "valor_total": 0.0,
                    "precos": [],
                },
            )
            b["remessas_ids"].add(it.remessa_id)
            b["qtd_total"] += float(it.quantidade or 0)
            b["valor_total"] += float(it.valor_total or 0)
            if float(it.valor_unitario or 0) > 0:
                b["precos"].append(float(it.valor_unitario))

    top_insumos: list[dict[str, Any]] = []
    for cod_k, b in insumos_agg.items():
        precos = b["precos"]
        p_med = (b["valor_total"] / b["qtd_total"]) if b["qtd_total"] > 0 else (sum(precos) / len(precos) if precos else 0.0)
        p_min = min(precos) if precos else 0.0
        p_max = max(precos) if precos else 0.0
        var_pct = round(((p_max - p_min) / p_min) * 100.0, 1) if p_min > 0 else 0.0

        dp = depara_map.get(cod_k) or depara_map.get(b["codigo_produto"].upper())
        preco_compra_dp = None
        desvio_compra_pct = None
        dp_info = None
        if dp:
            dp_info = {
                "id": dp.id,
                "codigo_fornecedor": dp.codigo_fornecedor or "",
                "termo_busca_compra": dp.termo_busca_compra or "",
                "fator_conversao": float(dp.fator_conversao or 1.0),
            }
            res_dp = _calcular_preco_compra_depara(db, ctx.tenant_id, dp, tit_itens_cache)
            if res_dp and res_dp.get("ultimo_preco"):
                preco_compra_dp = float(res_dp["ultimo_preco"])
                if preco_compra_dp > 0 and p_med > 0:
                    desvio_compra_pct = round(((p_med - preco_compra_dp) / preco_compra_dp) * 100.0, 1)

        top_insumos.append({
            "codigo_produto": b["codigo_produto"],
            "descricao": b["descricao"],
            "unidade": b["unidade"],
            "categoria": b["categoria"],
            "remessas": len(b["remessas_ids"]),
            "qtd_total": round(b["qtd_total"], 2),
            "valor_total": round(b["valor_total"], 2),
            "preco_medio": round(p_med, 4),
            "preco_min": round(p_min, 4),
            "preco_max": round(p_max, 4),
            "variacao_pct": var_pct,
            "depara": dp_info,
            "preco_compra_depara": preco_compra_dp,
            "desvio_vs_compra_pct": desvio_compra_pct,
        })

    top_insumos.sort(key=lambda x: -x["valor_total"])

    # 5. Indicadores por Oficina / Faccionista (cruzando Remessas 5901 + Títulos 121P)
    oficinas_map: dict[str, dict[str, Any]] = {}
    for r in remessas_periodo:
        nome_of = (r.faccionista_nome or "Oficina não informada").strip()
        chave_of = normalizar_texto_busca(nome_of) or "sem_oficina"
        ob = oficinas_map.setdefault(
            chave_of,
            {
                "oficina": nome_of,
                "remessas": 0,
                "divergentes": 0,
                "atencao": 0,
                "pecas": 0.0,
                "total_mp": 0.0,
                "total_mo": 0.0,
                "desvio_acumulado": 0.0,
            },
        )
        ob["remessas"] += 1
        if r.status_auditoria == "DIVERGENTE":
            ob["divergentes"] += 1
        elif r.status_auditoria == "ATENCAO":
            ob["atencao"] += 1
        qtd_r = float(r.qtd_pecas or 0)
        ob["pecas"] += qtd_r
        ob["total_mp"] += float(r.valor_nf_mp or 0)
        ob["total_mo"] += float(r.vlr_mao_obra_peca or 0) * qtd_r
        delta_lote_val = None
        if r.auditoria_resumo_json:
            try:
                aud_r = json.loads(r.auditoria_resumo_json)
                if isinstance(aud_r, dict) and aud_r.get("delta_lote") is not None:
                    delta_lote_val = float(aud_r.get("delta_lote") or 0)
            except Exception:
                delta_lote_val = None
        if delta_lote_val is None and r.custo_esperado_peca is not None and qtd_r > 0:
            custo_real_lote = float(r.valor_nf_mp or 0) + float(r.vlr_mao_obra_peca or 0) * qtd_r + float(r.extras_cmv_peca or 0) * qtd_r
            delta_lote_val = custo_real_lote - float(r.custo_esperado_peca or 0) * qtd_r
        if delta_lote_val is not None:
            ob["desvio_acumulado"] += abs(delta_lote_val)

    oficinas_out = []
    for ob in oficinas_map.values():
        p_tot = ob["pecas"]
        rem_tot = ob["remessas"]
        mo_pc = round(ob["total_mo"] / p_tot, 2) if p_tot > 0 else 0.0
        mp_pc = round(ob["total_mp"] / p_tot, 2) if p_tot > 0 else 0.0
        oficinas_out.append({
            "oficina": ob["oficina"],
            "remessas": rem_tot,
            "divergentes": ob["divergentes"],
            "atencao": ob["atencao"],
            "taxa_divergencia_pct": round((ob["divergentes"] / rem_tot) * 100.0, 1) if rem_tot > 0 else 0.0,
            "pecas": round(p_tot, 1),
            "total_mp": round(ob["total_mp"], 2),
            "total_mo": round(ob["total_mo"], 2),
            "mp_peca": mp_pc,
            "mo_peca": mo_pc,
            "cmv_peca": round(mp_pc + mo_pc, 2),
            "desvio_acumulado": round(ob["desvio_acumulado"], 2),
        })
    oficinas_out.sort(key=lambda x: (-x["divergentes"], -(x["total_mp"] + x["total_mo"])))

    return {
        "ok": True,
        "periodo": {"data_ini": dt_ini_str, "data_fim": dt_fim_str},
        "macro": {
            "compras_tecidos": round(compras_tecidos, 2),
            "compras_aviamentos": round(compras_aviamentos, 2),
            "total_compras_insumos": total_compras_insumos,
            "total_mp_remessas_5901": round(total_mp_remessas, 2),
            "saldo_capital_insumos": saldo_capital_insumos,
            "total_mao_obra_faccao": round(total_mao_obra_faccao, 2),
            "pct_mp_cmv": pct_mp_cmv,
            "pct_mo_cmv": pct_mo_cmv,
            "qtd_remessas_auditadas": qtd_aud,
            "qtd_conformes": qtd_conf,
            "qtd_atencao": qtd_aten,
            "qtd_divergentes": qtd_div,
            "taxa_divergencia_pct": round((qtd_div / qtd_aud) * 100.0, 1) if qtd_aud > 0 else 0.0,
        },
        "modelos": modelos_out,
        "oficinas": oficinas_out,
        "top_insumos": top_insumos[:15],
        "deparas": [
            {
                "id": dp.id,
                "codigo_microvix": dp.codigo_microvix,
                "descricao_microvix": dp.descricao_microvix or "",
                "codigo_fornecedor": dp.codigo_fornecedor or "",
                "termo_busca_compra": dp.termo_busca_compra or "",
                "fator_conversao": float(dp.fator_conversao or 1.0),
            }
            for dp in depara_rows
        ],
    }
