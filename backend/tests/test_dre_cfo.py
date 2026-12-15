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
