from app.core.cnab240_multibanco import (
    classificar_titulos_cnab,
    detectar_tipo_chave_pix,
    gerar_cnab240_multibanco,
    parse_dados_conta_bancaria,
)


def test_detectar_tipo_chave_pix_celulares_cpf_cnpj_email_evp_e_emv():
    # Celulares de 11 dígitos sem máscara (caso real R031229.REM)
    assert detectar_tipo_chave_pix("71992463980") == ("01", "+5571992463980")
    assert detectar_tipo_chave_pix("71987186483", forma_pgto="PIX") == ("01", "+5571987186483")
    assert detectar_tipo_chave_pix("71981836019") == ("01", "+5571981836019")
    assert detectar_tipo_chave_pix("(71) 99246-3980") == ("01", "+5571992463980")

    # CPF válido de 11 dígitos (Josefa - caso real R031229.REM)
    assert detectar_tipo_chave_pix("41189949504") == ("03", "41189949504")

    # CNPJ
    assert detectar_tipo_chave_pix("10.436.619/0001-05") == ("03", "10436619000105")

    # E-mail (preserva minúsculas)
    assert detectar_tipo_chave_pix("Financeiro@Empresa.com.br") == ("02", "financeiro@empresa.com.br")

    # EVP Aleatória (preserva minúsculas)
    assert detectar_tipo_chave_pix("550E8400-E29B-41D4-A716-446655440000") == (
        "04",
        "550e8400-e29b-41d4-a716-446655440000",
    )

    # Payload EMV QR Code Copia e Cola deve ser rejeitado (não é chave DICT)
    emv = "00020101021226830014br.gov.bcb.pix2561qr.pix.example/v2/abc1234567890"
    assert detectar_tipo_chave_pix(emv) == ("", "")


def test_gerar_cnab240_itau_sispag_pix_posicoes_oficiais():
    titulos = [
        {
            "id": "1",
            "numero_documento": "68349326",
            "fornecedor": "22.813.637 CELINAIDE CARLOS DE OLIVEIRA",
            "favorecido_doc": "22813637000130",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "2184.00",
            "forma_pgto": "PIX",
            "pix_chave": "71992463980",
        },
        {
            "id": "2",
            "numero_documento": "68025626",
            "fornecedor": "23.904.297 ZELANIA RAMOS DA COSTA",
            "favorecido_doc": "23904297000115",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "896.00",
            "forma_pgto": "PIX",
            "pix_chave": "71987186483",
        },
        {
            "id": "3",
            "numero_documento": "67027126",
            "fornecedor": "31.780.595 JOSEFA MARCELINA DO NASCIMENTO",
            "favorecido_doc": "31780595000179",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "1450.00",
            "forma_pgto": "PIX",
            "pix_chave": "41189949504",
        },
        {
            "id": "4",
            "numero_documento": "67995326",
            "fornecedor": "69.308.920 LEIDE FERREIRA DOS SANTOS",
            "favorecido_doc": "69308920000178",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "2240.00",
            "forma_pgto": "PIX",
            "pix_chave": "71981836019",
        },
        {
            "id": "5",
            "numero_documento": "99990001",
            "fornecedor": "FORNECEDOR EMAIL LTDA",
            "favorecido_doc": "11222333000181",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "100.00",
            "forma_pgto": "PIX",
            "pix_chave": "Financeiro@Fornecedor.COM.BR",
        },
        {
            "id": "6",
            "numero_documento": "ROM-1138",
            "fornecedor": "ANA LICE DOS SANTOS SOUZA",
            "favorecido_doc": "00874112532",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "825.00",
            "forma_pgto": "PIX",
            "pix_chave": "71986008923",
        },
    ]

    conteudo, resumo = gerar_cnab240_multibanco(
        titulos,
        banco_codigo="341",
        agencia="0334",
        conta="98775",
        dac="7",
        cnpj_empresa="10.436.619/0001-05",
        razao_social="BOAH",
        data_pagamento="2026-12-03",
    )

    assert conteudo.endswith("\r\n")
    linhas = [ln for ln in conteudo.split("\r\n") if ln]
    assert len(linhas) == 16  # Header Arq + Header Lote + 6*(A+B) + Trailer Lote + Trailer Arq
    assert all(len(ln) == 240 for ln in linhas)
    assert resumo["qtd_titulos"] == 6

    # Header de Arquivo (Registro 0) - SISPAG Itaú
    h0 = linhas[0]
    assert h0[14:17] == "080"
    assert h0[70:72] == " 7"
    assert h0[157:166] == "000000000"

    # Header de Lote (Registro 1) - PIX Transferência 45 / 040
    hl = linhas[1]
    assert hl[11:16] == "45040"
    assert hl[70:72] == " 7"

    # Detalhes A + B
    seg_as = [ln for ln in linhas[2:-2] if ln[13] == "A"]
    seg_bs = [ln for ln in linhas[2:-2] if ln[13] == "B"]
    assert len(seg_as) == 6
    assert len(seg_bs) == 6

    docs_esperados_a = [
        "22813637000130",
        "23904297000115",
        "31780595000179",
        "69308920000178",
        "11222333000181",
        "00000874112532",
    ]
    for sa, doc_esp in zip(seg_as, docs_esperados_a):
        assert sa[17:20] == "009"  # SPI/PIX
        assert sa[101:104] == "REA"
        assert sa[112:114] == "04"  # Chave PIX SISPAG Itaú
        assert sa[197:203] == "000000"
        assert sa[203:217] == doc_esp  # Posições 204-217: CPF/CNPJ do favorecido

    # Celinaide, Zelania, Leide, Ana Lice -> tipo 01 telefone +55719...
    for idx in (0, 1, 3, 5):
        sb = seg_bs[idx]
        assert sb[14:16] == "01"
        assert sb[32:67].strip() == ""
        assert sb[67:127].strip().startswith("PAGTO ")
        assert sb[127:227].strip().startswith("+55719")
        assert sb[227:240] == " " * 13

    # Josefa -> tipo 03 CPF
    sb_josefa = seg_bs[2]
    assert sb_josefa[14:16] == "03"
    assert sb_josefa[127:227].strip() == "41189949504"

    # E-mail -> tipo 02 preservando minúsculas
    sb_email = seg_bs[4]
    assert sb_email[14:16] == "02"
    assert sb_email[127:227].strip() == "financeiro@fornecedor.com.br"


