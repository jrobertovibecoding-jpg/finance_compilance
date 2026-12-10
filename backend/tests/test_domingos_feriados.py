from __future__ import annotations

import io
import uuid
import zipfile

from app.api.v2.erp_compat import _carregar_candidatos_remessa
from app.core import domingos_feriados_parser, folha_dp_parser
from app.db.models import Fornecedor, Titulo, TituloItem, TituloRateio
from app.db.session import get_sessionmaker, set_rls_context


PDF_PAGINAS_REAIS = [
    """Equipe: EQUIPE SDB
BOAH Registros de ponto De 06/12/2026 até 06/12/2026
Por EDCARLA DOS SANTOS ASSSUNÇÃO em 10/12/2026 às 12:06
Nome Data Hora
BRUNA SIERPINSKA REIS LOPES Dom, 06/12/2026 12:59
BRUNA SIERPINSKA REIS LOPES Dom, 06/12/2026 15:00
BRUNA SIERPINSKA REIS LOPES Dom, 06/12/2026 21:00
Ellen Kayanne Vitor da Silva Gomes Dom, 06/12/2026 13:00
Ellen Kayanne Vitor da Silva Gomes Dom, 06/12/2026 19:35
Ellen Kayanne Vitor da Silva Gomes Dom, 06/12/2026 20:35
Ellen Kayanne Vitor da Silva Gomes Dom, 06/12/2026 21:00
MAINARA LIMA DE OLIVEIRA Dom, 06/12/2026 12:59
MAINARA LIMA DE OLIVEIRA Dom, 06/12/2026 20:02
MAINARA LIMA DE OLIVEIRA Dom, 06/12/2026 20:58
MAINARA LIMA DE OLIVEIRA Dom, 06/12/2026 21:02
MONALISA CARVALHO DE SOUSA ROSA Dom, 06/12/2026 12:36
MONALISA CARVALHO DE SOUSA ROSA Dom, 06/12/2026 19:35
MONALISA CARVALHO DE SOUSA ROSA Dom, 06/12/2026 21:00
Resumo Totais
Total 14
""",
    """Equipe: EQUIPE HORTO
Registros de ponto
De 06/12/2026 até 06/12/2026
Por EDCARLA DOS SANTOS ASSSUNÇÃO em 10/12/2026 às 12:06
Nome Data Hora
CARLA PATRICIA FRANCA ALMEIDA Dom, 06/12/2026 08:46
CARLA PATRICIA FRANCA ALMEIDA Dom, 06/12/2026 12:46
CARLA PATRICIA FRANCA ALMEIDA Dom, 06/12/2026 13:46
CARLA PATRICIA FRANCA ALMEIDA Dom, 06/12/2026 16:10
Resumo Totais
Total 4
""",
    """Equipe: EQUIPE BARRA
Registros de ponto
De 06/12/2026 até 06/12/2026
Por EDCARLA DOS SANTOS ASSSUNÇÃO em 10/12/2026 às 12:06
Nome Data Hora
CINDIA SANTOS SILVA Dom, 06/12/2026 11:58
CINDIA SANTOS SILVA Dom, 06/12/2026 16:55
CINDIA SANTOS SILVA Dom, 06/12/2026 17:57
Jamile da Costa Martins Dom, 06/12/2026 11:51
Jamile da Costa Martins Dom, 06/12/2026 15:11
Jamile da Costa Martins Dom, 06/12/2026 16:07
Jamile da Costa Martins Dom, 06/12/2026 19:57
RAYANNE GABRYELLE MARTINS DA SILVA Dom, 06/12/2026 11:46
RAYANNE GABRYELLE MARTINS DA SILVA Dom, 06/12/2026 17:51
RAYANNE GABRYELLE MARTINS DA SILVA Dom, 06/12/2026 18:51
RAYANNE GABRYELLE MARTINS DA SILVA Dom, 06/12/2026 19:57
Total 11
""",
    """Equipe: EQUIPE VILAS
Registros de ponto
De 06/12/2026 até 06/12/2026
Por EDCARLA DOS SANTOS ASSSUNÇÃO em 10/12/2026 às 12:06
JOANA BRITO DA SILVA
Dom, 06/12/2026
09:58
JOANA BRITO DA SILVA
Dom, 06/12/2026
13:38
JOANA BRITO DA SILVA
Dom, 06/12/2026
14:37
JOANA BRITO DA SILVA
Dom, 06/12/2026
18:04
Total 4
""",
    """Equipe: EQUIPE PASEO
Registros de ponto
De 06/12/2026 até 06/12/2026
Por EDCARLA DOS SANTOS ASSSUNÇÃO em 10/12/2026 às 12:06
RUTILENE REIS DA CRUZ Dom, 06/12/2026 13:01
RUTILENE REIS DA CRUZ Dom, 06/12/2026 15:23
RUTILENE REIS DA CRUZ Dom, 06/12/2026 20:02
SANDRA REGINA BARROSO DE SOUSA Dom, 06/12/2026 12:40
SANDRA REGINA BARROSO DE SOUSA Dom, 06/12/2026 16:00
SANDRA REGINA BARROSO DE SOUSA Dom, 06/12/2026 20:00
Total 6
""",
]

