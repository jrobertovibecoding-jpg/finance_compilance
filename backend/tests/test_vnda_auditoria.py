from __future__ import annotations

from decimal import Decimal
import json

from app.core import vnda_auditoria


TEXTO_REAL_NFSE_4703 = """
DANFSe v2.0
Documento Auxiliar da NFS-e
Município: Osasco - SP
CHAVE DE ACESSO DA NFS-e
35344011212803527000133000000000470326127516560015
NÚMERO DA NFS-e
4703
COMPETÊNCIA DA NFS-e
03/12/2026
DATA E HORA DA EMISSÃO DA NFS-e
03/12/2026 19:52:20
PRESTADOR / FORNECEDOR CNPJ / CPF / NIF
12.803.527/0001-33
Nome / Nome Empresarial
VNDA SERVICOS DE TECNOLOGIA DA INFORMACAO LTDA
TOMADOR / ADQUIRENTE CNPJ / CPF / NIF
10.436.619/0001-05
Nome / Nome Empresarial
LALUA COMERCIO DE MODAS EIRELI
SERVIÇO PRESTADO
1.05 - Licenciamento ou cessão de direito de uso de programas de computação
Descrição do Serviço
Referente à mensalidade (R$ 299,00) + R$2.443,82 { { 1,00% * 227.077,14 [R$ 228.610,09 (Confirmados Ecommerce) - R$ -1.532,95 (Cancelados Ecommerce)] + 1,00% * 17.304,39 [R$ 17.304,39 (Confirmados Direct) - R$ 0,00 (Cancelados Direct) - R$ 0,00 (Confirmados Pronta Entrega) + R$ 0,00 (Cancelados Pronta Entrega)]} - Tributos aproximados: R$ 368,91 (Federal) e R$ 57,87 (Municipal). Fonte: IBPT 5F6AA1
TRIBUTAÇÃO MUNICIPAL (ISSQN)
BC ISSQN
R$ 2.742,82
Alíquota Aplicada
2,00 %
ISSQN Apurado
R$ 54,86
TRIBUTAÇÃO IBS / CBS
Total do IBS/CBS
R$ 26,88
VALOR TOTAL DA NFS-e VALOR DA OPERAÇÃO / SERVIÇO
R$ 2.742,82
Total das Retenções (ISSQN / Federais)
R$ 0,00
VALOR LÍQUIDO DA NFS-e
R$ 2.742,82
"""


def test_parse_nfse_real_4703_e_matematica_interna():
    dados = vnda_auditoria.parse_nfse_vnda(TEXTO_REAL_NFSE_4703, filename="nfse_4703.pdf")
    assert dados["numero_nfse"] == "4703"
    assert dados["chave_nfse"] == "35344011212803527000133000000000470326127516560015"
    assert dados["dt_emissao"] == "2026-12-03"
    assert dados["periodo_inicio"] == "2026-11-01"
    assert dados["periodo_fim"] == "2026-11-30"
    assert dados["prestador_cnpj"] == "12803527000133"
    assert dados["tomador_cnpj"] == "10436619000105"
    assert dados["valor_servico"] == Decimal("2742.82")
    assert dados["valor_liquido"] == Decimal("2742.82")
    assert dados["valor_retencoes"] == Decimal("0.00")
    assert dados["ibs_cbs_total"] == Decimal("26.88")
    assert dados["matematica_ok"] is True

    f = dados["formula"]
    assert f["mensalidade"] == Decimal("299.00")
    assert f["aliquota_principal_pct"] == Decimal("1.0000")
    assert f["confirmados_ecommerce"] == Decimal("228610.09")
    assert f["cancelados_ecommerce"] == Decimal("1532.95")
    assert f["base_ecommerce_calculada"] == Decimal("227077.14")
    assert f["confirmados_direct"] == Decimal("17304.39")
    assert f["cancelados_direct"] == Decimal("0.00")
    assert f["base_direct_calculada"] == Decimal("17304.39")
    assert f["base_total_calculada"] == Decimal("244381.53")
    assert f["comissao_total_calculada"] == Decimal("2443.82")
    assert f["valor_total_calculado"] == Decimal("2742.82")


def test_decodificar_linha_digitavel_boleto_febraban_pos_2025():
    # Fator 1657 no ciclo pós-22/02/2025 -> 2025-02-22 + 657 dias = 2026-12-11
    linha = "23791640039000005701975001871906116570000274282"
    dec = vnda_auditoria.decodificar_linha_digitavel_boleto(linha)
    assert dec["valido"] is True
    assert dec["banco"] == "237"
    assert dec["dt_vencimento"] == "2026-12-11"
    assert dec["valor"] == Decimal("2742.82")


