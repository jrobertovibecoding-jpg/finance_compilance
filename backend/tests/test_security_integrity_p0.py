import os
import re
from datetime import date, timedelta

import pytest

from app.core import config
from app.core.marketing_inbox import buscar_emails_imap
from app.core.sefaz_dfe import criptografar_texto, descriptografar_texto


def test_p0_bloqueia_account_takeover_em_register_tenant(client):
    # 1. Vítima cria seu tenant normal
    r_vitima = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Vitima Moda LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Vitima",
            "admin_email": "vitima.ato@empresa.com.br",
            "admin_senha": "SenhaVitima@2026",
        },
    )
    assert r_vitima.status_code == 201, r_vitima.text

    # 2. Atacante cria seu próprio tenant BPO
    r_atk = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Atacante BPO",
            "cnpj": "11222333000181",
            "is_bpo_partner": True,
            "admin_nome": "Atacante",
            "admin_email": "atacante@evil.com",
            "admin_senha": "SenhaAtacante@2026",
        },
    )
    assert r_atk.status_code == 201, r_atk.text
    atk_tenant_id = r_atk.json()["tenant"]["id"]
    atk_headers = {"Authorization": f"Bearer {r_atk.json()['access_token']}"}

    # 3. Atacante tenta reutilizar o e-mail da vítima com parent_bpo_tenant_id -> DEVE ser 409
    r_ato = client.post(
        "/api/v2/auth/register-tenant",
        headers=atk_headers,
        json={
            "nome_empresa": "Tenant Isca",
            "cnpj": "33000167000101",
            "is_bpo_partner": False,
            "parent_bpo_tenant_id": atk_tenant_id,
            "admin_nome": "Vitima",
            "admin_email": "vitima.ato@empresa.com.br",
            "admin_senha": "QualquerSenha@2026",
        },
    )
    assert r_ato.status_code == 409, r_ato.text

    # 4. Chamador não autenticado tenta vincular novo tenant a um BPO -> DEVE ser 403
    r_unauth_bpo = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Cliente Sem Auth",
            "cnpj": "33000167000101",
            "is_bpo_partner": False,
            "parent_bpo_tenant_id": atk_tenant_id,
            "admin_nome": "Novo Admin",
            "admin_email": "novo.sem.auth@empresa.com.br",
            "admin_senha": "SenhaNova@2026",
        },
    )
    assert r_unauth_bpo.status_code == 403, r_unauth_bpo.text


def test_p0_nao_vaza_credencial_imap_global_para_novo_tenant(client, monkeypatch):
    monkeypatch.setenv("MARKETING_IMAP_USER", "segredo@boah.com.br")
    monkeypatch.setenv("MARKETING_IMAP_SENHA", "super-secreta-123")
    monkeypatch.setenv("MARKETING_IMAP_HOST", "mail.boah.com.br")

    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Cliente Novo Isolado",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Admin Novo",
            "admin_email": "admin.imap.iso@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    r_cfg = client.get("/api/v2/marketing/config", headers=headers)
    assert r_cfg.status_code == 200, r_cfg.text
    raw_cfg = r_cfg.json()
    cfg = raw_cfg.get("config", raw_cfg)
    assert cfg["imap_user"] == ""
    assert cfg["tem_senha"] is False
    assert cfg["imap_host"] != "mail.boah.com.br"


def test_p0_bloqueia_ssrf_em_imap():
    for host_malicioso in ("127.0.0.1", "localhost", "169.254.169.254", "db.railway.internal"):
        with pytest.raises(ValueError, match="SSRF"):
            buscar_emails_imap(host_malicioso, 993, "user@test.com", "pass")

    with pytest.raises(ValueError, match="Porta IMAP"):
        buscar_emails_imap("outlook.office365.com", 5432, "user@test.com", "pass")


def test_p0_cors_nao_aceita_wildcard_vercel():
    pattern = re.compile(config.CORS_ORIGIN_REGEX)
    assert pattern.match("https://evil-attacker.vercel.app") is None
    assert pattern.match("https://app.jrfincloud.com.br") is not None
    assert pattern.match("https://jrfincloud.com.br") is not None


def test_p0_rotacao_chave_fernet_preserva_leitura_legada(monkeypatch):
    monkeypatch.delenv("APP_ENCRYPTION_KEYS", raising=False)
    monkeypatch.setenv("SEFAZ_CERT_SECRET", "chave-antiga-2025")
    token_legado = criptografar_texto("senha-certificado-a1")

    # Rotaciona adicionando nova chave primária sem perder leitura da antiga
    monkeypatch.setenv("APP_ENCRYPTION_KEYS", "chave-nova-2026,chave-antiga-2025")
    assert descriptografar_texto(token_legado) == "senha-certificado-a1"

    token_novo = criptografar_texto("novo-segredo-2026")
    assert descriptografar_texto(token_novo) == "novo-segredo-2026"


def test_p0_bloqueia_hard_delete_de_titulo_pago_e_valida_dashboard_sql(client):
    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Integridade Fin LTDA",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "CFO Teste",
            "admin_email": "cfo.integridade@empresa.com.br",
            "admin_senha": "SenhaSegura@2026",
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    headers = {"Authorization": f"Bearer {r_reg.json()['access_token']}"}

    hoje = date.today()
    r_doc = client.post(
        "/api/v2/erp/gravar-documento",
        headers=headers,
        json={
            "tipo_doc": "NF-e",
            "favorecido": "Fornecedor Teste P0",
            "cnpj": "11222333000181",
            "numero_doc": "NF-P0-001",
            "valor_bruto": 500.00,
            "data_emissao": hoje.isoformat(),
            "vencimento": hoje.isoformat(),
            "forma_pgto": "BOLETO",
        },
    )
    assert r_doc.status_code in (200, 201), r_doc.text

    titulos = client.get("/api/v2/erp/titulos", headers=headers).json()["titulos"]
    assert len(titulos) == 1
    tid = titulos[0]["id"]

    # Valida dashboard SQL antes da baixa
    r_dash = client.get(f"/api/v2/dashboard?ref_date={hoje.isoformat()}", headers=headers)
    assert r_dash.status_code == 200, r_dash.text
    kpis = r_dash.json()["kpis"]
    assert kpis["total_pagar_aberto"] == "500.00"
    assert kpis["total_vence_hoje"] == "500.00"
    assert kpis["qtd_pagar_aberto"] == 1

    # Dá baixa no título
    r_baixa = client.post(f"/api/v2/erp/titulos/{tid}/baixa", headers=headers, json={"forcar_baixa": True})
    assert r_baixa.status_code == 200, r_baixa.text

    # Tentar excluir título já pago -> DEVE bloquear com 409
    r_del = client.delete(f"/api/v2/erp/titulos/{tid}", headers=headers)
    assert r_del.status_code == 409, r_del.text

    r_del_lote = client.post("/api/v2/erp/titulos/excluir-lote", headers=headers, json={"ids": [tid]})
    assert r_del_lote.status_code == 409, r_del_lote.text

    # Dashboard SQL após baixa deve zerar aberto
    r_dash2 = client.get(f"/api/v2/dashboard?ref_date={(hoje + timedelta(days=0)).isoformat()}", headers=headers)
    assert r_dash2.status_code == 200
    assert r_dash2.json()["kpis"]["total_pagar_aberto"] == "0.00"
    assert r_dash2.json()["kpis"]["qtd_pagar_aberto"] == 0
