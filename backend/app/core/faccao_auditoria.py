from __future__ import annotations

import io
import re
import unicodedata
import xml.etree.ElementTree as ET
from typing import Any, Optional

from pypdf import PdfReader

_STOPWORDS_MODELO = {
    "VESTIDO",
    "BLUSA",
    "SAIA",
    "CALCA",
    "SHORTS",
    "SHORT",
    "CONJUNTO",
    "MACACAO",
    "CROPPED",
    "CAMISA",
    "CAMISETA",
    "CASACO",
    "JAQUETA",
    "REGATA",
    "BODY",
    "BATA",
    "LONGO",
    "CURTO",
    "MIDI",
    "DE",
    "DA",
    "DO",
    "DOS",
    "DAS",
    "COM",
    "SEM",
    "PARA",
    "EM",
}

_UNIDADES_METRO = {"MT", "M", "M2", "MTS", "METRO", "METROS"}
_UNIDADES_UNITARIAS = {"UN", "UND", "UNID", "PC", "PÇ", "PEC", "PECA", "PEÇAS", "PAR"}


def normalizar_texto_busca(txt: str) -> str:
    s = unicodedata.normalize("NFKD", str(txt or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s).strip().upper()


def normalizar_codigo_produto(cod: Optional[str]) -> str:
    raw = str(cod or "").strip().upper()
    if not raw:
        return ""
    if raw.isdigit():
        return str(int(raw))
    return raw


def normalizar_numero_nf(num: Optional[str]) -> str:
    dig = re.sub(r"\D", "", str(num or ""))
    if dig:
        return str(int(dig))
    return str(num or "").strip()


def _parse_float_br(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s:
        return 0.0
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1:
        partes = s.split(".")
        s = "".join(partes[:-1]) + "." + partes[-1]
    try:
        return float(s)
    except ValueError:
        return 0.0


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _find_child(parent: Optional[ET.Element], name: str) -> Optional[ET.Element]:
    if parent is None:
        return None
    alvo = name.lower()
    for child in parent:
        if _local_name(child.tag).lower() == alvo:
            return child
    return None


def _find_descendant_text(root: Optional[ET.Element], tag_names: list[str]) -> str:
    if root is None:
        return ""
    alvos = {t.lower() for t in tag_names}
    for el in root.iter():
        if _local_name(el.tag).lower() in alvos and (el.text or "").strip():
            return el.text.strip()
    return ""


def _find_direct_text(parent: Optional[ET.Element], tag_names: list[str]) -> str:
    if parent is None:
        return ""
    for t in tag_names:
        el = _find_child(parent, t)
        if el is not None and (el.text or "").strip():
            return el.text.strip()
    return ""


def _extrair_data_iso(raw: str) -> str:
    s = str(raw or "").strip()
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m_iso:
        return m_iso.group(1)
    m_br = re.match(r"^(\d{2})/(\d{2})/(\d{4})", s)
    if m_br:
        return f"{m_br.group(3)}-{m_br.group(2)}-{m_br.group(1)}"
    return ""


def parse_xml_nfe_remessa(xml_str: str) -> dict[str, Any]:
    """Lê XML de NF-e (procNFe ou NFe) e extrai cabeçalho + todos os itens <det>."""
    raw = str(xml_str or "").lstrip("\ufeff").strip()
    if not raw:
        raise ValueError("Conteúdo XML vazio.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"XML inválido: {exc}") from exc

    inf_nfe = None
    for el in root.iter():
        if _local_name(el.tag).lower() == "infnfe":
            inf_nfe = el
            break
    if inf_nfe is None:
        raise ValueError("XML não contém bloco <infNFe> de NF-e válido.")

    ide = _find_child(inf_nfe, "ide")
    emit = _find_child(inf_nfe, "emit")
    dest = _find_child(inf_nfe, "dest")
    total = _find_child(inf_nfe, "total")
    icms_tot = _find_child(total, "ICMSTot")
    inf_adic = _find_child(inf_nfe, "infAdic")

    chave = re.sub(r"\D", "", (inf_nfe.attrib.get("Id") or "").replace("NFe", ""))
    if len(chave) != 44:
        chave_prot = re.sub(r"\D", "", _find_descendant_text(root, ["chNFe"]))
        if len(chave_prot) == 44:
            chave = chave_prot

    numero_nf = normalizar_numero_nf(_find_direct_text(ide, ["nNF"]))
    serie = _find_direct_text(ide, ["serie"])
    data_emissao = _extrair_data_iso(_find_direct_text(ide, ["dhEmi", "dEmi"]))
    nat_op = _find_direct_text(ide, ["natOp"])

    emit_cnpj = re.sub(r"\D", "", _find_direct_text(emit, ["CNPJ", "CPF"]))
    emit_nome = _find_direct_text(emit, ["xNome", "xFant"])
    dest_cnpj = re.sub(r"\D", "", _find_direct_text(dest, ["CNPJ", "CPF"]))
    dest_nome = _find_direct_text(dest, ["xNome"])

    v_prod = _parse_float_br(_find_direct_text(icms_tot, ["vProd"]))
    v_nf = _parse_float_br(_find_direct_text(icms_tot, ["vNF", "vProd"]))
    if v_nf <= 0 and v_prod > 0:
        v_nf = v_prod

    inf_cpl = _find_direct_text(inf_adic, ["infCpl"])

    itens: list[dict[str, Any]] = []
    cfop_principal = ""
    idx = 0
    for el in inf_nfe:
        if _local_name(el.tag).lower() != "det":
            continue
        idx += 1
        prod = _find_child(el, "prod")
        if prod is None:
            continue
        try:
            n_item = int(el.attrib.get("nItem") or idx)
        except ValueError:
            n_item = idx

        codigo = _find_direct_text(prod, ["cProd"])
        descricao = _find_direct_text(prod, ["xProd"])
        ncm = re.sub(r"\D", "", _find_direct_text(prod, ["NCM"]))
        cfop = re.sub(r"\D", "", _find_direct_text(prod, ["CFOP"]))
        unidade = (_find_direct_text(prod, ["uCom"]) or "UN").upper()
        q_com = _parse_float_br(_find_direct_text(prod, ["qCom"]))
        v_un = _parse_float_br(_find_direct_text(prod, ["vUnCom"]))
        v_tot = _parse_float_br(_find_direct_text(prod, ["vProd"]))

        if not cfop_principal and cfop:
            cfop_principal = cfop
        if v_tot <= 0 and q_com > 0 and v_un > 0:
            v_tot = round(q_com * v_un, 2)
        if v_un <= 0 and q_com > 0 and v_tot > 0:
            v_un = round(v_tot / q_com, 4)

        itens.append({
            "numero_item": n_item,
            "codigo_produto": codigo,
            "descricao": descricao,
            "ncm": ncm,
            "cfop": cfop,
            "unidade": unidade,
            "quantidade": round(q_com, 4),
            "valor_unitario": round(v_un, 4),
            "valor_total": round(v_tot, 2),
        })

    if v_nf <= 0 and itens:
        v_nf = round(sum(it["valor_total"] for it in itens), 2)
    if v_prod <= 0 and itens:
        v_prod = round(sum(it["valor_total"] for it in itens), 2)

    return {
        "numero_nf": numero_nf,
        "serie": serie,
        "chave_acesso": chave,
        "data_emissao": data_emissao,
        "cfop_principal": cfop_principal,
        "natureza_operacao": nat_op,
        "emit_cnpj": emit_cnpj,
        "emit_nome": emit_nome,
        "dest_cnpj": dest_cnpj,
        "dest_nome": dest_nome,
        "valor_produtos": round(v_prod, 2),
        "valor_nf": round(v_nf, 2),
        "inf_cpl": inf_cpl,
        "itens": itens,
    }


def _extrair_itens_texto_danfe(texto: str) -> list[dict[str, Any]]:
    """Extrai itens da seção DADOS DOS PRODUTOS / SERVIÇOS de um DANFE textual."""
    linhas = [re.sub(r"\s+", " ", ln).strip() for ln in texto.splitlines() if ln.strip()]

    # Filtra somente o trecho após DADOS DOS PRODUTOS (quando presente)
    inicio_idx = 0
    for i, ln in enumerate(linhas):
        if "DADOS DOS PRODUTOS" in ln.upper():
            inicio_idx = i + 1
            break
    fim_idx = len(linhas)
    for i in range(inicio_idx, len(linhas)):
        up = linhas[i].upper()
        if "CÁLCULO DO ISSQN" in up or "CALCULO DO ISSQN" in up or "DADOS ADICIONAIS" in up:
            fim_idx = i
            break
    trecho = linhas[inicio_idx:fim_idx]

    # Padrão principal: <COD> <DESCRICAO> <NCM 8d> <CST 3d> <CFOP 4d> <UN> <QTD> <VUN> <VTOT> ...
    pat_item = re.compile(
        r"^([A-Za-z0-9._/-]{2,20})\s+(.+?)\s+(\d{8})\s+(\d{3,4})\s+(\d{4})\s+"
        r"([A-Za-zÇç0-9]{1,6})\s+([\d.,]+)\s+([\d.,]+)\s+([\d.,]+)(?:\s+[\d.,]+)*$"
    )
    # Padrão alternativo quando a linha quebra entre descrição e números
    pat_tail = re.compile(
        r"(\d{8})\s+(\d{3,4})\s+(\d{4})\s+([A-Za-zÇç0-9]{1,6})\s+([\d.,]+)\s+([\d.,]+)\s+([\d.,]+)"
    )

    itens: list[dict[str, Any]] = []
    buffer_desc = ""
    buffer_cod = ""

    for ln in trecho:
        if any(
            h in ln.upper()
            for h in ("CÓDIGO", "CODIGO DESCRI", "DESCRIÇÃO DO PRODUTO", "NCM/SH", "VALOR TOTAL", "VALOR UNIT")
        ):
            continue
        if ln.startswith("[Codebar") or "Codebar" in ln:
            continue

        m = pat_item.match(ln)
        if m:
            cod, desc, ncm, _cst, cfop, un, qtd_s, vun_s, vtot_s = m.groups()
            q_com = _parse_float_br(qtd_s)
            v_un = _parse_float_br(vun_s)
            v_tot = _parse_float_br(vtot_s)
            itens.append({
                "numero_item": len(itens) + 1,
                "codigo_produto": cod.strip(),
                "descricao": desc.strip(),
                "ncm": ncm,
                "cfop": cfop,
                "unidade": un.upper(),
                "quantidade": round(q_com, 4),
                "valor_unitario": round(v_un, 4),
                "valor_total": round(v_tot, 2),
            })
            buffer_cod = ""
            buffer_desc = ""
            continue

        mt = pat_tail.search(ln)
        if mt and (buffer_cod or buffer_desc):
            ncm, _cst, cfop, un, qtd_s, vun_s, vtot_s = mt.groups()
            prefixo = ln[: mt.start()].strip()
            desc_full = f"{buffer_desc} {prefixo}".strip()
            q_com = _parse_float_br(qtd_s)
            v_un = _parse_float_br(vun_s)
            v_tot = _parse_float_br(vtot_s)
            itens.append({
                "numero_item": len(itens) + 1,
                "codigo_produto": buffer_cod or "ITEM",
                "descricao": desc_full or "Insumo",
                "ncm": ncm,
                "cfop": cfop,
                "unidade": un.upper(),
                "quantidade": round(q_com, 4),
                "valor_unitario": round(v_un, 4),
                "valor_total": round(v_tot, 2),
            })
            buffer_cod = ""
            buffer_desc = ""
            continue

        m_start = re.match(r"^(\d{3,15})\s+([A-Za-zÀ-ÿ].+)$", ln)
        if m_start and not re.search(r"\b\d{4}\b\s+[A-Z]{2,4}\s+[\d.,]+", ln):
            buffer_cod = m_start.group(1).strip()
            buffer_desc = m_start.group(2).strip()
        elif buffer_cod and not re.match(r"^FORNECEDOR:", ln.upper()):
            buffer_desc = f"{buffer_desc} {ln}".strip()

    return itens


def parse_danfe_pdf_remessa(pdf_bytes: bytes) -> dict[str, Any]:
    """Extrai dados e itens de um DANFE NF-e em PDF textual (ex.: Linx Microvix)."""
    if not pdf_bytes:
        raise ValueError("Arquivo PDF vazio.")

    reader = PdfReader(io.BytesIO(pdf_bytes))
    texto = "\n".join((p.extract_text() or "") for p in reader.pages).strip()
    if len(texto) < 40:
        raise ValueError(
            "PDF sem texto selecionável (imagem escaneada). "
            "Bipe/cole a Chave de Acesso (44 dígitos) ou informe o Nº da NF para buscar no Microvix/SEFAZ."
        )

    chave = ""
    for m_ch in re.finditer(r"(?:\d[\s.\-]?){44}", texto):
        dig = re.sub(r"\D", "", m_ch.group(0))
        if len(dig) == 44:
            chave = dig
            break

    numero_nf = ""
    m_nf = re.search(r"(?:N[oº°]\.?\s*|NF-e\s*N[oº°]?\.?\s*)(\d{3,9})", texto, re.IGNORECASE)
    if m_nf:
        numero_nf = normalizar_numero_nf(m_nf.group(1))
    elif chave:
        numero_nf = normalizar_numero_nf(chave[25:34])

    serie = ""
    m_ser = re.search(r"S[ÉE]RIE\s*[:.]?\s*(\d{1,3})", texto, re.IGNORECASE)
    if m_ser:
        serie = m_ser.group(1)

    data_emissao = ""
    m_dt = re.search(r"(?:EMISS[ÃA]O|DATA DA EMISS[ÃA]O)\s*[:.]?\s*(\d{2}/\d{2}/\d{4})", texto, re.IGNORECASE)
    if m_dt:
        data_emissao = _extrair_data_iso(m_dt.group(1))
    else:
        m_dt2 = re.search(r"\b(\d{2}/\d{2}/20\d{2})\b", texto)
        if m_dt2:
            data_emissao = _extrair_data_iso(m_dt2.group(1))

    valor_nf = 0.0
    m_vnf = re.search(
        r"VALOR TOTAL DA NOTA\s*[:.]?\s*(?:R\$\s*)?([\d.]+,\d{2})",
        texto,
        re.IGNORECASE,
    )
    if m_vnf:
        valor_nf = _parse_float_br(m_vnf.group(1))

    valor_prod = 0.0
    m_vprod = re.search(
        r"VALOR TOTAL DOS PRODUTOS\s*[:.]?\s*(?:R\$\s*)?([\d.]+,\d{2})",
        texto,
        re.IGNORECASE,
    )
    if m_vprod:
        valor_prod = _parse_float_br(m_vprod.group(1))

    cnpjs = [re.sub(r"\D", "", c) for c in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)]
    emit_cnpj = cnpjs[0] if len(cnpjs) >= 1 else ""
    dest_cnpj = cnpjs[1] if len(cnpjs) >= 2 else emit_cnpj

    inf_cpl = ""
    m_inf = re.search(
        r"INFORMAÇÕES COMPLEMENTARES\s*(.*?)(?:RESERVADO AO FISCO|$)",
        texto,
        re.IGNORECASE | re.DOTALL,
    )
    if m_inf:
        inf_cpl = re.sub(r"\s+", " ", m_inf.group(1)).strip()[:1000]

    itens = _extrair_itens_texto_danfe(texto)
    if not itens and not numero_nf and not chave:
        raise ValueError(
            "Não foi possível extrair os itens deste PDF DANFE. "
            "Use a Chave de Acesso (44 dígitos) ou o Nº da NF para buscar no Microvix/SEFAZ."
        )

    cfop_principal = itens[0]["cfop"] if itens else ""
    if valor_nf <= 0 and itens:
        valor_nf = round(sum(it["valor_total"] for it in itens), 2)
    if valor_prod <= 0:
        valor_prod = valor_nf

    return {
        "numero_nf": numero_nf,
        "serie": serie,
        "chave_acesso": chave,
        "data_emissao": data_emissao,
        "cfop_principal": cfop_principal,
        "natureza_operacao": "REMESSA PARA INDUSTRIALIZACAO" if cfop_principal.endswith("901") else "",
        "emit_cnpj": emit_cnpj,
        "emit_nome": "",
        "dest_cnpj": dest_cnpj,
        "dest_nome": "",
        "valor_produtos": round(valor_prod, 2),
        "valor_nf": round(valor_nf, 2),
        "inf_cpl": inf_cpl,
        "itens": itens,
    }


def classificar_categoria_insumo(descricao: str, unidade: str = "") -> str:
    d = normalizar_texto_busca(descricao)
    u = normalizar_texto_busca(unidade)

    if "FORRO" in d:
        return "FORRO"
    if "ENTRETELA" in d:
        return "ENTRETELA"
    if any(k in d for k in ("LASTEX", "ELASTICO")):
        return "LASTEX_ELASTICO"
    if "ETIQUETA" in d or "TAG " in d or d.startswith("TAG"):
        return "ETIQUETA"
    if "FITA " in d or d == "FITA" or "VIÉS" in d or "VIES" in d:
        return "FITA"
    if any(k in d for k in ("TECIDO", "LINHO", "LINEN", "VISCOSE", "TRICOLINE", "SARJA", "MALHA", "CREPE", "ALGODAO", "SEDA", "TULE", "RENDA")):
        return "TECIDO"
    if u in _UNIDADES_UNITARIAS or any(k in d for k in ("ZIPER", "PONTEIRA", "BOTAO", "FIVELA", "ARGOLA", "COLCHETE", "BOJO", "GANCHO")):
        return "AVIAMENTO_UN"
    return "OUTRO"


def _palavras_significativas_modelo(modelo: str) -> list[str]:
    norm = normalizar_texto_busca(modelo)
    tokens = [t for t in re.split(r"[^A-Z0-9]+", norm) if len(t) >= 3]
    especificas = [t for t in tokens if t not in _STOPWORDS_MODELO]
    return especificas or tokens


def auditar_remessa_faccao(
    *,
    itens: list[dict[str, Any]],
    qtd_pecas: float,
    vlr_mao_obra_peca: float,
    custo_esperado_peca: Optional[float] = None,
    meta_nfe: Optional[dict[str, Any]] = None,
    modelo: str = "",
    faccionista_nome: str = "",
    historico_precos: Optional[dict[str, dict[str, Any]]] = None,
    historico_modelo: Optional[dict[str, Any]] = None,
    remessa_duplicada: Optional[dict[str, Any]] = None,
    observacoes_romaneio: str = "",
    itens_faltantes_romaneio: Optional[list[dict[str, Any]]] = None,
    extras_cmv_peca: float = 0.0,
    preco_venda_peca: Optional[float] = None,
    meta_markup: float = 3.5,
) -> dict[str, Any]:
    """
    Executa a auditoria Raio-X item a item da NF-e 5901 cruzada com o lote da facção.
    Retorna totais de CMV, alertas gerais, diagnóstico por item e hipóteses de divergência.
    """
    meta = dict(meta_nfe or {})
    hist_map = historico_precos or {}
    qtd = max(0.0, float(qtd_pecas or 0.0))
    mo_peca = max(0.0, float(vlr_mao_obra_peca or 0.0))
    custo_esp = float(custo_esperado_peca) if custo_esperado_peca and float(custo_esperado_peca) > 0 else None

    # Normaliza índice do histórico por código exato e código sem zeros à esquerda
    hist_idx: dict[str, dict[str, Any]] = {}
    for k, v in hist_map.items():
        if not v:
            continue
        k_up = str(k).strip().upper()
        k_norm = normalizar_codigo_produto(k_up)
        hist_idx[k_up] = v
        if k_norm:
            hist_idx[k_norm] = v

    itens_norm: list[dict[str, Any]] = []
    for idx, raw in enumerate(itens or []):
        q_it = float(raw.get("quantidade") or 0.0)
        v_un = float(raw.get("valor_unitario") or 0.0)
        v_tot = float(raw.get("valor_total") or 0.0)
        if v_tot <= 0 and q_it > 0 and v_un > 0:
            v_tot = round(q_it * v_un, 2)
        if v_un <= 0 and q_it > 0 and v_tot > 0:
            v_un = round(v_tot / q_it, 4)

        rom_status = str(raw.get("romaneio_status") or "OK").strip().upper()
        if rom_status not in {"OK", "CODIGO_TROCADO", "QTD_DIFERENTE", "EXCEDENTE_NF"}:
            rom_status = "OK"
        rom_cod = str(raw.get("romaneio_codigo") or "").strip()
        rom_qtd_raw = raw.get("romaneio_qtd")
        rom_qtd = round(float(rom_qtd_raw), 4) if rom_qtd_raw not in (None, "") else None

        itens_norm.append({
            "numero_item": int(raw.get("numero_item") or (idx + 1)),
            "codigo_produto": str(raw.get("codigo_produto") or "").strip(),
            "descricao": str(raw.get("descricao") or "").strip(),
            "ncm": str(raw.get("ncm") or "").strip(),
            "cfop": str(raw.get("cfop") or "").strip(),
            "unidade": (str(raw.get("unidade") or "UN").strip() or "UN").upper(),
            "quantidade": round(q_it, 4),
            "valor_unitario": round(v_un, 4),
            "valor_total": round(v_tot, 2),
            "romaneio_status": rom_status,
            "romaneio_codigo": rom_cod,
            "romaneio_qtd": rom_qtd,
        })

    soma_itens_mp = round(sum(it["valor_total"] for it in itens_norm), 2)
    valor_nf_informado = round(float(meta.get("valor_nf") or 0.0), 2)
    total_mp = soma_itens_mp if soma_itens_mp > 0 else valor_nf_informado
    total_mo = round(qtd * mo_peca, 2)

    mp_por_peca = round(total_mp / qtd, 2) if qtd > 0 else 0.0
    custo_real_peca = round(mp_por_peca + mo_peca, 2) if qtd > 0 else round(mo_peca, 2)

    itens_auditados: list[dict[str, Any]] = []
    categorias_encontradas: set[str] = set()
    tem_etiqueta = False

    for it in itens_norm:
        cod = it["codigo_produto"]
        cod_norm = normalizar_codigo_produto(cod)
        desc = it["descricao"]
        un = it["unidade"]
        q_it = it["quantidade"]
        v_un = it["valor_unitario"]
        v_tot = it["valor_total"]

        cat = classificar_categoria_insumo(desc, un)
        categorias_encontradas.add(cat)
        if cat == "ETIQUETA":
            tem_etiqueta = True

        consumo_pç = round(q_it / qtd, 4) if qtd > 0 else 0.0
        custo_pç = round(v_tot / qtd, 2) if qtd > 0 else 0.0
        part_pct = round((v_tot / total_mp) * 100.0, 1) if total_mp > 0 else 0.0

        hist = hist_idx.get(cod.upper()) or hist_idx.get(cod_norm)
        hist_out: Optional[dict[str, Any]] = None
        if hist and float(hist.get("preco_medio") or 0.0) > 0:
            p_med = float(hist["preco_medio"])
            desvio_pct = round(((v_un - p_med) / p_med) * 100.0, 1) if v_un > 0 else -100.0
            hist_out = {
                "preco_medio": round(p_med, 4),
                "ultimo_preco": round(float(hist.get("ultimo_preco") or p_med), 4),
                "min_preco": round(float(hist.get("min_preco") or p_med), 4),
                "max_preco": round(float(hist.get("max_preco") or p_med), 4),
                "ocorrencias": int(hist.get("ocorrencias") or 1),
                "ultima_nf": str(hist.get("ultima_nf") or ""),
                "ultima_data": str(hist.get("ultima_data") or ""),
                "desvio_pct": desvio_pct,
                "origem_historico": str(hist.get("origem_historico") or "TITULO_ITEM"),
                "preco_compra_depara": hist.get("preco_compra_depara"),
                "fator_conversao": hist.get("fator_conversao"),
            }

        alertas_item: list[dict[str, str]] = []
        sev_rank = 0  # 0=OK, 1=ATENCAO, 2=CRITICO

        def _add_alerta_item(sev: str, codigo: str, msg: str) -> None:
            nonlocal sev_rank
            rank = 2 if sev == "CRITICO" else 1
            if rank > sev_rank:
                sev_rank = rank
            alertas_item.append({"severidade": sev, "codigo": codigo, "mensagem": msg})

        # 1. Preço ou total zerado
        if v_un <= 0 or v_tot <= 0:
            _add_alerta_item(
                "CRITICO",
                "PRECO_ZERADO",
                "Valor unitário/total zerado na NF-e 5901 — distorce o custo da MP.",
            )

        # 2. Divergência aritmética qtd x vUn != vProd
        calc_tot = q_it * v_un
        if q_it > 0 and v_un > 0 and abs(calc_tot - v_tot) > max(0.05, q_it * 0.002):
            _add_alerta_item(
                "CRITICO",
                "DIVERGENCIA_ARITMETICA",
                f"Qtd × V.Unit ({calc_tot:.2f}) diverge do Total da linha ({v_tot:.2f}).",
            )

        # 3. Comparativo histórico de preço unitário
        if hist_out and v_un > 0:
            desv = hist_out["desvio_pct"]
            p_med = hist_out["preco_medio"]
            ref_hist = f"média histórica R$ {p_med:.4f}" + (
                f" (últ. NF {hist_out['ultima_nf']})" if hist_out["ultima_nf"] else ""
            )
            if abs(desv) >= 25.0:
                sinal = "+" if desv > 0 else ""
                _add_alerta_item(
                    "CRITICO",
                    "PRECO_FORA_CURVA_CRITICO",
                    f"Preço unitário {sinal}{desv:.1f}% vs {ref_hist}.",
                )
            elif abs(desv) >= 12.0:
                sinal = "+" if desv > 0 else ""
                _add_alerta_item(
                    "ATENCAO",
                    "PRECO_FORA_CURVA_ATENCAO",
                    f"Preço unitário {sinal}{desv:.1f}% vs {ref_hist}.",
                )

        # 4. Rolo inteiro / consumo excessivo em metros
        if un in _UNIDADES_METRO and qtd > 0:
            if consumo_pç >= 8.0 or (cat in ("LASTEX_ELASTICO", "FITA") and q_it >= 100.0):
                _add_alerta_item(
                    "ATENCAO",
                    "POSSIVEL_ROLO_INTEIRO",
                    f"Consumo de {consumo_pç:.2f} {un}/peça ({q_it:.2f} {un} no lote) — possível rolo inteiro faturado neste lote (conferir sobra/rateio).",
                )
            elif cat in ("TECIDO", "FORRO") and (consumo_pç > 4.5 or consumo_pç < 0.35):
                _add_alerta_item(
                    "ATENCAO",
                    "CONSUMO_TECIDO_ATIPICO",
                    f"Consumo de {cat.lower()} fora da faixa usual: {consumo_pç:.2f} {un}/peça.",
                )

        # 5. Aviamento unitário incompatível com a grade
        if cat == "AVIAMENTO_UN" and un in _UNIDADES_UNITARIAS and qtd > 0:
            frac = abs(consumo_pç - round(consumo_pç))
            if q_it < qtd:
                _add_alerta_item(
                    "ATENCAO",
                    "AVIAMENTO_MENOR_GRADE",
                    f"Quantidade ({q_it:.0f} {un}) é menor que a grade de {qtd:.0f} peças.",
                )
            elif frac > 0.01:
                _add_alerta_item(
                    "ATENCAO",
                    "AVIAMENTO_NAO_MULTIPLO",
                    f"Quantidade ({q_it:.2f} {un}) não é múltipla da grade ({qtd:.0f} peças → {consumo_pç:.2f}/pç).",
                )

        # 6. Conferência lado a lado com o Romaneio Físico
        rom_status_it = it.get("romaneio_status") or "OK"
        rom_cod_it = it.get("romaneio_codigo") or ""
        rom_qtd_it = it.get("romaneio_qtd")
        if rom_status_it == "CODIGO_TROCADO":
            ref_txt = rom_cod_it or "divergente"
            _add_alerta_item(
                "CRITICO",
                "ROMANEIO_CODIGO_TROCADO",
                f"Código trocado (Romaneio × NF-e): na NF saiu código {cod or '-'}, mas no Romaneio físico consta Ref. {ref_txt}.",
            )
        elif rom_status_it == "QTD_DIFERENTE":
            qtd_pap_txt = f"{rom_qtd_it:.2f}" if rom_qtd_it is not None else "divergente"
            _add_alerta_item(
                "CRITICO",
                "ROMANEIO_QTD_DIFERENTE",
                f"Quantidade divergente (Romaneio × NF-e): na NF saiu {q_it:.2f} {un}, mas no Romaneio físico consta {qtd_pap_txt} {un}.",
            )
        elif rom_status_it == "EXCEDENTE_NF":
            _add_alerta_item(
                "CRITICO",
                "ROMANEIO_ITEM_EXCEDENTE",
                "Item faturado na NF-e 5901 que não consta no Romaneio físico.",
            )

        severidade = "CRITICO" if sev_rank == 2 else ("ATENCAO" if sev_rank == 1 else "OK")
        itens_auditados.append({
            **it,
            "categoria": cat,
            "consumo_por_peca": consumo_pç,
            "custo_por_peca": custo_pç,
            "participacao_mp_pct": part_pct,
            "historico": hist_out,
            "severidade": severidade,
            "alertas": alertas_item,
        })

    # Ordena do maior peso financeiro para o menor
    itens_auditados.sort(key=lambda x: (-x["valor_total"], x["numero_item"]))

    # Alertas Globais
    alertas_gerais: list[dict[str, str]] = []

    if valor_nf_informado > 0 and soma_itens_mp > 0 and abs(soma_itens_mp - valor_nf_informado) > 0.05:
        alertas_gerais.append({
            "severidade": "CRITICO",
            "codigo": "SOMA_ITENS_DIVERGENTE",
            "titulo": "Soma dos itens diverge do Valor Total da NF-e",
            "detalhe": (
                f"Os itens listados somam R$ {soma_itens_mp:.2f}, enquanto o total informado na NF-e é "
                f"R$ {valor_nf_informado:.2f} (diferença de R$ {abs(soma_itens_mp - valor_nf_informado):.2f})."
            ),
        })

    if remessa_duplicada:
        fav_dup = remessa_duplicada.get("favorecido") or "Outra faccionista"
        mod_dup = remessa_duplicada.get("modelo") or "-"
        doc_dup = remessa_duplicada.get("numero_doc") or "-"
        dt_dup = remessa_duplicada.get("dt_vencimento") or "-"
        alertas_gerais.append({
            "severidade": "CRITICO",
            "codigo": "REMESSA_5901_DUPLICADA",
            "titulo": "NF-e 5901 já vinculada a outro lançamento de Facção",
            "detalhe": (
                f"Esta remessa já está associada ao título Doc {doc_dup} ({fav_dup} • Modelo: {mod_dup} • Venc: {dt_dup}). "
                f"Verifique se o rateio entre dois lotes é intencional para não duplicar o custo da MP."
            ),
        })

    cfop_p = re.sub(r"\D", "", str(meta.get("cfop_principal") or ""))
    if cfop_p and not cfop_p.endswith("901"):
        alertas_gerais.append({
            "severidade": "ATENCAO",
            "codigo": "CFOP_DIFERENTE_5901",
            "titulo": f"CFOP principal ({cfop_p}) fora de Remessa para Industrialização (5901/6901)",
            "detalhe": "Confira se a nota vinculada é realmente a NF-e de remessa de insumos para industrialização.",
        })

    delta_peca: Optional[float] = None
    delta_lote: Optional[float] = None
    if custo_esp is not None and qtd > 0:
        delta_peca = round(custo_real_peca - custo_esp, 2)
        delta_lote = round(delta_peca * qtd, 2)
        pct_desvio = abs(delta_peca) / custo_esp if custo_esp > 0 else 0.0
        if abs(delta_peca) >= 2.00 or pct_desvio >= 0.05:
            sev_custo = "CRITICO"
        elif abs(delta_peca) >= 0.50:
            sev_custo = "ATENCAO"
        else:
            sev_custo = ""
        if sev_custo:
            sinal = "+" if delta_peca > 0 else ""
            alertas_gerais.append({
                "severidade": sev_custo,
                "codigo": "DIVERGENCIA_CUSTO_ESPERADO",
                "titulo": f"Custo Real diverge do Romaneio ({sinal}R$ {delta_peca:.2f}/peça)",
                "detalhe": (
                    f"Custo apurado (NF 5901 + Facção) = R$ {custo_real_peca:.2f}/pç vs "
                    f"Esperado = R$ {custo_esp:.2f}/pç → impacto total de {sinal}R$ {delta_lote:.2f} nas {qtd:.0f} peças."
                ),
            })

    emit_cnpj = re.sub(r"\D", "", str(meta.get("emit_cnpj") or ""))
    dest_cnpj = re.sub(r"\D", "", str(meta.get("dest_cnpj") or ""))
    inf_cpl = str(meta.get("inf_cpl") or "")
    if emit_cnpj and dest_cnpj and emit_cnpj == dest_cnpj:
        inf_norm = normalizar_texto_busca(inf_cpl)
        primeiro_nome_fac = normalizar_texto_busca(faccionista_nome).split(" ")[0] if faccionista_nome.strip() else ""
        palavras_mod = _palavras_significativas_modelo(modelo)
        citou_fac = bool(primeiro_nome_fac and len(primeiro_nome_fac) >= 3 and primeiro_nome_fac in inf_norm)
        citou_mod = any(p in inf_norm for p in palavras_mod)
        if not citou_fac and not citou_mod:
            alertas_gerais.append({
                "severidade": "ATENCAO",
                "codigo": "SEM_RASTREABILIDADE_INFCPL",
                "titulo": "NF-e 5901 sem rastreabilidade da faccionista/modelo em Dados Adicionais",
                "detalhe": (
                    "O destinatário é a própria empresa e o campo Informações Complementares não cita o nome da faccionista "
                    "nem o modelo produzido, dificultando conferência futura no Microvix."
                ),
            })

    # Itens do Romaneio físico que ficaram ausentes na NF-e 5901
    faltantes_norm: list[dict[str, Any]] = []
    for raw_f in itens_faltantes_romaneio or []:
        cod_f = str(raw_f.get("codigo_romaneio") or "").strip()
        desc_f = str(raw_f.get("descricao") or "").strip()
        un_f = (str(raw_f.get("unidade") or "UN").strip() or "UN").upper()
        qtd_f = round(float(raw_f.get("quantidade_romaneio") or 0.0), 4)
        if not desc_f and not cod_f:
            continue
        faltantes_norm.append({
            "codigo_romaneio": cod_f,
            "descricao": desc_f,
            "unidade": un_f,
            "quantidade_romaneio": qtd_f,
        })
        alertas_gerais.append({
            "severidade": "CRITICO",
            "codigo": "ROMANEIO_ITEM_FALTANTE",
            "titulo": "Item do Romaneio ausente na NF-e 5901",
            "detalhe": (
                f"Entregue no Romaneio físico: Ref. {cod_f or '-'} — {desc_f or 'Insumo'} "
                f"({qtd_f:g} {un_f}), porém não foi faturado na NF-e 5901."
            ),
        })

    # Comparativo contra lotes anteriores do mesmo modelo (Camada 1)
    if historico_modelo and float(historico_modelo.get("mp_media_peca") or 0.0) > 0 and mp_por_peca > 0:
        mp_hist = float(historico_modelo["mp_media_peca"])
        desvio_mod_pct = ((mp_por_peca - mp_hist) / mp_hist) * 100.0
        if abs(desvio_mod_pct) >= 12.0:
            sinal_m = "+" if desvio_mod_pct > 0 else ""
            ult_nf_m = historico_modelo.get("ultima_nf") or "-"
            qtd_lotes_m = int(historico_modelo.get("lotes_anteriores") or 1)
            alertas_gerais.append({
                "severidade": "ATENCAO",
                "codigo": "MODELO_VARIACAO_LOTE_ANTERIOR",
                "titulo": f"MP/peça do modelo variou {sinal_m}{desvio_mod_pct:.1f}% vs lotes anteriores",
                "detalhe": (
                    f"MP/peça atual = R$ {mp_por_peca:.2f} vs média de R$ {mp_hist:.2f} "
                    f"em {qtd_lotes_m} lote(s) anterior(es) deste modelo (últ. NF {ult_nf_m})."
                ),
            })

    # Produto Acabado: Extras CMV (etiquetas/piloto) + Preço de Venda + Markup + Margem (Camada 3)
    extras_cmv = max(0.0, round(float(extras_cmv_peca or 0.0), 2))
    cmv_completo_peca = round(custo_real_peca + extras_cmv, 2)
    pv_val = round(float(preco_venda_peca), 2) if preco_venda_peca and float(preco_venda_peca) > 0 else None
    meta_mkp = max(1.0, round(float(meta_markup or 3.5), 2))
    markup_real: Optional[float] = None
    margem_bruta_pct: Optional[float] = None
    lucro_bruto_lote: Optional[float] = None
    if pv_val is not None and pv_val > 0:
        if cmv_completo_peca > 0:
            markup_real = round(pv_val / cmv_completo_peca, 2)
        margem_bruta_pct = round(((pv_val - cmv_completo_peca) / pv_val) * 100.0, 1)
        if qtd > 0:
            lucro_bruto_lote = round((pv_val - cmv_completo_peca) * qtd, 2)
        if markup_real is not None and markup_real < meta_mkp:
            alertas_gerais.append({
                "severidade": "ATENCAO",
                "codigo": "MARKUP_ABAIXO_META",
                "titulo": f"Markup real ({markup_real:.2f}x) abaixo da meta ({meta_mkp:.2f}x)",
                "detalhe": (
                    f"Com CMV completo de R$ {cmv_completo_peca:.2f}/pç e Preço de Venda R$ {pv_val:.2f}, "
                    f"a margem bruta ficou em {margem_bruta_pct:.1f}% (abaixo do markup alvo {meta_mkp:.2f}x)."
                ),
            })

    # Repercute itens críticos/atenção no resumo global preservando severidade de cada alerta
    itens_criticos = [it for it in itens_auditados if it["severidade"] == "CRITICO"]
    itens_atencao = [it for it in itens_auditados if it["severidade"] == "ATENCAO"]
    for it in itens_criticos + itens_atencao:
        for al in it["alertas"]:
            alertas_gerais.append({
                "severidade": al["severidade"],
                "codigo": al["codigo"],
                "titulo": f"Item {it['codigo_produto'] or it['numero_item']} — {it['descricao']}",
                "detalhe": al["mensagem"],
            })

    # Motor de Hipóteses Técnicas de Divergência
    hipoteses: list[str] = []
    if custo_esp is not None and delta_peca is not None and abs(delta_peca) >= 0.50 and qtd > 0:
        # Hipótese 1: Peça piloto diluída no lote
        custo_com_piloto_total = round((total_mp + total_mo) / (qtd + 1.0), 2)
        custo_mp_com_piloto = round((total_mp / (qtd + 1.0)) + mo_peca, 2)
        if abs(custo_com_piloto_total - custo_esp) <= 1.20:
            hipoteses.append(
                f"Peça piloto diluída no cálculo esperado: dividindo MP+MO por {qtd + 1:.0f} peças (lote + 1 piloto) "
                f"chega-se a R$ {custo_com_piloto_total:.2f}/pç (muito próximo dos R$ {custo_esp:.2f} do romaneio)."
            )
        elif abs(custo_mp_com_piloto - custo_esp) <= 1.20:
            hipoteses.append(
                f"Consumo da peça piloto incluso na NF-e: dividindo a MP por {qtd + 1:.0f} peças + MO R$ {mo_peca:.2f} "
                f"obtém-se R$ {custo_mp_com_piloto:.2f}/pç (próximo dos R$ {custo_esp:.2f} esperados)."
            )

        # Hipótese 2: Itens com rolo inteiro ou desvio histórico
        for it in itens_auditados:
            for al in it["alertas"]:
                if al["codigo"] == "POSSIVEL_ROLO_INTEIRO":
                    hipoteses.append(
                        f"Possível sobra de rolo inteiro em {it['codigo_produto']} ({it['descricao']}): "
                        f"R$ {it['valor_total']:.2f} integrais no lote (R$ {it['custo_por_peca']:.2f}/pç)."
                    )
                elif al["codigo"].startswith("PRECO_FORA_CURVA") and it["historico"]:
                    p_med = it["historico"]["preco_medio"]
                    dif_linha = round(it["valor_total"] - (it["quantidade"] * p_med), 2)
                    sinal_l = "+" if dif_linha > 0 else ""
                    hipoteses.append(
                        f"Variação de custo médio em {it['codigo_produto']} ({it['descricao']}): "
                        f"saiu a R$ {it['valor_unitario']:.4f} vs média R$ {p_med:.4f} "
                        f"(impacto de {sinal_l}R$ {dif_linha:.2f} no lote / {sinal_l}R$ {dif_linha / qtd:.2f}/pç)."
                    )

        # Hipótese 3: Principais ofensores da MP
        if itens_auditados:
            top2 = itens_auditados[:2]
            resumo_top = "; ".join(
                f"{t['codigo_produto'] or t['numero_item']} {t['descricao'][:30]} ({t['participacao_mp_pct']:.1f}% = R$ {t['custo_por_peca']:.2f}/pç)"
                for t in top2
            )
            hipoteses.append(f"Principais componentes da MP nesta NF-e: {resumo_top}.")

    # Alerta automático de etiqueta/tag ausente na NF-e 5901 (custo frequentemente lançado fora da remessa)
    if qtd > 0 and not tem_etiqueta and len(itens_auditados) > 0:
        hipoteses.append(
            "Etiquetas de marca/composição ou TAGs não identificadas na NF-e 5901: "
            "verifique se esse custo está sendo rateado em Extras CMV (planilha/ficha técnica)."
        )

    tem_critico = any(a["severidade"] == "CRITICO" for a in alertas_gerais)
    tem_atencao = any(a["severidade"] == "ATENCAO" for a in alertas_gerais)
    if tem_critico:
        status_auditoria = "DIVERGENTE"
    elif tem_atencao:
        status_auditoria = "ATENCAO"
    else:
        status_auditoria = "CONFORME"

    return {
        "status_auditoria": status_auditoria,
        "resumo": {
            "modelo": modelo,
            "faccionista_nome": faccionista_nome,
            "qtd_pecas": round(qtd, 2),
            "vlr_mao_obra_peca": round(mo_peca, 2),
            "total_mao_obra": total_mo,
            "total_mp": round(total_mp, 2),
            "soma_itens_mp": soma_itens_mp,
            "valor_nf_informado": valor_nf_informado,
            "mp_por_peca": mp_por_peca,
            "custo_real_peca": custo_real_peca,
            "extras_cmv_peca": extras_cmv,
            "cmv_completo_peca": cmv_completo_peca,
            "preco_venda_peca": pv_val,
            "meta_markup": meta_mkp,
            "markup_real": markup_real,
            "margem_bruta_pct": margem_bruta_pct,
            "lucro_bruto_lote": lucro_bruto_lote,
            "custo_esperado_peca": round(custo_esp, 2) if custo_esp is not None else None,
            "delta_peca": delta_peca,
            "delta_lote": delta_lote,
            "total_itens": len(itens_auditados),
            "itens_criticos": len(itens_criticos),
            "itens_atencao": len(itens_atencao),
            "observacoes_romaneio": observacoes_romaneio.strip(),
            "historico_modelo": historico_modelo,
        },
        "alertas_gerais": alertas_gerais,
        "hipoteses_divergencia": hipoteses,
        "itens_auditados": itens_auditados,
        "itens_faltantes_romaneio": faltantes_norm,
    }