EMAIL_REAL = """Bom dia!

Domingo Trabalhado 06/12/2026, conforme levantamento do ponto de registro:

EQUIPE SDB
BRUNA SIERPINSKA REIS LOPES
Ellen Kayanne Vitor da Silva Gomes
MAINARA LIMA DE OLIVEIRA
MONALISA CARVALHO DE SOUSA ROSA

EQUIPE HORTO
CARLA PATRICIA FRANCA ALMEIDA

EQUIPE BARRA
CINDIA SANTOS SILVA
Jamile da Costa Martins
RAYANNE GABRYELLE MARTINS DA SILVA

EQUIPE VILAS
JOANA BRITO DA SILVA

EQUIPE PASEO
RUTILENE REIS DA CRUZ
SANDRA REGINA BARROSO DE SOUSA
"""


class _FakePage:
    def __init__(self, text: str):
        self._text = text

    def extract_text(self) -> str:
        return self._text


class _FakePdfReader:
    def __init__(self, _stream):
        self.pages = [_FakePage(t) for t in PDF_PAGINAS_REAIS]


def test_parse_pdf_registros_ponto_e_regras_domingo_vs_feriado(monkeypatch):
    monkeypatch.setattr(domingos_feriados_parser, "PdfReader", _FakePdfReader)
    parsed = domingos_feriados_parser.parse_pdf_registros_ponto(b"%PDF-1.4 fake")

    assert parsed["data_trabalho"] == "2026-12-06"
    assert parsed["data_trabalho_br"] == "06/12/2026"
    assert parsed["tipo_dia"] == "DOMINGO"
    assert "EDCARLA" in parsed["emitido_por"]
    assert len(parsed["colaboradores"]) == 11
    assert parsed["equipes"] == [
        "EQUIPE SDB",
        "EQUIPE HORTO",
        "EQUIPE BARRA",
        "EQUIPE VILAS",
        "EQUIPE PASEO",
    ]

    por_nome = {c["nome"]: c for c in parsed["colaboradores"]}
    # Formato quebrado por linhas (Joana em Vilas)
    joana = por_nome["JOANA BRITO DA SILVA"]
    assert joana["filial"] == "Boah - Vilas"
    assert joana["eh_vilas"] is True
    assert joana["batidas"] == ["09:58", "13:38", "14:37", "18:04"]
    assert joana["alerta_ponto"] == ""

    # Batida ímpar detectada (Bruna, Monalisa, Cindia, Rutilene, Sandra = 3 batidas)
    bruna = por_nome["BRUNA SIERPINSKA REIS LOPES"]
    assert bruna["filial"] == "Boah - SDB"
    assert bruna["batidas"] == ["12:59", "15:00", "21:00"]
    assert "Batida ímpar" in bruna["alerta_ponto"]

    # Regras Domingo: Vilas = 70.00; demais 10 = 33.75 => 407.50
    tot_dom = 0.0
    for c in parsed["colaboradores"]:
        r = domingos_feriados_parser.calcular_regra_domingo_feriado(c["filial"], "DOMINGO")
        if c["eh_vilas"]:
            assert r["valor"] == 70.00
        else:
            assert r["valor"] == 33.75
        tot_dom = round(tot_dom + r["valor"], 2)
    assert tot_dom == 407.50

    # Regras Feriado: somente Vilas = 70.00; demais = Pago na Folha (0.00, incluir=False)
    tot_fer = 0.0
    for c in parsed["colaboradores"]:
        r = domingos_feriados_parser.calcular_regra_domingo_feriado(c["filial"], "FERIADO")
        if c["eh_vilas"]:
            assert r["valor"] == 70.00
            assert r["incluir"] is True
            assert r["pago_na_folha"] is False
        else:
            assert r["valor"] == 0.00
            assert r["incluir"] is False
            assert r["pago_na_folha"] is True
        tot_fer = round(tot_fer + r["valor"], 2)
    assert tot_fer == 70.00


