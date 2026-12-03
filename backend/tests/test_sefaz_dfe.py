import base64
from datetime import datetime, timedelta, timezone
import gzip
from unittest.mock import MagicMock, patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from app.db.models import CertificadoDigital
from app.db.session import get_sessionmaker, set_rls_context


def _criar_tenant_sefaz(tc, nome: str, cnpj: str, email: str):
    resp = tc.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": nome,
            "cnpj": cnpj,
            "is_bpo_partner": False,
            "admin_nome": f"Admin {nome}",
            "admin_email": email,
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _gerar_pfx_sintetico(razao: str, cnpj_digits: str, senha: str, expirado: bool = False) -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
        x509.NameAttribute(NameOID.COMMON_NAME, f"{razao}:{cnpj_digits}"),
    ])
    agora = datetime.now(timezone.utc)
    if expirado:
        inicio = agora - timedelta(days=400)
        fim = agora - timedelta(days=10)
    else:
        inicio = agora - timedelta(days=10)
        fim = agora + timedelta(days=355)

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(inicio)
        .not_valid_after(fim)
        .sign(key, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        name=b"cert-teste",
        key=key,
        cert=cert,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(senha.encode("utf-8")),
    )


def _gz_b64(xml_str: str) -> str:
    return base64.b64encode(gzip.compress(xml_str.encode("utf-8"))).decode("ascii")


def _soap_distdfe(c_stat: str, x_motivo: str, ult_nsu: str, max_nsu: str, docs: list[tuple[str, str, str]]) -> str:
    zips = "".join(
        f'<docZip NSU="{nsu}" schema="{schema}">{_gz_b64(xml_str)}</docZip>'
        for nsu, schema, xml_str in docs
    )
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope">'
        "<soap:Body><nfeDistDFeInteresseResponse><nfeDistDFeInteresseResult>"
        '<retDistDFeInt xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.01">'
        "<tpAmb>1</tpAmb><verAplic>1.0</verAplic>"
        f"<cStat>{c_stat}</cStat><xMotivo>{x_motivo}</xMotivo>"
        f"<ultNSU>{ult_nsu}</ultNSU><maxNSU>{max_nsu}</maxNSU>"
        f"<loteDistDFeInt>{zips}</loteDistDFeInt>"
        "</retDistDFeInt>"
        "</nfeDistDFeInteresseResult></nfeDistDFeInteresseResponse></soap:Body>"
        "</soap:Envelope>"
    )


def test_certificado_a1_upload_criptografia_validade_e_isolamento(client):
    reg_a = _criar_tenant_sefaz(client, "Lalua Teste SEFAZ", "11.222.333/0001-81", "sefaz_a@lalua.com.br")
    reg_b = _criar_tenant_sefaz(client, "Outra Empresa SEFAZ", "45.997.418/0001-53", "sefaz_b@outra.com.br")
    hdr_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
    hdr_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

    pfx_valido = _gerar_pfx_sintetico("LALUA COMERCIO DE MODAS LTDA", "10436619000105", "SenhaCert@2026", expirado=False)

    # 1. Senha incorreta -> 400
    r_bad = client.post(
        "/api/v2/sefaz/certificado",
        headers=hdr_a,
        files={"arquivo": ("lalua.pfx", pfx_valido, "application/x-pkcs12")},
        data={"senha": "senha-errada", "uf_autor": "BA", "ambiente": "PRODUCAO"},
    )
    assert r_bad.status_code == 400

    # 2. Upload válido -> 200 e sem vazar segredo
    r_ok = client.post(
        "/api/v2/sefaz/certificado",
        headers=hdr_a,
        files={"arquivo": ("lalua.pfx", pfx_valido, "application/x-pkcs12")},
        data={"senha": "SenhaCert@2026", "uf_autor": "BA", "ambiente": "PRODUCAO"},
    )
    assert r_ok.status_code == 200, r_ok.text
    body_ok = r_ok.json()
    assert body_ok["configurado"] is True
    assert body_ok["cnpj"] == "10436619000105"
    assert body_ok["razao_social"] == "LALUA COMERCIO DE MODAS LTDA"
    assert body_ok["vencido"] is False
    assert "pfx_criptografado" not in body_ok
    assert "senha_criptografada" not in body_ok

    # Verifica criptografia em repouso no banco
    SessionLocal = get_sessionmaker()
    with SessionLocal() as db:
        set_rls_context(db, reg_a["tenant"]["id"])
        cert_row = db.query(CertificadoDigital).filter(CertificadoDigital.tenant_id == reg_a["tenant"]["id"]).first()
        assert cert_row is not None
        assert "SenhaCert@2026" not in cert_row.senha_criptografada
        assert cert_row.pfx_criptografado.startswith("gAAAAA")

    # Tenant B não enxerga o certificado do Tenant A
    r_b_get = client.get("/api/v2/sefaz/certificado", headers=hdr_b)
    assert r_b_get.status_code == 200
    assert r_b_get.json()["configurado"] is False

    # 3. Certificado vencido -> salva com vencido=True, mas sincronização bloqueia com 422
    pfx_vencido = _gerar_pfx_sintetico("LALUA COMERCIO DE MODAS LTDA", "10436619000105", "SenhaAntiga@2025", expirado=True)
    r_exp = client.post(
        "/api/v2/sefaz/certificado",
        headers=hdr_a,
        files={"arquivo": ("antigo.pfx", pfx_vencido, "application/x-pkcs12")},
        data={"senha": "SenhaAntiga@2025", "uf_autor": "BA", "ambiente": "PRODUCAO"},
    )
    assert r_exp.status_code == 200, r_exp.text
    assert r_exp.json()["vencido"] is True

    r_sync_exp = client.post("/api/v2/sefaz/sincronizar", headers=hdr_a, json={"tipos": ["NFE"], "max_lotes": 1})
    assert r_sync_exp.status_code == 422
    assert "vencido" in r_sync_exp.json()["detail"].lower()