def test_classificar_rejeita_pix_itau_sem_cpf_cnpj_valido():
    candidatos = [
        {
            "id": "sem-doc",
            "numero_doc": "100",
            "fornecedor": "FORNECEDOR SEM DOC",
            "favorecido_doc": "",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "150.00",
            "forma_pgto": "PIX",
            "pix_chave": "71992463980",
        },
        {
            "id": "com-cpf-na-chave",
            "numero_doc": "101",
            "fornecedor": "FORNECEDOR COM CHAVE CPF",
            "favorecido_doc": "",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "200.00",
            "forma_pgto": "PIX",
            "pix_chave": "41189949504",
        },
    ]
    validos, rejeitados = classificar_titulos_cnab(candidatos, banco_pagador="341")
    assert len(validos) == 1
    assert validos[0]["id"] == "com-cpf-na-chave"
    assert len(rejeitados) == 1
    assert rejeitados[0]["id"] == "sem-doc"
    assert "CPF ou CNPJ válido" in rejeitados[0]["motivo"]


def test_gerar_cnab240_outro_banco_mantem_padrao_febraban():
    titulos = [
        {
            "id": "10",
            "numero_documento": "1001",
            "fornecedor": "FORNECEDOR BB",
            "favorecido_doc": "11222333000181",
            "dt_vencimento": "2026-12-03",
            "valor_liquido": "350.00",
            "forma_pgto": "PIX",
            "pix_chave": "41189949504",
        }
    ]
    conteudo, _ = gerar_cnab240_multibanco(
        titulos,
        banco_codigo="001",
        agencia="1234",
        conta="56789",
        dac="7",
        cnpj_empresa="10.436.619/0001-05",
        razao_social="EMPRESA TESTE",
        data_pagamento="2026-12-03",
    )
    linhas = [ln for ln in conteudo.split("\r\n") if ln]
    assert all(len(ln) == 240 for ln in linhas)
    h0 = linhas[0]
    seg_a = linhas[2]
    assert h0[163:166] == "103"
    assert h0[70:72] == "7 "
    assert seg_a[101:104] == "BRL"


