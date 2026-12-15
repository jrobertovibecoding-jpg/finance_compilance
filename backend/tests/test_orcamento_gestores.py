from __future__ import annotations

from app.core import orcamento_engine as orc_core


def test_classificacao_9_gestores_boah():
    # Compras vs Gerente de Produção (split do grupo 121)
    c_tecido = orc_core.classificar_gestor_orcamento("12101", "Tecido")
    assert c_tecido["gestor_area"] == "Compras"
    assert c_tecido["grupo_codigo"] == "121"
    assert c_tecido["tipo_despesa"] == "VARIAVEL"

    c_corte = orc_core.classificar_gestor_orcamento("12109", "Prestação de Serviço - Corte")
    assert c_corte["gestor_area"] == "Gerente de Produção"
    assert c_corte["grupo_codigo"] == "121P"
    assert c_corte["tipo_despesa"] == "VARIAVEL"

    c_fac = orc_core.classificar_gestor_orcamento("12110", "Faccionista - Conserto")
    assert c_fac["gestor_area"] == "Gerente de Produção"
    assert c_fac["grupo_codigo"] == "121P"

    # Demais 7 gestores
    assert orc_core.classificar_gestor_orcamento("11101", "Amostra")["gestor_area"] == "Coordenação de Estilo"
    assert orc_core.classificar_gestor_orcamento("11201", "Manutenção Máquinas")["gestor_area"] == "Gerente de Produção"
    assert orc_core.classificar_gestor_orcamento("21701", "Tráfego Pago")["gestor_area"] == "Coordenação de Marketing"
    assert orc_core.classificar_gestor_orcamento("21801", "Endomarketing")["gestor_area"] == "Coordenação de Marketing"
    assert orc_core.classificar_gestor_orcamento("22201", "Comissão E-commerce")["gestor_area"] == "Coordenadora de E-commerce"
    assert orc_core.classificar_gestor_orcamento("21301", "Frete Logística")["gestor_area"] == "Planejamento"
    assert orc_core.classificar_gestor_orcamento("22401", "Reforma Loja")["gestor_area"] == "Diretoria"
    assert orc_core.classificar_gestor_orcamento("22501", "Retirada Sócios")["gestor_area"] == "Diretoria"
    assert orc_core.classificar_gestor_orcamento("22101", "Comissão Lojas")["gestor_area"] == "Supervisão de Lojas"
    assert orc_core.classificar_gestor_orcamento("21401", "Salários")["gestor_area"] == "Administrativo/Financeiro"
    assert orc_core.classificar_gestor_orcamento("21101", "Honorários")["gestor_area"] == "Administrativo/Financeiro"


