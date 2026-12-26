import calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core import dre_engine, vnda_auditoria as vnda_core
from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...core.sefaz_dfe import descriptografar_texto
from ...db.models import (
    AuditLog,
    CentroCusto,
    DreReceitaMensal,
    Empresa,
    PlanoConta,
    Titulo,
    TituloRateio,
    VndaConfig,
)
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(tags=["JR FinCloud v2 - Relatórios, DRE & Auditoria"])


@router.get("/dashboard")
def dashboard_v2(
    ref_date: Optional[date] = Query(None),
    empresa_id: Optional[str] = Query(None),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    hoje = ref_date or date.today()
    mes_ini = date(hoje.year, hoje.month, 1)
    ultimo_dia = calendar.monthrange(hoje.year, hoje.month)[1]
    mes_fim = date(hoje.year, hoje.month, ultimo_dia)

    from sqlalchemy import and_, case, func

    is_aberto_expr = and_(
        Titulo.conciliado.is_(False),
        Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO")),
    )
    is_pagar = Titulo.tipo_movimento == "PAGAR"
    is_receber = Titulo.tipo_movimento == "RECEBER"
    in_mes = and_(Titulo.dt_vencimento >= mes_ini, Titulo.dt_vencimento <= mes_fim)

    q_agg = db.query(
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto_expr), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto_expr, Titulo.dt_vencimento < hoje), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto_expr, Titulo.dt_vencimento == hoje), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto_expr, in_mes), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_receber, is_aberto_expr), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_receber, is_aberto_expr, in_mes), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto_expr), 1), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, Titulo.status == "AGUARDANDO_APROVACAO"), 1), else_=0)), 0),
    ).filter(Titulo.tenant_id == ctx.tenant_id)
    if empresa_id:
        q_agg = q_agg.filter(Titulo.empresa_id == empresa_id)

    row = q_agg.one()
    total_pagar_aberto = to_dec(row[0])
    total_vencido = to_dec(row[1])
    total_vence_hoje = to_dec(row[2])
    total_pagar_mes = to_dec(row[3])
    total_receber_aberto = to_dec(row[4])
    total_receber_mes = to_dec(row[5])
    qtd_pagar_aberto = int(row[6] or 0)
    qtd_aguardando_aprovacao = int(row[7] or 0)

    saldo_previsto_mes = total_receber_mes - total_pagar_mes

    return {
        "success": True,
        "referencia": hoje.isoformat(),
        "kpis": {
            "total_pagar_aberto": str(total_pagar_aberto),
            "total_vencido": str(total_vencido),
            "total_vence_hoje": str(total_vence_hoje),
            "total_mes": str(total_pagar_mes),
            "total_receber_aberto": str(total_receber_aberto),
            "total_receber_mes": str(total_receber_mes),
            "saldo_previsto_mes": str(saldo_previsto_mes),
            "qtd_pagar_aberto": qtd_pagar_aberto,
            "qtd_aguardando_aprovacao": qtd_aguardando_aprovacao,
        },
    }


