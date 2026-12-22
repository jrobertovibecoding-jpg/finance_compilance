"""
Motor de Auditoria de Taxas MDR de Cartões / Adquirentes (Stone, Cielo, Rede, PagSeguro, Getnet).
Compara a taxa contratada por modalidade × taxa efetivamente cobrada no extrato CSV da adquirente,
destacando prejuízos de centavos/percentuais em Decimal exato e gerando lote pronto para Contas a Receber.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any


def _to_dec(v: Any) -> Decimal:
    if v is None:
        return Decimal("0.00")
    if isinstance(v, Decimal):
        return v
    s = str(v).strip()
    if not s:
        return Decimal("0.00")
    s = re.sub(r"[R$\s%]", "", s)
    # Formato BR 1.234,56 -> 1234.56
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return Decimal("0.00")


def _parse_data(v: Any) -> date:
    s = str(v or "").strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return date.today()


def _normalizar_header(h: str) -> str:
    h = (h or "").strip().lower()
    for a, b in (
        ("á", "a"), ("à", "a"), ("â", "a"), ("ã", "a"),
        ("é", "e"), ("ê", "e"), ("í", "i"), ("ó", "o"),
        ("ô", "o"), ("õ", "o"), ("ú", "u"), ("ç", "c"),
    ):
        h = h.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", h).strip("_")


def _pegar_col(row: dict[str, str], aliases: tuple[str, ...]) -> str:
    for a in aliases:
        if a in row and str(row[a]).strip() != "":
            return str(row[a]).strip()
    for k, v in row.items():
        if any(a in k for a in aliases) and str(v).strip() != "":
            return str(v).strip()
    return ""


def _classificar_modalidade(texto_mod: str, parcelas: int) -> tuple[str, str]:
    up = (texto_mod or "").upper()
    if "DEB" in up or "DÉB" in up:
        return "DEBITO", "taxa_debito"
    if "PIX" in up:
        return "PIX", "taxa_pix"
    if parcelas >= 7 or "7" in up and "12" in up:
        return "CREDITO_7_12", "taxa_credito_7_12"
    if parcelas >= 2 or "PARC" in up:
        return "CREDITO_2_6", "taxa_credito_2_6"
    return "CREDITO_AVISTA", "taxa_credito_avista"


def auditar_csv_adquirente(
    conteudo_bytes: bytes,
    adquirente: str = "STONE",
    taxas_contratadas: dict[str, Decimal | float] | None = None,
    tolerancia_pct: Decimal = Decimal("0.05"),
) -> dict[str, Any]:
    """Lê CSV da adquirente (UTF-8 ou Latin-1, delimitador ';' ou ','), audita MDR linha a linha."""
    taxas = {
        "taxa_debito": _to_dec((taxas_contratadas or {}).get("taxa_debito", Decimal("1.49"))),
        "taxa_credito_avista": _to_dec((taxas_contratadas or {}).get("taxa_credito_avista", Decimal("2.79"))),
        "taxa_credito_2_6": _to_dec((taxas_contratadas or {}).get("taxa_credito_2_6", Decimal("3.49"))),
        "taxa_credito_7_12": _to_dec((taxas_contratadas or {}).get("taxa_credito_7_12", Decimal("3.99"))),
        "taxa_pix": _to_dec((taxas_contratadas or {}).get("taxa_pix", Decimal("0.50"))),
    }

    try:
        texto = conteudo_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = conteudo_bytes.decode("latin-1", errors="replace")

    linhas_raw = [ln for ln in texto.splitlines() if ln.strip()]
    if len(linhas_raw) < 2:
        return {
            "adquirente": adquirente.upper(),
            "total_transacoes": 0,
            "qtd_divergentes": 0,
            "total_bruto": 0.0,
            "total_liquido": 0.0,
            "total_taxa_cobrada": 0.0,
            "total_taxa_esperada": 0.0,
            "prejuizo_divergencia_brl": 0.0,
            "itens": [],
        }

    prim = linhas_raw[0]
    delim = ";" if prim.count(";") >= prim.count(",") else ","
    reader = csv.DictReader(io.StringIO("\n".join(linhas_raw)), delimiter=delim)

    itens: list[dict[str, Any]] = []
    tot_bruto = Decimal("0.00")
    tot_liq = Decimal("0.00")
    tot_taxa_cobrada = Decimal("0.00")
    tot_taxa_esperada = Decimal("0.00")
    prejuizo_total = Decimal("0.00")
    qtd_div = 0

    for idx, raw_row in enumerate(reader, start=1):
        row = {_normalizar_header(k): v for k, v in raw_row.items() if k is not None}
        bruto = _to_dec(_pegar_col(row, ("valor_bruto", "bruto", "valor_venda", "valor_original", "valor")))
        if bruto <= 0:
            continue

        liq_str = _pegar_col(row, ("valor_liquido", "liquido", "valor_a_receber", "valor_recebido"))
        taxa_val_str = _pegar_col(row, ("valor_taxa", "desconto", "mdr_valor", "taxa_valor", "tarifa"))
        taxa_pct_str = _pegar_col(row, ("taxa_mdr", "taxa_pct", "mdr_pct", "mdr", "taxa"))

        liq = _to_dec(liq_str) if liq_str else Decimal("0.00")
        taxa_val = abs(_to_dec(taxa_val_str)) if taxa_val_str else Decimal("0.00")

        if liq > 0 and taxa_val == 0:
            taxa_val = max(Decimal("0.00"), bruto - liq)
        elif liq == 0 and taxa_val > 0:
            liq = max(Decimal("0.00"), bruto - taxa_val)
        elif liq == 0 and taxa_pct_str:
            pct_tmp = abs(_to_dec(taxa_pct_str))
            taxa_val = (bruto * pct_tmp / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            liq = max(Decimal("0.00"), bruto - taxa_val)

        taxa_cobrada_pct = ((taxa_val / bruto) * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        parc_str = _pegar_col(row, ("parcelas", "qtd_parcelas", "total_parcelas", "numero_parcelas"))
        try:
            parcelas = max(1, int(re.sub(r"\D", "", parc_str) or "1"))
        except ValueError:
            parcelas = 1

        mod_raw = _pegar_col(row, ("modalidade", "tipo_pagamento", "produto", "forma_pagamento", "tipo"))
        modalidade, chave_taxa = _classificar_modalidade(mod_raw, parcelas)
        taxa_esperada_pct = taxas[chave_taxa]
        taxa_esperada_brl = (bruto * taxa_esperada_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        dif_pct = taxa_cobrada_pct - taxa_esperada_pct
        dif_brl = (taxa_val - taxa_esperada_brl).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        divergente = dif_pct > tolerancia_pct and dif_brl > Decimal("0.01")

        dt_venda = _parse_data(_pegar_col(row, ("data_venda", "data_transacao", "dt_venda", "data")))
        dt_prev_raw = _pegar_col(row, ("data_previsao", "data_pagamento", "dt_vencimento", "vencimento", "data_credito"))
        dt_prev = _parse_data(dt_prev_raw) if dt_prev_raw else (dt_venda + timedelta(days=1 if modalidade == "DEBITO" else 30))

        bandeira = _pegar_col(row, ("bandeira", "arranjo", "cartao")) or "CARTAO"
        nsu = _pegar_col(row, ("nsu", "codigo_autorizacao", "autorizacao", "tid", "id_transacao")) or f"CRD-{idx:04d}"

        tot_bruto += bruto
        tot_liq += liq
        tot_taxa_cobrada += taxa_val
        tot_taxa_esperada += taxa_esperada_brl
        if divergente:
            qtd_div += 1
            prejuizo_total += dif_brl

        itens.append({
            "nsu": nsu[:40],
            "dt_venda": dt_venda.isoformat(),
            "dt_vencimento": dt_prev.isoformat(),
            "bandeira": bandeira.upper()[:30],
            "modalidade": modalidade,
            "parcelas": parcelas,
            "valor_bruto": float(bruto),
            "valor_liquido": float(liq),
            "taxa_cobrada_pct": float(taxa_cobrada_pct),
            "taxa_esperada_pct": float(taxa_esperada_pct),
            "taxa_cobrada_brl": float(taxa_val),
            "taxa_esperada_brl": float(taxa_esperada_brl),
            "diferenca_brl": float(dif_brl),
            "divergente": divergente,
        })

    return {
        "adquirente": adquirente.strip().upper() or "ADQUIRENTE",
        "total_transacoes": len(itens),
        "qtd_divergentes": qtd_div,
        "total_bruto": float(tot_bruto.quantize(Decimal("0.01"))),
        "total_liquido": float(tot_liq.quantize(Decimal("0.01"))),
        "total_taxa_cobrada": float(tot_taxa_cobrada.quantize(Decimal("0.01"))),
        "total_taxa_esperada": float(tot_taxa_esperada.quantize(Decimal("0.01"))),
        "prejuizo_divergencia_brl": float(prejuizo_total.quantize(Decimal("0.01"))),
        "taxas_contratadas": {k: float(v) for k, v in taxas.items()},
        "itens": itens,
    }
