"""Serviço de domínio: Pessoal, Folha DP, Domingos/Feriados e MTLog (Onda 3)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import io
import re
from typing import Any, List, Optional
import unicodedata
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..core.auth_v2 import TenantContext, require_v2_roles
from ..core.colaboradores_filial import resolver_filial_colaborador
from ..core.domingos_feriados_parser import (
    calcular_regra_domingo_feriado,
    mesclar_fontes_domingos_feriados,
    normalizar_equipe_filial,
    parse_pdf_registros_ponto,
    parse_texto_email_domingos_feriados,
)
from ..core.folha_dp_parser import parse_pacote_folha_dp, parse_relatorio_movimentos_dp_pdf
from ..core.mtlog_parser import CAT_LOJAS_PADRAO, parse_pacote_mtlog
from ..core.validators import limpar_documento
from ..db.models import (
    CentroCusto,
    Empresa,
    Fornecedor,
    PlanoConta,
    Titulo,
    TituloItem,
    TituloRateio,
)
from ..db.session import get_db
from ..api.v2.deps import extrair_ip, registrar_audit_v2, to_dec
from .compat_common import (
    _norm_nome_forn,
    _parse_date,
    _resolver_empresa_padrao,
    _resolver_plano_e_ccusto,
    _strip_ref_id,
)
from .remessa_service import (
    _buscar_forn_colaborador,
    _indexar_fornecedores,
)

router = APIRouter(tags=["JR FinCloud v2 - Pessoal, Folha DP & MTLog"])

class PessoalColaboradorItem(BaseModel):
    nome: str
    cpf: Optional[str] = ""
    filial: Optional[str] = ""
    valor: float
    dados_banco: Optional[str] = ""
    pix_chave: Optional[str] = ""
    observacao: Optional[str] = ""


class PessoalLoteEntrada(BaseModel):
    filial: str
    ccusto: Optional[str] = ""
    categoria: str = "12201 - Salários"
    favorecido: Optional[str] = ""
    cnpj_favorecido: Optional[str] = ""
    linha_dig: Optional[str] = ""
    pix_chave: Optional[str] = ""
    numero_doc: str
    vencimento: str
    competencia: Optional[str] = ""
    forma_pgto: Optional[str] = "FOLHA ITAÚ (C/C)"
    cnpj_empresa: Optional[str] = ""
    eh_solar: bool = False
    valor_total: Optional[float] = 0.0
    descricao: Optional[str] = ""
    observacao: Optional[str] = ""
    atualizar_pix_cadastro: bool = False
    colaboradores: List[PessoalColaboradorItem] = []


class PessoalGravarLotesRequest(BaseModel):
    lotes: List[PessoalLoteEntrada]


@router.post("/lancar-despesa/parse-mtlog")
async def compat_parse_mtlog_lote(
    files: List[UploadFile] = File(...),
    categoria_lojas: Optional[str] = Form(default=CAT_LOJAS_PADRAO),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    arquivos: list[tuple[str, bytes]] = []
    for f in files:
        raw = await f.read()
        if raw:
            arquivos.append((f.filename or "arquivo.pdf", raw))
    if not arquivos:
        raise HTTPException(status_code=422, detail="Nenhum arquivo PDF/ZIP enviado.")

    cat_lojas_use = (categoria_lojas or CAT_LOJAS_PADRAO).strip() or CAT_LOJAS_PADRAO
    try:
        res = await run_in_threadpool(parse_pacote_mtlog, arquivos, cat_lojas_use)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Falha ao ler os PDFs da MT-LOG: {exc}")

    if not res.get("success"):
        raise HTTPException(
            status_code=422,
            detail="Nenhum boleto ou demonstrativo MT-LOG reconhecido nos arquivos enviados.",
        )

    doc_sug = res.get("documento") or {}
    cnpj_fav = re.sub(r"\D", "", str(doc_sug.get("cnpj") or ""))
    if cnpj_fav:
        forn_db = (
            db.query(Fornecedor)
            .filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.cnpj_cpf == cnpj_fav)
            .first()
        )
        if forn_db and forn_db.razao_social:
            doc_sug["favorecido"] = forn_db.razao_social
            if forn_db.dados_banco:
                doc_sug["dados_banco"] = forn_db.dados_banco
    return res


@router.post("/pessoal/parse-folha-dp")
async def compat_parse_folha_dp(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    import unicodedata

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")

    try:
        lotes = parse_pacote_folha_dp(raw, file.filename or "folha.zip")
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Não foi possível ler o arquivo da folha: {exc}")

    if not lotes:
        raise HTTPException(
            status_code=422,
            detail="Nenhum colaborador/valor encontrado. Envie o .ZIP ou PDF de 'Extrato Mensal' / 'Relatório de Líquidos' do DP.",
        )

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    _, forn_by_cpf, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    forn_exames_soc = next(
        (
            f
            for f in forn_all
            if (f.razao_social and ("SST MAIS" in f.razao_social.upper() or "RIOMED" in f.razao_social.upper()))
            or (f.categoria_padrao and "21414" in f.categoria_padrao)
        ),
        None,
    )

    for lote in lotes:
        if lote.get("subtipo_dp") == "EXAMES_SOC" and forn_exames_soc:
            lote["favorecido"] = forn_exames_soc.razao_social
            if forn_exames_soc.cnpj_cpf:
                lote["cnpj_favorecido"] = forn_exames_soc.cnpj_cpf
            lote["pix_chave"] = (
                forn_exames_soc.pix_chave or forn_exames_soc.cnpj_cpf or lote.get("pix_chave") or ""
            ).strip()
            fp_pad = (forn_exames_soc.forma_pgto_padrao or "").strip()
            lote["forma_pgto"] = fp_pad if ("PIX" in fp_pad.upper()) else "PIX Chave CNPJ"
        com_conta = 0
        fb_fil = "Solar - Geral" if lote.get("eh_solar") else "A Classificar"
        for colab in lote["colaboradores"]:
            cpf_limpo = limpar_documento(colab.get("cpf") or "")
            f_obj = _buscar_forn_colaborador(colab.get("nome") or "", cpf_limpo, forn_by_cpf, forn_by_nome, forn_lista_norm)
            db_txt = (f_obj.dados_banco.strip() if f_obj and f_obj.dados_banco else "")
            colab["dados_banco"] = db_txt
            colab["conta_ok"] = bool(db_txt)
            if not colab.get("filial") or colab.get("filial") in ("A Classificar", "LALUA - Matriz") and lote.get("tipo_pdf") == "BOLETO_DP":
                fil_cad = (f_obj.categoria_padrao.strip() if f_obj and f_obj.categoria_padrao and f_obj.categoria_padrao.startswith(("Boah -", "Solar -")) else "")
                colab["filial"] = fil_cad or resolver_filial_colaborador(colab.get("nome") or "", fallback=fb_fil)
            if not cpf_limpo and f_obj and f_obj.cnpj_cpf:
                colab["cpf"] = f_obj.cnpj_cpf
            if db_txt:
                com_conta += 1
        lote["qtd_com_conta"] = com_conta
        lote["qtd_total"] = len(lote["colaboradores"])

    return {"success": True, "lotes": lotes}


@router.post("/pessoal/gravar-lotes")
def compat_gravar_lotes_pessoal(
    req: PessoalGravarLotesRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not req.lotes:
        raise HTTPException(status_code=422, detail="Nenhum lote informado para gravação.")

    emp_padrao = _resolver_empresa_padrao(db, ctx.tenant_id)
    todas_emps = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).all()
    emp_solar = next((e for e in todas_emps if "26607445" in limpar_documento(e.cnpj or "") or "SOLAR" in (e.nome_fantasia or "").upper()), None)

    forn_all = (
        db.query(Fornecedor)
        .filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.ativo.is_(True))
        .all()
    )
    _, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    criados = []
    for lote in req.lotes:
        colabs_validos = [c for c in lote.colaboradores if c.valor and c.valor > 0]
        if lote.valor_total and lote.valor_total > 0:
            total_dec = to_dec(lote.valor_total)
        elif colabs_validos:
            total_dec = sum((to_dec(c.valor) for c in colabs_validos), Decimal("0.00"))
        else:
            continue

        emp_alvo = emp_solar if (lote.eh_solar and emp_solar) else emp_padrao
        dt_venc = _parse_date(lote.vencimento, date.today())
        cat_label = (lote.ccusto or lote.categoria or "Geral").strip()
        cc_obj, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, lote.categoria)
        if not cc_obj and cat_label:
            cc_obj, _ = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, cat_label)

        desc_custom = (lote.descricao or "").strip()
        fav_raw = (lote.favorecido or "").strip()[:200]
        if len(colabs_validos) >= 2 and fav_raw:
            fav_norm_chk = _norm_nome_forn(fav_raw)
            nomes_lote_chk = {_norm_nome_forn(c.nome) for c in colabs_validos if (c.nome or "").strip()}
            eh_op_ext_lote = any(op in fav_raw.upper() for op in ("TICKET", "SALVADOR", "TRANSCARD", "METROPASSE", "CAIXA", "FGTS", "INSS", "DARF", "SIND", "SST", "RIOMED"))
            if not eh_op_ext_lote and fav_norm_chk in nomes_lote_chk:
                fav_raw = ""
        fav_nome = (
            fav_raw
            or (desc_custom[:200] if desc_custom else "")
            or f"{lote.categoria.split(' - ')[-1].strip()} — {lote.filial} ({len(colabs_validos)} benef.)".strip()[:200]
        )
        num_tx = f"DP-{uuid.uuid4().hex[:8].upper()}"
        cat_upper = (lote.categoria or "").upper()
        doc_upper = (lote.numero_doc or "").strip().upper()
        tipo_doc_lote = (
            "GFD"
            if ("FGTS" in cat_upper or "GFD" in cat_upper or doc_upper.startswith("GFD"))
            else "FOLHA_LOTE"
        )

        pix_lote = (lote.pix_chave or "").strip()
        linha_raw = (lote.linha_dig or "").strip()
        if not pix_lote and linha_raw.startswith("000201"):
            pix_lote = linha_raw
            linha_raw = ""

        desc_padrao = (
            f"{lote.categoria} | {lote.filial}"
            + (f" ({lote.competencia})" if lote.competencia else "")
            + (f" — {len(colabs_validos)} beneficiário(s)" if colabs_validos else "")
        )
        if desc_custom:
            desc_final = f"{desc_custom} • {lote.categoria} ({len(colabs_validos)} benef.)"[:300]
        else:
            desc_final = desc_padrao[:300]

        motivos_resumo = [
            f"{c.nome.strip().split()[0]}: {c.observacao.strip()}"
            for c in colabs_validos
            if (c.observacao or "").strip()
        ]
        obs_partes = [f"Lote Pessoal: {lote.ccusto or lote.filial} | {len(colabs_validos)} beneficiários"]
        if (lote.observacao or "").strip():
            obs_partes.append(lote.observacao.strip())
        if motivos_resumo:
            obs_partes.append("Obs.: " + " • ".join(motivos_resumo)[:400])

        titulo = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp_alvo.id,
            centro_custo_id=cc_obj.id if cc_obj else None,
            plano_conta_id=pc_obj.id if pc_obj else None,
            tipo_movimento="PAGAR",
            tipo_documento=tipo_doc_lote,
            numero_tx=num_tx,
            numero_documento=lote.numero_doc.strip()[:60] or num_tx,
            favorecido_nome=fav_nome,
            favorecido_doc=limpar_documento(lote.cnpj_favorecido or lote.cnpj_empresa or "") or emp_alvo.cnpj,
            dt_emissao=date.today(),
            dt_vencimento=dt_venc,
            valor_bruto=total_dec,
            valor_liquido=total_dec,
            status="PENDENTE",
            forma_pgto=(lote.forma_pgto or "FOLHA ITAÚ (C/C)").strip().upper()[:30],
            cod_barras=linha_raw[:80] or None,
            pix_chave=pix_lote or None,
            descricao=desc_final,
            observacao=" | ".join(obs_partes),
            solicitante="RH",
            conciliado=False,
        )
        db.add(titulo)
        db.flush()

        prefer_pix_lote = "PIX" in (lote.forma_pgto or "").upper()
        rateio_por_filial: dict[str, Decimal] = {}
        for idx, c in enumerate(colabs_validos, start=1):
            val_c = to_dec(c.valor)
            fil_c = (c.filial or lote.filial or "Geral").strip()
            rateio_por_filial[fil_c] = rateio_por_filial.get(fil_c, Decimal("0.00")) + val_c

            cpf_c = limpar_documento(c.cpf or "")
            pix_c = (c.pix_chave or "").strip()
            db_c = (c.dados_banco or "").strip()
            forn_c = _buscar_forn_colaborador(c.nome, cpf_c, forn_by_doc, forn_by_nome, forn_lista_norm)
            if forn_c:
                if pix_c and (lote.atualizar_pix_cadastro or not (forn_c.pix_chave or "").strip()):
                    forn_c.pix_chave = pix_c[:120]
                if db_c and not (forn_c.dados_banco or "").strip():
                    forn_c.dados_banco = db_c[:200]
                if not cpf_c and forn_c.cnpj_cpf:
                    cpf_c = limpar_documento(forn_c.cnpj_cpf)
                if not db_c and forn_c.dados_banco:
                    db_c = forn_c.dados_banco.strip()
                if not pix_c and forn_c.pix_chave:
                    pix_c = forn_c.pix_chave.strip()

            if prefer_pix_lote and pix_c:
                info_pgto_item = f"PIX: {pix_c}"[:200]
            elif db_c:
                info_pgto_item = db_c[:200]
            elif pix_c:
                info_pgto_item = f"PIX: {pix_c}"[:200]
            else:
                info_pgto_item = ""

            db.add(
                TituloItem(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    numero_item=idx,
                    codigo_produto=cpf_c[:60],
                    descricao=c.nome.strip().upper()[:300],
                    ncm=fil_c[:16],
                    unidade="FOLHA_COLAB",
                    quantidade=Decimal("1.0000"),
                    valor_unitario=val_c,
                    valor_total=val_c,
                    fornecedor_nome=info_pgto_item,
                    numero_nf=titulo.numero_documento,
                    dt_emissao=date.today(),
                )
            )

        # Grava o rateio automático por filial (Matriz, Barra, Paseo, Horto, SDB, Vilas, Solar)
        if total_dec > Decimal("0.00"):
            for fil_nome, val_fil in rateio_por_filial.items():
                cc_r, pc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, fil_nome)
                pct_r = ((val_fil / total_dec) * Decimal("100.00")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
                db.add(
                    TituloRateio(
                        tenant_id=ctx.tenant_id,
                        titulo_id=titulo.id,
                        centro_custo_id=cc_r.id if cc_r else None,
                        plano_conta_id=pc_r.id if pc_r else (pc_obj.id if pc_obj else None),
                        rubrica=lote.categoria[:60],
                        valor=val_fil,
                        percentual=pct_r,
                        observacao=f"Rateio Beneficiários ({fil_nome})",
                    )
                )

        criados.append({
            "id": titulo.id,
            "numero_doc": titulo.numero_documento,
            "favorecido": titulo.favorecido_nome,
            "qtd_colaboradores": len(colabs_validos),
            "valor": float(total_dec),
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "GRAVAR_LOTES_PESSOAL",
        "titulos",
        f"{len(criados)}_lotes",
        dados_depois={"lotes": criados},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "lotes_criados": len(criados), "titulos": criados}


class PessoalBeneficiariosTituloRequest(BaseModel):
    beneficiarios: List[PessoalColaboradorItem]


@router.post("/pessoal/titulos/{id_ref}/beneficiarios")
def compat_salvar_beneficiarios_titulo(
    id_ref: str,
    req: PessoalBeneficiariosTituloRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    validos = [b for b in req.beneficiarios if b.nome.strip() and b.valor and b.valor > 0]

    # Limpa beneficiários e rateios anteriores deste título
    db.query(TituloItem).filter(
        TituloItem.tenant_id == ctx.tenant_id,
        TituloItem.titulo_id == titulo.id,
        TituloItem.unidade == "FOLHA_COLAB",
    ).delete(synchronize_session=False)
    db.query(TituloRateio).filter(
        TituloRateio.tenant_id == ctx.tenant_id,
        TituloRateio.titulo_id == titulo.id,
    ).delete(synchronize_session=False)

    rateio_por_filial: dict[str, Decimal] = {}
    soma_total = Decimal("0.00")
    for idx, c in enumerate(validos, start=1):
        val_c = to_dec(c.valor)
        soma_total += val_c
        fil_c = (c.filial or "Geral").strip()
        rateio_por_filial[fil_c] = rateio_por_filial.get(fil_c, Decimal("0.00")) + val_c
        db.add(
            TituloItem(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                numero_item=idx,
                codigo_produto=limpar_documento(c.cpf or "")[:60],
                descricao=c.nome.strip().upper()[:300],
                ncm=fil_c[:16],
                unidade="FOLHA_COLAB",
                quantidade=Decimal("1.0000"),
                valor_unitario=val_c,
                valor_total=val_c,
                fornecedor_nome=(c.dados_banco or "")[:200],
                numero_nf=titulo.numero_documento,
                dt_emissao=titulo.dt_emissao or date.today(),
            )
        )

    base_pct = soma_total if soma_total > Decimal("0.00") else to_dec(titulo.valor_liquido)
    if base_pct > Decimal("0.00"):
        rubrica = titulo.tipo_documento or "Despesas com Pessoal"
        for fil_nome, val_fil in rateio_por_filial.items():
            cc_r, pc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, titulo.empresa_id, fil_nome)
            pct_r = ((val_fil / base_pct) * Decimal("100.00")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            db.add(
                TituloRateio(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    centro_custo_id=cc_r.id if cc_r else None,
                    plano_conta_id=pc_r.id if pc_r else titulo.plano_conta_id,
                    rubrica=rubrica[:60],
                    valor=val_fil,
                    percentual=pct_r,
                    observacao=f"Rateio Beneficiários ({fil_nome})",
                )
            )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_BENEFICIARIOS_TITULO",
        "titulos",
        titulo.id,
        dados_depois={"qtd_beneficiarios": len(validos), "soma": float(soma_total)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "qtd_beneficiarios": len(validos),
        "soma": float(soma_total),
        "rateios": {k: float(v) for k, v in rateio_por_filial.items()},
    }


@router.post("/pessoal/parse-lista-beneficiarios")
async def compat_parse_lista_beneficiarios(
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Extrai lista de beneficiários (Nome, CPF, Filial, Valor) de PDF, CSV, TXT, XLS ou XLSX
    (ex: relatórios Ticket, Salvadorcard, FGTS Digital ou planilhas internas).
    """
    import csv
    import unicodedata
    import zipfile
    import xml.etree.ElementTree as ET
    from pypdf import PdfReader

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")

    def _norm_n(s: str) -> str:
        nfkd = unicodedata.normalize("NFKD", str(s or ""))
        sem = "".join(c for c in nfkd if not unicodedata.combining(c))
        toks = [t for t in re.sub(r"[^A-Za-z0-9\s]", " ", sem).upper().split() if t not in {"DE", "DA", "DO", "DOS", "DAS"}]
        return " ".join(toks)

    def _parse_val_br(s: str) -> float:
        limpo = re.sub(r"[^\d,\.]", "", str(s or ""))
        if not limpo:
            return 0.0
        if "," in limpo:
            limpo = limpo.replace(".", "").replace(",", ".")
        try:
            return round(float(limpo), 2)
        except Exception:
            return 0.0

    def _inferir_filial_txt(txt: str) -> str:
        up = (txt or "").upper()
        if "SOLAR" in up:
            return "Solar - Geral"
        if "BARRA" in up:
            return "Boah - Barra"
        if "PASEO" in up:
            return "Boah - Paseo"
        if "HORTO" in up:
            return "Boah - Horto"
        if "SDB" in up or "BAHIA" in up:
            return "Boah - SDB"
        if "VILAS" in up:
            return "Boah - Vilas"
        if "MATRIZ" in up:
            return "Boah - Matriz"
        return ""

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    forn_by_cpf = {limpar_documento(f.cnpj_cpf): f for f in forn_all if f.cnpj_cpf}
    forn_by_nome = {_norm_n(f.razao_social): f for f in forn_all if f.razao_social}

    fname_low = (file.filename or "").lower()
    linhas_texto: list[str] = []

    if fname_low.endswith(".pdf") or raw[:4] == b"%PDF":
        mov_dp = None
        try:
            mov_dp = parse_relatorio_movimentos_dp_pdf(raw, file.filename or "movimentos.pdf")
        except Exception:
            mov_dp = None
        if mov_dp and mov_dp.get("colaboradores"):
            benefs_mov = []
            _, idx_cpf, idx_nome, idx_lista = _indexar_fornecedores(forn_all)
            for cm in mov_dp["colaboradores"]:
                nome_m = (cm.get("nome") or "").strip().upper()
                f_m = _buscar_forn_colaborador(nome_m, "", idx_cpf, idx_nome, idx_lista) or forn_by_nome.get(_norm_n(nome_m))
                benefs_mov.append({
                    "nome": f_m.razao_social if f_m else nome_m,
                    "cpf": (f_m.cnpj_cpf or "") if f_m else "",
                    "filial": cm.get("filial") or mov_dp.get("ccusto") or "Boah - Matriz",
                    "valor": float(cm.get("liquido") or 0),
                    "dados_banco": (f_m.dados_banco or "") if f_m else "",
                })
            return {"success": True, "beneficiarios": benefs_mov, "total": len(benefs_mov)}

        reader = PdfReader(io.BytesIO(raw))
        for p in reader.pages:
            linhas_texto.extend((p.extract_text() or "").splitlines())
    elif raw[:4] == b"\xd0\xcf\x11\xe0":
        import xlrd
        wb = xlrd.open_workbook(file_contents=raw)
        sh = wb.sheet_by_index(0)
        for r in range(sh.nrows):
            linhas_texto.append(" | ".join(str(sh.cell_value(r, c)).strip() for c in range(sh.ncols)))
    elif raw[:2] == b"PK" and fname_low.endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                root_ss = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in root_ss.iter():
                    if si.tag.endswith("}si") or si.tag == "si":
                        shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"))
            sheets = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if sheets:
                root_sh = ET.fromstring(zf.read(sheets[0]))
                for row_el in root_sh.iter():
                    if row_el.tag.endswith("}row") or row_el.tag == "row":
                        vals = []
                        for c_el in row_el:
                            t_attr = c_el.attrib.get("t", "")
                            v_txt = "".join(ch.text for ch in c_el.iter() if (ch.tag.endswith("}v") or ch.tag == "v" or ch.tag.endswith("}t") or ch.tag == "t") and ch.text)
                            if t_attr == "s" and v_txt.isdigit() and int(v_txt) < len(shared):
                                v_txt = shared[int(v_txt)]
                            vals.append(v_txt.strip())
                        if any(vals):
                            linhas_texto.append(" | ".join(vals))
    else:
        txt = None
        for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        txt = txt or raw.decode("latin-1", errors="replace")
        linhas_texto = txt.splitlines()

    beneficiarios: list[dict] = []
    for ln in linhas_texto:
        ln_s = ln.strip()
        if not ln_s or any(k in ln_s.upper() for k in ("TOTAL", "SUBTOTAL", "VALOR DO PEDIDO", "CNPJ", "PAGINA", "EMISSAO")):
            continue
        # Extrai valores monetários na linha
        vals_br = re.findall(r"\b\d{1,3}(?:\.\d{3})*,\d{2}\b", ln_s)
        vals_dot = re.findall(r"\b\d+\.\d{2}\b", ln_s) if not vals_br else []
        valor = _parse_val_br(vals_br[-1] if vals_br else (vals_dot[-1] if vals_dot else "0"))
        if valor <= 0:
            continue

        # Extrai CPF se houver
        m_cpf = re.search(r"\b(\d{3}\.?\d{3}\.?\d{3}-?\d{2})\b", ln_s)
        cpf_ln = limpar_documento(m_cpf.group(1)) if m_cpf else ""

        # Tenta localizar colaborador cadastrado por CPF ou pelo nome normalizado
        f_obj = forn_by_cpf.get(cpf_ln) if cpf_ln else None
        if not f_obj:
            ln_norm = _norm_n(ln_s)
            for n_key, f_cand in forn_by_nome.items():
                if len(n_key) >= 8 and n_key in ln_norm:
                    f_obj = f_cand
                    break

        if f_obj:
            nome_final = f_obj.razao_social
            cpf_final = f_obj.cnpj_cpf or cpf_ln
            db_final = f_obj.dados_banco or ""
        else:
            # Extrai maior sequência alfabética como nome candidato
            m_nome = re.search(r"([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-ZÁÀÃÂÉÊÍÓÔÕÚÇa-záàãâéêíóôõúç\s]{6,60})", ln_s)
            if not m_nome:
                continue
            nome_final = re.sub(r"\s+", " ", m_nome.group(1)).strip().upper()
            cpf_final = cpf_ln
            db_final = ""

        fil_final = _inferir_filial_txt(ln_s) or "Boah - Matriz"
        beneficiarios.append({
            "nome": nome_final,
            "cpf": cpf_final,
            "filial": fil_final,
            "valor": valor,
            "dados_banco": db_final,
        })

    if not beneficiarios:
        raise HTTPException(
            status_code=422,
            detail="Não encontrei linhas com Nome + Valor neste arquivo. Você pode incluir os beneficiários manualmente na tabela.",
        )

    return {"success": True, "beneficiarios": beneficiarios, "total": len(beneficiarios)}


