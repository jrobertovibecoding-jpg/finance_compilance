from datetime import date

from app.core import config
from app.core.totp_mfa import gerar_codigo_totp


def test_onda4_escala_pool_mfa_manutencao_lgpd_e_dre_caixa(client):
    # 1. Pool dimensionado para escala multi-tenant
    assert config.DB_POOL_SIZE >= 5
    assert config.DB_MAX_OVERFLOW >= 10

    # 2. Cria workspace
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Escala Enterprise PME LTDA",
            "cnpj": "11222333000181",
            "admin_nome": "Diretor Escala",
            "admin_email": "dir.onda4@escala.com.br",
            "admin_senha": "SenhaForte@2026",
            "iniciar_trial": True,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    # 3. MFA TOTP RFC 6238 (iniciar -> rejeitar código inválido -> confirmar código válido)
    r_mfa_ini = client.post("/api/v2/auth/mfa/iniciar", headers=headers)
    assert r_mfa_ini.status_code == 200, r_mfa_ini.text
    segredo = r_mfa_ini.json()["secret"]
    assert "otpauth://totp/" in r_mfa_ini.json()["otpauth_uri"]

    r_mfa_bad = client.post("/api/v2/auth/mfa/confirmar", headers=headers, json={"codigo": "000000"})
    assert r_mfa_bad.status_code == 400

    cod_ok = gerar_codigo_totp(segredo)
    r_mfa_ok = client.post("/api/v2/auth/mfa/confirmar", headers=headers, json={"codigo": cod_ok})
    assert r_mfa_ok.status_code == 200, r_mfa_ok.text
    assert r_mfa_ok.json()["mfa_enabled"] is True

    # 4. Manutenção / Expurgo de banco (idempotência + tokens + jobs antigos)
    r_man = client.post("/api/v2/jobs/manutencao-banco", headers=headers)
    assert r_man.status_code == 200, r_man.text
    assert "removidos" in r_man.json()

    # 5. Soft delete + LGPD Art. 18 Anonimização
    hoje = date.today()
    r_rec = client.post(
        "/api/v2/receber/lancar",
        headers=headers,
        json={
            "cliente_nome": "Pessoa Fisica Exemplo",
            "numero_documento": "FAT-LGPD-1",
            "dt_emissao": hoje.isoformat(),
            "dt_primeiro_vencimento": hoje.isoformat(),
            "valor_bruto": 300.00,
            "forma_pgto": "PIX",
            "canal_origem": "DIRETO",
        },
    )
    rec_id = r_rec.json()["titulos"][0]["id"]
    assert client.delete(f"/api/v2/receber/{rec_id}", headers=headers).status_code == 200

    r_anon = client.post("/api/v2/workspaces/lgpd/anonimizar", headers=headers)
    assert r_anon.status_code == 200, r_anon.text
    assert r_anon.json()["titulos_anonimizados"] == 1

    # 6. DRE Caixa filtrado no SQL por ano
    r_dre = client.get(f"/api/v2/relatorios/dre-gerencial?ano={hoje.year}&regime=CAIXA", headers=headers)
    assert r_dre.status_code == 200, r_dre.text
