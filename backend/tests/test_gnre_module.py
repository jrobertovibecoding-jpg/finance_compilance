from __future__ import annotations

import io
import zipfile
from decimal import Decimal

import pytest

from app.core import gnre_engine


def _xml_nfe(
    chave: str,
    nnf: str,
    uf_emit: str,
    uf_dest: str,
    mun_dest: str = "SALVADOR",
    ibge_dest: str = "3550308",
    v_difal: str = "120.50",
    v_fcp: str = "15.00",
    uf_entrega: str | None = None,
) -> str:
    entrega_blk = f"<entrega><UF>{uf_entrega}</UF></entrega>" if uf_entrega else ""
    return f"""<?xml version="1.0" encoding="utf-8"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
  <NFe>
    <infNFe Id="NFe{chave}" versao="4.00">
      <ide>
        <nNF>{nnf}</nNF>
        <serie>1</serie>
        <dhEmi>2026-12-08T10:15:00-03:00</dhEmi>
      </ide>
      <emit>
        <CNPJ>10436619000105</CNPJ>
        <xNome>LALUA COMERCIO DE MODAS LTDA</xNome>
        <enderEmit>
          <xLgr>AV TANCREDO NEVES</xLgr>
          <nro>100</nro>
          <cMun>2927408</cMun>
          <UF>{uf_emit}</UF>
          <CEP>41820020</CEP>
        </enderEmit>
      </emit>
      <dest>
        <CPF>12345678909</CPF>
        <xNome>CLIENTE TESTE {uf_dest}</xNome>
        <enderDest>
          <xMun>{mun_dest}</xMun>
          <cMun>{ibge_dest}</cMun>
          <UF>{uf_dest}</UF>
        </enderDest>
      </dest>
      {entrega_blk}
      <total>
        <ICMSTot>
          <vICMSUFDest>{v_difal}</vICMSUFDest>
          <vFCPUFDest>{v_fcp}</vFCPUFDest>
        </ICMSTot>
      </total>
    </infNFe>
  </NFe>
</nfeProc>"""


def test_extrair_dados_nfe_difal_e_validacoes():
    chave_sp = "29261210436619000105550010000010011000001001"
    dados_sp = gnre_engine.extrair_dados_nfe_difal(
        _xml_nfe(chave_sp, "1001", "BA", "SP", mun_dest="SAO PAULO", ibge_dest="3550308", v_difal="100.00", v_fcp="12.50")
    )
    assert dados_sp["tipo_guia"] == "DARE_SP"
    assert dados_sp["uf_favorecida"] == "SP"
    assert dados_sp["valor_difal"] == Decimal("100.00")
    assert dados_sp["valor_fcp"] == Decimal("12.50")
    assert dados_sp["valor_total"] == Decimal("112.50")

    chave_es = "29261210436619000105550010000010021000001002"
    dados_es = gnre_engine.extrair_dados_nfe_difal(
        _xml_nfe(chave_es, "1002", "BA", "ES", mun_dest="VITORIA", ibge_dest="3205309", v_difal="80.00", v_fcp="0.00")
    )
    assert dados_es["tipo_guia"] == "DUA_ES"
    assert dados_es["dest_ibge"] == "3205309"

    chave_rj = "29261210436619000105550010000010031000001003"
    dados_rj = gnre_engine.extrair_dados_nfe_difal(
        _xml_nfe(chave_rj, "1003", "BA", "RJ", mun_dest="RIO DE JANEIRO", ibge_dest="3304557", v_difal="50.00", v_fcp="10.00")
    )
    assert dados_rj["tipo_guia"] == "GNRE"
    assert dados_rj["uf_favorecida"] == "RJ"

    # Interna BA -> BA deve ser rejeitada
    with pytest.raises(ValueError, match="Operação interna"):
        gnre_engine.extrair_dados_nfe_difal(_xml_nfe(chave_sp, "1004", "BA", "BA"))

    # Divergência entrega != dest deve ser rejeitada
    with pytest.raises(ValueError, match="difere da UF de Entrega"):
        gnre_engine.extrair_dados_nfe_difal(_xml_nfe(chave_sp, "1005", "BA", "SP", uf_entrega="MG"))


def test_geradores_xml_lote_sp_e_dua_es_e_parser_retorno():
    chave_sp = "29261210436619000105550010000010011000001001"
    dados_sp = gnre_engine.extrair_dados_nfe_difal(
        _xml_nfe(chave_sp, "1001", "BA", "SP", mun_dest="SAO PAULO", ibge_dest="3550308", v_difal="100.00", v_fcp="12.50")
    )
    dados_sp["dt_vencimento"] = "2026-12-15"
    dados_sp["dt_pagamento"] = "2026-12-15"
    xml_sp = gnre_engine.gerar_xml_lote_sp_raw([dados_sp], {"cnpj": "10436619000105", "razao_social": "LALUA", "uf": "BA"})
    assert "<TLote_GNRE" in xml_sp
    assert "<ufFavorecida>SP</ufFavorecida>" in xml_sp
    assert "<codigo>55</codigo>" in xml_sp
    assert '<valor tipo="11">112.50</valor>' in xml_sp
    assert '<valor tipo="21">112.50</valor>' in xml_sp

    dua_xml = gnre_engine.construir_xml_dua_emissao(
        {
            "emit_cnpj": "10436619000105",
            "dest_doc": "12345678909",
            "data_emissao_nf": "2026-12-08",
            "dt_vencimento": "2026-12-15",
            "dt_pagamento": "2026-12-15",
            "dest_ibge": "3205309",
            "numero_nf": "1002",
            "chave_nfe": "29261210436619000105550010000010021000001002",
            "valor_total": Decimal("80.00"),
        }
    )
    assert "<cMun>57053</cMun>" in dua_xml
    assert "<cArea>1902</cArea>" in dua_xml
    assert "<cServ>3867</cServ>" in dua_xml
    assert "<fPix>true</fPix>" in dua_xml

    proc = gnre_engine.extrair_resultado_lote_gnre(
        "<TResultLote_GNRE><situacaoProcess><codigo>400</codigo></situacaoProcess></TResultLote_GNRE>"
    )
    assert proc["em_processamento"] is True

    ret_ok = gnre_engine.extrair_resultado_lote_gnre(
        """<TResultLote_GNRE>
          <situacaoProcess><codigo>402</codigo><descricao>Processado</descricao></situacaoProcess>
          <resultado>
            <guia>
              <ufFavorecida>RJ</ufFavorecida>
              <situacaoGuia>0</situacaoGuia>
              <documentoOrigem>1003</documentoOrigem>
              <codigoBarras>85810000000600000280202612150000000010030001</codigoBarras>
              <linhaDigitavel>858100000006000002802026121500000000100300010001</linhaDigitavel>
              <nossoNumero>99887766</nossoNumero>
              <valorGNRE>60.00</valorGNRE>
              <dataVencimento>2026-12-15</dataVencimento>
            </guia>
          </resultado>
        </TResultLote_GNRE>"""
    )
    assert ret_ok["em_processamento"] is False
    assert len(ret_ok["guias"]) == 1
    assert ret_ok["guias"][0]["numero_controle"] == "99887766"


