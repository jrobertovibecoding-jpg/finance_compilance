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
from ...core.darf_retencoes import associar_guia_a_retencoes, parse_encargos_folha_pdf, parse_guia_retencao_pdf
from ...db.models import CentroCusto, Empresa, PlanoConta, Titulo, TituloImposto, TituloRateio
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


class RateioEncargoItemIn(BaseModel):
    centro_custo_id: Optional[str] = None
    unidade_nome: str = Field(default="Matriz", max_length=120)
    rubrica: str = Field(..., min_length=1, max_length=60)  # FGTS | CONSIGNADO | INSS | IRRF_FOLHA
    plano_codigo: str = Field(..., min_length=4, max_length=20)  # 21404 | 21401 | 21405 | 21406
    valor: Decimal = Field(..., gt=0)
    observacao: Optional[str] = Field(default=None, max_length=300)


class EncargoGuiaFolhaIn(BaseModel):
    tipo_guia: str = Field(..., pattern="^(GFD|DCTFWEB)$")
    competencia: str = Field(..., min_length=6, max_length=10)  # ex.: 2026-11 ou 11/2026
    dt_vencimento: str = Field(..., min_length=8, max_length=10)
    numero_documento: str = Field(..., min_length=2, max_length=60)
    numero_recibo: Optional[str] = Field(default=None, max_length=40)
    forma_pgto: str = Field(default="GUIA", max_length=30)  # PIX (GFD) | GUIA (DCTFWEB)
    cod_barras: Optional[str] = Field(default=None, max_length=80)
    pix_chave: Optional[str] = Field(default=None, max_length=1000)
    valor_total: Decimal = Field(..., gt=0)
    descricao: str = Field(..., min_length=3, max_length=300)
    observacao: Optional[str] = Field(default=None, max_length=2000)
    rateios: List[RateioEncargoItemIn] = Field(default_factory=list)


class LancarEncargosFolhaIn(BaseModel):
    guias: List[EncargoGuiaFolhaIn] = Field(..., min_length=1)


def _obter_ou_criar_pc_encargo(db: Session, tenant_id: str, codigo: str) -> str:
    nomes_padrao = {
        "21401": "21401 - Salários / Repasse Consignado",
        "21404": "21404 - FGTS",
        "21405": "21405 - INSS / Contribuição Previdenciária",
        "21406": "21406 - IRRF Folha (0561)",
    }
    pc = (
        db.query(PlanoConta)
        .filter(PlanoConta.tenant_id == tenant_id, PlanoConta.codigo == codigo)
        .first()
    )
    if not pc:
        pc = PlanoConta(
            tenant_id=tenant_id,
            codigo=codigo,
            nome=nomes_padrao.get(codigo, f"{codigo} - Encargo Pessoal"),
            macro_grupo="DESPESA FIXA - PESSOAL",
            tipo="DESPESA",
            dre_grupo="DESPESAS_OPERACIONAIS",
            ativo=True,
        )
        db.add(pc)
        db.flush()
    return pc.id


