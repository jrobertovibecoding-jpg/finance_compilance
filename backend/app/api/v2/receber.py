from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...db.models import CentroCusto, ContaBancaria, Empresa, ExtratoTransacao, PlanoConta, Titulo
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec, validar_periodo_aberto

router = APIRouter(prefix="/receber", tags=["Contas a Receber & Fluxo de Caixa Diário"])

# Tabela de referência MDR contratado (%) por (CANAL, FORMA) para Auditoria Automática de Taxas
MDR_BENCHMARK_PADRAO: dict[tuple[str, str], Decimal] = {
    ("GETNET", "CARTAO_CREDITO"): Decimal("2.49"),
    ("GETNET", "CARTAO_DEBITO"): Decimal("1.19"),
    ("PAGARME", "CARTAO_CREDITO"): Decimal("2.99"),
    ("PAGARME", "CARTAO_DEBITO"): Decimal("1.49"),
    ("STONE", "CARTAO_CREDITO"): Decimal("2.39"),
    ("STONE", "CARTAO_DEBITO"): Decimal("1.09"),
    ("REDE", "CARTAO_CREDITO"): Decimal("2.49"),
    ("REDE", "CARTAO_DEBITO"): Decimal("1.19"),
    ("CIELO", "CARTAO_CREDITO"): Decimal("2.59"),
    ("CIELO", "CARTAO_DEBITO"): Decimal("1.25"),
    ("ECOMMERCE", "CARTAO_CREDITO"): Decimal("3.19"),
    ("LOJA", "PIX"): Decimal("0.00"),
    ("LOJA", "DINHEIRO"): Decimal("0.00"),
    ("ATACADO", "BOLETO"): Decimal("1.50"),
}

# Matriz de PDD (Provisão para Devedores Duvidosos) por faixa de atraso
PDD_MATRIZ: list[tuple[str, str, int, Optional[int], Decimal]] = [
    ("A_VENCER", "A Vencer (Em Dia)", -999999, 0, Decimal("0.00")),
    ("1_30", "1 a 30 dias em atraso", 1, 30, Decimal("0.05")),
    ("31_60", "31 a 60 dias em atraso", 31, 60, Decimal("0.20")),
    ("61_90", "61 a 90 dias em atraso", 61, 90, Decimal("0.50")),
    ("90_MAIS", "Acima de 90 dias", 91, None, Decimal("1.00")),
]


class LancarRecebivelIn(BaseModel):
    cliente_nome: str = Field(..., min_length=2, max_length=200)
    numero_documento: str = Field(default="", max_length=60)
    canal_origem: str = Field(default="LOJA", max_length=40)  # LOJA | ECOMMERCE | GETNET | PAGARME | ATACADO | OUTROS
    forma_pgto: str = Field(default="PIX", max_length=30)  # PIX | CARTAO_CREDITO | CARTAO_DEBITO | BOLETO | DINHEIRO
    valor_bruto: Decimal = Field(..., gt=0)
    taxa_mdr_pct: Decimal = Field(default=Decimal("0.00"), ge=0, le=50)
    parcelas: int = Field(default=1, ge=1, le=24)
    intervalo_dias: int = Field(default=30, ge=1, le=90)
    dt_emissao: Optional[str] = None
    dt_primeiro_vencimento: str = Field(..., min_length=8, max_length=10)
    centro_custo_id: Optional[str] = None
    descricao: str = Field(default="", max_length=300)
    observacao: Optional[str] = Field(default=None, max_length=1000)


class BaixarRecebivelIn(BaseModel):
    dt_pagamento: Optional[str] = None
    valor_pago: Optional[Decimal] = None


class AnteciparRecebiveisIn(BaseModel):
    titulo_ids: List[str] = Field(..., min_length=1)
    data_credito: str = Field(..., min_length=8, max_length=10)
    taxa_antecipacao_pct: Decimal = Field(..., ge=0, le=50)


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


@router.get("/titulos")
def listar_recebiveis(
    status: Optional[str] = Query(default=None),  # ABERTO | PAGO | TODOS
    busca: Optional[str] = Query(default=None),
    canal: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    hoje = date.today()
    em_7d = hoje + timedelta(days=7)
    mes_str = hoje.strftime("%Y-%m")

    rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.deleted_at.is_(None),
            Titulo.status.notin_(("REPROVADO", "CANCELADO")),
        )
        .order_by(Titulo.dt_vencimento.asc())
        .all()
    )
    ccs = {
        c.id: f"{c.codigo} - {c.nome}"
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
        if not (c.codigo and c.codigo.isdigit() and len(c.codigo) == 5)
    }

    kpis = {
        "atrasados": Decimal("0.00"),
        "qtd_atrasados": 0,
        "hoje": Decimal("0.00"),
        "qtd_hoje": 0,
        "prox_7d": Decimal("0.00"),
        "mes": Decimal("0.00"),
        "recebidos_mes": Decimal("0.00"),
        "total_taxas": Decimal("0.00"),
        "total_aberto": Decimal("0.00"),
    }

    itens: list[dict[str, Any]] = []
    q_low = (busca or "").strip().lower()
    canal_up = (canal or "").strip().upper()
    st_up = (status or "TODOS").strip().upper()

    for t in rows:
        is_pago = bool(t.conciliado) or t.status in ("PAGO", "CONCILIADO")
        val_liq = to_dec(t.valor_liquido)
        val_bruto = to_dec(t.valor_bruto)
        val_desc = to_dec(t.desconto)
        kpis["total_taxas"] += val_desc

        if is_pago:
            if (t.dt_pagamento or t.dt_vencimento).strftime("%Y-%m") == mes_str:
                kpis["recebidos_mes"] += to_dec(t.valor_pago) if to_dec(t.valor_pago) > 0 else val_liq
        else:
            kpis["total_aberto"] += val_liq
            if t.dt_vencimento < hoje:
                kpis["atrasados"] += val_liq
                kpis["qtd_atrasados"] += 1
            elif t.dt_vencimento == hoje:
                kpis["hoje"] += val_liq
                kpis["qtd_hoje"] += 1
            if hoje <= t.dt_vencimento <= em_7d:
                kpis["prox_7d"] += val_liq
            if t.dt_vencimento.strftime("%Y-%m") == mes_str:
                kpis["mes"] += val_liq

        if st_up == "ABERTO" and is_pago:
            continue
        if st_up == "PAGO" and not is_pago:
            continue
        if canal_up and canal_up != "TODOS" and (t.cod_operacao or "").upper() != canal_up:
            continue
        if q_low:
            blob = f"{t.favorecido_nome} {t.numero_documento} {t.descricao or ''} {t.forma_pgto or ''} {t.cod_operacao or ''}".lower()
            if q_low not in blob:
                continue

        itens.append({
            "id": t.id,
            "numero_documento": t.numero_documento,
            "cliente_nome": t.favorecido_nome,
            "canal_origem": t.cod_operacao or "LOJA",
            "forma_pgto": t.forma_pgto or "PIX",
            "centro_custo": ccs.get(t.centro_custo_id, "Geral"),
            "dt_emissao": t.dt_emissao.isoformat() if t.dt_emissao else None,
            "dt_vencimento": t.dt_vencimento.isoformat(),
            "dt_pagamento": t.dt_pagamento.isoformat() if t.dt_pagamento else None,
            "valor_bruto": float(val_bruto),
            "desconto_taxa": float(val_desc),
            "valor_liquido": float(val_liq),
            "status": "RECEBIDO" if is_pago else ("ATRASADO" if t.dt_vencimento < hoje else "A_RECEBER"),
            "conciliado": bool(t.conciliado),
            "descricao": t.descricao or "",
            "observacao": t.observacao or "",
        })

    return {
        "success": True,
        "kpis": {k: (int(v) if k.startswith("qtd_") else float(v)) for k, v in kpis.items()},
        "centros_custo": [{"id": k, "nome": v} for k, v in ccs.items()],
        "titulos": itens,
    }