def test_sefaz_sincronizar_nfe_cte_e_exportar_lote(client):
    reg_a = _criar_tenant_sefaz(client, "Lalua Sync DFe", "11.222.333/0001-81", "sync_a@lalua.com.br")
    reg_b = _criar_tenant_sefaz(client, "Tenant Isolado", "45.997.418/0001-53", "sync_b@lalua.com.br")
    hdr_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
    hdr_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

    pfx_valido = _gerar_pfx_sintetico("LALUA COMERCIO DE MODAS LTDA", "10436619000105", "SenhaSync@2026", expirado=False)
    r_up = client.post(
        "/api/v2/sefaz/certificado",
        headers=hdr_a,
        files={"arquivo": ("lalua_2027.pfx", pfx_valido, "application/x-pkcs12")},
        data={"senha": "SenhaSync@2026", "uf_autor": "BA", "ambiente": "PRODUCAO"},
    )
    assert r_up.status_code == 200

    chave_nfe = "35261211222333000181550010001402351234567890"
    xml_nfe = f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
      <NFe><infNFe Id="NFe{chave_nfe}" versao="4.00">
        <ide><nNF>140235</nNF><dhEmi>2026-12-01T10:00:00-03:00</dhEmi></ide>
        <emit><CNPJ>12345678000195</CNPJ><xNome>FIACAO ALPINA LTDA</xNome></emit>
        <total><ICMSTot><vNF>1500.00</vNF></ICMSTot></total>
      </infNFe></NFe>
    </nfeProc>"""

    chave_cte = "29261173939449001165570010057145001215380254"
    xml_cte = f"""<cteProc xmlns="http://www.portalfiscal.inf.br/cte" versao="4.00">
      <CTe><infCte Id="CTe{chave_cte}" versao="4.00">
        <ide><nCT>5714500</nCT><dhEmi>2026-11-28T09:00:00-03:00</dhEmi></ide>
        <emit><CNPJ>73939449001165</CNPJ><xNome>TEX COURIER S.A</xNome></emit>
        <vPrest><vTPrest>23.06</vTPrest><vRec>20.85</vRec></vPrest>
      </infCte></CTe>
    </cteProc>"""

    soap_nfe = _soap_distdfe("138", "Documento localizado", "000000000000010", "000000000000010", [
        ("000000000000010", "procNFe_v4.00.xsd", xml_nfe),
    ])
    soap_cte = _soap_distdfe("138", "Documento localizado", "000000000000005", "000000000000005", [
        ("000000000000005", "procCTe_v4.00.xsd", xml_cte),
    ])

    def _fake_sefaz_post(url, data=None, headers=None, cert=None, timeout=30, verify=True):
        # Valida que _pem_temp_files entregou arquivos PEM reais
        assert cert and len(cert) == 2
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.text = soap_cte if "CTeDistribuicaoDFe" in url else soap_nfe
        return resp

    with patch("app.core.sefaz_dfe.requests.post", side_effect=_fake_sefaz_post):
        r_sync = client.post("/api/v2/sefaz/sincronizar", headers=hdr_a, json={"tipos": ["NFE", "CTE"], "max_lotes": 2})
        assert r_sync.status_code == 200, r_sync.text
        sync_data = r_sync.json()
        assert sync_data["novos"] == 2
        assert sync_data["resultados"]["NFE"]["ult_nsu"] == "000000000000010"
        assert sync_data["resultados"]["CTE"]["ult_nsu"] == "000000000000005"

        # 2ª sincronização idempotente (não duplica)
        r_sync2 = client.post("/api/v2/sefaz/sincronizar", headers=hdr_a, json={"tipos": ["NFE", "CTE"], "max_lotes": 1})
        assert r_sync2.status_code == 200
        assert r_sync2.json()["novos"] == 0

    r_docs = client.get("/api/v2/sefaz/documentos", headers=hdr_a)
    assert r_docs.status_code == 200
    docs = r_docs.json()["documentos"]
    assert len(docs) == 2

    doc_nfe = next(d for d in docs if d["tipo_doc"] == "NFE")
    doc_cte = next(d for d in docs if d["tipo_doc"] == "CTE")
    assert doc_nfe["numero_doc"] == "140235"
    assert doc_nfe["valor_total"] == 1500.0
    assert doc_nfe["xml_completo_disponivel"] is True
    assert doc_cte["numero_doc"] == "5714500"
    assert doc_cte["valor_total"] == 20.85  # Prioriza vRec sobre vTPrest

    # Tenant B não acessa documentos do Tenant A
    r_docs_b = client.get("/api/v2/sefaz/documentos", headers=hdr_b)
    assert r_docs_b.status_code == 200
    assert r_docs_b.json()["total"] == 0

    # Exportar lote devolve XMLs reais e marcar-importados limpa fila pendente
    ids = [doc_nfe["id"], doc_cte["id"]]
    r_exp = client.post("/api/v2/sefaz/documentos/exportar-lote", headers=hdr_a, json={"ids": ids})
    assert r_exp.status_code == 200
    arqs = r_exp.json()["arquivos"]
    assert len(arqs) == 2
    assert any("FIACAO ALPINA LTDA" in a["xml"] for a in arqs)
    assert any("TEX COURIER S.A" in a["xml"] for a in arqs)

    r_mark = client.post("/api/v2/sefaz/documentos/marcar-importados", headers=hdr_a, json={"ids": ids})
    assert r_mark.status_code == 200
    assert r_mark.json()["atualizados"] == 2

    r_pend = client.get("/api/v2/sefaz/documentos?apenas_nao_importados=true", headers=hdr_a)
    assert r_pend.json()["total"] == 0


def test_sefaz_filtro_emissao_na_sincronizacao_e_listagem(client):
    reg = _criar_tenant_sefaz(client, "Lalua Filtro Data", "11.222.333/0001-81", "filtro_dt@lalua.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}

    pfx_valido = _gerar_pfx_sintetico("LALUA COMERCIO DE MODAS LTDA", "10436619000105", "SenhaFiltro@2026", expirado=False)
    r_up = client.post(
        "/api/v2/sefaz/certificado",
        headers=hdr,
        files={"arquivo": ("lalua_2027.pfx", pfx_valido, "application/x-pkcs12")},
        data={"senha": "SenhaFiltro@2026", "uf_autor": "BA", "ambiente": "PRODUCAO"},
    )
    assert r_up.status_code == 200

    chave_antiga = "35261011222333000181550010001001001234567890"
    xml_antiga = f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
      <NFe><infNFe Id="NFe{chave_antiga}" versao="4.00">
        <ide><nNF>100100</nNF><dhEmi>2026-10-15T10:00:00-03:00</dhEmi></ide>
        <emit><CNPJ>12345678000195</CNPJ><xNome>FORNECEDOR OUTUBRO LTDA</xNome></emit>
        <total><ICMSTot><vNF>500.00</vNF></ICMSTot></total>
      </infNFe></NFe>
    </nfeProc>"""

    chave_dez = "35261211222333000181550010002002001234567890"
    xml_dez = f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
      <NFe><infNFe Id="NFe{chave_dez}" versao="4.00">
        <ide><nNF>200200</nNF><dhEmi>2026-12-01T14:00:00-03:00</dhEmi></ide>
        <emit><CNPJ>12345678000195</CNPJ><xNome>FIACAO ALPINA LTDA</xNome></emit>
        <total><ICMSTot><vNF>1800.00</vNF></ICMSTot></total>
      </infNFe></NFe>
    </nfeProc>"""

    soap_nfe = _soap_distdfe("138", "Documento localizado", "000000000000025", "000000000000025", [
        ("000000000000024", "procNFe_v4.00.xsd", xml_antiga),
        ("000000000000025", "procNFe_v4.00.xsd", xml_dez),
    ])

    def _fake_post(url, data=None, headers=None, cert=None, timeout=30, verify=True):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.text = soap_nfe
        return resp

    with patch("app.core.sefaz_dfe.requests.post", side_effect=_fake_post):
        r_sync = client.post(
            "/api/v2/sefaz/sincronizar",
            headers=hdr,
            json={"tipos": ["NFE"], "max_lotes": 1, "data_emissao_min": "2026-12-01"},
        )
        assert r_sync.status_code == 200, r_sync.text
        d_sync = r_sync.json()
        assert d_sync["novos"] == 1
        assert d_sync["ignorados_antigos"] == 1
        assert d_sync["resultados"]["NFE"]["ult_nsu"] == "000000000000025"
        assert d_sync["resultados"]["NFE"]["ultima_data_vista"] == "2026-12-01"
        assert d_sync["resultados"]["NFE"]["tem_mais"] is False
        assert d_sync["tem_mais"] is False

    # Verifica tem_mais=True quando max_nsu > ult_nsu
    soap_parcial = _soap_distdfe("138", "Documento localizado", "000000000000026", "000000000000100", [
        ("000000000000026", "procNFe_v4.00.xsd", xml_antiga),
    ])

    def _fake_post_parcial(url, data=None, headers=None, cert=None, timeout=30, verify=True):
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.text = soap_parcial
        return resp

    with patch("app.core.sefaz_dfe.requests.post", side_effect=_fake_post_parcial):
        r_sync_parc = client.post(
            "/api/v2/sefaz/sincronizar",
            headers=hdr,
            json={"tipos": ["NFE"], "max_lotes": 1, "data_emissao_min": "2026-12-01"},
        )
        assert r_sync_parc.status_code == 200
        assert r_sync_parc.json()["resultados"]["NFE"]["tem_mais"] is True
        assert r_sync_parc.json()["tem_mais"] is True

    r_ok = client.get(
        "/api/v2/sefaz/documentos?data_ini=2026-12-01&data_fim=2026-12-31&busca=ALPINA",
        headers=hdr,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["total"] == 1
    assert r_ok.json()["documentos"][0]["numero_doc"] == "200200"

    r_vazio = client.get(
        "/api/v2/sefaz/documentos?data_ini=2026-11-01&data_fim=2026-11-30",
        headers=hdr,
    )
    assert r_vazio.status_code == 200
    assert r_vazio.json()["total"] == 0


def test_sefaz_sincronizar_nfse_nacional_adn_e_ignorar_proprias(client):
    reg = _criar_tenant_sefaz(client, "Lalua NFSe ADN", "11.222.333/0001-81", "nfse_adn@lalua.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}

    pfx_valido = _gerar_pfx_sintetico("LALUA COMERCIO DE MODAS LTDA", "10436619000105", "SenhaNFSe@2026", expirado=False)
    r_up = client.post(
        "/api/v2/sefaz/certificado",
        headers=hdr,
        files={"arquivo": ("lalua_2027.pfx", pfx_valido, "application/x-pkcs12")},
        data={"senha": "SenhaNFSe@2026", "uf_autor": "BA", "ambiente": "PRODUCAO"},
    )
    assert r_up.status_code == 200

    chave_tomada = "29274082299887766000111000000000000123261201234567"  # 50 dígitos
    assert len(chave_tomada) == 50
    xml_nfse_tomada = f"""<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">
      <infNFSe Id="NFS{chave_tomada}">
        <nNFSe>452</nNFSe>
        <dhProc>2026-12-01T15:30:00-03:00</dhProc>
        <emit><CNPJ>99887766000111</CNPJ><xNome>AGENCIA CRIATIVA DIGITAL LTDA</xNome></emit>
        <valores><vLiq>850.00</vLiq></valores>
        <DPS><infDPS><dhEmi>2026-12-01</dhEmi><toma><CNPJ>10436619000105</CNPJ></toma></infDPS></DPS>
      </infNFSe>
    </NFSe>"""

    chave_propria = "29274082210436619000105000000000000999261201999999"
    xml_nfse_propria = f"""<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">
      <infNFSe Id="NFS{chave_propria}">
        <nNFSe>999</nNFSe>
        <dhProc>2026-12-01T16:00:00-03:00</dhProc>
        <emit><CNPJ>10436619000105</CNPJ><xNome>LALUA COMERCIO DE MODAS LTDA</xNome></emit>
        <valores><vLiq>1200.00</vLiq></valores>
      </infNFSe>
    </NFSe>"""

    adn_json = {
        "StatusProcessamento": "DOCUMENTOS_LOCALIZADOS",
        "LoteDFe": [
            {
                "NSU": 101,
                "ChaveAcesso": chave_tomada,
                "TipoDocumento": "NFSE",
                "ArquivoXml": _gz_b64(xml_nfse_tomada),
            },
            {
                "NSU": 102,
                "ChaveAcesso": chave_propria,
                "TipoDocumento": "NFSE",
                "ArquivoXml": _gz_b64(xml_nfse_propria),
            },
            {
                "NSU": 103,
                "ChaveAcesso": chave_tomada,
                "TipoDocumento": "EVENTO",
                "ArquivoXml": _gz_b64("<evento/>"),
            },
        ],
    }

    def _fake_adn_get(url, params=None, headers=None, cert=None, timeout=30, verify=True):
        assert "adn.nfse.gov.br/contribuintes/DFe/0" in url
        assert params.get("cnpjConsulta") == "10436619000105"
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = adn_json
        return resp

    with patch("app.core.sefaz_dfe.requests.get", side_effect=_fake_adn_get):
        r_sync = client.post(
            "/api/v2/sefaz/sincronizar",
            headers=hdr,
            json={"tipos": ["NFSE"], "max_lotes": 2, "data_emissao_min": "2026-12-01"},
        )
        assert r_sync.status_code == 200, r_sync.text
        d_sync = r_sync.json()
        assert d_sync["novos"] == 1
        assert d_sync["resultados"]["NFSE"]["ult_nsu"] == "103"

    r_docs = client.get("/api/v2/sefaz/documentos?tipo_doc=NFSE", headers=hdr)
    assert r_docs.status_code == 200
    assert r_docs.json()["total"] == 1
    doc = r_docs.json()["documentos"][0]
    assert len(doc["chave_acesso"]) == 50
    assert doc["numero_doc"] == "452"
    assert doc["nome_emitente"] == "AGENCIA CRIATIVA DIGITAL LTDA"
    assert doc["valor_total"] == 850.0
    assert doc["xml_completo_disponivel"] is True

    r_exp = client.post("/api/v2/sefaz/documentos/exportar-lote", headers=hdr, json={"ids": [doc["id"]]})
    assert r_exp.status_code == 200
    assert "AGENCIA CRIATIVA DIGITAL LTDA" in r_exp.json()["arquivos"][0]["xml"]


def test_sefaz_reiniciar_nsu_recupera_datas_anteriores_e_preserva_cursor_em_656(client):
    reg = _criar_tenant_sefaz(client, "Lalua Rebuscar NSU", "11.222.333/0001-81", "rebuscar@lalua.com.br")
    hdr = {"Authorization": f"Bearer {reg['access_token']}"}

    pfx_valido = _gerar_pfx_sintetico("LALUA COMERCIO DE MODAS LTDA", "10436619000105", "SenhaRebusca@2026", expirado=False)
    r_up = client.post(
        "/api/v2/sefaz/certificado",
        headers=hdr,
        files={"arquivo": ("lalua_2027.pfx", pfx_valido, "application/x-pkcs12")},
        data={"senha": "SenhaRebusca@2026", "uf_autor": "BA", "ambiente": "PRODUCAO"},
    )
    assert r_up.status_code == 200

    chave_nov05 = "35261111222333000181550010000511001234567890"
    xml_nov05 = f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
      <NFe><infNFe Id="NFe{chave_nov05}" versao="4.00">
        <ide><nNF>51100</nNF><dhEmi>2026-11-05T10:00:00-03:00</dhEmi></ide>
        <emit><CNPJ>12345678000195</CNPJ><xNome>TECELAGEM NOVEMBRO LTDA</xNome></emit>
        <total><ICMSTot><vNF>920.00</vNF></ICMSTot></total>
      </infNFe></NFe>
    </nfeProc>"""

    chave_dez01 = "35261211222333000181550010000112001234567890"
    xml_dez01 = f"""<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
      <NFe><infNFe Id="NFe{chave_dez01}" versao="4.00">
        <ide><nNF>11200</nNF><dhEmi>2026-12-01T14:00:00-03:00</dhEmi></ide>
        <emit><CNPJ>12345678000195</CNPJ><xNome>MALHARIA DEZEMBRO LTDA</xNome></emit>
        <total><ICMSTot><vNF>1800.00</vNF></ICMSTot></total>
      </infNFe></NFe>
    </nfeProc>"""

    soap_138_lote = _soap_distdfe("138", "Documento localizado", "000000000000025", "000000000000025", [
        ("000000000000024", "procNFe_v4.00.xsd", xml_nov05),
        ("000000000000025", "procNFe_v4.00.xsd", xml_dez01),
    ])
    soap_137 = _soap_distdfe("137", "Nenhum documento localizado", "000000000000025", "000000000000025", [])
    soap_656 = _soap_distdfe("656", "Consumo Indevido", "000000000000000", "000000000000000", [])

    envelopes_enviados = []
    soap_atual = {"xml": soap_138_lote}

    def _fake_post(url, data=None, headers=None, cert=None, timeout=30, verify=True):
        envelopes_enviados.append(data.decode("utf-8") if isinstance(data, bytes) else str(data))
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.text = soap_atual["xml"]
        return resp

    with patch("app.core.sefaz_dfe.requests.post", side_effect=_fake_post):
        # 1) Primeira sync a partir de 25/11/2026: descarta 05/11/2026 e avança cursor até 25
        r1 = client.post(
            "/api/v2/sefaz/sincronizar",
            headers=hdr,
            json={"tipos": ["NFE"], "max_lotes": 1, "data_emissao_min": "2026-11-25"},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["novos"] == 1
        assert d1["ignorados_antigos"] == 1
        assert d1["resultados"]["NFE"]["ult_nsu"] == "000000000000025"

        # 2) Segunda sync voltando data sem reiniciar NSU -> consulta a partir do NSU 25 e retorna 137
        soap_atual["xml"] = soap_137
        r2 = client.post(
            "/api/v2/sefaz/sincronizar",
            headers=hdr,
            json={"tipos": ["NFE"], "max_lotes": 1, "data_emissao_min": "2026-11-05", "reiniciar_nsu": False},
        )
        assert r2.status_code == 200, r2.text
        assert "<ultNSU>000000000000025</ultNSU>" in envelopes_enviados[-1]
        assert r2.json()["novos"] == 0

        # 3) Terceira sync com reiniciar_nsu=True recebendo 656 -> envia NSU 000..000 mas preserva cursor 25 no banco
        soap_atual["xml"] = soap_656
        r3 = client.post(
            "/api/v2/sefaz/sincronizar",
            headers=hdr,
            json={"tipos": ["NFE"], "max_lotes": 1, "data_emissao_min": "2026-11-05", "reiniciar_nsu": True},
        )
        assert r3.status_code == 200, r3.text
        assert "<ultNSU>000000000000000</ultNSU>" in envelopes_enviados[-1]
        assert r3.json()["resultados"]["NFE"]["cStat"] == "656"

        r_cert = client.get("/api/v2/sefaz/certificado", headers=hdr)
        assert r_cert.status_code == 200
        assert r_cert.json()["ult_nsu_nfe"] == "000000000000025"

        # 4) Quarta sync com reiniciar_nsu=True recebendo 138 -> envia NSU 000..000, recupera 05/11/2026 sem recontar dez01 como atualizado
        soap_atual["xml"] = soap_138_lote
        r4 = client.post(
            "/api/v2/sefaz/sincronizar",
            headers=hdr,
            json={"tipos": ["NFE"], "max_lotes": 1, "data_emissao_min": "2026-11-05", "reiniciar_nsu": True},
        )
        assert r4.status_code == 200, r4.text
        assert "<ultNSU>000000000000000</ultNSU>" in envelopes_enviados[-1]
        d4 = r4.json()
        assert d4["novos"] == 1
        assert d4["atualizados"] == 0

    r_nov05 = client.get(
        "/api/v2/sefaz/documentos?data_ini=2026-11-05&data_fim=2026-11-05",
        headers=hdr,
    )
    assert r_nov05.status_code == 200
    assert r_nov05.json()["total"] == 1
    assert r_nov05.json()["documentos"][0]["data_emissao"] == "2026-11-05"
    assert r_nov05.json()["documentos"][0]["numero_doc"] == "51100"
