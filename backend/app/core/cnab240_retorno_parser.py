"""
Parser FEBRABAN CNAB 240 — Arquivo Retorno de Pagamentos (Segmentos A, J e O).

Identifica liquidações efetivas (código '00'), agendamentos ('BD'/'BE') e
rejeições bancárias com motivo legível para baixa automática no Contas a Pagar.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

FEBRABAN_OCORRENCIAS: dict[str, str] = {
    "00": "Crédito ou Débito Efetivado (Liquidado)",
    "01": "Insuficiência de Fundos",
    "02": "Crédito ou Débito Cancelado pelo Pagador/Credor",
    "03": "Débito Autorizado pela Agência — Efetuado",
    "AA": "Controle Inválido",
    "AB": "Tipo de Operação Inválido",
    "AC": "Tipo de Serviço Inválido",
    "AD": "Forma de Lançamento Inválida",
    "AE": "Tipo/Número de Inscrição Inválido",
    "AF": "Código de Convênio Inválido",
    "AG": "Agência/Conta Corrente/DV Inválido",
    "AH": "Nº Sequencial do Registro no Lote Inválido",
    "AI": "Código de Segmento de Detalhe Inválido",
    "AJ": "Tipo de Movimento Inválido",
    "AK": "Código da Câmara de Compensação do Banco Favorecido Inválido",
    "AL": "Código do Banco Favorecido Inválido",
    "AM": "Agência Mantenedora da Conta Corrente do Favorecido Inválida",
    "AN": "Conta Corrente/DV do Favorecido Inválido",
    "AO": "Nome do Favorecido Não Informado",
    "AP": "Data Lançamento Inválida",
    "AQ": "Tipo/Quantidade da Moeda Inválido",
    "AR": "Valor do Lançamento Inválido",
    "AT": "Tipo/Número de Inscrição do Favorecido Inválido",
    "AU": "Logradouro do Favorecido Não Informado",
    "AV": "Nº do Local do Favorecido Não Informado",
    "AW": "Cidade do Favorecido Não Informada",
    "AX": "CEP/Complemento do Favorecido Inválido",
    "AY": "Sigla do Estado do Favorecido Inválida",
    "AZ": "Código/Nome do Banco Depositário Inválido",
    "BA": "Código/Nome da Agência Depositária Não Informado",
    "BB": "Seu Número Inválido",
    "BC": "Nosso Número Inválido",
    "BD": "Inclusão Efetuada com Sucesso (Agendado)",
    "BE": "Alteração Efetuada com Sucesso",
    "BF": "Exclusão Efetuada com Sucesso",
    "BG": "Agência/Conta Impedida Legalmente",
    "CA": "Código de Barras — Código do Banco Inválido",
    "CB": "Código de Barras — Código da Moeda Inválido",
    "CC": "Código de Barras — Dígito Verificador Geral Inválido",
    "CD": "Código de Barras — Valor do Título Inválido",
    "CE": "Código de Barras — Campo Livre Inválido",
    "CF": "Valor do Documento Inválido",
    "CG": "Valor do Abatimento Inválido",
    "CH": "Valor do Desconto Inválido",
    "CI": "Valor de Mora Inválido",
    "CJ": "Valor da Multa Inválido",
    "CK": "Valor do IR Inválido",
    "CL": "Valor do ISS Inválido",
    "HA": "Lote Não Aceito",
    "HB": "Inscrição da Empresa Inválida para o Contrato",
    "HC": "Convênio com a Empresa Inexistente/Inválido",
    "HD": "Agência/Conta Corrente da Empresa Inexistente/Inválida",
    "HE": "Tipo de Serviço Inválido para o Contrato",
    "HF": "Conta Corrente da Empresa com Saldo Insuficiente",
    "RJ": "Registro Rejeitado",
    "TA": "Lote Não Aceito — Totais do Lote com Diferença",
    "YA": "Título Não Encontrado",
    "YB": "Identificador Registro Opcional Inválido",
    "YC": "Código Padrão Inválido",
    "YD": "Código de Ocorrência Inválido",
    "YE": "Complemento de Ocorrência Inválido",
    "YF": "Alegação já Informada",
}


def _parse_data_ddmmaaaa(raw: str) -> str | None:
    s = "".join(ch for ch in (raw or "") if ch.isdigit())
    if len(s) != 8 or s == "00000000":
        return None
    try:
        dt = date(int(s[4:8]), int(s[2:4]), int(s[0:2]))
        return dt.isoformat()
    except ValueError:
        return None


def _parse_valor_centavos(raw: str) -> Decimal:
    s = "".join(ch for ch in (raw or "") if ch.isdigit())
    if not s:
        return Decimal("0.00")
    try:
        return (Decimal(int(s)) / Decimal("100")).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")


def _extrair_ocorrencias(raw: str) -> list[str]:
    txt = (raw or "").upper()
    cods: list[str] = []
    for i in range(0, min(len(txt), 10), 2):
        c = txt[i : i + 2].strip()
        if c and c not in cods:
            cods.append(c)
    return cods


def parse_retorno_cnab240(conteudo: bytes) -> dict[str, Any]:
    """Lê arquivo retorno CNAB 240 (.RET/.TXT) e retorna registros detalhados de pagamento."""
    try:
        texto = conteudo.decode("utf-8")
    except UnicodeDecodeError:
        texto = conteudo.decode("latin-1", errors="ignore")

    linhas = [ln.rstrip("\r\n") for ln in texto.splitlines() if ln.strip()]
    banco_codigo = ""
    itens: list[dict[str, Any]] = []

    for idx, ln in enumerate(linhas, start=1):
        if len(ln) < 100:
            continue
        tipo_reg = ln[7:8]
        if tipo_reg == "0":
            banco_codigo = ln[0:3].strip()
            continue
        if tipo_reg != "3":
            continue

        seg = ln[13:14].upper()
        if seg not in ("A", "J", "O"):
            continue

        linha_pad = ln.ljust(240)
        ocorrencias = _extrair_ocorrencias(linha_pad[230:240])
        if "00" in ocorrencias or "03" in ocorrencias:
            status_ret = "LIQUIDADO"
        elif "BD" in ocorrencias or "BE" in ocorrencias:
            status_ret = "AGENDADO"
        else:
            status_ret = "REJEITADO"

        motivos = [f"{c}: {FEBRABAN_OCORRENCIAS.get(c, 'Ocorrência bancária')}" for c in ocorrencias]

        if seg == "A":
            favorecido = linha_pad[43:73].strip()
            seu_numero = linha_pad[73:93].strip()
            dt_pgto = _parse_data_ddmmaaaa(linha_pad[93:101]) or _parse_data_ddmmaaaa(linha_pad[154:162])
            valor_real = _parse_valor_centavos(linha_pad[162:177])
            valor_nom = _parse_valor_centavos(linha_pad[119:134])
            valor = valor_real if valor_real > Decimal("0.00") else valor_nom
            cod_barras = ""
        elif seg == "J":
            cod_barras = linha_pad[17:61].strip()
            favorecido = linha_pad[61:91].strip()
            dt_pgto = _parse_data_ddmmaaaa(linha_pad[144:152]) or _parse_data_ddmmaaaa(linha_pad[91:99])
            valor_real = _parse_valor_centavos(linha_pad[152:167])
            valor_nom = _parse_valor_centavos(linha_pad[99:114])
            valor = valor_real if valor_real > Decimal("0.00") else valor_nom
            seu_numero = linha_pad[182:202].strip()
        else:  # Segmento O (Tributos / Concessionárias)
            cod_barras = linha_pad[17:61].strip()
            favorecido = linha_pad[61:91].strip()
            dt_pgto = _parse_data_ddmmaaaa(linha_pad[99:107]) or _parse_data_ddmmaaaa(linha_pad[91:99])
            valor = _parse_valor_centavos(linha_pad[107:122])
            seu_numero = linha_pad[122:142].strip()

        itens.append(
            {
                "linha": idx,
                "segmento": seg,
                "seu_numero": seu_numero,
                "favorecido": favorecido,
                "cod_barras": cod_barras,
                "data_pagamento": dt_pgto,
                "valor": float(valor),
                "ocorrencias": ocorrencias,
                "status_retorno": status_ret,
                "motivo": " | ".join(motivos) if motivos else "Sem código de ocorrência",
            }
        )

    return {
        "banco_codigo": banco_codigo,
        "total_registros": len(itens),
        "qtd_liquidados": sum(1 for i in itens if i["status_retorno"] == "LIQUIDADO"),
        "qtd_agendados": sum(1 for i in itens if i["status_retorno"] == "AGENDADO"),
        "qtd_rejeitados": sum(1 for i in itens if i["status_retorno"] == "REJEITADO"),
        "itens": itens,
    }
