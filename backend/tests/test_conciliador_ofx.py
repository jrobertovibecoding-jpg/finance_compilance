from datetime import date
from decimal import Decimal
import uuid

from app.db.models import ConciliacaoItem, ContaBancaria, ExtratoBancario, ExtratoTransacao, Titulo
from app.db.session import get_sessionmaker, set_rls_context


def _build_ofx(transactions: list[tuple[str, str, str, str]]) -> bytes:
    """
    transactions: list of (dtposted_yyyymmdd, trnamt, fitid, memo)
    """
    blocos = []
    for dt_s, amt_s, fitid_s, memo_s in transactions:
        fitid_tag = f"<FITID>{fitid_s}\n" if fitid_s else ""
        blocos.append(
            "<STMTTRN>\n"
            "<TRNTYPE>DEBIT\n"
            f"<DTPOSTED>{dt_s}000000\n"
            f"<TRNAMT>{amt_s}\n"
            f"{fitid_tag}"
            f"<MEMO>{memo_s}\n"
            "</STMTTRN>\n"
        )
    corpo = (
        "OFXHEADER:100\nDATA:OFXSGML\nVERSION:102\nSECURITY:NONE\nENCODING:USASCII\n"
        "CHARSET:1252\nCOMPRESSION:NONE\nOLDFILEUID:NONE\nNEWFILEUID:NONE\n\n"
        "<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>BRL\n"
        "<BANKACCTFROM><BANKID>0341<ACCTID>459102<ACCTTYPE>CHECKING</BANKACCTFROM>\n"
        "<BANKTRANLIST>\n"
        + "".join(blocos)
        + "</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>\n"
    )
    return corpo.encode("latin-1")


def _registrar_tenant(client, email: str):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA CONCILIADOR TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Conciliador",
            "admin_email": email,
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    d = reg.json()
    return d, {"Authorization": f"Bearer {d['access_token']}"}


