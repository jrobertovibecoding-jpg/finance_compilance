"""Serviço de domínio: Previsões Recorrentes e Adiantamentos (Onda 3)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import re
from typing import Any, List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ..core.validators import limpar_documento
from ..db.models import (
    Adiantamento,
    AdiantamentoComprovante,
    CentroCusto,
    DespesaRecorrente,
    Fornecedor,
    PlanoConta,
    Titulo,
)
from ..db.session import get_db
from ..api.v2.deps import extrair_ip, garantir_seed_plano_contas_padrao, registrar_audit_v2, to_dec
from .compat_common import (
    _parse_date,
    _resolver_empresa_padrao,
    _resolver_plano_e_ccusto,
)

router = APIRouter(tags=["JR FinCloud v2 - Previsões & Adiantamentos"])

class PrevisaoCompatEntrada(BaseModel):
    loteRecorrencia: Optional[str] = ""
    nome: str
    favorecido: str
    cnpj: Optional[str] = ""
    mesRef: str
    vencimento: str
    valor: float
    tipoValor: Optional[str] = "FIXO"
    ccusto: Optional[str] = "Administrativo"
    obs: Optional[str] = ""


class PrevisaoLoteCompatEntrada(BaseModel):
    itens: List[PrevisaoCompatEntrada]


class PrevisaoEfetivarCompatEntrada(BaseModel):
    valor_real: Optional[float] = None
    titulo_id: Optional[str] = ""


class AdiantamentoCompatEntrada(BaseModel):
    solicitante: str
    ccusto: Optional[str] = "Geral"
    data: str
    valor: float
    forma: Optional[str] = "PIX"
    motivo: Optional[str] = "Adiantamento para despesas operacionais"


class ComprovanteCompatEntrada(BaseModel):
    adiantamento_id: Union[str, int]
    data: str
    tipo: str
    descricao: str
    valor: float


class FechamentoCompatEntrada(BaseModel):
    tipo_fechamento: str = Field(..., description="DEVOLUCAO, REEMBOLSO, EXATO")
    saldo: float
    gerar_reembolso_cp: Optional[bool] = False


def _norm_fav_prev(nome: str) -> str:
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", (nome or "").upper()).split()[:3])


def _serializar_previsao_erp(
    r: DespesaRecorrente,
    cc_map: dict[str, str],
    hoje: date,
    titulo_vinc: Optional[Titulo] = None,
) -> dict:
    dia = min(max(1, r.dia_vencimento), 28)
    dt_venc = r.data_vencimento or date(hoje.year, hoje.month, dia)
    status_norm = "EFETIVADA" if (r.status or "").strip().upper() == "EFETIVADA" else "PREVISAO"
    if titulo_vinc is not None:
        pago = bool(titulo_vinc.conciliado) or titulo_vinc.status in ("PAGO", "CONCILIADO")
        tit_status = "CONCILIADO" if pago else "ABERTO"
        tit_venc = titulo_vinc.dt_vencimento.isoformat() if titulo_vinc.dt_vencimento else ""
        tit_existe = True
    else:
        tit_status = ""
        tit_venc = ""
        tit_existe = False

    return {
        "id": r.id,
        "loteRecorrencia": r.lote_recorrencia or "",
        "nome": r.nome,
        "favorecido": r.favorecido_nome or r.nome,
        "cnpj": r.favorecido_cnpj or "",
        "mesRef": r.mes_ref or f"{dt_venc.month:02d}/{dt_venc.year}",
        "vencimento": dt_venc.isoformat(),
        "valor": float(to_dec(r.valor_estimado)),
        "tipoValor": r.tipo_valor,
        "ccusto": r.ccusto_nome or cc_map.get(r.centro_custo_id or "") or "Geral",
        "status": status_norm,
        "obs": r.obs or r.indice_reajuste or "",
        "titulo_efetivado_id": (titulo_vinc.id if titulo_vinc else (r.titulo_efetivado_id or "")),
        "titulo_existe": tit_existe,
        "titulo_vencimento": tit_venc,
        "titulo_status": tit_status,
    }


@router.get("/previsoes")
def compat_listar_previsoes(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    recs = (
        db.query(DespesaRecorrente)
        .filter(DespesaRecorrente.tenant_id == ctx.tenant_id, DespesaRecorrente.ativo.is_(True))
        .order_by(DespesaRecorrente.data_vencimento.asc(), DespesaRecorrente.dia_vencimento.asc())
        .all()
    )
    garantir_seed_plano_contas_padrao(db, ctx.tenant_id)
    cc_map = {c.id: c.nome for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()}

    tits_all = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "PAGAR")
        .all()
    )
    tits_by_id: dict[str, Titulo] = {t.id: t for t in tits_all}
    consumidos: set[str] = set()
    vinculos_por_prev: dict[str, Optional[Titulo]] = {}

    # 1ª passada: vínculo direto por titulo_efetivado_id
    for r in recs:
        if (r.status or "").strip().upper() != "EFETIVADA":
            continue
        tid = (r.titulo_efetivado_id or "").strip()
        if tid and tid in tits_by_id:
            vinculos_por_prev[r.id] = tits_by_id[tid]
            consumidos.add(tid)

    # 2ª passada: fallback 1-para-1 para previsões efetivadas sem titulo_efetivado_id gravado
    hoje = date.today()
    for r in recs:
        if (r.status or "").strip().upper() != "EFETIVADA" or r.id in vinculos_por_prev:
            continue
        dia = min(max(1, r.dia_vencimento), 28)
        dt_r = r.data_vencimento or date(hoje.year, hoje.month, dia)
        r_cnpj = limpar_documento(r.favorecido_cnpj or "")
        r_fav = _norm_fav_prev(r.favorecido_nome or r.nome or "")
        r_val = float(to_dec(r.valor_estimado))
        r_nome_up = (r.nome or "").strip().upper()

        melhor_t: Optional[Titulo] = None
        melhor_score = -1
        for t in tits_all:
            if t.id in consumidos:
                continue
            t_val = float(to_dec(t.valor_liquido or t.valor_bruto))
            if abs(t_val - r_val) > 0.05:
                continue
            if not t.dt_vencimento or (t.dt_vencimento.year, t.dt_vencimento.month) != (dt_r.year, dt_r.month):
                continue
            t_cnpj = limpar_documento(t.favorecido_doc or "")
            t_fav = _norm_fav_prev(t.favorecido_nome or "")
            cnpj_ok = bool(r_cnpj and t_cnpj and r_cnpj == t_cnpj)
            fav_ok = bool(r_fav and t_fav and (r_fav == t_fav or r_fav.split()[0] == t_fav.split()[0]))
            if not (cnpj_ok or fav_ok):
                continue
            score = 1
            if r_nome_up and r_nome_up in f"{t.descricao or ''} {t.observacao or ''}".upper():
                score += 10
            if t.dt_vencimento == dt_r:
                score += 2
            if score > melhor_score:
                melhor_score = score
                melhor_t = t

        if melhor_t is not None:
            consumidos.add(melhor_t.id)
        vinculos_por_prev[r.id] = melhor_t

    previsoes = [_serializar_previsao_erp(r, cc_map, hoje, vinculos_por_prev.get(r.id)) for r in recs]
    previsoes.sort(key=lambda p: p.get("vencimento") or "9999-99-99")
    return {"success": True, "total": len(previsoes), "previsoes": previsoes}


def _criar_registro_previsao(
    db: Session,
    tenant_id: str,
    emp_id: str,
    prev: PrevisaoCompatEntrada,
) -> DespesaRecorrente:
    cc_obj, pc_obj = _resolver_plano_e_ccusto(db, tenant_id, emp_id, prev.ccusto)
    dt_v = _parse_date(prev.vencimento, date.today()) or date.today()
    cnpj_clean = limpar_documento(prev.cnpj) if prev.cnpj else ""
    return DespesaRecorrente(
        tenant_id=tenant_id,
        empresa_id=emp_id,
        centro_custo_id=cc_obj.id if cc_obj else None,
        plano_conta_id=pc_obj.id if pc_obj else None,
        nome=prev.nome.strip()[:180],
        tipo_valor=(prev.tipoValor or "FIXO").strip().upper()[:20],
        valor_estimado=to_dec(prev.valor),
        periodicidade="MENSAL",
        dia_vencimento=dt_v.day,
        indice_reajuste=(prev.obs or "")[:20] or None,
        lote_recorrencia=(prev.loteRecorrencia or "")[:64] or None,
        favorecido_nome=(prev.favorecido or prev.nome).strip()[:200],
        favorecido_cnpj=(cnpj_clean or prev.cnpj or "").strip()[:20] or None,
        mes_ref=(prev.mesRef or f"{dt_v.month:02d}/{dt_v.year}").strip()[:16],
        data_vencimento=dt_v,
        ccusto_nome=(prev.ccusto or "Geral").strip()[:150],
        obs=(prev.obs or "").strip()[:300] or None,
        status="PREVISAO",
        ativo=True,
    )


@router.post("/previsoes")
def compat_criar_previsao(
    prev: PrevisaoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    rec = _criar_registro_previsao(db, ctx.tenant_id, emp.id, prev)
    db.add(rec)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_depois={"nome": rec.nome, "mes_ref": rec.mes_ref, "valor": str(rec.valor_estimado)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id}


@router.post("/previsoes/lote")
def compat_criar_previsoes_lote(
    lote: PrevisaoLoteCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not lote.itens:
        raise HTTPException(status_code=400, detail="Informe ao menos uma previsão no lote.")
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    criados = []
    for item in lote.itens:
        rec = _criar_registro_previsao(db, ctx.tenant_id, emp.id, item)
        db.add(rec)
        db.flush()
        criados.append(rec.id)

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_PREVISOES_LOTE_ERP",
        "despesas_recorrentes",
        criados[0],
        dados_depois={"qtd": len(criados), "nome": lote.itens[0].nome, "ids": criados},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "qtd": len(criados), "ids": criados}


@router.post("/previsoes/{prev_id}/efetivar")
def compat_efetivar_previsao(
    prev_id: str,
    req: PrevisaoEfetivarCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    rec = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.id == prev_id,
            DespesaRecorrente.tenant_id == ctx.tenant_id,
            DespesaRecorrente.ativo.is_(True),
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Previsão não localizada neste workspace.")

    antes = {"status": rec.status, "valor_estimado": str(rec.valor_estimado)}
    rec.status = "EFETIVADA"
    if req.valor_real is not None and req.valor_real > 0:
        rec.valor_estimado = to_dec(req.valor_real)
    if req.titulo_id and req.titulo_id.strip():
        rec.titulo_efetivado_id = req.titulo_id.strip()[:36]

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EFETIVAR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_antes=antes,
        dados_depois={
            "status": rec.status,
            "valor_estimado": str(rec.valor_estimado),
            "titulo_efetivado_id": rec.titulo_efetivado_id,
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id, "status": rec.status, "valor": float(to_dec(rec.valor_estimado))}


@router.post("/previsoes/{prev_id}/reabrir")
def compat_reabrir_previsao(
    prev_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    rec = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.id == prev_id,
            DespesaRecorrente.tenant_id == ctx.tenant_id,
            DespesaRecorrente.ativo.is_(True),
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Previsão não localizada neste workspace.")

    antes = {"status": rec.status, "titulo_efetivado_id": rec.titulo_efetivado_id}
    rec.status = "PREVISAO"
    rec.titulo_efetivado_id = None

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "REABRIR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_antes=antes,
        dados_depois={"status": "PREVISAO"},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id, "status": rec.status}


@router.delete("/previsoes/{prev_id}")
def compat_excluir_previsao(
    prev_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    rec = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.id == prev_id,
            DespesaRecorrente.tenant_id == ctx.tenant_id,
            DespesaRecorrente.ativo.is_(True),
        )
        .first()
    )
    if not rec:
        raise HTTPException(status_code=404, detail="Previsão não localizada neste workspace.")

    rec.ativo = False
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_PREVISAO_ERP",
        "despesas_recorrentes",
        rec.id,
        dados_antes={"nome": rec.nome, "mes_ref": rec.mes_ref, "status": rec.status},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": rec.id}


@router.delete("/previsoes")
def compat_limpar_previsoes(
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    recs = (
        db.query(DespesaRecorrente)
        .filter(DespesaRecorrente.tenant_id == ctx.tenant_id, DespesaRecorrente.ativo.is_(True))
        .all()
    )
    qtd = len(recs)
    for rec in recs:
        rec.ativo = False
    if qtd > 0:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "LIMPAR_PREVISOES_ERP",
            "despesas_recorrentes",
            ctx.tenant_id,
            dados_antes={"qtd": qtd},
            ip=extrair_ip(request),
        )
    db.commit()
    return {"success": True, "removidas": qtd}


@router.get("/adiantamentos")
def compat_listar_adiantamentos(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    ads = (
        db.query(Adiantamento)
        .filter(Adiantamento.tenant_id == ctx.tenant_id)
        .order_by(Adiantamento.data_liberacao.desc())
        .all()
    )
    comps = (
        db.query(AdiantamentoComprovante)
        .filter(AdiantamentoComprovante.tenant_id == ctx.tenant_id)
        .all()
    )
    comps_map: dict[str, list] = {}
    for c in comps:
        comps_map.setdefault(c.adiantamento_id, []).append(c)

    garantir_seed_plano_contas_padrao(db, ctx.tenant_id)
    cc_map = {c.id: c.nome for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()}
    lista = []
    for a in ads:
        gastos = comps_map.get(a.id, [])
        tot_gastos = sum((to_dec(g.valor) for g in gastos), Decimal("0.00"))
        saldo = to_dec(a.valor_concedido) - tot_gastos
        lista.append({
            "id": a.id,
            "solicitante": a.solicitante,
            "ccusto": cc_map.get(a.centro_custo_id or "") or "Geral",
            "dataLib": a.data_liberacao.isoformat(),
            "valor": float(to_dec(a.valor_concedido)),
            "forma": a.forma,
            "motivo": a.motivo or "",
            "status": a.status,
            "dataFechamento": a.data_fechamento.isoformat() if a.data_fechamento else None,
            "totalComprovado": float(tot_gastos),
            "saldo": float(saldo),
            "gastos": [
                {
                    "id": g.id,
                    "data": g.data_gasto.isoformat(),
                    "tipo": g.tipo_doc,
                    "desc": g.descricao,
                    "valor": float(to_dec(g.valor)),
                }
                for g in gastos
            ],
        })
    return {"success": True, "total": len(lista), "adiantamentos": lista}


@router.post("/adiantamentos")
def compat_criar_adiantamento(
    ad: AdiantamentoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    cc_obj, _ = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, ad.ccusto)
    dt_lib = _parse_date(ad.data, date.today()) or date.today()
    novo = Adiantamento(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        centro_custo_id=cc_obj.id if cc_obj else None,
        solicitante=ad.solicitante.strip()[:150],
        data_liberacao=dt_lib,
        valor_concedido=to_dec(ad.valor),
        forma=(ad.forma or "PIX").strip().upper()[:30],
        motivo=ad.motivo,
        status="ABERTO",
    )
    db.add(novo)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_ADIANTAMENTO_ERP",
        "adiantamentos",
        novo.id,
        dados_depois={"solicitante": novo.solicitante, "valor": str(novo.valor_concedido)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": novo.id}


@router.post("/adiantamentos/comprovantes")
def compat_lancar_comprovante(
    comp: ComprovanteCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    ad = (
        db.query(Adiantamento)
        .filter(Adiantamento.id == str(comp.adiantamento_id), Adiantamento.tenant_id == ctx.tenant_id)
        .first()
    )
    if not ad:
        raise HTTPException(status_code=404, detail="Adiantamento não encontrado.")
    novo = AdiantamentoComprovante(
        tenant_id=ctx.tenant_id,
        adiantamento_id=ad.id,
        data_gasto=_parse_date(comp.data, date.today()) or date.today(),
        tipo_doc=comp.tipo.strip().upper()[:40],
        descricao=comp.descricao.strip()[:255],
        valor=to_dec(comp.valor),
    )
    db.add(novo)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LANCAR_COMPROVANTE_ERP",
        "adiantamento_comprovantes",
        novo.id,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": novo.id}


@router.post("/adiantamentos/{ad_id}/fechar")
def compat_fechar_adiantamento(
    ad_id: str,
    fechamento: FechamentoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    ad = (
        db.query(Adiantamento)
        .filter(Adiantamento.id == ad_id, Adiantamento.tenant_id == ctx.tenant_id)
        .first()
    )
    if not ad:
        raise HTTPException(status_code=404, detail="Adiantamento não encontrado.")
    hoje = date.today()
    status_final = f"QUITADO_{fechamento.tipo_fechamento.upper()}"[:30]
    ad.status = status_final
    ad.data_fechamento = hoje

    if fechamento.gerar_reembolso_cp and fechamento.saldo < 0:
        dif = to_dec(abs(fechamento.saldo))
        db.add(
            Titulo(
                tenant_id=ctx.tenant_id,
                empresa_id=ad.empresa_id,
                centro_custo_id=ad.centro_custo_id,
                tipo_movimento="PAGAR",
                tipo_documento="DESPESA_INTERNA",
                numero_tx=f"REEMB_{ad.id[:8]}",
                numero_documento=f"REEMB-{ad.id[:6].upper()}",
                favorecido_nome=ad.solicitante,
                dt_emissao=hoje,
                dt_vencimento=hoje,
                valor_bruto=dif,
                valor_liquido=dif,
                status="PENDENTE",
                forma_pgto="PIX",
                observacao=f"Reembolso de saldo complementar do adiantamento #{ad.id[:8]}",
            )
        )
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "FECHAR_ADIANTAMENTO_ERP",
        "adiantamentos",
        ad.id,
        dados_depois={"status": status_final},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "status": status_final}