def test_fluxo_completo_api_vnda_aprovado_divergente_relatorio_e_cp(client, monkeypatch):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "LALUA COMERCIO DE MODAS EIRELI",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Financeiro",
            "admin_email": "roberto.vnda@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # 1. Configura API Vnda e garante mascaramento de token
    cfg_save = client.post(
        "/api/v2/vnda/config",
        headers=headers,
        json={
            "api_url": "https://api.vnda.com.br",
            "shop_host": "lalua.vnda.com.br",
            "api_token": "tok_vnda_super_secreto_9876",
            "mensalidade_contratada": 299.00,
            "aliquota_comissao_pct": 1.00,
            "base_calculo_frete": "AUTO",
            "tolerancia_reais": 1.00,
        },
    )
    assert cfg_save.status_code == 200, cfg_save.text
    cfg_json = cfg_save.json()
    assert cfg_json["tem_token"] is True
    assert "super_secreto" not in cfg_json["token_mascarado"]

    class _FakeResp:
        def __init__(self, status_code: int, payload, x_pagination: str | None = None):
            self.status_code = status_code
            self._payload = payload
            self.headers = {"X-Pagination": x_pagination} if x_pagination else {}
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    def _fake_requests_get(url, headers=None, params=None, timeout=None):
        assert headers and headers.get("Authorization") == "Bearer tok_vnda_super_secreto_9876"
        assert headers.get("X-Shop-Host") == "lalua.vnda.com.br"
        if url.endswith("/api/v2/orders/channels"):
            return _FakeResp(200, ["ecommerce", "direct"])

        page = (params or {}).get("page", 1)
        if page == 1:
            return _FakeResp(
                200,
                [
                    {
                        "id": 1,
                        "code": "PED-1001",
                        "channel": "ecommerce",
                        "confirmed_at": "2026-11-10T14:00:00-03:00",
                        "canceled_at": None,
                        "total": 228630.09,
                        "shipping_price": 20.00,
                    },
                    {
                        "id": 2,
                        "code": "PED-1002",
                        "channel": "ecommerce",
                        "confirmed_at": "2026-10-29T18:00:00-03:00",
                        "canceled_at": "2026-11-14T09:00:00-03:00",
                        "total": 1532.95,
                        "shipping_price": 0.00,
                    },
                ],
                x_pagination=json.dumps({"total_pages": 2}),
            )
        if page == 2:
            return _FakeResp(
                200,
                [
                    {
                        "id": 3,
                        "code": "DIR-2001",
                        "channel": "direct",
                        "confirmed_at": "2026-11-20T18:00:00-03:00",
                        "canceled_at": None,
                        "total": 17304.39,
                        "shipping_price": 0.00,
                    },
                    {
                        "id": 4,
                        "code": "FORA-PERIODO",
                        "channel": "ecommerce",
                        "confirmed_at": "2026-10-31T23:30:00-03:00",
                        "canceled_at": None,
                        "total": 9999.00,
                        "shipping_price": 0.00,
                    },
                ],
                x_pagination=json.dumps({"total_pages": 2}),
            )
        return _FakeResp(200, [])

    monkeypatch.setattr(vnda_auditoria.requests, "get", _fake_requests_get)

    # 2. Testa conexão API Vnda
    teste = client.post("/api/v2/vnda/config/testar", headers=headers, json={})
    assert teste.status_code == 200, teste.text
    assert teste.json()["ok"] is True

    # 3. Audita NFS-e 4703 com boleto exato via linha digitável -> deve aprovar 100%
    aud_ok = client.post(
        "/api/v2/vnda/auditar",
        headers=headers,
        data={
            "descricao_texto": TEXTO_REAL_NFSE_4703,
            "linha_digitavel_manual": "23791640039000005701975001871906116570000274282",
            "consultar_api": "true",
        },
    )
    assert aud_ok.status_code == 200, aud_ok.text
    res_ok = aud_ok.json()["auditoria"]
    assert res_ok["numero_nfse"] == "4703"
    assert res_ok["status_auditoria"] == "APROVADO"
    assert res_ok["consultou_api"] is True
    assert res_ok["valor_boleto"] == 2742.82
    assert res_ok["diferenca_nf_boleto"] == 0.0
    assert res_ok["valor_esperado_api"] == 2742.82
    assert res_ok["diferenca_nf_api"] == 0.0
    assert len(res_ok["detalhes"]["api_resumo"]["cancelados_detalhe"]) == 1

    # 4. Relatório HTML imprimível
    rel = client.get(f"/api/v2/vnda/auditorias/{res_ok['id']}/relatorio-html", headers=headers)
    assert rel.status_code == 200
    assert "PED-1002" in rel.text
    assert "APROVADO" in rel.text

    # 5. Lançamento no Contas a Pagar + idempotência
    cp1 = client.post(f"/api/v2/vnda/auditorias/{res_ok['id']}/lancar-cp", headers=headers, json={})
    assert cp1.status_code == 200, cp1.text
    assert cp1.json()["ja_existia"] is False
    tit_id = cp1.json()["titulo_id"]

    cp2 = client.post(f"/api/v2/vnda/auditorias/{res_ok['id']}/lancar-cp", headers=headers, json={})
    assert cp2.status_code == 200, cp2.text
    assert cp2.json()["ja_existia"] is True
    assert cp2.json()["titulo_id"] == tit_id

    # 6. Cenário DIVERGENTE (boleto R$ 100 maior): deve marcar DIVERGENTE e bloquear lançamento sem confirmação
    texto_4704 = TEXTO_REAL_NFSE_4703.replace("4703", "4704")
    aud_div = client.post(
        "/api/v2/vnda/auditar",
        headers=headers,
        data={
            "descricao_texto": texto_4704,
            "valor_boleto_manual": "2842,82",
            "dt_vencimento_manual": "2026-12-11",
            "consultar_api": "false",
        },
    )
    assert aud_div.status_code == 200, aud_div.text
    res_div = aud_div.json()["auditoria"]
    assert res_div["status_auditoria"] == "DIVERGENTE"
    assert res_div["diferenca_nf_boleto"] == 100.0

    cp_block = client.post(
        f"/api/v2/vnda/auditorias/{res_div['id']}/lancar-cp",
        headers=headers,
        json={"forcar_divergente": False},
    )
    assert cp_block.status_code == 409

    # 7. Listagem e exclusão
    lst = client.get("/api/v2/vnda/auditorias", headers=headers)
    assert lst.status_code == 200
    assert lst.json()["resumo"]["total"] == 2
    assert lst.json()["resumo"]["divergentes"] == 1

    rm = client.delete(f"/api/v2/vnda/auditorias/{res_div['id']}", headers=headers)
    assert rm.status_code == 200
