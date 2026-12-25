"""Central de Integrações Externas (Pagar.me API v5, Getnet, SEFAZ A1, Vnda)."""

from __future__ import annotations

import base64
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, require_v2_roles
from ...core.sefaz_dfe import criptografar_texto, descriptografar_texto
from ...db.models import (
    CertificadoDigital,
    DreReceitaMensal,
    Empresa,
    ExtratoTransacao,
    IntegracaoExternaConfig,
    PlanoConta,
    Titulo,
    VndaConfig,
)
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/integracoes", tags=["JR FinCloud v2 - Central de Integrações"])

PAGARME_V5_URL = "https://api.pagar.me/core/v5"
PAGARME_V4_URL = "https://api.pagar.me/1"
MICROVIX_WEBAPI_URL = "https://webapi.microvix.com.br/1.0/api/integracao"


def _eh_pagarme_v4(key: str) -> bool:
    return key.strip().lower().startswith("ak_")


class SalvarIntegracaoIn(BaseModel):
    ativo: bool = True
    ambiente: str = Field(default="PRODUCAO", max_length=20)
    api_key: Optional[str] = Field(default=None, max_length=300)
    client_id: Optional[str] = Field(default=None, max_length=160)
    client_secret: Optional[str] = Field(default=None, max_length=300)
    seller_id: Optional[str] = Field(default=None, max_length=120)
    centro_custo_id: Optional[str] = Field(default=None, max_length=36)


class SincronizarPagarmeIn(BaseModel):
    dias_atras: int = Field(default=30, ge=1, le=365)
    dias_frente: int = Field(default=180, ge=0, le=365)
    status_filtro: str = Field(default="TODOS")  # TODOS | waiting_funds | paid


def _mascarar_chave(raw: Optional[str]) -> str:
    if not raw:
        return ""
    s = raw.strip()
    if len(s) <= 8:
        return "••••"
    return f"{s[:7]}••••{s[-4:]}"


def _pagarme_headers(secret_key: str) -> dict[str, str]:
    token = base64.b64encode(f"{secret_key.strip()}:".encode("utf-8")).decode("ascii")
    return {
        "Authorization": f"Basic {token}",
        "Accept": "application/json",
        "User-Agent": "JRFinCloud/2.0",
    }


def _obter_ou_criar_pc_receita(db: Session, tenant_id: str) -> str:
    pc = (
        db.query(PlanoConta)
        .filter(PlanoConta.tenant_id == tenant_id, PlanoConta.codigo == "31101")
        .first()
    )
    if not pc:
        pc = PlanoConta(
            tenant_id=tenant_id,
            codigo="31101",
            nome="31101 - Receita de Vendas / Recebíveis",
            macro_grupo="RECEITA OPERACIONAL",
            tipo="RECEITA",
            dre_grupo="RECEITA_BRUTA",
            ativo=True,
        )
        db.add(pc)
        db.flush()
    return pc.id


