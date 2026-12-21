from __future__ import annotations

import io
from app.api.v2 import gnre as gnre_router
from app.core import gnre_engine
from app.core.jobs_engine import criar_job, disparar_job_background
from app.db.session import get_sessionmaker


def _register_tenant(client, email: str, nome_tenant: str, cnpj: str = "10436619000105") -> tuple[dict[str, str], str]:
    r = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": nome_tenant,
            "cnpj": cnpj,
            "is_bpo_partner": False,
            "admin_nome": "Gestor Teste",
            "admin_email": email,
            "admin_senha": "SenhaForte@2026",
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    tenant_id = data.get("tenant_id") or (data.get("tenant") or {}).get("id")
    return {"Authorization": f"Bearer {data['access_token']}"}, tenant_id


def _xml_nfe_rj(chave: str, nnf: str) -> bytes:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
  <NFe>
    <infNFe Id="NFe{chave}" versao="4.00">
      <ide>
        <nNF>{nnf}</nNF>
        <serie>1</serie>
        <dhEmi>2026-12-21T09:00:00-03:00</dhEmi>
      </ide>
      <emit>
        <CNPJ>10436619000105</CNPJ>
        <xNome>LALUA COMERCIO DE MODAS LTDA</xNome>
        <enderEmit>
          <xLgr>AV TANCREDO NEVES</xLgr>
          <nro>100</nro>
          <cMun>2927408</cMun>
          <UF>BA</UF>
          <CEP>41820020</CEP>
        </enderEmit>
      </emit>
      <dest>
        <CPF>12345678909</CPF>
        <xNome>CLIENTE RJ ASYNC</xNome>
        <enderDest>
          <xMun>RIO DE JANEIRO</xMun>
          <cMun>3304557</cMun>
          <UF>RJ</UF>
        </enderDest>
      </dest>
      <total>
        <ICMSTot>
          <vICMSUFDest>75.40</vICMSUFDest>
          <vFCPUFDest>10.00</vFCPUFDest>
        </ICMSTot>
      </total>
    </infNFe>
  </NFe>
</nfeProc>""".encode("utf-8")


def test_gnre_emitir_async_e_consulta_job_isolamento_tenant(client, monkeypatch):
    headers_a, _ = _register_tenant(client, "tenant_a_jobs@jr.com", "Tenant A Jobs", "10436619000105")
    headers_b, _ = _register_tenant(client, "tenant_b_jobs@jr.com", "Tenant B Jobs", "26607445000128")

    chave = "29261210436619000105550010000099011000009901"
    r_imp = client.post(
        "/api/v2/gnre/importar-nfe",
        headers=headers_a,
        files={"arquivos": ("nfe_9901.xml", io.BytesIO(_xml_nfe_rj(chave, "9901")), "application/xml")},
        data={"dt_vencimento": "2026-12-22"},
    )
    assert r_imp.status_code == 200, r_imp.text
    guia_id = r_imp.json()["importadas"][0]["id"]

    monkeypatch.setattr(gnre_router, "_obter_certificado_a1", lambda db, tid: (b"fake-pfx", "1234", "cert"))
    monkeypatch.setattr(gnre_engine, "enviar_lote_gnre", lambda *a, **kw: "RECIBO-ASYNC-9901")
    monkeypatch.setattr(gnre_engine, "consultar_lote_gnre", lambda *a, **kw: "<retorno/>")
    monkeypatch.setattr(
        gnre_engine,
        "extrair_resultado_lote_gnre",
        lambda xml: {
            "em_processamento": False,
            "guias": [
                {
                    "chave_nfe": chave,
                    "documento_origem": "9901",
                    "codigo_barras": "85810000000854000000000000000000000000009901",
                    "linha_digitavel": "85810000000-8 54000000000-0 00000000000-0 00000000990-1",
                    "numero_controle": "CTRL-9901",
                    "valor": 85.40,
                    "dt_vencimento": "2026-12-22",
                }
            ],
            "rejeicoes": [],
            "pdf_guias_b64": "",
        },
    )

    r_async = client.post(
        "/api/v2/gnre/emitir-async",
        headers=headers_a,
        json={
            "guia_ids": [guia_id],
            "ambiente": "PRODUCAO",
            "dt_vencimento": "2026-12-22",
            "dt_pagamento": "2026-12-22",
            "lancar_automatico": True,
        },
    )
    assert r_async.status_code == 202, r_async.text
    job_id = r_async.json()["job_id"]
    assert job_id

    # Tenant A consulta o status do job e recebe resultado completo
    r_job = client.get(f"/api/v2/jobs/{job_id}", headers=headers_a)
    assert r_job.status_code == 200, r_job.text
    job_data = r_job.json()
    assert job_data["status"] == "DONE"
    assert job_data["progresso_pct"] == 100
    assert job_data["tipo_job"] == "GNRE_EMITIR_LOTE"
    assert len(job_data["resultado"]["emitidas"]) == 1
    assert job_data["resultado"]["emitidas"][0]["status"] == "LANCADO"

    # Listagem de jobs do Tenant A inclui o job
    r_list = client.get("/api/v2/jobs", headers=headers_a)
    assert r_list.status_code == 200, r_list.text
    assert any(item["id"] == job_id for item in r_list.json()["jobs"])

    # Isolamento multi-tenant: Tenant B não pode ver o job do Tenant A
    r_job_b = client.get(f"/api/v2/jobs/{job_id}", headers=headers_b)
    assert r_job_b.status_code == 404


def test_background_job_falha_registra_status_failed(client):
    headers_a, tenant_id = _register_tenant(client, "tenant_fail_jobs@jr.com", "Tenant Fail Jobs")

    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        job = criar_job(db, tenant_id, "TESTE_FALHA")
        job_id = job.id
    finally:
        db.close()

    def _boom(bg_db, tid, jid):
        raise RuntimeError("Erro simulado SEFAZ fora do ar")

    disparar_job_background(tenant_id, job_id, _boom)

    r_job = client.get(f"/api/v2/jobs/{job_id}", headers=headers_a)
    assert r_job.status_code == 200, r_job.text
    data = r_job.json()
    assert data["status"] == "FAILED"
    assert "Erro simulado SEFAZ fora do ar" in data["erro_msg"]
