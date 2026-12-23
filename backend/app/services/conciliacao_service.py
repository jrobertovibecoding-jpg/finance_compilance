"""Serviço de domínio: Conciliação Bancária e Extrato OFX (Onda 3)."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import io
from itertools import combinations
import re
from typing import Any, List, Optional, Union
import unicodedata

import ofxparse
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ..db.models import (
    ConciliacaoItem,
    ContaBancaria,
    ExtratoBancario,
    ExtratoTransacao,
    Fornecedor,
    Titulo,
)
from ..db.session import get_db
from ..api.v2.deps import extrair_ip, registrar_audit_v2, to_dec
from .compat_common import (
    MAX_OFX_BYTES,
    _obter_ou_criar_conta_ofx,
    _parse_date,
    _ratear_cents_titulos,
    _strip_ref_id,
)

router = APIRouter(tags=["JR FinCloud v2 - Conciliação & OFX"])

class ConciliacaoGrupoCompatRequest(BaseModel):
    titulo_ids: List[Union[str, int]] = Field(..., description="IDs dos títulos no banco a vincular")
    extrato_tx_id: Optional[str] = None
    extrato_fitid: Optional[str] = ""
    extrato_valor: float = Field(..., description="Valor do débito no extrato bancário")
    extrato_data: Optional[str] = ""
    extrato_memo: Optional[str] = ""
    tipo_diferenca: Optional[str] = Field(None, description="JUROS, MULTA, DESCONTO, ARREDONDAMENTO")
    operador: Optional[str] = "Sistema"


@router.post("/conciliar-grupo")
def compat_conciliar_grupo(
    req: ConciliacaoGrupoCompatRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not req.titulo_ids:
        raise HTTPException(status_code=400, detail="Selecione ao menos um título para conciliar.")

    ids_limpos = list(dict.fromkeys(_strip_ref_id(str(x))[1] for x in req.titulo_ids))
    titulos = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(ids_limpos))
        .all()
    )
    if len(titulos) != len(ids_limpos):
        raise HTTPException(status_code=404, detail="Um ou mais títulos não foram encontrados neste workspace.")

    extrato_val = to_dec(req.extrato_valor)
    soma = sum((to_dec(t.valor_liquido) for t in titulos), Decimal("0.00"))
    dif = float(extrato_val - soma)
    dt_pgto = _parse_date(req.extrato_data, date.today()) or date.today()
    rateados = _ratear_cents_titulos(titulos, extrato_val)

    tx_id_req = (req.extrato_tx_id or "").strip()[:36]
    fitid = (req.extrato_fitid or "").strip()[:120]
    memo_norm_req = _normalizar_memo_ofx(req.extrato_memo)
    tx_db = None

    if tx_id_req:
        tx_db = (
            db.query(ExtratoTransacao)
            .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.id == tx_id_req)
            .first()
        )
    if not tx_db and fitid:
        tx_db = (
            db.query(ExtratoTransacao)
            .filter(
                ExtratoTransacao.tenant_id == ctx.tenant_id,
                or_(ExtratoTransacao.fitid == fitid, ExtratoTransacao.id == fitid),
            )
            .first()
        )
    if not tx_db:
        cands_tx = (
            db.query(ExtratoTransacao)
            .filter(
                ExtratoTransacao.tenant_id == ctx.tenant_id,
                ExtratoTransacao.data_movimento == dt_pgto,
                ExtratoTransacao.valor == extrato_val,
            )
            .all()
        )
        exatos_memo = [
            c for c in cands_tx
            if memo_norm_req and _normalizar_memo_ofx(c.memo) == memo_norm_req
        ]
        if exatos_memo:
            exatos_memo.sort(key=lambda c: (bool(c.conciliado), c.id))
            tx_db = exatos_memo[0]
        else:
            abertos = [c for c in cands_tx if not c.conciliado]
            if len(abertos) == 1:
                tx_db = abertos[0]

    if not tx_db and (fitid or req.extrato_memo):
        fitid_final = fitid or _gerar_fitid_deterministico(dt_pgto, extrato_val, req.extrato_memo, 1)
        conta = _obter_ou_criar_conta_ofx(db, ctx.tenant_id)
        extrato = ExtratoBancario(
            tenant_id=ctx.tenant_id,
            conta_bancaria_id=conta.id,
            origem="OFX_MANUAL",
            arquivo_nome="conciliacao-grupo",
        )
        db.add(extrato)
        db.flush()
        tx_db = ExtratoTransacao(
            tenant_id=ctx.tenant_id,
            extrato_id=extrato.id,
            conta_bancaria_id=conta.id,
            fitid=fitid_final,
            data_movimento=dt_pgto,
            tipo="DEBIT",
            valor=extrato_val,
            memo=(req.extrato_memo or "")[:255],
            conciliado=True,
        )
        db.add(tx_db)
        db.flush()
    elif tx_db:
        tx_db.conciliado = True

    itens_resp = []
    for item in rateados:
        t = item["titulo"]
        t.status = "PAGO"
        t.conciliado = True
        t.dt_pagamento = dt_pgto
        t.valor_pago = item["valor_pago"]
        t.juros_multa = item["juros_multa"]
        t.desconto = item["desconto"]
        if tx_db:
            ja_link = (
                db.query(ConciliacaoItem)
                .filter(
                    ConciliacaoItem.tenant_id == ctx.tenant_id,
                    ConciliacaoItem.extrato_transacao_id == tx_db.id,
                    ConciliacaoItem.titulo_id == t.id,
                )
                .first()
            )
            if not ja_link:
                db.add(
                    ConciliacaoItem(
                        tenant_id=ctx.tenant_id,
                        extrato_transacao_id=tx_db.id,
                        titulo_id=t.id,
                        valor_alocado=item["valor_pago"],
                        juros_alocado=item["juros_multa"],
                        desconto_alocado=item["desconto"],
                        metodo="MANUAL_N1",
                    )
                )
        itens_resp.append({
            "id": t.id,
            "fornecedor": t.favorecido_nome,
            "numero_nf": t.numero_documento,
            "valor_pago_rateado": float(item["valor_pago"]),
        })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CONCILIAR_GRUPO_ERP",
        "titulos",
        ids_limpos[0] if ids_limpos else "LOTE",
        dados_depois={
            "qtd_titulos": len(titulos),
            "valor_extrato": str(extrato_val),
            "titulo_ids": ids_limpos,
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "qtd_titulos": len(titulos),
        "soma_titulos": float(soma),
        "valor_extrato": float(extrato_val),
        "diferenca": dif,
        "titulos": itens_resp,
    }


def _normalizar_memo_ofx(memo: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(memo or "").strip().upper())


def _assinatura_tx_ofx(data_mov: Optional[date], valor: Decimal, memo: Optional[str]) -> tuple[str, str, str]:
    dt_str = data_mov.isoformat() if data_mov else ""
    return (dt_str, f"{to_dec(valor):.2f}", _normalizar_memo_ofx(memo))


def _gerar_fitid_deterministico(data_mov: date, valor: Decimal, memo: Optional[str], occ: int) -> str:
    base = f"{data_mov.isoformat()}|{to_dec(valor):.2f}|{_normalizar_memo_ofx(memo)}|{occ}"
    return f"OFX_{hashlib.sha1(base.encode('utf-8')).hexdigest()[:24]}"


def _parse_debitos_ofx(conteudo: bytes) -> list[dict]:
    debitos = []
    try:
        ofx = ofxparse.OfxParser.parse(io.BytesIO(conteudo))
        for account in ofx.accounts:
            for tx in account.statement.transactions:
                if tx.amount < 0:
                    debitos.append({
                        "data": tx.date.date() if isinstance(tx.date, datetime) else tx.date,
                        "valor": to_dec(abs(tx.amount)),
                        "descricao": (tx.memo or tx.payee or "Débito em Extrato")[:255],
                        "fitid": str(tx.id or "").strip()[:120],
                    })
        return debitos
    except Exception:
        pass

    # Fallback resiliente para arquivos OFX de bancos brasileiros sem <FITID> ou com SGML irregular
    texto = conteudo.decode("latin-1", errors="ignore")
    blocos = re.split(r"<STMTTRN>", texto, flags=re.IGNORECASE)[1:]
    for b in blocos:
        corpo = re.split(r"</STMTTRN>", b, maxsplit=1, flags=re.IGNORECASE)[0]
        m_amt = re.search(r"<TRNAMT>([^<\r\n]+)", corpo, re.IGNORECASE)
        if not m_amt:
            continue
        try:
            amt_val = Decimal(m_amt.group(1).strip().replace(",", "."))
        except Exception:
            continue
        m_tp = re.search(r"<TRNTYPE>([^<\r\n]+)", corpo, re.IGNORECASE)
        eh_debito = amt_val < 0 or (m_tp and m_tp.group(1).strip().upper() == "DEBIT")
        if not eh_debito or amt_val == 0:
            continue
        m_dt = re.search(r"<DTPOSTED>(\d{4})(\d{2})(\d{2})", corpo, re.IGNORECASE)
        if m_dt:
            try:
                dt_mov = date(int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3)))
            except ValueError:
                dt_mov = date.today()
        else:
            dt_mov = date.today()
        m_fit = re.search(r"<FITID>([^<\r\n]+)", corpo, re.IGNORECASE)
        m_memo = re.search(r"<MEMO>([^<\r\n]+)", corpo, re.IGNORECASE) or re.search(r"<NAME>([^<\r\n]+)", corpo, re.IGNORECASE)
        debitos.append({
            "data": dt_mov,
            "valor": to_dec(abs(amt_val)),
            "descricao": (m_memo.group(1).strip() if m_memo else "Débito em Extrato")[:255],
            "fitid": (m_fit.group(1).strip()[:120] if m_fit else ""),
        })
    return debitos


def _parse_creditos_ofx(conteudo: bytes) -> list[dict]:
    creditos = []
    try:
        ofx = ofxparse.OfxParser.parse(io.BytesIO(conteudo))
        for account in ofx.accounts:
            for tx in account.statement.transactions:
                if tx.amount > 0:
                    creditos.append({
                        "data": tx.date.date() if isinstance(tx.date, datetime) else tx.date,
                        "valor": to_dec(abs(tx.amount)),
                        "descricao": (tx.memo or tx.payee or "Crédito em Extrato")[:255],
                        "fitid": str(tx.id or "").strip()[:120],
                    })
        return creditos
    except Exception:
        pass

    texto = conteudo.decode("latin-1", errors="ignore")
    blocos = re.split(r"<STMTTRN>", texto, flags=re.IGNORECASE)[1:]
    for b in blocos:
        corpo = re.split(r"</STMTTRN>", b, maxsplit=1, flags=re.IGNORECASE)[0]
        m_amt = re.search(r"<TRNAMT>([^<\r\n]+)", corpo, re.IGNORECASE)
        if not m_amt:
            continue
        try:
            amt_val = Decimal(m_amt.group(1).strip().replace(",", "."))
        except Exception:
            continue
        m_tp = re.search(r"<TRNTYPE>([^<\r\n]+)", corpo, re.IGNORECASE)
        eh_credito = amt_val > 0 or (m_tp and m_tp.group(1).strip().upper() == "CREDIT")
        if not eh_credito or amt_val <= 0:
            continue
        m_dt = re.search(r"<DTPOSTED>(\d{4})(\d{2})(\d{2})", corpo, re.IGNORECASE)
        if m_dt:
            try:
                dt_mov = date(int(m_dt.group(1)), int(m_dt.group(2)), int(m_dt.group(3)))
            except ValueError:
                dt_mov = date.today()
        else:
            dt_mov = date.today()
        m_fit = re.search(r"<FITID>([^<\r\n]+)", corpo, re.IGNORECASE)
        m_memo = re.search(r"<MEMO>([^<\r\n]+)", corpo, re.IGNORECASE) or re.search(r"<NAME>([^<\r\n]+)", corpo, re.IGNORECASE)
        creditos.append({
            "data": dt_mov,
            "valor": to_dec(abs(amt_val)),
            "descricao": (m_memo.group(1).strip() if m_memo else "Crédito em Extrato")[:255],
            "fitid": (m_fit.group(1).strip()[:120] if m_fit else ""),
        })
    return creditos


@router.post("/conciliar-ofx")
async def compat_conciliar_ofx(
    request: Request,
    arquivo: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    conteudo = await arquivo.read()
    if len(conteudo) > MAX_OFX_BYTES:
        raise HTTPException(status_code=413, detail="Arquivo OFX excede o limite máximo de 10 MB.")

    debitos = await run_in_threadpool(_parse_debitos_ofx, conteudo)
    creditos = await run_in_threadpool(_parse_creditos_ofx, conteudo)
    conta = _obter_ou_criar_conta_ofx(db, ctx.tenant_id)

    datas_ofx = [d["data"] for d in (debitos + creditos) if d.get("data")]
    extrato = ExtratoBancario(
        tenant_id=ctx.tenant_id,
        conta_bancaria_id=conta.id,
        origem="OFX",
        arquivo_nome=(arquivo.filename or "extrato.ofx")[:200],
        periodo_inicio=min(datas_ofx) if datas_ofx else None,
        periodo_fim=max(datas_ofx) if datas_ofx else None,
    )
    db.add(extrato)
    db.flush()

    existentes_rows = (
        db.query(ExtratoTransacao.fitid, ExtratoTransacao.data_movimento, ExtratoTransacao.valor, ExtratoTransacao.memo)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.conta_bancaria_id == conta.id)
        .all()
    )
    fitids_existentes: set[str] = {r[0] for r in existentes_rows if r[0]}
    contagem_sig_db: dict[tuple[str, str, str], int] = {}
    for _, dt_r, val_r, memo_r in existentes_rows:
        sig_r = _assinatura_tx_ofx(dt_r, val_r, memo_r)
        contagem_sig_db[sig_r] = contagem_sig_db.get(sig_r, 0) + 1

    pendentes = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            Titulo.status.in_(["PENDENTE", "APROVADO"]),
        )
        .all()
    )

    usados: set[str] = set()
    baixados = []
    baixados_soma = []
    baixados_juros = []
    ja_conciliados = []
    nao_localizados = []
    contagem_sig_ofx: dict[tuple[str, str, str], int] = {}
    novas_transacoes = 0

    for idx, deb in enumerate(debitos):
        val_dec = deb["valor"]
        dt_deb = deb["data"] or date.today()
        sig = _assinatura_tx_ofx(dt_deb, val_dec, deb["descricao"])
        occ = contagem_sig_ofx.get(sig, 0) + 1
        contagem_sig_ofx[sig] = occ

        fitid = deb["fitid"] or _gerar_fitid_deterministico(dt_deb, val_dec, deb["descricao"], occ)
        if fitid in fitids_existentes or occ <= contagem_sig_db.get(sig, 0):
            ja_conciliados.append({"data": dt_deb.isoformat(), "valor": float(val_dec), "fitid": fitid})
            continue
        fitids_existentes.add(fitid)
        contagem_sig_db[sig] = max(contagem_sig_db.get(sig, 0), occ)
        novas_transacoes += 1

        tx_row = ExtratoTransacao(
            tenant_id=ctx.tenant_id,
            extrato_id=extrato.id,
            conta_bancaria_id=conta.id,
            fitid=fitid,
            data_movimento=dt_deb,
            tipo="DEBIT",
            valor=val_dec,
            memo=deb["descricao"],
            conciliado=False,
        )
        db.add(tx_row)
        db.flush()

        # 1) Exato
        cands = [
            p
            for p in pendentes
            if p.id not in usados and abs(to_dec(p.valor_liquido) - val_dec) <= Decimal("0.05")
        ]
        if cands:
            cands.sort(key=lambda t: abs((dt_deb - t.dt_vencimento).days))
            alvo = cands[0]
            alvo.status = "PAGO"
            alvo.conciliado = True
            alvo.dt_pagamento = dt_deb
            alvo.valor_pago = val_dec
            tx_row.conciliado = True
            db.add(
                ConciliacaoItem(
                    tenant_id=ctx.tenant_id,
                    extrato_transacao_id=tx_row.id,
                    titulo_id=alvo.id,
                    valor_alocado=val_dec,
                    metodo="AUTO_OFX_EXATO",
                )
            )
            usados.add(alvo.id)
            baixados.append({"id": alvo.id, "fornecedor": alvo.favorecido_nome, "valor": float(val_dec)})
            continue

        # 2) N:1 até 3 títulos
        disps = [
            p for p in pendentes if p.id not in usados and Decimal("0.00") < to_dec(p.valor_liquido) <= val_dec + Decimal("0.10")
        ]
        disps.sort(key=lambda t: abs((dt_deb - t.dt_vencimento).days))
        disps = disps[:30]
        achou_combo = False
        for n in (2, 3):
            if achou_combo or len(disps) < n:
                break
            for combo in combinations(disps, n):
                soma_c = sum((to_dec(c.valor_liquido) for c in combo), Decimal("0.00"))
                if abs(soma_c - val_dec) <= Decimal("0.10"):
                    combo_list = list(combo)
                    for item in _ratear_cents_titulos(combo_list, val_dec):
                        tit = item["titulo"]
                        tit.status = "PAGO"
                        tit.conciliado = True
                        tit.dt_pagamento = dt_deb
                        tit.valor_pago = item["valor_pago"]
                        tit.juros_multa = item["juros_multa"]
                        tit.desconto = item["desconto"]
                        usados.add(tit.id)
                        db.add(
                            ConciliacaoItem(
                                tenant_id=ctx.tenant_id,
                                extrato_transacao_id=tx_row.id,
                                titulo_id=tit.id,
                                valor_alocado=item["valor_pago"],
                                juros_alocado=item["juros_multa"],
                                desconto_alocado=item["desconto"],
                                metodo="AUTO_OFX_N1",
                            )
                        )
                    tx_row.conciliado = True
                    baixados_soma.append({"titulo_ids": [c.id for c in combo_list], "valor": float(val_dec)})
                    achou_combo = True
                    break
        if achou_combo:
            continue

        # 3) Tolerância 5% + proximidade temporal/fornecedor
        memo_up = (deb["descricao"] or "").upper()
        matched_juros = False
        for p in pendentes:
            if p.id in usados:
                continue
            v_ref = to_dec(p.valor_liquido)
            if v_ref <= Decimal("0.00"):
                continue
            diff = val_dec - v_ref
            pct = (abs(diff) / v_ref) * Decimal("100")
            if abs(diff) > Decimal("0.05") and pct <= Decimal("5.00"):
                perto_data = abs((dt_deb - p.dt_vencimento).days) <= 45
                tokens = [tok for tok in re.split(r"\W+", (p.favorecido_nome or "").upper()) if len(tok) >= 4]
                if not (perto_data or any(tok in memo_up for tok in tokens)):
                    continue
                p.status = "PAGO"
                p.conciliado = True
                p.dt_pagamento = dt_deb
                p.valor_pago = val_dec
                p.juros_multa = diff if diff > 0 else Decimal("0.00")
                p.desconto = abs(diff) if diff < 0 else Decimal("0.00")
                tx_row.conciliado = True
                db.add(
                    ConciliacaoItem(
                        tenant_id=ctx.tenant_id,
                        extrato_transacao_id=tx_row.id,
                        titulo_id=p.id,
                        valor_alocado=val_dec,
                        juros_alocado=p.juros_multa,
                        desconto_alocado=p.desconto,
                        metodo="AUTO_OFX_JUROS",
                    )
                )
                usados.add(p.id)
                baixados_juros.append({"id": p.id, "fornecedor": p.favorecido_nome, "valor": float(val_dec)})
                matched_juros = True
                break
        if not matched_juros:
            nao_localizados.append({"data": dt_deb.isoformat(), "valor": float(val_dec), "fitid": fitid})

    # Também grava todos os CRÉDITOS (entradas: TED 197 Pagar.me, GETNET, REDE, PIX) para conciliação de recebíveis
    novos_creditos = 0
    for cred in creditos:
        val_dec = cred["valor"]
        dt_cred = cred["data"] or date.today()
        sig_c = _assinatura_tx_ofx(dt_cred, val_dec, f"CREDIT|{cred['descricao']}")
        occ_c = contagem_sig_ofx.get(sig_c, 0) + 1
        contagem_sig_ofx[sig_c] = occ_c
        fitid_c = cred["fitid"] or _gerar_fitid_deterministico(dt_cred, val_dec, f"CREDIT|{cred['descricao']}", occ_c)
        if fitid_c in fitids_existentes:
            continue
        fitids_existentes.add(fitid_c)
        novas_transacoes += 1
        novos_creditos += 1
        db.add(
            ExtratoTransacao(
                tenant_id=ctx.tenant_id,
                extrato_id=extrato.id,
                conta_bancaria_id=conta.id,
                fitid=fitid_c,
                data_movimento=dt_cred,
                tipo="CREDIT",
                valor=val_dec,
                memo=cred["descricao"],
                conciliado=False,
            )
        )

    if novas_transacoes == 0:
        db.delete(extrato)
    else:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "CONCILIAR_OFX_ERP",
            "extratos_bancarios",
            extrato.id,
            dados_depois={
                "novas_transacoes": novas_transacoes,
                "novos_creditos": novos_creditos,
                "duplicadas_ignoradas": len(ja_conciliados),
                "conciliados": len(baixados) + len(baixados_soma) + len(baixados_juros),
            },
            ip=extrair_ip(request),
        )
    db.commit()
    return {
        "success": True,
        "total_debitos_ofx": len(debitos),
        "total_creditos_ofx": len(creditos),
        "novos_creditos": novos_creditos,
        "novas_transacoes": novas_transacoes,
        "duplicadas_ignoradas": len(ja_conciliados),
        "total_conciliados": len(baixados) + len(baixados_soma) + len(baixados_juros),
        "total_conciliados_exato": len(baixados),
        "total_conciliados_soma": len(baixados_soma),
        "total_conciliados_juros": len(baixados_juros),
        "total_ja_conciliados": len(ja_conciliados),
        "titulos_baixados": baixados,
        "titulos_baixados_soma": baixados_soma,
        "titulos_baixados_juros": baixados_juros,
        "ja_conciliados": ja_conciliados,
        "nao_localizados": nao_localizados,
    }


@router.get("/extrato-transacoes")
def compat_listar_extrato_transacoes(
    data_ini: Optional[str] = Query(None),
    data_fim: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    busca: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    q = db.query(ExtratoTransacao).filter(ExtratoTransacao.tenant_id == ctx.tenant_id)

    d_ini = _parse_date(data_ini) if data_ini else None
    d_fim = _parse_date(data_fim) if data_fim else None
    if d_ini:
        q = q.filter(ExtratoTransacao.data_movimento >= d_ini)
    if d_fim:
        q = q.filter(ExtratoTransacao.data_movimento <= d_fim)

    st_up = (status or "").strip().upper()
    if st_up == "PENDENTE":
        q = q.filter(ExtratoTransacao.conciliado.is_(False))
    elif st_up == "CONCILIADO":
        q = q.filter(ExtratoTransacao.conciliado.is_(True))

    rows = (
        q.order_by(ExtratoTransacao.data_movimento.desc(), ExtratoTransacao.id.desc())
        .limit(1000)
        .all()
    )
    tx_ids = [r.id for r in rows]
    vinculos_por_tx: dict[str, list[str]] = {tid: [] for tid in tx_ids}
    titulo_ids_unicos: set[str] = set()
    if tx_ids:
        for ci in (
            db.query(ConciliacaoItem)
            .filter(
                ConciliacaoItem.tenant_id == ctx.tenant_id,
                ConciliacaoItem.extrato_transacao_id.in_(tx_ids),
            )
            .all()
        ):
            vinculos_por_tx.setdefault(ci.extrato_transacao_id, []).append(ci.titulo_id)
            titulo_ids_unicos.add(ci.titulo_id)

    doc_por_titulo_id: dict[str, str] = {}
    if titulo_ids_unicos:
        for t_id, n_tx, n_doc in (
            db.query(Titulo.id, Titulo.numero_tx, Titulo.numero_documento)
            .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(list(titulo_ids_unicos)))
            .all()
        ):
            doc_por_titulo_id[t_id] = str(n_tx or n_doc or "")

    q_busca = (busca or "").strip().lower()
    itens = []
    for tx in rows:
        memo = tx.memo or ""
        is_tarifa = bool(
            re.search(r"\b(tar|tarifa|tarifas|iof|cesta|pacote)\b", memo, re.IGNORECASE)
            and not re.search(r"boleto\s+pago|pix\s+enviado", memo, re.IGNORECASE)
        )
        if st_up == "TARIFA" and (tx.conciliado or not is_tarifa):
            continue
        gids = vinculos_por_tx.get(tx.id, [])
        primeiro_tid = gids[0] if gids else None
        titulo_num_id = doc_por_titulo_id.get(primeiro_tid, "") if primeiro_tid else None
        val_num = float(tx.valor or 0)

        if q_busca:
            val_fmt_pt = f"{val_num:.2f}".replace(".", ",")
            val_fmt_en = f"{val_num:.2f}"
            alvo_busca = f"{memo} {tx.fitid or ''} {titulo_num_id or ''} {val_fmt_pt} {val_fmt_en}".lower()
            if q_busca not in alvo_busca:
                continue

        itens.append({
            "id": tx.id,
            "fitid": tx.fitid,
            "data": tx.data_movimento.isoformat() if tx.data_movimento else "",
            "memo": memo,
            "valor": val_num,
            "conciliado": bool(tx.conciliado),
            "titulo_id": primeiro_tid,
            "titulo_numero_id": titulo_num_id,
            "grupo_ids": gids,
            "tipo": "TARIFA" if is_tarifa else "DEBITO",
        })
    return {"itens": itens}


@router.delete("/extrato-transacoes")
def compat_limpar_extrato_transacoes(
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    """Remove apenas transações OFX NÃO conciliadas (protege integridade contábil) e grava AuditLog."""
    removidas = (
        db.query(ExtratoTransacao)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.conciliado.is_(False))
        .delete(synchronize_session=False)
    )
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LIMPAR_EXTRATO_NAO_CONCILIADO",
        "extrato_transacoes",
        ctx.tenant_id,
        dados_depois={"removidas": removidas},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True, "removidas": removidas}


@router.post("/extrato-transacoes/deduplicar")
def compat_deduplicar_extrato_transacoes(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Remove transações duplicadas causadas por reimportações repetidas de OFX
    sem FITID ou com FITID renumerado pelo banco, mantendo registros conciliados
    e repetições legítimas ocorridas dentro de um mesmo arquivo OFX.
    """
    rows = (
        db.query(ExtratoTransacao)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id)
        .all()
    )
    if not rows:
        return {"ok": True, "removidas": 0, "restantes": 0}

    links_count: dict[str, int] = dict(
        db.query(ConciliacaoItem.extrato_transacao_id, func.count(ConciliacaoItem.id))
        .filter(ConciliacaoItem.tenant_id == ctx.tenant_id)
        .group_by(ConciliacaoItem.extrato_transacao_id)
        .all()
    )

    grupos: dict[tuple[str, str, str, str], list[ExtratoTransacao]] = {}
    for tx in rows:
        dt_s, val_s, memo_s = _assinatura_tx_ofx(tx.data_movimento, tx.valor, tx.memo)
        chave = (tx.conta_bancaria_id, dt_s, val_s, memo_s)
        grupos.setdefault(chave, []).append(tx)

    ids_remover: list[str] = []
    for grp in grupos.values():
        if len(grp) <= 1:
            continue
        por_extrato = Counter(tx.extrato_id for tx in grp)
        max_por_extrato = max(por_extrato.values()) if por_extrato else 1
        qtd_conciliados = sum(
            1 for tx in grp if tx.conciliado or links_count.get(tx.id, 0) > 0
        )
        manter = max(1, max_por_extrato, qtd_conciliados)
        grp_ord = sorted(
            grp,
            key=lambda tx: (1 if tx.conciliado else 0, links_count.get(tx.id, 0), tx.id),
            reverse=True,
        )
        for tx_excedente in grp_ord[manter:]:
            if not tx_excedente.conciliado and links_count.get(tx_excedente.id, 0) == 0:
                ids_remover.append(tx_excedente.id)

    if ids_remover:
        db.query(ExtratoTransacao).filter(
            ExtratoTransacao.tenant_id == ctx.tenant_id,
            ExtratoTransacao.id.in_(ids_remover),
        ).delete(synchronize_session=False)

        ids_com_tx = {
            r[0]
            for r in db.query(ExtratoTransacao.extrato_id)
            .filter(ExtratoTransacao.tenant_id == ctx.tenant_id)
            .distinct()
            .all()
        }
        extratos_todos = (
            db.query(ExtratoBancario.id)
            .filter(ExtratoBancario.tenant_id == ctx.tenant_id)
            .all()
        )
        extratos_vazios = [r[0] for r in extratos_todos if r[0] not in ids_com_tx]
        if extratos_vazios:
            db.query(ExtratoBancario).filter(
                ExtratoBancario.tenant_id == ctx.tenant_id,
                ExtratoBancario.id.in_(extratos_vazios),
            ).delete(synchronize_session=False)

    db.commit()
    return {
        "ok": True,
        "removidas": len(ids_remover),
        "restantes": len(rows) - len(ids_remover),
    }


