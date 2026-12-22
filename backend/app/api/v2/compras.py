"""
Motor de Alçadas Dinâmicas & Pedidos de Compra (PO — Procure-to-Pay + 3-Way Match).
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...core.validators import limpar_documento
from ...db.models import AlcadaRegra, CentroCusto, Empresa, OrcamentoMeta, PedidoCompra, Titulo
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec, validar_periodo_aberto

router = APIRouter(prefix="/compras", tags=["Compras (PO) & Alçadas Dinâmicas"])

ROLES_APROVADORES_VALIDOS = {"FINANCEIRO", "DIRETOR_APROVADOR", "OWNER"}
HIERARQUIA_ROLES = {"FINANCEIRO": 1, "DIRETOR_APROVADOR": 2, "OWNER": 3}


class AlcadaRegraCreateIn(BaseModel):
    centro_custo_id: Optional[str] = None
    valor_min: float = Field(default=0.0, ge=0.0)
    valor_max: Optional[float] = Field(default=None, gt=0.0)
    role_aprovador: str = Field(default="DIRETOR_APROVADOR")
    descricao: Optional[str] = Field(default="", max_length=200)


class PedidoCompraCreateIn(BaseModel):
    fornecedor_nome: str = Field(..., min_length=2, max_length=200)
    fornecedor_doc: Optional[str] = Field(default="", max_length=20)
    centro_custo_id: Optional[str] = None
    descricao: str = Field(..., min_length=3, max_length=2000)
    valor_previsto: float = Field(..., gt=0.0)
    dt_prevista_entrega: Optional[str] = None
    observacao: Optional[str] = ""


class PedidoCompraFaturarIn(BaseModel):
    numero_doc: str = Field(..., min_length=1, max_length=80)
    valor_faturado: float = Field(..., gt=0.0)
    vencimento: str
    forma_pgto: str = Field(default="BOLETO", max_length=30)
    forcar_divergencia: bool = False
    justificativa_divergencia: Optional[str] = ""


def resolver_aprovador_por_alcada(
    db: Session,
    tenant_id: str,
    centro_custo_id: Optional[str],
    valor: Decimal,
) -> str:
    """Resolve o perfil mínimo exigido consultando primeiro regras específicas do Centro de Custo,
    depois regras globais do workspace, e por fim fallback ALCADA_DIRETOR_MAX."""
    regras = (
        db.query(AlcadaRegra)
        .filter(AlcadaRegra.tenant_id == tenant_id, AlcadaRegra.ativo.is_(True))
        .all()
    )
    especificas = [r for r in regras if centro_custo_id and r.centro_custo_id == centro_custo_id]
    globais = [r for r in regras if not r.centro_custo_id]

    for grupo in (especificas, globais):
        for r in sorted(grupo, key=lambda x: to_dec(x.valor_min), reverse=True):
            vmin = to_dec(r.valor_min)
            vmax = to_dec(r.valor_max) if r.valor_max is not None else None
            if valor >= vmin and (vmax is None or valor <= vmax):
                return r.role_aprovador

    teto_diretor = to_dec(os.getenv("ALCADA_DIRETOR_MAX", "20000.00"))
    return "OWNER" if valor > teto_diretor else "DIRETOR_APROVADOR"


@router.get("/alcadas")
def listar_alcadas(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    regras = (
        db.query(AlcadaRegra)
        .filter(AlcadaRegra.tenant_id == ctx.tenant_id, AlcadaRegra.ativo.is_(True))
        .order_by(AlcadaRegra.valor_min.asc())
        .all()
    )
    cc_map = {
        c.id: c.nome
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    }
    return {
        "success": True,
        "regras": [
            {
                "id": r.id,
                "centro_custo_id": r.centro_custo_id,
                "centro_custo_nome": cc_map.get(r.centro_custo_id or "", "Global (Todos os CCs)"),
                "valor_min": float(to_dec(r.valor_min)),
                "valor_max": float(to_dec(r.valor_max)) if r.valor_max is not None else None,
                "role_aprovador": r.role_aprovador,
                "descricao": r.descricao or "",
            }
            for r in regras
        ],
    }


@router.post("/alcadas", status_code=status.HTTP_201_CREATED)
def criar_alcada(
    body: AlcadaRegraCreateIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR")),
    db: Session = Depends(get_db),
):
    role_norm = body.role_aprovador.strip().upper()
    if role_norm not in ROLES_APROVADORES_VALIDOS:
        raise HTTPException(status_code=422, detail=f"Perfil aprovador inválido. Use: {sorted(ROLES_APROVADORES_VALIDOS)}")
    if body.valor_max is not None and body.valor_max < body.valor_min:
        raise HTTPException(status_code=422, detail="valor_max deve ser maior ou igual a valor_min.")

    regra = AlcadaRegra(
        tenant_id=ctx.tenant_id,
        centro_custo_id=body.centro_custo_id or None,
        valor_min=to_dec(body.valor_min),
        valor_max=to_dec(body.valor_max) if body.valor_max is not None else None,
        role_aprovador=role_norm,
        descricao=(body.descricao or "").strip() or None,
        ativo=True,
    )
    db.add(regra)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_REGRA_ALCADA",
        "alcada_regras",
        regra.id,
        dados_depois={"cc": regra.centro_custo_id, "role": role_norm, "min": str(regra.valor_min), "max": str(regra.valor_max)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": regra.id}


@router.delete("/alcadas/{regra_id}")
def excluir_alcada(
    regra_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    regra = (
        db.query(AlcadaRegra)
        .filter(AlcadaRegra.id == regra_id, AlcadaRegra.tenant_id == ctx.tenant_id)
        .first()
    )
    if not regra:
        raise HTTPException(status_code=404, detail="Regra de alçada não encontrada.")
    db.delete(regra)
    registrar_audit_v2(db, ctx.tenant_id, ctx.usuario, "EXCLUIR_REGRA_ALCADA", "alcada_regras", regra_id, ip=extrair_ip(request))
    db.commit()
    return {"success": True}


@router.get("/pedidos")
def listar_pedidos_compra(
    status_filtro: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    q = db.query(PedidoCompra).filter(PedidoCompra.tenant_id == ctx.tenant_id)
    if status_filtro and status_filtro.upper() != "TODOS":
        q = q.filter(PedidoCompra.status == status_filtro.upper())
    rows = q.order_by(PedidoCompra.criado_em.desc()).limit(200).all()

    cc_map = {
        c.id: c.nome
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    }
    total_comprometido = sum(
        float(to_dec(p.valor_previsto)) for p in rows if p.status == "APROVADO"
    )
    total_aguardando = sum(
        float(to_dec(p.valor_previsto)) for p in rows if p.status == "AGUARDANDO_APROVACAO"
    )

    return {
        "success": True,
        "resumo": {
            "total_comprometido": round(total_comprometido, 2),
            "total_aguardando": round(total_aguardando, 2),
            "qtd_pedidos": len(rows),
        },
        "pedidos": [
            {
                "id": p.id,
                "numero_po": p.numero_po,
                "fornecedor_nome": p.fornecedor_nome,
                "fornecedor_doc": p.fornecedor_doc or "",
                "centro_custo_id": p.centro_custo_id,
                "centro_custo_nome": cc_map.get(p.centro_custo_id or "", "Geral"),
                "descricao": p.descricao,
                "valor_previsto": float(to_dec(p.valor_previsto)),
                "dt_prevista_entrega": p.dt_prevista_entrega.isoformat() if p.dt_prevista_entrega else None,
                "status": p.status,
                "role_aprovador_exigido": p.role_aprovador_exigido,
                "solicitante_email": p.solicitante_email or "",
                "aprovado_por_email": p.aprovado_por_email or "",
                "titulo_id": p.titulo_id,
                "criado_em": p.criado_em.isoformat() if p.criado_em else "",
            }
            for p in rows
        ],
    }


@router.post("/pedidos", status_code=status.HTTP_201_CREATED)
def criar_pedido_compra(
    body: PedidoCompraCreateIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    val_dec = to_dec(body.valor_previsto)
    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id).first()
    qtd_exist = db.query(PedidoCompra).filter(PedidoCompra.tenant_id == ctx.tenant_id).count()
    num_po = f"PO-{date.today().year}-{qtd_exist + 1:04d}"

    dt_ent = None
    if body.dt_prevista_entrega:
        try:
            dt_ent = date.fromisoformat(body.dt_prevista_entrega[:10])
        except ValueError:
            dt_ent = None

    role_exigido = resolver_aprovador_por_alcada(db, ctx.tenant_id, body.centro_custo_id, val_dec)

    # Checagem preventiva de Orçamento × Comprometido (PO) × Realizado do mês
    dt_ref_orc = dt_ent or date.today()
    orcado_mes = sum(
        (
            to_dec(m.orcamento_mensal)
            for m in db.query(OrcamentoMeta)
            .filter(OrcamentoMeta.tenant_id == ctx.tenant_id, OrcamentoMeta.ano == dt_ref_orc.year)
            .all()
        ),
        Decimal("0.00"),
    )
    alerta_orcamento: Optional[dict] = None
    if orcado_mes > 0:
        dt_ini_m = date(dt_ref_orc.year, dt_ref_orc.month, 1)
        dt_fim_m = date(dt_ref_orc.year + (1 if dt_ref_orc.month == 12 else 0), (dt_ref_orc.month % 12) + 1, 1)
        titulos_mes = sum(
            (
                to_dec(t.valor_liquido)
                for t in db.query(Titulo)
                .filter(
                    Titulo.tenant_id == ctx.tenant_id,
                    Titulo.tipo_movimento == "PAGAR",
                    Titulo.status != "REPROVADO",
                    Titulo.dt_vencimento >= dt_ini_m,
                    Titulo.dt_vencimento < dt_fim_m,
                )
                .all()
            ),
            Decimal("0.00"),
        )
        pos_existentes_mes = Decimal("0.00")
        for po_e in (
            db.query(PedidoCompra)
            .filter(
                PedidoCompra.tenant_id == ctx.tenant_id,
                PedidoCompra.status.in_(["AGUARDANDO_APROVACAO", "APROVADO"]),
            )
            .all()
        ):
            d_e = po_e.dt_prevista_entrega or (po_e.criado_em.date() if po_e.criado_em else date.today())
            if d_e.year == dt_ref_orc.year and d_e.month == dt_ref_orc.month:
                pos_existentes_mes += to_dec(po_e.valor_previsto)
        consumo_atual = titulos_mes + pos_existentes_mes
        consumo_com_po = consumo_atual + val_dec
        excesso = consumo_com_po - orcado_mes
        alerta_orcamento = {
            "competencia": f"{dt_ref_orc.year}-{dt_ref_orc.month:02d}",
            "orcado_mes": float(orcado_mes),
            "consumo_atual": float(consumo_atual),
            "consumo_com_po": float(consumo_com_po),
            "estourou": bool(excesso > 0),
            "excesso": float(excesso) if excesso > 0 else 0.0,
        }

    po = PedidoCompra(
        tenant_id=ctx.tenant_id,
        numero_po=num_po,
        empresa_id=emp.id if emp else None,
        centro_custo_id=body.centro_custo_id or None,
        fornecedor_nome=body.fornecedor_nome.strip(),
        fornecedor_doc=limpar_documento(body.fornecedor_doc or "") or None,
        descricao=body.descricao.strip(),
        valor_previsto=val_dec,
        dt_prevista_entrega=dt_ent,
        status="AGUARDANDO_APROVACAO",
        role_aprovador_exigido=role_exigido,
        solicitante_id=ctx.usuario.id if ctx.usuario else None,
        solicitante_email=ctx.usuario.email if ctx.usuario else None,
        observacao=(body.observacao or "").strip() or None,
    )
    db.add(po)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_PEDIDO_COMPRA",
        "pedidos_compra",
        po.id,
        dados_depois={
            "numero_po": num_po,
            "valor": str(val_dec),
            "role_exigido": role_exigido,
            "estourou_orcamento": bool(alerta_orcamento and alerta_orcamento["estourou"]),
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "id": po.id,
        "numero_po": num_po,
        "role_aprovador_exigido": role_exigido,
        "alerta_orcamento": alerta_orcamento,
    }


@router.post("/pedidos/{po_id}/aprovar")
def aprovar_pedido_compra(
    po_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    po = (
        db.query(PedidoCompra)
        .filter(PedidoCompra.id == po_id, PedidoCompra.tenant_id == ctx.tenant_id)
        .with_for_update()
        .first()
    )
    if not po:
        raise HTTPException(status_code=404, detail="Pedido de Compra não encontrado.")
    if po.status != "AGUARDANDO_APROVACAO":
        raise HTTPException(status_code=409, detail=f"Pedido está em status '{po.status}' e não pode ser aprovado.")

    # Validação de alçada dinâmica (hierarquia de papéis)
    nivel_atual = HIERARQUIA_ROLES.get(ctx.role.upper(), 0)
    nivel_exigido = HIERARQUIA_ROLES.get(po.role_aprovador_exigido.upper(), 2)
    if nivel_atual < nivel_exigido:
        raise HTTPException(
            status_code=403,
            detail=f"Alçada insuficiente: este pedido exige aprovação do perfil '{po.role_aprovador_exigido}'.",
        )

    po.status = "APROVADO"
    po.aprovado_por_email = ctx.usuario.email if ctx.usuario else None
    po.aprovado_em = datetime.now(timezone.utc)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "APROVAR_PEDIDO_COMPRA",
        "pedidos_compra",
        po.id,
        dados_depois={"numero_po": po.numero_po, "status": "APROVADO"},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": po.id, "status": "APROVADO"}


@router.post("/pedidos/{po_id}/reprovar")
def reprovar_pedido_compra(
    po_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    po = (
        db.query(PedidoCompra)
        .filter(PedidoCompra.id == po_id, PedidoCompra.tenant_id == ctx.tenant_id)
        .with_for_update()
        .first()
    )
    if not po:
        raise HTTPException(status_code=404, detail="Pedido de Compra não encontrado.")
    if po.status not in ("AGUARDANDO_APROVACAO", "APROVADO"):
        raise HTTPException(status_code=409, detail=f"Pedido em status '{po.status}' não pode ser reprovado.")

    po.status = "REPROVADO"
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "REPROVAR_PEDIDO_COMPRA",
        "pedidos_compra",
        po.id,
        dados_depois={"numero_po": po.numero_po, "status": "REPROVADO"},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": po.id, "status": "REPROVADO"}


@router.post("/pedidos/{po_id}/faturar")
def faturar_pedido_compra_3way_match(
    po_id: str,
    body: PedidoCompraFaturarIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Converte PO APROVADO em Título no Contas a Pagar com validação 3-Way Match (tolerância de 5%)."""
    po = (
        db.query(PedidoCompra)
        .filter(PedidoCompra.id == po_id, PedidoCompra.tenant_id == ctx.tenant_id)
        .with_for_update()
        .first()
    )
    if not po:
        raise HTTPException(status_code=404, detail="Pedido de Compra não encontrado.")
    if po.status != "APROVADO":
        raise HTTPException(
            status_code=409,
            detail=f"Apenas pedidos APROVADOS podem ser faturados (status atual: {po.status}).",
        )

    try:
        dt_venc = date.fromisoformat(body.vencimento[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="Data de vencimento inválida.")

    hoje = date.today()
    validar_periodo_aberto(db, ctx.tenant_id, hoje)

    val_prev = to_dec(po.valor_previsto)
    val_fat = to_dec(body.valor_faturado)
    diff_pct = (abs(val_fat - val_prev) / val_prev * Decimal("100")) if val_prev > 0 else Decimal("0")

    if diff_pct > Decimal("5.00") and not body.forcar_divergencia:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Divergência 3-Way Match de {diff_pct:.1f}% entre o Pedido {po.numero_po} "
                f"(R$ {val_prev:.2f}) e a NF (R$ {val_fat:.2f}). "
                "Confirme com justificativa se desejar faturar mesmo assim."
            ),
        )

    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id).first()
    obs_po = f"Ref. {po.numero_po}"
    if body.justificativa_divergencia:
        obs_po += f" | Divergência autorizada: {body.justificativa_divergencia.strip()}"

    tx_id = f"PO_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{po.numero_po[-4:]}"
    titulo = Titulo(
        tenant_id=ctx.tenant_id,
        empresa_id=po.empresa_id or (emp.id if emp else None),
        centro_custo_id=po.centro_custo_id,
        tipo_movimento="PAGAR",
        tipo_documento="NF-e",
        numero_tx=tx_id,
        numero_documento=body.numero_doc.strip(),
        favorecido_nome=po.fornecedor_nome,
        favorecido_doc=po.fornecedor_doc,
        dt_emissao=hoje,
        dt_competencia=hoje,
        dt_vencimento=dt_venc,
        valor_bruto=val_fat,
        valor_liquido=val_fat,
        status="APROVADO",
        forma_pgto=(body.forma_pgto or "BOLETO").strip().upper(),
        descricao=po.descricao,
        observacao=obs_po,
        solicitante=po.solicitante_email,
        conciliado=False,
    )
    db.add(titulo)
    db.flush()

    po.status = "FATURADO"
    po.titulo_id = titulo.id

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "FATURAR_PO_3WAY_MATCH",
        "pedidos_compra",
        po.id,
        dados_depois={
            "numero_po": po.numero_po,
            "titulo_id": titulo.id,
            "valor_previsto": str(val_prev),
            "valor_faturado": str(val_fat),
            "diff_pct": f"{diff_pct:.2f}%",
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "po_id": po.id, "titulo_id": titulo.id, "status": "FATURADO"}
