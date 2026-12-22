from contextlib import contextmanager
import base64
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import gzip
import hashlib
import os
import re
import tempfile
from typing import Any, Iterator, Optional
import xml.etree.ElementTree as ET

from cryptography import x509
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtensionOID, NameOID
import requests

from .security import SECRET_KEY

UF_TO_CUF = {
    "RO": "11", "AC": "12", "AM": "13", "RR": "14", "PA": "15", "AP": "16", "TO": "17",
    "MA": "21", "PI": "22", "CE": "23", "RN": "24", "PB": "25", "PE": "26", "AL": "27",
    "SE": "28", "BA": "29", "MG": "31", "ES": "32", "RJ": "33", "SP": "35", "PR": "41",
    "SC": "42", "RS": "43", "MS": "50", "MT": "51", "GO": "52", "DF": "53",
}

NFE_DISTDFE_URLS = {
    "PRODUCAO": "https://www1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx",
    "HOMOLOGACAO": "https://hom1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx",
}

CTE_DISTDFE_URLS = {
    "PRODUCAO": "https://www1.cte.fazenda.gov.br/CTeDistribuicaoDFe/CTeDistribuicaoDFe.asmx",
    "HOMOLOGACAO": "https://hom1.cte.fazenda.gov.br/CTeDistribuicaoDFe/CTeDistribuicaoDFe.asmx",
}

NFSE_ADN_URLS = {
    "PRODUCAO": "https://adn.nfse.gov.br/contribuintes/DFe",
    "HOMOLOGACAO": "https://adn.producaorestrita.nfse.gov.br/contribuintes/DFe",
}


def _get_fernet():
    """Retorna MultiFernet com chave dedicada (APP_ENCRYPTION_KEYS / SEFAZ_CERT_SECRET)
    e fallback somente de leitura para chaves legadas, permitindo rotação sem perda de dados."""
    from cryptography.fernet import MultiFernet

    seeds: list[str] = []
    raw_keys = os.getenv("APP_ENCRYPTION_KEYS", "").strip()
    if raw_keys:
        seeds.extend([k.strip() for k in raw_keys.split(",") if k.strip()])
    for env_name in ("SEFAZ_CERT_SECRET", "JWT_SECRET_KEY"):
        val = os.getenv(env_name, "").strip()
        if val and val not in seeds:
            seeds.append(val)
    if SECRET_KEY and SECRET_KEY not in seeds:
        seeds.append(SECRET_KEY)

    fernets = [Fernet(base64.urlsafe_b64encode(hashlib.sha256(s.encode("utf-8")).digest())) for s in seeds]
    return fernets[0] if len(fernets) == 1 else MultiFernet(fernets)


def criptografar_bytes(data: bytes) -> str:
    return _get_fernet().encrypt(data).decode("ascii")


def descriptografar_bytes(token: str) -> bytes:
    return _get_fernet().decrypt(token.encode("ascii"))


def criptografar_texto(texto: str) -> str:
    return criptografar_bytes((texto or "").encode("utf-8"))


def descriptografar_texto(token: str) -> str:
    return descriptografar_bytes(token).decode("utf-8")


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extrair_cnpj_certificado(cert: x509.Certificate, cn_text: str) -> str:
    # 1. CN ICP-Brasil normalmente vem como "RAZAO SOCIAL LTDA:10436619000105"
    m_cn = re.search(r":(\d{14})\b", cn_text or "")
    if m_cn:
        return m_cn.group(1)

    # 2. OID ICP-Brasil Pessoa Jurídica (2.16.76.1.3.3 = CNPJ) em SubjectAlternativeName
    try:
        san = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
        for other in san.get_values_for_type(x509.OtherName):
            if other.type_id.dotted_string == "2.16.76.1.3.3":
                digits = re.sub(r"\D", "", other.value.decode("latin1", errors="ignore"))
                if len(digits) >= 14:
                    return digits[-14:]
    except x509.ExtensionNotFound:
        pass

    m_any = re.search(r"(\d{14})", cn_text or "")
    return m_any.group(1) if m_any else ""


def inspecionar_certificado_pfx(pfx_bytes: bytes, senha: str) -> dict[str, Any]:
    if not pfx_bytes:
        raise ValueError("Arquivo do certificado está vazio.")
    pwd_bytes = (senha or "").encode("utf-8")
    try:
        private_key, cert, _ = pkcs12.load_key_and_certificates(pfx_bytes, pwd_bytes)
    except Exception as exc:
        raise ValueError(
            "Não foi possível abrir o arquivo .pfx/.p12. Confira se a senha e o arquivo estão corretos."
        ) from exc

    if private_key is None or cert is None:
        raise ValueError("O arquivo informado não contém chave privada e certificado digital A1 completos.")

    cn_attrs = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    cn_raw = str(cn_attrs[0].value) if cn_attrs else cert.subject.rfc4514_string()
    razao_social = re.sub(r":\d{11,14}$", "", cn_raw).strip() or cn_raw.strip()
    cnpj = _extrair_cnpj_certificado(cert, cn_raw)
    if not cnpj:
        raise ValueError("Não foi possível identificar o CNPJ no certificado e-CNPJ informado.")

    issuer_cn = cert.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    emissor = str(issuer_cn[0].value) if issuer_cn else cert.issuer.rfc4514_string()

    valido_de = _ensure_utc(getattr(cert, "not_valid_before_utc", None) or cert.not_valid_before)
    valido_ate = _ensure_utc(getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after)
    agora = datetime.now(timezone.utc)
    vencido = agora > valido_ate
    dias_restantes = int((valido_ate - agora).total_seconds() // 86400)

    return {
        "cnpj": cnpj,
        "razao_social": razao_social[:200],
        "emissor": emissor[:200],
        "serial_number": format(cert.serial_number, "x").upper()[:120],
        "valido_de": valido_de,
        "valido_ate": valido_ate,
        "vencido": vencido,
        "dias_restantes": dias_restantes,
    }


@contextmanager
def _pem_temp_files(pfx_bytes: bytes, senha: str) -> Iterator[tuple[str, str]]:
    private_key, cert, add_certs = pkcs12.load_key_and_certificates(pfx_bytes, (senha or "").encode("utf-8"))
    if private_key is None or cert is None:
        raise ValueError("Certificado A1 inválido ou sem chave privada.")

    key_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    if add_certs:
        for extra in add_certs:
            cert_pem += extra.public_bytes(serialization.Encoding.PEM)

    cert_fd, cert_path = tempfile.mkstemp(prefix="jr_cert_", suffix=".pem")
    key_fd, key_path = tempfile.mkstemp(prefix="jr_key_", suffix=".pem")
    try:
        try:
            os.chmod(cert_path, 0o600)
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        os.write(cert_fd, cert_pem)
        os.close(cert_fd)
        os.write(key_fd, key_pem)
        os.close(key_fd)
        yield cert_path, key_path
    finally:
        for p in (cert_path, key_path):
            try:
                if os.path.exists(p):
                    os.unlink(p)
            except OSError:
                pass


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_first_text(root: ET.Element, tag_names: list[str]) -> str:
    alvos = {t.lower() for t in tag_names}
    for t in tag_names:
        alvo = t.lower()
        for el in root.iter():
            if _local_name(el.tag).lower() == alvo and (el.text or "").strip():
                return (el.text or "").strip()
    _ = alvos
    return ""


def _parse_dec(raw: str) -> Decimal:
    txt = (raw or "").strip().replace(",", ".")
    if not txt:
        return Decimal("0.00")
    try:
        return Decimal(txt).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def extrair_resumo_xml_dfe(xml_str: str, tipo_doc: str, schema_dfe: str, nsu: str) -> Optional[dict[str, Any]]:
    schema_low = (schema_dfe or "").lower()
    if "evento" in schema_low or "proceventonfe" in schema_low or "proceventocte" in schema_low:
        try:
            root_ev = ET.fromstring(xml_str)
        except ET.ParseError:
            return None
        tp_ev = _find_first_text(root_ev, ["tpEvento"])
        if tp_ev not in ("110111", "110112"):
            return None
        chave_ev = re.sub(r"\D", "", _find_first_text(root_ev, ["chNFe", "chCTe"]))
        if len(chave_ev) != 44:
            return None
        return {
            "_evento_cancelamento": True,
            "tipo_doc": tipo_doc.upper(),
            "chave_acesso": chave_ev,
            "tp_evento": tp_ev,
            "justificativa": _find_first_text(root_ev, ["xJust", "xMotivo"])[:240],
            "nsu": nsu,
        }

    try:
        root = ET.fromstring(xml_str)
    except ET.ParseError:
        return None

    tipo = tipo_doc.upper()
    chave = ""
    for el in root.iter():
        lname = _local_name(el.tag).lower()
        if lname in ("chnfe", "chcte"):
            digits = re.sub(r"\D", "", el.text or "")
            if len(digits) == 44:
                chave = digits
                break
        if not chave and lname in ("infnfe", "infcte"):
            raw_id = re.sub(r"\D", "", el.attrib.get("Id", ""))
            if len(raw_id) == 44:
                chave = raw_id
                break

    if not chave:
        return None

    numero_doc = _find_first_text(root, ["nNF"] if tipo == "NFE" else ["nCT"])
    if not numero_doc:
        numero_doc = str(int(chave[25:34]))

    cnpj_emit = re.sub(r"\D", "", _find_first_text(root, ["CNPJ", "CPF"]))[:20]
    nome_emit = _find_first_text(root, ["xNome", "xFant"])[:200]
    dh_emi = _find_first_text(root, ["dhEmi", "dEmi"])
    data_emissao = dh_emi[:10] if len(dh_emi) >= 10 else ""

    if tipo == "CTE":
        v_rec = _parse_dec(_find_first_text(root, ["vRec"]))
        v_tprest = _parse_dec(_find_first_text(root, ["vTPrest"]))
        valor_total = v_rec if v_rec > Decimal("0.00") else v_tprest
    else:
        valor_total = _parse_dec(_find_first_text(root, ["vNF", "vProd"]))

    xml_low = xml_str.lower()
    xml_completo_disp = (
        "procnfe" in schema_low
        or "proccte" in schema_low
        or "<infnfe" in xml_low
        or "<infcte" in xml_low
    )

    return {
        "tipo_doc": tipo,
        "schema_dfe": schema_dfe[:60],
        "nsu": str(nsu or "0").zfill(15)[-15:],
        "chave_acesso": chave,
        "numero_doc": str(numero_doc)[:30],
        "cnpj_emitente": cnpj_emit,
        "nome_emitente": nome_emit,
        "data_emissao": data_emissao,
        "valor_total": valor_total,
        "xml_completo": xml_str,
        "xml_completo_disponivel": xml_completo_disp,
    }


def parse_ret_distdfe(soap_xml: str, tipo_doc: str) -> dict[str, Any]:
    root = ET.fromstring(soap_xml)
    c_stat = _find_first_text(root, ["cStat"])
    x_motivo = _find_first_text(root, ["xMotivo"])
    ult_nsu = _find_first_text(root, ["ultNSU"]).zfill(15)[-15:] if _find_first_text(root, ["ultNSU"]) else ""
    max_nsu = _find_first_text(root, ["maxNSU"]).zfill(15)[-15:] if _find_first_text(root, ["maxNSU"]) else ""

    docs: list[dict[str, Any]] = []
    for el in root.iter():
        if _local_name(el.tag).lower() == "doczip" and (el.text or "").strip():
            nsu_doc = el.attrib.get("NSU", ult_nsu or "0").zfill(15)[-15:]
            schema_doc = el.attrib.get("schema", "")
            raw_gz = base64.b64decode((el.text or "").strip())
            xml_str = gzip.decompress(raw_gz).decode("utf-8", errors="replace")
            resumo = extrair_resumo_xml_dfe(xml_str, tipo_doc=tipo_doc, schema_dfe=schema_doc, nsu=nsu_doc)
            if resumo:
                docs.append(resumo)

    return {
        "cStat": c_stat,
        "xMotivo": x_motivo,
        "ultNSU": ult_nsu,
        "maxNSU": max_nsu,
        "docs": docs,
    }


def _build_distdfe_soap(tipo_doc: str, c_uf: str, cnpj: str, ult_nsu: str, tp_amb: str) -> tuple[str, str]:
    cnpj_num = re.sub(r"\D", "", cnpj).zfill(14)[:14]
    nsu_fmt = str(ult_nsu or "0").strip().zfill(15)[-15:]
    if tipo_doc == "CTE":
        soap_action = "http://www.portalfiscal.inf.br/cte/wsdl/CTeDistribuicaoDFe/cteDistDFeInteresse"
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
            'xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">'
            "<soap12:Body>"
            '<cteDistDFeInteresse xmlns="http://www.portalfiscal.inf.br/cte/wsdl/CTeDistribuicaoDFe">'
            "<cteDadosMsg>"
            '<distDFeInt xmlns="http://www.portalfiscal.inf.br/cte" versao="1.00">'
            f"<tpAmb>{tp_amb}</tpAmb>"
            f"<cUFAutor>{c_uf}</cUFAutor>"
            f"<CNPJ>{cnpj_num}</CNPJ>"
            f"<distNSU><ultNSU>{nsu_fmt}</ultNSU></distNSU>"
            "</distDFeInt>"
            "</cteDadosMsg>"
            "</cteDistDFeInteresse>"
            "</soap12:Body>"
            "</soap12:Envelope>"
        )
    else:
        soap_action = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe/nfeDistDFeInteresse"
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
            'xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
            'xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">'
            "<soap12:Body>"
            '<nfeDistDFeInteresse xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe">'
            "<nfeDadosMsg>"
            '<distDFeInt xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.01">'
            f"<tpAmb>{tp_amb}</tpAmb>"
            f"<cUFAutor>{c_uf}</cUFAutor>"
            f"<CNPJ>{cnpj_num}</CNPJ>"
            f"<distNSU><ultNSU>{nsu_fmt}</ultNSU></distNSU>"
            "</distDFeInt>"
            "</nfeDadosMsg>"
            "</nfeDistDFeInteresse>"
            "</soap12:Body>"
            "</soap12:Envelope>"
        )
    return envelope, soap_action


def _consultar_distdfe_generico(
    *,
    tipo_doc: str,
    pfx_bytes: bytes,
    senha: str,
    cnpj: str,
    uf_autor: str,
    ult_nsu: str,
    ambiente: str = "PRODUCAO",
) -> dict[str, Any]:
    uf_norm = (uf_autor or "BA").strip().upper()
    c_uf = UF_TO_CUF.get(uf_norm, "29")
    amb_norm = (ambiente or "PRODUCAO").strip().upper()
    tp_amb = "2" if amb_norm == "HOMOLOGACAO" else "1"
    url_map = CTE_DISTDFE_URLS if tipo_doc == "CTE" else NFE_DISTDFE_URLS
    url = url_map["HOMOLOGACAO"] if tp_amb == "2" else url_map["PRODUCAO"]
    verify_ssl = os.getenv("SEFAZ_VERIFY_SSL", "true").strip().lower() not in ("0", "false", "no")

    envelope, soap_action = _build_distdfe_soap(tipo_doc, c_uf, cnpj, ult_nsu, tp_amb)
    headers = {
        "Content-Type": f'application/soap+xml; charset=utf-8; action="{soap_action}"',
    }

    with _pem_temp_files(pfx_bytes, senha) as (cert_path, key_path):
        resp = requests.post(
            url,
            data=envelope.encode("utf-8"),
            headers=headers,
            cert=(cert_path, key_path),
            timeout=30,
            verify=verify_ssl,
        )
    resp.raise_for_status()
    return parse_ret_distdfe(resp.text, tipo_doc=tipo_doc)


def consultar_distdfe_nfe(
    pfx_bytes: bytes,
    senha: str,
    cnpj: str,
    uf_autor: str = "BA",
    ult_nsu: str = "000000000000000",
    ambiente: str = "PRODUCAO",
) -> dict[str, Any]:
    return _consultar_distdfe_generico(
        tipo_doc="NFE",
        pfx_bytes=pfx_bytes,
        senha=senha,
        cnpj=cnpj,
        uf_autor=uf_autor,
        ult_nsu=ult_nsu,
        ambiente=ambiente,
    )


def _build_distdfe_chave_soap(
    c_uf: str,
    cnpj: str,
    chave_acesso: str,
    tp_amb: str,
) -> tuple[str, str]:
    cnpj_num = re.sub(r"\D", "", str(cnpj or "")).zfill(14)[:14]
    chave_num = re.sub(r"\D", "", str(chave_acesso or ""))
    if len(chave_num) != 44:
        raise ValueError("Chave de acesso da NF-e deve conter exatamente 44 dígitos.")

    soap_action = "http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe/nfeDistDFeInteresse"
    envelope = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
        'xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">'
        "<soap12:Body>"
        '<nfeDistDFeInteresse xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeDistribuicaoDFe">'
        "<nfeDadosMsg>"
        '<distDFeInt xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.01">'
        f"<tpAmb>{tp_amb}</tpAmb>"
        f"<cUFAutor>{c_uf}</cUFAutor>"
        f"<CNPJ>{cnpj_num}</CNPJ>"
        f"<consChNFe><chNFe>{chave_num}</chNFe></consChNFe>"
        "</distDFeInt>"
        "</nfeDadosMsg>"
        "</nfeDistDFeInteresse>"
        "</soap12:Body>"
        "</soap12:Envelope>"
    )
    return envelope, soap_action


def consultar_nfe_por_chave(
    pfx_bytes: bytes,
    senha: str,
    cnpj: str,
    chave_acesso: str,
    uf_autor: str = "BA",
    ambiente: str = "PRODUCAO",
) -> dict[str, Any]:
    """Consulta NF-e completa no WebService DistDFe Nacional por Chave de Acesso (consChNFe)."""
    chave_num = re.sub(r"\D", "", str(chave_acesso or ""))
    if len(chave_num) != 44:
        raise ValueError("Chave de acesso da NF-e deve conter exatamente 44 dígitos.")

    uf_norm = (uf_autor or "BA").strip().upper()
    c_uf = UF_TO_CUF.get(uf_norm, "29")
    amb_norm = (ambiente or "PRODUCAO").strip().upper()
    tp_amb = "2" if amb_norm == "HOMOLOGACAO" else "1"
    url = NFE_DISTDFE_URLS["HOMOLOGACAO"] if tp_amb == "2" else NFE_DISTDFE_URLS["PRODUCAO"]
    verify_ssl = os.getenv("SEFAZ_VERIFY_SSL", "true").strip().lower() not in ("0", "false", "no")

    envelope, soap_action = _build_distdfe_chave_soap(
        c_uf=c_uf,
        cnpj=cnpj,
        chave_acesso=chave_num,
        tp_amb=tp_amb,
    )
    headers = {
        "Content-Type": f'application/soap+xml; charset=utf-8; action="{soap_action}"',
    }

    with _pem_temp_files(pfx_bytes, senha) as (cert_path, key_path):
        resp = requests.post(
            url,
            data=envelope.encode("utf-8"),
            headers=headers,
            cert=(cert_path, key_path),
            timeout=30,
            verify=verify_ssl,
        )
    resp.raise_for_status()
    return parse_ret_distdfe(resp.text, tipo_doc="NFE")


def consultar_distdfe_cte(
    pfx_bytes: bytes,
    senha: str,
    cnpj: str,
    uf_autor: str = "BA",
    ult_nsu: str = "000000000000000",
    ambiente: str = "PRODUCAO",
) -> dict[str, Any]:
    return _consultar_distdfe_generico(
        tipo_doc="CTE",
        pfx_bytes=pfx_bytes,
        senha=senha,
        cnpj=cnpj,
        uf_autor=uf_autor,
        ult_nsu=ult_nsu,
        ambiente=ambiente,
    )


def _find_subtree(root: ET.Element, tag_names: list[str]) -> Optional[ET.Element]:
    for t in tag_names:
        alvo = t.lower()
        for el in root.iter():
            if _local_name(el.tag).lower() == alvo:
                return el
    return None


def _decode_arquivo_xml(raw_b64: str) -> str:
    txt = (raw_b64 or "").strip()
    if not txt:
        return ""
    if txt.lstrip().startswith("<"):
        return txt
    raw_bytes = base64.b64decode(txt)
    try:
        return gzip.decompress(raw_bytes).decode("utf-8", errors="replace")
    except OSError:
        return raw_bytes.decode("utf-8", errors="replace")


def extrair_resumo_xml_nfse_nacional(
    xml_str: str,
    chave_acesso: str = "",
    nsu: str = "0",
    cnpj_proprio: str = "",
) -> Optional[dict[str, Any]]:
    try:
        root = ET.fromstring(xml_str)
    except ET.ParseError:
        return None

    prest_el = _find_subtree(root, ["emit", "prest", "PrestadorServico", "Prestador"])
    alvo_prest = prest_el if prest_el is not None else root
    cnpj_emit = re.sub(r"\D", "", _find_first_text(alvo_prest, ["CNPJ", "Cnpj", "CPF", "Cpf"]))[:20]
    nome_emit = _find_first_text(
        alvo_prest,
        ["xNome", "RazaoSocial", "RazaoSocialPrestador", "xFant", "NomeFantasia"],
    )[:200]

    cnpj_self = re.sub(r"\D", "", cnpj_proprio or "")
    if cnpj_self and cnpj_emit == cnpj_self:
        # Nota emitida PELA própria empresa (faturamento), não é conta a pagar
        return None

    chave = re.sub(r"^NFS", "", (chave_acesso or "").strip(), flags=re.IGNORECASE)[:64]
    if not chave:
        inf_el = _find_subtree(root, ["infNFSe", "InfNfse"])
        if inf_el is not None and inf_el.attrib.get("Id"):
            chave = re.sub(r"^NFS", "", inf_el.attrib.get("Id", ""), flags=re.IGNORECASE).strip()[:64]
    if not chave:
        return None

    numero_doc = _find_first_text(root, ["nNFSe", "NumeroNfse", "Numero", "nDF"])[:30]
    dh_emi = _find_first_text(root, ["dhEmi", "dCompet", "dhProc", "DataEmissao"])
    data_emissao = dh_emi[:10] if len(dh_emi) >= 10 else ""

    v_liq = _parse_dec(_find_first_text(root, ["vLiq", "ValorLiquidoNfse", "ValorLiquido"]))
    v_serv = _parse_dec(_find_first_text(root, ["vServ", "ValorServicos", "vServPrest"]))
    valor_total = v_liq if v_liq > Decimal("0.00") else v_serv

    return {
        "tipo_doc": "NFSE",
        "schema_dfe": "NFSe_Nacional",
        "nsu": str(nsu or "0").zfill(15)[-15:],
        "chave_acesso": chave,
        "numero_doc": numero_doc,
        "cnpj_emitente": cnpj_emit,
        "nome_emitente": nome_emit,
        "data_emissao": data_emissao,
        "valor_total": valor_total,
        "xml_completo": xml_str,
        "xml_completo_disponivel": True,
    }


def parse_ret_adn_nfse(
    payload: dict[str, Any],
    cnpj_proprio: str = "",
    ult_nsu_anterior: str = "0",
) -> dict[str, Any]:
    data = payload or {}
    status_proc = str(
        data.get("StatusProcessamento") or data.get("statusProcessamento") or ""
    ).strip()
    lote = data.get("LoteDFe")
    if lote is None:
        lote = data.get("loteDFe") or []
    if not isinstance(lote, list):
        lote = []

    try:
        max_nsu_int = int(re.sub(r"\D", "", str(ult_nsu_anterior or "0")) or "0")
    except ValueError:
        max_nsu_int = 0

    docs: list[dict[str, Any]] = []
    for item in lote:
        if not isinstance(item, dict):
            continue
        nsu_raw = item.get("NSU") if item.get("NSU") is not None else item.get("nsu")
        try:
            nsu_int = int(re.sub(r"\D", "", str(nsu_raw or "0")) or "0")
            if nsu_int > max_nsu_int:
                max_nsu_int = nsu_int
        except ValueError:
            nsu_int = 0

        tipo_reg = str(item.get("TipoDocumento") or item.get("tipoDocumento") or "NFSE").strip().upper()
        if "EVENTO" in tipo_reg:
            continue

        arq_b64 = item.get("ArquivoXml") or item.get("arquivoXml") or ""
        if not arq_b64:
            continue
        try:
            xml_str = _decode_arquivo_xml(arq_b64)
        except Exception:
            continue
        if not xml_str:
            continue

        chave = str(item.get("ChaveAcesso") or item.get("chaveAcesso") or "").strip()
        resumo = extrair_resumo_xml_nfse_nacional(
            xml_str=xml_str,
            chave_acesso=chave,
            nsu=str(nsu_int or nsu_raw or "0"),
            cnpj_proprio=cnpj_proprio,
        )
        if resumo:
            docs.append(resumo)

    tem_lote = len(lote) > 0
    return {
        "cStat": "138" if tem_lote else "137",
        "xMotivo": status_proc or ("Documentos localizados no ADN" if tem_lote else "Nenhum documento localizado no ADN"),
        "ultNSU": str(max_nsu_int),
        "maxNSU": str(max_nsu_int),
        "total_lote": len(lote),
        "docs": docs,
    }


def consultar_distdfe_nfse_nacional(
    pfx_bytes: bytes,
    senha: str,
    cnpj: str,
    ult_nsu: str = "0",
    ambiente: str = "PRODUCAO",
) -> dict[str, Any]:
    cnpj_num = re.sub(r"\D", "", cnpj).zfill(14)[:14]
    nsu_digits = re.sub(r"\D", "", str(ult_nsu or "0")) or "0"
    nsu_int = int(nsu_digits)
    amb_norm = (ambiente or "PRODUCAO").strip().upper()
    base_url = NFSE_ADN_URLS["HOMOLOGACAO"] if amb_norm == "HOMOLOGACAO" else NFSE_ADN_URLS["PRODUCAO"]
    url = f"{base_url}/{nsu_int}"
    verify_ssl = os.getenv("SEFAZ_VERIFY_SSL", "true").strip().lower() not in ("0", "false", "no")

    with _pem_temp_files(pfx_bytes, senha) as (cert_path, key_path):
        resp = requests.get(
            url,
            params={"cnpjConsulta": cnpj_num, "lote": "true"},
            headers={"Accept": "application/json"},
            cert=(cert_path, key_path),
            timeout=30,
            verify=verify_ssl,
        )

    if resp.status_code == 404:
        return {
            "cStat": "137",
            "xMotivo": "Nenhum documento localizado no ADN",
            "ultNSU": str(nsu_int),
            "maxNSU": str(nsu_int),
            "total_lote": 0,
            "docs": [],
        }

    resp.raise_for_status()
    return parse_ret_adn_nfse(
        resp.json(),
        cnpj_proprio=cnpj_num,
        ult_nsu_anterior=str(nsu_int),
    )