def test_fluxo_completo_gnre_dua_es_lote_sp_e_lancamento(client, monkeypatch):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA GNRE Test",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Fiscal",
            "admin_email": "roberto.gnre@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    chave_sp = "29261210436619000105550010000020011000002001"
    chave_es = "29261210436619000105550010000020021000002002"
    chave_rj = "29261210436619000105550010000020031000002003"

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("nf_sp.xml", _xml_nfe(chave_sp, "2001", "BA", "SP", mun_dest="SAO PAULO", ibge_dest="3550308", v_difal="100.00", v_fcp="15.00"))
        zf.writestr("nf_es.xml", _xml_nfe(chave_es, "2002", "BA", "ES", mun_dest="VITORIA", ibge_dest="3205309", v_difal="85.00", v_fcp="0.00"))
        zf.writestr("nf_rj.xml", _xml_nfe(chave_rj, "2003", "BA", "RJ", mun_dest="RIO DE JANEIRO", ibge_dest="3304557", v_difal="50.00", v_fcp="10.00"))

    imp = client.post(
        "/api/v2/gnre/importar-nfe",
        headers=headers,
        data={"dt_vencimento": "2026-12-20"},
        files={"arquivos": ("lote_nfes.zip", zip_buf.getvalue(), "application/zip")},
    )
    assert imp.status_code == 200, imp.text
    imp_data = imp.json()
    assert len(imp_data["importadas"]) == 3
    assert len(imp_data["erros"]) == 0

    por_uf = {g["uf_favorecida"]: g for g in imp_data["importadas"]}
    assert por_uf["SP"]["status"] == "AGUARDANDO_DARE_SP"
    assert por_uf["ES"]["status"] == "PENDENTE_EMISSAO"
    assert por_uf["RJ"]["status"] == "PENDENTE_EMISSAO"

    # 1. Exportar Lote XML SP
    lote_sp = client.post(
        "/api/v2/gnre/lote-sp-xml",
        headers=headers,
        json={"guia_ids": [por_uf["SP"]["id"]], "dt_vencimento": "2026-12-20"},
    )
    assert lote_sp.status_code == 200, lote_sp.text
    assert "<ufFavorecida>SP</ufFavorecida>" in lote_sp.text

    # 2. Mock Certificado A1 e Webservices SEFAZ-ES / GNRE-PE
    monkeypatch.setattr("app.api.v2.gnre._obter_certificado_a1", lambda db, tid: (b"FAKE_PFX", "1234", None))
    monkeypatch.setattr(
        gnre_engine,
        "emitir_dua_es",
        lambda dados, pfx, senha, ambiente="PRODUCAO": {
            "nDua": "202600001234",
            "nBar": "85890000000850000280202612200000000020020001",
        },
    )
    monkeypatch.setattr(
        gnre_engine,
        "obter_pdf_dua_es",
        lambda n_dua, cnpj, pfx, senha, ambiente="PRODUCAO": b"%PDF-1.4\n%%EOF",
    )
    monkeypatch.setattr(
        gnre_engine,
        "enviar_lote_gnre",
        lambda lista, emp, pfx, senha, ambiente="PRODUCAO": "RECIBO-RJ-001",
    )
    monkeypatch.setattr(
        gnre_engine,
        "consultar_lote_gnre",
        lambda recibo, pfx, senha, ambiente="PRODUCAO": f"""<TResultLote_GNRE>
          <situacaoProcess><codigo>402</codigo></situacaoProcess>
          <resultado>
            <guia>
              <ufFavorecida>RJ</ufFavorecida>
              <situacaoGuia>0</situacaoGuia>
              <documentoOrigem>2003</documentoOrigem>
              <codigoBarras>85810000000600000280202612200000000020030001</codigoBarras>
              <linhaDigitavel>858100000006000002802026122000000000200300010001</linhaDigitavel>
              <nossoNumero>777888</nossoNumero>
              <valorGNRE>60.00</valorGNRE>
              <dataVencimento>2026-12-20</dataVencimento>
              <chave>{chave_rj}</chave>
            </guia>
          </resultado>
        </TResultLote_GNRE>""",
    )

    em = client.post(
        "/api/v2/gnre/emitir",
        headers=headers,
        json={
            "guia_ids": [por_uf["ES"]["id"], por_uf["RJ"]["id"]],
            "ambiente": "PRODUCAO",
            "dt_vencimento": "2026-12-20",
            "lancar_automatico": True,
        },
    )
    assert em.status_code == 200, em.text
    em_data = em.json()
    assert len(em_data["emitidas"]) == 2
    assert len(em_data["erros"]) == 0
    for g in em_data["emitidas"]:
        assert g["status"] == "LANCADO"
        assert g["titulo_id"]

    # Documentos (PDF no ES e Espelho HTML no RJ)
    doc_es = client.get(f"/api/v2/gnre/guias/{por_uf['ES']['id']}/documento", headers=headers)
    assert doc_es.status_code == 200
    assert doc_es.headers["content-type"].startswith("application/pdf")

    doc_rj = client.get(f"/api/v2/gnre/guias/{por_uf['RJ']['id']}/documento", headers=headers)
    assert doc_rj.status_code == 200
    assert "text/html" in doc_rj.headers["content-type"]
    assert "<svg" in doc_rj.text

    # 3. Retorno DARE-SP -> vincula e lança automaticamente no Contas a Pagar
    monkeypatch.setattr(
        gnre_engine,
        "parse_retorno_dare_sp",
        lambda raw, filename="": [
            {
                "arquivo": "DARE_2001.pdf",
                "linha_digitavel": "858700000011500002802026122000000000200100010001",
                "codigo_barras": "85870000001150000280202612200000000020010001",
                "nota_fiscal": "2001",
                "chave_nfe": chave_sp,
                "dt_vencimento": "2026-12-20",
                "valor": 115.0,
                "pdf_bytes": b"%PDF-1.4\n%%EOF",
            }
        ],
    )
    ret_sp = client.post(
        "/api/v2/gnre/importar-retorno-sp",
        headers=headers,
        data={"lancar_automatico": "true"},
        files={"arquivo": ("retorno_sp.zip", b"ZIPDUMMY", "application/zip")},
    )
    assert ret_sp.status_code == 200, ret_sp.text
    assert len(ret_sp.json()["vinculadas"]) == 1
    assert ret_sp.json()["vinculadas"][0]["status"] == "LANCADO"

    # Confirma todos os 3 títulos gravados no Contas a Pagar com forma_pgto="GUIA"
    tits_resp = client.get("/api/v2/titulos", headers=headers)
    assert tits_resp.status_code == 200, tits_resp.text
    itens = tits_resp.json().get("items") or tits_resp.json().get("titulos") or []
    guias_cp = [t for t in itens if t.get("forma_pgto") == "GUIA"]
    assert len(guias_cp) == 3
    assert any(t.get("cod_barras") == "85890000000850000280202612200000000020020001" for t in guias_cp)


def test_microvix_b2c_envelope_e_parser(monkeypatch):
    import json
    import requests

    xml_req = gnre_engine.montar_xml_b2c_consulta_nfe(
        user="linx_b2c",
        password="segredo&<1>",
        chave="CHAVE-GUID-123",
        cnpj_emp="10.436.619/0001-05",
        data_inicial="2026-12-01",
        data_fim="2026-12-09",
        timestamp=0,
    )
    assert "<Name>B2CConsultaNFe</Name>" in xml_req
    assert '<Parameter id="cnpjEmp">10436619000105</Parameter>' in xml_req
    assert "segredo&amp;&lt;1&gt;" in xml_req

    chave_sp = "29261210436619000105550010000030011000003001"
    xml_nfe_ok = _xml_nfe(chave_sp, "3001", "BA", "SP")

    class _FakeResp:
        status_code = 200
        text = "\ufeff" + json.dumps({
            "ResponseData": [
                {"documento": "3001", "chave_nfe": chave_sp, "xml": xml_nfe_ok, "valor_nota": "538,2000", "timestamp": "12345"},
                {"documento": "3001", "chave_nfe": chave_sp, "xml": xml_nfe_ok, "valor_nota": "538,2000"},
                {"documento": "3002", "chave_nfe": "X", "xml": "<xml/>", "valor_nota": 10.0},
            ]
        })

    monkeypatch.setattr(requests, "post", lambda *a, **kw: _FakeResp())
    notas = gnre_engine.consultar_nfe_microvix_b2c(
        user="linx_b2c",
        password="123",
        chave="CHAVE-GUID-123",
        cnpj_emp="10436619000105",
        data_inicial="2026-12-01",
        data_fim="2026-12-09",
    )
    assert len(notas) == 1
    assert notas[0]["documento"] == "3001"
    assert notas[0]["chave_nfe"] == chave_sp
    assert notas[0]["valor_nota"] == 538.2
    assert notas[0]["timestamp"] == 12345


def test_fluxo_microvix_b2c_config_e_sincronizacao(client, monkeypatch):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA Microvix B2C",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto B2C",
            "admin_email": "roberto.b2c@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    cfg_put = client.put(
        "/api/v2/gnre/microvix/config",
        headers=headers,
        json={
            "microvix_user": "linx_b2c",
            "microvix_password": "SenhaB2C@SuperSecreta",
            "microvix_chave": "chave-integracao-abc",
            "microvix_cnpj": "10.436.619/0001-05",
        },
    )
    assert cfg_put.status_code == 200, cfg_put.text
    cfg_data = cfg_put.json()["config"]
    assert cfg_data["tem_senha"] is True
    assert cfg_data["configurada"] is True
    assert "SenhaB2C@SuperSecreta" not in cfg_put.text

    cfg_get = client.get("/api/v2/gnre/microvix/config", headers=headers)
    assert cfg_get.status_code == 200
    assert cfg_get.json()["config"]["microvix_cnpj"] == "10436619000105"

    chave_ba = "29261210436619000105550010000040011000004001"
    chave_sp = "29261210436619000105550010000040021000004002"
    chave_es = "29261210436619000105550010000040031000004003"

    monkeypatch.setattr(
        gnre_engine,
        "consultar_nfe_microvix_b2c",
        lambda **kw: [
            {
                "documento": "4001",
                "chave_nfe": chave_ba,
                "xml": _xml_nfe(chave_ba, "4001", "BA", "BA"),
            },
            {
                "documento": "4002",
                "chave_nfe": chave_sp,
                "xml": _xml_nfe(chave_sp, "4002", "BA", "SP", mun_dest="SAO PAULO", ibge_dest="3550308", v_difal="90.00", v_fcp="10.00"),
            },
            {
                "documento": "4003",
                "chave_nfe": chave_es,
                "xml": _xml_nfe(chave_es, "4003", "BA", "ES", mun_dest="VITORIA", ibge_dest="3205309", v_difal="70.00", v_fcp="0.00"),
            },
        ],
    )

    sync1 = client.post(
        "/api/v2/gnre/microvix/sincronizar",
        headers=headers,
        json={"data_inicial": "2026-12-01", "data_fim": "2026-12-09", "dt_vencimento": "2026-12-20"},
    )
    assert sync1.status_code == 200, sync1.text
    s1 = sync1.json()
    assert s1["total_lidas"] == 3
    assert s1["sem_difal_ou_internas"] == 1
    assert len(s1["importadas"]) == 2
    assert len(s1["erros"]) == 0

    # Re-execução idempotente sem duplicar registros
    sync2 = client.post(
        "/api/v2/gnre/microvix/sincronizar",
        headers=headers,
        json={"data_inicial": "2026-12-01", "data_fim": "2026-12-09", "dt_vencimento": "2026-12-20"},
    )
    assert sync2.status_code == 200, sync2.text
    lista = client.get("/api/v2/gnre/guias", headers=headers).json()["guias"]
    assert len(lista) == 2


