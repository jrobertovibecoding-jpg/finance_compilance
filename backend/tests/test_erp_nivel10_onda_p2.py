from datetime import date

from app.core.cnab240_retorno_parser import parse_retorno_cnab240
from app.core.sefaz_dfe import extrair_resumo_xml_dfe


def _montar_linha_segmento_a(seu_numero: str, favorecido: str, valor_centavos: int, data_ddmmaaaa: str, ocorrencia: str) -> str:
    # 240 colunas FEBRABAN Segmento A
    buf = [" "] * 240
    buf[0:3] = list("341")
    buf[7:8] = list("3")
    buf[13:14] = list("A")
    buf[43:73] = list(favorecido.ljust(30)[:30])
    buf[73:93] = list(seu_numero.ljust(20)[:20])
    buf[93:101] = list(data_ddmmaaaa.ljust(8)[:8])
    buf[119:134] = list(str(valor_centavos).zfill(15))
    buf[154:162] = list(data_ddmmaaaa.ljust(8)[:8])
    buf[162:177] = list(str(valor_centavos).zfill(15))
    buf[230:240] = list(ocorrencia.ljust(10)[:10])
    return "".join(buf)


def test_p2_sefaz_detecta_evento_cancelamento_nfe():
    chave = "29261210436619000105550010000123451000123456"
    xml_cancel = f"""<?xml version="1.0" encoding="UTF-8"?>
    <procEventoNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="1.00">
      <evento versao="1.00">
        <infEvento>
          <chNFe>{chave}</chNFe>
          <tpEvento>110111</tpEvento>
          <detEvento>
            <xJust>Cancelamento por erro de emissao</xJust>
          </detEvento>
        </infEvento>
      </evento>
    </procEventoNFe>"""
    res = extrair_resumo_xml_dfe(xml_cancel, "NFE", "procEventoNFe_v1.00.xsd", "000000000000123")
    assert res is not None
    assert res["_evento_cancelamento"] is True
    assert res["chave_acesso"] == chave
    assert res["tp_evento"] == "110111"


def test_p2_trava_periodo_contabil_e_retorno_cnab240(client):
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "ERP Nivel 10 LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "CFO P2",
            "admin_email": "cfo.p2@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    hoje = date.today()
    # 1. Lança 2 títulos
    for num, val, fav in [("NF-RET-01", 350.00, "FORNECEDOR LIQUIDADO"), ("NF-RET-02", 420.00, "FORNECEDOR REJEITADO")]:
        r_doc = client.post(
            "/api/v2/erp/gravar-documento",
            headers=headers,
            json={
                "tipo_doc": "NF-e",
                "favorecido": fav,
                "cnpj": "11222333000181",
                "numero_doc": num,
                "valor_bruto": val,
                "data_emissao": hoje.isoformat(),
                "vencimento": hoje.isoformat(),
                "forma_pgto": "PIX",
            },
        )
        assert r_doc.status_code in (200, 201), r_doc.text

    titulos = client.get("/api/v2/erp/titulos", headers=headers).json()["titulos"]
    assert len(titulos) == 2
    t1 = next(t for t in titulos if t["numero_doc"] == "NF-RET-01")
    t2 = next(t for t in titulos if t["numero_doc"] == "NF-RET-02")

    # 2. Fecha período contábil do mês atual -> baixa e exclusão DEVEM retornar 423 Locked
    r_fechar = client.post(
        "/api/v2/periodos-contabeis/fechar",
        headers=headers,
        json={"ano": hoje.year, "mes": hoje.month},
    )
    assert r_fechar.status_code == 200, r_fechar.text

    r_baixa_lock = client.post(f"/api/v2/erp/titulos/{t1['id']}/baixa", headers=headers, json={"forcar_baixa": True})
    assert r_baixa_lock.status_code == 423, r_baixa_lock.text

    r_del_lock = client.delete(f"/api/v2/erp/titulos/{t1['id']}", headers=headers)
    assert r_del_lock.status_code == 423, r_del_lock.text

    # 3. Reabre período contábil (OWNER)
    r_reabrir = client.post(
        "/api/v2/periodos-contabeis/reabrir",
        headers=headers,
        json={"ano": hoje.year, "mes": hoje.month, "observacao": "Ajuste teste"},
    )
    assert r_reabrir.status_code == 200, r_reabrir.text

    # 4. Importa Retorno CNAB 240: t1 liquidado ('00'), t2 rejeitado ('01')
    dt_ddmmaaaa = hoje.strftime("%d%m%Y")
    header_arq = "34100000".ljust(240)
    seg_a_ok = _montar_linha_segmento_a(t1["loteId"], "FORNECEDOR LIQUIDADO", 35000, dt_ddmmaaaa, "00")
    seg_a_rej = _montar_linha_segmento_a(t2["loteId"], "FORNECEDOR REJEITADO", 42000, dt_ddmmaaaa, "01")
    ret_bytes = f"{header_arq}\r\n{seg_a_ok}\r\n{seg_a_rej}\r\n".encode("latin-1")

    parsed = parse_retorno_cnab240(ret_bytes)
    assert parsed["qtd_liquidados"] == 1
    assert parsed["qtd_rejeitados"] == 1

    r_ret = client.post(
        "/api/v2/erp/remessa/importar-retorno-cnab?aplicar_baixas=true",
        headers=headers,
        files={"arquivo": ("retorno_itau.ret", ret_bytes, "text/plain")},
    )
    assert r_ret.status_code == 200, r_ret.text
    res = r_ret.json()
    assert res["resumo"]["qtd_baixados"] == 1
    assert res["resumo"]["qtd_rejeitados"] == 1
    assert res["resumo"]["total_baixado"] == 350.00

    # Confirma no Contas a Pagar que t1 ficou PAGO/conciliado e t2 continuou aberto com alerta de rejeição
    titulos_pos = client.get("/api/v2/erp/titulos", headers=headers).json()["titulos"]
    t1_pos = next(t for t in titulos_pos if t["id"] == t1["id"])
    t2_pos = next(t for t in titulos_pos if t["id"] == t2["id"])
    assert t1_pos["conciliada"] is True
    assert t2_pos["conciliada"] is False
    assert "RETORNO CNAB REJEITADO" in (t2_pos.get("historico") or "")
