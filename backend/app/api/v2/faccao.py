from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from ...core import gnre_engine
from ...core.auth_v2 import TenantContext, require_v2_roles
from ...core.faccao_auditoria import (
    auditar_remessa_faccao,
    normalizar_codigo_produto,
    normalizar_numero_nf,
    parse_danfe_pdf_remessa,
    parse_xml_nfe_remessa,
)
from ...core.sefaz_dfe import (
    consultar_nfe_por_chave,
    descriptografar_bytes,
    descriptografar_texto,
)
from ...db.models import (
    CertificadoDigital,
    GnreMicrovixConfig,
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
    observacoes_romaneio: str = ""
    titulo_id_atual: Optional[str] = None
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


def _buscar_historico_precos_tenant(
    db: Session,
    tenant_id: str,
    codigos: list[str],
) -> dict[str, dict[str, Any]]:
    """Agrega histórico de preços unitários já lançados no JR FinCloud para os códigos da NF 5901."""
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

    rows = (
        db.query(TituloItem)
        .filter(
            TituloItem.tenant_id == tenant_id,
            TituloItem.valor_unitario > Decimal("0"),
            TituloItem.codigo_produto.isnot(None),
        )
        .order_by(desc(TituloItem.dt_emissao), desc(TituloItem.criado_em))
        .limit(1500)
        .all()
    )

    grupos: dict[str, list[TituloItem]] = {}
    for r in rows:
        cod_r = str(r.codigo_produto or "").strip().upper()
        cod_r_norm = normalizar_codigo_produto(cod_r)
        if cod_r in candidatos or cod_r_norm in candidatos:
            chave_g = cod_r_norm or cod_r
            grupos.setdefault(chave_g, []).append(r)

    resultado: dict[str, dict[str, Any]] = {}
    for chave_g, lista in grupos.items():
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
        }
        resultado[chave_g] = resumo
        for alias in mapa_norm_para_chaves.get(chave_g, set()):
            resultado[alias] = resumo

    return resultado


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
    historico_precos = _buscar_historico_precos_tenant(db, ctx.tenant_id, codigos)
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
    historico_precos = _buscar_historico_precos_tenant(db, ctx.tenant_id, codigos)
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


@router.post("/auditar")
def auditar_remessa_endpoint(
    req: AuditarFaccaoRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    """Executa auditoria completa cruzando os itens da NF-e 5901 com grade, MO, esperado e histórico."""
    itens_dict = [it.model_dump() for it in req.itens]
    codigos = [it.get("codigo_produto", "") for it in itens_dict]
    historico_precos = _buscar_historico_precos_tenant(db, ctx.tenant_id, codigos)
    remessa_duplicada = _verificar_remessa_duplicada(
        db,
        ctx.tenant_id,
        req.numero_nf,
        titulo_id_atual=req.titulo_id_atual,
    )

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
        remessa_duplicada=remessa_duplicada,
        observacoes_romaneio=req.observacoes_romaneio,
        itens_faltantes_romaneio=[f.model_dump() for f in req.itens_faltantes_romaneio],
    )
    return {
        "ok": True,
        "auditoria": auditoria,
        "historico_precos": historico_precos,
        "remessa_duplicada": remessa_duplicada,
    }
