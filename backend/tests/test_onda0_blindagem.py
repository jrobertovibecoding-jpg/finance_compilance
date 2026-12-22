from __future__ import annotations

from datetime import date, timedelta


def _registrar_owner(client, email: str, cnpj: str = "10436619000105"):
    r = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH ONDA0 TEST",
            "cnpj": cnpj,
            "is_bpo_partner": False,
            "admin_nome": "Roberto Owner",
            "admin_email": email,
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data


def _criar_usuario_role(client, headers_owner: dict, nome: str, email: str, role: str):
    r = client.post(
        "/api/v2/usuarios",
        headers=headers_owner,
        json={"nome": nome, "email": email, "senha": "SenhaUser@2026", "role": role},
    )
    assert r.status_code in (200, 201), r.text
    login = client.post("/api/v2/auth/login", json={"email": email, "senha": "SenhaUser@2026"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_duplicidade_linha_digitavel_e_integridade_auditoria(client):
    h_owner, _ = _registrar_owner(client, "owner.onda0.a@boah.com.br")
    hoje = date.today().isoformat()
    venc = (date.today() + timedelta(days=15)).isoformat()
    linha = "34191.79001 01043.510047 91020.150008 4 99990000015000"

    r1 = client.post(
        "/api/v2/erp/gravar-documento",
        headers=h_owner,
        json={
            "tipo_doc": "FATURA",
            "numero_doc": "BOL-1001",
            "favorecido": "ENERGIA TESTE SA",
            "cnpj": "11222333000181",
            "data_emissao": hoje,
            "vencimento": venc,
            "valor_bruto": 150.00,
            "forma_pgto": "BOLETO",
            "linha_dig": linha,
        },
    )
    assert r1.status_code == 200, r1.text

    # Mesmo boleto com número diferente deve ser bloqueado (409 DUPLICIDADE)
    r2 = client.post(
        "/api/v2/erp/gravar-documento",
        headers=h_owner,
        json={
            "tipo_doc": "FATURA",
            "numero_doc": "BOL-9999",
            "favorecido": "ENERGIA TESTE SA",
            "cnpj": "11222333000181",
            "data_emissao": hoje,
            "vencimento": venc,
            "valor_bruto": 150.00,
            "forma_pgto": "BOLETO",
            "linha_dig": linha,
        },
    )
    assert r2.status_code == 409, r2.text
    assert "DUPLICIDADE" in r2.json()["detail"]

    # Verificar integridade da cadeia SHA-256 na auditoria v2
    chk = client.get("/api/v2/audit-logs/verificar-integridade", headers=h_owner)
    assert chk.status_code == 200, chk.text
    body = chk.json()
    assert body["integro"] is True
    assert body["verificados_com_hash"] >= 1


def test_rbac_gets_sensiveis_bloqueiam_solicitante(client):
    h_owner, _ = _registrar_owner(client, "owner.onda0.b@boah.com.br")
    h_sol = _criar_usuario_role(client, h_owner, "Solicitante", "sol.onda0@boah.com.br", "SOLICITANTE")

    rotas_bloqueadas = [
        "/api/v2/sefaz/certificado",
        "/api/v2/sefaz/documentos",
        "/api/v2/contas-bancarias",
        "/api/v2/conciliacao/transacoes",
        "/api/v2/relatorios/dre-gerencial?ano=2026&mes=12",
        "/api/v2/orcamento/painel?ano=2026&mes=12",
        "/api/v2/receber/titulos",
        "/api/v2/receber/fluxo-caixa-diario",
    ]
    for rota in rotas_bloqueadas:
        resp = client.get(rota, headers=h_sol)
        assert resp.status_code == 403, f"Esperado 403 em {rota}, veio {resp.status_code}"


def test_alcada_por_valor_e_segregacao_de_funcoes(client):
    h_owner, _ = _registrar_owner(client, "owner.onda0.c@boah.com.br")
    h_dir = _criar_usuario_role(client, h_owner, "Diretor", "dir.onda0@boah.com.br", "DIRETOR_APROVADOR")
    emps = client.get("/api/v2/empresas", headers=h_owner).json()["empresas"]
    emp_id = emps[0]["id"]

    hoje = date.today().isoformat()
    venc = (date.today() + timedelta(days=20)).isoformat()

    # 1. Diretor cria título de R$ 1.000 -> não pode auto-aprovar pois existe outro aprovador (OWNER)
    c1 = client.post(
        "/api/v2/titulos",
        headers=h_dir,
        json={
            "empresa_id": emp_id,
            "tipo_documento": "NFSE",
            "numero_documento": "NF-SOD-1",
            "favorecido_nome": "PRESTADOR SOD LTDA",
            "favorecido_doc": "11222333000181",
            "dt_emissao": hoje,
            "dt_vencimento": venc,
            "valor_bruto": "1000.00",
        },
    )
    assert c1.status_code == 201, c1.text
    tid1 = c1.json()["id"]

    a_self = client.post(f"/api/v2/titulos/{tid1}/aprovar", headers=h_dir, json={"canal": "WEB"})
    assert a_self.status_code == 403, a_self.text
    assert "SEGREGACAO_FUNCOES" in a_self.json()["detail"]

    # Owner aprova o título criado pelo Diretor -> OK
    a_ok = client.post(f"/api/v2/titulos/{tid1}/aprovar", headers=h_owner, json={"canal": "WEB"})
    assert a_ok.status_code == 200, a_ok.text

    # 2. Owner cria título de R$ 65.000 (acima da alçada padrão de R$ 50.000 do Diretor)
    c2 = client.post(
        "/api/v2/titulos",
        headers=h_owner,
        json={
            "empresa_id": emp_id,
            "tipo_documento": "NFE",
            "numero_documento": "NF-ALCADA-65K",
            "favorecido_nome": "TECELAGEM GRANDE SA",
            "favorecido_doc": "11222333000181",
            "dt_emissao": hoje,
            "dt_vencimento": venc,
            "valor_bruto": "65000.00",
        },
    )
    assert c2.status_code == 201, c2.text
    tid2 = c2.json()["id"]

    a_dir_over = client.post(f"/api/v2/titulos/{tid2}/aprovar", headers=h_dir, json={"canal": "WEB"})
    assert a_dir_over.status_code == 403, a_dir_over.text
    assert "ALCADA_EXCEDIDA" in a_dir_over.json()["detail"]


def test_migrar_titulos_entre_workspaces_bpo(client):
    # Cria BPO owner + segundo workspace cliente BPO
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA MATRIZ",
            "cnpj": "10436619000105",
            "is_bpo_partner": True,
            "admin_nome": "Roberto BPO",
            "admin_email": "roberto.bpo.mig@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    h_a = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}
    ws_a = client.get("/api/v2/workspaces", headers=h_a).json()["workspaces"]
    tenant_a = ws_a[0]["tenant_id"]

    r_cli = client.post(
        "/api/v2/auth/register-tenant",
        headers=h_a,
        json={
            "nome_empresa": "OUTRO WORKSPACE",
            "cnpj": "11222333000181",
            "is_bpo_partner": False,
            "parent_bpo_tenant_id": tenant_a,
            "admin_nome": "Admin Outro",
            "admin_email": "outro.bpo.mig@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert r_cli.status_code == 201, r_cli.text
    tenant_b = r_cli.json()["tenant"]["id"]

    # Troca para workspace B e lança JOSEFA + JOAO
    sw_b = client.post("/api/v2/auth/switch-tenant", headers=h_a, json={"target_tenant_id": tenant_b})
    assert sw_b.status_code == 200, sw_b.text
    h_b = {"Authorization": f"Bearer {sw_b.json()['access_token']}"}

    hoje = date.today().isoformat()
    venc = (date.today() + timedelta(days=1)).isoformat()
    r_jos = client.post(
        "/api/v2/erp/gravar-documento",
        headers=h_b,
        json={
            "tipo_doc": "RECIBO",
            "numero_doc": "REC-JOSEFA",
            "favorecido": "JOSEFA TESTE",
            "cnpj": "",
            "data_emissao": hoje,
            "vencimento": venc,
            "valor_bruto": 350.00,
            "forma_pgto": "PIX",
        },
    )
    assert r_jos.status_code == 200, r_jos.text
    id_josefa = r_jos.json()["nota_id"]

    r_joao = client.post(
        "/api/v2/erp/gravar-documento",
        headers=h_b,
        json={
            "tipo_doc": "RECIBO",
            "numero_doc": "REC-JOAO",
            "favorecido": "JOAO TESTE",
            "cnpj": "",
            "data_emissao": hoje,
            "vencimento": venc,
            "valor_bruto": 200.00,
            "forma_pgto": "PIX",
        },
    )
    assert r_joao.status_code == 200, r_joao.text

    # Migra SOMENTE JOSEFA do workspace B para workspace A (LALUA)
    mig = client.post(
        "/api/v2/erp/titulos/migrar-workspace",
        headers=h_b,
        json={"titulo_ids": [f"NOTA_{id_josefa}"], "destino_tenant_id": tenant_a},
    )
    assert mig.status_code == 200, mig.text
    assert mig.json()["qtd_migrados"] == 1

    # Workspace B ainda tem JOAO e não tem mais JOSEFA
    tits_b = [t["favorecido"] for t in client.get("/api/v2/erp/titulos", headers=h_b).json()["titulos"]]
    assert "JOAO TESTE" in tits_b
    assert "JOSEFA TESTE" not in tits_b

    # Workspace A (LALUA) agora tem JOSEFA intacta
    tits_a = [t["favorecido"] for t in client.get("/api/v2/erp/titulos", headers=h_a).json()["titulos"]]
    assert "JOSEFA TESTE" in tits_a