def test_parse_texto_email_domingos_feriados():
    res = domingos_feriados_parser.parse_texto_email_domingos_feriados(EMAIL_REAL)
    assert res["data_trabalho"] == "2026-12-06"
    assert res["data_trabalho_br"] == "06/12/2026"
    assert res["tipo_dia"] == "DOMINGO"
    assert len(res["colaboradores"]) == 11
    filiais = {c["nome"]: c["filial"] for c in res["colaboradores"]}
    assert filiais["JOANA BRITO DA SILVA"] == "Boah - Vilas"
    assert filiais["CARLA PATRICIA FRANCA ALMEIDA"] == "Boah - Horto"
    assert filiais["CINDIA SANTOS SILVA"] == "Boah - Barra"
    assert filiais["RUTILENE REIS DA CRUZ"] == "Boah - Paseo"
    assert filiais["BRUNA SIERPINSKA REIS LOPES"] == "Boah - SDB"


def test_endpoints_parse_e_gravar_domingos_feriados_individual_e_duplicidade(client):
    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH DOMINGOS TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto DP",
            "admin_email": "roberto.dom@boah.com.br",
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
        db.add(
            Fornecedor(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                razao_social="JOANA BRITO DA SILVA",
                cnpj_cpf="11122233344",
                tipo="COLABORADOR",
                categoria_padrao="Boah - Vilas",
                pix_chave="11122233344",
                ativo=True,
            )
        )
        db.add(
            Fornecedor(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                razao_social="CARLA PATRICIA FRANCA ALMEIDA",
                cnpj_cpf="55566677788",
                tipo="COLABORADOR",
                categoria_padrao="Boah - Horto",
                dados_banco="Itaú Ag 0334 Cc 12345-6",
                ativo=True,
            )
        )
        db.add(
            Fornecedor(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                razao_social="BRUNA SIERPINSKA REIS LOPES",
                cnpj_cpf="99988877766",
                tipo="COLABORADOR",
                categoria_padrao="Boah - SDB",
                ativo=True,
            )
        )
        db.commit()
    finally:
        db.close()

    # 1. Parse Domingo via texto do e-mail
    r_dom = client.post(
        "/api/v2/erp/pessoal/parse-domingos-feriados",
        headers=headers,
        data={"texto_email": EMAIL_REAL},
    )
    assert r_dom.status_code == 200, r_dom.text
    d_dom = r_dom.json()
    assert d_dom["tipo_dia"] == "DOMINGO"
    assert d_dom["data_trabalho_br"] == "06/12/2026"
    assert d_dom["qtd_total"] == 11
    assert d_dom["qtd_pagar"] == 11
    assert d_dom["total_geral"] == 407.50

    mapa_dom = {c["nome"]: c for c in d_dom["colaboradores"]}
    assert mapa_dom["JOANA BRITO DA SILVA"]["valor"] == 70.00
    assert mapa_dom["JOANA BRITO DA SILVA"]["forma_pgto"] == "PIX"
    assert mapa_dom["JOANA BRITO DA SILVA"]["pix_chave"] == "11122233344"
    assert mapa_dom["CARLA PATRICIA FRANCA ALMEIDA"]["valor"] == 33.75
    assert mapa_dom["CARLA PATRICIA FRANCA ALMEIDA"]["forma_pgto"] == "FOLHA ITAÚ (C/C)"
    assert "12345-6" in mapa_dom["CARLA PATRICIA FRANCA ALMEIDA"]["dados_banco"]
    assert mapa_dom["BRUNA SIERPINSKA REIS LOPES"]["dados_pgto_ok"] is False

    # 2. Simular Feriado no mesmo e-mail: apenas Vilas a pagar (70.00) e demais 10 Pago na Folha
    r_fer = client.post(
        "/api/v2/erp/pessoal/parse-domingos-feriados",
        headers=headers,
        data={"texto_email": EMAIL_REAL, "tipo_dia": "FERIADO"},
    )
    assert r_fer.status_code == 200, r_fer.text
    d_fer = r_fer.json()
    assert d_fer["tipo_dia"] == "FERIADO"
    assert d_fer["qtd_pagar"] == 1
    assert d_fer["qtd_pago_folha"] == 10
    assert d_fer["total_geral"] == 70.00

    # 3. Gravar títulos individuais (preenchendo PIX novo para Bruna na grade)
    mapa_dom["BRUNA SIERPINSKA REIS LOPES"]["pix_chave"] = "bruna@boah.com.br"
    r_save = client.post(
        "/api/v2/erp/pessoal/gravar-domingos-feriados",
        headers=headers,
        json={
            "tipo_dia": "DOMINGO",
            "data_trabalho": "2026-12-06",
            "vencimento": "2026-12-11",
            "categoria": "21412 - Domingos e Feriados Trabalhados",
            "emitido_por": "EDCARLA",
            "atualizar_pix_cadastro": True,
            "colaboradores": d_dom["colaboradores"],
        },
    )
    assert r_save.status_code == 200, r_save.text
    d_save = r_save.json()
    assert d_save["titulos_criados"] == 11
    assert d_save["total_lancado"] == 407.50

    db2 = SessionLocal()
    try:
        set_rls_context(db2, tenant_id)
        tits = (
            db2.query(Titulo)
            .filter(Titulo.tenant_id == tenant_id, Titulo.tipo_documento == "DOMINGO_FERIADO")
            .all()
        )
        assert len(tits) == 11
        t_joana = next(t for t in tits if t.favorecido_nome == "JOANA BRITO DA SILVA")
        assert float(t_joana.valor_liquido) == 70.00
        assert t_joana.forma_pgto == "PIX"
        assert t_joana.pix_chave == "11122233344"

        t_carla = next(t for t in tits if t.favorecido_nome == "CARLA PATRICIA FRANCA ALMEIDA")
        assert float(t_carla.valor_liquido) == 33.75
        assert t_carla.forma_pgto == "FOLHA ITAÚ (C/C)"

        # Cadastro de Bruna deve ter sido atualizado com a chave PIX informada na grade
        f_bruna = (
            db2.query(Fornecedor)
            .filter(Fornecedor.tenant_id == tenant_id, Fornecedor.razao_social == "BRUNA SIERPINSKA REIS LOPES")
            .first()
        )
        assert f_bruna is not None and f_bruna.pix_chave == "bruna@boah.com.br"

        rateios = db2.query(TituloRateio).filter(TituloRateio.tenant_id == tenant_id).all()
        assert len(rateios) == 11

        # Cada título individual de Domingo/Feriado também grava TituloItem(FOLHA_COLAB) para histórico completo da funcionária
        itens_colab = (
            db2.query(TituloItem)
            .filter(TituloItem.tenant_id == tenant_id, TituloItem.unidade == "FOLHA_COLAB")
            .all()
        )
        assert len(itens_colab) == 11
        it_joana = next(it for it in itens_colab if it.descricao == "JOANA BRITO DA SILVA")
        assert it_joana.ncm == "Boah - Vilas"
        assert float(it_joana.valor_total) == 70.00

        # Candidatos à remessa Itaú/CNAB trazem os títulos individuais normalmente (sem duplicar)
        cands = _carregar_candidatos_remessa(db2, tenant_id, empresa_id, "2026-12-11", False, None)
        assert len(cands) == 11
    finally:
        db2.close()

    # 4. Re-parse na mesma data deve marcar ja_lancado=True e total_geral=0.0 (anti-duplicidade)
    r_dup = client.post(
        "/api/v2/erp/pessoal/parse-domingos-feriados",
        headers=headers,
        data={"texto_email": EMAIL_REAL},
    )
    assert r_dup.status_code == 200, r_dup.text
    d_dup = r_dup.json()
    assert all(c["ja_lancado"] is True for c in d_dup["colaboradores"])
    assert d_dup["qtd_pagar"] == 0
    assert d_dup["total_geral"] == 0.0