class DomingoFeriadoColabGravar(BaseModel):
    nome: str
    cpf: Optional[str] = ""
    filial: str = "Boah - Matriz"
    valor: float = 0.0
    forma_pgto: Optional[str] = "PIX"
    pix_chave: Optional[str] = ""
    dados_banco: Optional[str] = ""
    fornecedor_id: Optional[str] = ""
    batidas: List[str] = []
    horas_trabalhadas: Optional[str] = ""
    alerta_ponto: Optional[str] = ""
    regra_desc: Optional[str] = ""
    incluir: bool = True


class DomingosFeriadosGravarRequest(BaseModel):
    tipo_dia: str = "DOMINGO"
    data_trabalho: str
    vencimento: str
    categoria: str = "21412 - Domingos e Feriados Trabalhados"
    emitido_por: Optional[str] = ""
    observacao_geral: Optional[str] = ""
    atualizar_pix_cadastro: bool = True
    colaboradores: List[DomingoFeriadoColabGravar]


def _formatar_data_br_iso_df(raw_dt: str) -> tuple[str, str]:
    s = (raw_dt or "").strip()
    m_br = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", s)
    if m_br:
        return f"{m_br.group(3)}-{m_br.group(2)}-{m_br.group(1)}", s
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        iso = f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"
        return iso, f"{m_iso.group(3)}/{m_iso.group(2)}/{m_iso.group(1)}"
    hoje = date.today()
    return hoje.isoformat(), hoje.strftime("%d/%m/%Y")