def test_fluxo_completo_orcamento_gestores_e_excel(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH ORCAMENTO TEST",
            "cnpj": "11222333000181",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Gestor",
            "admin_email": "roberto.orc@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    emps = client.get("/api/v2/empresas", headers=headers)
    assert emps.status_code == 200
    emp_id = emps.json()["empresas"][0]["id"]

    pcs_resp = client.get("/api/v2/plano-contas", headers=headers)
    assert pcs_resp.status_code == 200
    pcs_by_cod = {str(p["codigo"]): p["id"] for p in pcs_resp.json().get("contas", [])}

    def _obter_ou_criar_pc(codigo: str, nome: str, dre_grupo: str) -> str:
        if codigo in pcs_by_cod:
            return pcs_by_cod[codigo]
        r = client.post(
            "/api/v2/plano-contas",
            headers=headers,
            json={"codigo": codigo, "nome": nome, "macro_grupo": dre_grupo, "dre_grupo": dre_grupo},
        )
        assert r.status_code in (200, 201), r.text
        return r.json()["plano_conta"]["id"]

    pc_tecido = _obter_ou_criar_pc("12101", "Tecido", "CMV")
    pc_corte = _obter_ou_criar_pc("12109", "Prestação de Serviço - Corte", "CMV")
    pc_mkt = _obter_ou_criar_pc("21701", "Tráfego Pago", "MARKETING")

    def _lancar(pc_id: str, doc: str, valor: float, dt_venc: str, pago: bool):
        r = client.post(
            "/api/v2/titulos",
            headers=headers,
            json={
                "empresa_id": emp_id,
                "plano_conta_id": pc_id,
                "tipo_movimento": "PAGAR",
                "tipo_documento": "NFSE",
                "numero_documento": doc,
                "favorecido_nome": f"Fornecedor {doc}",
                "dt_emissao": dt_venc,
                "dt_vencimento": dt_venc,
                "valor_bruto": valor,
                "valor_liquido": valor,
                "forma_pgto": "BOLETO",
                "descricao": f"Lancamento {doc}",
            },
        )
        assert r.status_code in (200, 201), r.text
        body = r.json()
        tid = body["id"] if "id" in body else body["titulo"]["id"]
        if pago:
            bx = client.post(
                f"/api/v2/erp/titulos/{tid}/baixa",
                headers=headers,
                json={"data_baixa": dt_venc, "valor_pago": valor},
            )
            assert bx.status_code == 200, bx.text

    # 1. Seed das 18 metas padrão BOAH
    seed = client.post("/api/v2/orcamento/seed-padrao", headers=headers, json={"ano": 2026, "sobrescrever": False})
    assert seed.status_code == 200, seed.text
    assert seed.json()["criados"] == len(orc_core.ORCAMENTO_METAS_PADRAO_BOAH)

    # 2. Customizar meta mensal de Marketing (217) para R$ 35.000,00
    meta_r = client.post(
        "/api/v2/orcamento/metas",
        headers=headers,
        json={
            "ano": 2026,
            "gestor_area": "Coordenação de Marketing",
            "grupo_codigo": "217",
            "grupo_nome": "217 - Despesa Fixa - Marketing",
            "tipo_despesa": "FIXA",
            "orcamento_mensal": 35000.00,
        },
    )
    assert meta_r.status_code == 200, meta_r.text
    assert meta_r.json()["meta"]["orcamento_mensal"] == 35000.0

    # 3. Lançar títulos pagos e em aberto em Dez/2026
    _lancar(pc_tecido, "TEC-01", 50000.00, "2026-12-10", pago=True)
    _lancar(pc_tecido, "TEC-02", 25000.00, "2026-12-20", pago=False)
    _lancar(pc_corte, "CRT-01", 12000.00, "2026-12-15", pago=True)
    _lancar(pc_mkt, "MKT-01", 10000.00, "2026-12-12", pago=True)
    _lancar(pc_mkt, "MKT-02", 8000.00, "2026-12-28", pago=False)

    # 4. Consultar painel da Coordenação de Marketing
    pm = client.get(
        "/api/v2/orcamento/painel?ano=2026&mes=12&modo=PREVISTO&gestor=Coordena%C3%A7%C3%A3o+de+Marketing",
        headers=headers,
    )
    assert pm.status_code == 200, pm.text
    orc = pm.json()["orcamento"]
    assert orc["tem_metas"] is True
    assert len(orc["gestores"]) == 10
    p_mkt = orc["painel"]
    assert p_mkt["gestor"] == "Coordenação de Marketing"
    # Fixas Dez: Orçado = 35000 + 2523.31 (218), Previsto = 18000, Realizado = 10000
    assert round(p_mkt["mes"]["fixas"]["orcado"], 2) == 37523.31
    assert round(p_mkt["mes"]["fixas"]["previsto"], 2) == 18000.00
    assert round(p_mkt["mes"]["fixas"]["realizado"], 2) == 10000.00

    # 5. Consultar Compras vs Gerente de Produção (split do 121)
    pc_resp = client.get("/api/v2/orcamento/painel?ano=2026&mes=12&modo=PREVISTO&gestor=Compras", headers=headers)
    assert pc_resp.status_code == 200
    p_comp = pc_resp.json()["orcamento"]["painel"]
    assert round(p_comp["mes"]["variaveis"]["previsto"], 2) == 75000.00
    assert round(p_comp["mes"]["variaveis"]["realizado"], 2) == 50000.00

    pp_resp = client.get(
        "/api/v2/orcamento/painel?ano=2026&mes=12&modo=PREVISTO&gestor=Gerente+de+Produ%C3%A7%C3%A3o",
        headers=headers,
    )
    assert pp_resp.status_code == 200
    p_prod = pp_resp.json()["orcamento"]["painel"]
    assert round(p_prod["mes"]["variaveis"]["previsto"], 2) == 12000.00
    assert round(p_prod["mes"]["variaveis"]["realizado"], 2) == 12000.00

    # 6. Drill-Down em Marketing Dez/2026 (Previsto = 2 itens, Realizado = 1 item)
    dd_prev = client.get(
        "/api/v2/orcamento/drilldown?ano=2026&mes=12&gestor=Coordena%C3%A7%C3%A3o+de+Marketing&grupo_codigo=217&modo=PREVISTO",
        headers=headers,
    )
    assert dd_prev.status_code == 200
    assert len(dd_prev.json()["itens"]) == 2
    assert dd_prev.json()["total"] == 18000.0

    dd_real = client.get(
        "/api/v2/orcamento/drilldown?ano=2026&mes=12&gestor=Coordena%C3%A7%C3%A3o+de+Marketing&grupo_codigo=217&modo=REALIZADO",
        headers=headers,
    )
    assert dd_real.status_code == 200
    assert len(dd_real.json()["itens"]) == 1
    assert dd_real.json()["total"] == 10000.0

    # 7. Exportação Excel (.xlsx)
    xls = client.get("/api/v2/orcamento/exportar-xlsx?ano=2026&mes=12&modo=PREVISTO", headers=headers)
    assert xls.status_code == 200, xls.text
    assert xls.content[:2] == b"PK"