def test_taxa_assistencial_sindicato_movimentos_vincula_funcionarios_no_zip_e_beneficiarios(client, monkeypatch):
    txts = {
        b"%PDF-BARRA-BOL": """Banco do Brasil 001-9 00190.00009 02832.832006 03978.601171 1 16610000013600
SINDICATO DOS EMPREGADOS NO COMÉRCIO
CNPJ: 15.239.478/0001-46
Número Documento: TAX202611
TAXA ASSISTENCIAL (F) REFERENTE NOVEMBRO DE 2026
Vencimento: 15/12/2026
Valor do Documento: 136,00
Pagador: LALUA COMERCIO DE MODAS LTDA - 10.436.619/0002-88""",
        b"%PDF-BARRA-MOV": """154 - LALUA COMERCIO DE MODAS LTDA
10.436.619/0002-88
Competência: 11/2026
MOVIMENTOS
Código Nome Referência Valor calculado Valor informado Tipo Unidade
50 - CINDIA SANTOS SILVA
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
51 - GABRIELA ALBUQUERQUE DE OLIVEIRA
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
62 - JAMILE DA COSTA MARTINS
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
59 - LAISE DA SILVA SANTOS
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
58 - LARA SANTANA KREJCI
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
29 - NAIRAN SILVA CORREIA
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
61 - RAYANNE GABRYELLE MARTINS DA SILVA
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
56 - WICTOR HUGO FERREIRA BARBOSA
225 TAXA ASSISTENCIAL CCT 11/2026 17,00 17,00 D Valor
Total do Empregado: 17,00
Total da empresa: 136,00""",
        b"%PDF-VILAS-BOL": """Bradesco 237-2 23791.64003 90000.057019 75001.871906 1 16570000008400
SINDICATO DOS EMPREGADOS NO COMÉRCIO DE LAURO DE FREITAS
CNPJ: 32.700.213/0001-12
Número Documento: CAS202611
BOLETO TAXA ASSISTENCIAL REFERENTE NOVEMBRO DE 2026
Vencimento: 11/12/2026
Valor do Documento: 84,00
Pagador: LALUA COMERCIO DE MODAS LTDA - 10.436.619/0005-20""",
        b"%PDF-VILAS-MOV": """170 - LALUA COMERCIO DE MODAS LTDA
10.436.619/0005-20
11/2026
MOVIMENTOS
19 - ELMA GUEDES DA SILVA
225 TAXA ASSISTENCIAL CCT 11/2026 21,00 21,00 D Valor
Total do Empregado: 21,00
21 - JOANA BRITO DA SILVA
225 TAXA ASSISTENCIAL CCT 11/2026 21,00 21,00 D Valor
Total do Empregado: 21,00
20 - JULIANA ACHY BRITTO FRAGA LIMA
225 TAXA ASSISTENCIAL CCT 11/2026 21,00 21,00 D Valor
Total do Empregado: 21,00
10 - STEPHANIE DANIELE SATURNINO DOS SANTOS
225 TAXA ASSISTENCIAL CCT 11/2026 21,00 21,00 D Valor
Total do Empregado: 21,00
Total da empresa: 84,00""",
    }

    class _MockPdfReader:
        def __init__(self, stream):
            raw = stream.getvalue() if hasattr(stream, "getvalue") else stream.read()
            txt = ""
            for key, val in txts.items():
                if key in raw:
                    txt = val
                    break
            self.pages = [_FakePage(txt)]

    monkeypatch.setattr(folha_dp_parser, "PdfReader", _MockPdfReader)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("Boleto_Barra_Tax.pdf", b"%PDF-BARRA-BOL")
        zf.writestr("Movimentos_Barra.pdf", b"%PDF-BARRA-MOV")
        zf.writestr("Boleto_Vilas_Cas.pdf", b"%PDF-VILAS-BOL")
        zf.writestr("Movimentos_Vilas.pdf", b"%PDF-VILAS-MOV")
    zip_bytes = buf.getvalue()

    reg = client.post(
        "/api/v2/auth/register-tenant",
        json={
            "nome_empresa": "BOAH SINDICATOS TEST",
            "cnpj": "10436619000105",
            "is_bpo_partner": False,
            "admin_nome": "Roberto Sind",
            "admin_email": "roberto.sind@boah.com.br",
            "admin_senha": "SenhaEnterprise@2026",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_json = reg.json()
    tenant_id = reg_json["tenant"]["id"]
    headers = {"Authorization": f"Bearer {reg_json['access_token']}"}

    # 1. Parse pacote ZIP via /pessoal/parse-folha-dp
    r_parse = client.post(
        "/api/v2/erp/pessoal/parse-folha-dp",
        headers=headers,
        files={"file": ("sindicais_nov.zip", zip_bytes, "application/zip")},
    )
    assert r_parse.status_code == 200, r_parse.text
    lotes = r_parse.json()["lotes"]
    assert len(lotes) == 2

    lote_barra = next(l for l in lotes if l["ccusto"] == "Boah - Barra")
    assert lote_barra["categoria"] == "21417 - Sindicatos"
    assert lote_barra["numero_doc"] == "TAX202611"
    assert lote_barra["total_liquido"] == 136.00
    assert lote_barra["competencia"] == "11/2026"
    assert len(lote_barra["colaboradores"]) == 8
    assert all(c["liquido"] == 17.00 for c in lote_barra["colaboradores"])

    lote_vilas = next(l for l in lotes if l["ccusto"] == "Boah - Vilas")
    assert lote_vilas["categoria"] == "21417 - Sindicatos"
    assert lote_vilas["numero_doc"] == "CAS202611"
    assert lote_vilas["total_liquido"] == 84.00
    assert len(lote_vilas["colaboradores"]) == 4
    assert all(c["liquido"] == 21.00 for c in lote_vilas["colaboradores"])

    # 2. Gravar lotes no Contas a Pagar e validar que os 12 funcionários entram em TituloItem(FOLHA_COLAB)
    payload_lotes = [
        {
            "filial": l["filial"],
            "ccusto": l["ccusto"],
            "categoria": l["categoria"],
            "favorecido": l["favorecido"],
            "cnpj_favorecido": l["cnpj_favorecido"],
            "linha_dig": l["linha_dig"],
            "numero_doc": l["numero_doc"],
            "vencimento": l["vencimento"],
            "competencia": l["competencia"],
            "forma_pgto": l["forma_pgto"],
            "cnpj_empresa": l["cnpj"],
            "eh_solar": l["eh_solar"],
            "valor_total": l["total_liquido"],
            "colaboradores": [
                {
                    "nome": c["nome"],
                    "cpf": c.get("cpf", ""),
                    "filial": c.get("filial") or l["ccusto"],
                    "valor": c["liquido"],
                    "dados_banco": c.get("dados_banco", ""),
                }
                for c in l["colaboradores"]
            ],
        }
        for l in lotes
    ]
    r_gravar = client.post(
        "/api/v2/erp/pessoal/gravar-lotes",
        headers=headers,
        json={"lotes": payload_lotes},
    )
    assert r_gravar.status_code == 200, r_gravar.text
    assert r_gravar.json()["lotes_criados"] == 2

    db = get_sessionmaker()()
    try:
        set_rls_context(db, tenant_id)
        itens_sind = (
            db.query(TituloItem)
            .filter(TituloItem.tenant_id == tenant_id, TituloItem.unidade == "FOLHA_COLAB")
            .all()
        )
        assert len(itens_sind) == 12
        nomes_sind = {i.descricao for i in itens_sind}
        assert "CINDIA SANTOS SILVA" in nomes_sind
        assert "JOANA BRITO DA SILVA" in nomes_sind
    finally:
        db.close()

    # 3. Também funciona via /pessoal/parse-lista-beneficiarios ao subir o PDF MOVIMENTOS em título já criado
    r_ben = client.post(
        "/api/v2/erp/pessoal/parse-lista-beneficiarios",
        headers=headers,
        files={"file": ("Movimentos_Vilas.pdf", b"%PDF-VILAS-MOV", "application/pdf")},
    )
    assert r_ben.status_code == 200, r_ben.text
    ben_json = r_ben.json()
    assert ben_json["total"] == 4
    assert all(b["filial"] == "Boah - Vilas" and b["valor"] == 21.00 for b in ben_json["beneficiarios"])

