"""
Rotas de Billing Recorrente SaaS (Asaas Checkout + Webhook Automático).
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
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


from .superadmin import require_superadmin


@router.post("/reset-demo-comercio")
def resetar_base_e_criar_demo_comercio(
    request: Request,
    response: Response,
    ctx: TenantContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """Remove os workspaces legados (ex: BOAH/LALUA/SOLAR) do usuário OWNER e cria um
    workspace limpo e realista de demonstração ('Mercado & Adega Modelo') pronto para reuniões de venda."""
    from datetime import date, timedelta
    from decimal import Decimal
    from sqlalchemy import text
    from ...core.plan_limits import TEMPLATES_PLANO_CONTAS
    from ...db.models import (
        CentroCusto,
        ContaBancaria,
        DespesaRecorrente,
        Empresa,
        Fornecedor,
        OrcamentoMeta,
        PlanoConta,
        Titulo,
        UsuarioTenantRole,
    )

    if not ctx.usuario:
        raise HTTPException(status_code=401, detail="Usuário não autenticado.")

    # Localiza todos os workspaces onde o usuário é OWNER
    roles_owner = (
        db.query(UsuarioTenantRole)
        .filter(UsuarioTenantRole.usuario_id == ctx.usuario.id, UsuarioTenantRole.role == "OWNER")
        .all()
    )
    tenant_ids_antigos = list({r.tenant_id for r in roles_owner})

    # Tabelas filhas por tenant_id (ordem segura de FK)
    tabelas_filhas = [
        "conciliacao_itens",
        "extrato_transacoes",
        "extratos_bancarios",
        "titulo_aprovacoes",
        "titulo_impostos",
        "titulo_itens",
        "titulo_rateios",
        "documentos_anexos",
        "titulos",
        "despesas_recorrentes",
        "dre_receitas_mensais",
        "orcamento_metas",
        "pedidos_compra",
        "alcada_regras",
        "adiantamento_comprovantes",
        "adiantamentos",
        "faccao_remessa_itens",
        "faccao_remessas",
        "faccao_insumo_depara",
        "faccao_modelos_catalogo",
        "gnre_guias",
        "gnre_microvix_configs",
        "marketing_anexos",
        "marketing_solicitacoes",
        "marketing_configs",
        "sefaz_documentos_dfe",
        "certificados_digitais",
        "integracoes_externas_config",
        "vnda_auditorias",
        "vnda_configs",
        "periodos_contabeis",
        "background_jobs",
        "audit_logs",
        "idempotency_keys",
        "fornecedores",
        "contas_bancarias",
        "centros_custo",
        "plano_contas",
        "empresas",
        "refresh_tokens",
        "usuario_tenant_roles",
    ]
    for tid in tenant_ids_antigos:
        set_rls_context(db, tid)
        for tbl in tabelas_filhas:
            try:
                with db.begin_nested():
                    db.execute(text(f"DELETE FROM {tbl} WHERE tenant_id = :tid"), {"tid": tid})
            except Exception:
                pass
        with db.begin_nested():
            db.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tid})
    db.flush()

    # Cria o novo Workspace Demo realista: Mercado & Adega Modelo
    demo_slug = "mercado-adega-modelo"
    idx = 1
    while db.query(Tenant).filter(Tenant.slug == demo_slug).first():
        idx += 1
        demo_slug = f"mercado-adega-modelo-{idx}"

    novo_tenant = Tenant(
        nome_fantasia="Mercado & Adega Modelo (Demo)",
        slug=demo_slug,
        documento="12345678000199",
        plano="GESTAO_PRO",
        status_assinatura="ACTIVE",
        config_json={"perfil_modulos": "GESTAO_PRO", "demo": True},
    )
    db.add(novo_tenant)
    db.flush()
    set_rls_context(db, novo_tenant.id)

    db.add(
        UsuarioTenantRole(
            tenant_id=novo_tenant.id,
            usuario_id=ctx.usuario.id,
            role="OWNER",
            ativo=True,
        )
    )

    emp = Empresa(
        tenant_id=novo_tenant.id,
        razao_social="MERCADO E ADEGA MODELO LTDA",
        nome_fantasia="Mercado & Adega Modelo",
        cnpj="12345678000199",
        regime_tributario="SIMPLES_NACIONAL",
        cidade="SALVADOR",
        uf="BA",
        cep="40000000",
        ativo=True,
    )
    db.add(emp)
    db.flush()

    cc_loja = CentroCusto(
        tenant_id=novo_tenant.id,
        empresa_id=emp.id,
        codigo="01",
        nome="Loja Principal — Bairro",
        tipo_unidade="LOJA_RUA",
        bloco="LOJAS_CANAIS",
        orcamento_mensal=Decimal("65000.00"),
        ativo=True,
    )
    db.add(cc_loja)
    db.flush()

    # Plano de Contas simples (Receita + Template Mercadinho)
    pc_rec = PlanoConta(
        tenant_id=novo_tenant.id,
        codigo="31101",
        nome="Vendas do Balcão (Dinheiro / PIX / Cartão)",
        macro_grupo="RECEITA OPERACIONAL",
        tipo="RECEITA",
        dre_grupo="RECEITA_BRUTA",
        ativo=True,
    )
    db.add(pc_rec)
    db.flush()

    pc_map: dict[str, PlanoConta] = {}
    for cod, nome, tipo, dre_g in TEMPLATES_PLANO_CONTAS["MERCADINHO"]["contas"]:
        pc = PlanoConta(
            tenant_id=novo_tenant.id,
            codigo=cod,
            nome=nome,
            macro_grupo=dre_g,
            tipo=tipo,
            dre_grupo=dre_g,
            ativo=True,
        )
        db.add(pc)
        db.flush()
        pc_map[cod] = pc

    # Fornecedores realistas
    forns_spec = [
        ("Atacadão Distribuidora Ltda", "11222333000181", "BOLETO"),
        ("Distribuidora de Bebidas Central", "22333444000172", "BOLETO"),
        ("Hortifruti & Frios do Bairro", "33444555000163", "PIX"),
        ("Energia Elétrica Local S/A", "44555666000154", "BOLETO"),
        ("Imobiliária Ponto Comercial", "55666777000145", "PIX"),
        ("Escritório Contábil Parceiro", "66777888000136", "PIX"),
    ]
    for nome_f, cnpj_f, fp_f in forns_spec:
        db.add(
            Fornecedor(
                tenant_id=novo_tenant.id,
                razao_social=nome_f,
                cnpj_cpf=cnpj_f,
                forma_pgto_padrao=fp_f,
                ativo=True,
            )
        )

    hoje = date.today()
    inicio_mes = date(hoje.year, hoje.month, 1)

    # Gastos Fixos recorrentes
    fixas_spec = [
        ("Imobiliária Ponto Comercial", "Aluguel do Ponto", "21302", 10, Decimal("3800.00")),
        ("Energia Elétrica Local S/A", "Energia (Freezers / Câmara Fria)", "21301", 15, Decimal("1450.00")),
        ("Escritório Contábil Parceiro", "Honorários Contábeis", "21306", 20, Decimal("550.00")),
        ("Internet & Telefonia Loja", "Internet Fibra e Telefone", "21306", 12, Decimal("220.00")),
    ]
    for forn_n, desc_f, pc_cod, dia_v, val_f in fixas_spec:
        db.add(
            DespesaRecorrente(
                tenant_id=novo_tenant.id,
                empresa_id=emp.id,
                centro_custo_id=cc_loja.id,
                plano_conta_id=pc_map[pc_cod].id,
                nome=desc_f,
                favorecido_nome=forn_n,
                ccusto_nome=cc_loja.nome,
                dia_vencimento=dia_v,
                valor_estimado=val_f,
                mes_ref=hoje.strftime("%Y-%m"),
                status="PREVISAO",
                ativo=True,
            )
        )

    # Entradas (Vendas do Mês — Fechamento de Caixa realista: ~R$ 86.400,00)
    vendas_demo = [
        (max(inicio_mes, hoje - timedelta(days=14)), "DINHEIRO", Decimal("14200.00"), Decimal("0.00"), True),
        (max(inicio_mes, hoje - timedelta(days=10)), "PIX", Decimal("22800.00"), Decimal("0.00"), True),
        (max(inicio_mes, hoje - timedelta(days=6)), "CARTAO_DEBITO", Decimal("18400.00"), Decimal("274.16"), True),
        (max(inicio_mes, hoje - timedelta(days=2)), "PIX", Decimal("12600.00"), Decimal("0.00"), True),
        (hoje + timedelta(days=1), "CARTAO_DEBITO", Decimal("6400.00"), Decimal("95.36"), False),
        (hoje + timedelta(days=5), "CARTAO_CREDITO", Decimal("12000.00"), Decimal("418.80"), False),
    ]
    tot_rec_pago = Decimal("0.00")
    for idx_v, (dt_v, forma_v, bruto_v, taxa_v, pago_v) in enumerate(vendas_demo, start=1):
        liq_v = bruto_v - taxa_v
        if pago_v:
            tot_rec_pago += liq_v
        db.add(
            Titulo(
                tenant_id=novo_tenant.id,
                empresa_id=emp.id,
                plano_conta_id=pc_rec.id,
                centro_custo_id=cc_loja.id,
                tipo_movimento="RECEBER",
                tipo_documento="CAIXA_DIA",
                numero_documento=f"CX-{dt_v.strftime('%Y%m%d')}-{idx_v:02d}",
                favorecido_nome=f"Fechamento Caixa ({forma_v}) • {dt_v.strftime('%d/%m')}",
                dt_emissao=min(dt_v, hoje),
                dt_competencia=min(dt_v, hoje),
                dt_vencimento=dt_v,
                dt_pagamento=dt_v if pago_v else None,
                valor_bruto=bruto_v,
                desconto=taxa_v,
                valor_liquido=liq_v,
                valor_pago=liq_v if pago_v else Decimal("0.00"),
                forma_pgto=forma_v,
                cod_operacao="CAIXA_LOJA",
                descricao=f"Vendas balcão — {forma_v}",
                status="PAGO" if pago_v else "APROVADO",
                conciliado=pago_v,
            )
        )

    # Despesas do Mês (~R$ 61.950,00 -> Lucro Real ~R$ 23.660,00 / ~27%)
    despesas_demo = [
        ("Atacadão Distribuidora Ltda", "NF-4012", "11301", max(inicio_mes, hoje - timedelta(days=12)), Decimal("22400.00"), "BOLETO", True),
        ("Distribuidora de Bebidas Central", "NF-8821", "11301", max(inicio_mes, hoje - timedelta(days=8)), Decimal("14800.00"), "BOLETO", True),
        ("Hortifruti & Frios do Bairro", "REC-210", "11302", max(inicio_mes, hoje - timedelta(days=5)), Decimal("6450.00"), "PIX", True),
        ("Imobiliária Ponto Comercial", "ALUG-12", "21302", max(inicio_mes, hoje - timedelta(days=10)), Decimal("3800.00"), "PIX", True),
        ("Energia Elétrica Local S/A", "FAT-1226", "21301", max(inicio_mes, hoje - timedelta(days=4)), Decimal("1450.00"), "BOLETO", True),
        ("Folha Equipe Loja (3 colaboradores)", "FOLHA-12", "21303", max(inicio_mes, hoje - timedelta(days=9)), Decimal("6800.00"), "PIX", True),
        ("Escritório Contábil Parceiro", "HON-12", "21306", hoje, Decimal("550.00"), "PIX", False),
        ("Atacadão Distribuidora Ltda", "NF-4098", "11301", hoje, Decimal("2950.00"), "BOLETO", False),
        ("Simples Nacional (Guia DAS)", "DAS-12", "21305", hoje + timedelta(days=3), Decimal("2750.00"), "BOLETO", False),
    ]
    tot_pag_pago = Decimal("0.00")
    for forn_d, doc_d, pc_cod, dt_v, val_d, fp_d, pago_d in despesas_demo:
        if pago_d:
            tot_pag_pago += val_d
        db.add(
            Titulo(
                tenant_id=novo_tenant.id,
                empresa_id=emp.id,
                plano_conta_id=pc_map[pc_cod].id,
                centro_custo_id=cc_loja.id,
                tipo_movimento="PAGAR",
                tipo_documento="NF" if doc_d.startswith("NF") else "BOLETO",
                numero_documento=doc_d,
                favorecido_nome=forn_d,
                dt_emissao=max(inicio_mes, dt_v - timedelta(days=15)),
                dt_competencia=min(dt_v, hoje),
                dt_vencimento=dt_v,
                dt_pagamento=dt_v if pago_d else None,
                valor_bruto=val_d,
                desconto=Decimal("0.00"),
                valor_liquido=val_d,
                valor_pago=val_d if pago_d else Decimal("0.00"),
                forma_pgto=fp_d,
                descricao=f"{forn_d} ({doc_d})",
                status="PAGO" if pago_d else "APROVADO",
                conciliado=pago_d,
            )
        )

    # Calibra a conta bancária para o saldo real de hoje ficar em R$ 28.450,00 (saudável e realista!)
    saldo_alvo_demo = Decimal("28450.00")
    saldo_ini_calc = saldo_alvo_demo - (tot_rec_pago - tot_pag_pago)
    db.add(
        ContaBancaria(
            tenant_id=novo_tenant.id,
            empresa_id=emp.id,
            banco_codigo="341",
            banco_nome="Conta Principal — Movimento Loja",
            agencia="0001",
            conta="12345",
            dac="6",
            saldo_inicial=saldo_ini_calc,
            ativo=True,
        )
    )

    # Metas de Orçamento mensais realistas para as 6 áreas do comércio
    from ...core.orcamento_engine import ORCAMENTO_METAS_PADRAO_BOAH
    for m_def in ORCAMENTO_METAS_PADRAO_BOAH:
        db.add(
            OrcamentoMeta(
                tenant_id=novo_tenant.id,
                ano=hoje.year,
                gestor_area=m_def["gestor_area"],
                grupo_codigo=m_def["grupo_codigo"],
                grupo_nome=m_def["grupo_nome"],
                subcategoria_codigo="",
                tipo_despesa=m_def["tipo_despesa"],
                orcamento_mensal=m_def["orcamento_mensal"],
            )
        )

    # Atualiza refresh token cookie para apontar direto para o novo workspace Demo
    from ...core.auth_v2 import emitir_par_tokens, set_refresh_cookie

    _, novo_raw_refresh, _ = emitir_par_tokens(
        db=db,
        usuario=ctx.usuario,
        tenant_id=novo_tenant.id,
        role="OWNER",
        user_agent=request.headers.get("user-agent", ""),
        ip_origem=extrair_ip(request),
    )
    db.commit()
    set_refresh_cookie(response, novo_raw_refresh)
    return {
        "success": True,
        "tenant_id": novo_tenant.id,
        "nome_fantasia": novo_tenant.nome_fantasia,
        "removidos": len(tenant_ids_antigos),
        "mensagem": "Base limpa com sucesso! Workspace 'Mercado & Adega Modelo (Demo)' criado e pronto para demonstração.",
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
