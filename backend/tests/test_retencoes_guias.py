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


def test_api_lancar_encargos_folha_gfd_consignado_e_dctfweb_reais(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA ENCARGOS FOLHA TEST",
            "cnpj": "11222333000181",
            "is_bpo_partner": False,
            "admin_nome": "Roberto DP",
            "admin_email": "roberto.dp@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Valores reais das fotos do pacote 11/2026 (vencimento 18/12/2026)
    payload = {
        "guias": [
            {
                "tipo_guia": "GFD",
                "competencia": "11/2026",
                "dt_vencimento": "2026-12-18",
                "numero_documento": "0126121479868640-0",
                "forma_pgto": "PIX",
                "pix_chave": "00020101021226960014br.gov.bcb.pix",
                "valor_total": 18444.44,
                "descricao": "GFD FGTS Digital 11/2026 (FGTS 12.641,31 + Consignado 5.803,13)",
                "observacao": "Consignado 7 colaboradores",
                "rateios": [
                    {"unidade_nome": "Boah - Matriz", "rubrica": "FGTS", "plano_codigo": "21404", "valor": 2481.38},
                    {"unidade_nome": "Demais Lojas", "rubrica": "FGTS", "plano_codigo": "21404", "valor": 10159.93},
                    {"unidade_nome": "Boah - Matriz", "rubrica": "CONSIGNADO", "plano_codigo": "21401", "valor": 5803.13, "observacao": "Consignado 7 colaboradores"},
                ],
            },
            {
                "tipo_guia": "DCTFWEB",
                "competencia": "11/2026",
                "dt_vencimento": "2026-12-18",
                "numero_documento": "07.16.26348.2861085-5",
                "numero_recibo": "50000564038343",
                "forma_pgto": "GUIA",
                "cod_barras": "858000004734391303852634520716263480286108550834",
                "valor_total": 47339.13,
                "descricao": "DARF DCTFWeb 11/2026 (INSS+Terceiros 44.197,90 + IRRF 0561 3.141,23)",
                "rateios": [
                    {"unidade_nome": "Boah - Matriz", "rubrica": "INSS", "plano_codigo": "21405", "valor": 9648.44},
                    {"unidade_nome": "Demais Lojas", "rubrica": "INSS", "plano_codigo": "21405", "valor": 34549.46},
                    {"unidade_nome": "Boah - Matriz", "rubrica": "IRRF_FOLHA", "plano_codigo": "21406", "valor": 3141.23},
                ],
            },
        ]
    }
    resp = client.post("/api/v2/retencoes/lancar-encargos-folha", headers=headers, json=payload)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert len(data["lancados"]) == 2
    assert data["lancados"][0]["qtd_rateios"] == 3
    assert data["lancados"][1]["qtd_rateios"] == 3

    # Trava anti-duplicidade
    resp_dup = client.post("/api/v2/retencoes/lancar-encargos-folha", headers=headers, json=payload)
    assert resp_dup.status_code == 200
    assert len(resp_dup.json()["lancados"]) == 0
    assert len(resp_dup.json()["duplicados"]) == 2


def test_nfse_parcelada_retencoes_proporcionais_liquidas_e_edicao(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA Retencoes Parcelas",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Fiscal",
            "admin_email": "roberto.retparc@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1) Padrão PROPORCIONAL: NF R$ 3.000,00 com R$ 184,50 de retenção em 3x de R$ 1.000,00
    r1 = client.post(
        "/api/v2/erp/gravar-documento",
        headers=hdr,
        json={
            "tipo_doc": "NFSE",
            "numero_doc": "9001",
            "favorecido": "CONSULTORIA MODA LTDA",
            "cnpj": "47292795000112",
            "data_emissao": "2026-12-21",
            "vencimento": "2026-12-30",
            "valor_bruto": 3000.00,
            "impostos": [
                {"tipo": "IRRF", "aliquota": 1.5, "valor": 45.00, "dt_venc_imp": "2027-01-20"},
                {"tipo": "CSRF", "aliquota": 4.65, "valor": 139.50, "dt_venc_imp": "2027-01-20"},
            ],
            "parcelas": [
                {"numero": "1", "vencimento": "2026-12-30", "valor": 1000.00},
                {"numero": "2", "vencimento": "2027-01-30", "valor": 1000.00},
                {"numero": "3", "vencimento": "2027-02-28", "valor": 1000.00},
            ],
        },
    )
    assert r1.status_code == 200, r1.text
    tits = client.get("/api/v2/erp/titulos", headers=hdr).json()["titulos"]
    notas_9001 = [t for t in tits if t.get("origem") == "NOTA" and str(t.get("numero_doc") or "").startswith("9001")]
    assert len(notas_9001) == 3
    for t in notas_9001:
        assert t["valor_bruto"] == 1000.00
        assert t["valor"] == 938.50
        assert t["total_retencoes"] == 61.50
        assert len(t["impostos"]) == 2

    # 2) Auto-detecção PARCELAS_JA_LIQUIDAS: parcelas já digitadas pelo líquido (938,50) não sofrem dupla dedução
    r2 = client.post(
        "/api/v2/erp/gravar-documento",
        headers=hdr,
        json={
            "tipo_doc": "NFSE",
            "numero_doc": "9002",
            "favorecido": "CONSULTORIA MODA LTDA",
            "cnpj": "47292795000112",
            "data_emissao": "2026-12-21",
            "vencimento": "2026-12-30",
            "valor_bruto": 3000.00,
            "impostos": [
                {"tipo": "IRRF", "aliquota": 1.5, "valor": 45.00, "dt_venc_imp": "2027-01-20"},
                {"tipo": "CSRF", "aliquota": 4.65, "valor": 139.50, "dt_venc_imp": "2027-01-20"},
            ],
            "parcelas": [
                {"numero": "1", "vencimento": "2026-12-30", "valor": 938.50},
                {"numero": "2", "vencimento": "2027-01-30", "valor": 938.50},
                {"numero": "3", "vencimento": "2027-02-28", "valor": 938.50},
            ],
        },
    )
    assert r2.status_code == 200, r2.text
    tits2 = client.get("/api/v2/erp/titulos", headers=hdr).json()["titulos"]
    notas_9002 = [t for t in tits2 if t.get("origem") == "NOTA" and str(t.get("numero_doc") or "").startswith("9002")]
    assert len(notas_9002) == 3
    for t in notas_9002:
        assert t["valor"] == 938.50
        assert t["valor_bruto"] == 1000.00
        assert t["total_retencoes"] == 61.50

    # 3) Edição das retenções na 1ª parcela: remove CSRF e mantém apenas IRRF R$ 15,00 -> líquido vira R$ 985,00
    p1 = next(t for t in notas_9001 if "(1/3)" in t["numero_doc"])
    r_ed = client.post(
        f"/api/v2/erp/titulos/{p1['id']}/editar",
        headers=hdr,
        json={
            "valor": 1000.00,
            "impostos": [
                {"tipo": "IRRF", "aliquota": 1.5, "valor": 15.00, "dt_venc_imp": "2027-01-20"},
            ],
        },
    )
    assert r_ed.status_code == 200, r_ed.text
    d_ed = r_ed.json()
    assert d_ed["valor_bruto"] == 1000.00
    assert d_ed["valor_liquido"] == 985.00
    assert d_ed["total_retencoes"] == 15.00
    assert len(d_ed["impostos"]) == 1
    assert d_ed["impostos"][0]["tipo"] == "IRRF"
