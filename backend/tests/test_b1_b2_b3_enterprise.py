from datetime import date, timedelta

from app.core.dre_engine import obter_centros_custo_padrao
from app.core.exportacao_contabil import gerar_lote_contabil_partidas_dobradas


def test_b1_deshardcoding_centros_custo_por_tenant():
    cc_novo_cliente = obter_centros_custo_padrao("MINHA MARCA MODA LTDA")
    nomes_novo = " ".join(c["nome"].upper() for c in cc_novo_cliente)
    assert "BOAH" not in nomes_novo
    assert "SOLAR" not in nomes_novo

    cc_boah = obter_centros_custo_padrao("LALUA COMERCIO DE MODAS")
    assert any("BOAH" in c["nome"].upper() for c in cc_boah)


def test_b2_cobranca_ativa_cr_webhook_e_regua_e_b3_lote_contabil(client, monkeypatch):
    monkeypatch.setenv("ASAAS_WEBHOOK_TOKEN", "whsec_b2_test")
    monkeypatch.setenv("ASAAS_API_KEY", "$aact_sandbox_b2")

    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Marca Independente LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "CFO Marca",
            "admin_email": "cfo.b123@marca.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    tenant_id = r_reg.json()["tenant"]["id"]
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}
    hoje = date.today()

    # B1: padronizar-estrutura em cliente terceiro NÃO cria nomes BOAH/SOLAR
    r_pad = client.post("/api/v2/centros-custo/padronizar-estrutura", headers=headers)
    assert r_pad.status_code == 200, r_pad.text
    nomes_cc = " ".join(c["nome"].upper() for c in r_pad.json()["centros_custo"])
    assert "BOAH" not in nomes_cc

    # B2: Lança recebível vencendo hoje e valida Régua de Cobrança (D0)
    r_rec = client.post(
        "/api/v2/receber/lancar",
        headers=headers,
        json={
            "cliente_nome": "LOJA MULTIMARCAS SP",
            "cliente_doc": "11222333000181",
            "numero_documento": "FAT-2026-88",
            "dt_emissao": hoje.isoformat(),
            "dt_primeiro_vencimento": hoje.isoformat(),
            "valor_bruto": 1500.00,
            "forma_pgto": "BOLETO",
            "canal_origem": "ATACADO",
        },
    )
    assert r_rec.status_code in (200, 201), r_rec.text
    rec_id = r_rec.json()["titulos"][0]["id"]

    r_regua = client.get("/api/v2/receber/regua-cobranca", headers=headers)
    assert r_regua.status_code == 200, r_regua.text
    assert r_regua.json()["total_itens"] == 1
    assert "D0" in r_regua.json()["itens"][0]["estagio"]

    # B2: Webhook Asaas PAYMENT_RECEIVED dá baixa automática no recebível
    r_wh = client.post(
        "/api/v2/billing/webhook/asaas",
        headers={"asaas-access-token": "whsec_b2_test"},
        json={
            "event": "PAYMENT_RECEIVED",
            "payment": {"externalReference": f"receber:{tenant_id}:{rec_id}", "value": 1500.00},
        },
    )
    assert r_wh.status_code == 200, r_wh.text
    assert r_wh.json()["tipo"] == "RECEBER"
    assert r_wh.json()["status"] == "PAGO"

    # B3: Lança despesa e exporta Lote Contábil Partidas Dobradas (Domínio Sistemas)
    r_pag = client.post(
        "/api/v2/erp/gravar-documento",
        headers=headers,
        json={
            "tipo_doc": "NF-e",
            "favorecido": "FORNECEDOR CONTABIL LTDA",
            "cnpj": "11222333000181",
            "numero_doc": "NF-CONT-01",
            "valor_bruto": 890.45,
            "data_emissao": hoje.isoformat(),
            "vencimento": (hoje + timedelta(days=5)).isoformat(),
            "forma_pgto": "BOLETO",
        },
    )
    assert r_pag.status_code in (200, 201), r_pag.text

    r_lote = client.post(
        "/api/v2/relatorios/exportar-lote-contabil",
        headers=headers,
        json={"ano": hoje.year, "mes": hoje.month, "layout": "DOMINIO"},
    )
    assert r_lote.status_code == 200, r_lote.text
    csv_txt = r_lote.content.decode("utf-8-sig")
    assert "CONTA_DEBITO;CONTA_CREDITO" in csv_txt
    assert "890,45" in csv_txt

    # Valida invariante Débito == Crédito nos 3 layouts
    for lay in ("DOMINIO", "ALTERDATA", "FORTES"):
        _, _, res = gerar_lote_contabil_partidas_dobradas(
            [{"data": hoje.isoformat(), "valor": 100.50, "pago": True, "documento": "1"}],
            layout=lay,
        )
        assert res["balanceado"] is True
        assert res["total_debito"] == res["total_credito"] == 100.50
