from __future__ import annotations

import io
import zipfile

from reportlab.pdfgen import canvas

from app.core.folha_dp_parser import (
    parse_fatura_soc_exames_pdf,
    parse_pacote_folha_dp,
    parse_reversao_ticket_pdf,
)


def _pdf_com_linhas(linhas: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for ln in linhas:
        c.drawString(40, y, ln)
        y -= 14
        if y < 40:
            c.showPage()
            y = 800
    c.save()
    return buf.getvalue()


def test_parse_fatura_soc_exames_e_vinculo_nf():
    pdf_matriz = _pdf_com_linhas([
        "Títulos",
        "Produto/Serviço Unidade Data Cobrança Vidas Ativas Valor por Vida Total",
        "EXAMES 11/12/2026 R$97,00",
        "Total R$97,00",
        "Funcionários",
        "Unidade - LALUA COMERCIO DE MODAS LTDA",
        "Setor Nome Exame Tipo Dt.Exame Vl.Cobrar TUSS AMB",
        "OPERACIONAL Naiara Landim Rapôso 295 - Avaliação Clinica Ocupacional Dem25/11/2026 R$ 30,00 0 0",
        "OPERACIONAL WANDERSON PEREIRA SANTOS 295 - Avaliação Clinica Ocupacional Adm27/11/2026 R$ 30,00 0 0",
        "OPERACIONAL WANDERSON PEREIRA SANTOS 281 - Audiometria tonal Adm27/11/2026 R$ 37,00 0 0",
        "Número de Funcionários - 2",
        "F ATURA LALUA COMERCIO DE MODAS LTDA - BOAH MATRIZ",
        "https://sistema.soc.com.br/WebSoc/rel053!relatorio.action",
    ])
    parsed = parse_fatura_soc_exames_pdf(pdf_matriz, "RELATORIO DE FATURA- MATRIZ.pdf")
    assert parsed is not None
    assert parsed["filial"] == "LALUA - Matriz"
    assert parsed["ccusto"] == "Boah - Matriz"
    assert parsed["vencimento"] == "2026-12-11"
    assert parsed["total_liquido"] == 97.0
    assert parsed["categoria"] == "21414 - Exames Clínicos (Dem/Adm/Per)"
    assert parsed["forma_pgto"] == "PIX Chave CNPJ"
    assert parsed["pix_chave"] == "48618124000161"
    assert parsed["competencia"] == "11/2026"
    por_nome = {c["nome"]: c["liquido"] for c in parsed["colaboradores"]}
    assert por_nome["NAIARA LANDIM RAPÔSO"] == 30.0
    assert por_nome["WANDERSON PEREIRA SANTOS"] == 67.0


def test_parse_reversao_ticket_e_pacote_misto_zip():
    pdf_boleto = _pdf_com_linhas([
        "47.866.934/0001-74 TICKET SERVICOS SA",
        "Vencimento 09/12/2026",
        "34191.09032 14601.232938 85697.750009 5 16550000033500",
        "CNPJ 10.436.619/0001-05 LALUA COMERCIO DE MODAS LTDA",
        "Valor Documento R$ 335,00",
    ])
    pdf_pedido = _pdf_com_linhas([
        "Relatório de Pedidos",
        "Ticket Serviços S.A. CNPJ 47.866.934/0001-74",
        "CNPJ: 10.436.619/0001-05",
        "Nº do Pedido: 100872586",
        "Valor total: R$ 335,00",
        "Colaboradores (1)",
        "BRUNA SIERPINSKA REIS LOPES 1 066.798.145-45 6679814545 R$ 575,00",
    ])
    pdf_rev = _pdf_com_linhas([
        "Relatório de reversão de saldo",
        "Ticket Serviços S.A. CNPJ 47.866.934/0001-74",
        "CNPJ: 10.436.619/0001-05",
        "Nº da reversão: 100622333",
        "Valor total revertido: R$ 240,00",
        "Colaboradores (1)",
        "Nome CPF Matrícula Valor solicitado Valor revertivo",
        "Wanderson Pereira Santos 857.878.795-11 85787879511 R$ 240,00 R$ 240,00",
    ])
    rev = parse_reversao_ticket_pdf(pdf_rev, "relatorio_rev.pdf")
    assert rev is not None
    assert rev["valor_revertido"] == 240.0

    pdf_soc_barra = _pdf_com_linhas([
        "Títulos",
        "EXAMES 11/12/2026 R$90,00",
        "Total R$90,00",
        "Unidade - BOAH - BARRA",
        "Vl.Cobrar",
        "VENDAS JAMILE DA COSTA MARTINS 295 - Avaliação Clinica Ocupacional Adm17/11/2026 R$ 30,00 0 0",
        "VENDAS RAYANNE GABRYELLE MARTINS DA SILVA 295 - Avaliação Clinica Ocupacional Adm17/11/2026 R$ 30,00 0 0",
        "VENDAS LUDMILA PASSOS DE JESUS SANTOS 295 - Avaliação Clinica Ocupacional Adm12/11/2026 R$ 30,00 0 0",
        "Número de Funcionários - 8",
        "https://sistema.soc.com.br/WebSoc/rel053!relatorio.action",
    ])
    # PDF escaneado sem texto (imagem pura simulada com canvas em branco)
    pdf_nf_img = _pdf_com_linhas([])

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Boleto_Pedido_100872586.pdf", pdf_boleto)
        zf.writestr("relatorio_pedido_100872586.pdf", pdf_pedido)
        zf.writestr("relatorio_reversao.pdf", pdf_rev)
        zf.writestr("RELATORIO DE FATURA- BOAH BARRA.pdf", pdf_soc_barra)
        zf.writestr("NF-14.651 BARRA.pdf", pdf_nf_img)

    lotes = parse_pacote_folha_dp(zbuf.getvalue(), "pacote.zip")
    assert len(lotes) == 2

    bol_ticket = next(l for l in lotes if "TICKET" in l["favorecido"])
    assert bol_ticket["total_liquido"] == 335.0
    assert bol_ticket["numero_doc"] == "PED-100872586"
    assert "100622333" in (bol_ticket.get("obs_credito") or "")
    assert len(bol_ticket["colaboradores"]) == 1

    fat_barra = next(l for l in lotes if l.get("subtipo_dp") == "EXAMES_SOC")
    assert fat_barra["filial"] == "LALUA - Barra"
    assert fat_barra["numero_doc"] == "NF-14651"
    assert fat_barra["arquivo_nf"] == "NF-14.651 BARRA.pdf"
    assert fat_barra["vencimento"] == "2026-12-11"
    assert len(fat_barra["colaboradores"]) == 3


def test_parse_relatorio_liquidos_multipagina_13_e_ocr_fallback(monkeypatch):
    from app.core import folha_dp_parser

    # Simula 2 páginas de 'Relação Geral dos Líquidos' (13º Integral 12/2026) vindas de OCR
    paginas_ocr = [
        "\n".join([
            "Empresa: LALUA COMERCIO DE MODAS LTDA",
            "CNPJ: 10.436.619/0003-69",
            "Cálculo: 13o. Integral",
            "Competência: 12/2026",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "29 BEATRIZ PASSOS MAGALHÃES 04743978580 140,30 19/12/2026",
            "23 EDILENE GONCALVES DOS SANTOS 1361344679 2.049,51 19/12/2026",
            "Total da Empresa: 2.189,81",
        ]),
        "\n".join([
            "Empresa: SOLAR SERVICOS DE APOIO ADMINISTRATIVO L",
            "CNPJ: 26.607.445/0001-28",
            "Cálculo: 13o. Integral",
            "Competência: 12/2026",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "1 ANA CRISTINA DOS SANTOS DE ME 837,68 19/12/2026",
            "24 DAISY MAIRA CERQUEIRA OLIVEIR/ 06519786002 770,52 19/12/2026",
            "Total da Empresa: 1.608,20",
        ]),
    ]

    # PDF em branco com 2 páginas (simula PDF escaneado sem texto)
    buf_scan = io.BytesIO()
    c_scan = canvas.Canvas(buf_scan)
    c_scan.showPage()
    c_scan.showPage()
    c_scan.save()
    pdf_scan = buf_scan.getvalue()
    monkeypatch.setattr(folha_dp_parser, "_ocr_pagina_pdf", lambda b, idx, **kw: paginas_ocr[idx])

    lotes = parse_pacote_folha_dp(pdf_scan, "Relacao_Liquidos_13.pdf")
    assert len(lotes) == 2

    paseo = next(l for l in lotes if l["filial"] == "LALUA - Paseo")
    assert paseo["categoria"] == "21416 - 13º Salário"
    assert paseo["competencia"] == "12/2026"
    assert paseo["vencimento"] == "2026-12-19"
    assert paseo["total_liquido"] == 2189.81
    assert len(paseo["colaboradores"]) == 2

    solar = next(l for l in lotes if l["eh_solar"] is True)
    assert solar["filial"] == "SOLAR - Adm"
    assert solar["total_liquido"] == 1608.20
    assert any("OLIVEIR" in c["nome"] for c in solar["colaboradores"])


def test_ocr_ruidoso_resiliente_e_match_colaborador_truncado(monkeypatch):
    from app.api.v2.erp_compat import _buscar_forn_colaborador, _indexar_fornecedores
    from app.core import folha_dp_parser
    from app.db.models import Fornecedor

    # Simula linhas difíceis de OCR (código trocado S0/2/, data com ponto no fim, espaço na vírgula, sem ponto de milhar, nome sem código)
    paginas_ruidosas = [
        "\n".join([
            "Empresa: LALUA COMERCIO DE MODAS LTDA",
            "CNPJ: 10.436.619/0002-88",
            "Cálculo: 13o. Integral",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "SO CINDIA SANTOS SILVA 1556732899 I.14 5,26 19/12/2026.",
            "51 GABRIELA ALBUQUERQUE DE OLIVI 0701694548 1.067, 88 19/12/2026",
            "Total da Empresa: 2.213,14",
        ]),
        "\n".join([
            "Empresa: LALUA COMERCIO DE MODAS LTDA Matriz",
            "CNPJ: 10.436.619/0001-05",
            "Cálculo: 13o. Integral",
            "Competência: 12/2026",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "24 ADRIANA SOARES OLIVEIRA SANTO 01333579535 333,70 19/12/2026",
            "RUTH FERREIRA SANTOS 1.428.25 19/12/2026|",
            "Total da Empresa: 1.761,95",
        ]),
    ]
    buf_scan = io.BytesIO()
    c_scan = canvas.Canvas(buf_scan)
    c_scan.showPage()
    c_scan.showPage()
    c_scan.save()
    monkeypatch.setattr(folha_dp_parser, "_ocr_pagina_pdf", lambda b, idx, modo_cfg="psm4_data": paginas_ruidosas[idx])

    lotes = parse_pacote_folha_dp(buf_scan.getvalue(), "FOLHA 13.pdf")
    barra = next(l for l in lotes if l["filial"] == "LALUA - Barra")
    assert barra["total_liquido"] == 2213.14
    assert barra["ocr_conferido"] is True
    # Competência propagada da página 2 para Barra que veio sem competência legível no topo
    assert barra["competencia"] == "12/2026"

    matriz = next(l for l in lotes if l["filial"] == "LALUA - Matriz")
    assert matriz["total_liquido"] == 1761.95
    assert matriz["ocr_conferido"] is True

    # Testa match de nomes truncados em 30 chars (Domínio) e erros leves de OCR no CNAB/Folha
    forns = [
        Fornecedor(id="1", tenant_id="t", razao_social="TIFANY CASAES GUEDES DA FONSECA", tipo="COLABORADOR", dados_banco="ag: 0334 c/c: 11111-1"),
        Fornecedor(id="2", tenant_id="t", razao_social="BARBARA LUCIA DE SOUSA FONSECA", tipo="COLABORADOR", dados_banco="ag: 0334 c/c: 22222-2"),
        Fornecedor(id="3", tenant_id="t", razao_social="MONALISA CARVALHO DE SOUSA ROSA", tipo="COLABORADOR", dados_banco="ag: 0334 c/c: 33333-3"),
        Fornecedor(id="4", tenant_id="t", razao_social="SOFIA DE ALMEIDA SANTOS PINHEIRO", tipo="COLABORADOR", dados_banco="ag: 0334 c/c: 44444-4"),
        Fornecedor(id="5", tenant_id="t", razao_social="THAIANE ALVES SANTOS", tipo="COLABORADOR", dados_banco="ag: 0334 c/c: 55555-5"),
        Fornecedor(id="6", tenant_id="t", razao_social="ADRIANA SOARES OLIVEIRA SANTOS", tipo="COLABORADOR", dados_banco="ag: 0334 c/c: 66666-6"),
    ]
    _, by_doc, by_nome, lista_norm = _indexar_fornecedores(forns)
    assert _buscar_forn_colaborador("TIFANY CASAES GUEDES DA FONSE", "", by_doc, by_nome, lista_norm).id == "1"
    assert _buscar_forn_colaborador("BARBARA LUCIA DE SOUSA FONSEC", "", by_doc, by_nome, lista_norm).id == "2"
    assert _buscar_forn_colaborador("MONALISA CARVALHO DE SOUSA RT", "", by_doc, by_nome, lista_norm).id == "3"
    assert _buscar_forn_colaborador("SOFIA DE ALMEIDA SANTOS PINHEI", "", by_doc, by_nome, lista_norm).id == "4"
    assert _buscar_forn_colaborador("THALANE ALVES SANTOS", "", by_doc, by_nome, lista_norm).id == "5"
    assert _buscar_forn_colaborador("SOARES OLIVEIRA SANTO", "", by_doc, by_nome, lista_norm).id == "6"


def test_desempate_ocr_prefere_nome_limpo_e_bloqueia_total_empresa_como_colab(monkeypatch):
    from app.core import folha_dp_parser

    # Página 1 (Paseo): modo psm6_limpo falha nas linhas e quase vaza Total da Empresa; psm6_250_limpo acerta os 2 colabs
    # Página 2 (Horto): modo psm6_limpo lê ruído 'E ISS SN'; psm6_250_limpo lê 'TIFANY CASAES GUEDES DA FONSE'
    ocr_por_pag_modo = {
        (0, "psm6_limpo"): "\n".join([
            "Empresa: LALUA COMERCIO DE MODAS LTDA",
            "CNPJ: 10.436.619/0003-69",
            "Competência: 12/2026",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "SANDRA REGINA BARROSO DE SOU",
            "Tota1 da Empresa: 6.310,74",
        ]),
        (0, "psm6_250_limpo"): "\n".join([
            "Empresa: LALUA COMERCIO DE MODAS LTDA",
            "CNPJ: 10.436.619/0003-69",
            "Competência: 12/2026",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "29 BEATRIZ PASSOS MAGALHÃES 04743978580 140,30 19/12/2026",
            "21 SANDRA REGINA BARROSO DE SOU 0491716745 6.170,44 19/12/2026",
            "Total da Empresa: 6.310,74",
        ]),
        (1, "psm6_limpo"): "\n".join([
            "Empresa: LALUA COMERCIO DE MODAS LTDA FL 6",
            "CNPJ: 10.436.619/0007-92",
            "Competência: 12/2026",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "15 E ISS SN 85904609590 140,30 19/12/2026",
            "7 VERONICA PINTO DOS SANTOS 541328177 1.985,77 19/12/2026",
            "Empregados: 2 Total da Empresa: 2.126,07",
        ]),
        (1, "psm6_250_limpo"): "\n".join([
            "Empresa: LALUA COMERCIO DE MODAS LTDA FL 6",
            "CNPJ: 10.436.619/0007-92",
            "Competência: 12/2026",
            "RELAÇÃO GERAL DOS LÍQUIDOS",
            "15 TIFANY CASAES GUEDES DA FONSE 85904609590 140,30 19/12/2026",
            "7 VERONICA PINTO DOS SANTOS 541328177 1.985,77 19/12/2026",
            "Empregados: 2 Total da Empresa: 2.126,07",
        ]),
    }

    buf_scan = io.BytesIO()
    c_scan = canvas.Canvas(buf_scan)
    c_scan.showPage()
    c_scan.showPage()
    c_scan.save()
    monkeypatch.setattr(
        folha_dp_parser,
        "_ocr_pagina_pdf",
        lambda b, idx, modo_cfg="psm6_limpo": ocr_por_pag_modo.get((idx, modo_cfg), ""),
    )

    lotes = parse_pacote_folha_dp(buf_scan.getvalue(), "FOLHA 13.pdf")
    paseo = next(l for l in lotes if l["filial"] == "LALUA - Paseo")
    assert len(paseo["colaboradores"]) == 2
    assert paseo["total_liquido"] == 6310.74

    horto = next(l for l in lotes if l["filial"] == "LALUA - Horto")
    nomes_horto = [c["nome"] for c in horto["colaboradores"]]
    assert "TIFANY CASAES GUEDES DA FONSE" in nomes_horto
    assert "E ISS SN" not in nomes_horto


def test_gravar_lote_corridinha_bonificacao_pix_e_preview_cnab(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA CORRIDINHA TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto",
            "admin_email": "corridinha@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    ).json()
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    assert client.post("/api/v2/centros-custo/padronizar-estrutura", headers=hdr).status_code == 200

    # Cadastra colaboradora sem PIX salvo ainda (somente CPF) e outra com C/C Itaú
    r_f1 = client.post(
        "/api/v2/erp/fornecedores",
        headers=hdr,
        json={
            "razao_social": "ANA PAULA SANTANA",
            "cnpj_cpf": "92282172515",
            "tipo": "COLABORADOR",
            "categoria_padrao": "Boah - Barra",
        },
    )
    assert r_f1.status_code == 200, r_f1.text

    r_f2 = client.post(
        "/api/v2/erp/fornecedores",
        headers=hdr,
        json={
            "razao_social": "ELMA GUEDES DA SILVA",
            "cnpj_cpf": "05793201548",
            "tipo": "COLABORADOR",
            "categoria_padrao": "Boah - Horto",
            "dados_banco": "ag: 0334 c/c: 37760-3",
        },
    )
    assert r_f2.status_code == 200, r_f2.text

    resp = client.post(
        "/api/v2/erp/pessoal/gravar-lotes",
        headers=hdr,
        json={
            "lotes": [{
                "filial": "Rateio Multi-Filial",
                "ccusto": "Rateio Multi-Filial",
                "categoria": "22101 - Bonificação / Premiação",
                "favorecido": "ANA PAULA SANTANA",
                "descricao": "Corridinha da Semana (14/12 a 20/12)",
                "numero_doc": "CORR-181226",
                "vencimento": "2026-12-20",
                "forma_pgto": "PIX",
                "atualizar_pix_cadastro": True,
                "colaboradores": [
                    {
                        "nome": "ANA PAULA SANTANA",
                        "cpf": "92282172515",
                        "filial": "Boah - Barra",
                        "valor": 150.0,
                        "pix_chave": "71992463980",
                        "observacao": "1º lugar Barra",
                    },
                    {
                        "nome": "ELMA GUEDES DA SILVA",
                        "cpf": "05793201548",
                        "filial": "Boah - Horto",
                        "valor": 100.0,
                        "dados_banco": "ag: 0334 c/c: 37760-3",
                        "observacao": "Meta Horto",
                    },
                ],
            }]
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["lotes_criados"] == 1
    assert body["titulos"][0]["valor"] == 250.0

    # Valida atualização do cadastro de PIX e exibição em /titulos
    forns = client.get("/api/v2/erp/fornecedores", headers=hdr).json()["fornecedores"]
    ana = next(f for f in forns if f["razao_social"] == "ANA PAULA SANTANA")
    assert ana["pix_chave"] == "71992463980"

    tits = client.get("/api/v2/erp/titulos", headers=hdr).json()["titulos"]
    t_corr = next(t for t in tits if t["numero_doc"] == "CORR-181226")
    assert t_corr["favorecido"] == "Corridinha da Semana (14/12 a 20/12)"
    assert "Corridinha da Semana" in t_corr["descricao"]
    assert "22101" in t_corr["ccusto"]
    assert len(t_corr["itens"]) == 2

    # Garante que o preview CNAB 240 desmembra ANA PAULA via PIX e ELMA via C/C Itaú
    prev = client.post(
        "/api/v2/erp/remessa/preview",
        headers=hdr,
        json={"data_pagamento": "2026-12-20", "todos_pendentes": False, "titulo_ids": [t_corr["id"]]},
    )
    assert prev.status_code == 200, prev.text
    p_data = prev.json()
    assert p_data["totais"]["qtd_validos"] == 2
    assert p_data["totais"]["valor_total"] == 250.0
    tipos_lote = {v["fornecedor"]: v["tipo_lote"] for v in p_data["validos"]}
    assert tipos_lote["ANA PAULA SANTANA"] == "PIX_CHAVE"
    assert tipos_lote["ELMA GUEDES DA SILVA"] == "FOLHA_CREDITO_CC"


def test_remessa_mista_bonificacao_e_rescisao_finalidade_automatica(client):
    import io
    import openpyxl

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA MISTO TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto",
            "admin_email": "misto_remessa@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    ).json()
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    assert client.post("/api/v2/centros-custo/padronizar-estrutura", headers=hdr).status_code == 200

    for nome, cpf, banco in [
        ("CARLA PATRICIA FRANCA ALMEIDA", "92282172515", "ag: 0705 c/c: 25458-9"),
        ("CAROLINE MENEZES DOS SANTOS", "05793201548", "ag: 4756 c/c: 01075-9"),
    ]:
        r_f = client.post(
            "/api/v2/erp/fornecedores",
            headers=hdr,
            json={
                "razao_social": nome,
                "cnpj_cpf": cpf,
                "tipo": "COLABORADOR",
                "categoria_padrao": "Boah - Horto",
                "dados_banco": banco,
            },
        )
        assert r_f.status_code == 200, r_f.text

    # Grava 1 lote de Bonificação (22101) e 1 lote de Rescisão (21410) na mesma data
    r_lotes = client.post(
        "/api/v2/erp/pessoal/gravar-lotes",
        headers=hdr,
        json={
            "lotes": [
                {
                    "filial": "Boah - Horto",
                    "categoria": "22101 - Bonificação / Premiação",
                    "descricao": "Corridinha da Semana",
                    "numero_doc": "CORR-181226",
                    "vencimento": "2026-12-18",
                    "forma_pgto": "FOLHA ITAÚ (C/C)",
                    "colaboradores": [{
                        "nome": "CARLA PATRICIA FRANCA ALMEIDA",
                        "cpf": "92282172515",
                        "filial": "Boah - Horto",
                        "valor": 250.0,
                        "dados_banco": "ag: 0705 c/c: 25458-9",
                    }],
                },
                {
                    "filial": "Boah - Horto",
                    "categoria": "21410 - Rescisão",
                    "descricao": "Rescisão Colaboradora",
                    "numero_doc": "DP-20261218",
                    "vencimento": "2026-12-18",
                    "forma_pgto": "FOLHA ITAÚ (C/C)",
                    "colaboradores": [{
                        "nome": "CAROLINE MENEZES DOS SANTOS",
                        "cpf": "05793201548",
                        "filial": "Boah - Horto",
                        "valor": 788.32,
                        "dados_banco": "ag: 4756 c/c: 01075-9",
                    }],
                },
            ]
        },
    )
    assert r_lotes.status_code == 200, r_lotes.text
    ids = [t["id"] for t in r_lotes.json()["titulos"]]

    prev = client.post(
        "/api/v2/erp/remessa/preview",
        headers=hdr,
        json={"data_pagamento": "2026-12-18", "todos_pendentes": False, "titulo_ids": ids},
    )
    assert prev.status_code == 200, prev.text
    validos = {v["fornecedor"]: v for v in prev.json()["validos"]}
    assert validos["CARLA PATRICIA FRANCA ALMEIDA"]["finalidade_itau_auto"] == 14
    assert validos["CARLA PATRICIA FRANCA ALMEIDA"]["finalidade_itau_rotulo"] == "Bonificação"
    assert validos["CAROLINE MENEZES DOS SANTOS"]["finalidade_itau_auto"] == 10
    assert validos["CAROLINE MENEZES DOS SANTOS"]["finalidade_itau_rotulo"] == "Rescisão"

    xlsx = client.post(
        "/api/v2/erp/remessa/itau-planilha-salarios",
        headers=hdr,
        json={
            "data_pagamento": "2026-12-18",
            "todos_pendentes": False,
            "titulo_ids": ids,
            "finalidade_itau": 0,
        },
    )
    assert xlsx.status_code == 200, xlsx.text
    wb = openpyxl.load_workbook(io.BytesIO(xlsx.content))
    ws = wb.active
    por_nome = {row[3]: row[5] for row in ws.iter_rows(values_only=True)}
    assert por_nome["CARLA PATRICIA FRANCA ALMEIDA"] == 14
    assert por_nome["CAROLINE MENEZES DOS SANTOS"] == 10


def test_editar_titulo_atualiza_historico_e_categoria_sem_corromper_tipo_doc(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA EDICAO HIST TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto",
            "admin_email": "edicao_hist@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    ).json()
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    assert client.post("/api/v2/centros-custo/padronizar-estrutura", headers=hdr).status_code == 200

    # Cadastra empresa Solar como fornecedor no grupo para validar que edição não renomeia razão social do grupo
    r_solar = client.post(
        "/api/v2/erp/fornecedores",
        headers=hdr,
        json={
            "razao_social": "SOLAR SERVICOS DE APOIO ADMINISTRATIVO LTDA",
            "cnpj_cpf": "26607445000128",
            "tipo": "FORNECEDOR",
        },
    )
    assert r_solar.status_code == 200, r_solar.text

    # Grava título avulso sem colaboradores (valor_total > 0, 0 beneficiários)
    r_lote = client.post(
        "/api/v2/erp/pessoal/gravar-lotes",
        headers=hdr,
        json={
            "lotes": [{
                "filial": "SOLAR - Adm",
                "categoria": "21418 - Extras",
                "favorecido": "RE Empréstimos[1]",
                "cnpj_favorecido": "26607445000128",
                "numero_doc": "REEmprstimos1",
                "vencimento": "2026-12-18",
                "forma_pgto": "Boleto Outros Bancos",
                "valor_total": 4988.62,
                "colaboradores": [],
            }]
        },
    )
    assert r_lote.status_code == 200, r_lote.text
    tid = r_lote.json()["titulos"][0]["id"]

    tits_ini = client.get("/api/v2/erp/titulos", headers=hdr).json()["titulos"]
    t_ini = next(t for t in tits_ini if t["db_id"] == tid)
    assert "0 beneficiário" not in t_ini["descricao"]
    assert t_ini["tipo_doc"] == "FOLHA_LOTE"

    # Edita categoria e histórico/descrição
    r_ed = client.post(
        f"/api/v2/erp/titulos/NOTA_{tid}/editar",
        headers=hdr,
        json={
            "numero_doc": "REEmprstimos1",
            "vencimento": "2026-12-18",
            "categoria": "12213 - Extras",
            "ccusto": "12213 - Extras",
            "cnpj": "26.607.445/0001-28",
            "favorecido": "RE Empréstimos[1]",
            "valor": 4988.62,
            "forma_pgto": "Boleto Outros Bancos",
            "descricao": "Empréstimo Consignado Solar — Parcela 1",
            "historico": "Empréstimo Consignado Solar — Parcela 1",
        },
    )
    assert r_ed.status_code == 200, r_ed.text
    ed_json = r_ed.json()
    assert ed_json["descricao"] == "Empréstimo Consignado Solar — Parcela 1"
    assert ed_json["historico"] == "Empréstimo Consignado Solar — Parcela 1"
    assert ed_json["tipo_doc"] == "FOLHA_LOTE"
    assert ed_json["ccusto"].startswith("12213")

    tits_dep = client.get("/api/v2/erp/titulos", headers=hdr).json()["titulos"]
    t_dep = next(t for t in tits_dep if t["db_id"] == tid)
    assert t_dep["descricao"] == "Empréstimo Consignado Solar — Parcela 1"
    assert t_dep["historico"] == "Empréstimo Consignado Solar — Parcela 1"
    assert t_dep["tipo_doc"] == "FOLHA_LOTE"
    assert t_dep["ccusto"].startswith("12213")

    forns = client.get("/api/v2/erp/fornecedores", headers=hdr).json()["fornecedores"]
    solar_forn = next(f for f in forns if f["cnpj_cpf"] == "26607445000128")
    assert solar_forn["razao_social"] == "SOLAR SERVICOS DE APOIO ADMINISTRATIVO LTDA"


def test_parse_aviso_recibo_ferias_pdf_multipagina():
    import io
    from reportlab.pdfgen import canvas
    from app.core.folha_dp_parser import parse_pacote_folha_dp

    paginas_dados = [
        ("ADRIANA SOARES OLIVEIRA SANTOS", "837,51", "62,81", "774,70", None),
        ("ALEX FERREIRA SANTOS", "1.407,10", "561,07", "846,03", "PROVISAO DESC. EMP. CRED. TRAB. FERIAS: 455,54 D"),
        ("AMARILDO FERREIRA DOS ANJOS", "1.420,63", "106,54", "1.314,09", None),
        ("DANIELLE TEIXEIRA DA SILVA", "952,64", "71,44", "881,20", None),
        ("EMILE BRANDAO DO NASCIMENTO", "879,38", "65,95", "813,43", None),
        ("JANICLEIDE OLIVEIRA SILVA", "1.155,55", "86,66", "1.068,89", None),
        ("RUTH FERREIRA SANTOS", "1.540,16", "115,51", "1.424,65", None),
    ]

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for nome, prov, desc, liq, extra in paginas_dados:
        y = 800
        linhas = [
            "AVISO E RECIBO DE FÉRIAS",
            "AVISO PRÉVIO DE FÉRIAS",
            "27/12/2025 A 26/12/2026 28/12/2026 A 06/01/2027 = 10 Dias",
            nome,
        ]
        if extra:
            linhas.append(extra)
        linhas.extend([
            f"Recebi da firma LALUA COMERCIO DE MODAS LTDA - MATRIZ, estabelecida a RUA R MARECHAL ANDREA, 82 em SALVADOR a importância de R$ {liq}",
            f"TOTAL DOS PROVENTOS: {prov} P",
            f"TOTAL DOS DESCONTOS: {desc} D",
            f"TOTAL LIQUIDO: {liq} P",
            "RECIBO DE FÉRIAS",
            "Data: 18/12/2026",
            f"{nome} LALUA COMERCIO DE MODAS LTDA - MATRIZ",
            nome,
        ])
        for ln in linhas:
            c.drawString(40, y, ln)
            y -= 16
        c.showPage()
    c.save()

    lotes = parse_pacote_folha_dp(buf.getvalue(), "FERIAS_MATRIZ.pdf")
    assert len(lotes) == 1
    lote = lotes[0]
    assert lote["tipo_pdf"] == "RECIBO_FERIAS"
    assert lote["filial"] == "LALUA - Matriz"
    assert lote["ccusto"] == "Boah - Matriz"
    assert lote["categoria"] == "21409 - Férias"
    assert lote["competencia"] == "12/2026"
    assert len(lote["colaboradores"]) == 7
    assert lote["total_liquido"] == 7122.99
    mapa = {col["nome"]: col["liquido"] for col in lote["colaboradores"]}
    assert mapa["ADRIANA SOARES OLIVEIRA SANTOS"] == 774.70
    assert mapa["ALEX FERREIRA SANTOS"] == 846.03
    assert mapa["RUTH FERREIRA SANTOS"] == 1424.65