@router.post("/lancar-encargos-folha")
def lancar_encargos_folha(
    body: LancarEncargosFolhaIn,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Lança GFD (FGTS + Empréstimo Consignado separados no rateio) e DARF DCTFWeb
    (INSS Segurados + Patronal/RAT + Terceiros + IRRF 0561 separados no rateio),
    mantendo 1 título único por guia para conciliar exatamente com o OFX bancário.
    """
    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada.")

    ccs_validos = {
        c.id: c
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id, CentroCusto.ativo.is_(True)).all()
    }
    cc_padrao_id = next(iter(ccs_validos.keys()), None)

    lancados: list[dict[str, Any]] = []
    duplicados: list[dict[str, Any]] = []

    for g in body.guias:
        val_tot = to_dec(g.valor_total)
        if g.rateios:
            soma_rat = sum((to_dec(r.valor) for r in g.rateios), Decimal("0.00"))
            if abs(soma_rat - val_tot) > Decimal("0.05"):
                raise HTTPException(
                    status_code=422,
                    detail=f"Soma do rateio da guia {g.numero_documento} (R$ {soma_rat:.2f}) difere do valor total da guia (R$ {val_tot:.2f}).",
                )

        cod_b = re.sub(r"\D", "", g.cod_barras or "")[:80] or None
        pix_c = (g.pix_chave or "").strip() or None
        num_doc = g.numero_documento.strip()[:60]

        conds = [Titulo.numero_documento == num_doc]
        if cod_b:
            conds.append(Titulo.cod_barras == cod_b)
        existente = (
            db.query(Titulo)
            .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.status != "REPROVADO", or_(*conds))
            .first()
        )
        if existente:
            duplicados.append({"numero_documento": num_doc, "titulo_id": existente.id, "valor": float(val_tot)})
            continue

        try:
            dt_venc = date.fromisoformat(g.dt_vencimento[:10])
        except ValueError:
            dt_venc = date.today()

        pc_principal_cod = "21404" if g.tipo_guia == "GFD" else "21405"
        pc_principal_id = _obter_ou_criar_pc_encargo(db, ctx.tenant_id, pc_principal_cod)
        fav = (
            "CAIXA ECONÔMICA FEDERAL — FGTS DIGITAL (GFD)"
            if g.tipo_guia == "GFD"
            else "RECEITA FEDERAL — DARF DCTFWEB (INSS + IRRF 0561)"
        )
        tit = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            plano_conta_id=pc_principal_id,
            centro_custo_id=cc_padrao_id,
            tipo_movimento="PAGAR",
            tipo_documento="GFD" if g.tipo_guia == "GFD" else "DARF",
            numero_documento=num_doc,
            favorecido_nome=fav,
            dt_emissao=date.today(),
            dt_vencimento=dt_venc,
            valor_bruto=val_tot,
            valor_liquido=val_tot,
            forma_pgto=g.forma_pgto.strip().upper()[:30],
            cod_barras=cod_b,
            pix_chave=pix_c,
            descricao=g.descricao.strip()[:300],
            observacao=(g.observacao or "").strip() or None,
            status="APROVADO",
        )
        db.add(tit)
        db.flush()

        for rat in g.rateios:
            pc_rat_id = _obter_ou_criar_pc_encargo(db, ctx.tenant_id, rat.plano_codigo)
            cc_rat_id = rat.centro_custo_id if (rat.centro_custo_id in ccs_validos) else cc_padrao_id
            val_rat = to_dec(rat.valor)
            pct_rat = ((val_rat / val_tot) * Decimal("100")).quantize(Decimal("0.01")) if val_tot > 0 else Decimal("0.00")
            db.add(
                TituloRateio(
                    tenant_id=ctx.tenant_id,
                    titulo_id=tit.id,
                    centro_custo_id=cc_rat_id,
                    plano_conta_id=pc_rat_id,
                    rubrica=rat.rubrica[:60],
                    valor=val_rat,
                    percentual=pct_rat,
                    observacao=(rat.observacao or f"{rat.rubrica} - {rat.unidade_nome}")[:240],
                )
            )
        db.flush()

        res_item = {
            "titulo_id": tit.id,
            "tipo_guia": g.tipo_guia,
            "numero_documento": tit.numero_documento,
            "valor": float(val_tot),
            "qtd_rateios": len(g.rateios),
        }
        lancados.append(res_item)
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "LANCAR_ENCARGOS_FOLHA",
            "titulos",
            tit.id,
            dados_depois=res_item,
            ip=extrair_ip(request),
        )

    db.commit()
    return {
        "success": True,
        "lancados": lancados,
        "duplicados": duplicados,
    }


@router.post("/analisar-encargos-pdf")
async def analisar_encargos_folha_pdf(
    files: List[UploadFile] = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
):
    """Lê 1 ou vários PDFs (GFD, Detalhe Consignado, DARF DCTFWeb, Recibo) e consolida tudo pronto para preencher o modal."""
    consolidado: dict[str, Any] = {
        "competencia": "",
        "dt_vencimento": "",
        "gfd_doc": "",
        "gfd_pix": "",
        "gfd_fgts": 0.0,
        "gfd_consignado": 0.0,
        "consignados": [],
        "dctf_doc": "",
        "dctf_recibo": "",
        "dctf_barras": "",
        "inss_segurados": 0.0,
        "inss_patronal": 0.0,
        "inss_terceiros": 0.0,
        "irrf_0561": 0.0,
        "arquivos_lidos": [],
    }
    consig_agg: dict[str, float] = {}

    for up in files:
        raw = await up.read()
        if not raw:
            continue
        fname = (up.filename or "encargo.pdf").strip()
        d = parse_encargos_folha_pdf(raw, nome_arquivo=fname)
        consolidado["arquivos_lidos"].append({"arquivo": fname, "tipo": d.get("tipo_detectado")})
        for k in ("competencia", "dt_vencimento", "gfd_doc", "gfd_pix", "dctf_doc", "dctf_recibo", "dctf_barras"):
            if d.get(k) and not consolidado[k]:
                consolidado[k] = d[k]
        for k in ("gfd_fgts", "gfd_consignado", "inss_segurados", "inss_patronal", "inss_terceiros", "irrf_0561"):
            if d.get(k) and float(d[k]) > 0:
                consolidado[k] = max(float(consolidado[k]), float(d[k]))
        for c in d.get("consignados") or []:
            nm = str(c["nome"]).strip()
            consig_agg[nm] = round(consig_agg.get(nm, 0.0) + float(c["valor"]), 2)

    if consig_agg:
        consolidado["consignados"] = [{"nome": k, "valor": v} for k, v in consig_agg.items()]

    return {"success": True, "dados": consolidado}