def test_parse_dados_conta_bancaria_formatos_itau_csv_e_folha():
    esperado_itau = {"banco": "341", "agencia": "0334", "conta": "81270", "dac": "8"}
    assert parse_dados_conta_bancaria("ag: 0334 c/c: 81270-8") == esperado_itau
    assert parse_dados_conta_bancaria("341 | 0334 | 81270-8") == esperado_itau
    assert parse_dados_conta_bancaria("8601 55157-8") == {
        "banco": "341",
        "agencia": "8601",
        "conta": "55157",
        "dac": "8",
    }
    assert parse_dados_conta_bancaria("0334/81282-3") == {
        "banco": "341",
        "agencia": "0334",
        "conta": "81282",
        "dac": "3",
    }
    assert parse_dados_conta_bancaria("341 8601 55157-8") == {
        "banco": "341",
        "agencia": "8601",
        "conta": "55157",
        "dac": "8",
    }

    validos, rejeitados = classificar_titulos_cnab(
        [
            {
                "id": "99",
                "numero_documento": "FOLHA-112026-BARRA",
                "fornecedor": "GABRIELA ALBUQUERQUE DE OLIVEIRA",
                "favorecido_doc": "81426038534",
                "dt_vencimento": "2026-12-04",
                "valor_liquido": "4838.17",
                "forma_pgto": "FOLHA_CC",
                "dados_banco": "8601 55157-8",
            }
        ],
        banco_pagador="341",
    )
    assert len(validos) == 1
    assert len(rejeitados) == 0
    assert validos[0]["_tipo_lote"] == "FOLHA_CREDITO_CC"
    assert validos[0]["_conta_fav"]["agencia"] == "8601"
    assert validos[0]["_conta_fav"]["conta"] == "55157"
    assert validos[0]["_conta_fav"]["dac"] == "8"


def test_parse_pdf_consulta_pagamentos_itau(monkeypatch):
    import pypdf
    from app.core.cnab240_multibanco import parse_pdf_consulta_pagamentos_itau

    texto_pagina = """
    LALUA COMERCIO DE MODAS LTDA CNPJ 10.436.619/0001-05 agência 0334 conta 00987757
    consulta de pagamentos, transferências e Pix
    período: 07/12/2026 a 07/12/2026 • status: todos • tipo de pagamento: todos
    favorecido/beneficiário CPF/CNPJ tipo de pagamento referência da empresa data do pagamento valor (R$) status
    COND SHOPPING BARRA 16.188.955/0001-54 Boleto outros bancos - 07/12/2026 19.829,69 pendente de autorização
    JUVANICE DA CONCEICAO SOUSA ***.144.215-** PIX Transferências - 07/12/2026 2.560,00 pendente de autorização
    PREF MUN SALVADOR 13.927.801/0004-91 IPTU/ISS e outros tributos - 07/12/2026 1.303,74 pendente de autorização
    total R$ 23.693,43 3 pagamentos
    """

    class _FakePage:
        def extract_text(self):
            return texto_pagina

    class _FakeReader:
        def __init__(self, _stream):
            self.pages = [_FakePage()]

    monkeypatch.setattr(pypdf, "PdfReader", _FakeReader)
    res = parse_pdf_consulta_pagamentos_itau(b"%PDF-1.4")
    assert res["agencia_conta"] == "Ag 0334 Cc 00987757"
    assert res["periodo_ini"] == "2026-12-07"
    assert res["qtd_declarada"] == 3
    assert res["total_declarado"] == 23693.43
    assert len(res["itens"]) == 3
    assert res["itens"][0]["favorecido"] == "COND SHOPPING BARRA"
    assert res["itens"][0]["valor"] == 19829.69
    assert res["itens"][1]["doc"] == "***.144.215-**"
    assert res["itens"][1]["valor"] == 2560.00
    assert res["itens"][2]["tipo"] == "IPTU/ISS e outros tributos"
    assert res["itens"][2]["valor"] == 1303.74