@router.post("/extrato-transacoes/{tx_id}/desvincular")
def compat_desvincular_extrato_transacao(
    tx_id: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tx = (
        db.query(ExtratoTransacao)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.id == tx_id)
        .first()
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Transação do extrato não encontrada.")

    links = (
        db.query(ConciliacaoItem)
        .filter(
            ConciliacaoItem.tenant_id == ctx.tenant_id,
            ConciliacaoItem.extrato_transacao_id == tx.id,
        )
        .all()
    )
    titulo_ids = [lk.titulo_id for lk in links if lk.titulo_id]
    reabertos: list[str] = []
    if titulo_ids:
        tits = (
            db.query(Titulo)
            .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(titulo_ids))
            .all()
        )
        for t in tits:
            t.status = "PENDENTE"
            t.conciliado = False
            t.dt_pagamento = None
            t.valor_pago = Decimal("0.00")
            t.juros_multa = Decimal("0.00")
            t.desconto = Decimal("0.00")
            reabertos.append(t.id)

    for lk in links:
        db.delete(lk)

    tx.conciliado = False
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "DESVINCULAR_CONCILIACAO_ERP",
        "extrato_transacoes",
        tx.id,
        dados_depois={"titulos_reabertos": reabertos},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True, "titulos_reabertos": reabertos}


