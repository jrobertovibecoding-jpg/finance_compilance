from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...db.models import CentroCusto, ContaBancaria, Empresa, PlanoConta, Titulo
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/receber", tags=["Contas a Receber & Fluxo de Caixa Diário"])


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
            Titulo.status != "REPROVADO",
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
        .first()
    )
    if not tit:
        raise HTTPException(status_code=404, detail="Recebível não encontrado.")
    db.delete(tit)
    registrar_audit_v2(db, ctx.tenant_id, ctx.usuario, "EXCLUIR_RECEBIVEL", "titulos", titulo_id, ip=extrair_ip(request))
    db.commit()
    return {"success": True, "id": titulo_id}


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

    rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "RECEBER",
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO")),
            Titulo.id.in_(body.titulo_ids),
        )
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
    """Projeção real de Fluxo de Caixa Diário: Saldo Inicial + Entradas (CR) − Saídas (CP) = Saldo Acumulado."""
    hoje = date.today()
    dt_fim = hoje + timedelta(days=dias - 1)

    if saldo_inicial is None:
        contas = db.query(ContaBancaria).filter(ContaBancaria.tenant_id == ctx.tenant_id, ContaBancaria.ativo.is_(True)).all()
        saldo_base = sum((to_dec(c.saldo_inicial) for c in contas), Decimal("0.00"))
    else:
        saldo_base = to_dec(saldo_inicial)

    tits = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.status != "REPROVADO",
            Titulo.dt_vencimento >= hoje,
            Titulo.dt_vencimento <= dt_fim,
        )
        .all()
    )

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
        if t.tipo_movimento == "RECEBER":
            por_dia[d_iso]["entradas_prev"] += v
            if is_pago:
                por_dia[d_iso]["entradas_real"] += v
        else:
            por_dia[d_iso]["saidas_prev"] += v
            if is_pago:
                por_dia[d_iso]["saidas_real"] += v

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
        },
        "linhas": linhas,
    }
