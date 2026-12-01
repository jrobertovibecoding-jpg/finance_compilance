from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.db.session import get_engine
from app.main import app


def _criar_tenant(tc: TestClient, nome: str, cnpj: str, email: str):
    resp = tc.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": nome,
            "cnpj": cnpj,
            "is_bpo_partner": False,
            "admin_nome": f"Admin {nome}",
            "admin_email": email,
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_tabelas_phase1_existem_apos_alembic(isolated_env):
    insp = inspect(get_engine())
    tabelas = set(insp.get_table_names())
    assert "idempotency_keys" in tabelas
    assert "titulo_itens" in tabelas


def test_headers_seguranca_csp_request_id_hsts(client):
    r_home = client.get("/")
    assert r_home.status_code == 200
    assert r_home.headers.get("content-security-policy")
    assert "default-src 'self'" in r_home.headers["content-security-policy"]
    assert r_home.headers.get("x-request-id")

    r_api = client.get(
        "/api/info",
        headers={
            "X-Request-Id": "req-corporativo-001",
            "X-Forwarded-Proto": "https",
        },
    )
    assert r_api.status_code == 200
    assert r_api.headers.get("x-request-id") == "req-corporativo-001"
    assert r_api.headers.get("content-security-policy") == "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    assert r_api.headers.get("strict-transport-security") == "max-age=31536000; includeSubDomains"
    assert r_api.headers.get("cache-control") == "no-store"


def test_idempotency_key_replay_conflito_e_isolamento_tenant(client):
    reg_a = _criar_tenant(client, "Empresa Idem Alpha", "11.222.333/0001-81", "idem_a@empresa.com.br")
    reg_b = _criar_tenant(client, "Empresa Idem Beta", "45.997.418/0001-53", "idem_b@empresa.com.br")

    hdr_a = {
        "Authorization": f"Bearer {reg_a['access_token']}",
        "Idempotency-Key": "chave-pgto-001",
    }
    payload_a = {
        "empresa_id": reg_a["empresa_padrao_id"],
        "numero_documento": "NF-IDEM-100",
        "favorecido_nome": "Fornecedor Alpha",
        "dt_emissao": "2026-12-01",
        "dt_vencimento": "2026-12-10",
        "valor_bruto": "1500.00",
    }

    r1 = client.post("/api/v2/titulos", headers=hdr_a, json=payload_a)
    assert r1.status_code == 201, r1.text
    assert r1.headers.get("x-idempotency-replayed") is None
    titulo_id = r1.json()["id"]

    # Replay com mesma chave + mesmo payload -> retorna 201 original e NÃO duplica
    r2 = client.post("/api/v2/titulos", headers=hdr_a, json=payload_a)
    assert r2.status_code == 201, r2.text
    assert r2.headers.get("x-idempotency-replayed") == "true"
    assert r2.json()["id"] == titulo_id

    r_list_a = client.get("/api/v2/titulos", headers={"Authorization": f"Bearer {reg_a['access_token']}"})
    assert r_list_a.status_code == 200
    assert r_list_a.json()["total"] == 1

    # Mesma chave com payload diferente -> 409 Conflict
    payload_diff = {**payload_a, "valor_bruto": "2500.00"}
    r_conflict = client.post("/api/v2/titulos", headers=hdr_a, json=payload_diff)
    assert r_conflict.status_code == 409

    # Tenant B usando exatamente a mesma Idempotency-Key -> isolado no próprio tenant
    hdr_b = {
        "Authorization": f"Bearer {reg_b['access_token']}",
        "Idempotency-Key": "chave-pgto-001",
    }
    payload_b = {
        "empresa_id": reg_b["empresa_padrao_id"],
        "numero_documento": "NF-IDEM-100",
        "favorecido_nome": "Fornecedor Beta",
        "dt_emissao": "2026-12-01",
        "dt_vencimento": "2026-12-10",
        "valor_bruto": "3200.00",
    }
    r_b = client.post("/api/v2/titulos", headers=hdr_b, json=payload_b)
    assert r_b.status_code == 201, r_b.text
    assert r_b.headers.get("x-idempotency-replayed") is None
    assert r_b.json()["id"] != titulo_id


def test_refresh_v2_retorna_tenant_metadata(isolated_env):
    with TestClient(app) as tc:
        reg = _criar_tenant(tc, "Empresa Refresh Meta", "33.000.167/0001-01", "meta@empresa.com.br")
        r_ref = tc.post("/api/v2/auth/refresh")
        assert r_ref.status_code == 200, r_ref.text
        body = r_ref.json()
        assert body["success"] is True
        assert body["access_token"]
        assert body["tenant"] == {
            "id": reg["tenant"]["id"],
            "nome_fantasia": "Empresa Refresh Meta",
            "slug": reg["tenant"]["slug"],
        }
