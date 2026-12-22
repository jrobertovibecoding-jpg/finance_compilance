from datetime import datetime, timezone
import re
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...core.sefaz_dfe import (
    UF_TO_CUF,
    consultar_distdfe_cte,
    consultar_distdfe_nfe,
    consultar_distdfe_nfse_nacional,
    criptografar_bytes,
    criptografar_texto,
    descriptografar_bytes,
    descriptografar_texto,
    inspecionar_certificado_pfx,
)
from ...db.models import CertificadoDigital, Empresa, SefazDocumentoDFe
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/sefaz", tags=["SEFAZ DFe (Certificado A1)"])

MAX_PFX_BYTES = 5 * 1024 * 1024  # 5 MB


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _serializar_certificado(cert: CertificadoDigital) -> dict[str, Any]:
    valido_de = _ensure_utc(cert.valido_de)
    valido_ate = _ensure_utc(cert.valido_ate)
    agora = datetime.now(timezone.utc)
    vencido = bool(valido_ate and agora > valido_ate)
    dias_restantes = int((valido_ate - agora).total_seconds() // 86400) if valido_ate else 0
    return {
        "configurado": True,
        "id": cert.id,
        "empresa_id": cert.empresa_id,
        "cnpj": cert.cnpj,
        "razao_social": cert.razao_social,
        "emissor": cert.emissor or "",
        "serial_number": cert.serial_number or "",
        "valido_de": valido_de.isoformat() if valido_de else None,
        "valido_ate": valido_ate.isoformat() if valido_ate else None,
        "vencido": vencido,
        "dias_restantes": dias_restantes,
        "uf_autor": cert.uf_autor,
        "ambiente": cert.ambiente,
        "ult_nsu_nfe": cert.ult_nsu_nfe,
        "max_nsu_nfe": cert.max_nsu_nfe,
        "ult_nsu_cte": cert.ult_nsu_cte,
        "max_nsu_cte": cert.max_nsu_cte,
        "ult_nsu_nfse": cert.ult_nsu_nfse,
        "max_nsu_nfse": cert.max_nsu_nfse,
        "ultima_sync_nfe": cert.ultima_sync_nfe.isoformat() if cert.ultima_sync_nfe else None,
        "ultima_sync_cte": cert.ultima_sync_cte.isoformat() if cert.ultima_sync_cte else None,
        "ultima_sync_nfse": cert.ultima_sync_nfse.isoformat() if cert.ultima_sync_nfse else None,
        "ultimo_status_nfe": cert.ultimo_status_nfe or "",
        "ultimo_status_cte": cert.ultimo_status_cte or "",
        "ultimo_status_nfse": cert.ultimo_status_nfse or "",
    }


class SefazSyncRequest(BaseModel):
    tipos: List[str] = Field(default_factory=lambda: ["NFE", "CTE", "NFSE"])
    max_lotes: int = Field(default=5, ge=1, le=20)
    data_emissao_min: Optional[str] = None
    reiniciar_nsu: bool = False


class SefazIdsRequest(BaseModel):
    ids: List[str] = Field(default_factory=list)


@router.get("/certificado")
def obter_certificado_a1(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cert = (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == ctx.tenant_id, CertificadoDigital.ativo.is_(True))
        .order_by(CertificadoDigital.criado_em.desc())
        .first()
    )
    if not cert:
        return {"success": True, "configurado": False}
    return {"success": True, **_serializar_certificado(cert)}


@router.post("/certificado")
async def salvar_certificado_a1(
    request: Request,
    arquivo: UploadFile = File(...),
    senha: str = Form(...),
    uf_autor: str = Form("BA"),
    ambiente: str = Form("PRODUCAO"),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    nome_arq = (arquivo.filename or "").lower()
    if nome_arq and not (nome_arq.endswith(".pfx") or nome_arq.endswith(".p12")):
        raise HTTPException(status_code=400, detail="Envie um arquivo de Certificado A1 válido (.pfx ou .p12).")

    pfx_bytes = await arquivo.read()
    if not pfx_bytes:
        raise HTTPException(status_code=400, detail="O arquivo do certificado está vazio.")
    if len(pfx_bytes) > MAX_PFX_BYTES:
        raise HTTPException(status_code=400, detail="Arquivo excede o limite de 5 MB.")

    try:
        meta = inspecionar_certificado_pfx(pfx_bytes, senha)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    uf_norm = (uf_autor or "BA").strip().upper()
    if uf_norm not in UF_TO_CUF:
        raise HTTPException(status_code=400, detail=f"UF inválida: {uf_norm}")

    amb_norm = "HOMOLOGACAO" if (ambiente or "").strip().upper() == "HOMOLOGACAO" else "PRODUCAO"

    emp = (
        db.query(Empresa)
        .filter(Empresa.tenant_id == ctx.tenant_id, Empresa.cnpj == meta["cnpj"])
        .first()
    )
    if not emp:
        emp = (
            db.query(Empresa)
            .filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True))
            .order_by(Empresa.criado_em.asc())
            .first()
        )

    # Desativa certificados anteriores do tenant
    (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == ctx.tenant_id, CertificadoDigital.ativo.is_(True))
        .update({"ativo": False}, synchronize_session=False)
    )

    cert = CertificadoDigital(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id if emp else None,
        cnpj=meta["cnpj"],
        razao_social=meta["razao_social"],
        emissor=meta["emissor"],
        serial_number=meta["serial_number"],
        valido_de=meta["valido_de"],
        valido_ate=meta["valido_ate"],
        uf_autor=uf_norm,
        ambiente=amb_norm,
        pfx_criptografado=criptografar_bytes(pfx_bytes),
        senha_criptografada=criptografar_texto(senha),
        ativo=True,
    )
    db.add(cert)
    db.flush()

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CADASTRAR_CERTIFICADO_A1",
        "certificados_digitais",
        cert.id,
        dados_depois={
            "cnpj": cert.cnpj,
            "razao_social": cert.razao_social,
            "valido_ate": meta["valido_ate"].isoformat(),
            "vencido": meta["vencido"],
            "uf_autor": cert.uf_autor,
            "ambiente": cert.ambiente,
        },
        ip=extrair_ip(request),
    )
    db.commit()

    aviso = (
        f"ATENÇÃO: Este certificado venceu em {meta['valido_ate'].strftime('%d/%m/%Y')}. "
        "Para sincronizar na SEFAZ será necessário enviar o .pfx vigente."
        if meta["vencido"]
        else f"Certificado A1 válido até {meta['valido_ate'].strftime('%d/%m/%Y')}!"
    )
    return {"success": True, "message": aviso, **_serializar_certificado(cert)}