@router.post("/pessoal/parse-domingos-feriados")
async def compat_parse_domingos_feriados(
    file: Optional[UploadFile] = File(None),
    texto_email: Optional[str] = Form(None),
    tipo_dia: Optional[str] = Form(None),
    valor_vilas_domingo: float = Form(70.0),
    valor_vilas_feriado: float = Form(70.0),
    valor_demais_domingo: float = Form(33.75),
    valor_demais_feriado: float = Form(0.0),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw_pdf = await file.read() if file is not None else b""
    txt_em = (texto_email or "").strip()
    if not raw_pdf and not txt_em:
        raise HTTPException(
            status_code=422,
            detail="Envie o PDF 'Registros de ponto' ou cole o texto do e-mail de Domingo/Feriado.",
        )

    res_pdf = None
    res_email = None
    try:
        if raw_pdf:
            res_pdf = parse_pdf_registros_ponto(raw_pdf)
        if txt_em:
            res_email = parse_texto_email_domingos_feriados(txt_em)
        merged = mesclar_fontes_domingos_feriados(res_pdf, res_email)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Não foi possível interpretar o arquivo/texto: {exc}")

    colabs_raw = merged.get("colaboradores") or []
    if not colabs_raw:
        raise HTTPException(
            status_code=422,
            detail="Nenhum colaborador reconhecido no PDF ou no texto do e-mail.",
        )

    tipo_final = (
        tipo_dia.strip().upper()
        if tipo_dia and tipo_dia.strip().upper() in {"DOMINGO", "FERIADO"}
        else (merged.get("tipo_dia") or "DOMINGO")
    )
    data_iso = merged.get("data_trabalho") or date.today().isoformat()
    data_br = merged.get("data_trabalho_br") or datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    _, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    titulos_mesma_data = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_documento == "DOMINGO_FERIADO",
            Titulo.status != "CANCELADO",
            or_(
                Titulo.descricao.ilike(f"%{data_br}%"),
                Titulo.observacao.ilike(f"%{data_br}%"),
            ),
        )
        .all()
    )
    nomes_ja_lancados = {_norm_nome_forn(t.favorecido_nome or "") for t in titulos_mesma_data if t.favorecido_nome}

    colaboradores_out: list[dict[str, Any]] = []
    resumo_filiais_map: dict[str, dict[str, Any]] = {}
    total_geral = 0.0
    qtd_pagar = 0
    qtd_pago_folha = 0
    qtd_alertas_ponto = 0
    qtd_sem_dados_pgto = 0

    for col in colabs_raw:
        nome_col = (col.get("nome") or "").strip().upper()
        f_obj = _buscar_forn_colaborador(nome_col, "", forn_by_doc, forn_by_nome, forn_lista_norm)
        if not f_obj:
            f_obj = forn_by_nome.get(_norm_nome_forn(nome_col))

        cpf_col = (f_obj.cnpj_cpf or "").strip() if f_obj else ""
        pix_col = (f_obj.pix_chave or "").strip() if f_obj else ""
        banco_col = (f_obj.dados_banco or "").strip() if f_obj else ""
        forn_id = f_obj.id if f_obj else ""

        filial_orig = (col.get("filial") or "").strip()
        if not filial_orig:
            fil_cad = (f_obj.categoria_padrao.strip() if f_obj and f_obj.categoria_padrao and f_obj.categoria_padrao.startswith(("Boah -", "Solar -")) else "")
            filial_orig = fil_cad or resolver_filial_colaborador(nome_col, fallback="Boah - Matriz")

        regra = calcular_regra_domingo_feriado(
            filial=filial_orig,
            tipo_dia=tipo_final,
            valor_vilas_domingo=valor_vilas_domingo,
            valor_vilas_feriado=valor_vilas_feriado,
            valor_demais_domingo=valor_demais_domingo,
            valor_demais_feriado=valor_demais_feriado,
        )
        filial_norm = regra["filial"]
        ja_lancado = _norm_nome_forn(nome_col) in nomes_ja_lancados
        incluir_item = bool(regra["incluir"]) and not ja_lancado

        if pix_col:
            forma_pgto = "PIX"
        elif banco_col:
            forma_pgto = "FOLHA ITAÚ (C/C)"
        else:
            forma_pgto = "PIX"

        dados_pgto_ok = bool(pix_col or banco_col)
        alerta_ponto = col.get("alerta_ponto") or ""
        if alerta_ponto:
            qtd_alertas_ponto += 1

        if incluir_item:
            total_geral = round(total_geral + float(regra["valor"]), 2)
            qtd_pagar += 1
            if not dados_pgto_ok:
                qtd_sem_dados_pgto += 1
        elif regra["pago_na_folha"]:
            qtd_pago_folha += 1

        rf = resumo_filiais_map.setdefault(
            filial_norm,
            {"filial": filial_norm, "qtd_total": 0, "qtd_pagar": 0, "qtd_pago_folha": 0, "subtotal": 0.0},
        )
        rf["qtd_total"] += 1
        if incluir_item:
            rf["qtd_pagar"] += 1
            rf["subtotal"] = round(rf["subtotal"] + float(regra["valor"]), 2)
        elif regra["pago_na_folha"]:
            rf["qtd_pago_folha"] += 1

        colaboradores_out.append({
            "nome": nome_col,
            "filial": filial_norm,
            "equipe": col.get("equipe") or "",
            "eh_vilas": regra["eh_vilas"],
            "fornecedor_id": forn_id,
            "cpf": cpf_col,
            "pix_chave": pix_col,
            "dados_banco": banco_col,
            "forma_pgto": forma_pgto,
            "conta_ok": bool(banco_col),
            "pix_ok": bool(pix_col),
            "dados_pgto_ok": dados_pgto_ok,
            "batidas": col.get("batidas") or [],
            "qtd_batidas": int(col.get("qtd_batidas") or 0),
            "horas_trabalhadas_fmt": col.get("horas_trabalhadas_fmt") or "",
            "alerta_ponto": alerta_ponto,
            "origem": col.get("origem") or "",
            "valor": regra["valor"],
            "incluir": incluir_item,
            "pago_na_folha": regra["pago_na_folha"],
            "regra_desc": regra["regra_desc"],
            "ja_lancado": ja_lancado,
        })

    return {
        "success": True,
        "data_trabalho": data_iso,
        "data_trabalho_br": data_br,
        "tipo_dia": tipo_final,
        "emitido_por": merged.get("emitido_por") or "",
        "emitido_em": merged.get("emitido_em") or "",
        "equipes": merged.get("equipes") or [],
        "colaboradores": colaboradores_out,
        "resumo_filiais": list(resumo_filiais_map.values()),
        "total_geral": round(total_geral, 2),
        "qtd_total": len(colaboradores_out),
        "qtd_pagar": qtd_pagar,
        "qtd_pago_folha": qtd_pago_folha,
        "qtd_alertas_ponto": qtd_alertas_ponto,
        "qtd_sem_dados_pgto": qtd_sem_dados_pgto,
    }


