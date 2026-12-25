"""
Rotas de Billing Recorrente SaaS (Asaas Checkout + Webhook Automático).
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...core.asaas_billing import (
    asaas_configurado,
    asaas_env,
    criar_assinatura_recorrente_asaas,
    criar_ou_buscar_cliente_asaas,
    validar_webhook_token_asaas,
)
from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...core.plan_limits import PERFIS_MODULOS, PLANOS_SAAS, obter_resumo_assinatura
from ...db.models import Tenant
from ...db.session import get_db, set_rls_context
from .deps import extrair_ip, registrar_audit_v2

router = APIRouter(prefix="/billing", tags=["Billing SaaS (Asaas)"])


class CheckoutAsaasIn(BaseModel):
    plano_codigo: str = "PRO"
    billing_type: str = "UNDEFINED"  # UNDEFINED | PIX | BOLETO | CREDIT_CARD


class PerfilModulosIn(BaseModel):
    perfil_modulos: str = "COMERCIO_BAIRRO"


@router.put("/perfil-modulos")
def salvar_perfil_modulos_tenant(
    body: PerfilModulosIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR")),
    db: Session = Depends(get_db),
):
    """Define o perfil de visualização de módulos do workspace (Comércio de Bairro, Moda/Confecção ou Completo)."""
    perfil = (body.perfil_modulos or "").strip().upper()
    if perfil not in PERFIS_MODULOS:
        raise HTTPException(status_code=422, detail=f"Perfil inválido: {perfil}")
    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Workspace não encontrado.")

    cfg_atual = dict(tenant.config_json) if isinstance(tenant.config_json, dict) else {}
    anterior = cfg_atual.get("perfil_modulos", "EMPRESARIAL_COMPLETO")
    cfg_atual["perfil_modulos"] = perfil
    tenant.config_json = cfg_atual

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "ALTERAR_PERFIL_MODULOS",
        "tenants",
        tenant.id,
        dados_antes={"perfil_modulos": anterior},
        dados_depois={"perfil_modulos": perfil},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "perfil_modulos": perfil,
        "nome": PERFIS_MODULOS[perfil]["nome"],
    }


@router.get("/status")
def status_billing_asaas(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "asaas_configurado": asaas_configurado(),
        "asaas_env": asaas_env(),
        "assinatura": obter_resumo_assinatura(db, ctx.tenant_id),
    }


@router.post("/checkout")
def iniciar_checkout_asaas(
    body: CheckoutAsaasIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    plano_cod = (body.plano_codigo or "").strip().upper()
    if plano_cod not in PLANOS_SAAS or plano_cod == "TRIAL":
        raise HTTPException(status_code=422, detail="Plano inválido para assinatura paga.")

    if not asaas_configurado():
        raise HTTPException(
            status_code=400,
            detail="Gateway Asaas não configurado. Defina ASAAS_API_KEY e ASAAS_WEBHOOK_TOKEN no Railway.",
        )

    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Workspace não encontrado.")

    cfg = PLANOS_SAAS[plano_cod]
    ext_ref = f"tenant:{tenant.id}:plano:{plano_cod}"
    try:
        customer_id = criar_ou_buscar_cliente_asaas(
            nome=tenant.nome_fantasia,
            cnpj_cpf=tenant.documento or "",
            email=ctx.usuario.email if ctx.usuario else "",
            external_ref=tenant.id,
        )
        sub = criar_assinatura_recorrente_asaas(
            customer_id=customer_id,
            valor_mensal=float(cfg["preco_mensal_brl"]),
            descricao=f"JR FinCloud — Plano {cfg['nome']}",
            external_reference=ext_ref,
            billing_type=body.billing_type,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao criar assinatura no Asaas: {str(exc)[:200]}") from exc

    tenant.asaas_subscription_id = sub["subscription_id"]
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "BILLING_ASAAS_CHECKOUT",
        "tenants",
        tenant.id,
        dados_depois={"plano_solicitado": plano_cod, "subscription_id": sub["subscription_id"]},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "plano_codigo": plano_cod, **sub}


@router.post("/webhook/asaas")
async def webhook_asaas(
    request: Request,
    asaas_access_token: str | None = Header(default=None, alias="asaas-access-token"),
    db: Session = Depends(get_db),
):
    """Recebe eventos de pagamento/assinatura do Asaas e ativa/suspende o tenant automaticamente."""
    if not validar_webhook_token_asaas(asaas_access_token):
        raise HTTPException(status_code=401, detail="Webhook token Asaas inválido ou não configurado.")

    payload: dict[str, Any] = await request.json()
    evento = str(payload.get("event") or "").strip().upper()
    payment = payload.get("payment") or {}
    subscription = payload.get("subscription") or {}
    ext_ref = str(
        payment.get("externalReference")
        or subscription.get("externalReference")
        or payload.get("externalReference")
        or ""
    ).strip()

    # Caso 1: Liquidação automática de Contas a Receber (externalReference = "receber:<tenant_id>:<titulo_id>")
    m_rec = re.match(r"^receber:([a-zA-Z0-9-]+):([a-zA-Z0-9-]+)$", ext_ref)
    if m_rec:
        from datetime import date as _date
        from ...db.models import Titulo as _Titulo
        from .deps import to_dec as _to_dec

        rec_tenant_id, rec_titulo_id = m_rec.group(1), m_rec.group(2)
        set_rls_context(db, rec_tenant_id)
        tit = (
            db.query(_Titulo)
            .filter(
                _Titulo.id == rec_titulo_id,
                _Titulo.tenant_id == rec_tenant_id,
                _Titulo.tipo_movimento == "RECEBER",
            )
            .with_for_update()
            .first()
        )
        if not tit:
            return {"received": True, "ignored": True, "motivo": "recebível não localizado"}
        if evento in ("PAYMENT_RECEIVED", "PAYMENT_CONFIRMED"):
            val_rec = _to_dec(payment.get("value") or tit.valor_liquido)
            tit.status = "PAGO"
            tit.conciliado = True
            tit.dt_pagamento = _date.today()
            tit.valor_pago = val_rec
            registrar_audit_v2(
                db,
                rec_tenant_id,
                None,
                "ASAAS_BAIXA_AUTO_RECEBIVEL",
                "titulos",
                tit.id,
                dados_depois={"evento": evento, "valor_pago": str(val_rec)},
                ip=extrair_ip(request),
            )
            db.commit()
        return {"received": True, "tipo": "RECEBER", "titulo_id": tit.id, "status": tit.status}

    # Caso 2: Assinatura SaaS do tenant (externalReference = "tenant:<tenant_id>:plano:<plano>")
    m = re.match(r"^tenant:([a-zA-Z0-9-]+):plano:([A-Z0-9_]+)$", ext_ref)
    if not m:
        return {"received": True, "ignored": True, "motivo": "externalReference fora do padrão JR FinCloud"}

    tenant_id, plano_cod = m.group(1), m.group(2)
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        return {"received": True, "ignored": True, "motivo": "tenant não localizado"}

    set_rls_context(db, tenant.id)
    status_anterior = tenant.status_assinatura
    plano_anterior = tenant.plano

    if evento in ("PAYMENT_RECEIVED", "PAYMENT_CONFIRMED"):
        tenant.status_assinatura = "ACTIVE"
        if plano_cod in PLANOS_SAAS:
            tenant.plano = plano_cod
    elif evento in ("PAYMENT_OVERDUE",):
        tenant.status_assinatura = "PAST_DUE"
    elif evento in ("PAYMENT_DELETED", "SUBSCRIPTION_DELETED", "SUBSCRIPTION_INACTIVATED", "PAYMENT_REFUNDED"):
        tenant.status_assinatura = "SUSPENDED"

    registrar_audit_v2(
        db,
        tenant.id,
        None,
        f"ASAAS_WEBHOOK_{evento[:40]}",
        "tenants",
        tenant.id,
        dados_antes={"plano": plano_anterior, "status": status_anterior},
        dados_depois={"plano": tenant.plano, "status": tenant.status_assinatura, "evento": evento},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "received": True,
        "tenant_id": tenant.id,
        "evento": evento,
        "plano": tenant.plano,
        "status_assinatura": tenant.status_assinatura,
    }


@router.get("/metricas-saas")
def obter_metricas_saas_dono(
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    """Painel executivo interno de métricas SaaS (MRR, Trials, Ativação e Carteira) restrito ao fundador."""
    from datetime import datetime, timedelta, timezone
    from sqlalchemy import func
    from ...db.models import Titulo
    from .deps import exigir_tenant_autorizado_credencial_global

    exigir_tenant_autorizado_credencial_global(db, ctx.tenant_id, "Métricas SaaS")

    tenants = db.query(Tenant).all()
    agora = datetime.now(timezone.utc)
    em_7d = agora + timedelta(days=7)

    mrr = 0.0
    trials_ativos = 0
    trials_expirando_7d = 0
    pagantes = 0
    inadimplentes = 0
    por_plano: dict[str, int] = {}

    for t in tenants:
        plano = (t.plano or "PRO").upper()
        st = (t.status_assinatura or "ACTIVE").upper()
        por_plano[plano] = por_plano.get(plano, 0) + 1

        if st == "TRIAL":
            trials_ativos += 1
            if t.trial_ends_at:
                exp = t.trial_ends_at if t.trial_ends_at.tzinfo else t.trial_ends_at.replace(tzinfo=timezone.utc)
                if agora <= exp <= em_7d:
                    trials_expirando_7d += 1
        elif st == "ACTIVE" and plano != "TRIAL":
            pagantes += 1
            cfg = PLANOS_SAAS.get(plano, {})
            mrr += float(cfg.get("preco_mensal_brl", 0.0))
        elif st in ("PAST_DUE", "SUSPENDED", "PAST_DUE_BLOCKED"):
            inadimplentes += 1

    tenants_ativados = (
        db.query(func.count(func.distinct(Titulo.tenant_id))).scalar() or 0
    )
    taxa_ativacao = round((tenants_ativados / len(tenants)) * 100.0, 1) if tenants else 0.0

    return {
        "success": True,
        "mrr_estimado_brl": round(mrr, 2),
        "total_tenants": len(tenants),
        "tenants_pagantes": pagantes,
        "trials_ativos": trials_ativos,
        "trials_expirando_7d": trials_expirando_7d,
        "inadimplentes": inadimplentes,
        "tenants_ativados": int(tenants_ativados),
        "taxa_ativacao_pct": taxa_ativacao,
        "por_plano": por_plano,
    }
