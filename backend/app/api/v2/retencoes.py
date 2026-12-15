from __future__ import annotations

from datetime import date
from decimal import Decimal
import re
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, require_v2_roles
from ...core.darf_retencoes import associar_guia_a_retencoes, parse_guia_retencao_pdf
from ...db.models import Empresa, PlanoConta, Titulo, TituloImposto
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/retencoes", tags=["Retenções Tributárias & Associação Automática de Guias"])


class GuiaAssociacaoItemIn(BaseModel):
    codigo_receita: str = Field(..., min_length=1, max_length=20)
    denominacao: str = Field(default="", max_length=160)
    tipo_guia: str = Field(default="DARF", max_length=30)
    periodo_apuracao: str = Field(default="", max_length=10)
    dt_vencimento: str = Field(..., min_length=8, max_length=10)
    numero_documento: str = Field(default="", max_length=60)
    numero_recibo: str = Field(default="", max_length=40)
    linha_digitavel: Optional[str] = Field(default=None, max_length=80)
    valor_total: Decimal = Field(..., gt=0)
    retencao_ids: List[str] = Field(default_factory=list)


class ConfirmarAssociacaoGuiasIn(BaseModel):
    guias: List[GuiaAssociacaoItemIn] = Field(..., min_length=1)


def _carregar_retencoes_abertas(db: Session, tenant_id: str) -> list[dict[str, Any]]:
    rows = (
        db.query(TituloImposto, Titulo)
        .join(Titulo, Titulo.id == TituloImposto.titulo_id)
        .filter(
            TituloImposto.tenant_id == tenant_id,
            Titulo.tenant_id == tenant_id,
            Titulo.status != "REPROVADO",
            TituloImposto.status.notin_(("PAGO", "VINCULADO_GUIA")),
            TituloImposto.valor > 0,
        )
        .all()
    )
    out: list[dict[str, Any]] = []
    for imp, tit in rows:
        dt_ref = tit.dt_emissao or tit.dt_vencimento
        comp = dt_ref.strftime("%Y-%m") if dt_ref else ""
        out.append({
            "retencao_id": imp.id,
            "titulo_id": tit.id,
            "numero_documento": tit.numero_documento,
            "favorecido": tit.favorecido_nome,
            "dt_emissao": tit.dt_emissao.isoformat() if tit.dt_emissao else None,
            "competencia": comp,
            "tipo": imp.tipo,
            "aliquota": float(to_dec(imp.aliquota)),
            "valor": float(to_dec(imp.valor)),
            "codigo_receita": imp.codigo_receita or "",
            "status": imp.status,
        })
    return out


@router.post("/analisar-guias")
async def analisar_guias_retencao(
    files: List[UploadFile] = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Lê 1 ou vários PDFs de guias (DARF SENDA 1708/5952, DAM ISS, INSS, IBS/CBS) e cruza com as retenções lançadas."""
    retencoes_abertas = _carregar_retencoes_abertas(db, ctx.tenant_id)
    usadas_ids: set[str] = set()
    resultados: list[dict[str, Any]] = []

    for up in files:
        raw = await up.read()
        if not raw:
            continue
        fname = (up.filename or "guia.pdf").strip()
        guia = parse_guia_retencao_pdf(raw, nome_arquivo=fname)
        disponiveis = [r for r in retencoes_abertas if r["retencao_id"] not in usadas_ids]
        match = associar_guia_a_retencoes(guia, disponiveis)
        if match["status_match"] == "EXATO":
            for rv in match["retencoes_vinculadas"]:
                usadas_ids.add(rv["retencao_id"])
        resultados.append({
            **guia,
            **match,
        })

    return {
        "success": True,
        "qtd_guias": len(resultados),
        "total_retencoes_abertas": len(retencoes_abertas),
        "guias": resultados,
    }


def _resolver_plano_imposto(db: Session, tenant_id: str, codigo_receita: str) -> Optional[str]:
    cod_alvo = "22301"
    if codigo_receita in ("1708", "0561", "0588", "3208", "8045", "5952", "5960", "5979", "5987"):
        cod_alvo = "22305"
    elif codigo_receita in ("ISS", "DAM"):
        cod_alvo = "22302"
    elif codigo_receita in ("1162", "2631", "INSS"):
        cod_alvo = "21405"
    pc = (
        db.query(PlanoConta)
        .filter(
            PlanoConta.tenant_id == tenant_id,
            or_(PlanoConta.codigo == cod_alvo, PlanoConta.codigo.like("223%")),
        )
        .order_by(PlanoConta.codigo.asc())
        .first()
    )
    return pc.id if pc else None


@router.post("/confirmar-associacao")
def confirmar_associacao_guias(
    body: ConfirmarAssociacaoGuiasIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Vincula as guias às retenções `titulo_impostos` e cria o título de pagamento da guia no Contas a Pagar sem duplicar."""
    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada.")

    lancados: list[dict[str, Any]] = []
    duplicados: list[dict[str, Any]] = []

    for g in body.guias:
        cod_barras = re.sub(r"\D", "", g.linha_digitavel or "")[:80] or None
        num_doc = (g.numero_documento or f"{g.tipo_guia}-{g.codigo_receita}-{g.periodo_apuracao or date.today().isoformat()}")[:60]

        # Proteção contra duplicidade por código de barras ou número do documento
        dup_q = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.status != "REPROVADO")
        conds = [Titulo.numero_documento == num_doc]
        if cod_barras:
            conds.append(Titulo.cod_barras == cod_barras)
        existente = dup_q.filter(or_(*conds)).first()
        if existente:
            duplicados.append({"numero_documento": num_doc, "titulo_id": existente.id, "valor": float(to_dec(g.valor_total))})
            continue

        try:
            dt_venc = date.fromisoformat(g.dt_vencimento[:10])
        except ValueError:
            dt_venc = date.today()

        # Atualiza as retenções vinculadas e monta resumo rastreável de NFs
        nfs_resumo: list[str] = []
        if g.retencao_ids:
            imps = (
                db.query(TituloImposto, Titulo)
                .join(Titulo, Titulo.id == TituloImposto.titulo_id)
                .filter(
                    TituloImposto.tenant_id == ctx.tenant_id,
                    TituloImposto.id.in_(g.retencao_ids),
                )
                .all()
            )
            for imp, tit_orig in imps:
                imp.status = "VINCULADO_GUIA"
                imp.codigo_receita = g.codigo_receita[:20]
                imp.dt_vencimento = dt_venc
                nfs_resumo.append(
                    f"NF {tit_orig.numero_documento} ({tit_orig.favorecido_nome[:28]}: {imp.tipo} R$ {to_dec(imp.valor):.2f})"
                )

        fav_nome = (
            f"PREFEITURA — {g.denominacao or 'DAM ISS RETIDO'}"
            if g.tipo_guia == "DAM_ISS"
            else f"RECEITA FEDERAL — DARF {g.codigo_receita}"
        )[:200]
        pa_txt = f"PA {g.periodo_apuracao}" if g.periodo_apuracao else ""
        desc = f"{g.tipo_guia} {g.codigo_receita} {pa_txt} — {g.denominacao}".strip()[:300]
        obs_parts = [f"Recibo: {g.numero_recibo}" if g.numero_recibo else ""]
        if nfs_resumo:
            obs_parts.append("Retenções vinculadas: " + " | ".join(nfs_resumo))
        obs = " • ".join(p for p in obs_parts if p)

        pc_id = _resolver_plano_imposto(db, ctx.tenant_id, g.codigo_receita)
        val_dec = to_dec(g.valor_total)
        novo_tit = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            plano_conta_id=pc_id,
            tipo_movimento="PAGAR",
            tipo_documento="DARF" if g.tipo_guia.startswith("DARF") else "GUIA",
            numero_documento=num_doc,
            favorecido_nome=fav_nome,
            dt_emissao=date.today(),
            dt_vencimento=dt_venc,
            valor_bruto=val_dec,
            valor_liquido=val_dec,
            forma_pgto="GUIA",
            cod_barras=cod_barras,
            descricao=desc,
            observacao=obs or None,
            status="APROVADO",
        )
        db.add(novo_tit)
        db.flush()
        item_out = {
            "titulo_id": novo_tit.id,
            "numero_documento": novo_tit.numero_documento,
            "codigo_receita": g.codigo_receita,
            "valor": float(val_dec),
            "retencoes_vinculadas": len(nfs_resumo),
        }
        lancados.append(item_out)
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "ASSOCIAR_GUIA_RETENCAO",
            "titulos",
            novo_tit.id,
            dados_depois=item_out,
            ip=extrair_ip(request),
        )

    db.commit()
    return {
        "success": True,
        "lancados": lancados,
        "duplicados": duplicados,
    }
