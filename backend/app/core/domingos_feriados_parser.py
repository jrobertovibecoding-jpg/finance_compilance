"""
Parser e motor de regras de Domingos e Feriados Trabalhados — BOAH / SOLAR.
Lê:
  1. PDF "Registros de ponto" (VR Ponto) multi-páginas por Equipe
  2. Texto do e-mail enviado pelo DP com as Equipes e Colaboradores

Aplica regras de pagamento:
  - Vilas (Boah - Vilas): Domingo R$ 70,00 | Feriado R$ 70,00 (configurável)
  - Demais Lojas: Domingo R$ 33,75 | Feriado R$ 0,00 (Pago na Folha / desmarcado por padrão)
"""

from __future__ import annotations

from datetime import date, datetime
import io
import re
import unicodedata
from typing import Any

from pypdf import PdfReader


def _strip_accents_upper(txt: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (txt or "").strip())
    sem = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sem).upper().strip()


def _normalizar_nome_chave(nome: str) -> str:
    return re.sub(r"[^A-Z0-9 ]+", "", _strip_accents_upper(nome)).strip()


def normalizar_equipe_filial(texto: str) -> tuple[str, str, bool]:
    """
    Mapeia o rótulo de equipe/loja para (equipe_label, filial_padrao, eh_vilas).
    """
    up = _strip_accents_upper(texto)
    if "VILAS" in up:
        return "EQUIPE VILAS", "Boah - Vilas", True
    if "SDB" in up or "SHOPPING DA BAHIA" in up:
        return "EQUIPE SDB", "Boah - SDB", False
    if "HORTO" in up:
        return "EQUIPE HORTO", "Boah - Horto", False
    if "BARRA" in up:
        return "EQUIPE BARRA", "Boah - Barra", False
    if "PASEO" in up:
        return "EQUIPE PASEO", "Boah - Paseo", False
    if "SOLAR" in up:
        return "EQUIPE SOLAR", "Solar - Geral", False
    if any(k in up for k in ("MATRIZ", "ATELIE", "ADM", "PITUBA")):
        return "EQUIPE MATRIZ", "Boah - Matriz", False
    limpo = re.sub(r"^(EQUIPE|LOJA)\s*[:\-]?\s*", "", up).strip()
    filial = f"Boah - {limpo.title()}" if limpo else "Boah - Matriz"
    return (f"EQUIPE {limpo}" if limpo else "EQUIPE MATRIZ"), filial, False


def calcular_regra_domingo_feriado(
    filial: str,
    tipo_dia: str,
    valor_vilas_domingo: float = 70.0,
    valor_vilas_feriado: float = 70.0,
    valor_demais_domingo: float = 33.75,
    valor_demais_feriado: float = 0.0,
) -> dict[str, Any]:
    """Calcula valor padrão, flag incluir e status 'Pago na Folha' conforme loja e tipo do dia."""
    tipo = "FERIADO" if _strip_accents_upper(tipo_dia) == "FERIADO" else "DOMINGO"
    _, filial_norm, eh_vilas = normalizar_equipe_filial(filial)

    if eh_vilas:
        val = round(float(valor_vilas_feriado if tipo == "FERIADO" else valor_vilas_domingo), 2)
        pago_na_folha = val <= 0
        regra_desc = f"Vilas ({'Feriado' if tipo == 'FERIADO' else 'Domingo'})"
    else:
        if tipo == "FERIADO":
            val = round(float(valor_demais_feriado), 2)
            pago_na_folha = val <= 0
            regra_desc = "Pago na Folha (Feriado Demais Lojas)" if pago_na_folha else "Feriado Demais Lojas"
        else:
            val = round(float(valor_demais_domingo), 2)
            pago_na_folha = val <= 0
            regra_desc = "Domingo Demais Lojas"

    return {
        "filial": filial_norm,
        "valor": val,
        "incluir": val > 0,
        "pago_na_folha": pago_na_folha,
        "eh_vilas": eh_vilas,
        "regra_desc": regra_desc,
    }


def _calcular_horas_batidas(batidas: list[str]) -> tuple[int, str, str]:
    """
    Recebe horários 'HH:MM', ordena e calcula jornada total + alertas de batida ímpar/única.
    Retorna (total_minutos, 'HHhMM', alerta_ponto).
    """
    unicos = sorted({b.strip() for b in batidas if re.match(r"^\d{2}:\d{2}$", (b or "").strip())})
    if not unicos:
        return 0, "", ""

    def _to_min(hhmm: str) -> int:
        hh, mm = hhmm.split(":")
        return int(hh) * 60 + int(mm)

    mins = [_to_min(b) for b in unicos]
    if len(mins) == 1:
        return 0, "00h00", "Apenas 1 registro de ponto — conferir"

    if len(mins) % 2 == 0:
        total = 0
        for i in range(0, len(mins), 2):
            diff = mins[i + 1] - mins[i]
            if diff > 0:
                total += diff
        return total, f"{total // 60:02d}h{total % 60:02d}", ""

    amp = max(0, mins[-1] - mins[0])
    return (
        amp,
        f"{amp // 60:02d}h{amp % 60:02d}",
        f"Batida ímpar ({len(unicos)} registros — conferir ponto)",
    )


