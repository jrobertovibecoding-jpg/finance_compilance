from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...core import vnda_auditoria as vnda_core
from ...core.auth_v2 import TenantContext, require_v2_roles
from ...core.sefaz_dfe import criptografar_texto, descriptografar_texto
from ...db.models import Empresa, PlanoConta, Titulo, VndaAuditoria, VndaConfig
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/vnda", tags=["Auditoria Olist Vnda"])


class VndaConfigRequest(BaseModel):
    api_url: str = Field(default="https://api.vnda.com.br", max_length=240)
    shop_host: str = Field(default="", max_length=200)
    api_token: Optional[str] = Field(default=None, max_length=500)
    mensalidade_contratada: Decimal = Field(default=Decimal("299.00"), ge=0)
    aliquota_comissao_pct: Decimal = Field(default=Decimal("1.00"), ge=0, le=100)
    base_calculo_frete: str = Field(default="AUTO", pattern="^(AUTO|SEM_FRETE|COM_FRETE)$")
    tolerancia_reais: Decimal = Field(default=Decimal("1.00"), ge=0)


class VndaTestarRequest(BaseModel):
    api_url: Optional[str] = Field(default=None, max_length=240)
    shop_host: Optional[str] = Field(default=None, max_length=200)
    api_token: Optional[str] = Field(default=None, max_length=500)


class VndaReconsultarRequest(BaseModel):
    periodo_inicio: Optional[str] = Field(default=None, max_length=20)
    periodo_fim: Optional[str] = Field(default=None, max_length=20)
    base_calculo_frete: Optional[str] = Field(default=None, pattern="^(AUTO|SEM_FRETE|COM_FRETE)$")


class VndaLancarCpRequest(BaseModel):
    dt_vencimento: Optional[str] = Field(default=None, max_length=20)
    forcar_divergente: bool = False
    observacao: Optional[str] = Field(default=None, max_length=500)


def _limpar_digitos(valor: Optional[str]) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _mascarar_token(token: Optional[str]) -> str:
    t = (token or "").strip()
    if not t:
        return ""
    if len(t) <= 8:
        return "*" * len(t)
    return f"{t[:4]}••••{t[-4:]}"


def _obter_ou_criar_config(db: Session, tenant_id: str) -> VndaConfig:
    cfg = db.query(VndaConfig).filter(VndaConfig.tenant_id == tenant_id).first()
    if cfg:
        return cfg
    cfg = VndaConfig(
        tenant_id=tenant_id,
        api_url="https://api.vnda.com.br",
        shop_host="",
        mensalidade_contratada=Decimal("299.00"),
        aliquota_comissao_pct=Decimal("1.0000"),
        base_calculo_frete="AUTO",
        tolerancia_reais=Decimal("1.00"),
        ativo=True,
    )
    db.add(cfg)
    db.flush()
    return cfg


def _descriptografar_token(cfg: Optional[VndaConfig]) -> str:
    if not cfg or not cfg.api_token_enc:
        return ""
    try:
        return descriptografar_texto(cfg.api_token_enc).strip()
    except Exception:
        return ""


def _config_para_dict(cfg: Optional[VndaConfig]) -> dict[str, Any]:
    token_plain = _descriptografar_token(cfg)
    return {
        "api_url": (cfg.api_url if cfg else "https://api.vnda.com.br") or "https://api.vnda.com.br",
        "shop_host": (cfg.shop_host if cfg else "") or "",
        "tem_token": bool(token_plain),
        "token_mascarado": _mascarar_token(token_plain),
        "mensalidade_contratada": float(cfg.mensalidade_contratada) if cfg else 299.0,
        "aliquota_comissao_pct": float(cfg.aliquota_comissao_pct) if cfg else 1.0,
        "base_calculo_frete": (cfg.base_calculo_frete if cfg else "AUTO") or "AUTO",
        "tolerancia_reais": float(cfg.tolerancia_reais) if cfg else 1.0,
        "ultima_sync": cfg.ultima_sync.isoformat() if cfg and cfg.ultima_sync else None,
        "ultimo_status": cfg.ultimo_status if cfg else None,
        "ativo": bool(cfg.ativo) if cfg else True,
    }


def _auditoria_para_dict(row: VndaAuditoria, incluir_detalhes: bool = True) -> dict[str, Any]:
    detalhes = {}
    if incluir_detalhes and row.detalhes_json:
        try:
            detalhes = json.loads(row.detalhes_json)
        except ValueError:
            detalhes = {}
    return {
        "id": row.id,
        "numero_nfse": row.numero_nfse,
        "chave_nfse": row.chave_nfse,
        "competencia": row.competencia,
        "dt_emissao": row.dt_emissao,
        "periodo_inicio": row.periodo_inicio,
        "periodo_fim": row.periodo_fim,
        "prestador_cnpj": row.prestador_cnpj,
        "prestador_nome": row.prestador_nome,
        "tomador_cnpj": row.tomador_cnpj,
        "mensalidade_nf": float(row.mensalidade_nf or 0),
        "aliquota_nf_pct": float(row.aliquota_nf_pct or 0),
        "comissao_nf": float(row.comissao_nf or 0),
        "valor_nfse": float(row.valor_nfse or 0),
        "valor_liquido_nfse": float(row.valor_liquido_nfse or 0),
        "valor_boleto": float(row.valor_boleto) if row.valor_boleto is not None else None,
        "dt_vencimento_boleto": row.dt_vencimento_boleto,
        "linha_digitavel": row.linha_digitavel,
        "valor_esperado_api": float(row.valor_esperado_api) if row.valor_esperado_api is not None else None,
        "diferenca_nf_boleto": float(row.diferenca_nf_boleto) if row.diferenca_nf_boleto is not None else None,
        "diferenca_nf_api": float(row.diferenca_nf_api) if row.diferenca_nf_api is not None else None,
        "status_auditoria": row.status_auditoria,
        "consultou_api": bool(row.consultou_api),
        "descricao_servico": row.descricao_servico,
        "titulo_id": row.titulo_id,
        "detalhes": detalhes if incluir_detalhes else None,
        "criado_em": row.criado_em.isoformat() if row.criado_em else None,
        "atualizado_em": row.atualizado_em.isoformat() if row.atualizado_em else None,
    }


def _resolver_empresa(db: Session, tenant_id: str, tomador_cnpj: Optional[str]) -> Empresa:
    alvo = _limpar_digitos(tomador_cnpj)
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


def _resolver_plano_conta_ecommerce(db: Session, tenant_id: str) -> Optional[str]:
    for termo in ("%VNDA%", "%OLIST%", "%ECOMMERCE%", "%E-COMMERCE%", "%SOFTWARE%", "%PLATAFORMA%", "%SISTEMA%"):
        pc = (
            db.query(PlanoConta)
            .filter(PlanoConta.tenant_id == tenant_id, PlanoConta.nome.ilike(termo))
            .first()
        )
        if pc:
            return pc.id
    return None


def _parse_data_iso(val: Optional[str], fallback: Optional[date] = None) -> date:
    raw = str(val or "").strip()[:10]
    if raw:
        try:
            return date.fromisoformat(raw)
        except ValueError:
            pass
    return fallback or date.today()