@router.post("/pessoal/gravar-domingos-feriados")
def compat_gravar_domingos_feriados(
    req: DomingosFeriadosGravarRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    selecionados = [c for c in req.colaboradores if c.incluir and c.valor and c.valor > 0]
    if not selecionados:
        raise HTTPException(
            status_code=422,
            detail="Nenhum colaborador selecionado com valor maior que zero para lançamento.",
        )

    tipo_dia = "FERIADO" if (req.tipo_dia or "").strip().upper() == "FERIADO" else "DOMINGO"
    label_dia = "Feriado" if tipo_dia == "FERIADO" else "Domingo"
    prefixo_doc = "FER" if tipo_dia == "FERIADO" else "DOM"
    data_iso, data_br = _formatar_data_br_iso_df(req.data_trabalho)
    data_slug = data_iso.replace("-", "")
    dt_venc = _parse_date(req.vencimento, date.today())

    emp_padrao = _resolver_empresa_padrao(db, ctx.tenant_id)
    todas_emps = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).all()
    emp_solar = next(
        (e for e in todas_emps if "26607445" in limpar_documento(e.cnpj or "") or "SOLAR" in (e.nome_fantasia or "").upper()),
        None,
    )

    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id).all()
    forn_by_id, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    criados: list[dict[str, Any]] = []
    soma_total = Decimal("0.00")

    for idx, c in enumerate(selecionados, start=1):
        nome_col = (c.nome or "").strip().upper()[:200]
        if not nome_col:
            continue
        _, filial_norm, _ = normalizar_equipe_filial(c.filial)
        eh_solar = "solar" in filial_norm.lower()
        emp_alvo = emp_solar if (eh_solar and emp_solar) else emp_padrao

        _, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, req.categoria)
        cc_obj, _ = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp_alvo.id, filial_norm)

        cpf_limpo = limpar_documento(c.cpf or "")
        forn_obj = (
            forn_by_id.get((c.fornecedor_id or "").strip())
            or _buscar_forn_colaborador(nome_col, cpf_limpo, forn_by_doc, forn_by_nome, forn_lista_norm)
            or forn_by_nome.get(_norm_nome_forn(nome_col))
        )
        pix_in = (c.pix_chave or "").strip()
        banco_in = (c.dados_banco or "").strip()

        if not forn_obj and (cpf_limpo or pix_in or banco_in):
            forn_obj = Fornecedor(
                tenant_id=ctx.tenant_id,
                razao_social=nome_col,
                cnpj_cpf=cpf_limpo or None,
                tipo="COLABORADOR",
                categoria_padrao=filial_norm,
                forma_pgto_padrao="PIX" if pix_in else ("FOLHA ITAÚ (C/C)" if banco_in else "PIX"),
                pix_chave=pix_in or None,
                dados_banco=banco_in or None,
                ativo=True,
            )
            db.add(forn_obj)
            db.flush()
            forn_by_id[forn_obj.id] = forn_obj
            forn_by_nome[_norm_nome_forn(nome_col)] = forn_obj
            if cpf_limpo:
                forn_by_doc[cpf_limpo] = forn_obj
        elif forn_obj and req.atualizar_pix_cadastro:
            if pix_in and pix_in != (forn_obj.pix_chave or "").strip():
                forn_obj.pix_chave = pix_in[:140]
            if banco_in and not (forn_obj.dados_banco or "").strip():
                forn_obj.dados_banco = banco_in

        pix_final = pix_in or ((forn_obj.pix_chave or "").strip() if forn_obj else "")
        banco_final = banco_in or ((forn_obj.dados_banco or "").strip() if forn_obj else "")
        cpf_final = cpf_limpo or (limpar_documento(forn_obj.cnpj_cpf or "") if forn_obj and forn_obj.cnpj_cpf else "")

        forma_raw = (c.forma_pgto or "").strip().upper()
        if not forma_raw:
            forma_raw = "PIX" if pix_final else ("FOLHA ITAÚ (C/C)" if banco_final else "PIX")
        if "FOLHA" in forma_raw or "C/C" in forma_raw:
            forma_norm = "FOLHA ITAÚ (C/C)"
        else:
            forma_norm = "PIX"

        val_dec = to_dec(c.valor)
        soma_total += val_dec
        num_tx = f"DF-{uuid.uuid4().hex[:8].upper()}"
        num_doc = f"{prefixo_doc}-{data_slug}-{idx:02d}"
        batidas_str = ", ".join(c.batidas[:6]) if c.batidas else ""
        desc_parts = [f"{label_dia} Trabalhado ({data_br})", filial_norm]
        if batidas_str:
            desc_parts.append(f"Ponto: {batidas_str}" + (f" ({c.horas_trabalhadas})" if c.horas_trabalhadas else ""))
        obs_parts = [f"Capa Pagamento {label_dia} {data_br}", filial_norm]
        if c.regra_desc:
            obs_parts.append(c.regra_desc)
        if req.observacao_geral:
            obs_parts.append(req.observacao_geral.strip())

        titulo = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp_alvo.id,
            fornecedor_id=forn_obj.id if forn_obj else None,
            centro_custo_id=cc_obj.id if cc_obj else None,
            plano_conta_id=pc_obj.id if pc_obj else None,
            tipo_movimento="PAGAR",
            tipo_documento="DOMINGO_FERIADO",
            numero_tx=num_tx,
            numero_documento=num_doc[:60],
            favorecido_nome=nome_col,
            favorecido_doc=cpf_final[:20] or None,
            dt_emissao=date.today(),
            dt_vencimento=dt_venc,
            valor_bruto=val_dec,
            valor_liquido=val_dec,
            status="PENDENTE",
            forma_pgto=forma_norm[:30],
            pix_chave=(pix_final if forma_norm == "PIX" else "") or None,
            descricao=" • ".join(desc_parts),
            observacao=" | ".join(obs_parts),
            solicitante=(req.emitido_por or "RH").strip()[:120] or "RH",
            conciliado=False,
        )
        db.add(titulo)
        db.flush()

        db.add(
            TituloItem(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                numero_item=1,
                codigo_produto=cpf_final[:60],
                descricao=nome_col[:300],
                ncm=filial_norm[:16],
                unidade="FOLHA_COLAB",
                quantidade=Decimal("1.0000"),
                valor_unitario=val_dec,
                valor_total=val_dec,
                fornecedor_nome=banco_final[:200],
                numero_nf=titulo.numero_documento,
                dt_emissao=date.today(),
            )
        )

        db.add(
            TituloRateio(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                centro_custo_id=cc_obj.id if cc_obj else None,
                plano_conta_id=pc_obj.id if pc_obj else None,
                rubrica=req.categoria[:60],
                valor=val_dec,
                percentual=Decimal("100.0000"),
                observacao=f"{label_dia} Trabalhado {data_br} ({filial_norm})"[:240],
            )
        )

        criados.append({
            "id": titulo.id,
            "numero_doc": titulo.numero_documento,
            "favorecido": titulo.favorecido_nome,
            "filial": filial_norm,
            "valor": float(val_dec),
            "forma_pgto": titulo.forma_pgto,
            "pix_chave": titulo.pix_chave or "",
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "GRAVAR_DOMINGOS_FERIADOS",
        "titulos",
        f"{prefixo_doc}-{data_slug}",
        dados_depois={"tipo_dia": tipo_dia, "data": data_br, "titulos_criados": len(criados), "total": float(soma_total)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "titulos_criados": len(criados),
        "total_lancado": float(soma_total),
        "data_trabalho_br": data_br,
        "tipo_dia": tipo_dia,
        "titulos": criados,
    }