def _data_br_para_iso(data_br: str) -> str:
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", (data_br or "").strip())
    if not m:
        return ""
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"


def _inferir_tipo_dia_por_data_e_texto(data_iso: str, texto: str = "") -> str:
    up = _strip_accents_upper(texto)
    has_feriado = "FERIADO" in up
    has_domingo = "DOMINGO" in up
    if has_feriado and not has_domingo:
        return "FERIADO"
    if has_domingo and not has_feriado:
        return "DOMINGO"
    if data_iso:
        try:
            d = datetime.strptime(data_iso, "%Y-%m-%d").date()
            return "DOMINGO" if d.weekday() == 6 else "FERIADO"
        except Exception:
            pass
    return "DOMINGO"


def _limpar_nome_colaborador(raw: str) -> str:
    txt = re.sub(r"\s+", " ", (raw or "").strip(" -•\t\r\n:")).strip()
    return txt.upper()


def _eh_linha_ruido_ponto(linha: str) -> bool:
    up = _strip_accents_upper(linha)
    if not up:
        return True
    if up in {"BOAH", "NOME", "DATA", "HORA", "RESUMO", "TOTAIS", "TOTAL", "REGISTROS DE PONTO"}:
        return True
    if up.startswith(("EQUIPE:", "DE ", "POR ", "TOTAL ", "RESUMO")):
        return True
    if re.fullmatch(r"\d+(?:[.,]\d+)?", up):
        return True
    return False


