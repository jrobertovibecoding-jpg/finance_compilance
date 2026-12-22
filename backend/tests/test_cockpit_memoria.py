from datetime import date


def test_health_deep_expoe_rls_enforced(client):
    r = client.get("/health/deep")
    assert r.status_code == 200, r.text
    body = r.json()
    assert "rls_enforced" in body["db"]


def test_cockpit_cfo_e_memoria_inteligente_fornecedor(client):
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Cockpit CFO LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "CFO Cockpit",
            "admin_email": "cfo.cockpit@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}
    hoje = date.today()

    # Lança título vencendo hoje
    r_doc = client.post(
        "/api/v2/erp/gravar-documento",
        headers=headers,
        json={
            "tipo_doc": "NF-e",
            "favorecido": "FORNECEDOR MEMORIA LTDA",
            "cnpj": "11222333000181",
            "numero_doc": "MEM-001",
            "valor_bruto": 750.00,
            "data_emissao": hoje.isoformat(),
            "vencimento": hoje.isoformat(),
            "forma_pgto": "PIX",
            "pix_chave": "financeiro@memoria.com.br",
        },
    )
    assert r_doc.status_code in (200, 201), r_doc.text

    # 1. Cockpit CFO
    r_ck = client.get("/api/v2/relatorios/cockpit-cfo", headers=headers)
    assert r_ck.status_code == 200, r_ck.text
    ck = r_ck.json()
    assert ck["kpis"]["vence_hoje_valor"] == 750.00
    assert ck["kpis"]["vence_hoje_qtd"] == 1
    assert ck["alertas"]["nao_exportados_microvix"] == 1
    assert len(ck["proximos_vencimentos"]) == 1

    # 2. Memória inteligente por fornecedor
    r_mem = client.get("/api/v2/erp/fornecedores/memoria?cnpj=11222333000181", headers=headers)
    assert r_mem.status_code == 200, r_mem.text
    mem = r_mem.json()
    assert mem["encontrado"] is True
    assert mem["forma_pgto"] == "PIX"
    assert mem["pix_chave"] == "financeiro@memoria.com.br"
    assert mem["qtd_historico"] == 1
