"""
Motor Oficial de DRE Gerencial (Padrão CFO) — JR FinCloud.

Estrutura em cascata alinhada ao Plano de Contas (grupos_categorias.json):
  (+) Receita Bruta de Vendas (Lojas Físicas, E-commerce, Direct, Adquirentes + Títulos a Receber)
  (-) Deduções, Devoluções e Impostos sobre Vendas (Grupo 223 + deduções de receita)
  (=) RECEITA LÍQUIDA
  (-) Custos Variáveis de Produção / CMV (Grupos 121, 111, 112)
  (-) Despesas Variáveis com Vendas e Pessoal Variável (Grupos 222, 221 + taxas adquirentes)
  (=) MARGEM DE CONTRIBUIÇÃO (R$ e %)
  (-) Despesas Fixas Operacionais (Grupos 214, 212, 211, 217, 218, 213, 215, 219 e Outros Operacionais)
  (=) EBITDA / RESULTADO OPERACIONAL (R$ e %)
  (-) Resultado Financeiro (Grupos 216 e 226)
  (=) LUCRO LÍQUIDO OPERACIONAL (R$ e %)
  --- Abaixo da Linha (Movimentação Patrimonial / Fluxo de Caixa Livre) ---
  (-) Investimentos / CAPEX (Grupo 224)
  (-) Retirada de Sócios (Grupo 225)
  (-) Contratos de Mútuo (Grupo 227)
  (=) GERAÇÃO DE CAIXA LIVRE
"""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import html
import io
import json
from pathlib import Path
import re
from typing import Any, Optional
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pypdf import PdfReader


MESES_PT = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