@router.get("/relatorios/dre-por-centro-custo")
def dre_por_centro_custo(
    ano: int = Query(..., ge=2020, le=2100),
    mes: int = Query(..., ge=1, le=12),
    empresa_id: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """
    DRE Gerencial por Centro de Custo e Rubrica:
    Respeita integralmente a regra da Pauta de Shopping (se o título tiver linhas
    em titulo_rateios, agrega os rateios sem duplicar com o valor do título pai).
    """
    dt_ini = date(ano, mes, 1)
    dt_fim = date(ano, mes, calendar.monthrange(ano, mes)[1])

    q = db.query(Titulo).filter(
        Titulo.tenant_id == ctx.tenant_id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.status != "REPROVADO",
        Titulo.dt_vencimento >= dt_ini,
        Titulo.dt_vencimento <= dt_fim,
    )
    if empresa_id:
        q = q.filter(Titulo.empresa_id == empresa_id)

    titulos = q.all()
    titulos_ids = [t.id for t in titulos]

    rateios_por_titulo: dict[str, list[TituloRateio]] = {}
    if titulos_ids:
        rateios = (
            db.query(TituloRateio)
            .filter(TituloRateio.tenant_id == ctx.tenant_id, TituloRateio.titulo_id.in_(titulos_ids))
            .all()
        )
        for r in rateios:
            rateios_por_titulo.setdefault(r.titulo_id, []).append(r)

    ccustos = db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    cc_nomes = {c.id: f"{c.codigo} - {c.nome}" for c in ccustos}

    total_geral = Decimal("0.00")
    por_cc: dict[str, dict[str, Decimal]] = {}
    por_rubrica: dict[str, Decimal] = {}

    def _acumular(cc_id: Optional[str], rubrica: str, valor: Decimal):
        nonlocal total_geral
        cc_key = cc_id or "SEM_CENTRO_CUSTO"
        rub_key = rubrica.strip().upper() or "OUTROS"
        total_geral += valor
        por_rubrica[rub_key] = por_rubrica.get(rub_key, Decimal("0.00")) + valor
        por_cc.setdefault(cc_key, {})
        por_cc[cc_key][rub_key] = por_cc[cc_key].get(rub_key, Decimal("0.00")) + valor

    for t in titulos:
        r_list = rateios_por_titulo.get(t.id)
        if r_list:
            for r in r_list:
                _acumular(r.centro_custo_id or t.centro_custo_id, r.rubrica, to_dec(r.valor))
        else:
            _acumular(t.centro_custo_id, t.tipo_documento or "DESPESA", to_dec(t.valor_bruto))

    centros_detalhe = []
    for cc_id, rub_map in sorted(por_cc.items()):
        total_cc = sum(rub_map.values(), Decimal("0.00"))
        centros_detalhe.append({
            "centro_custo_id": None if cc_id == "SEM_CENTRO_CUSTO" else cc_id,
            "centro_custo_nome": cc_nomes.get(cc_id, "Sem Centro de Custo"),
            "total": str(total_cc),
            "rubricas": {k: str(v) for k, v in sorted(rub_map.items())},
        })

    return {
        "success": True,
        "competencia": f"{ano}-{mes:02d}",
        "total_geral": str(total_geral),
        "por_centro_custo": centros_detalhe,
        "por_rubrica": {k: str(v) for k, v in sorted(por_rubrica.items())},
    }


@router.get("/audit-logs")
def listar_audit_logs_v2(
    limit: int = Query(50, ge=1, le=200),
    acao: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    q = db.query(AuditLog).filter(AuditLog.tenant_id == ctx.tenant_id)
    if acao:
        q = q.filter(AuditLog.acao == acao.strip().upper())

    logs = q.order_by(AuditLog.criado_em.desc()).limit(limit).all()
    return {
        "success": True,
        "total": len(logs),
        "logs": [
            {
                "id": log.id,
                "usuario_email": log.usuario_email,
                "acao": log.acao,
                "entidade": log.entidade,
                "entidade_id": log.entidade_id,
                "dados_antes": log.dados_antes,
                "dados_depois": log.dados_depois,
                "ip_origem": log.ip_origem,
                "criado_em": log.criado_em.isoformat(),
            }
            for log in logs
        ],
    }


@router.get("/audit-logs/verificar-integridade")
def verificar_integridade_audit_logs_v2(
    limit: int = Query(500, ge=1, le=5000),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    from .deps import verificar_cadeia_audit_v2

    return {"success": True, **verificar_cadeia_audit_v2(db, ctx.tenant_id, limit=limit)}


class DreReceitaItemIn(BaseModel):
    competencia: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    canal_loja: str = Field(..., min_length=1, max_length=120)
    origem: str = Field(default="MANUAL", max_length=30)
    receita_bruta: Decimal = Field(default=Decimal("0.00"), ge=0)
    deducoes_devolucoes: Decimal = Field(default=Decimal("0.00"), ge=0)
    taxas_adquirente: Decimal = Field(default=Decimal("0.00"), ge=0)
    observacao: Optional[str] = Field(default=None, max_length=300)


class DreReceitasLoteIn(BaseModel):
    itens: list[DreReceitaItemIn] = Field(default_factory=list)


class DrePuxarVndaIn(BaseModel):
    ano: int = Field(..., ge=2020, le=2100)
    mes: int = Field(..., ge=1, le=12)


def _carregar_dre_gerencial_db(
    db: Session,
    tenant_id: str,
    ano: int,
    mes: Optional[int],
    regime: str,
    empresa_id: Optional[str],
    centro_custo_id: Optional[str] = None,
) -> dict[str, Any]:
    regime_norm = (regime or "COMPETENCIA").upper()
    if regime_norm not in ("COMPETENCIA", "CAIXA", "VENCIMENTO"):
        regime_norm = "COMPETENCIA"

    dt_ano_ini = date(ano, 1, 1)
    dt_ano_fim = date(ano, 12, 31)

    q = db.query(Titulo).filter(
        Titulo.tenant_id == tenant_id,
        Titulo.deleted_at.is_(None),
        Titulo.status.notin_(("REPROVADO", "CANCELADO")),
    )
    if empresa_id:
        q = q.filter(Titulo.empresa_id == empresa_id)

    if regime_norm == "COMPETENCIA":
        from sqlalchemy import func as _sa_func

        dt_comp_expr = _sa_func.coalesce(Titulo.dt_competencia, Titulo.dt_emissao)
        q = q.filter(dt_comp_expr >= dt_ano_ini, dt_comp_expr <= dt_ano_fim)
    elif regime_norm == "VENCIMENTO":
        q = q.filter(Titulo.dt_vencimento >= dt_ano_ini, Titulo.dt_vencimento <= dt_ano_fim)
    else:
        # Regime de Caixa: títulos efetivamente pagos ou conciliados no ano (filtrado no SQL para evitar OOM)
        from sqlalchemy import func as _sa_func

        dt_caixa_expr = _sa_func.coalesce(Titulo.dt_pagamento, Titulo.dt_vencimento)
        q = q.filter(
            (Titulo.conciliado.is_(True)) | (Titulo.status.in_(["PAGO", "CONCILIADO"])),
            dt_caixa_expr >= dt_ano_ini,
            dt_caixa_expr <= dt_ano_fim,
        )

    titulos = q.all()
    titulos_ids = [t.id for t in titulos]

    rateios_por_titulo: dict[str, list[TituloRateio]] = {}
    if titulos_ids:
        for r in (
            db.query(TituloRateio)
            .filter(TituloRateio.tenant_id == tenant_id, TituloRateio.titulo_id.in_(titulos_ids))
            .all()
        ):
            rateios_por_titulo.setdefault(r.titulo_id, []).append(r)

    planos = {p.id: p for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == tenant_id).all()}
    cc_rows = (
        db.query(CentroCusto)
        .filter(CentroCusto.tenant_id == tenant_id, CentroCusto.ativo.is_(True))
        .order_by(CentroCusto.codigo.asc())
        .all()
    )
    ccustos = {c.id: f"{c.codigo} - {c.nome}" for c in cc_rows}
    # Filtra códigos legados de 5 dígitos (categorias do plano de contas) para manter apenas Centros de Custo reais
    cc_dicts = [
        {
            "id": c.id,
            "codigo": c.codigo,
            "nome": c.nome,
            "bloco": c.bloco or "LOJAS_CANAIS",
            "orcamento_mensal": c.orcamento_mensal or Decimal("0.00"),
            "responsavel": c.responsavel or "",
        }
        for c in cc_rows
        if not (c.codigo and c.codigo.isdigit() and len(c.codigo) == 5)
    ]

    lanc_saidas_todos: list[dict[str, Any]] = []
    lanc_saidas: list[dict[str, Any]] = []
    lanc_rec_tit: list[dict[str, Any]] = []

    for t in titulos:
        if regime_norm == "COMPETENCIA":
            dt_ref = t.dt_competencia or t.dt_emissao
        elif regime_norm == "VENCIMENTO":
            dt_ref = t.dt_vencimento
        else:
            dt_ref = t.dt_pagamento or t.dt_vencimento
        if not dt_ref or dt_ref.year != ano:
            continue

        if t.tipo_movimento == "RECEBER":
            lanc_rec_tit.append({
                "mes": dt_ref.month,
                "valor": to_dec(t.valor_liquido if regime_norm == "CAIXA" else t.valor_bruto),
                "canal_loja": t.favorecido_nome or "Títulos a Receber",
            })
            # Taxa de maquininha/cartão (gravada em t.desconto) entra como despesa variável no DRE de Competência
            taxa_mdr = to_dec(t.desconto)
            if regime_norm != "CAIXA" and taxa_mdr > 0:
                item_taxa = {
                    "mes": dt_ref.month,
                    "valor": taxa_mdr,
                    "secao": "VARIAVEIS_VENDAS",
                    "grupo": "Taxas de Cartão / Maquininha",
                    "conta": "32101 - Taxas de Cartão / Maquininha",
                    "titulo_id": t.id,
                    "numero_documento": t.numero_documento,
                    "favorecido": t.favorecido_nome or "Operadora de Cartão",
                    "dt_ref": dt_ref.isoformat(),
                    "status": "CONCILIADO" if t.conciliado else t.status,
                    "descricao": f"Taxa de maquininha — {t.descricao or t.forma_pgto or 'Cartão'}",
                    "centro_custo_id": t.centro_custo_id,
                    "centro_custo": ccustos.get(t.centro_custo_id, "") if t.centro_custo_id else "",
                }
                lanc_saidas_todos.append(item_taxa)
                if not centro_custo_id or t.centro_custo_id == centro_custo_id:
                    lanc_saidas.append(item_taxa)
            continue

        r_list = rateios_por_titulo.get(t.id)
        if r_list:
            for r in r_list:
                eff_cc_id = r.centro_custo_id or t.centro_custo_id
                pc = planos.get(r.plano_conta_id or t.plano_conta_id)
                cls = dre_engine.classificar_conta_dre(
                    codigo=pc.codigo if pc else None,
                    nome_conta=pc.nome if pc else None,
                    dre_grupo_db=pc.dre_grupo if pc else None,
                    rubrica_fallback=r.rubrica or t.tipo_documento,
                )
                item_dict = {
                    "mes": dt_ref.month,
                    "valor": to_dec(r.valor),
                    "secao": cls["secao"],
                    "grupo": cls["grupo"],
                    "conta": cls["conta"],
                    "titulo_id": t.id,
                    "numero_documento": t.numero_documento,
                    "favorecido": t.favorecido_nome,
                    "dt_ref": dt_ref.isoformat(),
                    "status": "CONCILIADO" if t.conciliado else t.status,
                    "descricao": r.observacao or t.descricao or r.rubrica,
                    "centro_custo_id": eff_cc_id,
                    "centro_custo": ccustos.get(eff_cc_id, ""),
                }
                lanc_saidas_todos.append(item_dict)
                if not centro_custo_id or eff_cc_id == centro_custo_id:
                    lanc_saidas.append(item_dict)
        else:
            eff_cc_id = t.centro_custo_id
            pc = planos.get(t.plano_conta_id)
            cls = dre_engine.classificar_conta_dre(
                codigo=pc.codigo if pc else None,
                nome_conta=pc.nome if pc else None,
                dre_grupo_db=pc.dre_grupo if pc else None,
                rubrica_fallback=t.descricao or t.tipo_documento,
            )
            val_tit = to_dec(t.valor_pago if (regime_norm == "CAIXA" and to_dec(t.valor_pago) > 0) else t.valor_liquido)
            item_dict = {
                "mes": dt_ref.month,
                "valor": val_tit,
                "secao": cls["secao"],
                "grupo": cls["grupo"],
                "conta": cls["conta"],
                "titulo_id": t.id,
                "numero_documento": t.numero_documento,
                "favorecido": t.favorecido_nome,
                "dt_ref": dt_ref.isoformat(),
                "status": "CONCILIADO" if t.conciliado else t.status,
                "descricao": t.descricao or t.tipo_documento,
                "centro_custo_id": eff_cc_id,
                "centro_custo": ccustos.get(eff_cc_id, ""),
            }
            lanc_saidas_todos.append(item_dict)
            if not centro_custo_id or eff_cc_id == centro_custo_id:
                lanc_saidas.append(item_dict)

    # Receitas mensais cadastradas / importadas (Linx PDF, Getnet, Pagar.me, API Vnda, Manual)
    recs_rows = (
        db.query(DreReceitaMensal)
        .filter(
            DreReceitaMensal.tenant_id == tenant_id,
            DreReceitaMensal.competencia.like(f"{ano}-%"),
        )
        .all()
    )
    recs_list = []
    for rm in recs_rows:
        try:
            m_int = int(rm.competencia.split("-")[1])
        except Exception:
            continue
        recs_list.append({
            "id": rm.id,
            "competencia": rm.competencia,
            "mes": m_int,
            "canal_loja": rm.canal_loja,
            "origem": rm.origem,
            "receita_bruta": rm.receita_bruta,
            "deducoes_devolucoes": rm.deducoes_devolucoes,
            "taxas_adquirente": rm.taxas_adquirente,
            "observacao": rm.observacao,
        })

    dre = dre_engine.montar_dre_gerencial(
        ano=ano,
        mes=mes,
        regime=regime_norm,
        lancamentos_saida=lanc_saidas,
        lancamentos_receita_titulos=lanc_rec_tit,
        receitas_mensais=recs_list,
    )
    empresas = [
        {"id": e.id, "nome": e.nome_fantasia or e.razao_social, "cnpj": e.cnpj}
        for e in db.query(Empresa).filter(Empresa.tenant_id == tenant_id, Empresa.ativo.is_(True)).all()
    ]
    dre["empresas"] = empresas
    dre["centros_custo"] = [
        {"id": c["id"], "codigo": c["codigo"], "nome": c["nome"], "bloco": c["bloco"], "orcamento_mensal": float(c["orcamento_mensal"]), "responsavel": c["responsavel"]}
        for c in cc_dicts
    ]
    dre["centro_custo_id"] = centro_custo_id
    dre["visao_centros_custo"] = dre_engine.montar_visao_centros_custo(
        mes=mes,
        centros_cadastrados=cc_dicts,
        lancamentos_saida=lanc_saidas_todos,
        receitas_mensais=recs_list,
        receita_bruta_total=to_dec(dre["kpis"]["receita_bruta"]),
    )
    return dre


@router.get("/relatorios/dre-gerencial")
def dre_gerencial_cfo(
    ano: int = Query(..., ge=2020, le=2100),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    regime: str = Query(default="COMPETENCIA"),
    empresa_id: Optional[str] = Query(default=None),
    centro_custo_id: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    dre = _carregar_dre_gerencial_db(db, ctx.tenant_id, ano, mes, regime, empresa_id, centro_custo_id)
    return {"success": True, "dre": dre}


@router.get("/relatorios/dre-gerencial/exportar")
def exportar_dre_gerencial_cfo(
    ano: int = Query(..., ge=2020, le=2100),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    regime: str = Query(default="COMPETENCIA"),
    empresa_id: Optional[str] = Query(default=None),
    centro_custo_id: Optional[str] = Query(default=None),
    formato: str = Query(default="xlsx", pattern="^(xlsx|html)$"),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    dre = _carregar_dre_gerencial_db(db, ctx.tenant_id, ano, mes, regime, empresa_id, centro_custo_id)
    if formato == "html":
        return HTMLResponse(content=dre_engine.gerar_html_dre(dre))
    xlsx_bytes = dre_engine.gerar_excel_dre(dre)
    nome = f"DRE_CFO_{ano}_{f'{mes:02d}' if mes else 'ANUAL'}_{dre['regime']}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


@router.get("/relatorios/dre-receitas")
def listar_dre_receitas(
    ano: int = Query(..., ge=2020, le=2100),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    q = db.query(DreReceitaMensal).filter(DreReceitaMensal.tenant_id == ctx.tenant_id)
    if mes:
        q = q.filter(DreReceitaMensal.competencia == f"{ano}-{mes:02d}")
    else:
        q = q.filter(DreReceitaMensal.competencia.like(f"{ano}-%"))
    rows = q.order_by(DreReceitaMensal.competencia.desc(), DreReceitaMensal.canal_loja.asc()).all()
    return {
        "success": True,
        "receitas": [
            {
                "id": r.id,
                "competencia": r.competencia,
                "canal_loja": r.canal_loja,
                "origem": r.origem,
                "receita_bruta": float(r.receita_bruta or 0),
                "deducoes_devolucoes": float(r.deducoes_devolucoes or 0),
                "taxas_adquirente": float(r.taxas_adquirente or 0),
                "observacao": r.observacao or "",
            }
            for r in rows
        ],
    }


@router.post("/relatorios/dre-receitas")
def salvar_dre_receitas(
    body: DreReceitasLoteIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    salvos: list[dict[str, Any]] = []
    for it in body.itens:
        canal = it.canal_loja.strip()[:120]
        row = (
            db.query(DreReceitaMensal)
            .filter(
                DreReceitaMensal.tenant_id == ctx.tenant_id,
                DreReceitaMensal.competencia == it.competencia,
                DreReceitaMensal.canal_loja == canal,
            )
            .first()
        )
        if not row:
            row = DreReceitaMensal(
                tenant_id=ctx.tenant_id,
                competencia=it.competencia,
                canal_loja=canal,
            )
            db.add(row)
        row.origem = (it.origem or "MANUAL").strip().upper()[:30]
        row.receita_bruta = to_dec(it.receita_bruta)
        row.deducoes_devolucoes = to_dec(it.deducoes_devolucoes)
        row.taxas_adquirente = to_dec(it.taxas_adquirente)
        row.observacao = (it.observacao or "").strip()[:300] or None
        db.flush()
        salvos.append({
            "id": row.id,
            "competencia": row.competencia,
            "canal_loja": row.canal_loja,
            "origem": row.origem,
            "receita_bruta": float(row.receita_bruta),
            "deducoes_devolucoes": float(row.deducoes_devolucoes),
            "taxas_adquirente": float(row.taxas_adquirente),
            "observacao": row.observacao or "",
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_DRE_RECEITAS",
        "dre_receitas_mensais",
        salvos[0]["id"] if salvos else "lote",
        dados_depois={"qtd": len(salvos)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "receitas": salvos}


@router.post("/relatorios/dre-receitas/importar")
async def importar_dre_receitas_arquivo(
    arquivo: UploadFile = File(...),
    competencia: str = Form(...),
    salvar_automatico: bool = Form(default=True),
    request: Request = None,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw = await arquivo.read()
    try:
        extraido = dre_engine.extrair_receitas_arquivo(raw, arquivo.filename or "receitas.pdf", competencia.strip()[:7])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Falha ao ler arquivo de receitas: {exc}") from exc

    itens_ext = extraido.get("receitas") or []
    salvos: list[dict[str, Any]] = []
    if salvar_automatico and itens_ext:
        for it in itens_ext:
            canal = str(it["canal_loja"]).strip()[:120]
            row = (
                db.query(DreReceitaMensal)
                .filter(
                    DreReceitaMensal.tenant_id == ctx.tenant_id,
                    DreReceitaMensal.competencia == it["competencia"],
                    DreReceitaMensal.canal_loja == canal,
                )
                .first()
            )
            if not row:
                row = DreReceitaMensal(
                    tenant_id=ctx.tenant_id,
                    competencia=it["competencia"],
                    canal_loja=canal,
                )
                db.add(row)
            row.origem = str(it.get("origem") or "LINX_PDF")[:30]
            row.receita_bruta = to_dec(it.get("receita_bruta"))
            row.deducoes_devolucoes = to_dec(it.get("deducoes_devolucoes"))
            row.taxas_adquirente = to_dec(it.get("taxas_adquirente"))
            row.observacao = str(it.get("observacao") or "")[:300] or None
            db.flush()
            salvos.append({
                "id": row.id,
                "competencia": row.competencia,
                "canal_loja": row.canal_loja,
                "origem": row.origem,
                "receita_bruta": float(row.receita_bruta),
                "deducoes_devolucoes": float(row.deducoes_devolucoes),
                "taxas_adquirente": float(row.taxas_adquirente),
                "observacao": row.observacao or "",
            })
        db.commit()

    return {
        "success": True,
        "origem": extraido.get("origem"),
        "arquivo": extraido.get("arquivo"),
        "receitas": salvos if salvar_automatico else itens_ext,
        "qtd_detectadas": len(itens_ext),
    }


@router.post("/relatorios/dre-receitas/puxar-vnda")
def puxar_receita_vnda_para_dre(
    body: DrePuxarVndaIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = db.query(VndaConfig).filter(VndaConfig.tenant_id == ctx.tenant_id).first()
    token = ""
    if cfg and cfg.api_token_enc:
        try:
            token = descriptografar_texto(cfg.api_token_enc).strip()
        except Exception:
            token = ""
    if not token:
        raise HTTPException(
            status_code=400,
            detail="Configure primeiro o Token Bearer em Auditoria Olist Vnda para importar receitas automaticamente.",
        )

    ultimo_dia = calendar.monthrange(body.ano, body.mes)[1]
    p_ini = date(body.ano, body.mes, 1).isoformat()
    p_fim = date(body.ano, body.mes, ultimo_dia).isoformat()
    comp = f"{body.ano}-{body.mes:02d}"

    try:
        api_res = vnda_core.consultar_pedidos_vnda_api(
            api_url=cfg.api_url or "https://api.vnda.com.br",
            api_token=token,
            shop_host=cfg.shop_host or "",
            periodo_inicio=p_ini,
            periodo_fim=p_fim,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Erro ao consultar API Olist Vnda: {exc}") from exc

    canais_gravar = [
        (
            "E-commerce / Olist Vnda",
            api_res["ecommerce"]["com_frete"]["confirmados"],
            api_res["ecommerce"]["com_frete"]["cancelados"],
        ),
        (
            "Direct / Social Selling",
            api_res["direct"]["com_frete"]["confirmados"],
            api_res["direct"]["com_frete"]["cancelados"],
        ),
    ]
    salvos: list[dict[str, Any]] = []
    for canal, bruto, canc in canais_gravar:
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
            row = DreReceitaMensal(tenant_id=ctx.tenant_id, competencia=comp, canal_loja=canal)
            db.add(row)
        row.origem = "VNDA_API"
        row.receita_bruta = to_dec(bruto)
        row.deducoes_devolucoes = to_dec(canc)
        row.taxas_adquirente = Decimal("0.00")
        row.observacao = f"API Vnda ({api_res['qtd_pedidos_lidos']} pedidos em {p_ini}..{p_fim})"
        db.flush()
        salvos.append({
            "id": row.id,
            "competencia": row.competencia,
            "canal_loja": row.canal_loja,
            "origem": row.origem,
            "receita_bruta": float(row.receita_bruta),
            "deducoes_devolucoes": float(row.deducoes_devolucoes),
            "taxas_adquirente": 0.0,
            "observacao": row.observacao,
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "PUXAR_DRE_RECEITA_VNDA",
        "dre_receitas_mensais",
        comp,
        dados_depois={"qtd_canais": len(salvos), "pedidos": api_res["qtd_pedidos_lidos"]},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "receitas": salvos, "qtd_pedidos_lidos": api_res["qtd_pedidos_lidos"]}


@router.delete("/relatorios/dre-receitas/{receita_id}")
def excluir_dre_receita(
    receita_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    row = (
        db.query(DreReceitaMensal)
        .filter(DreReceitaMensal.id == receita_id, DreReceitaMensal.tenant_id == ctx.tenant_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Receita DRE não encontrada.")
    db.delete(row)
    db.commit()
    return {"success": True}


class PeriodoContabilActionIn(BaseModel):
    ano: int = Field(..., ge=2020, le=2100)
    mes: int = Field(..., ge=1, le=12)
    observacao: Optional[str] = Field(default="", max_length=500)


@router.get("/periodos-contabeis")
def listar_periodos_contabeis(
    ano: Optional[int] = Query(default=None, ge=2020, le=2100),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    from ...db.models import PeriodoContabil

    q = db.query(PeriodoContabil).filter(PeriodoContabil.tenant_id == ctx.tenant_id)
    if ano:
        q = q.filter(PeriodoContabil.ano == ano)
    rows = q.order_by(PeriodoContabil.ano.desc(), PeriodoContabil.mes.desc()).all()
    return {
        "success": True,
        "periodos": [
            {
                "id": p.id,
                "ano": p.ano,
                "mes": p.mes,
                "competencia": f"{p.ano}-{p.mes:02d}",
                "status": p.status,
                "fechado_por_email": p.fechado_por_email,
                "fechado_em": p.fechado_em.isoformat() if p.fechado_em else None,
                "observacao": p.observacao or "",
            }
            for p in rows
        ],
    }


@router.post("/periodos-contabeis/fechar")
def fechar_periodo_contabil(
    body: PeriodoContabilActionIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR")),
    db: Session = Depends(get_db),
):
    from datetime import datetime, timezone
    from ...db.models import PeriodoContabil

    row = (
        db.query(PeriodoContabil)
        .filter(
            PeriodoContabil.tenant_id == ctx.tenant_id,
            PeriodoContabil.ano == body.ano,
            PeriodoContabil.mes == body.mes,
        )
        .first()
    )
    agora = datetime.now(timezone.utc)
    if not row:
        row = PeriodoContabil(
            tenant_id=ctx.tenant_id,
            ano=body.ano,
            mes=body.mes,
            status="FECHADO",
            fechado_por_id=ctx.usuario.id if ctx.usuario else None,
            fechado_por_email=ctx.usuario.email if ctx.usuario else None,
            fechado_em=agora,
            observacao=(body.observacao or "").strip() or None,
        )
        db.add(row)
    else:
        row.status = "FECHADO"
        row.fechado_por_id = ctx.usuario.id if ctx.usuario else None
        row.fechado_por_email = ctx.usuario.email if ctx.usuario else None
        row.fechado_em = agora
        if body.observacao:
            row.observacao = body.observacao.strip()

    comp = f"{body.ano}-{body.mes:02d}"
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "FECHAR_PERIODO_CONTABIL",
        "periodos_contabeis",
        comp,
        dados_depois={"ano": body.ano, "mes": body.mes, "status": "FECHADO"},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "competencia": comp, "status": "FECHADO"}


@router.post("/periodos-contabeis/reabrir")
def reabrir_periodo_contabil(
    body: PeriodoContabilActionIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    from ...db.models import PeriodoContabil

    row = (
        db.query(PeriodoContabil)
        .filter(
            PeriodoContabil.tenant_id == ctx.tenant_id,
            PeriodoContabil.ano == body.ano,
            PeriodoContabil.mes == body.mes,
        )
        .first()
    )
    comp = f"{body.ano}-{body.mes:02d}"
    if row:
        row.status = "ABERTO"
        if body.observacao:
            row.observacao = body.observacao.strip()
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "REABRIR_PERIODO_CONTABIL",
            "periodos_contabeis",
            comp,
            dados_depois={"ano": body.ano, "mes": body.mes, "status": "ABERTO", "motivo": body.observacao or ""},
            ip=extrair_ip(request),
        )
        db.commit()
    return {"success": True, "competencia": comp, "status": "ABERTO"}


@router.get("/relatorios/cockpit-cfo")
def cockpit_cfo_v2(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    """Painel Executivo CFO: KPIs de caixa 7d, vencimentos do dia, alertas críticos
    (NF-e canceladas SEFAZ, OFX pendentes, Microvix pendentes, GNRE) e próximos vencimentos."""
    from datetime import timedelta
    from sqlalchemy import and_, case, func
    from ...db.models import ContaBancaria, ExtratoTransacao, GnreGuia

    hoje = date.today()
    em_7d = hoje + timedelta(days=7)

    is_aberto = and_(
        Titulo.deleted_at.is_(None),
        Titulo.conciliado.is_(False),
        Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO", "CANCELADO")),
    )
    is_pagar = Titulo.tipo_movimento == "PAGAR"
    is_receber = Titulo.tipo_movimento == "RECEBER"

    agg = db.query(
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto, Titulo.dt_vencimento < hoje), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto, Titulo.dt_vencimento == hoje), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto, Titulo.dt_vencimento >= hoje, Titulo.dt_vencimento <= em_7d), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_receber, is_aberto, Titulo.dt_vencimento >= hoje, Titulo.dt_vencimento <= em_7d), Titulo.valor_liquido), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto, Titulo.dt_vencimento == hoje), 1), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto, Titulo.dt_vencimento < hoje), 1), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, Titulo.status == "AGUARDANDO_APROVACAO"), 1), else_=0)), 0),
        func.coalesce(func.sum(case((and_(is_pagar, is_aberto, Titulo.exportado_microvix_em.is_(None)), 1), else_=0)), 0),
    ).filter(Titulo.tenant_id == ctx.tenant_id).one()

    vencidos_val = float(to_dec(agg[0]))
    hoje_val = float(to_dec(agg[1]))
    pagar_7d_val = float(to_dec(agg[2]))
    receber_7d_val = float(to_dec(agg[3]))
    qtd_hoje = int(agg[4] or 0)
    qtd_vencidos = int(agg[5] or 0)
    qtd_aguardando = int(agg[6] or 0)
    qtd_nao_microvix = int(agg[7] or 0)

    from .deps import calcular_saldo_bancario_real

    saldo_atual = float(calcular_saldo_bancario_real(db, ctx.tenant_id))
    caixa_proj_7d = round(saldo_atual + receber_7d_val - pagar_7d_val - vencidos_val, 2)

    qtd_nfe_canceladas = (
        db.query(func.count(Titulo.id))
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            is_aberto,
            Titulo.observacao.contains("ALERTA SEFAZ: NF-e CANCELADA"),
        )
        .scalar()
        or 0
    )
    qtd_ofx_pendentes = (
        db.query(func.count(ExtratoTransacao.id))
        .filter(
            ExtratoTransacao.tenant_id == ctx.tenant_id,
            ExtratoTransacao.conciliado.is_(False),
            ExtratoTransacao.tipo == "DEBIT",
        )
        .scalar()
        or 0
    )
    qtd_gnre_pendentes = (
        db.query(func.count(GnreGuia.id))
        .filter(
            GnreGuia.tenant_id == ctx.tenant_id,
            GnreGuia.status.in_(("PENDENTE", "ERRO", "AGUARDANDO")),
        )
        .scalar()
        or 0
    )

    prox_rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            is_aberto,
        )
        .order_by(Titulo.dt_vencimento.asc(), Titulo.valor_liquido.desc())
        .limit(8)
        .all()
    )

    # Termômetro de Resultado (Lucro/Prejuízo + Margem + Ponto de Equilíbrio) unificado com DRE (DreReceitaMensal + CR)
    resultado_mes: dict[str, Any] = {
        "competencia": f"{hoje.year}-{hoje.month:02d}",
        "receita_bruta": 0.0,
        "receita_liquida": 0.0,
        "margem_contribuicao": 0.0,
        "margem_contribuicao_pct": 0.0,
        "despesas_fixas": 0.0,
        "ebitda": 0.0,
        "lucro_liquido": 0.0,
        "margem_liquida_pct": 0.0,
        "ponto_equilibrio": 0.0,
        "status_resultado": "SEM_RECEITA",
    }
    try:
        dre_mes = _carregar_dre_gerencial_db(
            db=db,
            tenant_id=ctx.tenant_id,
            ano=hoje.year,
            mes=hoje.month,
            regime="COMPETENCIA",
            empresa_id=None,
        )
        dk = dre_mes.get("kpis") or {}
        rec_bruta = float(dk.get("receita_bruta") or 0.0)
        rec_liq = float(dk.get("receita_liquida") or 0.0)
        mc = float(dk.get("margem_contribuicao") or 0.0)
        ebitda_v = float(dk.get("ebitda") or 0.0)
        lucro_liq = float(dk.get("lucro_liquido_operacional") or 0.0)
        desp_fixas = max(0.0, round(mc - ebitda_v, 2))
        mc_pct = round((mc / rec_bruta) * 100.0, 1) if rec_bruta > 0 else 0.0
        marg_liq_pct = round((lucro_liq / rec_bruta) * 100.0, 1) if rec_bruta > 0 else 0.0
        indice_mc = (mc / rec_bruta) if rec_bruta > 0 else 0.0
        ponto_eq = round(desp_fixas / indice_mc, 2) if indice_mc > 0.01 else 0.0
        if rec_bruta <= 0:
            st_res = "SEM_RECEITA"
        elif lucro_liq > 0:
            st_res = "LUCRO"
        elif lucro_liq < 0:
            st_res = "PREJUIZO"
        else:
            st_res = "EQUILIBRIO"
        resultado_mes = {
            "competencia": f"{hoje.year}-{hoje.month:02d}",
            "receita_bruta": round(rec_bruta, 2),
            "receita_liquida": round(rec_liq, 2),
            "margem_contribuicao": round(mc, 2),
            "margem_contribuicao_pct": mc_pct,
            "despesas_fixas": desp_fixas,
            "ebitda": round(ebitda_v, 2),
            "lucro_liquido": round(lucro_liq, 2),
            "margem_liquida_pct": marg_liq_pct,
            "ponto_equilibrio": ponto_eq,
            "status_resultado": st_res,
        }
    except Exception:
        pass

    return {
        "success": True,
        "referencia": hoje.isoformat(),
        "kpis": {
            "saldo_bancos": saldo_atual,
            "vence_hoje_valor": hoje_val,
            "vence_hoje_qtd": qtd_hoje,
            "vencidos_valor": vencidos_val,
            "vencidos_qtd": qtd_vencidos,
            "pagar_7d_valor": pagar_7d_val,
            "receber_7d_valor": receber_7d_val,
            "caixa_projetado_7d": caixa_proj_7d,
            "alerta_caixa_negativo": caixa_proj_7d < 0,
        },
        "resultado_mes": resultado_mes,
        "alertas": {
            "nfe_canceladas_abertas": int(qtd_nfe_canceladas),
            "aguardando_aprovacao": qtd_aguardando,
            "ofx_pendentes": int(qtd_ofx_pendentes),
            "nao_exportados_microvix": qtd_nao_microvix,
            "gnre_pendentes": int(qtd_gnre_pendentes),
        },
        "proximos_vencimentos": [
            {
                "id": t.id,
                "numero_doc": t.numero_documento or "",
                "favorecido": t.favorecido_nome or "",
                "vencimento": t.dt_vencimento.isoformat() if t.dt_vencimento else "",
                "valor": float(to_dec(t.valor_liquido)),
                "forma_pgto": t.forma_pgto or "",
                "cancelada_sefaz": "ALERTA SEFAZ: NF-e CANCELADA" in (t.observacao or ""),
            }
            for t in prox_rows
        ],
    }


