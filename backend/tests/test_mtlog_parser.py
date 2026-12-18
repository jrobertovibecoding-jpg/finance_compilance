from __future__ import annotations

import io
from reportlab.pdfgen import canvas

from app.core.mtlog_parser import parse_pacote_mtlog


def _pdf_texto(linhas: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for ln in linhas:
        c.drawString(40, y, ln)
        y -= 16
    c.save()
    return buf.getvalue()


def test_mtlog_lote_e_rpa_solar_nao_trava_mutuo(client):
    bol_pdf = _pdf_texto([
        "Quem vai receber:",
        "MT LOG SOLUCOES E SERVICOS LTDA",
        "Pagador: LALUA COMERCIO DE MODAS LTDA CNPJ/CPF: 10.436.619/0001-05",
        "Beneficiario Final: MT LOG SOLUCOES E SERVICOS LTDA CNPJ/CPF: 15.089.323/0001-70",
        "Data do Documento: 03/12/2026",
        "N° do Documento: 1126",
        "Vencimento: 18/12/2026",
        "07790.00116 12088.004093 09583.641205 5 16640000650125",
        "Valor do Documento 6.501,25",
    ])
    fat_online = _pdf_texto([
        "MT-LOG Solucoes e Servicos LTDA CNPJ: 15.089.323/0001-70",
        "03/11/2026 Boah Online Raiete Entrega Karine Campos Alphaville 1 R$ 17,50",
        "Total da Fatura: R$ 5.468,75",
        "Vencimento: 18/12/2026",
    ])
    fat_barra = _pdf_texto([
        "MT-LOG Solucoes e Servicos LTDA CNPJ: 15.089.323/0001-70",
        "05/11/2026 Boah Barra Waillyn Entrega Paula Blossi Graça R$ 17,50",
        "Total da Fatura: R$ 157,50",
        "Vencimento: 18/12/2026",
    ])
    fat_demais = _pdf_texto([
        "MT-LOG Solucoes e Servicos LTDA CNPJ: 15.089.323/0001-70",
        "03/11/2026 Boah SDB Bruna Entrega Bruna Milcent Horto R$ 17,50",
        "Total da Fatura: R$ 875,00",
        "Vencimento: 18/12/2026",
    ])

    res = parse_pacote_mtlog([
        ("Boleto_MTLOG.pdf", bol_pdf),
        ("Boah Online.pdf", fat_online),
        ("Boah Barra.pdf", fat_barra),
        ("Boah SDB.pdf", fat_demais),
    ])
    assert res["success"] is True
    assert res["conciliacao"]["bateu_exato"] is True
    assert res["conciliacao"]["valor_boleto"] == 6501.25
    assert res["conciliacao"]["total_faturas"] == 6501.25
    assert res["documento"]["numero_doc"] == "1126"
    assert res["documento"]["vencimento"] == "2026-12-18"
    assert res["documento"]["rateios"][0]["loja"] == "E-commerce / Boah Online"
    assert res["documento"]["rateios"][0]["categoria"] == "22201 - Entregas On-line"

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA MTLOG TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto",
            "admin_email": "mtlog_rpa@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    ).json()
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}
    assert client.post("/api/v2/centros-custo/padronizar-estrutura", headers=hdr).status_code == 200

    # Endpoint HTTP /parse-mtlog
    r_mt = client.post(
        "/api/v2/erp/lancar-despesa/parse-mtlog",
        headers=hdr,
        files=[
            ("files", ("Boleto.pdf", bol_pdf, "application/pdf")),
            ("files", ("Boah Online.pdf", fat_online, "application/pdf")),
            ("files", ("Boah Barra.pdf", fat_barra, "application/pdf")),
            ("files", ("Boah SDB.pdf", fat_demais, "application/pdf")),
        ],
    )
    assert r_mt.status_code == 200, r_mt.text
    assert r_mt.json()["conciliacao"]["bateu_exato"] is True

    # Solar: primeiro lança em Contrato de Mútuo (22701), depois em Transferência/Repasse via RPA (RECIBO) -> não trava em 22701
    r_s1 = client.post(
        "/api/v2/erp/gravar-documento",
        headers=hdr,
        json={
            "tipo_doc": "CONTRATO",
            "numero_doc": "MUT-01",
            "favorecido": "SOLAR SERVICOS DE APOIO ADMINISTRATIVO LTDA",
            "cnpj": "26.607.445/0001-28",
            "data_emissao": "2026-12-17",
            "vencimento": "2026-12-17",
            "valor_bruto": 1000.00,
            "ccusto": "22701 - Contrato de Mutuo - Débito",
        },
    )
    assert r_s1.status_code == 200, r_s1.text

    r_s2 = client.post(
        "/api/v2/erp/gravar-documento",
        headers=hdr,
        json={
            "tipo_doc": "RECIBO",
            "numero_doc": "RPA-SOLAR-01",
            "favorecido": "SOLAR SERVICOS DE APOIO ADMINISTRATIVO LTDA",
            "cnpj": "26.607.445/0001-28",
            "data_emissao": "2026-12-18",
            "vencimento": "2026-12-18",
            "valor_bruto": 850.00,
            "ccusto": "22702 - Transferência / Repasse Solar (Entre Empresas)",
        },
    )
    assert r_s2.status_code == 200, r_s2.text
    r_tits = client.get("/api/v2/erp/titulos", headers=hdr).json()["titulos"]
    t_rpa = next(t for t in r_tits if t["numero_doc"] == "RPA-SOLAR-01")
    assert "22702" in t_rpa["ccusto"]