CENTROS_CUSTO_OFICIAIS: list[dict[str, str]] = [
    # Bloco 100 — Centros de Lucro (Lojas & Canais de Venda)
    {"codigo": "101", "nome": "Loja Boah - Barra", "tipo_unidade": "LOJA_SHOPPING", "bloco": "LOJAS_CANAIS", "responsavel": "Gerência Barra"},
    {"codigo": "102", "nome": "Loja Boah - SDB", "tipo_unidade": "LOJA_SHOPPING", "bloco": "LOJAS_CANAIS", "responsavel": "Gerência SDB"},
    {"codigo": "103", "nome": "Loja Boah - Paseo", "tipo_unidade": "LOJA_SHOPPING", "bloco": "LOJAS_CANAIS", "responsavel": "Gerência Paseo"},
    {"codigo": "104", "nome": "Loja Boah - Vilas", "tipo_unidade": "LOJA_RUA", "bloco": "LOJAS_CANAIS", "responsavel": "Gerência Vilas"},
    {"codigo": "105", "nome": "Loja Boah - Horto Florestal", "tipo_unidade": "LOJA_RUA", "bloco": "LOJAS_CANAIS", "responsavel": "Gerência Horto"},
    {"codigo": "106", "nome": "E-commerce & Direct (Olist Vnda)", "tipo_unidade": "ECOMMERCE", "bloco": "LOJAS_CANAIS", "responsavel": "E-commerce"},
    {"codigo": "107", "nome": "Solar", "tipo_unidade": "UNIDADE_NEGOCIO", "bloco": "LOJAS_CANAIS", "responsavel": "Operação Solar"},
    # Bloco 200 — Cadeia de Produto & Operação (Fábrica / Atelier)
    {"codigo": "201", "nome": "Estilo / Desenvolvimento de Produto", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Estilo"},
    {"codigo": "202", "nome": "Planejamento (PCP)", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Planejamento"},
    {"codigo": "203", "nome": "Compras", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Compras"},
    {"codigo": "204", "nome": "Produção (Atelier & Facção)", "tipo_unidade": "ATELIER", "bloco": "PRODUTO_OPERACAO", "responsavel": "Produção"},
    {"codigo": "205", "nome": "Suprimentos / Almoxarifado", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Suprimentos"},
    {"codigo": "206", "nome": "Logística & Expedição", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Logística"},
    # Bloco 300 — Estrutura Corporativa & Crescimento
    {"codigo": "301", "nome": "Marketing & Branding", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Marketing"},
    {"codigo": "302", "nome": "Comercial / Gestão de Rede", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Comercial"},
    {"codigo": "303", "nome": "Adm / Financeiro", "tipo_unidade": "ADMINISTRATIVO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Financeiro"},
    {"codigo": "304", "nome": "DP / Gente & Gestão", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "DP / RH"},
    {"codigo": "305", "nome": "TI & Sistemas", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "TI"},
    {"codigo": "306", "nome": "Diretoria (Sócia)", "tipo_unidade": "DIRETORIA", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Diretoria"},
    {"codigo": "307", "nome": "Corporativo / Sede (Rateio Geral)", "tipo_unidade": "MATRIZ", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Corporativo"},
]

# Estrutura genérica multi-tenant (usada para novos clientes SaaS que não sejam LALUA/BOAH/SOLAR)
CENTROS_CUSTO_GENERICOS_VAREJO: list[dict[str, str]] = [
    {"codigo": "101", "nome": "Loja 01 - Matriz", "tipo_unidade": "LOJA_SHOPPING", "bloco": "LOJAS_CANAIS", "responsavel": "Gerência Loja 01"},
    {"codigo": "102", "nome": "Loja 02 - Filial", "tipo_unidade": "LOJA_SHOPPING", "bloco": "LOJAS_CANAIS", "responsavel": "Gerência Loja 02"},
    {"codigo": "106", "nome": "E-commerce & Canais Digitais", "tipo_unidade": "ECOMMERCE", "bloco": "LOJAS_CANAIS", "responsavel": "E-commerce"},
    {"codigo": "201", "nome": "Produto & Compras", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Compras"},
    {"codigo": "204", "nome": "Produção & Operações", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Operações"},
    {"codigo": "206", "nome": "Logística & Expedição", "tipo_unidade": "DEPARTAMENTO", "bloco": "PRODUTO_OPERACAO", "responsavel": "Logística"},
    {"codigo": "301", "nome": "Marketing & Aquisição", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Marketing"},
    {"codigo": "302", "nome": "Comercial & Vendas", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Comercial"},
    {"codigo": "303", "nome": "Administrativo & Financeiro", "tipo_unidade": "ADMINISTRATIVO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Financeiro"},
    {"codigo": "304", "nome": "DP / Gente & Gestão", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "DP / RH"},
    {"codigo": "305", "nome": "TI & Sistemas", "tipo_unidade": "DEPARTAMENTO", "bloco": "CORPORATIVO_GESTAO", "responsavel": "TI"},
    {"codigo": "307", "nome": "Corporativo / Sede (Rateio Geral)", "tipo_unidade": "MATRIZ", "bloco": "CORPORATIVO_GESTAO", "responsavel": "Diretoria"},
]


def obter_centros_custo_padrao(nome_tenant: str = "") -> list[dict[str, str]]:
    """Retorna estrutura específica para LALUA/BOAH/SOLAR e estrutura genérica SaaS para novos clientes."""
    up = (nome_tenant or "").upper()
    if any(k in up for k in ("LALUA", "BOAH", "SOLAR")):
        return CENTROS_CUSTO_OFICIAIS
    return CENTROS_CUSTO_GENERICOS_VAREJO

BLOCOS_CCUSTO_ROTULOS = {
    "LOJAS_CANAIS": "Bloco 100 — Centros de Lucro (Lojas & Canais)",
    "PRODUTO_OPERACAO": "Bloco 200 — Cadeia de Produto & Operação",
    "CORPORATIVO_GESTAO": "Bloco 300 — Estrutura Corporativa & Gestão",
    "OUTROS": "Sem Classificação / Outros",
}

_CATS_CACHE: Optional[dict[str, dict[str, str]]] = None


def _d(val: Any) -> Decimal:
    if val is None or val == "":
        return Decimal("0.00")
    if isinstance(val, Decimal):
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if isinstance(val, (int, float)):
        return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    txt = str(val).strip().replace("R$", "").strip()
    if "," in txt and "." in txt:
        if txt.rfind(",") > txt.rfind("."):
            txt = txt.replace(".", "").replace(",", ".")
        else:
            txt = txt.replace(",", "")
    elif "," in txt:
        txt = txt.replace(".", "").replace(",", ".")
    txt = re.sub(r"[^0-9.\-]", "", txt)
    if not txt or txt in ("-", ".", "-."):
        return Decimal("0.00")
    try:
        return Decimal(txt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return Decimal("0.00")


def _norm_upper(txt: str) -> str:
    nfkd = unicodedata.normalize("NFKD", txt or "")
    sem = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sem).upper().strip()


def _carregar_mapa_categorias() -> dict[str, dict[str, str]]:
    global _CATS_CACHE
    if _CATS_CACHE is not None:
        return _CATS_CACHE
    caminho = Path(__file__).resolve().parent / "grupos_categorias.json"
    mapa: dict[str, dict[str, str]] = {}
    if caminho.exists():
        try:
            itens = json.loads(caminho.read_text(encoding="utf-8"))
            for item in itens:
                cod = str(item.get("codigo") or "").strip()
                rot = str(item.get("rotulo") or "").strip()
                nome = str(item.get("nome") or "").strip()
                meta = {
                    "codigo": cod,
                    "rotulo": rot or f"{cod} - {nome}",
                    "grupo": str(item.get("grupo") or "Outros").strip(),
                    "macro": str(item.get("macro") or "1 - FIXOS").strip(),
                }
                if cod:
                    mapa[cod] = meta
                if rot:
                    mapa[_norm_upper(rot)] = meta
                if nome:
                    mapa[_norm_upper(nome)] = meta
        except Exception:
            pass
    _CATS_CACHE = mapa
    return mapa


def classificar_conta_dre(
    codigo: Optional[str] = None,
    nome_conta: Optional[str] = None,
    dre_grupo_db: Optional[str] = None,
    rubrica_fallback: Optional[str] = None,
) -> dict[str, str]:
    """
    Resolve qualquer combinação de PlanoConta / TituloRateio / tipo_documento para:
      - secao: DEDUCOES_IMPOSTOS | CMV_PRODUCAO | VARIAVEIS_VENDAS | FIXAS_OPERACIONAIS |
               FINANCEIRAS | INVESTIMENTOS | RETIRADA_SOCIOS | MUTUOS
      - grupo: rótulo do grupo (ex.: "214 - Despesa Fixa - Pessoal")
      - conta: rótulo da conta analítica (ex.: "21401 - Salários")
    """
    mapa = _carregar_mapa_categorias()

    cod_limpo = re.sub(r"\D", "", str(codigo or ""))
    nome_str = str(nome_conta or rubrica_fallback or "").strip()
    if not cod_limpo:
        m_cod = re.match(r"^(\d{4,5})\b", nome_str)
        if m_cod:
            cod_limpo = m_cod.group(1)

    meta = None
    if cod_limpo and cod_limpo in mapa:
        meta = mapa[cod_limpo]
    elif nome_str and _norm_upper(nome_str) in mapa:
        meta = mapa[_norm_upper(nome_str)]

    if meta:
        grupo = meta["grupo"]
        conta = meta["rotulo"]
        prefix3 = (meta["codigo"] or "")[:3]
        macro = _norm_upper(meta["macro"])
    else:
        prefix3 = cod_limpo[:3] if len(cod_limpo) >= 3 else ""
        grupo = (dre_grupo_db or "").strip() or "Outros / Não Classificado"
        conta = nome_str or (f"{cod_limpo} - Despesa" if cod_limpo else "Não Classificado")
        macro = _norm_upper(dre_grupo_db or "")

    # Mapeamento determinístico de seção DRE: 1º prefixo oficial (3 dígitos), 2º palavras-chave (fallback)
    up_all = _norm_upper(f"{grupo} {conta} {macro}")
    if prefix3 == "223":
        secao = "DEDUCOES_IMPOSTOS"
    elif prefix3 in ("121", "111", "112"):
        secao = "CMV_PRODUCAO"
    elif prefix3 in ("222", "221"):
        secao = "VARIAVEIS_VENDAS"
    elif prefix3 in ("216", "226"):
        secao = "FINANCEIRAS"
    elif prefix3 == "224":
        secao = "INVESTIMENTOS"
    elif prefix3 == "225":
        secao = "RETIRADA_SOCIOS"
    elif prefix3 == "227":
        secao = "MUTUOS"
    elif prefix3 in ("211", "212", "213", "214", "215", "217", "218", "219", "122"):
        secao = "FIXAS_OPERACIONAIS"
        if not meta and prefix3 == "122":
            grupo = "214 - Despesa Fixa - Pessoal"
    elif "IMPOSTO" in up_all or "GNRE" in up_all or "DIFAL" in up_all or "ICMS" in up_all or "SIMPLES" in up_all or re.search(r"\bDAS\b", up_all):
        secao = "DEDUCOES_IMPOSTOS"
        if not meta:
            grupo = "223 - Despesa Variável - Impostos"
    elif any(k in up_all for k in ("PRODUCAO", "FACCAO", "TECIDO", "AVIAMENTO", "ESTILO", "ATELIER", "CMV")):
        secao = "CMV_PRODUCAO"
        if not meta:
            grupo = "121 - Custo Variável - Produção"
    elif any(k in up_all for k in ("COM VENDAS", "COMISSAO", "VNDA", "MARKETPLACE", "ADQUIRENTE", "GETNET", "PAGARME", "CARTAO")):
        secao = "VARIAVEIS_VENDAS"
        if not meta:
            grupo = "222 - Despesa Variável - Com Vendas"
    elif any(k in up_all for k in ("FINANCEIR", "JUROS", "TARIFA BANC", "IOF", "ANTECIPACAO")):
        secao = "FINANCEIRAS"
        if not meta:
            grupo = "216 - Despesa Fixa - Financeiras"
    elif "INVESTIMENTO" in up_all or "CAPEX" in up_all or "REFORMA" in up_all or "MAQUINA" in up_all:
        secao = "INVESTIMENTOS"
        if not meta:
            grupo = "224 - Despesa Variável - Investimentos"
    elif "RETIRADA" in up_all or "SOCIO" in up_all or "DIVIDENDO" in up_all:
        secao = "RETIRADA_SOCIOS"
        if not meta:
            grupo = "225 - Despesa Variável - Retirada de Sócios"
    elif "MUTUO" in up_all or "EMPRESTIMO" in up_all:
        secao = "MUTUOS"
        if not meta:
            grupo = "227 - Despesa Variável - Contrato de Mutuo"
    else:
        secao = "FIXAS_OPERACIONAIS"
        if not meta and grupo in ("Outros / Não Classificado", "OUTROS", ""):
            grupo = "211 - Despesa Fixa - Administrativas (Outros)"

    return {"secao": secao, "grupo": grupo, "conta": conta}


SECOES_ORDEM = [
    ("DEDUCOES_IMPOSTOS", "(-) Deduções e Impostos sobre Vendas"),
    ("CMV_PRODUCAO", "(-) Custos Variáveis de Produção / CMV"),
    ("VARIAVEIS_VENDAS", "(-) Despesas Variáveis com Vendas"),
    ("FIXAS_OPERACIONAIS", "(-) Despesas Fixas Operacionais"),
    ("FINANCEIRAS", "(-) Despesas Financeiras"),
    ("INVESTIMENTOS", "(-) Investimentos / CAPEX"),
    ("RETIRADA_SOCIOS", "(-) Retirada de Sócios / Distribuição"),
    ("MUTUOS", "(-) Contratos de Mútuo"),
]


def _pct(parte: Decimal, base: Decimal) -> Optional[float]:
    if base == 0:
        return None
    return round(float((parte / base) * Decimal("100")), 2)


def _ah_pct(atual: Decimal, anterior: Decimal) -> Optional[float]:
    if anterior == 0:
        return None
    return round(float(((atual - anterior) / abs(anterior)) * Decimal("100")), 2)


def montar_dre_gerencial(
    *,
    ano: int,
    mes: Optional[int],
    regime: str,
    lancamentos_saida: list[dict[str, Any]],
    lancamentos_receita_titulos: list[dict[str, Any]],
    receitas_mensais: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Calcula o DRE Gerencial completo (12 meses + YTD + mês selecionado com AV%, AH% e Drill-Down).
    Cada item em `lancamentos_saida` deve ter:
      mes (1..12), valor (Decimal), secao, grupo, conta, titulo_id, numero_documento,
      favorecido, dt_ref, status, descricao, centro_custo
    """
    regime_norm = (regime or "COMPETENCIA").upper()
    if regime_norm not in ("COMPETENCIA", "CAIXA", "VENCIMENTO"):
        regime_norm = "COMPETENCIA"

    # Estruturas por mês (1..12)
    rec_bruta_m = {m: Decimal("0.00") for m in range(1, 13)}
    rec_deduc_m = {m: Decimal("0.00") for m in range(1, 13)}
    rec_taxas_m = {m: Decimal("0.00") for m in range(1, 13)}
    rec_canais_det: dict[str, dict[int, Decimal]] = {}

    for rm in receitas_mensais:
        m = int(rm["mes"])
        if not (1 <= m <= 12):
            continue
        vb = _d(rm.get("receita_bruta"))
        vd = _d(rm.get("deducoes_devolucoes"))
        vt = _d(rm.get("taxas_adquirente"))
        canal = str(rm.get("canal_loja") or "Geral").strip()
        rec_bruta_m[m] += vb
        rec_deduc_m[m] += vd
        rec_taxas_m[m] += vt
        rec_canais_det.setdefault(canal, {k: Decimal("0.00") for k in range(1, 13)})
        rec_canais_det[canal][m] += vb

    for rt in lancamentos_receita_titulos:
        m = int(rt["mes"])
        if not (1 <= m <= 12):
            continue
        vb = _d(rt.get("valor"))
        canal = str(rt.get("canal_loja") or "Títulos a Receber").strip()
        rec_bruta_m[m] += vb
        rec_canais_det.setdefault(canal, {k: Decimal("0.00") for k in range(1, 13)})
        rec_canais_det[canal][m] += vb

    # Secoes -> Grupo -> Conta -> {meses: {1..12: Decimal}, itens: [...]}
    tree: dict[str, dict[str, dict[str, dict[str, Any]]]] = {k: {} for k, _ in SECOES_ORDEM}
    sec_tot_m: dict[str, dict[int, Decimal]] = {k: {m: Decimal("0.00") for m in range(1, 13)} for k, _ in SECOES_ORDEM}

    # Injeta deduções/devoluções de receita em DEDUCOES_IMPOSTOS e taxas de adquirentes em VARIAVEIS_VENDAS
    for m in range(1, 13):
        if rec_deduc_m[m] > 0:
            g = "Deduções / Devoluções de Vendas"
            c = "Devoluções e Cancelamentos (Receitas)"
            tree["DEDUCOES_IMPOSTOS"].setdefault(g, {}).setdefault(
                c, {"meses": {k: Decimal("0.00") for k in range(1, 13)}, "itens": []}
            )
            tree["DEDUCOES_IMPOSTOS"][g][c]["meses"][m] += rec_deduc_m[m]
            sec_tot_m["DEDUCOES_IMPOSTOS"][m] += rec_deduc_m[m]
        if rec_taxas_m[m] > 0:
            g = "222 - Despesa Variável - Com Vendas"
            c = "Taxas de Cartão / Adquirentes (Getnet / Pagar.me)"
            tree["VARIAVEIS_VENDAS"].setdefault(g, {}).setdefault(
                c, {"meses": {k: Decimal("0.00") for k in range(1, 13)}, "itens": []}
            )
            tree["VARIAVEIS_VENDAS"][g][c]["meses"][m] += rec_taxas_m[m]
            sec_tot_m["VARIAVEIS_VENDAS"][m] += rec_taxas_m[m]

    for item in lancamentos_saida:
        m = int(item["mes"])
        if not (1 <= m <= 12):
            continue
        val = _d(item.get("valor"))
        if val == 0:
            continue
        sec = item["secao"]
        grp = item["grupo"]
        cnt = item["conta"]
        if sec not in tree:
            sec = "FIXAS_OPERACIONAIS"
        node = tree[sec].setdefault(grp, {}).setdefault(
            cnt, {"meses": {k: Decimal("0.00") for k in range(1, 13)}, "itens": []}
        )
        node["meses"][m] += val
        sec_tot_m[sec][m] += val
        # Guarda drill-down para o mês selecionado (ou todo o ano se visão anual)
        if (mes is None or m == mes) and len(node["itens"]) < 150:
            node["itens"].append({
                "titulo_id": item.get("titulo_id"),
                "numero_documento": item.get("numero_documento") or "",
                "favorecido": item.get("favorecido") or "",
                "dt_ref": item.get("dt_ref") or "",
                "status": item.get("status") or "",
                "valor": float(val),
                "descricao": item.get("descricao") or "",
                "centro_custo": item.get("centro_custo") or "",
                "mes": m,
            })

    # Calcula linhas de subtotal em cascata para cada mês (1..12)
    def _calc_cascata_mes(m: int) -> dict[str, Decimal]:
        rb = rec_bruta_m[m]
        ded = sec_tot_m["DEDUCOES_IMPOSTOS"][m]
        rl = rb - ded
        cmv = sec_tot_m["CMV_PRODUCAO"][m]
        vv = sec_tot_m["VARIAVEIS_VENDAS"][m]
        mc = rl - cmv - vv
        fix = sec_tot_m["FIXAS_OPERACIONAIS"][m]
        ebitda = mc - fix
        fin = sec_tot_m["FINANCEIRAS"][m]
        llo = ebitda - fin
        inv = sec_tot_m["INVESTIMENTOS"][m]
        ret = sec_tot_m["RETIRADA_SOCIOS"][m]
        mut = sec_tot_m["MUTUOS"][m]
        fcl = llo - inv - ret - mut
        tot_saidas_op = ded + cmv + vv + fix + fin
        tot_saidas_geral = tot_saidas_op + inv + ret + mut
        return {
            "receita_bruta": rb,
            "deducoes_impostos": ded,
            "receita_liquida": rl,
            "cmv_producao": cmv,
            "variaveis_vendas": vv,
            "margem_contribuicao": mc,
            "fixas_operacionais": fix,
            "ebitda": ebitda,
            "financeiras": fin,
            "lucro_liquido_operacional": llo,
            "investimentos": inv,
            "retirada_socios": ret,
            "mutuos": mut,
            "geracao_caixa_livre": fcl,
            "total_saidas_operacionais": tot_saidas_op,
            "total_saidas_geral": tot_saidas_geral,
        }

    cascata_por_mes = {m: _calc_cascata_mes(m) for m in range(1, 13)}

    def _sum_ytd(chave: str) -> Decimal:
        return sum((cascata_por_mes[m][chave] for m in range(1, 13)), Decimal("0.00"))

    cascata_ytd = {k: _sum_ytd(k) for k in cascata_por_mes[1].keys()}

    # Referência de exibição (mês selecionado ou YTD)
    ref_atual = cascata_por_mes[mes] if (mes and 1 <= mes <= 12) else cascata_ytd
    ref_ant = cascata_por_mes[mes - 1] if (mes and mes > 1) else None
    base_av = ref_atual["receita_bruta"] if ref_atual["receita_bruta"] > 0 else ref_atual["total_saidas_geral"]
    base_av_tipo = "RECEITA_BRUTA" if ref_atual["receita_bruta"] > 0 else "TOTAL_SAIDAS"

    def _serie_meses_float(mapa_m: dict[int, Decimal]) -> list[float]:
        return [float(mapa_m[m]) for m in range(1, 13)]

    def _build_secao_detalhe(sec_key: str) -> list[dict[str, Any]]:
        grupos_out: list[dict[str, Any]] = []
        for grp_nome, contas_map in tree[sec_key].items():
            grp_m = {m: Decimal("0.00") for m in range(1, 13)}
            contas_out: list[dict[str, Any]] = []
            for cnt_nome, cdata in contas_map.items():
                for m in range(1, 13):
                    grp_m[m] += cdata["meses"][m]
                v_at = cdata["meses"][mes] if (mes and 1 <= mes <= 12) else sum(cdata["meses"].values(), Decimal("0.00"))
                v_an = cdata["meses"][mes - 1] if (mes and mes > 1) else Decimal("0.00")
                if v_at == 0 and sum(cdata["meses"].values(), Decimal("0.00")) == 0:
                    continue
                contas_out.append({
                    "conta": cnt_nome,
                    "valor": float(v_at),
                    "ytd": float(sum(cdata["meses"].values(), Decimal("0.00"))),
                    "av_pct": _pct(v_at, base_av),
                    "ah_pct": _ah_pct(v_at, v_an) if ref_ant else None,
                    "meses": _serie_meses_float(cdata["meses"]),
                    "qtd_itens": len(cdata["itens"]),
                    "itens": cdata["itens"],
                })
            contas_out.sort(key=lambda x: abs(x["valor"]), reverse=True)
            v_grp = grp_m[mes] if (mes and 1 <= mes <= 12) else sum(grp_m.values(), Decimal("0.00"))
            v_grp_ant = grp_m[mes - 1] if (mes and mes > 1) else Decimal("0.00")
            if v_grp == 0 and sum(grp_m.values(), Decimal("0.00")) == 0:
                continue
            grupos_out.append({
                "grupo": grp_nome,
                "valor": float(v_grp),
                "ytd": float(sum(grp_m.values(), Decimal("0.00"))),
                "av_pct": _pct(v_grp, base_av),
                "ah_pct": _ah_pct(v_grp, v_grp_ant) if ref_ant else None,
                "meses": _serie_meses_float(grp_m),
                "contas": contas_out,
            })
        grupos_out.sort(key=lambda x: abs(x["valor"]), reverse=True)
        return grupos_out

    def _linha_cascata(
        codigo: str,
        titulo: str,
        tipo: str,  # RECEITA | DESPESA | SUBTOTAL | RESULTADO | PATRIMONIAL
        chave_calc: str,
        secao_key: Optional[str] = None,
    ) -> dict[str, Any]:
        v_at = ref_atual[chave_calc]
        v_an = ref_ant[chave_calc] if ref_ant else Decimal("0.00")
        return {
            "codigo": codigo,
            "titulo": titulo,
            "tipo": tipo,
            "valor": float(v_at),
            "ytd": float(cascata_ytd[chave_calc]),
            "av_pct": _pct(v_at, base_av),
            "ah_pct": _ah_pct(v_at, v_an) if ref_ant else None,
            "meses": [float(cascata_por_mes[m][chave_calc]) for m in range(1, 13)],
            "grupos": _build_secao_detalhe(secao_key) if secao_key else [],
        }

    # Canais de receita como "grupos" da linha Receita Bruta
    canais_receita_out = []
    for canal_nome, c_m in sorted(rec_canais_det.items()):
        v_at = c_m[mes] if (mes and 1 <= mes <= 12) else sum(c_m.values(), Decimal("0.00"))
        v_an = c_m[mes - 1] if (mes and mes > 1) else Decimal("0.00")
        canais_receita_out.append({
            "grupo": canal_nome,
            "valor": float(v_at),
            "ytd": float(sum(c_m.values(), Decimal("0.00"))),
            "av_pct": _pct(v_at, base_av),
            "ah_pct": _ah_pct(v_at, v_an) if ref_ant else None,
            "meses": _serie_meses_float(c_m),
            "contas": [],
        })
    canais_receita_out.sort(key=lambda x: abs(x["valor"]), reverse=True)

    linha_rec = _linha_cascata("1", "(+) Receita Bruta de Vendas", "RECEITA", "receita_bruta")
    linha_rec["grupos"] = canais_receita_out

    linhas = [
        linha_rec,
        _linha_cascata("2", "(-) Deduções e Impostos sobre Vendas", "DESPESA", "deducoes_impostos", "DEDUCOES_IMPOSTOS"),
        _linha_cascata("3", "(=) Receita Líquida", "SUBTOTAL", "receita_liquida"),
        _linha_cascata("4", "(-) Custos Variáveis de Produção / CMV", "DESPESA", "cmv_producao", "CMV_PRODUCAO"),
        _linha_cascata("5", "(-) Despesas Variáveis com Vendas", "DESPESA", "variaveis_vendas", "VARIAVEIS_VENDAS"),
        _linha_cascata("6", "(=) Margem de Contribuição", "SUBTOTAL", "margem_contribuicao"),
        _linha_cascata("7", "(-) Despesas Fixas Operacionais", "DESPESA", "fixas_operacionais", "FIXAS_OPERACIONAIS"),
        _linha_cascata("8", "(=) EBITDA / Resultado Operacional", "RESULTADO", "ebitda"),
        _linha_cascata("9", "(-) Resultado Financeiro (Tarifas / Juros)", "DESPESA", "financeiras", "FINANCEIRAS"),
        _linha_cascata("10", "(=) Lucro Líquido Operacional", "RESULTADO", "lucro_liquido_operacional"),
        _linha_cascata("11", "(-) Investimentos / CAPEX", "PATRIMONIAL", "investimentos", "INVESTIMENTOS"),
        _linha_cascata("12", "(-) Retirada de Sócios", "PATRIMONIAL", "retirada_socios", "RETIRADA_SOCIOS"),
        _linha_cascata("13", "(-) Contratos de Mútuo", "PATRIMONIAL", "mutuos", "MUTUOS"),
        _linha_cascata("14", "(=) Geração de Caixa Livre", "RESULTADO", "geracao_caixa_livre"),
    ]

    kpis = {
        "receita_bruta": float(ref_atual["receita_bruta"]),
        "receita_liquida": float(ref_atual["receita_liquida"]),
        "margem_contribuicao": float(ref_atual["margem_contribuicao"]),
        "margem_contribuicao_pct": _pct(ref_atual["margem_contribuicao"], ref_atual["receita_bruta"]),
        "ebitda": float(ref_atual["ebitda"]),
        "ebitda_pct": _pct(ref_atual["ebitda"], ref_atual["receita_bruta"]),
        "lucro_liquido_operacional": float(ref_atual["lucro_liquido_operacional"]),
        "lucro_liquido_pct": _pct(ref_atual["lucro_liquido_operacional"], ref_atual["receita_bruta"]),
        "geracao_caixa_livre": float(ref_atual["geracao_caixa_livre"]),
        "total_saidas_operacionais": float(ref_atual["total_saidas_operacionais"]),
        "total_saidas_geral": float(ref_atual["total_saidas_geral"]),
        "base_av_tipo": base_av_tipo,
    }

    return {
        "ano": ano,
        "mes": mes,
        "competencia_label": f"{MESES_PT[mes - 1]}/{ano}" if (mes and 1 <= mes <= 12) else f"Anual {ano} (Jan–Dez)",
        "regime": regime_norm,
        "meses_labels": MESES_PT,
        "kpis": kpis,
        "linhas": linhas,
    }


def montar_visao_centros_custo(
    *,
    mes: Optional[int],
    centros_cadastrados: list[dict[str, Any]],
    lancamentos_saida: list[dict[str, Any]],
    receitas_mensais: list[dict[str, Any]],
    receita_bruta_total: Decimal,
) -> dict[str, Any]:
    """
    Gera o painel estratégico por Centro de Custo (Blocos 100/200/300):
      - Realizado (Mês / YTD), Orçamento Mensal (Budget), Consumo % e Semáforo
      - % sobre a Receita Bruta Total da empresa (peso de cada departamento)
      - Receita própria e Resultado da Loja para o Bloco 100
      - Alerta de lançamentos sem Centro de Custo
    """
    por_cc_m: dict[str, Decimal] = {}
    por_cc_ytd: dict[str, Decimal] = {}
    por_cc_qtd: dict[str, int] = {}
    total_saidas_ref = Decimal("0.00")

    for it in lancamentos_saida:
        cc_id = it.get("centro_custo_id") or "SEM_CC"
        val = _d(it.get("valor"))
        m = int(it.get("mes") or 0)
        por_cc_ytd[cc_id] = por_cc_ytd.get(cc_id, Decimal("0.00")) + val
        if mes is None or m == mes:
            por_cc_m[cc_id] = por_cc_m.get(cc_id, Decimal("0.00")) + val
            por_cc_qtd[cc_id] = por_cc_qtd.get(cc_id, 0) + 1
            total_saidas_ref += val

    # Mapeia receita por loja/canal normalizado para cruzar com Bloco 100
    rec_por_canal: dict[str, Decimal] = {}
    for rm in receitas_mensais:
        m = int(rm.get("mes") or 0)
        if mes is not None and m != mes:
            continue
        canal_norm = _normalizar_nome_loja_receita(str(rm.get("canal_loja") or "")) or _norm_upper(str(rm.get("canal_loja") or ""))
        rec_por_canal[canal_norm] = rec_por_canal.get(canal_norm, Decimal("0.00")) + _d(rm.get("receita_bruta"))

    linhas_out: list[dict[str, Any]] = []
    vistos: set[str] = set()
    fator_meses = Decimal("1") if mes else Decimal("12")

    for cc in centros_cadastrados:
        cid = cc["id"]
        vistos.add(cid)
        real_val = por_cc_m.get(cid, Decimal("0.00"))
        ytd_val = por_cc_ytd.get(cid, Decimal("0.00"))
        qtd = por_cc_qtd.get(cid, 0)
        orc_mensal = _d(cc.get("orcamento_mensal"))
        orc_periodo = (orc_mensal * fator_meses).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        consumo_pct: Optional[float] = None
        semaforo = "SEM_META"
        if orc_periodo > 0:
            consumo_pct = _pct(real_val, orc_periodo)
            if real_val > orc_periodo:
                semaforo = "ESTOURADO"
            elif consumo_pct is not None and consumo_pct >= 80.0:
                semaforo = "ALERTA_80"
            else:
                semaforo = "OK"

        # Tenta vincular receita própria se for Bloco 100
        rec_loja = Decimal("0.00")
        if cc.get("bloco") == "LOJAS_CANAIS":
            chave_loja = _normalizar_nome_loja_receita(cc.get("nome", "")) or ""
            if chave_loja and chave_loja in rec_por_canal:
                rec_loja = rec_por_canal[chave_loja]

        linhas_out.append({
            "id": cid,
            "codigo": cc.get("codigo", ""),
            "nome": cc.get("nome", ""),
            "bloco": cc.get("bloco") or "LOJAS_CANAIS",
            "bloco_label": BLOCOS_CCUSTO_ROTULOS.get(cc.get("bloco") or "LOJAS_CANAIS", "Outros"),
            "responsavel": cc.get("responsavel") or "",
            "orcamento_mensal": float(orc_mensal),
            "orcamento_periodo": float(orc_periodo),
            "realizado": float(real_val),
            "ytd": float(ytd_val),
            "desvio": float((orc_periodo - real_val).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if orc_periodo > 0 else None,
            "consumo_pct": consumo_pct,
            "semaforo": semaforo,
            "pct_receita": _pct(real_val, receita_bruta_total),
            "pct_despesas": _pct(real_val, total_saidas_ref),
            "qtd_lancamentos": qtd,
            "receita_propria": float(rec_loja) if rec_loja > 0 else None,
            "resultado_unidade": float((rec_loja - real_val).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if rec_loja > 0 else None,
        })

    # Lançamentos sem Centro de Custo (alerta de governança!)
    sem_cc_val = por_cc_m.get("SEM_CC", Decimal("0.00"))
    sem_cc_qtd = por_cc_qtd.get("SEM_CC", 0)
    if sem_cc_val > 0 or sem_cc_qtd > 0:
        linhas_out.append({
            "id": None,
            "codigo": "---",
            "nome": "Sem Centro de Custo (Pendente Classificação)",
            "bloco": "OUTROS",
            "bloco_label": BLOCOS_CCUSTO_ROTULOS["OUTROS"],
            "responsavel": "Financeiro",
            "orcamento_mensal": 0.0,
            "orcamento_periodo": 0.0,
            "realizado": float(sem_cc_val),
            "ytd": float(por_cc_ytd.get("SEM_CC", Decimal("0.00"))),
            "desvio": None,
            "consumo_pct": None,
            "semaforo": "SEM_CLASSIFICACAO",
            "pct_receita": _pct(sem_cc_val, receita_bruta_total),
            "pct_despesas": _pct(sem_cc_val, total_saidas_ref),
            "qtd_lancamentos": sem_cc_qtd,
            "receita_propria": None,
            "resultado_unidade": None,
        })

    # Resumo por bloco
    blocos_resumo: dict[str, dict[str, Any]] = {}
    for ln in linhas_out:
        b = ln["bloco"]
        acc = blocos_resumo.setdefault(
            b,
            {
                "bloco": b,
                "label": ln["bloco_label"],
                "realizado": Decimal("0.00"),
                "orcamento": Decimal("0.00"),
                "qtd_centros": 0,
            },
        )
        acc["realizado"] += _d(ln["realizado"])
        acc["orcamento"] += _d(ln["orcamento_periodo"])
        acc["qtd_centros"] += 1

    blocos_out = [
        {
            "bloco": k,
            "label": v["label"],
            "realizado": float(v["realizado"]),
            "orcamento": float(v["orcamento"]),
            "pct_receita": _pct(v["realizado"], receita_bruta_total),
            "qtd_centros": v["qtd_centros"],
        }
        for k, v in blocos_resumo.items()
    ]

    return {
        "linhas": linhas_out,
        "blocos": blocos_out,
        "total_realizado": float(total_saidas_ref),
        "sem_classificacao_valor": float(sem_cc_val),
        "sem_classificacao_qtd": sem_cc_qtd,
    }


def _normalizar_nome_loja_receita(texto: str) -> Optional[str]:
    up = _norm_upper(texto)
    if "BARRA" in up:
        return "Boah - Barra"
    if "SHOPPING DA BAHIA" in up or re.search(r"\bSDB\b", up):
        return "Boah - SDB"
    if "VILAS" in up or "LAURO" in up:
        return "Boah - Vilas"
    if "HORTO" in up:
        return "Boah - Horto"
    if "PASEO" in up or "ITAIGARA" in up:
        return "Boah - Paseo"
    if "SOLAR" in up:
        return "Solar - Geral"
    if any(k in up for k in ("ECOMMERCE", "E-COMMERCE", "VNDA", "LOJA VIRTUAL", "SITE", "ONLINE")):
        return "E-commerce / Olist Vnda"
    if "DIRECT" in up:
        return "Direct / Social Selling"
    if any(k in up for k in ("MATRIZ", "PITUBA", "ATELIE")):
        return "Boah - Matriz"
    if "GETNET" in up:
        return "Adquirente - Getnet"
    if "PAGAR.ME" in up or "PAGARME" in up:
        return "Adquirente - Pagar.me"
    return None


def _extrair_linx_html_vendas_por_lojas(texto_html: str, filename: str, competencia_padrao: str) -> list[dict[str, Any]]:
    """
    Parser calibrado para o relatório 'Vendas por Lojas' exportado pelo Linx Microvix
    (arquivo .xls em formato HTML com colunas: Empresa, Qtd Vendida, Venda Bruta, Desconto Total, Desconto %, Venda Líquida...).
    """
    comp = competencia_padrao
    m_per = re.search(r"Per[íi]odo:[^0-9]{0,20}(\d{2})/(\d{2})/(\d{4})", texto_html, flags=re.IGNORECASE)
    if m_per:
        comp = f"{m_per.group(3)}-{m_per.group(2)}"

    linhas_out: list[dict[str, Any]] = []
    for tr in re.findall(r"<tr\b[^>]*>([\s\S]*?)</tr>", texto_html, flags=re.IGNORECASE):
        tds_raw = re.findall(r"<t[dh]\b[^>]*>([\s\S]*?)</t[dh]>", tr, flags=re.IGNORECASE)
        if len(tds_raw) < 6:
            continue
        cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip() for c in tds_raw]
        nome_emp = cells[0]
        up_emp = _norm_upper(nome_emp)
        if not nome_emp or up_emp in ("EMPRESA", "TOTAL") or "REGISTRO(S)" in up_emp:
            continue

        # Valida se coluna 2 (Venda Bruta) é número monetário
        if not re.search(r"\d,\d", cells[2]):
            continue

        venda_bruta = _d(cells[2])
        desconto_total = abs(_d(cells[3]))
        venda_liquida = _d(cells[5])
        if venda_bruta <= 0 and venda_liquida <= 0:
            continue

        canal_norm = _normalizar_nome_loja_receita(nome_emp) or nome_emp
        # Se vier "1 - BOAH ATELIER", deixa claro que é Matriz/Atelier
        if "ATELIER" in up_emp:
            canal_norm = "Boah - Atelier / Matriz"

        linhas_out.append({
            "competencia": comp,
            "canal_loja": canal_norm,
            "origem": "LINX_XLS",
            "receita_bruta": float(venda_bruta),
            "deducoes_devolucoes": float(desconto_total),
            "taxas_adquirente": 0.0,
            "observacao": f"Linx Vendas por Lojas ({nome_emp} • Qtd {cells[1]} • Líq R$ {float(venda_liquida):,.2f})",
        })
    return linhas_out


def extrair_receitas_arquivo(
    file_bytes: bytes,
    filename: str,
    competencia_padrao: str,
) -> dict[str, Any]:
    """
    Lê XLS/HTML do Linx Microvix ('Vendas por Lojas'), PDF (Linx Microvix, Getnet, Pagar.me) ou CSV
    e sugere linhas de receita bruta por Loja/Canal para conferência e gravação no DRE.
    """
    nome_low = (filename or "").lower()
    linhas_detectadas: list[dict[str, Any]] = []
    origem = "LINX_PDF"

    # Detecção automática de XLS/HTML do Linx Microvix (mesmo com extensão .xls!)
    head_txt = file_bytes[:800].decode("utf-8", errors="ignore").lower()
    if "<html" in head_txt or "<table" in head_txt or nome_low.endswith((".html", ".htm")):
        texto_html = file_bytes.decode("utf-8", errors="replace")
        if "Ã" in texto_html and "Vendas por Lojas" not in texto_html:
            try:
                texto_html = file_bytes.decode("latin1")
            except Exception:
                pass
        linhas_linx = _extrair_linx_html_vendas_por_lojas(texto_html, filename, competencia_padrao)
        if linhas_linx:
            return {"origem": "LINX_XLS", "arquivo": filename, "receitas": linhas_linx}

    if nome_low.endswith(".csv"):
        origem = "ADQUIRENTE_CSV"
        texto = file_bytes.decode("utf-8", errors="replace")
        if texto.count(";") > texto.count(","):
            delim = ";"
        else:
            delim = ","
        reader = csv.DictReader(io.StringIO(texto), delimiter=delim)
        totais: dict[str, dict[str, Decimal]] = {}
        for row in reader:
            row_norm = {_norm_upper(k): (v or "").strip() for k, v in row.items() if k}
            canal = (
                row_norm.get("LOJA")
                or row_norm.get("FILIAL")
                or row_norm.get("CANAL")
                or row_norm.get("ESTABELECIMENTO")
                or ("Adquirente - Getnet" if "getnet" in nome_low else ("Adquirente - Pagar.me" if "pagar" in nome_low else "Vendas Importadas (CSV)"))
            )
            canal_pad = _normalizar_nome_loja_receita(canal) or canal
            bruto = _d(
                row_norm.get("VALOR BRUTO")
                or row_norm.get("RECEITA BRUTA")
                or row_norm.get("TOTAL")
                or row_norm.get("VALOR")
                or row_norm.get("VENDA LIQUIDA")
            )
            taxa = _d(row_norm.get("TAXA") or row_norm.get("MDR") or row_norm.get("DESCONTO TAXA") or row_norm.get("TARIFA"))
            devol = _d(row_norm.get("DEVOLUCAO") or row_norm.get("CANCELAMENTO") or row_norm.get("ESTORNO"))
            if bruto == 0 and taxa == 0 and devol == 0:
                continue
            acc = totais.setdefault(canal_pad, {"b": Decimal("0.00"), "d": Decimal("0.00"), "t": Decimal("0.00")})
            acc["b"] += bruto
            acc["d"] += abs(devol)
            acc["t"] += abs(taxa)
        for canal_k, vals in totais.items():
            linhas_detectadas.append({
                "competencia": competencia_padrao,
                "canal_loja": canal_k,
                "origem": origem,
                "receita_bruta": float(vals["b"]),
                "deducoes_devolucoes": float(vals["d"]),
                "taxas_adquirente": float(vals["t"]),
                "observacao": f"Importado de {filename}",
            })
        return {"origem": origem, "arquivo": filename, "receitas": linhas_detectadas}

    # PDF (Linx Microvix / Getnet / Pagar.me)
    reader = PdfReader(io.BytesIO(file_bytes))
    texto_full = "\n".join((p.extract_text() or "") for p in reader.pages)
    up_full = _norm_upper(texto_full)
    if "GETNET" in up_full:
        origem = "GETNET"
    elif "PAGAR.ME" in up_full or "PAGARME" in up_full or "STONE" in up_full:
        origem = "PAGARME"
    else:
        origem = "LINX_PDF"

    # Estratégia 1: procura linhas com nome de loja conhecida + valor monetário BR
    por_loja: dict[str, Decimal] = {}
    re_val = re.compile(r"([0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{2}|[0-9]+,[0-9]{2})")
    for ln in texto_full.splitlines():
        loja = _normalizar_nome_loja_receita(ln)
        if not loja or loja.startswith("Adquirente"):
            continue
        vals = [_d(m) for m in re_val.findall(ln)]
        vals_pos = [v for v in vals if v > 0]
        if vals_pos:
            # Em relatórios Linx por loja, o maior valor da linha (ou o último) costuma ser o faturamento total da loja
            por_loja[loja] = max(por_loja.get(loja, Decimal("0.00")), max(vals_pos))

    if por_loja:
        for loja_k, val in por_loja.items():
            linhas_detectadas.append({
                "competencia": competencia_padrao,
                "canal_loja": loja_k,
                "origem": origem,
                "receita_bruta": float(val),
                "deducoes_devolucoes": 0.0,
                "taxas_adquirente": 0.0,
                "observacao": f"Extraído de {filename}",
            })
    else:
        # Estratégia 2 (Adquirente / Total Geral consolidado): captura Total Bruto + Taxas/MDR
        m_bruto = re.search(
            r"(?:VALOR\s+BRUTO|TOTAL\s+BRUTO|TOTAL\s+VENDAS|TOTAL\s+GERAL|FATURAMENTO\s+BRUTO)[^\n0-9]{0,30}(?:R\$\s*)?([0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2})",
            up_full,
        )
        m_taxa = re.search(
            r"(?:TAXAS?|MDR|TARIFAS?|DESCONTO\s+ADQUIRENTE)[^\n0-9]{0,30}(?:R\$\s*)?-?([0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2})",
            up_full,
        )
        m_dev = re.search(
            r"(?:DEVOLUCOES|DEVOLUCAO|ESTORNOS?|CANCELAMENTOS?)[^\n0-9]{0,30}(?:R\$\s*)?-?([0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2})",
            up_full,
        )
        canal_default = (
            "Adquirente - Getnet" if origem == "GETNET" else ("Adquirente - Pagar.me" if origem == "PAGARME" else "Faturamento Geral (Linx PDF)")
        )
        if m_bruto:
            linhas_detectadas.append({
                "competencia": competencia_padrao,
                "canal_loja": canal_default,
                "origem": origem,
                "receita_bruta": float(_d(m_bruto.group(1))),
                "deducoes_devolucoes": float(_d(m_dev.group(1))) if m_dev else 0.0,
                "taxas_adquirente": float(_d(m_taxa.group(1))) if m_taxa else 0.0,
                "observacao": f"Extraído de {filename}",
            })

    return {
        "origem": origem,
        "arquivo": filename,
        "receitas": linhas_detectadas,
        "texto_preview": texto_full[:600],
    }


def gerar_excel_dre(dre_data: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"DRE {dre_data['ano']}"

    fill_head = PatternFill("solid", fgColor="0F172A")
    fill_sub = PatternFill("solid", fgColor="E2E8F0")
    fill_res = PatternFill("solid", fgColor="DBEAFE")
    fill_grp = PatternFill("solid", fgColor="F8FAFC")
    font_head = Font(bold=True, color="FFFFFF", size=10)
    font_bold = Font(bold=True, color="0F172A", size=10)
    font_reg = Font(color="1E293B", size=10)
    font_sub = Font(color="475569", size=9, italic=True)
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:P1")
    ws["A1"] = f"DRE Gerencial (Padrão CFO) — {dre_data['competencia_label']} | Regime: {dre_data['regime']}"
    ws["A1"].font = Font(bold=True, size=13, color="0F172A")

    headers = ["Estrutura DRE"] + dre_data["meses_labels"] + ["YTD (Ano)", "AV %", "AH %"]
    ws.append([])
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=3, column=col_idx)
        c.fill = fill_head
        c.font = font_head
        c.alignment = Alignment(horizontal="left" if col_idx == 1 else "right")
        c.border = border

    row_num = 4
    for ln in dre_data["linhas"]:
        vals = [ln["titulo"]] + ln["meses"] + [ln["ytd"], (ln["av_pct"] / 100.0) if ln["av_pct"] is not None else None, (ln["ah_pct"] / 100.0) if ln["ah_pct"] is not None else None]
        ws.append(vals)
        is_res = ln["tipo"] == "RESULTADO"
        is_sub = ln["tipo"] in ("SUBTOTAL", "RECEITA")
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=row_num, column=col_idx)
            c.border = border
            c.font = font_bold if (is_res or is_sub) else font_reg
            if is_res:
                c.fill = fill_res
            elif is_sub:
                c.fill = fill_sub
            if 2 <= col_idx <= 14:
                c.number_format = '#,##0.00'
            elif col_idx in (15, 16) and c.value is not None:
                c.number_format = '0.0%'
        row_num += 1

        for g in ln.get("grupos", []):
            gvals = [f"   ▸ {g['grupo']}"] + g["meses"] + [g["ytd"], (g["av_pct"] / 100.0) if g["av_pct"] is not None else None, (g["ah_pct"] / 100.0) if g["ah_pct"] is not None else None]
            ws.append(gvals)
            for col_idx in range(1, len(headers) + 1):
                c = ws.cell(row=row_num, column=col_idx)
                c.border = border
                c.fill = fill_grp
                c.font = font_sub
                if 2 <= col_idx <= 14:
                    c.number_format = '#,##0.00'
                elif col_idx in (15, 16) and c.value is not None:
                    c.number_format = '0.0%'
            row_num += 1

    ws.column_dimensions["A"].width = 44
    for col_idx in range(2, len(headers) + 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = 13

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def gerar_html_dre(dre_data: dict[str, Any]) -> str:
    def _brl(v: Any) -> str:
        if v is None:
            return "-"
        return f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def _pct_s(v: Any) -> str:
        if v is None:
            return "-"
        return f"{float(v):.1f}%"

    k = dre_data["kpis"]
    anual = dre_data["mes"] is None
    th_meses = "".join(f"<th class='num'>{m}</th>" for m in dre_data["meses_labels"]) if anual else "<th class='num'>Mês Atual</th>"

    rows_html = ""
    for ln in dre_data["linhas"]:
        cls = "res" if ln["tipo"] == "RESULTADO" else ("sub" if ln["tipo"] in ("SUBTOTAL", "RECEITA") else "")
        tds_m = "".join(f"<td class='num'>{_brl(v)}</td>" for v in ln["meses"]) if anual else f"<td class='num'>{_brl(ln['valor'])}</td>"
        rows_html += (
            f"<tr class='{cls}'><td>{html.escape(ln['titulo'])}</td>{tds_m}"
            f"<td class='num'>{_brl(ln['ytd'])}</td>"
            f"<td class='num'>{_pct_s(ln['av_pct'])}</td>"
            f"<td class='num'>{_pct_s(ln['ah_pct'])}</td></tr>"
        )
        for g in ln.get("grupos", []):
            tds_g = "".join(f"<td class='num'>{_brl(v)}</td>" for v in g["meses"]) if anual else f"<td class='num'>{_brl(g['valor'])}</td>"
            rows_html += (
                f"<tr class='grp'><td style='padding-left:18px;'>▸ {html.escape(g['grupo'])}</td>{tds_g}"
                f"<td class='num'>{_brl(g['ytd'])}</td>"
                f"<td class='num'>{_pct_s(g['av_pct'])}</td>"
                f"<td class='num'>{_pct_s(g['ah_pct'])}</td></tr>"
            )

    orient = "landscape" if anual else "portrait"
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>DRE Gerencial CFO — {html.escape(dre_data['competencia_label'])}</title>
<style>
  @page {{ size: A4 {orient}; margin: 10mm; }}
  body {{ font-family: Arial, sans-serif; color: #0f172a; font-size: 10px; margin: 0; }}
  .head {{ display: flex; justify-content: space-between; align-items: center; border-bottom: 2px solid #0f172a; padding-bottom: 6px; margin-bottom: 10px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; margin-bottom: 12px; }}
  .kpi {{ border: 1px solid #cbd5e1; border-radius: 4px; padding: 6px 8px; background: #f8fafc; }}
  .kpi span {{ display: block; font-size: 8.5px; color: #64748b; text-transform: uppercase; font-weight: 700; }}
  .kpi strong {{ font-size: 12.5px; }}
  table {{ width: 100%; border-collapse: collapse; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 4px 6px; }}
  th {{ background: #0f172a; color: #fff; font-weight: 700; text-align: left; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  tr.sub {{ background: #e2e8f0; font-weight: 800; }}
  tr.res {{ background: #dbeafe; font-weight: 800; color: #1e3a8a; }}
  tr.grp {{ background: #f8fafc; color: #475569; font-size: 9.5px; }}
  @media print {{ .no-print {{ display: none; }} }}
</style>
</head>
<body>
  <div class="no-print" style="text-align:right;margin-bottom:8px;">
    <button onclick="window.print()" style="padding:6px 12px;font-weight:700;cursor:pointer;">🖨️ Imprimir / Salvar PDF</button>
  </div>
  <div class="head">
    <div>
      <div style="font-size:14px;font-weight:800;">DRE Gerencial (Padrão CFO) — {html.escape(dre_data['competencia_label'])}</div>
      <div style="font-size:9.5px;color:#475569;">Regime: {html.escape(dre_data['regime'])} • Base AV%: {html.escape(k['base_av_tipo'])}</div>
    </div>
  </div>
  <div class="kpis">
    <div class="kpi"><span>Receita Bruta</span><strong>{_brl(k['receita_bruta'])}</strong></div>
    <div class="kpi"><span>Margem Contribuição</span><strong>{_brl(k['margem_contribuicao'])}</strong><div>{_pct_s(k['margem_contribuicao_pct'])}</div></div>
    <div class="kpi"><span>EBITDA Operacional</span><strong>{_brl(k['ebitda'])}</strong><div>{_pct_s(k['ebitda_pct'])}</div></div>
    <div class="kpi"><span>Lucro Líq. Operacional</span><strong>{_brl(k['lucro_liquido_operacional'])}</strong><div>{_pct_s(k['lucro_liquido_pct'])}</div></div>
    <div class="kpi"><span>Geração Caixa Livre</span><strong>{_brl(k['geracao_caixa_livre'])}</strong></div>
  </div>
  <table>
    <thead><tr><th>Estrutura DRE</th>{th_meses}<th class="num">YTD (Ano)</th><th class="num">AV %</th><th class="num">AH %</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
</body>
</html>"""
