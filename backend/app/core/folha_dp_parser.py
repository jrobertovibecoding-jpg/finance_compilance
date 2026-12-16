"""
Parser de Folha de Pagamento / Despesas com Pessoal (Domínio Sistemas / DMF)
Lê arquivos .ZIP ou .PDF individuais:
  - Extrato Mensal_*.pdf (Paseo, Barra, Vilas, Horto, MT, SDB, Solar)
  - Relatório de Líquidos_*.pdf (fallback quando não houver Extrato Mensal para a filial)

Extrai por filial/empresa:
  - Competência (MM/AAAA)
  - CNPJ e Razão Social
  - Lista de colaboradores: nome, cpf, liquido, proventos, descontos, fgts
  - Total líquido da filial/empresa
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import unicodedata
import zipfile
from typing import Any

from pypdf import PdfReader

from .colaboradores_filial import resolver_filial_colaborador

_OCR_PAGE_CACHE: dict[tuple[str, int], str] = {}


def _ocr_pagina_pdf(pdf_bytes: bytes, page_idx: int) -> str:
    """Executa OCR (PyMuPDF + Tesseract) em página escaneada sem camada de texto, com cache em memória."""
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    key = (digest, page_idx)
    if key in _OCR_PAGE_CACHE:
        return _OCR_PAGE_CACHE[key]

    texto = ""
    try:
        import fitz  # PyMuPDF
        import pytesseract
        from PIL import Image, ImageOps

        if not shutil.which("tesseract"):
            return ""
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        if 0 <= page_idx < len(doc):
            page = doc[page_idx]
            pix = page.get_pixmap(dpi=250)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            img = ImageOps.autocontrast(img.convert("L"))
            try:
                texto = pytesseract.image_to_string(img, lang="por", config="--psm 6") or ""
            except Exception:
                texto = pytesseract.image_to_string(img, config="--psm 6") or ""
        doc.close()
    except Exception:
        texto = ""

    if len(_OCR_PAGE_CACHE) > 256:
        _OCR_PAGE_CACHE.clear()
    _OCR_PAGE_CACHE[key] = texto
    return texto


def _extrair_texto_paginas_pdf(pdf_bytes: bytes, layout: bool = False) -> list[str]:
    """Extrai texto por página via pypdf; páginas sem texto (CamScanner/imagem) caem em OCR."""
    reader = PdfReader(io.BytesIO(pdf_bytes))
    paginas: list[str] = []
    for idx, p in enumerate(reader.pages):
        try:
            txt = (p.extract_text(extraction_mode="layout") if layout else p.extract_text()) or ""
        except Exception:
            txt = (p.extract_text() or "")
        if len(txt.strip()) < 30:
            ocr_txt = _ocr_pagina_pdf(pdf_bytes, idx)
            if ocr_txt.strip():
                txt = ocr_txt
        paginas.append(txt)
    return paginas


def _extrair_texto_pdf(pdf_bytes: bytes, layout: bool = False) -> str:
    return "\n".join(_extrair_texto_paginas_pdf(pdf_bytes, layout=layout))


FILIAL_POR_CNPJ = {
    "10436619000105": ("LALUA - Matriz", "Boah - Matriz"),
    "10436619000288": ("LALUA - Barra", "Boah - Barra"),
    "10436619000369": ("LALUA - Paseo", "Boah - Paseo"),
    "10436619000440": ("LALUA - Horto", "Boah - Horto"),
    "10436619000520": ("LALUA - Vilas", "Boah - Vilas"),
    "10436619000601": ("LALUA - SDB", "Boah - SDB"),
    "10436619000792": ("LALUA - Horto", "Boah - Horto"),
    "26607445000128": ("SOLAR - Adm", "Solar - Geral"),
}


def _br_float(s: str) -> float:
    try:
        return round(float(str(s).replace(".", "").replace(",", ".").strip()), 2)
    except Exception:
        return 0.0


def _inferir_filial_nome_arquivo(filename: str, cnpj: str) -> tuple[str, str]:
    c_limpo = re.sub(r"\D", "", cnpj or "")
    if c_limpo in FILIAL_POR_CNPJ:
        return FILIAL_POR_CNPJ[c_limpo]
    low = (filename or "").lower()
    if "solar" in low or c_limpo.startswith("26607445"):
        return "SOLAR - Adm", "Solar - Geral"
    if "paseo" in low:
        return "LALUA - Paseo", "Boah - Paseo"
    if "barra" in low:
        return "LALUA - Barra", "Boah - Barra"
    if "vilas" in low:
        return "LALUA - Vilas", "Boah - Vilas"
    if "horto" in low:
        return "LALUA - Horto", "Boah - Horto"
    if "sdb" in low:
        return "LALUA - SDB", "Boah - SDB"
    if "mt" in low or "matriz" in low:
        return "LALUA - Matriz", "Boah - Matriz"
    return "LALUA - Geral", "Geral"


def parse_extrato_mensal_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any]:
    texto_full = _extrair_texto_pdf(pdf_bytes)

    m_comp = re.search(r"Todos\s*\n\s*(\d{2}/\d{4})", texto_full) or re.search(r"Compet[êe]ncia:\s*(\d{2}/\d{4})", texto_full) or re.search(r"(?<!\d/)(\d{2}/20\d{2})", texto_full)
    competencia = m_comp.group(1) if m_comp else ""

    m_cnpj = re.search(r"(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})", texto_full)
    cnpj = m_cnpj.group(1) if m_cnpj else ""

    filial_label, ccusto = _inferir_filial_nome_arquivo(filename, cnpj)
    eh_solar = "solar" in filial_label.lower() or re.sub(r"\D", "", cnpj).startswith("26607445")

    # Cada colaborador no Extrato Mensal começa com:
    # "<codigo> <NOME COMPLETO>Empr.: <data>Adm:<CPF>" (ou Contribuinte)
    pat_inicio = re.compile(
        r"(?:^|\n)\s*(\d{1,5})\s+([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-ZÁÀÃÂÉÊÍÓÔÕÚÇ\s\.\-]+?)Empr\.:\s*\d{2}/\d{2}/\d{4}Adm:(\d{3}\.\d{3}\.\d{3}-\d{2})",
        re.MULTILINE,
    )
    matches = list(pat_inicio.finditer(texto_full))
    colaboradores: list[dict[str, Any]] = []
    vistos_cpf: set[str] = set()

    for idx, m in enumerate(matches):
        ini = m.start()
        fim = matches[idx + 1].start() if idx + 1 < len(matches) else len(texto_full)
        bloco = texto_full[ini:fim]

        nome = re.sub(r"\s+", " ", m.group(2)).strip()
        cpf = re.sub(r"\D", "", m.group(3))

        # Linha ND: 0 Proventos: 2.343,00 Líquido:Descontos: 794,36 Informativa: 528,24 Informativa Dedutora: 0 1.548,64
        m_liq = re.search(
            r"Proventos:\s*([\d\.,]+).*?Descontos:\s*([\d\.,]+).*?Informativa Dedutora:\s*[\d\.,]+\s+([\d\.,]+)",
            bloco,
            re.DOTALL,
        )
        if not m_liq:
            # Fallback: último número monetário na linha ND:
            m_nd = re.search(r"ND:[^\n]+", bloco)
            if m_nd:
                vals = re.findall(r"\d{1,3}(?:\.\d{3})*,\d{2}", m_nd.group(0))
                liquido = _br_float(vals[-1]) if vals else 0.0
                proventos = _br_float(vals[0]) if vals else 0.0
                descontos = _br_float(vals[1]) if len(vals) > 1 else 0.0
            else:
                continue
        else:
            proventos = _br_float(m_liq.group(1))
            descontos = _br_float(m_liq.group(2))
            liquido = _br_float(m_liq.group(3))

        m_fgts = re.search(r"Valor FGTS:\s*([\d\.,]+)", bloco)
        fgts = _br_float(m_fgts.group(1)) if m_fgts else 0.0

        if liquido <= 0:
            continue
        if cpf in vistos_cpf:
            continue
        vistos_cpf.add(cpf)

        colaboradores.append({
            "nome": nome,
            "cpf": cpf,
            "filial": ccusto,
            "proventos": proventos,
            "descontos": descontos,
            "liquido": liquido,
            "fgts": fgts,
        })

    # Também tenta capturar Contribuintes (pró-labore / autônomos) se presentes no bloco final
    total_liq = round(sum(c["liquido"] for c in colaboradores), 2)
    total_fgts = round(sum(c["fgts"] for c in colaboradores), 2)

    return {
        "arquivo": filename,
        "tipo_pdf": "EXTRATO_MENSAL",
        "filial": filial_label,
        "ccusto": ccusto,
        "eh_solar": eh_solar,
        "cnpj": cnpj,
        "competencia": competencia,
        "colaboradores": colaboradores,
        "total_liquido": total_liq,
        "total_fgts": total_fgts,
    }


def _normalizar_valor_ocr_br(s: str) -> float:
    """Converte strings monetárias tolerando pequenas trocas de vírgula/ponto do OCR (ex: 2.049.51 -> 2049.51)."""
    t = re.sub(r"[^\d,\.]", "", str(s or "").strip())
    if not t:
        return 0.0
    if "," in t:
        return _br_float(t)
    m_dec = re.match(r"^([\d\.]+)\.(\d{2})$", t)
    if m_dec:
        inteiro = m_dec.group(1).replace(".", "")
        return round(float(f"{inteiro}.{m_dec.group(2)}"), 2)
    return _br_float(t)


def _extrair_colabs_relatorio_liquidos(txt: str, ccusto: str) -> tuple[list[dict[str, Any]], str]:
    """Extrai colaboradores e eventual Data de Pagamento (ISO) de uma página/bloco do Relatório de Líquidos."""
    lista: list[dict[str, Any]] = []
    datas_pgto: list[str] = []

    for ln in txt.splitlines():
        ln_s = ln.strip()
        if not ln_s:
            continue
        up_s = ln_s.upper()
        if any(k in up_s for k in ("TOTAL DA EMPRESA", "EMPREGADOS:", "ESTAGIÁRIOS:", "ESTAGIARIOS:", "CONTRIBUINTES:", "RELAÇÃO GERAL", "RELACAO GERAL")):
            continue

        m_head = re.match(
            r"^\s*\d{1,4}[\.\-\)]?\s+([A-Za-zÁÀÃÂÉÊÍÓÔÕÚÇáàãâéêíóôõúç][A-Za-zÁÀÃÂÉÊÍÓÔÕÚÇáàãâéêíóôõúç\s\.\-'/]{3,}?)(?=\s+\d|\s+[A-Za-z0-9\.\-]*\d)",
            ln_s,
        )
        if not m_head:
            continue
        nome = re.sub(r"\s+", " ", m_head.group(1)).strip(" /-").upper()
        if any(k in nome for k in ("TOTAL", "EMPREGADOS", "ESTAGIARIO", "CONTRIBUINTE")):
            continue

        resto = ln_s[m_head.end():]
        m_dt_fim = re.search(r"\b(\d{2})/(\d{2})/(20\d{2})\s*$", resto)
        if m_dt_fim:
            datas_pgto.append(f"{m_dt_fim.group(3)}-{m_dt_fim.group(2)}-{m_dt_fim.group(1)}")
        resto_sem_dt = re.sub(r"\s*\d{2}/\d{2}/20\d{2}\s*$", "", resto).strip()

        m_sp = re.search(r"(?:^|\s)(\d{1,3}(?:[\.\s]\d{3})*[,\.]\d{2})\s*$", resto_sem_dt)
        if m_sp:
            val_str = m_sp.group(1)
        else:
            m_dot = re.search(r"(\d[\.\s]\d{3}[,\.]\d{2})\s*$", resto_sem_dt)
            if m_dot:
                val_str = m_dot.group(1)
            else:
                m_nodot = re.search(r"(\d{3}[,\.]\d{2})\s*$", resto_sem_dt) or re.search(r"(\d{1,2}[,\.]\d{2})\s*$", resto_sem_dt)
                val_str = m_nodot.group(1) if m_nodot else ""
        if not val_str:
            continue
        liq = _normalizar_valor_ocr_br(val_str)
        if liq > 0:
            lista.append({
                "nome": nome,
                "cpf": "",
                "filial": ccusto,
                "proventos": liq,
                "descontos": 0.0,
                "liquido": liq,
                "fgts": 0.0,
            })

    if not lista:
        em_bloco = False
        nome_pend = ""
        for ln in txt.splitlines():
            ln_s = ln.strip()
            if not ln_s:
                continue
            up_s = ln_s.upper()
            if up_s.startswith("EMPREGADOS") and ":" not in up_s:
                em_bloco = True
                continue
            if any(k in up_s for k in ("TOTAL DA EMPRESA", "EMPREGADOS:", "SALVADOR,", "LAURO DE FREITAS,")):
                em_bloco = False
                nome_pend = ""
                continue
            if not em_bloco:
                continue
            m_nome_so = re.match(r"^(?:\d{1,4}[\.\-\)]?\s+)?([A-Za-zÁÀÃÂÉÊÍÓÔÕÚÇáàãâéêíóôõúç][A-Za-zÁÀÃÂÉÊÍÓÔÕÚÇáàãâéêíóôõúç\s\.\-'/]{5,})$", ln_s)
            if m_nome_so and not any(k in up_s for k in ("CODIGO", "CÓDIGO", "NOME", "IDENTIDADE", "VALOR", "DATA")):
                nome_pend = re.sub(r"\s+", " ", m_nome_so.group(1)).strip(" /-").upper()
                continue
            if nome_pend:
                m_dt_fim = re.search(r"\b(\d{2})/(\d{2})/(20\d{2})\s*$", ln_s)
                if m_dt_fim:
                    datas_pgto.append(f"{m_dt_fim.group(3)}-{m_dt_fim.group(2)}-{m_dt_fim.group(1)}")
                ln_sem_dt = re.sub(r"\s*\d{2}/\d{2}/20\d{2}\s*$", "", ln_s)
                vals_m = re.findall(r"(?<!\d)\d{1,3}(?:\.\d{3})*[,\.]\d{2}(?!\d)", ln_sem_dt)
                if vals_m:
                    liq = _normalizar_valor_ocr_br(vals_m[-1])
                    if liq > 0:
                        lista.append({
                            "nome": nome_pend,
                            "cpf": "",
                            "filial": ccusto,
                            "proventos": liq,
                            "descontos": 0.0,
                            "liquido": liq,
                            "fgts": 0.0,
                        })
                    nome_pend = ""

    venc_iso = max(set(datas_pgto), key=datas_pgto.count) if datas_pgto else ""
    return lista, venc_iso


def _extrair_cabecalho_liquidos(txt: str, filename: str) -> dict[str, Any]:
    m_comp = re.search(r"Compet[êe]ncia:\s*(\d{2}/\d{4})", txt, re.IGNORECASE)
    competencia = m_comp.group(1) if m_comp else ""
    m_cnpj = re.search(r"(?:CNPJ:\s*)?(\d{2}[\.,]\d{3}[\.,]\d{3}/\d{4}[-\s]?\d{2})", txt, re.IGNORECASE)
    cnpj = m_cnpj.group(1).replace(",", ".").replace(" ", "") if m_cnpj else ""
    m_calc = re.search(r"C[áa]lculo:\s*([^\r\n]+)", txt, re.IGNORECASE)
    calculo = m_calc.group(1).strip() if m_calc else ""
    eh_13 = ("13" in calculo) or ("13O" in _sem_acento_up(txt)) or ("13º" in txt) or ("13" in filename)
    filial_label, ccusto = _inferir_filial_nome_arquivo(filename, cnpj)
    eh_solar = "solar" in filial_label.lower() or "SOLAR SERV" in _sem_acento_up(txt)
    if eh_solar and ccusto == "Geral":
        filial_label, ccusto = "SOLAR - Adm", "Solar - Geral"
    return {
        "competencia": competencia,
        "cnpj": cnpj,
        "eh_13": eh_13,
        "filial": filial_label,
        "ccusto": ccusto,
        "eh_solar": eh_solar,
    }


def parse_relatorio_liquidos_paginas(pdf_bytes: bytes, filename: str = "") -> list[dict[str, Any]]:
    """Lê 'Relação Geral dos Líquidos' (inclusive PDF multi-página / multi-CNPJ escaneado com OCR)."""
    paginas_raw = _extrair_texto_paginas_pdf(pdf_bytes, layout=False)
    paginas_layout = _extrair_texto_paginas_pdf(pdf_bytes, layout=True)

    lotes_por_filial: dict[str, dict[str, Any]] = {}
    ordem_filiais: list[str] = []
    ultimo_meta: dict[str, Any] = _extrair_cabecalho_liquidos("", filename)

    for idx, txt_raw in enumerate(paginas_raw):
        txt_lay = paginas_layout[idx] if idx < len(paginas_layout) else txt_raw
        meta = _extrair_cabecalho_liquidos(txt_raw or txt_lay, filename)
        if not meta["cnpj"] and ultimo_meta.get("cnpj"):
            meta = {**ultimo_meta, **meta, "cnpj": ultimo_meta["cnpj"], "filial": ultimo_meta["filial"], "ccusto": ultimo_meta["ccusto"], "eh_solar": ultimo_meta["eh_solar"]}
        else:
            ultimo_meta = meta

        colabs, venc_iso = _extrair_colabs_relatorio_liquidos(txt_lay, meta["ccusto"])
        if not colabs:
            colabs, venc_iso2 = _extrair_colabs_relatorio_liquidos(txt_raw, meta["ccusto"])
            venc_iso = venc_iso or venc_iso2

        if not colabs:
            continue

        chave_fil = meta["filial"]
        if chave_fil not in lotes_por_filial:
            ordem_filiais.append(chave_fil)
            lotes_por_filial[chave_fil] = {
                "arquivo": filename,
                "tipo_pdf": "RELATORIO_LIQUIDOS",
                "filial": meta["filial"],
                "ccusto": meta["ccusto"],
                "eh_solar": meta["eh_solar"],
                "cnpj": meta["cnpj"],
                "competencia": meta["competencia"],
                "vencimento": venc_iso,
                "colaboradores": [],
                "total_liquido": 0.0,
                "total_fgts": 0.0,
            }
            if meta["eh_13"]:
                lotes_por_filial[chave_fil]["categoria"] = "21416 - 13º Salário"

        lote = lotes_por_filial[chave_fil]
        lote["colaboradores"].extend(colabs)
        if venc_iso and not lote.get("vencimento"):
            lote["vencimento"] = venc_iso
        if meta["competencia"] and not lote.get("competencia"):
            lote["competencia"] = meta["competencia"]
        if meta["eh_13"]:
            lote["categoria"] = "21416 - 13º Salário"
        lote["total_liquido"] = round(sum(c["liquido"] for c in lote["colaboradores"]), 2)

    return [lotes_por_filial[k] for k in ordem_filiais]


def parse_relatorio_liquidos_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any]:
    lotes = parse_relatorio_liquidos_paginas(pdf_bytes, filename)
    if lotes:
        return lotes[0]
    return {
        "arquivo": filename,
        "tipo_pdf": "RELATORIO_LIQUIDOS",
        "filial": _inferir_filial_nome_arquivo(filename, "")[0],
        "ccusto": _inferir_filial_nome_arquivo(filename, "")[1],
        "eh_solar": "solar" in (filename or "").lower(),
        "cnpj": "",
        "competencia": "",
        "vencimento": "",
        "colaboradores": [],
        "total_liquido": 0.0,
        "total_fgts": 0.0,
    }


def _sem_acento_up(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (s or "").strip())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).upper()


BENEFICIARIOS_DP_CONHECIDOS = [
    ("TICKET SERVICOS", "TICKET SERVICOS SA", "47866934000174", "21405 - Alimentação"),
    ("CONSORCIO SALVADOR", "CONSORCIO SALVADOR TRANSCARD", "22267284000110", "21404 - Vale Transporte"),
    ("SALVADOR TRANSCARD", "CONSORCIO SALVADOR TRANSCARD", "22267284000110", "21404 - Vale Transporte"),
    ("METROPASSE", "CONSORCIO METROPASSE", "31872549000108", "21404 - Vale Transporte"),
    ("SST MAIS", "SST MAIS SAUDE E SEGURANCA", "48618124000161", "21414 - Exames Clínicos (Dem/Adm/Per)"),
    ("LAURO DE FREITAS", "SINDICATO DOS EMPREGADOS NO COMERCIO DE LAURO DE FREITAS", "32700213000112", "21417 - Sindicatos"),
    ("32.700.213/0001-12", "SINDICATO DOS EMPREGADOS NO COMERCIO DE LAURO DE FREITAS", "32700213000112", "21417 - Sindicatos"),
    ("SINDECOLF", "SINDICATO DOS EMPREGADOS NO COMERCIO DE LAURO DE FREITAS", "32700213000112", "21417 - Sindicatos"),
    ("15.239.478/0001-46", "SINDICATO DOS EMPREGADOS NO COMERCIO", "15239478000146", "21417 - Sindicatos"),
    ("SINDICATO DOS EMPREGADOS NO COMERCIO", "SINDICATO DOS EMPREGADOS NO COMERCIO", "15239478000146", "21417 - Sindicatos"),
    ("TAXA ASSISTENCIAL", "SINDICATO DOS EMPREGADOS NO COMERCIO", "15239478000146", "21417 - Sindicatos"),
    ("BEM MAIS", "BEM MAIS GESTORA DE BENEFICIOS", "", "21417 - Sindicatos"),
    ("CAIXA ECONOMICA", "CAIXA ECONOMICA FEDERAL (FGTS)", "00360305000104", "21406 - FGTS"),
]


def parse_boleto_dp_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any] | None:
    """Extrai dados de boleto de benefício/DP (Ticket, Salvadorcard, Metropasse, SST Mais, Sindicatos, Bem Mais)."""
    texto = _extrair_texto_pdf(pdf_bytes)
    texto_up = texto.upper()
    texto_norm = _sem_acento_up(texto)

    if "REVERSÃO DE SALDO" in texto_up or "REVERSAO DE SALDO" in texto_up:
        return None

    # 1. Linha digitável (47 dígitos boleto bancário ou 48 dígitos arrecadação)
    m_47 = re.search(r"(\d{5}[\.\s]?\d{5}\s+\d{5}[\.\s]?\d{6}\s+\d{5}[\.\s]?\d{6}\s+\d\s+\d{14})", texto)
    m_48 = re.search(r"(\d{11}[-\s]?\d\s+\d{11}[-\s]?\d\s+\d{11}[-\s]?\d\s+\d{11}[-\s]?\d)", texto)
    linha_dig = ""
    valor = 0.0
    if m_47:
        linha_dig = re.sub(r"\D", "", m_47.group(1))
        if len(linha_dig) == 47:
            valor = round(int(linha_dig[-10:]) / 100.0, 2)
    elif m_48:
        linha_dig = re.sub(r"\D", "", m_48.group(1))

    if valor <= 0:
        m_tot = re.search(r"(?:Total|Valor Cobrado|Valor do Documento|TOTAL DA FATURA)\s*[:\n\r\s]*(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE)
        if m_tot:
            valor = _br_float(m_tot.group(1))
        else:
            vals = [_br_float(v) for v in re.findall(r"(?<!\d)\d{1,3}(?:\.\d{3})*,\d{2}", texto)]
            vals = [v for v in vals if 1.0 <= v < 500000.0]
            if vals:
                valor = max(vals)

    if valor <= 0 and not linha_dig:
        return None

    # 2. Favorecido, CNPJ e Categoria
    favorecido = ""
    cnpj_fav = ""
    categoria = "21418 - Extras"
    for chave, nome_std, cnpj_std, cat_std in BENEFICIARIOS_DP_CONHECIDOS:
        if chave in texto_norm:
            favorecido = nome_std
            cnpj_fav = cnpj_std
            categoria = cat_std
            break
    if not favorecido:
        favorecido = re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE).replace("_", " ").strip()[:80]
    if categoria == "21418 - Extras" and ("13O" in texto_up or "13º" in texto_up or "13°" in filename.upper() or "13º" in filename.upper()):
        categoria = "21416 - 13º Salário"

    # Número do documento e competência comuns em boletos sindicais (TAX202611 / CAS202611 / NOVEMBRO DE 2026)
    m_doc_sind = re.search(r"\b((?:TAX|CAS)\d{4,8})\b", texto_norm)
    numero_doc = m_doc_sind.group(1) if m_doc_sind else ""
    competencia_bol = ""
    meses_map = {
        "JANEIRO": "01", "FEVEREIRO": "02", "MARCO": "03", "ABRIL": "04",
        "MAIO": "05", "JUNHO": "06", "JULHO": "07", "AGOSTO": "08",
        "SETEMBRO": "09", "OUTUBRO": "10", "NOVEMBRO": "11", "DEZEMBRO": "12",
    }
    m_comp_mm = re.search(r"(?<!/)\b(0[1-9]|1[0-2])/(20\d{2})\b", texto)
    m_ext = re.search(
        r"\b(" + "|".join(meses_map.keys()) + r")\s+DE\s+(20\d{2})\b",
        texto_norm,
    )
    if m_ext:
        competencia_bol = f"{meses_map[m_ext.group(1)]}/{m_ext.group(2)}"
    elif m_comp_mm:
        competencia_bol = f"{m_comp_mm.group(1)}/{m_comp_mm.group(2)}"

    # 3. Empresa pagadora (LALUA Filial vs SOLAR)
    cnpjs_texto = [re.sub(r"\D", "", c) for c in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)]
    filial_label, ccusto = "LALUA - Matriz", "Boah - Matriz"
    eh_solar = False
    cnpj_pagador = ""
    for c_t in cnpjs_texto:
        if c_t in FILIAL_POR_CNPJ:
            filial_label, ccusto = FILIAL_POR_CNPJ[c_t]
            cnpj_pagador = c_t
            eh_solar = c_t.startswith("26607445")
            break
    if not cnpj_pagador and ("SOLAR" in texto_up or "SOLAR" in filename.upper()):
        filial_label, ccusto = "SOLAR - Adm", "Solar - Geral"
        eh_solar = True
        cnpj_pagador = "26607445000128"

    # 4. Vencimento
    vencimento_iso = ""
    m_venc = re.search(r"(?:Vencimento|DATA DE VENCIMENTO)\s*[:\n\r\s]*(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    if m_venc:
        d, m_, y = m_venc.group(1).split("/")
        vencimento_iso = f"{y}-{m_}-{d}"
    else:
        datas = re.findall(r"\b(\d{2})/(\d{2})/(20\d{2})\b", texto)
        if datas:
            d, m_, y = datas[-1]
            vencimento_iso = f"{y}-{m_}-{d}"

    # Se o próprio PDF do boleto/fatura tiver uma lista de beneficiários (Nome + Valor), extrai automaticamente
    colabs_extra: list[dict[str, Any]] = []
    _termos_boleto = (
        "TOTAL", "SUBTOTAL", "CNPJ", "CPF", "PAGINA", "EMISSAO", "BOLETO",
        "JUROS", "MULTA", "DESCONTO", "VALOR", "DOCUMENTO", "VENCIMENTO",
        "COBRADO", "PAGAMENTO", "PAGADOR", "CEDENTE", "SACADO", "BENEFICIARIO",
        "NOSSO NUMERO", "AGENCIA", "CARTEIRA", "ESPECIE", "DATA", "SALDO",
    )
    for ln in texto.splitlines():
        ln_s = ln.strip()
        if not ln_s or any(k in ln_s.upper() for k in _termos_boleto):
            continue
        m_lin = re.match(r"^([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-ZÁÀÃÂÉÊÍÓÔÕÚÇa-záàãâéêíóôõúç\s\.]{7,55}?)\s+(?:(\d{3}\.?\d{3}\.?\d{3}-?\d{2})\s+)?(?:R\$\s*)?(\d{1,3}(?:\.\d{3})*,\d{2})\s*$", ln_s)
        if m_lin:
            v_item = _br_float(m_lin.group(3))
            if 10.0 <= v_item < valor + 0.05:
                colabs_extra.append({
                    "nome": re.sub(r"\s+", " ", m_lin.group(1)).strip().upper(),
                    "cpf": re.sub(r"\D", "", m_lin.group(2) or ""),
                    "proventos": v_item,
                    "descontos": 0.0,
                    "liquido": v_item,
                    "fgts": 0.0,
                })

    out_bol = {
        "arquivo": filename,
        "tipo_pdf": "BOLETO_DP",
        "filial": filial_label,
        "ccusto": ccusto,
        "eh_solar": eh_solar,
        "cnpj": cnpj_pagador,
        "favorecido": favorecido,
        "cnpj_favorecido": cnpj_fav,
        "categoria": categoria,
        "forma_pgto": "Boleto Itaú" if linha_dig.startswith("341") else "Boleto Outros Bancos",
        "linha_dig": linha_dig,
        "vencimento": vencimento_iso,
        "competencia": competencia_bol,
        "colaboradores": colabs_extra,
        "total_liquido": valor,
        "total_fgts": 0.0,
    }
    if numero_doc:
        out_bol["numero_doc"] = numero_doc
    return out_bol


def parse_relatorio_movimentos_dp_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any] | None:
    """
    Lê relatório 'MOVIMENTOS' do Domínio/DMF (ex.: Taxa Assistencial CCT por empregado)
    contendo empresa pagadora/CNPJ, competência, rubrica e Total do Empregado.
    """
    texto = _extrair_texto_pdf(pdf_bytes)
    if not texto.strip():
        return None
    texto_norm = _sem_acento_up(texto)

    # Não confundir com o próprio boleto
    if re.search(r"\d{5}[\.\s]?\d{5}\s+\d{5}[\.\s]?\d{6}\s+\d{5}[\.\s]?\d{6}\s+\d\s+\d{14}", texto):
        return None
    if "MOVIMENTOS" not in texto_norm or not (
        "TOTAL DO EMPREGADO" in texto_norm or "TAXA ASSISTENCIAL" in texto_norm or "VALOR CALCULADO" in texto_norm
    ):
        return None

    cnpjs = [re.sub(r"\D", "", c) for c in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)]
    filial_label, ccusto = "LALUA - Matriz", "Boah - Matriz"
    cnpj_pagador = ""
    eh_solar = False
    for c in cnpjs:
        if c in FILIAL_POR_CNPJ:
            filial_label, ccusto = FILIAL_POR_CNPJ[c]
            cnpj_pagador = c
            eh_solar = c.startswith("26607445")
            break
    if not cnpj_pagador:
        filial_label, ccusto = _inferir_filial_nome_arquivo(filename, "")
        eh_solar = "SOLAR" in texto_norm or "SOLAR" in filename.upper()

    m_comp = re.search(r"(?<!/)\b(0[1-9]|1[0-2])/(20\d{2})\b", texto)
    competencia = f"{m_comp.group(1)}/{m_comp.group(2)}" if m_comp else ""

    m_tot_emp = re.search(r"Total\s+da\s+empresa\s*:\s*(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE)
    total_empresa = _br_float(m_tot_emp.group(1)) if m_tot_emp else 0.0

    re_emp_cab = re.compile(r"^\s*\d{1,5}\s*-\s*([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-ZÁÀÃÂÉÊÍÓÔÕÚÇ\s\.\']{4,80}?)\s*$")
    colaboradores: list[dict[str, Any]] = []
    nome_atual = ""
    valor_pendente = 0.0

    def _fechar_empregado():
        nonlocal nome_atual, valor_pendente
        if nome_atual and valor_pendente > 0:
            colaboradores.append({
                "nome": nome_atual,
                "cpf": "",
                "filial": ccusto,
                "proventos": valor_pendente,
                "descontos": 0.0,
                "liquido": valor_pendente,
                "fgts": 0.0,
            })
        nome_atual = ""
        valor_pendente = 0.0

    for ln_raw in texto.splitlines():
        ln = re.sub(r"\s+", " ", ln_raw).strip()
        if not ln:
            continue
        ln_norm = _sem_acento_up(ln)
        if ln_norm.startswith("TOTAL DA EMPRESA"):
            _fechar_empregado()
            break

        m_emp = re_emp_cab.match(ln)
        if m_emp:
            cand = re.sub(r"\s+", " ", m_emp.group(1)).strip().upper()
            if not any(k in cand for k in ("LALUA", "SOLAR", "COMERCIO DE MODAS", "LTDA", "EIRELI", "SERVICOS DE APOIO")):
                _fechar_empregado()
                nome_atual = cand
                continue

        if not nome_atual:
            continue

        m_tot_ind = re.search(r"Total\s+do\s+Empregado\s*:\s*(\d{1,3}(?:\.\d{3})*,\d{2})", ln, re.IGNORECASE)
        if m_tot_ind:
            valor_pendente = _br_float(m_tot_ind.group(1))
            _fechar_empregado()
            continue

        vals_ln = [_br_float(v) for v in re.findall(r"\b\d{1,3}(?:\.\d{3})*,\d{2}\b", ln)]
        if vals_ln and valor_pendente <= 0:
            valor_pendente = vals_ln[0]

    _fechar_empregado()

    if not colaboradores:
        return None

    total_final = total_empresa if total_empresa > 0 else round(sum(c["liquido"] for c in colaboradores), 2)
    return {
        "arquivo": filename,
        "tipo_serv": "SINDICATO",
        "cnpj": cnpj_pagador,
        "filial": filial_label,
        "ccusto": ccusto,
        "eh_solar": eh_solar,
        "competencia": competencia,
        "pedido": "",
        "total": total_final,
        "colaboradores": colaboradores,
    }


def parse_relatorio_beneficios_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any] | None:
    """
    Lê relatórios de apoio do DP (sem boleto/linha digitável) que trazem a lista de funcionários:
      - Ticket Serviços S.A. ('Relatório de Pedidos')
      - Consórcio Salvador / Metropasse ('VT Funcionário' / 'Pedido de Carga')
    """
    texto = _extrair_texto_pdf(pdf_bytes)
    texto_up = texto.upper()

    eh_ticket = "TICKET SERVI" in texto_up and "RELATÓRIO DE PEDIDOS" in texto_up or ("COLABORADORES (" in texto_up and "TICKET" in texto_up)
    eh_vt = "VT FUNCION" in texto_up or "CARTÃO VT" in texto_up or "CARTAO VT" in texto_up
    if not (eh_ticket or eh_vt):
        return None

    cnpjs = [re.sub(r"\D", "", c) for c in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)]
    cnpjs_pag = [c for c in cnpjs if c != "47866934000174"]
    cnpj_pagador = next((c for c in cnpjs_pag if c in FILIAL_POR_CNPJ), cnpjs_pag[0] if cnpjs_pag else "")
    eh_solar = cnpj_pagador.startswith("26607445") or "SOLAR" in texto_up or "SOLAR" in filename.upper()

    colaboradores: list[dict[str, Any]] = []
    if eh_ticket:
        for ln in texto.splitlines():
            m = re.match(
                r"^\s*([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-ZÁÀÃÂÉÊÍÓÔÕÚÇ\s\.\-]+?)\s+\d+\s+(\d{3}\.?\d{3}\.?\d{3}-?\d{2})\s+\d+\s+R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})\s*$",
                ln.strip(),
            )
            if m:
                v = _br_float(m.group(3))
                if v > 0:
                    colaboradores.append({
                        "nome": re.sub(r"\s+", " ", m.group(1)).strip().upper(),
                        "cpf": re.sub(r"\D", "", m.group(2)),
                        "proventos": v,
                        "descontos": 0.0,
                        "liquido": v,
                        "fgts": 0.0,
                    })
        m_ped = re.search(r"N[ºo°]\s*do\s*Pedido:\s*(\d+)", texto, re.IGNORECASE)
        m_tot = re.search(r"Valor total:\s*R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE)
        tipo_serv = "TICKET"
    else:
        # Salvadorcard / Metropasse: blocos iniciam com nº de cartão (12-16 dígitos)
        linhas = [ln.strip() for ln in texto.splitlines() if ln.strip()]
        i = 0
        while i < len(linhas):
            if re.fullmatch(r"\d{10,18}", linhas[i]):
                bloco_vals: list[str] = []
                j = i + 1
                while j < len(linhas) and not re.fullmatch(r"\d{10,18}", linhas[j]):
                    if linhas[j].lower().startswith(("total:", "pedido de carga")):
                        break
                    bloco_vals.append(linhas[j])
                    if re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{2}", linhas[j]):
                        break
                    j += 1
                if bloco_vals and re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{2}", bloco_vals[-1]):
                    v = _br_float(bloco_vals[-1])
                    cpf_parts: list[str] = []
                    nome_partes: list[str] = []
                    for tok in bloco_vals[:-1]:
                        if re.fullmatch(r"[\d\.\-\s]{2,16}", tok) or re.fullmatch(r"T\s*\d+", tok.upper()):
                            cpf_parts.append(re.sub(r"\D", "", tok))
                            continue
                        nome_partes.append(tok)
                    cpf_joined = "".join(cpf_parts)
                    cpf_b = cpf_joined[-11:] if len(cpf_joined) >= 11 else ""
                    nome_raw = " ".join(nome_partes)
                    # Remove "VT Funcionário" mesmo quando quebrado pelo pypdf ("VT Funcion á rio")
                    nome_raw = re.sub(r"\bVT\s*FUNCION\s*[ÁA]?\s*RIO\b", "", nome_raw, flags=re.IGNORECASE)
                    nome_raw = re.sub(r"\s*([ÃÁÉÍÓÚ])\s+", r"\1", nome_raw)  # junta acento solto ex: "PAIX Ã O" -> "PAIXÃO"
                    nome_b = re.sub(r"\s+", " ", nome_raw).strip().upper()
                    if nome_b and v > 0:
                        colaboradores.append({
                            "nome": nome_b,
                            "cpf": cpf_b,
                            "proventos": v,
                            "descontos": 0.0,
                            "liquido": v,
                            "fgts": 0.0,
                        })
                i = j + 1
            else:
                i += 1
        m_ped = re.search(r"Pedido\s*[:\n\r\s]+(\d+)", texto, re.IGNORECASE)
        m_tot = re.search(r"Valor\s*[:\n\r\s]+(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE)
        tipo_serv = "METROPASSE" if "METROPASSE" in texto_up or "METROPASSE" in filename.upper() else "SALVADORCARD"

    if not colaboradores:
        return None

    return {
        "arquivo": filename,
        "tipo_serv": tipo_serv,
        "eh_solar": eh_solar,
        "pedido": m_ped.group(1) if m_ped else "",
        "total": _br_float(m_tot.group(1)) if m_tot else round(sum(c["liquido"] for c in colaboradores), 2),
        "colaboradores": colaboradores,
    }


def parse_reversao_ticket_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any] | None:
    """Extrai comprovante de Reversão de Saldo Ticket (crédito/estorno abatido de outro pedido)."""
    texto = _extrair_texto_pdf(pdf_bytes)
    texto_up = texto.upper()
    if "REVERSÃO DE SALDO" not in texto_up and "REVERSAO DE SALDO" not in texto_up:
        return None

    cnpjs = [re.sub(r"\D", "", c) for c in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)]
    cnpjs_pag = [c for c in cnpjs if c != "47866934000174"]
    cnpj_pag = next((c for c in cnpjs_pag if c in FILIAL_POR_CNPJ), cnpjs_pag[0] if cnpjs_pag else "")
    eh_solar = cnpj_pag.startswith("26607445") or "SOLAR" in texto_up or "SOLAR" in filename.upper()

    m_rev = re.search(r"N[ºo°]\s*da\s*revers[ãa]o:\s*(\d+)", texto, re.IGNORECASE)
    m_val = re.search(r"Valor total revertido:\s*R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE) or re.search(
        r"Valor total solicitado:\s*R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE
    )
    val_rev = _br_float(m_val.group(1)) if m_val else 0.0

    m_colab = re.search(
        r"Colaboradores\s*\(\d+\).*?\n\s*Nome.*?\n\s*([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-Za-záàãâéêíóôõúç\s\.\-]+?)\s+\d{3}\.?\d{3}\.?\d{3}-?\d{2}",
        texto,
        re.IGNORECASE | re.DOTALL,
    )
    colab_nome = re.sub(r"\s+", " ", m_colab.group(1)).strip().upper() if m_colab else ""

    if val_rev <= 0:
        return None
    return {
        "arquivo": filename,
        "numero_reversao": m_rev.group(1) if m_rev else "",
        "eh_solar": eh_solar,
        "valor_revertido": val_rev,
        "colaborador": colab_nome,
    }


def _chave_filial_exames(texto_ou_nome: str) -> str:
    up = (texto_ou_nome or "").upper()
    if "SOLAR" in up:
        return "SOLAR"
    if "BARRA" in up or "APIPEMA" in up:
        return "BARRA"
    if "PASEO" in up:
        return "PASEO"
    if "VILAS" in up:
        return "VILAS"
    if "HORTO" in up:
        return "HORTO"
    if "MATRIZ" in up:
        return "MATRIZ"
    if "LALUA" in up:
        return "LALUA"
    return ""


def parse_fatura_soc_exames_pdf(pdf_bytes: bytes, filename: str = "") -> dict[str, Any] | None:
    """Lê Relatórios de Fatura do sistema SOC (Exames Clínicos Ocupacionais)."""
    texto = _extrair_texto_pdf(pdf_bytes)
    texto_up = texto.upper()

    eh_soc = (
        "SISTEMA.SOC.COM.BR" in texto_up
        or "SOC (REL053R)" in texto_up
        or (("AVALIAÇÃO CLINICA OCUPACIONAL" in texto_up or "AVALIACAO CLINICA OCUPACIONAL" in texto_up) and "EXAMES" in texto_up)
    )
    if not eh_soc:
        return None

    m_unid = re.search(r"Unidade\s*-\s*([^\n]+)", texto, re.IGNORECASE)
    fonte_filial = " ".join([filename or "", m_unid.group(1) if m_unid else "", texto[-400:]])
    chave_filial = _chave_filial_exames(fonte_filial)

    m_tot = re.search(r"Total\s+R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})", texto, re.IGNORECASE)
    valor_total = _br_float(m_tot.group(1)) if m_tot else 0.0
    if valor_total <= 0:
        return None

    m_venc = re.search(r"EXAMES\s+(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    vencimento_iso = ""
    if m_venc:
        d, m_, y = m_venc.group(1).split("/")
        vencimento_iso = f"{y}-{m_}-{d}"

    # Extrai colaboradores do bloco entre "Vl.Cobrar" e "Número de Funcionários"
    m_bloco = re.search(r"Vl\.Cobrar(?:[^\n]*)\n([\s\S]*?)N[úu]mero de Funcion[áa]rios", texto, re.IGNORECASE)
    texto_funcs = re.sub(r"\s+", " ", m_bloco.group(1)).strip() if m_bloco else ""

    pat_exame = re.compile(
        r"(?:ADMINISTRATIVO|OPERACIONAL|VENDAS|FINANCEIRO|COMERCIAL|RH|LOJA|GER[ÊE]NCIA|ESTOQUE|PRODU[ÇC][ÃA]O|LOG[ÍI]STICA|ATENDIMENTO)\s+"
        r"([A-ZÁÀÃÂÉÊÍÓÔÕÚÇ][A-ZÁÀÃÂÉÊÍÓÔÕÚÇa-záàãâéêíóôõúç\s\.\-]+?)\s+"
        r"\d{2,4}\s*-\s*.*?(?:Adm|Dem|Per|Mud|Ret)\s*(\d{2}/\d{2}/20\d{2})\s*R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})",
        re.IGNORECASE,
    )

    agrupado: dict[str, dict[str, Any]] = {}
    competencias: list[str] = []
    for mx in pat_exame.finditer(texto_funcs):
        nome_col = re.sub(r"\s+", " ", mx.group(1)).strip().upper()
        dt_exame = mx.group(2)
        val_ex = _br_float(mx.group(3))
        competencias.append(dt_exame[3:])
        if nome_col in agrupado:
            agrupado[nome_col]["proventos"] = round(agrupado[nome_col]["proventos"] + val_ex, 2)
            agrupado[nome_col]["liquido"] = round(agrupado[nome_col]["liquido"] + val_ex, 2)
        else:
            agrupado[nome_col] = {
                "nome": nome_col,
                "cpf": "",
                "proventos": val_ex,
                "descontos": 0.0,
                "liquido": val_ex,
                "fgts": 0.0,
            }

    colaboradores = list(agrupado.values())

    mapa_filiais_soc = {
        "SOLAR": ("SOLAR - Adm", "Solar - Geral", True, "26607445000128"),
        "BARRA": ("LALUA - Barra", "Boah - Barra", False, "10436619000288"),
        "PASEO": ("LALUA - Paseo", "Boah - Paseo", False, "10436619000369"),
        "VILAS": ("LALUA - Vilas", "Boah - Vilas", False, "10436619000520"),
        "HORTO": ("LALUA - Horto", "Boah - Horto", False, "10436619000440"),
        "MATRIZ": ("LALUA - Matriz", "Boah - Matriz", False, "10436619000105"),
    }
    if chave_filial in mapa_filiais_soc:
        filial_label, ccusto, eh_solar, cnpj_pag = mapa_filiais_soc[chave_filial]
    else:
        # LALUA sem sufixo (ex.: RELATORIO DE FATURA- LALUA.pdf): resolve pela maioria dos colaboradores
        votos: dict[str, int] = {}
        for col in colaboradores:
            fil_c = resolver_filial_colaborador(col["nome"], fallback="Boah - SDB")
            votos[fil_c] = votos.get(fil_c, 0) + 1
        ccusto = max(votos.items(), key=lambda kv: kv[1])[0] if votos else "Boah - SDB"
        mapa_cc = {
            "Boah - Barra": ("LALUA - Barra", "10436619000288", False),
            "Boah - Paseo": ("LALUA - Paseo", "10436619000369", False),
            "Boah - Horto": ("LALUA - Horto", "10436619000440", False),
            "Boah - Vilas": ("LALUA - Vilas", "10436619000520", False),
            "Boah - SDB": ("LALUA - SDB", "10436619000601", False),
            "Boah - Matriz": ("LALUA - Matriz", "10436619000105", False),
            "Solar - Geral": ("SOLAR - Adm", "26607445000128", True),
        }
        filial_label, cnpj_pag, eh_solar = mapa_cc.get(ccusto, ("LALUA - SDB", "10436619000601", False))
        if not chave_filial:
            chave_filial = "LALUA"

    fb_fil = "Solar - Geral" if eh_solar else ccusto
    for col in colaboradores:
        if eh_solar or chave_filial in mapa_filiais_soc:
            col["filial"] = fb_fil
        else:
            col["filial"] = resolver_filial_colaborador(col["nome"], fallback=fb_fil)

    competencia = competencias[0] if competencias else ""

    return {
        "arquivo": filename,
        "tipo_pdf": "BOLETO_DP",
        "subtipo_dp": "EXAMES_SOC",
        "_chave_filial_soc": chave_filial,
        "filial": filial_label,
        "ccusto": ccusto,
        "eh_solar": eh_solar,
        "cnpj": cnpj_pag,
        "favorecido": "SST MAIS SAUDE E SEGURANCA",
        "cnpj_favorecido": "48618124000161",
        "categoria": "21414 - Exames Clínicos (Dem/Adm/Per)",
        "forma_pgto": "PIX Chave CNPJ",
        "pix_chave": "48618124000161",
        "linha_dig": "",
        "vencimento": vencimento_iso,
        "competencia": competencia,
        "colaboradores": colaboradores,
        "total_liquido": valor_total,
        "total_fgts": 0.0,
    }


def parse_pacote_folha_dp(raw_bytes: bytes, filename: str) -> list[dict[str, Any]]:
    """
    Recebe um .ZIP (com PDFs de Folha OU Boletos + Relatórios de Transporte/Alimentação + Exames SOC + NFs)
    ou um único .PDF. Associa automaticamente relatórios/reversões/NFs aos respectivos boletos e faturas.
    """
    extratos: dict[str, dict[str, Any]] = {}
    liquidos_fb: dict[str, dict[str, Any]] = {}
    boletos_dp: list[dict[str, Any]] = []
    relatorios_apoio: list[dict[str, Any]] = []
    reversoes_ticket: list[dict[str, Any]] = []
    nfs_escaneadas: list[dict[str, str]] = []

    def _processar_pdf(b: bytes, fname: str):
        low = fname.lower()
        if "extrato" in low:
            res = parse_extrato_mensal_pdf(b, fname)
            if res["colaboradores"]:
                extratos[res["filial"]] = res
                return
        if "liquido" in low or "líquido" in low:
            lotes_liq = parse_relatorio_liquidos_paginas(b, fname)
            if lotes_liq:
                for res in lotes_liq:
                    liquidos_fb[res["filial"]] = res
                return
        # Tenta Extrato / Líquidos primeiro
        res = parse_extrato_mensal_pdf(b, fname)
        if res["colaboradores"]:
            extratos[res["filial"]] = res
            return
        lotes_liq2 = parse_relatorio_liquidos_paginas(b, fname)
        if lotes_liq2:
            for res2 in lotes_liq2:
                liquidos_fb[res2["filial"]] = res2
            return
        # Reversão de saldo Ticket (não é boleto a pagar; vira obs_credito no boleto correspondente)
        rev = parse_reversao_ticket_pdf(b, fname)
        if rev:
            reversoes_ticket.append(rev)
            return
        # Relatório de Fatura SOC (Exames Clínicos Ocupacionais)
        soc = parse_fatura_soc_exames_pdf(b, fname)
        if soc:
            boletos_dp.append(soc)
            return
        # Verifica se é relatório de apoio (Ticket / Salvadorcard / Metropasse / Movimentos Sindicais) antes de tratar como boleto
        mov = parse_relatorio_movimentos_dp_pdf(b, fname)
        if mov:
            relatorios_apoio.append(mov)
            return
        rel = parse_relatorio_beneficios_pdf(b, fname)
        if rel:
            relatorios_apoio.append(rel)
            return
        bol = parse_boleto_dp_pdf(b, fname)
        if bol:
            m_ped_arq = re.search(r"Boleto_Pedido_(\d+)", fname, re.IGNORECASE)
            if m_ped_arq:
                bol["numero_doc"] = f"PED-{m_ped_arq.group(1)}"
            boletos_dp.append(bol)
            return

        # PDF escaneado sem texto (ex: NF-14.651 BARRA.pdf, NF 14735.pdf)
        m_nf = re.match(r"^\s*NF[\s\-\.]*(\d+(?:\.\d+)?)\b", os.path.basename(fname), re.IGNORECASE)
        if m_nf:
            nf_num = re.sub(r"\D", "", m_nf.group(1))
            nfs_escaneadas.append({
                "arquivo": fname,
                "nf_num": nf_num,
                "chave_filial": _chave_filial_exames(fname),
            })

    if filename.lower().endswith(".zip") or raw_bytes[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            for nome in sorted(zf.namelist()):
                if nome.lower().endswith(".pdf") and not nome.startswith("__MACOSX"):
                    _processar_pdf(zf.read(nome), nome)
    else:
        _processar_pdf(raw_bytes, filename)

    # Casa cada relatório de apoio (lista de beneficiários) ao boleto correspondente
    for rel in relatorios_apoio:
        melhor_bol = None
        for bol in boletos_dp:
            if bol["eh_solar"] != rel["eh_solar"]:
                continue
            fav_up = (bol.get("favorecido") or "").upper()
            cat_up = (bol.get("categoria") or "").upper()
            mesmo_serv = (
                (rel["tipo_serv"] == "TICKET" and "TICKET" in fav_up)
                or (rel["tipo_serv"] == "METROPASSE" and "METROPASSE" in fav_up)
                or (rel["tipo_serv"] == "SALVADORCARD" and ("SALVADOR" in fav_up or "TRANSCARD" in fav_up))
                or (rel["tipo_serv"] == "SINDICATO" and ("21417" in cat_up or "SINDICATO" in fav_up or "SINDECOLF" in fav_up or "BEM MAIS" in fav_up))
            )
            if not mesmo_serv:
                continue
            if rel["tipo_serv"] == "SINDICATO":
                mesmo_cnpj = bool(rel.get("cnpj") and bol.get("cnpj") and rel["cnpj"] == bol["cnpj"])
                bate_valor = abs(bol["total_liquido"] - rel["total"]) < 0.10
                if mesmo_cnpj and bate_valor:
                    melhor_bol = bol
                    break
                if bate_valor and (melhor_bol is None or not bol.get("colaboradores")):
                    melhor_bol = bol
                continue
            if rel["pedido"] and rel["pedido"] in bol["arquivo"]:
                melhor_bol = bol
                break
            if abs(bol["total_liquido"] - rel["total"]) < 0.10:
                melhor_bol = bol
                break
            if melhor_bol is None:
                melhor_bol = bol
        if melhor_bol is not None:
            fb_fil = "Solar - Geral" if melhor_bol["eh_solar"] else (rel.get("ccusto") or "A Classificar")
            for c in rel["colaboradores"]:
                if melhor_bol["eh_solar"]:
                    c["filial"] = "Solar - Geral"
                elif not c.get("filial"):
                    c["filial"] = resolver_filial_colaborador(c["nome"], fallback=fb_fil)
            melhor_bol["colaboradores"] = rel["colaboradores"]
            if rel.get("competencia") and not melhor_bol.get("competencia"):
                melhor_bol["competencia"] = rel["competencia"]
            if rel.get("ccusto") and (melhor_bol.get("ccusto") == "Boah - Matriz" or rel.get("cnpj") == melhor_bol.get("cnpj")):
                melhor_bol["filial"] = rel.get("filial") or melhor_bol["filial"]
                melhor_bol["ccusto"] = rel["ccusto"]
            elif not melhor_bol["eh_solar"] and melhor_bol.get("ccusto") == "Boah - Matriz":
                fils_dist = {c.get("filial") for c in rel["colaboradores"] if c.get("filial") and c.get("filial") != "A Classificar"}
                if len(fils_dist) == 1:
                    unica_fil = next(iter(fils_dist))
                    melhor_bol["ccusto"] = unica_fil

    # Vincula reversões de saldo Ticket como observação de crédito no boleto descontado
    for rev in reversoes_ticket:
        for bol in boletos_dp:
            if bol["eh_solar"] != rev["eh_solar"] or "TICKET" not in (bol.get("favorecido") or "").upper():
                continue
            soma_colabs = round(sum(float(c.get("liquido") or 0) for c in bol.get("colaboradores", [])), 2)
            if soma_colabs > 0 and abs((soma_colabs - rev["valor_revertido"]) - float(bol.get("total_liquido") or 0)) < 0.10:
                bol["obs_credito"] = (
                    f"Reversão Ticket nº {rev['numero_reversao'] or '-'} "
                    f"({rev['colaborador'] or 'Saldo'}): -R$ {rev['valor_revertido']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                    + f" abatido de R$ {soma_colabs:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                )
                break

    # Vincula NFs escaneadas (NF-14.651 BARRA.pdf, NF 14735.pdf) às faturas SOC de exames
    faturas_soc = [b for b in boletos_dp if b.get("subtipo_dp") == "EXAMES_SOC"]
    for nf in nfs_escaneadas:
        alvo = None
        if nf["chave_filial"]:
            alvo = next((f for f in faturas_soc if f.get("_chave_filial_soc") == nf["chave_filial"] and not f.get("arquivo_nf")), None)
        if not alvo and not nf["chave_filial"]:
            alvo = next((f for f in faturas_soc if f.get("_chave_filial_soc") == "SOLAR" and not f.get("arquivo_nf")), None)
        if alvo:
            alvo["numero_doc"] = f"NF-{nf['nf_num']}"
            alvo["arquivo_nf"] = nf["arquivo"]

    for b in boletos_dp:
        b.pop("_chave_filial_soc", None)

    resultado = list(extratos.values())
    for fil, res in liquidos_fb.items():
        if fil not in extratos:
            resultado.append(res)
    resultado.extend(boletos_dp)

    resultado.sort(key=lambda x: (1 if x["eh_solar"] else 0, x["tipo_pdf"], x["filial"]))
    return resultado