@router.post("/ofx/auto-match")
def compat_auto_match_ofx(
    request: Request,
    aplicar: bool = Query(True),
    tolerancia_dias: int = Query(7, ge=0, le=30),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Sugere e (quando aplicar=True) concilia automaticamente transações OFX pendentes
    contra títulos abertos por valor exato + proximidade de data + similaridade de favorecido."""
    from ..api.v2.deps import validar_periodo_aberto

    txs = (
        db.query(ExtratoTransacao)
        .filter(
            ExtratoTransacao.tenant_id == ctx.tenant_id,
            ExtratoTransacao.conciliado.is_(False),
            ExtratoTransacao.tipo == "DEBIT",
        )
        .order_by(ExtratoTransacao.data_movimento.asc())
        .with_for_update()
        .all()
    )
    tits = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO")),
        )
        .with_for_update()
        .all()
    )

    usados_tit: set[str] = set()
    matches: list[dict[str, Any]] = []
    conciliados_count = 0

    for tx in txs:
        val_tx = abs(round(float(to_dec(tx.valor)), 2))
        if val_tx <= 0:
            continue
        memo_u = (tx.memo or "").upper()
        melhor_t: Optional[Titulo] = None
        melhor_score = -1

        for t in tits:
            if t.id in usados_tit:
                continue
            val_t = round(float(to_dec(t.valor_liquido)), 2)
            if abs(val_tx - val_t) > 0.02:
                continue
            diff_dias = abs((tx.data_movimento - t.dt_vencimento).days) if (tx.data_movimento and t.dt_vencimento) else 0
            if diff_dias > tolerancia_dias:
                continue

            score = 70 + max(0, (tolerancia_dias - diff_dias) * 2)
            fav_tokens = [
                tok
                for tok in re.findall(r"[A-Z0-9]{4,}", (t.favorecido_nome or "").upper())
                if tok not in ("LTDA", "EIRELI", "COMERCIO", "SERVICOS")
            ]
            if any(tok in memo_u for tok in fav_tokens[:3]):
                score += 20
            if t.numero_documento and len(t.numero_documento) >= 4 and t.numero_documento.upper() in memo_u:
                score += 15
            if score > melhor_score:
                melhor_score = score
                melhor_t = t

        if not melhor_t:
            continue

        usados_tit.add(melhor_t.id)
        confianca = "ALTA" if melhor_score >= 85 else "MEDIA"

        if aplicar:
            validar_periodo_aberto(db, ctx.tenant_id, melhor_t.dt_competencia or melhor_t.dt_emissao)
            validar_periodo_aberto(db, ctx.tenant_id, tx.data_movimento)
            db.add(
                ConciliacaoItem(
                    tenant_id=ctx.tenant_id,
                    extrato_transacao_id=tx.id,
                    titulo_id=melhor_t.id,
                    valor_alocado=to_dec(val_tx),
                )
            )
            tx.conciliado = True
            melhor_t.status = "PAGO"
            melhor_t.conciliado = True
            melhor_t.dt_pagamento = tx.data_movimento
            melhor_t.valor_pago = to_dec(val_tx)
            conciliados_count += 1

        matches.append({
            "tx_id": tx.id,
            "tx_data": tx.data_movimento.isoformat() if tx.data_movimento else "",
            "tx_memo": tx.memo or "",
            "titulo_id": melhor_t.id,
            "numero_doc": melhor_t.numero_documento,
            "favorecido": melhor_t.favorecido_nome,
            "valor": val_tx,
            "confianca": confianca,
            "score": melhor_score,
        })

    if aplicar and conciliados_count > 0:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "AUTO_MATCH_OFX",
            "conciliacao_itens",
            ctx.tenant_id,
            dados_depois={"conciliados": conciliados_count, "total_valor": round(sum(m["valor"] for m in matches), 2)},
            ip=extrair_ip(request),
        )
        db.commit()

    return {
        "success": True,
        "aplicado": aplicar,
        "qtd_matches": len(matches),
        "qtd_conciliados": conciliados_count,
        "total_valor": round(sum(m["valor"] for m in matches), 2),
        "matches": matches,
    }


@router.post("/ofx/sincronizar-itau-api")
def compat_sincronizar_extrato_itau_api(
    request: Request,
    dias: int = Query(7, ge=1, le=90),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Sincroniza extrato D+0 direto via API Bancária Itaú (OAuth2 + mTLS) para contas Itaú (341)."""
    from ..api.v2.deps import exigir_tenant_autorizado_credencial_global
    from ..core.itau_api_connector import buscar_extrato_itau_api

    exigir_tenant_autorizado_credencial_global(db, ctx.tenant_id, "API Bancária Itaú")

    cb = (
        db.query(ContaBancaria)
        .filter(
            ContaBancaria.tenant_id == ctx.tenant_id,
            ContaBancaria.banco_codigo == "341",
            ContaBancaria.ativo.is_(True),
        )
        .first()
    )
    if not cb:
        raise HTTPException(
            status_code=400,
            detail="Cadastre ao menos uma Conta Bancária Itaú (341) em Cadastros & Auditoria antes de sincronizar.",
        )

    dt_fim = date.today()
    dt_ini = dt_fim - timedelta(days=dias)
    try:
        itens = buscar_extrato_itau_api(
            agencia=cb.agencia,
            conta=cb.conta,
            dac=cb.dac or "0",
            data_inicio=dt_ini,
            data_fim=dt_fim,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao consultar API Itaú: {str(exc)[:200]}") from exc

    ext = ExtratoBancario(
        tenant_id=ctx.tenant_id,
        conta_bancaria_id=cb.id,
        origem="ITAU_API",
        arquivo_nome=f"itau_api_{dt_ini.isoformat()}_{dt_fim.isoformat()}",
        periodo_inicio=dt_ini,
        periodo_fim=dt_fim,
    )
    db.add(ext)
    db.flush()

    existentes = {
        r[0]
        for r in db.query(ExtratoTransacao.fitid)
        .filter(ExtratoTransacao.tenant_id == ctx.tenant_id, ExtratoTransacao.conta_bancaria_id == cb.id)
        .all()
    }
    novas = 0
    for it in itens:
        if it["fitid"] in existentes:
            continue
        db.add(
            ExtratoTransacao(
                tenant_id=ctx.tenant_id,
                extrato_id=ext.id,
                conta_bancaria_id=cb.id,
                fitid=it["fitid"],
                data_movimento=date.fromisoformat(it["data_movimento"][:10]),
                tipo=it["tipo"],
                valor=to_dec(it["valor"]),
                memo=it["memo"],
                conciliado=False,
            )
        )
        existentes.add(it["fitid"])
        novas += 1

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SINCRONIZAR_EXTRATO_ITAU_API",
        "extratos_bancarios",
        ext.id,
        dados_depois={"total_lidos": len(itens), "novas_transacoes": novas},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "total_lidos": len(itens), "novas_transacoes": novas}