def test_conta_sem_hifen_rg_nao_sobrescreve_cpf_e_filtro_item_remessa(client):
    # 1. Conta Itaú sem hífen (6 dígitos) não deve engolir o DAC
    assert parse_dados_conta_bancaria("ag: 0334 c/c: 812708") == {
        "banco": "341",
        "agencia": "0334",
        "conta": "81270",
        "dac": "8",
    }
    assert parse_dados_conta_bancaria("0334 812708") == {
        "banco": "341",
        "agencia": "0334",
        "conta": "81270",
        "dac": "8",
    }

    # 2. Setup tenant + conta Itaú + colaboradores + lote folha com RG no lugar de CPF
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH TESTE REMESSA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto",
            "admin_email": "remessa_colabs@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    ).json()
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    r_cb = client.post(
        "/api/v2/contas-bancarias",
        headers=hdr,
        json={"empresa_id": reg["empresa_padrao_id"], "agencia": "0334", "conta": "98775", "dac": "7"},
    )
    assert r_cb.status_code == 201
    conta_id = r_cb.json()["id"]

    # Colaborador 1: cadastrado com CPF válido e conta sem hífen
    r_f1 = client.post(
        "/api/v2/erp/fornecedores",
        headers=hdr,
        json={
            "razao_social": "TIFANY CASAES GUEDES DA FONSECA",
            "cnpj_cpf": "81426038534",
            "tipo": "COLABORADOR",
            "forma_pgto": "Folha Itaú (C/C)",
            "dados_banco": "ag: 0334 c/c: 812708",
        },
    )
    assert r_f1.status_code == 200
    # Colaborador 2: cadastrado apenas com Chave PIX (sem conta C/C)
    r_f2 = client.post(
        "/api/v2/erp/fornecedores",
        headers=hdr,
        json={
            "razao_social": "ANA PAULA SANTANA DE MELLO",
            "cnpj_cpf": "11144477735",
            "tipo": "COLABORADOR",
            "forma_pgto": "PIX",
            "pix_chave": "ana@boah.com.br",
        },
    )
    assert r_f2.status_code == 200

    # Grava lote com nome truncado em 30 chars + RG (não-CPF) no campo cpf
    r_lote = client.post(
        "/api/v2/erp/pessoal/gravar-lotes",
        headers=hdr,
        json={
            "lotes": [
                {
                    "filial": "LALUA - Horto",
                    "ccusto": "Boah - Horto",
                    "categoria": "21416 - 13º Salário",
                    "competencia": "12/2026",
                    "vencimento": "2026-12-19",
                    "numero_doc": "FOLHA-13-HORTO",
                    "forma_pgto": "FOLHA ITAÚ (C/C)",
                    "colaboradores": [
                        {"nome": "TIFANY CASAES GUEDES DA FONSE", "cpf": "85904609590", "filial": "Boah - Horto", "valor": 140.30},
                        {"nome": "ANA PAULA MELLO", "cpf": "", "filial": "Boah - Horto", "valor": 350.00},
                    ],
                }
            ]
        },
    )
    assert r_lote.status_code == 200, r_lote.text

    # Preview deve aceitar os 2 (Tifany em FOLHA_CREDITO_CC com CPF do cadastro + Ana em PIX_CHAVE) e dar IDs por item
    r_prev = client.post(
        "/api/v2/erp/remessa/preview",
        headers=hdr,
        json={"conta_bancaria_id": conta_id, "data_pagamento": "2026-12-19"},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["totais"]["qtd_rejeitados"] == 0, prev["rejeitados"]
    assert prev["totais"]["qtd_validos"] == 2
    ids_validos = [v["id"] for v in prev["validos"]]
    assert all("::ITEM::" in vid for vid in ids_validos)

    # Seleciona apenas Tifany -> remessa CNAB 240 deve conter somente 1 pagamento (R$ 140,30)
    id_tif = next(v["id"] for v in prev["validos"] if "TIFANY" in v["fornecedor"])
    r_ger = client.post(
        "/api/v2/erp/remessa/gerar",
        headers=hdr,
        json={"conta_bancaria_id": conta_id, "data_pagamento": "2026-12-19", "titulo_ids": [id_tif]},
    )
    assert r_ger.status_code == 200, r_ger.text
    assert "TIFANY" in r_ger.text
    assert "ANA PAULA" not in r_ger.text
