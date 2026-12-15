"""
Motor de Leitura de Guias de Retenção (DARF SENDA 1708/5952, DAM ISS, INSS, IBS/CBS)
e Associação Automática com Despesas / Retenções Lançadas (titulo_impostos).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import io
import re
from typing import Any, Optional

from pypdf import PdfReader

MESES_EXTENSO = {
    "janeiro": "01",
    "fevereiro": "02",
    "marco": "03",
    "março": "03",
    "abril": "04",
    "maio": "05",
    "junho": "06",
    "julho": "07",
    "agosto": "08",
    "setembro": "09",
    "outubro": "10",
    "novembro": "11",
    "dezembro": "12",
}

# Mapeamento Código de Receita (4 ou 6 dígitos) -> Tipos de TituloImposto compatíveis
MAPA_RECEITA_IMPOSTOS: dict[str, tuple[str, list[str]]] = {
    "1708": ("DARF IRRF (1708)", ["IRRF", "IR"]),
    "0561": ("DARF IRRF Folha (0561)", ["IRRF", "IR"]),
    "0588": ("DARF IRRF Autônomo (0588)", ["IRRF", "IR"]),
    "3208": ("DARF IRRF Aluguel (3208)", ["IRRF", "IR"]),
    "8045": ("DARF IRRF Comissões (8045)", ["IRRF", "IR"]),
    "5952": ("DARF CRF/PCC (5952)", ["PCC", "CRF", "PIS", "COFINS", "CSLL"]),
    "5960": ("DARF COFINS Retido (5960)", ["COFINS"]),
    "5979": ("DARF PIS Retido (5979)", ["PIS"]),
    "5987": ("DARF CSLL Retido (5987)", ["CSLL"]),
    "1162": ("DARF INSS Retido (1162)", ["INSS"]),
    "2631": ("GPS/DARF INSS Retido (2631)", ["INSS"]),
    "ISS": ("DAM ISS Retido", ["ISS", "ISS_RETIDO", "ISSQN"]),
    "IBS": ("Guia IBS (Reforma 2026)", ["IBS"]),
    "CBS": ("Guia CBS (Reforma 2026)", ["CBS"]),
}


def _d(val: Any) -> Decimal:
    if val is None or val == "":
        return Decimal("0.00")
    if isinstance(val, Decimal):
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    s = str(val).strip().replace("R$", "").strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return Decimal(s).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        return Decimal("0.00")


def _valor_arrecadacao_48(digs48: str) -> Optional[Decimal]:
    if len(digs48) != 48 or not digs48.startswith("8"):
        return None
    cod44 = digs48[0:11] + digs48[12:23] + digs48[24:35] + digs48[36:47]
    if len(cod44) != 44 or cod44[2] not in ("6", "7", "8", "9"):
        return None
    try:
        cent = int(cod44[4:15])
        if cent <= 0:
            return None
        return (Decimal(cent) / Decimal("100")).quantize(Decimal("0.01"))
    except Exception:
        return None


def extrair_texto_pdf_guia(pdf_bytes: bytes) -> str:
    texto = ""
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
        texto = "\n".join((pg.extract_text() or "") for pg in reader.pages[:4])
    except Exception:
        texto = ""
    if len(texto.strip()) < 20:
        try:
            from .gnre_engine import _extrair_texto_pdf_bruto
            bruto = _extrair_texto_pdf_bruto(pdf_bytes)
            if bruto and len(bruto.strip()) > len(texto.strip()):
                texto = bruto
        except Exception:
            pass
    return texto


def parse_guia_retencao_texto(texto: str, nome_arquivo: str = "") -> dict[str, Any]:
    """Interpreta texto extraído de DARF SENDA (1708, 5952, etc.), DAM ISS, INSS ou guia IBS/CBS."""
    txt = texto or ""
    up = txt.upper()

    # 1. Linha digitável de arrecadação (48 dígitos iniciada por 8)
    linha_dig = None
    for cand in re.findall(r"(?:8\d{10}[\s\-]?\d[\s\-]*\d{11}[\s\-]?\d[\s\-]*\d{11}[\s\-]?\d[\s\-]*\d{11}[\s\-]?\d)", txt):
        so = re.sub(r"\D", "", cand)
        if len(so) == 48 and so.startswith("8"):
            linha_dig = so
            break
    if not linha_dig:
        for cand in re.findall(r"(?:\d[\d\.\-\s]{46,62}\d)", txt):
            so = re.sub(r"\D", "", cand)
            if len(so) == 48 and so.startswith("8"):
                linha_dig = so
                break

    # 2. Valor total (prioriza código de barras 48d exato; fallback texto)
    valor_total = _valor_arrecadacao_48(linha_dig) if linha_dig else None
    if not valor_total:
        m_val = re.search(
            r"(?:valor\s+total\s+do\s+documento|totais|valor\s+a\s+pagar|valor\s*:)[^\d]{0,35}((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})",
            txt,
            re.IGNORECASE,
        )
        if m_val:
            valor_total = _d(m_val.group(1))

    # 3. Código de Receita (ex.: 5952, 1708, 0561, 1162, ISS, IBS, CBS)
    codigo_receita = ""
    denominacao = ""
    # Padrão DARF SENDA: linha começando com 4 dígitos + denominação
    m_comp = re.search(r"\b(1708|5952|0561|0588|3208|8045|5960|5979|5987|1162|2631)\b\s+([A-Z0-9\s\-\/\.,]{5,80})", up)
    if m_comp:
        codigo_receita = m_comp.group(1)
        denominacao = re.sub(r"\s+", " ", m_comp.group(2)).strip()[:90]
    else:
        for cod_conhecido in ("5952", "1708", "0561", "0588", "3208", "8045", "5960", "5979", "5987", "1162", "2631"):
            if re.search(rf"\b{cod_conhecido}\d{{0,2}}\b", up):
                codigo_receita = cod_conhecido
                break

    tipo_guia = "DARF"
    if not codigo_receita:
        if "IBS" in up and "CBS" not in up:
            codigo_receita = "IBS"
            tipo_guia = "GUIA_IBS"
        elif "CBS" in up:
            codigo_receita = "CBS"
            tipo_guia = "GUIA_CBS"
        elif any(k in up for k in ("ISSQN", "ISS RETIDO", "DAM", "PREFEITURA", "SECRETARIA MUNICIPAL")):
            codigo_receita = "ISS"
            tipo_guia = "DAM_ISS"
        elif "INSS" in up or "PREVIDENCIA" in up or "GPS" in up:
            codigo_receita = "1162"
            tipo_guia = "DARF_INSS"

    rotulo_rec, tipos_imposto = MAPA_RECEITA_IMPOSTOS.get(
        codigo_receita, (f"Guia Tributária ({codigo_receita or 'OUTROS'})", [codigo_receita] if codigo_receita else [])
    )

    # 4. Período de Apuração (ex.: "novembro/2026" ou "PA:11/2026")
    periodo_apuracao = ""
    m_pa_num = re.search(r"PA\s*[:\-]?\s*(\d{2})/(\d{4})", txt, re.IGNORECASE)
    if m_pa_num:
        periodo_apuracao = f"{m_pa_num.group(2)}-{m_pa_num.group(1)}"
    else:
        for mes_nome, mes_num in MESES_EXTENSO.items():
            m_ext = re.search(rf"\b{mes_nome}\s*/\s*(\d{{4}})\b", txt, re.IGNORECASE)
            if m_ext:
                periodo_apuracao = f"{m_ext.group(1)}-{mes_num}"
                break

    # 5. Data de Vencimento ("Pagar este documento até 18/12/2026" ou "Vencimento: 18/12/2026")
    dt_vencimento = ""
    m_venc = re.search(
        r"(?:pagar\s+(?:este\s+documento\s+)?at[eé]|data\s+de\s+vencimento|vencimento)\s*[:\-]?\s*(\d{2})/(\d{2})/(\d{4})",
        txt,
        re.IGNORECASE,
    )
    if m_venc:
        dt_vencimento = f"{m_venc.group(3)}-{m_venc.group(2)}-{m_venc.group(1)}"

    # 6. Número do Documento (ex.: 07.16.26348.2836951-1) e Recibo Declaração
    numero_doc = ""
    m_doc = re.search(r"\b(\d{2}\.\d{2}\.\d{5}\.\d{7}\-\d)\b", txt)
    if m_doc:
        numero_doc = m_doc.group(1)
    else:
        m_doc2 = re.search(r"n[úu]mero\s*(?:do\s*documento)?\s*[:\-]?\s*([0-9\.\-\/]{6,30})", txt, re.IGNORECASE)
        if m_doc2:
            numero_doc = m_doc2.group(1).strip()

    numero_recibo = ""
    m_rec = re.search(r"recibo\s+declara[çc][aã]o\s*[:\-]?\s*(\d{6,25})", txt, re.IGNORECASE)
    if m_rec:
        numero_recibo = m_rec.group(1)

    cnpj = ""
    m_cnpj = re.search(r"\b(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})\b", txt)
    if m_cnpj:
        cnpj = re.sub(r"\D", "", m_cnpj.group(1))

    return {
        "arquivo": nome_arquivo,
        "tipo_guia": tipo_guia,
        "codigo_receita": codigo_receita,
        "rotulo_receita": rotulo_rec,
        "denominacao": denominacao or rotulo_rec,
        "tipos_imposto": tipos_imposto,
        "periodo_apuracao": periodo_apuracao,
        "dt_vencimento": dt_vencimento,
        "numero_documento": numero_doc,
        "numero_recibo": numero_recibo,
        "cnpj_contribuinte": cnpj,
        "linha_digitavel": linha_dig,
        "valor_total": float(valor_total or Decimal("0.00")),
    }


def parse_guia_retencao_pdf(pdf_bytes: bytes, nome_arquivo: str = "") -> dict[str, Any]:
    texto = extrair_texto_pdf_guia(pdf_bytes)
    return parse_guia_retencao_texto(texto, nome_arquivo=nome_arquivo)


def _subset_sum_exato(itens: list[dict[str, Any]], alvo_cent: int, tol_cent: int = 5) -> Optional[list[dict[str, Any]]]:
    """Encontra um subconjunto de retenções cuja soma bate com o valor da guia (até 18 candidatas)."""
    pool = itens[:18]
    n = len(pool)
    vals = [int(round(float(it["valor"]) * 100)) for it in pool]

    melhor: Optional[list[int]] = None
    melhor_dif = tol_cent + 1

    def _dfs(idx: int, soma: int, escolhidos: list[int]) -> None:
        nonlocal melhor, melhor_dif
        if escolhidos:
            dif = abs(soma - alvo_cent)
            if dif <= tol_cent and dif < melhor_dif:
                melhor_dif = dif
                melhor = list(escolhidos)
                if dif == 0:
                    return
        if idx >= n or soma > alvo_cent + tol_cent or melhor_dif == 0:
            return
        escolhidos.append(idx)
        _dfs(idx + 1, soma + vals[idx], escolhidos)
        escolhidos.pop()
        if melhor_dif == 0:
            return
        _dfs(idx + 1, soma, escolhidos)

    _dfs(0, 0, [])
    if melhor is None:
        return None
    return [pool[i] for i in melhor]


def associar_guia_a_retencoes(
    guia: dict[str, Any],
    retencoes_abertas: list[dict[str, Any]],
    tolerancia: float = 0.05,
) -> dict[str, Any]:
    """
    Cruza uma guia (ex.: DARF 5952 R$ 129,88 PA 2026-11) contra as retenções provisionadas
    em `titulo_impostos`, retornando o casamento automático com as NFs/fornecedores.
    """
    alvo = round(float(guia.get("valor_total") or 0.0), 2)
    tipos_aceitos = {t.upper() for t in (guia.get("tipos_imposto") or [])}
    pa = (guia.get("periodo_apuracao") or "").strip()

    # Filtra por tipo de imposto compatível
    cands_tipo = [
        r for r in retencoes_abertas
        if not tipos_aceitos or str(r.get("tipo") or "").upper() in tipos_aceitos
    ]
    # Prioriza competência (PA) idêntica à emissão da NF
    cands_pa = [r for r in cands_tipo if pa and str(r.get("competencia") or "").startswith(pa)]
    pool = cands_pa if cands_pa else cands_tipo

    if alvo <= 0 or not pool:
        return {
            "status_match": "SEM_VINCULO",
            "retencoes_vinculadas": [],
            "soma_vinculada": 0.0,
            "diferenca": alvo,
            "criterio": "Nenhuma retenção compatível em aberto encontrada.",
        }

    # Estratégia 1: Soma integral de todas as retenções do período (caso padrão mensal da contabilidade)
    soma_pool = round(sum(float(r["valor"]) for r in pool), 2)
    if abs(soma_pool - alvo) <= tolerancia:
        return {
            "status_match": "EXATO",
            "retencoes_vinculadas": pool,
            "soma_vinculada": soma_pool,
            "diferenca": round(alvo - soma_pool, 2),
            "criterio": f"Soma exata das retenções de {pa or 'aberto'} ({len(pool)} item(ns)).",
        }

    # Estratégia 2: Soma agrupada por NF (ex.: PIS + COFINS + CSLL de uma única NF 5929 = 129,88)
    por_titulo: dict[str, list[dict[str, Any]]] = {}
    for r in pool:
        por_titulo.setdefault(str(r["titulo_id"]), []).append(r)
    for tid, grp in por_titulo.items():
        s_grp = round(sum(float(x["valor"]) for x in grp), 2)
        if abs(s_grp - alvo) <= tolerancia:
            return {
                "status_match": "EXATO",
                "retencoes_vinculadas": grp,
                "soma_vinculada": s_grp,
                "diferenca": round(alvo - s_grp, 2),
                "criterio": f"Match exato por NF ({grp[0].get('numero_documento') or tid}).",
            }

    # Estratégia 3: Subset sum exato (subconjunto de NFs/retenções que fecham o valor da guia)
    sub = _subset_sum_exato(pool, int(round(alvo * 100)), tol_cent=int(round(tolerancia * 100)))
    if sub:
        s_sub = round(sum(float(x["valor"]) for x in sub), 2)
        return {
            "status_match": "EXATO",
            "retencoes_vinculadas": sub,
            "soma_vinculada": s_sub,
            "diferenca": round(alvo - s_sub, 2),
            "criterio": f"Combinação exata de {len(sub)} retenção(ões) compatíveis.",
        }

    # Fallback: retorna candidatas do período como sugestão parcial
    return {
        "status_match": "PARCIAL",
        "retencoes_vinculadas": pool[:10],
        "soma_vinculada": round(sum(float(x["valor"]) for x in pool[:10]), 2),
        "diferenca": round(alvo - soma_pool, 2),
        "criterio": f"Diferença de R$ {alvo - soma_pool:+.2f} vs retenções em aberto ({len(pool)} item(ns)).",
    }


def parse_encargos_folha_texto(texto: str, nome_arquivo: str = "") -> dict[str, Any]:
    """
    Lê PDFs da contabilidade de Encargos da Folha:
      - GFD (Guia do FGTS Digital): identificador, competência, vencimento, PIX EMV, Total FGTS e Total Consignado
      - Detalhe Consignado GFD: extrai colaboradores e valores agrupados por nome
      - DARF DCTFWeb (INSS + Terceiros + IRRF 0561): nº doc, recibo, linha digitável 48d e composição (Segurados, Patronal/RAT, Terceiros, IRRF 0561)
    """
    txt = texto or ""
    up = txt.upper()
    out: dict[str, Any] = {"arquivo": nome_arquivo, "tipo_detectado": "DESCONHECIDO"}

    # Competência (11/2026 ou novembro/2026)
    m_comp = re.search(r"(?:compet[eê]ncia|comp\.?\s*apura[çc][aã]o|PA)\s*[:\-]?\s*(\d{2}/\d{4})", txt, re.IGNORECASE)
    if m_comp:
        out["competencia"] = m_comp.group(1)
    else:
        for mes_nome, mes_num in MESES_EXTENSO.items():
            m_ext = re.search(rf"\b{mes_nome}\s*/\s*(\d{{4}})\b", txt, re.IGNORECASE)
            if m_ext:
                out["competencia"] = f"{mes_num}/{m_ext.group(1)}"
                break

    # Vencimento
    m_venc = re.search(
        r"(?:pagar\s+(?:este\s+documento\s+)?at[eé]|vencimento(?:\s+da\s+guia)?|data\s+de\s+vencimento)\s*[:\-]?\s*(\d{2})/(\d{2})/(\d{4})",
        txt,
        re.IGNORECASE,
    )
    if m_venc:
        out["dt_vencimento"] = f"{m_venc.group(3)}-{m_venc.group(2)}-{m_venc.group(1)}"

    # 1) GFD — Guia do FGTS Digital ou Detalhe de Consignado
    if "FGTS DIGITAL" in up or "GFD" in up or "CONSIGNADO" in up:
        out["tipo_detectado"] = "GFD"
        m_id = re.search(r"(?:identificador|n[úu]mero\s+da\s+guia)\s*[:\-]?\s*(\d{10,20}\-\d)", txt, re.IGNORECASE)
        if m_id:
            out["gfd_doc"] = m_id.group(1)
        m_pix = re.search(r"(000201[0-9A-Za-z\.\-\s\/]{30,}6304[0-9A-Fa-f]{4})", txt)
        if m_pix:
            out["gfd_pix"] = re.sub(r"\s+", "", m_pix.group(1))
        m_fgts = re.search(r"total\s+fgts\s*[:\-]?\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})", txt, re.IGNORECASE)
        if m_fgts:
            out["gfd_fgts"] = float(_d(m_fgts.group(1)))
        m_cons = re.search(r"total\s+consignado\s*[:\-]?\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})", txt, re.IGNORECASE)
        if m_cons:
            out["gfd_consignado"] = float(_d(m_cons.group(1)))

        # Extrai linhas da relação de trabalhadores consignados e agrupa por nome
        consig_map: dict[str, Decimal] = {}
        for m_row in re.finditer(
            r"\d{2}/\d{4}\s+\d{2}/\d{2}/\d{4}\s+([A-ZÀ-Ú][A-ZÀ-Ú\s]{4,60}?)\s+\d{1,15}\s+\d{3}\.\d{3}\.\d{3}\-\d{2}.*?((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})\s*$",
            txt,
            re.MULTILINE,
        ):
            nome_c = re.sub(r"\s+", " ", m_row.group(1)).strip()
            val_c = _d(m_row.group(2))
            if val_c > 0:
                consig_map[nome_c] = consig_map.get(nome_c, Decimal("0.00")) + val_c
        if consig_map:
            out["consignados"] = [{"nome": k, "valor": float(v)} for k, v in consig_map.items()]
            if "gfd_consignado" not in out:
                out["gfd_consignado"] = float(sum(consig_map.values(), Decimal("0.00")))
        return out

    # 2) DARF DCTFWeb (INSS + Terceiros + IRRF 0561)
    if any(k in up for k in ("DCTFWEB", "CONTRIB PREV", "CONTRIBUIÇÃO TERCEIROS", "CONTRIBUICAO TERCEIROS", "0561", "1082", "1138")):
        out["tipo_detectado"] = "DCTFWEB"
        g_base = parse_guia_retencao_texto(txt, nome_arquivo)
        if g_base.get("numero_documento"):
            out["dctf_doc"] = g_base["numero_documento"]
        if g_base.get("numero_recibo"):
            out["dctf_recibo"] = g_base["numero_recibo"]
        if g_base.get("linha_digitavel"):
            out["dctf_barras"] = g_base["linha_digitavel"]

        # Soma códigos de receita do DARF DCTFWeb
        seg_cods = {"1082", "1099"}
        pat_cods = {"1138", "1646"}
        terc_cods = {"1170", "1176", "1181", "1184", "1191", "1196", "1200"}
        irrf_cods = {"0561", "0588"}

        seg_tot = Decimal("0.00")
        pat_tot = Decimal("0.00")
        terc_tot = Decimal("0.00")
        irrf_tot = Decimal("0.00")

        for m_cod in re.finditer(
            r"\b(1082|1099|1138|1646|1170|1176|1181|1184|1191|1196|1200|0561|0588)\b[^\n]{3,90}?((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})",
            txt,
        ):
            cod = m_cod.group(1)
            v = _d(m_cod.group(2))
            if cod in seg_cods:
                seg_tot += v
            elif cod in pat_cods:
                pat_tot += v
            elif cod in terc_cods:
                terc_tot += v
            elif cod in irrf_cods:
                irrf_tot += v

        # Alternativa: Recibo DCTFWeb (tabela "Totalização dos tributos apurados no período")
        if seg_tot == 0:
            m_s = re.search(r"segurados[^\d]{0,40}R?\$?\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})", txt, re.IGNORECASE)
            if m_s:
                seg_tot = _d(m_s.group(1))
        if pat_tot == 0:
            m_p = re.search(r"patronal[^\d]{0,40}R?\$?\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})", txt, re.IGNORECASE)
            if m_p:
                pat_tot = _d(m_p.group(1))
        if terc_tot == 0:
            m_t = re.search(r"outras\s+entidades\s+e\s+fundos[^\d]{0,40}R?\$?\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})", txt, re.IGNORECASE)
            if m_t:
                terc_tot = _d(m_t.group(1))

        if seg_tot > 0:
            out["inss_segurados"] = float(seg_tot)
        if pat_tot > 0:
            out["inss_patronal"] = float(pat_tot)
        if terc_tot > 0:
            out["inss_terceiros"] = float(terc_tot)
        if irrf_tot > 0:
            out["irrf_0561"] = float(irrf_tot)
        return out

    return out


def parse_encargos_folha_pdf(pdf_bytes: bytes, nome_arquivo: str = "") -> dict[str, Any]:
    texto = extrair_texto_pdf_guia(pdf_bytes)
    return parse_encargos_folha_texto(texto, nome_arquivo=nome_arquivo)
