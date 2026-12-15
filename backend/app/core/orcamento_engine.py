"""
Motor Executivo de Orçamento por Gestor / Área — JR FinCloud.

Supera dashboards isolados porque calcula em tempo real direto dos títulos do Contas a Pagar
e da Conciliação Bancária OFX, cruzando com a Receita Bruta do DRE:
  - 9 Gestores/Áreas oficiais + Visão Geral consolidada
  - Orçado × Previsto (todos ativos) × Realizado (pagos/conciliados)
  - Quebra Despesas Fixas × Despesas Variáveis (Mês e Acumulado do Ano)
  - Fluxo Anual (Jan–Dez) expansível por Grupo -> Subcategoria com Média/Mês, Orç. Ano, Dif.
  - Drill-Down instantâneo clicando em qualquer célula de mês
  - Exportação Excel (.xlsx) executiva
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import io
import json
from pathlib import Path
import re
from typing import Any, Optional
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


MESES_PT = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

GESTORES_ORDEM = [
    "Compras",
    "Coordenadora de E-commerce",
    "Coordenação de Estilo",
    "Coordenação de Marketing",
    "Diretoria",
    "Administrativo/Financeiro",
    "Planejamento",
    "Supervisão de Lojas",
    "Gerente de Produção",
]

# Metas padrão mensais (editáveis por ano/grupo diretamente na interface)
ORCAMENTO_METAS_PADRAO_BOAH: list[dict[str, Any]] = [
    {"gestor_area": "Compras", "grupo_codigo": "121", "grupo_nome": "121 - Custo Variável - Produção (Matéria-Prima)", "tipo_despesa": "VARIAVEL", "orcamento_mensal": Decimal("184521.45")},
    {"gestor_area": "Coordenadora de E-commerce", "grupo_codigo": "222", "grupo_nome": "222 - Despesa Variável - Com Vendas", "tipo_despesa": "VARIAVEL", "orcamento_mensal": Decimal("8666.67")},
    {"gestor_area": "Coordenação de Estilo", "grupo_codigo": "111", "grupo_nome": "111 - Custo Fixo - Desenvolvimento de Produto (Estilo)", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("1766.67")},
    {"gestor_area": "Coordenação de Marketing", "grupo_codigo": "217", "grupo_nome": "217 - Despesa Fixa - Marketing", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("30000.00")},
    {"gestor_area": "Coordenação de Marketing", "grupo_codigo": "218", "grupo_nome": "218 - Despesa Fixa - Endomarketing", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("2523.31")},
    {"gestor_area": "Diretoria", "grupo_codigo": "211D", "grupo_nome": "211 - Despesa Fixa - Administrativas (Diretoria)", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("2118.62")},
    {"gestor_area": "Diretoria", "grupo_codigo": "224", "grupo_nome": "224 - Despesa Variável - Investimentos", "tipo_despesa": "VARIAVEL", "orcamento_mensal": Decimal("0.00")},
    {"gestor_area": "Administrativo/Financeiro", "grupo_codigo": "214", "grupo_nome": "214 - Despesa Fixa - Pessoal", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("260000.00")},
    {"gestor_area": "Administrativo/Financeiro", "grupo_codigo": "212", "grupo_nome": "212 - Despesa Fixa - Operacional", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("145000.00")},
    {"gestor_area": "Administrativo/Financeiro", "grupo_codigo": "211", "grupo_nome": "211 - Despesa Fixa - Administrativas", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("55000.00")},
    {"gestor_area": "Administrativo/Financeiro", "grupo_codigo": "215", "grupo_nome": "215 - Despesa Fixa - Manutenção", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("12000.00")},
    {"gestor_area": "Administrativo/Financeiro", "grupo_codigo": "216", "grupo_nome": "216 - Despesa Fixa - Financeiras", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("6867.58")},
    {"gestor_area": "Administrativo/Financeiro", "grupo_codigo": "219", "grupo_nome": "219 - Despesa Fixa - Tributos", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("4000.00")},
    {"gestor_area": "Administrativo/Financeiro", "grupo_codigo": "223", "grupo_nome": "223 - Despesa Variável - Impostos", "tipo_despesa": "VARIAVEL", "orcamento_mensal": Decimal("250000.00")},
    {"gestor_area": "Planejamento", "grupo_codigo": "213", "grupo_nome": "213 - Despesa Fixa - Logística", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("600.00")},
    {"gestor_area": "Supervisão de Lojas", "grupo_codigo": "221", "grupo_nome": "221 - Despesa Variável - Pessoal / Lojas", "tipo_despesa": "VARIAVEL", "orcamento_mensal": Decimal("130.00")},
    {"gestor_area": "Gerente de Produção", "grupo_codigo": "112", "grupo_nome": "112 - Custo Fixo - Produção Atelier", "tipo_despesa": "FIXA", "orcamento_mensal": Decimal("1320.51")},
    {"gestor_area": "Gerente de Produção", "grupo_codigo": "121P", "grupo_nome": "121 - Custo Variável - Produção (Facção & Serviços)", "tipo_despesa": "VARIAVEL", "orcamento_mensal": Decimal("93032.33")},
]

_CATS_ORC_CACHE: Optional[dict[str, dict[str, str]]] = None


def _d(val: Any) -> Decimal:
    if val is None or val == "":
        return Decimal("0.00")
    if isinstance(val, Decimal):
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _norm_upper(txt: str) -> str:
    nfkd = unicodedata.normalize("NFKD", txt or "")
    sem = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", sem).upper().strip()


def _carregar_mapa_cats() -> dict[str, dict[str, str]]:
    global _CATS_ORC_CACHE
    if _CATS_ORC_CACHE is not None:
        return _CATS_ORC_CACHE
    caminho = Path(__file__).resolve().parent / "grupos_categorias.json"
    mapa: dict[str, dict[str, str]] = {}
    if caminho.exists():
        try:
            for item in json.loads(caminho.read_text(encoding="utf-8")):
                cod = str(item.get("codigo") or "").strip()
                rot = str(item.get("rotulo") or "").strip()
                nome = str(item.get("nome") or "").strip()
                meta = {
                    "codigo": cod,
                    "rotulo": rot or f"{cod} - {nome}",
                    "grupo": str(item.get("grupo") or "").strip(),
                    "macro": str(item.get("macro") or "").strip(),
                    "responsavel": str(item.get("responsavel") or "").strip(),
                }
                if cod:
                    mapa[cod] = meta
                if rot:
                    mapa[_norm_upper(rot)] = meta
                if nome:
                    mapa[_norm_upper(nome)] = meta
        except Exception:
            pass
    _CATS_ORC_CACHE = mapa
    return mapa


# Subcódigos de 121 que são serviços de produção (Gerente de Produção) vs compra de insumos (Compras)
_CODS_PRODUCAO_SERVICOS = {"12106", "12107", "12108", "12109", "12110", "12111", "12112", "12113"}


def classificar_gestor_orcamento(
    codigo: Optional[str] = None,
    nome_conta: Optional[str] = None,
    rubrica_fallback: Optional[str] = None,
) -> dict[str, str]:
    """
    Mapeia uma conta financeira para:
      gestor_area, grupo_codigo, grupo_nome, subcategoria_codigo, subcategoria_nome, tipo_despesa (FIXA | VARIAVEL)
    """
    mapa = _carregar_mapa_cats()
    cod = re.sub(r"\D", "", str(codigo or ""))
    nome_s = str(nome_conta or rubrica_fallback or "").strip()
    if not cod:
        m = re.match(r"^(\d{4,5})\b", nome_s)
        if m:
            cod = m.group(1)

    meta = mapa.get(cod) or mapa.get(_norm_upper(nome_s))
    if meta:
        cod = meta["codigo"] or cod
        sub_nome = meta["rotulo"]
        grp_nome = meta["grupo"] or "Outros"
        macro_up = _norm_upper(meta["macro"])
    else:
        sub_nome = nome_s or (f"{cod} - Despesa" if cod else "Não Classificado")
        grp_nome = "211 - Despesa Fixa - Administrativas"
        macro_up = ""

    prefix3 = cod[:3] if len(cod) >= 3 else ""
    up_sub = _norm_upper(f"{grp_nome} {sub_nome}")

    # Determina tipo FIXA vs VARIAVEL
    if prefix3 in ("111", "112", "211", "212", "213", "214", "215", "216", "217", "218", "219", "122") or "FIXA" in up_sub or "FIXO" in up_sub:
        tipo_despesa = "FIXA"
    elif prefix3 in ("121", "221", "222", "223", "224", "225", "226", "227") or "VARIAV" in up_sub or "VARIÁV" in macro_up:
        tipo_despesa = "VARIAVEL"
    else:
        tipo_despesa = "FIXA"

    # Determina gestor responsável + grupo_codigo
    if prefix3 == "111":
        gestor = "Coordenação de Estilo"
        grp_cod = "111"
    elif prefix3 == "112":
        gestor = "Gerente de Produção"
        grp_cod = "112"
    elif prefix3 == "121":
        if cod in _CODS_PRODUCAO_SERVICOS or any(k in up_sub for k in ("FACCIONISTA", "FACCAO", "CORTE", "CONSERTO", "LAVANDERIA", "ESTAMPARIA", "BORDADO", "SERVICO")):
            gestor = "Gerente de Produção"
            grp_cod = "121P"
            grp_nome = "121 - Custo Variável - Produção (Facção & Serviços)"
        else:
            gestor = "Compras"
            grp_cod = "121"
            grp_nome = "121 - Custo Variável - Produção (Matéria-Prima)"
    elif prefix3 in ("217", "218"):
        gestor = "Coordenação de Marketing"
        grp_cod = prefix3
    elif prefix3 == "222":
        gestor = "Coordenadora de E-commerce"
        grp_cod = "222"
    elif prefix3 == "213":
        gestor = "Planejamento"
        grp_cod = "213"
    elif prefix3 == "221":
        gestor = "Supervisão de Lojas"
        grp_cod = "221"
    elif prefix3 in ("224", "225"):
        gestor = "Diretoria"
        grp_cod = prefix3
    else:
        gestor = "Administrativo/Financeiro"
        grp_cod = prefix3 or "211"
        if prefix3 == "122":
            grp_cod = "214"
            grp_nome = "214 - Despesa Fixa - Pessoal"

    return {
        "gestor_area": gestor,
        "grupo_codigo": grp_cod,
        "grupo_nome": grp_nome,
        "subcategoria_codigo": cod or "00000",
        "subcategoria_nome": sub_nome,
        "tipo_despesa": tipo_despesa,
    }


def _pct(v: Decimal, base: Decimal) -> float:
    if base <= 0:
        return 0.0
    return round(float((v / base) * Decimal("100")), 1)


def montar_painel_orcamento(
    *,
    ano: int,
    mes: int,
    modo: str,
    gestor_filtro: Optional[str],
    lancamentos: list[dict[str, Any]],
    metas: list[dict[str, Any]],
    receita_bruta_mes: Decimal = Decimal("0.00"),
    receita_bruta_ano: Decimal = Decimal("0.00"),
) -> dict[str, Any]:
    """
    Constrói o painel completo de Orçamento (Visão Geral + 9 Gestores):
      - Cards Mês e Acumulado do Ano (Fixas x Variáveis x Total)
      - Fluxo Anual Jan–Dez expansível (Grupo -> Subcategoria) com Orç/Mês, Total, Média/Mês, Orç. Ano, Dif.
      - Resumo por aba de gestor para badge/overview
    """
    modo_norm = "REALIZADO" if (modo or "").upper() == "REALIZADO" else "PREVISTO"

    # Indexa metas por (gestor_area, grupo_codigo) -> orcamento_mensal
    metas_grp: dict[tuple[str, str], dict[str, Any]] = {}
    metas_sub: dict[tuple[str, str, str], Decimal] = {}
    for mt in metas:
        g_area = str(mt["gestor_area"])
        g_cod = str(mt["grupo_codigo"])
        s_cod = str(mt.get("subcategoria_codigo") or "")
        val_m = _d(mt.get("orcamento_mensal"))
        if s_cod:
            metas_sub[(g_area, g_cod, s_cod)] = val_m
        else:
            metas_grp[(g_area, g_cod)] = {
                "grupo_nome": mt.get("grupo_nome") or g_cod,
                "tipo_despesa": (mt.get("tipo_despesa") or "FIXA").upper(),
                "orcamento_mensal": val_m,
            }

    # Estruturas por gestor -> grupo -> subcategoria -> meses prev/real + itens
    # Garantimos que todos os grupos com meta apareçam mesmo com R$ 0 realizado
    dados_gestores: dict[str, dict[str, Any]] = {}

    def _ensure_grp(gestor: str, grp_cod: str, grp_nome: str, tipo_desp: str) -> dict[str, Any]:
        g_map = dados_gestores.setdefault(gestor, {})
        if grp_cod not in g_map:
            meta_info = metas_grp.get((gestor, grp_cod))
            g_map[grp_cod] = {
                "grupo_codigo": grp_cod,
                "grupo_nome": meta_info["grupo_nome"] if meta_info else grp_nome,
                "tipo_despesa": meta_info["tipo_despesa"] if meta_info else tipo_desp,
                "orc_mes": meta_info["orcamento_mensal"] if meta_info else Decimal("0.00"),
                "prev_m": {m: Decimal("0.00") for m in range(1, 13)},
                "real_m": {m: Decimal("0.00") for m in range(1, 13)},
                "subs": {},
            }
        return g_map[grp_cod]

    for (g_area, g_cod), minfo in metas_grp.items():
        _ensure_grp(g_area, g_cod, minfo["grupo_nome"], minfo["tipo_despesa"])

    for it in lancamentos:
        m = int(it["mes"])
        if not (1 <= m <= 12):
            continue
        val_prev = _d(it.get("valor_previsto"))
        val_real = _d(it.get("valor_realizado"))
        gestor = it["gestor_area"]
        grp_cod = it["grupo_codigo"]
        grp_nome = it["grupo_nome"]
        tipo_desp = it["tipo_despesa"]
        sub_cod = it["subcategoria_codigo"]
        sub_nome = it["subcategoria_nome"]

        g_node = _ensure_grp(gestor, grp_cod, grp_nome, tipo_desp)
        g_node["prev_m"][m] += val_prev
        g_node["real_m"][m] += val_real

        s_node = g_node["subs"].setdefault(
            sub_cod,
            {
                "subcategoria_codigo": sub_cod,
                "subcategoria_nome": sub_nome,
                "orc_mes": metas_sub.get((gestor, grp_cod, sub_cod), Decimal("0.00")),
                "prev_m": {k: Decimal("0.00") for k in range(1, 13)},
                "real_m": {k: Decimal("0.00") for k in range(1, 13)},
            },
        )
        s_node["prev_m"][m] += val_prev
        s_node["real_m"][m] += val_real

    def _resumo_gestor(gestor_alvo: Optional[str]) -> dict[str, Any]:
        gestores_incluidos = [gestor_alvo] if gestor_alvo else list(GESTORES_ORDEM)
        fix_mes = {"orcado": Decimal("0.00"), "previsto": Decimal("0.00"), "realizado": Decimal("0.00")}
        var_mes = {"orcado": Decimal("0.00"), "previsto": Decimal("0.00"), "realizado": Decimal("0.00")}
        fix_ano = {"orcado": Decimal("0.00"), "previsto": Decimal("0.00"), "realizado": Decimal("0.00")}
        var_ano = {"orcado": Decimal("0.00"), "previsto": Decimal("0.00"), "realizado": Decimal("0.00")}
        fluxo_linhas: list[dict[str, Any]] = []

        for g_name in gestores_incluidos:
            for grp_cod, g_node in sorted(dados_gestores.get(g_name, {}).items()):
                orc_m = g_node["orc_mes"]
                orc_a = (orc_m * Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                p_mes = g_node["prev_m"][mes]
                r_mes = g_node["real_m"][mes]
                p_ano = sum(g_node["prev_m"].values(), Decimal("0.00"))
                r_ano = sum(g_node["real_m"].values(), Decimal("0.00"))

                tgt_m = fix_mes if g_node["tipo_despesa"] == "FIXA" else var_mes
                tgt_a = fix_ano if g_node["tipo_despesa"] == "FIXA" else var_ano
                tgt_m["orcado"] += orc_m
                tgt_m["previsto"] += p_mes
                tgt_m["realizado"] += r_mes
                tgt_a["orcado"] += orc_a
                tgt_a["previsto"] += p_ano
                tgt_a["realizado"] += r_ano

                subs_out = []
                for s_cod, s_node in sorted(g_node["subs"].items()):
                    sp_ano = sum(s_node["prev_m"].values(), Decimal("0.00"))
                    sr_ano = sum(s_node["real_m"].values(), Decimal("0.00"))
                    if sp_ano == 0 and sr_ano == 0 and s_node["orc_mes"] == 0:
                        continue
                    s_orc_a = (s_node["orc_mes"] * Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    s_tot_modo = sr_ano if modo_norm == "REALIZADO" else sp_ano
                    subs_out.append({
                        "subcategoria_codigo": s_cod,
                        "subcategoria_nome": s_node["subcategoria_nome"],
                        "orc_mes": float(s_node["orc_mes"]),
                        "orc_ano": float(s_orc_a),
                        "meses": [float(s_node["real_m"][k] if modo_norm == "REALIZADO" else s_node["prev_m"][k]) for k in range(1, 13)],
                        "total": float(s_tot_modo),
                        "media_mes": float((s_tot_modo / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                        "dif": float((s_orc_a - s_tot_modo).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if s_orc_a > 0 else None,
                    })

                tot_modo = r_ano if modo_norm == "REALIZADO" else p_ano
                fluxo_linhas.append({
                    "gestor_area": g_name,
                    "grupo_codigo": grp_cod,
                    "grupo_nome": g_node["grupo_nome"],
                    "tipo_despesa": g_node["tipo_despesa"],
                    "orc_mes": float(orc_m),
                    "orc_ano": float(orc_a),
                    "meses": [float(g_node["real_m"][k] if modo_norm == "REALIZADO" else g_node["prev_m"][k]) for k in range(1, 13)],
                    "total": float(tot_modo),
                    "media_mes": float((tot_modo / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "dif": float((orc_a - tot_modo).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if orc_a > 0 else None,
                    "subcategorias": subs_out,
                })

        def _pack_bloco(d: dict[str, Decimal]) -> dict[str, Any]:
            return {
                "orcado": float(d["orcado"]),
                "previsto": float(d["previsto"]),
                "realizado": float(d["realizado"]),
                "pct_prev": _pct(d["previsto"], d["orcado"]),
                "pct_real": _pct(d["realizado"], d["orcado"]),
            }

        tot_m = {k: fix_mes[k] + var_mes[k] for k in ("orcado", "previsto", "realizado")}
        tot_a = {k: fix_ano[k] + var_ano[k] for k in ("orcado", "previsto", "realizado")}
        return {
            "gestor": gestor_alvo or "Visão Geral",
            "mes": {
                "fixas": _pack_bloco(fix_mes),
                "variaveis": _pack_bloco(var_mes),
                "total": {
                    **_pack_bloco(tot_m),
                    "pct_receita_prev": _pct(tot_m["previsto"], receita_bruta_mes) if receita_bruta_mes > 0 else None,
                    "pct_receita_real": _pct(tot_m["realizado"], receita_bruta_mes) if receita_bruta_mes > 0 else None,
                },
            },
            "acumulado": {
                "fixas": _pack_bloco(fix_ano),
                "variaveis": _pack_bloco(var_ano),
                "total": {
                    **_pack_bloco(tot_a),
                    "pct_receita_prev": _pct(tot_a["previsto"], receita_bruta_ano) if receita_bruta_ano > 0 else None,
                    "pct_receita_real": _pct(tot_a["realizado"], receita_bruta_ano) if receita_bruta_ano > 0 else None,
                },
            },
            "fluxo_anual": fluxo_linhas,
        }

    ativo = gestor_filtro if (gestor_filtro and gestor_filtro in GESTORES_ORDEM) else None
    painel_ativo = _resumo_gestor(ativo)
    resumo_abas = []
    for g in GESTORES_ORDEM:
        r = _resumo_gestor(g)
        resumo_abas.append({
            "gestor": g,
            "orcado_mes": r["mes"]["total"]["orcado"],
            "previsto_mes": r["mes"]["total"]["previsto"],
            "realizado_mes": r["mes"]["total"]["realizado"],
            "orcado_ano": r["acumulado"]["total"]["orcado"],
            "previsto_ano": r["acumulado"]["total"]["previsto"],
            "realizado_ano": r["acumulado"]["total"]["realizado"],
        })

    return {
        "ano": ano,
        "mes": mes,
        "mes_label": f"{MESES_PT[mes - 1]}/{ano}",
        "modo": modo_norm,
        "meses_labels": MESES_PT,
        "gestores": ["Visão Geral"] + GESTORES_ORDEM,
        "painel": painel_ativo,
        "resumo_abas": resumo_abas,
        "receita_bruta_mes": float(receita_bruta_mes),
        "receita_bruta_ano": float(receita_bruta_ano),
    }


def gerar_excel_orcamento(dados: dict[str, Any]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = f"Orcamento {dados['ano']}"

    fill_h = PatternFill("solid", fgColor="1E3A8A")
    fill_g = PatternFill("solid", fgColor="EFF6FF")
    font_h = Font(bold=True, color="FFFFFF", size=10)
    font_b = Font(bold=True, color="0F172A", size=10)
    font_s = Font(color="475569", size=9)
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    p = dados["painel"]
    ws.merge_cells("A1:R1")
    ws["A1"] = f"Orçamento Executivo — {p['gestor']} ({dados['mes_label']} | Modo: {dados['modo']})"
    ws["A1"].font = Font(bold=True, size=13, color="0F172A")

    headers = ["Gestor", "Categoria / Subcategoria", "Orç/Mês"] + dados["meses_labels"] + ["Total", "Média/Mês", "Orç. Ano", "Dif."]
    ws.append([])
    ws.append(headers)
    for idx in range(1, len(headers) + 1):
        c = ws.cell(row=3, column=idx)
        c.fill = fill_h
        c.font = font_h
        c.alignment = Alignment(horizontal="left" if idx <= 2 else "right")
        c.border = border

    row_num = 4
    for ln in p["fluxo_anual"]:
        ws.append([ln["gestor_area"], ln["grupo_nome"], ln["orc_mes"]] + ln["meses"] + [ln["total"], ln["media_mes"], ln["orc_ano"], ln["dif"]])
        for idx in range(1, len(headers) + 1):
            c = ws.cell(row=row_num, column=idx)
            c.fill = fill_g
            c.font = font_b
            c.border = border
            if idx >= 3 and c.value is not None:
                c.number_format = '#,##0.00'
        row_num += 1
        for sub in ln.get("subcategorias", []):
            ws.append(["", f"   ▸ {sub['subcategoria_nome']}", sub["orc_mes"]] + sub["meses"] + [sub["total"], sub["media_mes"], sub["orc_ano"], sub["dif"]])
            for idx in range(1, len(headers) + 1):
                c = ws.cell(row=row_num, column=idx)
                c.font = font_s
                c.border = border
                if idx >= 3 and c.value is not None:
                    c.number_format = '#,##0.00'
            row_num += 1

    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 44
    for idx in range(3, len(headers) + 1):
        ws.column_dimensions[get_column_letter(idx)].width = 13

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
