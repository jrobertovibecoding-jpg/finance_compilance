from __future__ import annotations

from datetime import date, timedelta


def _payload(numero: str, **extra):
    base = {
        "tipo_doc": "NFE",
        "numero_doc": numero,
        "favorecido": "FORNECEDOR TESTE LTDA",
        "cnpj": "11222333000181",
        "data_emissao": date.today().isoformat(),
        "vencimento": (date.today() + timedelta(days=10)).isoformat(),
        "valor_bruto": 500.00,
        "ccusto": "Geral",
        "forma_pgto": "PIX",
    }
    base.update(extra)
    return base


def test_bloqueia_nfe_duplicada_e_permite_forcar(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH DUPLICIDADE TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto CFO",
            "admin_email": "roberto.dup@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    r1 = client.post("/api/v2/erp/gravar-documento", headers=headers, json=_payload("12345"))
    assert r1.status_code == 200, r1.text

    r2 = client.post("/api/v2/erp/gravar-documento", headers=headers, json=_payload("12345"))
    assert r2.status_code == 409, r2.text
    assert r2.json()["detail"].startswith("DUPLICIDADE")

    r3 = client.post("/api/v2/erp/gravar-documento", headers=headers, json=_payload("12346"))
    assert r3.status_code == 200, r3.text

    r4 = client.post(
        "/api/v2/erp/gravar-documento", headers=headers, json=_payload("12345", forcar_duplicidade=True)
    )
    assert r4.status_code == 200, r4.text
