from __future__ import annotations

import base64
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import io
import os
import re
import time
from typing import Any, Callable, List, Optional
import zipfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...core import gnre_engine
from ...core.auth_v2 import TenantContext, require_v2_roles
from ...core.jobs_engine import (
    atualizar_progresso_job,
    criar_job,
    disparar_job_background,
    finalizar_job_sucesso,
)
from ...core.sefaz_dfe import criptografar_texto, descriptografar_bytes, descriptografar_texto
from ...db.models import CertificadoDigital, Empresa, GnreGuia, GnreMicrovixConfig, PlanoConta, SefazDocumentoDFe, Titulo, Usuario
from ...db.session import get_db, set_rls_context
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/gnre", tags=["GNRE / DUA-ES / DARE-SP"])


class EmitirGuiasRequest(BaseModel):
    guia_ids: list[str] = Field(default_factory=list)
    ambiente: str = Field(default="PRODUCAO", pattern="^(PRODUCAO|HOMOLOGACAO)$")
    dt_vencimento: Optional[str] = Field(default=None, max_length=20)
    dt_pagamento: Optional[str] = Field(default=None, max_length=20)
    lancar_automatico: bool = True


class ConsultarProcessandoRequest(BaseModel):
    guia_ids: list[str] = Field(default_factory=list)
    lancar_automatico: bool = True


class LoteSpXmlRequest(BaseModel):
    guia_ids: list[str] = Field(default_factory=list)
    dt_vencimento: Optional[str] = Field(default=None, max_length=20)
    dt_pagamento: Optional[str] = Field(default=None, max_length=20)


class PacoteGuiasRequest(BaseModel):
    guia_ids: list[str] = Field(default_factory=list)
    formato: str = Field(default="zip", pattern="^(zip|html|xlsx)$")
    titulo_lote: Optional[str] = Field(default=None, max_length=180)


class LancarGuiaRequest(BaseModel):
    dt_vencimento: Optional[str] = Field(default=None, max_length=20)
    codigo_barras: Optional[str] = Field(default=None, max_length=100)
    observacao: Optional[str] = Field(default=None, max_length=500)


class MicrovixConfigRequest(BaseModel):
    microvix_user: str = Field(default="linx_b2c", max_length=120)
    microvix_password: Optional[str] = Field(default=None, max_length=300)
    microvix_chave: str = Field(default="", max_length=160)
    microvix_cnpj: str = Field(default="", max_length=20)


class SincronizarMicrovixRequest(BaseModel):
    data_inicial: Optional[str] = Field(default=None, max_length=20)
    data_fim: Optional[str] = Field(default=None, max_length=20)
    dt_vencimento: Optional[str] = Field(default=None, max_length=20)
    nfs_permitidas: list[str] = Field(default_factory=list)
    ignorar_ja_no_cp: bool = True


class ReabrirGuiasRequest(BaseModel):
    guia_ids: list[str] = Field(default_factory=list)
    dt_vencimento: Optional[str] = Field(default=None, max_length=20)
    dt_pagamento: Optional[str] = Field(default=None, max_length=20)


class ExcluirLoteGuiasRequest(BaseModel):
    guia_ids: list[str] = Field(default_factory=list)


def _limpar_digitos(valor: Optional[str]) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _normalizar_num_nf(valor: Optional[str]) -> str:
    dig = _limpar_digitos(valor)
    return str(int(dig)) if dig else str(valor or "").strip()


def _parse_data_iso(valor: Optional[str], fallback: Optional[date] = None) -> date:
    raw = str(valor or "").strip()[:10]
    if raw:
        try:
            return date.fromisoformat(raw)
        except ValueError:
            pass
    return fallback or date.today()


def _guia_para_dict(g: GnreGuia) -> dict[str, Any]:
    return {
        "id": g.id,
        "chave_nfe": g.chave_nfe,
        "numero_nf": g.numero_nf,
        "serie_nf": g.serie_nf,
        "data_emissao_nf": g.data_emissao_nf,
        "uf_favorecida": g.uf_favorecida,
        "tipo_guia": g.tipo_guia,
        "codigo_receita": g.codigo_receita,
        "emit_cnpj": g.emit_cnpj,
        "emit_razao": g.emit_razao,
        "dest_nome": g.dest_nome,
        "dest_doc": g.dest_doc,
        "dest_municipio": g.dest_municipio,
        "dest_ibge": g.dest_ibge,
        "valor_difal": float(g.valor_difal or 0),
        "valor_fcp": float(g.valor_fcp or 0),
        "valor_total": float(g.valor_total or 0),
        "dt_vencimento": g.dt_vencimento,
        "dt_pagamento": g.dt_pagamento,
        "status": g.status,
        "ambiente": g.ambiente,
        "recibo_lote": g.recibo_lote,
        "numero_controle": g.numero_controle,
        "codigo_barras": g.codigo_barras,
        "linha_digitavel": g.linha_digitavel,
        "mensagem_sefaz": g.mensagem_sefaz,
        "tem_documento": bool(g.pdf_b64 or g.html_espelho or g.codigo_barras),
        "tem_pdf": bool(g.pdf_b64),
        "tem_xml_nfe": bool(g.xml_nfe),
        "titulo_id": g.titulo_id,
        "criado_em": g.criado_em.isoformat() if g.criado_em else None,
    }


def _guia_para_engine_dict(
    g: GnreGuia,
    dt_venc_override: Optional[str] = None,
    dt_pgto_override: Optional[str] = None,
) -> dict[str, Any]:
    hoje = date.today().isoformat()
    dt_venc = (dt_venc_override or g.dt_vencimento or hoje)[:10]
    dt_pgto = (dt_pgto_override or g.dt_pagamento or dt_venc)[:10]
    return {
        "chave_nfe": g.chave_nfe,
        "numero_nf": g.numero_nf,
        "serie_nf": g.serie_nf,
        "data_emissao_nf": g.data_emissao_nf or hoje,
        "uf_favorecida": g.uf_favorecida,
        "tipo_guia": g.tipo_guia,
        "codigo_receita": g.codigo_receita,
        "emit_cnpj": g.emit_cnpj or "",
        "emit_razao": g.emit_razao or "",
        "emit_endereco": g.emit_endereco or "",
        "emit_municipio": g.emit_municipio or "",
        "emit_uf": g.emit_uf or "BA",
        "emit_cep": g.emit_cep or "",
        "dest_nome": g.dest_nome or "",
        "dest_doc": g.dest_doc or "",
        "dest_tipo_doc": g.dest_tipo_doc or "CPF",
        "dest_municipio": g.dest_municipio or "",
        "dest_ibge": g.dest_ibge or "",
        "valor_difal": g.valor_difal or Decimal("0.00"),
        "valor_fcp": g.valor_fcp or Decimal("0.00"),
        "valor_total": g.valor_total or Decimal("0.00"),
        "dt_vencimento": dt_venc,
        "dt_pagamento": dt_pgto,
        "numero_controle": g.numero_controle or "",
        "recibo_lote": g.recibo_lote or "",
        "codigo_barras": g.codigo_barras or "",
        "linha_digitavel": g.linha_digitavel or "",
    }


def _obter_certificado_a1(db: Session, tenant_id: str) -> tuple[bytes, str, CertificadoDigital]:
    cert = (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == tenant_id, CertificadoDigital.ativo.is_(True))
        .order_by(desc(CertificadoDigital.criado_em))
        .first()
    )
    if not cert:
        raise HTTPException(
            status_code=400,
            detail="Nenhum Certificado Digital A1 ativo encontrado neste workspace. Cadastre em SEFAZ Direto (A1).",
        )
    try:
        pfx_bytes = descriptografar_bytes(cert.pfx_criptografado)
        senha = descriptografar_texto(cert.senha_criptografada)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Falha ao descriptografar Certificado A1: {exc}")
    return pfx_bytes, senha, cert


def _obter_dados_empresa(db: Session, tenant_id: str, emit_cnpj: Optional[str] = None) -> dict[str, Any]:
    alvo = _limpar_digitos(emit_cnpj)
    empresas = (
        db.query(Empresa)
        .filter(Empresa.tenant_id == tenant_id, Empresa.ativo.is_(True))
        .order_by(Empresa.criado_em.asc())
        .all()
    )
    escolhida: Optional[Empresa] = None
    if alvo:
        for e in empresas:
            if _limpar_digitos(e.cnpj) == alvo:
                escolhida = e
                break
    if not escolhida and empresas:
        escolhida = empresas[0]
    if not escolhida:
        return {"cnpj": alvo, "uf": "BA"}
    return {
        "id": escolhida.id,
        "cnpj": _limpar_digitos(escolhida.cnpj) or alvo,
        "razao_social": escolhida.razao_social,
        "uf": (escolhida.uf or "BA").upper(),
    }


def _resolver_empresa_titulo(db: Session, tenant_id: str, emit_cnpj: Optional[str] = None) -> Empresa:
    alvo = _limpar_digitos(emit_cnpj)
    empresas = (
        db.query(Empresa)
        .filter(Empresa.tenant_id == tenant_id, Empresa.ativo.is_(True))
        .order_by(Empresa.criado_em.asc())
        .all()
    )
    if alvo:
        for e in empresas:
            if _limpar_digitos(e.cnpj) == alvo:
                return e
    if empresas:
        return empresas[0]
    raise HTTPException(status_code=400, detail="Nenhuma empresa ativa cadastrada neste workspace.")


def _resolver_plano_conta_gnre(db: Session, tenant_id: str) -> Optional[str]:
    pc = (
        db.query(PlanoConta)
        .filter(PlanoConta.tenant_id == tenant_id, PlanoConta.codigo == "22309")
        .first()
    )
    if pc:
        return pc.id
    pc_alt = (
        db.query(PlanoConta)
        .filter(
            PlanoConta.tenant_id == tenant_id,
            (PlanoConta.nome.ilike("%GNRE%") | PlanoConta.nome.ilike("%DIFAL%")),
        )
        .first()
    )
    return pc_alt.id if pc_alt else None


