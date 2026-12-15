from __future__ import annotations

from app.core.darf_retencoes import associar_guia_a_retencoes, parse_guia_retencao_texto


def test_parse_darf_senda_5952_e_1708_reais():
    txt_5952 = """
    Documento de Arrecadação de Receitas Federais
    10.436.619/0001-05 LALUA COMERCIO DE MODAS LTDA
    Período de Apuração: novembro/2026 Data de Vencimento: 18/12/2026
    Número do Documento: 07.16.26348.2836951-1
    Nº Recibo Declaração: 50000564038343 Valor Total do Documento 129,88
    5952 RET DE CONTRIBUICOES PAGT PJ A PJ DE DIR PRIV 129,88 129,88
    PA:11/2026 Vencimento:18/12/2026
    85890000001 8 29880385263 4 52071626348 0 28369511672 5
    """
    g1 = parse_guia_retencao_texto(txt_5952, "DARF_5952.pdf")
    assert g1["codigo_receita"] == "5952"
    assert g1["periodo_apuracao"] == "2026-11"
    assert g1["dt_vencimento"] == "2026-12-18"
    assert g1["numero_documento"] == "07.16.26348.2836951-1"
    assert g1["numero_recibo"] == "50000564038343"
    assert g1["valor_total"] == 129.88
    assert g1["linha_digitavel"] == "858900000018298803852634520716263480283695116725"

    txt_1708 = """
    Documento de Arrecadação de Receitas Federais
    10.436.619/0001-05 LALUA COMERCIO DE MODAS LTDA
    novembro/2026 18/12/2026 07.16.26348.2835458-1
    Nº Recibo Declaração: 50000564038343 Valor Total do Documento 41,90
    1708 IRRF - REMUNER SERV PRESTADOS POR PJ 41,90 41,90
    PA:11/2026 Vencimento:18/12/2026
    85860000000 4 41900385263 2 52071626348 0 28354581824 4
    """
    g2 = parse_guia_retencao_texto(txt_1708, "DARF_1708.pdf")
    assert g2["codigo_receita"] == "1708"
    assert g2["periodo_apuracao"] == "2026-11"
    assert g2["dt_vencimento"] == "2026-12-18"
    assert g2["numero_documento"] == "07.16.26348.2835458-1"
    assert g2["valor_total"] == 41.90
    assert g2["linha_digitavel"] == "858600000004419003852632520716263480283545818244"

    # Simula as retenções provisionadas da NF 5929 (Pires Pinheiro Advocacia - R$ 2.793,09)
    retencoes_abertas = [
        {"retencao_id": "r1", "titulo_id": "t5929", "numero_documento": "5929", "favorecido": "PIRES PINHEIRO ADVOCACIA", "competencia": "2026-11", "tipo": "IRRF", "valor": 41.90},
        {"retencao_id": "r2", "titulo_id": "t5929", "numero_documento": "5929", "favorecido": "PIRES PINHEIRO ADVOCACIA", "competencia": "2026-11", "tipo": "PIS", "valor": 18.16},
        {"retencao_id": "r3", "titulo_id": "t5929", "numero_documento": "5929", "favorecido": "PIRES PINHEIRO ADVOCACIA", "competencia": "2026-11", "tipo": "COFINS", "valor": 83.79},
        {"retencao_id": "r4", "titulo_id": "t5929", "numero_documento": "5929", "favorecido": "PIRES PINHEIRO ADVOCACIA", "competencia": "2026-11", "tipo": "CSLL", "valor": 27.93},
    ]

    m5952 = associar_guia_a_retencoes(g1, retencoes_abertas)
    assert m5952["status_match"] == "EXATO"
    assert len(m5952["retencoes_vinculadas"]) == 3  # PIS + COFINS + CSLL = 129.88
    assert m5952["soma_vinculada"] == 129.88

    m1708 = associar_guia_a_retencoes(g2, retencoes_abertas)
    assert m1708["status_match"] == "EXATO"
    assert len(m1708["retencoes_vinculadas"]) == 1  # IRRF = 41.90
    assert m1708["soma_vinculada"] == 41.90


def test_api_confirmar_associacao_guias_e_antiduplicidade(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA RETENCOES TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Fiscal",
            "admin_email": "roberto.ret@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    payload = {
        "guias": [
            {
                "codigo_receita": "5952",
                "denominacao": "RET DE CONTRIBUICOES PAGT PJ A PJ DE DIR PRIV",
                "tipo_guia": "DARF",
                "periodo_apuracao": "2026-11",
                "dt_vencimento": "2026-12-18",
                "numero_documento": "07.16.26348.2836951-1",
                "numero_recibo": "50000564038343",
                "linha_digitavel": "858900000018298803852634520716263480283695116725",
                "valor_total": 129.88,
                "retencao_ids": [],
            },
            {
                "codigo_receita": "1708",
                "denominacao": "IRRF - REMUNER SERV PRESTADOS POR PJ",
                "tipo_guia": "DARF",
                "periodo_apuracao": "2026-11",
                "dt_vencimento": "2026-12-18",
                "numero_documento": "07.16.26348.2835458-1",
                "numero_recibo": "50000564038343",
                "linha_digitavel": "858600000004419003852632520716263480283545818244",
                "valor_total": 41.90,
                "retencao_ids": [],
            },
        ]
    }
    r1 = client.post("/api/v2/retencoes/confirmar-associacao", headers=headers, json=payload)
    assert r1.status_code == 200, r1.text
    assert len(r1.json()["lancados"]) == 2
    assert len(r1.json()["duplicados"]) == 0

    # Reenvio idêntico deve bloquear duplicidade automaticamente
    r2 = client.post("/api/v2/retencoes/confirmar-associacao", headers=headers, json=payload)
    assert r2.status_code == 200, r2.text
    assert len(r2.json()["lancados"]) == 0
    assert len(r2.json()["duplicados"]) == 2
