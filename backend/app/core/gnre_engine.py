"""
Motor isolado de emissão de guias interestaduais (DIFAL/FCP):
  - Parser de XML NF-e (<vICMSUFDest>, <vFCPUFDest>, <entrega>, <emit>, <dest>)
  - Webservice Nacional GNRE v2.00 (SEFAZ-PE, mTLS com Certificado A1)
  - Webservice SEFAZ-ES DUA-e v1.01 (SOAP 1.2 + obtenção do PDF oficial)
  - Gerador de Lote XML SP (<TLote_GNRE>) e leitor de retorno DARE-SP (.zip / .pdf)
  - Espelho HTML imprimível com código de barras Interleaved 2-of-5 (SVG)
"""
from __future__ import annotations

import base64
from datetime import date, datetime, timedelta
from decimal import Decimal
import html
import io
import json
import os
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
import zlib
from typing import Any, Optional

from pypdf import PdfReader, PdfWriter
import requests

from .sefaz_dfe import _pem_temp_files

UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO",
    "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
    "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}

URLS_GNRE = {
    "PRODUCAO": {
        "recepcao": "https://www.gnre.pe.gov.br/gnreWS/services/GnreLoteRecepcao",
        "consulta": "https://www.gnre.pe.gov.br/gnreWS/services/GnreResultadoLote",
    },
    "HOMOLOGACAO": {
        "recepcao": "https://www.testegnre.pe.gov.br/gnreWS/services/GnreLoteRecepcao",
        "consulta": "https://www.testegnre.pe.gov.br/gnreWS/services/GnreResultadoLote",
    },
}

URLS_SEFAZ_ES = {
    "PRODUCAO": "https://app.sefaz.es.gov.br/WsDua/DuaService.asmx",
    "HOMOLOGACAO": "https://homologacao.sefaz.es.gov.br/WsDua/DuaService.asmx",
}

MUNICIPIOS_ES_MAP: dict[str, str] = {
    "3200102": "56014", "320010": "56014",
    "3200169": "57177", "320016": "57177",
    "3200136": "57339", "320013": "57339",
    "3200201": "56030", "320020": "56030",
    "3200300": "56057", "320030": "56057",
    "3200359": "57193", "320035": "57193",
    "3200409": "56073", "320040": "56073",
    "3200508": "56090", "320050": "56090",
    "3200607": "56111", "320060": "56111",
    "3200706": "56138", "320070": "56138",
    "3200805": "56154", "320080": "56154",
    "3200904": "56170", "320090": "56170",
    "3201001": "56197", "320100": "56197",
    "3201100": "56219", "320110": "56219",
    "3201159": "07587", "320115": "07587",
    "3201209": "56235", "320120": "56235",
    "3201308": "56251", "320130": "56251",
    "3201407": "56278", "320140": "56278",
    "3201506": "56294", "320150": "56294",
    "3201605": "56316", "320160": "56316",
    "3201704": "56332", "320170": "56332",
    "3201803": "56359", "320180": "56359",
    "3201902": "56375", "320190": "56375",
    "3202009": "56391", "320200": "56391",
    "3202108": "56413", "320210": "56413",
    "3202207": "56430", "320220": "56430",
    "3202256": "11142", "320225": "11142",
    "3202306": "56456", "320230": "56456",
    "3202405": "56472", "320240": "56472",
    "3202454": "57096", "320245": "57096",
    "3202504": "56499", "320250": "56499",
    "3202553": "60119", "320255": "60119",
    "3202603": "56510", "320260": "56510",
    "3202652": "29319", "320265": "29319",
    "3202702": "56537", "320270": "56537",
    "3202801": "56553", "320280": "56553",
    "3202900": "56570", "320290": "56570",
    "3203007": "56596", "320300": "56596",
    "3203056": "57134", "320305": "57134",
    "3203106": "56618", "320310": "56618",
    "3203130": "57215", "320313": "57215",
    "3203163": "57231", "320316": "57231",
    "3203205": "56634", "320320": "56634",
    "3203304": "56650", "320330": "56650",
    "3203320": "07609", "320332": "07609",
    "3203346": "29297", "320334": "29297",
    "3203353": "57070", "320335": "57070",
    "3203403": "56677", "320340": "56677",
    "3203502": "56693", "320350": "56693",
    "3203601": "56715", "320360": "56715",
    "3203700": "56731", "320370": "56731",
    "3203809": "56758", "320380": "56758",
    "3203908": "56774", "320390": "56774",
    "3204005": "56790", "320400": "56790",
    "3204054": "57150", "320405": "57150",
    "3204104": "56812", "320410": "56812",
    "3204203": "56839", "320420": "56839",
    "3204252": "07625", "320425": "07625",
    "3204302": "56855", "320430": "56855",
    "3204351": "57118", "320435": "57118",
    "3204401": "56871", "320440": "56871",
    "3204500": "56898", "320450": "56898",
    "3204559": "57258", "320455": "57258",
    "3204609": "56910", "320460": "56910",
    "3204658": "29335", "320465": "29335",
    "3204708": "56936", "320470": "56936",
    "3204807": "56952", "320480": "56952",
    "3204906": "56979", "320490": "56979",
    "3204955": "07641", "320495": "07641",
    "3205002": "56995", "320500": "56995",
    "3205010": "07668", "320501": "07668",
    "3205036": "57274", "320503": "57274",
    "3205069": "57290", "320506": "57290",
    "3205101": "57010", "320510": "57010",
    "3205150": "29351", "320515": "29351",
    "3205176": "07684", "320517": "07684",
    "3205200": "57037", "320520": "57037",
    "3205309": "57053", "320530": "57053",
}


def _escape_xml(val: Any) -> str:
    if val is None:
        return ""
    return (
        str(val)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _limpar_texto_xsd(txt: Any) -> str:
    s = unicodedata.normalize("NFD", str(txt or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^A-Za-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip().upper()


def _extrair_tag(xml: str, tag_name: str) -> Optional[str]:
    if not xml or not tag_name:
        return None
    padrao = rf"<(?:[a-zA-Z0-9_]+:)?{re.escape(tag_name)}(?:\s[^>]*)?>([\s\S]*?)</(?:[a-zA-Z0-9_]+:)?{re.escape(tag_name)}>"
    m = re.search(padrao, str(xml), re.IGNORECASE)
    return html.unescape(m.group(1).strip()) if m else None


def extrair_dados_nfe_difal(xml_text: str) -> dict[str, Any]:
    """
    Lê XML de NF-e e extrai dados de GNRE/DIFAL (UF destino, valores vICMSUFDest/vFCPUFDest,
    chave 44 dígitos, emitente e destinatário). Rejeita operações internas e divergência de entrega.
    """
    if not xml_text or not isinstance(xml_text, str):
        raise ValueError("Conteúdo XML da NF-e vazio ou inválido.")

    m_inf = re.search(
        r"<(?:[a-zA-Z0-9_]+:)?infNFe\b([^>]*)>([\s\S]*?)</(?:[a-zA-Z0-9_]+:)?infNFe>",
        xml_text,
        re.IGNORECASE,
    )
    inf_attrs = m_inf.group(1) if m_inf else ""
    inf_body = m_inf.group(2) if m_inf else xml_text

    chave_nfe: Optional[str] = None
    m_id = re.search(r'\bId\s*=\s*["\'](?:NFe)?(\d{44})["\']', inf_attrs, re.IGNORECASE) or re.search(
        r'<infNFe\s+[^>]*Id=["\']NFe(\d{44})["\']', xml_text, re.IGNORECASE
    )
    if m_id:
        chave_nfe = m_id.group(1)
    else:
        ch_prot = _extrair_tag(xml_text, "chNFe")
        if ch_prot and re.fullmatch(r"\d{44}", ch_prot):
            chave_nfe = ch_prot

    ide_blk = _extrair_tag(inf_body, "ide") or inf_body
    emit_blk = _extrair_tag(inf_body, "emit")
    dest_blk = _extrair_tag(inf_body, "dest")
    entrega_blk = _extrair_tag(inf_body, "entrega")
    icms_tot_blk = _extrair_tag(inf_body, "ICMSTot")

    if not emit_blk or not dest_blk or not icms_tot_blk:
        raise ValueError("Estrutura obrigatória da NF-e incompleta (<emit>, <dest> ou <ICMSTot> ausentes).")

    numero_nf = _extrair_tag(ide_blk, "nNF") or ""
    serie_nf = _extrair_tag(ide_blk, "serie") or "1"
    id_dest = _extrair_tag(ide_blk, "idDest") or ""

    emit_cnpj = re.sub(r"\D", "", _extrair_tag(emit_blk, "CNPJ") or _extrair_tag(emit_blk, "CPF") or "")
    emit_razao = _extrair_tag(emit_blk, "xNome") or ""
    ender_emit = _extrair_tag(emit_blk, "enderEmit") or emit_blk
    uf_emit = (_extrair_tag(ender_emit, "UF") or "").upper().strip()
    emit_lgr = _extrair_tag(ender_emit, "xLgr") or ""
    emit_nro = _extrair_tag(ender_emit, "nro") or ""
    emit_endereco = " ".join(x for x in (emit_lgr, emit_nro) if x).strip()
    emit_mun = re.sub(r"\D", "", _extrair_tag(ender_emit, "cMun") or "")
    emit_cep = re.sub(r"\D", "", _extrair_tag(ender_emit, "CEP") or "")

    ender_dest = _extrair_tag(dest_blk, "enderDest")
    if not ender_dest:
        raise ValueError("Bloco <enderDest> ausente no XML da NF-e.")
    uf_dest = (_extrair_tag(ender_dest, "UF") or "").upper().strip()
    dest_ibge = re.sub(r"\D", "", _extrair_tag(ender_dest, "cMun") or "")
    dest_mun_nome = _extrair_tag(ender_dest, "xMun") or ""

    dest_cnpj = re.sub(r"\D", "", _extrair_tag(dest_blk, "CNPJ") or "")
    dest_cpf = re.sub(r"\D", "", _extrair_tag(dest_blk, "CPF") or "")
    dest_doc = dest_cnpj or dest_cpf
    dest_tipo_doc = "CNPJ" if dest_cnpj else ("CPF" if dest_cpf else None)
    dest_nome = _extrair_tag(dest_blk, "xNome") or ""

    if entrega_blk:
        uf_ent = (_extrair_tag(entrega_blk, "UF") or "").upper().strip()
        mun_ent = re.sub(r"\D", "", _extrair_tag(entrega_blk, "cMun") or "")
        if uf_ent and uf_ent != "EX" and uf_ent != uf_dest:
            raise ValueError(
                f"Bloqueio preventivo na NF {numero_nf}: UF do Destinatário ({uf_dest}) difere da UF de Entrega ({uf_ent})."
            )
        if mun_ent:
            dest_ibge = mun_ent

    if not chave_nfe or not numero_nf or not emit_cnpj or not uf_dest:
        raise ValueError("Chave 44 dígitos, número da NF, emitente ou UF destino ausentes no XML.")
    if uf_dest not in UFS_VALIDAS:
        raise ValueError(f"UF de destino inválida ou exterior ('{uf_dest}') na NF {numero_nf}.")
    if (uf_emit and uf_emit == uf_dest) or id_dest == "1":
        raise ValueError(f"Operação interna ({uf_emit} -> {uf_dest}) na NF {numero_nf}: não gera GNRE DIFAL.")

    v_difal_str = _extrair_tag(icms_tot_blk, "vICMSUFDest")
    v_fcp_str = _extrair_tag(icms_tot_blk, "vFCPUFDest")
    valor_difal = Decimal(v_difal_str or "0")
    valor_fcp = Decimal(v_fcp_str or "0")
    valor_total = (valor_difal + valor_fcp).quantize(Decimal("0.01"))
    if valor_total <= 0:
        raise ValueError(f"NF {numero_nf} ({uf_dest}) sem valor de DIFAL/FCP (<vICMSUFDest> = 0).")

    dh_emi = _extrair_tag(ide_blk, "dhEmi") or _extrair_tag(ide_blk, "dEmi") or date.today().isoformat()
    data_emissao_nf = dh_emi[:10]

    tipo_guia = "DUA_ES" if uf_dest == "ES" else ("DARE_SP" if uf_dest == "SP" else "GNRE")

    return {
        "chave_nfe": chave_nfe,
        "numero_nf": re.sub(r"\D", "", numero_nf) or numero_nf,
        "serie_nf": serie_nf,
        "data_emissao_nf": data_emissao_nf,
        "uf_favorecida": uf_dest,
        "tipo_guia": tipo_guia,
        "codigo_receita": "100102",
        "emit_cnpj": emit_cnpj,
        "emit_razao": emit_razao[:200],
        "emit_endereco": emit_endereco[:200],
        "emit_municipio": emit_mun[-5:] if emit_mun else "",
        "emit_uf": uf_emit,
        "emit_cep": emit_cep,
        "dest_nome": dest_nome[:200],
        "dest_doc": dest_doc,
        "dest_tipo_doc": dest_tipo_doc,
        "dest_municipio": dest_mun_nome[:120],
        "dest_ibge": dest_ibge,
        "valor_difal": valor_difal.quantize(Decimal("0.01")),
        "valor_fcp": valor_fcp.quantize(Decimal("0.01")),
        "valor_total": valor_total,
    }


def construir_xml_guias_gnre(lista_guias: list[dict[str, Any]], dados_empresa: dict[str, Any]) -> str:
    """Constrói os nós <TDadosGNRE versao="2.00"> respeitando regras específicas de cada UF."""
    hoje = date.today().isoformat()
    primeira = lista_guias[0] if lista_guias else {}
    raw_mun = re.sub(r"\D", "", str(dados_empresa.get("municipio") or primeira.get("emit_municipio") or ""))
    emit_cnpj = re.sub(r"\D", "", str(dados_empresa.get("cnpj") or primeira.get("emit_cnpj") or ""))
    emit_razao = _escape_xml(_limpar_texto_xsd(dados_empresa.get("razao_social") or primeira.get("emit_razao") or "EMPRESA EMITENTE")[:60])
    emit_end = _escape_xml(_limpar_texto_xsd(dados_empresa.get("endereco") or primeira.get("emit_endereco") or "RUA PRINCIPAL")[:60])
    emit_mun = _escape_xml(raw_mun[-5:] if raw_mun else "27408")
    emit_uf = _escape_xml((dados_empresa.get("uf") or primeira.get("emit_uf") or "BA").upper().strip()[:2])
    emit_cep = _escape_xml(re.sub(r"\D", "", str(dados_empresa.get("cep") or primeira.get("emit_cep") or "")))

    cod_chave_uf = {
        "MA": 94, "MS": 88, "PR": 107, "SC": 84,
        "PB": 99, "SE": 77, "GO": 102,
    }

    blocos: list[str] = []
    for g in lista_guias:
        uf_fav = str(g.get("uf_favorecida") or "").upper().strip()
        if len(uf_fav) != 2:
            raise ValueError(f"UF Favorecida inválida na NF {g.get('numero_nf')}.")

        chave_nfe = str(g.get("chave_nfe") or "").strip()
        num_nf = str(g.get("numero_nf") or "").strip()
        dt_emi_nf = str(g.get("data_emissao_nf") or hoje)[:10]
        dt_venc = str(g.get("dt_vencimento") or hoje)[:10]
        dt_pgto = str(g.get("dt_pagamento") or dt_venc or hoje)[:10]
        receita = str(g.get("codigo_receita") or "100102").strip()

        val_difal = Decimal(str(g.get("valor_difal") or g.get("valor_total") or "0")).quantize(Decimal("0.01"))
        val_fcp = Decimal(str(g.get("valor_fcp") or "0")).quantize(Decimal("0.01"))
        val_total = Decimal(str(g.get("valor_total") or (val_difal + val_fcp))).quantize(Decimal("0.01"))

        campos_extras: list[tuple[int, str]] = []
        if uf_fav not in ("PE", "RN", "DF", "RS") and chave_nfe:
            campos_extras.append((cod_chave_uf.get(uf_fav, 55), chave_nfe))
        if uf_fav == "RJ" and dt_emi_nf:
            campos_extras.append((117, dt_emi_nf))

        xml_extras = ""
        if campos_extras:
            itens_ce = "\n".join(
                f"                  <campoExtra>\n                    <codigo>{c}</codigo>\n                    <valor>{_escape_xml(v)}</valor>\n                  </campoExtra>"
                for c, v in campos_extras
            )
            xml_extras = f"\n                <camposExtras>\n{itens_ce}\n                </camposExtras>"

        tipo_doc = "10"
        doc_origem = num_nf
        if uf_fav in ("RJ", "SC", "PE"):
            tipo_doc = "24"
            doc_origem = chave_nfe
        elif uf_fav in ("AL", "RN", "DF", "RS"):
            tipo_doc = "22"
            doc_origem = chave_nfe

        xml_doc = (
            f'\n                <documentoOrigem tipo="{_escape_xml(tipo_doc)}">{_escape_xml(doc_origem)}</documentoOrigem>'
            if doc_origem
            else ""
        )
        xml_conv = "\n                <convenio>093/15</convenio>" if uf_fav == "AL" else ""

        if uf_fav == "SE":
            agora = date.today()
            mes_ap = f"{agora.month:02d}"
            ano_ap = str(agora.year)
        else:
            ano_ap = dt_emi_nf[:4]
            mes_ap = dt_emi_nf[5:7]

        xml_ref = (
            f"\n                <referencia>\n                  <periodo>0</periodo>\n                  <mes>{_escape_xml(mes_ap)}</mes>\n                  <ano>{_escape_xml(ano_ap)}</ano>\n                </referencia>"
        )

        dest_doc = re.sub(r"\D", "", str(g.get("dest_doc") or ""))
        dest_tipo = str(g.get("dest_tipo_doc") or ("CNPJ" if len(dest_doc) == 14 else ("CPF" if len(dest_doc) == 11 else "")))
        xml_dest = ""
        if dest_doc and dest_tipo in ("CNPJ", "CPF"):
            nome_limpo = _escape_xml(_limpar_texto_xsd(g.get("dest_nome") or "")[:60])
            mun5 = _escape_xml(re.sub(r"\D", "", str(g.get("dest_ibge") or ""))[-5:])
            xml_dest = (
                f"\n                <contribuinteDestinatario>\n"
                f"                  <identificacao>\n"
                f"                    <{dest_tipo}>{_escape_xml(dest_doc)}</{dest_tipo}>\n"
                f"                  </identificacao>\n"
                f"                  <razaoSocial>{nome_limpo}</razaoSocial>\n"
                f"                  <municipio>{mun5}</municipio>\n"
                f"                </contribuinteDestinatario>"
            )

        xml_fecp = f'\n                <valor tipo="12">{val_fcp:.2f}</valor>' if (uf_fav == "SE" and val_fcp > 0) else ""
        val_11 = f"{val_difal:.2f}" if (uf_fav == "SE" and val_fcp > 0) else f"{val_total:.2f}"

        blocos.append(
            f"""          <TDadosGNRE versao="2.00">
            <ufFavorecida>{_escape_xml(uf_fav)}</ufFavorecida>
            <tipoGnre>0</tipoGnre>
            <contribuinteEmitente>
              <identificacao>
                <CNPJ>{_escape_xml(emit_cnpj)}</CNPJ>
              </identificacao>
              <razaoSocial>{emit_razao}</razaoSocial>
              <endereco>{emit_end}</endereco>
              <municipio>{emit_mun}</municipio>
              <uf>{emit_uf}</uf>
              <cep>{emit_cep}</cep>
            </contribuinteEmitente>
            <itensGNRE>
              <item>
                <receita>{_escape_xml(receita)}</receita>{xml_doc}{xml_ref}
                <dataVencimento>{_escape_xml(dt_venc)}</dataVencimento>
                <valor tipo="11">{val_11}</valor>{xml_fecp}
                <valor tipo="21">{val_total:.2f}</valor>{xml_conv}{xml_dest}{xml_extras}
              </item>
            </itensGNRE>
            <valorGNRE>{val_total:.2f}</valorGNRE>
            <dataPagamento>{_escape_xml(dt_pgto)}</dataPagamento>
          </TDadosGNRE>"""
        )

    return "\n".join(blocos)


def montar_soap_lote_gnre(lista_guias: list[dict[str, Any]], dados_empresa: dict[str, Any]) -> str:
    xml_guias = construir_xml_guias_gnre(lista_guias, dados_empresa)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">
  <soap12:Header>
    <gnreCabecMsg xmlns="http://www.gnre.pe.gov.br/webservice/GnreLoteRecepcao">
      <versaoDados>2.00</versaoDados>
    </gnreCabecMsg>
  </soap12:Header>
  <soap12:Body>
    <gnreDadosMsg xmlns="http://www.gnre.pe.gov.br/webservice/GnreLoteRecepcao">
      <TLote_GNRE xmlns="http://www.gnre.pe.gov.br" versao="2.00">
        <guias>
{xml_guias}
        </guias>
      </TLote_GNRE>
    </gnreDadosMsg>
  </soap12:Body>
</soap12:Envelope>""".strip()


def gerar_xml_lote_sp_raw(lista_guias: list[dict[str, Any]], dados_empresa: dict[str, Any]) -> str:
    """Gera o XML <TLote_GNRE> puro para importação no portal DARE-SP (SEFAZ-SP)."""
    xml_guias = construir_xml_guias_gnre(lista_guias, dados_empresa)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<TLote_GNRE xmlns="http://www.gnre.pe.gov.br" versao="2.00">
  <guias>
{xml_guias}
  </guias>
</TLote_GNRE>""".strip()


def _post_soap_mtls(
    url: str,
    soap_action: str,
    xml_payload: str,
    pfx_bytes: bytes,
    senha: str,
    content_type_with_action: bool = False,
    timeout: int = 30,
) -> tuple[int, str]:
    ct = (
        f'application/soap+xml; charset=utf-8; action="{soap_action}"'
        if content_type_with_action
        else "application/soap+xml; charset=utf-8;"
    )
    headers = {
        "Content-Type": ct,
        "SOAPAction": soap_action,
    }
    verify_tls = os.getenv("SEFAZ_INSECURE_TLS", "").lower() != "true"
    with _pem_temp_files(pfx_bytes, senha) as (cert_path, key_path):
        resp = requests.post(
            url,
            data=xml_payload.encode("utf-8"),
            headers=headers,
            cert=(cert_path, key_path),
            timeout=timeout,
            verify=verify_tls,
        )
        return resp.status_code, resp.text


def enviar_lote_gnre(
    lista_guias: list[dict[str, Any]],
    dados_empresa: dict[str, Any],
    pfx_bytes: bytes,
    senha: str,
    ambiente: str = "PRODUCAO",
) -> str:
    amb_key = "PRODUCAO" if str(ambiente).upper() == "PRODUCAO" else "HOMOLOGACAO"
    url = URLS_GNRE[amb_key]["recepcao"]
    soap_xml = montar_soap_lote_gnre(lista_guias, dados_empresa)

    status_code, body = 0, ""
    for tentativa in range(1, 4):
        status_code, body = _post_soap_mtls(url, "processar", soap_xml, pfx_bytes, senha, timeout=30)
        transiente_http = status_code in (429, 502, 503, 504)
        transiente_197 = bool(re.search(r"<(?:[a-zA-Z0-9]+:)?codigo>\s*197\s*</", body))
        if (transiente_http or transiente_197) and tentativa < 3:
            time.sleep(2.5)
            continue
        break

    if status_code in (502, 503, 504):
        raise ValueError(f"Portal Nacional GNRE instável no momento (HTTP {status_code}).")

    recibo = _extrair_tag(body, "numero")
    if not recibo:
        cod = _extrair_tag(body, "codigo") or "N/A"
        desc = _extrair_tag(body, "descricao") or "Lote rejeitado pela SEFAZ GNRE."
        raise ValueError(f"Rejeição GNRE (Código {cod}): {desc}")
    return recibo.strip()


def consultar_lote_gnre(
    numero_recibo: str,
    pfx_bytes: bytes,
    senha: str,
    ambiente: str = "PRODUCAO",
    incluir_pdf: bool = True,
) -> str:
    amb_key = "PRODUCAO" if str(ambiente).upper() == "PRODUCAO" else "HOMOLOGACAO"
    url = URLS_GNRE[amb_key]["consulta"]
    tp_amb = "1" if amb_key == "PRODUCAO" else "2"

    def _montar_soap(com_pdf: bool) -> str:
        tag_pdf = "\n        <incluirPDFGuias>S</incluirPDFGuias>" if com_pdf else ""
        return f"""<?xml version="1.0" encoding="utf-8"?>
<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">
  <soap12:Header>
    <gnreCabecMsg xmlns="http://www.gnre.pe.gov.br/webservice/GnreResultadoLote">
      <versaoDados>2.00</versaoDados>
    </gnreCabecMsg>
  </soap12:Header>
  <soap12:Body>
    <gnreDadosMsg xmlns="http://www.gnre.pe.gov.br/webservice/GnreResultadoLote">
      <TConsLote_GNRE xmlns="http://www.gnre.pe.gov.br">
        <ambiente>{tp_amb}</ambiente>
        <numeroRecibo>{_escape_xml(numero_recibo)}</numeroRecibo>{tag_pdf}
      </TConsLote_GNRE>
    </gnreDadosMsg>
  </soap12:Body>
</soap12:Envelope>""".strip()

    def _enviar(com_pdf: bool) -> tuple[int, str]:
        soap_xml = _montar_soap(com_pdf)
        sc, bd = 0, ""
        for tentativa in range(1, 4):
            sc, bd = _post_soap_mtls(url, "consultar", soap_xml, pfx_bytes, senha, timeout=35)
            if sc in (429, 502, 503, 504) and tentativa < 3:
                time.sleep(2.0)
                continue
            break
        return sc, bd

    status_code, body = _enviar(incluir_pdf)
    if incluir_pdf and (
        status_code >= 500
        or (body and "incluirPDFGuias" in body and ("Fault" in body or "rejeit" in body.lower() or "schema" in body.lower()))
    ):
        _, body_fb = _enviar(False)
        if body_fb:
            return body_fb
    return body


def _normalizar_doc_origem(doc_raw: Optional[str]) -> str:
    if not doc_raw:
        return "SEM_NUMERO"
    limpo = re.sub(r"[^A-Za-z0-9]", "", str(doc_raw))
    if len(limpo) == 44 and limpo.isdigit():
        return str(int(limpo[25:34]))
    if limpo.isdigit():
        return str(int(limpo))
    return limpo


def extrair_resultado_lote_gnre(xml_retorno: str) -> dict[str, Any]:
    """Interpreta retorno de GnreResultadoLote e retorna guias emitidas ou motivos de rejeição."""
    sit_proc = _extrair_tag(xml_retorno, "situacaoProcess") or ""
    cod_sit = _extrair_tag(sit_proc, "codigo") if sit_proc else None
    desc_sit = _extrair_tag(sit_proc, "descricao") if sit_proc else None

    if cod_sit in ("400", "401"):
        return {"em_processamento": True, "guias": [], "rejeicoes": [], "pdf_guias_b64": ""}

    if cod_sit and cod_sit not in ("402", "403"):
        raise ValueError(f"Lote rejeitado pela SEFAZ GNRE: {desc_sit or 'Erro'} (Código {cod_sit})")

    pdf_lote_raw = _extrair_tag(xml_retorno, "pdfGuias") or ""
    pdf_lote_b64 = re.sub(r"\s+", "", pdf_lote_raw)

    guias: list[dict[str, Any]] = []
    rejeicoes: list[dict[str, Any]] = []

    for m in re.finditer(r"<(?:[a-zA-Z0-9_]+:)?guia\b[^>]*>([\s\S]*?)</(?:[a-zA-Z0-9_]+:)?guia>", xml_retorno, re.IGNORECASE):
        xg = m.group(1)
        uf = (_extrair_tag(xg, "ufFavorecida") or _extrair_tag(xg, "c01_UfFavorecida") or "").upper()
        doc_bruto = _extrair_tag(xg, "documentoOrigem") or _extrair_tag(xg, "c04_docOrigem")
        doc_norm = _normalizar_doc_origem(doc_bruto)
        sit_guia = _extrair_tag(xg, "situacaoGuia")

        m_chave = re.search(r"\b(\d{44})\b", xg)
        chave_nfe = m_chave.group(1) if m_chave else None
        if doc_norm == "SEM_NUMERO" and chave_nfe:
            doc_norm = _normalizar_doc_origem(chave_nfe)

        if sit_guia and sit_guia != "0":
            motivos = [
                html.unescape(mm.group(1).strip())
                for mm in re.finditer(r"<(?:[a-zA-Z0-9_]+:)?descricao>([^<]+)</", xg, re.IGNORECASE)
            ]
            rejeicoes.append({
                "documento_origem": doc_norm,
                "chave_nfe": chave_nfe,
                "uf": uf,
                "situacao": sit_guia,
                "motivo": " | ".join(motivos) or f"Guia rejeitada (situação {sit_guia})",
            })
            continue

        cod_barras = re.sub(r"\D", "", _extrair_tag(xg, "codigoBarras") or _extrair_tag(xg, "c30_codigoBarras") or "")
        lin_dig = re.sub(r"\D", "", _extrair_tag(xg, "linhaDigitavel") or _extrair_tag(xg, "c29_linhaDigitavel") or "") or cod_barras
        num_ctrl = _extrair_tag(xg, "nossoNumero") or _extrair_tag(xg, "c16_numeroControle") or _extrair_tag(xg, "numeroControle")
        val_str = _extrair_tag(xg, "valorGNRE") or _extrair_tag(xg, "c10_valorTotal") or _extrair_tag(xg, "valor") or "0"
        venc_str = _extrair_tag(xg, "dataVencimento") or _extrair_tag(xg, "c14_dataVencimento")
        pdf_item_b64 = re.sub(r"\s+", "", _extrair_tag(xg, "pdf") or _extrair_tag(xg, "pdfGuia") or "")

        if len(cod_barras) < 44:
            rejeicoes.append({
                "documento_origem": doc_norm,
                "chave_nfe": chave_nfe,
                "uf": uf,
                "situacao": sit_guia or "SEM_BARRAS",
                "motivo": "SEFAZ não retornou código de barras oficial válido.",
            })
            continue

        guias.append({
            "documento_origem": doc_norm,
            "chave_nfe": chave_nfe,
            "uf_favorecida": uf,
            "codigo_barras": cod_barras,
            "linha_digitavel": lin_dig,
            "numero_controle": num_ctrl,
            "valor": float(val_str or 0),
            "dt_vencimento": venc_str,
            "pdf_b64": pdf_item_b64,
        })

    return {"em_processamento": False, "guias": guias, "rejeicoes": rejeicoes, "pdf_guias_b64": pdf_lote_b64}


def separar_pdf_lote_gnre(pdf_lote_b64: str, guias_ret: list[dict[str, Any]]) -> dict[str, str]:
    """
    Divide o PDF consolidado <pdfGuias> retornado pela SEFAZ-PE em PDFs individuais por guia,
    indexando por chave_nfe (se existir) e documento_origem.
    """
    b64_limpo = re.sub(r"\s+", "", str(pdf_lote_b64 or ""))
    if not b64_limpo or not guias_ret:
        return {}
    try:
        raw_pdf = base64.b64decode(b64_limpo)
        reader = PdfReader(io.BytesIO(raw_pdf))
    except Exception:
        return {}

    n_pages = len(reader.pages)
    if n_pages == 0:
        return {}

    mapa_out: dict[str, str] = {}

    def _set_keys(g: dict[str, Any], val_b64: str) -> None:
        if g.get("chave_nfe"):
            mapa_out[str(g["chave_nfe"])] = val_b64
        doc = _normalizar_doc_origem(g.get("documento_origem") or g.get("numero_nf"))
        if doc and doc != "SEM_NUMERO":
            mapa_out[f"DOC:{doc}"] = val_b64

    if len(guias_ret) == 1:
        _set_keys(guias_ret[0], b64_limpo)
        return mapa_out

    textos_dig = [re.sub(r"\D", "", pg.extract_text() or "") for pg in reader.pages]
    paginas_por_idx: dict[int, list[int]] = {i: [] for i in range(len(guias_ret))}

    for pg_idx, txt_dig in enumerate(textos_dig):
        for g_idx, g in enumerate(guias_ret):
            ctrl = re.sub(r"\D", "", str(g.get("numero_controle") or "")).lstrip("0")
            bar44 = re.sub(r"\D", "", str(g.get("codigo_barras") or ""))
            chave = re.sub(r"\D", "", str(g.get("chave_nfe") or ""))
            doc = re.sub(r"\D", "", str(g.get("documento_origem") or g.get("numero_nf") or "")).lstrip("0")
            bateu = (
                (ctrl and len(ctrl) >= 6 and ctrl in txt_dig)
                or (bar44 and len(bar44) == 44 and bar44[:20] in txt_dig)
                or (chave and len(chave) == 44 and chave in txt_dig)
                or (doc and len(doc) >= 4 and doc in txt_dig)
            )
            if bateu:
                paginas_por_idx[g_idx].append(pg_idx)
                break

    for g_idx, g in enumerate(guias_ret):
        idxs = paginas_por_idx[g_idx]
        if not idxs and n_pages == len(guias_ret):
            idxs = [g_idx]
        if not idxs:
            continue
        w = PdfWriter()
        for p_i in idxs:
            w.add_page(reader.pages[p_i])
        out_buf = io.BytesIO()
        w.write(out_buf)
        _set_keys(g, base64.b64encode(out_buf.getvalue()).decode("ascii"))

    return mapa_out


def gerar_svg_i25(codigo: str) -> str:
    padroes = {
        "0": "NNWWN", "1": "WNNNW", "2": "NWNNW", "3": "WWNNN", "4": "NNWNW",
        "5": "WNWNN", "6": "NWWNN", "7": "NNNWW", "8": "WNNWN", "9": "NWNWN",
    }
    cod = re.sub(r"\D", "", codigo or "")
    if not cod or len(cod) % 2 != 0:
        return ""

    bars = ["1010"]
    for i in range(0, len(cod), 2):
        p1 = padroes[cod[i]]
        p2 = padroes[cod[i + 1]]
        for j in range(5):
            bars.append("111" if p1[j] == "W" else "1")
            bars.append("000" if p2[j] == "W" else "0")
    bars.append("11101")
    bin_str = "".join(bars)

    rects: list[str] = []
    x = 0.0
    idx = 0
    while idx < len(bin_str):
        ch = bin_str[idx]
        cnt = 0
        while idx < len(bin_str) and bin_str[idx] == ch:
            cnt += 1
            idx += 1
        w = cnt * 1.25
        if ch == "1":
            rects.append(f'<rect x="{x}" y="0" width="{w}" height="56" fill="#000"/>')
        x += w
    return f'<svg width="{x}" height="56" viewBox="0 0 {x} 56" xmlns="http://www.w3.org/2000/svg">{"".join(rects)}</svg>'


CSS_ESPELHO_GNRE_OFICIAL = """
.gnre-doc { border: 1.8px solid #000; background: #fff; color: #000; font-family: Arial, Helvetica, sans-serif; font-size: 9.5px; break-inside: avoid; }
.gnre-doc-hdr { display: grid; grid-template-columns: 118px 1fr 112px; border-bottom: 1.5px solid #000; }
.gnre-logo-cell { background: #111827; color: #fff; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 6px 8px; border-right: 1.5px solid #000; }
.gnre-logo-sigla { font-size: 20px; font-weight: 900; letter-spacing: 2px; line-height: 1; }
.gnre-logo-sub { font-size: 7.2px; letter-spacing: 0.6px; margin-top: 2px; opacity: 0.9; text-transform: uppercase; }
.gnre-title-cell { padding: 6px 10px; display: flex; flex-direction: column; justify-content: center; text-align: center; border-right: 1.5px solid #000; }
.gnre-title-main { font-size: 11px; font-weight: 800; letter-spacing: 0.2px; text-transform: uppercase; }
.gnre-title-sec { font-size: 8px; color: #334155; margin-top: 2px; }
.gnre-uf-cell { padding: 4px 8px; display: flex; flex-direction: column; justify-content: center; text-align: center; background: #f8fafc; }
.gnre-uf-val { font-size: 18px; font-weight: 900; line-height: 1.1; }
.gnre-body-grid { display: grid; grid-template-columns: 1.68fr 1fr; }
.gnre-col-esq { border-right: 1.5px solid #000; display: flex; flex-direction: column; }
.gnre-col-dir { display: flex; flex-direction: column; }
.gnre-row { display: grid; border-bottom: 1px solid #000; }
.gnre-row-2 { grid-template-columns: 1fr 1fr; }
.gnre-row-3 { grid-template-columns: 1.1fr 1fr 0.9fr; }
.gnre-cell { padding: 3.5px 6px; border-right: 1px solid #000; min-height: 27px; }
.gnre-cell:last-child { border-right: none; }
.gnre-c-full { padding: 3.5px 6px; border-bottom: 1px solid #000; min-height: 27px; }
.gnre-c-full:last-child { border-bottom: none; }
.gnre-lbl { display: block; font-size: 7.2px; font-weight: 700; color: #334155; text-transform: uppercase; margin-bottom: 1.5px; }
.gnre-val { font-size: 9.5px; font-weight: 700; color: #000; line-height: 1.25; }
.gnre-val-norm { font-size: 9px; font-weight: 400; color: #111827; line-height: 1.25; }
.gnre-val-dir { display: flex; justify-content: space-between; align-items: baseline; padding: 4px 7px; border-bottom: 1px solid #000; min-height: 27px; }
.gnre-val-dir .num { font-family: monospace; font-size: 10.5px; font-weight: 700; }
.gnre-total-box { background: #f1f5f9; border-bottom: 1.5px solid #000; padding: 5px 7px; display: flex; justify-content: space-between; align-items: center; }
.gnre-total-box .num { font-family: monospace; font-size: 13px; font-weight: 900; }
.gnre-aut-mec { flex: 1; padding: 4px 7px; min-height: 52px; display: flex; flex-direction: column; justify-content: space-between; }
.gnre-bar-area { border-top: 1.5px solid #000; padding: 6px 10px 7px 10px; background: #fff; }
.gnre-ld { font-family: 'Courier New', monospace; font-size: 11.5px; font-weight: 700; letter-spacing: 0.4px; text-align: center; margin-bottom: 5px; }
.gnre-svg-wrap { display: inline-block; padding: 3px 14px; background: #fff; }
.gnre-via-foot { display: flex; justify-content: space-between; font-size: 7.8px; font-weight: 700; color: #334155; margin-top: 4px; text-transform: uppercase; }
"""


def _fmt_cnpj_cpf(doc: Any) -> str:
    d = re.sub(r"\D", "", str(doc or ""))
    if len(d) == 14:
        return f"{d[0:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:14]}"
    if len(d) == 11:
        return f"{d[0:3]}.{d[3:6]}.{d[6:9]}-{d[9:11]}"
    return str(doc or "-")


def _fmt_cep(cep: Any) -> str:
    c = re.sub(r"\D", "", str(cep or ""))
    if len(c) == 8:
        return f"{c[0:5]}-{c[5:8]}"
    return c or "-"


def _fmt_ld_48(cod_barras: Any, lin_dig: Any) -> str:
    ld_raw = re.sub(r"\D", "", str(lin_dig or ""))
    bar44 = re.sub(r"\D", "", str(cod_barras or ""))
    if len(ld_raw) != 48 and len(bar44) == 44:
        montada = montar_linha_digitavel_48_de_44(bar44)
        if montada:
            return montada
    if len(ld_raw) == 48:
        return f"{ld_raw[0:11]}-{ld_raw[11]}  {ld_raw[12:23]}-{ld_raw[23]}  {ld_raw[24:35]}-{ld_raw[35]}  {ld_raw[36:47]}-{ld_raw[47]}"
    if len(ld_raw) == 44:
        return f"{ld_raw[0:11]} {ld_raw[11:22]} {ld_raw[22:33]} {ld_raw[33:44]}"
    return str(lin_dig or cod_barras or "")


def _descricao_receita_gnre(codigo: str) -> str:
    mapa = {
        "100102": "100102 - ICMS Consumidor Final Não Contribuinte Outra UF por Operação",
        "100110": "100110 - ICMS Consumidor Final Não Contribuinte Outra UF por Apuração",
        "100129": "100129 - ICMS Fundo Estadual de Combate à Pobreza por Operação",
        "100099": "100099 - ICMS Substituição Tributária por Operação",
    }
    cod = str(codigo or "100102").strip()
    return mapa.get(cod, cod)


def _bloco_espelho_gnre_interno(guia: dict[str, Any], via_label: str = "1ª VIA — BANCO / PAGAMENTO") -> str:
    ld_fmt = _fmt_ld_48(guia.get("codigo_barras"), guia.get("linha_digitavel"))
    svg_bc = gerar_svg_i25(str(guia.get("codigo_barras") or ""))

    val_tot = float(guia.get("valor_total") or 0)
    val_fcp = float(guia.get("valor_fcp") or 0)
    val_difal = float(guia.get("valor_difal") or 0)
    if val_difal <= 0 and val_tot > 0:
        val_difal = max(0.0, val_tot - val_fcp)

    def _fval(v: float) -> str:
        return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    dt_emi_nf = str(guia.get("data_emissao_nf") or "")[:10]
    ref_mm_aaaa = f"{dt_emi_nf[5:7]}/{dt_emi_nf[0:4]}" if re.match(r"^\d{4}-\d{2}-\d{2}$", dt_emi_nf) else "-"
    uf_fav = str(guia.get("uf_favorecida") or "-").upper()
    receita_cod = str(guia.get("codigo_receita") or "100102")
    receita_desc = _descricao_receita_gnre(receita_cod)
    conv_txt = "EC 87/2015 / Convênio ICMS 93/2015"
    emit_end_parts = [
        str(guia.get("emit_endereco") or "").strip(),
        str(guia.get("emit_municipio") or "").strip(),
        str(guia.get("emit_uf") or "").strip(),
        f"CEP {_fmt_cep(guia.get('emit_cep'))}" if guia.get("emit_cep") else "",
    ]
    emit_end_txt = " • ".join(p for p in emit_end_parts if p)
    dest_nome = str(guia.get("dest_nome") or "").strip()
    dest_doc_fmt = _fmt_cnpj_cpf(guia.get("dest_doc")) if guia.get("dest_doc") else "-"
    dest_mun = " • ".join(p for p in [str(guia.get("dest_municipio") or "").strip(), str(guia.get("dest_ibge") or "").strip()] if p)
    fcp_row = (
        f'<div class="gnre-val-dir"><div><span class="lbl">FCP / FECP</span></div><div class="num">R$ {_fval(val_fcp)}</div></div>'
        if val_fcp > 0
        else ""
    )

    tipo_guia = str(guia.get("tipo_guia") or "GNRE").upper()
    if tipo_guia == "DARE_SP":
        logo_sigla = "DARE-SP"
        logo_sub = "SEFAZ São Paulo"
        titulo_main = "Documento de Arrecadação de Receitas Estaduais — SP"
        titulo_sec = "DARE-SP / LOTE XML — Documento Auxiliar para Pagamento em Rede Bancária / PIX"
    elif tipo_guia == "DUA_ES":
        logo_sigla = "DUA-ES"
        logo_sub = "SEFAZ Espírito Santo"
        titulo_main = "Documento Único de Arrecadação — Espírito Santo"
        titulo_sec = "DUA-e SEFAZ-ES — Documento Auxiliar para Pagamento em Rede Bancária / PIX"
    else:
        logo_sigla = "GNRE"
        logo_sub = "Portal Nacional SEFAZ"
        titulo_main = "Guia Nacional de Recolhimento de Tributos Estaduais"
        titulo_sec = "GNRE ON-LINE — Documento Auxiliar para Pagamento em Rede Bancária / PIX"

    return f"""<div class="gnre-doc">
  <div class="gnre-doc-hdr">
    <div class="gnre-logo-cell">
      <div class="gnre-logo-sigla">{html.escape(logo_sigla)}</div>
      <div class="gnre-logo-sub">{html.escape(logo_sub)}</div>
    </div>
    <div class="gnre-title-cell">
      <div class="gnre-title-main">{html.escape(titulo_main)}</div>
      <div class="gnre-title-sec">{html.escape(titulo_sec)}</div>
    </div>
    <div class="gnre-uf-cell">
      <span class="lbl" style="margin-bottom:0;">01 - UF Favorecida</span>
      <div class="gnre-uf-val">{html.escape(uf_fav)}</div>
    </div>
  </div>
  <div class="gnre-body-grid">
    <div class="gnre-col-esq">
      <div class="gnre-row gnre-row-3">
        <div class="gnre-cell">
          <span class="lbl">02 - Código da Receita</span>
          <div class="gnre-val">{html.escape(receita_cod)}</div>
        </div>
        <div class="gnre-cell">
          <span class="lbl">03 - CNPJ/CPF Emitente</span>
          <div class="gnre-val">{html.escape(_fmt_cnpj_cpf(guia.get('emit_cnpj')))}</div>
        </div>
        <div class="gnre-cell">
          <span class="lbl">04 - Nº Doc. Origem</span>
          <div class="gnre-val">NF-e {html.escape(str(guia.get('numero_nf') or '-'))}</div>
        </div>
      </div>
      <div class="gnre-row gnre-row-3">
        <div class="gnre-cell">
          <span class="lbl">05 - Referência</span>
          <div class="gnre-val">{html.escape(ref_mm_aaaa)}</div>
        </div>
        <div class="gnre-cell">
          <span class="lbl">15 - Convênio / Protocolo</span>
          <div class="gnre-val-norm">{html.escape(conv_txt)}</div>
        </div>
        <div class="gnre-cell">
          <span class="lbl">16 - Nº de Controle</span>
          <div class="gnre-val" style="font-family:monospace;">{html.escape(str(guia.get('numero_controle') or '-'))}</div>
        </div>
      </div>
      <div class="gnre-c-full">
        <span class="lbl">Contribuinte Emitente (Razão Social / Endereço / Município / UF / CEP)</span>
        <div class="gnre-val">{html.escape(str(guia.get('emit_razao') or '-'))}</div>
        {f'<div class="gnre-val-norm">{html.escape(emit_end_txt)}</div>' if emit_end_txt else ''}
      </div>
      <div class="gnre-c-full">
        <span class="lbl">Contribuinte Destinatário (Nome / CPF-CNPJ / Município)</span>
        <div class="gnre-val">{html.escape(dest_nome or '-')} <span class="gnre-val-norm">• Doc: {html.escape(dest_doc_fmt)}</span></div>
        {f'<div class="gnre-val-norm">{html.escape(dest_mun)}</div>' if dest_mun else ''}
      </div>
      <div class="gnre-c-full" style="flex:1;">
        <span class="lbl">18 - Informações Complementares / Detalhamento da Receita</span>
        <div class="gnre-val-norm"><strong>Receita:</strong> {html.escape(receita_desc)}</div>
        <div class="gnre-val-norm" style="font-family:monospace;"><strong>Chave NF-e:</strong> {html.escape(str(guia.get('chave_nfe') or '-'))}</div>
        <div class="gnre-val-norm"><strong>Emissão NF-e:</strong> {_fmt_data_br_gnre(dt_emi_nf)}{f" • Recibo Lote SEFAZ: {html.escape(str(guia.get('recibo_lote')))}" if guia.get('recibo_lote') else ''}</div>
      </div>
    </div>
    <div class="gnre-col-dir">
      <div class="gnre-row gnre-row-2">
        <div class="gnre-cell">
          <span class="lbl">14 - Data de Vencimento</span>
          <div class="gnre-val">{_fmt_data_br_gnre(guia.get('dt_vencimento'))}</div>
        </div>
        <div class="gnre-cell">
          <span class="lbl">Data Limite Pagamento</span>
          <div class="gnre-val">{_fmt_data_br_gnre(guia.get('dt_pagamento') or guia.get('dt_vencimento'))}</div>
        </div>
      </div>
      <div class="gnre-val-dir">
        <div><span class="lbl" style="margin-bottom:0;">06 - Valor Principal</span></div>
        <div class="num">R$ {_fval(val_difal)}</div>
      </div>
      {fcp_row}
      <div class="gnre-val-dir">
        <div><span class="lbl" style="margin-bottom:0;">07 - Atualização Monetária</span></div>
        <div class="num">R$ 0,00</div>
      </div>
      <div class="gnre-val-dir">
        <div><span class="lbl" style="margin-bottom:0;">08 - Juros</span></div>
        <div class="num">R$ 0,00</div>
      </div>
      <div class="gnre-val-dir">
        <div><span class="lbl" style="margin-bottom:0;">09 - Multa</span></div>
        <div class="num">R$ 0,00</div>
      </div>
      <div class="gnre-total-box">
        <div><span class="lbl" style="margin-bottom:0;color:#000;">10 - Total a Recolher</span></div>
        <div class="num">R$ {_fval(val_tot)}</div>
      </div>
      <div class="gnre-aut-mec">
        <span class="lbl">Autenticação Mecânica / Controle Bancário</span>
        <div style="font-size:7.5px;color:#64748b;text-align:right;">Documento auxiliar gerado pelo JR FinCloud</div>
      </div>
    </div>
  </div>
  <div class="gnre-bar-area">
    <div class="gnre-ld">{html.escape(ld_fmt or 'Sem código de barras')}</div>
    <div style="text-align:center;"><div class="gnre-svg-wrap">{svg_bc}</div></div>
    <div class="gnre-via-foot">
      <span>{html.escape(via_label)}</span>
      <span>NF-e {html.escape(str(guia.get('numero_nf') or '-'))} • UF {html.escape(uf_fav)} • R$ {_fval(val_tot)}</span>
    </div>
  </div>
</div>"""


def gerar_espelho_html_gnre(guia: dict[str, Any]) -> str:
    via1 = _bloco_espelho_gnre_interno(guia, via_label="1ª VIA — BANCO / PAGAMENTO")
    via2 = _bloco_espelho_gnre_interno(guia, via_label="2ª VIA — CONTRIBUINTE / TRANSPORTE (ACOMPANHA NF-e)")
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>GNRE NF {html.escape(str(guia.get('numero_nf') or '-'))} - {html.escape(str(guia.get('uf_favorecida') or '-'))}</title>
  <style>@page {{ size: A4 portrait; margin: 9mm; }}</style>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: Arial, Helvetica, sans-serif; margin: 0; padding: 0; background: #e2e8f0; color: #000; }}
    .topbar {{ position: sticky; top: 0; z-index: 40; background: #0f172a; color: #fff; padding: 8px 16px; display: flex; justify-content: space-between; align-items: center; }}
    .topbar .btn {{ border: 1px solid #475569; background: #1e293b; color: #fff; padding: 5px 11px; border-radius: 4px; font-size: 11px; font-weight: 700; cursor: pointer; }}
    .topbar .btn-p {{ background: #0f766e; border-color: #14b8a6; }}
    .sheet {{ width: 210mm; max-width: 100%; margin: 12px auto; background: #fff; padding: 8mm 10mm; box-shadow: 0 10px 28px rgba(15,23,42,.22); }}
    .cut-line {{ border-top: 1.5px dashed #64748b; margin: 12px 0; text-align: center; position: relative; height: 1px; }}
    .cut-line span {{ position: relative; top: -8px; background: #fff; padding: 0 8px; font-size: 8px; color: #64748b; font-weight: 700; text-transform: uppercase; }}
    {CSS_ESPELHO_GNRE_OFICIAL}
    @media print {{
      body {{ background: #fff; }}
      .topbar {{ display: none !important; }}
      .sheet {{ width: 100%; margin: 0; padding: 0; box-shadow: none; }}
    }}
  </style>
</head>
<body>
  <div class="topbar">
    <div style="font-size:12px;font-weight:700;">GNRE ({html.escape(str(guia.get('uf_favorecida') or '-'))}) • NF-e {html.escape(str(guia.get('numero_nf') or '-'))}</div>
    <div style="display:flex;gap:8px;">
      <button class="btn btn-p" onclick="window.print()">Imprimir / Salvar PDF</button>
      <button class="btn" onclick="window.close()">Fechar</button>
    </div>
  </div>
  <div class="sheet">
    {via1}
    <div class="cut-line"><span>Corte Aqui — Destacar 1ª Via (Banco) / 2ª Via (Transporte)</span></div>
    {via2}
  </div>
</body>
</html>"""


# ---------------------------------------------------------------------------
# DUA-ES (SEFAZ Espírito Santo - SOAP 1.2)
# ---------------------------------------------------------------------------

def construir_xml_dua_emissao(dados_dua: dict[str, Any], ambiente: str = "PRODUCAO") -> str:
    tp_amb = "1" if str(ambiente).upper() == "PRODUCAO" else "2"
    cnpj_emi = re.sub(r"\D", "", str(dados_dua.get("emit_cnpj") or ""))
    cnpj_pes = re.sub(r"\D", "", str(dados_dua.get("dest_doc") or cnpj_emi))
    dt_emi = str(dados_dua.get("data_emissao_nf") or date.today().isoformat())
    d_ref = dados_dua.get("d_ref") or f"{dt_emi[:4]}-{dt_emi[5:7]}"
    d_ven = str(dados_dua.get("dt_vencimento") or date.today().isoformat())[:10]
    d_pag = str(dados_dua.get("dt_pagamento") or d_ven)[:10]
    ibge_limpo = str(dados_dua.get("dest_ibge") or "").strip()
    c_mun = MUNICIPIOS_ES_MAP.get(ibge_limpo) or MUNICIPIOS_ES_MAP.get(ibge_limpo[:6]) or "57053"
    num_nf = str(dados_dua.get("numero_nf") or "SEM_NUMERO")
    chave = str(dados_dua.get("chave_nfe") or "")
    x_inf = f"NF-e N. {num_nf} | Chave: {chave}"[:256].replace("<", "").replace(">", "")
    v_rec = f"{Decimal(str(dados_dua.get('valor_total') or '0')):.2f}"
    x_ide = f"NF {num_nf}"[:30]

    return f"""<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" xmlns:duae="http://www.sefaz.es.gov.br/duae">
   <soap:Header>
      <duae:DuaServiceHeader>
         <duae:versao>1.01</duae:versao>
      </duae:DuaServiceHeader>
   </soap:Header>
   <soap:Body>
      <duae:duaEmissao>
         <duae:duaDadosMsg>
          <emisDua versao="1.01" xmlns="http://www.sefaz.es.gov.br/duae">
            <tpAmb>{tp_amb}</tpAmb>
            <cnpjEmi>{_escape_xml(cnpj_emi)}</cnpjEmi>
            <cnpjOrg>27080571000130</cnpjOrg>
            <cArea>1902</cArea>
            <cServ>3867</cServ>
            <cnpjPes>{_escape_xml(cnpj_pes)}</cnpjPes>
            <dRef>{_escape_xml(d_ref)}</dRef>
            <dVen>{_escape_xml(d_ven)}</dVen>
            <dPag>{_escape_xml(d_pag)}</dPag>
            <cMun>{_escape_xml(c_mun)}</cMun>
            <xInf>{_escape_xml(x_inf)}</xInf>
            <vRec>{v_rec}</vRec>
            <xIde>{_escape_xml(x_ide)}</xIde>
            <fPix>true</fPix>
          </emisDua>
         </duae:duaDadosMsg>
      </duae:duaEmissao>
   </soap:Body>
</soap:Envelope>""".strip()


def emitir_dua_es(
    dados_dua: dict[str, Any],
    pfx_bytes: bytes,
    senha: str,
    ambiente: str = "PRODUCAO",
) -> dict[str, str]:
    amb_key = "PRODUCAO" if str(ambiente).upper() == "PRODUCAO" else "HOMOLOGACAO"
    endpoint = URLS_SEFAZ_ES[amb_key]
    soap_action = "http://www.sefaz.es.gov.br/duae/duaEmissao"

    payload = construir_xml_dua_emissao(dados_dua, amb_key)
    status_code, body = _post_soap_mtls(endpoint, soap_action, payload, pfx_bytes, senha, content_type_with_action=True, timeout=45)
    if status_code != 200:
        raise ValueError(f"Erro HTTP {status_code} ao comunicar com SEFAZ-ES.")

    c_stat = _extrair_tag(body, "cStat")
    x_motivo = _extrair_tag(body, "xMotivo") or "Motivo desconhecido"

    if c_stat == "801":
        d_pag = str(dados_dua.get("dt_pagamento") or dados_dua.get("dt_vencimento") or date.today().isoformat())
        nova_ref = d_pag[:7]
        dados_alt = dict(dados_dua, d_ref=nova_ref)
        payload2 = construir_xml_dua_emissao(dados_alt, amb_key)
        status_code, body = _post_soap_mtls(endpoint, soap_action, payload2, pfx_bytes, senha, content_type_with_action=True, timeout=45)
        if status_code != 200:
            raise ValueError(f"Erro HTTP {status_code} na retentativa SEFAZ-ES.")
        c_stat = _extrair_tag(body, "cStat")
        x_motivo = _extrair_tag(body, "xMotivo") or "Motivo desconhecido"

    if c_stat != "105":
        raise ValueError(f"Rejeição SEFAZ-ES (Código {c_stat or 'N/A'}): {x_motivo}")

    n_dua = (_extrair_tag(body, "nDua") or "").strip()
    n_bar = re.sub(r"\D", "", _extrair_tag(body, "nBar") or "")
    if not n_dua or not n_bar:
        raise ValueError("SEFAZ-ES não retornou nDua ou código de barras.")
    return {"nDua": n_dua, "nBar": n_bar}


def obter_pdf_dua_es(
    n_dua: str,
    cnpj: str,
    pfx_bytes: bytes,
    senha: str,
    ambiente: str = "PRODUCAO",
) -> bytes:
    import base64

    amb_key = "PRODUCAO" if str(ambiente).upper() == "PRODUCAO" else "HOMOLOGACAO"
    tp_amb = "1" if amb_key == "PRODUCAO" else "2"
    cnpj_limpo = re.sub(r"\D", "", str(cnpj or ""))
    payload = f"""<?xml version="1.0" encoding="utf-8"?>
<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" xmlns:duae="http://www.sefaz.es.gov.br/duae">
    <soap:Header>
        <duae:DuaServiceHeader>
            <duae:versao>1.01</duae:versao>
        </duae:DuaServiceHeader>
    </soap:Header>
    <soap:Body>
        <duae:duaObterPdf>
            <duae:duaDadosMsg>
                <obterPdfDua versao="1.01" xmlns="http://www.sefaz.es.gov.br/duae">
                    <tpAmb>{tp_amb}</tpAmb>
                    <nDua>{_escape_xml(n_dua)}</nDua>
                    <cnpj>{_escape_xml(cnpj_limpo)}</cnpj>
                </obterPdfDua>
            </duae:duaDadosMsg>
        </duae:duaObterPdf>
    </soap:Body>
</soap:Envelope>""".strip()

    status_code, body = _post_soap_mtls(
        URLS_SEFAZ_ES[amb_key],
        "http://www.sefaz.es.gov.br/duae/duaObterPdf",
        payload,
        pfx_bytes,
        senha,
        content_type_with_action=True,
        timeout=45,
    )
    if status_code != 200:
        raise ValueError(f"Erro HTTP {status_code} ao obter PDF do DUA-ES.")
    c_stat = _extrair_tag(body, "cStat")
    if c_stat != "106":
        raise ValueError(f"Erro ao obter PDF DUA-ES (Código {c_stat or 'N/A'}): {_extrair_tag(body, 'xMotivo') or ''}")
    x_pdf = (_extrair_tag(body, "xPdf") or "").strip()
    if not x_pdf:
        raise ValueError("PDF DUA-ES em base64 não retornado.")
    return base64.b64decode(x_pdf)


# ---------------------------------------------------------------------------
# Retorno SEFAZ-SP (DARE-SP .ZIP / .PDF)
# ---------------------------------------------------------------------------

def _calc_mod10(num: str) -> int:
    soma = 0
    peso = 2
    for ch in reversed(num):
        m = int(ch) * peso
        soma += (m // 10 + m % 10) if m >= 10 else m
        peso = 1 if peso == 2 else 2
    return (10 - (soma % 10)) % 10


def _calc_mod11_arrecadacao(num: str) -> int:
    soma = 0
    peso = 2
    for ch in reversed(num):
        soma += int(ch) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    if resto in (0, 1):
        return 0
    if resto == 10:
        return 1
    return 11 - resto


def montar_linha_digitavel_48_de_44(bar44: str) -> Optional[str]:
    if not bar44 or len(bar44) != 44 or not bar44.startswith("8"):
        return None
    calc = _calc_mod10 if bar44[2] in ("6", "8") else _calc_mod11_arrecadacao
    blocos = [bar44[0:11], bar44[11:22], bar44[22:33], bar44[33:44]]
    return " ".join(f"{b}-{calc(b)}" for b in blocos)


def _extrair_dare_texto(texto: str, nome_arquivo: str = "") -> Optional[dict[str, Any]]:
    lin_dig: Optional[str] = None
    cod_bar: Optional[str] = None

    m_ld = re.search(r"(?<!\d)(85[6-9](?:[\s\-]*\d){45})(?!\d)", texto)
    if m_ld:
        digs48 = re.sub(r"\D", "", m_ld.group(1))
        if len(digs48) == 48:
            lin_dig = f"{digs48[0:11]}-{digs48[11]} {digs48[12:23]}-{digs48[23]} {digs48[24:35]}-{digs48[35]} {digs48[36:47]}-{digs48[47]}"
            cod_bar = f"{digs48[0:11]}{digs48[12:23]}{digs48[24:35]}{digs48[36:47]}"

    if not cod_bar:
        m_44 = re.search(r"(?<!\d)(85[6-9]\d{41})(?!\d)", texto)
        if m_44:
            cod_bar = m_44.group(1)
            lin_dig = montar_linha_digitavel_48_de_44(cod_bar)

    if not cod_bar:
        return None

    nota_fiscal: Optional[str] = None
    for pat in (
        r"NOTA\s*FISCAL\s*[:\-º°]*\s*0*(\d{3,10})",
        r"N[ºuúo°]*mero\s+da\s+Nota\s*Fiscal[\s:]*0*(\d{3,10})",
        r"NF-?e?\s*[nº°:\-]+\s*0*(\d{3,10})",
        r"Documento\s+de\s+Origem[\s:]*0*(\d{3,10})",
        r"Docto(?:\s+de\s+Origem|\s+Principal)?[\s:\-º°]*0*(\d{3,10})",
        r"N[º°o\.]?\s*(?:da\s*)?NF(?:-?e)?[\s:\-]*0*(\d{3,10})",
        r"Documento(?:\s+de\s+Origem)?\s*[:\-º°]*\s*0*(\d{3,10})",
        r"Ref(?:er[êe]ncia)?\s*[:\-]*\s*0*(\d{3,10})",
        r"Observa[çc][õo]es[\s\S]{0,160}?(?:NF|NOTA)[^\d]{0,12}0*(\d{3,10})",
    ):
        m_nf = re.search(pat, texto, re.IGNORECASE)
        if m_nf:
            nota_fiscal = str(int(m_nf.group(1)))
            break

    if not nota_fiscal and nome_arquivo:
        m_fn = re.search(r"(?:NF|NOTA|DARE)[_\-\s]*0*(\d{4,9})", os.path.basename(nome_arquivo), re.IGNORECASE)
        if m_fn:
            nota_fiscal = str(int(m_fn.group(1)))

    chave_nfe: Optional[str] = None
    for cand in re.findall(r"\b(\d{44})\b", texto):
        if not re.match(r"^85[6-9]", cand) and cand != cod_bar and cand[20:22] == "55":
            chave_nfe = cand
            break

    if not nota_fiscal and chave_nfe:
        nota_fiscal = str(int(chave_nfe[25:34]))

    dt_venc: Optional[str] = None
    m_v = re.search(r"(?:07\s*-\s*)?Data\s+de\s+Vencimento[\s:]*(\d{2})/(\d{2})/(\d{4})", texto, re.IGNORECASE)
    if m_v:
        dt_venc = f"{m_v.group(3)}-{m_v.group(2)}-{m_v.group(1)}"

    valor: Optional[float] = None
    m_val = re.search(r"(?:08\s*-\s*)?Valor\s+Total(?:\s+do\s+Documento)?[\s:]*(?:R\$\s*)?([\d\.]+,\d{2})", texto, re.IGNORECASE)
    if m_val:
        valor = float(m_val.group(1).replace(".", "").replace(",", "."))
    elif len(cod_bar) == 44 and cod_bar[2] in ("6", "8"):
        cents = int(cod_bar[4:15])
        if cents > 0:
            valor = round(cents / 100.0, 2)

    return {
        "arquivo": os.path.basename(nome_arquivo or "dare_sp.pdf"),
        "linha_digitavel": lin_dig,
        "codigo_barras": cod_bar,
        "nota_fiscal": nota_fiscal,
        "chave_nfe": chave_nfe,
        "dt_vencimento": dt_venc,
        "valor": valor,
    }


def _extrair_texto_pdf_bruto(pdf_bytes: bytes) -> str:
    """
    Fallback resiliente para PDFs malformados/truncados da SEFAZ-SP (onde o pypdf
    dispara 'Stream has ended unexpectedly'): descomprime streams zlib e extrai
    strings literais/hexadecimais além de sequências imprimíveis brutas.
    """
    partes: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", pdf_bytes, re.DOTALL):
        chunk = m.group(1)
        data = chunk
        for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
            try:
                data = zlib.decompress(chunk, wbits)
                break
            except zlib.error:
                continue

        for raw_lit in re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", data):
            txt_lit = raw_lit.decode("latin-1", errors="ignore")
            txt_lit = (
                txt_lit.replace(r"\(", "(")
                .replace(r"\)", ")")
                .replace(r"\\", "\\")
                .replace(r"\n", "\n")
                .replace(r"\r", " ")
                .replace(r"\t", " ")
            )
            if txt_lit.strip():
                partes.append(txt_lit)

        for raw_hex in re.findall(rb"<([0-9A-Fa-f]{4,})>", data):
            hex_str = raw_hex.decode("ascii", errors="ignore")
            if len(hex_str) % 2:
                hex_str = hex_str[:-1]
            try:
                b_hex = bytes.fromhex(hex_str)
            except ValueError:
                continue
            if b_hex.startswith(b"\xfe\xff"):
                txt_hex = b_hex[2:].decode("utf-16-be", errors="ignore")
            elif len(b_hex) >= 2 and b_hex[0] == 0 and any(b_hex[1::2]):
                txt_hex = b_hex.decode("utf-16-be", errors="ignore")
            else:
                txt_hex = b_hex.decode("latin-1", errors="ignore")
            if txt_hex.strip():
                partes.append(txt_hex)

        for run in re.findall(rb"[\x20-\x7e\xc0-\xff]{4,}", data):
            s = run.decode("latin-1", errors="ignore").strip()
            if s:
                partes.append(s)

    for run in re.findall(rb"[\x20-\x7e\xc0-\xff]{4,}", pdf_bytes):
        s = run.decode("latin-1", errors="ignore").strip()
        if s:
            partes.append(s)

    return "\n".join(partes)


def _extrair_dares_pdf_bytes(pdf_bytes: bytes, nome_arquivo: str) -> list[dict[str, Any]]:
    buf_base = pdf_bytes
    idx_pdf = buf_base[:8192].find(b"%PDF-")
    if idx_pdf > 0:
        buf_base = buf_base[idx_pdf:]

    candidatos: list[bytes] = [buf_base]
    last_eof = buf_base.rfind(b"%%EOF")
    if last_eof > 0:
        trimmed = buf_base[: last_eof + 5]
        if trimmed != buf_base:
            candidatos.append(trimmed)
    else:
        candidatos.append(buf_base + b"\n%%EOF\n")

    for cand in candidatos:
        try:
            reader = PdfReader(io.BytesIO(cand), strict=False)
            num_pages = len(reader.pages)
            itens: list[dict[str, Any]] = []
            textos_pg: list[str] = []
            for pg in reader.pages:
                try:
                    txt = pg.extract_text() or ""
                except Exception:
                    txt = ""
                textos_pg.append(txt)
                parsed = _extrair_dare_texto(txt, nome_arquivo)
                if not parsed:
                    continue
                if num_pages > 1:
                    try:
                        writer = PdfWriter()
                        writer.add_page(pg)
                        buf = io.BytesIO()
                        writer.write(buf)
                        parsed["pdf_bytes"] = buf.getvalue()
                    except Exception:
                        parsed["pdf_bytes"] = buf_base
                else:
                    parsed["pdf_bytes"] = buf_base
                itens.append(parsed)

            if not itens and num_pages > 1:
                full_txt = "\n".join(textos_pg)
                parsed = _extrair_dare_texto(full_txt, nome_arquivo)
                if parsed:
                    parsed["pdf_bytes"] = buf_base
                    itens.append(parsed)

            if itens:
                return itens
        except Exception:
            continue

    raw_txt = _extrair_texto_pdf_bruto(buf_base)
    parsed_raw = _extrair_dare_texto(raw_txt, nome_arquivo)
    if parsed_raw:
        parsed_raw["pdf_bytes"] = buf_base
        return [parsed_raw]
    return []


def parse_retorno_dare_sp(raw_bytes: bytes, filename: str = "") -> list[dict[str, Any]]:
    """Extrai guias DARE-SP de um arquivo .zip (com múltiplos PDFs/ZIPs) ou .pdf único, tolerando PDFs parciais."""
    if not raw_bytes:
        raise ValueError("Arquivo DARE-SP vazio.")

    resultados: list[dict[str, Any]] = []
    erros_arq: list[str] = []

    def _processar_zip(zip_bytes: bytes, depth: int = 0) -> None:
        if depth > 3:
            return
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for info in zf.infolist():
                if info.is_dir() or info.filename.startswith("__MACOSX"):
                    continue
                fn_low = info.filename.lower()
                try:
                    entry_buf = zf.read(info.filename)
                except Exception as exc:
                    erros_arq.append(f"{os.path.basename(info.filename)}: {exc}")
                    continue
                if not entry_buf:
                    continue
                try:
                    if fn_low.endswith(".zip") or entry_buf[:4] == b"PK\x03\x04":
                        _processar_zip(entry_buf, depth=depth + 1)
                    elif fn_low.endswith(".pdf") or entry_buf[:4] == b"%PDF":
                        resultados.extend(_extrair_dares_pdf_bytes(entry_buf, info.filename))
                    elif fn_low.endswith((".txt", ".xml", ".html", ".htm")):
                        txt_e = entry_buf.decode("utf-8", errors="ignore")
                        p_e = _extrair_dare_texto(txt_e, info.filename)
                        if p_e:
                            resultados.append(p_e)
                except Exception as exc:
                    erros_arq.append(f"{os.path.basename(info.filename)}: {exc}")

    is_zip = raw_bytes[:4] == b"PK\x03\x04" or filename.lower().endswith(".zip")
    if is_zip:
        _processar_zip(raw_bytes, depth=0)
    elif filename.lower().endswith(".pdf") or b"%PDF-" in raw_bytes[:8192]:
        resultados.extend(_extrair_dares_pdf_bytes(raw_bytes, filename or "dare_sp.pdf"))
    else:
        raise ValueError("Formato inválido. Envie o .ZIP ou .PDF gerado no portal DARE-SP.")

    if not resultados and erros_arq:
        raise ValueError(" ; ".join(erros_arq[:3]))
    return resultados


# ---------------------------------------------------------------------------
# Linx Microvix B2C (B2CConsultaNFe)
# ---------------------------------------------------------------------------

MICROVIX_B2C_ENDPOINT = "https://webapi.microvix.com.br/1.0/api/integracao"


def montar_xml_b2c_consulta_nfe(
    user: str,
    password: str,
    chave: str,
    cnpj_emp: str,
    data_inicial: str,
    data_fim: str,
    timestamp: int = 0,
) -> str:
    """Monta o envelope XML <LinxMicrovix> para o comando B2CConsultaNFe."""
    cnpj_limpo = re.sub(r"\D", "", str(cnpj_emp or ""))
    return f"""<?xml version="1.0" encoding="utf-8"?>
<LinxMicrovix>
    <Authentication user="{_escape_xml(user)}" password="{_escape_xml(password)}" />
    <ResponseFormat>json</ResponseFormat>
    <Command>
        <Name>B2CConsultaNFe</Name>
        <Parameters>
            <Parameter id="chave">{_escape_xml(chave)}</Parameter>
            <Parameter id="cnpjEmp">{_escape_xml(cnpj_limpo)}</Parameter>
            <Parameter id="data_inicial">{_escape_xml(data_inicial)}</Parameter>
            <Parameter id="data_fim">{_escape_xml(data_fim)}</Parameter>
            <Parameter id="timestamp">{int(timestamp or 0)}</Parameter>
        </Parameters>
    </Command>
</LinxMicrovix>"""


def consultar_nfe_microvix_b2c(
    user: str,
    password: str,
    chave: str,
    cnpj_emp: str,
    data_inicial: str,
    data_fim: str,
    timestamp: int = 0,
    timeout: int = 35,
) -> list[dict[str, Any]]:
    """Consulta NF-es no WebAPI Linx Microvix (B2CConsultaNFe) e retorna XMLs deduplicados."""
    xml_body = montar_xml_b2c_consulta_nfe(
        user=user,
        password=password,
        chave=chave,
        cnpj_emp=cnpj_emp,
        data_inicial=data_inicial,
        data_fim=data_fim,
        timestamp=timestamp,
    )
    resp = requests.post(
        MICROVIX_B2C_ENDPOINT,
        data=xml_body.encode("utf-8"),
        headers={"Content-Type": "text/xml; charset=utf-8"},
        timeout=timeout,
    )
    if not (200 <= resp.status_code < 300):
        raise ValueError(f"Linx Microvix retornou HTTP {resp.status_code}: {resp.text[:200]}")

    raw = (resp.text or "").lstrip("\ufeff").strip()
    if not raw:
        return []

    try:
        parsed = json.loads(raw)
    except ValueError:
        m_json = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", raw)
        if not m_json:
            raise ValueError(f"Resposta da Linx Microvix não é JSON válido: {raw[:300]}")
        parsed = json.loads(m_json.group(1))

    if isinstance(parsed, list):
        notas = parsed
    elif isinstance(parsed, dict):
        notas = parsed.get("ResponseData") or parsed.get("data") or parsed.get("notas") or parsed.get("result") or []
    else:
        notas = []

    if not isinstance(notas, list):
        raise ValueError(f"Estrutura de resposta da Linx inesperada: {str(parsed)[:300]}")

    def _parse_float_seguro(val: Any) -> float:
        if val is None or val == "":
            return 0.0
        if isinstance(val, (int, float)):
            return float(val)
        s = str(val).strip()
        if "," in s:
            s = s.replace(".", "").replace(",", ".")
        try:
            return float(s)
        except Exception:
            return 0.0

    def _parse_int_seguro(val: Any) -> int:
        dig = re.sub(r"\D", "", str(val or ""))
        return int(dig) if dig else 0

    resultado: list[dict[str, Any]] = []
    chaves_vistas: set[str] = set()
    docs_vistos: set[str] = set()

    for n in notas:
        if not isinstance(n, dict):
            continue
        xml_str = str(n.get("xml") or "").strip()
        if len(xml_str) <= 100:
            continue
        chave_nfe = str(n.get("chave_nfe") or n.get("chaveNFe") or "").strip()
        doc = str(n.get("documento") or n.get("nNF") or "").strip()
        if chave_nfe and chave_nfe in chaves_vistas:
            continue
        if doc and doc in docs_vistos:
            continue
        if chave_nfe:
            chaves_vistas.add(chave_nfe)
        if doc:
            docs_vistos.add(doc)

        resultado.append({
            "documento": doc,
            "chave_nfe": chave_nfe,
            "nProt": str(n.get("nProt") or n.get("protocolo") or "").strip(),
            "data_emissao": str(n.get("data_emissao") or n.get("dhEmi") or "").strip(),
            "valor_nota": _parse_float_seguro(n.get("valor_nota") or n.get("vNF")),
            "xml": xml_str,
            "timestamp": _parse_int_seguro(n.get("timestamp")),
        })

    return resultado


def _decodificar_resposta_microvix(resp: Any) -> str:
    raw_bytes = getattr(resp, "content", None)
    if isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
        return bytes(raw_bytes).decode("utf-8-sig", errors="replace").strip()
    return (getattr(resp, "text", None) or "").lstrip("\ufeff\xef\xbb\xbf").strip()


def _extrair_erro_microvix(raw_text: str) -> str:
    txt = (raw_text or "").lstrip("\ufeff").strip()
    if not txt:
        return "resposta vazia"
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            msg = obj.get("ResponseError") or obj.get("Message") or obj.get("Mensagem") or obj.get("erro")
            if msg:
                return str(msg)[:300]
    except Exception:
        pass
    if "<" in txt:
        try:
            root = ET.fromstring(txt)
            for tag_alvo in ("message", "mensagem", "responseerror", "erro"):
                for el in root.iter():
                    tag_l = (el.tag.split("}", 1)[1] if "}" in el.tag else el.tag).lower()
                    if tag_l == tag_alvo:
                        texto_el = " ".join(t.strip() for t in el.itertext() if t and t.strip())
                        if texto_el:
                            return texto_el[:300]
        except Exception:
            pass
        sem_prologo = re.sub(r"<\?xml[^>]*\?>", "", txt, flags=re.IGNORECASE).strip()
        sem_tags = re.sub(r"<[^>]+>", " ", sem_prologo)
        limpo = re.sub(r"\s+", " ", sem_tags).strip()
        if limpo:
            return limpo[:300]
        return sem_prologo[:300]
    return txt[:300]


def montar_xml_linx_xml_documentos(
    user: str,
    password: str,
    chave: str,
    cnpj_emp: str,
    data_inicial: str,
    data_fim: str,
    timestamp: Optional[int] = None,
    chave_nfe: str = "",
) -> str:
    """Monta o envelope XML <LinxMicrovix> para o comando LinxXMLDocumentos (NF-e / Remessas)."""
    cnpj_limpo = re.sub(r"\D", "", str(cnpj_emp or ""))
    chave_nfe_limpa = re.sub(r"\D", "", str(chave_nfe or ""))
    extra_ts = (
        f'\n            <Parameter id="timestamp">{int(timestamp)}</Parameter>'
        if timestamp is not None
        else ""
    )
    extra_chave = (
        f'\n            <Parameter id="chave_nfe">{_escape_xml(chave_nfe_limpa)}</Parameter>'
        if len(chave_nfe_limpa) == 44
        else ""
    )
    return f"""<?xml version="1.0" encoding="utf-8"?>
<LinxMicrovix>
    <Authentication user="{_escape_xml(user)}" password="{_escape_xml(password)}" />
    <ResponseFormat>json</ResponseFormat>
    <Command>
        <Name>LinxXMLDocumentos</Name>
        <Parameters>
            <Parameter id="chave">{_escape_xml(chave)}</Parameter>
            <Parameter id="cnpjEmp">{_escape_xml(cnpj_limpo)}</Parameter>
            <Parameter id="data_inicial">{_escape_xml(data_inicial)}</Parameter>
            <Parameter id="data_fim">{_escape_xml(data_fim)}</Parameter>{extra_ts}{extra_chave}
        </Parameters>
    </Command>
</LinxMicrovix>"""


def _parse_linx_xml_documentos_rows_xml(raw_xml: str) -> list[dict[str, Any]]:
    """Fallback para ler resposta XML da Linx (<R>/<C> ou tags diretas) quando não vier JSON."""
    root = ET.fromstring(raw_xml)
    err_tags = ("responseerror", "mensagem", "erro", "message")
    for el in root.iter():
        tag_l = (el.tag.split("}", 1)[1] if "}" in el.tag else el.tag).lower()
        if tag_l in err_tags and (el.text or "").strip():
            raise ValueError(f"LinxXMLDocumentos retornou erro: {el.text.strip()[:300]}")

    colunas: list[str] = []
    for el in root.iter():
        tag_l = (el.tag.split("}", 1)[1] if "}" in el.tag else el.tag).lower()
        if tag_l == "c":
            colunas = [(c.text or "").strip() for c in el]
            break

    rows: list[dict[str, Any]] = []
    for el in root.iter():
        tag_l = (el.tag.split("}", 1)[1] if "}" in el.tag else el.tag).lower()
        if tag_l == "r":
            vals = [(c.text or "") for c in el]
            if colunas and len(vals) == len(colunas):
                rows.append(dict(zip(colunas, vals)))
            elif any(v.strip() for v in vals):
                # Caso <R> tenha filhos nomeados em vez de <D>
                row_named: dict[str, Any] = {}
                for c in el:
                    ctag = c.tag.split("}", 1)[1] if "}" in c.tag else c.tag
                    row_named[ctag] = c.text or ""
                if row_named:
                    rows.append(row_named)

    if not rows:
        # Procura nós diretos contendo <xml> ou <xmlDistribuicao>
        for parent in root.iter():
            row_direct: dict[str, Any] = {}
            for child in parent:
                ctag = child.tag.split("}", 1)[1] if "}" in child.tag else child.tag
                if ctag.lower() in ("xml", "xmldistribuicao", "nfe_xml", "chave_nfe", "chavenfe", "documento", "nnf", "cstat", "timestamp", "data_emissao"):
                    row_direct[ctag] = child.text or ""
            if any(k.lower() in ("xml", "xmldistribuicao", "nfe_xml") for k in row_direct):
                rows.append(row_direct)
    return rows


def consultar_xml_documentos_microvix(
    user: str,
    password: str,
    chave: str,
    cnpj_emp: str,
    data_inicial: str,
    data_fim: str,
    timestamp: Optional[int] = None,
    chave_nfe: str = "",
    timeout: int = 35,
) -> list[dict[str, Any]]:
    """Consulta XMLs fiscais emitidos (incluindo CFOP 5901 / Série 2) via LinxXMLDocumentos."""
    xml_body = montar_xml_linx_xml_documentos(
        user=user,
        password=password,
        chave=chave,
        cnpj_emp=cnpj_emp,
        data_inicial=data_inicial,
        data_fim=data_fim,
        timestamp=timestamp,
        chave_nfe=chave_nfe,
    )
    resp = requests.post(
        MICROVIX_B2C_ENDPOINT,
        data=xml_body.encode("utf-8"),
        headers={"Content-Type": "text/xml; charset=utf-8"},
        timeout=timeout,
    )
    raw = _decodificar_resposta_microvix(resp)
    if not (200 <= resp.status_code < 300):
        msg_limpa = _extrair_erro_microvix(raw)
        raise ValueError(f"LinxXMLDocumentos HTTP {resp.status_code}: {msg_limpa}")

    if not raw:
        return []

    notas: list[dict[str, Any]] = []
    parsed: Any = None
    try:
        parsed = json.loads(raw)
    except ValueError:
        m_json = re.search(r"(\[[\s\S]*\]|\{[\s\S]*\})", raw)
        if m_json and raw.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(m_json.group(1))
            except ValueError:
                parsed = None

    if parsed is not None:
        if isinstance(parsed, dict):
            if parsed.get("ResponseSuccess") is False:
                err_msg = (
                    parsed.get("ResponseError")
                    or parsed.get("Message")
                    or parsed.get("Mensagem")
                    or parsed.get("erro")
                    or str(parsed)[:300]
                )
                raise ValueError(f"LinxXMLDocumentos recusou a consulta: {err_msg}")
            if parsed.get("ResponseError"):
                raise ValueError(f"LinxXMLDocumentos erro: {parsed.get('ResponseError')}")
            notas = (
                parsed.get("ResponseData")
                or parsed.get("data")
                or parsed.get("notas")
                or parsed.get("result")
                or []
            )
            if notas is None:
                notas = []
        elif isinstance(parsed, list):
            notas = parsed
        else:
            notas = []
    else:
        # Resposta veio em XML da WebAPI Linx
        if "<" in raw:
            try:
                notas = _parse_linx_xml_documentos_rows_xml(raw)
            except ET.ParseError as exc:
                raise ValueError(f"Resposta da LinxXMLDocumentos não reconhecida: {raw[:250]}") from exc
        else:
            raise ValueError(f"Resposta da LinxXMLDocumentos inválida: {raw[:250]}")

    if not isinstance(notas, list):
        raise ValueError(f"Estrutura inesperada da LinxXMLDocumentos: {str(notas)[:250]}")

    def _parse_int_seg(val: Any) -> int:
        dig = re.sub(r"\D", "", str(val or ""))
        return int(dig) if dig else 0

    resultado: list[dict[str, Any]] = []
    chaves_vistas: set[str] = set()
    docs_vistos: set[str] = set()

    for n in notas:
        if not isinstance(n, dict):
            continue
        xml_bruto = (
            n.get("xmlDistribuicao")
            or n.get("xml")
            or n.get("nfe_xml")
            or n.get("xml_distribuicao")
            or ""
        )
        xml_str = html.unescape(str(xml_bruto)).strip()
        if len(xml_str) <= 100 or "<" not in xml_str:
            continue

        chave_item = re.sub(r"\D", "", str(n.get("chave_nfe") or n.get("chaveNFe") or ""))
        if len(chave_item) != 44:
            m_ch = re.search(r'Id=["\']NFe(\d{44})["\']', xml_str, re.IGNORECASE)
            if m_ch:
                chave_item = m_ch.group(1)

        doc = str(n.get("documento") or n.get("nNF") or "").strip()
        if not doc:
            m_nnf = re.search(r"<(?:[a-zA-Z0-9_]+:)?nNF>(\d+)</", xml_str)
            if m_nnf:
                doc = str(int(m_nnf.group(1)))

        if chave_item and chave_item in chaves_vistas:
            continue
        if doc and not chave_item and doc in docs_vistos:
            continue
        if chave_item:
            chaves_vistas.add(chave_item)
        if doc:
            docs_vistos.add(doc)

        resultado.append({
            "documento": doc,
            "chave_nfe": chave_item,
            "cStat": str(n.get("cStat") or "").strip(),
            "data_emissao": str(n.get("data_emissao") or n.get("dhEmi") or "").strip(),
            "valor_nota": 0.0,
            "xml": xml_str,
            "timestamp": _parse_int_seg(n.get("timestamp")),
        })

    return resultado


def agrupar_datas_em_janelas(
    datas_iso: list[str],
    gap_dias: int = 5,
    max_dias: int = 15,
) -> list[tuple[str, str]]:
    """Agrupa datas YYYY-MM-DD em janelas compactas para evitar consultas longas na Linx."""
    datas_validas: list[date] = []
    for d_str in datas_iso:
        try:
            datas_validas.append(date.fromisoformat(str(d_str or "")[:10]))
        except ValueError:
            continue
    if not datas_validas:
        return []

    datas_ord = sorted(set(datas_validas))
    janelas: list[tuple[str, str]] = []
    ini = datas_ord[0]
    fim = datas_ord[0]

    for dt in datas_ord[1:]:
        if (dt - fim) <= timedelta(days=gap_dias) and (dt - ini) <= timedelta(days=max_dias):
            fim = dt
        else:
            janelas.append((ini.isoformat(), fim.isoformat()))
            ini = dt
            fim = dt
    janelas.append((ini.isoformat(), fim.isoformat()))
    return janelas


def extrair_nfs_em_aberto_microvix_pdf(pdf_bytes: bytes) -> dict[str, Any]:
    """
    Lê o relatório 'Pesquisa de contas a pagar' do Linx Microvix ERP e extrai
    somente os números de NF e datas de emissão das faturas em aberto listadas.
    """
    if not pdf_bytes:
        raise ValueError("Arquivo PDF vazio.")

    reader = PdfReader(io.BytesIO(pdf_bytes))
    texto = "\n".join((p.extract_text() or "") for p in reader.pages)

    pat = re.compile(
        r"(\d{2}/\d{2}/20\d{2})\s+(\d{4,9})\s*/\s*\d+\s+(\d{3,9})\s*/\s*\d+\s+\d+/\d+\s+(\d{2}/\d{2}/20\d{2})\s+R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})",
        re.MULTILINE,
    )

    itens: list[dict[str, Any]] = []
    nfs_vistas: set[str] = set()
    datas_emissao: list[str] = []
    total_valor = Decimal("0.00")

    for m in pat.finditer(texto):
        dt_emi_br, fatura, nf_raw, dt_venc_br, val_br = m.groups()
        nf_norm = str(int(re.sub(r"\D", "", nf_raw)))
        d, m_, y = dt_emi_br.split("/")
        dt_emi_iso = f"{y}-{m_}-{d}"
        dv, mv, yv = dt_venc_br.split("/")
        dt_venc_iso = f"{yv}-{mv}-{dv}"
        val_dec = Decimal(val_br.replace(".", "").replace(",", "."))

        if nf_norm in nfs_vistas:
            continue
        nfs_vistas.add(nf_norm)
        datas_emissao.append(dt_emi_iso)
        total_valor += val_dec
        itens.append({
            "numero_nf": nf_norm,
            "fatura": fatura,
            "data_emissao": dt_emi_iso,
            "dt_vencimento": dt_venc_iso,
            "valor": float(val_dec),
        })

    if not itens:
        raise ValueError(
            "Nenhuma NF/fatura reconhecida no PDF. Envie o relatório 'Pesquisa de contas a pagar' do Microvix."
        )

    janelas = agrupar_datas_em_janelas(datas_emissao)
    return {
        "itens": itens,
        "nfs": sorted(nfs_vistas, key=lambda x: int(x)),
        "janelas": janelas,
        "total_valor": float(total_valor.quantize(Decimal("0.01"))),
    }


def _fmt_brl(v: Any) -> str:
    return f"R$ {float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_data_br_gnre(iso: Any) -> str:
    s = str(iso or "").strip()[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"
    return s or "-"


def _ordenar_guias_uf_nf(guias: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _key(g: dict[str, Any]) -> tuple[str, int, str]:
        nf_raw = str(g.get("numero_nf") or "")
        dig = re.sub(r"\D", "", nf_raw)
        return (str(g.get("uf_favorecida") or ""), int(dig) if dig else 0, nf_raw)
    return sorted(guias, key=_key)


CSS_DANFE_NFE = """
.danfe-doc { border: 1.5px solid #0f172a; background: #fff; color: #0f172a; font-family: Arial, Helvetica, sans-serif; margin-bottom: 14px; page-break-inside: avoid; }
.danfe-canhoto { display: grid; grid-template-columns: 1fr 140px; border-bottom: 1.5px dashed #334155; font-size: 7.5px; }
.danfe-canhoto-esq { border-right: 1px solid #0f172a; display: flex; flex-direction: column; }
.danfe-canhoto-top { padding: 3px 6px; border-bottom: 1px solid #0f172a; }
.danfe-canhoto-bot { display: grid; grid-template-columns: 130px 1fr; flex: 1; }
.danfe-canhoto-bot > div { padding: 3px 6px; }
.danfe-canhoto-bot > div:first-child { border-right: 1px solid #0f172a; }
.danfe-canhoto-dir { padding: 4px 6px; text-align: center; display: flex; flex-direction: column; justify-content: center; font-weight: 700; }
.danfe-head { display: grid; grid-template-columns: 1.35fr 0.7fr 1.45fr; border-bottom: 1px solid #0f172a; }
.danfe-head > div { padding: 5px 7px; border-right: 1px solid #0f172a; }
.danfe-head > div:last-child { border-right: none; }
.danfe-box-hdr { background: #f1f5f9; font-size: 7.5px; font-weight: 800; text-transform: uppercase; color: #0f172a; padding: 3px 6px; border-bottom: 1px solid #0f172a; letter-spacing: .3px; }
.danfe-grid { display: grid; border-bottom: 1px solid #0f172a; }
.danfe-c { padding: 3px 6px; border-right: 1px solid #94a3b8; min-width: 0; }
.danfe-c:last-child { border-right: none; }
.danfe-lbl { display: block; font-size: 6.8px; font-weight: 700; text-transform: uppercase; color: #475569; margin-bottom: 1px; }
.danfe-val { font-size: 8.8px; font-weight: 700; color: #0f172a; word-break: break-word; }
.danfe-val-num { font-size: 8.8px; font-weight: 700; color: #0f172a; text-align: right; font-variant-numeric: tabular-nums; }
.danfe-tbl { width: 100%; border-collapse: collapse; font-size: 7.8px; }
.danfe-tbl th { background: #e2e8f0; color: #0f172a; padding: 3px 4px; border-bottom: 1px solid #0f172a; border-right: 1px solid #cbd5e1; font-size: 7.2px; text-transform: uppercase; text-align: left; }
.danfe-tbl td { padding: 3px 4px; border-bottom: 1px solid #e2e8f0; border-right: 1px solid #e2e8f0; vertical-align: top; }
.danfe-tbl th:last-child, .danfe-tbl td:last-child { border-right: none; }
.danfe-difal-pill { background: #f0fdfa; border: 1px solid #0f766e; padding: 4px 6px; margin: 4px 6px; border-radius: 3px; font-size: 8px; color: #115e59; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
"""


def _xml_child_by_name(node: Optional[ET.Element], name: str) -> Optional[ET.Element]:
    if node is None:
        return None
    for child in node:
        if child.tag.split("}")[-1] == name:
            return child
    return None


def _xml_children_by_name(node: Optional[ET.Element], name: str) -> list[ET.Element]:
    if node is None:
        return []
    return [child for child in node if child.tag.split("}")[-1] == name]


def _corrigir_mojibake_utf8(texto: str) -> str:
    if not texto or not any(ch in texto for ch in ("Ã", "Â", "â")):
        return texto
    for enc in ("latin-1", "cp1252"):
        try:
            reparado = texto.encode(enc).decode("utf-8")
            if reparado:
                return reparado
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return texto


def _xml_txt(node: Optional[ET.Element], *path: str, default: str = "") -> str:
    cur = node
    for part in path:
        cur = _xml_child_by_name(cur, part)
        if cur is None:
            return _corrigir_mojibake_utf8(default)
    txt = (cur.text or "").strip()
    return _corrigir_mojibake_utf8(txt) if txt else _corrigir_mojibake_utf8(default)


def _bloco_danfe_nfe_interno(xml_nfe: Optional[str], guia: Optional[dict[str, Any]] = None) -> str:
    g = guia or {}

    def _fnum(v: Any) -> str:
        try:
            num = float(str(v or "0").replace(",", "."))
        except Exception:
            num = 0.0
        return f"{num:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def _fqtd(v: Any) -> str:
        try:
            num = float(str(v or "0").replace(",", "."))
        except Exception:
            num = 0.0
        txt_num = f"{num:,.4f}".rstrip("0").rstrip(".") or "0"
        return txt_num.replace(",", "X").replace(".", ",").replace("X", ".")

    inf_nfe: Optional[ET.Element] = None
    prot_nfe: Optional[ET.Element] = None
    if xml_nfe and "<" in str(xml_nfe):
        try:
            root = ET.fromstring(str(xml_nfe).strip())
            if root.tag.split("}")[-1] == "infNFe":
                inf_nfe = root
            elif root.tag.split("}")[-1] == "NFe":
                inf_nfe = _xml_child_by_name(root, "infNFe")
            else:
                nfe_el = _xml_child_by_name(root, "NFe")
                inf_nfe = _xml_child_by_name(nfe_el, "infNFe")
                if inf_nfe is None:
                    for el in root.iter():
                        if el.tag.split("}")[-1] == "infNFe":
                            inf_nfe = el
                            break
                prot_el = _xml_child_by_name(root, "protNFe")
                prot_nfe = _xml_child_by_name(prot_el, "infProt")
        except Exception:
            inf_nfe = None

    chave = re.sub(r"\D", "", str(g.get("chave_nfe") or ""))
    if inf_nfe is not None:
        id_attr = inf_nfe.attrib.get("Id", "")
        if id_attr.upper().startswith("NFE") and len(id_attr) >= 47:
            chave = re.sub(r"\D", "", id_attr)
    chave_fmt = " ".join(chave[i : i + 4] for i in range(0, len(chave), 4)) if len(chave) == 44 else (chave or "-")
    svg_ch = gerar_svg_i25(chave) if len(chave) == 44 else ""

    ide = _xml_child_by_name(inf_nfe, "ide")
    emit = _xml_child_by_name(inf_nfe, "emit")
    dest = _xml_child_by_name(inf_nfe, "dest")
    icms_tot = _xml_child_by_name(_xml_child_by_name(inf_nfe, "total"), "ICMSTot")
    inf_adic = _xml_child_by_name(inf_nfe, "infAdic")

    num_nf = _xml_txt(ide, "nNF") or str(g.get("numero_nf") or "-")
    serie_nf = _xml_txt(ide, "serie") or str(g.get("serie_nf") or "1")
    nat_op = _xml_txt(ide, "natOp") or "VENDA DE MERCADORIA (OPERAÇÃO INTERESTADUAL)"
    tp_nf = _xml_txt(ide, "tpNF", default="1")
    dt_emi = (_xml_txt(ide, "dhEmi") or _xml_txt(ide, "dEmi") or str(g.get("data_emissao_nf") or ""))[:10]

    emit_nome = _xml_txt(emit, "xNome") or str(g.get("emit_razao") or "-")
    emit_cnpj = _fmt_cnpj_cpf(_xml_txt(emit, "CNPJ") or _xml_txt(emit, "CPF") or g.get("emit_cnpj"))
    emit_ie = _xml_txt(emit, "IE", default="-")
    end_emit = _xml_child_by_name(emit, "enderEmit")
    if end_emit is not None:
        emit_end_str = ", ".join(p for p in [_xml_txt(end_emit, "xLgr"), _xml_txt(end_emit, "nro"), _xml_txt(end_emit, "xBairro")] if p)
        emit_mun_uf = " - ".join(p for p in [_xml_txt(end_emit, "xMun"), _xml_txt(end_emit, "UF")] if p)
        emit_cep = _fmt_cep(_xml_txt(end_emit, "CEP"))
    else:
        emit_end_str = str(g.get("emit_endereco") or "-")
        emit_mun_uf = " - ".join(p for p in [str(g.get("emit_municipio") or "").strip(), str(g.get("emit_uf") or "").strip()] if p)
        emit_cep = _fmt_cep(g.get("emit_cep"))

    dest_nome = _xml_txt(dest, "xNome") or str(g.get("dest_nome") or "-")
    dest_doc = _fmt_cnpj_cpf(_xml_txt(dest, "CNPJ") or _xml_txt(dest, "CPF") or g.get("dest_doc"))
    dest_ie = _xml_txt(dest, "IE", default="ISENTO / NÃO CONTRIB.")
    end_dest = _xml_child_by_name(dest, "enderDest")
    if end_dest is not None:
        dest_end_str = ", ".join(p for p in [_xml_txt(end_dest, "xLgr"), _xml_txt(end_dest, "nro"), _xml_txt(end_dest, "xBairro")] if p)
        dest_mun = _xml_txt(end_dest, "xMun") or str(g.get("dest_municipio") or "")
        dest_uf = _xml_txt(end_dest, "UF") or str(g.get("uf_favorecida") or "")
        dest_cep = _fmt_cep(_xml_txt(end_dest, "CEP"))
    else:
        dest_end_str = "-"
        dest_mun = str(g.get("dest_municipio") or "")
        dest_uf = str(g.get("uf_favorecida") or "")
        dest_cep = "-"

    v_bc = _xml_txt(icms_tot, "vBC", default="0")
    v_icms = _xml_txt(icms_tot, "vICMS", default="0")
    v_prod = _xml_txt(icms_tot, "vProd", default="0")
    v_frete = _xml_txt(icms_tot, "vFrete", default="0")
    v_desc = _xml_txt(icms_tot, "vDesc", default="0")
    v_nf = _xml_txt(icms_tot, "vNF", default="0")
    v_difal = _xml_txt(icms_tot, "vICMSUFDest") or str(g.get("valor_difal") or "0")
    v_fcp = _xml_txt(icms_tot, "vFCPUFDest") or str(g.get("valor_fcp") or "0")
    v_guia_tot = float(g.get("valor_total") or 0) or (float(v_difal or 0) + float(v_fcp or 0))

    n_prot = _xml_txt(prot_nfe, "nProt")
    dh_rec_raw = _xml_txt(prot_nfe, "dhRecbto")[:19]
    if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}$", dh_rec_raw):
        dh_rec = f"{dh_rec_raw[8:10]}/{dh_rec_raw[5:7]}/{dh_rec_raw[0:4]} {dh_rec_raw[11:19]}"
    else:
        dh_rec = _fmt_data_br_gnre(dh_rec_raw[:10]) if re.match(r"^\d{4}-\d{2}-\d{2}", dh_rec_raw) else dh_rec_raw
    prot_txt = f"{n_prot} • {dh_rec}" if n_prot else (f"Chave {chave[:12]}..." if chave else "Não informado")
    inf_cpl_raw = _corrigir_mojibake_utf8(_xml_txt(inf_adic, "infCpl") or str(g.get("mensagem_sefaz") or ""))
    inf_cpl = re.sub(r"\s+br\s+", " • ", inf_cpl_raw, flags=re.IGNORECASE)

    itens_xml = _xml_children_by_name(inf_nfe, "det")
    if itens_xml:
        linhas_prod = []
        for det in itens_xml:
            prod = _xml_child_by_name(det, "prod")
            linhas_prod.append(
                f"""<tr>
                  <td>{html.escape(_xml_txt(prod, 'cProd', default='-'))}</td>
                  <td>{html.escape(_xml_txt(prod, 'xProd', default='-'))}</td>
                  <td style="text-align:center;">{html.escape(_xml_txt(prod, 'NCM', default='-'))}</td>
                  <td style="text-align:center;">{html.escape(_xml_txt(prod, 'CFOP', default='-'))}</td>
                  <td style="text-align:center;">{html.escape(_xml_txt(prod, 'uCom', default='UN'))}</td>
                  <td style="text-align:right;">{_fqtd(_xml_txt(prod, 'qCom', default='0'))}</td>
                  <td style="text-align:right;">{_fnum(_xml_txt(prod, 'vUnCom', default='0'))}</td>
                  <td style="text-align:right;font-weight:700;">{_fnum(_xml_txt(prod, 'vProd', default='0'))}</td>
                </tr>"""
            )
        tabela_itens_html = "".join(linhas_prod)
    else:
        tabela_itens_html = (
            '<tr><td colspan="8" style="text-align:center;color:#64748b;padding:8px;">'
            'Resumo fiscal da NF-e — XML completo dos itens disponível ao ressincronizar a NF-e.'
            '</td></tr>'
        )

    aviso_resumo = (
        '<div style="background:#fef3c7;border-bottom:1px solid #f59e0b;color:#92400e;font-size:7.5px;padding:3px 6px;font-weight:700;">'
        'Resumo fiscal da NF-e — XML completo disponível ao ressincronizar no Emissor GNRE / SEFAZ DFe.'
        '</div>'
        if inf_nfe is None
        else ""
    )

    return f"""<div class="danfe-doc">
  {aviso_resumo}
  <div class="danfe-canhoto">
    <div class="danfe-canhoto-esq">
      <div class="danfe-canhoto-top">RECEBEMOS DE <strong>{html.escape(emit_nome)}</strong> OS PRODUTOS CONSTANTES DA NOTA FISCAL ELETRÔNICA INDICADA AO LADO — DESTINATÁRIO: <strong>{html.escape(dest_nome)}</strong></div>
      <div class="danfe-canhoto-bot">
        <div><span class="danfe-lbl">Data de Recebimento</span>&nbsp;</div>
        <div><span class="danfe-lbl">Identificação e Assinatura do Recebedor</span>&nbsp;</div>
      </div>
    </div>
    <div class="danfe-canhoto-dir">
      <div style="font-size:9px;">NF-e</div>
      <div>Nº {html.escape(num_nf)}</div>
      <div>Série {html.escape(serie_nf)}</div>
    </div>
  </div>
  <div class="danfe-head">
    <div>
      <div style="font-size:10px;font-weight:800;margin-bottom:2px;">{html.escape(emit_nome)}</div>
      <div style="font-size:8px;color:#334155;">{html.escape(emit_end_str)}</div>
      <div style="font-size:8px;color:#334155;">{html.escape(emit_mun_uf)}{f' • CEP {html.escape(emit_cep)}' if emit_cep and emit_cep != '-' else ''}</div>
      <div style="font-size:8px;margin-top:2px;"><strong>CNPJ:</strong> {html.escape(emit_cnpj)} • <strong>IE:</strong> {html.escape(emit_ie)}</div>
    </div>
    <div style="text-align:center;">
      <div style="font-size:11px;font-weight:900;letter-spacing:.6px;">DANFE</div>
      <div style="font-size:7px;line-height:1.2;">Documento Auxiliar da Nota Fiscal Eletrônica</div>
      <div style="font-size:7.8px;margin:3px 0;"><strong>{html.escape(tp_nf)}</strong> - {('SAÍDA' if tp_nf == '1' else 'ENTRADA')}</div>
      <div style="font-size:9.5px;font-weight:800;">Nº {html.escape(num_nf)}</div>
      <div style="font-size:8px;">Série {html.escape(serie_nf)}</div>
    </div>
    <div>
      <div style="text-align:center;margin-bottom:3px;">{svg_ch}</div>
      <span class="danfe-lbl">Chave de Acesso da NF-e</span>
      <div style="font-family:monospace;font-size:7.8px;font-weight:700;word-break:break-word;margin-bottom:3px;">{html.escape(chave_fmt)}</div>
      <span class="danfe-lbl">Protocolo de Autorização de Uso</span>
      <div style="font-size:7.6px;font-weight:700;">{html.escape(prot_txt)}</div>
    </div>
  </div>
  <div class="danfe-grid" style="grid-template-columns: 2fr 1fr 1fr;">
    <div class="danfe-c"><span class="danfe-lbl">Natureza da Operação</span><div class="danfe-val">{html.escape(nat_op)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Data de Emissão</span><div class="danfe-val">{_fmt_data_br_gnre(dt_emi)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">UF Destino / Guia Vinculada</span><div class="danfe-val">{html.escape(dest_uf or '-')} • {html.escape(str(g.get('tipo_guia') or 'GNRE'))}</div></div>
  </div>
  <div class="danfe-box-hdr">Destinatário / Remetente</div>
  <div class="danfe-grid" style="grid-template-columns: 2fr 1fr 0.9fr;">
    <div class="danfe-c"><span class="danfe-lbl">Nome / Razão Social</span><div class="danfe-val">{html.escape(dest_nome)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">CNPJ / CPF</span><div class="danfe-val">{html.escape(dest_doc)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Inscrição Estadual</span><div class="danfe-val">{html.escape(dest_ie)}</div></div>
  </div>
  <div class="danfe-grid" style="grid-template-columns: 1.8fr 1fr 0.45fr 0.65fr;">
    <div class="danfe-c"><span class="danfe-lbl">Endereço</span><div class="danfe-val">{html.escape(dest_end_str)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Município</span><div class="danfe-val">{html.escape(dest_mun or '-')}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">UF</span><div class="danfe-val">{html.escape(dest_uf or '-')}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">CEP</span><div class="danfe-val">{html.escape(dest_cep)}</div></div>
  </div>
  <div class="danfe-box-hdr">Cálculo do Imposto &amp; DIFAL / FCP da Guia</div>
  <div class="danfe-grid" style="grid-template-columns: repeat(6, 1fr);">
    <div class="danfe-c"><span class="danfe-lbl">Base Cálc. ICMS</span><div class="danfe-val-num">R$ {_fnum(v_bc)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Valor ICMS</span><div class="danfe-val-num">R$ {_fnum(v_icms)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Valor Produtos</span><div class="danfe-val-num">R$ {_fnum(v_prod)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Valor Frete</span><div class="danfe-val-num">R$ {_fnum(v_frete)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Desconto</span><div class="danfe-val-num">R$ {_fnum(v_desc)}</div></div>
    <div class="danfe-c"><span class="danfe-lbl">Valor Total NF-e</span><div class="danfe-val-num">R$ {_fnum(v_nf)}</div></div>
  </div>
  <div class="danfe-difal-pill">
    <span><strong>ICMS UF Destino (DIFAL):</strong> R$ {_fnum(v_difal)}</span>
    <span><strong>FCP UF Destino:</strong> R$ {_fnum(v_fcp)}</span>
    <span><strong>Total da Guia ({html.escape(dest_uf or '-')}):</strong> R$ {_fnum(v_guia_tot)}</span>
    <span><strong>Cód. Barras / Controle Guia:</strong> {html.escape(_fmt_ld_48(g.get('codigo_barras'), g.get('linha_digitavel')) or str(g.get('numero_controle') or '-'))}</span>
  </div>
  <div class="danfe-box-hdr">Dados dos Produtos / Serviços</div>
  <table class="danfe-tbl">
    <thead>
      <tr>
        <th style="width:65px;">Cód. Prod</th>
        <th>Descrição do Produto / Serviço</th>
        <th style="width:55px;text-align:center;">NCM</th>
        <th style="width:38px;text-align:center;">CFOP</th>
        <th style="width:30px;text-align:center;">Un</th>
        <th style="width:50px;text-align:right;">Qtd.</th>
        <th style="width:65px;text-align:right;">Vlr. Unit.</th>
        <th style="width:68px;text-align:right;">Vlr. Total</th>
      </tr>
    </thead>
    <tbody>{tabela_itens_html}</tbody>
  </table>
  <div style="padding:4px 6px;border-top:1px solid #0f172a;font-size:7.6px;">
    <span class="danfe-lbl">Dados Adicionais / Informações Complementares</span>
    <div style="color:#334155;">{html.escape(inf_cpl or '-')}</div>
  </div>
</div>"""


def gerar_danfe_html_nfe(xml_nfe: Optional[str], guia: Optional[dict[str, Any]] = None) -> str:
    g = guia or {}
    bloco = _bloco_danfe_nfe_interno(xml_nfe, g)
    nf_num = html.escape(str(g.get("numero_nf") or "-"))
    uf_fav = html.escape(str(g.get("uf_favorecida") or "-"))
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>DANFE NF-e {nf_num} ({uf_fav})</title>
  <style>@page {{ size: A4 portrait; margin: 8mm; }}</style>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: Arial, Helvetica, sans-serif; margin: 0; padding: 0; background: #e2e8f0; color: #0f172a; }}
    .topbar {{ position: sticky; top: 0; z-index: 40; background: #0f172a; color: #fff; padding: 8px 16px; display: flex; justify-content: space-between; align-items: center; }}
    .topbar .btn {{ border: 1px solid #475569; background: #1e293b; color: #fff; padding: 5px 11px; border-radius: 4px; font-size: 11px; font-weight: 700; cursor: pointer; }}
    .topbar .btn-p {{ background: #0f766e; border-color: #14b8a6; }}
    .sheet {{ width: 210mm; max-width: 100%; margin: 12px auto; background: #fff; padding: 7mm 8mm; box-shadow: 0 10px 28px rgba(15,23,42,.22); }}
    {CSS_DANFE_NFE}
    @media print {{
      body {{ background: #fff; }}
      .topbar {{ display: none !important; }}
      .sheet {{ width: 100%; margin: 0; padding: 0; box-shadow: none; }}
    }}
  </style>
</head>
<body>
  <div class="topbar">
    <div style="font-size:12px;font-weight:700;">DANFE NF-e {nf_num} • UF Destino {uf_fav}</div>
    <div style="display:flex;gap:8px;">
      <button class="btn btn-p" onclick="window.print()">Imprimir / Salvar PDF</button>
      <button class="btn" onclick="window.close()">Fechar</button>
    </div>
  </div>
  <div class="sheet">{bloco}</div>
</body>
</html>"""


def _bloco_par_guia_e_danfe(
    guia: dict[str, Any],
    idx: Optional[int] = None,
    total_lote: Optional[int] = None,
    xml_nfe: Optional[str] = None,
) -> str:
    uf_fav = str(guia.get("uf_favorecida") or "-").upper()
    tipo_guia = str(guia.get("tipo_guia") or "GNRE")
    nf_num = str(guia.get("numero_nf") or "-")
    val_tot = float(guia.get("valor_total") or 0)
    val_fmt = f"{val_tot:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    tem_bar = bool(guia.get("codigo_barras") or guia.get("linha_digitavel"))

    prefixo_par = (
        f"PAR #{idx:02d}/{total_lote:02d} • "
        if idx is not None and total_lote is not None
        else ""
    )
    prefixo_via = f"GUIA {idx:02d}/{total_lote:02d} — " if idx is not None and total_lote is not None else ""

    if tem_bar:
        via1 = _bloco_espelho_gnre_interno(guia, via_label=f"{prefixo_via}1ª VIA — BANCO / PAGAMENTO")
        via2 = _bloco_espelho_gnre_interno(guia, via_label=f"{prefixo_via}2ª VIA — CONTRIBUINTE / TRANSPORTE (ACOMPANHA NF-e)")
        bloco_guia = (
            f"{via1}"
            '<div class="cut-line"><span>Corte Aqui — Destacar 1ª Via (Banco) / 2ª Via (Transporte)</span></div>'
            f"{via2}"
        )
    else:
        bloco_guia = (
            '<div style="border:1.5px solid #f59e0b;background:#fef3c7;color:#92400e;padding:12px 14px;border-radius:6px;font-size:11px;font-weight:700;">'
            f'Guia ({html.escape(tipo_guia)} • {html.escape(uf_fav)}) da NF-e {html.escape(nf_num)} ainda sem código de barras emitido (Status: {html.escape(str(guia.get("status") or "-"))}).'
            "</div>"
        )

    bloco_danfe = _bloco_danfe_nfe_interno(xml_nfe if xml_nfe is not None else guia.get("xml_nfe"), guia)
    return f"""<div class="par-guia-danfe">
  <div class="par-hdr">
    <span><strong>{html.escape(prefixo_par)}NF-e {html.escape(nf_num)} ({html.escape(uf_fav)} • {html.escape(tipo_guia)})</strong> — Guia de Pagamento + DANFE Vinculados</span>
    <span>Total Guia: <strong>R$ {val_fmt}</strong></span>
  </div>
  {bloco_guia}
  <div class="danfe-page-wrap" style="page-break-before:always;break-before:page;">{bloco_danfe}</div>
</div>"""


def gerar_par_guia_e_danfe_html(guia: dict[str, Any], xml_nfe: Optional[str] = None) -> str:
    nf_num = html.escape(str(guia.get("numero_nf") or "-"))
    uf_fav = html.escape(str(guia.get("uf_favorecida") or "-"))
    tipo_guia = html.escape(str(guia.get("tipo_guia") or "GNRE"))
    conteudo = _bloco_par_guia_e_danfe(guia, xml_nfe=xml_nfe)
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>{tipo_guia} + DANFE NF-e {nf_num} ({uf_fav})</title>
  <style>@page {{ size: A4 portrait; margin: 8mm; }}</style>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: Arial, Helvetica, sans-serif; margin: 0; padding: 0; background: #e2e8f0; color: #0f172a; }}
    .topbar {{ position: sticky; top: 0; z-index: 40; background: #0f172a; color: #fff; padding: 8px 16px; display: flex; justify-content: space-between; align-items: center; }}
    .topbar .btn {{ border: 1px solid #475569; background: #1e293b; color: #fff; padding: 5px 11px; border-radius: 4px; font-size: 11px; font-weight: 700; cursor: pointer; }}
    .topbar .btn-p {{ background: #0f766e; border-color: #14b8a6; }}
    .sheet {{ width: 210mm; max-width: 100%; margin: 12px auto; background: #fff; padding: 7mm 9mm; box-shadow: 0 10px 28px rgba(15,23,42,.22); }}
    .cut-line {{ border-top: 1.5px dashed #64748b; margin: 12px 0; text-align: center; position: relative; height: 1px; }}
    .cut-line span {{ position: relative; top: -8px; background: #fff; padding: 0 8px; font-size: 8px; color: #64748b; font-weight: 700; text-transform: uppercase; }}
    .par-hdr {{ background: #f0fdfa; border: 1.5px solid #0f766e; color: #0f172a; padding: 5px 9px; border-radius: 4px; font-size: 10px; display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    {CSS_ESPELHO_GNRE_OFICIAL}
    {CSS_DANFE_NFE}
    @media print {{
      body {{ background: #fff; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
      .topbar {{ display: none !important; }}
      .sheet {{ width: 100%; margin: 0; padding: 0; box-shadow: none; }}
    }}
  </style>
</head>
<body>
  <div class="topbar">
    <div style="font-size:12px;font-weight:700;">Guia ({tipo_guia} • {uf_fav}) + DANFE NF-e {nf_num}</div>
    <div style="display:flex;gap:8px;">
      <button class="btn btn-p" onclick="window.print()">Imprimir / Salvar PDF</button>
      <button class="btn" onclick="window.close()">Fechar</button>
    </div>
  </div>
  <div class="sheet">{conteudo}</div>
</body>
</html>"""


def gerar_html_todos_pares_guia_danfe(
    guias: list[dict[str, Any]],
    titulo_lote: str = "Guias + DANFEs Vinculados (Retrato A4)",
) -> str:
    """Gera documento único em A4 Retrato contendo apenas os pares sequenciais Guia → DANFE (sem capa)."""
    ordenadas = _ordenar_guias_uf_nf(guias)
    pares_html: list[str] = []
    for idx, g in enumerate(ordenadas, start=1):
        br_cls = '<div style="page-break-before:always;break-before:page;"></div>' if idx > 1 else ""
        pares_html.append(br_cls + _bloco_par_guia_e_danfe(g, idx=idx, total_lote=len(ordenadas), xml_nfe=g.get("xml_nfe")))
    corpo = "".join(pares_html)
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>{html.escape(titulo_lote)} — Pares Guia + DANFE</title>
  <style id="page-style">@page {{ size: A4 portrait; margin: 8mm; }}</style>
  <style>
    * {{ box-sizing: border-box; font-family: Arial, Helvetica, sans-serif; }}
    body {{ margin: 0; padding: 0; background: #e2e8f0; color: #0f172a; }}
    .topbar {{ position: sticky; top: 0; z-index: 50; background: #0f766e; color: #fff; padding: 9px 16px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }}
    .topbar .btn {{ border: 1px solid #5eead4; background: #115e59; color: #fff; padding: 6px 11px; border-radius: 5px; font-size: 11.5px; font-weight: 700; cursor: pointer; }}
    .topbar .btn-p {{ background: #0284c7; border-color: #7dd3fc; }}
    .sheet {{ width: 210mm; max-width: 100%; margin: 12px auto; background: #fff; padding: 7mm 8mm; box-shadow: 0 10px 28px rgba(15,23,42,.22); }}
    .par-guia-danfe {{ margin-bottom: 10px; }}
    .par-hdr {{ background: #f0fdfa; border: 1.5px solid #0f766e; color: #0f172a; padding: 5px 9px; border-radius: 4px; font-size: 10px; display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    .cut-line {{ border-top: 1.5px dashed #64748b; margin: 10px 0; text-align: center; position: relative; height: 1px; }}
    .cut-line span {{ position: relative; top: -8px; background: #fff; padding: 0 8px; font-size: 8px; color: #64748b; font-weight: 700; text-transform: uppercase; }}
    {CSS_ESPELHO_GNRE_OFICIAL}
    {CSS_DANFE_NFE}
    @media print {{
      body {{ background: #fff; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
      .topbar {{ display: none !important; }}
      .sheet {{ width: 100%; margin: 0; padding: 0; box-shadow: none; }}
    }}
  </style>
</head>
<body>
  <div class="topbar">
    <div style="font-size:12px;font-weight:800;">JR FinCloud • {len(ordenadas)} Par(es) Guia + DANFE (Pronto p/ Imprimir Retrato A4)</div>
    <div style="display:flex;gap:8px;">
      <button class="btn btn-p" onclick="window.print()">Imprimir / Salvar PDF ({len(ordenadas)} pares)</button>
      <button class="btn" onclick="window.close()">Fechar</button>
    </div>
  </div>
  <div class="sheet">{corpo}</div>
</body>
</html>"""


def gerar_relatorio_html_lote_gnre(
    guias: list[dict[str, Any]],
    dados_empresa: dict[str, Any],
    titulo_lote: str = "Lote de Guias Interestaduais (GNRE / DUA-ES / DARE-SP)",
) -> str:
    """Gera documento A4 com relação completa Guias × NFs relacionadas, resumo por UF e espelhos para impressão."""
    ordenadas = _ordenar_guias_uf_nf(guias)
    agora_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    emp_nome = str(dados_empresa.get("razao_social") or (ordenadas[0].get("emit_razao") if ordenadas else "") or "BOAH / LALUA COMERCIO DE MODAS LTDA")
    emp_cnpj = str(dados_empresa.get("cnpj") or (ordenadas[0].get("emit_cnpj") if ordenadas else "") or "")

    tot_difal = sum(float(g.get("valor_difal") or 0) for g in ordenadas)
    tot_fcp = sum(float(g.get("valor_fcp") or 0) for g in ordenadas)
    tot_geral = sum(float(g.get("valor_total") or 0) for g in ordenadas)

    por_uf: dict[str, dict[str, Any]] = {}
    for g in ordenadas:
        uf = str(g.get("uf_favorecida") or "-")
        b = por_uf.setdefault(uf, {"uf": uf, "tipo": str(g.get("tipo_guia") or "GNRE"), "qtd": 0, "difal": 0.0, "fcp": 0.0, "total": 0.0})
        b["qtd"] += 1
        b["difal"] += float(g.get("valor_difal") or 0)
        b["fcp"] += float(g.get("valor_fcp") or 0)
        b["total"] += float(g.get("valor_total") or 0)

    linhas_uf = "".join(
        f"""<tr>
          <td><strong>{html.escape(u['uf'])}</strong></td>
          <td>{html.escape(u['tipo'])}</td>
          <td style="text-align:center;">{u['qtd']}</td>
          <td style="text-align:right;">{_fmt_brl(u['difal'])}</td>
          <td style="text-align:right;">{_fmt_brl(u['fcp'])}</td>
          <td style="text-align:right;font-weight:700;">{_fmt_brl(u['total'])}</td>
        </tr>"""
        for u in por_uf.values()
    )

    linhas_itens = "".join(
        f"""<tr style="{('background:#f8fafc;' if idx % 2 else '')}">
          <td style="text-align:center;">{idx + 1}</td>
          <td><strong>{html.escape(str(g.get('numero_nf') or '-'))}</strong><br><span style="color:#64748b;font-size:8px;">{_fmt_data_br_gnre(g.get('data_emissao_nf'))}</span></td>
          <td><strong>{html.escape(str(g.get('uf_favorecida') or '-'))}</strong><br><span style="color:#475569;font-size:8px;">{html.escape(str(g.get('tipo_guia') or ''))}</span></td>
          <td>{html.escape(str(g.get('dest_nome') or '-'))}<br><span style="color:#64748b;font-size:8px;">{html.escape(str(g.get('dest_doc') or ''))} • {html.escape(str(g.get('dest_municipio') or ''))}</span></td>
          <td style="font-family:monospace;font-size:8px;word-break:break-all;">{html.escape(str(g.get('chave_nfe') or '-'))}</td>
          <td style="text-align:right;">{_fmt_brl(g.get('valor_difal'))}<br><span style="color:#64748b;font-size:8px;">FCP: {_fmt_brl(g.get('valor_fcp'))}</span></td>
          <td style="text-align:right;font-weight:700;">{_fmt_brl(g.get('valor_total'))}</td>
          <td style="text-align:center;">{_fmt_data_br_gnre(g.get('dt_vencimento'))}</td>
          <td style="font-family:monospace;font-size:8px;word-break:break-all;">{html.escape(str(g.get('linha_digitavel') or g.get('codigo_barras') or g.get('numero_controle') or '-'))}</td>
          <td style="text-align:center;font-weight:700;">{html.escape(str(g.get('status') or '-'))}</td>
        </tr>"""
        for idx, g in enumerate(ordenadas)
    )

    pares_html = [
        (('<div style="page-break-before:always;break-before:page;"></div>' if idx > 1 else '') + _bloco_par_guia_e_danfe(g, idx=idx, total_lote=len(ordenadas), xml_nfe=g.get("xml_nfe")))
        for idx, g in enumerate(ordenadas, start=1)
    ]
    bloco_pares = ""
    if pares_html:
        bloco_pares = (
            '<div class="sec pares-section" style="page-break-before:always;break-before:page;">'
            '<div class="sec-title">3. Guias e Notas Fiscais Eletrônicas Relacionadas (DANFEs) — Sequência Pareada (Guia → DANFE)</div>'
            + "".join(pares_html)
            + "</div>"
        )

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <title>{html.escape(titulo_lote)}</title>
  <style id="page-style">@page {{ size: A4 portrait; margin: 8mm; }}</style>
  <style>
    * {{ box-sizing: border-box; font-family: 'Segoe UI', Arial, sans-serif; }}
    body {{ margin: 0; padding: 0; background: #e2e8f0; color: #0f172a; }}
    .topbar {{ position: sticky; top: 0; z-index: 50; background: #0f766e; color: #fff; padding: 9px 16px; display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; }}
    .topbar .btn {{ border: 1px solid #5eead4; background: #115e59; color: #fff; padding: 6px 11px; border-radius: 5px; font-size: 11.5px; font-weight: 700; cursor: pointer; }}
    .topbar .btn-p {{ background: #0284c7; border-color: #7dd3fc; }}
    .sheet {{ width: 210mm; max-width: 100%; margin: 12px auto; background: #fff; padding: 7mm 8mm; box-shadow: 0 10px 30px rgba(15,23,42,0.2); }}
    .capa-wrap {{ page-break-after: always; break-after: page; margin-bottom: 14px; }}
    .pares-section {{ page-break-before: always; break-before: page; }}
    .par-guia-danfe {{ margin-bottom: 10px; }}
    .par-hdr {{ background: #f0fdfa; border: 1.5px solid #0f766e; color: #0f172a; padding: 5px 9px; border-radius: 4px; font-size: 10px; display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    .cut-line {{ border-top: 1.5px dashed #64748b; margin: 10px 0; text-align: center; position: relative; height: 1px; }}
    .cut-line span {{ position: relative; top: -8px; background: #fff; padding: 0 8px; font-size: 8px; color: #64748b; font-weight: 700; text-transform: uppercase; }}
    .hdr {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2.5px solid #0f766e; padding-bottom: 7px; margin-bottom: 9px; }}
    .hdr h1 {{ margin: 0; font-size: 13.5px; color: #0f766e; text-transform: uppercase; }}
    .hdr .sub {{ font-size: 8.8px; color: #475569; margin-top: 2px; }}
    .tot-pill {{ background: #f0fdfa; border: 1.5px solid #0f766e; border-radius: 6px; padding: 5px 10px; text-align: right; flex-shrink: 0; }}
    .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 9px; }}
    .kpi {{ border: 1px solid #cbd5e1; border-radius: 5px; padding: 5px 7px; }}
    .kpi .kl {{ font-size: 7.5px; font-weight: 700; color: #64748b; text-transform: uppercase; }}
    .kpi .kv {{ font-size: 12px; font-weight: 800; color: #0f172a; margin-top: 2px; }}
    .sec {{ margin-bottom: 9px; }}
    .sec-title {{ font-size: 9px; font-weight: 800; color: #0f766e; text-transform: uppercase; background: #f1f5f9; padding: 4px 7px; border-left: 3.5px solid #0f766e; margin-bottom: 5px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 7.4px; table-layout: fixed; }}
    th {{ background: #0f766e; color: #fff; padding: 4px 4px; text-align: left; font-size: 7px; text-transform: uppercase; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    td {{ padding: 3.5px 4px; border-bottom: 1px solid #e2e8f0; vertical-align: top; word-break: break-word; }}
    {CSS_ESPELHO_GNRE_OFICIAL}
    {CSS_DANFE_NFE}
    .signs {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-top: 18px; }}
    .sign-line {{ border-top: 1px solid #334155; padding-top: 4px; text-align: center; font-size: 8.5px; font-weight: 700; color: #334155; }}
    @media print {{
      body {{ background: #fff; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
      .topbar {{ display: none !important; }}
      .sheet {{ width: 100%; margin: 0; padding: 0; box-shadow: none; }}
      .capa-wrap.ocultar-capa {{ display: none !important; page-break-after: auto !important; break-after: auto !important; }}
      .capa-wrap.ocultar-capa + .pares-section {{ page-break-before: auto !important; break-before: auto !important; }}
    }}
  </style>
  <script>
    function imprimirSomentePares() {{
      var c = document.getElementById('capa-lote');
      if (c) c.classList.add('ocultar-capa');
      window.addEventListener('afterprint', function _rst() {{
        if (c) c.classList.remove('ocultar-capa');
        window.removeEventListener('afterprint', _rst);
      }});
      window.print();
    }}
  </script>
</head>
<body>
  <div class="topbar">
    <div style="font-size:12px;font-weight:800;">JR FinCloud • Relação Completa: Guias × NFs Relacionadas (Retrato A4)</div>
    <div style="display:flex;gap:6px;flex-wrap:wrap;">
      <button class="btn" onclick="document.getElementById('page-style').innerHTML='@page{{size:A4 portrait;margin:8mm;}}'">Retrato (A4)</button>
      <button class="btn" onclick="document.getElementById('page-style').innerHTML='@page{{size:A4 landscape;margin:8mm;}}'">Paisagem (A4)</button>
      <button class="btn" onclick="const b=new Blob([document.documentElement.outerHTML],{{type:'text/html;charset=utf-8'}});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='Relacao_Guias_NFs.html';a.click();">Baixar HTML</button>
      <button class="btn" style="background:#0f172a;border-color:#94a3b8;" onclick="imprimirSomentePares()">🖨️ Imprimir Só Pares (Sem Capa)</button>
      <button class="btn btn-p" onclick="window.print()">Imprimir / Salvar PDF Tudo</button>
    </div>
  </div>
  <div class="sheet">
    <div class="capa-wrap" id="capa-lote">
      <div class="hdr">
        <div>
          <h1>{html.escape(titulo_lote)}</h1>
          <div class="sub"><strong>{html.escape(emp_nome)}</strong>{f' • CNPJ: {html.escape(emp_cnpj)}' if emp_cnpj else ''}</div>
          <div class="sub">Gerado em: {agora_str} • Conferência de Guias Emitidas × Notas Fiscais × Contas a Pagar</div>
        </div>
        <div class="tot-pill">
          <div style="font-size:8px;font-weight:700;color:#0f766e;text-transform:uppercase;">Valor Total do Lote</div>
          <div style="font-size:14px;font-weight:800;color:#0f172a;">{_fmt_brl(tot_geral)}</div>
        </div>
      </div>

      <div class="kpis">
        <div class="kpi"><div class="kl">Guias / NFs Relacionadas</div><div class="kv">{len(ordenadas)} nota(s)</div></div>
        <div class="kpi"><div class="kl">Total DIFAL</div><div class="kv">{_fmt_brl(tot_difal)}</div></div>
        <div class="kpi"><div class="kl">Total FCP</div><div class="kv">{_fmt_brl(tot_fcp)}</div></div>
        <div class="kpi"><div class="kl">UFs Envolvidas</div><div class="kv">{len(por_uf)} estado(s)</div></div>
      </div>

      <div class="sec">
        <div class="sec-title">1. Resumo Consolidado por Estado (UF)</div>
        <table>
          <thead><tr><th>UF</th><th>Tipo Guia</th><th style="width:65px;text-align:center;">Qtd. NFs</th><th style="width:90px;text-align:right;">DIFAL</th><th style="width:80px;text-align:right;">FCP</th><th style="width:95px;text-align:right;">Total</th></tr></thead>
          <tbody>{linhas_uf}</tbody>
        </table>
      </div>

      <div class="sec">
        <div class="sec-title">2. Relação Analítica — Guias × Notas Fiscais Relacionadas</div>
        <table>
          <thead>
            <tr>
              <th style="width:20px;text-align:center;">#</th>
              <th style="width:52px;">NF-e</th>
              <th style="width:46px;">UF / Guia</th>
              <th>Destinatário / Município</th>
              <th style="width:128px;">Chave de Acesso NF-e</th>
              <th style="width:64px;text-align:right;">DIFAL / FCP</th>
              <th style="width:58px;text-align:right;">Total</th>
              <th style="width:48px;text-align:center;">Venc.</th>
              <th style="width:118px;">Linha Digitável / Controle</th>
              <th style="width:50px;text-align:center;">Status</th>
            </tr>
          </thead>
          <tbody>{linhas_itens}</tbody>
        </table>
      </div>

      <div class="signs">
        <div class="sign-line">Fiscal / Faturamento (NFs)</div>
        <div class="sign-line">Financeiro / Contas a Pagar</div>
        <div class="sign-line">Diretoria / Autorização</div>
      </div>
    </div>
    {bloco_pares}
  </div>
</body>
</html>"""


def gerar_xlsx_relacao_gnre(guias: list[dict[str, Any]]) -> bytes:
    """Gera planilha Excel (.xlsx) relacionando todas as Guias às suas NFs de origem e Resumo por UF."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    ordenadas = _ordenar_guias_uf_nf(guias)
    wb = Workbook()

    ws = wb.active
    ws.title = "Guias x NFs"
    headers = [
        "NF-e", "Série", "Emissão NF", "Chave NF-e", "UF", "Tipo Guia", "Receita",
        "Destinatário", "CPF/CNPJ Dest.", "Município", "DIFAL (R$)", "FCP (R$)",
        "Valor Total (R$)", "Vencimento", "Linha Digitável", "Código de Barras",
        "Nº Controle / Recibo", "Status", "ID Título CP",
    ]
    ws.append(headers)
    fill_hdr = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    font_hdr = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr

    por_uf: dict[str, dict[str, Any]] = {}
    for g in ordenadas:
        ws.append([
            str(g.get("numero_nf") or ""),
            str(g.get("serie_nf") or ""),
            _fmt_data_br_gnre(g.get("data_emissao_nf")),
            str(g.get("chave_nfe") or ""),
            str(g.get("uf_favorecida") or ""),
            str(g.get("tipo_guia") or ""),
            str(g.get("codigo_receita") or "100102"),
            str(g.get("dest_nome") or ""),
            str(g.get("dest_doc") or ""),
            str(g.get("dest_municipio") or ""),
            round(float(g.get("valor_difal") or 0), 2),
            round(float(g.get("valor_fcp") or 0), 2),
            round(float(g.get("valor_total") or 0), 2),
            _fmt_data_br_gnre(g.get("dt_vencimento")),
            str(g.get("linha_digitavel") or ""),
            str(g.get("codigo_barras") or ""),
            str(g.get("numero_controle") or g.get("recibo_lote") or ""),
            str(g.get("status") or ""),
            str(g.get("titulo_id") or ""),
        ])
        uf = str(g.get("uf_favorecida") or "-")
        b = por_uf.setdefault(uf, {"uf": uf, "tipo": str(g.get("tipo_guia") or "GNRE"), "qtd": 0, "difal": 0.0, "fcp": 0.0, "total": 0.0})
        b["qtd"] += 1
        b["difal"] += float(g.get("valor_difal") or 0)
        b["fcp"] += float(g.get("valor_fcp") or 0)
        b["total"] += float(g.get("valor_total") or 0)

    ws.append([
        "TOTAL", "", "", "", "", "", "", f"{len(ordenadas)} NF(s)", "", "",
        round(sum(float(g.get("valor_difal") or 0) for g in ordenadas), 2),
        round(sum(float(g.get("valor_fcp") or 0) for g in ordenadas), 2),
        round(sum(float(g.get("valor_total") or 0) for g in ordenadas), 2),
        "", "", "", "", "", "",
    ])
    for col_idx in range(1, len(headers) + 1):
        ws.cell(row=ws.max_row, column=col_idx).font = Font(bold=True)

    ws_uf = wb.create_sheet("Resumo por UF")
    hdr_uf = ["UF", "Tipo Guia", "Qtd. NFs", "DIFAL (R$)", "FCP (R$)", "Valor Total (R$)"]
    ws_uf.append(hdr_uf)
    for col_idx in range(1, len(hdr_uf) + 1):
        c = ws_uf.cell(row=1, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr
    for u in por_uf.values():
        ws_uf.append([u["uf"], u["tipo"], u["qtd"], round(u["difal"], 2), round(u["fcp"], 2), round(u["total"], 2)])
    ws_uf.append([
        "TOTAL", "", sum(u["qtd"] for u in por_uf.values()),
        round(sum(u["difal"] for u in por_uf.values()), 2),
        round(sum(u["fcp"] for u in por_uf.values()), 2),
        round(sum(u["total"] for u in por_uf.values()), 2),
    ])
    for col_idx in range(1, len(hdr_uf) + 1):
        ws_uf.cell(row=ws_uf.max_row, column=col_idx).font = Font(bold=True)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def gerar_pacote_zip_guias_e_nfs(
    guias: list[dict[str, Any]],
    dados_empresa: dict[str, Any],
    titulo_lote: str = "Lote de Guias Interestaduais (GNRE / DUA-ES / DARE-SP)",
) -> bytes:
    """
    Gera um .ZIP consolidado contendo:
      - 00_Relacao_Guias_e_NFs.xlsx (planilha relacionando todas as guias x NFs)
      - 01_Capa_e_Guias_Imprimir.html (capa A4 + resumo UF + espelhos)
      - 02_Guias_PDF_Unificado.pdf (todas as guias com PDF unificadas na ordem UF + NF)
      - guias_individuais/... (.pdf ou .html por NF)
    """
    ordenadas = _ordenar_guias_uf_nf(guias)
    xlsx_bytes = gerar_xlsx_relacao_gnre(ordenadas)
    html_capa = gerar_relatorio_html_lote_gnre(ordenadas, dados_empresa, titulo_lote=titulo_lote)
    html_pares_unico = gerar_html_todos_pares_guia_danfe(ordenadas, titulo_lote=titulo_lote)

    writer_unificado = PdfWriter()
    qtd_paginas_pdf = 0

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("00_Relacao_Guias_e_NFs.xlsx", xlsx_bytes)
        zf.writestr("01_Capa_e_Guias_Imprimir.html", html_capa.encode("utf-8"))
        zf.writestr("03_Todos_Pares_Guia_e_DANFE.html", html_pares_unico.encode("utf-8"))

        for idx_par, g in enumerate(ordenadas, start=1):
            tipo = re.sub(r"[^A-Za-z0-9_]", "", str(g.get("tipo_guia") or "GUIA"))
            uf = re.sub(r"[^A-Za-z0-9]", "", str(g.get("uf_favorecida") or "XX"))
            nf = re.sub(r"[^A-Za-z0-9]", "", str(g.get("numero_nf") or "0"))
            val_str = f"{float(g.get('valor_total') or 0):.2f}".replace(".", "_")
            nome_base = f"guias_individuais/{tipo}_{uf}_NF{nf}_R{val_str}"

            pdf_raw: Optional[bytes] = None
            if g.get("pdf_bytes"):
                pdf_raw = bytes(g["pdf_bytes"])
            elif g.get("pdf_b64"):
                try:
                    pdf_raw = base64.b64decode(str(g["pdf_b64"]))
                except Exception:
                    pdf_raw = None

            if pdf_raw:
                zf.writestr(f"{nome_base}.pdf", pdf_raw)
                try:
                    rd = PdfReader(io.BytesIO(pdf_raw))
                    for pg in rd.pages:
                        writer_unificado.add_page(pg)
                        qtd_paginas_pdf += 1
                except Exception:
                    pass
            else:
                espelho = str(g.get("html_espelho") or "").strip() or gerar_espelho_html_gnre(g)
                zf.writestr(f"{nome_base}.html", espelho.encode("utf-8"))

            danfe_html = gerar_danfe_html_nfe(g.get("xml_nfe"), g)
            zf.writestr(f"nfs_relacionadas/DANFE_NF{nf}_{uf}.html", danfe_html.encode("utf-8"))
            if g.get("xml_nfe"):
                ch_seg = re.sub(r"[^A-Za-z0-9]", "", str(g.get("chave_nfe") or "")) or nf
                zf.writestr(f"nfs_relacionadas/xml/NFe_{nf}_{ch_seg}.xml", str(g["xml_nfe"]).encode("utf-8"))

            par_html = gerar_par_guia_e_danfe_html(g, g.get("xml_nfe"))
            zf.writestr(f"pares_guia_e_danfe/{idx_par:02d}_{uf}_NF{nf}_Guia_e_DANFE.html", par_html.encode("utf-8"))

        if qtd_paginas_pdf > 0:
            pdf_buf = io.BytesIO()
            writer_unificado.write(pdf_buf)
            zf.writestr("02_Guias_PDF_Unificado.pdf", pdf_buf.getvalue())

    return buf.getvalue()