@router.delete("/certificado")
def remover_certificado_a1(
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    certs = (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == ctx.tenant_id)
        .all()
    )
    for c in certs:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "REMOVER_CERTIFICADO_A1",
            "certificados_digitais",
            c.id,
            dados_antes={"cnpj": c.cnpj},
            ip=extrair_ip(request),
        )
        db.delete(c)
    db.commit()
    return {"success": True, "message": "Certificado digital removido com sucesso."}


@router.post("/sincronizar")
def sincronizar_sefaz_dfe(
    req: SefazSyncRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cert = (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == ctx.tenant_id, CertificadoDigital.ativo.is_(True))
        .order_by(CertificadoDigital.criado_em.desc())
        .first()
    )
    if not cert:
        raise HTTPException(
            status_code=404,
            detail="Nenhum Certificado Digital A1 configurado. Envie o arquivo .pfx antes de sincronizar.",
        )

    valido_ate = _ensure_utc(cert.valido_ate)
    if valido_ate and datetime.now(timezone.utc) > valido_ate:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Certificado A1 vencido em {valido_ate.strftime('%d/%m/%Y')}. "
                "A SEFAZ recusa certificados vencidos — envie o arquivo .pfx renovado."
            ),
        )

    try:
        pfx_bytes = descriptografar_bytes(cert.pfx_criptografado)
        senha = descriptografar_texto(cert.senha_criptografada)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Não foi possível descriptografar o certificado armazenado. Reenvie o arquivo .pfx.",
        ) from exc

    tipos_validos = [t.strip().upper() for t in (req.tipos or ["NFE", "CTE", "NFSE"]) if t.strip().upper() in ("NFE", "CTE", "NFSE")]
    if not tipos_validos:
        tipos_validos = ["NFE", "CTE", "NFSE"]

    raw_dt_min = (req.data_emissao_min or "").strip()[:10]
    dt_min = raw_dt_min if re.match(r"^\d{4}-\d{2}-\d{2}$", raw_dt_min) else ""

    resultados: dict[str, Any] = {}
    total_novos = 0
    total_atualizados = 0
    total_ignorados_antigos = 0

    for tipo in tipos_validos:
        if req.reiniciar_nsu:
            nsu_atual = "0" if tipo == "NFSE" else "000000000000000"
            max_nsu_atual = "0" if tipo == "NFSE" else "000000000000000"
        elif tipo == "CTE":
            nsu_atual = cert.ult_nsu_cte
            max_nsu_atual = cert.max_nsu_cte
        elif tipo == "NFSE":
            nsu_atual = cert.ult_nsu_nfse
            max_nsu_atual = cert.max_nsu_nfse
        else:
            nsu_atual = cert.ult_nsu_nfe
            max_nsu_atual = cert.max_nsu_nfe

        nsu_inicial_tipo = nsu_atual
        novos_tipo = 0
        atualizados_tipo = 0
        ignorados_antigos_tipo = 0
        ultimo_total_lote = 0
        ultima_data_vista = ""
        c_stat = ""
        x_motivo = ""

        for _ in range(req.max_lotes):
            nsu_anterior = nsu_atual
            try:
                if tipo == "NFSE":
                    ret = consultar_distdfe_nfse_nacional(
                        pfx_bytes=pfx_bytes,
                        senha=senha,
                        cnpj=cert.cnpj,
                        ult_nsu=nsu_atual,
                        ambiente=cert.ambiente,
                    )
                elif tipo == "CTE":
                    ret = consultar_distdfe_cte(
                        pfx_bytes=pfx_bytes,
                        senha=senha,
                        cnpj=cert.cnpj,
                        uf_autor=cert.uf_autor,
                        ult_nsu=nsu_atual,
                        ambiente=cert.ambiente,
                    )
                else:
                    ret = consultar_distdfe_nfe(
                        pfx_bytes=pfx_bytes,
                        senha=senha,
                        cnpj=cert.cnpj,
                        uf_autor=cert.uf_autor,
                        ult_nsu=nsu_atual,
                        ambiente=cert.ambiente,
                    )
            except Exception as exc:
                c_stat = "ERR"
                x_motivo = f"Falha na comunicação SEFAZ ({tipo}): {str(exc)[:180]}"
                break

            c_stat = ret.get("cStat", "")
            x_motivo = ret.get("xMotivo", "")
            ultimo_total_lote = ret.get("total_lote", len(ret.get("docs", [])))
            if ret.get("ultNSU"):
                nsu_atual = ret["ultNSU"]
            if ret.get("maxNSU"):
                max_nsu_atual = ret["maxNSU"]

            for doc_item in ret.get("docs", []):
                if doc_item.get("_evento_cancelamento"):
                    chave_canc = doc_item["chave_acesso"]
                    doc_canc = (
                        db.query(SefazDocumentoDFe)
                        .filter(
                            SefazDocumentoDFe.tenant_id == ctx.tenant_id,
                            SefazDocumentoDFe.chave_acesso == chave_canc,
                        )
                        .first()
                    )
                    if doc_canc:
                        doc_canc.status = "CANCELADA_SEFAZ"
                    # Sinaliza eventual título em aberto vinculado à chave cancelada
                    from ...db.models import Titulo as _Titulo

                    tits_canc = (
                        db.query(_Titulo)
                        .filter(
                            _Titulo.tenant_id == ctx.tenant_id,
                            _Titulo.status.notin_(("PAGO", "CONCILIADO")),
                            _Titulo.observacao.contains(chave_canc),
                        )
                        .all()
                    )
                    alerta_txt = f"[ALERTA SEFAZ: NF-e CANCELADA ({doc_item.get('tp_evento', '110111')})]"
                    for tc in tits_canc:
                        if alerta_txt not in (tc.observacao or ""):
                            tc.observacao = f"{alerta_txt} {tc.observacao or ''}".strip()
                    atualizados_tipo += 1
                    continue

                dt_doc = (doc_item.get("data_emissao") or "").strip()[:10]
                if dt_doc and dt_doc > ultima_data_vista:
                    ultima_data_vista = dt_doc
                if dt_min and dt_doc and dt_doc < dt_min:
                    ignorados_antigos_tipo += 1
                    continue

                existente = (
                    db.query(SefazDocumentoDFe)
                    .filter(
                        SefazDocumentoDFe.tenant_id == ctx.tenant_id,
                        SefazDocumentoDFe.tipo_doc == doc_item["tipo_doc"],
                        SefazDocumentoDFe.chave_acesso == doc_item["chave_acesso"],
                    )
                    .first()
                )
                if existente:
                    # Atualiza se chegou o XML completo (procNFe/procCTe) sobre um resumo (resNFe)
                    existente_xml = existente.xml_completo or ""
                    existente_xml_low = existente_xml[:1500].lower()
                    existente_completo = (
                        "<infnfe" in existente_xml_low
                        or "<infcte" in existente_xml_low
                        or "<infnfse" in existente_xml_low
                        or "<nfse" in existente_xml_low
                    )
                    precisa_atualizar = (
                        len(doc_item["xml_completo"]) > len(existente_xml)
                        or (doc_item["xml_completo_disponivel"] and not existente_completo)
                    )
                    if precisa_atualizar:
                        existente.schema_dfe = doc_item["schema_dfe"]
                        existente.nsu = doc_item["nsu"]
                        existente.numero_doc = doc_item["numero_doc"] or existente.numero_doc
                        existente.cnpj_emitente = doc_item["cnpj_emitente"] or existente.cnpj_emitente
                        existente.nome_emitente = doc_item["nome_emitente"] or existente.nome_emitente
                        existente.data_emissao = doc_item["data_emissao"] or existente.data_emissao
                        existente.valor_total = doc_item["valor_total"] or existente.valor_total
                        existente.xml_completo = doc_item["xml_completo"]
                        atualizados_tipo += 1
                else:
                    db.add(
                        SefazDocumentoDFe(
                            tenant_id=ctx.tenant_id,
                            certificado_id=cert.id,
                            tipo_doc=doc_item["tipo_doc"],
                            schema_dfe=doc_item["schema_dfe"],
                            nsu=doc_item["nsu"],
                            chave_acesso=doc_item["chave_acesso"],
                            numero_doc=doc_item["numero_doc"],
                            cnpj_emitente=doc_item["cnpj_emitente"],
                            nome_emitente=doc_item["nome_emitente"],
                            data_emissao=doc_item["data_emissao"],
                            valor_total=doc_item["valor_total"],
                            xml_completo=doc_item["xml_completo"],
                        )
                    )
                    db.flush()
                    novos_tipo += 1

            # 138 = Documento localizado; 137 = Nenhum documento localizado; 656 = Consumo Indevido
            if tipo == "NFSE":
                if c_stat != "138" or ret.get("total_lote", 0) < 50 or nsu_atual == nsu_anterior:
                    break
            else:
                if c_stat != "138" or (max_nsu_atual and nsu_atual >= max_nsu_atual) or nsu_atual == nsu_anterior:
                    break

        agora_sync = datetime.now(timezone.utc)
        status_str = f"[{c_stat}] {x_motivo}"[:240]
        deve_gravar_cursor = (not req.reiniciar_nsu) or (c_stat == "138")
        if tipo == "CTE":
            if deve_gravar_cursor:
                cert.ult_nsu_cte = nsu_atual or cert.ult_nsu_cte
                cert.max_nsu_cte = max_nsu_atual or cert.max_nsu_cte
            cert.ultima_sync_cte = agora_sync
            cert.ultimo_status_cte = status_str
        elif tipo == "NFSE":
            if deve_gravar_cursor:
                cert.ult_nsu_nfse = nsu_atual or cert.ult_nsu_nfse
                cert.max_nsu_nfse = max_nsu_atual or cert.max_nsu_nfse
            cert.ultima_sync_nfse = agora_sync
            cert.ultimo_status_nfse = status_str
        else:
            if deve_gravar_cursor:
                cert.ult_nsu_nfe = nsu_atual or cert.ult_nsu_nfe
                cert.max_nsu_nfe = max_nsu_atual or cert.max_nsu_nfe
            cert.ultima_sync_nfe = agora_sync
            cert.ultimo_status_nfe = status_str

        if tipo == "NFSE":
            tem_mais_tipo = (
                c_stat == "138"
                and ultimo_total_lote >= 50
                and bool(nsu_atual)
                and nsu_atual != nsu_inicial_tipo
            )
        else:
            tem_mais_tipo = (
                c_stat == "138"
                and bool(max_nsu_atual)
                and nsu_atual < max_nsu_atual
                and nsu_atual != nsu_inicial_tipo
            )

        total_novos += novos_tipo
        total_atualizados += atualizados_tipo
        total_ignorados_antigos += ignorados_antigos_tipo
        resultados[tipo] = {
            "cStat": c_stat,
            "xMotivo": x_motivo,
            "novos": novos_tipo,
            "atualizados": atualizados_tipo,
            "ignorados_antigos": ignorados_antigos_tipo,
            "ult_nsu": nsu_atual,
            "max_nsu": max_nsu_atual,
            "tem_mais": tem_mais_tipo,
            "ultima_data_vista": ultima_data_vista,
        }

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SINCRONIZAR_SEFAZ_DFE",
        "certificados_digitais",
        cert.id,
        dados_depois={
            "novos": total_novos,
            "atualizados": total_atualizados,
            "ignorados_antigos": total_ignorados_antigos,
            "data_emissao_min": dt_min or None,
            "reiniciar_nsu": bool(req.reiniciar_nsu),
            "resultados": resultados,
        },
        ip=extrair_ip(request),
    )
    db.commit()

    return {
        "success": True,
        "novos": total_novos,
        "atualizados": total_atualizados,
        "ignorados_antigos": total_ignorados_antigos,
        "tem_mais": any(v.get("tem_mais") for v in resultados.values()),
        "resultados": resultados,
    }