def _pdf_pesquisa_microvix(linhas: list[str]) -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    y = 800
    for ln in linhas:
        c.drawString(40, y, ln)
        y -= 14
    c.save()
    return buf.getvalue()


def test_extrair_nfs_em_aberto_microvix_pdf_e_janelas():
    pdf_bytes = _pdf_pesquisa_microvix([
        "Pesquisa de contas a pagar",
        "17/09/2026 455816 / 1 53336/2 1/1 18/09/2026 R$ 48,90 BAHIA SECRETARIA DA FAZENDA",
        "24/09/2026 456886 / 1 53500/2 1/1 25/09/2026 R$ 66,75 BAHIA SECRETARIA DA FAZENDA",
        "28/09/2026 457715 / 1 53567/2 1/1 29/09/2026 R$ 31,49 BAHIA SECRETARIA DA FAZENDA",
        "13/10/2026 460118 / 1 53801/2 1/1 14/10/2026 R$ 27,06 BAHIA SECRETARIA DA FAZENDA",
        "07/12/2026 472007 / 1 55305/2 1/1 08/12/2026 R$ 36,24 BAHIA SECRETARIA DA FAZENDA",
    ])
    res = gnre_engine.extrair_nfs_em_aberto_microvix_pdf(pdf_bytes)
    assert res["nfs"] == ["53336", "53500", "53567", "53801", "55305"]
    assert res["total_valor"] == 210.44
    assert res["janelas"] == [
        ("2026-09-17", "2026-09-17"),
        ("2026-09-24", "2026-09-28"),
        ("2026-10-13", "2026-10-13"),
        ("2026-12-07", "2026-12-07"),
    ]


def test_fluxo_microvix_sincronizar_pdf_aberto_nao_traz_pagas(client, monkeypatch):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA Filtro PDF Aberto",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Filtro",
            "admin_email": "roberto.filtro@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    client.put(
        "/api/v2/gnre/microvix/config",
        headers=headers,
        json={
            "microvix_user": "linx_b2c",
            "microvix_password": "linx_b2c",
            "microvix_chave": "chave-abc",
            "microvix_cnpj": "10436619000105",
        },
    )

    pdf_aberto = _pdf_pesquisa_microvix([
        "Pesquisa de contas a pagar",
        "17/09/2026 455816 / 1 53336/2 1/1 18/09/2026 R$ 48,90 BAHIA SECRETARIA DA FAZENDA",
        "07/12/2026 472007 / 1 55305/2 1/1 08/12/2026 R$ 36,24 BAHIA SECRETARIA DA FAZENDA",
    ])

    ch_53336 = "29260910436619000105550020000533361000053336"
    ch_54000_paga = "29260910436619000105550020000540001000054000"
    ch_55305 = "29261210436619000105550020000553051000055305"

    # Linx retorna todas as notas da janela, incluindo a 54000 que JÁ FOI PAGA (fora do PDF)
    monkeypatch.setattr(
        gnre_engine,
        "consultar_nfe_microvix_b2c",
        lambda **kw: [
            {
                "documento": "53336",
                "chave_nfe": ch_53336,
                "xml": _xml_nfe(ch_53336, "53336", "BA", "SP", mun_dest="SAO PAULO", ibge_dest="3550308", v_difal="48.90", v_fcp="0.00"),
            },
            {
                "documento": "54000",
                "chave_nfe": ch_54000_paga,
                "xml": _xml_nfe(ch_54000_paga, "54000", "BA", "RJ", mun_dest="RIO DE JANEIRO", ibge_dest="3304557", v_difal="99.99", v_fcp="0.00"),
            },
            {
                "documento": "55305",
                "chave_nfe": ch_55305,
                "xml": _xml_nfe(ch_55305, "55305", "BA", "ES", mun_dest="VITORIA", ibge_dest="3205309", v_difal="36.24", v_fcp="0.00"),
            },
        ],
    )

    resp = client.post(
        "/api/v2/gnre/microvix/sincronizar-pdf-aberto",
        headers=headers,
        data={"dt_vencimento": "2026-12-10"},
        files={"arquivo": ("em_aberto.pdf", pdf_aberto, "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["total_pdf"] == 2
    assert d["total_lidas_linx"] == 2
    nfs_importadas = sorted(g["numero_nf"] for g in d["importadas"])
    assert nfs_importadas == ["53336", "55305"]
    assert "54000" not in nfs_importadas


def test_pacote_guias_e_nfs_gnre_e_retorno_sp_e_classificacao_cp(client, monkeypatch):
    from pypdf import PdfReader, PdfWriter
    from openpyxl import load_workbook
    from app.db.models import PlanoConta, Titulo
    from app.db.session import get_sessionmaker, set_rls_context

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA PACOTE GNRE TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto GNRE",
            "admin_email": "roberto.pacote@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    # Garante existência do plano 22309 - GNRE no tenant
    db = get_sessionmaker()()
    try:
        set_rls_context(db, tenant_id)
        pc = db.query(PlanoConta).filter(PlanoConta.tenant_id == tenant_id, PlanoConta.codigo == "22309").first()
        if not pc:
            pc = PlanoConta(
                tenant_id=tenant_id,
                codigo="22309",
                nome="GNRE",
                macro_grupo="223 - Impostos",
                tipo="DESPESA",
                dre_grupo="IMPOSTOS",
            )
            db.add(pc)
            db.commit()
        pc_gnre_id = pc.id
    finally:
        db.close()

    ch_sp1 = "29261110436619000105550020000545881048645304"
    ch_sp2 = "29261110436619000105550020000545971052172546"
    xml1 = _xml_nfe(ch_sp1, "54588", "BA", "SP", mun_dest="SAO PAULO", ibge_dest="3550308", v_difal="32.18", v_fcp="0.00")
    xml2 = _xml_nfe(ch_sp2, "54597", "BA", "SP", mun_dest="SANTOS", ibge_dest="3548500", v_difal="146.70", v_fcp="0.00")

    r_imp = client.post(
        "/api/v2/gnre/importar-nfe",
        headers=headers,
        data={"dt_vencimento": "2026-12-10"},
        files=[
            ("arquivos", ("nf54588.xml", xml1.encode("utf-8"), "application/xml")),
            ("arquivos", ("nf54597.xml", xml2.encode("utf-8"), "application/xml")),
        ],
    )
    assert r_imp.status_code == 200, r_imp.text
    ids_sp = [g["id"] for g in r_imp.json()["importadas"]]
    assert len(ids_sp) == 2

    # Exportar Lote SP atualizando dt_vencimento para 2026-12-11
    r_lote = client.post(
        "/api/v2/gnre/lote-sp-xml",
        headers=headers,
        json={"guia_ids": ids_sp, "dt_vencimento": "2026-12-11", "dt_pagamento": "2026-12-11"},
    )
    assert r_lote.status_code == 200, r_lote.text
    assert "<dataVencimento>2026-12-11</dataVencimento>" in r_lote.text

    # Verifica que dt_vencimento foi sincronizada no banco
    r_list = client.get("/api/v2/gnre/guias", headers=headers)
    assert all(g["dt_vencimento"] == "2026-12-11" for g in r_list.json()["guias"])

    def _pdf_blank_bytes() -> bytes:
        w = PdfWriter()
        w.add_blank_page(width=595, height=842)
        b = io.BytesIO()
        w.write(b)
        return b.getvalue()

    pdf1_b = _pdf_blank_bytes()
    pdf2_b = _pdf_blank_bytes()

    # Simula retorno .zip do portal DARE-SP
    monkeypatch.setattr(
        gnre_engine,
        "parse_retorno_dare_sp",
        lambda raw, filename="": [
            {
                "arquivo": "dare_54588.pdf",
                "linha_digitavel": "85810000000-4 32180200202-1 61211000000-7 00000054588-3",
                "codigo_barras": "85810000000321802002026121100000000000054588",
                "nota_fiscal": "54588",
                "chave_nfe": ch_sp1,
                "dt_vencimento": "2026-12-11",
                "valor": 32.18,
                "pdf_bytes": pdf1_b,
            },
            {
                "arquivo": "dare_54597.pdf",
                "linha_digitavel": "85810000001-2 46700200202-9 61211000000-7 00000054597-5",
                "codigo_barras": "85810000001467002002026121100000000000054597",
                "nota_fiscal": "54597",
                "chave_nfe": ch_sp2,
                "dt_vencimento": "2026-12-11",
                "valor": 146.70,
                "pdf_bytes": pdf2_b,
            },
        ],
    )

    r_ret = client.post(
        "/api/v2/gnre/importar-retorno-sp",
        headers=headers,
        data={"lancar_automatico": "true"},
        files={"arquivo": ("retorno_sp.zip", b"PK\x03\x04fakezip", "application/zip")},
    )
    assert r_ret.status_code == 200, r_ret.text
    vinc = r_ret.json()["vinculadas"]
    assert len(vinc) == 2
    assert all(g["status"] == "LANCADO" and g["titulo_id"] for g in vinc)

    # Verifica plano_conta_id 22309 - GNRE nos títulos criados no CP
    db2 = get_sessionmaker()()
    try:
        set_rls_context(db2, tenant_id)
        tits = db2.query(Titulo).filter(Titulo.tenant_id == tenant_id, Titulo.tipo_documento == "DARE_SP").all()
        assert len(tits) == 2
        assert all(t.plano_conta_id == pc_gnre_id for t in tits)
    finally:
        db2.close()

    # Gera Pacote Guias + NFs (.ZIP)
    r_zip = client.post(
        "/api/v2/gnre/pacote-guias",
        headers=headers,
        json={"guia_ids": [g["id"] for g in vinc], "formato": "zip", "titulo_lote": "Lote DARE-SP Teste"},
    )
    assert r_zip.status_code == 200, r_zip.text
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        nomes = set(zf.namelist())
        assert "00_Relacao_Guias_e_NFs.xlsx" in nomes
        assert "01_Capa_e_Guias_Imprimir.html" in nomes
        assert "02_Guias_PDF_Unificado.pdf" in nomes
        assert any(n.startswith("guias_individuais/DARE_SP_SP_NF54588") for n in nomes)
        assert any(n.startswith("guias_individuais/DARE_SP_SP_NF54597") for n in nomes)

        # Confere 2 páginas no PDF unificado
        rd = PdfReader(io.BytesIO(zf.read("02_Guias_PDF_Unificado.pdf")))
        assert len(rd.pages) == 2

        # Confere abas da planilha Excel
        wb = load_workbook(io.BytesIO(zf.read("00_Relacao_Guias_e_NFs.xlsx")))
        assert wb.sheetnames == ["Guias x NFs", "Resumo por UF"]
        ws = wb["Guias x NFs"]
        assert ws.cell(row=2, column=1).value == "54588"
        assert ws.cell(row=3, column=1).value == "54597"

        html_capa = zf.read("01_Capa_e_Guias_Imprimir.html").decode("utf-8")
        assert "54588" in html_capa and "54597" in html_capa and ch_sp1 in html_capa

    # Formatos individuais html e xlsx
    r_html = client.post("/api/v2/gnre/pacote-guias", headers=headers, json={"formato": "html"})
    assert r_html.status_code == 200
    assert "Relação Completa: Guias × NFs Relacionadas" in r_html.text

    r_xlsx = client.post("/api/v2/gnre/pacote-guias", headers=headers, json={"formato": "xlsx"})
    assert r_xlsx.status_code == 200
    wb_dir = load_workbook(io.BytesIO(r_xlsx.content))
    assert wb_dir["Resumo por UF"].cell(row=2, column=1).value == "SP"


def test_gnre_pdf_oficial_sefaz_incluirPDFGuias_e_espelho_oficial(client, monkeypatch):
    """Garante <incluirPDFGuias>S</incluirPDFGuias> no SOAP, divisão de <pdfGuias>,
    busca sob demanda por recibo_lote e layout oficial 2 vias no espelho HTML."""
    import base64
    import uuid
    from pypdf import PdfReader
    from reportlab.pdfgen import canvas as rl_canvas
    from app.api.v2 import gnre as gnre_router
    from app.db.models import GnreGuia
    from app.db.session import get_sessionmaker, set_rls_context

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA PDF OFICIAL TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto GNRE PDF",
            "admin_email": "roberto.pdf.oficial@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    # 1) Verifica se consultar_lote_gnre envia <incluirPDFGuias>S</incluirPDFGuias> no SOAP XML
    captured_xmls: list[str] = []

    def fake_soap_post(endpoint, soap_action, soap_envelope, pfx_bytes, senha, timeout=35):
        captured_xmls.append(soap_envelope)
        return 200, """<?xml version="1.0" encoding="utf-8"?>
        <soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope">
          <soap:Body>
            <gnreRespostaMsg xmlns="http://www.gnre.pe.gov.br/webservice/GnreResultadoLote">
              <TResultLote_GNRE xmlns="http://www.gnre.pe.gov.br/wsdl/consultar">
                <ambiente>1</ambiente>
                <numeroRecibo>26000612299938</numeroRecibo>
                <situacaoProcess><codigo>402</codigo><descricao>Lote processado com sucesso</descricao></situacaoProcess>
              </TResultLote_GNRE>
            </gnreRespostaMsg>
          </soap:Body>
        </soap:Envelope>"""

    monkeypatch.setattr(gnre_engine, "_post_soap_mtls", fake_soap_post)
    gnre_engine.consultar_lote_gnre("26000612299938", b"pfx", "123", ambiente="PRODUCAO")
    assert captured_xmls
    assert "<incluirPDFGuias>S</incluirPDFGuias>" in captured_xmls[0]

    # 2) Gera PDF oficial sintético com 2 páginas (ordem invertida propositalmente p/ testar match por texto)
    buf_pdf = io.BytesIO()
    c = rl_canvas.Canvas(buf_pdf)
    c.drawString(72, 720, "GNRE OFICIAL SEFAZ - Controle: 0000000203739999 - Doc 55218")
    c.showPage()
    c.drawString(72, 720, "GNRE OFICIAL SEFAZ - Controle: 0000000203732129 - Doc 55217")
    c.showPage()
    c.save()
    pdf_lote_b64 = base64.b64encode(buf_pdf.getvalue()).decode("ascii")

    xml_com_pdf = f"""<?xml version="1.0" encoding="utf-8"?>
    <TResultLote_GNRE xmlns="http://www.gnre.pe.gov.br">
      <situacaoProcess><codigo>402</codigo><descricao>Lote Processado com Sucesso</descricao></situacaoProcess>
      <resultado>
        <guia>
          <situacaoGuia>0</situacaoGuia>
          <documentoOrigem>55217</documentoOrigem>
          <chaveNFe>29261210436619000105550020000552171063404967</chaveNFe>
          <nossoNumero>0000000203732129</nossoNumero>
          <codigoBarras>85800000000551602912632450100000004203732129009</codigoBarras>
          <linhaDigitavel>858000000003551602912632450100000004203732129009</linhaDigitavel>
          <dataVencimento>2026-12-11</dataVencimento>
        </guia>
        <guia>
          <situacaoGuia>0</situacaoGuia>
          <documentoOrigem>55218</documentoOrigem>
          <chaveNFe>29261210436619000105550020000552181063404968</chaveNFe>
          <nossoNumero>0000000203739999</nossoNumero>
          <codigoBarras>85800000000880002912632450100000004203739999009</codigoBarras>
          <linhaDigitavel>85800000000880002912632450100000004203739999009</linhaDigitavel>
          <dataVencimento>2026-12-11</dataVencimento>
        </guia>
      </resultado>
      <pdfGuias>{pdf_lote_b64}</pdfGuias>
    </TResultLote_GNRE>"""

    res_ext = gnre_engine.extrair_resultado_lote_gnre(xml_com_pdf)
    assert res_ext["pdf_guias_b64"] == pdf_lote_b64
    mapa = gnre_engine.separar_pdf_lote_gnre(res_ext["pdf_guias_b64"], res_ext["guias"])
    rd1 = PdfReader(io.BytesIO(base64.b64decode(mapa["29261210436619000105550020000552171063404967"])))
    rd2 = PdfReader(io.BytesIO(base64.b64decode(mapa["29261210436619000105550020000552181063404968"])))
    assert "55217" in rd1.pages[0].extract_text()
    assert "55218" in rd2.pages[0].extract_text()

    # 3) Cria guias no banco sem pdf_b64 para testar busca sob demanda + espelho oficial 2 vias
    db = get_sessionmaker()()
    g1_id = str(uuid.uuid4())
    g2_id = str(uuid.uuid4())
    try:
        set_rls_context(db, tenant_id)
        db.add_all([
            GnreGuia(
                id=g1_id,
                tenant_id=tenant_id,
                tipo_guia="GNRE",
                uf_favorecida="AL",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                dest_nome="CONSUMIDOR TESTE",
                numero_nf="55217",
                chave_nfe="29261210436619000105550020000552171063404967",
                data_emissao_nf="2026-12-11",
                valor_total=55.16,
                dt_vencimento="2026-12-11",
                recibo_lote="26000612299938",
                numero_controle="0000000203732129",
                codigo_barras="85800000000551602912632450100000004203732129009",
                linha_digitavel="858000000003551602912632450100000004203732129009",
                status="EMITIDA",
                pdf_b64=None,
                html_espelho="<html>simples antigo</html>",
            ),
            GnreGuia(
                id=g2_id,
                tenant_id=tenant_id,
                tipo_guia="GNRE",
                uf_favorecida="AL",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                numero_nf="55299",
                chave_nfe="29261210436619000105550020000552991063404999",
                data_emissao_nf="2026-12-11",
                valor_total=99.00,
                dt_vencimento="2026-12-11",
                recibo_lote="",
                numero_controle="0000000203738888",
                codigo_barras="85800000000990002912632450100000004203738888009",
                linha_digitavel="85800000000990002912632450100000004203738888009",
                status="EMITIDA",
                pdf_b64=None,
                html_espelho="<html>simples antigo</html>",
            ),
        ])
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(gnre_router, "_obter_certificado_a1", lambda db_, tid_: (b"pfx", "123", "A1"))
    monkeypatch.setattr(gnre_engine, "consultar_lote_gnre", lambda recibo, pfx, senha, ambiente="PRODUCAO": xml_com_pdf)

    # 3a) Guia com recibo_lote baixa o PDF oficial da SEFAZ sob demanda
    r_doc_pdf = client.get(f"/api/v2/gnre/guias/{g1_id}/documento", headers=headers)
    assert r_doc_pdf.status_code == 200
    assert r_doc_pdf.headers["content-type"].startswith("application/pdf")
    rd_doc = PdfReader(io.BytesIO(r_doc_pdf.content))
    assert "55217" in rd_doc.pages[0].extract_text()

    # 3b) Guia sem PDF gera o novo espelho oficial 2 vias (nunca o HTML simples antigo)
    r_doc_html = client.get(f"/api/v2/gnre/guias/{g2_id}/documento", headers=headers)
    assert r_doc_html.status_code == 200
    assert "text/html" in r_doc_html.headers["content-type"]
    html = r_doc_html.text
    assert "01 - UF Favorecida" in html
    assert "10 - Total a Recolher" in html
    assert "1ª VIA — BANCO / PAGAMENTO" in html
    assert "2ª VIA — CONTRIBUINTE / TRANSPORTE" in html
    assert "11/12/2026" in html
    assert "simples antigo" not in html


def test_dare_sp_pdf_stream_corrompido_e_danfe_nfe_no_pacote(client, monkeypatch):
    """
    Garante:
      1) parse_retorno_dare_sp lê PDFs DARE-SP malformados/truncados ('Stream has ended unexpectedly')
         e ignora PDFs vazios (0 bytes) dentro do .zip sem derrubar o lote.
      2) NF-e vinculada à guia gera DANFE HTML (/nfe), permite baixar XML (/nfe-xml)
         e inclui DANFE + XML dentro de /pacote-guias (.zip e capa HTML).
    """
    import zlib

    # 1) Monta um PDF truncado (sem xref nem %%EOF -> pypdf falha com Stream has ended unexpectedly),
    # mas com stream FlateDecode legível pelo fallback _extrair_texto_pdf_bruto
    conteudo_pdf = (
        b"BT /F1 10 Tf "
        b"(DARE-SP DOCUMENTO DE ARRECADACAO DE RECEITAS ESTADUAIS) Tj "
        b"(07 - Data de Vencimento: 11/12/2026) Tj "
        b"(08 - Valor Total: R$ 146,70) Tj "
        b"(Docto de Origem: Nota Fiscal 54597) Tj "
        b"(85810000001 2 46700200202 9 61211000000 7 00000054597 5) Tj ET"
    )
    comp = zlib.compress(conteudo_pdf)
    pdf_corrompido = (
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Length " + str(len(comp)).encode("ascii") + b" /Filter /FlateDecode >>\n"
        b"stream\n" + comp + b"\nendstream\nendobj\n"
    )

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("vazio.pdf", b"")
        zf.writestr("dare_truncado.pdf", pdf_corrompido)
    zip_bytes = zip_buf.getvalue()

    parsed = gnre_engine.parse_retorno_dare_sp(zip_bytes, "retorno_dare_corrompido.zip")
    assert len(parsed) == 1
    assert parsed[0]["nota_fiscal"] == "54597"
    assert parsed[0]["valor"] == 146.70
    assert parsed[0]["codigo_barras"] == "85810000001467002002026121100000000000054597"

    # 2) Importa NF-e de SP no sistema e vincula o retorno .zip corrompido via API
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA DARE CORROMPIDO TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto DARE",
            "admin_email": "roberto.dare.corrompido@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    ch_sp = "29261110436619000105550020000545971052172546"
    xml_sp = _xml_nfe(
        ch_sp,
        "54597",
        "BA",
        "SP",
        mun_dest="SANTOS",
        ibge_dest="3548500",
        v_difal="146.70",
        v_fcp="0.00",
    )

    r_imp = client.post(
        "/api/v2/gnre/importar-nfe",
        headers=headers,
        data={"dt_vencimento": "2026-12-11"},
        files={"arquivos": ("nf_54597.xml", xml_sp.encode("utf-8"), "application/xml")},
    )
    assert r_imp.status_code == 200, r_imp.text
    imp_list = r_imp.json()["importadas"]
    assert len(imp_list) == 1
    guia_id = imp_list[0]["id"]
    assert imp_list[0]["tem_xml_nfe"] is True

    r_ret = client.post(
        "/api/v2/gnre/importar-retorno-sp",
        headers=headers,
        data={"lancar_automatico": "true"},
        files={"arquivo": ("retorno_sp_truncado.zip", zip_bytes, "application/zip")},
    )
    assert r_ret.status_code == 200, r_ret.text
    ret_data = r_ret.json()
    assert len(ret_data["vinculadas"]) == 1
    assert ret_data["vinculadas"][0]["status"] == "LANCADO"

    # 3) Confere endpoints da NF-e vinculada: DANFE HTML (/nfe) e XML (/nfe-xml)
    r_nfe = client.get(f"/api/v2/gnre/guias/{guia_id}/nfe", headers=headers)
    assert r_nfe.status_code == 200, r_nfe.text
    assert "text/html" in r_nfe.headers["content-type"]
    assert "DANFE" in r_nfe.text
    assert "54597" in r_nfe.text
    assert "2926 1110 4366 1900 0105 5500 2000 0545 9710 5217 2546" in r_nfe.text
    assert "CLIENTE TESTE SP" in r_nfe.text

    r_xml = client.get(f"/api/v2/gnre/guias/{guia_id}/nfe-xml", headers=headers)
    assert r_xml.status_code == 200, r_xml.text
    assert "<nNF>54597</nNF>" in r_xml.text

    # 4) Pacote Guias + NFs (.zip) inclui DANFEs HTML, XMLs e DANFE na Capa A4
    r_zip = client.post(
        "/api/v2/gnre/pacote-guias",
        headers=headers,
        json={"guia_ids": [guia_id], "formato": "zip", "titulo_lote": "Pacote SP + DANFE"},
    )
    assert r_zip.status_code == 200, r_zip.text
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        nomes = set(zf.namelist())
        assert "nfs_relacionadas/DANFE_NF54597_SP.html" in nomes
        assert f"nfs_relacionadas/xml/NFe_54597_{ch_sp}.xml" in nomes
        assert "pares_guia_e_danfe/01_SP_NF54597_Guia_e_DANFE.html" in nomes
        assert "03_Todos_Pares_Guia_e_DANFE.html" in nomes

        html_todos_pares = zf.read("03_Todos_Pares_Guia_e_DANFE.html").decode("utf-8")
        assert "@page { size: A4 portrait;" in html_todos_pares
        assert "1. Resumo Consolidado por Estado" not in html_todos_pares
        assert "DARE-SP" in html_todos_pares
        assert "Documento Auxiliar da Nota Fiscal Eletrônica" in html_todos_pares

        html_capa = zf.read("01_Capa_e_Guias_Imprimir.html").decode("utf-8")
        assert '<style id="page-style">@page { size: A4 portrait;' in html_capa
        assert "break-after: page" in html_capa
        assert 'class="sec pares-section"' in html_capa
        assert "Notas Fiscais Eletrônicas Relacionadas (DANFEs)" in html_capa
        assert "CLIENTE TESTE SP" in html_capa

    # 4b) Endpoint individual /guia-e-danfe traz Guia antes do seu DANFE
    r_par = client.get(f"/api/v2/gnre/guias/{guia_id}/guia-e-danfe", headers=headers)
    assert r_par.status_code == 200, r_par.text
    assert "text/html" in r_par.headers["content-type"]
    html_par = r_par.text
    assert "DARE-SP" in html_par
    assert "85810000001-2  46700200202-9  61211000000-7  00000054597-5" in html_par
    assert "Documento Auxiliar da Nota Fiscal Eletrônica" in html_par
    assert html_par.index("DARE-SP") < html_par.index("Documento Auxiliar da Nota Fiscal Eletrônica")

    # 4c) Lote HTML intercala sequencialmente: Guia 1001 -> DANFE 1001 -> Guia 1002 -> DANFE 1002
    g_1001 = {
        "numero_nf": "1001",
        "uf_favorecida": "AL",
        "tipo_guia": "GNRE",
        "valor_difal": 50.0,
        "valor_fcp": 0.0,
        "valor_total": 50.0,
        "codigo_barras": "85800000000500002912632450100000004000001001",
        "linha_digitavel": "85800000000150002912632450100000004000001001009",
        "chave_nfe": "29261110436619000105550020000010011000001001",
    }
    g_1002 = {
        "numero_nf": "1002",
        "uf_favorecida": "RJ",
        "tipo_guia": "GNRE",
        "valor_difal": 70.0,
        "valor_fcp": 0.0,
        "valor_total": 70.0,
        "codigo_barras": "85800000000700002912632450100000004000001002",
        "linha_digitavel": "85800000000170002912632450100000004000001002009",
        "chave_nfe": "29261110436619000105550020000010021000001002",
    }
    html_intercalado = gnre_engine.gerar_relatorio_html_lote_gnre([g_1002, g_1001], {"razao_social": "LALUA TEST"})
    idx_guia1 = html_intercalado.index("GUIA 01/02")
    idx_danfe1 = html_intercalado.index("Documento Auxiliar da Nota Fiscal Eletrônica", idx_guia1)
    idx_guia2 = html_intercalado.index("GUIA 02/02")
    idx_danfe2 = html_intercalado.index("Documento Auxiliar da Nota Fiscal Eletrônica", idx_guia2)
    assert idx_guia1 < idx_danfe1 < idx_guia2 < idx_danfe2
    assert "NF-e 1001" in html_intercalado[idx_guia1:idx_guia2]
    assert "NF-e 1002" in html_intercalado[idx_guia2:]

    # 5) Acabamento DANFE: mojibake UTF-8, qCom=1.0000 sem vírgula solta, " br " e dhRecbto BR
    xml_polido = f"""<?xml version="1.0" encoding="utf-8"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
  <NFe>
    <infNFe Id="NFe{ch_sp}" versao="4.00">
      <ide><nNF>55217</nNF><serie>2</serie><dhEmi>2026-12-04T06:50:00-03:00</dhEmi><natOp>VENDA</natOp><tpNF>1</tpNF></ide>
      <emit><CNPJ>10436619000105</CNPJ><xNome>LALUA COMERCIO</xNome></emit>
      <dest><CPF>12345678909</CPF><xNome>Mariana</xNome><enderDest><xLgr>Rua A</xLgr><nro>190</nro><xBairro>JatiÃºca</xBairro><xMun>MACEIO</xMun><UF>AL</UF><CEP>57035753</CEP></enderDest></dest>
      <det nItem="1"><prod><cProd>20649</cProd><xProd>VESTIDO</xProd><NCM>62044400</NCM><CFOP>6101</CFOP><uCom>UN</uCom><qCom>1.0000</qCom><vUnCom>649.00</vUnCom><vProd>649.00</vProd></prod></det>
      <total><ICMSTot><vNF>649.00</vNF><vICMSUFDest>55.16</vICMSUFDest><vFCPUFDest>0.00</vFCPUFDest></ICMSTot></total>
      <infAdic><infCpl>A garantia mediante apresentaÃ§Ã£o br Nome do Vendedor: ONLINE</infCpl></infAdic>
    </infNFe>
  </NFe>
  <protNFe versao="4.00"><infProt><nProt>129261311302225</nProt><dhRecbto>2026-12-04T06:50:59-03:00</dhRecbto></infProt></protNFe>
</nfeProc>"""
    danfe_polido = gnre_engine.gerar_danfe_html_nfe(
        xml_polido,
        {
            "numero_nf": "55217",
            "uf_favorecida": "AL",
            "codigo_barras": "85800000000551602912632450100000004203732129",
            "linha_digitavel": "858000000003551602912632450100000004203732129009",
            "valor_total": 55.16,
        },
    )
    assert "Jatiúca" in danfe_polido
    assert "apresentação • Nome do Vendedor: ONLINE" in danfe_polido
    assert "04/12/2026 06:50:59" in danfe_polido
    assert ">1<" in danfe_polido
    assert ">1,<" not in danfe_polido


def test_gnre_consultar_processando_nao_duplica_lote_e_baixa_guias(client, monkeypatch):
    """
    Garante que guias PROCESSANDO com recibo_lote:
      1) Nunca são reenviadas em /emitir (trava anti-duplicidade -> apenas consulta recibo_lote).
      2) Podem ser destravadas via POST /consultar-processando com 1 chamada por recibo,
         salvando PDFs oficiais e lançando automaticamente no Contas a Pagar.
    """
    import base64
    import uuid
    from reportlab.pdfgen import canvas as rl_canvas
    from app.api.v2 import gnre as gnre_router
    from app.db.models import GnreGuia
    from app.db.session import get_sessionmaker, set_rls_context

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA PROCESSANDO TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Processando",
            "admin_email": "roberto.processando@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    g_rj1_id = str(uuid.uuid4())
    g_rj2_id = str(uuid.uuid4())
    g_mg1_id = str(uuid.uuid4())
    db = get_sessionmaker()()
    try:
        set_rls_context(db, tenant_id)
        db.add_all([
            GnreGuia(
                id=g_rj1_id,
                tenant_id=tenant_id,
                tipo_guia="GNRE",
                uf_favorecida="RJ",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                dest_nome="Manuela Wolynec",
                numero_nf="55374",
                chave_nfe="29261210436619000105550020000553741000000001",
                data_emissao_nf="2026-12-09",
                valor_difal=88.35,
                valor_fcp=0.0,
                valor_total=88.35,
                dt_vencimento="2026-12-11",
                recibo_lote="26000612298762",
                ambiente="PRODUCAO",
                status="PROCESSANDO",
                mensagem_sefaz="Lote 26000612298762 ainda em processamento na SEFAZ.",
            ),
            GnreGuia(
                id=g_rj2_id,
                tenant_id=tenant_id,
                tipo_guia="GNRE",
                uf_favorecida="RJ",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                dest_nome="Thatiany Menezes",
                numero_nf="55342",
                chave_nfe="29261210436619000105550020000553421000000002",
                data_emissao_nf="2026-12-09",
                valor_difal=43.12,
                valor_fcp=0.0,
                valor_total=43.12,
                dt_vencimento="2026-12-11",
                recibo_lote="26000612298762",
                ambiente="PRODUCAO",
                status="PROCESSANDO",
                mensagem_sefaz="Lote 26000612298762 ainda em processamento na SEFAZ.",
            ),
            GnreGuia(
                id=g_mg1_id,
                tenant_id=tenant_id,
                tipo_guia="GNRE",
                uf_favorecida="MG",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                dest_nome="Isabella milagres cunha",
                numero_nf="55318",
                chave_nfe="29261210436619000105550020000553181000000003",
                data_emissao_nf="2026-12-09",
                valor_difal=37.44,
                valor_fcp=0.0,
                valor_total=37.44,
                dt_vencimento="2026-12-11",
                recibo_lote="26000612300495",
                ambiente="PRODUCAO",
                status="PROCESSANDO",
                mensagem_sefaz="Lote 26000612300495 ainda em processamento na SEFAZ.",
            ),
        ])
        db.commit()
    finally:
        db.close()

    def _pdf_pages_b64(textos: list[str]) -> str:
        b = io.BytesIO()
        cv = rl_canvas.Canvas(b)
        for t in textos:
            cv.drawString(72, 720, t)
            cv.showPage()
        cv.save()
        return base64.b64encode(b.getvalue()).decode("ascii")

    pdf_rj_b64 = _pdf_pages_b64(["GNRE RJ Controle 0000000203755374", "GNRE RJ Controle 0000000203755342"])
    pdf_mg_b64 = _pdf_pages_b64(["GNRE MG Controle 0000000203755318"])

    chamadas_consulta: dict[str, int] = {}

    def proibir_reenvio(*args, **kwargs):
        raise AssertionError("Não deve reenviar lote já em processamento!")

    def fake_consultar(recibo, pfx, senha, ambiente="PRODUCAO"):
        chamadas_consulta[recibo] = chamadas_consulta.get(recibo, 0) + 1
        if recibo == "26000612298762":
            return f"""<?xml version="1.0" encoding="utf-8"?>
            <TResultLote_GNRE xmlns="http://www.gnre.pe.gov.br">
              <situacaoProcess><codigo>402</codigo><descricao>Lote Processado</descricao></situacaoProcess>
              <resultado>
                <guia>
                  <situacaoGuia>0</situacaoGuia>
                  <documentoOrigem>29261210436619000105550020000553741000000001</documentoOrigem>
                  <chaveNFe>29261210436619000105550020000553741000000001</chaveNFe>
                  <nossoNumero>0000000203755374</nossoNumero>
                  <codigoBarras>85800000000883502912632450100000004203755374009</codigoBarras>
                  <linhaDigitavel>858000000008883502912632450100000004203755374009</linhaDigitavel>
                  <dataVencimento>2026-12-11</dataVencimento>
                </guia>
                <guia>
                  <situacaoGuia>0</situacaoGuia>
                  <documentoOrigem>29261210436619000105550020000553421000000002</documentoOrigem>
                  <chaveNFe>29261210436619000105550020000553421000000002</chaveNFe>
                  <nossoNumero>0000000203755342</nossoNumero>
                  <codigoBarras>85800000000431202912632450100000004203755342009</codigoBarras>
                  <linhaDigitavel>858000000004431202912632450100000004203755342009</linhaDigitavel>
                  <dataVencimento>2026-12-11</dataVencimento>
                </guia>
              </resultado>
              <pdfGuias>{pdf_rj_b64}</pdfGuias>
            </TResultLote_GNRE>"""
        return f"""<?xml version="1.0" encoding="utf-8"?>
        <TResultLote_GNRE xmlns="http://www.gnre.pe.gov.br">
          <situacaoProcess><codigo>402</codigo><descricao>Lote Processado</descricao></situacaoProcess>
          <resultado>
            <guia>
              <situacaoGuia>0</situacaoGuia>
              <documentoOrigem>55318</documentoOrigem>
              <chaveNFe>29261210436619000105550020000553181000000003</chaveNFe>
              <nossoNumero>0000000203755318</nossoNumero>
              <codigoBarras>85800000000374402912632450100000004203755318009</codigoBarras>
              <linhaDigitavel>858000000003374402912632450100000004203755318009</linhaDigitavel>
              <dataVencimento>2026-12-11</dataVencimento>
            </guia>
          </resultado>
          <pdfGuias>{pdf_mg_b64}</pdfGuias>
        </TResultLote_GNRE>"""

    monkeypatch.setattr(gnre_router, "_obter_certificado_a1", lambda db_, tid_: (b"pfx", "123", "A1"))
    monkeypatch.setattr(gnre_engine, "enviar_lote_gnre", proibir_reenvio)
    monkeypatch.setattr(gnre_engine, "consultar_lote_gnre", fake_consultar)

    # 1) Clicar em /emitir nas guias RJ já PROCESSANDO consulta o recibo 1 vez (não duplica envio!)
    r_emit_ex = client.post(
        "/api/v2/gnre/emitir",
        headers=headers,
        json={"guia_ids": [g_rj1_id, g_rj2_id], "lancar_automatico": True},
    )
    assert r_emit_ex.status_code == 200, r_emit_ex.text
    d_emit = r_emit_ex.json()
    assert len(d_emit["emitidas"]) == 2
    assert all(g["status"] == "LANCADO" and g["tem_pdf"] for g in d_emit["emitidas"])
    assert chamadas_consulta == {"26000612298762": 1}

    # 2) Botão /consultar-processando consulta a guia MG restante sem informar IDs
    r_proc = client.post(
        "/api/v2/gnre/consultar-processando",
        headers=headers,
        json={"lancar_automatico": True},
    )
    assert r_proc.status_code == 200, r_proc.text
    d_proc = r_proc.json()
    assert d_proc["recibos_consultados"] == 1
    assert len(d_proc["emitidas"]) == 1
    assert d_proc["emitidas"][0]["numero_nf"] == "55318"
    assert d_proc["emitidas"][0]["status"] == "LANCADO"
    assert d_proc["emitidas"][0]["tem_pdf"] is True
    assert d_proc["ainda_processando"] == []
    assert chamadas_consulta == {"26000612298762": 1, "26000612300495": 1}


def test_emitir_persiste_recibo_incrementalmente_por_uf(client, monkeypatch):
    """
    Garante que o recibo retornado por enviar_lote_gnre seja commitado imediatamente
    por UF antes mesmo de consultar_lote_gnre, preservando o estado em quedas HTTP/timeout.
    """
    from app.api.v2 import gnre as gnre_router
    from app.db.models import GnreGuia
    from app.db.session import get_sessionmaker, set_rls_context

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA Commit Incremental",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Commit",
            "admin_email": "roberto.commit@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    chave_rj = "29261210436619000105550010000070011000007001"
    chave_mg = "29261210436619000105550010000070021000007002"

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("nf_rj.xml", _xml_nfe(chave_rj, "7001", "BA", "RJ", mun_dest="RIO DE JANEIRO", ibge_dest="3304557", v_difal="45.00", v_fcp="0.00"))
        zf.writestr("nf_mg.xml", _xml_nfe(chave_mg, "7002", "BA", "MG", mun_dest="BELO HORIZONTE", ibge_dest="3106200", v_difal="60.00", v_fcp="0.00"))

    imp = client.post(
        "/api/v2/gnre/importar-nfe",
        headers=headers,
        data={"dt_vencimento": "2026-12-20"},
        files={"arquivos": ("lote_2ufs.zip", zip_buf.getvalue(), "application/zip")},
    )
    assert imp.status_code == 200, imp.text
    por_uf = {g["uf_favorecida"]: g for g in imp.json()["importadas"]}

    monkeypatch.setattr(gnre_router, "_obter_certificado_a1", lambda db_, tid_: (b"pfx", "123", "A1"))

    def fake_enviar(lista, emp, pfx, senha, ambiente="PRODUCAO"):
        return f"REC-{lista[0]['uf_favorecida']}-999"

    recibo_ja_commitado: dict[str, str | None] = {"rj": None}

    def fake_consultar(recibo, pfx, senha, ambiente="PRODUCAO"):
        if recibo == "REC-RJ-999":
            # Outra sessão lê direto do banco para provar commit incremental imediato
            s2 = get_sessionmaker()()
            try:
                set_rls_context(s2, tenant_id)
                g_db = s2.query(GnreGuia).filter(GnreGuia.id == por_uf["RJ"]["id"]).first()
                recibo_ja_commitado["rj"] = g_db.recibo_lote if g_db else None
            finally:
                s2.close()
            raise TimeoutError("Simulacao timeout SEFAZ-PE")

        return f"""<TResultLote_GNRE>
          <situacaoProcess><codigo>402</codigo></situacaoProcess>
          <resultado>
            <guia>
              <ufFavorecida>MG</ufFavorecida>
              <situacaoGuia>0</situacaoGuia>
              <documentoOrigem>7002</documentoOrigem>
              <codigoBarras>85810000000600000280202612200000000070020001</codigoBarras>
              <linhaDigitavel>858100000006000002802026122000000000700200010001</linhaDigitavel>
              <nossoNumero>700299</nossoNumero>
              <valorGNRE>60.00</valorGNRE>
              <dataVencimento>2026-12-20</dataVencimento>
              <chave>{chave_mg}</chave>
            </guia>
          </resultado>
        </TResultLote_GNRE>"""

    rls_calls: list[str] = []
    orig_set_rls = gnre_router.set_rls_context

    def spy_set_rls(db_sess, tid):
        rls_calls.append(str(tid))
        return orig_set_rls(db_sess, tid)

    monkeypatch.setattr(gnre_router, "set_rls_context", spy_set_rls)
    monkeypatch.setattr(gnre_engine, "enviar_lote_gnre", fake_enviar)
    monkeypatch.setattr(gnre_engine, "consultar_lote_gnre", fake_consultar)

    em = client.post(
        "/api/v2/gnre/emitir",
        headers=headers,
        json={
            "guia_ids": [por_uf["RJ"]["id"], por_uf["MG"]["id"]],
            "ambiente": "PRODUCAO",
            "dt_vencimento": "2026-12-20",
            "lancar_automatico": True,
        },
    )
    assert em.status_code == 200, em.text
    d_em = em.json()
    assert recibo_ja_commitado["rj"] == "REC-RJ-999"
    assert len(rls_calls) >= 4 and all(t == tenant_id for t in rls_calls)
    assert len(d_em["emitidas"]) == 1
    assert d_em["emitidas"][0]["uf_favorecida"] == "MG"
    assert d_em["emitidas"][0]["status"] == "LANCADO"
    assert len(d_em["erros"]) == 1
    assert d_em["erros"][0]["uf"] == "RJ"

    lista = client.get("/api/v2/gnre/guias", headers=headers).json()["guias"]
    rj_pos = next(g for g in lista if g["id"] == por_uf["RJ"]["id"])
    assert rj_pos["recibo_lote"] == "REC-RJ-999"
    assert rj_pos["status"] == "PROCESSANDO"


def test_reabrir_e_excluir_guias_lancadas_estorna_titulo_aberto(client):
    """
    Valida correção de vencimento (reabrir) e exclusão (individual/lote) mesmo quando
    a guia já foi lançada no Contas a Pagar em aberto, bloqueando apenas títulos pagos.
    """
    import uuid
    from datetime import date
    from app.db.models import GnreGuia, Titulo
    from app.db.session import get_sessionmaker, set_rls_context

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA Reabrir Excluir",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Reabrir",
            "admin_email": "roberto.reabrir@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    emp_resp = client.get("/api/v2/titulos", headers=headers)
    assert emp_resp.status_code == 200

    from app.db.models import Empresa

    g_aberta_id = str(uuid.uuid4())
    g_sp_id = str(uuid.uuid4())
    g_paga_id = str(uuid.uuid4())
    t_aberta_id = str(uuid.uuid4())
    t_paga_id = str(uuid.uuid4())

    db = get_sessionmaker()()
    try:
        set_rls_context(db, tenant_id)
        emp = db.query(Empresa).filter(Empresa.tenant_id == tenant_id).first()
        assert emp is not None

        db.add_all([
            Titulo(
                id=t_aberta_id,
                tenant_id=tenant_id,
                empresa_id=emp.id,
                tipo_movimento="PAGAR",
                tipo_documento="GNRE",
                numero_documento="GNRE-RJ-NF8001",
                favorecido_nome="SEFAZ-RJ (GNRE)",
                dt_emissao=date(2026, 12, 18),
                dt_vencimento=date(2026, 12, 18),
                valor_bruto=Decimal("50.00"),
                valor_liquido=Decimal("50.00"),
                status="PENDENTE",
                conciliado=False,
                forma_pgto="GUIA",
            ),
            Titulo(
                id=t_paga_id,
                tenant_id=tenant_id,
                empresa_id=emp.id,
                tipo_movimento="PAGAR",
                tipo_documento="GNRE",
                numero_documento="GNRE-MG-NF8002",
                favorecido_nome="SEFAZ-MG (GNRE)",
                dt_emissao=date(2026, 12, 18),
                dt_vencimento=date(2026, 12, 18),
                valor_bruto=Decimal("70.00"),
                valor_liquido=Decimal("70.00"),
                status="PAGO",
                conciliado=True,
                forma_pgto="GUIA",
            ),
        ])
        db.flush()

        db.add_all([
            GnreGuia(
                id=g_aberta_id,
                tenant_id=tenant_id,
                tipo_guia="GNRE",
                uf_favorecida="RJ",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                dest_nome="Cliente Aberto",
                numero_nf="8001",
                chave_nfe="29261210436619000105550020000080011000008001",
                data_emissao_nf="2026-12-18",
                valor_difal=Decimal("50.00"),
                valor_fcp=Decimal("0.00"),
                valor_total=Decimal("50.00"),
                dt_vencimento="2026-12-18",
                dt_pagamento="2026-12-18",
                recibo_lote="REC-ERR-8001",
                codigo_barras="85800000000500002912632450100000004203758001009",
                linha_digitavel="85800000000500002912632450100000004203758001009",
                status="LANCADO",
                titulo_id=t_aberta_id,
            ),
            GnreGuia(
                id=g_sp_id,
                tenant_id=tenant_id,
                tipo_guia="DARE_SP",
                uf_favorecida="SP",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                dest_nome="Cliente SP",
                numero_nf="8003",
                chave_nfe="29261210436619000105550020000080031000008003",
                data_emissao_nf="2026-12-18",
                valor_difal=Decimal("30.00"),
                valor_fcp=Decimal("0.00"),
                valor_total=Decimal("30.00"),
                dt_vencimento="2026-12-18",
                dt_pagamento="2026-12-18",
                status="EMITIDA",
                codigo_barras="85820000000300002912632450100000004203758003009",
            ),
            GnreGuia(
                id=g_paga_id,
                tenant_id=tenant_id,
                tipo_guia="GNRE",
                uf_favorecida="MG",
                codigo_receita="100102",
                emit_cnpj="10436619000105",
                emit_razao="LALUA COMERCIO DE MODAS EIRELI",
                emit_uf="BA",
                dest_nome="Cliente Pago",
                numero_nf="8002",
                chave_nfe="29261210436619000105550020000080021000008002",
                data_emissao_nf="2026-12-18",
                valor_difal=Decimal("70.00"),
                valor_fcp=Decimal("0.00"),
                valor_total=Decimal("70.00"),
                dt_vencimento="2026-12-18",
                dt_pagamento="2026-12-18",
                status="LANCADO",
                titulo_id=t_paga_id,
            ),
        ])
        db.commit()
    finally:
        db.close()

    # 1) Reabrir guia RJ (LANCADO em aberto) + SP (EMITIDA) + MG (PAGA -> bloqueada)
    r_reabrir = client.post(
        "/api/v2/gnre/reabrir",
        headers=headers,
        json={
            "guia_ids": [g_aberta_id, g_sp_id, g_paga_id],
            "dt_vencimento": "2026-12-21",
        },
    )
    assert r_reabrir.status_code == 200, r_reabrir.text
    d_reab = r_reabrir.json()
    assert len(d_reab["reabertas"]) == 2
    assert d_reab["titulos_estornados"] == 1
    assert len(d_reab["erros"]) == 1
    reab_por_id = {g["id"]: g for g in d_reab["reabertas"]}
    assert reab_por_id[g_aberta_id]["status"] == "PENDENTE_EMISSAO"
    assert reab_por_id[g_aberta_id]["dt_vencimento"] == "2026-12-21"
    assert reab_por_id[g_aberta_id]["codigo_barras"] is None
    assert reab_por_id[g_aberta_id]["titulo_id"] is None
    assert reab_por_id[g_sp_id]["status"] == "AGUARDANDO_DARE_SP"

    # 2) DELETE individual de guia paga continua bloqueado (409)
    r_del_paga = client.delete(f"/api/v2/gnre/guias/{g_paga_id}", headers=headers)
    assert r_del_paga.status_code == 409

    # 3) Excluir em lote remove as 2 não pagas e preserva a paga
    r_del_lote = client.post(
        "/api/v2/gnre/excluir-lote",
        headers=headers,
        json={"guia_ids": [g_aberta_id, g_sp_id, g_paga_id]},
    )
    assert r_del_lote.status_code == 200, r_del_lote.text
    assert r_del_lote.json()["excluidas"] == 2
    assert len(r_del_lote.json()["erros"]) == 1

    restantes = client.get("/api/v2/gnre/guias", headers=headers).json()["guias"]
    assert [g["id"] for g in restantes] == [g_paga_id]

    # 4) Limpar fila (começar do zero) zera gnre_guias mas preserva o título pago no Contas a Pagar
    r_zerar = client.post("/api/v2/gnre/limpar-fila", headers=headers)
    assert r_zerar.status_code == 200, r_zerar.text
    d_z = r_zerar.json()
    assert d_z["removidas"] == 1
    assert d_z["titulos_pagos_preservados"] == 1
    assert client.get("/api/v2/gnre/guias", headers=headers).json()["guias"] == []

    tits_resp = client.get("/api/v2/titulos", headers=headers).json()
    itens = tits_resp.get("items") or tits_resp.get("titulos") or []
    assert any(t.get("id") == t_paga_id and t.get("status") == "PAGO" for t in itens)
    assert not any(t.get("id") == t_aberta_id for t in itens)


def test_pdf_aberto_expande_janela_e_usa_fallback_linx_xml_documentos(client, monkeypatch):
    """
    Garante que o PDF Em Aberto expande janelas em ±1 dia e aciona LinxXMLDocumentos
    para recuperar NFs faturadas fora do canal B2C (ex.: ERP / Série 2).
    """
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA Fallback LinxXML",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Fallback",
            "admin_email": "roberto.fallback@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    client.put(
        "/api/v2/gnre/microvix/config",
        headers=headers,
        json={
            "microvix_user": "linx_b2c",
            "microvix_password": "123",
            "microvix_chave": "chave-fb",
            "microvix_cnpj": "10436619000105",
        },
    )

    pdf_aberto = _pdf_pesquisa_microvix([
        "Pesquisa de contas a pagar",
        "17/09/2026 455816 / 1 53336/2 1/1 18/09/2026 R$ 48,90 BAHIA SECRETARIA DA FAZENDA",
        "12/12/2026 473403 / 1 55531/2 1/1 13/12/2026 R$ 56,07 BAHIA SECRETARIA DA FAZENDA",
    ])

    ch_53336 = "29260910436619000105550020000533361000053336"
    ch_55531 = "29261210436619000105550020000555311000055531"

    janelas_b2c: list[tuple[str, str]] = []
    janelas_xml_doc: list[tuple[str, str]] = []

    def fake_b2c(**kw):
        janelas_b2c.append((kw["data_inicial"], kw["data_fim"]))
        if kw["data_inicial"] <= "2026-09-17" <= kw["data_fim"]:
            return [{
                "documento": "53336",
                "chave_nfe": ch_53336,
                "xml": _xml_nfe(ch_53336, "53336", "BA", "SP", mun_dest="SAO PAULO", ibge_dest="3550308", v_difal="48.90", v_fcp="0.00"),
            }]
        return []

    def fake_xml_doc(**kw):
        janelas_xml_doc.append((kw["data_inicial"], kw["data_fim"]))
        return [{
            "documento": "55531",
            "chave_nfe": ch_55531,
            "xml": _xml_nfe(ch_55531, "55531", "BA", "RJ", mun_dest="RIO DE JANEIRO", ibge_dest="3304557", v_difal="56.07", v_fcp="0.00"),
        }]

    monkeypatch.setattr(gnre_engine, "consultar_nfe_microvix_b2c", fake_b2c)
    monkeypatch.setattr(gnre_engine, "consultar_xml_documentos_microvix", fake_xml_doc)

    resp = client.post(
        "/api/v2/gnre/microvix/sincronizar-pdf-aberto",
        headers=headers,
        data={"dt_vencimento": "2026-12-21"},
        files={"arquivo": ("em_aberto.pdf", pdf_aberto, "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert janelas_b2c == [("2026-09-16", "2026-09-18"), ("2026-12-11", "2026-12-13")]
    assert janelas_xml_doc == [("2026-12-11", "2026-12-13")]
    assert d["total_pdf"] == 2
    assert d["total_lidas_linx"] == 2
    assert d["nao_encontradas_linx"] == []
    assert sorted(g["numero_nf"] for g in d["importadas"]) == ["53336", "55531"]