def parse_pdf_registros_ponto(pdf_bytes: bytes) -> dict[str, Any]:
    """
    Extrai colaboradores, equipe/loja e batidas de ponto de PDF multi-páginas
    no formato 'Registros de ponto' (VR Ponto / BOAH).
    """
    if not pdf_bytes:
        raise ValueError("Arquivo PDF vazio.")

    reader = PdfReader(io.BytesIO(pdf_bytes))
    if not reader.pages:
        raise ValueError("PDF sem páginas legíveis.")

    re_linha_unica = re.compile(
        r"^(.+?)\s+(?:[A-Za-zÀ-ÿ]{3},\s*)?(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})\s*$"
    )
    re_data_hora_parcial = re.compile(
        r"^(?:[A-Za-zÀ-ÿ]{3},\s*)?(\d{2}/\d{2}/\d{4})(?:\s+(\d{2}:\d{2}))?\s*$"
    )
    re_hora = re.compile(r"^(\d{2}:\d{2})$")

    data_ref_br = ""
    emitido_por = ""
    emitido_em = ""
    equipes_set: list[str] = []
    agrupado: dict[tuple[str, str], dict[str, Any]] = {}

    for page in reader.pages:
        texto_pg = page.extract_text() or ""
        if not texto_pg.strip():
            continue

        linhas = [ln.strip() for ln in texto_pg.splitlines() if ln.strip()]

        m_eq = re.search(r"Equipe:\s*([^\r\n]+)", texto_pg, flags=re.IGNORECASE)
        eq_bruta = m_eq.group(1).strip() if m_eq else texto_pg[:200]
        equipe_lbl, filial_pg, eh_vilas = normalizar_equipe_filial(eq_bruta)
        if equipe_lbl not in equipes_set:
            equipes_set.append(equipe_lbl)

        if not data_ref_br:
            m_per = re.search(r"De\s+(\d{2}/\d{2}/\d{4})\s+at[eé]\s+(\d{2}/\d{2}/\d{4})", texto_pg, flags=re.IGNORECASE)
            if m_per:
                data_ref_br = m_per.group(1)

        if not emitido_por:
            m_por = re.search(
                r"Por\s+(.+?)\s+em\s+(\d{2}/\d{2}/\d{4}(?:\s+[àa]s\s+\d{2}:\d{2})?)",
                texto_pg,
                flags=re.IGNORECASE,
            )
            if m_por:
                emitido_por = re.sub(r"\s+", " ", m_por.group(1)).strip().upper()
                emitido_em = re.sub(r"\s+", " ", m_por.group(2)).strip()

        nome_pendente = ""
        data_pendente = ""

        for ln in linhas:
            if _eh_linha_ruido_ponto(ln):
                continue
            if re.search(r"De\s+\d{2}/\d{2}/\d{4}\s+at[eé]", ln, flags=re.IGNORECASE):
                continue
            if re.search(r"^Por\s+.+\s+em\s+\d{2}/\d{2}/\d{4}", ln, flags=re.IGNORECASE):
                continue

            m_full = re_linha_unica.match(ln)
            if m_full:
                nome_bruto = _limpar_nome_colaborador(m_full.group(1))
                dt_hit = m_full.group(2)
                hr_hit = m_full.group(3)
                if not data_ref_br:
                    data_ref_br = dt_hit
                if nome_bruto and not _eh_linha_ruido_ponto(nome_bruto):
                    chave = (filial_pg, _normalizar_nome_chave(nome_bruto))
                    reg = agrupado.setdefault(
                        chave,
                        {
                            "nome": nome_bruto,
                            "filial": filial_pg,
                            "equipe": equipe_lbl,
                            "eh_vilas": eh_vilas,
                            "data_br": dt_hit,
                            "batidas": [],
                            "origem": "PDF_PONTO",
                        },
                    )
                    reg["batidas"].append(hr_hit)
                nome_pendente = ""
                data_pendente = ""
                continue

            m_dh = re_data_hora_parcial.match(ln)
            if m_dh and nome_pendente:
                dt_hit = m_dh.group(1)
                hr_hit = m_dh.group(2) or ""
                if not data_ref_br:
                    data_ref_br = dt_hit
                if hr_hit:
                    chave = (filial_pg, _normalizar_nome_chave(nome_pendente))
                    reg = agrupado.setdefault(
                        chave,
                        {
                            "nome": nome_pendente,
                            "filial": filial_pg,
                            "equipe": equipe_lbl,
                            "eh_vilas": eh_vilas,
                            "data_br": dt_hit,
                            "batidas": [],
                            "origem": "PDF_PONTO",
                        },
                    )
                    reg["batidas"].append(hr_hit)
                    nome_pendente = ""
                    data_pendente = ""
                else:
                    data_pendente = dt_hit
                continue

            m_h = re_hora.match(ln)
            if m_h and nome_pendente and data_pendente:
                chave = (filial_pg, _normalizar_nome_chave(nome_pendente))
                reg = agrupado.setdefault(
                    chave,
                    {
                        "nome": nome_pendente,
                        "filial": filial_pg,
                        "equipe": equipe_lbl,
                        "eh_vilas": eh_vilas,
                        "data_br": data_pendente,
                        "batidas": [],
                        "origem": "PDF_PONTO",
                    },
                )
                reg["batidas"].append(m_h.group(1))
                nome_pendente = ""
                data_pendente = ""
                continue

            cand_nome = _limpar_nome_colaborador(ln)
            if cand_nome and re.search(r"[A-Z]{2,}", cand_nome):
                nome_pendente = cand_nome
                data_pendente = ""

    colaboradores: list[dict[str, Any]] = []
    for reg in agrupado.values():
        batidas_ord = sorted({b for b in reg["batidas"] if re.match(r"^\d{2}:\d{2}$", b)})
        tot_min, horas_fmt, alerta_ponto = _calcular_horas_batidas(batidas_ord)
        colaboradores.append({
            "nome": reg["nome"],
            "filial": reg["filial"],
            "equipe": reg["equipe"],
            "eh_vilas": reg["eh_vilas"],
            "batidas": batidas_ord,
            "qtd_batidas": len(batidas_ord),
            "horas_trabalhadas_min": tot_min,
            "horas_trabalhadas_fmt": horas_fmt,
            "alerta_ponto": alerta_ponto,
            "origem": "PDF_PONTO",
        })

    data_iso = _data_br_para_iso(data_ref_br) or date.today().isoformat()
    if not data_ref_br:
        data_ref_br = datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    tipo_dia = _inferir_tipo_dia_por_data_e_texto(data_iso)

    return {
        "data_trabalho": data_iso,
        "data_trabalho_br": data_ref_br,
        "tipo_dia": tipo_dia,
        "emitido_por": emitido_por,
        "emitido_em": emitido_em,
        "equipes": equipes_set,
        "colaboradores": colaboradores,
    }


def _eh_cabecalho_equipe_email(linha: str) -> bool:
    up = _strip_accents_upper(linha).strip(" :")
    if not up:
        return False
    if re.match(r"^(EQUIPE|LOJA|UNIDADE|FILIAL)\s+[A-Z0-9]", up):
        return True
    if up in {"SDB", "HORTO", "BARRA", "VILAS", "PASEO", "MATRIZ", "SOLAR"}:
        return True
    return False