@router.get("")
def listar_integracoes(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """Retorna o catálogo de integrações do workspace com status em tempo real (sem expor segredos)."""
    configs = {
        c.provedor.upper(): c
        for c in db.query(IntegracaoExternaConfig)
        .filter(IntegracaoExternaConfig.tenant_id == ctx.tenant_id)
        .all()
    }
    cert = (
        db.query(CertificadoDigital)
        .filter(CertificadoDigital.tenant_id == ctx.tenant_id, CertificadoDigital.ativo.is_(True))
        .first()
    )
    vnda = db.query(VndaConfig).filter(VndaConfig.tenant_id == ctx.tenant_id).first()

    def _serialize_ext(prov: str, nome: str, categoria: str, descricao: str, disponivel: bool = True) -> dict[str, Any]:
        cfg = configs.get(prov)
        chave_mask = ""
        if cfg and cfg.api_key_enc:
            try:
                chave_mask = _mascarar_chave(descriptografar_texto(cfg.api_key_enc))
            except Exception:
                chave_mask = "••••••••"
        return {
            "provedor": prov,
            "nome": nome,
            "categoria": categoria,
            "descricao": descricao,
            "disponivel": disponivel,
            "configurado": bool(cfg and (cfg.api_key_enc or cfg.client_secret_enc)),
            "ativo": bool(cfg.ativo) if cfg else False,
            "ambiente": cfg.ambiente if cfg else "PRODUCAO",
            "chave_mascarada": chave_mask,
            "client_id": cfg.client_id if cfg else "",
            "seller_id": cfg.seller_id if cfg else "",
            "centro_custo_id": cfg.centro_custo_id if cfg else "",
            "ultimo_status": cfg.ultimo_status if cfg else "DESCONECTADO",
            "ultimo_sync_em": cfg.ultimo_sync_em.isoformat() if (cfg and cfg.ultimo_sync_em) else None,
            "ultimo_erro": cfg.ultimo_erro if cfg else None,
            "qtd_ultimo_sync": int(cfg.qtd_ultimo_sync or 0) if cfg else 0,
            "total_ultimo_sync": float(to_dec(cfg.total_ultimo_sync)) if cfg else 0.0,
        }

    return {
        "success": True,
        "integracoes": [
            _serialize_ext(
                "PAGARME",
                "Pagar.me (API v4 & v5)",
                "Adquirente / E-commerce",
                "Sincroniza automaticamente a agenda de recebíveis (payables), taxas MDR e liquidações. Detecta v4 (ak_...) e v5 (sk_...).",
                disponivel=True,
            ),
            _serialize_ext(
                "GETNET",
                "Getnet (Santander)",
                "Adquirente / Maquininhas",
                "Extrato Eletrônico V10.0 ou API OAuth 2.0 (requer habilitação de Conciliação na Getnet).",
                disponivel=True,
            ),
            _serialize_ext(
                "MICROVIX",
                "Linx Microvix (B2C NF-e)",
                "ERP Fiscal / Faturamento",
                "Consulta NF-es emitidas (B2CConsultaNFe) por CNPJ para alimentar o faturamento real da DRE/CFO e cruzar com Pagar.me.",
                disponivel=True,
            ),
            {
                "provedor": "SEFAZ_A1",
                "nome": "SEFAZ DF-e (Certificado A1)",
                "categoria": "Fiscal / NF-e",
                "descricao": "Captura automática de NF-e emitidas contra o CNPJ e manifestação do destinatário.",
                "disponivel": True,
                "configurado": bool(cert),
                "ativo": bool(cert),
                "ambiente": getattr(cert, "ambiente", "PRODUCAO") if cert else "PRODUCAO",
                "chave_mascarada": getattr(cert, "cnpj", "") if cert else "",
                "ultimo_status": "CONECTADO" if cert else "DESCONECTADO",
                "ultimo_sync_em": (
                    (getattr(cert, "ultima_consulta_em", None) or getattr(cert, "atualizado_em", None)).isoformat()
                    if (cert and (getattr(cert, "ultima_consulta_em", None) or getattr(cert, "atualizado_em", None)))
                    else None
                ),
                "ultimo_erro": None,
                "qtd_ultimo_sync": 0,
                "total_ultimo_sync": 0.0,
            },
            {
                "provedor": "VNDA",
                "nome": "Olist Vnda (E-commerce)",
                "categoria": "E-commerce / Auditoria",
                "descricao": "Auditoria de faturas, comissão de plataforma e importação de receitas para o DRE.",
                "disponivel": True,
                "configurado": bool(vnda and getattr(vnda, "api_token_enc", None)),
                "ativo": bool(vnda and getattr(vnda, "ativo", False)),
                "ambiente": "PRODUCAO",
                "chave_mascarada": getattr(vnda, "shop_host", "") or getattr(vnda, "api_url", "") if vnda else "",
                "ultimo_status": "CONECTADO" if (vnda and getattr(vnda, "api_token_enc", None)) else "DESCONECTADO",
                "ultimo_sync_em": (
                    (getattr(vnda, "ultima_sync", None) or getattr(vnda, "atualizado_em", None)).isoformat()
                    if (vnda and (getattr(vnda, "ultima_sync", None) or getattr(vnda, "atualizado_em", None)))
                    else None
                ),
                "ultimo_erro": None,
                "qtd_ultimo_sync": 0,
                "total_ultimo_sync": 0.0,
            },
        ],
    }


@router.put("/{provedor}")
def salvar_integracao(
    provedor: str,
    body: SalvarIntegracaoIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    prov = provedor.strip().upper()
    if prov not in ("PAGARME", "GETNET", "MICROVIX"):
        raise HTTPException(status_code=422, detail=f"Provedor não suportado para configuração direta: {prov}")

    cfg = (
        db.query(IntegracaoExternaConfig)
        .filter(
            IntegracaoExternaConfig.tenant_id == ctx.tenant_id,
            IntegracaoExternaConfig.provedor == prov,
        )
        .first()
    )
    if not cfg:
        cfg = IntegracaoExternaConfig(tenant_id=ctx.tenant_id, provedor=prov)
        db.add(cfg)

    cfg.ativo = bool(body.ativo)
    cfg.ambiente = (body.ambiente or "PRODUCAO").strip().upper()[:20]
    if body.api_key and body.api_key.strip():
        cfg.api_key_enc = criptografar_texto(body.api_key.strip())
    if body.client_id is not None:
        cfg.client_id = body.client_id.strip()[:160] or None
    if body.client_secret and body.client_secret.strip():
        cfg.client_secret_enc = criptografar_texto(body.client_secret.strip())
    if body.seller_id is not None:
        cfg.seller_id = body.seller_id.strip()[:120] or None
    cfg.centro_custo_id = body.centro_custo_id or None
    if cfg.api_key_enc or cfg.client_secret_enc:
        if cfg.ultimo_status == "DESCONECTADO":
            cfg.ultimo_status = "CONFIGURADO"
        cfg.ultimo_erro = None

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_INTEGRACAO",
        "integracoes_externas_config",
        prov,
        dados_depois={"provedor": prov, "ativo": cfg.ativo, "ambiente": cfg.ambiente},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "provedor": prov, "ultimo_status": cfg.ultimo_status}


@router.delete("/{provedor}")
def desconectar_integracao(
    provedor: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR")),
    db: Session = Depends(get_db),
):
    prov = provedor.strip().upper()
    cfg = (
        db.query(IntegracaoExternaConfig)
        .filter(
            IntegracaoExternaConfig.tenant_id == ctx.tenant_id,
            IntegracaoExternaConfig.provedor == prov,
        )
        .first()
    )
    if cfg:
        db.delete(cfg)
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "DESCONECTAR_INTEGRACAO",
            "integracoes_externas_config",
            prov,
            ip=extrair_ip(request),
        )
        db.commit()
    return {"success": True, "provedor": prov}


