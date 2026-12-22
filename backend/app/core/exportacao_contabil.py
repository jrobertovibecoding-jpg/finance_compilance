"""
Exportação Contábil Partidas Dobradas (Domínio Sistemas, Alterdata WCont e Fortes Contábil).

Gera lançamentos contábeis balanceados (Total Débitos == Total Créditos em Decimal)
para importação direta no software contábil sem redigitação.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import io
from typing import Any


def _d(val: Any) -> Decimal:
    return Decimal(str(val or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def gerar_lote_contabil_partidas_dobradas(
    lancamentos: list[dict[str, Any]],
    layout: str = "DOMINIO",
    conta_banco_padrao: str = "1.1.01.002",
    conta_fornecedores_padrao: str = "2.1.01.001",
    conta_despesa_padrao: str = "4.1.01.001",
) -> tuple[bytes, str, dict[str, Any]]:
    """
    Recebe lista de títulos/rateios normalizados e gera arquivo delimitado ';' em Partidas Dobradas:
    - Para cada título pago: Débito Despesa (ou Fornecedor) / Crédito Banco
    - Para cada título em aberto (provisão): Débito Despesa / Crédito Fornecedores a Pagar
    Garante matematicamente Total Débitos == Total Créditos.
    """
    layout_norm = (layout or "DOMINIO").strip().upper()
    if layout_norm not in ("DOMINIO", "ALTERDATA", "FORTES"):
        layout_norm = "DOMINIO"

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")

    if layout_norm == "DOMINIO":
        writer.writerow(["DATA", "CONTA_DEBITO", "CONTA_CREDITO", "VALOR", "HISTORICO", "DOCUMENTO", "CENTRO_CUSTO", "CNPJ_PARTICIPANTE"])
    elif layout_norm == "ALTERDATA":
        writer.writerow(["DtLancamento", "ContaDebito", "ContaCredito", "Valor", "Historico", "NumDocumento", "CentroCusto"])
    else:  # FORTES
        writer.writerow(["DATA", "DEBITO", "CREDITO", "VALOR", "COMPLEMENTO", "DOCUMENTO", "CCUSTO"])

    total_debito = Decimal("0.00")
    total_credito = Decimal("0.00")
    qtd_partidas = 0

    for item in lancamentos:
        val = _d(item.get("valor"))
        if val <= Decimal("0.00"):
            continue
        dt_ref = str(item.get("data") or date.today().isoformat())[:10]
        dt_br = f"{dt_ref[8:10]}/{dt_ref[5:7]}/{dt_ref[0:4]}" if len(dt_ref) == 10 else dt_ref
        conta_deb = str(item.get("conta_debito") or conta_despesa_padrao).strip()
        is_pago = bool(item.get("pago"))
        conta_cred = str(item.get("conta_credito") or (conta_banco_padrao if is_pago else conta_fornecedores_padrao)).strip()
        doc = str(item.get("documento") or "").strip()[:40]
        cc = str(item.get("centro_custo") or "").strip()[:60]
        cnpj = str(item.get("cnpj") or "").strip()[:20]
        fav = str(item.get("favorecido") or "").strip()
        desc = str(item.get("descricao") or "").strip()
        prefixo = "PGTO" if is_pago else "PROV"
        hist = f"{prefixo} {doc} - {fav} - {desc}".strip(" -")[:200]
        val_br = f"{val:.2f}".replace(".", ",")

        if layout_norm == "DOMINIO":
            writer.writerow([dt_br, conta_deb, conta_cred, val_br, hist, doc, cc, cnpj])
        elif layout_norm == "ALTERDATA":
            writer.writerow([dt_br, conta_deb, conta_cred, val_br, hist, doc, cc])
        else:
            writer.writerow([dt_br, conta_deb, conta_cred, val_br, hist, doc, cc])

        total_debito += val
        total_credito += val
        qtd_partidas += 1

    assert total_debito == total_credito, "Invariante contábil violada: Débito != Crédito"

    ext = "txt" if layout_norm == "DOMINIO" else "csv"
    filename = f"Lote_Contabil_{layout_norm}_{date.today().isoformat()}.{ext}"
    resumo = {
        "layout": layout_norm,
        "qtd_partidas": qtd_partidas,
        "total_debito": float(total_debito),
        "total_credito": float(total_credito),
        "balanceado": total_debito == total_credito,
    }
    return buf.getvalue().encode("utf-8-sig"), filename, resumo