def test_ofx_reimport_sem_fitid_e_fitid_renumerado_nao_duplica_e_filtra(client):
    reg, hdr = _registrar_tenant(client, "ofx.reimport@boah.com.br")
    tenant_id = reg["tenant"]["id"]

    # Mesmo arquivo contém 2 débitos legítimos idênticos de 45,45 no dia 10/12 + 1 tarifa + 1 boleto sem FITID
    ofx1 = _build_ofx([
        ("20261210", "-45.45", "", "PIX TRANSF LAISE SILVA"),
        ("20261210", "-45.45", "", "PIX TRANSF LAISE SILVA"),
        ("20261211", "-120.50", "ITAU_ORIG_01", "PAG BOLETO FORNECEDOR ALPHA"),
        ("20261212", "-69.90", "ITAU_ORIG_02", "TAR CONTA PACOTE ITAU"),
    ])

    r1 = client.post(
        "/api/v2/erp/conciliar-ofx",
        headers=hdr,
        files={"arquivo": ("ext1.ofx", ofx1, "application/octet-stream")},
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["total_debitos_ofx"] == 4
    assert d1["novas_transacoes"] == 4
    assert d1["duplicadas_ignoradas"] == 0

    # Reimporta o mesmo arquivo sem FITID -> 0 novas transações
    r2 = client.post(
        "/api/v2/erp/conciliar-ofx",
        headers=hdr,
        files={"arquivo": ("ext1_repetido.ofx", ofx1, "application/octet-stream")},
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["novas_transacoes"] == 0
    assert d2["duplicadas_ignoradas"] == 4

    # Reimporta janela sobreposta com FITIDs renumerados pelo banco + 1 lançamento genuinamente novo no dia 14/12
    ofx_sobreposto = _build_ofx([
        ("20261210", "-45.45", "RENUM_101", "PIX  TRANSF   LAISE SILVA"),
        ("20261210", "-45.45", "RENUM_102", "PIX TRANSF LAISE SILVA"),
        ("20261211", "-120.50", "RENUM_103", "PAG BOLETO FORNECEDOR ALPHA"),
        ("20261214", "-250.00", "ITAU_NEW_03", "PIX FORNECEDOR BETA"),
    ])
    r3 = client.post(
        "/api/v2/erp/conciliar-ofx",
        headers=hdr,
        files={"arquivo": ("ext2_sobreposto.ofx", ofx_sobreposto, "application/octet-stream")},
    )
    assert r3.status_code == 200, r3.text
    d3 = r3.json()
    assert d3["novas_transacoes"] == 1
    assert d3["duplicadas_ignoradas"] == 3

    # Verifica contagem total exata no banco = 5
    r_all = client.get("/api/v2/erp/extrato-transacoes", headers=hdr)
    assert r_all.status_code == 200
    assert len(r_all.json()["itens"]) == 5

    # Testa filtros de período, status e busca em GET /extrato-transacoes
    r_dt = client.get("/api/v2/erp/extrato-transacoes?data_ini=2026-12-12&data_fim=2026-12-14", headers=hdr)
    assert len(r_dt.json()["itens"]) == 2

    r_tar = client.get("/api/v2/erp/extrato-transacoes?status=TARIFA", headers=hdr)
    assert len(r_tar.json()["itens"]) == 1
    assert r_tar.json()["itens"][0]["memo"] == "TAR CONTA PACOTE ITAU"

    r_val = client.get("/api/v2/erp/extrato-transacoes?busca=250,00", headers=hdr)
    assert len(r_val.json()["itens"]) == 1
    assert r_val.json()["itens"][0]["memo"] == "PIX FORNECEDOR BETA"

    # Garante que os 2 débitos legítimos de 45,45 foram mantidos
    r_45 = client.get("/api/v2/erp/extrato-transacoes?busca=45,45", headers=hdr)
    assert len(r_45.json()["itens"]) == 2


def test_conciliar_grupo_deduplicar_e_desvincular_sem_duplicar(client):
    reg, hdr = _registrar_tenant(client, "ofx.conciliar.desv@boah.com.br")
    tenant_id = reg["tenant"]["id"]
    emp_id = reg["empresa_padrao_id"]

    # Cria título a pagar no sistema
    r_tit = client.post(
        "/api/v2/titulos",
        headers=hdr,
        json={
            "empresa_id": emp_id,
            "numero_documento": "NF-CONC-55",
            "favorecido_nome": "Fornecedor Alpha",
            "dt_emissao": "2026-12-10",
            "dt_vencimento": "2026-12-11",
            "valor_bruto": "500.00",
        },
    )
    assert r_tit.status_code == 201, r_tit.text
    tit_id = r_tit.json()["id"]

    # Cria segundo título
    r_tit2 = client.post(
        "/api/v2/titulos",
        headers=hdr,
        json={
            "empresa_id": emp_id,
            "numero_documento": "NF-MANUAL-77",
            "favorecido_nome": "Fornecedor Manual",
            "dt_emissao": "2026-12-10",
            "dt_vencimento": "2026-12-11",
            "valor_bruto": "320.00",
        },
    )
    assert r_tit2.status_code == 201
    tit2_id = r_tit2.json()["id"]

    ofx_manual = _build_ofx([("20261211", "-320.00", "", "PIX FORNECEDOR MANUAL")])
    r_ofx = client.post(
        "/api/v2/erp/conciliar-ofx",
        headers=hdr,
        files={"arquivo": ("manual.ofx", ofx_manual, "application/octet-stream")},
    )
    assert r_ofx.status_code == 200
    assert r_ofx.json()["novas_transacoes"] == 1

    # Nota já foi conciliada automaticamente OU pendente? Aqui tit2 tinha 320.00 igual, então auto-conciliou!
    # Vamos testar inserindo transação pendente sem vínculo prévio (ex: valor 220 != 195 -> fica pendente)
    r_tit3 = client.post(
        "/api/v2/titulos",
        headers=hdr,
        json={
            "empresa_id": emp_id,
            "numero_documento": "NF-DESV-99",
            "favorecido_nome": "Fornecedor Desvincular",
            "dt_emissao": "2026-12-11",
            "dt_vencimento": "2026-12-12",
            "valor_bruto": "195.00",
        },
    )
    assert r_tit3.status_code == 201
    tit3_id = r_tit3.json()["id"]
    with get_sessionmaker()() as _db_chk:
        set_rls_context(_db_chk, tenant_id)
        _t3 = _db_chk.query(Titulo).filter(Titulo.id == tit3_id).first()
        tit3_num_tx = str(_t3.numero_tx or _t3.numero_documento or "")

    # Sobe OFX de 200.00 (não bate exato se tit3 for aberto depois, mas juros 5% pode bater se tit3 existir! Então subimos OFX antes ou valor diferente > 5%)
    ofx_sem_match = _build_ofx([("20261212", "-220.00", "FITID_MAN_220", "PIX DESVINCULAR LTDA")])
    r_ofx2 = client.post(
        "/api/v2/erp/conciliar-ofx",
        headers=hdr,
        files={"arquivo": ("manual2.ofx", ofx_sem_match, "application/octet-stream")},
    )
    assert r_ofx2.status_code == 200
    assert r_ofx2.json()["novas_transacoes"] == 1

    itens_pend = client.get("/api/v2/erp/extrato-transacoes?status=PENDENTE", headers=hdr).json()["itens"]
    tx_220 = next(x for x in itens_pend if abs(x["valor"] - 220.0) < 0.01)

    # Conciliar manualmente passando extrato_tx_id (com diferente FITID simulado para garantir uso de extrato_tx_id e ZERO duplicidade)
    r_grp = client.post(
        "/api/v2/erp/conciliar-grupo",
        headers=hdr,
        json={
            "titulo_ids": [tit3_id],
            "extrato_tx_id": tx_220["id"],
            "extrato_fitid": "FITID_DIFERENTE_FRONTEND",
            "extrato_valor": 220.00,
            "extrato_data": "2026-12-12",
            "extrato_memo": "PIX DESVINCULAR LTDA",
            "tipo_diferenca": "JUROS",
        },
    )
    assert r_grp.status_code == 200, r_grp.text

    # Confirma que NÃO duplicou ExtratoTransacao e retornou titulo_numero_id corretamente
    itens_apos = client.get("/api/v2/erp/extrato-transacoes", headers=hdr).json()["itens"]
    lista_220 = [x for x in itens_apos if abs(x["valor"] - 220.0) < 0.01]
    assert len(lista_220) == 1
    assert lista_220[0]["conciliado"] is True
    assert lista_220[0]["titulo_numero_id"] == tit3_num_tx

    # Desvincular no backend reabre título e desmarca extrato
    r_desv = client.post(f"/api/v2/erp/extrato-transacoes/{tx_220['id']}/desvincular", headers=hdr)
    assert r_desv.status_code == 200, r_desv.text
    assert tit3_id in r_desv.json()["titulos_reabertos"]

    itens_pos_desv = client.get("/api/v2/erp/extrato-transacoes?status=PENDENTE", headers=hdr).json()["itens"]
    assert any(x["id"] == tx_220["id"] and not x["conciliado"] for x in itens_pos_desv)

    # Injeta duplicatas antigas pré-existentes no banco (extrato_id diferentes) + repetição legítima no mesmo extrato_id
    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        set_rls_context(db, tenant_id)
        conta = db.query(ContaBancaria).filter(ContaBancaria.tenant_id == tenant_id).first()
        ext_a = ExtratoBancario(tenant_id=tenant_id, conta_bancaria_id=conta.id, origem="OFX", arquivo_nome="dup_a.ofx")
        ext_b = ExtratoBancario(tenant_id=tenant_id, conta_bancaria_id=conta.id, origem="OFX", arquivo_nome="dup_b.ofx")
        db.add_all([ext_a, ext_b])
        db.flush()
        db.add_all([
            # Duplicata legítima dentro de ext_a (2x)
            ExtratoTransacao(
                id=str(uuid.uuid4()), tenant_id=tenant_id, extrato_id=ext_a.id, conta_bancaria_id=conta.id,
                fitid="DUP_LEG_1", data_movimento=date(2026, 12, 13), tipo="DEBIT",
                valor=Decimal("75.00"), memo="PIX REPETIDO MESMO DIA", conciliado=False,
            ),
            ExtratoTransacao(
                id=str(uuid.uuid4()), tenant_id=tenant_id, extrato_id=ext_a.id, conta_bancaria_id=conta.id,
                fitid="DUP_LEG_2", data_movimento=date(2026, 12, 13), tipo="DEBIT",
                valor=Decimal("75.00"), memo="PIX REPETIDO MESMO DIA", conciliado=False,
            ),
            # Reimportação acidental de ext_b com mesmo débito -> deve manter apenas 2 (max_por_extrato=2) e remover 1!
            ExtratoTransacao(
                id=str(uuid.uuid4()), tenant_id=tenant_id, extrato_id=ext_b.id, conta_bancaria_id=conta.id,
                fitid="DUP_REIMP_3", data_movimento=date(2026, 12, 13), tipo="DEBIT",
                valor=Decimal("75.00"), memo="PIX REPETIDO MESMO DIA", conciliado=False,
            ),
            # Duplicata clássica de importação 1x em cada extrato
            ExtratoTransacao(
                id=str(uuid.uuid4()), tenant_id=tenant_id, extrato_id=ext_a.id, conta_bancaria_id=conta.id,
                fitid="UNICO_A", data_movimento=date(2026, 12, 14), tipo="DEBIT",
                valor=Decimal("188.00"), memo="PAG BOLETO UNICO", conciliado=True,
            ),
            ExtratoTransacao(
                id=str(uuid.uuid4()), tenant_id=tenant_id, extrato_id=ext_b.id, conta_bancaria_id=conta.id,
                fitid="UNICO_B", data_movimento=date(2026, 12, 14), tipo="DEBIT",
                valor=Decimal("188.00"), memo="PAG BOLETO UNICO", conciliado=False,
            ),
        ])
        db.commit()
    finally:
        db.close()

    r_dedup = client.post("/api/v2/erp/extrato-transacoes/deduplicar", headers=hdr)
    assert r_dedup.status_code == 200, r_dedup.text
    assert r_dedup.json()["removidas"] == 2

    itens_finais = client.get("/api/v2/erp/extrato-transacoes", headers=hdr).json()["itens"]
    assert len([x for x in itens_finais if abs(x["valor"] - 75.0) < 0.01]) == 2
    list_188 = [x for x in itens_finais if abs(x["valor"] - 188.0) < 0.01]
    assert len(list_188) == 1
    assert list_188[0]["conciliado"] is True
