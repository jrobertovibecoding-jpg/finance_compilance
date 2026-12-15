from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.core import dre_engine


def test_classificar_conta_dre_e_parser_csv_adquirente():
    assert dre_engine.classificar_conta_dre(codigo="22309")["secao"] == "DEDUCOES_IMPOSTOS"
    assert dre_engine.classificar_conta_dre(codigo="12101")["secao"] == "CMV_PRODUCAO"
    assert dre_engine.classificar_conta_dre(codigo="22201")["secao"] == "VARIAVEIS_VENDAS"
    assert dre_engine.classificar_conta_dre(codigo="21401")["secao"] == "FIXAS_OPERACIONAIS"
    assert dre_engine.classificar_conta_dre(codigo="21601")["secao"] == "FINANCEIRAS"
    assert dre_engine.classificar_conta_dre(codigo="22401")["secao"] == "INVESTIMENTOS"
    assert dre_engine.classificar_conta_dre(codigo="22501")["secao"] == "RETIRADA_SOCIOS"
    assert dre_engine.classificar_conta_dre(codigo="22701")["secao"] == "MUTUOS"

    csv_bytes = (
        "Loja;Valor Bruto;Devolucao;Taxa\n"
        "Boah Shopping Barra;60000,00;500,00;1200,00\n"
        "Boah Vilas;40000,00;500,00;800,00\n"
    ).encode("utf-8")
    ext = dre_engine.extrair_receitas_arquivo(csv_bytes, "vendas_getnet.csv", "2026-11")
    assert len(ext["receitas"]) == 2
    tot_b = sum(r["receita_bruta"] for r in ext["receitas"])
    assert tot_b == 100000.0

    # Parser calibrado do arquivo real .xls (HTML) "Vendas por Lojas" do Linx Microvix
    linx_html = """<html xmlns:x="urn:schemas-microsoft-com:office:excel"><body>
      <table><tr><td>Período:&nbsp;<b>01/11/2026</b> à <b>30/11/2026</b></td></tr></table>
      <table>
        <tr><td><b>Empresa</b></td><td><b>Quantidade Vendida</b></td><td><b>Venda Bruta</b></td><td><b>Desconto Total</b></td><td><b>Desconto %</b></td><td><b>Venda Líquida</b></td></tr>
        <tr><td>1 - BOAH ATELIER</td><td>1.030,000</td><td>253.926,2801</td><td>2.016,7000</td><td>0,7942</td><td>251.909,5801</td></tr>
        <tr><td>2 - BOAH BARRA</td><td>712,000</td><td>221.374,6800</td><td>8.155,1000</td><td>3,6838</td><td>213.219,5800</td></tr>
        <tr><td>3 - BOAH PASEO</td><td>570,000</td><td>212.777,2000</td><td>8.156,8000</td><td>3,8335</td><td>204.620,4000</td></tr>
        <tr><td>4 - BOAH VILAS</td><td>736,000</td><td>219.514,2001</td><td>8.428,2600</td><td>3,8395</td><td>211.085,9401</td></tr>
        <tr><td>5 - SDB</td><td>852,000</td><td>287.709,9900</td><td>16.354,7000</td><td>5,6844</td><td>271.355,2900</td></tr>
        <tr><td>6 - BOAH - HORTO FLORESTAL</td><td>475,000</td><td>176.390,1000</td><td>9.614,8500</td><td>5,4509</td><td>166.775,2500</td></tr>
        <tr><td><b>Total</b></td><td><b>4.375,000</b></td><td><b>1.371.692,4502</b></td><td><b>52.726,4100</b></td><td><b>3,8439</b></td><td><b>1.318.966,0402</b></td></tr>
      </table></body></html>""".encode("utf-8")
    ext_linx = dre_engine.extrair_receitas_arquivo(linx_html, "FaturamentoPorLoja.xls", "2026-12")
    assert ext_linx["origem"] == "LINX_XLS"
    assert len(ext_linx["receitas"]) == 6
    assert all(r["competencia"] == "2026-11" for r in ext_linx["receitas"])
    assert round(sum(r["receita_bruta"] for r in ext_linx["receitas"]), 2) == 1371692.45
    assert round(sum(r["deducoes_devolucoes"] for r in ext_linx["receitas"]), 2) == 52726.41


