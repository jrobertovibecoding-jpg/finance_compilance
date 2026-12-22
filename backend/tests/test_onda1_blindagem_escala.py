from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
import pytest

from app.core import vnda_auditoria
from app.core.colaboradores_filial import LOTACAO_COLABORADORES
from app.core.security import obter_usuario_logado
from app.db.models import Tenant
from app.db.session import db_session_scope


def test_onda1_seguranca_p0_e_white_label(client, monkeypatch):
    # 1. LGPD: zero nomes pessoais reais hardcoded no código
    assert len(LOTACAO_COLABORADORES) == 0

    # 2. SSRF Vnda bloqueado para localhost, metadata e *.railway.internal
    for url_bad in (
        "http://127.0.0.1:8000",
        "https://postgres.railway.internal",
        "https://169.254.169.254/latest/meta-data",
    ):
        res_ssrf = vnda_auditoria.testar_conexao_vnda_api(url_bad, "tok_fake")
        assert res_ssrf["ok"] is False
        assert res_ssrf["status_code"] == 400

    # 3. Signup público sob regra de produção força TRIAL 14d e bloqueia is_bpo_partner=True
    monkeypatch.setenv("ENFORCE_PUBLIC_SIGNUP_TRIAL", "true")
    monkeypatch.setenv("REQUIRE_PER_TENANT_CREDENTIALS", "true")
    monkeypatch.setenv("ASAAS_API_KEY", "$aact_fake_founder")

    r_reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "Cliente Externo PME LTDA",
            "cnpj": "11222333000181",
            "admin_nome": "Dono PME",
            "admin_email": "dono.pme.onda1@externo.com.br",
            "admin_senha": "SenhaForte@2026",
            "is_bpo_partner": True,
            "iniciar_trial": False,
        },
    )
    assert r_reg.status_code == 201, r_reg.text
    reg = r_reg.json()
    assert reg["tenant"]["plano"] == "TRIAL"
    assert reg["tenant"]["status_assinatura"] == "TRIAL"
    assert reg["tenant"]["is_bpo_partner"] is False
    headers = {"Authorization": f"Bearer {reg['access_token']}"}
    tenant_id = reg["tenant"]["id"]

    # 4. Token v2 rejeitado no guard legado v1 (previne vazamento cross-tenant no banco legado)
    with pytest.raises(HTTPException) as exc_v1:
        obter_usuario_logado(HTTPAuthorizationCredentials(scheme="Bearer", credentials=reg["access_token"]))
    assert exc_v1.value.status_code == 403

    # 5. Credenciais globais Itaú/Asaas bloqueadas para tenant externo em produção
    r_itau = client.post("/api/v2/erp/ofx/sincronizar-itau-api", headers=headers)
    assert r_itau.status_code == 403, r_itau.text

    r_cob = client.post(
        "/api/v2/receber/fake-id/emitir-cobranca",
        headers=headers,
        json={"billing_type": "PIX"},
    )
    assert r_cob.status_code == 403, r_cob.text

    # 6. Fechamento mensal bloqueia criação em POST /titulos e POST /receber/lancar (HTTP 423)
    hoje = date.today()
    comp = f"{hoje.year}-{hoje.month:02d}"
    r_fechar = client.post(
        "/api/v2/periodos-contabeis/fechar",
        headers=headers,
        json={"ano": hoje.year, "mes": hoje.month, "observacao": "Fechamento teste Onda 1"},
    )
    assert r_fechar.status_code == 200, r_fechar.text

    r_cr_bloq = client.post(
        "/api/v2/receber/lancar",
        headers=headers,
        json={
            "cliente_nome": "Cliente Teste",
            "numero_documento": "FAT-BLOQ-1",
            "dt_emissao": hoje.isoformat(),
            "dt_primeiro_vencimento": hoje.isoformat(),
            "valor_bruto": 500.0,
            "forma_pgto": "BOLETO",
            "canal_origem": "DIRETO",
        },
    )
    assert r_cr_bloq.status_code == 423, r_cr_bloq.text

    # 7. Expiração real do Trial (14 dias) bloqueia criação de novos recursos com HTTP 402
    with db_session_scope() as db:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        assert t is not None
        assert t.trial_ends_at is not None
        t.trial_ends_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()

    r_emp_exp = client.post(
        "/api/v2/empresas",
        headers=headers,
        json={
            "razao_social": "Filial Expirada LTDA",
            "nome_fantasia": "Filial Expirada",
            "cnpj": "10436619000105",
        },
    )
    assert r_emp_exp.status_code == 402, r_emp_exp.text