@router.post("/pagarme/testar")
def testar_conexao_pagarme(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = (
        db.query(IntegracaoExternaConfig)
        .filter(
            IntegracaoExternaConfig.tenant_id == ctx.tenant_id,
            IntegracaoExternaConfig.provedor == "PAGARME",
        )
        .first()
    )
    if not cfg or not cfg.api_key_enc:
        raise HTTPException(status_code=400, detail="Configure a Secret Key (sk_...) da Pagar.me antes de testar.")

    secret = descriptografar_texto(cfg.api_key_enc).strip()
    is_v4 = _eh_pagarme_v4(secret)
    try:
        if is_v4:
            resp = requests.get(
                f"{PAGARME_V4_URL}/payables",
                params={"api_key": secret, "count": 1, "page": 1},
                headers={"Accept": "application/json", "User-Agent": "JRFinCloud/2.0"},
                timeout=15,
            )
        else:
            resp = requests.get(
                f"{PAGARME_V5_URL}/payables",
                params={"size": 1},
                headers=_pagarme_headers(secret),
                timeout=15,
            )
    except requests.RequestException as exc:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = f"Falha de rede ao conectar na Pagar.me: {exc}"[:490]
        db.commit()
        raise HTTPException(status_code=502, detail=cfg.ultimo_erro)

    if resp.status_code == 401:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = "Chave secreta inválida ou sem permissão (HTTP 401)."
        db.commit()
        raise HTTPException(status_code=400, detail=cfg.ultimo_erro)
    if resp.status_code >= 400:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = f"Pagar.me retornou HTTP {resp.status_code}: {resp.text[:240]}"
        db.commit()
        raise HTTPException(status_code=502, detail=cfg.ultimo_erro)

    cfg.ultimo_status = "CONECTADO"
    cfg.ultimo_erro = None
    db.commit()
    versao_txt = "API v4 (ak_...)" if is_v4 else "API v5 (sk_...)"
    return {"success": True, "status": "CONECTADO", "mensagem": f"Conexão com Pagar.me {versao_txt} validada com sucesso!"}


@router.post("/pagarme/sincronizar")
def sincronizar_pagarme_payables(
    body: SincronizarPagarmeIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Sincroniza a agenda de recebíveis da Pagar.me (/core/v5/payables) com deduplicação idempotente."""
    cfg = (
        db.query(IntegracaoExternaConfig)
        .filter(
            IntegracaoExternaConfig.tenant_id == ctx.tenant_id,
            IntegracaoExternaConfig.provedor == "PAGARME",
        )
        .first()
    )
    if not cfg or not cfg.api_key_enc:
        raise HTTPException(status_code=400, detail="Configure a Secret Key (sk_...) da Pagar.me primeiro.")

    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada neste workspace.")

    pc_id = _obter_ou_criar_pc_receita(db, ctx.tenant_id)
    secret = descriptografar_texto(cfg.api_key_enc).strip()
    is_v4 = _eh_pagarme_v4(secret)
    headers = _pagarme_headers(secret)

    hoje = date.today()
    dt_ini_date = hoje - timedelta(days=body.dias_atras)
    dt_fim_date = hoje + timedelta(days=body.dias_frente)
    dt_ini = dt_ini_date.isoformat()
    dt_fim = dt_fim_date.isoformat()

    payables: list[dict[str, Any]] = []
    vistos_py: set[str] = set()
    status_buscas = (
        [body.status_filtro]
        if body.status_filtro in ("waiting_funds", "paid")
        else ["paid", "waiting_funds"]
    )
    try:
        if is_v4:
            # Pagar.me API v4 (GET /1/payables com api_key + page/count)
            # Busca separada para 'paid' (período) e 'waiting_funds' (futuros) para que
            # parcelas futuras de cartão (até 180d) não expulsem cartões já liquidados no período.
            ts_ini_ms = int(datetime(dt_ini_date.year, dt_ini_date.month, dt_ini_date.day, tzinfo=timezone.utc).timestamp() * 1000)
            ts_hoje_ms = int(datetime(hoje.year, hoje.month, hoje.day, tzinfo=timezone.utc).timestamp() * 1000)
            for st_busca in status_buscas:
                ts_ref = ts_ini_ms if st_busca == "paid" else ts_hoje_ms
                for page in range(1, 31):
                    p_v4: dict[str, Any] = {
                        "api_key": secret,
                        "count": 100,
                        "page": page,
                        "status": st_busca,
                        "payment_date": f">={ts_ref}",
                    }
                    resp = requests.get(
                        f"{PAGARME_V4_URL}/payables",
                        params=p_v4,
                        headers={"Accept": "application/json", "User-Agent": "JRFinCloud/2.0"},
                        timeout=25,
                    )
                    if resp.status_code == 401:
                        raise HTTPException(status_code=400, detail="Chave Pagar.me v4 inválida (HTTP 401).")
                    if resp.status_code >= 400:
                        raise HTTPException(status_code=502, detail=f"Pagar.me v4 HTTP {resp.status_code}: {resp.text[:240]}")
                    lote = resp.json()
                    if not isinstance(lote, list) or not lote:
                        break
                    for item in lote:
                        iid = str(item.get("id") or "")
                        if iid and iid not in vistos_py:
                            vistos_py.add(iid)
                            payables.append(item)
                    if len(lote) < 100:
                        break
        else:
            for st_busca in status_buscas:
                params_base: dict[str, Any] = {
                    "payment_date_since": f"{dt_ini if st_busca == 'paid' else hoje.isoformat()}T00:00:00Z",
                    "payment_date_until": f"{hoje.isoformat() if st_busca == 'paid' else dt_fim}T23:59:59Z",
                    "status": st_busca,
                    "size": 100,
                }
                cursor: Optional[str] = None
                for _ in range(30):  # Até 3.000 recebíveis por status
                    p = dict(params_base)
                    if cursor:
                        p["forward_cursor"] = cursor
                    resp = requests.get(f"{PAGARME_V5_URL}/payables", params=p, headers=headers, timeout=25)
                    if resp.status_code == 401:
                        raise HTTPException(status_code=400, detail="Secret Key Pagar.me v5 inválida (HTTP 401).")
                    if resp.status_code >= 400:
                        raise HTTPException(status_code=502, detail=f"Pagar.me v5 HTTP {resp.status_code}: {resp.text[:240]}")
                    data = resp.json() or {}
                    lote = data.get("data") or []
                    if not isinstance(lote, list) or not lote:
                        break
                    for item in lote:
                        iid = str(item.get("id") or "")
                        if iid and iid not in vistos_py:
                            vistos_py.add(iid)
                            payables.append(item)
                    paging = data.get("paging") or {}
                    next_cursor = paging.get("next_cursor") or paging.get("forward_cursor")
                    if not next_cursor or len(lote) < 100:
                        break
                    cursor = str(next_cursor)
    except HTTPException as he:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = str(he.detail)[:490]
        db.commit()
        raise
    except requests.RequestException as exc:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = f"Erro de conexão Pagar.me: {exc}"[:490]
        db.commit()
        raise HTTPException(status_code=502, detail=cfg.ultimo_erro)

    # Deduplicação por numero_tx = PAGARME-{payable_id}
    existentes_map = {
        t.numero_tx: t
        for t in db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.numero_tx.like("PAGARME-%"),
        )
        .all()
    }

    criados = 0
    atualizados = 0
    estornos_lidos = 0
    total_liq = Decimal("0.00")

    for py in payables:
        py_id = str(py.get("id") or "").strip()
        if not py_id:
            continue
        tipo_py = str(py.get("type") or "credit").lower()
        if tipo_py not in ("credit", "refund", "chargeback", "chargeback_refund"):
            continue

        amount_cents = int(py.get("amount") or 0)
        fee_raw_cents = int(py.get("fee") or 0)
        if amount_cents == 0:
            continue

        eh_estorno = tipo_py in ("refund", "chargeback") or amount_cents < 0
        if eh_estorno:
            estornos_lidos += 1
            amt_signed = -abs(amount_cents)
            bruto = (Decimal(amt_signed) / Decimal("100")).quantize(Decimal("0.01"))
            taxa = (Decimal(fee_raw_cents) / Decimal("100")).quantize(Decimal("0.01"))
            liquido = ((Decimal(amt_signed) - Decimal(fee_raw_cents)) / Decimal("100")).quantize(Decimal("0.01"))
        else:
            fee_cents = abs(fee_raw_cents)
            bruto = (Decimal(amount_cents) / Decimal("100")).quantize(Decimal("0.01"))
            taxa = (Decimal(fee_cents) / Decimal("100")).quantize(Decimal("0.01"))
            liquido = max(Decimal("0.00"), bruto - taxa)

        pay_date_raw = str(py.get("payment_date") or py.get("date_created") or py.get("created_at") or hoje.isoformat())[:10]
        try:
            dt_venc = date.fromisoformat(pay_date_raw)
        except ValueError:
            dt_venc = hoje
        if dt_venc > dt_fim_date:
            continue
        created_raw = str(py.get("date_created") or py.get("created_at") or pay_date_raw)[:10]
        try:
            dt_emi = date.fromisoformat(created_raw)
        except ValueError:
            dt_emi = dt_venc

        st_py = str(py.get("status") or "waiting_funds").lower()
        is_paid = st_py == "paid"
        parcela = py.get("installment") or 1
        pm_raw = str(py.get("payment_method") or "credit_card").lower()
        forma_base = "PIX" if "pix" in pm_raw else ("CARTAO_DEBITO" if "debit" in pm_raw else "CARTAO_CREDITO")
        forma = ("CHARGEBACK" if tipo_py == "chargeback" else "ESTORNO") if eh_estorno else forma_base
        charge_id = str(py.get("charge_id") or py.get("transaction_id") or "")
        tx_key = f"PAGARME-{py_id}"[:60]

        existente = existentes_map.get(tx_key)
        if existente:
            if is_paid and not existente.conciliado:
                existente.status = "PAGO"
                existente.conciliado = True
                existente.dt_pagamento = dt_venc
                existente.valor_pago = liquido
                atualizados += 1
            total_liq += liquido
            continue

        rotulo_tipo = "CHARGEBACK" if tipo_py == "chargeback" else ("ESTORNO" if eh_estorno else f"Parcela {parcela}")
        tit = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            numero_tx=tx_key,
            tipo_movimento="RECEBER",
            tipo_documento="ESTORNO_ADQUIRENTE" if eh_estorno else "ADQUIRENTE",
            numero_documento=f"PGM-{py_id[-8:]}"[:48],
            favorecido_nome=f"Pagar.me • {rotulo_tipo}",
            favorecido_doc="",
            cod_operacao="PAGARME",
            forma_pgto=forma,
            plano_conta_id=pc_id,
            centro_custo_id=cfg.centro_custo_id,
            dt_emissao=dt_emi,
            dt_competencia=dt_emi,
            dt_vencimento=dt_venc,
            dt_pagamento=dt_venc if is_paid else None,
            valor_bruto=bruto,
            desconto=taxa,
            valor_liquido=liquido,
            valor_pago=liquido if is_paid else Decimal("0.00"),
            status="PAGO" if is_paid else "ABERTO",
            conciliado=is_paid,
            descricao=(
                f"Pagar.me {rotulo_tipo} {forma_base} (Parc. {parcela}) • Charge {charge_id}"
                if eh_estorno
                else f"Pagar.me {forma_base} (Parc. {parcela}) • Charge {charge_id}"
            )[:280],
            observacao=f"Sincronizado via API {'v4' if is_v4 else 'v5'} Pagar.me ({tipo_py}, payable {py_id}, settlement {py.get('settlement_id') or '-'})",
        )
        db.add(tit)
        existentes_map[tx_key] = tit
        criados += 1
        total_liq += liquido

    cfg.ultimo_sync_em = datetime.now(timezone.utc)
    cfg.ultimo_status = "CONECTADO"
    cfg.ultimo_erro = None
    cfg.qtd_ultimo_sync = criados + atualizados
    cfg.total_ultimo_sync = total_liq

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SINCRONIZAR_PAGARME",
        "titulos",
        f"PAGARME:{dt_ini}..{dt_fim}",
        dados_depois={"criados": criados, "atualizados": atualizados, "total_liquido": float(total_liq)},
        ip=extrair_ip(request),
    )
    db.commit()

    return {
        "success": True,
        "lidos": len(payables),
        "criados": criados,
        "atualizados": atualizados,
        "estornos_lidos": estornos_lidos,
        "total_liquido": float(total_liq),
        "mensagem": (
            f"Sincronização Pagar.me concluída: {criados} novo(s), {atualizados} liquidado(s)"
            f"{f', {estornos_lidos} estorno(s)/chargeback(s)' if estornos_lidos else ''} ({len(payables)} lidos na API)."
        ),
    }


class ConciliarRepassesPagarmeIn(BaseModel):
    dias_atras: int = Field(default=30, ge=1, le=180)
    tolerancia_valor: float = Field(default=1.0, ge=0.0, le=50.0)
    tolerancia_dias: int = Field(default=3, ge=0, le=15)


def executar_conciliacao_repasses_pagarme(
    db: Session,
    tenant_id: str,
    usuario: str,
    ip: str,
    *,
    dias_atras: int = 45,
    tolerancia_valor: float = 1.0,
    tolerancia_dias: int = 3,
    aplicar: bool = True,
    silencioso: bool = False,
) -> dict[str, Any]:
    """Motor compartilhado: cruza Transfers da Pagar.me (/1/transfers ou /core/v5/transfers)
    com os créditos 'TED 197.BOAH' / Stone do extrato OFX e dá baixa em lote nos payables."""
    cfg = (
        db.query(IntegracaoExternaConfig)
        .filter(
            IntegracaoExternaConfig.tenant_id == tenant_id,
            IntegracaoExternaConfig.provedor == "PAGARME",
        )
        .first()
    )
    if not cfg or not cfg.api_key_enc or (silencioso and not cfg.ativo):
        if silencioso:
            return {
                "ativo": False,
                "transfers_lidas": 0,
                "teds_conciliadas": 0,
                "payables_baixados": 0,
                "total_conciliado": 0.0,
                "detalhes": [],
                "erro": None,
            }
        raise HTTPException(status_code=400, detail="Configure a chave da Pagar.me antes de conciliar repasses.")

    secret = descriptografar_texto(cfg.api_key_enc).strip()
    is_v4 = _eh_pagarme_v4(secret)
    hoje = date.today()
    dt_ini_date = hoje - timedelta(days=dias_atras)

    transfers: list[dict[str, Any]] = []
    try:
        if is_v4:
            ts_ini_ms = int(datetime(dt_ini_date.year, dt_ini_date.month, dt_ini_date.day, tzinfo=timezone.utc).timestamp() * 1000)
            for page in range(1, 11):
                resp = requests.get(
                    f"{PAGARME_V4_URL}/transfers",
                    params={
                        "api_key": secret,
                        "count": 100,
                        "page": page,
                        "date_created": f">={ts_ini_ms}",
                    },
                    headers={"Accept": "application/json", "User-Agent": "JRFinCloud/2.0"},
                    timeout=20,
                )
                if resp.status_code == 401:
                    raise HTTPException(status_code=400, detail="Chave Pagar.me sem permissão ou inválida (HTTP 401).")
                if resp.status_code >= 400:
                    raise HTTPException(status_code=502, detail=f"Pagar.me transfers HTTP {resp.status_code}: {resp.text[:200]}")
                lote = resp.json()
                if not isinstance(lote, list) or not lote:
                    break
                transfers.extend(lote)
                if len(lote) < 100:
                    break
        else:
            resp = requests.get(
                f"{PAGARME_V5_URL}/transfers",
                params={"created_since": f"{dt_ini_date.isoformat()}T00:00:00Z", "size": 100},
                headers=_pagarme_headers(secret),
                timeout=20,
            )
            if resp.status_code == 401:
                raise HTTPException(status_code=400, detail="Chave Pagar.me v5 inválida (HTTP 401).")
            if resp.status_code >= 400:
                raise HTTPException(status_code=502, detail=f"Pagar.me v5 transfers HTTP {resp.status_code}: {resp.text[:200]}")
            data = resp.json() or {}
            transfers = data.get("data") or []
    except HTTPException as exc:
        if silencioso:
            return {
                "ativo": True,
                "transfers_lidas": 0,
                "teds_conciliadas": 0,
                "payables_baixados": 0,
                "total_conciliado": 0.0,
                "detalhes": [],
                "erro": str(exc.detail)[:200],
            }
        raise
    except requests.RequestException as exc:
        if silencioso:
            return {
                "ativo": True,
                "transfers_lidas": 0,
                "teds_conciliadas": 0,
                "payables_baixados": 0,
                "total_conciliado": 0.0,
                "detalhes": [],
                "erro": f"Falha ao consultar Pagar.me: {exc}"[:200],
            }
        raise HTTPException(status_code=502, detail=f"Falha ao consultar transferências da Pagar.me: {exc}")

    # Créditos OFX não conciliados que parecem repasse Pagar.me / Banco 197 (Stone)
    creditos_ofx = (
        db.query(ExtratoTransacao)
        .filter(
            ExtratoTransacao.tenant_id == tenant_id,
            ExtratoTransacao.conciliado.is_(False),
            ExtratoTransacao.tipo.in_(("CREDIT", "CREDITO")),
        )
        .all()
    )
    payables_abertos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.cod_operacao == "PAGARME",
            Titulo.conciliado.is_(False),
            Titulo.deleted_at.is_(None),
        )
        .order_by(Titulo.dt_vencimento.asc())
        .all()
    )

    tol_v = to_dec(tolerancia_valor)
    tol_d = int(tolerancia_dias)
    usados_tx: set[str] = set()
    usados_tit: set[str] = set()
    conciliados: list[dict[str, Any]] = []
    transfers_lista: list[dict[str, Any]] = []
    total_conciliado = Decimal("0.00")
    total_payables_baixados = 0

    # Também busca payables PAGARME já pagos no período para carimbar a referência [OFX|...]
    payables_pagos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.cod_operacao == "PAGARME",
            Titulo.conciliado.is_(True),
            Titulo.deleted_at.is_(None),
            Titulo.dt_vencimento >= dt_ini_date - timedelta(days=5),
        )
        .all()
        if aplicar
        else []
    )

    for tr in transfers:
        st = str(tr.get("status") or "").lower()
        if st not in ("transferred", "paid", "pending_transfer"):
            continue
        amt_c = int(tr.get("amount") or 0)
        fee_c = abs(int(tr.get("fee") or 0))
        if amt_c <= 0:
            continue
        val_bruto_tr = (Decimal(amt_c) / Decimal("100")).quantize(Decimal("0.01"))
        val_liq_tr = max(Decimal("0.00"), (Decimal(amt_c - fee_c) / Decimal("100")).quantize(Decimal("0.01")))

        dt_raw = str(tr.get("funding_date") or tr.get("funding_estimated_date") or tr.get("date_created") or tr.get("created_at") or hoje.isoformat())[:10]
        try:
            dt_tr = date.fromisoformat(dt_raw)
        except ValueError:
            dt_tr = hoje

        melhor_tx = None
        melhor_score = None
        for tx in creditos_ofx:
            if tx.id in usados_tx:
                continue
            v_tx = abs(to_dec(tx.valor))
            diff_d = abs((tx.data_movimento - dt_tr).days)
            if diff_d > tol_d:
                continue
            diff_v = min(abs(v_tx - val_bruto_tr), abs(v_tx - val_liq_tr))
            if diff_v > tol_v:
                continue
            memo_up = (tx.memo or "").upper()
            eh_ted197 = any(k in memo_up for k in ("197", "PAGAR", "STONE"))
            score = (0 if eh_ted197 else 1, diff_v, diff_d)
            if melhor_score is None or score < melhor_score:
                melhor_score = score
                melhor_tx = tx

        tr_id_str = str(tr.get("id") or "")
        if not melhor_tx:
            transfers_lista.append({
                "transfer_id": tr_id_str,
                "data_transfer": dt_tr.isoformat(),
                "valor_bruto": float(val_bruto_tr),
                "valor_liquido": float(val_liq_tr),
                "status_pagarme": st,
                "status_ofx": "PENDENTE_OFX",
                "extrato_id": None,
                "data_extrato": None,
                "memo_extrato": None,
                "valor_extrato": None,
            })
            continue

        usados_tx.add(melhor_tx.id)
        if aplicar:
            melhor_tx.conciliado = True
        v_efetivo = abs(to_dec(melhor_tx.valor))
        total_conciliado += v_efetivo
        memo_limpo = (melhor_tx.memo or "TED 197").replace("|", " ").strip()[:60]
        tag_ofx = f"[OFX|dt={melhor_tx.data_movimento.isoformat()}|val={float(v_efetivo):.2f}|memo={memo_limpo}|ref=TR-{tr_id_str[-8:]}]"

        baixados_aqui = 0
        acum_pay = Decimal("0.00")
        for tit in payables_abertos:
            if tit.id in usados_tit:
                continue
            if tit.dt_vencimento <= dt_tr + timedelta(days=1):
                v_t = to_dec(tit.valor_liquido)
                if acum_pay + v_t <= v_efetivo + tol_v + Decimal("5.00"):
                    if aplicar:
                        tit.status = "CONCILIADO"
                        tit.conciliado = True
                        tit.dt_pagamento = melhor_tx.data_movimento
                        tit.valor_pago = v_t
                        if "[OFX|" not in (tit.observacao or ""):
                            tit.observacao = f"{tit.observacao or ''} {tag_ofx}".strip()[:500]
                    usados_tit.add(tit.id)
                    acum_pay += v_t
                    baixados_aqui += 1

        if aplicar:
            for tit_p in payables_pagos:
                if "[OFX|" in (tit_p.observacao or ""):
                    continue
                if abs((tit_p.dt_vencimento - dt_tr).days) <= 2:
                    tit_p.observacao = f"{tit_p.observacao or ''} {tag_ofx}".strip()[:500]

        total_payables_baixados += baixados_aqui
        val_esperado_ted = val_bruto_tr if abs(v_efetivo - val_bruto_tr) <= abs(v_efetivo - val_liq_tr) else val_liq_tr
        item_conc = {
            "transfer_id": tr_id_str,
            "data_transfer": dt_tr.isoformat(),
            "valor_transfer": float(val_esperado_ted),
            "valor_liquido": float(val_liq_tr),
            "extrato_id": melhor_tx.id,
            "data_extrato": melhor_tx.data_movimento.isoformat(),
            "memo_extrato": melhor_tx.memo or "",
            "valor_extrato": float(v_efetivo),
            "diferenca": round(float(v_efetivo - val_esperado_ted), 2),
            "payables_baixados": baixados_aqui,
        }
        conciliados.append(item_conc)
        transfers_lista.append({
            "transfer_id": tr_id_str,
            "data_transfer": dt_tr.isoformat(),
            "valor_bruto": float(val_bruto_tr),
            "valor_liquido": float(val_liq_tr),
            "status_pagarme": st,
            "status_ofx": "CONCILIADO",
            "extrato_id": melhor_tx.id,
            "data_extrato": melhor_tx.data_movimento.isoformat(),
            "memo_extrato": melhor_tx.memo or "",
            "valor_extrato": float(v_efetivo),
        })

    if aplicar and conciliados:
        registrar_audit_v2(
            db,
            tenant_id,
            usuario,
            "CONCILIAR_REPASSES_PAGARME",
            "extrato_transacoes",
            conciliados[0]["extrato_id"],
            dados_depois={
                "teds_conciliadas": len(conciliados),
                "payables_baixados": total_payables_baixados,
                "total_conciliado": float(total_conciliado),
            },
            ip=ip,
        )
        db.commit()

    return {
        "ativo": True,
        "transfers_lidas": len(transfers),
        "teds_conciliadas": len(conciliados),
        "payables_baixados": total_payables_baixados,
        "total_conciliado": float(total_conciliado),
        "detalhes": conciliados,
        "transfers_lista": transfers_lista[:100],
        "erro": None,
    }


@router.post("/pagarme/conciliar-repasses")
def conciliar_repasses_pagarme_com_ofx(
    body: ConciliarRepassesPagarmeIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Puxa as Transferências efetivas (GET /1/transfers ou /core/v5/transfers) da Pagar.me e cruza
    no centavo com os créditos 'TED 197.BOAH' / Stone do extrato OFX, dando baixa em lote nos payables."""
    res = executar_conciliacao_repasses_pagarme(
        db=db,
        tenant_id=ctx.tenant_id,
        usuario=ctx.usuario,
        ip=extrair_ip(request),
        dias_atras=body.dias_atras,
        tolerancia_valor=body.tolerancia_valor,
        tolerancia_dias=body.tolerancia_dias,
        aplicar=True,
        silencioso=False,
    )
    teds = res["teds_conciliadas"]
    payables_b = res["payables_baixados"]
    tot = res["total_conciliado"]
    lidas = res["transfers_lidas"]
    return {
        "success": True,
        "transfers_lidas": lidas,
        "teds_conciliadas": teds,
        "payables_baixados": payables_b,
        "total_conciliado": tot,
        "detalhes": res["detalhes"],
        "mensagem": (
            f"Conciliação Pagar.me concluída: {teds} TED(s) 197 conciliada(s) "
            f"({payables_b} recebível(is) baixado(s), total R$ {tot:,.2f})."
            if teds
            else f"{lidas} transferência(s) lida(s) na Pagar.me, mas nenhuma TED pendente no extrato OFX bateu nesta janela."
        ),
    }


# ---------------------------------------------------------------------------
# LINX MICROVIX (WebAPI B2CConsultaNFe) -> Faturamento Real DRE / CFO
# ---------------------------------------------------------------------------

def _chamar_microvix_b2c_nfe(
    user: str,
    password: str,
    chave: str,
    cnpj_emp: str,
    data_ini: str,
    data_fim: str,
) -> list[dict[str, Any]]:
    import json
    import re as _re
    from xml.sax.saxutils import escape as _xml_escape

    cnpj_digits = _re.sub(r"\D+", "", cnpj_emp or "")
    xml_body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        "<LinxMicrovix>"
        f'<Authentication user="{_xml_escape(user)}" password="{_xml_escape(password)}" />'
        "<ResponseFormat>json</ResponseFormat>"
        "<Command>"
        "<Name>B2CConsultaNFe</Name>"
        "<Parameters>"
        f'<Parameter id="chave">{_xml_escape(chave)}</Parameter>'
        f'<Parameter id="cnpjEmp">{_xml_escape(cnpj_digits)}</Parameter>'
        f'<Parameter id="data_inicial">{data_ini}</Parameter>'
        f'<Parameter id="data_fim">{data_fim}</Parameter>'
        '<Parameter id="timestamp">0</Parameter>'
        "</Parameters>"
        "</Command>"
        "</LinxMicrovix>"
    )
    resp = requests.post(
        MICROVIX_WEBAPI_URL,
        data=xml_body.encode("utf-8"),
        headers={"Content-Type": "text/xml; charset=utf-8", "User-Agent": "JRFinCloud/2.0"},
        timeout=20,
    )
    if resp.status_code >= 400:
        raise HTTPException(
            status_code=502,
            detail=f"Linx Microvix retornou HTTP {resp.status_code}: {resp.text[:220]}",
        )
    raw = (resp.text or "").lstrip("\ufeff").strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except Exception:
        m = _re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", raw)
        if not m:
            raise HTTPException(status_code=502, detail=f"Resposta inválida da Linx Microvix: {raw[:220]}")
        parsed = json.loads(m.group(1))

    if isinstance(parsed, dict):
        # Verifica erro explícito da Linx
        if parsed.get("ResponseSuccess") is False or parsed.get("Erro"):
            msg_err = parsed.get("ResponseError") or parsed.get("Erro") or str(parsed)[:200]
            raise HTTPException(status_code=400, detail=f"Linx Microvix recusou a consulta: {msg_err}")
        notas = parsed.get("ResponseData") or parsed.get("data") or parsed.get("notas") or parsed.get("result") or []
    elif isinstance(parsed, list):
        notas = parsed
    else:
        notas = []
    return notas if isinstance(notas, list) else []


def _extrair_resumo_nfe_xml(xml_txt: str) -> dict[str, Any]:
    """Extrai CFOP principal, natOp e vNF do XML da NF-e para classificar venda vs remessa/devolução."""
    import re as _re

    cfops = _re.findall(r"<CFOP>(\d{4})</CFOP>", xml_txt or "", flags=_re.IGNORECASE)
    cfop_p = cfops[0] if cfops else ""
    m_vnf = _re.search(r"<vNF>([0-9.]+)</vNF>", xml_txt or "", flags=_re.IGNORECASE)
    m_vdesc = _re.search(r"<vDesc>([0-9.]+)</vDesc>", xml_txt or "", flags=_re.IGNORECASE)
    m_nat = _re.search(r"<natOp>([^<]+)</natOp>", xml_txt or "", flags=_re.IGNORECASE)
    return {
        "cfop": cfop_p,
        "v_nf": to_dec(m_vnf.group(1)) if m_vnf else Decimal("0.00"),
        "v_desc": to_dec(m_vdesc.group(1)) if m_vdesc else Decimal("0.00"),
        "nat_op": (m_nat.group(1).strip() if m_nat else ""),
    }


@router.post("/microvix/testar")
def testar_conexao_microvix(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Testa as credenciais do WebAPI Linx Microvix (B2CConsultaNFe) nos últimos 2 dias."""
    import re as _re

    cfg = (
        db.query(IntegracaoExternaConfig)
        .filter(
            IntegracaoExternaConfig.tenant_id == ctx.tenant_id,
            IntegracaoExternaConfig.provedor == "MICROVIX",
        )
        .first()
    )
    if not cfg or not cfg.api_key_enc or not cfg.client_id or not cfg.client_secret_enc or not cfg.seller_id:
        raise HTTPException(
            status_code=400,
            detail="Preencha Usuário, Senha, Chave Linx e pelo menos 1 CNPJ antes de testar.",
        )

    chave = descriptografar_texto(cfg.api_key_enc).strip()
    senha = descriptografar_texto(cfg.client_secret_enc).strip()
    cnpjs = [_re.sub(r"\D+", "", c) for c in cfg.seller_id.split(",") if _re.sub(r"\D+", "", c)]
    if not cnpjs:
        raise HTTPException(status_code=400, detail="Informe pelo menos um CNPJ válido (14 dígitos).")

    hoje = date.today()
    dt_ini = (hoje - timedelta(days=2)).isoformat()
    dt_fim = hoje.isoformat()
    try:
        notas = _chamar_microvix_b2c_nfe(cfg.client_id.strip(), senha, chave, cnpjs[0], dt_ini, dt_fim)
    except HTTPException as he:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = str(he.detail)[:490]
        db.commit()
        raise
    except requests.RequestException as exc:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = f"Falha de rede Linx Microvix: {exc}"[:490]
        db.commit()
        raise HTTPException(status_code=502, detail=cfg.ultimo_erro)

    cfg.ultimo_status = "CONECTADO"
    cfg.ultimo_erro = None
    db.commit()
    return {
        "success": True,
        "status": "CONECTADO",
        "mensagem": f"Conexão Linx Microvix validada! CNPJ {cnpjs[0]} retornou {len(notas)} NF-e(s) nos últimos 2 dias.",
    }


class SincronizarMicrovixIn(BaseModel):
    dias_atras: int = Field(default=30, ge=1, le=90)


@router.post("/microvix/sincronizar-nfe")
def sincronizar_microvix_nfe_dre(
    body: SincronizarMicrovixIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Sincroniza NF-es emitidas no Linx Microvix (B2CConsultaNFe) para todos os CNPJs configurados
    e atualiza o faturamento fiscal mensal na DRE / Visão Geral (CFO)."""
    import re as _re

    cfg = (
        db.query(IntegracaoExternaConfig)
        .filter(
            IntegracaoExternaConfig.tenant_id == ctx.tenant_id,
            IntegracaoExternaConfig.provedor == "MICROVIX",
        )
        .first()
    )
    if not cfg or not cfg.api_key_enc or not cfg.client_id or not cfg.client_secret_enc or not cfg.seller_id:
        raise HTTPException(
            status_code=400,
            detail="Configure Usuário, Senha, Chave Linx e CNPJ(s) da Linx Microvix primeiro.",
        )

    chave = descriptografar_texto(cfg.api_key_enc).strip()
    senha = descriptografar_texto(cfg.client_secret_enc).strip()
    cnpjs = [_re.sub(r"\D+", "", c) for c in cfg.seller_id.split(",") if _re.sub(r"\D+", "", c)]
    if not cnpjs:
        raise HTTPException(status_code=400, detail="Informe pelo menos um CNPJ válido.")

    hoje = date.today()
    dt_ini = (hoje - timedelta(days=body.dias_atras)).isoformat()
    dt_fim = hoje.isoformat()

    # Consulta todos os CNPJs em paralelo para evitar timeout no servidor (6x mais rápido)
    from concurrent.futures import ThreadPoolExecutor, as_completed

    agrupado: dict[tuple[str, str], dict[str, Any]] = {}
    total_notas_lidas = 0
    total_vendas_validas = 0
    total_faturado = Decimal("0.00")
    chaves_vistas: set[str] = set()
    cnpjs_ok: list[str] = []
    cnpjs_erros: list[str] = []

    def _buscar_cnpj(cnpj_alvo: str) -> tuple[str, list[dict[str, Any]], Optional[str]]:
        try:
            res = _chamar_microvix_b2c_nfe(cfg.client_id.strip(), senha, chave, cnpj_alvo, dt_ini, dt_fim)
            return cnpj_alvo, res, None
        except HTTPException as he:
            return cnpj_alvo, [], str(he.detail)[:140]
        except Exception as exc:
            return cnpj_alvo, [], str(exc)[:140]

    with ThreadPoolExecutor(max_workers=min(6, len(cnpjs))) as pool:
        futs = [pool.submit(_buscar_cnpj, c) for c in cnpjs]
        for fut in as_completed(futs):
            cnpj, notas, err_msg = fut.result()
            if err_msg:
                cnpjs_erros.append(f"{cnpj[-6:]}: {err_msg}")
                continue
            cnpjs_ok.append(cnpj)
            total_notas_lidas += len(notas)
            for n in notas:
                ch = str(n.get("chave_nfe") or n.get("chaveNFe") or n.get("documento") or "").strip()
                if ch and ch in chaves_vistas:
                    continue
                if ch:
                    chaves_vistas.add(ch)

                dt_raw = str(n.get("data_emissao") or n.get("dhEmi") or hoje.isoformat())[:10]
                comp = dt_raw[:7] if len(dt_raw) >= 7 and dt_raw[4] == "-" else hoje.strftime("%Y-%m")
                xml_txt = str(n.get("xml") or "")
                res_xml = _extrair_resumo_nfe_xml(xml_txt)
                cfop = res_xml["cfop"]

                # Ignora remessas/industrialização/simples remessa (59xx/69xx)
                if cfop and (cfop.startswith("59") or cfop.startswith("69")):
                    continue

                v_nota = to_dec(n.get("valor_nota") or n.get("vNF") or res_xml["v_nf"])
                if v_nota <= 0:
                    continue

                eh_devolucao = cfop.startswith("12") or cfop.startswith("22") or "DEVOLU" in res_xml["nat_op"].upper()
                canal = f"MICROVIX NF-e ({cnpj[-6:]})"
                bucket = agrupado.setdefault(
                    (comp, canal),
                    {"bruta": Decimal("0.00"), "devol": Decimal("0.00"), "qtd": 0},
                )
                if eh_devolucao:
                    bucket["devol"] += v_nota
                else:
                    bucket["bruta"] += v_nota
                    bucket["qtd"] += 1
                    total_vendas_validas += 1
                    total_faturado += v_nota

    if not cnpjs_ok and cnpjs_erros:
        cfg.ultimo_status = "ERRO"
        cfg.ultimo_erro = "; ".join(cnpjs_erros)[:490]
        db.commit()
        raise HTTPException(status_code=502, detail=f"Falha ao consultar Linx Microvix: {cfg.ultimo_erro}")

    canais_atualizados = 0
    for (comp, canal), b in agrupado.items():
        row = (
            db.query(DreReceitaMensal)
            .filter(
                DreReceitaMensal.tenant_id == ctx.tenant_id,
                DreReceitaMensal.competencia == comp,
                DreReceitaMensal.canal_loja == canal,
            )
            .first()
        )
        if not row:
            row = DreReceitaMensal(
                tenant_id=ctx.tenant_id,
                competencia=comp,
                canal_loja=canal,
            )
            db.add(row)
        row.origem = "MICROVIX_NFE"
        row.receita_bruta = b["bruta"]
        row.deducoes_devolucoes = b["devol"]
        row.observacao = f"Sync automático Linx Microvix B2CConsultaNFe ({b['qtd']} NF-e(s), janela {dt_ini}..{dt_fim})"[:300]
        canais_atualizados += 1

    cfg.ultimo_sync_em = datetime.now(timezone.utc)
    cfg.ultimo_status = "CONECTADO"
    cfg.ultimo_erro = None
    cfg.qtd_ultimo_sync = total_vendas_validas
    cfg.total_ultimo_sync = total_faturado

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SINCRONIZAR_MICROVIX_NFE",
        "dre_receitas_mensais",
        f"MICROVIX:{dt_ini}..{dt_fim}",
        dados_depois={
            "cnpjs": len(cnpjs),
            "notas_lidas": total_notas_lidas,
            "vendas_validas": total_vendas_validas,
            "total_faturado": float(total_faturado),
        },
        ip=extrair_ip(request),
    )
    db.commit()

    return {
        "success": True,
        "notas_lidas": total_notas_lidas,
        "vendas_validas": total_vendas_validas,
        "canais_atualizados": canais_atualizados,
        "total_faturado": float(total_faturado),
        "cnpjs_ok": cnpjs_ok,
        "cnpjs_erros": cnpjs_erros,
        "mensagem": (
            f"Linx Microvix sincronizado: {total_vendas_validas} NF-e(s) de venda ({len(cnpjs_ok)}/{len(cnpjs)} CNPJ(s)) "
            f"totalizando R$ {float(total_faturado):,.2f} lançadas na DRE / Visão Geral."
            + (f" (Sem retorno/permissão: {', '.join(cnpjs_erros[:3])})" if cnpjs_erros else "")
        ),
    }