@router.post("/lancar")
def lancar_recebivel(
    body: LancarRecebivelIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada.")

    pc_id = _obter_ou_criar_pc_receita(db, ctx.tenant_id)
    try:
        dt_venc_1 = date.fromisoformat(body.dt_primeiro_vencimento[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="Data de vencimento inválida.")
    validar_periodo_aberto(db, ctx.tenant_id, dt_venc_1)
    try:
        dt_emi = date.fromisoformat(body.dt_emissao[:10]) if body.dt_emissao else date.today()
    except ValueError:
        dt_emi = date.today()

    bruto_tot = to_dec(body.valor_bruto)
    taxa_pct = to_dec(body.taxa_mdr_pct)
    desc_tot = (bruto_tot * taxa_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    liq_tot = max(Decimal("0.00"), bruto_tot - desc_tot)

    n = body.parcelas
    bruto_parc = (bruto_tot / Decimal(n)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    desc_parc = (desc_tot / Decimal(n)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    criados: list[dict[str, Any]] = []
    acum_b = Decimal("0.00")
    acum_d = Decimal("0.00")
    doc_base = (body.numero_documento or f"REC-{dt_emi.strftime('%Y%m%d')}").strip()[:48]

    for i in range(1, n + 1):
        b_i = (bruto_tot - acum_b) if i == n else bruto_parc
        d_i = (desc_tot - acum_d) if i == n else desc_parc
        acum_b += b_i
        acum_d += d_i
        l_i = max(Decimal("0.00"), b_i - d_i)
        dt_v = dt_venc_1 + timedelta(days=body.intervalo_dias * (i - 1))
        num_doc = f"{doc_base} ({i}/{n})" if n > 1 else doc_base

        tit = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            plano_conta_id=pc_id,
            centro_custo_id=body.centro_custo_id or None,
            tipo_movimento="RECEBER",
            tipo_documento="RECEBIVEL",
            numero_documento=num_doc[:60],
            favorecido_nome=body.cliente_nome.strip()[:200],
            dt_emissao=dt_emi,
            dt_vencimento=dt_v,
            valor_bruto=b_i,
            desconto=d_i,
            valor_liquido=l_i,
            forma_pgto=body.forma_pgto.strip().upper()[:30],
            cod_operacao=body.canal_origem.strip().upper()[:40],
            descricao=(body.descricao or f"Recebível {body.canal_origem} ({body.forma_pgto})").strip()[:300],
            observacao=(body.observacao or "").strip() or None,
            status="APROVADO",
        )
        db.add(tit)
        db.flush()
        criados.append({
            "id": tit.id,
            "numero_documento": tit.numero_documento,
            "dt_vencimento": tit.dt_vencimento.isoformat(),
            "valor_bruto": float(b_i),
            "desconto_taxa": float(d_i),
            "valor_liquido": float(l_i),
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LANCAR_RECEBIVEL",
        "titulos",
        criados[0]["id"],
        dados_depois={"qtd_parcelas": n, "valor_bruto": float(bruto_tot), "valor_liquido": float(liq_tot)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "qtd_criados": len(criados), "titulos": criados}


class FechamentoCaixaDiaIn(BaseModel):
    data_caixa: str  # YYYY-MM-DD
    dinheiro: float = Field(default=0.0, ge=0.0)
    pix: float = Field(default=0.0, ge=0.0)
    cartao_debito: float = Field(default=0.0, ge=0.0)
    cartao_credito: float = Field(default=0.0, ge=0.0)
    taxa_debito_pct: float = Field(default=1.49, ge=0.0, le=15.0)
    taxa_credito_pct: float = Field(default=3.49, ge=0.0, le=20.0)
    sangria: float = Field(default=0.0, ge=0.0)
    sangria_descricao: Optional[str] = Field(default="", max_length=200)
    centro_custo_id: Optional[str] = None
    observacao: Optional[str] = Field(default="", max_length=300)


@router.post("/fechamento-caixa-dia", status_code=201)
def fechar_caixa_do_dia(
    body: FechamentoCaixaDiaIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Fechamento rápido de Caixa do Dia para comércios de bairro (Dinheiro + PIX + Débito + Crédito + Sangria).
    Alimenta Contas a Receber, Saldo de Caixa e DRE em 1 clique."""
    try:
        dt_cx = date.fromisoformat(body.data_caixa[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="Data do caixa inválida.")
    validar_periodo_aberto(db, ctx.tenant_id, dt_cx)

    v_din = to_dec(body.dinheiro)
    v_pix = to_dec(body.pix)
    v_deb = to_dec(body.cartao_debito)
    v_cred = to_dec(body.cartao_credito)
    v_sang = to_dec(body.sangria)
    total_bruto = v_din + v_pix + v_deb + v_cred
    if total_bruto <= 0 and v_sang <= 0:
        raise HTTPException(status_code=422, detail="Informe pelo menos um valor de venda ou sangria maior que zero.")

    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada neste workspace.")
    pc_rec_id = _obter_ou_criar_pc_receita(db, ctx.tenant_id)

    ent_specs = [
        ("DINHEIRO", "Vendas em Dinheiro", v_din, Decimal("0.00"), 0, True),
        ("PIX", "Vendas no PIX", v_pix, Decimal("0.00"), 0, True),
        ("CARTAO_DEBITO", "Vendas Cartão Débito", v_deb, to_dec(body.taxa_debito_pct), 1, False),
        ("CARTAO_CREDITO", "Vendas Cartão Crédito", v_cred, to_dec(body.taxa_credito_pct), 30, False),
    ]

    criados_ids: list[str] = []
    tot_taxas = Decimal("0.00")
    tot_liq = Decimal("0.00")
    dt_label = dt_cx.strftime("%d/%m/%Y")

    siglas_forma = {
        "DINHEIRO": "DIN",
        "PIX": "PIX",
        "CARTAO_DEBITO": "DEB",
        "CARTAO_CREDITO": "CRD",
    }
    for forma, rotulo, bruto, taxa_pct, dias_liq, ja_pago in ent_specs:
        if bruto <= 0:
            continue
        desc = (bruto * taxa_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if taxa_pct > 0 else Decimal("0.00")
        liq = max(Decimal("0.00"), bruto - desc)
        dt_venc = dt_cx + timedelta(days=dias_liq)
        sigla_f = siglas_forma.get(forma, forma[:3])
        tit = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            plano_conta_id=pc_rec_id,
            centro_custo_id=body.centro_custo_id or None,
            tipo_movimento="RECEBER",
            tipo_documento="CAIXA_DIA",
            numero_documento=f"CX-{dt_cx.strftime('%Y%m%d')}-{sigla_f}"[:60],
            favorecido_nome=f"{rotulo} • {dt_label}",
            dt_emissao=dt_cx,
            dt_competencia=dt_cx,
            dt_vencimento=dt_venc,
            dt_pagamento=dt_cx if ja_pago else None,
            valor_bruto=bruto,
            desconto=desc,
            valor_liquido=liq,
            valor_pago=liq if ja_pago else Decimal("0.00"),
            forma_pgto=forma,
            cod_operacao="CAIXA_LOJA",
            descricao=f"Fechamento de Caixa {dt_label} — {rotulo}"[:300],
            observacao=(body.observacao or "").strip()[:480] or None,
            status="PAGO" if ja_pago else "APROVADO",
            conciliado=ja_pago,
        )
        db.add(tit)
        db.flush()
        criados_ids.append(tit.id)
        tot_taxas += desc
        tot_liq += liq

    if v_sang > 0:
        pc_sang = (
            db.query(PlanoConta)
            .filter(PlanoConta.tenant_id == ctx.tenant_id, PlanoConta.codigo == "29901")
            .first()
        )
        if not pc_sang:
            pc_sang = PlanoConta(
                tenant_id=ctx.tenant_id,
                codigo="29901",
                nome="Sangria / Retirada de Caixa",
                macro_grupo="RETIRADA_SOCIOS",
                dre_grupo="RETIRADA_SOCIOS",
                tipo="DESPESA",
                ativo=True,
            )
            db.add(pc_sang)
            db.flush()
        pc_desp_id = pc_sang.id
        desc_sang = (body.sangria_descricao or "Sangria / Retirada do Caixa").strip()
        tit_sang = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            plano_conta_id=pc_desp_id,
            centro_custo_id=body.centro_custo_id or None,
            tipo_movimento="PAGAR",
            tipo_documento="SANGRIA_CAIXA",
            numero_documento=f"SANG-{dt_cx.strftime('%Y%m%d')}"[:60],
            favorecido_nome=desc_sang[:200],
            dt_emissao=dt_cx,
            dt_competencia=dt_cx,
            dt_vencimento=dt_cx,
            dt_pagamento=dt_cx,
            valor_bruto=v_sang,
            desconto=Decimal("0.00"),
            valor_liquido=v_sang,
            valor_pago=v_sang,
            forma_pgto="DINHEIRO",
            cod_operacao="CAIXA_LOJA",
            descricao=f"Sangria de Caixa {dt_label} — {desc_sang}"[:300],
            observacao=(body.observacao or "").strip()[:480] or None,
            status="PAGO",
            conciliado=True,
        )
        db.add(tit_sang)
        db.flush()
        criados_ids.append(tit_sang.id)

    resumo = {
        "data_caixa": dt_cx.isoformat(),
        "qtd_lancamentos": len(criados_ids),
        "total_bruto": float(total_bruto),
        "total_taxas": float(tot_taxas),
        "total_liquido": float(tot_liq),
        "sangria": float(v_sang),
    }
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "FECHAMENTO_CAIXA_DIA",
        "titulos",
        criados_ids[0] if criados_ids else dt_cx.isoformat(),
        dados_depois=resumo,
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        **resumo,
        "mensagem": f"Caixa de {dt_label} fechado: R$ {float(total_bruto):,.2f} bruto (líq. R$ {float(tot_liq):,.2f}{f', sangria -R$ {float(v_sang):,.2f}' if v_sang > 0 else ''}).",
    }


@router.post("/{titulo_id}/baixar")
def baixar_recebivel(
    titulo_id: str,
    body: BaixarRecebivelIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tit = (
        db.query(Titulo)
        .filter(Titulo.id == titulo_id, Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "RECEBER")
        .with_for_update()
        .first()
    )
    if not tit:
        raise HTTPException(status_code=404, detail="Recebível não encontrado.")

    dt_pg = date.today()
    if body.dt_pagamento:
        try:
            dt_pg = date.fromisoformat(body.dt_pagamento[:10])
        except ValueError:
            pass
    validar_periodo_aberto(db, ctx.tenant_id, dt_pg)
    validar_periodo_aberto(db, ctx.tenant_id, tit.dt_vencimento)
    val_pg = to_dec(body.valor_pago) if body.valor_pago is not None else to_dec(tit.valor_liquido)

    tit.status = "PAGO"
    tit.dt_pagamento = dt_pg
    tit.valor_pago = val_pg
    db.flush()
    out = {"id": tit.id, "status": "RECEBIDO", "dt_pagamento": dt_pg.isoformat(), "valor_pago": float(val_pg)}
    registrar_audit_v2(
        db, ctx.tenant_id, ctx.usuario, "BAIXAR_RECEBIVEL", "titulos", tit.id, dados_depois=out, ip=extrair_ip(request)
    )
    db.commit()
    return {"success": True, "titulo": out}


class EmitirCobrancaRecebivelIn(BaseModel):
    billing_type: str = "UNDEFINED"  # UNDEFINED | PIX | BOLETO
    cliente_email: Optional[str] = ""


@router.post("/{titulo_id}/emitir-cobranca")
def emitir_cobranca_recebivel(
    titulo_id: str,
    body: EmitirCobrancaRecebivelIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Emite Boleto/PIX registrado via Asaas para um recebível em aberto com baixa automática por webhook."""
    from ...core.asaas_billing import (
        asaas_configurado,
        criar_ou_buscar_cliente_asaas,
        emitir_cobranca_recebivel_asaas,
    )
    from .deps import exigir_tenant_autorizado_credencial_global

    exigir_tenant_autorizado_credencial_global(db, ctx.tenant_id, "Cobrança Asaas")

    if not asaas_configurado():
        raise HTTPException(
            status_code=400,
            detail="Configure ASAAS_API_KEY no Railway para emitir cobranças Boleto/PIX automáticas.",
        )

    tit = (
        db.query(Titulo)
        .filter(Titulo.id == titulo_id, Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "RECEBER")
        .with_for_update()
        .first()
    )
    if not tit:
        raise HTTPException(status_code=404, detail="Recebível não encontrado.")
    if tit.status in ("PAGO", "CONCILIADO"):
        raise HTTPException(status_code=409, detail="Recebível já liquidado.")

    ext_ref = f"receber:{ctx.tenant_id}:{tit.id}"
    try:
        customer_id = criar_ou_buscar_cliente_asaas(
            nome=tit.favorecido_nome or "Cliente",
            cnpj_cpf=tit.favorecido_doc or "",
            email=body.cliente_email or "",
            external_ref=f"cli:{ctx.tenant_id}:{tit.favorecido_doc or tit.id}",
        )
        cob = emitir_cobranca_recebivel_asaas(
            customer_id=customer_id,
            valor=float(to_dec(tit.valor_liquido)),
            vencimento=tit.dt_vencimento.isoformat(),
            descricao=tit.descricao or f"Cobrança Doc {tit.numero_documento}",
            external_reference=ext_ref,
            billing_type=body.billing_type,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao emitir cobrança no Asaas: {str(exc)[:200]}") from exc

    if cob.get("pix_copia_cola"):
        tit.pix_chave = cob["pix_copia_cola"]
    tag_link = f"[Asaas {cob['payment_id']}: {cob['invoice_url']}]"
    if tag_link not in (tit.observacao or ""):
        tit.observacao = f"{tit.observacao or ''} {tag_link}".strip()

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EMITIR_COBRANCA_ASAAS_RECEBIVEL",
        "titulos",
        tit.id,
        dados_depois=cob,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "titulo_id": tit.id, **cob}


@router.get("/regua-cobranca")
def obter_regua_cobranca(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    """Classifica recebíveis em aberto nos marcos da régua (D-3, D0, D+3, D+7, D+15+) com texto pronto para WhatsApp."""
    hoje = date.today()
    abertos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.conciliado.is_(False),
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO")),
        )
        .order_by(Titulo.dt_vencimento.asc())
        .all()
    )

    itens = []
    for t in abertos:
        dias = (hoje - t.dt_vencimento).days  # negativo = a vencer, 0 = hoje, positivo = atrasado
        if dias == -3:
            estagio = "D-3 (Lembrete Preventivo)"
        elif dias == 0:
            estagio = "D0 (Vence Hoje)"
        elif 1 <= dias <= 6:
            estagio = f"D+{dias} (Aviso Amigável)"
        elif 7 <= dias <= 14:
            estagio = f"D+{dias} (Cobrança Formal)"
        elif dias >= 15:
            estagio = f"D+{dias} (Pré-Protesto / Negativação)"
        else:
            continue

        val_f = float(to_dec(t.valor_liquido))
        msg_wa = (
            f"Olá {t.favorecido_nome}, lembrete da fatura {t.numero_documento} "
            f"no valor de R$ {val_f:,.2f} com vencimento em {t.dt_vencimento.strftime('%d/%m/%Y')}."
        )
        itens.append({
            "id": t.id,
            "cliente_nome": t.favorecido_nome,
            "numero_documento": t.numero_documento,
            "vencimento": t.dt_vencimento.isoformat(),
            "valor": val_f,
            "dias_atraso": dias,
            "estagio": estagio,
            "mensagem_whatsapp": msg_wa,
        })

    return {
        "success": True,
        "total_itens": len(itens),
        "valor_total": round(sum(i["valor"] for i in itens), 2),
        "itens": itens,
    }


@router.delete("/{titulo_id}")
def excluir_recebivel(
    titulo_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tit = (
        db.query(Titulo)
        .filter(Titulo.id == titulo_id, Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "RECEBER")
        .with_for_update()
        .first()
    )
    if not tit:
        raise HTTPException(status_code=404, detail="Recebível não encontrado.")
    if bool(tit.conciliado) or tit.status in ("PAGO", "CONCILIADO", "PARCIAL"):
        raise HTTPException(
            status_code=409,
            detail="Recebível já baixado ou conciliado não pode ser excluído.",
        )
    validar_periodo_aberto(db, ctx.tenant_id, tit.dt_vencimento)
    from datetime import timezone
    tit.deleted_at = datetime.now(timezone.utc)
    tit.status = "CANCELADO"
    registrar_audit_v2(db, ctx.tenant_id, ctx.usuario, "EXCLUIR_RECEBIVEL", "titulos", titulo_id, ip=extrair_ip(request))
    db.commit()
    return {"success": True, "id": titulo_id, "soft_deleted": True}


@router.post("/antecipar")
def antecipar_recebiveis(
    body: AnteciparRecebiveisIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Antecipa N parcelas futuras de cartão/recebíveis, aplicando o deságio e movendo o vencimento para a data de crédito."""
    try:
        dt_cred = date.fromisoformat(body.data_credito[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="Data de crédito inválida.")
    validar_periodo_aberto(db, ctx.tenant_id, dt_cred)

    rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO")),
            Titulo.id.in_(body.titulo_ids),
        )
        .with_for_update()
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Nenhum recebível em aberto encontrado para antecipação.")

    taxa = to_dec(body.taxa_antecipacao_pct)
    tot_desagio = Decimal("0.00")
    tot_liquido = Decimal("0.00")

    for t in rows:
        liq_atual = to_dec(t.valor_liquido)
        desagio = (liq_atual * taxa / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        novo_liq = max(Decimal("0.00"), liq_atual - desagio)
        t.desconto = to_dec(t.desconto) + desagio
        t.valor_liquido = novo_liq
        t.dt_vencimento = dt_cred
        obs_ant = f"Antecipado p/ {dt_cred.isoformat()} (taxa {taxa}% = -R$ {desagio:.2f})"
        t.observacao = f"{t.observacao} | {obs_ant}".strip(" |") if t.observacao else obs_ant
        tot_desagio += desagio
        tot_liquido += novo_liq

    db.flush()
    resumo = {
        "qtd_antecipados": len(rows),
        "data_credito": dt_cred.isoformat(),
        "taxa_antecipacao_pct": float(taxa),
        "total_desagio": float(tot_desagio),
        "total_liquido_creditar": float(tot_liquido),
    }
    registrar_audit_v2(
        db, ctx.tenant_id, ctx.usuario, "ANTECIPAR_RECEBIVEIS", "titulos", rows[0].id, dados_depois=resumo, ip=extrair_ip(request)
    )
    db.commit()
    return {"success": True, **resumo}


@router.get("/fluxo-caixa-diario")
def fluxo_caixa_diario(
    dias: int = Query(default=30, ge=7, le=180),
    saldo_inicial: Optional[float] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """Projeção real de Fluxo de Caixa Diário: Saldo Bancário Real Contínuo + Entradas (CR) − Saídas (CP + Recorrências)."""
    from ...db.models import DespesaRecorrente
    from .deps import calcular_saldo_bancario_real

    hoje = date.today()
    dt_fim = hoje + timedelta(days=dias - 1)

    if saldo_inicial is None:
        saldo_base = calcular_saldo_bancario_real(db, ctx.tenant_id)
    else:
        saldo_base = to_dec(saldo_inicial)

    tits = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.deleted_at.is_(None),
            Titulo.status.notin_(("REPROVADO", "CANCELADO")),
            Titulo.dt_vencimento >= hoje,
            Titulo.dt_vencimento <= dt_fim,
        )
        .all()
    )

    # Títulos vencidos ainda em aberto (antes de hoje)
    vencidos_rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.deleted_at.is_(None),
            Titulo.conciliado.is_(False),
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO", "CANCELADO")),
            Titulo.dt_vencimento < hoje,
        )
        .all()
    )
    vencidos_pagar = sum((to_dec(t.valor_liquido) for t in vencidos_rows if t.tipo_movimento == "PAGAR"), Decimal("0.00"))
    vencidos_receber = sum((to_dec(t.valor_liquido) for t in vencidos_rows if t.tipo_movimento == "RECEBER"), Decimal("0.00"))

    por_dia: dict[str, dict[str, Decimal]] = {}
    for offset in range(dias):
        d_iso = (hoje + timedelta(days=offset)).isoformat()
        por_dia[d_iso] = {
            "entradas_prev": Decimal("0.00"),
            "entradas_real": Decimal("0.00"),
            "saidas_prev": Decimal("0.00"),
            "saidas_real": Decimal("0.00"),
        }

    for t in tits:
        d_iso = t.dt_vencimento.isoformat()
        if d_iso not in por_dia:
            continue
        is_pago = bool(t.conciliado) or t.status in ("PAGO", "CONCILIADO")
        v = to_dec(t.valor_pago) if (is_pago and to_dec(t.valor_pago) > 0) else to_dec(t.valor_liquido)
        # Títulos já pagos/conciliados já estão refletidos em saldo_base (evita dupla contagem)
        if t.tipo_movimento == "RECEBER":
            if is_pago:
                por_dia[d_iso]["entradas_real"] += v
            else:
                por_dia[d_iso]["entradas_prev"] += v
        else:
            if is_pago:
                por_dia[d_iso]["saidas_real"] += v
            else:
                por_dia[d_iso]["saidas_prev"] += v

    # Despesas recorrentes ativas projetadas no horizonte
    recorrencias_proj = Decimal("0.00")
    recs = (
        db.query(DespesaRecorrente)
        .filter(DespesaRecorrente.tenant_id == ctx.tenant_id, DespesaRecorrente.ativo.is_(True))
        .all()
    )
    for r in recs:
        val_r = to_dec(getattr(r, "valor_estimado", None) or getattr(r, "valor", 0))
        dia_v = int(getattr(r, "dia_vencimento", 10) or 10)
        if val_r <= 0:
            continue
        for offset in range(dias):
            d_obj = hoje + timedelta(days=offset)
            if d_obj.day == min(dia_v, 28):
                por_dia[d_obj.isoformat()]["saidas_prev"] += val_r
                recorrencias_proj += val_r

    linhas = []
    saldo_corrente = saldo_base
    menor_saldo = saldo_base
    dias_negativos = 0
    tot_ent = Decimal("0.00")
    tot_sai = Decimal("0.00")

    for d_iso, b in por_dia.items():
        ent = b["entradas_prev"]
        sai = b["saidas_prev"]
        saldo_dia = ent - sai
        saldo_corrente += saldo_dia
        tot_ent += ent
        tot_sai += sai
        if saldo_corrente < menor_saldo:
            menor_saldo = saldo_corrente
        if saldo_corrente < 0:
            dias_negativos += 1
        linhas.append({
            "data": d_iso,
            "entradas": float(ent),
            "entradas_realizadas": float(b["entradas_real"]),
            "saidas": float(sai),
            "saidas_pagas": float(b["saidas_real"]),
            "resultado_dia": float(saldo_dia),
            "saldo_acumulado": float(saldo_corrente),
        })

    return {
        "success": True,
        "periodo": {"data_ini": hoje.isoformat(), "data_fim": dt_fim.isoformat(), "dias": dias},
        "resumo": {
            "saldo_inicial": float(saldo_base),
            "total_entradas": float(tot_ent),
            "total_saidas": float(tot_sai),
            "saldo_final_projetado": float(saldo_corrente),
            "menor_saldo": float(menor_saldo),
            "dias_negativos": dias_negativos,
            "vencidos_pagar": float(vencidos_pagar),
            "vencidos_receber": float(vencidos_receber),
            "recorrencias_projetadas": float(recorrencias_proj),
        },
        "linhas": linhas,
    }


# ---------------------------------------------------------------------------
# ONDA 1: AUDITORIA DE ADQUIRENTES (MDR), AGING/PDD, SIMULADOR, IMPORTAÇÃO & OFX
# ---------------------------------------------------------------------------

def _parse_valor_br(raw: Any) -> Decimal:
    if raw is None:
        return Decimal("0.00")
    if isinstance(raw, (int, float, Decimal)):
        return Decimal(str(raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = str(raw).strip()
    if not s:
        return Decimal("0.00")
    s = re.sub(r"[R$\s%]", "", s)
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return Decimal(s).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


def _parse_data_flex(raw: Any) -> Optional[date]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    s = str(raw).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _norm_col(name: Any) -> str:
    s = str(name or "").strip().lower()
    for a, b in (("á", "a"), ("à", "a"), ("ã", "a"), ("â", "a"), ("é", "e"), ("ê", "e"), ("í", "i"), ("ó", "o"), ("ô", "o"), ("õ", "o"), ("ú", "u"), ("ç", "c")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _detectar_forma(txt: str) -> str:
    u = (txt or "").upper()
    if "DEB" in u:
        return "CARTAO_DEBITO"
    if "PIX" in u:
        return "PIX"
    if "BOL" in u:
        return "BOLETO"
    if "DIN" in u:
        return "DINHEIRO"
    return "CARTAO_CREDITO"


@router.post("/importar-adquirente")
async def importar_extrato_adquirente(
    request: Request,
    arquivo: UploadFile = File(...),
    canal_padrao: str = Form("GETNET"),
    centro_custo_id: Optional[str] = Form(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Importa agenda/extrato de recebíveis CSV ou Excel (Getnet, Pagar.me, Stone, Rede, Cielo, Olist/Vnda) com dedup."""
    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada.")
    pc_id = _obter_ou_criar_pc_receita(db, ctx.tenant_id)

    raw_bytes = await arquivo.read()
    nome_arq = (arquivo.filename or "").lower()
    linhas_dict: list[dict[str, Any]] = []

    def _eh_cabecalho_adquirente(cols: list[str]) -> bool:
        joined = " ".join(cols)
        hits = sum(
            1
            for k in ("valor", "bruto", "liquido", "data", "nsu", "bandeira", "parcela", "taxa", "mdr", "estabelecimento", "modalidade", "produto")
            if k in joined
        )
        return hits >= 2

    if nome_arq.endswith((".xlsx", ".xlsm")):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
            ws = wb.active
            rows_iter = list(ws.iter_rows(values_only=True))
            header_idx = 0
            for idx_h, r_h in enumerate(rows_iter[:15]):
                cand = [_norm_col(h) for h in r_h]
                if _eh_cabecalho_adquirente(cand):
                    header_idx = idx_h
                    break
            if len(rows_iter) > header_idx + 1:
                headers = [_norm_col(h) for h in rows_iter[header_idx]]
                for row in rows_iter[header_idx + 1:]:
                    if not any(v is not None and str(v).strip() for v in row):
                        continue
                    linhas_dict.append({headers[i]: row[i] for i in range(min(len(headers), len(row)))})
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"Falha ao ler Excel do adquirente: {exc}")
    else:
        texto = ""
        for enc in ("utf-8-sig", "latin-1", "cp1252"):
            try:
                texto = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if not texto.strip():
            raise HTTPException(status_code=422, detail="Arquivo vazio ou codificação inválida.")
        linhas_raw = texto.splitlines()
        header_idx = 0
        delim = ";"
        for idx_h, ln in enumerate(linhas_raw[:15]):
            d_cand = ";" if ln.count(";") >= ln.count(",") else ","
            cols_cand = [_norm_col(c) for c in ln.split(d_cand)]
            if _eh_cabecalho_adquirente(cols_cand):
                header_idx = idx_h
                delim = d_cand
                break
        texto_limpo = "\n".join(linhas_raw[header_idx:])
        reader = csv.DictReader(io.StringIO(texto_limpo), delimiter=delim)
        for row in reader:
            norm_row = {_norm_col(k): v for k, v in row.items() if k is not None}
            if any(str(v or "").strip() for v in norm_row.values()):
                linhas_dict.append(norm_row)

    if not linhas_dict:
        raise HTTPException(status_code=422, detail="Nenhuma linha válida encontrada no arquivo enviado.")

    def _pegar(r: dict[str, Any], *chaves: str) -> Any:
        for c in chaves:
            if c in r and r[c] not in (None, ""):
                return r[c]
        for k, v in r.items():
            if v not in (None, "") and any(c in k for c in chaves):
                return v
        return None

    existentes = {
        (t.numero_documento or "", t.dt_vencimento.isoformat(), str(to_dec(t.valor_liquido)))
        for t in db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "RECEBER")
        .all()
    }

    canal_u = (canal_padrao or "GETNET").strip().upper()[:40]
    importados = 0
    duplicados = 0
    tot_bruto = Decimal("0.00")
    tot_taxas = Decimal("0.00")
    tot_liq = Decimal("0.00")
    primeiro_id = ""

    for idx, r in enumerate(linhas_dict, start=1):
        dt_venc = _parse_data_flex(_pegar(r, "data_prevista", "vencimento", "data_pagamento", "data_credito", "previsao", "data_repasse"))
        dt_emi = _parse_data_flex(_pegar(r, "data_venda", "data_transacao", "emissao", "data_pedido")) or dt_venc or date.today()
        if not dt_venc:
            dt_venc = dt_emi

        v_bruto = abs(_parse_valor_br(_pegar(r, "valor_bruto", "bruto", "valor_venda", "valor_original", "valor")))
        v_taxa = abs(_parse_valor_br(_pegar(r, "taxa", "mdr", "desconto", "comissao", "tarifa", "desagio")))
        v_liq_raw = _pegar(r, "valor_liquido", "liquido", "valor_repasse", "valor_receber")
        v_liq = abs(_parse_valor_br(v_liq_raw)) if v_liq_raw not in (None, "") else max(Decimal("0.00"), v_bruto - v_taxa)
        if v_bruto <= 0 and v_liq > 0:
            v_bruto = v_liq + v_taxa
        if v_bruto <= 0:
            continue
        if v_taxa <= 0 and v_bruto > v_liq:
            v_taxa = (v_bruto - v_liq).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        nsu = str(_pegar(r, "nsu", "tid", "documento", "pedido", "codigo_transacao", "autorizacao", "codigo_autorizacao", "id") or f"{canal_u}-{dt_venc.strftime('%Y%m%d')}-{idx}").strip()[:60]
        ec_raw = str(_pegar(r, "codigo_estabelecimento", "numero_estabelecimento", "estabelecimento_comercial", "ec", "pv", "filial") or "").strip()
        ec_digits = re.sub(r"\D+", "", ec_raw)
        bandeira_raw = str(_pegar(r, "bandeira", "arranjo", "cartao", "brand") or "").strip().upper()
        modalidade_raw = str(_pegar(r, "modalidade", "forma", "produto", "tipo_pagamento", "tipo_transacao", "meio_captura") or "CARTAO_CREDITO")
        forma = _detectar_forma(f"{modalidade_raw} {bandeira_raw}")
        cliente_base = str(_pegar(r, "estabelecimento", "loja", "nome_fantasia", "cliente") or f"{canal_u} {bandeira_raw or 'RECEBIVEIS'}").strip()
        cliente = f"{cliente_base}{f' • {bandeira_raw}' if bandeira_raw and bandeira_raw not in cliente_base.upper() else ''}"[:200]
        parcela_txt = str(_pegar(r, "parcela", "parcelas", "numero_parcela") or "").strip()
        num_doc = f"{nsu} ({parcela_txt})"[:60] if parcela_txt and "(" not in nsu else nsu

        st_raw = str(_pegar(r, "status", "status_pagamento", "situacao") or "").strip().upper()
        ja_pago = any(k in st_raw for k in ("PAGO", "LIQUID", "CREDITO REALIZ", "EFETIVADO", "PAID"))

        chave_dedup = (num_doc, dt_venc.isoformat(), str(v_liq))
        if chave_dedup in existentes:
            duplicados += 1
            continue
        existentes.add(chave_dedup)

        desc_parts = [f"Importado {canal_u}", forma]
        if bandeira_raw:
            desc_parts.append(bandeira_raw)
        if ec_digits:
            desc_parts.append(f"EC {ec_digits}")

        tit = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            plano_conta_id=pc_id,
            centro_custo_id=centro_custo_id or None,
            tipo_movimento="RECEBER",
            tipo_documento="ADQUIRENTE",
            numero_documento=num_doc,
            favorecido_nome=cliente,
            dt_emissao=dt_emi,
            dt_competencia=dt_emi,
            dt_vencimento=dt_venc,
            dt_pagamento=dt_venc if ja_pago else None,
            valor_bruto=v_bruto,
            desconto=v_taxa,
            valor_liquido=v_liq,
            valor_pago=v_liq if ja_pago else Decimal("0.00"),
            forma_pgto=forma,
            cod_operacao=canal_u,
            descricao=" • ".join(desc_parts)[:300],
            observacao=f"Arquivo: {arquivo.filename or 'extrato'}{f' [EC={ec_digits}]' if ec_digits else ''}"[:500],
            status="PAGO" if ja_pago else "APROVADO",
            conciliado=ja_pago,
        )
        db.add(tit)
        db.flush()
        if not primeiro_id:
            primeiro_id = tit.id
        importados += 1
        tot_bruto += v_bruto
        tot_taxas += v_taxa
        tot_liq += v_liq

    resumo = {
        "canal": canal_u,
        "qtd_importados": importados,
        "qtd_duplicados_ignorados": duplicados,
        "total_bruto": float(tot_bruto),
        "total_taxas": float(tot_taxas),
        "total_liquido": float(tot_liq),
    }
    if importados > 0:
        registrar_audit_v2(
            db, ctx.tenant_id, ctx.usuario, "IMPORTAR_ADQUIRENTE", "titulos", primeiro_id, dados_depois=resumo, ip=extrair_ip(request)
        )
    db.commit()
    return {"success": True, **resumo}


@router.get("/auditoria-adquirentes")
def auditoria_adquirentes_mdr(
    tolerancia_pct: float = Query(default=0.15, ge=0.0, le=5.0),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """Auditoria de Taxa Efetiva (MDR) por Adquirente/Canal + DSO e Prazo Médio de Recebimento (PMR)."""
    rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.status != "REPROVADO",
        )
        .all()
    )

    grupos: dict[tuple[str, str], dict[str, Any]] = {}
    tot_bruto_geral = Decimal("0.00")
    tot_taxas_geral = Decimal("0.00")
    tot_excesso_geral = Decimal("0.00")
    soma_dias_pond = Decimal("0.00")
    soma_base_pmr = Decimal("0.00")
    aberto_total = Decimal("0.00")

    for t in rows:
        canal = (t.cod_operacao or "LOJA").strip().upper()
        forma = (t.forma_pgto or "PIX").strip().upper()
        b = to_dec(t.valor_bruto)
        d = to_dec(t.desconto)
        l = to_dec(t.valor_liquido)
        is_pago = bool(t.conciliado) or t.status in ("PAGO", "CONCILIADO")

        tot_bruto_geral += b
        tot_taxas_geral += d
        if not is_pago:
            aberto_total += l

        if t.dt_emissao and t.dt_vencimento:
            prazo_d = max(0, (t.dt_vencimento - t.dt_emissao).days)
            soma_dias_pond += Decimal(prazo_d) * b
            soma_base_pmr += b

        chave = (canal, forma)
        g = grupos.setdefault(chave, {
            "canal": canal,
            "forma_pgto": forma,
            "qtd_titulos": 0,
            "volume_bruto": Decimal("0.00"),
            "total_taxas": Decimal("0.00"),
            "volume_liquido": Decimal("0.00"),
            "em_aberto": Decimal("0.00"),
        })
        g["qtd_titulos"] += 1
        g["volume_bruto"] += b
        g["total_taxas"] += d
        g["volume_liquido"] += l
        if not is_pago:
            g["em_aberto"] += l

    itens_auditoria = []
    alertas_mdr = 0
    tol = Decimal(str(tolerancia_pct))

    for (canal, forma), g in sorted(grupos.items(), key=lambda x: x[1]["volume_bruto"], reverse=True):
        bruto = g["volume_bruto"]
        taxas = g["total_taxas"]
        taxa_efetiva = ((taxas / bruto) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if bruto > 0 else Decimal("0.00")
        mdr_ref = MDR_BENCHMARK_PADRAO.get((canal, forma), Decimal("2.50") if "CARTAO" in forma else Decimal("0.00"))
        desvio = (taxa_efetiva - mdr_ref).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        alerta = desvio > tol
        excesso_rs = (bruto * desvio / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if alerta else Decimal("0.00")
        if alerta:
            alertas_mdr += 1
            tot_excesso_geral += excesso_rs

        itens_auditoria.append({
            "canal": canal,
            "forma_pgto": forma,
            "qtd_titulos": g["qtd_titulos"],
            "volume_bruto": float(bruto),
            "total_taxas": float(taxas),
            "volume_liquido": float(g["volume_liquido"]),
            "em_aberto": float(g["em_aberto"]),
            "taxa_efetiva_pct": float(taxa_efetiva),
            "mdr_contratado_pct": float(mdr_ref),
            "desvio_pct": float(desvio),
            "excesso_cobrado_rs": float(excesso_rs),
            "status_auditoria": "ALERTA_TAXA" if alerta else "OK",
        })

    taxa_media_geral = ((tot_taxas_geral / tot_bruto_geral) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if tot_bruto_geral > 0 else Decimal("0.00")
    pmr_dias = float((soma_dias_pond / soma_base_pmr).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if soma_base_pmr > 0 else 0.0
    dso_dias = float(((aberto_total / tot_bruto_geral) * Decimal("30")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if tot_bruto_geral > 0 else 0.0

    return {
        "success": True,
        "resumo": {
            "volume_bruto_total": float(tot_bruto_geral),
            "total_taxas_mdr": float(tot_taxas_geral),
            "taxa_efetiva_media_pct": float(taxa_media_geral),
            "excesso_total_estimado_rs": float(tot_excesso_geral),
            "qtd_alertas_mdr": alertas_mdr,
            "pmr_dias": pmr_dias,
            "dso_estimado_dias": dso_dias,
        },
        "adquirentes": itens_auditoria,
    }


@router.get("/aging-pdd")
def aging_inadimplencia_pdd(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """Aging de Contas a Receber (A vencer, 1-30, 31-60, 61-90, 90+ dias) com cálculo automático de PDD."""
    hoje = date.today()
    abertos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.conciliado.is_(False),
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO", "CANCELADO")),
        )
        .order_by(Titulo.dt_vencimento.asc())
        .all()
    )

    faixas_map = {
        cod: {"codigo": cod, "label": lbl, "aliquota_pdd_pct": float(aliq * 100), "qtd": 0, "valor": Decimal("0.00"), "pdd": Decimal("0.00")}
        for cod, lbl, _, _, aliq in PDD_MATRIZ
    }
    devedores: list[dict[str, Any]] = []
    carteira_total = Decimal("0.00")
    vencido_total = Decimal("0.00")
    pdd_total = Decimal("0.00")

    for t in abertos:
        v = to_dec(t.valor_liquido)
        dias_atraso = (hoje - t.dt_vencimento).days
        carteira_total += v
        if dias_atraso > 0:
            vencido_total += v

        faixa_cod = "A_VENCER"
        aliq_pdd = Decimal("0.00")
        for cod, _, d_min, d_max, aliq in PDD_MATRIZ:
            if dias_atraso >= d_min and (d_max is None or dias_atraso <= d_max):
                faixa_cod = cod
                aliq_pdd = aliq
                break

        pdd_t = (v * aliq_pdd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        pdd_total += pdd_t
        faixas_map[faixa_cod]["qtd"] += 1
        faixas_map[faixa_cod]["valor"] += v
        faixas_map[faixa_cod]["pdd"] += pdd_t

        if dias_atraso > 0:
            devedores.append({
                "id": t.id,
                "cliente_nome": t.favorecido_nome,
                "numero_documento": t.numero_documento,
                "canal_origem": t.cod_operacao or "LOJA",
                "dt_vencimento": t.dt_vencimento.isoformat(),
                "dias_atraso": dias_atraso,
                "valor_liquido": float(v),
                "faixa": faixa_cod,
                "pdd_estimada": float(pdd_t),
            })

    faixas_out = []
    for cod, _, _, _, _ in PDD_MATRIZ:
        f = faixas_map[cod]
        pct_cart = float((f["valor"] / carteira_total * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if carteira_total > 0 else 0.0
        faixas_out.append({
            "codigo": f["codigo"],
            "label": f["label"],
            "aliquota_pdd_pct": f["aliquota_pdd_pct"],
            "qtd": f["qtd"],
            "valor": float(f["valor"]),
            "pct_carteira": pct_cart,
            "pdd": float(f["pdd"]),
        })

    taxa_inad = float((vencido_total / carteira_total * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if carteira_total > 0 else 0.0
    return {
        "success": True,
        "resumo": {
            "carteira_aberta": float(carteira_total),
            "total_vencido": float(vencido_total),
            "taxa_inadimplencia_pct": taxa_inad,
            "pdd_total": float(pdd_total),
            "qtd_vencidos": len(devedores),
        },
        "faixas": faixas_out,
        "vencidos": sorted(devedores, key=lambda x: x["dias_atraso"], reverse=True)[:100],
    }


class SimularAntecipacaoIn(BaseModel):
    titulo_ids: List[str] = Field(..., min_length=1)
    data_credito: str = Field(..., min_length=8, max_length=10)
    taxa_antecipacao_pct: Decimal = Field(..., ge=0, le=50)
    cdi_mensal_ref_pct: Decimal = Field(default=Decimal("1.15"), ge=0, le=10)


@router.post("/simular-antecipacao")
def simular_antecipacao_recebiveis(
    body: SimularAntecipacaoIn,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """Simula antecipação calculando CET % a.m., % a.a. e comparativo com CDI sem alterar o banco."""
    try:
        dt_cred = date.fromisoformat(body.data_credito[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="Data de crédito inválida.")
    validar_periodo_aberto(db, ctx.tenant_id, dt_cred)

    rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO")),
            Titulo.id.in_(body.titulo_ids),
        )
        .with_for_update()
        .all()
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Nenhum recebível em aberto encontrado para simulação.")

    taxa = to_dec(body.taxa_antecipacao_pct)
    tot_atual = Decimal("0.00")
    tot_desagio = Decimal("0.00")
    tot_liquido = Decimal("0.00")
    soma_dias_pond = Decimal("0.00")
    itens = []

    for t in rows:
        liq = to_dec(t.valor_liquido)
        dias_ant = max(1, (t.dt_vencimento - dt_cred).days)
        desagio = (liq * taxa / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        liq_pos = max(Decimal("0.00"), liq - desagio)
        cet_mes = ((taxa / Decimal(dias_ant)) * Decimal("30")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tot_atual += liq
        tot_desagio += desagio
        tot_liquido += liq_pos
        soma_dias_pond += Decimal(dias_ant) * liq
        itens.append({
            "id": t.id,
            "numero_documento": t.numero_documento,
            "cliente_nome": t.favorecido_nome,
            "dt_vencimento": t.dt_vencimento.isoformat(),
            "dias_antecipados": dias_ant,
            "valor_atual": float(liq),
            "desagio_rs": float(desagio),
            "valor_creditar": float(liq_pos),
            "cet_mensal_pct": float(cet_mes),
        })

    dias_medios = float((soma_dias_pond / tot_atual).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)) if tot_atual > 0 else 1.0
    cet_mensal_medio = float(((taxa / Decimal(str(max(dias_medios, 1.0)))) * Decimal("30")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    cet_anual_aprox = round(((1 + cet_mensal_medio / 100.0) ** 12 - 1) * 100.0, 2)
    cdi_ref = float(body.cdi_mensal_ref_pct)
    if cet_mensal_medio <= cdi_ref * 1.4:
        recomendacao = "FAVORAVEL"
    elif cet_mensal_medio <= cdi_ref * 2.2:
        recomendacao = "ATENCAO"
    else:
        recomendacao = "CARO"

    return {
        "success": True,
        "resumo": {
            "qtd_titulos": len(itens),
            "data_credito": dt_cred.isoformat(),
            "dias_medios_antecipados": dias_medios,
            "total_atual": float(tot_atual),
            "total_desagio": float(tot_desagio),
            "total_creditar": float(tot_liquido),
            "taxa_aplicada_pct": float(taxa),
            "cet_mensal_pct": cet_mensal_medio,
            "cet_anual_pct": cet_anual_aprox,
            "cdi_mensal_ref_pct": cdi_ref,
            "recomendacao": recomendacao,
        },
        "itens": itens,
    }


class ConciliarOfxReceberIn(BaseModel):
    aplicar: bool = False
    tolerancia_valor: Decimal = Field(default=Decimal("0.10"), ge=0, le=50)
    tolerancia_dias: int = Field(default=3, ge=0, le=15)


@router.post("/conciliar-ofx")
def conciliar_recebiveis_com_ofx(
    body: ConciliarOfxReceberIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Cruza recebíveis em aberto com créditos não conciliados do extrato OFX (prévia ou baixa automática)."""
    abertos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.conciliado.is_(False),
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO", "CANCELADO")),
        )
        .all()
    )
    creditos = (
        db.query(ExtratoTransacao)
        .filter(
            ExtratoTransacao.tenant_id == ctx.tenant_id,
            ExtratoTransacao.conciliado.is_(False),
            ExtratoTransacao.tipo.in_(("CREDIT", "CREDITO")),
        )
        .all()
    )

    usados_tx: set[str] = set()
    usados_tit: set[str] = set()
    matches: list[dict[str, Any]] = []
    lotes_conciliados: list[dict[str, Any]] = []
    divergencias_lote: list[dict[str, Any]] = []
    tol_v = to_dec(body.tolerancia_valor)
    tol_d = int(body.tolerancia_dias)

    # Ignora créditos de transferência intercompany Filial -> Matriz (ex: RECEBIMENTOS LALUA COMERCIO DE MODAS)
    def _eh_transferencia_intercompany(memo: str) -> bool:
        up = (memo or "").upper()
        return "RECEBIMENTOS LALUA" in up or "PIX RECEBIDO LALUA" in up or "TRANSFERENCIA ENTRE CONTAS" in up

    def _parse_memo_adquirente(memo: str) -> dict[str, str]:
        """Extrai (adquirente, bandeira, modalidade, ec) do padrão Itaú:
        ex: 'GETNET VISA CD0006788479', 'GETNET MAST DB0006788479', 'RECEBIMENTO REDE VISA DB0095321063',
        'PIX RECEBIDO GETNET 21/12', 'TED 197.BOAH'."""
        up = (memo or "").upper()
        adq = ""
        if "GETNET" in up:
            adq = "GETNET"
        elif "REDE" in up:
            adq = "REDE"
        elif "STONE" in up or "197.BOAH" in up or "TED 197" in up or "PAGAR" in up:
            adq = "PAGARME"
        elif "CIELO" in up:
            adq = "CIELO"
        elif "PAGSEGURO" in up:
            adq = "PAGSEGURO"

        band = ""
        if "VISA" in up:
            band = "VISA"
        elif "MAST" in up:
            band = "MASTER"
        elif "ELO" in up:
            band = "ELO"
        elif "AMEX" in up:
            band = "AMEX"
        elif "HIPER" in up:
            band = "HIPER"

        mod = ""
        if "PIX" in up:
            mod = "PIX"
        elif re.search(r"\bCD\d*", up) or "CRED" in up:
            mod = "CARTAO_CREDITO"
        elif re.search(r"\bDB\d*", up) or "DEB" in up:
            mod = "CARTAO_DEBITO"

        m_ec = re.search(r"(?:CD|DB)(\d{6,12})", up)
        ec = m_ec.group(1) if m_ec else ""
        return {"adquirente": adq, "bandeira": band, "modalidade": mod, "ec": ec}

    creditos_validos = [tx for tx in creditos if not _eh_transferencia_intercompany(tx.memo or "")]

    # RODADA 1: Match 1 -> 1 (título único x crédito exato)
    for tit in abertos:
        v_tit = to_dec(tit.valor_liquido)
        melhor_tx = None
        menor_diff = None
        for tx in creditos_validos:
            if tx.id in usados_tx:
                continue
            v_tx = abs(to_dec(tx.valor))
            diff_v = abs(v_tx - v_tit)
            diff_d = abs((tx.data_movimento - tit.dt_vencimento).days)
            if diff_v <= tol_v and diff_d <= tol_d:
                score = (diff_v, diff_d)
                if menor_diff is None or score < menor_diff:
                    menor_diff = score
                    melhor_tx = tx
        if melhor_tx:
            usados_tx.add(melhor_tx.id)
            usados_tit.add(tit.id)
            matches.append({
                "titulo_id": tit.id,
                "numero_documento": tit.numero_documento,
                "cliente_nome": tit.favorecido_nome,
                "valor_titulo": float(v_tit),
                "extrato_id": melhor_tx.id,
                "data_extrato": melhor_tx.data_movimento.isoformat(),
                "valor_extrato": float(abs(to_dec(melhor_tx.valor))),
                "memo_extrato": melhor_tx.memo or "",
                "modo": "1_PARA_1",
            })
            if body.aplicar:
                memo_l = (melhor_tx.memo or "OFX").replace("|", " ").strip()[:60]
                v_ext = abs(to_dec(melhor_tx.valor))
                tag_ofx = f"[OFX|dt={melhor_tx.data_movimento.isoformat()}|val={float(v_ext):.2f}|memo={memo_l}]"
                tit.status = "CONCILIADO"
                tit.conciliado = True
                tit.dt_pagamento = melhor_tx.data_movimento
                tit.valor_pago = v_ext
                if "[OFX|" not in (tit.observacao or ""):
                    tit.observacao = f"{tit.observacao or ''} {tag_ofx}".strip()[:500]
                melhor_tx.conciliado = True

    # RODADA 2: Match em Lote N -> 1 (Getnet / Rede / Cielo / PagSeguro: N vendas líquidas == 1 depósito cheio por bandeira/modalidade/data)
    # Pagar.me é tratado na Rodada 3 pelo motor exato de Transfers <-> TED 197.BOAH.
    for tx in creditos_validos:
        if tx.id in usados_tx:
            continue
        meta = _parse_memo_adquirente(tx.memo or "")
        if not meta["adquirente"] or meta["adquirente"] == "PAGARME":
            continue
        v_tx = abs(to_dec(tx.valor))
        candidatos = []
        for tit in abertos:
            if tit.id in usados_tit:
                continue
            diff_d = abs((tx.data_movimento - tit.dt_vencimento).days)
            if diff_d > tol_d:
                continue
            canal_tit = (tit.cod_operacao or "").upper()
            forma_tit = (tit.forma_pgto or "").upper()
            blob_tit = f"{tit.favorecido_nome} {tit.descricao or ''} {tit.observacao or ''} {canal_tit} {forma_tit}".upper()
            if meta["adquirente"] not in canal_tit and meta["adquirente"] not in blob_tit:
                continue
            if meta["modalidade"] and forma_tit and meta["modalidade"] != forma_tit:
                # Permite match se modalidade genérica (ex: CARTAO)
                if not (meta["modalidade"].startswith("CARTAO") and "CARTAO" in forma_tit):
                    continue
            if meta["bandeira"] and any(b in blob_tit for b in ("VISA", "MASTER", "ELO", "AMEX", "HIPER")):
                if meta["bandeira"] not in blob_tit:
                    continue
            if meta["ec"] and "[EC=" in (tit.observacao or ""):
                m_ec_t = re.search(r"\[EC=(\d+)\]", tit.observacao or "")
                if m_ec_t and m_ec_t.group(1).lstrip("0") != meta["ec"].lstrip("0"):
                    continue
            candidatos.append(tit)

        if len(candidatos) < 2:
            continue
        soma_lote = sum((to_dec(t.valor_liquido) for t in candidatos), Decimal("0.00"))
        diff_lote = abs(v_tx - soma_lote)
        if diff_lote <= max(tol_v, Decimal("1.50")):
            usados_tx.add(tx.id)
            for t in candidatos:
                usados_tit.add(t.id)
                if body.aplicar:
                    memo_l = (tx.memo or "OFX").replace("|", " ").strip()[:60]
                    tag_ofx = f"[OFX|dt={tx.data_movimento.isoformat()}|val={float(v_tx):.2f}|memo={memo_l}|lote={len(candidatos)}]"
                    t.status = "CONCILIADO"
                    t.conciliado = True
                    t.dt_pagamento = tx.data_movimento
                    t.valor_pago = to_dec(t.valor_liquido)
                    if "[OFX|" not in (t.observacao or ""):
                        t.observacao = f"{t.observacao or ''} {tag_ofx}".strip()[:500]
            if body.aplicar:
                tx.conciliado = True
            lotes_conciliados.append({
                "extrato_id": tx.id,
                "data_extrato": tx.data_movimento.isoformat(),
                "memo_extrato": tx.memo or "",
                "adquirente": meta["adquirente"],
                "bandeira": meta["bandeira"] or "TODAS",
                "modalidade": meta["modalidade"] or "GERAL",
                "ec": meta["ec"],
                "qtd_vendas": len(candidatos),
                "valor_extrato": float(v_tx),
                "soma_vendas": float(soma_lote),
                "diferenca": float(v_tx - soma_lote),
            })
        elif soma_lote > 0:
            divergencias_lote.append({
                "data_extrato": tx.data_movimento.isoformat(),
                "memo_extrato": tx.memo or "",
                "qtd_vendas": len(candidatos),
                "valor_extrato": float(v_tx),
                "soma_vendas": float(soma_lote),
                "diferenca": float(v_tx - soma_lote),
            })

    total_baixados = len(matches) + sum(l["qtd_vendas"] for l in lotes_conciliados)
    total_val = round(
        sum(m["valor_extrato"] for m in matches) + sum(l["valor_extrato"] for l in lotes_conciliados),
        2,
    )

    if body.aplicar and total_baixados > 0:
        ref_id = matches[0]["titulo_id"] if matches else lotes_conciliados[0]["extrato_id"]
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "CONCILIAR_RECEBIVEIS_OFX",
            "titulos",
            ref_id,
            dados_depois={
                "qtd_1_para_1": len(matches),
                "qtd_lotes_n_para_1": len(lotes_conciliados),
                "qtd_baixados": total_baixados,
            },
            ip=extrair_ip(request),
        )
        db.commit()

    # RODADA 3 (UNIFICADA): Se Pagar.me estiver conectada, concilia Transfers <-> TED 197.BOAH automaticamente
    from .integracoes import executar_conciliacao_repasses_pagarme

    pagarme_res = executar_conciliacao_repasses_pagarme(
        db=db,
        tenant_id=ctx.tenant_id,
        usuario=ctx.usuario,
        ip=extrair_ip(request),
        dias_atras=45,
        tolerancia_valor=body.tolerancia_valor,
        tolerancia_dias=body.tolerancia_dias,
        aplicar=body.aplicar,
        silencioso=True,
    )

    qtd_teds_pagarme = int(pagarme_res.get("teds_conciliadas") or 0)
    total_pagarme = float(pagarme_res.get("total_conciliado") or 0.0)
    payables_pagarme = int(pagarme_res.get("payables_baixados") or 0)

    usados_pagarme_tx = {d["extrato_id"] for d in (pagarme_res.get("detalhes") or []) if d.get("extrato_id")}
    creditos_pendentes_out = [
        {
            "id": tx.id,
            "data_movimento": tx.data_movimento.isoformat(),
            "memo": tx.memo or "",
            "valor": float(abs(to_dec(tx.valor))),
            "intercompany": _eh_transferencia_intercompany(tx.memo or ""),
            "adquirente_detectado": _parse_memo_adquirente(tx.memo or "")["adquirente"] or None,
        }
        for tx in sorted(creditos, key=lambda x: x.data_movimento, reverse=True)
        if tx.id not in usados_tx and tx.id not in usados_pagarme_tx
    ][:120]

    return {
        "success": True,
        "aplicado": body.aplicar,
        "qtd_matches": len(matches),
        "qtd_lotes": len(lotes_conciliados),
        "qtd_teds_pagarme": qtd_teds_pagarme,
        "qtd_baixados": total_baixados + payables_pagarme,
        "total_conciliado": round(total_val + total_pagarme, 2),
        "matches": matches,
        "lotes_conciliados": lotes_conciliados,
        "divergencias_lote": divergencias_lote[:20],
        "pagarme": pagarme_res,
        "creditos_ofx_pendentes": creditos_pendentes_out,
    }


class LancarCreditoOfxIn(BaseModel):
    forma_pgto: str = Field(default="DINHEIRO", max_length=30)
    canal_origem: str = Field(default="LOJA", max_length=40)
    centro_custo_id: Optional[str] = None
    descricao: Optional[str] = Field(default=None, max_length=280)


@router.post("/ofx-credito/{extrato_tx_id}/lancar")
def lancar_credito_ofx_como_recebivel(
    extrato_tx_id: str,
    body: LancarCreditoOfxIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Cria e já concilia um recebível a partir de um crédito pendente do extrato OFX (ex: depósito em espécie ou PIX)."""
    from ...db.models import ExtratoTransacao

    tx = (
        db.query(ExtratoTransacao)
        .filter(
            ExtratoTransacao.id == extrato_tx_id,
            ExtratoTransacao.tenant_id == ctx.tenant_id,
        )
        .with_for_update()
        .first()
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Lançamento OFX não encontrado.")
    if tx.conciliado:
        raise HTTPException(status_code=409, detail="Este lançamento OFX já está conciliado.")

    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada.")
    pc_id = _obter_ou_criar_pc_receita(db, ctx.tenant_id)

    v_ext = abs(to_dec(tx.valor))
    dt_mov = tx.data_movimento or date.today()
    validar_periodo_aberto(db, ctx.tenant_id, dt_mov)

    memo_limpo = (tx.memo or "Crédito OFX").replace("|", " ").strip()[:60]
    tag_ofx = f"[OFX|dt={dt_mov.isoformat()}|val={float(v_ext):.2f}|memo={memo_limpo}]"
    forma_u = (body.forma_pgto or "DINHEIRO").strip().upper()[:30]
    canal_u = (body.canal_origem or "LOJA").strip().upper()[:40]
    desc = (body.descricao or f"{memo_limpo} ({forma_u})").strip()[:280]

    tit = Titulo(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        plano_conta_id=pc_id,
        centro_custo_id=body.centro_custo_id or None,
        tipo_movimento="RECEBER",
        tipo_documento="RECEBIVEL",
        numero_documento=f"OFX-{dt_mov.strftime('%Y%m%d')}-{tx.id[:6].upper()}"[:60],
        favorecido_nome=desc[:200],
        dt_emissao=dt_mov,
        dt_competencia=dt_mov,
        dt_vencimento=dt_mov,
        dt_pagamento=dt_mov,
        valor_bruto=v_ext,
        desconto=Decimal("0.00"),
        valor_liquido=v_ext,
        valor_pago=v_ext,
        forma_pgto=forma_u,
        cod_operacao=canal_u,
        descricao=desc,
        observacao=f"Lançado via Espelho OFX {tag_ofx}"[:500],
        status="CONCILIADO",
        conciliado=True,
    )
    db.add(tit)
    tx.conciliado = True
    db.flush()

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LANCAR_CREDITO_OFX_RECEBER",
        "titulos",
        tit.id,
        dados_depois={"extrato_tx_id": tx.id, "valor": float(v_ext), "forma_pgto": forma_u},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "titulo_id": tit.id, "valor": float(v_ext)}


@router.post("/ofx-credito/{extrato_tx_id}/ignorar")
def ignorar_credito_ofx_nao_venda(
    extrato_tx_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Marca um crédito do OFX (transferência entre contas, aporte, estorno) como conciliado sem gerar receita na DRE."""
    from ...db.models import ExtratoTransacao

    tx = (
        db.query(ExtratoTransacao)
        .filter(
            ExtratoTransacao.id == extrato_tx_id,
            ExtratoTransacao.tenant_id == ctx.tenant_id,
        )
        .with_for_update()
        .first()
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Lançamento OFX não encontrado.")
    tx.conciliado = True
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "IGNORAR_CREDITO_OFX_NAO_VENDA",
        "extrato_transacoes",
        tx.id,
        dados_depois={"memo": tx.memo, "valor": float(abs(to_dec(tx.valor)))},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "extrato_tx_id": tx.id}


@router.post("/auditar-cartoes")
async def auditar_extrato_cartoes_mdr(
    arquivo: UploadFile = File(...),
    adquirente: str = Form(default="STONE"),
    taxa_debito: float = Form(default=1.49),
    taxa_credito_avista: float = Form(default=2.79),
    taxa_credito_2_6: float = Form(default=3.49),
    taxa_credito_7_12: float = Form(default=3.99),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
):
    """Audita CSV de vendas/recebíveis da adquirente (Stone, Cielo, Rede, PagSeguro) comparando MDR contratado × cobrado."""
    from ...core.auditoria_cartoes import auditar_csv_adquirente

    raw = await arquivo.read()
    if not raw or len(raw) > 15 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="Arquivo CSV inválido ou maior que 15MB.")

    resultado = auditar_csv_adquirente(
        conteudo_bytes=raw,
        adquirente=adquirente,
        taxas_contratadas={
            "taxa_debito": Decimal(str(taxa_debito)),
            "taxa_credito_avista": Decimal(str(taxa_credito_avista)),
            "taxa_credito_2_6": Decimal(str(taxa_credito_2_6)),
            "taxa_credito_7_12": Decimal(str(taxa_credito_7_12)),
        },
    )
    return {"success": True, **resultado}


class ImportarCartoesItemIn(BaseModel):
    nsu: str
    dt_venda: str
    dt_vencimento: str
    bandeira: str = "CARTAO"
    modalidade: str = "CREDITO_AVISTA"
    valor_bruto: float = Field(..., gt=0)
    valor_liquido: float = Field(..., ge=0)
    taxa_cobrada_brl: float = Field(default=0.0, ge=0)


class ImportarCartoesLoteIn(BaseModel):
    adquirente: str = Field(default="STONE", max_length=40)
    itens: List[ImportarCartoesItemIn] = Field(..., min_length=1, max_length=500)


@router.post("/importar-cartoes-auditados")
def importar_cartoes_auditados(
    body: ImportarCartoesLoteIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Importa em lote os recebíveis líquidos auditados da adquirente para o Contas a Receber."""
    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada.")
    pc_id = _obter_ou_criar_pc_receita(db, ctx.tenant_id)

    adq = body.adquirente.strip().upper()[:30]
    criados = 0
    total_liq = Decimal("0.00")
    primeiro_id = ""
    for it in body.itens:
        bruto = to_dec(it.valor_bruto)
        liq = to_dec(it.valor_liquido)
        desc = max(Decimal("0.00"), bruto - liq)
        try:
            dt_e = date.fromisoformat(it.dt_venda[:10])
        except ValueError:
            dt_e = date.today()
        try:
            dt_v = date.fromisoformat(it.dt_vencimento[:10])
        except ValueError:
            dt_v = dt_e + timedelta(days=30)

        tit = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            plano_conta_id=pc_id,
            tipo_movimento="RECEBER",
            tipo_documento="CARTAO_ADQUIRENTE",
            numero_documento=f"{adq}-{it.nsu}"[:60],
            favorecido_nome=f"{adq} ({it.bandeira})"[:200],
            dt_emissao=dt_e,
            dt_vencimento=dt_v,
            valor_bruto=bruto,
            desconto=desc,
            valor_liquido=liq,
            forma_pgto="CARTAO_DEBITO" if "DEBITO" in it.modalidade.upper() else "CARTAO_CREDITO",
            cod_operacao=adq,
            descricao=f"Venda {adq} {it.bandeira} {it.modalidade} (NSU {it.nsu})"[:300],
            status="APROVADO",
        )
        db.add(tit)
        db.flush()
        if not primeiro_id:
            primeiro_id = tit.id
        criados += 1
        total_liq += liq

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "IMPORTAR_CARTOES_AUDITADOS",
        "titulos",
        primeiro_id or ctx.tenant_id,
        dados_depois={"adquirente": adq, "qtd": criados, "total_liquido": float(total_liq)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "qtd_importados": criados, "total_liquido": float(total_liq)}
