from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core import orcamento_engine as orc_core
from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...db.models import CentroCusto, DreReceitaMensal, Empresa, OrcamentoMeta, PedidoCompra, PlanoConta, Titulo, TituloRateio
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/orcamento", tags=["Orçamento Executivo por Gestor"])


class OrcamentoMetaIn(BaseModel):
    ano: int = Field(..., ge=2020, le=2100)
    gestor_area: str = Field(..., min_length=1, max_length=80)
    grupo_codigo: str = Field(..., min_length=1, max_length=20)
    grupo_nome: str = Field(default="", max_length=160)
    subcategoria_codigo: str = Field(default="", max_length=20)
    tipo_despesa: str = Field(default="FIXA", pattern="^(FIXA|VARIAVEL)$")
    orcamento_mensal: Decimal = Field(default=Decimal("0.00"), ge=0)
    observacao: Optional[str] = Field(default=None, max_length=240)


class OrcamentoSeedIn(BaseModel):
    ano: int = Field(..., ge=2020, le=2100)
    sobrescrever: bool = False


def _coletar_lancamentos_orcamento(
    db: Session,
    tenant_id: str,
    ano: int,
    empresa_id: Optional[str] = None,
    centro_custo_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    dt_ini = date(ano, 1, 1)
    dt_fim = date(ano, 12, 31)

    q = db.query(Titulo).filter(
        Titulo.tenant_id == tenant_id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.status != "REPROVADO",
        Titulo.dt_vencimento >= dt_ini,
        Titulo.dt_vencimento <= dt_fim,
    )
    if empresa_id:
        q = q.filter(Titulo.empresa_id == empresa_id)

    titulos = q.all()
    tit_ids = [t.id for t in titulos]

    rateios_map: dict[str, list[TituloRateio]] = {}
    if tit_ids:
        for r in (
            db.query(TituloRateio)
            .filter(TituloRateio.tenant_id == tenant_id, TituloRateio.titulo_id.in_(tit_ids))
            .all()
        ):
            rateios_map.setdefault(r.titulo_id, []).append(r)

    planos = {p.id: p for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == tenant_id).all()}
    ccs = {c.id: c for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == tenant_id).all()}

    saida: list[dict[str, Any]] = []
    for t in titulos:
        is_pago = bool(t.conciliado) or t.status in ("PAGO", "CONCILIADO")
        mes_ref = t.dt_vencimento.month
        r_list = rateios_map.get(t.id)

        if r_list:
            for r in r_list:
                eff_cc_id = r.centro_custo_id or t.centro_custo_id
                if centro_custo_id and eff_cc_id != centro_custo_id:
                    continue
                pc = planos.get(r.plano_conta_id or t.plano_conta_id)
                cc_obj = ccs.get(eff_cc_id)
                cls = orc_core.classificar_gestor_orcamento(
                    codigo=(pc.codigo if pc else (cc_obj.codigo if cc_obj and cc_obj.codigo.isdigit() and len(cc_obj.codigo) == 5 else None)),
                    nome_conta=(pc.nome if pc else (cc_obj.nome if cc_obj and cc_obj.codigo.isdigit() and len(cc_obj.codigo) == 5 else None)),
                    rubrica_fallback=r.rubrica or t.descricao or t.tipo_documento,
                )
                v = to_dec(r.valor)
                saida.append({
                    **cls,
                    "mes": mes_ref,
                    "valor_previsto": v,
                    "valor_realizado": v if is_pago else Decimal("0.00"),
                    "titulo_id": t.id,
                    "numero_documento": t.numero_documento,
                    "favorecido": t.favorecido_nome,
                    "dt_vencimento": t.dt_vencimento.isoformat(),
                    "dt_pagamento": t.dt_pagamento.isoformat() if t.dt_pagamento else None,
                    "status": "CONCILIADO" if t.conciliado else t.status,
                    "descricao": r.observacao or t.descricao or r.rubrica,
                })
        else:
            eff_cc_id = t.centro_custo_id
            if centro_custo_id and eff_cc_id != centro_custo_id:
                continue
            pc = planos.get(t.plano_conta_id)
            cc_obj = ccs.get(eff_cc_id)
            cls = orc_core.classificar_gestor_orcamento(
                codigo=(pc.codigo if pc else (cc_obj.codigo if cc_obj and cc_obj.codigo.isdigit() and len(cc_obj.codigo) == 5 else None)),
                nome_conta=(pc.nome if pc else (cc_obj.nome if cc_obj and cc_obj.codigo.isdigit() and len(cc_obj.codigo) == 5 else None)),
                rubrica_fallback=t.descricao or t.tipo_documento,
            )
            v_prev = to_dec(t.valor_liquido)
            v_real = to_dec(t.valor_pago) if (is_pago and to_dec(t.valor_pago) > 0) else (v_prev if is_pago else Decimal("0.00"))
            saida.append({
                **cls,
                "mes": mes_ref,
                "valor_previsto": v_prev,
                "valor_realizado": v_real,
                "titulo_id": t.id,
                "numero_documento": t.numero_documento,
                "favorecido": t.favorecido_nome,
                "dt_vencimento": t.dt_vencimento.isoformat(),
                "dt_pagamento": t.dt_pagamento.isoformat() if t.dt_pagamento else None,
                "status": "CONCILIADO" if t.conciliado else t.status,
                "descricao": t.descricao or t.tipo_documento,
            })

    return saida


