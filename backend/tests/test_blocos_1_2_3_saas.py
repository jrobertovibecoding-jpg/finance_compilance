from datetime import date
import io
import json
import zipfile


def test_blocos_1_2_3_onboarding_orcamento_po_cartoes_lgpd(client):
    hoje = date.today()

    # Bloco 1: Catálogo público de segmentos + Self-Service Trial 14 dias
    r_tpl = client.get("/api/v2/auth/onboarding-templates")
    assert r_tpl.status_code == 200, r_tpl.text
    codigos_tpl = {t["codigo"] for t in r_tpl.json()["templates"]}
    assert {"MODA_VAREJO", "ECOMMERCE", "SERVICOS_BPO"}.issubset(codigos_tpl)

    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Loja Digital Exemplo LTDA",
            "cnpj": "11222333000181",
            "regime_tributario": "SIMPLES_NACIONAL",
            "admin_nome": "Ana Gestora",
            "admin_email": "ana.trial@lojadigital.com.br",
            "admin_senha": "SenhaForte@2026",
            "segmento_template": "ECOMMERCE",
            "iniciar_trial": True,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    body_reg = r_reg.json()
    assert body_reg["tenant"]["plano"] == "TRIAL"
    assert body_reg["tenant"]["status_assinatura"] == "TRIAL"
    assert body_reg["template_aplicado"] == "ECOMMERCE"
    headers = {"Authorization": f"Bearer {body_reg['access_token']}"}

    # Bloco 2: Controladoria Fechada — Orçamento × Comprometido (PO) × Realizado
    r_meta = client.post(
        "/api/v2/orcamento/metas",
        headers=headers,
        json={
            "ano": hoje.year,
            "gestor_area": "COMERCIAL",
            "grupo_codigo": "221",
            "grupo_nome": "Marketing e Comercial",
            "tipo_despesa": "VARIAVEL",
            "orcamento_mensal": 1000.00,
        },
    )
    assert r_meta.status_code == 200, r_meta.text

    r_po = client.post(
        "/api/v2/compras/pedidos",
        headers=headers,
        json={
            "fornecedor_nome": "AGENCIA MIDIA PERFORMANCE",
            "fornecedor_doc": "11222333000181",
            "descricao": "Campanha Tráfego Pago Mês",
            "valor_previsto": 1500.00,
            "dt_prevista_entrega": hoje.isoformat(),
        },
    )
    assert r_po.status_code == 201, r_po.text
    alerta = r_po.json()["alerta_orcamento"]
    assert alerta is not None
    assert alerta["estourou"] is True
    assert alerta["excesso"] == 500.0

    r_painel = client.get(
        f"/api/v2/orcamento/painel?ano={hoje.year}&mes={hoje.month}&modo=PREVISTO",
        headers=headers,
    )
    assert r_painel.status_code == 200, r_painel.text
    comp_po = r_painel.json()["orcamento"]["comprometido_po"]
    assert comp_po["mes_total"] == 1500.0
    assert comp_po["qtd_pedidos_abertos"] == 1
    assert comp_po["saldo_livre_mes"] == -500.0
    assert comp_po["estourou_orcamento"] is True

    # Bloco 3A: Auditoria MDR Cartões (Stone CSV) + Importação em Lote no Contas a Receber
    csv_stone = (
        "DATA_VENDA;NSU;BANDEIRA;MODALIDADE;PARCELAS;VALOR_BRUTO;VALOR_LIQUIDO\n"
        f"{hoje.strftime('%d/%m/%Y')};NSU001;VISA;DEBITO;1;1000,00;985,10\n"
        f"{hoje.strftime('%d/%m/%Y')};NSU002;MASTERCARD;CREDITO;1;1000,00;950,00\n"
    ).encode("utf-8")

    r_aud = client.post(
        "/api/v2/receber/auditar-cartoes",
        headers=headers,
        files={"arquivo": ("stone.csv", csv_stone, "text/csv")},
        data={
            "adquirente": "STONE",
            "taxa_debito": "1.49",
            "taxa_credito_avista": "2.79",
            "taxa_credito_2_6": "3.49",
            "taxa_credito_7_12": "3.99",
        },
    )
    assert r_aud.status_code == 200, r_aud.text
    aud = r_aud.json()
    assert aud["total_transacoes"] == 2
    assert aud["qtd_divergentes"] == 1  # NSU002 cobrou 5.00% vs 2.79% contratado -> R$ 22,10 a mais
    assert aud["prejuizo_divergencia_brl"] == 22.1

    r_imp = client.post(
        "/api/v2/receber/importar-cartoes-auditados",
        headers=headers,
        json={"adquirente": "STONE", "itens": aud["itens"]},
    )
    assert r_imp.status_code == 200, r_imp.text
    assert r_imp.json()["qtd_importados"] == 2
    assert r_imp.json()["total_liquido"] == 1935.1

    # Bloco 3B: Backup Portátil LGPD (.ZIP)
    r_zip = client.get("/api/v2/workspaces/backup-lgpd", headers=headers)
    assert r_zip.status_code == 200, r_zip.text
    assert "application/zip" in r_zip.headers.get("content-type", "")
    with zipfile.ZipFile(io.BytesIO(r_zip.content), "r") as zf:
        nomes = set(zf.namelist())
        assert {"manifest.json", "empresas.json", "titulos.json", "pedidos_compra.json", "audit_logs.json"}.issubset(nomes)
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert manifest["totais"]["titulos"] == 2
        assert manifest["totais"]["pedidos_compra"] == 1
