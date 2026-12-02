from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.api.v2.deps import registrar_audit_v2
from app.db.models import AuditLog
from app.db.session import get_engine, get_sessionmaker, set_rls_context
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
            "documento": "33000167000101",
        }


def test_conciliar_grupo_audit_log_nao_estoura_varchar_64(client):
    reg = _criar_tenant(client, "Empresa Conciliacao", "11.222.333/0001-81", "conc_grupo@empresa.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}

    tit_ids = []
    for idx in range(1, 4):
        r_tit = client.post(
            "/api/v2/titulos",
            headers=hdr,
            json={
                "empresa_id": reg["empresa_padrao_id"],
                "numero_documento": f"NF-GRP-{idx}",
                "favorecido_nome": f"Fornecedor {idx}",
                "dt_emissao": "2026-12-01",
                "dt_vencimento": "2026-12-10",
                "valor_bruto": "100.00",
            },
        )
        assert r_tit.status_code == 201, r_tit.text
        tit_ids.append(r_tit.json()["id"])

    r_conc = client.post(
        "/api/v2/erp/conciliar-grupo",
        headers=hdr,
        json={
            "titulo_ids": tit_ids,
            "extrato_valor": 300.00,
            "extrato_data": "2026-12-01",
        },
    )
    assert r_conc.status_code == 200, r_conc.text
    assert r_conc.json()["qtd_titulos"] == 3

    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        set_rls_context(db, reg["tenant"]["id"])
        log_grupo = (
            db.query(AuditLog)
            .filter(AuditLog.tenant_id == reg["tenant"]["id"], AuditLog.acao == "CONCILIAR_GRUPO_ERP")
            .first()
        )
        assert log_grupo is not None
        assert len(log_grupo.entidade_id) <= 64
        assert log_grupo.entidade_id == tit_ids[0]
        assert set(log_grupo.dados_depois["titulo_ids"]) == set(tit_ids)

        registrar_audit_v2(
            db,
            reg["tenant"]["id"],
            None,
            "ACAO_" + ("X" * 80),
            "ENT_" + ("Y" * 80),
            "ID_" + ("Z" * 100),
            ip="1.2.3.4",
        )
        db.commit()

        logs_todos = db.query(AuditLog).filter(AuditLog.tenant_id == reg["tenant"]["id"]).all()
        trunc_log = [l for l in logs_todos if l.acao.startswith("ACAO_")][0]
        assert len(trunc_log.acao) == 60
        assert len(trunc_log.entidade) == 60
        assert len(trunc_log.entidade_id) == 64
    finally:
        db.close()


def test_previsoes_lote_efetivar_permanece_na_lista_e_excluir(client):
    reg = _criar_tenant(client, "Empresa Previsao", "11.222.333/0001-81", "prev_erp@empresa.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}

    lote_payload = {
        "itens": [
            {
                "loteRecorrencia": "REC_ATELIE_01",
                "nome": "ALUGUEL ATELIE",
                "favorecido": "LAPA PATRIMONIAL LTDA",
                "cnpj": "38.265.141/0001-09",
                "mesRef": "12/2026",
                "vencimento": "2026-12-01",
                "valor": 14000.00,
                "tipoValor": "FIXO",
                "ccusto": "Administrativo / Diretoria",
                "obs": "Despesa Fixa Recorrente",
            },
            {
                "loteRecorrencia": "REC_ATELIE_01",
                "nome": "ALUGUEL ATELIE",
                "favorecido": "LAPA PATRIMONIAL LTDA",
                "cnpj": "38.265.141/0001-09",
                "mesRef": "01/2027",
                "vencimento": "2027-01-01",
                "valor": 14000.00,
                "tipoValor": "FIXO",
                "ccusto": "Administrativo / Diretoria",
                "obs": "Despesa Fixa Recorrente",
            },
            {
                "loteRecorrencia": "REC_ATELIE_01",
                "nome": "ALUGUEL ATELIE",
                "favorecido": "LAPA PATRIMONIAL LTDA",
                "cnpj": "38.265.141/0001-09",
                "mesRef": "02/2027",
                "vencimento": "2027-02-01",
                "valor": 14000.00,
                "tipoValor": "FIXO",
                "ccusto": "Administrativo / Diretoria",
                "obs": "Despesa Fixa Recorrente",
            },
        ]
    }
    r_lote = client.post("/api/v2/erp/previsoes/lote", headers=hdr, json=lote_payload)
    assert r_lote.status_code == 200, r_lote.text
    assert r_lote.json()["qtd"] == 3

    r_list = client.get("/api/v2/erp/previsoes", headers=hdr)
    assert r_list.status_code == 200, r_list.text
    itens = r_list.json()["previsoes"]
    assert len(itens) == 3
    assert all(p["status"] == "PREVISAO" for p in itens)
    assert itens[0]["favorecido"] == "LAPA PATRIMONIAL LTDA"
    assert itens[0]["cnpj"] == "38265141000109"

    prev_mes1_id = itens[0]["id"]
    r_ef = client.post(
        f"/api/v2/erp/previsoes/{prev_mes1_id}/efetivar",
        headers=hdr,
        json={"valor_real": 14500.00, "titulo_id": "TIT_SIMULADO_01"},
    )
    assert r_ef.status_code == 200, r_ef.text
    assert r_ef.json()["status"] == "EFETIVADA"
    assert r_ef.json()["valor"] == 14500.00

    # Após efetivar, TODOS os 3 itens continuam na listagem e o mês 1 aparece como EFETIVADA
    r_after = client.get("/api/v2/erp/previsoes", headers=hdr)
    assert r_after.status_code == 200
    after_itens = r_after.json()["previsoes"]
    assert len(after_itens) == 3
    ef_row = [x for x in after_itens if x["id"] == prev_mes1_id][0]
    assert ef_row["status"] == "EFETIVADA"
    assert ef_row["valor"] == 14500.00
    assert ef_row["titulo_efetivado_id"] == "TIT_SIMULADO_01"
    assert sum(1 for x in after_itens if x["status"] == "PREVISAO") == 2

    # Excluir 1 item mantém os outros 2
    r_del = client.delete(f"/api/v2/erp/previsoes/{itens[1]['id']}", headers=hdr)
    assert r_del.status_code == 200
    r_final = client.get("/api/v2/erp/previsoes", headers=hdr)
    assert len(r_final.json()["previsoes"]) == 2


def test_excluir_titulos_em_lote_com_isolamento_tenant(client):
    reg_a = _criar_tenant(client, "Lote Exclui A", "11.222.333/0001-81", "lote_a@empresa.com.br")
    reg_b = _criar_tenant(client, "Lote Exclui B", "45.997.418/0001-53", "lote_b@empresa.com.br")
    hdr_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
    hdr_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

    ids_a = []
    for idx in range(1, 4):
        r_tit = client.post(
            "/api/v2/titulos",
            headers=hdr_a,
            json={
                "empresa_id": reg_a["empresa_padrao_id"],
                "numero_documento": f"CTE-LOTE-{idx}",
                "favorecido_nome": "TEX COURIER S.A",
                "dt_emissao": "2026-12-01",
                "dt_vencimento": "2026-12-10",
                "valor_bruto": "25.00",
            },
        )
        assert r_tit.status_code == 201, r_tit.text
        ids_a.append(r_tit.json()["id"])

    # Tenant B tenta excluir títulos do Tenant A -> nada é excluído
    r_b = client.post("/api/v2/erp/titulos/excluir-lote", headers=hdr_b, json={"ids": ids_a[:2]})
    assert r_b.status_code == 200, r_b.text
    assert r_b.json()["excluidos"] == 0
    assert r_b.json()["nao_encontrados"] == 2

    r_list_before = client.get("/api/v2/erp/titulos", headers=hdr_a)
    assert r_list_before.status_code == 200
    assert r_list_before.json()["total"] == 3

    # Tenant A exclui 2 títulos em lote (aceita tanto UUID puro quanto prefixo NOTA_) -> resta apenas o 3º
    r_a = client.post(
        "/api/v2/erp/titulos/excluir-lote",
        headers=hdr_a,
        json={"ids": [f"NOTA_{ids_a[0]}", ids_a[1]]},
    )
    assert r_a.status_code == 200, r_a.text
    assert r_a.json()["excluidos"] == 2
    assert r_a.json()["nao_encontrados"] == 0

    r_list_after = client.get("/api/v2/erp/titulos", headers=hdr_a)
    assert r_list_after.status_code == 200
    assert r_list_after.json()["total"] == 1
    assert r_list_after.json()["titulos"][0]["id"] == f"NOTA_{ids_a[2]}"

    # Lista vazia deve retornar 400
    r_empty = client.post("/api/v2/erp/titulos/excluir-lote", headers=hdr_a, json={"ids": []})
    assert r_empty.status_code == 400


def test_erp_titulos_retorna_rateios_categorizados(client):
    reg = _criar_tenant(client, "Empresa Rateio", "11.222.333/0001-81", "rateio@empresa.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}

    # Caso 1: Modal de Rateio via POST /api/v2/erp/gravar-documento
    r_doc = client.post(
        "/api/v2/erp/gravar-documento",
        headers=hdr,
        json={
            "tipo_doc": "CONTRATO",
            "numero_doc": "LOC-2026-12",
            "favorecido": "CONSORCIO NACIGUAT SHOP BAHIA",
            "cnpj": "11.222.333/0001-81",
            "data_emissao": "2026-12-01",
            "vencimento": "2026-12-01",
            "valor_bruto": 15140.45,
            "ccusto": "Administrativo / Diretoria",
            "rateios": [
                {"loja": "Matriz / Geral", "categoria": "21102 - Condominio", "rubrica": "Condominio", "valor": 8000.00},
                {"loja": "Matriz / Geral", "categoria": "21104 - Energia Eletrica", "rubrica": "Energia", "valor": 5140.45},
                {"loja": "Matriz / Geral", "categoria": "21106 - Fundo De Promoção/Reserva", "rubrica": "FPP", "valor": 2000.00},
            ],
        },
    )
    assert r_doc.status_code == 200, r_doc.text
    assert r_doc.json()["rateios_gravados"] == 3

    # Caso 2: Central SaaS v2 via POST /api/v2/titulos + POST /api/v2/titulos/{id}/rateios (sem plano_conta_id)
    r_tit2 = client.post(
        "/api/v2/titulos",
        headers=hdr,
        json={
            "empresa_id": reg["empresa_padrao_id"],
            "numero_documento": "BOL-SHOP-02",
            "favorecido_nome": "SHOPPING BARRA",
            "dt_emissao": "2026-12-01",
            "dt_vencimento": "2026-12-05",
            "valor_bruto": "1000.00",
        },
    )
    assert r_tit2.status_code == 201, r_tit2.text
    tit2_id = r_tit2.json()["id"]

    r_rat2 = client.post(
        f"/api/v2/titulos/{tit2_id}/rateios",
        headers=hdr,
        json={
            "itens": [
                {"rubrica": "CONDOMINIO", "valor": "600.00"},
                {"rubrica": "ENERGIA", "valor": "400.00"},
            ]
        },
    )
    assert r_rat2.status_code == 200, r_rat2.text

    r_list = client.get("/api/v2/erp/titulos", headers=hdr)
    assert r_list.status_code == 200, r_list.text
    tits = r_list.json()["titulos"]

    t1 = next(x for x in tits if x["numero_doc"] == "LOC-2026-12")
    assert t1["rateios_count"] == 3
    assert len(t1["rateios"]) == 3
    cats_t1 = [r["categoria"] for r in t1["rateios"]]
    assert "21102 - Condominio" in cats_t1
    assert "21104 - Energia Eletrica" in cats_t1
    assert "21106 - Fundo De Promoção/Reserva" in cats_t1
    assert round(sum(r["valor"] for r in t1["rateios"]), 2) == 15140.45

    t2 = next(x for x in tits if x["numero_doc"] == "BOL-SHOP-02")
    assert t2["rateios_count"] == 2
    assert len(t2["rateios"]) == 2
    cats_t2 = [r["categoria"] for r in t2["rateios"]]
    assert "21102 - Condominio" in cats_t2
    assert "21104 - Energia Eletrica" in cats_t2


def test_gfd_rescisorio_individual_agrupado_por_colaborador(client):
    reg = _criar_tenant(client, "Empresa GFD Resc", "11.222.333/0001-81", "gfdresc@empresa.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    pix_emv_rescisorio = (
        "00020101021226890014br.gov.bcb.pix2567qrcodepix.caixa.gov.br/qr/v2/cobv/"
        "gfd-rescisorio-9f8e7d6c5b4a321098765432152040000530398654071845.675802BR"
        "5925CAIXA ECONOMICA FEDERAL  6008BRASILIA62070503***6304A1B2"
    )
    assert len(pix_emv_rescisorio) > 180

    r_doc = client.post(
        "/api/v2/erp/gravar-documento",
        headers=hdr,
        json={
            "tipo_doc": "GFD",
            "numero_doc": "GFD-RES-2026-12",
            "favorecido": "CAIXA ECONOMICA FEDERAL - FGTS DIGITAL",
            "cnpj": "00.360.305/0001-04",
            "data_emissao": "2026-12-01",
            "vencimento": "2026-12-10",
            "valor_bruto": 1845.67,
            "ccusto": "21411 - Multa de FGTS",
            "solicitante": "RH",
            "forma_pgto": "PIX QR Code / Copia e Cola",
            "pix_chave": pix_emv_rescisorio,
            "dados_banco": pix_emv_rescisorio,
            "descricao": "GFD Rescisório [Colab: MARIA SILVA SANTOS]",
            "itens": [
                {
                    "numero_item": 1,
                    "codigo_produto": "12345678909",
                    "descricao": "MARIA SILVA SANTOS",
                    "ncm": "Boah - Barra",
                    "cfop": "",
                    "unidade": "FOLHA_COLAB",
                    "quantidade": 1,
                    "valor_unitario": 1845.67,
                    "valor_total": 1845.67,
                }
            ],
        },
    )
    assert r_doc.status_code == 200, r_doc.text
    assert r_doc.json()["itens_gravados"] == 1

    r_list = client.get("/api/v2/erp/titulos", headers=hdr)
    assert r_list.status_code == 200, r_list.text
    t_gfd = next(x for x in r_list.json()["titulos"] if x["numero_doc"] == "GFD-RES-2026-12")
    assert t_gfd["tipo_doc"] == "GFD"
    assert t_gfd["forma_pgto"] == "PIX QR CODE / COPIA E COLA"
    assert t_gfd["pix_chave"] == pix_emv_rescisorio
    assert len(t_gfd["itens"]) == 1
    it = t_gfd["itens"][0]
    assert it["unidade"] == "FOLHA_COLAB"
    assert it["descricao"] == "MARIA SILVA SANTOS"
    assert it["codigo"] == "12345678909"
    assert it["ncm"] == "Boah - Barra"
    assert round(it["valor_total"], 2) == 1845.67


def test_gfd_a_recolher_lote_rateio_colaboradores(client):
    reg = _criar_tenant(client, "Empresa GFD Mensal", "45.997.418/0001-53", "gfdmensal@empresa.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    pix_emv_mensal = (
        "00020101021226910014br.gov.bcb.pix2569qrcodepix.caixa.gov.br/qr/v2/cobv/"
        "gfd-arecolher-11223344556677889900aabbccdd5204000053039865406730.755802BR"
        "5925CAIXA ECONOMICA FEDERAL  6008BRASILIA62070503***6304C3D4"
    )
    assert len(pix_emv_mensal) > 180

    r_lote = client.post(
        "/api/v2/erp/pessoal/gravar-lotes",
        headers=hdr,
        json={
            "lotes": [
                {
                    "filial": "Rateio Multi-Filial",
                    "ccusto": "Rateio Multi-Filial",
                    "categoria": "21406 - FGTS",
                    "favorecido": "CAIXA ECONOMICA FEDERAL - FGTS DIGITAL",
                    "pix_chave": pix_emv_mensal,
                    "numero_doc": "GFD-2026-11",
                    "vencimento": "2026-12-20",
                    "forma_pgto": "PIX QR Code / Copia e Cola",
                    "colaboradores": [
                        {"nome": "JOAO PEREIRA LIMA", "cpf": "111.222.333-44", "filial": "Boah - Matriz", "valor": 320.50},
                        {"nome": "ANA COSTA SOUZA", "cpf": "555.666.777-88", "filial": "Boah - Barra", "valor": 410.25},
                    ],
                }
            ]
        },
    )
    assert r_lote.status_code == 200, r_lote.text
    assert r_lote.json()["lotes_criados"] == 1

    r_list = client.get("/api/v2/erp/titulos", headers=hdr)
    assert r_list.status_code == 200, r_list.text
    t_gfd = next(x for x in r_list.json()["titulos"] if x["numero_doc"] == "GFD-2026-11")
    assert t_gfd["tipo_doc"] == "GFD"
    assert t_gfd["forma_pgto"] == "PIX QR CODE / COPIA E COLA"
    assert t_gfd["pix_chave"] == pix_emv_mensal
    assert len(t_gfd["itens"]) == 2
    nomes = {it["descricao"]: round(it["valor_total"], 2) for it in t_gfd["itens"]}
    assert nomes == {"JOAO PEREIRA LIMA": 320.50, "ANA COSTA SOUZA": 410.25}
    assert t_gfd["rateios_count"] == 2
    assert round(sum(r["valor"] for r in t_gfd["rateios"]), 2) == 730.75