def _carregar_painel_completo(
    db: Session,
    tenant_id: str,
    ano: int,
    mes: int,
    modo: str,
    gestor: Optional[str],
    empresa_id: Optional[str],
    centro_custo_id: Optional[str],
) -> dict[str, Any]:
    lancs = _coletar_lancamentos_orcamento(db, tenant_id, ano, empresa_id, centro_custo_id)
    metas_rows = (
        db.query(OrcamentoMeta)
        .filter(OrcamentoMeta.tenant_id == tenant_id, OrcamentoMeta.ano == ano)
        .all()
    )
    metas_list = [
        {
            "id": m.id,
            "gestor_area": m.gestor_area,
            "grupo_codigo": m.grupo_codigo,
            "grupo_nome": m.grupo_nome,
            "subcategoria_codigo": m.subcategoria_codigo or "",
            "tipo_despesa": m.tipo_despesa,
            "orcamento_mensal": m.orcamento_mensal,
        }
        for m in metas_rows
    ]

    # Receita bruta do DRE para cruzar peso % sobre faturamento
    recs = (
        db.query(DreReceitaMensal)
        .filter(DreReceitaMensal.tenant_id == tenant_id, DreReceitaMensal.competencia.like(f"{ano}-%"))
        .all()
    )
    comp_mes = f"{ano}-{mes:02d}"
    rec_mes = sum((to_dec(r.receita_bruta) for r in recs if r.competencia == comp_mes), Decimal("0.00"))
    rec_ano = sum((to_dec(r.receita_bruta) for r in recs), Decimal("0.00"))

    painel = orc_core.montar_painel_orcamento(
        ano=ano,
        mes=mes,
        modo=modo,
        gestor_filtro=gestor if (gestor and gestor != "Visão Geral") else None,
        lancamentos=lancs,
        metas=metas_list,
        receita_bruta_mes=rec_mes,
        receita_bruta_ano=rec_ano,
    )
    painel["tem_metas"] = len(metas_list) > 0
    painel["empresas"] = [
        {"id": e.id, "nome": e.nome_fantasia or e.razao_social}
        for e in db.query(Empresa).filter(Empresa.tenant_id == tenant_id, Empresa.ativo.is_(True)).all()
    ]
    painel["centros_custo"] = [
        {"id": c.id, "codigo": c.codigo, "nome": c.nome}
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == tenant_id, CentroCusto.ativo.is_(True)).order_by(CentroCusto.codigo.asc()).all()
        if not (c.codigo and c.codigo.isdigit() and len(c.codigo) == 5)
    ]

    # Controladoria fechada: Comprometido via Pedidos de Compra (PO) ainda não faturados
    q_po = db.query(PedidoCompra).filter(
        PedidoCompra.tenant_id == tenant_id,
        PedidoCompra.status.in_(["AGUARDANDO_APROVACAO", "APROVADO"]),
    )
    if empresa_id:
        q_po = q_po.filter(PedidoCompra.empresa_id == empresa_id)
    if centro_custo_id:
        q_po = q_po.filter(PedidoCompra.centro_custo_id == centro_custo_id)
    pos_abertos = q_po.order_by(PedidoCompra.criado_em.desc()).all()

    cc_nomes = {c["id"]: c["nome"] for c in painel["centros_custo"]}
    comp_mes_aprov = Decimal("0.00")
    comp_mes_aguard = Decimal("0.00")
    comp_ano = Decimal("0.00")
    pos_mes_detalhe: list[dict[str, Any]] = []

    for po in pos_abertos:
        dt_ref = po.dt_prevista_entrega or (po.criado_em.date() if po.criado_em else date.today())
        if dt_ref.year != ano:
            continue
        v_po = to_dec(po.valor_previsto)
        comp_ano += v_po
        if dt_ref.month == mes:
            if po.status == "APROVADO":
                comp_mes_aprov += v_po
            else:
                comp_mes_aguard += v_po
            pos_mes_detalhe.append({
                "id": po.id,
                "numero_po": po.numero_po,
                "fornecedor_nome": po.fornecedor_nome,
                "centro_custo_nome": cc_nomes.get(po.centro_custo_id or "", "Geral"),
                "valor_previsto": float(v_po),
                "status": po.status,
                "dt_ref": dt_ref.isoformat(),
            })

    comp_mes_total = comp_mes_aprov + comp_mes_aguard
    bloco_mes = (painel.get("painel") or {}).get("mes", {}).get("total", {})
    orcado_mes = to_dec(bloco_mes.get("orcado", 0))
    if orcado_mes == 0 and metas_list:
        orcado_mes = sum((to_dec(m["orcamento_mensal"]) for m in metas_list), Decimal("0.00"))
    consumido_titulos_mes = to_dec(bloco_mes.get("realizado" if modo == "REALIZADO" else "previsto", 0))
    saldo_livre_mes = orcado_mes - consumido_titulos_mes - comp_mes_total

    painel["comprometido_po"] = {
        "mes_total": float(comp_mes_total),
        "mes_aprovado": float(comp_mes_aprov),
        "mes_aguardando": float(comp_mes_aguard),
        "ano_total": float(comp_ano),
        "qtd_pedidos_abertos": len(pos_mes_detalhe),
        "orcado_mes": float(orcado_mes),
        "consumido_titulos_mes": float(consumido_titulos_mes),
        "saldo_livre_mes": float(saldo_livre_mes),
        "estourou_orcamento": bool(orcado_mes > 0 and saldo_livre_mes < 0),
        "pedidos": pos_mes_detalhe[:20],
    }
    return painel


@router.get("/painel")
def obter_painel_orcamento(
    ano: int = Query(..., ge=2020, le=2100),
    mes: int = Query(..., ge=1, le=12),
    modo: str = Query(default="PREVISTO", pattern="^(PREVISTO|REALIZADO)$"),
    gestor: Optional[str] = Query(default=None),
    empresa_id: Optional[str] = Query(default=None),
    centro_custo_id: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    dados = _carregar_painel_completo(db, ctx.tenant_id, ano, mes, modo, gestor, empresa_id, centro_custo_id)
    return {"success": True, "orcamento": dados}


@router.get("/drilldown")
def drilldown_orcamento(
    ano: int = Query(..., ge=2020, le=2100),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    gestor: Optional[str] = Query(default=None),
    grupo_codigo: Optional[str] = Query(default=None),
    subcategoria_codigo: Optional[str] = Query(default=None),
    modo: str = Query(default="PREVISTO", pattern="^(PREVISTO|REALIZADO)$"),
    empresa_id: Optional[str] = Query(default=None),
    centro_custo_id: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    lancs = _coletar_lancamentos_orcamento(db, ctx.tenant_id, ano, empresa_id, centro_custo_id)
    itens = []
    for it in lancs:
        if mes and it["mes"] != mes:
            continue
        if gestor and gestor != "Visão Geral" and it["gestor_area"] != gestor:
            continue
        if grupo_codigo and it["grupo_codigo"] != grupo_codigo:
            continue
        if subcategoria_codigo and it["subcategoria_codigo"] != subcategoria_codigo:
            continue
        val = it["valor_realizado"] if modo == "REALIZADO" else it["valor_previsto"]
        if val <= 0:
            continue
        itens.append({
            "titulo_id": it["titulo_id"],
            "numero_documento": it["numero_documento"],
            "favorecido": it["favorecido"],
            "dt_vencimento": it["dt_vencimento"],
            "dt_pagamento": it["dt_pagamento"],
            "status": it["status"],
            "descricao": it["descricao"],
            "subcategoria": it["subcategoria_nome"],
            "valor": float(val),
        })
    itens.sort(key=lambda x: x["valor"], reverse=True)
    return {"success": True, "total": round(sum(i["valor"] for i in itens), 2), "itens": itens[:250]}


@router.post("/metas")
def salvar_meta_orcamento(
    body: OrcamentoMetaIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    sub_cod = (body.subcategoria_codigo or "").strip()[:20]
    row = (
        db.query(OrcamentoMeta)
        .filter(
            OrcamentoMeta.tenant_id == ctx.tenant_id,
            OrcamentoMeta.ano == body.ano,
            OrcamentoMeta.gestor_area == body.gestor_area.strip(),
            OrcamentoMeta.grupo_codigo == body.grupo_codigo.strip(),
            OrcamentoMeta.subcategoria_codigo == sub_cod,
        )
        .first()
    )
    if not row:
        row = OrcamentoMeta(
            tenant_id=ctx.tenant_id,
            ano=body.ano,
            gestor_area=body.gestor_area.strip()[:80],
            grupo_codigo=body.grupo_codigo.strip()[:20],
            grupo_nome=(body.grupo_nome or body.grupo_codigo).strip()[:160],
            subcategoria_codigo=sub_cod,
            tipo_despesa=body.tipo_despesa,
        )
        db.add(row)
    if body.grupo_nome.strip():
        row.grupo_nome = body.grupo_nome.strip()[:160]
    row.tipo_despesa = body.tipo_despesa
    row.orcamento_mensal = to_dec(body.orcamento_mensal)
    row.observacao = (body.observacao or "").strip()[:240] or None
    db.flush()
    payload = {
        "id": row.id,
        "ano": row.ano,
        "gestor_area": row.gestor_area,
        "grupo_codigo": row.grupo_codigo,
        "grupo_nome": row.grupo_nome,
        "subcategoria_codigo": row.subcategoria_codigo,
        "tipo_despesa": row.tipo_despesa,
        "orcamento_mensal": float(row.orcamento_mensal),
    }
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_META_ORCAMENTO",
        "orcamento_metas",
        row.id,
        dados_depois=payload,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "meta": payload}


@router.post("/seed-padrao")
def aplicar_metas_padrao_boah(
    body: OrcamentoSeedIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    criados = 0
    atualizados = 0
    for spec in orc_core.ORCAMENTO_METAS_PADRAO_BOAH:
        row = (
            db.query(OrcamentoMeta)
            .filter(
                OrcamentoMeta.tenant_id == ctx.tenant_id,
                OrcamentoMeta.ano == body.ano,
                OrcamentoMeta.gestor_area == spec["gestor_area"],
                OrcamentoMeta.grupo_codigo == spec["grupo_codigo"],
                OrcamentoMeta.subcategoria_codigo == "",
            )
            .first()
        )
        if not row:
            db.add(
                OrcamentoMeta(
                    tenant_id=ctx.tenant_id,
                    ano=body.ano,
                    gestor_area=spec["gestor_area"],
                    grupo_codigo=spec["grupo_codigo"],
                    grupo_nome=spec["grupo_nome"],
                    subcategoria_codigo="",
                    tipo_despesa=spec["tipo_despesa"],
                    orcamento_mensal=spec["orcamento_mensal"],
                )
            )
            criados += 1
        elif body.sobrescrever:
            row.grupo_nome = spec["grupo_nome"]
            row.tipo_despesa = spec["tipo_despesa"]
            row.orcamento_mensal = spec["orcamento_mensal"]
            atualizados += 1
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SEED_METAS_ORCAMENTO",
        "orcamento_metas",
        str(body.ano),
        dados_depois={"ano": body.ano, "criados": criados, "atualizados": atualizados},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "ano": body.ano, "criados": criados, "atualizados": atualizados}


@router.get("/exportar-xlsx")
def exportar_orcamento_xlsx(
    ano: int = Query(..., ge=2020, le=2100),
    mes: int = Query(..., ge=1, le=12),
    modo: str = Query(default="PREVISTO", pattern="^(PREVISTO|REALIZADO)$"),
    gestor: Optional[str] = Query(default=None),
    empresa_id: Optional[str] = Query(default=None),
    centro_custo_id: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    dados = _carregar_painel_completo(db, ctx.tenant_id, ano, mes, modo, gestor, empresa_id, centro_custo_id)
    xlsx = orc_core.gerar_excel_orcamento(dados)
    nome = f"Orcamento_Executivo_{ano}_{mes:02d}_{modo}.xlsx"
    return Response(
        content=xlsx,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )
