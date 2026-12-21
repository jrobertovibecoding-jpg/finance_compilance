"""Serviço de domínio: Anexos, Comprovantes PDF e Fechamento ZIP (Onda 3)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import io
from itertools import combinations
import os
from pathlib import Path
import re
from typing import Any, List, Optional
import unicodedata
import uuid

import requests
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ..core.validators import limpar_documento
from ..db.models import (
    CentroCusto,
    DocumentoAnexo,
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
    _strip_ref_id,
)

router = APIRouter(tags=["JR FinCloud v2 - Anexos & Comprovantes"])

def _diretorio_anexos_base() -> Path:
    base = Path("/app/data/anexos") if Path("/app/data").exists() else Path(__file__).resolve().parents[2] / "data" / "anexos"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _supabase_storage_cfg() -> tuple[str, str, str]:
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    bucket = (os.getenv("SUPABASE_STORAGE_BUCKET") or "dossie-anexos").strip()
    return url, key, bucket


@router.get("/titulos/{id_ref}/anexos")
def compat_listar_anexos_titulo(
    id_ref: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    _, raw_id = _strip_ref_id(id_ref)
    anexos = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id == raw_id,
        )
        .order_by(DocumentoAnexo.criado_em.desc())
        .all()
    )
    return {
        "success": True,
        "anexos": [
            {
                "id": a.id,
                "nome_original": a.nome_original,
                "mime_type": a.mime_type,
                "tamanho_bytes": a.tamanho_bytes,
                "criado_em": a.criado_em.isoformat() if a.criado_em else "",
            }
            for a in anexos
        ],
    }


def _salvar_bytes_anexo(rel_key: str, conteudo: bytes, mime_final: str) -> None:
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        up_resp = requests.post(
            f"{sb_url}/storage/v1/object/{sb_bucket}/{rel_key}",
            headers={
                "Authorization": f"Bearer {sb_key}",
                "apikey": sb_key,
                "Content-Type": mime_final,
                "x-upsert": "true",
            },
            data=conteudo,
            timeout=25,
        )
        if up_resp.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"Falha ao gravar no Supabase Storage: {up_resp.text[:200]}")
    else:
        dest = _diretorio_anexos_base() / rel_key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(conteudo)


def _match_texto_comprovante(txt: str, digs: str, txt_norm: str, txt_toks: set[str], doc_limpo: str, nome_norm: str, toks: list[str]) -> bool:
    if doc_limpo and len(doc_limpo) >= 11 and doc_limpo in digs:
        return True
    if nome_norm and len(nome_norm) >= 8 and nome_norm in txt_norm:
        return True
    if nome_norm and len(nome_norm) >= 10:
        nome_comp = nome_norm.replace(" ", "")
        txt_comp = txt_norm.replace(" ", "")
        if len(nome_comp) >= 8 and nome_comp in txt_comp:
            return True
    # Remove sufixos societários (LTDA, SA, ME, EPP, EIRELI) que podem ser truncados nos boletos Itaú (ex: 'LT')
    toks_sig = [t for t in toks if t not in {"LTDA", "LT", "SA", "S", "A", "ME", "EPP", "EIRELI", "CIA"}]
    if len(toks_sig) >= 2 and all(t in txt_toks for t in toks_sig[:3]) and len(toks_sig[0]) >= 2:
        if len(toks_sig) <= 3 or toks_sig[-1] in txt_toks:
            return True
    # Match por primeiros 2 tokens contíguos (ex: "LUANA SILVEIRA" no PDF vs "LUANA SILVEIRA SANTOS" na folha)
    if len(toks_sig) >= 2 and len(toks_sig[0]) >= 3 and len(toks_sig[1]) >= 3:
        p2_sp = f"{toks_sig[0]} {toks_sig[1]}"
        p2_cp = f"{toks_sig[0]}{toks_sig[1]}"
        txt_comp = txt_norm.replace(" ", "")
        if p2_sp in txt_norm or p2_cp in txt_comp:
            if len(toks_sig) == 2 or toks_sig[2] in txt_toks or p2_sp != "JULIANA SOUZA":
                return True
    if len(toks) >= 2 and toks[0] in txt_toks and toks[-1] in txt_toks and len(toks[0]) >= 3 and len(toks[-1]) >= 3:
        if len(toks) == 2 or toks[1] in txt_toks:
            return True
    return False


def _extrair_datas_pagina_comprovante(txt: str) -> tuple[Optional[date], Optional[date]]:
    """Extrai (data_vencimento, data_pagamento) de páginas de comprovante Itaú."""
    def _to_d(m):
        if not m:
            return None
        try:
            d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            return date(y, mo, d)
        except Exception:
            return None

    m_venc = re.search(r"Data de vencimento:\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
    m_pgto = (
        re.search(r"Data de pagamento:\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
        or re.search(r"data da transfer[êe]ncia:\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
        or re.search(r"Opera[çc][ãa]o efetuada em\s*(\d{2})/(\d{2})/(\d{4})", txt, re.IGNORECASE)
    )
    return _to_d(m_venc), _to_d(m_pgto)


def _valor_no_texto(txt: str, valor_dec: Decimal) -> bool:
    val_f = float(valor_dec or 0)
    if val_f <= 0:
        return False
    s_dot = f"{val_f:.2f}"
    s_comma = s_dot.replace(".", ",")
    int_part, dec_part = s_dot.split(".")
    s_br = f"{int(int_part):,}".replace(",", ".") + "," + dec_part
    return s_br in txt or s_comma in txt or s_dot in txt


def _vincular_comprovantes_pdf_folha(
    db: Session,
    ctx: TenantContext,
    titulo: Titulo,
    pdf_bytes: bytes,
) -> list[dict[str, Any]]:
    """Separa páginas de um PDF multi-comprovantes e vincula automaticamente a colaboradores (FOLHA_COLAB) e títulos (Boletos/PIX/Guias)."""
    from pypdf import PdfReader, PdfWriter

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception:
        return []
    if len(reader.pages) == 0:
        return []

    pages_cache = []
    datas_pgto_pdf: set[date] = set()
    datas_venc_pdf: set[date] = set()
    for p_idx, page in enumerate(reader.pages):
        try:
            txt_layout = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            txt_layout = ""
        txt = (txt_layout + "\n" + (page.extract_text() or "")).strip()
        if not txt:
            continue
        digs = re.sub(r"\D", "", txt)
        txt_esp = re.sub(r"(\d)([A-Za-zÀ-ÿ])", r"\1 \2", txt)
        txt_esp = re.sub(r"([a-zà-ÿ])([A-ZÀ-Ÿ])", r"\1 \2", txt_esp)
        txt_norm = _norm_nome_forn(txt_esp)
        txt_toks = set(txt_norm.split())
        dv_p, dp_p = _extrair_datas_pagina_comprovante(txt)
        if dv_p:
            datas_venc_pdf.add(dv_p)
        if dp_p:
            datas_pgto_pdf.add(dp_p)
        pages_cache.append((p_idx, txt, digs, txt_norm, txt_toks, dv_p, dp_p))
    if not pages_cache:
        return []

    vinculados: list[dict[str, Any]] = []
    pages_usadas_colab: set[int] = set()

    # 1) Colaboradores em lote (FOLHA_COLAB) do próprio título e dos demais lotes da mesma data
    itens_proprios = (
        db.query(TituloItem)
        .filter(
            TituloItem.tenant_id == ctx.tenant_id,
            TituloItem.titulo_id == titulo.id,
            TituloItem.unidade == "FOLHA_COLAB",
        )
        .all()
    )
    datas_folha = {titulo.dt_vencimento} | datas_venc_pdf | datas_pgto_pdf
    itens_mesma_data = (
        db.query(TituloItem)
        .join(Titulo, TituloItem.titulo_id == Titulo.id)
        .filter(
            TituloItem.tenant_id == ctx.tenant_id,
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.dt_vencimento.in_(list(datas_folha)),
            TituloItem.titulo_id != titulo.id,
            TituloItem.unidade == "FOLHA_COLAB",
        )
        .all()
    )
    itens_colab = itens_proprios + itens_mesma_data
    if itens_colab:
        alvos_c = []
        for it in itens_colab:
            cpf_it = limpar_documento(it.codigo_produto or "")
            nome_norm = _norm_nome_forn(it.descricao or "")
            alvos_c.append((it, cpf_it if len(cpf_it) == 11 else "", nome_norm, nome_norm.split()))

        paginas_por_item: dict[str, list[int]] = {}
        for p_idx, txt, digs, txt_norm, txt_toks, _, _ in pages_cache:
            for it, cpf_it, nome_norm, toks in alvos_c:
                if _match_texto_comprovante(txt, digs, txt_norm, txt_toks, cpf_it, nome_norm, toks):
                    paginas_por_item.setdefault(it.id, []).append(p_idx)
                    pages_usadas_colab.add(p_idx)

        itens_by_id = {it.id: it for it in itens_colab}
        for it_id, page_idxs in paginas_por_item.items():
            it = itens_by_id[it_id]
            writer = PdfWriter()
            for p_idx in page_idxs:
                writer.add_page(reader.pages[p_idx])
            buf = io.BytesIO()
            writer.write(buf)
            indiv_bytes = buf.getvalue()
            if not indiv_bytes:
                continue

            indiv_uid = str(uuid.uuid4())
            safe_colab = re.sub(r"[^A-Za-z0-9._-]+", "_", (it.descricao or "COLABORADOR").strip())[:70]
            nome_indiv = f"COMPROVANTE_{safe_colab}.pdf"
            rel_key_indiv = f"{ctx.tenant_id}/{it.titulo_id}/colab/{it.id}/{indiv_uid}_{nome_indiv}"
            _salvar_bytes_anexo(rel_key_indiv, indiv_bytes, "application/pdf")

            db.add(DocumentoAnexo(
                id=indiv_uid,
                tenant_id=ctx.tenant_id,
                empresa_id=titulo.empresa_id,
                entidade_tipo="TITULO_COLAB",
                entidade_id=it.id,
                storage_key=rel_key_indiv,
                nome_original=nome_indiv,
                mime_type="application/pdf",
                tamanho_bytes=len(indiv_bytes),
                sha256=hashlib.sha256(indiv_bytes).hexdigest(),
                uploaded_by=ctx.usuario.id,
            ))
            vinculados.append({
                "item_id": it.id,
                "titulo_id": it.titulo_id,
                "nome": it.descricao,
                "anexo_id": indiv_uid,
                "paginas": len(page_idxs),
            })

    # 2) Títulos do tenant (Boletos, PIX, Recibos, Guias, Ticket, Salvadorcard, Metropasse)
    # Busca títulos pagos/pendentes em janela ampla para cobrir títulos vencidos pagos no mesmo lote
    ref_dt = max([titulo.dt_vencimento] + list(datas_venc_pdf) + list(datas_pgto_pdf))
    tits_cand = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.id != titulo.id,
            Titulo.dt_vencimento >= ref_dt - timedelta(days=120),
            Titulo.dt_vencimento <= ref_dt + timedelta(days=60),
        )
        .all()
    )
    if tits_cand:
        shas_existentes = {
            (r[0], r[1])
            for r in db.query(DocumentoAnexo.entidade_id, DocumentoAnexo.sha256)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO",
                DocumentoAnexo.entidade_id.in_([tx.id for tx in tits_cand]),
            )
            .all()
        }
        alvos_t = []
        for tx in tits_cand:
            doc_tx = limpar_documento(tx.favorecido_doc or "")
            nome_tx = _norm_nome_forn(tx.favorecido_nome or "")
            barras_tx = re.sub(r"\D", "", tx.cod_barras or "")
            alvos_t.append((tx, doc_tx, nome_tx, nome_tx.split(), barras_tx))

        paginas_por_titulo: dict[str, list[int]] = {}
        for p_idx, txt, digs, txt_norm, txt_toks, dv_p, dp_p in pages_cache:
            if p_idx in pages_usadas_colab:
                continue
            melhores_barras = []
            melhores_exatos = []
            for tx, doc_tx, nome_tx, toks_tx, barras_tx in alvos_t:
                if barras_tx and len(barras_tx) >= 20 and barras_tx[:20] in digs:
                    melhores_barras.append(tx)
                    continue
                val_ok = _valor_no_texto(txt, tx.valor_liquido) or (tx.valor_pago and _valor_no_texto(txt, tx.valor_pago))
                if not val_ok:
                    continue
                if _match_texto_comprovante(txt, digs, txt_norm, txt_toks, doc_tx, nome_tx, toks_tx):
                    score = 0
                    if dv_p and tx.dt_vencimento == dv_p:
                        score += 10
                    if dp_p and tx.dt_pagamento == dp_p:
                        score += 5
                    melhores_exatos.append((score, tx))

            escolhido = None
            if melhores_barras:
                escolhido = melhores_barras[0]
            elif melhores_exatos:
                melhores_exatos.sort(key=lambda x: -x[0])
                escolhido = melhores_exatos[0][1]
            elif dv_p:
                # Fallback para guias/tributos sem nome no comprovante: mesmo vencimento + valor exato não-inteiro único
                iguais_val = [
                    tx for tx, _, _, _, _ in alvos_t
                    if tx.dt_vencimento == dv_p and _valor_no_texto(txt, tx.valor_liquido)
                ]
                if len(iguais_val) == 1:
                    escolhido = iguais_val[0]

            if escolhido:
                paginas_por_titulo.setdefault(escolhido.id, []).append(p_idx)
            else:
                # Fallback para pagamento consolidado (soma de várias NFs/romaneios do mesmo fornecedor ou faccionista)
                mesmo_fav = [
                    tx for tx, doc_tx, nome_tx, toks_tx, _ in alvos_t
                    if _match_texto_comprovante(txt, digs, txt_norm, txt_toks, doc_tx, nome_tx, toks_tx)
                ]
                if mesmo_fav:
                    m_val = (
                        re.search(r"(?:Valor do pagamento|valor|Valor do documento)\s*(?:\(R\$\))?\s*[:\r\n\s]*(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2})", txt, re.IGNORECASE)
                    )
                    vals_pag = []
                    if m_val:
                        vals_pag.append(round(float(m_val.group(1).replace(".", "").replace(",", ".")), 2))
                    else:
                        vals_pag = [
                            round(float(v.replace(".", "").replace(",", ".")), 2)
                            for v in re.findall(r"(?<!\d)\d{1,3}(?:\.\d{3})*,\d{2}", txt)
                        ]
                        vals_pag = [v for v in vals_pag if v > 0]
                    if vals_pag:
                        mesmo_fav.sort(key=lambda tx: (0 if (dp_p and tx.dt_pagamento == dp_p) else 1, abs((tx.dt_vencimento - (dv_p or titulo.dt_vencimento)).days)))
                        cand_sub = mesmo_fav[:16]
                        achado_sub = []
                        alvos_soma = list(vals_pag)
                        # Se o comprovante foi anexado dentro de uma das NFs da soma, também testa (valor_recibo - valor_titulo_atual)
                        fav_pai_ok = _match_texto_comprovante(
                            txt, digs, txt_norm, txt_toks,
                            limpar_documento(titulo.favorecido_doc or ""),
                            _norm_nome_forn(titulo.favorecido_nome or ""),
                            _norm_nome_forn(titulo.favorecido_nome or "").split(),
                        )
                        if fav_pai_ok:
                            v_pai = round(float(titulo.valor_liquido or 0), 2)
                            for vp in vals_pag:
                                if vp > v_pai + 0.01:
                                    alvos_soma.append(round(vp - v_pai, 2))
                        for alvo_v in alvos_soma:
                            if achado_sub:
                                break
                            max_k = min(8, len(cand_sub))
                            for k in range(1 if fav_pai_ok else 2, max_k + 1):
                                for comb in combinations(cand_sub, k):
                                    soma_c = round(sum(float(x.valor_liquido or 0) for x in comb), 2)
                                    if abs(soma_c - alvo_v) <= 0.02:
                                        achado_sub = list(comb)
                                        break
                                if achado_sub:
                                    break
                        for tx in achado_sub:
                            paginas_por_titulo.setdefault(tx.id, []).append(p_idx)

        tits_by_id = {tx.id: tx for tx in tits_cand}
        for tx_id, page_idxs in paginas_por_titulo.items():
            tx = tits_by_id[tx_id]
            writer = PdfWriter()
            for p_idx in page_idxs:
                writer.add_page(reader.pages[p_idx])
            buf = io.BytesIO()
            writer.write(buf)
            indiv_bytes = buf.getvalue()
            if not indiv_bytes:
                continue
            sha_ind = hashlib.sha256(indiv_bytes).hexdigest()
            if (tx.id, sha_ind) in shas_existentes:
                continue

            indiv_uid = str(uuid.uuid4())
            safe_fav = re.sub(r"[^A-Za-z0-9._-]+", "_", (tx.favorecido_nome or "FAVORECIDO").strip())[:55]
            nome_indiv = f"COMPROVANTE_{safe_fav}.pdf"
            rel_key_indiv = f"{ctx.tenant_id}/{tx.id}/{indiv_uid}_{nome_indiv}"
            _salvar_bytes_anexo(rel_key_indiv, indiv_bytes, "application/pdf")

            db.add(DocumentoAnexo(
                id=indiv_uid,
                tenant_id=ctx.tenant_id,
                empresa_id=tx.empresa_id,
                entidade_tipo="TITULO",
                entidade_id=tx.id,
                storage_key=rel_key_indiv,
                nome_original=nome_indiv,
                mime_type="application/pdf",
                tamanho_bytes=len(indiv_bytes),
                sha256=sha_ind,
                uploaded_by=ctx.usuario.id,
            ))
            vinculados.append({
                "titulo_id": tx.id,
                "nome": tx.favorecido_nome,
                "anexo_id": indiv_uid,
                "paginas": len(page_idxs),
            })

    return vinculados


@router.post("/titulos/{id_ref}/anexos")
async def compat_upload_anexo_titulo(
    id_ref: str,
    request: Request,
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    nome_orig = (file.filename or "documento.pdf").strip()[:255]
    ext = Path(nome_orig).suffix.lower()
    if ext not in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".xml"):
        raise HTTPException(status_code=422, detail="Formato não permitido. Use PDF, JPG, PNG, WEBP ou XML.")

    conteudo = await file.read()
    if not conteudo:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")
    if len(conteudo) > 10 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="Arquivo excede o limite de 10 MB.")

    sha = hashlib.sha256(conteudo).hexdigest()
    anexo_uid = str(uuid.uuid4())
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", nome_orig)[:120]
    rel_key = f"{ctx.tenant_id}/{titulo.id}/{anexo_uid}_{safe_name}"
    mime_final = (file.content_type or "application/octet-stream").lower()[:120]

    _salvar_bytes_anexo(rel_key, conteudo, mime_final)

    anexo = DocumentoAnexo(
        id=anexo_uid,
        tenant_id=ctx.tenant_id,
        empresa_id=titulo.empresa_id,
        entidade_tipo="TITULO",
        entidade_id=titulo.id,
        storage_key=rel_key,
        nome_original=nome_orig,
        mime_type=mime_final,
        tamanho_bytes=len(conteudo),
        sha256=sha,
        uploaded_by=ctx.usuario.id,
    )
    db.add(anexo)

    vinculados = _vincular_comprovantes_pdf_folha(db, ctx, titulo, conteudo) if ext == ".pdf" else []

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "UPLOAD_ANEXO_TITULO",
        "documentos_anexos",
        anexo.id,
        dados_depois={
            "titulo_id": titulo.id,
            "nome_original": nome_orig,
            "tamanho_bytes": len(conteudo),
            "comprovantes_vinculados": len(vinculados),
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "comprovantes_vinculados": len(vinculados),
        "colaboradores_vinculados": vinculados,
        "anexo": {
            "id": anexo.id,
            "nome_original": anexo.nome_original,
            "mime_type": anexo.mime_type,
            "tamanho_bytes": anexo.tamanho_bytes,
            "criado_em": anexo.criado_em.isoformat() if anexo.criado_em else "",
        },
    }


def _baixar_bytes_anexo(anexo: DocumentoAnexo) -> Optional[bytes]:
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        dl_resp = requests.get(
            f"{sb_url}/storage/v1/object/{sb_bucket}/{anexo.storage_key}",
            headers={"Authorization": f"Bearer {sb_key}", "apikey": sb_key},
            timeout=25,
        )
        if dl_resp.status_code >= 400:
            return None
        return dl_resp.content
    arq = _diretorio_anexos_base() / anexo.storage_key
    if not arq.exists():
        return None
    return arq.read_bytes()


@router.post("/titulos/{id_ref}/anexos/revincular")
def compat_revincular_anexos_titulo(
    id_ref: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    """Reprocessa os PDFs já anexados no Dossiê do título para vincular comprovantes individuais aos colaboradores/títulos."""
    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    anexos_pdf = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id == titulo.id,
        )
        .order_by(DocumentoAnexo.criado_em.desc())
        .all()
    )
    vinculados_total = []
    for ax in anexos_pdf:
        if not (ax.nome_original or "").lower().endswith(".pdf"):
            continue
        raw_bytes = _baixar_bytes_anexo(ax)
        if not raw_bytes:
            continue
        vinculados_total.extend(_vincular_comprovantes_pdf_folha(db, ctx, titulo, raw_bytes))
    db.commit()
    return {
        "success": True,
        "comprovantes_vinculados": len(vinculados_total),
        "colaboradores_vinculados": vinculados_total,
    }


@router.post("/titulos/{id_ref}/anexos/baixar-titulos-pdf")
def compat_baixar_titulos_pdf_anexos(
    id_ref: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Dá baixa automática nos títulos pendentes encontrados nos PDFs de comprovante anexados ao Dossiê."""
    from pypdf import PdfReader

    _, raw_id = _strip_ref_id(id_ref)
    titulo = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id == raw_id).first()
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    anexos_pdf = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id == titulo.id,
        )
        .order_by(DocumentoAnexo.criado_em.desc())
        .all()
    )
    dt_pgto_map: dict[str, date] = {}
    tits_alvo_ids: set[str] = {titulo.id}

    for ax in anexos_pdf:
        if not (ax.nome_original or "").lower().endswith(".pdf"):
            continue
        raw_bytes = _baixar_bytes_anexo(ax)
        if not raw_bytes:
            continue
        vinc = _vincular_comprovantes_pdf_folha(db, ctx, titulo, raw_bytes)
        for v in vinc:
            if v.get("titulo_id"):
                tits_alvo_ids.add(v["titulo_id"])
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            for page in reader.pages:
                _, dp_p = _extrair_datas_pagina_comprovante(page.extract_text() or "")
                if dp_p:
                    dt_pgto_map.setdefault(titulo.id, dp_p)
                    for v in vinc:
                        if v.get("titulo_id"):
                            dt_pgto_map.setdefault(v["titulo_id"], dp_p)
        except Exception:
            pass

    tits_db = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(list(tits_alvo_ids)))
        .all()
    )
    baixados = []
    hoje = date.today()
    for tx in tits_db:
        if tx.conciliado and tx.status in ("PAGO", "CONCILIADO"):
            continue
        dt_bx = dt_pgto_map.get(tx.id) or hoje
        tx.conciliado = True
        tx.status = "PAGO"
        tx.dt_pagamento = dt_bx
        tx.valor_pago = tx.valor_liquido
        baixados.append({
            "id": tx.id,
            "numero_doc": tx.numero_documento,
            "favorecido": tx.favorecido_nome,
            "valor": float(to_dec(tx.valor_liquido)),
            "dt_pagamento": dt_bx.isoformat(),
        })

    if baixados:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "BAIXA_AUTOMATICA_COMPROVANTE_PDF",
            "titulos",
            titulo.id,
            dados_depois={"qtd_baixados": len(baixados), "titulos": [b["numero_doc"] for b in baixados]},
            ip=extrair_ip(request),
        )
    db.commit()
    return {"success": True, "qtd_baixados": len(baixados), "baixados": baixados}


class FechamentoZipRequest(BaseModel):
    data_ini: Optional[str] = None
    data_fim: Optional[str] = None
    filial: Optional[str] = None


@router.post("/relatorios/exportar-fechamento-zip")
def compat_exportar_fechamento_zip(
    req: FechamentoZipRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Exporta pacote .ZIP de fechamento contábil/auditoria com resumo CSV + anexos dos títulos e comprovantes por colaborador."""
    import csv
    import zipfile

    q = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id)
    if req.data_ini:
        q = q.filter(Titulo.dt_vencimento >= _parse_date(req.data_ini, date.today()))
    if req.data_fim:
        q = q.filter(Titulo.dt_vencimento <= _parse_date(req.data_fim, date.today()))
    tits = q.order_by(Titulo.dt_vencimento.asc()).all()
    if not tits:
        raise HTTPException(status_code=404, detail="Nenhum título encontrado no período selecionado.")

    tit_ids = [t.id for t in tits]
    tits_map = {t.id: t for t in tits}
    itens_colab = (
        db.query(TituloItem)
        .filter(
            TituloItem.tenant_id == ctx.tenant_id,
            TituloItem.titulo_id.in_(tit_ids),
            TituloItem.unidade == "FOLHA_COLAB",
        )
        .all()
    )
    colab_by_id = {it.id: it for it in itens_colab}

    anexos_tit = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO",
            DocumentoAnexo.entidade_id.in_(tit_ids),
        )
        .all()
    )
    anexos_col = (
        db.query(DocumentoAnexo)
        .filter(
            DocumentoAnexo.tenant_id == ctx.tenant_id,
            DocumentoAnexo.entidade_tipo == "TITULO_COLAB",
            DocumentoAnexo.entidade_id.in_(list(colab_by_id.keys())),
        )
        .all()
        if colab_by_id
        else []
    )
    cnt_anexos_tit: dict[str, int] = {}
    for ax in anexos_tit:
        cnt_anexos_tit[ax.entidade_id] = cnt_anexos_tit.get(ax.entidade_id, 0) + 1

    buf_zip = io.BytesIO()
    with zipfile.ZipFile(buf_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        csv_io = io.StringIO()
        w = csv.writer(csv_io, delimiter=";")
        w.writerow(["Vencimento", "Data_Pagamento", "Documento", "Favorecido", "CPF_CNPJ", "Valor_Liquido", "Situacao", "Qtd_Anexos"])
        for t in tits:
            w.writerow([
                t.dt_vencimento.isoformat() if t.dt_vencimento else "",
                t.dt_pagamento.isoformat() if t.dt_pagamento else "",
                t.numero_documento or "",
                t.favorecido_nome or "",
                t.favorecido_doc or "",
                f"{float(to_dec(t.valor_liquido)):.2f}".replace(".", ","),
                "PAGO" if t.conciliado else "ABERTO",
                cnt_anexos_tit.get(t.id, 0),
            ])
        zf.writestr("00_RESUMO_FECHAMENTO.csv", ("\ufeff" + csv_io.getvalue()).encode("utf-8"))

        vistos_paths: set[str] = set()
        def _nome_seguro(s: str, lim: int = 50) -> str:
            return re.sub(r"[^A-Za-z0-9._-]+", "_", str(s or "").strip())[:lim] or "ITEM"

        for ax in anexos_tit:
            raw_b = _baixar_bytes_anexo(ax)
            if not raw_b:
                continue
            tx = tits_map.get(ax.entidade_id)
            pasta = f"Titulos/{_nome_seguro((tx.favorecido_nome if tx else '') or 'GERAL', 40)}_{_nome_seguro((tx.numero_documento if tx else '') or ax.entidade_id[:8], 25)}"
            arq_path = f"{pasta}/{_nome_seguro(ax.nome_original, 80)}"
            if arq_path in vistos_paths:
                arq_path = f"{pasta}/{ax.id[:6]}_{_nome_seguro(ax.nome_original, 70)}"
            vistos_paths.add(arq_path)
            zf.writestr(arq_path, raw_b)

        for ax in anexos_col:
            it = colab_by_id.get(ax.entidade_id)
            if not it:
                continue
            fil = (it.ncm or "Geral").strip()
            if req.filial and req.filial != "TODAS" and fil != req.filial:
                continue
            raw_b = _baixar_bytes_anexo(ax)
            if not raw_b:
                continue
            pasta = f"Colaboradores/{_nome_seguro(fil, 30)}/{_nome_seguro(it.descricao, 45)}"
            arq_path = f"{pasta}/{_nome_seguro(ax.nome_original, 80)}"
            if arq_path in vistos_paths:
                arq_path = f"{pasta}/{ax.id[:6]}_{_nome_seguro(ax.nome_original, 70)}"
            vistos_paths.add(arq_path)
            zf.writestr(arq_path, raw_b)

    buf_zip.seek(0)
    slug_ini = (req.data_ini or date.today().isoformat()).replace("-", "")
    slug_fim = (req.data_fim or date.today().isoformat()).replace("-", "")
    nome_zip = f"Fechamento_{slug_ini}_{slug_fim}.zip"
    return Response(
        content=buf_zip.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_zip}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.get("/anexos/{anexo_id}/download")
def compat_download_anexo(
    anexo_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    anexo = (
        db.query(DocumentoAnexo)
        .filter(DocumentoAnexo.id == anexo_id, DocumentoAnexo.tenant_id == ctx.tenant_id)
        .first()
    )
    if not anexo:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        dl_resp = requests.get(
            f"{sb_url}/storage/v1/object/{sb_bucket}/{anexo.storage_key}",
            headers={"Authorization": f"Bearer {sb_key}", "apikey": sb_key},
            timeout=25,
        )
        if dl_resp.status_code >= 400:
            raise HTTPException(status_code=404, detail="Arquivo não encontrado no Supabase Storage.")
        safe_dl = re.sub(r'["\\\r\n]+', "_", anexo.nome_original or "documento")
        return Response(
            content=dl_resp.content,
            media_type=anexo.mime_type or "application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{safe_dl}"'},
        )
    caminho = _diretorio_anexos_base() / anexo.storage_key
    if not caminho.exists():
        raise HTTPException(status_code=404, detail="Arquivo físico não encontrado no servidor.")
    return FileResponse(caminho, media_type=anexo.mime_type, filename=anexo.nome_original)


@router.delete("/anexos/{anexo_id}")
def compat_excluir_anexo(
    anexo_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    anexo = (
        db.query(DocumentoAnexo)
        .filter(DocumentoAnexo.id == anexo_id, DocumentoAnexo.tenant_id == ctx.tenant_id)
        .first()
    )
    if not anexo:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")
    sb_url, sb_key, sb_bucket = _supabase_storage_cfg()
    if sb_url and sb_key:
        try:
            requests.delete(
                f"{sb_url}/storage/v1/object/{sb_bucket}/{anexo.storage_key}",
                headers={"Authorization": f"Bearer {sb_key}", "apikey": sb_key},
                timeout=15,
            )
        except Exception:
            pass
    else:
        caminho = _diretorio_anexos_base() / anexo.storage_key
        try:
            if caminho.exists():
                os.remove(caminho)
        except OSError:
            pass
    db.delete(anexo)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_ANEXO_TITULO",
        "documentos_anexos",
        anexo_id,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True}

