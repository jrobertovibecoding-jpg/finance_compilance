from app.core.plan_limits import PLANOS_SAAS


def test_onda2_crud_usuarios_reset_senha_pricing_e_metricas_saas(client):
    # 1. Pricing PME competitivo
    assert PLANOS_SAAS["STARTER"]["preco_mensal_brl"] == 249.0
    assert PLANOS_SAAS["PRO"]["preco_mensal_brl"] == 549.0
    assert PLANOS_SAAS["BPO_PARTNER"]["preco_por_cnpj_brl"] == 99.0

    # 2. Cria workspace e testa CRUD completo de usuários (criar -> alterar role -> desativar)
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Clinica Vida PME LTDA",
            "cnpj": "11222333000181",
            "admin_nome": "Dra Carla",
            "admin_email": "carla.onda2@clinica.com.br",
            "admin_senha": "SenhaInicial@2026",
            "iniciar_trial": True,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    owner_id = r_reg.json()["usuario"]["id"]
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    # Owner não pode desativar a si mesmo
    r_self = client.patch(f"/api/v2/usuarios/{owner_id}", headers=headers, json={"ativo": False})
    assert r_self.status_code == 400

    # Cria analista e atualiza perfil + status
    r_u = client.post(
        "/api/v2/usuarios",
        headers=headers,
        json={
            "nome": "Joao Financeiro",
            "email": "joao.fin@clinica.com.br",
            "senha": "SenhaUser@2026",
            "role": "FINANCEIRO",
        },
    )
    assert r_u.status_code == 201, r_u.text
    uid = r_u.json()["id"]

    r_upd = client.patch(
        f"/api/v2/usuarios/{uid}",
        headers=headers,
        json={"role": "DIRETOR_APROVADOR", "ativo": False},
    )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["role"] == "DIRETOR_APROVADOR"
    assert r_upd.json()["ativo"] is False

    # 3. Fluxo completo Esqueci Minha Senha (solicitar -> redefinir -> login com nova senha)
    r_req = client.post("/api/v2/auth/solicitar-reset-senha", json={"email": "carla.onda2@clinica.com.br"})
    assert r_req.status_code == 200, r_req.text
    tok = r_req.json().get("reset_token_dev")
    assert tok

    r_red = client.post(
        "/api/v2/auth/redefinir-senha",
        json={"token": tok, "nova_senha": "NovaSenhaForte@2026"},
    )
    assert r_red.status_code == 200, r_red.text

    r_login = client.post(
        "/api/v2/auth/login",
        json={"email": "carla.onda2@clinica.com.br", "senha": "NovaSenhaForte@2026"},
    )
    assert r_login.status_code == 200, r_login.text

    # 4. Painel interno de Métricas SaaS (MRR, Trials, Taxa de Ativação)
    r_met = client.get("/api/v2/billing/metricas-saas", headers=headers)
    assert r_met.status_code == 200, r_met.text
    met = r_met.json()
    assert met["total_tenants"] >= 1
    assert met["trials_ativos"] >= 1
    assert "mrr_estimado_brl" in met
