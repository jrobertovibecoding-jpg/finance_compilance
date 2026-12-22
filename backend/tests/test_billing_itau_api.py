from datetime import date
from decimal import Decimal

from app.db.models import ContaBancaria, Empresa
from app.db.session import get_sessionmaker


def test_billing_asaas_webhook_e_checkout(client, monkeypatch):
    monkeypatch.setenv("ASAAS_WEBHOOK_TOKEN", "whsec_jr_fincloud_2026")
    monkeypatch.setenv("ASAAS_API_KEY", "$aact_sandbox_teste")

    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Billing Asaas LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Owner Billing",
            "admin_email": "owner.billing@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    tenant_id = r_reg.json()["tenant"]["id"]
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    # 1. Webhook com token errado -> 401
    r_unauth = client.post(
        "/api/v2/billing/webhook/asaas",
        headers={"asaas-access-token": "token_errado"},
        json={"event": "PAYMENT_RECEIVED"},
    )
    assert r_unauth.status_code == 401

    # 2. Webhook PAYMENT_RECEIVED promove tenant para ENTERPRISE + ACTIVE
    r_ok = client.post(
        "/api/v2/billing/webhook/asaas",
        headers={"asaas-access-token": "whsec_jr_fincloud_2026"},
        json={
            "event": "PAYMENT_RECEIVED",
            "payment": {"externalReference": f"tenant:{tenant_id}:plano:ENTERPRISE"},
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["plano"] == "ENTERPRISE"
    assert r_ok.json()["status_assinatura"] == "ACTIVE"

    # 3. Webhook SUBSCRIPTION_DELETED suspende tenant -> criação de empresa bloqueada (402)
    r_susp = client.post(
        "/api/v2/billing/webhook/asaas",
        headers={"asaas-access-token": "whsec_jr_fincloud_2026"},
        json={
            "event": "SUBSCRIPTION_DELETED",
            "subscription": {"externalReference": f"tenant:{tenant_id}:plano:ENTERPRISE"},
        },
    )
    assert r_susp.status_code == 200
    assert r_susp.json()["status_assinatura"] == "SUSPENDED"

    r_emp_blk = client.post(
        "/api/v2/empresas",
        headers=headers,
        json={"razao_social": "Bloqueada LTDA", "nome_fantasia": "Bloqueada", "cnpj": "11222333000181"},
    )
    assert r_emp_blk.status_code == 402


def test_itau_api_connector_sync_extrato_idempotente(client, monkeypatch):
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Itau API Test LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Tesouraria Itau",
            "admin_email": "tesouraria.itau@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    tenant_id = r_reg.json()["tenant"]["id"]
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    # Cadastra conta Itaú (341)
    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        emp = db.query(Empresa).filter(Empresa.tenant_id == tenant_id).first()
        db.add(
            ContaBancaria(
                tenant_id=tenant_id,
                empresa_id=emp.id,
                banco_codigo="341",
                banco_nome="ITAU",
                agencia="1234",
                conta="56789",
                dac="0",
            )
        )
        db.commit()
    finally:
        db.close()

    # Sem credenciais -> 400 com mensagem clara de configuração
    for k in ("ITAU_CLIENT_ID", "ITAU_CLIENT_SECRET", "ITAU_CERT_PEM_B64", "ITAU_KEY_PEM_B64"):
        monkeypatch.delenv(k, raising=False)
    r_no_cfg = client.post("/api/v2/erp/ofx/sincronizar-itau-api", headers=headers)
    assert r_no_cfg.status_code == 400
    assert "ITAU_CLIENT_ID" in r_no_cfg.text

    # Mock da resposta da API Itaú -> importa 2 lançamentos e na 2ª chamada deduplica (0 novos)
    hoje = date.today().isoformat()
    monkeypatch.setattr(
        "app.core.itau_api_connector.buscar_extrato_itau_api",
        lambda **kwargs: [
            {"fitid": "ITAU-API-001", "data_movimento": hoje, "tipo": "DEBIT", "valor": Decimal("250.00"), "memo": "PIX FORNECEDOR A"},
            {"fitid": "ITAU-API-002", "data_movimento": hoje, "tipo": "CREDIT", "valor": Decimal("1800.00"), "memo": "RECEBIMENTO CARTAO"},
        ],
    )
    r_sync1 = client.post("/api/v2/erp/ofx/sincronizar-itau-api?dias=7", headers=headers)
    assert r_sync1.status_code == 200, r_sync1.text
    assert r_sync1.json()["novas_transacoes"] == 2

    r_sync2 = client.post("/api/v2/erp/ofx/sincronizar-itau-api?dias=7", headers=headers)
    assert r_sync2.status_code == 200
    assert r_sync2.json()["novas_transacoes"] == 0