@router.get("/config")
def obter_config_vnda(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    cfg = db.query(VndaConfig).filter(VndaConfig.tenant_id == ctx.tenant_id).first()
    return _config_para_dict(cfg)


@router.post("/config")
def salvar_config_vnda(
    body: VndaConfigRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = _obter_ou_criar_config(db, ctx.tenant_id)
    cfg.api_url = (body.api_url or "https://api.vnda.com.br").strip().rstrip("/")
    cfg.shop_host = (body.shop_host or "").strip()
    if body.api_token is not None and body.api_token.strip():
        cfg.api_token_enc = criptografar_texto(body.api_token.strip())
    cfg.mensalidade_contratada = to_dec(body.mensalidade_contratada)
    cfg.aliquota_comissao_pct = Decimal(str(body.aliquota_comissao_pct))
    cfg.base_calculo_frete = (body.base_calculo_frete or "AUTO").upper()
    cfg.tolerancia_reais = to_dec(body.tolerancia_reais)
    cfg.ativo = True

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_CONFIG_VNDA",
        "vnda_configs",
        cfg.id,
        dados_depois={
            "api_url": cfg.api_url,
            "shop_host": cfg.shop_host,
            "mensalidade_contratada": float(cfg.mensalidade_contratada),
            "aliquota_comissao_pct": float(cfg.aliquota_comissao_pct),
            "base_calculo_frete": cfg.base_calculo_frete,
        },
        ip=extrair_ip(request),
    )
    db.flush()
    resp_data = _config_para_dict(cfg)
    db.commit()
    return resp_data


@router.post("/config/testar")
def testar_config_vnda(
    body: VndaTestarRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = db.query(VndaConfig).filter(VndaConfig.tenant_id == ctx.tenant_id).first()
    api_url = (body.api_url or (cfg.api_url if cfg else "") or "https://api.vnda.com.br").strip().rstrip("/")
    shop_host = (body.shop_host if body.shop_host is not None else (cfg.shop_host if cfg else "")).strip()
    api_token = (body.api_token or "").strip() or _descriptografar_token(cfg)

    res = vnda_core.testar_conexao_vnda_api(api_url=api_url, api_token=api_token, shop_host=shop_host)
    if cfg:
        cfg.ultima_sync = datetime.now(timezone.utc)
        cfg.ultimo_status = str(res.get("mensagem") or "")[:240]
        db.commit()
    return res


@router.post("/auditar")
async def auditar_nfse_vnda_endpoint(
    request: Request,
    nfse_arquivo: Optional[UploadFile] = File(default=None),
    descricao_texto: Optional[str] = Form(default=None),
    boleto_arquivo: Optional[UploadFile] = File(default=None),
    valor_boleto_manual: Optional[str] = Form(default=None),
    dt_vencimento_manual: Optional[str] = Form(default=None),
    linha_digitavel_manual: Optional[str] = Form(default=None),
    periodo_inicio: Optional[str] = Form(default=None),
    periodo_fim: Optional[str] = Form(default=None),
    consultar_api: bool = Form(default=True),
    base_calculo_frete: Optional[str] = Form(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    texto_nf = ""
    nome_arq = ""
    if nfse_arquivo is not None and nfse_arquivo.filename:
        raw_bytes = await nfse_arquivo.read()
        nome_arq = nfse_arquivo.filename
        if nome_arq.lower().endswith(".pdf") or raw_bytes[:4] == b"%PDF":
            try:
                texto_nf = vnda_core.extrair_texto_pdf(raw_bytes)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Falha ao ler PDF da NFS-e: {exc}") from exc
        else:
            texto_nf = raw_bytes.decode("utf-8", errors="replace")
    elif descricao_texto and descricao_texto.strip():
        texto_nf = descricao_texto.strip()
        nome_arq = "texto_colado.txt"
    else:
        raise HTTPException(status_code=400, detail="Envie o PDF/XML da NFS-e ou cole o texto da Descrição do Serviço.")

    try:
        nfse_data = vnda_core.parse_nfse_vnda(texto_nf, filename=nome_arq)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if periodo_inicio and periodo_inicio.strip():
        nfse_data["periodo_inicio"] = periodo_inicio.strip()[:10]
    if periodo_fim and periodo_fim.strip():
        nfse_data["periodo_fim"] = periodo_fim.strip()[:10]

    boleto_bytes: Optional[bytes] = None
    if boleto_arquivo is not None and boleto_arquivo.filename:
        boleto_bytes = await boleto_arquivo.read()

    valor_bol_dec: Optional[Decimal] = None
    if valor_boleto_manual and valor_boleto_manual.strip():
        valor_bol_dec = vnda_core._d(valor_boleto_manual, 2)

    boleto_data = None
    try:
        boleto_data = vnda_core.parse_boleto_pdf(
            pdf_bytes=boleto_bytes,
            linha_digitavel_manual=linha_digitavel_manual,
            valor_manual=valor_bol_dec,
            dt_vencimento_manual=dt_vencimento_manual,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Falha ao ler PDF do boleto: {exc}") from exc

    cfg = db.query(VndaConfig).filter(VndaConfig.tenant_id == ctx.tenant_id).first()
    mens_contr = cfg.mensalidade_contratada if cfg else Decimal("299.00")
    aliq_contr = cfg.aliquota_comissao_pct if cfg else Decimal("1.0000")
    tol_reais = cfg.tolerancia_reais if cfg else Decimal("1.00")
    modo_frete = (base_calculo_frete or (cfg.base_calculo_frete if cfg else "AUTO") or "AUTO").upper()

    api_resumo: Optional[dict[str, Any]] = None
    erro_api: Optional[str] = None
    token_api = _descriptografar_token(cfg)
    if consultar_api:
        if token_api:
            try:
                api_resumo = vnda_core.consultar_pedidos_vnda_api(
                    api_url=cfg.api_url if cfg else "https://api.vnda.com.br",
                    api_token=token_api,
                    shop_host=cfg.shop_host if cfg else "",
                    periodo_inicio=nfse_data["periodo_inicio"],
                    periodo_fim=nfse_data["periodo_fim"],
                )
                if cfg:
                    cfg.ultima_sync = datetime.now(timezone.utc)
                    cfg.ultimo_status = f"OK ({api_resumo['qtd_pedidos_lidos']} pedidos em {nfse_data['periodo_inicio']}..{nfse_data['periodo_fim']})"
            except Exception as exc:
                erro_api = str(exc)
                if cfg:
                    cfg.ultima_sync = datetime.now(timezone.utc)
                    cfg.ultimo_status = f"Erro API: {erro_api}"[:240]
        else:
            erro_api = "API Olist Vnda não configurada (informe o Token Bearer em Configurar API Olist Vnda para cruzar vendas)."

    resultado = vnda_core.auditar_nfse_vnda(
        nfse_data=nfse_data,
        boleto_data=boleto_data,
        api_resumo=api_resumo,
        mensalidade_contratada=mens_contr,
        aliquota_contratada_pct=aliq_contr,
        base_calculo_frete=modo_frete,
        tolerancia_reais=tol_reais,
        erro_api=erro_api,
    )

    num_nf = nfse_data["numero_nfse"]
    row = (
        db.query(VndaAuditoria)
        .filter(VndaAuditoria.tenant_id == ctx.tenant_id, VndaAuditoria.numero_nfse == num_nf)
        .first()
    )
    if not row:
        row = VndaAuditoria(tenant_id=ctx.tenant_id, numero_nfse=num_nf)
        db.add(row)

    formula = nfse_data["formula"]
    row.chave_nfse = nfse_data.get("chave_nfse") or None
    row.competencia = nfse_data.get("competencia") or None
    row.dt_emissao = nfse_data.get("dt_emissao") or None
    row.periodo_inicio = nfse_data.get("periodo_inicio")
    row.periodo_fim = nfse_data.get("periodo_fim")
    row.prestador_cnpj = nfse_data.get("prestador_cnpj") or None
    row.prestador_nome = nfse_data.get("prestador_nome") or None
    row.tomador_cnpj = nfse_data.get("tomador_cnpj") or None
    row.mensalidade_nf = to_dec(formula["mensalidade"])
    row.aliquota_nf_pct = Decimal(str(formula["aliquota_principal_pct"]))
    row.comissao_nf = to_dec(formula["comissao_total_calculada"])
    row.valor_nfse = to_dec(nfse_data["valor_servico"])
    row.valor_liquido_nfse = to_dec(nfse_data["valor_liquido"])
    row.valor_boleto = to_dec(boleto_data["valor"]) if (boleto_data and boleto_data.get("valor") is not None) else None
    row.dt_vencimento_boleto = boleto_data.get("dt_vencimento") if boleto_data else None
    row.linha_digitavel = boleto_data.get("linha_digitavel") if boleto_data else None
    row.valor_esperado_api = to_dec(resultado["valor_esperado_api"]) if resultado["valor_esperado_api"] is not None else None
    row.diferenca_nf_boleto = to_dec(resultado["diferenca_nf_boleto"]) if resultado["diferenca_nf_boleto"] is not None else None
    row.diferenca_nf_api = to_dec(resultado["diferenca_nf_api"]) if resultado["diferenca_nf_api"] is not None else None
    row.status_auditoria = resultado["status_auditoria"]
    row.consultou_api = bool(resultado["consultou_api"])
    row.descricao_servico = nfse_data.get("descricao_servico") or ""
    row.detalhes_json = json.dumps(resultado, ensure_ascii=False)

    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "AUDITAR_NFSE_VNDA",
        "vnda_auditorias",
        row.id,
        dados_depois={
            "numero_nfse": row.numero_nfse,
            "status_auditoria": row.status_auditoria,
            "valor_liquido_nfse": float(row.valor_liquido_nfse),
            "valor_boleto": float(row.valor_boleto) if row.valor_boleto is not None else None,
            "valor_esperado_api": float(row.valor_esperado_api) if row.valor_esperado_api is not None else None,
        },
        ip=extrair_ip(request),
    )
    db.flush()
    resp_data = _auditoria_para_dict(row)
    db.commit()
    return {"auditoria": resp_data}


@router.post("/auditorias/{auditoria_id}/reconsultar-api")
def reconsultar_api_auditoria(
    auditoria_id: str,
    body: VndaReconsultarRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(VndaAuditoria)
        .filter(VndaAuditoria.id == auditoria_id, VndaAuditoria.tenant_id == ctx.tenant_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Auditoria Vnda não encontrada.")

    cfg = db.query(VndaConfig).filter(VndaConfig.tenant_id == ctx.tenant_id).first()
    token_api = _descriptografar_token(cfg)
    if not token_api:
        raise HTTPException(status_code=400, detail="Token Bearer da API Olist Vnda não configurado.")

    p_ini = (body.periodo_inicio or row.periodo_inicio or date.today().replace(day=1).isoformat())[:10]
    p_fim = (body.periodo_fim or row.periodo_fim or date.today().isoformat())[:10]
    modo_frete = (body.base_calculo_frete or (cfg.base_calculo_frete if cfg else "AUTO") or "AUTO").upper()

    det = json.loads(row.detalhes_json) if row.detalhes_json else {}
    nfse_raw = det.get("nfse")
    if nfse_raw:
        # Reconstrói os Decimals da formula/nfse a partir do texto salvo para manter precisão
        nfse_data = vnda_core.parse_nfse_vnda(row.descricao_servico or "", filename=nfse_raw.get("arquivo", ""))
        nfse_data["numero_nfse"] = row.numero_nfse
        nfse_data["chave_nfse"] = row.chave_nfse or ""
        nfse_data["competencia"] = row.competencia or ""
        nfse_data["dt_emissao"] = row.dt_emissao or ""
        nfse_data["valor_servico"] = to_dec(row.valor_nfse)
        nfse_data["valor_liquido"] = to_dec(row.valor_liquido_nfse)
        nfse_data["periodo_inicio"] = p_ini
        nfse_data["periodo_fim"] = p_fim
    else:
        nfse_data = vnda_core.parse_nfse_vnda(row.descricao_servico or "")
        nfse_data["periodo_inicio"] = p_ini
        nfse_data["periodo_fim"] = p_fim

    boleto_data = None
    if row.valor_boleto is not None or row.linha_digitavel or row.dt_vencimento_boleto:
        boleto_data = {
            "valor": to_dec(row.valor_boleto) if row.valor_boleto is not None else None,
            "dt_vencimento": row.dt_vencimento_boleto,
            "linha_digitavel": row.linha_digitavel,
        }

    try:
        api_resumo = vnda_core.consultar_pedidos_vnda_api(
            api_url=cfg.api_url if cfg else "https://api.vnda.com.br",
            api_token=token_api,
            shop_host=cfg.shop_host if cfg else "",
            periodo_inicio=p_ini,
            periodo_fim=p_fim,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao consultar API Olist Vnda: {exc}") from exc

    resultado = vnda_core.auditar_nfse_vnda(
        nfse_data=nfse_data,
        boleto_data=boleto_data,
        api_resumo=api_resumo,
        mensalidade_contratada=cfg.mensalidade_contratada if cfg else Decimal("299.00"),
        aliquota_contratada_pct=cfg.aliquota_comissao_pct if cfg else Decimal("1.0000"),
        base_calculo_frete=modo_frete,
        tolerancia_reais=cfg.tolerancia_reais if cfg else Decimal("1.00"),
    )

    row.periodo_inicio = p_ini
    row.periodo_fim = p_fim
    row.valor_esperado_api = to_dec(resultado["valor_esperado_api"]) if resultado["valor_esperado_api"] is not None else None
    row.diferenca_nf_boleto = to_dec(resultado["diferenca_nf_boleto"]) if resultado["diferenca_nf_boleto"] is not None else None
    row.diferenca_nf_api = to_dec(resultado["diferenca_nf_api"]) if resultado["diferenca_nf_api"] is not None else None
    row.status_auditoria = resultado["status_auditoria"]
    row.consultou_api = True
    row.detalhes_json = json.dumps(resultado, ensure_ascii=False)
    if cfg:
        cfg.ultima_sync = datetime.now(timezone.utc)
        cfg.ultimo_status = f"OK ({api_resumo['qtd_pedidos_lidos']} pedidos em {p_ini}..{p_fim})"

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "RECONSULTAR_API_VNDA",
        "vnda_auditorias",
        row.id,
        dados_depois={"status_auditoria": row.status_auditoria, "diferenca_nf_api": float(row.diferenca_nf_api or 0)},
        ip=extrair_ip(request),
    )
    db.flush()
    resp_data = _auditoria_para_dict(row)
    db.commit()
    return {"auditoria": resp_data}


@router.get("/auditorias")
def listar_auditorias_vnda(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(VndaAuditoria)
        .filter(VndaAuditoria.tenant_id == ctx.tenant_id)
        .order_by(desc(VndaAuditoria.criado_em))
        .all()
    )
    resumo = {
        "total": len(rows),
        "aprovadas": sum(1 for r in rows if r.status_auditoria in ("APROVADO", "APROVADO_SEM_API")),
        "atencao": sum(1 for r in rows if r.status_auditoria == "ATENCAO"),
        "divergentes": sum(1 for r in rows if r.status_auditoria == "DIVERGENTE"),
        "lancadas_cp": sum(1 for r in rows if bool(r.titulo_id)),
    }
    return {
        "auditorias": [_auditoria_para_dict(r, incluir_detalhes=False) for r in rows],
        "resumo": resumo,
    }


@router.get("/auditorias/{auditoria_id}")
def detalhar_auditoria_vnda(
    auditoria_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(VndaAuditoria)
        .filter(VndaAuditoria.id == auditoria_id, VndaAuditoria.tenant_id == ctx.tenant_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Auditoria Vnda não encontrada.")
    return {"auditoria": _auditoria_para_dict(row, incluir_detalhes=True)}


@router.get("/auditorias/{auditoria_id}/relatorio-html", response_class=HTMLResponse)
def relatorio_html_auditoria_vnda(
    auditoria_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONSULTOR")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(VndaAuditoria)
        .filter(VndaAuditoria.id == auditoria_id, VndaAuditoria.tenant_id == ctx.tenant_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Auditoria Vnda não encontrada.")
    html_str = vnda_core.gerar_html_relatorio_auditoria_vnda(_auditoria_para_dict(row, incluir_detalhes=True))
    return HTMLResponse(content=html_str)


@router.post("/auditorias/{auditoria_id}/lancar-cp")
def lancar_auditoria_vnda_no_cp(
    auditoria_id: str,
    body: VndaLancarCpRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(VndaAuditoria)
        .filter(VndaAuditoria.id == auditoria_id, VndaAuditoria.tenant_id == ctx.tenant_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Auditoria Vnda não encontrada.")

    if row.titulo_id:
        existente = (
            db.query(Titulo)
            .filter(Titulo.id == row.titulo_id, Titulo.tenant_id == ctx.tenant_id)
            .first()
        )
        if existente:
            return {"titulo_id": existente.id, "ja_existia": True, "auditoria": _auditoria_para_dict(row)}

    if row.status_auditoria == "DIVERGENTE" and not body.forcar_divergente:
        raise HTTPException(
            status_code=409,
            detail=(
                "Auditoria marcada como DIVERGENTE. Revise as diferenças entre NFS-e, Boleto e API Vnda "
                "ou confirme o lançamento forçado."
            ),
        )

    emp = _resolver_empresa(db, ctx.tenant_id, row.tomador_cnpj)
    pc_id = _resolver_plano_conta_ecommerce(db, ctx.tenant_id)
    dt_emi = _parse_data_iso(row.dt_emissao)
    dt_venc = _parse_data_iso(body.dt_vencimento or row.dt_vencimento_boleto or row.dt_emissao)
    cod_barras = _limpar_digitos(row.linha_digitavel)[:80] or None

    obs_partes = [
        f"Auditoria Olist Vnda: {row.status_auditoria}",
        f"Período vendas: {row.periodo_inicio or '-'} a {row.periodo_fim or '-'}",
        f"Mensalidade R$ {float(row.mensalidade_nf):.2f} + Comissão R$ {float(row.comissao_nf):.2f}",
    ]
    if row.diferenca_nf_boleto is not None:
        obs_partes.append(f"Dif. Boleto: R$ {float(row.diferenca_nf_boleto):+.2f}")
    if row.diferenca_nf_api is not None:
        obs_partes.append(f"Dif. API Vnda: R$ {float(row.diferenca_nf_api):+.2f}")
    if body.observacao and body.observacao.strip():
        obs_partes.append(body.observacao.strip())

    titulo = Titulo(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        plano_conta_id=pc_id,
        tipo_movimento="PAGAR",
        tipo_documento="NFSE",
        numero_documento=str(row.numero_nfse or "VNDA")[:60],
        favorecido_nome=(row.prestador_nome or "VNDA SERVICOS DE TECNOLOGIA DA INFORMACAO LTDA")[:200],
        favorecido_doc=_limpar_digitos(row.prestador_cnpj)[:20] or None,
        dt_emissao=dt_emi,
        dt_vencimento=dt_venc,
        valor_bruto=to_dec(row.valor_nfse),
        valor_liquido=to_dec(row.valor_liquido_nfse),
        status="PENDENTE",
        forma_pgto="BOLETO" if cod_barras or row.valor_boleto is not None else "PIX",
        cod_barras=cod_barras,
        descricao=(
            f"[Olist Vnda] NFS-e {row.numero_nfse} ({row.competencia or row.periodo_inicio or ''}) "
            f"• Mensalidade + Comissão Vendas"
        )[:500],
        observacao=" | ".join(obs_partes),
        solicitante="Auditoria Olist Vnda",
    )
    db.add(titulo)
    db.flush()

    row.titulo_id = titulo.id
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LANCAR_VNDA_TITULO",
        "titulos",
        titulo.id,
        dados_depois={
            "auditoria_id": row.id,
            "numero_nfse": row.numero_nfse,
            "valor_liquido": float(titulo.valor_liquido),
            "forcar_divergente": bool(body.forcar_divergente),
        },
        ip=extrair_ip(request),
    )
    db.flush()
    titulo_id_str = titulo.id
    resp_data = _auditoria_para_dict(row)
    db.commit()
    return {"titulo_id": titulo_id_str, "ja_existia": False, "auditoria": resp_data}


@router.delete("/auditorias/{auditoria_id}")
def excluir_auditoria_vnda(
    auditoria_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(VndaAuditoria)
        .filter(VndaAuditoria.id == auditoria_id, VndaAuditoria.tenant_id == ctx.tenant_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Auditoria Vnda não encontrada.")
    num = row.numero_nfse
    db.delete(row)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_AUDITORIA_VNDA",
        "vnda_auditorias",
        auditoria_id,
        dados_antes={"numero_nfse": num},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True}