def test_fluxo_completo_dre_cfo_cascata_regimes_e_exportacao(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA DRE CFO TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto CFO",
            "admin_email": "roberto.dre@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Buscar empresa e criar contas no plano de contas
    emps = client.get("/api/v2/empresas", headers=headers)
    assert emps.status_code == 200
    emp_id = emps.json()["empresas"][0]["id"]

    pcs_resp = client.get("/api/v2/plano-contas", headers=headers)
    assert pcs_resp.status_code == 200
    pcs_by_cod = {str(p["codigo"]): p["id"] for p in pcs_resp.json().get("contas", [])}

    def _obter_ou_criar_pc(codigo: str, nome: str, dre_grupo: str) -> str:
        if codigo in pcs_by_cod:
            return pcs_by_cod[codigo]
        r = client.post(
            "/api/v2/plano-contas",
            headers=headers,
            json={"codigo": codigo, "nome": nome, "macro_grupo": dre_grupo, "dre_grupo": dre_grupo},
        )
        assert r.status_code in (200, 201), r.text
        return r.json()["plano_conta"]["id"]

    pc_imp = _obter_ou_criar_pc("22301", "ICMS / Simples", "IMPOSTOS")
    pc_cmv = _obter_ou_criar_pc("12101", "Tecidos e Facção", "CMV")
    pc_vv = _obter_ou_criar_pc("22201", "Comissão Olist Vnda", "VENDAS")
    pc_fix = _obter_ou_criar_pc("21401", "Salários Equipe", "PESSOAL")
    pc_fin = _obter_ou_criar_pc("21601", "Tarifas Bancárias", "FINANCEIRO")
    pc_inv = _obter_ou_criar_pc("22401", "Reforma Loja", "CAPEX")
    pc_soc = _obter_ou_criar_pc("22501", "Retirada de Sócios", "SOCIOS")

    def _lancar_titulo(pc_id: str, doc: str, valor: float, pago: bool = True):
        r = client.post(
            "/api/v2/titulos",
            headers=headers,
            json={
                "empresa_id": emp_id,
                "plano_conta_id": pc_id,
                "tipo_movimento": "PAGAR",
                "tipo_documento": "NFSE",
                "numero_documento": doc,
                "favorecido_nome": f"Forn {doc}",
                "dt_emissao": "2026-11-10",
                "dt_vencimento": "2026-11-20",
                "valor_bruto": valor,
                "valor_liquido": valor,
                "forma_pgto": "BOLETO",
                "descricao": f"Despesa {doc}",
            },
        )
        assert r.status_code in (200, 201), r.text
        body_t = r.json()
        tid = body_t["id"] if "id" in body_t else body_t["titulo"]["id"]
        if pago:
            bx = client.post(
                f"/api/v2/erp/titulos/{tid}/baixa",
                headers=headers,
                json={"data_baixa": "2026-11-20", "valor_pago": valor},
            )
            assert bx.status_code == 200, bx.text

    _lancar_titulo(pc_imp, "IMP-1", 6000.00, pago=True)
    _lancar_titulo(pc_cmv, "CMV-1", 30000.00, pago=True)
    _lancar_titulo(pc_vv, "VV-1", 2000.00, pago=True)
    _lancar_titulo(pc_fix, "FIX-1", 25000.00, pago=True)
    _lancar_titulo(pc_fin, "FIN-1", 500.00, pago=True)
    _lancar_titulo(pc_inv, "INV-1", 5000.00, pago=False)  # Ainda em aberto -> fora no regime CAIXA!
    _lancar_titulo(pc_soc, "SOC-1", 4000.00, pago=True)

    # 2. Salva receitas brutas de novembro/2026 (R$ 100.000,00 bruto, R$ 1.000,00 devol., R$ 1.500,00 taxa)
    rec = client.post(
        "/api/v2/relatorios/dre-receitas",
        headers=headers,
        json={
            "itens": [
                {
                    "competencia": "2026-11",
                    "canal_loja": "Boah - Barra",
                    "origem": "LINX_PDF",
                    "receita_bruta": 70000.00,
                    "deducoes_devolucoes": 1000.00,
                    "taxas_adquirente": 1500.00,
                },
                {
                    "competencia": "2026-11",
                    "canal_loja": "E-commerce / Olist Vnda",
                    "origem": "VNDA_API",
                    "receita_bruta": 30000.00,
                    "deducoes_devolucoes": 0.00,
                    "taxas_adquirente": 0.00,
                },
            ]
        },
    )
    assert rec.status_code == 200, rec.text

    # 3. DRE Regime COMPETENCIA (inclui todos emitidos em nov/2026)
    dre_comp = client.get("/api/v2/relatorios/dre-gerencial?ano=2026&mes=11&regime=COMPETENCIA", headers=headers)
    assert dre_comp.status_code == 200, dre_comp.text
    k = dre_comp.json()["dre"]["kpis"]
    assert k["receita_bruta"] == 100000.0
    assert k["receita_liquida"] == 93000.0       # 100k - 6k imp - 1k devol
    assert k["margem_contribuicao"] == 59500.0   # 93k - 30k cmv - 2k vv - 1.5k taxa
    assert k["ebitda"] == 34500.0                # 59.5k - 25k fixas
    assert k["lucro_liquido_operacional"] == 34000.0  # 34.5k - 500 fin
    assert k["geracao_caixa_livre"] == 25000.0   # 34k - 5k capex - 4k socios

    # 4. DRE Regime CAIXA (YTD: INV-1 não pago não entra -> Caixa Livre sobe para 30.000,00)
    dre_cx = client.get("/api/v2/relatorios/dre-gerencial?ano=2026&regime=CAIXA", headers=headers)
    assert dre_cx.status_code == 200, dre_cx.text
    assert dre_cx.json()["dre"]["kpis"]["geracao_caixa_livre"] == 30000.0

    # 5. Exportação Excel (.xlsx) e HTML
    exp_xlsx = client.get("/api/v2/relatorios/dre-gerencial/exportar?ano=2026&regime=COMPETENCIA&formato=xlsx", headers=headers)
    assert exp_xlsx.status_code == 200
    assert exp_xlsx.content[:2] == b"PK"

    exp_html = client.get("/api/v2/relatorios/dre-gerencial/exportar?ano=2026&mes=11&regime=COMPETENCIA&formato=html", headers=headers)
    assert exp_html.status_code == 200
    assert "EBITDA" in exp_html.text
    assert "DRE Gerencial" in exp_html.text

    # 6. Padronizar árvore oficial de 20 Centros de Custo (101..307) + Orçamento (Budget) + Visão no DRE
    seed_cc = client.post("/api/v2/centros-custo/padronizar-estrutura", headers=headers)
    assert seed_cc.status_code == 200, seed_cc.text
    assert seed_cc.json()["criados"] == 20
    cc_mkt = next(c for c in seed_cc.json()["centros_custo"] if c["codigo"] == "301")

    upd_cc = client.put(
        f"/api/v2/centros-custo/{cc_mkt['id']}",
        headers=headers,
        json={"orcamento_mensal": 10000.00, "responsavel": "Gestora Marketing"},
    )
    assert upd_cc.status_code == 200, upd_cc.text
    assert upd_cc.json()["centro_custo"]["orcamento_mensal"] == 10000.0

    dre_cc = client.get("/api/v2/relatorios/dre-gerencial?ano=2026&mes=11&regime=COMPETENCIA", headers=headers)
    assert dre_cc.status_code == 200
    vis = dre_cc.json()["dre"]["visao_centros_custo"]
    assert vis["sem_classificacao_qtd"] == 7
    assert any(ln["codigo"] == "301" and ln["orcamento_mensal"] == 10000.0 for ln in vis["linhas"])