class ExportarLoteContabilIn(BaseModel):
    ano: int = Field(..., ge=2020, le=2100)
    mes: int = Field(..., ge=1, le=12)
    layout: str = Field(default="DOMINIO")  # DOMINIO | ALTERDATA | FORTES
    somente_pagos: bool = False
    conta_banco_padrao: str = Field(default="1.1.01.002", max_length=40)
    conta_fornecedores_padrao: str = Field(default="2.1.01.001", max_length=40)


@router.post("/relatorios/exportar-lote-contabil")
def exportar_lote_contabil_v2(
    body: ExportarLoteContabilIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """Exporta lote contábil em Partidas Dobradas (Domínio Sistemas, Alterdata ou Fortes)."""
    from fastapi.responses import Response
    from sqlalchemy import func as _sa_func
    from ...core.exportacao_contabil import gerar_lote_contabil_partidas_dobradas
    from ...db.models import CentroCusto, PlanoConta

    dt_ini = date(body.ano, body.mes, 1)
    dt_fim = date(body.ano, body.mes, calendar.monthrange(body.ano, body.mes)[1])

    q = db.query(Titulo).filter(
        Titulo.tenant_id == ctx.tenant_id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.status.notin_(("REPROVADO", "CANCELADO")),
    )
    if body.somente_pagos:
        q = q.filter(Titulo.dt_pagamento >= dt_ini, Titulo.dt_pagamento <= dt_fim)
    else:
        dt_comp = _sa_func.coalesce(Titulo.dt_competencia, Titulo.dt_emissao)
        q = q.filter(dt_comp >= dt_ini, dt_comp <= dt_fim)

    titulos = q.order_by(Titulo.dt_emissao.asc()).all()
    pc_map = {p.id: p.codigo for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()}
    cc_map = {c.id: c.nome for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()}

    lancs = []
    for t in titulos:
        is_pago = bool(t.conciliado) or t.status in ("PAGO", "CONCILIADO")
        dt_ref = (t.dt_pagamento if (body.somente_pagos and t.dt_pagamento) else (t.dt_competencia or t.dt_emissao))
        lancs.append({
            "data": dt_ref.isoformat() if dt_ref else dt_ini.isoformat(),
            "conta_debito": pc_map.get(t.plano_conta_id or "") or "4.1.01.001",
            "pago": is_pago,
            "valor": to_dec(t.valor_pago if (is_pago and t.valor_pago) else t.valor_liquido),
            "documento": t.numero_documento or t.numero_tx,
            "centro_custo": cc_map.get(t.centro_custo_id or "") or "",
            "cnpj": t.favorecido_doc or "",
            "favorecido": t.favorecido_nome or "",
            "descricao": t.descricao or t.observacao or "",
        })

    raw_bytes, fname, resumo = gerar_lote_contabil_partidas_dobradas(
        lancamentos=lancs,
        layout=body.layout,
        conta_banco_padrao=body.conta_banco_padrao,
        conta_fornecedores_padrao=body.conta_fornecedores_padrao,
    )
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_LOTE_CONTABIL",
        "titulos",
        f"{body.ano}-{body.mes:02d}:{resumo['layout']}",
        dados_depois=resumo,
        ip=extrair_ip(request),
    )
    db.commit()
    return Response(
        content=raw_bytes,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.get("/relatorios/dfc")
def obter_dfc_metodo_direto(
    ano: int = Query(..., ge=2020, le=2100),
    mes: Optional[int] = Query(default=None, ge=1, le=12),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """DFC — Demonstração dos Fluxos de Caixa (Método Direto): Operacional, Investimento e Financiamento."""
    from sqlalchemy import func, or_
    from .deps import calcular_saldo_bancario_real

    if mes:
        dt_ini = date(ano, mes, 1)
        dt_fim = date(ano + (1 if mes == 12 else 0), (mes % 12) + 1, 1) - timedelta(days=1)
    else:
        dt_ini = date(ano, 1, 1)
        dt_fim = date(ano, 12, 31)

    is_liq = or_(Titulo.conciliado.is_(True), Titulo.status.in_(("PAGO", "CONCILIADO")))
    rows = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.deleted_at.is_(None),
            is_liq,
            func.coalesce(Titulo.dt_pagamento, Titulo.dt_vencimento) >= dt_ini,
            func.coalesce(Titulo.dt_pagamento, Titulo.dt_vencimento) <= dt_fim,
        )
        .all()
    )

    op_ent = Decimal("0.00")
    op_sai = Decimal("0.00")
    inv_ent = Decimal("0.00")
    inv_sai = Decimal("0.00")
    fin_ent = Decimal("0.00")
    fin_sai = Decimal("0.00")

    kw_inv = ("INVEST", "CAPEX", "IMOBILIZ", "EQUIPAM", "REFORMA", "OBRA", "MAQUINA")
    kw_fin = ("EMPREST", "MUTUO", "MÚTUO", "FINANCIAM", "DIVIDEND", "LUCRO", "ANTECIP", "PRO-LABORE", "SOCIO")

    for t in rows:
        v = to_dec(t.valor_pago) if to_dec(t.valor_pago) > 0 else to_dec(t.valor_liquido)
        txt = f"{t.descricao or ''} {t.tipo_documento or ''} {t.cod_operacao or ''}".upper()
        if any(k in txt for k in kw_inv):
            if t.tipo_movimento == "RECEBER":
                inv_ent += v
            else:
                inv_sai += v
        elif any(k in txt for k in kw_fin):
            if t.tipo_movimento == "RECEBER":
                fin_ent += v
            else:
                fin_sai += v
        else:
            if t.tipo_movimento == "RECEBER":
                op_ent += v
            else:
                op_sai += v

    ger_op = op_ent - op_sai
    ger_inv = inv_ent - inv_sai
    ger_fin = fin_ent - fin_sai
    variacao = ger_op + ger_inv + ger_fin
    saldo_real = calcular_saldo_bancario_real(db, ctx.tenant_id)

    return {
        "success": True,
        "periodo": {"ano": ano, "mes": mes, "dt_ini": dt_ini.isoformat(), "dt_fim": dt_fim.isoformat()},
        "operacional": {"entradas": float(op_ent), "saidas": float(op_sai), "geracao": float(ger_op)},
        "investimento": {"entradas": float(inv_ent), "saidas": float(inv_sai), "geracao": float(ger_inv)},
        "financiamento": {"entradas": float(fin_ent), "saidas": float(fin_sai), "geracao": float(ger_fin)},
        "variacao_liquida": float(variacao),
        "saldo_caixa_atual": float(saldo_real),
    }


