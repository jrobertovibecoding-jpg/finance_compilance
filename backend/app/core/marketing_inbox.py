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


def extrair_dados_texto_marketing(texto: str) -> dict[str, Any]:
    """Extrai valor, vencimento, código de barras (47/48d), chave PIX e fornecedor de texto de PDF ou e-mail."""
    if not (texto or "").strip():
        return {}

    res: dict[str, Any] = {}

    # Código de barras: aceita SOMENTE boleto (47 dígitos) ou guia arrecadação iniciada por 8 (48 dígitos).
    # Nunca aceita chave de acesso NF-e/NFC-e/CT-e (44 dígitos).
    digs_linhas = re.findall(r"(?:\d[\d\.\-\s]{44,62}\d)", texto)
    for cand in digs_linhas:
        so_digs = re.sub(r"\D", "", cand)
        if len(so_digs) == 47 or (len(so_digs) == 48 and so_digs.startswith("8")):
            res["codigo_barras"] = so_digs
            break

    # Chave PIX Copia e Cola
    m_emv = re.search(r"(000201[0-9A-Za-z\.\-\s]{30,}6304[0-9A-Fa-f]{4})", texto)
    if m_emv:
        res["pix"] = re.sub(r"\s+", "", m_emv.group(1))
    else:
        m_pix = re.search(r"(?:chave\s*pix|pix)\s*[:\-]?\s*([A-Za-z0-9@\.\-\+\_]{5,80})", texto, re.IGNORECASE)
        if m_pix:
            res["pix"] = m_pix.group(1).strip()

    # Valor monetário (multi-linha)
    melhor_valor: Optional[Decimal] = None
    valores_rotulados = re.findall(
        r"(?:valor\s+(?:l[ií]quido(?:\s+da\s+nfs-?e)?|total\s+(?:da\s+nota|dos\s+servi[çc]os|dos\s+produtos|do\s+documento|geral)|do\s+servi[çc]o|do\s+documento|a\s+pagar|cobrado|reembolso)|total\s+(?:geral|a\s+pagar|da\s+nota|do\s+servi[çc]o))[^\d]{0,45}(\d{1,3}(?:\.\d{3})*,\d{2})",
        texto,
        re.IGNORECASE,
    )
    for vr in valores_rotulados:
        d = _parse_brl_decimal(vr)
        if d and (melhor_valor is None or d > melhor_valor):
            melhor_valor = d

    if melhor_valor is None:
        todos_rs = re.findall(r"R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})", texto)
        for vr in todos_rs:
            d = _parse_brl_decimal(vr)
            if d and (melhor_valor is None or d > melhor_valor):
                melhor_valor = d

    if melhor_valor is None:
        todos_sem_rs = re.findall(
            r"(?:\btotal\b|\bvalor\b)[^\d\n]{0,25}\n?\s*(\d{1,3}(?:\.\d{3})*,\d{2})",
            texto,
            re.IGNORECASE,
        )
        for vr in todos_sem_rs:
            d = _parse_brl_decimal(vr)
            if d and (melhor_valor is None or d > melhor_valor):
                melhor_valor = d

    if melhor_valor is not None:
        res["valor"] = melhor_valor

    # Data de vencimento
    m_venc = re.search(
        r"(?:vencimento|data\s*(?:de\s*)?pagamento|pagar\s*at[eé]|vence\s*(?:em|dia)?)[^\d]{0,30}(\d{2})/(\d{2})/(\d{4})",
        texto,
        re.IGNORECASE,
    )
    if m_venc:
        res["dt_vencimento"] = f"{m_venc.group(3)}-{m_venc.group(2)}-{m_venc.group(1)}"

    # Fornecedor / Favorecido (filtra cabeçalhos DANFE/NFS-e e a própria empresa compradora)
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
    """Extrai valor, vencimento, código de barras, chave PIX e possível fornecedor de um PDF de marketing."""
    texto = ""
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        partes = [pg.extract_text() or "" for pg in reader.pages[:6]]
        texto = "\n".join(partes)
    except Exception:
        return {}

    return extrair_dados_texto_marketing(texto)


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
