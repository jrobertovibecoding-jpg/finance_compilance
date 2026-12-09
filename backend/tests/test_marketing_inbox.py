from email.message import EmailMessage

from app.core.marketing_inbox import (
    detectar_decisao_coordenador,
    normalizar_thread_key,
    parse_eml_bytes,
)


def _montar_eml(
    remetente: str,
    destinatario: str,
    assunto: str,
    corpo: str,
    anexo_nome: str = "",
    anexo_bytes: bytes = b"",
) -> bytes:
    msg = EmailMessage()
    msg["From"] = remetente
    msg["To"] = destinatario
    msg["Subject"] = assunto
    msg.set_content(corpo)
    if anexo_nome and anexo_bytes:
        msg.add_attachment(anexo_bytes, maintype="application", subtype="pdf", filename=anexo_nome)
    return msg.as_bytes()


def test_normalizar_thread_key_e_deteccao_aprovacao_coordenador():
    k1 = normalizar_thread_key("Solicitação Reembolso Ensaio Presenteáveis")
    k2 = normalizar_thread_key("Re: RES: Solicitação Reembolso Ensaio Presenteáveis")
    assert k1 == k2

    eml_reply = _montar_eml(
        remetente="Marcelo Ladeiro <marceloladeiro@gmail.com>",
        destinatario="Sarah Fernandes <srhfnd@gmail.com>",
        assunto="Re: Solicitação Reembolso Ensaio Presenteáveis",
        corpo="Boa tarde, podemos seguir!\n\nEm seg, 30 nov 2026 Sarah escreveu:\n> Segue solicitação",
    )
    parsed = parse_eml_bytes(eml_reply)
    assert parsed["thread_key"] == k1
    assert "podemos seguir" in parsed["corpo_novo"].lower()
    dec = detectar_decisao_coordenador(
        parsed["corpo_novo"],
        parsed["remetente_email"],
        "marceloladeiro@gmail.com",
        "podemos seguir,aprovado,autorizado",
        "reprovado,cancelar",
    )
    assert dec == "APROVADO_COORDENADOR"


def test_fluxo_completo_marketing_config_eml_aprovacao_e_lancamento(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH Marketing Test",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Admin",
            "admin_email": "roberto.mkt@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Configura Outlook e Coordenador
    cfg_resp = client.put(
        "/api/v2/marketing/config",
        headers=headers,
        json={
            "imap_host": "outlook.office365.com",
            "imap_port": 993,
            "imap_user": "contasapagar@boah.com.br",
            "imap_password": "app-password-teste",
            "imap_pasta": "INBOX",
            "coordenador_emails": "marceloladeiro@gmail.com",
            "remetentes_marketing": "srhfnd@gmail.com",
            "orcamento_mensal": 15000.00,
        },
    )
    assert cfg_resp.status_code == 200, cfg_resp.text
    assert cfg_resp.json()["config"]["tem_senha"] is True

    # 2. Importa e-mail da Sarah com anexo e valor no corpo
    eml_sarah = _montar_eml(
        remetente="Sarah Fernandes <srhfnd@gmail.com>",
        destinatario="contasapagar@boah.com.br",
        assunto="Solicitação Reembolso Ensaio Presenteáveis",
        corpo="Boa tarde! Segue solicitação de reembolso no valor de R$ 450,00.",
        anexo_nome="Recibo_Ensaio.pdf",
        anexo_bytes=b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF",
    )
    imp1 = client.post(
        "/api/v2/marketing/importar-eml",
        headers=headers,
        files=[("files", ("sarah.eml", eml_sarah, "message/rfc822"))],
    )
    assert imp1.status_code == 200, imp1.text
    assert imp1.json()["novos"] == 1

    # 3. Importa resposta do Marcelo aprovando na mesma thread
    eml_marcelo = _montar_eml(
        remetente="Marcelo Ladeiro <marceloladeiro@gmail.com>",
        destinatario="Sarah Fernandes <srhfnd@gmail.com>",
        assunto="Re: Solicitação Reembolso Ensaio Presenteáveis",
        corpo="Boa tarde, podemos seguir!",
    )
    imp2 = client.post(
        "/api/v2/marketing/importar-eml",
        headers=headers,
        files=[("files", ("marcelo.eml", eml_marcelo, "message/rfc822"))],
    )
    assert imp2.status_code == 200, imp2.text
    assert imp2.json()["aprovacoes_detectadas"] == 1

    reanalisar = client.post("/api/v2/marketing/reanalisar", headers=headers)
    assert reanalisar.status_code == 200, reanalisar.text
    assert reanalisar.json()["analisadas"] == 1

    # 4. Lista solicitações e valida status + anexo + valor extraído + lançamento
    lst = client.get("/api/v2/marketing/solicitacoes", headers=headers)
    assert lst.status_code == 200, lst.text
    body = lst.json()
    assert len(body["itens"]) == 1
    sol = body["itens"][0]
    assert sol["status"] == "APROVADO_COORDENADOR"
    assert sol["aprovador_email"] == "marceloladeiro@gmail.com"
    assert sol["valor_sugerido"] == 450.0
    assert len(sol["anexos"]) == 1

    dl = client.get(f"/api/v2/marketing/anexos/{sol['anexos'][0]['id']}/download", headers=headers)
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-1.4")

    lancar = client.post(
        f"/api/v2/marketing/solicitacoes/{sol['id']}/lancar",
        headers=headers,
        json={
            "fornecedor": "SARAH FERNANDES",
            "valor": 450.00,
            "dt_vencimento": "2026-12-10",
            "forma_pgto": "PIX",
            "pix_chave": "srhfnd@gmail.com",
        },
    )
    assert lancar.status_code == 200, lancar.text
    assert lancar.json()["ok"] is True
    assert lancar.json()["titulo_id"]

    lst2 = client.get("/api/v2/marketing/solicitacoes", headers=headers)
    assert lst2.json()["itens"][0]["status"] == "LANCADO"
    assert lst2.json()["resumo"]["lancado_total"] == 450.0
    assert lst2.json()["resumo"]["saldo_disponivel"] == 14550.0


def test_extrair_dados_texto_danfe_nfse_e_rejeita_chave_44_digitos():
    from decimal import Decimal
    from app.core.marketing_inbox import extrair_dados_texto_marketing

    danfe = (
        "DANFE\n"
        "RAZÃO SOCIAL\nCNPJ/CPF DATA DA EMISSÃO\n"
        "CHAVE DE ACESSO\n2926 1257 0191 4700 0140 6500 1000 0265 2919 0578 3110\n"
        "VALOR TOTAL DA NOTA\n1.450,00\n"
    )
    res_danfe = extrair_dados_texto_marketing(danfe)
    assert res_danfe["valor"] == Decimal("1450.00")
    assert "codigo_barras" not in res_danfe
    assert "fornecedor" not in res_danfe

    nfse = (
        "Portal Nacional NFS-e\n"
        "Prestador de Serviços: MARCELO LADEIRO LTDA\n"
        "Valor Líquido da NFS-e\nR$ 4.500,00\n"
        "Vencimento: 10/12/2026\n"
    )
    res_nfse = extrair_dados_texto_marketing(nfse)
    assert res_nfse["valor"] == Decimal("4500.00")
    assert res_nfse["dt_vencimento"] == "2026-12-10"
    assert res_nfse["fornecedor"] == "MARCELO LADEIRO LTDA"

    boleto = "Linha digitável: 23793.38128 60000.000003 00000.000402 1 84340000012345"
    res_bol = extrair_dados_texto_marketing(boleto)
    assert res_bol["codigo_barras"] == "23793381286000000000300000000402184340000012345"
