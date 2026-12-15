from __future__ import annotations

from decimal import Decimal

from app.core.marketing_inbox import (
    extrair_dados_anexo_marketing,
    extrair_dados_texto_marketing,
)


def test_extracao_marketing_valor_sem_milhar_pix_e_boleto_47():
    # 1) Valor sem ponto de milhar (1500,00) + PIX genérico ignorado + vencimento com hífen
    txt = (
        "Segue nota para pagamento via PIX pagamento imediato.\n"
        "Valor do Documento: R$ 1500,00\n"
        "Vencimento: 20-12-2026\n"
        "Prestador: AGENCIA CRIATIVA STUDIO LTDA\n"
    )
    res = extrair_dados_texto_marketing(txt)
    assert res["valor"] == Decimal("1500.00")
    assert res["dt_vencimento"] == "2026-12-20"
    assert "pix" not in res  # não captura a palavra "pagamento" como chave PIX
    assert "AGENCIA CRIATIVA" in res["fornecedor"]

    # 2) Boleto 47 dígitos (valor e vencimento decodificados automaticamente da linha digitável)
    txt_bol = "Boleto bancario\nLinha digitavel: 23793.38128 60000.000003 00000.000400 1 10200000045000\n"
    res_bol = extrair_dados_texto_marketing(txt_bol)
    assert res_bol["codigo_barras"] == "23793381286000000000300000000400110200000045000"
    assert res_bol["valor"] == Decimal("450.00")
    assert res_bol["dt_vencimento"] == "2025-03-14"


def test_extracao_marketing_anexo_xml_nfe():
    xml_nfe = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<nfeProc><NFe><infNFe>"
        "<emit><CNPJ>12345678000199</CNPJ><xNome>GRAFICA EXPRESSA BAHIA LTDA</xNome></emit>"
        "<total><ICMSTot><vNF>2480.50</vNF></ICMSTot></total>"
        "<cobr><dup><dVenc>2026-12-28</dVenc></dup></cobr>"
        "</infNFe></NFe></nfeProc>"
    ).encode("utf-8")
    res = extrair_dados_anexo_marketing(xml_nfe, "nota_grafica.xml", "application/octet-stream")
    assert res["valor"] == Decimal("2480.50")
    assert res["dt_vencimento"] == "2026-12-28"
    assert "GRAFICA EXPRESSA" in res["fornecedor"]
