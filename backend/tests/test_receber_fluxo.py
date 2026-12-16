from __future__ import annotations

from datetime import date, timedelta


def test_fluxo_completo_contas_a_receber_antecipacao_isolamento_cp_e_dfc(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH RECEBER DFC TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto CFO",
            "admin_email": "roberto.rec@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    hoje = date.today()
    amanha = (hoje + timedelta(days=1)).isoformat()

    # 1. Lançar venda parcelada em 3x no cartão Getnet (R$ 3.000,00 bruto, MDR 2.5% = R$ 75,00 -> R$ 2.925,00 líquido)
    r_lanc = client.post(
        "/api/v2/receber/lancar",
        headers=headers,
        json={
            "cliente_nome": "GETNET VENDAS BARRA",
            "numero_documento": "NSU-9001",
            "canal_origem": "GETNET",
            "forma_pgto": "CARTAO_CREDITO",
            "valor_bruto": 3000.00,
            "taxa_mdr_pct": 2.5,
            "parcelas": 3,
            "intervalo_dias": 30,
            "dt_primeiro_vencimento": amanha,
            "descricao": "Vendas cartao 3x",
        },
    )
    assert r_lanc.status_code == 200, r_lanc.text
    tits = r_lanc.json()["titulos"]
    assert len(tits) == 3
    assert round(sum(t["valor_liquido"] for t in tits), 2) == 2925.00
    assert round(sum(t["desconto_taxa"] for t in tits), 2) == 75.00

    # 2. Garantir isolamento: GET /api/v2/erp/titulos (Contas a Pagar) NÃO pode misturar títulos RECEBER
    cp = client.get("/api/v2/erp/titulos", headers=headers)
    assert cp.status_code == 200, cp.text
    cp_docs = [t.get("numero_doc") for t in cp.json().get("titulos", [])]
    assert not any("NSU-9001" in str(d or "") for d in cp_docs)

    # 3. Antecipar parcelas 2 e 3 para amanhã com taxa de 2%
    ids_ant = [tits[1]["id"], tits[2]["id"]]
    r_ant = client.post(
        "/api/v2/receber/antecipar",
        headers=headers,
        json={"titulo_ids": ids_ant, "data_credito": amanha, "taxa_antecipacao_pct": 2.0},
    )
    assert r_ant.status_code == 200, r_ant.text
    assert r_ant.json()["qtd_antecipados"] == 2
    assert r_ant.json()["total_desagio"] == 39.0  # 2% de 1950.00

    # 4. Baixar parcela 1
    r_bx = client.post(f"/api/v2/receber/{tits[0]['id']}/baixar", headers=headers, json={})
    assert r_bx.status_code == 200, r_bx.text
    assert r_bx.json()["titulo"]["status"] == "RECEBIDO"

    # 5. Consultar Fluxo de Caixa Diário (15 dias com saldo inicial R$ 10.000,00)
    dfc = client.get("/api/v2/receber/fluxo-caixa-diario?dias=15&saldo_inicial=10000", headers=headers)
    assert dfc.status_code == 200, dfc.text
    res = dfc.json()["resumo"]
    assert res["saldo_inicial"] == 10000.0
    # Entradas totais em amanhã = 975 (parc 1) + 1911 (parc 2 e 3 antecipadas) = 2886.00
    assert res["total_entradas"] == 2886.0
    assert res["saldo_final_projetado"] == 12886.0
    assert res["dias_negativos"] == 0


def test_onda1_importacao_adquirente_auditoria_mdr_aging_pdd_e_simulador(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH ONDA1 RECEBER",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto CFO",
            "admin_email": "roberto.onda1@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    hoje = date.today()
    dt_fut = (hoje + timedelta(days=30)).isoformat()
    dt_atraso = (hoje - timedelta(days=45)).isoformat()

    # 1. Importar CSV de adquirente (Getnet com MDR 4.00% acima do benchmark 2.49% -> deve gerar ALERTA_TAXA)
    csv_body = (
        "Data Venda;Data Prevista;Estabelecimento;NSU;Modalidade;Valor Bruto;Taxa;Valor Liquido\n"
        f"{hoje.isoformat()};{dt_fut};GETNET BARRA;NSU-100;CREDITO;1000,00;40,00;960,00\n"
        f"{dt_atraso};{dt_atraso};ATACADO CLIENTE X;BOL-200;BOLETO;2000,00;0,00;2000,00\n"
    ).encode("utf-8")

    r_imp = client.post(
        "/api/v2/receber/importar-adquirente",
        headers=headers,
        data={"canal_padrao": "GETNET"},
        files={"arquivo": ("extrato_getnet.csv", csv_body, "text/csv")},
    )
    assert r_imp.status_code == 200, r_imp.text
    assert r_imp.json()["qtd_importados"] == 2
    assert r_imp.json()["qtd_duplicados_ignorados"] == 0

    # Reimportação do mesmo CSV deve ignorar 100% como duplicados
    r_imp2 = client.post(
        "/api/v2/receber/importar-adquirente",
        headers=headers,
        data={"canal_padrao": "GETNET"},
        files={"arquivo": ("extrato_getnet.csv", csv_body, "text/csv")},
    )
    assert r_imp2.status_code == 200, r_imp2.text
    assert r_imp2.json()["qtd_importados"] == 0
    assert r_imp2.json()["qtd_duplicados_ignorados"] == 2

    # 2. Auditoria MDR por Adquirente
    r_aud = client.get("/api/v2/receber/auditoria-adquirentes", headers=headers)
    assert r_aud.status_code == 200, r_aud.text
    aud = r_aud.json()
    assert aud["resumo"]["qtd_alertas_mdr"] >= 1
    assert aud["resumo"]["excesso_total_estimado_rs"] > 0

    # 3. Aging & PDD (título de R$ 2.000 com 45 dias de atraso -> faixa 31_60 -> PDD 20% = R$ 400)
    r_ag = client.get("/api/v2/receber/aging-pdd", headers=headers)
    assert r_ag.status_code == 200, r_ag.text
    ag = r_ag.json()
    assert ag["resumo"]["total_vencido"] == 2000.0
    assert ag["resumo"]["pdd_total"] == 400.0
    assert len(ag["vencidos"]) == 1

    # 4. Simulador de Antecipação (CET % a.m. sem alterar títulos)
    tits = client.get("/api/v2/receber/titulos?status=ABERTO", headers=headers).json()["titulos"]
    tit_fut = [t for t in tits if t["numero_documento"] == "NSU-100"][0]
    r_sim = client.post(
        "/api/v2/receber/simular-antecipacao",
        headers=headers,
        json={"titulo_ids": [tit_fut["id"]], "data_credito": hoje.isoformat(), "taxa_antecipacao_pct": 2.0},
    )
    assert r_sim.status_code == 200, r_sim.text
    assert r_sim.json()["resumo"]["cet_mensal_pct"] == 2.0
    assert r_sim.json()["resumo"]["recomendacao"] == "ATENCAO"