# ---------------------------------------------------------------------------
# Manifestação do Destinatário NF-e (NFeRecepcaoEvento4 - Ambiente Nacional)
# ---------------------------------------------------------------------------
NFE_EVENTO_URLS = {
    "PRODUCAO": "https://www.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx",
    "HOMOLOGACAO": "https://hom.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx",
}

MANIFESTACAO_EVENTOS = {
    "210200": "Confirmacao da Operacao",
    "210210": "Ciencia da Operacao",
    "210220": "Desconhecimento da Operacao",
    "210240": "Operacao nao Realizada",
}


def assinar_evento_manifestacao_xml(
    chave_acesso: str,
    cnpj: str,
    tp_evento: str,
    pfx_bytes: bytes,
    senha: str,
    ambiente: str = "PRODUCAO",
    justificativa: str = "",
    seq_evento: int = 1,
) -> str:
    """Monta e assina XMLDSig (Enveloped RSA-SHA1 + C14N) do envEvento de Manifestação do Destinatário."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding as asym_padding
    from lxml import etree as lxml_et

    chave_num = re.sub(r"\D", "", chave_acesso or "")
    cnpj_num = re.sub(r"\D", "", cnpj or "")
    tp_ev = (tp_evento or "").strip()
    if len(chave_num) != 44:
        raise ValueError("Chave de acesso NF-e inválida (deve conter 44 dígitos).")
    if len(cnpj_num) != 14:
        raise ValueError("CNPJ do destinatário inválido (14 dígitos).")
    if tp_ev not in MANIFESTACAO_EVENTOS:
        raise ValueError(f"Tipo de evento inválido. Use: {sorted(MANIFESTACAO_EVENTOS.keys())}")
    if tp_ev == "210240" and len((justificativa or "").strip()) < 15:
        raise ValueError("Evento 210240 (Operação não Realizada) exige justificativa com mínimo de 15 caracteres.")

    private_key, cert, _ = pkcs12.load_key_and_certificates(pfx_bytes, (senha or "").encode("utf-8"))
    if private_key is None or cert is None:
        raise ValueError("Certificado A1 inválido para assinatura XMLDSig.")

    tp_amb = "2" if (ambiente or "").strip().upper() == "HOMOLOGACAO" else "1"
    id_evento = f"ID{tp_ev}{chave_num}{seq_evento:02d}"
    dh_evento = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M:%S-03:00")
    desc_ev = MANIFESTACAO_EVENTOS[tp_ev]
    xjust_xml = f"<xJust>{(justificativa or '').strip()[:255]}</xJust>" if tp_ev == "210240" else ""

    ns = "http://www.portalfiscal.inf.br/nfe"
    inf_xml = (
        f'<infEvento xmlns="{ns}" Id="{id_evento}">'
        f"<cOrgao>91</cOrgao>"
        f"<tpAmb>{tp_amb}</tpAmb>"
        f"<CNPJ>{cnpj_num}</CNPJ>"
        f"<chNFe>{chave_num}</chNFe>"
        f"<dhEvento>{dh_evento}</dhEvento>"
        f"<tpEvento>{tp_ev}</tpEvento>"
        f"<nSeqEvento>{seq_evento}</nSeqEvento>"
        f"<verEvento>1.00</verEvento>"
        f'<detEvento versao="1.00"><descEvento>{desc_ev}</descEvento>{xjust_xml}</detEvento>'
        f"</infEvento>"
    )
    inf_node = lxml_et.fromstring(inf_xml.encode("utf-8"))
    c14n_inf = lxml_et.tostring(inf_node, method="c14n", exclusive=False, with_comments=False)
    digest_b64 = base64.b64encode(hashlib.sha1(c14n_inf).digest()).decode("ascii")

    ds_ns = "http://www.w3.org/2000/09/xmldsig#"
    signed_info_xml = (
        f'<SignedInfo xmlns="{ds_ns}">'
        '<CanonicalizationMethod Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/>'
        '<SignatureMethod Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1"/>'
        f'<Reference URI="#{id_evento}">'
        "<Transforms>"
        '<Transform Algorithm="http://www.w3.org/2000/09/xmldsig#enveloped-signature"/>'
        '<Transform Algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315"/>'
        "</Transforms>"
        '<DigestMethod Algorithm="http://www.w3.org/2000/09/xmldsig#sha1"/>'
        f"<DigestValue>{digest_b64}</DigestValue>"
        "</Reference>"
        "</SignedInfo>"
    )
    si_node = lxml_et.fromstring(signed_info_xml.encode("utf-8"))
    c14n_si = lxml_et.tostring(si_node, method="c14n", exclusive=False, with_comments=False)
    sig_bytes = private_key.sign(c14n_si, asym_padding.PKCS1v15(), hashes.SHA1())
    sig_b64 = base64.b64encode(sig_bytes).decode("ascii")
    cert_b64 = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode("ascii")

    id_lote = datetime.now(timezone.utc).strftime("%y%m%d%H%M%S")
    inf_sem_ns = inf_xml.replace(f' xmlns="{ns}"', "", 1)
    env_evento = (
        f'<envEvento xmlns="{ns}" versao="1.00">'
        f"<idLote>{id_lote}</idLote>"
        f'<evento versao="1.00">'
        f"{inf_sem_ns}"
        f'<Signature xmlns="{ds_ns}">'
        f"{signed_info_xml.replace(f' xmlns=\"{ds_ns}\"', '', 1)}"
        f"<SignatureValue>{sig_b64}</SignatureValue>"
        f"<KeyInfo><X509Data><X509Certificate>{cert_b64}</X509Certificate></X509Data></KeyInfo>"
        f"</Signature>"
        f"</evento>"
        f"</envEvento>"
    )
    return env_evento


def enviar_manifestacao_destinatario_nfe(
    chave_acesso: str,
    cnpj: str,
    tp_evento: str,
    pfx_bytes: bytes,
    senha: str,
    ambiente: str = "PRODUCAO",
    justificativa: str = "",
) -> dict[str, Any]:
    """Transmite evento de Manifestação do Destinatário para a SEFAZ (NFeRecepcaoEvento4)."""
    env_evento_xml = assinar_evento_manifestacao_xml(
        chave_acesso=chave_acesso,
        cnpj=cnpj,
        tp_evento=tp_evento,
        pfx_bytes=pfx_bytes,
        senha=senha,
        ambiente=ambiente,
        justificativa=justificativa,
    )
    soap_body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap12:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
        'xmlns:soap12="http://www.w3.org/2003/05/soap-envelope">'
        "<soap12:Body>"
        '<nfeDadosMsg xmlns="http://www.portalfiscal.inf.br/nfe/wsdl/NFeRecepcaoEvento4">'
        f"{env_evento_xml}"
        "</nfeDadosMsg>"
        "</soap12:Body>"
        "</soap12:Envelope>"
    )

    amb_norm = (ambiente or "PRODUCAO").strip().upper()
    url = NFE_EVENTO_URLS["HOMOLOGACAO"] if amb_norm == "HOMOLOGACAO" else NFE_EVENTO_URLS["PRODUCAO"]
    verify_ssl = os.getenv("SEFAZ_VERIFY_SSL", "true").strip().lower() not in ("0", "false", "no")

    with _pem_temp_files(pfx_bytes, senha) as (cert_path, key_path):
        resp = requests.post(
            url,
            data=soap_body.encode("utf-8"),
            headers={"Content-Type": "application/soap+xml; charset=utf-8"},
            cert=(cert_path, key_path),
            timeout=30,
            verify=verify_ssl,
        )
    resp.raise_for_status()

    root = ET.fromstring(resp.text)
    c_stat = ""
    x_motivo = ""
    n_prot = ""
    for el in root.iter():
        ln = _local_name(el.tag).lower()
        if ln == "retEvento".lower():
            c_stat = _find_first_text(el, ["cStat"])
            x_motivo = _find_first_text(el, ["xMotivo"])
            n_prot = _find_first_text(el, ["nProt"])
            break
    if not c_stat:
        c_stat = _find_first_text(root, ["cStat"])
        x_motivo = _find_first_text(root, ["xMotivo"])

    sucesso = c_stat in ("135", "136", "573")  # 135/136 vinculado, 573 duplicidade (já manifestado)
    return {
        "sucesso": sucesso,
        "cStat": c_stat,
        "xMotivo": x_motivo,
        "nProt": n_prot,
        "tp_evento": tp_evento,
        "chave_acesso": re.sub(r"\D", "", chave_acesso or ""),
    }
