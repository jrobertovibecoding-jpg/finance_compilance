"""
Motor de captura e aprovação de despesas de Marketing via E-mail (Outlook IMAP / .eml).
Agrupa conversas por thread, extrai anexos (PDF/recibos/boletos) e detecta
automaticamente a resposta de aprovação do Coordenador de Marketing.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
import hashlib
import imaplib
import io
import re
import unicodedata
from typing import Any, Optional

from pypdf import PdfReader

from .sefaz_dfe import criptografar_texto, descriptografar_texto


def criptografar_segredo_imap(senha: str) -> str:
    return criptografar_texto(senha or "")


def descriptografar_segredo_imap(token: Optional[str]) -> str:
    if not token:
        return ""
    return descriptografar_texto(token)


def _strip_accents(texto: str) -> str:
    nkfd = unicodedata.normalize("NFKD", texto or "")
    return "".join(ch for ch in nkfd if not unicodedata.combining(ch))


def normalizar_assunto(assunto: str) -> str:
    s = (assunto or "").strip()
    while True:
        novo = re.sub(r"^\s*(?:re|res|enc|fwd|fw|aw|rv)\s*:\s*", "", s, flags=re.IGNORECASE)
        if novo == s:
            break
        s = novo.strip()
    return s or "(Sem assunto)"


def normalizar_thread_key(assunto: str) -> str:
    base = _strip_accents(normalizar_assunto(assunto)).lower()
    base = re.sub(r"\s+", " ", base).strip()
    slug = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:100]
    digest = hashlib.sha1(base.encode("utf-8")).hexdigest()[:12]
    return f"{slug or 'thread'}-{digest}"


def _limpar_corpo_novo(texto: str) -> str:
    """Remove citações antigas de resposta ('Em ... escreveu:', linhas com '>', 'De:/From:') para avaliar só a mensagem nova."""
    linhas_limpas: list[str] = []
    for ln in (texto or "").splitlines():
        st = ln.strip()
        if st.startswith(">"):
            continue
        if re.match(r"^(?:Em|On)\s+.+(?:escreveu|wrote)\s*:\s*$", st, re.IGNORECASE):
            break
        if re.match(r"^(?:De|From)\s*:\s*.+@.+", st, re.IGNORECASE):
            break
        if re.match(r"^-{4,}\s*(?:Original Message|Mensagem original)", st, re.IGNORECASE):
            break
        linhas_limpas.append(ln)
    return "\n".join(linhas_limpas).strip()


def _extrair_texto_email(msg: Any) -> str:
    textos_plain: list[str] = []
    textos_html: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get_content_disposition() or "").lower()
            if disp == "attachment":
                continue
            ctype = (part.get_content_type() or "").lower()
            try:
                payload = part.get_content()
            except Exception:
                raw = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                payload = raw.decode(charset, errors="replace")
            if not isinstance(payload, str):
                continue
            if ctype == "text/plain":
                textos_plain.append(payload)
            elif ctype == "text/html":
                textos_html.append(payload)
    else:
        try:
            payload = msg.get_content()
        except Exception:
            raw = msg.get_payload(decode=True) or b""
            payload = raw.decode(msg.get_content_charset() or "utf-8", errors="replace")
        if isinstance(payload, str):
            if (msg.get_content_type() or "").lower() == "text/html":
                textos_html.append(payload)
            else:
                textos_plain.append(payload)

    if textos_plain:
        return "\n".join(textos_plain).strip()
    if textos_html:
        html = "\n".join(textos_html)
        html = re.sub(r"<br\s*/?>", "\n", html, flags=re.IGNORECASE)
        html = re.sub(r"</p\s*>", "\n", html, flags=re.IGNORECASE)
        txt = re.sub(r"<[^>]+>", " ", html)
        return re.sub(r"[ \t]+", " ", txt).strip()
    return ""


def parse_eml_bytes(raw_bytes: bytes) -> dict[str, Any]:
    msg = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    from_name, from_email = parseaddr(str(msg.get("From") or ""))
    from_email = (from_email or "").strip().lower()
    from_name = (from_name or from_email or "Remetente").strip()
    assunto_raw = str(msg.get("Subject") or "(Sem assunto)").strip()
    message_id = str(msg.get("Message-ID") or "").strip()[:240]
    in_reply_to = str(msg.get("In-Reply-To") or "").strip()[:240]
    references = str(msg.get("References") or "").strip()

    dt_email: Optional[datetime] = None
    date_hdr = msg.get("Date")
    if date_hdr:
        try:
            dt_email = parsedate_to_datetime(str(date_hdr))
            if dt_email and dt_email.tzinfo is None:
                dt_email = dt_email.replace(tzinfo=timezone.utc)
        except Exception:
            dt_email = None

    corpo_completo = _extrair_texto_email(msg)
    corpo_novo = _limpar_corpo_novo(corpo_completo)

    anexos: list[dict[str, Any]] = []
    vistos_anexos: set[tuple[str, int]] = set()
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get_content_disposition() or "").lower()
            fname = part.get_filename()
            has_cid = bool(part.get("Content-ID"))
            if disp == "attachment" or fname:
                raw = part.get_payload(decode=True)
                if not raw:
                    continue
                nome = (fname or "anexo.bin").strip()[:240]
                ctype = (part.get_content_type() or "application/octet-stream").lower()[:120]
                # Ignora assinaturas inline genéricas (ex.: image.png, outlook-*.png)
                if (disp == "inline" or has_cid) and re.match(
                    r"^(?:image\d*|outlook-.*)\.(?:png|jpe?g|gif)$",
                    nome,
                    re.IGNORECASE,
                ):
                    continue
                if not fname and ctype.startswith("image/") and len(raw) < 12000:
                    continue
                chave_anx = (nome, len(raw))
                if chave_anx in vistos_anexos:
                    continue
                vistos_anexos.add(chave_anx)
                anexos.append({
                    "nome_arquivo": nome,
                    "content_type": ctype,
                    "conteudo": raw,
                    "tamanho_bytes": len(raw),
                })

    return {
        "message_id": message_id,
        "in_reply_to": in_reply_to,
        "references": references,
        "assunto": normalizar_assunto(assunto_raw),
        "assunto_original": assunto_raw,
        "thread_key": normalizar_thread_key(assunto_raw),
        "remetente_nome": from_name[:180],
        "remetente_email": from_email[:180],
        "data_email": dt_email or datetime.now(timezone.utc),
        "corpo_novo": corpo_novo,
        "corpo_resumo": (corpo_novo or corpo_completo)[:2000],
        "anexos": anexos,
    }


def _parse_brl_decimal(raw: str) -> Optional[Decimal]:
    s = re.sub(r"[^\d,\.]", "", raw or "").strip()
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        val = Decimal(s)
        return val if val > 0 else None
    except Exception:
        return None


def _fornecedor_eh_invalido(nome: Optional[str]) -> bool:
    norm = _strip_accents(nome or "").upper()
    norm = re.sub(r"\s+", " ", norm).strip()
    if len(norm) < 3:
        return True
    termos_invalidos = (
        "CNPJ/CPF",
        "DATA DA EMISS",
        "DATA DE ENTRADA",
        "HORA DE ENTRADA",
        "ENDERECO",
        "NOME/RAZ",
        "VALOR TOTAL",
        "DESTINAT",
        "TOMADOR",
        "DISCRIMINACAO",
        "INSCRICAO",
        "LALUA",
        "BOAH",
        "SOLAR SERVICOS",
    )
    return any(t in norm for t in termos_invalidos)


def _valor_guia_arrecadacao_48(digs48: str) -> Optional[Decimal]:
    """Extrai o valor monetário de uma linha digitável de arrecadação de 48 dígitos iniciada por '8'."""
    if len(digs48) != 48 or not digs48.startswith("8"):
        return None
    # Remove os 4 DVs de bloco (posições 11, 23, 35, 47) -> 44 dígitos do código de barras
    cod44 = digs48[0:11] + digs48[12:23] + digs48[24:35] + digs48[36:47]
    if len(cod44) != 44 or cod44[2] not in ("6", "7", "8", "9"):
        return None
    try:
        centavos = int(cod44[4:15])
        if centavos <= 0:
            return None
        return (Decimal(centavos) / Decimal("100")).quantize(Decimal("0.01"))
    except Exception:
        return None


def _chave_pix_valida(cand: str) -> bool:
    c = (cand or "").strip().strip(".,;:")
    if len(c) < 6:
        return False
    low = c.lower()
    if low in ("pagamento", "pagamentos", "transferencia", "transferência", "boleto", "copia", "cola", "chave", "dados", "banco", "conta", "enviar", "seguir", "segue"):
        return False
    # Aceita e-mail, UUID (EVP), telefone (+55...), CPF/CNPJ (11 ou 14 dígitos) ou EMV
    if "@" in c and "." in c:
        return True
    if re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", c):
        return True
    so_digs = re.sub(r"\D", "", c)
    if len(so_digs) in (11, 13, 14) and len(so_digs) >= len(c) - 6:
        return True
    if c.startswith("000201"):
        return True
    return False


def extrair_dados_texto_marketing(texto: str) -> dict[str, Any]:
    """Extrai valor, vencimento, código de barras (47/48d), chave PIX e fornecedor de texto de PDF ou e-mail."""
    if not (texto or "").strip():
        return {}

    res: dict[str, Any] = {}

    # 1) Código de barras: aceita SOMENTE boleto (47 dígitos) ou guia arrecadação iniciada por 8 (48 dígitos).
    # Nunca aceita chave de acesso NF-e/NFC-e/CT-e (44 dígitos).
    digs_linhas = re.findall(r"(?:\d[\d\.\-\s]{44,64}\d)", texto)
    for cand in digs_linhas:
        so_digs = re.sub(r"\D", "", cand)
        if len(so_digs) == 47:
            res["codigo_barras"] = so_digs
            try:
                from .vnda_auditoria import decodificar_linha_digitavel_boleto
                dec_bol = decodificar_linha_digitavel_boleto(so_digs)
                if dec_bol.get("valido"):
                    if dec_bol.get("valor") and dec_bol["valor"] > 0:
                        res["valor"] = Decimal(str(dec_bol["valor"])).quantize(Decimal("0.01"))
                    venc_b = dec_bol.get("dt_vencimento") or dec_bol.get("vencimento")
                    if venc_b:
                        res["dt_vencimento"] = str(venc_b)[:10]
            except Exception:
                pass
            break
        if len(so_digs) == 48 and so_digs.startswith("8"):
            res["codigo_barras"] = so_digs
            v_guia = _valor_guia_arrecadacao_48(so_digs)
            if v_guia and v_guia > 0:
                res["valor"] = v_guia
            break

    # 2) Chave PIX Copia e Cola ou Chave validada
    m_emv = re.search(r"(000201[0-9A-Za-z\.\-\s]{30,}6304[0-9A-Fa-f]{4})", texto)
    if m_emv:
        res["pix"] = re.sub(r"\s+", "", m_emv.group(1))
    else:
        for m_pix in re.finditer(r"(?:chave\s*pix|pix)\s*[:\-]?\s*([A-Za-z0-9@\.\-\+\_\/]{6,90})", texto, re.IGNORECASE):
            cand_pix = m_pix.group(1).strip().strip(".,;:")
            if _chave_pix_valida(cand_pix):
                res["pix"] = cand_pix
                break

    # 3) Valor monetário (com OU sem separador de milhar: 1500,00 ou 1.500,00)
    num_pat = r"((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})"
    melhor_valor: Optional[Decimal] = res.get("valor")
    if melhor_valor is None:
        valores_rotulados = re.findall(
            r"(?:\(=\)\s*)?(?:valor\s+(?:l[ií]quido(?:\s+da\s+nfs-?e)?|total\s+(?:da\s+nota|dos\s+servi[çc]os|dos\s+produtos|do\s+documento|geral)|do\s+servi[çc]o|do\s+documento|da\s+nota|bruto|a\s+pagar|a\s+receber|cobrado|reembolso)|total\s+(?:l[ií]quido|geral|a\s+pagar|da\s+nota|do\s+servi[çc]o))[^\d]{0,60}"
            + num_pat,
            texto,
            re.IGNORECASE,
        )
        for vr in valores_rotulados:
            d = _parse_brl_decimal(vr)
            if d and (melhor_valor is None or d > melhor_valor):
                melhor_valor = d

    if melhor_valor is None:
        todos_rs = re.findall(r"R\$\s*" + num_pat, texto)
        for vr in todos_rs:
            d = _parse_brl_decimal(vr)
            if d and (melhor_valor is None or d > melhor_valor):
                melhor_valor = d

    if melhor_valor is None:
        todos_sem_rs = re.findall(
            r"(?:\btotal\b|\bvalor\b|\bsubtotal\b)[^\d\n]{0,30}\n?\s*" + num_pat,
            texto,
            re.IGNORECASE,
        )
        for vr in todos_sem_rs:
            d = _parse_brl_decimal(vr)
            if d and (melhor_valor is None or d > melhor_valor):
                melhor_valor = d

    if melhor_valor is not None:
        res["valor"] = melhor_valor

    # 4) Data de vencimento (dd/mm/aaaa, dd-mm-aaaa, dd.mm.aaaa ou aaaa-mm-dd)
    if "dt_vencimento" not in res:
        m_venc = re.search(
            r"(?:vencimento|data\s*(?:de\s*)?pagamento|pagar\s*at[eé]|vence\s*(?:em|dia)?)[^\d]{0,35}(\d{2})[/\.\-](\d{2})[/\.\-](\d{4})",
            texto,
            re.IGNORECASE,
        )
        if m_venc:
            res["dt_vencimento"] = f"{m_venc.group(3)}-{m_venc.group(2)}-{m_venc.group(1)}"
        else:
            m_iso = re.search(
                r"(?:vencimento|data\s*(?:de\s*)?pagamento|vence\s*(?:em|dia)?)[^\d]{0,35}(\d{4})-(\d{2})-(\d{2})",
                texto,
                re.IGNORECASE,
            )
            if m_iso:
                res["dt_vencimento"] = f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"

    # 5) Fornecedor / Favorecido (filtra cabeçalhos DANFE/NFS-e e a própria empresa compradora)
    for m_forn in re.finditer(
        r"(?:emitente|prestador(?:\s+de\s+servi[çc]os)?|favorecido|benefici[aá]rio|fornecedor|raz[aã]o\s*social|nome\s*/\s*raz[aã]o\s*social|nome\s*do\s*solicitante)\s*[:\-]?\s*([^\n]{3,90})",
        texto,
        re.IGNORECASE,
    ):
        cand = re.sub(r"\s+", " ", m_forn.group(1)).strip()[:150]
        if not _fornecedor_eh_invalido(cand):
            res["fornecedor"] = cand
            break

    return res


def extrair_dados_pdf_marketing(pdf_bytes: bytes, nome_arquivo: str = "") -> dict[str, Any]:
    """Extrai valor, vencimento, código de barras, chave PIX e possível fornecedor de um PDF (com fallback robusto)."""
    texto = ""
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes), strict=False)
        partes = [pg.extract_text() or "" for pg in reader.pages[:6]]
        texto = "\n".join(partes)
    except Exception:
        texto = ""

    # Fallback 1: extrator bruto de streams PDF (útil para PDFs bancários / boletos malformados)
    if len(texto.strip()) < 20:
        try:
            from .gnre_engine import _extrair_texto_pdf_bruto
            bruto = _extrair_texto_pdf_bruto(pdf_bytes)
            if bruto and len(bruto.strip()) > len(texto.strip()):
                texto = bruto
        except Exception:
            pass

    res = extrair_dados_texto_marketing(texto)

    # Fallback 2: parser especializado de boleto PDF (se ainda faltou valor ou código de barras)
    if not res.get("valor") or not res.get("codigo_barras"):
        try:
            from .vnda_auditoria import parse_boleto_pdf
            bol = parse_boleto_pdf(pdf_bytes, nome_arquivo or "anexo.pdf")
            if bol.get("linha_digitavel") and not res.get("codigo_barras"):
                res["codigo_barras"] = re.sub(r"\D", "", str(bol["linha_digitavel"]))
            if bol.get("valor") and float(bol["valor"]) > 0 and not res.get("valor"):
                res["valor"] = Decimal(str(bol["valor"])).quantize(Decimal("0.01"))
            venc_p = bol.get("dt_vencimento") or bol.get("vencimento")
            if venc_p and not res.get("dt_vencimento"):
                res["dt_vencimento"] = str(venc_p)[:10]
        except Exception:
            pass

    res["_texto_vazio"] = len(texto.strip()) < 15 and not res.get("valor") and not res.get("codigo_barras")
    return res


def extrair_dados_xml_marketing(xml_bytes: bytes, nome_arquivo: str = "") -> dict[str, Any]:
    """Extrai valor, vencimento e fornecedor de anexos XML (NF-e, CT-e ou NFS-e)."""
    res: dict[str, Any] = {}
    try:
        from .sefaz_dfe import extrair_resumo_xml_dfe, extrair_resumo_xml_nfse_nacional
        xml_str = xml_bytes.decode("utf-8", errors="ignore")
        low = xml_str.lower()
        if "nfse" in low or "compnfse" in low or "infnfse" in low:
            info = extrair_resumo_xml_nfse_nacional(xml_str)
        else:
            tipo_xml = "CTE" if ("cteproc" in low or "<infcte" in low) else "NFE"
            info = extrair_resumo_xml_dfe(xml_str, tipo_xml, "procNFe", "0")
        if info:
            val = info.get("valor_total")
            if val and Decimal(str(val)) > 0:
                res["valor"] = Decimal(str(val)).quantize(Decimal("0.01"))
            emit = (info.get("nome_emitente") or info.get("emitente_nome") or "").strip()
            if emit and not _fornecedor_eh_invalido(emit):
                res["fornecedor"] = emit[:150]
        # Fallback direto nas tags XML padrão (caso XML venha sem chave de 44 dígitos)
        if "valor" not in res:
            for tag in ("vNF", "ValorLiquidoNfse", "vLiq", "ValorServicos", "vServ", "vRec", "vProd"):
                m_v = re.search(rf"<(?:\w+:)?{tag}>\s*([0-9]+(?:\.[0-9]{{1,2}})?)\s*</(?:\w+:)?{tag}>", xml_str, re.IGNORECASE)
                if m_v:
                    dv = Decimal(m_v.group(1)).quantize(Decimal("0.01"))
                    if dv > 0:
                        res["valor"] = dv
                        break
        if "fornecedor" not in res:
            for tag in ("xNome", "RazaoSocial", "xFant"):
                m_n = re.search(rf"<(?:\w+:)?{tag}>\s*([^<]{{3,150}})\s*</(?:\w+:)?{tag}>", xml_str, re.IGNORECASE)
                if m_n:
                    cand = re.sub(r"\s+", " ", m_n.group(1)).strip()[:150]
                    if not _fornecedor_eh_invalido(cand):
                        res["fornecedor"] = cand
                        break
        # Tenta capturar vencimento da duplicata (<dVenc>2026-12-20</dVenc>)
        m_dvenc = re.search(r"<(?:\w+:)?dVenc>\s*(\d{4}-\d{2}-\d{2})\s*</(?:\w+:)?dVenc>", xml_str, re.IGNORECASE)
        if m_dvenc:
            res["dt_vencimento"] = m_dvenc.group(1)
    except Exception:
        pass
    return res


def extrair_dados_anexo_marketing(raw_bytes: bytes, nome_arquivo: str = "", content_type: str = "") -> dict[str, Any]:
    """Dispatcher unificado: detecta PDF ou XML por extensão, MIME ou magic bytes e extrai os dados."""
    if not raw_bytes:
        return {}
    nome_low = (nome_arquivo or "").lower()
    ct_low = (content_type or "").lower()
    head = raw_bytes[:64].lstrip()

    if nome_low.endswith(".pdf") or "pdf" in ct_low or head.startswith(b"%PDF-"):
        return extrair_dados_pdf_marketing(raw_bytes, nome_arquivo)

    if nome_low.endswith(".xml") or "xml" in ct_low or head.startswith((b"<?xml", b"<nfeProc", b"<NFe", b"<CompNfse", b"<NFSe", b"<cteProc")):
        return extrair_dados_xml_marketing(raw_bytes, nome_arquivo)

    return {}


def _split_csv_tokens(raw: str) -> list[str]:
    return [x.strip().lower() for x in re.split(r"[,;\n]+", raw or "") if x.strip()]


def detectar_decisao_coordenador(
    corpo_novo: str,
    remetente_email: str,
    coordenador_emails_raw: str,
    palavras_aprovacao_raw: str,
    palavras_reprovacao_raw: str,
) -> Optional[str]:
    coords = _split_csv_tokens(coordenador_emails_raw)
    email_norm = (remetente_email or "").strip().lower()
    if not coords or email_norm not in coords:
        return None

    texto_norm = _strip_accents(corpo_novo or "").lower()
    if not texto_norm:
        return None

    for kw in _split_csv_tokens(palavras_reprovacao_raw):
        kw_norm = _strip_accents(kw)
        if kw_norm and kw_norm in texto_norm:
            return "REPROVADO_COORDENADOR"

    for kw in _split_csv_tokens(palavras_aprovacao_raw):
        kw_norm = _strip_accents(kw)
        if kw_norm and kw_norm in texto_norm:
            return "APROVADO_COORDENADOR"

    return None


def _validar_host_imap_seguro(host: str, port: int) -> None:
    """Bloqueia SSRF para IPs privados, loopback, link-local e portas não-IMAP."""
    import ipaddress
    import socket

    port_int = int(port or 993)
    if port_int not in (993, 143):
        raise ValueError("Porta IMAP não permitida. Use 993 (IMAPS) ou 143.")

    host_clean = (host or "").strip().lower()
    if not host_clean or host_clean in ("localhost", "localhost.localdomain") or host_clean.endswith(".internal") or host_clean.endswith(".local"):
        raise ValueError("Servidor IMAP não permitido por política de segurança (SSRF).")

    try:
        infos = socket.getaddrinfo(host_clean, port_int, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Não foi possível resolver o servidor IMAP '{host_clean}'.") from exc

    for info in infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if not ip_obj.is_global:
            raise ValueError("Servidor IMAP resolve para endereço interno/privado não permitido (SSRF).")


def buscar_emails_imap(
    host: str,
    port: int,
    user: str,
    password: str,
    pasta: str = "INBOX",
    dias_retroativos: int = 30,
    limite: int = 80,
) -> list[dict[str, Any]]:
    """Conecta no servidor IMAP (ex.: outlook.office365.com:993) e retorna e-mails parseados."""
    if not host or not user or not password:
        raise ValueError("Informe servidor IMAP, usuário (e-mail) e senha/App Password.")

    _validar_host_imap_seguro(host, int(port or 993))

    conn: Optional[imaplib.IMAP4] = None
    try:
        if int(port or 993) == 993:
            conn = imaplib.IMAP4_SSL(host, int(port), timeout=25)
        else:
            conn = imaplib.IMAP4(host, int(port or 143), timeout=25)

        try:
            conn.login(user, password)
        except imaplib.IMAP4.error as exc:
            msg_err = str(exc)
            raise ValueError(
                f"Falha ao autenticar no Outlook/IMAP ({msg_err}). "
                "No Microsoft 365/Outlook, verifique se IMAP está habilitado e use uma Senha de Aplicativo caso tenha MFA."
            ) from exc

        status_sel, _ = conn.select(f'"{pasta or "INBOX"}"', readonly=True)
        if status_sel != "OK":
            status_sel, _ = conn.select(pasta or "INBOX", readonly=True)
        if status_sel != "OK":
            raise ValueError(f"Pasta '{pasta}' não encontrada na caixa {user}.")

        since_str = (datetime.now(timezone.utc) - timedelta(days=max(1, dias_retroativos))).strftime("%d-%b-%Y")
        status_srch, data_srch = conn.search(None, f'(SINCE "{since_str}")')
        if status_srch != "OK" or not data_srch or not data_srch[0]:
            return []

        ids = data_srch[0].split()
        ids = ids[-max(1, min(limite, 200)):]

        mensagens: list[dict[str, Any]] = []
        for msg_num in ids:
            st_f, msg_data = conn.fetch(msg_num, "(RFC822)")
            if st_f != "OK" or not msg_data:
                continue
            for item in msg_data:
                if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
                    mensagens.append(parse_eml_bytes(bytes(item[1])))
                    break
        return mensagens
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass
