from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import html
import json
import uuid

import pytest

from app.core import faccao_auditoria, gnre_engine, sefaz_dfe
from app.db.models import (
    CertificadoDigital,
    GnreMicrovixConfig,
    PlanoConta,
    SefazDocumentoDFe,
    Titulo,
    TituloItem,
)
from app.db.session import get_sessionmaker, set_rls_context


CHAVE_55246 = "29261210436619000105550020000552461000552461"


def _xml_remessa_55246(
    *,
    inf_cpl: str = "GARANTIA DO PRODUTO E MEDIANTE A APRESENTACAO DA NOTA FISCAL.",
    dest_cnpj: str = "10436619000105",
    emit_cnpj: str = "10436619000105",
) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
  <NFe>
    <infNFe Id="NFe{CHAVE_55246}" versao="4.00">
      <ide>
        <nNF>55246</nNF>
        <serie>2</serie>
        <natOp>REMESSA PARA INDUSTRIALIZACAO</natOp>
        <dhEmi>2026-12-04T16:25:13-03:00</dhEmi>
      </ide>
      <emit>
        <CNPJ>{emit_cnpj}</CNPJ>
        <xNome>LALUA COMERCIO DE MODAS EIRELI</xNome>
      </emit>
      <dest>
        <CNPJ>{dest_cnpj}</CNPJ>
        <xNome>LALUA COMERCIO DE MODAS EIRELI</xNome>
      </dest>
      <det nItem="1"><prod><cProd>19585</cProd><xProd>TECIDO WASHED LINEN BEE</xProd><NCM>55161200</NCM><CFOP>5901</CFOP><uCom>MT</uCom><qCom>45.2500</qCom><vUnCom>26.3200</vUnCom><vProd>1190.98</vProd></prod></det>
      <det nItem="2"><prod><cProd>11996</cProd><xProd>TECIDO FORRO VISCOSE POPELINE OFF WHITE</xProd><NCM>54079300</NCM><CFOP>5901</CFOP><uCom>MT</uCom><qCom>40.0000</qCom><vUnCom>8.4900</vUnCom><vProd>339.60</vProd></prod></det>
      <det nItem="3"><prod><cProd>4026</cProd><xProd>ENTRETELA DE MALHA OFF WHITE</xProd><NCM>59031000</NCM><CFOP>5901</CFOP><uCom>MT</uCom><qCom>10.0000</qCom><vUnCom>5.3400</vUnCom><vProd>53.40</vProd></prod></det>
      <det nItem="4"><prod><cProd>1938</cProd><xProd>ZIPER INVISIVEL AMARELO 40</xProd><NCM>96071900</NCM><CFOP>5901</CFOP><uCom>UN</uCom><qCom>25.0000</qCom><vUnCom>2.6500</vUnCom><vProd>66.25</vProd></prod></det>
      <det nItem="5"><prod><cProd>15221</cProd><xProd>PONTEIRA DE METAL DISCO OURO VELHO</xProd><NCM>71181000</NCM><CFOP>5901</CFOP><uCom>UN</uCom><qCom>50.0000</qCom><vUnCom>0.9400</vUnCom><vProd>47.00</vProd></prod></det>
      <det nItem="6"><prod><cProd>7391</cProd><xProd>ELASTICO BRANCO 9MM</xProd><NCM>58062000</NCM><CFOP>5901</CFOP><uCom>MT</uCom><qCom>10.0000</qCom><vUnCom>0.2360</vUnCom><vProd>2.36</vProd></prod></det>
      <det nItem="7"><prod><cProd>9621</cProd><xProd>LASTEX BRANCO</xProd><NCM>58062000</NCM><CFOP>5901</CFOP><uCom>MT</uCom><qCom>500.0000</qCom><vUnCom>0.0358</vUnCom><vProd>17.90</vProd></prod></det>
      <det nItem="8"><prod><cProd>13068</cProd><xProd>FITA PERSONALIZADA BOAH</xProd><NCM>58071000</NCM><CFOP>5901</CFOP><uCom>MT</uCom><qCom>5.0000</qCom><vUnCom>1.7990</vUnCom><vProd>9.00</vProd></prod></det>
      <total>
        <ICMSTot>
          <vProd>1726.49</vProd>
          <vNF>1726.49</vNF>
        </ICMSTot>
      </total>
      <infAdic>
        <infCpl>{inf_cpl}</infCpl>
      </infAdic>
    </infNFe>
  </NFe>
</nfeProc>"""


def test_parse_xml_nfe_remessa_55246():
    parsed = faccao_auditoria.parse_xml_nfe_remessa(_xml_remessa_55246())
    assert parsed["numero_nf"] == "55246"
    assert parsed["serie"] == "2"
    assert parsed["chave_acesso"] == CHAVE_55246
    assert parsed["data_emissao"] == "2026-12-04"
    assert parsed["cfop_principal"] == "5901"
    assert parsed["valor_nf"] == 1726.49
    assert len(parsed["itens"]) == 8
    assert parsed["itens"][0]["codigo_produto"] == "19585"
    assert parsed["itens"][6]["codigo_produto"] == "9621"
    assert parsed["itens"][6]["quantidade"] == 500.0


def test_auditoria_cenario_real_aline_55246():
    parsed = faccao_auditoria.parse_xml_nfe_remessa(_xml_remessa_55246())
    aud = faccao_auditoria.auditar_remessa_faccao(
        itens=parsed["itens"],
        qtd_pecas=25,
        vlr_mao_obra_peca=32.00,
        custo_esperado_peca=97.07,
        meta_nfe=parsed,
        modelo="VESTIDO CROPPED JOYA",
        faccionista_nome="ALINE DOS SANTOS SILVA",
    )

    assert aud["status_auditoria"] == "DIVERGENTE"
    res = aud["resumo"]
    assert res["total_mp"] == 1726.49
    assert res["total_mao_obra"] == 800.00
    assert res["mp_por_peca"] == 69.06
    assert res["custo_real_peca"] == 101.06
    assert res["delta_peca"] == 3.99
    assert res["delta_lote"] == 99.75

    codigos_gerais = {a["codigo"] for a in aud["alertas_gerais"]}
    assert "DIVERGENCIA_CUSTO_ESPERADO" in codigos_gerais
    assert "SEM_RASTREABILIDADE_INFCPL" in codigos_gerais
    assert "ETIQUETAS_AUSENTES_NFE" not in codigos_gerais
    assert "POSSIVEL_ROLO_INTEIRO" in codigos_gerais

    lastex = next(it for it in aud["itens_auditados"] if it["codigo_produto"] == "9621")
    assert lastex["severidade"] == "ATENCAO"
    assert lastex["consumo_por_peca"] == 20.0

    assert any("piloto" in h.lower() for h in aud["hipoteses_divergencia"])


def test_auditoria_regras_item_historico_duplicidade():
    historico = {
        "19585": {"preco_medio": 20.0, "ultimo_preco": 20.0, "ocorrencias": 3, "ultima_nf": "50100"},
        "11996": {"preco_medio": 7.40, "ultimo_preco": 7.40, "ocorrencias": 2, "ultima_nf": "50100"},
    }
    itens = [
        {
            "numero_item": 1,
            "codigo_produto": "19585",
            "descricao": "TECIDO LINHO",
            "unidade": "MT",
            "quantidade": 20.0,
            "valor_unitario": 26.0,  # +30% -> CRITICO
            "valor_total": 520.0,
        },
        {
            "numero_item": 2,
            "codigo_produto": "11996",
            "descricao": "FORRO VISCOSE",
            "unidade": "MT",
            "quantidade": 20.0,
            "valor_unitario": 8.50,  # +14.9% -> ATENCAO
            "valor_total": 170.0,
        },
        {
            "numero_item": 3,
            "codigo_produto": "1938",
            "descricao": "ZIPER INVISIVEL",
            "unidade": "UN",
            "quantidade": 13.0,  # grade 10 -> não múltiplo
            "valor_unitario": 2.0,
            "valor_total": 20.0,  # aritmética 26 != 20 -> CRITICO
        },
        {
            "numero_item": 4,
            "codigo_produto": "9999",
            "descricao": "BOTAO SEM PRECO",
            "unidade": "UN",
            "quantidade": 10.0,
            "valor_unitario": 0.0,  # zerado -> CRITICO
            "valor_total": 0.0,
        },
    ]
    aud = faccao_auditoria.auditar_remessa_faccao(
        itens=itens,
        qtd_pecas=10,
        vlr_mao_obra_peca=30.0,
        meta_nfe={"cfop_principal": "5901", "valor_nf": 710.0},
        historico_precos=historico,
        remessa_duplicada={
            "numero_doc": "ROM-123",
            "favorecido": "OUTRA FACCIONISTA",
            "modelo": "SAIA MIDI",
            "dt_vencimento": "2026-12-10",
        },
    )
    assert aud["status_auditoria"] == "DIVERGENTE"
    codigos = {a["codigo"] for a in aud["alertas_gerais"]}
    assert "REMESSA_5901_DUPLICADA" in codigos
    assert "PRECO_FORA_CURVA_CRITICO" in codigos
    assert "PRECO_FORA_CURVA_ATENCAO" in codigos
    assert "DIVERGENCIA_ARITMETICA" in codigos
    assert "PRECO_ZERADO" in codigos
    assert "AVIAMENTO_NAO_MULTIPLO" in codigos


def test_microvix_linx_xml_documentos_envelope_e_parser(monkeypatch):
    xml_req_min = gnre_engine.montar_xml_linx_xml_documentos(
        user="linx_export",
        password="linx_export",
        chave="CHAVE-TESTE",
        cnpj_emp="10.436.619/0001-05",
        data_inicial="2026-12-07",
        data_fim="2026-12-11",
    )
    assert "<Name>LinxXMLDocumentos</Name>" in xml_req_min
    assert '<Parameter id="cnpjEmp">10436619000105</Parameter>' in xml_req_min
    assert '<Parameter id="data_inicial">2026-12-07</Parameter>' in xml_req_min
    assert '<Parameter id="data_fim">2026-12-11</Parameter>' in xml_req_min
    assert 'id="timestamp"' not in xml_req_min
    assert 'id="chave_nfe"' not in xml_req_min

    xml_req = gnre_engine.montar_xml_linx_xml_documentos(
        user="linx_export",
        password="linx_export",
        chave="CHAVE-TESTE",
        cnpj_emp="10.436.619/0001-05",
        data_inicial="2026-12-07",
        data_fim="2026-12-11",
        timestamp=0,
        chave_nfe=CHAVE_55246,
    )
    assert '<Parameter id="timestamp">0</Parameter>' in xml_req
    assert f'<Parameter id="chave_nfe">{CHAVE_55246}</Parameter>' in xml_req

    xml_escapado = html.escape(_xml_remessa_55246())

    class _FakeResp:
        def __init__(self, status_code, text="", content=None):
            self.status_code = status_code
            self.text = text
            self.content = content

    # 1. Sucesso extraindo xmlDistribuicao escapado em JSON
    payload_ok = json.dumps(
        {
            "ResponseSuccess": True,
            "ResponseData": [{"chave_nfe": CHAVE_55246, "xmlDistribuicao": xml_escapado}],
        }
    )
    monkeypatch.setattr(
        gnre_engine.requests,
        "post",
        lambda *args, **kwargs: _FakeResp(200, payload_ok, payload_ok.encode("utf-8")),
    )
    docs = gnre_engine.consultar_xml_documentos_microvix(
        user="linx_export",
        password="linx_export",
        chave="CHAVE-TESTE",
        cnpj_emp="10436619000105",
        data_inicial="2026-12-07",
        data_fim="2026-12-11",
        chave_nfe=CHAVE_55246,
    )
    assert len(docs) == 1
    assert docs[0]["chave_nfe"] == CHAVE_55246
    assert docs[0]["documento"] == "55246"
    assert "<nNF>55246</nNF>" in docs[0]["xml"]

    # 2. Erro HTTP 400 com UTF-8 BOM + XML <ResponseResult><ResponseError><Message>...</Message>
    xml_err_bom = (
        b'\xef\xbb\xbf<?xml version="1.0" encoding="utf-8" standalone="yes"?>'
        b"<Microvix><ResponseData /><ResponseResult><ResponseSuccess>False</ResponseSuccess>"
        b"<ResponseError><Message>Chave sem permissao para LinxXMLDocumentos</Message></ResponseError>"
        b"</ResponseResult></Microvix>"
    )
    monkeypatch.setattr(
        gnre_engine.requests,
        "post",
        lambda *args, **kwargs: _FakeResp(400, xml_err_bom.decode("latin-1"), xml_err_bom),
    )
    with pytest.raises(ValueError, match=r"LinxXMLDocumentos HTTP 400: Chave sem permissao para LinxXMLDocumentos"):
        gnre_engine.consultar_xml_documentos_microvix(
            user="linx_export",
            password="linx_export",
            chave="CHAVE-TESTE",
            cnpj_emp="10436619000105",
            data_inicial="2026-12-07",
            data_fim="2026-12-11",
        )


def test_sefaz_consChNFe_soap_builder():
    env, action = sefaz_dfe._build_distdfe_chave_soap("29", "10.436.619/0001-05", CHAVE_55246, "1")
    assert "NFeDistribuicaoDFe" in action
    assert "<cUFAutor>29</cUFAutor>" in env
    assert "<CNPJ>10436619000105</CNPJ>" in env
    assert f"<consChNFe><chNFe>{CHAVE_55246}</chNFe></consChNFe>" in env


def test_endpoints_faccao_importar_auditar_e_buscar(client, monkeypatch):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA FACCAO Test",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Admin",
            "admin_email": "roberto.faccao@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    empresa_id = reg_json["empresa_padrao_id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        set_rls_context(db, tenant_id)

        t_hist = Titulo(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            empresa_id=empresa_id,
            tipo_movimento="PAGAR",
            tipo_documento="NFE",
            numero_documento="50010",
            favorecido_nome="FORNECEDOR LINHO",
            dt_emissao=date(2026, 11, 10),
            dt_vencimento=date(2026, 12, 10),
            valor_bruto=Decimal("1000.00"),
            valor_liquido=Decimal("1000.00"),
            status="PENDENTE",
        )
        db.add(t_hist)
        db.flush()
        db.add(
            TituloItem(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                titulo_id=t_hist.id,
                numero_item=1,
                codigo_produto="19585",
                descricao="TECIDO WASHED LINEN",
                unidade="MT",
                quantidade=Decimal("50.0000"),
                valor_unitario=Decimal("20.0000"),
                valor_total=Decimal("1000.00"),
                numero_nf="50010",
                dt_emissao=date(2026, 11, 10),
            )
        )
        db.add(
            Titulo(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                empresa_id=empresa_id,
                tipo_movimento="PAGAR",
                tipo_documento="FACCAO_ROMANEIO",
                numero_documento="ROM-999",
                favorecido_nome="MARIA COSTURA",
                dt_emissao=date(2026, 12, 1),
                dt_vencimento=date(2026, 12, 12),
                valor_bruto=Decimal("500.00"),
                valor_liquido=Decimal("500.00"),
                status="PENDENTE",
                observacao="[FACCAO|modelo=SAIA TESTE|qtd=10|vlr_peca=50.00|remessa=000055246|mp=1000.00]",
            )
        )
        db.add(
            GnreMicrovixConfig(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                microvix_user="linx_b2c",
                microvix_password_enc=sefaz_dfe.criptografar_texto("segredo"),
                microvix_chave="CHAVE-TESTE",
                microvix_cnpj="10436619000105",
            )
        )
        db.commit()
    finally:
        db.close()

    # 1. Importar XML via endpoint
    xml_bytes = _xml_remessa_55246().encode("utf-8")
    r_imp = client.post(
        "/api/v2/faccao/importar-arquivo",
        headers=headers,
        files={"file": ("nf55246.xml", xml_bytes, "application/xml")},
    )
    assert r_imp.status_code == 200, r_imp.text
    d_imp = r_imp.json()
    assert d_imp["ok"] is True
    assert d_imp["origem"] == "XML_LOCAL"
    assert d_imp["nfe"]["numero_nf"] == "55246"
    assert len(d_imp["nfe"]["itens"]) == 8
    assert "19585" in d_imp["historico_precos"]

    # 2. Auditar via endpoint (histórico + duplicidade)
    r_aud = client.post(
        "/api/v2/faccao/auditar",
        headers=headers,
        json={
            "modelo": "VESTIDO CROPPED JOYA",
            "faccionista_nome": "ALINE DOS SANTOS SILVA",
            "qtd_pecas": 25,
            "vlr_mao_obra_peca": 32.00,
            "custo_esperado_peca": 97.07,
            **d_imp["nfe"],
        },
    )
    assert r_aud.status_code == 200, r_aud.text
    aud = r_aud.json()["auditoria"]
    assert aud["status_auditoria"] == "DIVERGENTE"
    assert aud["resumo"]["delta_peca"] == 3.99
    assert any(a["codigo"] == "REMESSA_5901_DUPLICADA" for a in aud["alertas_gerais"])
    tec = next(i for i in aud["itens_auditados"] if i["codigo_produto"] == "19585")
    assert tec["severidade"] == "CRITICO"
    assert tec["historico"]["desvio_pct"] == 31.6

    # 3. Buscar via fallback B2CConsultaNFe (quando LinxXMLDocumentos vier vazio)
    monkeypatch.setattr(
        "app.core.gnre_engine.consultar_xml_documentos_microvix",
        lambda **kwargs: [],
    )
    monkeypatch.setattr(
        "app.core.gnre_engine.consultar_nfe_microvix_b2c",
        lambda **kwargs: [
            {
                "documento": "55246",
                "chave_nfe": CHAVE_55246,
                "valor_nota": 1726.49,
                "xml": _xml_remessa_55246(),
            }
        ],
    )
    r_busc = client.post(
        "/api/v2/faccao/buscar-remessa",
        headers=headers,
        json={"numero_nf": "55246", "data_emissao": "2026-12-04"},
    )
    assert r_busc.status_code == 200, r_busc.text
    d_busc = r_busc.json()
    assert d_busc["origem"] == "MICROVIX_B2C"
    assert d_busc["nfe"]["numero_nf"] == "55246"

    # 4. Cadastrar Certificado A1 ativo (mesmo CNPJ 10436619000105) e testar chave própria:
    #    SEFAZ consChNFe NÃO deve ser chamada (evita cStat=641), e LinxXMLDocumentos resolve e grava em cache
    db2 = SessionLocal()
    try:
        set_rls_context(db2, tenant_id)
        db2.add(
            CertificadoDigital(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                cnpj="10436619000105",
                razao_social="LALUA",
                pfx_criptografado=sefaz_dfe.criptografar_bytes(b"fake"),
                senha_criptografada=sefaz_dfe.criptografar_texto("1234"),
                valido_de=datetime.now(timezone.utc) - timedelta(days=10),
                valido_ate=datetime.now(timezone.utc) + timedelta(days=300),
                ativo=True,
            )
        )
        db2.commit()
    finally:
        db2.close()

    sefaz_calls: list[str] = []

    def _mock_sefaz_por_chave(**kwargs):
        sefaz_calls.append(kwargs.get("chave_acesso", ""))
        return {
            "cStat": "138",
            "xMotivo": "Documento localizado",
            "docs": [
                {
                    "schema_dfe": "procNFe_v4.00.xsd",
                    "nsu": "000000000000101",
                    "chave_acesso": kwargs.get("chave_acesso", ""),
                    "xml_completo": _xml_remessa_55246(emit_cnpj="99999999000199").replace(
                        CHAVE_55246, kwargs.get("chave_acesso", CHAVE_55246)
                    ),
                }
            ],
        }

    monkeypatch.setattr("app.api.v2.faccao.consultar_nfe_por_chave", _mock_sefaz_por_chave)
    monkeypatch.setattr(
        "app.core.gnre_engine.consultar_xml_documentos_microvix",
        lambda **kwargs: [
            {
                "documento": "55246",
                "chave_nfe": CHAVE_55246,
                "valor_nota": 0.0,
                "xml": _xml_remessa_55246(),
            }
        ],
    )

    r_mv_xml = client.post(
        "/api/v2/faccao/buscar-remessa",
        headers=headers,
        json={"chave_acesso": CHAVE_55246, "data_emissao": "2026-12-04"},
    )
    assert r_mv_xml.status_code == 200, r_mv_xml.text
    assert r_mv_xml.json()["origem"] == "MICROVIX_XML_DOCS"
    assert sefaz_calls == []  # pulou consChNFe para emitente == empresa!

    # Subsequente para a mesma chave já responde do Cache SEFAZ local
    r_cache = client.post(
        "/api/v2/faccao/buscar-remessa",
        headers=headers,
        json={"chave_acesso": CHAVE_55246},
    )
    assert r_cache.status_code == 200, r_cache.text
    assert r_cache.json()["origem"] == "SEFAZ_CACHE"

    # 5. Chave de terceiro (CNPJ != empresa) aciona SEFAZ A1 (consChNFe)
    chave_terceiro = "29261299999999000199550020000123451000123451"
    r_sefaz = client.post(
        "/api/v2/faccao/buscar-remessa",
        headers=headers,
        json={"chave_acesso": chave_terceiro},
    )
    assert r_sefaz.status_code == 200, r_sefaz.text
    assert r_sefaz.json()["origem"] == "SEFAZ_A1"
    assert sefaz_calls == [chave_terceiro]


def test_auditoria_conferencia_romaneio_fisico_lado_a_lado(client):
    itens = [
        {
            "numero_item": 1,
            "codigo_produto": "4026",
            "descricao": "ENTRETELA DE MALHA OFF WHITE",
            "unidade": "MT",
            "quantidade": 10.0,
            "valor_unitario": 5.34,
            "valor_total": 53.40,
            "romaneio_status": "CODIGO_TROCADO",
            "romaneio_codigo": "9929",
        },
        {
            "numero_item": 2,
            "codigo_produto": "11996",
            "descricao": "TECIDO FORRO VISCOSE POPELINE",
            "unidade": "MT",
            "quantidade": 40.0,
            "valor_unitario": 8.49,
            "valor_total": 339.60,
            "romaneio_status": "QTD_DIFERENTE",
            "romaneio_qtd": 35.0,
        },
        {
            "numero_item": 3,
            "codigo_produto": "8888",
            "descricao": "BOTAO EXCEDENTE NF",
            "unidade": "UN",
            "quantidade": 25.0,
            "valor_unitario": 1.00,
            "valor_total": 25.00,
            "romaneio_status": "EXCEDENTE_NF",
        },
    ]
    faltantes = [
        {
            "codigo_romaneio": "7777",
            "descricao": "FITA CETIM FALTANTE NA NF",
            "unidade": "MT",
            "quantidade_romaneio": 12.0,
        }
    ]

    aud = faccao_auditoria.auditar_remessa_faccao(
        itens=itens,
        qtd_pecas=25,
        vlr_mao_obra_peca=32.0,
        modelo="VESTIDO CROPPED JOYA",
        itens_faltantes_romaneio=faltantes,
    )
    assert aud["status_auditoria"] == "DIVERGENTE"
    codigos = {a["codigo"] for a in aud["alertas_gerais"]}
    assert "ROMANEIO_CODIGO_TROCADO" in codigos
    assert "ROMANEIO_QTD_DIFERENTE" in codigos
    assert "ROMANEIO_ITEM_EXCEDENTE" in codigos
    assert "ROMANEIO_ITEM_FALTANTE" in codigos
    assert len(aud["itens_faltantes_romaneio"]) == 1
    assert aud["itens_faltantes_romaneio"][0]["codigo_romaneio"] == "7777"

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA CONF TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Conf",
            "admin_email": "roberto.conf@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    r_aud = client.post(
        "/api/v2/faccao/auditar",
        headers=headers,
        json={
            "modelo": "VESTIDO CROPPED JOYA",
            "qtd_pecas": 25,
            "vlr_mao_obra_peca": 32.0,
            "numero_nf": "55246",
            "cfop_principal": "5901",
            "valor_nf": 418.0,
            "itens": itens,
            "itens_faltantes_romaneio": faltantes,
        },
    )
    assert r_aud.status_code == 200, r_aud.text
    aud_ep = r_aud.json()["auditoria"]
    assert aud_ep["status_auditoria"] == "DIVERGENTE"
    cods_ep = {a["codigo"] for a in aud_ep["alertas_gerais"]}
    assert "ROMANEIO_CODIGO_TROCADO" in cods_ep
    assert "ROMANEIO_QTD_DIFERENTE" in cods_ep
    assert "ROMANEIO_ITEM_EXCEDENTE" in cods_ep
    assert "ROMANEIO_ITEM_FALTANTE" in cods_ep


def test_camada1_persistencia_remessa_e_historico_interno_e_modelo(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA CAMADA1 TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Camada1",
            "admin_email": "roberto.camada1@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    r_imp = client.post(
        "/api/v2/faccao/importar-arquivo",
        headers=headers,
        files={"file": ("nf55246.xml", _xml_remessa_55246().encode("utf-8"), "application/xml")},
    )
    assert r_imp.status_code == 200, r_imp.text
    nfe = r_imp.json()["nfe"]

    # Salvar remessa 55246 na nuvem (Camada 1)
    r_save = client.post(
        "/api/v2/faccao/remessas/salvar",
        headers=headers,
        json={
            "modelo": "VESTIDO CROPPED JOYA",
            "faccionista_nome": "ALINE DOS SANTOS SILVA",
            "qtd_pecas": 25,
            "vlr_mao_obra_peca": 32.00,
            "persistir": True,
            "origem": "XML_LOCAL",
            **nfe,
        },
    )
    assert r_save.status_code == 200, r_save.text
    d_save = r_save.json()
    assert d_save["ok"] is True
    assert d_save["remessa"]["remessa"] == "55246"
    assert len(d_save["remessa"]["itens"]) == 8

    # Reabrir de qualquer computador via GET /remessas/{numero_nf}
    r_get = client.get("/api/v2/faccao/remessas/000055246", headers=headers)
    assert r_get.status_code == 200, r_get.text
    rem_get = r_get.json()["remessa"]
    assert rem_get["remessa"] == "55246"
    assert rem_get["modelo"] == "VESTIDO CROPPED JOYA"
    assert rem_get["qtd"] == 25.0
    assert len(rem_get["itens"]) == 8

    # Auditar um 2o lote (55300) com tecido 19585 30% mais caro (34.22 vs 26.32) e lote total > 12%
    itens_lote2 = []
    for it in nfe["itens"]:
        copia = dict(it)
        if copia["codigo_produto"] == "19585":
            copia["valor_unitario"] = 34.22
            copia["valor_total"] = round(copia["quantidade"] * 34.22, 2)
        itens_lote2.append(copia)
    valor_nf2 = round(sum(i["valor_total"] for i in itens_lote2), 2)

    r_aud2 = client.post(
        "/api/v2/faccao/auditar",
        headers=headers,
        json={
            "modelo": "VESTIDO CROPPED JOYA",
            "faccionista_nome": "ALINE DOS SANTOS SILVA",
            "qtd_pecas": 25,
            "vlr_mao_obra_peca": 32.00,
            "numero_nf": "55300",
            "cfop_principal": "5901",
            "data_emissao": "2026-12-08",
            "valor_nf": valor_nf2,
            "itens": itens_lote2,
        },
    )
    assert r_aud2.status_code == 200, r_aud2.text
    aud2 = r_aud2.json()["auditoria"]
    tec2 = next(i for i in aud2["itens_auditados"] if i["codigo_produto"] == "19585")
    assert tec2["historico"] is not None
    assert tec2["historico"]["origem_historico"] == "HISTORICO_5901"
    assert tec2["historico"]["desvio_pct"] == 30.0
    assert any(a["codigo"] == "PRECO_FORA_CURVA_CRITICO" for a in tec2["alertas"])
    assert any(a["codigo"] == "MODELO_VARIACAO_LOTE_ANTERIOR" for a in aud2["alertas_gerais"])


def test_camada2_3_4_bi_producao_modelos_markup_e_depara(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA BI CAMADAS TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto BI",
            "admin_email": "roberto.bi@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    empresa_id = reg_json["empresa_padrao_id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    def _get_or_create_pc(db_sess, cod: str, nome: str) -> PlanoConta:
        row = (
            db_sess.query(PlanoConta)
            .filter(PlanoConta.tenant_id == tenant_id, PlanoConta.codigo == cod)
            .first()
        )
        if not row:
            row = PlanoConta(
                tenant_id=tenant_id,
                codigo=cod,
                nome=nome,
                macro_grupo="121 - Custo Variável",
                tipo="DESPESA",
                dre_grupo="CMV",
            )
            db_sess.add(row)
            db_sess.flush()
        return row

    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        set_rls_context(db, tenant_id)
        pc_tec = _get_or_create_pc(db, "12101", "Tecidos")
        pc_aviam = _get_or_create_pc(db, "12102", "Aviamentos")
        pc_fac = _get_or_create_pc(db, "12111", "Serviços de Facção")

        t_tec = Titulo(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            empresa_id=empresa_id,
            plano_conta_id=pc_tec.id,
            tipo_movimento="PAGAR",
            tipo_documento="NFE",
            numero_documento="88001",
            favorecido_nome="TECELAGEM PAULISTA LTDA",
            dt_emissao=date(2026, 12, 2),
            dt_vencimento=date(2026, 12, 15),
            valor_bruto=Decimal("5000.00"),
            valor_liquido=Decimal("5000.00"),
            status="PENDENTE",
        )
        db.add(t_tec)
        db.flush()
        db.add(
            TituloItem(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                titulo_id=t_tec.id,
                numero_item=1,
                codigo_produto="LINHO-KG-01",
                descricao="LINHO WASHED PREMIUM KG",
                unidade="KG",
                quantidade=Decimal("90.9091"),
                valor_unitario=Decimal("55.0000"),
                valor_total=Decimal("5000.00"),
                numero_nf="88001",
                dt_emissao=date(2026, 12, 2),
            )
        )
        db.add(
            Titulo(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                empresa_id=empresa_id,
                plano_conta_id=pc_aviam.id,
                tipo_movimento="PAGAR",
                tipo_documento="NFE",
                numero_documento="88002",
                favorecido_nome="ARMARINHO ZÍPERES LTDA",
                dt_emissao=date(2026, 12, 3),
                dt_vencimento=date(2026, 12, 18),
                valor_bruto=Decimal("500.00"),
                valor_liquido=Decimal("500.00"),
                status="PENDENTE",
            )
        )
        db.add(
            Titulo(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                empresa_id=empresa_id,
                plano_conta_id=pc_fac.id,
                tipo_movimento="PAGAR",
                tipo_documento="FACCAO_ROMANEIO",
                numero_documento="ROM-JOYA",
                favorecido_nome="ALINE DOS SANTOS SILVA",
                dt_emissao=date(2026, 12, 5),
                dt_vencimento=date(2026, 12, 10),
                valor_bruto=Decimal("800.00"),
                valor_liquido=Decimal("800.00"),
                status="PENDENTE",
                observacao="[FACCAO|modelo=VESTIDO CROPPED JOYA|qtd=25|vlr_peca=32.00|remessa=55246|mp=1726.49]",
            )
        )
        db.commit()
    finally:
        db.close()

    # Camada 3: Cadastrar modelo com extras CMV e PV
    r_mod = client.put(
        "/api/v2/faccao/modelos",
        headers=headers,
        json={
            "modelo_nome": "VESTIDO CROPPED JOYA",
            "referencia_acabado": "REF-JOYA-01",
            "colecao": "VERAO 2027",
            "extras_cmv_peca": 8.50,
            "preco_venda": 299.90,
            "meta_markup": 3.5,
        },
    )
    assert r_mod.status_code == 200, r_mod.text

    # Camada 4: Cadastrar De/Para Curva A (55.00 / 2.2 = 25.00/MT)
    r_dp = client.put(
        "/api/v2/faccao/depara",
        headers=headers,
        json={
            "codigo_microvix": "19585",
            "descricao_microvix": "TECIDO WASHED LINEN BEE",
            "termo_busca_compra": "LINHO WASHED",
            "fator_conversao": 2.2,
        },
    )
    assert r_dp.status_code == 200, r_dp.text
    dp_id = r_dp.json()["depara"]["id"]

    # Salvar remessa 55246 e conferir Camada 3 + Camada 4 na auditoria
    r_imp = client.post(
        "/api/v2/faccao/importar-arquivo",
        headers=headers,
        files={"file": ("nf55246.xml", _xml_remessa_55246().encode("utf-8"), "application/xml")},
    )
    assert r_imp.status_code == 200, r_imp.text
    nfe = r_imp.json()["nfe"]

    r_save = client.post(
        "/api/v2/faccao/remessas/salvar",
        headers=headers,
        json={
            "modelo": "VESTIDO CROPPED JOYA",
            "faccionista_nome": "ALINE DOS SANTOS SILVA",
            "qtd_pecas": 25,
            "vlr_mao_obra_peca": 32.00,
            "persistir": True,
            **nfe,
        },
    )
    assert r_save.status_code == 200, r_save.text
    aud = r_save.json()["auditoria"]
    res = aud["resumo"]
    assert res["extras_cmv_peca"] == 8.5
    assert res["cmv_completo_peca"] == round(res["custo_real_peca"] + 8.5, 2)
    assert res["preco_venda_peca"] == 299.9
    assert res["markup_real"] == round(299.9 / res["cmv_completo_peca"], 2)
    assert res["margem_bruta_pct"] is not None and res["margem_bruta_pct"] > 50
    assert any(a["codigo"] == "MARKUP_ABAIXO_META" for a in aud["alertas_gerais"])

    tec = next(i for i in aud["itens_auditados"] if i["codigo_produto"] == "19585")
    assert tec["historico"] is not None
    assert tec["historico"]["origem_historico"] == "COMPRA_DEPARA"
    assert tec["historico"]["preco_medio"] == 25.0

    # Camada 2: BI Produção
    r_bi = client.get(
        "/api/v2/faccao/bi-producao?data_ini=2026-12-01&data_fim=2026-12-31",
        headers=headers,
    )
    assert r_bi.status_code == 200, r_bi.text
    bi = r_bi.json()
    macro = bi["macro"]
    assert macro["compras_tecidos"] == 5000.0
    assert macro["compras_aviamentos"] == 500.0
    assert macro["total_compras_insumos"] == 5500.0
    assert macro["total_mp_remessas_5901"] == 1726.49
    assert macro["saldo_capital_insumos"] == round(5500.0 - 1726.49, 2)
    assert macro["total_mao_obra_faccao"] == 800.0
    assert macro["qtd_remessas_auditadas"] == 1

    mod_bi = next(m for m in bi["modelos"] if m["modelo"] == "VESTIDO CROPPED JOYA")
    assert mod_bi["extras_cmv_peca"] == 8.5
    assert mod_bi["preco_venda"] == 299.9
    assert mod_bi["markup_real"] is not None
    assert mod_bi["margem_bruta_pct"] is not None

    ins_bi = next(i for i in bi["top_insumos"] if i["codigo_produto"] == "19585")
    assert ins_bi["depara"] is not None
    assert ins_bi["preco_compra_depara"] == 25.0

    # Remover vínculo De/Para
    r_del = client.delete(f"/api/v2/faccao/depara/{dp_id}", headers=headers)
    assert r_del.status_code == 200, r_del.text
    r_list_dp = client.get("/api/v2/faccao/depara", headers=headers)
    assert r_list_dp.status_code == 200
    assert len(r_list_dp.json()["deparas"]) == 0

