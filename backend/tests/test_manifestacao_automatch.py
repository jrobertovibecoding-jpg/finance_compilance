from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from app.core.sefaz_dfe import assinar_evento_manifestacao_xml
from app.db.models import ContaBancaria, Empresa, ExtratoBancario, ExtratoTransacao
from app.db.session import get_sessionmaker


def _gerar_pfx_teste(senha: str = "123456") -> bytes:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMPRESA TESTE LTDA:10436619000105")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365))
        .sign(key, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        name=b"teste",
        key=key,
        cert=cert,
        cas=None,
        encryption_algorithm=serialization.BestAvailableEncryption(senha.encode("utf-8")),
    )


def test_sefaz_assinar_manifestacao_destinatario_xmldsig():
    pfx = _gerar_pfx_teste("123456")
    chave = "29261210436619000105550010000123451000123456"
    xml_assinado = assinar_evento_manifestacao_xml(
        chave_acesso=chave,
        cnpj="10436619000105",
        tp_evento="210210",
        pfx_bytes=pfx,
        senha="123456",
        ambiente="PRODUCAO",
    )
    assert "<envEvento" in xml_assinado
    assert f"<chNFe>{chave}</chNFe>" in xml_assinado
    assert "<tpEvento>210210</tpEvento>" in xml_assinado
    assert "<SignatureValue>" in xml_assinado
    assert "<X509Certificate>" in xml_assinado

    with pytest.raises(ValueError, match="justificativa"):
        assinar_evento_manifestacao_xml(
            chave_acesso=chave,
            cnpj="10436619000105",
            tp_evento="210240",
            pfx_bytes=pfx,
            senha="123456",
            justificativa="curta",
        )


def test_ofx_auto_match_concilia_em_1_clique(client):
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "AutoMatch OFX LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Tesouraria",
            "admin_email": "tesouraria.am@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    tenant_id = r_reg.json()["tenant"]["id"]
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}
    hoje = date.today()

    # Lança título aberto
    r_doc = client.post(
        "/api/v2/erp/gravar-documento",
        headers=headers,
        json={
            "tipo_doc": "NF-e",
            "favorecido": "MENEGOTTI TEXTIL LTDA",
            "cnpj": "11222333000181",
            "numero_doc": "98765",
            "valor_bruto": 1250.50,
            "data_emissao": hoje.isoformat(),
            "vencimento": hoje.isoformat(),
            "forma_pgto": "BOLETO",
        },
    )
    assert r_doc.status_code in (200, 201), r_doc.text

    # Insere transação OFX pendente correspondente
    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        emp = db.query(Empresa).filter(Empresa.tenant_id == tenant_id).first()
        cb = ContaBancaria(
            tenant_id=tenant_id,
            empresa_id=emp.id,
            banco_codigo="341",
            banco_nome="ITAU",
            agencia="1234",
            conta="56789",
            dac="0",
        )
        db.add(cb)
        db.flush()
        ext = ExtratoBancario(
            tenant_id=tenant_id,
            conta_bancaria_id=cb.id,
            arquivo_nome="extrato.ofx",
            periodo_inicio=hoje,
            periodo_fim=hoje,
        )
        db.add(ext)
        db.flush()
        tx = ExtratoTransacao(
            tenant_id=tenant_id,
            extrato_id=ext.id,
            conta_bancaria_id=cb.id,
            fitid="FITID-AUTO-001",
            data_movimento=hoje,
            valor=Decimal("1250.50"),
            tipo="DEBIT",
            memo="PAGTO BOLETO MENEGOTTI TEXTIL NF 98765",
            conciliado=False,
        )
        db.add(tx)
        db.commit()
    finally:
        db.close()

    # 1. Preview (aplicar=false)
    r_prev = client.post("/api/v2/erp/ofx/auto-match?aplicar=false", headers=headers)
    assert r_prev.status_code == 200, r_prev.text
    assert r_prev.json()["qtd_matches"] == 1
    assert r_prev.json()["matches"][0]["confianca"] == "ALTA"

    # 2. Aplicar Auto-Match em 1 clique
    r_apply = client.post("/api/v2/erp/ofx/auto-match?aplicar=true", headers=headers)
    assert r_apply.status_code == 200, r_apply.text
    assert r_apply.json()["qtd_conciliados"] == 1
    assert r_apply.json()["total_valor"] == 1250.50

    # Confirma que título ficou PAGO/conciliado
    titulos = client.get("/api/v2/erp/titulos", headers=headers).json()["titulos"]
    assert titulos[0]["conciliada"] is True