@router.get("/documentos")
def listar_documentos_sefaz(
    tipo_doc: Optional[str] = Query(None),
    apenas_nao_importados: bool = Query(True),
    data_ini: Optional[str] = Query(None),
    data_fim: Optional[str] = Query(None),
    busca: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    q = db.query(SefazDocumentoDFe).filter(SefazDocumentoDFe.tenant_id == ctx.tenant_id)
    if tipo_doc and tipo_doc.strip().upper() in ("NFE", "CTE", "NFSE"):
        q = q.filter(SefazDocumentoDFe.tipo_doc == tipo_doc.strip().upper())
    if apenas_nao_importados:
        q = q.filter(SefazDocumentoDFe.importado_erp.is_(False))

    di = (data_ini or "").strip()[:10]
    df = (data_fim or "").strip()[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", di):
        q = q.filter(SefazDocumentoDFe.data_emissao.isnot(None), SefazDocumentoDFe.data_emissao != "", SefazDocumentoDFe.data_emissao >= di)
    if re.match(r"^\d{4}-\d{2}-\d{2}$", df):
        q = q.filter(SefazDocumentoDFe.data_emissao.isnot(None), SefazDocumentoDFe.data_emissao != "", SefazDocumentoDFe.data_emissao <= df)

    termo = (busca or "").strip()
    if termo:
        like_pat = f"%{termo}%"
        q = q.filter(
            or_(
                SefazDocumentoDFe.nome_emitente.ilike(like_pat),
                SefazDocumentoDFe.cnpj_emitente.ilike(like_pat),
                SefazDocumentoDFe.numero_doc.ilike(like_pat),
                SefazDocumentoDFe.chave_acesso.ilike(like_pat),
            )
        )

    docs = (
        q.order_by(
            SefazDocumentoDFe.data_emissao.desc(),
            SefazDocumentoDFe.nsu.desc(),
            SefazDocumentoDFe.criado_em.desc(),
        )
        .limit(300)
        .all()
    )
    saida = []
    for d in docs:
        schema_low = (d.schema_dfe or "").lower()
        xml_low = (d.xml_completo or "")[:1500].lower()
        completo = (
            "procnfe" in schema_low
            or "proccte" in schema_low
            or "nfse" in schema_low
            or "<infnfe" in xml_low
            or "<infcte" in xml_low
            or "<infnfse" in xml_low
            or "<nfse" in xml_low
        )
        saida.append({
            "id": d.id,
            "tipo_doc": d.tipo_doc,
            "schema_dfe": d.schema_dfe,
            "nsu": d.nsu,
            "chave_acesso": d.chave_acesso,
            "numero_doc": d.numero_doc or "",
            "cnpj_emitente": d.cnpj_emitente or "",
            "nome_emitente": d.nome_emitente or "",
            "data_emissao": d.data_emissao or "",
            "valor_total": float(to_dec(d.valor_total)),
            "importado_erp": bool(d.importado_erp),
            "manifestado": bool(getattr(d, "manifestado", False)),
            "status": getattr(d, "status", None) or "DISPONIVEL",
            "xml_completo_disponivel": completo,
        })
    return {"success": True, "total": len(saida), "documentos": saida}


@router.post("/documentos/exportar-lote")
def exportar_documentos_sefaz_lote(
    req: SefazIdsRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    ids = [str(i).strip() for i in (req.ids or []) if str(i).strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos 1 documento da SEFAZ.")

    docs = (
        db.query(SefazDocumentoDFe)
        .filter(SefazDocumentoDFe.tenant_id == ctx.tenant_id, SefazDocumentoDFe.id.in_(ids))
        .all()
    )
    return {
        "success": True,
        "arquivos": [
            {
                "id": d.id,
                "tipo_doc": d.tipo_doc,
                "chave_acesso": d.chave_acesso,
                "filename": f"{d.tipo_doc}_{d.chave_acesso}.xml",
                "xml": d.xml_completo,
            }
            for d in docs
        ],
    }


@router.post("/documentos/marcar-importados")
def marcar_documentos_sefaz_importados(
    req: SefazIdsRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    ids = [str(i).strip() for i in (req.ids or []) if str(i).strip()]
    if not ids:
        return {"success": True, "atualizados": 0}

    atualizados = (
        db.query(SefazDocumentoDFe)
        .filter(SefazDocumentoDFe.tenant_id == ctx.tenant_id, SefazDocumentoDFe.id.in_(ids))
        .update({"importado_erp": True}, synchronize_session=False)
    )
    db.commit()
    return {"success": True, "atualizados": atualizados}


class ManifestarDfeRequest(BaseModel):
    chave_acesso: str
    tp_evento: str = "210210"  # 210210=Ciência, 210200=Confirmação, 210220=Desconhecimento, 210240=Não Realizada
    justificativa: str = ""


@router.post("/manifestar")
def manifestar_destinatario_nfe(
    req: ManifestarDfeRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Envia evento de Manifestação do Destinatário (210210/210200/210220/210240) assinado com Certificado A1."""
    from ...core.sefaz_dfe import enviar_manifestacao_destinatario_nfe

    cert = (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == ctx.tenant_id, CertificadoDigital.ativo.is_(True))
        .order_by(CertificadoDigital.criado_em.desc())
        .first()
    )
    if not cert:
        raise HTTPException(status_code=400, detail="Nenhum Certificado Digital A1 ativo configurado.")

    pfx_bytes = descriptografar_bytes(cert.pfx_criptografado)
    senha = descriptografar_texto(cert.senha_criptografada)

    try:
        res = enviar_manifestacao_destinatario_nfe(
            chave_acesso=req.chave_acesso,
            cnpj=cert.cnpj,
            tp_evento=req.tp_evento,
            pfx_bytes=pfx_bytes,
            senha=senha,
            ambiente=cert.ambiente,
            justificativa=req.justificativa,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao transmitir manifestação à SEFAZ: {str(exc)[:200]}") from exc

    chave_num = res["chave_acesso"]
    if res["sucesso"]:
        doc = (
            db.query(SefazDocumentoDFe)
            .filter(SefazDocumentoDFe.tenant_id == ctx.tenant_id, SefazDocumentoDFe.chave_acesso == chave_num)
            .first()
        )
        if doc:
            doc.manifestado = True
            if req.tp_evento == "210220":
                doc.status = "DESCONHECIDA"
            elif req.tp_evento == "210200":
                doc.status = "CONFIRMADA"
            elif req.tp_evento == "210210":
                doc.status = "CIENCIA"
            elif req.tp_evento == "210240":
                doc.status = "NAO_REALIZADA"

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        f"SEFAZ_MANIFESTAR_{req.tp_evento}",
        "sefaz_documentos_dfe",
        chave_num,
        dados_depois=res,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": res["sucesso"], **res}
