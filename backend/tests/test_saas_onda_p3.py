from app.db.models import Tenant
from app.db.session import get_sessionmaker


def test_p3_assinatura_limites_plano_e_templates_verticais(client):
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "SaaS Scale LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Owner SaaS",
            "admin_email": "owner.p3@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    tenant_id = r_reg.json()["tenant"]["id"]
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    # 1. Consulta resumo de assinatura
    r_ass = client.get("/api/v2/assinatura", headers=headers)
    assert r_ass.status_code == 200, r_ass.text
    ass = r_ass.json()
    assert ass["plano_codigo"] == "PRO"
    assert ass["uso"]["empresas_ativas"] == 1
    assert ass["uso"]["usuarios_ativos"] == 1
    assert len(ass["templates_disponiveis"]) == 3

    # 2. Aplica template E-commerce de forma idempotente
    r_tpl1 = client.post(
        "/api/v2/plano-contas/aplicar-template",
        headers=headers,
        json={"template_codigo": "ECOMMERCE"},
    )
    assert r_tpl1.status_code == 200, r_tpl1.text
    assert r_tpl1.json()["criadas"] > 0

    r_tpl2 = client.post(
        "/api/v2/plano-contas/aplicar-template",
        headers=headers,
        json={"template_codigo": "ECOMMERCE"},
    )
    assert r_tpl2.status_code == 200
    assert r_tpl2.json()["criadas"] == 0

    # 3. Rebaixa tenant para TRIAL (max_empresas=2) e valida enforcement 402
    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        t.plano = "TRIAL"
        db.commit()
    finally:
        db.close()

    # 2ª empresa (dentro do limite 2) -> 201
    r_emp2 = client.post(
        "/api/v2/empresas",
        headers=headers,
        json={"razao_social": "Filial 2 LTDA", "nome_fantasia": "Filial 2", "cnpj": "11222333000181"},
    )
    assert r_emp2.status_code == 201, r_emp2.text

    # 3ª empresa (acima do limite TRIAL=2) -> 402 Payment Required
    r_emp3 = client.post(
        "/api/v2/empresas",
        headers=headers,
        json={"razao_social": "Filial 3 LTDA", "nome_fantasia": "Filial 3", "cnpj": "33000167000101"},
    )
    assert r_emp3.status_code == 402, r_emp3.text

    # 4. Suspende assinatura -> bloqueia criação de usuário com 402
    db = SessionLocal()
    try:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        t.status_assinatura = "SUSPENDED"
        db.commit()
    finally:
        db.close()

    r_usr = client.post(
        "/api/v2/usuarios",
        headers=headers,
        json={"nome": "Novo User", "email": "bloqueado@empresa.com.br", "senha": "SenhaSegura@2026", "role": "FINANCEIRO"},
    )
    assert r_usr.status_code == 402, r_usr.text
