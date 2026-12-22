from datetime import date, timedelta


def test_onda3_caixa_real_dfc_holding_kpis_e_soft_delete(client):
    hoje = date.today()

    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Grupo Controladoria PME LTDA",
            "cnpj": "11222333000181",
            "admin_nome": "CFO Grupo",
            "admin_email": "cfo.onda3@grupo.com.br",
            "admin_senha": "SenhaForte@2026",
            "iniciar_trial": True,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}
    emp_id = r_reg.json()["empresa_padrao_id"]

    # 1. Cadastra conta bancária com saldo inicial R$ 10.000,00
    r_cb = client.post(
        "/api/v2/contas-bancarias",
        headers=headers,
        json={
            "empresa_id": emp_id,
            "banco_codigo": "341",
            "banco_nome": "Banco Principal",
            "agencia": "0001",
            "conta": "12345",
            "dac": "6",
            "saldo_inicial": 10000.00,
        },
    )
    assert r_cb.status_code in (200, 201), r_cb.text

    # 2. Lança recebível R$ 5.000 (prazo 10d) e baixa como PAGO -> saldo real sobe para R$ 15.000
    r_rec = client.post(
        "/api/v2/receber/lancar",
        headers=headers,
        json={
            "cliente_nome": "Cliente Atacado",
            "numero_documento": "FAT-300",
            "dt_emissao": (hoje - timedelta(days=10)).isoformat(),
            "dt_primeiro_vencimento": hoje.isoformat(),
            "valor_bruto": 5000.00,
            "forma_pgto": "PIX",
            "canal_origem": "ATACADO",
        },
    )
    assert r_rec.status_code == 200, r_rec.text
    rec_id = r_rec.json()["titulos"][0]["id"]

    r_bx = client.post(
        f"/api/v2/receber/{rec_id}/baixar",
        headers=headers,
        json={"dt_pagamento": hoje.isoformat(), "valor_pago": 5000.00},
    )
    assert r_bx.status_code == 200, r_bx.text

    # 3. Lança recebível extra e faz Soft Delete -> não aparece mais na listagem
    r_rec2 = client.post(
        "/api/v2/receber/lancar",
        headers=headers,
        json={
            "cliente_nome": "Cliente Cancelado",
            "numero_documento": "FAT-301",
            "dt_emissao": hoje.isoformat(),
            "dt_primeiro_vencimento": (hoje + timedelta(days=5)).isoformat(),
            "valor_bruto": 800.00,
            "forma_pgto": "BOLETO",
            "canal_origem": "DIRETO",
        },
    )
    rec2_id = r_rec2.json()["titulos"][0]["id"]
    r_del = client.delete(f"/api/v2/receber/{rec2_id}", headers=headers)
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["soft_deleted"] is True

    # 4. Fluxo de Caixa Diário & Cockpit CFO refletem saldo real contínuo = R$ 15.000,00 (não só 10.000)
    r_fc = client.get("/api/v2/receber/fluxo-caixa-diario?dias=30", headers=headers)
    assert r_fc.status_code == 200, r_fc.text
    assert r_fc.json()["resumo"]["saldo_inicial"] == 15000.0

    r_cock = client.get("/api/v2/relatorios/cockpit-cfo", headers=headers)
    assert r_cock.status_code == 200, r_cock.text
    assert r_cock.json()["kpis"]["saldo_bancos"] == 15000.0

    # 5. DFC Método Direto mostra geração operacional de R$ 5.000 e saldo real R$ 15.000
    r_dfc = client.get(f"/api/v2/relatorios/dfc?ano={hoje.year}&mes={hoje.month}", headers=headers)
    assert r_dfc.status_code == 200, r_dfc.text
    dfc = r_dfc.json()
    assert dfc["operacional"]["entradas"] == 5000.0
    assert dfc["variacao_liquida"] == 5000.0
    assert dfc["saldo_caixa_atual"] == 15000.0

    # 6. Consolidação Holding & KPIs CFO (PMR = 10 dias)
    r_hold = client.get(f"/api/v2/relatorios/consolidado-holding?ano={hoje.year}&mes={hoje.month}", headers=headers)
    assert r_hold.status_code == 200, r_hold.text
    hold = r_hold.json()
    assert hold["consolidado"]["saldo_caixa_total"] == 15000.0
    assert hold["kpis_cfo"]["pmr_dias"] == 10.0