def _eh_saudacao_ou_rodape_email(linha: str) -> bool:
    up = _strip_accents_upper(linha)
    if not up or len(up) < 3:
        return True
    prefixos_ignorar = (
        "BOM DIA",
        "BOA TARDE",
        "BOA NOITE",
        "ATENCIOSAMENTE",
        "ATT",
        "OBRIGAD",
        "SEGUE ",
        "SEGUEM ",
        "CONFORME ",
        "DOMINGO TRABALHADO",
        "FERIADO TRABALHADO",
        "REGISTRO DE PONTO",
        "LEVANTAMENTO DO PONTO",
        "DE:",
        "PARA:",
        "ASSUNTO:",
        "ENVIADO:",
    )
    if up.startswith(prefixos_ignorar):
        return True
    if ":" in up or "@" in up:
        return True
    if re.search(r"\d{2}/\d{2}/\d{4}", up):
        return True
    return False


def parse_texto_email_domingos_feriados(texto: str) -> dict[str, Any]:
    """
    Interpreta o texto do e-mail com cabeçalhos de Equipe e lista de colaboradores.
    """
    raw = (texto or "").strip()
    if not raw:
        raise ValueError("Texto do e-mail vazio.")

    m_dt = re.search(r"(\d{2}/\d{2}/\d{4})", raw)
    data_br = m_dt.group(1) if m_dt else ""
    data_iso = _data_br_para_iso(data_br) or date.today().isoformat()
    if not data_br:
        data_br = datetime.strptime(data_iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    tipo_dia = _inferir_tipo_dia_por_data_e_texto(data_iso, raw)

    equipe_atual = "EQUIPE MATRIZ"
    filial_atual = "Boah - Matriz"
    eh_vilas_atual = False
    equipes_set: list[str] = []
    vistos: set[tuple[str, str]] = set()
    colaboradores: list[dict[str, Any]] = []

    for ln_raw in raw.splitlines():
        ln = re.sub(r"\s+", " ", ln_raw).strip(" \t\r\n-•*")
        if not ln:
            continue
        if _eh_cabecalho_equipe_email(ln):
            equipe_atual, filial_atual, eh_vilas_atual = normalizar_equipe_filial(ln)
            if equipe_atual not in equipes_set:
                equipes_set.append(equipe_atual)
            continue
        if _eh_saudacao_ou_rodape_email(ln):
            continue

        nome_limpo = _limpar_nome_colaborador(ln)
        if not nome_limpo or not re.search(r"[A-Z]{2,}", nome_limpo):
            continue
        chave_dup = (filial_atual, _normalizar_nome_chave(nome_limpo))
        if chave_dup in vistos:
            continue
        vistos.add(chave_dup)
        colaboradores.append({
            "nome": nome_limpo,
            "filial": filial_atual,
            "equipe": equipe_atual,
            "eh_vilas": eh_vilas_atual,
            "batidas": [],
            "qtd_batidas": 0,
            "horas_trabalhadas_min": 0,
            "horas_trabalhadas_fmt": "",
            "alerta_ponto": "",
            "origem": "EMAIL_TEXTO",
        })

    return {
        "data_trabalho": data_iso,
        "data_trabalho_br": data_br,
        "tipo_dia": tipo_dia,
        "emitido_por": "",
        "emitido_em": "",
        "equipes": equipes_set,
        "colaboradores": colaboradores,
    }


def mesclar_fontes_domingos_feriados(
    res_pdf: dict[str, Any] | None,
    res_email: dict[str, Any] | None,
) -> dict[str, Any]:
    """Mescla lista extraída do PDF (com batidas) com eventual lista extraída do e-mail."""
    if res_pdf and not res_email:
        return res_pdf
    if res_email and not res_pdf:
        return res_email
    if not res_pdf and not res_email:
        raise ValueError("Nenhuma fonte fornecida.")

    assert res_pdf is not None and res_email is not None
    base = dict(res_pdf)
    mapa: dict[str, dict[str, Any]] = {}
    lista_final: list[dict[str, Any]] = []

    for col in res_pdf.get("colaboradores", []):
        k = _normalizar_nome_chave(col.get("nome", ""))
        item = dict(col)
        mapa[k] = item
        lista_final.append(item)

    for col_e in res_email.get("colaboradores", []):
        k = _normalizar_nome_chave(col_e.get("nome", ""))
        if k in mapa:
            mapa[k]["origem"] = "PDF+EMAIL"
        else:
            item_novo = dict(col_e)
            mapa[k] = item_novo
            lista_final.append(item_novo)

    equipes_unidas = list(res_pdf.get("equipes", []))
    for eq in res_email.get("equipes", []):
        if eq not in equipes_unidas:
            equipes_unidas.append(eq)

    base["equipes"] = equipes_unidas
    base["colaboradores"] = lista_final
    if not base.get("data_trabalho") and res_email.get("data_trabalho"):
        base["data_trabalho"] = res_email["data_trabalho"]
        base["data_trabalho_br"] = res_email["data_trabalho_br"]
    return base
