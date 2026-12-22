from datetime import date, timedelta


def test_alcadas_dinamicas_po_e_3way_match(client):
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Procure2Pay LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Owner PO",
            "admin_email": "owner.po@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    # 1. Cadastra regra de alçada: acima de R$ 1.000 exige OWNER
    r_alc = client.post(
        "/api/v2/compras/alcadas",
        headers=headers,
        json={"valor_min": 1000.0, "role_aprovador": "OWNER", "descricao": "Acima de R$ 1.000 só Sócio"},
    )
    assert r_alc.status_code == 201, r_alc.text

    # 2. Cria Pedido de Compra de R$ 2.500 -> deve exigir OWNER
    r_po = client.post(
        "/api/v2/compras/pedidos",
        headers=headers,
        json={
            "fornecedor_nome": "TECIDOS PREMIUM LTDA",
            "fornecedor_doc": "11222333000181",
            "descricao": "Compra de 100m de viscose coleção verão",
            "valor_previsto": 2500.00,
        },
    )
    assert r_po.status_code == 201, r_po.text
    po_id = r_po.json()["id"]
    assert r_po.json()["role_aprovador_exigido"] == "OWNER"

    # 3. Aprova PO como OWNER -> entra no comprometido
    r_ap = client.post(f"/api/v2/compras/pedidos/{po_id}/aprovar", headers=headers)
    assert r_ap.status_code == 200, r_ap.text

    r_list = client.get("/api/v2/compras/pedidos", headers=headers)
    assert r_list.status_code == 200
    assert r_list.json()["resumo"]["total_comprometido"] == 2500.00

    # 4. 3-Way Match: NF com +20% de divergência (R$ 3.000) -> DEVE bloquear com 422
    venc = (date.today() + timedelta(days=15)).isoformat()
    r_fat_err = client.post(
        f"/api/v2/compras/pedidos/{po_id}/faturar",
        headers=headers,
        json={"numero_doc": "NF-9001", "valor_faturado": 3000.00, "vencimento": venc, "forma_pgto": "BOLETO"},
    )
    assert r_fat_err.status_code == 422, r_fat_err.text

    # 5. 3-Way Match dentro da tolerância (+2% = R$ 2.550) -> 200 e gera Título no Contas a Pagar
    r_fat_ok = client.post(
        f"/api/v2/compras/pedidos/{po_id}/faturar",
        headers=headers,
        json={"numero_doc": "NF-9001", "valor_faturado": 2550.00, "vencimento": venc, "forma_pgto": "BOLETO"},
    )
    assert r_fat_ok.status_code == 200, r_fat_ok.text
    assert r_fat_ok.json()["status"] == "FATURADO"

    titulos = client.get("/api/v2/erp/titulos", headers=headers).json()["titulos"]
    assert len(titulos) == 1
    assert titulos[0]["numero_doc"] == "NF-9001"
    assert float(titulos[0]["valor"]) == 2550.00
