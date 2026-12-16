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
    monkeypatch.setattr(folha_dp_parser, "_ocr_pagina_pdf", lambda b, idx: paginas_ocr[idx])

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