@router.get("/relatorios/consolidado-holding")
def obter_consolidado_holding_e_kpis_cfo(
    ano: int = Query(default=None, ge=2020, le=2100),
    mes: int = Query(default=None, ge=1, le=12),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    """Consolidação Multiempresa (Holding) de todos os workspaces autorizados do usuário + KPIs CFO (PMR, PMP, Ciclo Financeiro)."""
    from ...db.models import Tenant, UsuarioTenantRole
    from .deps import calcular_saldo_bancario_real

    hoje = date.today()
    ano_ref = ano or hoje.year
    mes_ref = mes or hoje.month
    dt_ini = date(ano_ref, mes_ref, 1)
    dt_fim = date(ano_ref + (1 if mes_ref == 12 else 0), (mes_ref % 12) + 1, 1) - timedelta(days=1)

    membros = (
        db.query(Tenant)
        .join(UsuarioTenantRole, UsuarioTenantRole.tenant_id == Tenant.id)
        .filter(UsuarioTenantRole.usuario_id == ctx.usuario.id, UsuarioTenantRole.ativo.is_(True))
        .all()
    )
    if not membros:
        t_cur = db.query(Tenant).filter(Tenant.id == ctx.tenant_id).first()
        membros = [t_cur] if t_cur else []

    empresas_out = []
    tot_caixa = Decimal("0.00")
    tot_rec_mes = Decimal("0.00")
    tot_desp_mes = Decimal("0.00")

    # Para PMR e PMP ponderados
    pmr_num = Decimal("0.00")
    pmr_den = Decimal("0.00")
    pmp_num = Decimal("0.00")
    pmp_den = Decimal("0.00")

    for t in membros:
        saldo_t = calcular_saldo_bancario_real(db, t.id)
        tits_m = (
            db.query(Titulo)
            .filter(
                Titulo.tenant_id == t.id,
                Titulo.deleted_at.is_(None),
                Titulo.status.notin_(("REPROVADO", "CANCELADO")),
                Titulo.dt_vencimento >= dt_ini,
                Titulo.dt_vencimento <= dt_fim,
            )
            .all()
        )
        rec_t = Decimal("0.00")
        desp_t = Decimal("0.00")
        for tit in tits_m:
            v = to_dec(tit.valor_liquido)
            dt_emi = tit.dt_emissao or tit.dt_vencimento
            prazo_raw = (tit.dt_vencimento - dt_emi).days if (tit.dt_vencimento and dt_emi) else 0
            prazo_valido = bool(dt_emi and dt_emi.year >= 2020 and 0 <= prazo_raw <= 365)
            prazo = prazo_raw if prazo_valido else 0
            if tit.tipo_movimento == "RECEBER":
                rec_t += v
                if prazo_valido and v > 0:
                    pmr_num += v * Decimal(prazo)
                    pmr_den += v
            else:
                desp_t += v
                if prazo_valido and v > 0:
                    pmp_num += v * Decimal(prazo)
                    pmp_den += v

        # Unifica receitas lançadas no DRE (Lojas/E-commerce/Adquirentes) quando não estão no Contas a Receber
        comp_str = f"{ano_ref}-{mes_ref:02d}"
        rec_dre_rows = (
            db.query(DreReceitaMensal)
            .filter(DreReceitaMensal.tenant_id == t.id, DreReceitaMensal.competencia == comp_str)
            .all()
        )
        rec_dre_t = sum((to_dec(r.receita_bruta) for r in rec_dre_rows), Decimal("0.00"))
        rec_efetiva_t = rec_dre_t if rec_dre_t > rec_t else rec_t

        tot_caixa += saldo_t
        tot_rec_mes += rec_efetiva_t
        tot_desp_mes += desp_t
        empresas_out.append({
            "tenant_id": t.id,
            "nome": t.nome_fantasia,
            "saldo_caixa": float(saldo_t),
            "receita_mes": float(rec_efetiva_t),
            "despesa_mes": float(desp_t),
            "resultado_mes": float(rec_efetiva_t - desp_t),
        })

    resultado_tot = tot_rec_mes - tot_desp_mes
    margem_pct = float(((resultado_tot / tot_rec_mes) * Decimal("100")).quantize(Decimal("0.1"))) if tot_rec_mes > 0 else 0.0
    pmr_dias = float((pmr_num / pmr_den).quantize(Decimal("0.1"))) if pmr_den > 0 else 0.0
    pmp_dias = float((pmp_num / pmp_den).quantize(Decimal("0.1"))) if pmp_den > 0 else 0.0
    ciclo_fin = round(pmr_dias - pmp_dias, 1)

    return {
        "success": True,
        "periodo": {"ano": ano_ref, "mes": mes_ref},
        "consolidado": {
            "qtd_empresas": len(empresas_out),
            "saldo_caixa_total": float(tot_caixa),
            "receita_mes": float(tot_rec_mes),
            "despesa_mes": float(tot_desp_mes),
            "resultado_mes": float(resultado_tot),
            "margem_pct": margem_pct,
        },
        "kpis_cfo": {
            "pmr_dias": pmr_dias,
            "pmp_dias": pmp_dias,
            "ciclo_financeiro_dias": ciclo_fin,
            "diagnostico_ciclo": (
                "Ciclo negativo (excelente): fornecedores financiam sua operação."
                if ciclo_fin < 0
                else ("Ciclo equilibrado." if ciclo_fin <= 15 else "Atenção: ciclo longo exige capital de giro.")
            ),
        },
        "empresas": empresas_out,
    }


class CalibrarSaldoCaixaIn(BaseModel):
    saldo_real_hoje: float


@router.post("/relatorios/calibrar-saldo-caixa")
def calibrar_saldo_caixa_real(
    body: CalibrarSaldoCaixaIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Ajusta o saldo_inicial da conta bancária principal para que o saldo calculado hoje
    bata exatamente no centavo com o extrato real do banco."""
    from ...db.models import ContaBancaria, Empresa
    from .deps import calcular_saldo_bancario_real

    saldo_atual = calcular_saldo_bancario_real(db, ctx.tenant_id)
    alvo = to_dec(body.saldo_real_hoje)
    diferenca = alvo - saldo_atual

    conta = (
        db.query(ContaBancaria)
        .filter(ContaBancaria.tenant_id == ctx.tenant_id, ContaBancaria.ativo.is_(True))
        .order_by(ContaBancaria.criado_em.asc())
        .first()
    )
    if not conta:
        emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
        if not emp:
            raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada neste workspace.")
        conta = ContaBancaria(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            banco_codigo="341",
            banco_nome="Itaú Unibanco (Principal)",
            agencia="0000",
            conta="00000",
            dac="0",
            saldo_inicial=diferenca,
            ativo=True,
        )
        db.add(conta)
        db.flush()
    else:
        conta.saldo_inicial = to_dec(conta.saldo_inicial) + diferenca

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CALIBRAR_SALDO_CAIXA",
        "contas_bancarias",
        conta.id,
        dados_antes={"saldo_calculado_anterior": float(saldo_atual)},
        dados_depois={"saldo_real_hoje": float(alvo), "novo_saldo_inicial": float(conta.saldo_inicial)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "saldo_real_hoje": float(alvo),
        "conta_id": conta.id,
        "conta_nome": conta.banco_nome,
    }