def _lancar_guia_como_titulo(
    db: Session,
    tenant_id: str,
    usuario: Any,
    guia: GnreGuia,
    ip: str = "",
    observacao_extra: Optional[str] = None,
) -> Titulo:
    cod_barras = _limpar_digitos(guia.linha_digitavel or guia.codigo_barras)[:80] or None
    pc_id = _resolver_plano_conta_gnre(db, tenant_id)
    if guia.titulo_id:
        existente = (
            db.query(Titulo)
            .filter(Titulo.id == guia.titulo_id, Titulo.tenant_id == tenant_id)
            .first()
        )
        if existente:
            if not existente.conciliado and existente.status == "PENDENTE":
                if cod_barras and cod_barras != (existente.cod_barras or ""):
                    existente.cod_barras = cod_barras
                if guia.dt_vencimento:
                    existente.dt_vencimento = _parse_data_iso(guia.dt_vencimento, fallback=existente.dt_vencimento)
                if not existente.plano_conta_id and pc_id:
                    existente.plano_conta_id = pc_id
            guia.status = "LANCADO"
            return existente

    valor_dec = to_dec(guia.valor_total)
    if valor_dec <= 0:
        raise HTTPException(status_code=400, detail=f"Guia NF {guia.numero_nf} possui valor zerado.")

    emp = _resolver_empresa_titulo(db, tenant_id, guia.emit_cnpj)
    dt_emi = _parse_data_iso(guia.data_emissao_nf)
    dt_venc = _parse_data_iso(guia.dt_vencimento, fallback=date.today())

    num_doc = f"{guia.tipo_guia}-{guia.uf_favorecida}-NF{guia.numero_nf}"[:60]
    favorecido = f"SEFAZ-{guia.uf_favorecida} ({guia.tipo_guia})"[:200]

    obs_parts = [
        f"Chave NF-e: {guia.chave_nfe}",
        f"Receita: {guia.codigo_receita}",
    ]
    if guia.numero_controle:
        obs_parts.append(f"Controle/DUA: {guia.numero_controle}")
    if guia.recibo_lote:
        obs_parts.append(f"Recibo Lote: {guia.recibo_lote}")
    if observacao_extra:
        obs_parts.append(observacao_extra.strip())

    titulo = Titulo(
        tenant_id=tenant_id,
        empresa_id=emp.id,
        plano_conta_id=pc_id,
        tipo_movimento="PAGAR",
        tipo_documento=guia.tipo_guia[:30],
        numero_documento=num_doc,
        favorecido_nome=favorecido,
        dt_emissao=dt_emi,
        dt_vencimento=dt_venc,
        valor_bruto=valor_dec,
        valor_liquido=valor_dec,
        status="PENDENTE",
        forma_pgto="GUIA",
        cod_barras=cod_barras,
        descricao=(
            f"[{guia.tipo_guia} {guia.uf_favorecida}] DIFAL/FCP NF-e {guia.numero_nf}"
            f" • Dest: {guia.dest_nome or '-'}"
        )[:500],
        observacao=" | ".join(obs_parts),
        solicitante="Módulo GNRE/DIFAL",
    )
    db.add(titulo)
    db.flush()

    guia.titulo_id = titulo.id
    guia.status = "LANCADO"

    registrar_audit_v2(
        db,
        tenant_id,
        usuario,
        "LANCAR_GNRE_TITULO",
        "titulos",
        titulo.id,
        dados_depois={
            "guia_id": guia.id,
            "uf": guia.uf_favorecida,
            "tipo_guia": guia.tipo_guia,
            "valor": float(valor_dec),
            "cod_barras": cod_barras,
        },
        ip=ip,
    )
    return titulo


def _estornar_titulo_gnre_aberto(
    db: Session,
    tenant_id: str,
    usuario: Any,
    guia: GnreGuia,
    ip: str = "",
) -> bool:
    """
    Remove o título vinculado no Contas a Pagar caso ainda esteja em aberto (não pago/conciliado).
    Retorna True se havia título e foi estornado, False se não havia vínculo.
    """
    if not guia.titulo_id:
        return False
    titulo = (
        db.query(Titulo)
        .filter(Titulo.id == guia.titulo_id, Titulo.tenant_id == tenant_id)
        .first()
    )
    if not titulo:
        guia.titulo_id = None
        return False
    if titulo.conciliado or titulo.status in ("PAGO", "CONCILIADO", "PARCIAL"):
        raise ValueError(
            f"NF {guia.numero_nf}: título {titulo.numero_documento} no Contas a Pagar já está "
            f"{titulo.status}/conciliado e não pode ser removido automaticamente."
        )
    registrar_audit_v2(
        db,
        tenant_id,
        usuario,
        "ESTORNAR_TITULO_GNRE",
        "titulos",
        titulo.id,
        dados_antes={
            "guia_id": guia.id,
            "numero_nf": guia.numero_nf,
            "numero_documento": titulo.numero_documento,
            "valor": float(titulo.valor_liquido or 0),
        },
        ip=ip,
    )
    db.delete(titulo)
    db.flush()
    guia.titulo_id = None
    return True


@router.get("/guias")
def listar_guias_gnre(
    status: Optional[str] = Query(default=None),
    uf: Optional[str] = Query(default=None),
    tipo_guia: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    q = db.query(GnreGuia).filter(GnreGuia.tenant_id == ctx.tenant_id)
    if status and status.upper() != "TODOS":
        q = q.filter(GnreGuia.status == status.upper())
    if uf and uf.upper() != "TODAS":
        q = q.filter(GnreGuia.uf_favorecida == uf.upper()[:2])
    if tipo_guia and tipo_guia.upper() != "TODOS":
        q = q.filter(GnreGuia.tipo_guia == tipo_guia.upper())

    itens = q.order_by(desc(GnreGuia.criado_em)).all()
    todos = db.query(GnreGuia).filter(GnreGuia.tenant_id == ctx.tenant_id).all()

    resumo = {
        "total_guias": len(todos),
        "pendentes": sum(1 for g in todos if g.status in ("PENDENTE_EMISSAO", "AGUARDANDO_DARE_SP", "PROCESSANDO")),
        "emitidas": sum(1 for g in todos if g.status == "EMITIDA"),
        "lancadas": sum(1 for g in todos if g.status == "LANCADO"),
        "erros": sum(1 for g in todos if g.status == "ERRO"),
        "sp_aguardando": sum(1 for g in todos if g.uf_favorecida == "SP" and g.status != "LANCADO"),
        "valor_total": round(sum(float(g.valor_total or 0) for g in todos), 2),
    }
    return {"guias": [_guia_para_dict(g) for g in itens], "resumo": resumo}


def _importar_xmls_nfe(
    db: Session,
    tenant_id: str,
    xml_entries: list[tuple[str, str]],
    venc_padrao: str,
    ignorar_sem_difal: bool = False,
    ignorar_ja_no_cp: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, str]], int]:
    importadas: list[dict[str, Any]] = []
    ignoradas: list[dict[str, str]] = []
    erros: list[dict[str, str]] = []
    sem_difal_ou_internas = 0

    for nome_xml, xml_text in xml_entries:
        try:
            dados = gnre_engine.extrair_dados_nfe_difal(xml_text)
        except Exception as exc:
            msg_exc = str(exc)
            if ignorar_sem_difal and (
                "Operação interna" in msg_exc or "sem valor de DIFAL/FCP" in msg_exc
            ):
                sem_difal_ou_internas += 1
                continue
            erros.append({"arquivo": nome_xml, "erro": msg_exc})
            continue

        if ignorar_ja_no_cp and dados.get("chave_nfe"):
            ja_cp = (
                db.query(Titulo.id)
                .filter(
                    Titulo.tenant_id == tenant_id,
                    Titulo.observacao.isnot(None),
                    Titulo.observacao.contains(dados["chave_nfe"]),
                )
                .first()
            )
            if ja_cp:
                ignoradas.append({
                    "arquivo": nome_xml,
                    "chave_nfe": dados["chave_nfe"],
                    "motivo": f"NF {dados['numero_nf']} já lançada anteriormente no Contas a Pagar.",
                })
                continue

        status_ini = "AGUARDANDO_DARE_SP" if dados["uf_favorecida"] == "SP" else "PENDENTE_EMISSAO"
        existente = (
            db.query(GnreGuia)
            .filter(
                GnreGuia.tenant_id == tenant_id,
                GnreGuia.chave_nfe == dados["chave_nfe"],
                GnreGuia.codigo_receita == dados["codigo_receita"],
            )
            .first()
        )
        if existente:
            if existente.status in ("EMITIDA", "LANCADO"):
                if not existente.xml_nfe and xml_text:
                    existente.xml_nfe = xml_text
                ignoradas.append({
                    "arquivo": nome_xml,
                    "chave_nfe": dados["chave_nfe"],
                    "motivo": f"Guia NF {dados['numero_nf']} já está {existente.status}.",
                })
                continue
            for campo in (
                "numero_nf", "serie_nf", "data_emissao_nf", "uf_favorecida", "tipo_guia",
                "emit_cnpj", "emit_razao", "emit_endereco", "emit_municipio", "emit_uf", "emit_cep",
                "dest_nome", "dest_doc", "dest_tipo_doc", "dest_municipio", "dest_ibge",
                "valor_difal", "valor_fcp", "valor_total",
            ):
                setattr(existente, campo, dados[campo])
            if xml_text:
                existente.xml_nfe = xml_text
            existente.dt_vencimento = venc_padrao
            existente.dt_pagamento = venc_padrao
            existente.status = status_ini
            existente.mensagem_sefaz = None
            importadas.append(_guia_para_dict(existente))
        else:
            nova = GnreGuia(
                tenant_id=tenant_id,
                chave_nfe=dados["chave_nfe"],
                numero_nf=dados["numero_nf"],
                serie_nf=dados["serie_nf"],
                data_emissao_nf=dados["data_emissao_nf"],
                uf_favorecida=dados["uf_favorecida"],
                tipo_guia=dados["tipo_guia"],
                codigo_receita=dados["codigo_receita"],
                emit_cnpj=dados["emit_cnpj"],
                emit_razao=dados["emit_razao"],
                emit_endereco=dados["emit_endereco"],
                emit_municipio=dados["emit_municipio"],
                emit_uf=dados["emit_uf"],
                emit_cep=dados["emit_cep"],
                dest_nome=dados["dest_nome"],
                dest_doc=dados["dest_doc"],
                dest_tipo_doc=dados["dest_tipo_doc"],
                dest_municipio=dados["dest_municipio"],
                dest_ibge=dados["dest_ibge"],
                valor_difal=dados["valor_difal"],
                valor_fcp=dados["valor_fcp"],
                valor_total=dados["valor_total"],
                dt_vencimento=venc_padrao,
                dt_pagamento=venc_padrao,
                status=status_ini,
                xml_nfe=xml_text or None,
            )
            db.add(nova)
            db.flush()
            importadas.append(_guia_para_dict(nova))

    return importadas, ignoradas, erros, sem_difal_ou_internas


@router.post("/importar-nfe")
async def importar_nfe_gnre(
    request: Request,
    arquivos: List[UploadFile] = File(...),
    dt_vencimento: Optional[str] = Form(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not arquivos:
        raise HTTPException(status_code=400, detail="Envie ao menos um arquivo .xml ou .zip de NF-e.")

    xml_entries: list[tuple[str, str]] = []
    erros_leitura: list[dict[str, str]] = []

    for arq in arquivos:
        nome = arq.filename or "arquivo"
        raw = await arq.read()
        lower = nome.lower()
        if lower.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                    for member in zf.namelist():
                        if member.lower().endswith(".xml") and not member.startswith("__MACOSX"):
                            xml_entries.append((member, zf.read(member).decode("utf-8", errors="replace")))
            except Exception as exc:
                erros_leitura.append({"arquivo": nome, "erro": f"ZIP inválido: {exc}"})
        elif lower.endswith(".xml"):
            xml_entries.append((nome, raw.decode("utf-8", errors="replace")))
        else:
            erros_leitura.append({"arquivo": nome, "erro": "Formato não suportado (use .xml ou .zip)."})

    venc_padrao = (dt_vencimento or "").strip()[:10] or date.today().isoformat()
    importadas, ignoradas, erros_parse, _ = _importar_xmls_nfe(
        db=db,
        tenant_id=ctx.tenant_id,
        xml_entries=xml_entries,
        venc_padrao=venc_padrao,
        ignorar_sem_difal=False,
    )
    erros = erros_leitura + erros_parse

    if importadas:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "IMPORTAR_NFE_GNRE",
            "gnre_guias",
            importadas[0]["id"],
            dados_depois={"qtd_importadas": len(importadas)},
            ip=extrair_ip(request),
        )
    db.commit()
    return {"importadas": importadas, "ignoradas": ignoradas, "erros": erros}


def _aplicar_resultado_lote_gnre(
    db: Session,
    ctx: TenantContext,
    grupo: list[GnreGuia],
    recibo: str,
    uf: str,
    resultado: dict[str, Any],
    lancar_automatico: bool,
    ip: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    por_chave: dict[str, GnreGuia] = {g.chave_nfe: g for g in grupo if g.chave_nfe}
    por_nf: dict[str, GnreGuia] = {_normalizar_num_nf(g.numero_nf): g for g in grupo}
    guias_ret = resultado.get("guias", [])
    pdf_map = gnre_engine.separar_pdf_lote_gnre(resultado.get("pdf_guias_b64") or "", guias_ret)

    tocados: set[str] = set()
    emitidas_lote: list[dict[str, Any]] = []
    erros_lote: list[dict[str, Any]] = []

    for ret_g in guias_ret:
        alvo = por_chave.get(str(ret_g.get("chave_nfe") or "")) or por_nf.get(
            _normalizar_num_nf(ret_g.get("documento_origem"))
        )
        if not alvo and ret_g.get("valor"):
            val_ret = float(ret_g["valor"])
            cands = [
                g for g in grupo
                if g.id not in tocados and abs(float(g.valor_total or 0) - val_ret) < 0.01
            ]
            if len(cands) == 1:
                alvo = cands[0]
        if not alvo and len(grupo) == 1:
            alvo = grupo[0]
        if not alvo:
            continue

        tocados.add(alvo.id)
        alvo.codigo_barras = ret_g.get("codigo_barras")
        alvo.linha_digitavel = ret_g.get("linha_digitavel") or ret_g.get("codigo_barras")
        alvo.numero_controle = ret_g.get("numero_controle")
        if ret_g.get("dt_vencimento"):
            alvo.dt_vencimento = str(ret_g["dt_vencimento"])[:10]
        pdf_guia_b64 = (
            ret_g.get("pdf_b64")
            or pdf_map.get(alvo.chave_nfe or "")
            or pdf_map.get(f"DOC:{_normalizar_num_nf(ret_g.get('documento_origem'))}")
            or pdf_map.get(f"DOC:{_normalizar_num_nf(alvo.numero_nf)}")
            or (next(iter(pdf_map.values()), "") if len(grupo) == 1 and len(pdf_map) == 1 else "")
        )
        if pdf_guia_b64:
            alvo.pdf_b64 = pdf_guia_b64
        alvo.status = "EMITIDA"
        alvo.mensagem_sefaz = f"GNRE emitida (Recibo {recibo})."
        alvo.html_espelho = gnre_engine.gerar_espelho_html_gnre(_guia_para_engine_dict(alvo))
        if lancar_automatico:
            _lancar_guia_como_titulo(db, ctx.tenant_id, ctx.usuario, alvo, ip=ip)
        emitidas_lote.append(_guia_para_dict(alvo))

    for rej in resultado.get("rejeicoes", []):
        alvo = por_chave.get(str(rej.get("chave_nfe") or "")) or por_nf.get(
            _normalizar_num_nf(rej.get("documento_origem"))
        )
        if not alvo and len(grupo) == 1:
            alvo = grupo[0]
        if alvo:
            alvo.status = "ERRO"
            alvo.mensagem_sefaz = rej.get("motivo") or "Guia rejeitada pela SEFAZ GNRE."
        erros_lote.append({
            "guia_id": alvo.id if alvo else None,
            "numero_nf": alvo.numero_nf if alvo else rej.get("documento_origem"),
            "uf": uf,
            "erro": rej.get("motivo") or "Guia rejeitada",
        })

    return emitidas_lote, erros_lote


def _commit_mantendo_rls(db: Session, tenant_id: str) -> None:
    """Executa commit intermediário e restaura SET LOCAL app.current_tenant_id no PostgreSQL."""
    db.commit()
    set_rls_context(db, tenant_id)


def _rollback_mantendo_rls(db: Session, tenant_id: str) -> None:
    """Desfaz transação abortada e restaura contexto RLS para seguir gravando o erro com segurança."""
    db.rollback()
    set_rls_context(db, tenant_id)


def _consultar_recibo_gnre_grupo(
    db: Session,
    ctx: TenantContext,
    grupo: list[GnreGuia],
    recibo: str,
    ambiente: str,
    pfx_bytes: bytes,
    senha_cert: str,
    lancar_automatico: bool,
    ip: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Consulta um recibo já transmitido na SEFAZ-PE, aplica retorno e persiste no banco."""
    uf = grupo[0].uf_favorecida
    try:
        xml_ret = gnre_engine.consultar_lote_gnre(recibo, pfx_bytes, senha_cert, ambiente=ambiente)
        resultado = gnre_engine.extrair_resultado_lote_gnre(xml_ret)
        if resultado.get("em_processamento"):
            for g in grupo:
                g.status = "PROCESSANDO"
                g.mensagem_sefaz = f"Lote {recibo} ainda em processamento na SEFAZ."
            _commit_mantendo_rls(db, ctx.tenant_id)
            return [], [], [_guia_para_dict(g) for g in grupo]

        em_lote, er_lote = _aplicar_resultado_lote_gnre(
            db, ctx, grupo, recibo, uf, resultado, lancar_automatico, ip
        )
        _commit_mantendo_rls(db, ctx.tenant_id)
        return em_lote, er_lote, []
    except Exception as exc:
        _rollback_mantendo_rls(db, ctx.tenant_id)
        erros_exc: list[dict[str, Any]] = []
        for g in grupo:
            if g.recibo_lote:
                g.status = "PROCESSANDO"
                g.mensagem_sefaz = (
                    f"Instabilidade SEFAZ ao consultar recibo {g.recibo_lote}: {exc}. "
                    "Clique em Consultar Processando novamente."
                )
            else:
                g.status = "ERRO"
                g.mensagem_sefaz = str(exc)
            erros_exc.append({"guia_id": g.id, "numero_nf": g.numero_nf, "uf": uf, "erro": str(exc)})
        _commit_mantendo_rls(db, ctx.tenant_id)
        return [], erros_exc, []


_MAX_GUIAS_POR_LOTE_GNRE = 8


def _executar_emissao_guias(
    db: Session,
    ctx: TenantContext,
    req: EmitirGuiasRequest,
    ip: str,
    on_progress: Optional[Callable[[int, str], None]] = None,
) -> dict[str, Any]:
    def _report(pct: int, msg: str) -> None:
        if on_progress:
            on_progress(pct, msg)

    guias = (
        db.query(GnreGuia)
        .filter(GnreGuia.tenant_id == ctx.tenant_id, GnreGuia.id.in_(req.guia_ids))
        .all()
    )
    if not guias:
        raise HTTPException(status_code=404, detail="Nenhuma guia encontrada para os IDs informados.")

    precisa_cert = any(g.uf_favorecida != "SP" and g.status not in ("EMITIDA", "LANCADO") for g in guias)
    pfx_bytes = b""
    senha_cert = ""
    if precisa_cert:
        pfx_bytes, senha_cert, _ = _obter_certificado_a1(db, ctx.tenant_id)

    emitidas: list[dict[str, Any]] = []
    erros: list[dict[str, Any]] = []
    avisos_sp: list[dict[str, Any]] = []

    grupos_gnre: dict[str, list[GnreGuia]] = {}
    grupos_consulta_existente: dict[tuple[str, str], list[GnreGuia]] = {}
    guias_es: list[GnreGuia] = []

    for g in guias:
        if g.status == "LANCADO":
            emitidas.append(_guia_para_dict(g))
            continue

        # Proteção contra duplicidade: guia já transmitida (com recibo) é consultada, nunca reenviada
        if g.status in ("PROCESSANDO", "ERRO") and g.recibo_lote and g.uf_favorecida not in ("SP", "ES") and g.tipo_guia == "GNRE":
            amb_g = str(g.ambiente or req.ambiente or "PRODUCAO")
            grupos_consulta_existente.setdefault((str(g.recibo_lote), amb_g), []).append(g)
            continue

        if req.dt_vencimento:
            g.dt_vencimento = req.dt_vencimento[:10]
        if req.dt_pagamento:
            g.dt_pagamento = req.dt_pagamento[:10]
        elif req.dt_vencimento and not g.dt_pagamento:
            g.dt_pagamento = req.dt_vencimento[:10]
        g.ambiente = req.ambiente

        if g.uf_favorecida == "SP" or g.tipo_guia == "DARE_SP":
            g.status = "AGUARDANDO_DARE_SP"
            g.mensagem_sefaz = (
                "São Paulo exige emissão via Lote XML no portal DARE-SP. "
                "Exporte o Lote XML SP e importe o arquivo .zip/.pdf de retorno."
            )
            avisos_sp.append(_guia_para_dict(g))
        elif g.uf_favorecida == "ES" or g.tipo_guia == "DUA_ES":
            guias_es.append(g)
        else:
            grupos_gnre.setdefault(g.uf_favorecida, []).append(g)

    if avisos_sp:
        _commit_mantendo_rls(db, ctx.tenant_id)

    chunks_gnre: list[tuple[str, list[GnreGuia]]] = []
    for uf, grupo_uf in grupos_gnre.items():
        for idx in range(0, len(grupo_uf), _MAX_GUIAS_POR_LOTE_GNRE):
            chunks_gnre.append((uf, grupo_uf[idx:idx + _MAX_GUIAS_POR_LOTE_GNRE]))

    total_etapas = max(1, len(grupos_consulta_existente) + len(guias_es) + len(chunks_gnre))
    etapa_atual_idx = 0

    def _pct_etapa() -> int:
        return min(95, 10 + int((etapa_atual_idx / total_etapas) * 85))

    # 0) Consulta recibos já transmitidos (PROCESSANDO) sem reenviar lote duplicado
    for (recibo_ex, amb_ex), grupo_ex in grupos_consulta_existente.items():
        _report(_pct_etapa(), f"Consultando recibo SEFAZ {recibo_ex} ({len(grupo_ex)} guia(s))...")
        em_ex, er_ex, proc_ex = _consultar_recibo_gnre_grupo(
            db, ctx, grupo_ex, recibo_ex, amb_ex, pfx_bytes, senha_cert, req.lancar_automatico, ip
        )
        emitidas.extend(em_ex)
        erros.extend(er_ex)
        avisos_sp.extend(proc_ex)
        etapa_atual_idx += 1

    # 1) DUA-ES (SEFAZ-ES SOAP 1.2)
    for g in guias_es:
        _report(_pct_etapa(), f"Emitindo DUA-ES NF {g.numero_nf}...")
        try:
            dados_dua = _guia_para_engine_dict(g, req.dt_vencimento, req.dt_pagamento)
            res_es = gnre_engine.emitir_dua_es(dados_dua, pfx_bytes, senha_cert, ambiente=req.ambiente)
            g.numero_controle = res_es["nDua"]
            g.codigo_barras = res_es["nBar"]
            g.linha_digitavel = res_es["nBar"]
            g.status = "EMITIDA"
            g.mensagem_sefaz = f"DUA-ES {res_es['nDua']} emitida com sucesso."

            try:
                cnpj_pdf = g.emit_cnpj or _obter_dados_empresa(db, ctx.tenant_id).get("cnpj", "")
                pdf_bytes = gnre_engine.obter_pdf_dua_es(
                    res_es["nDua"], cnpj_pdf, pfx_bytes, senha_cert, ambiente=req.ambiente
                )
                g.pdf_b64 = base64.b64encode(pdf_bytes).decode("ascii")
            except Exception as pdf_exc:
                g.mensagem_sefaz = f"DUA-ES {res_es['nDua']} emitida (PDF pendente: {pdf_exc})."
                g.html_espelho = gnre_engine.gerar_espelho_html_gnre(_guia_para_engine_dict(g))

            if req.lancar_automatico:
                _lancar_guia_como_titulo(db, ctx.tenant_id, ctx.usuario, g, ip=ip)

            _commit_mantendo_rls(db, ctx.tenant_id)
            emitidas.append(_guia_para_dict(g))
        except Exception as exc:
            _rollback_mantendo_rls(db, ctx.tenant_id)
            g.status = "ERRO"
            g.mensagem_sefaz = str(exc)
            _commit_mantendo_rls(db, ctx.tenant_id)
            erros.append({"guia_id": g.id, "numero_nf": g.numero_nf, "uf": g.uf_favorecida, "erro": str(exc)})
        etapa_atual_idx += 1

    # 2) GNRE v2.00 (SEFAZ-PE Webservice Nacional) agrupada por UF em fatias de até 8 guias
    for uf, grupo in chunks_gnre:
        _report(_pct_etapa(), f"Transmitindo lote GNRE UF {uf} ({len(grupo)} guia(s))...")
        dados_emp = _obter_dados_empresa(db, ctx.tenant_id, grupo[0].emit_cnpj)
        lista_dicts = [_guia_para_engine_dict(g, req.dt_vencimento, req.dt_pagamento) for g in grupo]
        try:
            recibo = gnre_engine.enviar_lote_gnre(lista_dicts, dados_emp, pfx_bytes, senha_cert, ambiente=req.ambiente)
            for g in grupo:
                g.recibo_lote = recibo
                g.status = "PROCESSANDO"
                g.mensagem_sefaz = f"Lote {recibo} transmitido à SEFAZ. Aguardando retorno..."
            # Persiste recibo imediatamente mantendo contexto RLS no PostgreSQL
            _commit_mantendo_rls(db, ctx.tenant_id)

            resultado = {"em_processamento": True, "guias": [], "rejeicoes": []}
            for tentativa in range(3):
                xml_ret = gnre_engine.consultar_lote_gnre(recibo, pfx_bytes, senha_cert, ambiente=req.ambiente)
                resultado = gnre_engine.extrair_resultado_lote_gnre(xml_ret)
                if not resultado.get("em_processamento"):
                    break
                if tentativa < 2:
                    time.sleep(1.5)

            if resultado.get("em_processamento"):
                for g in grupo:
                    g.status = "PROCESSANDO"
                    g.mensagem_sefaz = f"Lote {recibo} ainda em processamento na SEFAZ."
                    avisos_sp.append(_guia_para_dict(g))
                _commit_mantendo_rls(db, ctx.tenant_id)
                etapa_atual_idx += 1
                continue

            em_lote, er_lote = _aplicar_resultado_lote_gnre(
                db, ctx, grupo, recibo, uf, resultado, req.lancar_automatico, ip
            )
            _commit_mantendo_rls(db, ctx.tenant_id)
            emitidas.extend(em_lote)
            erros.extend(er_lote)
        except Exception as exc:
            _rollback_mantendo_rls(db, ctx.tenant_id)
            for g in grupo:
                if g.recibo_lote:
                    g.status = "PROCESSANDO"
                    g.mensagem_sefaz = f"Instabilidade SEFAZ ao consultar recibo {g.recibo_lote}: {exc}. Tente consultar novamente."
                else:
                    g.status = "ERRO"
                    g.mensagem_sefaz = str(exc)
                erros.append({"guia_id": g.id, "numero_nf": g.numero_nf, "uf": uf, "erro": str(exc)})
            _commit_mantendo_rls(db, ctx.tenant_id)
        etapa_atual_idx += 1

    _commit_mantendo_rls(db, ctx.tenant_id)
    return {"emitidas": emitidas, "erros": erros, "avisos": avisos_sp}


@router.post("/emitir")
def emitir_guias_gnre(
    req: EmitirGuiasRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not req.guia_ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos uma guia para emissão.")
    return _executar_emissao_guias(db, ctx, req, extrair_ip(request))


@router.post("/emitir-async", status_code=202)
def emitir_guias_gnre_async(
    req: EmitirGuiasRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Enfileira a emissão de guias GNRE/DUA-ES em background (PostgreSQL-backed queue)
    e retorna 202 Accepted imediatamente com o job_id para acompanhamento em tempo real.
    """
    if not req.guia_ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos uma guia para emissão.")

    guias_check = (
        db.query(GnreGuia)
        .filter(GnreGuia.tenant_id == ctx.tenant_id, GnreGuia.id.in_(req.guia_ids))
        .all()
    )
    if not guias_check:
        raise HTTPException(status_code=404, detail="Nenhuma guia encontrada para os IDs informados.")

    precisa_cert = any(g.uf_favorecida != "SP" and g.status not in ("EMITIDA", "LANCADO") for g in guias_check)
    if precisa_cert:
        # Falha rápida antes de enfileirar caso o Certificado A1 não esteja cadastrado
        _obter_certificado_a1(db, ctx.tenant_id)

    job = criar_job(
        db,
        ctx.tenant_id,
        tipo_job="GNRE_EMITIR_LOTE",
        criado_por_id=ctx.usuario.id,
        payload={"qtd_guias": len(req.guia_ids), "ambiente": req.ambiente},
        etapa_inicial=f"Enfileirado: {len(req.guia_ids)} guia(s) para emissão ({req.ambiente})...",
    )

    tenant_id = ctx.tenant_id
    usuario_id = ctx.usuario.id
    role = ctx.role
    req_copy = req.model_copy()
    ip = extrair_ip(request)
    job_id = job.id

    def _run_gnre_job(bg_db: Session, tid: str, jid: str) -> None:
        usr = bg_db.query(Usuario).filter(Usuario.id == usuario_id).first()
        bg_ctx = TenantContext(usuario=usr, tenant_id=tid, role=role)
        resultado = _executar_emissao_guias(
            bg_db,
            bg_ctx,
            req_copy,
            ip,
            on_progress=lambda pct, msg: atualizar_progresso_job(bg_db, tid, jid, pct, msg),
        )
        qtd_ok = len(resultado.get("emitidas") or [])
        qtd_err = len(resultado.get("erros") or [])
        qtd_av = len(resultado.get("avisos") or [])
        finalizar_job_sucesso(
            bg_db,
            tid,
            jid,
            resultado,
            etapa_final=f"Concluído: {qtd_ok} emitida(s), {qtd_av} aviso(s), {qtd_err} erro(s).",
        )

    disparar_job_background(tenant_id, job_id, _run_gnre_job)
    return {"job_id": job_id, "status": "PENDING"}


@router.post("/consultar-processando")
def consultar_processando_gnre(
    req: ConsultarProcessandoRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Consulta na SEFAZ-PE os recibos já transmitidos que ficaram com status PROCESSANDO,
    baixando códigos de barras e PDFs oficiais sem reenviar novos lotes.
    """
    q = db.query(GnreGuia).filter(
        GnreGuia.tenant_id == ctx.tenant_id,
        GnreGuia.status == "PROCESSANDO",
        GnreGuia.recibo_lote.isnot(None),
        GnreGuia.recibo_lote != "",
    )
    if req.guia_ids:
        q = q.filter(GnreGuia.id.in_(req.guia_ids))

    pendentes = q.all()
    if not pendentes:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma guia em processamento com recibo SEFAZ encontrada.",
        )

    pfx_bytes, senha_cert, _ = _obter_certificado_a1(db, ctx.tenant_id)
    ip = extrair_ip(request)

    por_recibo: dict[tuple[str, str], list[GnreGuia]] = {}
    for g in pendentes:
        por_recibo.setdefault((str(g.recibo_lote), str(g.ambiente or "PRODUCAO")), []).append(g)

    emitidas: list[dict[str, Any]] = []
    erros: list[dict[str, Any]] = []
    ainda_processando: list[dict[str, Any]] = []

    for (recibo, ambiente), grupo in por_recibo.items():
        em_lote, er_lote, proc_lote = _consultar_recibo_gnre_grupo(
            db, ctx, grupo, recibo, ambiente, pfx_bytes, senha_cert, req.lancar_automatico, ip
        )
        emitidas.extend(em_lote)
        erros.extend(er_lote)
        ainda_processando.extend(proc_lote)

    return {
        "emitidas": emitidas,
        "erros": erros,
        "ainda_processando": ainda_processando,
        "recibos_consultados": len(por_recibo),
    }


@router.post("/lote-sp-xml")
def exportar_lote_sp_xml(
    req: LoteSpXmlRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    q = db.query(GnreGuia).filter(
        GnreGuia.tenant_id == ctx.tenant_id,
        GnreGuia.uf_favorecida == "SP",
    )
    if req.guia_ids:
        q = q.filter(GnreGuia.id.in_(req.guia_ids))
    else:
        q = q.filter(GnreGuia.status.in_(["AGUARDANDO_DARE_SP", "PENDENTE_EMISSAO", "ERRO"]))

    guias_sp = q.order_by(GnreGuia.criado_em.asc()).all()
    if not guias_sp:
        raise HTTPException(status_code=400, detail="Nenhuma guia de São Paulo (SP) disponível para gerar o lote XML.")

    if req.dt_vencimento or req.dt_pagamento:
        for g in guias_sp:
            if req.dt_vencimento:
                g.dt_vencimento = req.dt_vencimento[:10]
            if req.dt_pagamento:
                g.dt_pagamento = req.dt_pagamento[:10]
            elif req.dt_vencimento:
                g.dt_pagamento = req.dt_vencimento[:10]
        db.commit()

    dados_emp = _obter_dados_empresa(db, ctx.tenant_id, guias_sp[0].emit_cnpj)
    lista_dicts = [_guia_para_engine_dict(g, req.dt_vencimento, req.dt_pagamento) for g in guias_sp]
    xml_sp = gnre_engine.gerar_xml_lote_sp_raw(lista_dicts, dados_emp)

    return Response(
        content=xml_sp.encode("utf-8"),
        media_type="application/xml",
        headers={"Content-Disposition": 'attachment; filename="LOTE_SP_GNRE.xml"'},
    )


@router.post("/importar-retorno-sp")
async def importar_retorno_dare_sp(
    request: Request,
    arquivo: UploadFile = File(...),
    lancar_automatico: bool = Form(default=True),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw = await arquivo.read()
    nome = arquivo.filename or "retorno_sp"
    try:
        itens = gnre_engine.parse_retorno_dare_sp(raw, filename=nome)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Falha ao ler retorno DARE-SP: {exc}")

    if not itens:
        raise HTTPException(status_code=400, detail="Nenhuma DARE-SP válida encontrada no arquivo enviado.")

    guias_sp = (
        db.query(GnreGuia)
        .filter(GnreGuia.tenant_id == ctx.tenant_id, GnreGuia.uf_favorecida == "SP")
        .all()
    )
    por_chave: dict[str, GnreGuia] = {g.chave_nfe: g for g in guias_sp if g.chave_nfe}
    por_nf: dict[str, GnreGuia] = {_normalizar_num_nf(g.numero_nf): g for g in guias_sp}

    ip = extrair_ip(request)
    vinculadas: list[dict[str, Any]] = []
    nao_encontradas: list[dict[str, Any]] = []
    usados: set[str] = set()

    for item in itens:
        alvo = por_chave.get(str(item.get("chave_nfe") or "")) or por_nf.get(
            _normalizar_num_nf(item.get("nota_fiscal"))
        )
        if not alvo and item.get("valor"):
            val_item = float(item["valor"])
            cands = [
                g
                for g in guias_sp
                if g.id not in usados
                and g.status != "LANCADO"
                and abs(float(g.valor_total or 0) - val_item) < 0.01
            ]
            if len(cands) == 1:
                alvo = cands[0]
        if not alvo:
            nao_encontradas.append({
                "arquivo": item.get("arquivo"),
                "nota_fiscal": item.get("nota_fiscal"),
                "chave_nfe": item.get("chave_nfe"),
                "valor": item.get("valor"),
            })
            continue
        usados.add(alvo.id)

        ja_lancada = alvo.status == "LANCADO" and bool(alvo.titulo_id)
        alvo.codigo_barras = item.get("codigo_barras")
        alvo.linha_digitavel = item.get("linha_digitavel") or item.get("codigo_barras")
        if item.get("dt_vencimento"):
            alvo.dt_vencimento = str(item["dt_vencimento"])[:10]
            alvo.dt_pagamento = alvo.dt_vencimento
        if item.get("pdf_bytes"):
            alvo.pdf_b64 = base64.b64encode(item["pdf_bytes"]).decode("ascii")
        alvo.status = "EMITIDA"
        alvo.mensagem_sefaz = f"DARE-SP importada de {item.get('arquivo') or nome}."

        if lancar_automatico or ja_lancada:
            _lancar_guia_como_titulo(db, ctx.tenant_id, ctx.usuario, alvo, ip=ip)

        vinculadas.append(_guia_para_dict(alvo))

    db.commit()
    return {
        "vinculadas": vinculadas,
        "nao_encontradas": nao_encontradas,
        "total_extraido": len(itens),
    }


def _tentar_baixar_pdfs_oficiais_gnre(db: Session, tenant_id: str, guias: list[GnreGuia]) -> None:
    """
    Busca sob demanda o PDF oficial da SEFAZ (<pdfGuias>) para guias GNRE emitidas
    que ainda não tenham `pdf_b64` salvo no banco, agrupando por `recibo_lote`.
    Falhas silenciosas garantem que o espelho HTML oficial continue disponível.
    """
    pendentes = [g for g in guias if g.tipo_guia == "GNRE" and not g.pdf_b64 and g.recibo_lote]
    if not pendentes:
        return

    try:
        pfx_bytes, senha_cert, _ = _obter_certificado_a1(db, tenant_id)
    except Exception:
        return

    por_lote: dict[tuple[str, str], list[GnreGuia]] = {}
    for g in pendentes:
        por_lote.setdefault((str(g.recibo_lote), str(g.ambiente or "PRODUCAO")), []).append(g)

    alterou = False
    for (recibo, ambiente), lote_guias in por_lote.items():
        try:
            xml_ret = gnre_engine.consultar_lote_gnre(recibo, pfx_bytes, senha_cert, ambiente=ambiente)
            resultado = gnre_engine.extrair_resultado_lote_gnre(xml_ret)
            guias_ret = resultado.get("guias", [])
            pdf_map = gnre_engine.separar_pdf_lote_gnre(resultado.get("pdf_guias_b64") or "", guias_ret)
            if not pdf_map and not any(r.get("pdf_b64") for r in guias_ret):
                continue

            por_chave: dict[str, GnreGuia] = {g.chave_nfe: g for g in lote_guias if g.chave_nfe}
            por_nf: dict[str, GnreGuia] = {_normalizar_num_nf(g.numero_nf): g for g in lote_guias}

            for ret_g in guias_ret:
                alvo = por_chave.get(str(ret_g.get("chave_nfe") or "")) or por_nf.get(
                    _normalizar_num_nf(ret_g.get("documento_origem"))
                )
                if not alvo and len(lote_guias) == 1:
                    alvo = lote_guias[0]
                if not alvo or alvo.pdf_b64:
                    continue
                pdf_b64 = (
                    ret_g.get("pdf_b64")
                    or pdf_map.get(alvo.chave_nfe or "")
                    or pdf_map.get(f"DOC:{_normalizar_num_nf(ret_g.get('documento_origem'))}")
                    or pdf_map.get(f"DOC:{_normalizar_num_nf(alvo.numero_nf)}")
                    or (next(iter(pdf_map.values()), "") if len(lote_guias) == 1 and len(pdf_map) == 1 else "")
                )
                if pdf_b64:
                    alvo.pdf_b64 = pdf_b64
                    alterou = True

            for g in lote_guias:
                if g.pdf_b64:
                    continue
                pdf_b64 = pdf_map.get(g.chave_nfe or "") or pdf_map.get(f"DOC:{_normalizar_num_nf(g.numero_nf)}")
                if pdf_b64:
                    g.pdf_b64 = pdf_b64
                    alterou = True
        except Exception:
            continue

    if alterou:
        try:
            db.commit()
        except Exception:
            db.rollback()


def _tentar_preencher_xmls_nfe(db: Session, tenant_id: str, guias: list[GnreGuia]) -> None:
    """
    Preenche `xml_nfe` sob demanda para guias que foram importadas antes da coluna
    existir, buscando primeiro em `sefaz_documentos_dfe` e, se ainda faltar, via Linx Microvix B2C.
    """
    pendentes = [g for g in guias if not g.xml_nfe and g.chave_nfe]
    if not pendentes:
        return

    alterou = False
    chaves = list({g.chave_nfe for g in pendentes if g.chave_nfe})
    if chaves:
        docs_dfe = (
            db.query(SefazDocumentoDFe)
            .filter(
                SefazDocumentoDFe.tenant_id == tenant_id,
                SefazDocumentoDFe.chave_acesso.in_(chaves),
                SefazDocumentoDFe.xml_completo.isnot(None),
            )
            .all()
        )
        mapa_dfe = {d.chave_acesso: d.xml_completo for d in docs_dfe if d.xml_completo}
        for g in pendentes:
            if not g.xml_nfe and g.chave_nfe in mapa_dfe:
                g.xml_nfe = mapa_dfe[g.chave_nfe]
                alterou = True

    ainda_faltam = [g for g in pendentes if not g.xml_nfe]
    if ainda_faltam:
        try:
            cfg = (
                db.query(GnreMicrovixConfig)
                .filter(GnreMicrovixConfig.tenant_id == tenant_id)
                .first()
            )
            if cfg and cfg.microvix_chave and cfg.microvix_cnpj and cfg.microvix_password_enc:
                senha = descriptografar_texto(cfg.microvix_password_enc)
                datas = [
                    str(g.data_emissao_nf or "")[:10]
                    for g in ainda_faltam
                    if re.match(r"^\d{4}-\d{2}-\d{2}$", str(g.data_emissao_nf or "")[:10])
                ]
                janelas = gnre_engine.agrupar_datas_em_janelas(datas)[:3]
                por_chave = {g.chave_nfe: g for g in ainda_faltam if g.chave_nfe}
                por_nf = {_normalizar_num_nf(g.numero_nf): g for g in ainda_faltam}
                for dt_ini, dt_fim in janelas:
                    notas = gnre_engine.consultar_nfe_microvix_b2c(
                        user=cfg.microvix_user or "linx_b2c",
                        password=senha,
                        chave=cfg.microvix_chave,
                        cnpj_emp=cfg.microvix_cnpj,
                        data_inicial=dt_ini,
                        data_fim=dt_fim,
                    )
                    for n in notas:
                        xml_str = str(n.get("xml") or "").strip()
                        if not xml_str:
                            continue
                        ch = str(n.get("chave_nfe") or "").strip()
                        nf_n = _normalizar_num_nf(n.get("documento"))
                        alvo = por_chave.get(ch) or (por_nf.get(nf_n) if nf_n else None)
                        if alvo and not alvo.xml_nfe:
                            alvo.xml_nfe = xml_str
                            alterou = True
        except Exception:
            pass

    if alterou:
        try:
            db.commit()
        except Exception:
            db.rollback()


@router.post("/pacote-guias")
def exportar_pacote_guias_e_nfs(
    req: PacoteGuiasRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    """
    Gera um arquivo consolidado com as Guias + NFs relacionadas nos formatos:
      - zip: Excel Guias x NFs + Capa/Espelhos HTML + PDF único unificado + pasta guias individuais
      - html: Capa executiva Guias x NFs + Espelhos imprimíveis A4
      - xlsx: Planilha Excel Guias x NFs + Resumo por UF
    """
    q = db.query(GnreGuia).filter(GnreGuia.tenant_id == ctx.tenant_id)
    if req.guia_ids:
        q = q.filter(GnreGuia.id.in_(req.guia_ids))
    else:
        q = q.filter(GnreGuia.status.in_(["EMITIDA", "LANCADO"]))

    guias = q.order_by(GnreGuia.uf_favorecida.asc(), GnreGuia.numero_nf.asc()).all()
    if not guias:
        raise HTTPException(
            status_code=400,
            detail="Nenhuma guia emitida/vinculada encontrada para gerar o pacote Guias + NFs.",
        )

    _tentar_baixar_pdfs_oficiais_gnre(db, ctx.tenant_id, guias)
    _tentar_preencher_xmls_nfe(db, ctx.tenant_id, guias)

    dados_emp = _obter_dados_empresa(db, ctx.tenant_id, guias[0].emit_cnpj)
    lista_dicts: list[dict[str, Any]] = []
    for g in guias:
        d = _guia_para_engine_dict(g)
        d["status"] = g.status
        d["titulo_id"] = g.titulo_id or ""
        d["pdf_b64"] = g.pdf_b64 or ""
        d["html_espelho"] = ""
        d["xml_nfe"] = g.xml_nfe or ""
        lista_dicts.append(d)

    titulo = (req.titulo_lote or "").strip() or "Relação de Guias Interestaduais & NFs Relacionadas"
    hoje_str = date.today().isoformat()
    fmt = req.formato.lower()

    if fmt == "html":
        html_doc = gnre_engine.gerar_relatorio_html_lote_gnre(lista_dicts, dados_emp, titulo_lote=titulo)
        return Response(
            content=html_doc.encode("utf-8"),
            media_type="text/html; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="Relacao_Guias_NFs_{hoje_str}.html"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    if fmt == "xlsx":
        xlsx_bytes = gnre_engine.gerar_xlsx_relacao_gnre(lista_dicts)
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="Relacao_Guias_NFs_{hoje_str}.xlsx"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    zip_bytes = gnre_engine.gerar_pacote_zip_guias_e_nfs(lista_dicts, dados_emp, titulo_lote=titulo)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="Pacote_Guias_NFs_{hoje_str}.zip"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/guias/{guia_id}/lancar")
def lancar_guia_no_contas_a_pagar(
    guia_id: str,
    req: LancarGuiaRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    guia = (
        db.query(GnreGuia)
        .filter(GnreGuia.id == guia_id, GnreGuia.tenant_id == ctx.tenant_id)
        .first()
    )
    if not guia:
        raise HTTPException(status_code=404, detail="Guia não encontrada.")
    if guia.status == "LANCADO" and guia.titulo_id:
        raise HTTPException(status_code=400, detail="Esta guia já foi lançada no Contas a Pagar.")

    if req.dt_vencimento:
        guia.dt_vencimento = req.dt_vencimento[:10]
    if req.codigo_barras:
        limpo = _limpar_digitos(req.codigo_barras)
        guia.codigo_barras = limpo
        guia.linha_digitavel = limpo

    titulo = _lancar_guia_como_titulo(
        db, ctx.tenant_id, ctx.usuario, guia, ip=extrair_ip(request), observacao_extra=req.observacao
    )
    db.commit()
    return {"ok": True, "titulo_id": titulo.id, "guia": _guia_para_dict(guia)}


@router.get("/guias/{guia_id}/documento")
def obter_documento_guia(
    guia_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    guia = (
        db.query(GnreGuia)
        .filter(GnreGuia.id == guia_id, GnreGuia.tenant_id == ctx.tenant_id)
        .first()
    )
    if not guia:
        raise HTTPException(status_code=404, detail="Guia não encontrada.")

    if not guia.pdf_b64 and guia.tipo_guia == "GNRE" and guia.recibo_lote:
        _tentar_baixar_pdfs_oficiais_gnre(db, ctx.tenant_id, [guia])

    if guia.pdf_b64:
        pdf_bytes = base64.b64decode(guia.pdf_b64)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'inline; filename="{guia.tipo_guia}_{guia.uf_favorecida}_NF{guia.numero_nf}.pdf"'
            },
        )

    if guia.html_espelho or guia.codigo_barras:
        html_doc = gnre_engine.gerar_espelho_html_gnre(_guia_para_engine_dict(guia))
        return Response(content=html_doc.encode("utf-8"), media_type="text/html; charset=utf-8")

    raise HTTPException(status_code=404, detail="Esta guia ainda não possui PDF ou espelho emitido.")


@router.get("/guias/{guia_id}/nfe")
def obter_danfe_nfe_guia(
    guia_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    guia = (
        db.query(GnreGuia)
        .filter(GnreGuia.id == guia_id, GnreGuia.tenant_id == ctx.tenant_id)
        .first()
    )
    if not guia:
        raise HTTPException(status_code=404, detail="Guia não encontrada.")

    _tentar_preencher_xmls_nfe(db, ctx.tenant_id, [guia])
    html_danfe = gnre_engine.gerar_danfe_html_nfe(guia.xml_nfe, _guia_para_engine_dict(guia))
    return Response(content=html_danfe.encode("utf-8"), media_type="text/html; charset=utf-8")


@router.get("/guias/{guia_id}/nfe-xml")
def baixar_xml_nfe_guia(
    guia_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    guia = (
        db.query(GnreGuia)
        .filter(GnreGuia.id == guia_id, GnreGuia.tenant_id == ctx.tenant_id)
        .first()
    )
    if not guia:
        raise HTTPException(status_code=404, detail="Guia não encontrada.")

    _tentar_preencher_xmls_nfe(db, ctx.tenant_id, [guia])
    if not guia.xml_nfe:
        raise HTTPException(status_code=404, detail="XML completo desta NF-e não encontrado para download.")

    return Response(
        content=guia.xml_nfe.encode("utf-8"),
        media_type="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="NFe_{guia.numero_nf}_{guia.chave_nfe}.xml"'
        },
    )


@router.get("/guias/{guia_id}/guia-e-danfe")
def obter_par_guia_e_danfe(
    guia_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    guia = (
        db.query(GnreGuia)
        .filter(GnreGuia.id == guia_id, GnreGuia.tenant_id == ctx.tenant_id)
        .first()
    )
    if not guia:
        raise HTTPException(status_code=404, detail="Guia não encontrada.")

    _tentar_preencher_xmls_nfe(db, ctx.tenant_id, [guia])
    html_par = gnre_engine.gerar_par_guia_e_danfe_html(_guia_para_engine_dict(guia), guia.xml_nfe)
    return Response(content=html_par.encode("utf-8"), media_type="text/html; charset=utf-8")


@router.delete("/guias/{guia_id}")
def excluir_guia_gnre(
    guia_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    guia = (
        db.query(GnreGuia)
        .filter(GnreGuia.id == guia_id, GnreGuia.tenant_id == ctx.tenant_id)
        .first()
    )
    if not guia:
        raise HTTPException(status_code=404, detail="Guia não encontrada.")

    ip = extrair_ip(request)
    try:
        titulo_estornado = _estornar_titulo_gnre_aberto(db, ctx.tenant_id, ctx.usuario, guia, ip=ip)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_GNRE_GUIA",
        "gnre_guias",
        guia.id,
        dados_antes={
            "numero_nf": guia.numero_nf,
            "uf": guia.uf_favorecida,
            "status": guia.status,
            "titulo_estornado": titulo_estornado,
        },
        ip=ip,
    )
    db.delete(guia)
    db.commit()
    return {"ok": True, "titulo_estornado": titulo_estornado}


@router.post("/excluir-lote")
def excluir_guias_em_lote(
    req: ExcluirLoteGuiasRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not req.guia_ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos uma guia para excluir.")

    guias = (
        db.query(GnreGuia)
        .filter(GnreGuia.tenant_id == ctx.tenant_id, GnreGuia.id.in_(req.guia_ids))
        .all()
    )
    if not guias:
        raise HTTPException(status_code=404, detail="Nenhuma guia encontrada.")

    ip = extrair_ip(request)
    excluidas = 0
    titulos_estornados = 0
    erros: list[dict[str, Any]] = []

    for g in guias:
        try:
            if _estornar_titulo_gnre_aberto(db, ctx.tenant_id, ctx.usuario, g, ip=ip):
                titulos_estornados += 1
            db.delete(g)
            excluidas += 1
        except ValueError as exc:
            erros.append({"guia_id": g.id, "numero_nf": g.numero_nf, "erro": str(exc)})

    if excluidas:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "EXCLUIR_GNRE_LOTE",
            "gnre_guias",
            f"lote:{excluidas}",
            dados_antes={"excluidas": excluidas, "titulos_estornados": titulos_estornados},
            ip=ip,
        )
    db.commit()
    return {"ok": True, "excluidas": excluidas, "titulos_estornados": titulos_estornados, "erros": erros}


@router.post("/reabrir")
def reabrir_guias_para_nova_data(
    req: ReabrirGuiasRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Reabre guias emitidas/lançadas com data errada: estorna o título em aberto no Contas a Pagar,
    limpa recibo/código de barras/PDF antigos e redefine o vencimento para nova emissão.
    """
    if not req.guia_ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos uma guia para alterar o vencimento.")

    guias = (
        db.query(GnreGuia)
        .filter(GnreGuia.tenant_id == ctx.tenant_id, GnreGuia.id.in_(req.guia_ids))
        .all()
    )
    if not guias:
        raise HTTPException(status_code=404, detail="Nenhuma guia encontrada.")

    dt_venc = _parse_data_iso(req.dt_vencimento, fallback=date.today())
    dt_pag = _parse_data_iso(req.dt_pagamento, fallback=dt_venc)
    dt_venc_iso = dt_venc.isoformat()
    dt_pag_iso = dt_pag.isoformat()

    ip = extrair_ip(request)
    reabertas: list[dict[str, Any]] = []
    titulos_estornados = 0
    erros: list[dict[str, Any]] = []

    for g in guias:
        try:
            if _estornar_titulo_gnre_aberto(db, ctx.tenant_id, ctx.usuario, g, ip=ip):
                titulos_estornados += 1
        except ValueError as exc:
            erros.append({"guia_id": g.id, "numero_nf": g.numero_nf, "erro": str(exc)})
            continue

        venc_anterior = g.dt_vencimento
        g.recibo_lote = None
        g.numero_controle = None
        g.codigo_barras = None
        g.linha_digitavel = None
        g.pdf_b64 = None
        g.html_espelho = None
        g.dt_vencimento = dt_venc_iso
        g.dt_pagamento = dt_pag_iso
        g.status = "AGUARDANDO_DARE_SP" if (g.uf_favorecida == "SP" or g.tipo_guia == "DARE_SP") else "PENDENTE_EMISSAO"
        g.mensagem_sefaz = f"Reaberta p/ nova emissão em {dt_venc_iso} (anterior: {venc_anterior or '-'})."

        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "REABRIR_GNRE_GUIA",
            "gnre_guias",
            g.id,
            dados_antes={"dt_vencimento": venc_anterior},
            dados_depois={"dt_vencimento": dt_venc_iso, "status": g.status},
            ip=ip,
        )
        reabertas.append(_guia_para_dict(g))

    db.commit()
    return {
        "ok": True,
        "reabertas": reabertas,
        "titulos_estornados": titulos_estornados,
        "dt_vencimento": dt_venc_iso,
        "erros": erros,
    }


@router.post("/limpar-fila")
def limpar_fila_gnre(
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Zera a fila de trabalho do emissor GNRE para recomeçar do zero:
    estorna títulos GNRE ainda em aberto no Contas a Pagar, preserva títulos já pagos/conciliados
    e remove os resíduos da lista do emissor.
    """
    guias = db.query(GnreGuia).filter(GnreGuia.tenant_id == ctx.tenant_id).all()
    if not guias:
        return {"ok": True, "removidas": 0, "titulos_estornados": 0, "titulos_pagos_preservados": 0}

    ip = extrair_ip(request)
    removidas = 0
    titulos_estornados = 0
    titulos_pagos_preservados = 0

    for g in guias:
        try:
            if _estornar_titulo_gnre_aberto(db, ctx.tenant_id, ctx.usuario, g, ip=ip):
                titulos_estornados += 1
        except ValueError:
            # Título já pago/conciliado permanece seguro no Contas a Pagar; apenas desvincula da fila GNRE
            g.titulo_id = None
            titulos_pagos_preservados += 1
        db.delete(g)
        removidas += 1

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LIMPAR_FILA_GNRE",
        "gnre_guias",
        f"zerar:{removidas}",
        dados_antes={
            "removidas": removidas,
            "titulos_estornados": titulos_estornados,
            "titulos_pagos_preservados": titulos_pagos_preservados,
        },
        ip=ip,
    )
    db.commit()
    return {
        "ok": True,
        "removidas": removidas,
        "titulos_estornados": titulos_estornados,
        "titulos_pagos_preservados": titulos_pagos_preservados,
    }


def _serializar_microvix_cfg(cfg: Optional[GnreMicrovixConfig]) -> dict[str, Any]:
    if not cfg:
        return {
            "microvix_user": "linx_b2c",
            "microvix_chave": "",
            "microvix_cnpj": "",
            "tem_senha": False,
            "configurada": False,
            "ultima_sync": None,
            "ultimo_status": None,
        }
    return {
        "microvix_user": cfg.microvix_user or "linx_b2c",
        "microvix_chave": cfg.microvix_chave or "",
        "microvix_cnpj": cfg.microvix_cnpj or "",
        "tem_senha": bool(cfg.microvix_password_enc),
        "configurada": bool(cfg.microvix_chave and cfg.microvix_cnpj and cfg.microvix_password_enc),
        "ultima_sync": cfg.ultima_sync.isoformat() if cfg.ultima_sync else None,
        "ultimo_status": cfg.ultimo_status,
    }


@router.get("/microvix/config")
def obter_config_microvix_gnre(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    cfg = (
        db.query(GnreMicrovixConfig)
        .filter(GnreMicrovixConfig.tenant_id == ctx.tenant_id)
        .first()
    )
    return {"config": _serializar_microvix_cfg(cfg)}


@router.put("/microvix/config")
def salvar_config_microvix_gnre(
    req: MicrovixConfigRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = (
        db.query(GnreMicrovixConfig)
        .filter(GnreMicrovixConfig.tenant_id == ctx.tenant_id)
        .first()
    )
    if not cfg:
        cfg = GnreMicrovixConfig(tenant_id=ctx.tenant_id)
        db.add(cfg)

    cfg.microvix_user = (req.microvix_user or "linx_b2c").strip()[:120] or "linx_b2c"
    cfg.microvix_chave = (req.microvix_chave or "").strip()[:160]
    cfg.microvix_cnpj = _limpar_digitos(req.microvix_cnpj)[:20]
    if req.microvix_password is not None and req.microvix_password != "":
        cfg.microvix_password_enc = criptografar_texto(req.microvix_password)

    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_CONFIG_MICROVIX_GNRE",
        "gnre_microvix_configs",
        cfg.id,
        dados_depois={
            "microvix_user": cfg.microvix_user,
            "microvix_cnpj": cfg.microvix_cnpj,
            "tem_senha": bool(cfg.microvix_password_enc),
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True, "config": _serializar_microvix_cfg(cfg)}


def _extrair_num_nf_nota(nota: dict[str, Any]) -> str:
    doc_raw = str(nota.get("documento") or "").strip()
    if doc_raw and re.search(r"\d", doc_raw):
        return _normalizar_num_nf(doc_raw)
    xml_txt = str(nota.get("xml") or "")
    m_nnf = re.search(r"<(?:[a-zA-Z0-9_]+:)?nNF>(\d+)</", xml_txt)
    return _normalizar_num_nf(m_nnf.group(1)) if m_nnf else ""


@router.post("/microvix/sincronizar")
def sincronizar_microvix_b2c_gnre(
    req: SincronizarMicrovixRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = (
        db.query(GnreMicrovixConfig)
        .filter(GnreMicrovixConfig.tenant_id == ctx.tenant_id)
        .first()
    )
    if not cfg or not cfg.microvix_chave or not cfg.microvix_cnpj or not cfg.microvix_password_enc:
        raise HTTPException(
            status_code=400,
            detail="Configure primeiro Usuário, Senha, Chave e CNPJ da Linx Microvix B2C.",
        )

    try:
        senha = descriptografar_texto(cfg.microvix_password_enc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Falha ao descriptografar senha Linx Microvix: {exc}")

    hoje = date.today()
    dt_fim = _parse_data_iso(req.data_fim, fallback=hoje).isoformat()
    dt_ini = _parse_data_iso(req.data_inicial, fallback=(hoje - timedelta(days=3))).isoformat()
    venc_padrao = (req.dt_vencimento or "").strip()[:10] or hoje.isoformat()

    try:
        notas = gnre_engine.consultar_nfe_microvix_b2c(
            user=cfg.microvix_user or "linx_b2c",
            password=senha,
            chave=cfg.microvix_chave,
            cnpj_emp=cfg.microvix_cnpj,
            data_inicial=dt_ini,
            data_fim=dt_fim,
        )
    except Exception as exc:
        cfg.ultima_sync = datetime.now(timezone.utc)
        cfg.ultimo_status = f"Erro B2C: {str(exc)[:210]}"
        db.commit()
        raise HTTPException(status_code=502, detail=f"Falha ao consultar Linx Microvix B2C: {exc}")

    nfs_set = {_normalizar_num_nf(x) for x in req.nfs_permitidas if _limpar_digitos(x)}
    if nfs_set:
        notas_filtradas = [n for n in notas if _extrair_num_nf_nota(n) in nfs_set]
    else:
        notas_filtradas = notas

    xml_entries = [
        (f"linx_nfe_{n.get('documento') or (n.get('chave_nfe') or '')[:9]}.xml", n["xml"])
        for n in notas_filtradas
    ]
    importadas, ignoradas, erros, sem_difal_ou_internas = _importar_xmls_nfe(
        db=db,
        tenant_id=ctx.tenant_id,
        xml_entries=xml_entries,
        venc_padrao=venc_padrao,
        ignorar_sem_difal=True,
        ignorar_ja_no_cp=req.ignorar_ja_no_cp,
    )

    msg = (
        f"{len(notas_filtradas)} NF-e(s) considerada(s) na Linx ({dt_ini} a {dt_fim}): "
        f"{len(importadas)} guia(s) DIFAL carregada(s), "
        f"{sem_difal_ou_internas} interna(s)/sem DIFAL."
    )
    cfg.ultima_sync = datetime.now(timezone.utc)
    cfg.ultimo_status = msg[:240]

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SYNC_MICROVIX_B2C_GNRE",
        "gnre_microvix_configs",
        cfg.id,
        dados_depois={
            "data_inicial": dt_ini,
            "data_fim": dt_fim,
            "total_lidas": len(notas),
            "filtradas_por_nf": len(notas_filtradas),
            "importadas": len(importadas),
            "sem_difal_ou_internas": sem_difal_ou_internas,
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "total_lidas": len(notas_filtradas),
        "sem_difal_ou_internas": sem_difal_ou_internas,
        "importadas": importadas,
        "ignoradas": ignoradas,
        "erros": erros,
        "mensagem": msg,
        "config": _serializar_microvix_cfg(cfg),
    }


@router.post("/microvix/sincronizar-pdf-aberto")
async def sincronizar_microvix_por_pdf_aberto(
    request: Request,
    arquivo: UploadFile = File(...),
    dt_vencimento: Optional[str] = Form(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = (
        db.query(GnreMicrovixConfig)
        .filter(GnreMicrovixConfig.tenant_id == ctx.tenant_id)
        .first()
    )
    if not cfg or not cfg.microvix_chave or not cfg.microvix_cnpj or not cfg.microvix_password_enc:
        raise HTTPException(
            status_code=400,
            detail="Configure primeiro Usuário, Senha, Chave e CNPJ da Linx Microvix B2C.",
        )

    try:
        senha = descriptografar_texto(cfg.microvix_password_enc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Falha ao descriptografar senha Linx Microvix: {exc}")

    raw = await arquivo.read()
    try:
        resumo_pdf = gnre_engine.extrair_nfs_em_aberto_microvix_pdf(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Falha ao ler PDF do Microvix: {exc}")

    nfs_set = set(resumo_pdf["nfs"])
    janelas = resumo_pdf["janelas"]

    notas_unicas: list[dict[str, Any]] = []
    chaves_vistas: set[str] = set()
    nfs_vistas: set[str] = set()

    def _adicionar_notas_encontradas(notas_lote: list[dict[str, Any]]) -> None:
        for n in notas_lote:
            nf_norm = _extrair_num_nf_nota(n)
            if nf_norm not in nfs_set:
                continue
            ch = str(n.get("chave_nfe") or "").strip()
            if ch and ch in chaves_vistas:
                continue
            if nf_norm and nf_norm in nfs_vistas:
                continue
            if ch:
                chaves_vistas.add(ch)
            if nf_norm:
                nfs_vistas.add(nf_norm)
            notas_unicas.append(n)

    def _expandir_janela_um_dia(dt_ini_s: str, dt_fim_s: str) -> tuple[str, str]:
        try:
            d_ini = date.fromisoformat(dt_ini_s) - timedelta(days=1)
            d_fim = date.fromisoformat(dt_fim_s) + timedelta(days=1)
            return d_ini.isoformat(), d_fim.isoformat()
        except ValueError:
            return dt_ini_s, dt_fim_s

    try:
        for dt_ini, dt_fim in janelas:
            ini_exp, fim_exp = _expandir_janela_um_dia(dt_ini, dt_fim)
            notas_j = gnre_engine.consultar_nfe_microvix_b2c(
                user=cfg.microvix_user or "linx_b2c",
                password=senha,
                chave=cfg.microvix_chave,
                cnpj_emp=cfg.microvix_cnpj,
                data_inicial=ini_exp,
                data_fim=fim_exp,
            )
            _adicionar_notas_encontradas(notas_j)
    except Exception as exc:
        cfg.ultima_sync = datetime.now(timezone.utc)
        cfg.ultimo_status = f"Erro PDF Aberto B2C: {str(exc)[:200]}"
        db.commit()
        raise HTTPException(status_code=502, detail=f"Falha ao consultar Linx Microvix B2C: {exc}")

    # Fallback 1: NFs faturadas fora do módulo B2C via LinxXMLDocumentos (apenas janelas das faltantes)
    nfs_faltantes = nfs_set - nfs_vistas
    if nfs_faltantes:
        datas_faltantes = [
            it["data_emissao"]
            for it in (resumo_pdf.get("itens") or [])
            if it.get("numero_nf") in nfs_faltantes and it.get("data_emissao")
        ]
        janelas_faltantes = gnre_engine.agrupar_datas_em_janelas(datas_faltantes) or janelas
        for dt_ini, dt_fim in janelas_faltantes:
            ini_exp, fim_exp = _expandir_janela_um_dia(dt_ini, dt_fim)
            try:
                notas_xml_doc = gnre_engine.consultar_xml_documentos_microvix(
                    user=cfg.microvix_user or "linx_b2c",
                    password=senha,
                    chave=cfg.microvix_chave,
                    cnpj_emp=cfg.microvix_cnpj,
                    data_inicial=ini_exp,
                    data_fim=fim_exp,
                )
                _adicionar_notas_encontradas(notas_xml_doc)
            except Exception:
                continue

    # Fallback 2: XMLs já armazenados no SefazDocumentoDFe local
    nfs_faltantes = nfs_set - nfs_vistas
    if nfs_faltantes:
        docs_locais = (
            db.query(SefazDocumentoDFe)
            .filter(
                SefazDocumentoDFe.tenant_id == ctx.tenant_id,
                SefazDocumentoDFe.xml_completo.isnot(None),
            )
            .all()
        )
        notas_dfe: list[dict[str, Any]] = []
        for doc_dfe in docs_locais:
            ch_dfe = re.sub(r"\D", "", str(doc_dfe.chave_acesso or ""))
            num_dfe = _normalizar_num_nf(doc_dfe.numero_doc or (ch_dfe[25:34] if len(ch_dfe) == 44 else ""))
            if num_dfe in nfs_faltantes and doc_dfe.xml_completo and "<" in doc_dfe.xml_completo:
                notas_dfe.append({"documento": num_dfe, "chave_nfe": ch_dfe, "xml": doc_dfe.xml_completo})
        _adicionar_notas_encontradas(notas_dfe)

    venc_padrao = (dt_vencimento or "").strip()[:10] or date.today().isoformat()
    xml_entries = [
        (f"linx_nfe_{_extrair_num_nf_nota(n) or (n.get('chave_nfe') or '')[:9]}.xml", n["xml"])
        for n in notas_unicas
    ]
    importadas, ignoradas, erros, sem_difal_ou_internas = _importar_xmls_nfe(
        db=db,
        tenant_id=ctx.tenant_id,
        xml_entries=xml_entries,
        venc_padrao=venc_padrao,
        ignorar_sem_difal=True,
        ignorar_ja_no_cp=True,
    )

    nao_encontradas_linx = sorted(nfs_set - nfs_vistas, key=lambda x: int(x))
    msg = (
        f"PDF Em Aberto ({len(nfs_set)} NFs em {len(janelas)} janela(s)): "
        f"{len(importadas)} guia(s) carregada(s), "
        f"{len(ignoradas)} já lançada(s)/emitida(s)"
        + (f", {len(nao_encontradas_linx)} não retornada(s) pela Linx" if nao_encontradas_linx else ".")
    )
    cfg.ultima_sync = datetime.now(timezone.utc)
    cfg.ultimo_status = msg[:240]

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SYNC_MICROVIX_PDF_ABERTO_GNRE",
        "gnre_microvix_configs",
        cfg.id,
        dados_depois={
            "total_pdf": len(nfs_set),
            "janelas": len(janelas),
            "total_lidas_linx": len(notas_unicas),
            "importadas": len(importadas),
            "nao_encontradas_linx": len(nao_encontradas_linx),
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "total_pdf": len(nfs_set),
        "total_lidas_linx": len(notas_unicas),
        "janelas_consultadas": len(janelas),
        "sem_difal_ou_internas": sem_difal_ou_internas,
        "importadas": importadas,
        "ignoradas": ignoradas,
        "erros": erros,
        "nao_encontradas_linx": nao_encontradas_linx,
        "mensagem": msg,
        "config": _serializar_microvix_cfg(cfg),
    }
