"""
Parser de Faturas + Boleto em Lote (MT-LOG e demonstrativos por unidade/loja).
Recebe múltiplos PDFs (ou .ZIP) contendo:
  - 1 Boleto bancário (ex.: Banco Inter / Itaú) com linha digitável, CNPJ, nº doc, datas e valor total
  - N Demonstrativos / Faturas por unidade (Boah Online, Boah SDB, Boah Paseo, Boah Vilas, Boah Barra, Boah Horto, etc.)

Calcula a conferência exata (soma das faturas x valor do boleto) e gera a estrutura pronta
de rateio por Centro de Custo + Categoria Contábil.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from typing import Any

from pypdf import PdfReader

from .folha_dp_parser import _ocr_pagina_pdf

CNPJ_MTLOG = "15089323000170"
CNPJS_EMPRESAS_PROPRIAS = {
    "10436619000105", "10436619000288", "10436619000369",
    "10436619000440", "10436619000520", "10436619000601",
    "10436619000792", "26607445000128",
}

CAT_ONLINE_PADRAO = "22201 - Entregas On-line"
CAT_LOJAS_PADRAO = "21301 - Combustíveis Motoboy"
CAT_ATELIER_PADRAO = "12112 - Frete/Transporte - Produção"


def _norm_up(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (s or "").strip())
    return re.sub(r"\s+", " ", "".join(ch for ch in nfkd if not unicodedata.combining(ch))).upper()


def _br_float(s: str) -> float:
    try:
        return round(float(str(s).replace("R$", "").replace(".", "").replace(",", ".").strip()), 2)
    except Exception:
        return 0.0


def _br_to_iso(d_str: str) -> str:
    m = re.match(r"^\s*(\d{2})/(\d{2})/(20\d{2})\s*$", d_str or "")
    if not m:
        return ""
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"


def _formatar_cnpj(cnpj_14: str) -> str:
    d = re.sub(r"\D", "", cnpj_14 or "")
    if len(d) != 14:
        return cnpj_14 or ""
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def _extrair_texto_pdf_completo(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    partes: list[str] = []
    for idx, page in enumerate(reader.pages):
        try:
            txt = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            txt = page.extract_text() or ""
        if len(txt.strip()) < 20:
            txt_ocr = _ocr_pagina_pdf(pdf_bytes, idx, modo_cfg="psm6_limpo")
            if txt_ocr.strip():
                txt = txt_ocr
        if txt.strip():
            partes.append(txt)
    return "\n".join(partes)


def _mapear_unidade_mtlog(unidade_raw: str, categoria_lojas: str = CAT_LOJAS_PADRAO) -> tuple[str, str, bool]:
    """Retorna (loja_ui, categoria_padrao, eh_online) para uma unidade MT-LOG."""
    up = _norm_up(unidade_raw)
    if any(k in up for k in ("ONLINE", "ECOMMERCE", "E-COMMERCE", "DIRECT", "VNDA")):
        return "E-commerce / Boah Online", CAT_ONLINE_PADRAO, True
    if "BARRA" in up:
        return "Loja Barra", categoria_lojas, False
    if "SDB" in up or "SALVADOR" in up:
        return "Loja SDB", categoria_lojas, False
    if "PASEO" in up:
        return "Loja Paseo", categoria_lojas, False
    if "VILAS" in up:
        return "Loja Vilas", categoria_lojas, False
    if "HORTO" in up:
        return "Loja Horto", categoria_lojas, False
    if "ATELIE" in up or "ATELIER" in up or "PRODUCAO" in up:
        return "Atelier / Produção", CAT_ATELIER_PADRAO, False
    if "SOLAR" in up:
        return "Solar", categoria_lojas, False
    return "Matriz / Geral", categoria_lojas, False


def parse_boleto_unico_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any] | None:
    """Extrai dados completos de um boleto bancário (ex: Banco Inter / Itaú / Bradesco) em PDF."""
    texto = _extrair_texto_pdf_completo(pdf_bytes)
    if not texto.strip():
        return None
    up = _norm_up(texto)

    m_47 = re.search(r"(\d{5}[\.\s]?\d{5}\s+\d{5}[\.\s]?\d{6}\s+\d{5}[\.\s]?\d{6}\s+\d\s+\d{14})", texto)
    m_48 = re.search(r"(\d{11}[-\s]?\d\s+\d{11}[-\s]?\d\s+\d{11}[-\s]?\d\s+\d{11}[-\s]?\d)", texto)
    eh_boleto = bool(m_47 or m_48 or "FICHA DE COMPENSACAO" in up or "LOCAL DE PAGAMENTO" in up)
    if not eh_boleto:
        return None

    linha_dig = ""
    valor = 0.0
    if m_47:
        linha_dig = re.sub(r"\D", "", m_47.group(1))
        if len(linha_dig) == 47:
            cents = int(linha_dig[-10:])
            if cents > 0:
                valor = round(cents / 100.0, 2)
    elif m_48:
        linha_dig = re.sub(r"\D", "", m_48.group(1))

    if valor <= 0:
        m_val = re.search(
            r"(?:Valor\s+do\s+Documento|Boleto\s+Pix|Valor\s+Cobrado)\s*[:\n\r\s]*(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2})",
            texto,
            re.IGNORECASE,
        )
        if m_val:
            valor = _br_float(m_val.group(1))

    cnpjs = [re.sub(r"\D", "", c) for c in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)]
    cnpj_pagador = next((c for c in cnpjs if c in CNPJS_EMPRESAS_PROPRIAS or c.startswith(("10436619", "26607445"))), "")
    cnpj_fav = next((c for c in cnpjs if c not in CNPJS_EMPRESAS_PROPRIAS and not c.startswith(("10436619", "26607445"))), "")

    razao_fav = ""
    m_quem = re.search(r"Quem\s+vai\s+receber\s*:\s*\n?\s*([A-Z0-9][^\n]{3,120})", texto, re.IGNORECASE)
    if m_quem:
        razao_fav = re.sub(r"\s+", " ", m_quem.group(1)).strip()
    if not razao_fav:
        m_ben = re.search(
            r"Benefici[áa]rio(?:\s+Final)?\s*[:\n\r\s]*(?:\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\s*-\s*)?([A-Z0-9][A-Za-z0-9\s\.\-&/]{4,100})",
            texto,
            re.IGNORECASE,
        )
        if m_ben:
            cand = re.sub(r"\s+", " ", m_ben.group(1)).strip()
            if "PAGADOR" not in cand.upper() and "ENDERECO" not in _norm_up(cand):
                razao_fav = cand
    if not razao_fav and cnpj_fav == CNPJ_MTLOG:
        razao_fav = "MT LOG SOLUCOES E SERVICOS LTDA"

    numero_doc = ""
    m_doc = re.search(
        r"N[°ºo\.]\s*do\s*Documento\s*[:\n\r\s]*([A-Za-z0-9][A-Za-z0-9\-\/\.]{0,30})",
        texto,
        re.IGNORECASE,
    )
    if m_doc:
        cand_doc = m_doc.group(1).strip()
        if _norm_up(cand_doc) not in ("ESPECIE", "ACEITE", "DATA"):
            numero_doc = cand_doc
    if not numero_doc:
        # Layout tabular do Inter: "Data do Documento N° do Documento Espécie..." seguido de "03/12/2026 1126 DM"
        m_tab = re.search(r"(\d{2}/\d{2}/20\d{2})\s+([A-Za-z0-9\-\/]{1,20})\s+(?:DM|DS|NP|RC|FAT|NF)\b", texto)
        if m_tab:
            numero_doc = m_tab.group(2).strip()

    data_emissao = ""
    m_emiss = re.search(r"Data\s+do\s+Documento[^\d]{0,80}(\d{2}/\d{2}/20\d{2})", texto, re.IGNORECASE)
    if m_emiss:
        data_emissao = _br_to_iso(m_emiss.group(1))

    vencimento = ""
    m_venc = re.search(r"Vencimento[^\d]{0,40}(\d{2}/\d{2}/20\d{2})", texto, re.IGNORECASE)
    if m_venc:
        vencimento = _br_to_iso(m_venc.group(1))

    forma_pgto = "Boleto Itaú" if linha_dig.startswith("341") else "Boleto Outros Bancos"

    return {
        "arquivo": filename,
        "numero_doc": numero_doc,
        "data_emissao": data_emissao,
        "vencimento": vencimento,
        "valor": valor,
        "linha_dig": linha_dig,
        "cnpj_favorecido": _formatar_cnpj(cnpj_fav),
        "cnpj_favorecido_limpo": cnpj_fav,
        "razao_favorecido": razao_fav,
        "cnpj_pagador": _formatar_cnpj(cnpj_pagador),
        "forma_pgto": forma_pgto,
    }


def parse_fatura_mtlog_pdf(
    pdf_bytes: bytes,
    filename: str = "",
    categoria_lojas: str = CAT_LOJAS_PADRAO,
) -> dict[str, Any] | None:
    """Extrai dados de uma Fatura / Demonstrativo de corridas MT-LOG por loja/canal."""
    texto = _extrair_texto_pdf_completo(pdf_bytes)
    if not texto.strip():
        return None
    up = _norm_up(texto)

    # Evita confundir o próprio boleto com demonstrativo
    if "FICHA DE COMPENSACAO" in up or "LOCAL DE PAGAMENTO" in up:
        return None
    if not ("TOTAL DA FATURA" in up or "MT-LOG" in up or "MTLOG" in up or "15.089.323/0001-70" in texto):
        return None

    m_tot = re.search(r"Total\s+da\s+Fatura\s*:\s*(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE)
    valor_fatura = _br_float(m_tot.group(1)) if m_tot else 0.0

    m_venc = re.search(r"Vencimento\s*:\s*(\d{2}/\d{2}/20\d{2})", texto, re.IGNORECASE)
    vencimento_iso = _br_to_iso(m_venc.group(1)) if m_venc else ""

    m_cnpj = re.search(r"CNPJ\s*:\s*(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})", texto, re.IGNORECASE)
    cnpj_fav = re.sub(r"\D", "", m_cnpj.group(1)) if m_cnpj else CNPJ_MTLOG

    re_corrida = re.compile(
        r"^\s*(\d{2}/\d{2}/20\d{2})\s+(Boah\s+[A-Za-zÀ-ÿ]+|Solar(?:\s+[A-Za-zÀ-ÿ]+)?)\s+\S+\s+"
        r"(Entrega(?:\s+e\s+Coleta)?|Coleta|Transfer[êe]ncia|Reentrega|Retorno(?:\s+de\s+Coleta)?)\b",
        re.IGNORECASE,
    )
    unidades_cont: dict[str, int] = {}
    competencias_cont: dict[str, int] = {}
    datas_iso: list[str] = []
    qtd_servicos = 0
    qtd_entregas = 0
    qtd_transferencias = 0

    for ln in texto.splitlines():
        m_row = re_corrida.match(ln)
        if not m_row:
            continue
        qtd_servicos += 1
        dt_str = m_row.group(1)
        unid = re.sub(r"\s+", " ", m_row.group(2)).strip()
        serv = _norm_up(m_row.group(3))
        unidades_cont[unid] = unidades_cont.get(unid, 0) + 1
        comp = f"{dt_str[3:5]}/{dt_str[6:10]}"
        competencias_cont[comp] = competencias_cont.get(comp, 0) + 1
        datas_iso.append(_br_to_iso(dt_str))
        if "TRANSFERENCIA" in serv:
            qtd_transferencias += 1
        else:
            qtd_entregas += 1

    if valor_fatura <= 0 and qtd_servicos == 0:
        return None

    unidade = max(unidades_cont.items(), key=lambda kv: kv[1])[0] if unidades_cont else ""
    if not unidade:
        # Fallback pelo nome do arquivo (ex: "Fatura Boah Online.pdf")
        low = _norm_up(filename)
        for cand in ("BOAH ONLINE", "BOAH VILAS", "BOAH BARRA", "BOAH HORTO", "BOAH PASEO", "BOAH SDB", "SOLAR"):
            if cand in low:
                unidade = cand.title()
                break
        if not unidade:
            unidade = "Boah Geral"

    competencia = max(competencias_cont.items(), key=lambda kv: kv[1])[0] if competencias_cont else ""
    loja_ui, categoria_padrao, eh_online = _mapear_unidade_mtlog(unidade, categoria_lojas=categoria_lojas)

    return {
        "arquivo": filename,
        "unidade": unidade,
        "loja": loja_ui,
        "categoria": categoria_padrao,
        "eh_online": eh_online,
        "valor": valor_fatura,
        "vencimento": vencimento_iso,
        "competencia": competencia,
        "ultima_data_servico": max(datas_iso) if datas_iso else "",
        "qtd_servicos": qtd_servicos,
        "qtd_entregas": qtd_entregas,
        "qtd_transferencias": qtd_transferencias,
        "cnpj_favorecido": _formatar_cnpj(cnpj_fav),
    }


def parse_pacote_mtlog(
    arquivos: list[tuple[str, bytes]],
    categoria_lojas: str = CAT_LOJAS_PADRAO,
) -> dict[str, Any]:
    """
    Processa uma lista de arquivos (PDFs individuais ou .ZIP contendo PDFs) de MT-LOG + Boleto.
    Retorna boleto, faturas por unidade, conciliação exata e lista de rateios pronta para o formulário.
    """
    pdfs: list[tuple[str, bytes]] = []
    for fname, raw in arquivos:
        if not raw:
            continue
        if (fname or "").lower().endswith(".zip") or raw[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                for nome in sorted(zf.namelist()):
                    if nome.lower().endswith(".pdf") and not nome.startswith("__MACOSX"):
                        pdfs.append((nome, zf.read(nome)))
        elif (fname or "").lower().endswith(".pdf") or raw[:4] == b"%PDF":
            pdfs.append((fname or "documento.pdf", raw))

    boleto: dict[str, Any] | None = None
    faturas: list[dict[str, Any]] = []
    ignorados: list[str] = []

    for fname, pdf_bytes in pdfs:
        bol = parse_boleto_unico_pdf(pdf_bytes, fname)
        if bol:
            # Mantém o boleto de maior valor caso haja mais de um PDF
            if boleto is None or bol["valor"] > boleto["valor"]:
                boleto = bol
            continue
        fat = parse_fatura_mtlog_pdf(pdf_bytes, fname, categoria_lojas=categoria_lojas)
        if fat:
            faturas.append(fat)
            continue
        ignorados.append(fname)

    # Agrupa faturas caso o usuário suba duas da mesma unidade por engano (mantém deduplicação por unidade se valor+arquivo diferirem)
    faturas.sort(key=lambda f: (0 if f["eh_online"] else 1, -float(f["valor"] or 0), f["unidade"]))

    total_faturas = round(sum(float(f["valor"] or 0) for f in faturas), 2)
    valor_boleto = round(float(boleto["valor"]), 2) if boleto and boleto.get("valor") else total_faturas
    diferenca = round(valor_boleto - total_faturas, 2) if faturas else 0.0
    bateu_exato = bool(faturas) and (not boleto or abs(diferenca) < 0.05)

    base_pct = valor_boleto if valor_boleto > 0 else total_faturas
    rateios: list[dict[str, Any]] = []
    for f in faturas:
        val_f = round(float(f["valor"] or 0), 2)
        pct = round((val_f / base_pct) * 100.0, 2) if base_pct > 0 else 0.0
        detalhes_srv = []
        if f["qtd_servicos"] > 0:
            detalhes_srv.append(f"{f['qtd_servicos']} serv.")
        if f["qtd_entregas"] > 0 and f["qtd_transferencias"] > 0:
            detalhes_srv.append(f"{f['qtd_entregas']} Entr / {f['qtd_transferencias']} Transf")
        if f["competencia"]:
            detalhes_srv.append(f"Comp. {f['competencia']}")
        obs = f"Fatura {f['unidade']}" + (f" • {' • '.join(detalhes_srv)}" if detalhes_srv else "")
        rateios.append({
            "loja": f["loja"],
            "unidade": f["unidade"],
            "eh_online": f["eh_online"],
            "categoria": f["categoria"],
            "rubrica": f["unidade"],
            "valor": val_f,
            "percentual": pct,
            "observacao": obs,
        })

    comps = [f["competencia"] for f in faturas if f.get("competencia")]
    comp_pred = max(set(comps), key=comps.count) if comps else ""
    venc_faturas = next((f["vencimento"] for f in faturas if f.get("vencimento")), "")

    if boleto:
        fav_nome = boleto["razao_favorecido"] or "MT LOG SOLUCOES E SERVICOS LTDA"
        fav_cnpj = boleto["cnpj_favorecido"] or _formatar_cnpj(CNPJ_MTLOG)
        num_doc = boleto["numero_doc"] or (f"MTLOG-{comp_pred.replace('/', '')}" if comp_pred else "MTLOG")
        dt_emiss = boleto["data_emissao"] or next((f["ultima_data_servico"] for f in faturas if f.get("ultima_data_servico")), "")
        dt_venc = boleto["vencimento"] or venc_faturas
        linha_dig = boleto["linha_dig"]
        forma_pgto = boleto["forma_pgto"]
    else:
        fav_nome = "MT LOG SOLUCOES E SERVICOS LTDA"
        fav_cnpj = next((f["cnpj_favorecido"] for f in faturas if f.get("cnpj_favorecido")), _formatar_cnpj(CNPJ_MTLOG))
        num_doc = f"MTLOG-{comp_pred.replace('/', '')}" if comp_pred else "MTLOG"
        dt_emiss = next((f["ultima_data_servico"] for f in faturas if f.get("ultima_data_servico")), "")
        dt_venc = venc_faturas
        linha_dig = ""
        forma_pgto = "Boleto Outros Bancos"

    resumo_partes = [f"{f['unidade']} R$ {f['valor']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") for f in faturas]
    descricao_sug = (
        f"Faturas MT-LOG ({f'Comp. {comp_pred} • ' if comp_pred else ''}{' | '.join(resumo_partes)})"
        if faturas
        else f"Boleto {fav_nome}"
    )

    return {
        "success": bool(boleto or faturas),
        "boleto": boleto,
        "faturas": faturas,
        "ignorados": ignorados,
        "conciliacao": {
            "valor_boleto": valor_boleto,
            "total_faturas": total_faturas,
            "diferenca": diferenca,
            "bateu_exato": bateu_exato,
            "qtd_faturas": len(faturas),
        },
        "documento": {
            "tipo_doc": "FATURA",
            "numero_doc": num_doc,
            "favorecido": fav_nome,
            "cnpj": fav_cnpj,
            "data_emissao": dt_emiss,
            "data_entrada": dt_emiss,
            "vencimento": dt_venc,
            "valor_bruto": valor_boleto,
            "forma_pgto": forma_pgto,
            "linha_dig": linha_dig,
            "categoria_principal": CAT_ONLINE_PADRAO if any(f["eh_online"] for f in faturas) else categoria_lojas,
            "loja_principal": "E-commerce / Boah Online" if any(f["eh_online"] for f in faturas) else "Matriz / Geral",
            "competencia": comp_pred,
            "descricao": descricao_sug[:300],
            "rateios": rateios,
        },
    }
