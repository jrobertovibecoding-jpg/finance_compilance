"""
Motor de Auditoria Automática da NFS-e Olist Vnda (NFS-e × Boleto × API Olist Vnda).

Funcionalidades:
  1. Extrai texto de PDF DANFSe v2.0 / NFS-e Osasco e XML NFS-e (Nacional / ABRASF)
  2. Faz parse completo da fórmula de cobrança na Descrição do Serviço da Olist Vnda:
     mensalidade + % * [(Confirmados - Cancelados) Ecommerce] + % * [(Confirmados - Cancelados) Direct / Pronta Entrega]
  3. Recalcula internamente a matemática da NFS-e (conferindo arredondamentos, retenções e IBS/CBS informativo)
  4. Lê PDF de Boleto ou linha digitável (com regra Febraban pós-22/02/2025) e compara com o líquido da NFS-e
  5. Consulta GET /api/v2/orders na API Olist Vnda (paginada, fuso -03:00), separa canais e critérios Sem Frete / Com Frete
  6. Gera relatório HTML em A4 retrato pronto para impressão/PDF e contestação
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import html
import io
import json
import re
from typing import Any, Optional
import unicodedata
import xml.etree.ElementTree as ET

from pypdf import PdfReader
import requests


TZ_BR = timezone(timedelta(hours=-3))


def _d(val: Any, places: int = 2) -> Decimal:
    if val is None or val == "":
        return Decimal("0.00") if places == 2 else Decimal("0." + "0" * places)
    if isinstance(val, Decimal):
        dec = val
    elif isinstance(val, (int, float)):
        dec = Decimal(str(val))
    else:
        txt = str(val).strip().replace("R$", "").replace("%", "").strip()
        if "," in txt and "." in txt:
            if txt.rfind(",") > txt.rfind("."):
                txt = txt.replace(".", "").replace(",", ".")
            else:
                txt = txt.replace(",", "")
        elif "," in txt:
            txt = txt.replace(".", "").replace(",", ".")
        txt = re.sub(r"[^0-9.\-]", "", txt)
        if not txt or txt in ("-", ".", "-."):
            dec = Decimal("0")
        else:
            try:
                dec = Decimal(txt)
            except InvalidOperation:
                dec = Decimal("0")
    q = Decimal("1" if places == 0 else f"0.{'0' * places}")
    return dec.quantize(q, rounding=ROUND_HALF_UP)


def _strip_accents(txt: str) -> str:
    nfkd = unicodedata.normalize("NFKD", txt or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _norm_upper(txt: str) -> str:
    return re.sub(r"\s+", " ", _strip_accents(txt or "")).upper().strip()


def _limpar_digitos(val: Optional[str]) -> str:
    return re.sub(r"\D", "", str(val or ""))


def _parse_data_br_ou_iso(val: Optional[str]) -> Optional[str]:
    txt = str(val or "").strip()
    if not txt:
        return None
    m_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", txt)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).isoformat()
        except ValueError:
            return None
    m_br = re.search(r"(\d{2})/(\d{2})/(\d{4})", txt)
    if m_br:
        try:
            return date(int(m_br.group(3)), int(m_br.group(2)), int(m_br.group(1))).isoformat()
        except ValueError:
            return None
    return None


def inferir_periodo_competencia_vnda(
    dt_emissao_iso: Optional[str],
    competencia_str: Optional[str] = None,
    descricao_servico: str = "",
) -> tuple[str, str]:
    """
    A Olist Vnda fatura no início do mês (ex.: 03/12/2026) as vendas do mês anterior fechado (01/11/2026..30/11/2026).
    Permite também capturar menção explícita de período na descrição, se existir.
    """
    m_desc = re.search(
        r"(\d{2}/\d{2}/\d{4})\s*(?:a|ate|até|\-)\s*(\d{2}/\d{2}/\d{4})",
        descricao_servico or "",
        flags=re.IGNORECASE,
    )
    if m_desc:
        ini = _parse_data_br_ou_iso(m_desc.group(1))
        fim = _parse_data_br_ou_iso(m_desc.group(2))
        if ini and fim and ini <= fim:
            return ini, fim

    ref_date: Optional[date] = None
    if dt_emissao_iso:
        try:
            ref_date = date.fromisoformat(dt_emissao_iso[:10])
        except ValueError:
            ref_date = None
    if ref_date is None and competencia_str:
        comp_iso = _parse_data_br_ou_iso(competencia_str)
        if comp_iso:
            ref_date = date.fromisoformat(comp_iso)
        else:
            m_mm_yyyy = re.search(r"(\d{2})/(\d{4})", competencia_str)
            if m_mm_yyyy:
                ref_date = date(int(m_mm_yyyy.group(2)), int(m_mm_yyyy.group(1)), 1)

    if ref_date is None:
        ref_date = date.today()

    # Se emissão nos primeiros 15 dias do mês -> mês anterior completo; caso contrário -> mesmo mês
    if ref_date.day <= 20:
        ano = ref_date.year if ref_date.month > 1 else ref_date.year - 1
        mes = ref_date.month - 1 if ref_date.month > 1 else 12
    else:
        ano = ref_date.year
        mes = ref_date.month

    ultimo_dia = monthrange(ano, mes)[1]
    return date(ano, mes, 1).isoformat(), date(ano, mes, ultimo_dia).isoformat()


def extrair_texto_pdf(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    partes: list[str] = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        if txt.strip():
            partes.append(txt)
    return "\n".join(partes)


def _extrair_bloco_formula(texto: str, nome_bloco: str) -> Decimal:
    """
    Captura valores com rótulo após o número, tolerando `- R$ -1.532,95 (Cancelados Ecommerce)` ou
    `+ R$ 17.304,39 (Confirmados Direct)`. Retorna valor absoluto em Decimal (sinal é tratado pela fórmula).
    """
    padrao = rf"R\$\s*[\+\-]?\s*([0-9]{{1,3}}(?:\.[0-9]{{3}})*,[0-9]{{2}}|[0-9]+,[0-9]{{2}})\s*\(\s*{re.escape(nome_bloco)}\s*\)"
    m = re.search(padrao, texto or "", flags=re.IGNORECASE)
    if not m:
        return Decimal("0.00")
    return abs(_d(m.group(1), 2))


def parse_formula_descricao_vnda(descricao: str) -> dict[str, Any]:
    """
    Faz parse da descrição padrão da Olist Vnda:
      "Referente à mensalidade (R$ 299,00) + R$2.443,82 { { 1,00% * 227.077,14
       [R$ 228.610,09 (Confirmados Ecommerce) - R$ -1.532,95 (Cancelados Ecommerce)]
       + 1,00% * 17.304,39 [R$ 17.304,39 (Confirmados Direct) - R$ 0,00 (Cancelados Direct)
       - R$ 0,00 (Confirmados Pronta Entrega) + R$ 0,00 (Cancelados Pronta Entrega)]}"
    """
    desc = re.sub(r"\s+", " ", descricao or "").strip()

    m_mens = re.search(r"mensalidade\s*\(\s*R\$\s*([0-9.,]+)\s*\)", desc, flags=re.IGNORECASE)
    mensalidade = _d(m_mens.group(1), 2) if m_mens else Decimal("0.00")

    m_com = re.search(r"mensalidade\s*\([^)]+\)\s*\+\s*R\$\s*([0-9.,]+)", desc, flags=re.IGNORECASE)
    comissao_declarada = _d(m_com.group(1), 2) if m_com else Decimal("0.00")

    # Pares "<aliquota>% * <base>" na fórmula (1º Ecommerce, 2º Direct/PE)
    pares_aliq_base = re.findall(
        r"([0-9]+(?:,[0-9]+|\.[0-9]+)?)\s*%\s*\*\s*(?:R\$\s*)?([0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2}|[0-9]+,[0-9]{2})",
        desc,
    )
    aliq_ec = _d(pares_aliq_base[0][0], 4) if len(pares_aliq_base) >= 1 else Decimal("1.0000")
    base_ec_decl = _d(pares_aliq_base[0][1], 2) if len(pares_aliq_base) >= 1 else Decimal("0.00")

    aliq_dir = _d(pares_aliq_base[1][0], 4) if len(pares_aliq_base) >= 2 else aliq_ec
    base_dir_decl = _d(pares_aliq_base[1][1], 2) if len(pares_aliq_base) >= 2 else Decimal("0.00")

    conf_ec = _extrair_bloco_formula(desc, "Confirmados Ecommerce")
    canc_ec = _extrair_bloco_formula(desc, "Cancelados Ecommerce")
    conf_dir = _extrair_bloco_formula(desc, "Confirmados Direct")
    canc_dir = _extrair_bloco_formula(desc, "Cancelados Direct")
    conf_pe = _extrair_bloco_formula(desc, "Confirmados Pronta Entrega")
    canc_pe = _extrair_bloco_formula(desc, "Cancelados Pronta Entrega")

    # Fallback caso a string tenha sido quebrada sem valores de pares_aliq_base mas tenha os blocos
    if len(pares_aliq_base) == 0:
        m_aliq = re.search(r"([0-9]+(?:,[0-9]+)?)\s*%", desc)
        if m_aliq:
            aliq_ec = aliq_dir = _d(m_aliq.group(1), 4)

    base_ec_calc = (conf_ec - canc_ec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    # Na string da Vnda, "Confirmados Pronta Entrega" aparece dentro dos colchetes de Direct quando usado;
    # tratamos como aditivo líquido caso venha preenchido e não igual a zero.
    # Na nota 4703 o texto traz `- R$ 0,00 (Confirmados Pronta Entrega) + R$ 0,00 (Cancelados Pronta Entrega)` (sinais zerados).
    pe_liquido = (conf_pe - canc_pe).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    base_dir_calc = (conf_dir - canc_dir).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if len(pares_aliq_base) >= 2 and base_dir_decl != base_dir_calc and abs(base_dir_decl - (base_dir_calc + pe_liquido)) <= Decimal("0.02"):
        base_dir_calc = (base_dir_calc + pe_liquido).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    com_ec_exata = (base_ec_calc * aliq_ec / Decimal("100"))
    com_dir_exata = (base_dir_calc * aliq_dir / Decimal("100"))
    com_pe_exata = Decimal("0") if base_dir_decl == (base_dir_calc) else Decimal("0")
    com_total_calc = (com_ec_exata + com_dir_exata).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if comissao_declarada == 0 and com_total_calc > 0:
        comissao_declarada = com_total_calc

    total_calc = (mensalidade + com_total_calc).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "formula_detectada": bool(m_mens or conf_ec > 0 or conf_dir > 0 or len(pares_aliq_base) > 0),
        "mensalidade": mensalidade,
        "comissao_declarada": comissao_declarada,
        "aliquota_ecommerce_pct": aliq_ec,
        "aliquota_direct_pct": aliq_dir,
        "aliquota_principal_pct": aliq_ec,
        "confirmados_ecommerce": conf_ec,
        "cancelados_ecommerce": canc_ec,
        "base_ecommerce_declarada": base_ec_decl if pares_aliq_base else base_ec_calc,
        "base_ecommerce_calculada": base_ec_calc,
        "confirmados_direct": conf_dir,
        "cancelados_direct": canc_dir,
        "base_direct_declarada": base_dir_decl if len(pares_aliq_base) >= 2 else base_dir_calc,
        "base_direct_calculada": base_dir_calc,
        "confirmados_pronta_entrega": conf_pe,
        "cancelados_pronta_entrega": canc_pe,
        "base_total_calculada": (base_ec_calc + base_dir_calc).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "comissao_ecommerce_calculada": com_ec_exata.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "comissao_direct_calculada": com_dir_exata.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "comissao_total_calculada": com_total_calc,
        "valor_total_calculado": total_calc,
    }


def _xml_text_first(root: ET.Element, *tag_names: str) -> str:
    alvos = {t.lower() for t in tag_names}
    for el in root.iter():
        local = el.tag.split("}")[-1].lower()
        if local in alvos and el.text and el.text.strip():
            return el.text.strip()
    return ""


def parse_nfse_vnda(conteudo_texto_ou_xml: str, filename: str = "") -> dict[str, Any]:
    raw = (conteudo_texto_ou_xml or "").strip()
    if not raw:
        raise ValueError("Conteúdo da NFS-e está vazio.")

    # Suporte a XML NFS-e Nacional / ABRASF
    if raw.startswith("<"):
        try:
            root = ET.fromstring(raw)
            numero_nfse = _xml_text_first(root, "nNFSe", "Numero", "NumeroNfse")
            chave_nfse = _xml_text_first(root, "chNFSe", "CodigoVerificacao")
            competencia = _xml_text_first(root, "dCompet", "Competencia")
            dt_emissao = _parse_data_br_ou_iso(_xml_text_first(root, "dhEmi", "dhProc", "DataEmissao"))
            descricao = _xml_text_first(root, "xDescServ", "Discriminacao")
            valor_servico = _d(_xml_text_first(root, "vServ", "ValorServicos"), 2)
            valor_liquido = _d(_xml_text_first(root, "vLiq", "ValorLiquidoNfse"), 2) or valor_servico
            iss_valor = _d(_xml_text_first(root, "vISSQN", "vISS", "ValorIss"), 2)
            iss_aliq = _d(_xml_text_first(root, "pAliqAplic", "Aliquota"), 2)
            cnpjs = [_limpar_digitos(el.text) for el in root.iter() if el.tag.split("}")[-1].lower() == "cnpj" and el.text]
            nomes = [el.text.strip() for el in root.iter() if el.tag.split("}")[-1].lower() in ("xnome", "razaosocial") and el.text]
            prestador_cnpj = cnpjs[0] if len(cnpjs) >= 1 else ""
            tomador_cnpj = cnpjs[1] if len(cnpjs) >= 2 else ""
            prestador_nome = nomes[0] if len(nomes) >= 1 else "VNDA SERVICOS DE TECNOLOGIA DA INFORMACAO LTDA"
            tomador_nome = nomes[1] if len(nomes) >= 2 else ""
            retencoes = Decimal("0.00")
            ibs_cbs_total = _d(_xml_text_first(root, "vTotIBSCBS"), 2)
            return _finalizar_nfse_dict(
                numero_nfse=numero_nfse or "S/N",
                chave_nfse=chave_nfse,
                competencia=competencia,
                dt_emissao=dt_emissao,
                prestador_cnpj=prestador_cnpj,
                prestador_nome=prestador_nome,
                tomador_cnpj=tomador_cnpj,
                tomador_nome=tomador_nome,
                descricao=descricao,
                valor_servico=valor_servico,
                valor_liquido=valor_liquido,
                retencoes=retencoes,
                iss_valor=iss_valor,
                iss_aliq=iss_aliq,
                ibs_cbs_total=ibs_cbs_total,
                origem="XML",
                filename=filename,
            )
        except ET.ParseError:
            pass

    # Parse de texto extraído de PDF (DANFSe v2.0 / NFS-e Osasco) ou texto colado
    m_num = re.search(r"N[ÚU]MERO DA NFS-e\s*\n?\s*(\d{1,15})", raw, flags=re.IGNORECASE)
    if not m_num:
        m_num = re.search(r"N[°º]\s*NFS-e\s*/\s*CHAVE NFS-e[^\n]*\n\s*(\d{1,15})\s*/", raw, flags=re.IGNORECASE)
    numero_nfse = m_num.group(1) if m_num else ""

    m_chave = re.search(r"\b(\d{44,54})\b", raw)
    chave_nfse = m_chave.group(1) if m_chave else ""

    m_comp = re.search(r"COMPET[ÊE]NCIA DA NFS-e\s*\n?\s*([0-9]{2}/[0-9]{2}/[0-9]{4}|[0-9]{2}/[0-9]{4})", raw, flags=re.IGNORECASE)
    competencia = m_comp.group(1) if m_comp else ""

    m_emi = re.search(r"DATA E HORA DA EMISS[ÃA]O DA NFS-e\s*\n?\s*([0-9]{2}/[0-9]{2}/[0-9]{4})", raw, flags=re.IGNORECASE)
    if not m_emi:
        m_emi = re.search(r"Emiss[ãa]o[:\s]+([0-9]{2}/[0-9]{2}/[0-9]{4})", raw, flags=re.IGNORECASE)
    dt_emissao = _parse_data_br_ou_iso(m_emi.group(1)) if m_emi else _parse_data_br_ou_iso(competencia)

    cnpjs_encontrados = [_limpar_digitos(c) for c in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", raw)]
    prestador_cnpj = cnpjs_encontrados[0] if len(cnpjs_encontrados) >= 1 else ""
    tomador_cnpj = cnpjs_encontrados[1] if len(cnpjs_encontrados) >= 2 else ""

    m_prest_nome = re.search(r"PRESTADOR[\s\S]{0,400}?Nome\s*/\s*Nome Empresarial\s*\n?\s*([^\n]+)", raw, flags=re.IGNORECASE)
    prestador_nome = m_prest_nome.group(1).strip() if m_prest_nome else "VNDA SERVICOS DE TECNOLOGIA DA INFORMACAO LTDA"

    m_tom_nome = re.search(r"TOMADOR[\s\S]{0,400}?Nome\s*/\s*Nome Empresarial\s*\n?\s*([^\n]+)", raw, flags=re.IGNORECASE)
    tomador_nome = m_tom_nome.group(1).strip() if m_tom_nome else ""

    # Descrição do Serviço: vai de "Descrição do Serviço" até "TRIBUTAÇÃO MUNICIPAL" (ou fim se texto colado)
    m_desc = re.search(
        r"Descri[çc][ãa]o do Servi[çc]o\s*\n?\s*([\s\S]+?)(?:\n\s*TRIBUTA[ÇC][ÃA]O MUNICIPAL|\n\s*TRIBUTACAO MUNICIPAL|$)",
        raw,
        flags=re.IGNORECASE,
    )
    descricao = re.sub(r"\s+", " ", m_desc.group(1)).strip() if m_desc else re.sub(r"\s+", " ", raw).strip()

    m_vserv = re.search(r"VALOR DA OPERA[ÇC][ÃA]O\s*/\s*SERVI[ÇC]O\s*\n?\s*R\$\s*([0-9.,]+)", raw, flags=re.IGNORECASE)
    m_vliq = re.search(r"VALOR L[ÍI]QUIDO DA NFS-e\s*\n?\s*R\$\s*([0-9.,]+)", raw, flags=re.IGNORECASE)
    m_ret = re.search(r"Total das Reten[çc][õo]es[^\n]*\n?\s*R\$\s*([0-9.,]+)", raw, flags=re.IGNORECASE)
    m_iss = re.search(r"ISSQN Apurado\s*\n?\s*R\$\s*([0-9.,]+)", raw, flags=re.IGNORECASE)
    m_iss_aliq = re.search(r"Al[íi]quota Aplicada\s*\n?\s*([0-9.,]+)\s*%", raw, flags=re.IGNORECASE)
    m_ibs_cbs = re.search(r"Total do IBS/CBS\s*\n?\s*R\$\s*([0-9.,]+)", raw, flags=re.IGNORECASE)

    valor_servico = _d(m_vserv.group(1), 2) if m_vserv else Decimal("0.00")
    valor_liquido = _d(m_vliq.group(1), 2) if m_vliq else valor_servico
    retencoes = _d(m_ret.group(1), 2) if m_ret else Decimal("0.00")
    iss_valor = _d(m_iss.group(1), 2) if m_iss else Decimal("0.00")
    iss_aliq = _d(m_iss_aliq.group(1), 2) if m_iss_aliq else Decimal("0.00")
    ibs_cbs_total = _d(m_ibs_cbs.group(1), 2) if m_ibs_cbs else Decimal("0.00")

    return _finalizar_nfse_dict(
        numero_nfse=numero_nfse or "MANUAL",
        chave_nfse=chave_nfse,
        competencia=competencia,
        dt_emissao=dt_emissao,
        prestador_cnpj=prestador_cnpj,
        prestador_nome=prestador_nome,
        tomador_cnpj=tomador_cnpj,
        tomador_nome=tomador_nome,
        descricao=descricao,
        valor_servico=valor_servico,
        valor_liquido=valor_liquido,
        retencoes=retencoes,
        iss_valor=iss_valor,
        iss_aliq=iss_aliq,
        ibs_cbs_total=ibs_cbs_total,
        origem="PDF" if filename.lower().endswith(".pdf") else "TEXTO",
        filename=filename,
    )


def _finalizar_nfse_dict(
    *,
    numero_nfse: str,
    chave_nfse: str,
    competencia: str,
    dt_emissao: Optional[str],
    prestador_cnpj: str,
    prestador_nome: str,
    tomador_cnpj: str,
    tomador_nome: str,
    descricao: str,
    valor_servico: Decimal,
    valor_liquido: Decimal,
    retencoes: Decimal,
    iss_valor: Decimal,
    iss_aliq: Decimal,
    ibs_cbs_total: Decimal,
    origem: str,
    filename: str,
) -> dict[str, Any]:
    formula = parse_formula_descricao_vnda(descricao)
    if valor_servico == 0 and formula["valor_total_calculado"] > 0:
        valor_servico = formula["valor_total_calculado"]
    if valor_liquido == 0:
        valor_liquido = (valor_servico - retencoes).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    diferenca_matematica = (valor_servico - formula["valor_total_calculado"]).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    matematica_ok = bool(formula["formula_detectada"]) and abs(diferenca_matematica) <= Decimal("0.02")

    periodo_inicio, periodo_fim = inferir_periodo_competencia_vnda(dt_emissao, competencia, descricao)

    return {
        "origem": origem,
        "arquivo": filename,
        "numero_nfse": str(numero_nfse or "").strip() or "S/N",
        "chave_nfse": chave_nfse,
        "competencia": competencia,
        "dt_emissao": dt_emissao or date.today().isoformat(),
        "periodo_inicio": periodo_inicio,
        "periodo_fim": periodo_fim,
        "prestador_cnpj": prestador_cnpj,
        "prestador_nome": prestador_nome,
        "tomador_cnpj": tomador_cnpj,
        "tomador_nome": tomador_nome,
        "descricao_servico": descricao,
        "valor_servico": valor_servico,
        "valor_retencoes": retencoes,
        "valor_liquido": valor_liquido,
        "iss_valor": iss_valor,
        "iss_aliquota_pct": iss_aliq,
        "ibs_cbs_total": ibs_cbs_total,
        "formula": formula,
        "diferenca_matematica": diferenca_matematica,
        "matematica_ok": matematica_ok,
    }


def _fator_vencimento_para_data(fator: int) -> Optional[str]:
    if fator <= 0:
        return None
    # Regra Febraban: em 22/02/2025 o fator reiniciou em 1000.
    # Fatores 1000..6999 correspondem ao novo ciclo (2025..2041); >= 7000 ao ciclo anterior (2017..2025).
    if 1000 <= fator < 7000:
        return (date(2025, 2, 22) + timedelta(days=fator - 1000)).isoformat()
    if fator >= 7000:
        return (date(1997, 10, 7) + timedelta(days=fator)).isoformat()
    return (date(1997, 10, 7) + timedelta(days=fator)).isoformat()


def decodificar_linha_digitavel_boleto(linha: str) -> dict[str, Any]:
    dig = _limpar_digitos(linha)
    if len(dig) == 47:
        # Campo livre/banco: 0..3 banco, 3 moeda, 32..33 DV geral, 33..37 fator venc, 37..47 valor
        banco = dig[:3]
        fator = int(dig[33:37])
        valor = (Decimal(int(dig[37:47])) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        venc = _fator_vencimento_para_data(fator)
        return {
            "valido": True,
            "tipo": "BOLETO_47",
            "banco": banco,
            "linha_digitavel": dig,
            "fator_vencimento": fator,
            "dt_vencimento": venc,
            "valor": valor,
        }
    if len(dig) == 44 and not dig.startswith("8"):
        banco = dig[:3]
        fator = int(dig[5:9])
        valor = (Decimal(int(dig[9:19])) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        venc = _fator_vencimento_para_data(fator)
        return {
            "valido": True,
            "tipo": "BARRAS_44",
            "banco": banco,
            "linha_digitavel": dig,
            "fator_vencimento": fator,
            "dt_vencimento": venc,
            "valor": valor,
        }
    return {
        "valido": False,
        "tipo": None,
        "banco": "",
        "linha_digitavel": dig,
        "fator_vencimento": None,
        "dt_vencimento": None,
        "valor": None,
    }


def parse_boleto_pdf(
    pdf_bytes: Optional[bytes] = None,
    linha_digitavel_manual: Optional[str] = None,
    valor_manual: Optional[Decimal] = None,
    dt_vencimento_manual: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    texto = ""
    linha_detectada = ""
    valor_pdf: Optional[Decimal] = None
    venc_pdf: Optional[str] = None

    if pdf_bytes:
        texto = extrair_texto_pdf(pdf_bytes)
        # Busca sequência de 47 dígitos típica de boleto bancário (com pontos/espaços opcionais)
        for m in re.finditer(r"(\d{5}[\.\s]?\d{5}[\s]+\d{5}[\.\s]?\d{6}[\s]+\d{5}[\.\s]?\d{6}[\s]+\d[\s]+\d{14}|\d{47})", texto):
            cand = _limpar_digitos(m.group(1))
            if len(cand) == 47:
                linha_detectada = cand
                break

        if not linha_detectada:
            # Fallback: junta linhas que parecem linha digitável quebrada
            m_flat = re.search(r"(\d{5}\D{0,3}\d{5}\D{0,3}\d{5}\D{0,3}\d{6}\D{0,3}\d{5}\D{0,3}\d{6}\D{0,3}\d\D{0,3}\d{14})", texto)
            if m_flat:
                cand = _limpar_digitos(m_flat.group(1))
                if len(cand) == 47:
                    linha_detectada = cand

        m_val = re.search(
            r"(?:Valor do Documento|\(=\)\s*Valor do Documento|Valor Cobrado)\s*[:\n]?\s*(?:R\$\s*)?([0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2})",
            texto,
            flags=re.IGNORECASE,
        )
        if m_val:
            valor_pdf = _d(m_val.group(1), 2)

        m_venc = re.search(r"Vencimento\s*[:\n]?\s*(\d{2}/\d{2}/\d{4})", texto, flags=re.IGNORECASE)
        if m_venc:
            venc_pdf = _parse_data_br_ou_iso(m_venc.group(1))

    linha_final = _limpar_digitos(linha_digitavel_manual) or linha_detectada
    decod = decodificar_linha_digitavel_boleto(linha_final) if linha_final else {}

    valor_final = valor_manual if (valor_manual is not None and valor_manual > 0) else (decod.get("valor") or valor_pdf)
    venc_final = _parse_data_br_ou_iso(dt_vencimento_manual) or decod.get("dt_vencimento") or venc_pdf

    if not pdf_bytes and not linha_final and valor_final is None and not venc_final:
        return None

    return {
        "valor": valor_final,
        "dt_vencimento": venc_final,
        "linha_digitavel": linha_final or None,
        "banco": decod.get("banco") or None,
        "origem": "PDF+LINHA" if pdf_bytes else ("LINHA" if linha_final else "MANUAL"),
        "texto_extraido_chars": len(texto),
    }


def _iso_para_data_br(ts: Optional[str]) -> Optional[date]:
    raw = str(ts or "").strip()
    if not raw:
        return None
    try:
        # Suporta formatos ISO-8601 com 'Z' ou offset -03:00
        norm = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        dt = datetime.fromisoformat(norm)
        if dt.tzinfo is not None:
            dt = dt.astimezone(TZ_BR)
        return dt.date()
    except ValueError:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                return None
        return None


def _classificar_canal_pedido(order: dict[str, Any]) -> str:
    canal = _norm_upper(str(order.get("channel") or ""))
    delivery = _norm_upper(str(order.get("delivery_type") or order.get("shipping_method") or ""))
    if "PRONTA" in canal or "PRONTA ENTREGA" in delivery:
        return "pronta_entrega"
    if "DIRECT" in canal:
        return "direct"
    return "ecommerce"


def _extrair_valores_pedido(order: dict[str, Any]) -> tuple[Decimal, Decimal]:
    """
    Retorna (valor_sem_frete, valor_com_frete) para um pedido Vnda.
    """
    total = _d(order.get("total"), 2)
    shipping = _d(order.get("shipping_price"), 2)
    subtotal = _d(order.get("subtotal"), 2)
    discount = _d(order.get("discount_price") if order.get("discount_price") is not None else order.get("discount"), 2)

    if total > 0:
        sem_frete = max(Decimal("0.00"), (total - shipping).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        com_frete = total
    else:
        sem_frete = max(Decimal("0.00"), (subtotal - discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        com_frete = (sem_frete + shipping).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return sem_frete, com_frete


def _headers_vnda(api_token: str, shop_host: str = "") -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {api_token.strip()}",
        "Accept": "application/json",
    }
    if shop_host and shop_host.strip():
        headers["X-Shop-Host"] = shop_host.strip()
    return headers


def _validar_url_externa_vnda(api_url: str) -> str:
    """Proteção anti-SSRF: permite apenas HTTPS público, bloqueando IPs privados, loopback, link-local e *.internal."""
    import ipaddress
    import socket
    from urllib.parse import urlparse

    base = (api_url or "https://api.vnda.com.br").strip().rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("URL da API Vnda inválida: utilize HTTPS com domínio público válido.")

    host = parsed.hostname.lower().strip(".")
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith((".internal", ".local", ".localhost", ".lan")):
        raise ValueError("Host interno ou privado bloqueado por política anti-SSRF.")

    try:
        ip_literal = ipaddress.ip_address(host)
        if not ip_literal.is_global:
            raise ValueError("Endereço IP não público bloqueado por política anti-SSRF.")
    except ValueError as e:
        if "anti-SSRF" in str(e):
            raise
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
        except socket.gaierror:
            return base
        for info in infos:
            ip_str = info[4][0]
            try:
                ip_obj = ipaddress.ip_address(ip_str)
                if not ip_obj.is_global:
                    raise ValueError("Destino resolve para IP interno/privado (bloqueado por anti-SSRF).")
            except ValueError as ip_err:
                if "anti-SSRF" in str(ip_err):
                    raise
    return base


def testar_conexao_vnda_api(
    api_url: str,
    api_token: str,
    shop_host: str = "",
    timeout: int = 15,
) -> dict[str, Any]:
    try:
        base = _validar_url_externa_vnda(api_url)
    except ValueError as exc:
        return {"ok": False, "status_code": 400, "canais": [], "mensagem": str(exc)}
    if not api_token or not api_token.strip():
        return {"ok": False, "status_code": 0, "canais": [], "mensagem": "Token Bearer da Olist Vnda não informado."}

    headers = _headers_vnda(api_token, shop_host)
    try:
        resp = requests.get(f"{base}/api/v2/orders/channels", headers=headers, timeout=timeout)
        canais: list[str] = []
        if resp.status_code == 200:
            try:
                data = resp.json()
                if isinstance(data, list):
                    canais = [str(c) for c in data]
                elif isinstance(data, dict):
                    canais = [str(k) for k in data.keys()]
            except ValueError:
                pass
            return {
                "ok": True,
                "status_code": 200,
                "canais": canais,
                "mensagem": f"Conexão Vnda OK (canais: {', '.join(canais) if canais else 'ativo'}).",
            }

        # Fallback: alguns tokens permitem /api/v2/orders mesmo sem /orders/channels
        resp_ord = requests.get(
            f"{base}/api/v2/orders",
            headers=headers,
            params={"page": 1},
            timeout=timeout,
        )
        if resp_ord.status_code == 200:
            return {
                "ok": True,
                "status_code": 200,
                "canais": canais,
                "mensagem": "Conexão Vnda OK via /api/v2/orders.",
            }
        return {
            "ok": False,
            "status_code": resp_ord.status_code,
            "canais": [],
            "mensagem": f"API Vnda retornou HTTP {resp_ord.status_code}. Verifique o token e o shop host.",
        }
    except requests.RequestException:
        return {"ok": False, "status_code": 0, "canais": [], "mensagem": "Falha de rede ao conectar à API Vnda."}


def consultar_pedidos_vnda_api(
    api_url: str,
    api_token: str,
    shop_host: str,
    periodo_inicio: str,
    periodo_fim: str,
    timeout: int = 30,
    max_pages: int = 200,
) -> dict[str, Any]:
    """
    Consulta GET /api/v2/orders paginado para apurar confirmados e cancelados no período [periodo_inicio, periodo_fim].
    Usa janela ampliada (start = inicio - 15d, finish = fim + 5d) porque pedidos confirmados no fim do mês anterior
    ou cancelados após o pedido ainda podem afetar o período fechado.
    """
    base = _validar_url_externa_vnda(api_url)
    if not api_token or not api_token.strip():
        raise ValueError("Token Bearer da API Vnda não configurado.")

    dt_ini = date.fromisoformat(periodo_inicio[:10])
    dt_fim = date.fromisoformat(periodo_fim[:10])
    query_start = (dt_ini - timedelta(days=15)).isoformat()
    query_finish = (dt_fim + timedelta(days=5)).isoformat()

    headers = _headers_vnda(api_token, shop_host)
    endpoint = f"{base}/api/v2/orders"

    buckets = {
        "ecommerce": {"qtd_conf": 0, "conf_sf": Decimal("0.00"), "conf_cf": Decimal("0.00"), "qtd_canc": 0, "canc_sf": Decimal("0.00"), "canc_cf": Decimal("0.00")},
        "direct": {"qtd_conf": 0, "conf_sf": Decimal("0.00"), "conf_cf": Decimal("0.00"), "qtd_canc": 0, "canc_sf": Decimal("0.00"), "canc_cf": Decimal("0.00")},
        "pronta_entrega": {"qtd_conf": 0, "conf_sf": Decimal("0.00"), "conf_cf": Decimal("0.00"), "qtd_canc": 0, "canc_sf": Decimal("0.00"), "canc_cf": Decimal("0.00")},
    }
    canais_encontrados: set[str] = set()
    cancelados_detalhe: list[dict[str, Any]] = []
    vistos_ids: set[str] = set()
    total_lidos = 0
    paginas_consultadas = 0

    page = 1
    total_pages: Optional[int] = None
    while page <= max_pages:
        resp = requests.get(
            endpoint,
            headers=headers,
            params={"start": query_start, "finish": query_finish, "per_page": 50, "page": page},
            timeout=timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"API Vnda retornou HTTP {resp.status_code} na página {page}: {(resp.text or '')[:240]}")

        paginas_consultadas += 1
        x_pag = resp.headers.get("X-Pagination") or resp.headers.get("x-pagination")
        if x_pag and total_pages is None:
            try:
                pag_meta = json.loads(x_pag)
                if pag_meta.get("total_pages"):
                    total_pages = int(pag_meta["total_pages"])
            except (ValueError, TypeError):
                pass

        try:
            orders = resp.json()
        except ValueError as exc:
            raise RuntimeError(f"Resposta JSON inválida da API Vnda na página {page}: {exc}") from exc

        if not isinstance(orders, list) or len(orders) == 0:
            break

        for ord_item in orders:
            if not isinstance(ord_item, dict):
                continue
            chave_id = str(ord_item.get("id") or ord_item.get("code") or f"p{page}_{total_lidos}")
            if chave_id in vistos_ids:
                continue
            vistos_ids.add(chave_id)
            total_lidos += 1

            raw_channel = str(ord_item.get("channel") or "ecommerce").strip()
            canais_encontrados.add(raw_channel)
            grupo = _classificar_canal_pedido(ord_item)

            dt_conf = _iso_para_data_br(ord_item.get("confirmed_at"))
            dt_canc = _iso_para_data_br(ord_item.get("canceled_at"))
            sem_frete, com_frete = _extrair_valores_pedido(ord_item)

            if dt_conf and dt_ini <= dt_conf <= dt_fim:
                buckets[grupo]["qtd_conf"] += 1
                buckets[grupo]["conf_sf"] += sem_frete
                buckets[grupo]["conf_cf"] += com_frete

            # Cancelado entra no abatimento quando foi cancelado no período (tendo sido confirmado antes ou no período)
            if dt_canc and dt_ini <= dt_canc <= dt_fim and dt_conf is not None:
                buckets[grupo]["qtd_canc"] += 1
                buckets[grupo]["canc_sf"] += sem_frete
                buckets[grupo]["canc_cf"] += com_frete
                if len(cancelados_detalhe) < 250:
                    cancelados_detalhe.append({
                        "code": str(ord_item.get("code") or ord_item.get("id") or ""),
                        "channel": raw_channel,
                        "grupo": grupo,
                        "confirmed_at": dt_conf.isoformat() if dt_conf else None,
                        "canceled_at": dt_canc.isoformat(),
                        "sem_frete": float(sem_frete),
                        "com_frete": float(com_frete),
                        "frete": float(_d(ord_item.get("shipping_price"), 2)),
                    })

        if total_pages is not None and page >= total_pages:
            break
        page += 1

    def _pack_grupo(b: dict[str, Any]) -> dict[str, Any]:
        return {
            "qtd_confirmados": b["qtd_conf"],
            "qtd_cancelados": b["qtd_canc"],
            "sem_frete": {
                "confirmados": b["conf_sf"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                "cancelados": b["canc_sf"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                "liquido": (b["conf_sf"] - b["canc_sf"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            },
            "com_frete": {
                "confirmados": b["conf_cf"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                "cancelados": b["canc_cf"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                "liquido": (b["conf_cf"] - b["canc_cf"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            },
        }

    return {
        "periodo_inicio": dt_ini.isoformat(),
        "periodo_fim": dt_fim.isoformat(),
        "qtd_pedidos_lidos": total_lidos,
        "paginas_consultadas": paginas_consultadas,
        "canais_encontrados": sorted(canais_encontrados),
        "ecommerce": _pack_grupo(buckets["ecommerce"]),
        "direct": _pack_grupo(buckets["direct"]),
        "pronta_entrega": _pack_grupo(buckets["pronta_entrega"]),
        "cancelados_detalhe": cancelados_detalhe,
    }


def _to_json_safe(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, dict):
        return {k: _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_json_safe(v) for v in obj]
    return obj


def auditar_nfse_vnda(
    nfse_data: dict[str, Any],
    boleto_data: Optional[dict[str, Any]],
    api_resumo: Optional[dict[str, Any]],
    mensalidade_contratada: Decimal = Decimal("299.00"),
    aliquota_contratada_pct: Decimal = Decimal("1.0000"),
    base_calculo_frete: str = "AUTO",
    tolerancia_reais: Decimal = Decimal("1.00"),
    erro_api: Optional[str] = None,
) -> dict[str, Any]:
    formula = nfse_data["formula"]
    alertas: list[dict[str, str]] = []
    criticos = 0
    atencoes = 0

    def _add_alerta(nivel: str, titulo: str, detalhe: str) -> None:
        nonlocal criticos, atencoes
        if nivel == "CRITICO":
            criticos += 1
        elif nivel == "ATENCAO":
            atencoes += 1
        alertas.append({"nivel": nivel, "titulo": titulo, "detalhe": detalhe})

    # 1. Conferência matemática interna e contrato
    if not formula["formula_detectada"]:
        _add_alerta(
            "CRITICO",
            "Fórmula de cobrança não identificada",
            "Não foi possível localizar mensalidade e percentuais na Descrição do Serviço da NFS-e.",
        )
    elif not nfse_data["matematica_ok"]:
        _add_alerta(
            "CRITICO",
            "Soma matemática interna da NFS-e diverge",
            f"Fórmula recalcula R$ {formula['valor_total_calculado']:.2f}, mas NFS-e informa R$ {nfse_data['valor_servico']:.2f} (dif. R$ {nfse_data['diferenca_matematica']:.2f}).",
        )
    else:
        _add_alerta(
            "OK",
            "Matemática interna da NFS-e validada",
            f"Mensalidade R$ {formula['mensalidade']:.2f} + Comissão recalculada R$ {formula['comissao_total_calculada']:.2f} = R$ {formula['valor_total_calculado']:.2f}.",
        )

    if abs(formula["mensalidade"] - mensalidade_contratada) > Decimal("0.05"):
        _add_alerta(
            "CRITICO",
            "Mensalidade difere do contrato",
            f"NFS-e cobrou R$ {formula['mensalidade']:.2f}, esperado pelo contrato R$ {mensalidade_contratada:.2f}.",
        )

    if abs(formula["aliquota_principal_pct"] - aliquota_contratada_pct) > Decimal("0.01"):
        _add_alerta(
            "CRITICO",
            "Alíquota de comissão difere do contrato",
            f"NFS-e aplicou {formula['aliquota_principal_pct']:.2f}%, contrato define {aliquota_contratada_pct:.2f}%.",
        )

    if nfse_data.get("valor_retencoes", Decimal("0")) > 0:
        _add_alerta(
            "ATENCAO",
            "NFS-e possui retenções tributárias",
            f"Retenções de R$ {nfse_data['valor_retencoes']:.2f} aplicadas; líquido a pagar é R$ {nfse_data['valor_liquido']:.2f}.",
        )

    if nfse_data.get("ibs_cbs_total", Decimal("0")) > 0:
        _add_alerta(
            "INFO",
            "IBS/CBS (Reforma Tributária) informativo",
            f"Total IBS/CBS R$ {nfse_data['ibs_cbs_total']:.2f} destacado apenas a título informativo; não soma ao boleto.",
        )

    # 2. Conferência Boleto x Líquido da NFS-e
    diferenca_nf_boleto: Optional[Decimal] = None
    if boleto_data and boleto_data.get("valor") is not None:
        v_bol = _d(boleto_data["valor"], 2)
        diferenca_nf_boleto = (v_bol - nfse_data["valor_liquido"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if abs(diferenca_nf_boleto) <= Decimal("0.01"):
            _add_alerta(
                "OK",
                "Boleto confere centavo a centavo com a NFS-e",
                f"Boleto R$ {v_bol:.2f} = Líquido NFS-e R$ {nfse_data['valor_liquido']:.2f}.",
            )
        else:
            _add_alerta(
                "CRITICO",
                "Divergência entre Boleto e Líquido da NFS-e",
                f"Boleto veio em R$ {v_bol:.2f}, mas o líquido da NFS-e é R$ {nfse_data['valor_liquido']:.2f} (diferença R$ {diferenca_nf_boleto:+.2f}).",
            )
    else:
        _add_alerta(
            "ATENCAO",
            "Boleto não informado para conferência",
            "Importe o PDF do boleto ou informe o valor / linha digitável para cruzar o pagamento.",
        )

    # 3. Cruzamento NFS-e x API Olist Vnda
    consultou_api = api_resumo is not None
    criterio_escolhido: Optional[str] = None
    valor_esperado_api: Optional[Decimal] = None
    diferenca_nf_api: Optional[Decimal] = None
    comparativo_linhas: list[dict[str, Any]] = []

    if erro_api:
        _add_alerta("ATENCAO", "Falha ao consultar API Olist Vnda", erro_api)

    if api_resumo:
        nf_base_total = formula["base_total_calculada"]

        def _base_api_criterio(crit_key: str) -> Decimal:
            ec = api_resumo["ecommerce"][crit_key]["liquido"]
            dr = api_resumo["direct"][crit_key]["liquido"]
            pe = api_resumo["pronta_entrega"][crit_key]["liquido"]
            return (ec + dr + pe).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        base_sf = _base_api_criterio("sem_frete")
        base_cf = _base_api_criterio("com_frete")

        modo = (base_calculo_frete or "AUTO").upper()
        if modo == "COM_FRETE":
            criterio_escolhido = "com_frete"
        elif modo == "SEM_FRETE":
            criterio_escolhido = "sem_frete"
        else:
            criterio_escolhido = "com_frete" if abs(nf_base_total - base_cf) < abs(nf_base_total - base_sf) else "sem_frete"

        criterio_label = "Com Frete" if criterio_escolhido == "com_frete" else "Sem Frete"
        ec_api = api_resumo["ecommerce"][criterio_escolhido]
        dir_api = api_resumo["direct"][criterio_escolhido]
        pe_api = api_resumo["pronta_entrega"][criterio_escolhido]

        base_total_api = (ec_api["liquido"] + dir_api["liquido"] + pe_api["liquido"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        comissao_api = (base_total_api * aliquota_contratada_pct / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        valor_esperado_api = (mensalidade_contratada + comissao_api).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        diferenca_nf_api = (nfse_data["valor_liquido"] - valor_esperado_api).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        def _linha(nome: str, nf_v: Decimal, api_v: Decimal) -> dict[str, Any]:
            dif = (nf_v - api_v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            st = "OK" if abs(dif) <= tolerancia_reais else "DIVERGENTE"
            return {
                "item": nome,
                "nf_valor": float(nf_v),
                "api_valor": float(api_v),
                "diferenca": float(dif),
                "status": st,
            }

        comparativo_linhas = [
            _linha("Confirmados Ecommerce", formula["confirmados_ecommerce"], ec_api["confirmados"]),
            _linha("Cancelados Ecommerce", formula["cancelados_ecommerce"], ec_api["cancelados"]),
            _linha("Base Líquida Ecommerce", formula["base_ecommerce_calculada"], ec_api["liquido"]),
            _linha("Confirmados Direct", formula["confirmados_direct"], dir_api["confirmados"]),
            _linha("Cancelados Direct", formula["cancelados_direct"], dir_api["cancelados"]),
            _linha("Base Líquida Direct", formula["base_direct_calculada"], dir_api["liquido"]),
            _linha("Base Pronta Entrega", formula["confirmados_pronta_entrega"] - formula["cancelados_pronta_entrega"], pe_api["liquido"]),
            _linha("Base Total de Vendas (GMV)", nf_base_total, base_total_api),
            _linha(f"Comissão ({aliquota_contratada_pct:.2f}%)", formula["comissao_total_calculada"], comissao_api),
            _linha("Mensalidade Fixa", formula["mensalidade"], mensalidade_contratada),
            _linha("Total Esperado vs NFS-e", nfse_data["valor_liquido"], valor_esperado_api),
        ]

        if abs(diferenca_nf_api) <= tolerancia_reais:
            _add_alerta(
                "OK",
                f"Vendas API Vnda ({criterio_label}) batem com a NFS-e",
                f"Apurado na API ({api_resumo['qtd_pedidos_lidos']} pedidos analisados): esperado R$ {valor_esperado_api:.2f} vs NFS-e R$ {nfse_data['valor_liquido']:.2f} (dif. R$ {diferenca_nf_api:+.2f}).",
            )
        else:
            _add_alerta(
                "CRITICO",
                f"Divergência entre NFS-e e API Vnda ({criterio_label})",
                f"API apurou vendas líquidas de R$ {base_total_api:.2f} → fatura esperada R$ {valor_esperado_api:.2f}, mas NFS-e cobrou R$ {nfse_data['valor_liquido']:.2f} (dif. R$ {diferenca_nf_api:+.2f}).",
            )

        if abs(formula["cancelados_ecommerce"] - ec_api["cancelados"]) > Decimal("1.00") or abs(
            formula["cancelados_direct"] - dir_api["cancelados"]
        ) > Decimal("1.00"):
            _add_alerta(
                "ATENCAO",
                "Diferença nos cancelamentos abatidos",
                f"Cancelados NFS-e: Ecommerce R$ {formula['cancelados_ecommerce']:.2f} / Direct R$ {formula['cancelados_direct']:.2f} vs API: Ecommerce R$ {ec_api['cancelados']:.2f} / Direct R$ {dir_api['cancelados']:.2f}.",
            )

    if criticos > 0:
        status_auditoria = "DIVERGENTE"
    elif not consultou_api:
        status_auditoria = "APROVADO_SEM_API" if (boleto_data and boleto_data.get("valor") is not None) else "ATENCAO"
    elif atencoes > 0:
        status_auditoria = "ATENCAO"
    else:
        status_auditoria = "APROVADO"

    return _to_json_safe({
        "status_auditoria": status_auditoria,
        "consultou_api": consultou_api,
        "erro_api": erro_api,
        "criterio_frete_usado": criterio_escolhido,
        "mensalidade_contratada": mensalidade_contratada,
        "aliquota_contratada_pct": aliquota_contratada_pct,
        "tolerancia_reais": tolerancia_reais,
        "valor_esperado_api": valor_esperado_api,
        "diferenca_nf_boleto": diferenca_nf_boleto,
        "diferenca_nf_api": diferenca_nf_api,
        "nfse": nfse_data,
        "boleto": boleto_data,
        "api_resumo": api_resumo,
        "comparativo_linhas": comparativo_linhas,
        "alertas": alertas,
    })


def gerar_html_relatorio_auditoria_vnda(auditoria_dict: dict[str, Any]) -> str:
    det = auditoria_dict.get("detalhes") or {}
    nfse = det.get("nfse") or {}
    formula = nfse.get("formula") or {}
    boleto = det.get("boleto") or {}
    api_res = det.get("api_resumo") or {}
    linhas = det.get("comparativo_linhas") or []
    alertas = det.get("alertas") or []
    cancs = api_res.get("cancelados_detalhe") or []

    def _brl(v: Any) -> str:
        if v is None:
            return "-"
        val = float(v)
        return f"R$ {val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    st = str(auditoria_dict.get("status_auditoria") or "PENDENTE")
    cor_st = {
        "APROVADO": ("#065f46", "#d1fae5", "#10b981"),
        "APROVADO_SEM_API": ("#1e40af", "#dbeafe", "#3b82f6"),
        "ATENCAO": ("#92400e", "#fef3c7", "#f59e0b"),
        "DIVERGENTE": ("#991b1b", "#fee2e2", "#ef4444"),
    }.get(st, ("#334155", "#f1f5f9", "#64748b"))

    linhas_html = ""
    if linhas:
        for ln in linhas:
            st_l = ln.get("status", "OK")
            cor_l = "#065f46" if st_l == "OK" else "#991b1b"
            linhas_html += (
                f"<tr><td>{html.escape(str(ln.get('item', '')))}</td>"
                f"<td class='num'>{_brl(ln.get('nf_valor'))}</td>"
                f"<td class='num'>{_brl(ln.get('api_valor'))}</td>"
                f"<td class='num' style='color:{cor_l};font-weight:700'>{_brl(ln.get('diferenca'))}</td>"
                f"<td style='color:{cor_l};font-weight:700'>{html.escape(st_l)}</td></tr>"
            )
    else:
        linhas_html = (
            f"<tr><td>Mensalidade Fixa</td><td class='num'>{_brl(formula.get('mensalidade'))}</td><td class='num'>-</td><td class='num'>-</td><td>-</td></tr>"
            f"<tr><td>Confirmados Ecommerce</td><td class='num'>{_brl(formula.get('confirmados_ecommerce'))}</td><td class='num'>-</td><td class='num'>-</td><td>-</td></tr>"
            f"<tr><td>Cancelados Ecommerce</td><td class='num'>{_brl(formula.get('cancelados_ecommerce'))}</td><td class='num'>-</td><td class='num'>-</td><td>-</td></tr>"
            f"<tr><td>Confirmados Direct</td><td class='num'>{_brl(formula.get('confirmados_direct'))}</td><td class='num'>-</td><td class='num'>-</td><td>-</td></tr>"
            f"<tr><td>Cancelados Direct</td><td class='num'>{_brl(formula.get('cancelados_direct'))}</td><td class='num'>-</td><td class='num'>-</td><td>-</td></tr>"
            f"<tr><td>Comissão Total ({formula.get('aliquota_principal_pct', 1):.2f}%)</td><td class='num'>{_brl(formula.get('comissao_total_calculada'))}</td><td class='num'>-</td><td class='num'>-</td><td>-</td></tr>"
            f"<tr><td><b>Valor Líquido NFS-e</b></td><td class='num'><b>{_brl(auditoria_dict.get('valor_liquido_nfse'))}</b></td><td class='num'>-</td><td class='num'>-</td><td>-</td></tr>"
        )

    alertas_html = "".join(
        f"<li><b>[{html.escape(str(a.get('nivel')))}] {html.escape(str(a.get('titulo')))}:</b> {html.escape(str(a.get('detalhe')))}</li>"
        for a in alertas
    )

    cancs_html = ""
    if cancs:
        rows_c = "".join(
            f"<tr><td>{html.escape(str(c.get('code')))}</td>"
            f"<td>{html.escape(str(c.get('channel')))}</td>"
            f"<td>{html.escape(str(c.get('confirmed_at') or '-'))}</td>"
            f"<td>{html.escape(str(c.get('canceled_at') or '-'))}</td>"
            f"<td class='num'>{_brl(c.get('sem_frete'))}</td>"
            f"<td class='num'>{_brl(c.get('com_frete'))}</td></tr>"
            for c in cancs[:60]
        )
        cancs_html = f"""
        <h3>Pedidos Cancelados Apurados na API Olist Vnda ({len(cancs)} no período)</h3>
        <table>
          <thead><tr><th>Pedido</th><th>Canal</th><th>Confirmado</th><th>Cancelado</th><th class="num">Sem Frete</th><th class="num">Com Frete</th></tr></thead>
          <tbody>{rows_c}</tbody>
        </table>"""

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>Auditoria NFS-e Olist Vnda #{html.escape(str(auditoria_dict.get('numero_nfse')))}</title>
<style>
  @page {{ size: A4 portrait; margin: 12mm; }}
  body {{ font-family: Arial, sans-serif; color: #0f172a; font-size: 11px; margin: 0; }}
  .head {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #0f172a; padding-bottom: 8px; margin-bottom: 12px; }}
  .badge {{ padding: 4px 10px; border-radius: 4px; font-weight: 800; color: {cor_st[0]}; background: {cor_st[1]}; border: 1px solid {cor_st[2]}; }}
  .grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-bottom: 12px; }}
  .card {{ border: 1px solid #cbd5e1; border-radius: 4px; padding: 7px 9px; background: #f8fafc; }}
  .card span {{ display: block; font-size: 9px; text-transform: uppercase; color: #64748b; font-weight: 700; }}
  .card strong {{ font-size: 13px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 6px; margin-bottom: 12px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 5px 7px; text-align: left; }}
  th {{ background: #f1f5f9; font-weight: 700; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .desc {{ background: #f8fafc; border: 1px solid #cbd5e1; padding: 8px; border-radius: 4px; font-size: 10px; margin-bottom: 12px; }}
  @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="margin-bottom:10px;text-align:right;">
    <button onclick="window.print()" style="padding:6px 12px;font-weight:700;cursor:pointer;">🖨️ Imprimir / Salvar PDF</button>
  </div>
  <div class="head">
    <div>
      <div style="font-size:15px;font-weight:800;">Relatório de Auditoria — NFS-e Olist Vnda nº {html.escape(str(auditoria_dict.get('numero_nfse')))}</div>
      <div style="font-size:10px;color:#475569;">Emissão: {html.escape(str(auditoria_dict.get('dt_emissao') or '-'))} • Período Apurado: {html.escape(str(auditoria_dict.get('periodo_inicio') or '-'))} a {html.escape(str(auditoria_dict.get('periodo_fim') or '-'))}</div>
    </div>
    <div class="badge">{html.escape(st)}</div>
  </div>
  <div class="grid">
    <div class="card"><span>Valor Líquido NFS-e</span><strong>{_brl(auditoria_dict.get('valor_liquido_nfse'))}</strong></div>
    <div class="card"><span>Boleto / Vencimento</span><strong>{_brl(auditoria_dict.get('valor_boleto'))}</strong><div style="font-size:9px;color:#475569;">{html.escape(str(auditoria_dict.get('dt_vencimento_boleto') or '-'))}</div></div>
    <div class="card"><span>Esperado API Vnda</span><strong>{_brl(auditoria_dict.get('valor_esperado_api'))}</strong></div>
    <div class="card"><span>Diferença NFS-e vs API</span><strong>{_brl(auditoria_dict.get('diferenca_nf_api'))}</strong></div>
  </div>
  <div class="desc"><b>Descrição do Serviço (NFS-e):</b> {html.escape(str(auditoria_dict.get('descricao_servico') or ''))}</div>
  <h3>Memória de Cálculo Comparativa (NFS-e × API Olist Vnda)</h3>
  <table>
    <thead><tr><th>Componente</th><th class="num">Cobrado NFS-e</th><th class="num">Apurado API Vnda</th><th class="num">Diferença</th><th>Status</th></tr></thead>
    <tbody>{linhas_html}</tbody>
  </table>
  <h3>Parecer e Alertas da Auditoria</h3>
  <ul>{alertas_html}</ul>
  {cancs_html}
</body>
</html>"""
