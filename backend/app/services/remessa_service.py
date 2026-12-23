"""Serviço de domínio: Contas Bancárias, Remessa CNAB 240 Multi-Banco e Itaú RH (Onda 3)."""

from __future__ import annotations

from datetime import date, datetime
import io
import re
from typing import Any, List, Optional
import unicodedata

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..core import config
from ..core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ..core.cnab240_multibanco import (
    BANCOS_CNAB240,
    classificar_titulos_cnab,
    gerar_cnab240_multibanco,
    obter_perfil_banco,
    parse_dados_conta_bancaria,
    parse_pdf_consulta_pagamentos_itau,
)
from ..core.colaboradores_filial import resolver_filial_colaborador
from ..core.validators import limpar_documento, validar_documento
from ..db.models import (
    CentroCusto,
    ContaBancaria,
    Empresa,
    Fornecedor,
    PlanoConta,
    Titulo,
    TituloItem,
)
from ..db.session import get_db
from ..api.v2.deps import extrair_ip, registrar_audit_v2, to_dec
from .compat_common import (
    _norm_nome_forn,
    _parse_date,
    _resolver_empresa_padrao,
    _strip_ref_id,
)

router = APIRouter(tags=["JR FinCloud v2 - Remessa CNAB 240 & Contas"])

class ContaBancariaCompatRequest(BaseModel):
    banco_codigo: str = "341"
    banco_nome: Optional[str] = None
    agencia: str
    conta: str
    dac: Optional[str] = "0"
    convenio_sispag: Optional[str] = ""


class RemessaMultibancoRequest(BaseModel):
    conta_bancaria_id: Optional[str] = None
    banco_codigo: Optional[str] = None
    data_pagamento: Optional[str] = None
    todos_pendentes: bool = False
    titulo_ids: Optional[List[str]] = None
    finalidade_itau: int = 0


def _indexar_fornecedores(forn_all: list[Fornecedor]):
    """Indexa fornecedores/colaboradores priorizando cadastros que possuem dados bancários ou PIX."""
    def _tem_pgto(f: Fornecedor) -> bool:
        return bool((f.dados_banco or "").strip() or (f.pix_chave or "").strip())

    ordenadas = sorted(forn_all, key=lambda f: (0 if _tem_pgto(f) else 1))
    by_id = {f.id: f for f in forn_all}
    by_doc: dict[str, Fornecedor] = {}
    by_nome: dict[str, Fornecedor] = {}
    lista_norm: list[tuple[str, list[str], Fornecedor]] = []
    for f in ordenadas:
        doc = limpar_documento(f.cnpj_cpf or "")
        if doc and doc not in by_doc:
            by_doc[doc] = f
        if f.razao_social:
            kn = _norm_nome_forn(f.razao_social)
            if kn:
                if kn not in by_nome:
                    by_nome[kn] = f
                lista_norm.append((kn, kn.split(), f))
    lista_norm.sort(key=lambda x: (0 if _tem_pgto(x[2]) else 1, -len(x[0])))
    return by_id, by_doc, by_nome, lista_norm


def _buscar_forn_colaborador(
    nome: str,
    cpf: str,
    by_doc: dict[str, Fornecedor],
    by_nome: dict[str, Fornecedor],
    lista_norm: list[tuple[str, list[str], Fornecedor]],
) -> Optional[Fornecedor]:
    """Busca colaborador por CPF, nome exato, prefixo/truncamento (30 chars Domínio) ou fuzzy OCR (ex.: THALANE <-> THAIANE)."""
    import difflib

    def _tem_pgto_f(f_cand: Optional[Fornecedor]) -> bool:
        return bool(f_cand and ((f_cand.dados_banco or "").strip() or (f_cand.pix_chave or "").strip()))

    cpf_limpo = limpar_documento(cpf or "")
    if cpf_limpo and validar_documento(cpf_limpo) and cpf_limpo in by_doc:
        f_doc = by_doc[cpf_limpo]
        if _tem_pgto_f(f_doc):
            return f_doc
    kn = _norm_nome_forn(nome)
    if kn and kn in by_nome:
        f_ex = by_nome[kn]
        if _tem_pgto_f(f_ex):
            return f_ex

    toks = kn.split()
    if len(toks) >= 2 and len(kn) >= 6:
        tok_set = set(toks)
        for k_norm, k_toks, f in lista_norm:
            if len(k_toks) < 2 or len(k_norm) < 6:
                continue
            # Prefixo com espaço ou corte no meio de palavra (Domínio corta em 30 caracteres: FONSE -> FONSECA, PINHEI -> PINHEIRO)
            if kn.startswith(k_norm + " ") or k_norm.startswith(kn + " "):
                return f
            if min(len(kn), len(k_norm)) >= 12 and toks[0] == k_toks[0] and (kn.startswith(k_norm) or k_norm.startswith(kn)):
                return f
            if k_toks[0] == toks[0] and (set(k_toks).issubset(tok_set) or tok_set.issubset(set(k_toks))):
                return f
            # Todos os tokens iniciais iguais + último token truncado/ruidoso (ex: MONALISA CARVALHO SOUSA RT <-> ROSA)
            n_comum = min(len(toks), len(k_toks)) - 1
            if n_comum >= 2 and toks[:n_comum] == k_toks[:n_comum]:
                ult_a, ult_b = toks[n_comum], k_toks[n_comum]
                if ult_a.startswith(ult_b) or ult_b.startswith(ult_a) or (len(" ".join(toks[:n_comum])) >= 14 and min(len(ult_a), len(ult_b)) <= 3):
                    return f

        # Match único por 1º nome + último sobrenome (ex: "ANA PAULA MELLO" <-> "ANA PAULA SANTANA MELLO")
        cands_pontas = [
            f
            for k_norm, k_toks, f in lista_norm
            if len(k_toks) >= 2 and toks[0] == k_toks[0] and (toks[-1] == k_toks[-1] or (min(len(toks[-1]), len(k_toks[-1])) >= 5 and (k_toks[-1].startswith(toks[-1]) or toks[-1].startswith(k_toks[-1]))))
        ]
        cands_pontas_pgto = [f for f in cands_pontas if _tem_pgto_f(f)]
        if len(cands_pontas_pgto) == 1:
            return cands_pontas_pgto[0]
        if len(cands_pontas) == 1 and not cands_pontas_pgto:
            return cands_pontas[0]

        # Caso OCR tenha cortado o 1º nome (ex: "SOARES OLIVEIRA SANTO" -> "ADRIANA SOARES OLIVEIRA SANTOS")
        if len(toks) >= 2 and len(kn) >= 14:
            candidatos_sufixo = []
            for k_norm, k_toks, f in lista_norm:
                if len(k_toks) > len(toks):
                    sub = k_norm
                    if kn in sub or (len(toks) >= 2 and all(any(kt.startswith(t) for kt in k_toks) for t in toks)):
                        candidatos_sufixo.append(f)
            cands_suf_pgto = [f for f in candidatos_sufixo if _tem_pgto_f(f)]
            if len(cands_suf_pgto) == 1:
                return cands_suf_pgto[0]
            if len(candidatos_sufixo) == 1:
                return candidatos_sufixo[0]

        # Fuzzy similarity para erros simples de OCR (ex: THALANE ALVES SANTOS <-> THAIANE ALVES SANTOS)
        melhor_f = None
        melhor_ratio = 0.0
        for k_norm, k_toks, f in lista_norm:
            if len(k_toks) < 2 or min(len(kn), len(k_norm)) < 10:
                continue
            if toks[0][:2] != k_toks[0][:2]:
                continue
            ratio = difflib.SequenceMatcher(None, kn, k_norm).ratio()
            if ratio >= 0.88 and ratio > melhor_ratio:
                melhor_ratio = ratio
                melhor_f = f
        if melhor_f is not None:
            return melhor_f

    if cpf_limpo and cpf_limpo in by_doc:
        return by_doc[cpf_limpo]
    return by_nome.get(kn) if kn else None


def _classificar_origem_e_finalidade_remessa(
    t: Titulo,
    pc_map: dict[str, str],
    cc_map: dict[str, str],
) -> tuple[str, str, int, str]:
    cat_label = pc_map.get(t.plano_conta_id or "") or cc_map.get(t.centro_custo_id or "") or ""
    origem_desc = (t.descricao or t.favorecido_nome or "").split("•")[0].split("|")[0].strip()
    ctx = f"{cat_label} {t.tipo_documento or ''} {t.numero_documento or ''} {t.descricao or ''} {t.favorecido_nome or ''}".upper()
    if "21410" in ctx or "RESCIS" in ctx:
        return cat_label, origem_desc, 10, "Rescisão"
    if "21416" in ctx or "13º" in ctx or "13 SAL" in ctx or "DECIMO" in ctx:
        return cat_label, origem_desc, 6, "13º Salário"
    if "21409" in ctx or "FERIAS" in ctx or "FÉRIAS" in ctx:
        return cat_label, origem_desc, 2, "Férias"
    if "21404" in ctx or "VALE TRANSPORTE" in ctx:
        return cat_label, origem_desc, 3, "Vale Transporte"
    if "21405" in ctx or "ALIMENTA" in ctx:
        return cat_label, origem_desc, 4, "Vale Alimentação"
    if "21421" in ctx or "ADIANTAMENT" in ctx:
        return cat_label, origem_desc, 9, "Adiantamento"
    if "22101" in ctx or "BONIFIC" in ctx or "CORRIDINH" in ctx or "PREMIA" in ctx:
        return cat_label, origem_desc, 14, "Bonificação"
    if "21412" in ctx or "DOMINGO" in ctx or "FERIADO" in ctx:
        return cat_label, origem_desc, 14, "Domingos / Feriados"
    if "21401" in ctx or "SALAR" in ctx or "SALÁR" in ctx:
        return cat_label, origem_desc, 1, "Salário"
    if (t.tipo_documento or "").upper() in ("FOLHA", "FOLHA_LOTE", "DOMINGO_FERIADO", "PESSOAL_DP"):
        return cat_label, origem_desc, 14, "Folha / Extras"
    return cat_label, origem_desc, 13, "Pagamento"


def _carregar_candidatos_remessa(
    db: Session,
    tenant_id: str,
    empresa_id: str,
    data_pagamento: Optional[str],
    todos_pendentes: bool,
    titulo_ids: Optional[List[str]],
) -> list[dict]:
    from ..core.validators import validar_cnpj, validar_cpf

    item_filtro_por_titulo: dict[str, set[str]] = {}
    q = db.query(Titulo).filter(
        Titulo.tenant_id == tenant_id,
        Titulo.empresa_id == empresa_id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.conciliado.is_(False),
        Titulo.status.in_(["PENDENTE", "APROVADO"]),
    )
    if titulo_ids:
        raw_ids = []
        for tid in titulo_ids:
            tid_s = str(tid or "").strip()
            item_id_sel = None
            if "::ITEM::" in tid_s:
                tid_s, item_id_sel = tid_s.split("::ITEM::", 1)
                item_id_sel = item_id_sel.strip()
            _, raw_id = _strip_ref_id(tid_s)
            if raw_id.startswith("NF_"):
                raw_id = raw_id[3:].strip()
            if raw_id:
                raw_ids.append(raw_id)
                if item_id_sel:
                    item_filtro_por_titulo.setdefault(raw_id, set()).add(item_id_sel)
        q = q.filter(Titulo.id.in_(list(dict.fromkeys(raw_ids))))
    elif data_pagamento and not todos_pendentes:
        dt_alvo = _parse_date(data_pagamento)
        if dt_alvo:
            q = q.filter(Titulo.dt_vencimento == dt_alvo)

    titulos_db = q.order_by(Titulo.dt_vencimento.asc(), Titulo.favorecido_nome.asc()).all()

    pc_map: dict[str, str] = {}
    cc_map: dict[str, str] = {}
    if titulos_db:
        pc_map = {
            p.id: f"{p.codigo} - {p.nome}"
            for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == tenant_id).all()
        }
        cc_map = {
            c.id: c.nome
            for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == tenant_id).all()
        }

    # Mapa de fornecedores/colaboradores (Chave PIX + Dados Bancários) por ID, CPF/CNPJ ou Nome
    forn_all = db.query(Fornecedor).filter(Fornecedor.tenant_id == tenant_id).all()
    forn_by_id, forn_by_doc, forn_by_nome, forn_lista_norm = _indexar_fornecedores(forn_all)

    # Itens de lote de pessoal (unidade == 'FOLHA_COLAB') para desmembramento automático na remessa
    tit_ids_list = [t.id for t in titulos_db]
    folha_itens_map: dict[str, list[TituloItem]] = {}
    if tit_ids_list:
        for it in (
            db.query(TituloItem)
            .filter(
                TituloItem.tenant_id == tenant_id,
                TituloItem.titulo_id.in_(tit_ids_list),
                TituloItem.unidade == "FOLHA_COLAB",
            )
            .order_by(TituloItem.numero_item.asc())
            .all()
        ):
            folha_itens_map.setdefault(it.titulo_id, []).append(it)

    candidatos = []
    for t in titulos_db:
        cat_label_t, origem_desc_t, fin_auto_t, fin_rot_t = _classificar_origem_e_finalidade_remessa(t, pc_map, cc_map)
        itens_colab = folha_itens_map.get(t.id, [])
        fav_up = (t.favorecido_nome or "").upper()
        eh_operadora_ext = any(op in fav_up for op in ("TICKET", "SALVADOR", "TRANSCARD", "METROPASSE", "SST MAIS", "RIOMED", "SINDICATO", "SINDECOLF", "CAIXA ECONOMICA"))
        eh_lote_folha_cc = (
            bool(itens_colab)
            and not (t.cod_barras or "").strip()
            and not eh_operadora_ext
            and ("FOLHA" in (t.forma_pgto or "").upper() or (t.tipo_documento or "").upper() in ("FOLHA", "FOLHA_LOTE", "DOMINGO_FERIADO", "FERIAS", "RESCISAO"))
        )
        if eh_lote_folha_cc:
            itens_sel = item_filtro_por_titulo.get(t.id)
            for it in itens_colab:
                if itens_sel is not None and it.id not in itens_sel:
                    continue
                cpf_it = limpar_documento(it.codigo_produto or "")
                nome_it = (it.descricao or "").strip()
                cpf_it_valido = validar_cpf(cpf_it) or validar_cnpj(cpf_it)
                forn_c = _buscar_forn_colaborador(
                    nome_it,
                    cpf_it if cpf_it_valido else "",
                    forn_by_doc,
                    forn_by_nome,
                    forn_lista_norm,
                )
                raw_fn = (it.fornecedor_nome or "").strip()
                if raw_fn.upper().startswith("PIX:"):
                    pix_it = raw_fn[4:].strip()
                    db_it = ""
                else:
                    pix_it = ""
                    db_it = raw_fn
                db_c = (
                    (forn_c.dados_banco.strip() if forn_c and forn_c.dados_banco else "")
                    or db_it
                )
                # Nunca deixa um RG / Identidade (não-CPF) vindo do Relatório de Líquidos sobrescrever o CPF válido do cadastro
                cpf_cad = limpar_documento(forn_c.cnpj_cpf or "") if (forn_c and forn_c.cnpj_cpf) else ""
                cpf_cad_valido = validar_cpf(cpf_cad) or validar_cnpj(cpf_cad)
                doc_c = (cpf_it if cpf_it_valido else "") or (cpf_cad if cpf_cad_valido else "") or cpf_cad or cpf_it
                pix_c = pix_it or (forn_c.pix_chave.strip() if forn_c and forn_c.pix_chave else "")
                prefer_pix = bool(pix_it) or ("PIX" in (t.forma_pgto or "").upper() and bool(pix_c))
                forma_c = "PIX" if prefer_pix else ("FOLHA ITAÚ (C/C)" if (db_c or not pix_c) else "PIX")
                candidatos.append({
                    "id": f"{t.id}::ITEM::{it.id}",
                    "db_id": t.id,
                    "numero_nf": t.numero_documento,
                    "numero_doc": t.numero_documento,
                    "numero_tx": t.numero_tx,
                    "fornecedor": (forn_c.razao_social.strip() if forn_c and forn_c.razao_social and len(nome_it) < len(forn_c.razao_social.strip()) else nome_it) or t.favorecido_nome,
                    "fornecedor_tipo": "COLABORADOR",
                    "favorecido_doc": doc_c,
                    "dt_vencimento": t.dt_vencimento.isoformat(),
                    "valor_liquido": str(to_dec(it.valor_total)),
                    "valor_bruto": str(to_dec(it.valor_total)),
                    "forma_pgto": forma_c,
                    "cod_barras": "",
                    "pix_chave": pix_c,
                    "dados_banco": db_c,
                    "filial": (
                        (it.ncm or "").strip()
                        or (forn_c.categoria_padrao.strip() if forn_c and forn_c.categoria_padrao and forn_c.categoria_padrao.startswith(("Boah -", "Solar -")) else "")
                        or resolver_filial_colaborador(nome_it, fallback="")
                    ),
                    "categoria": cat_label_t,
                    "origem_titulo_id": t.id,
                    "origem_titulo_desc": origem_desc_t,
                    "finalidade_itau_auto": fin_auto_t,
                    "finalidade_itau_rotulo": fin_rot_t,
                })
            continue

        doc_tit_limpo = limpar_documento(t.favorecido_doc or "")
        forn_obj = (
            forn_by_id.get(t.fornecedor_id or "")
            or forn_by_doc.get(doc_tit_limpo)
            or _buscar_forn_colaborador(
                t.favorecido_nome or "",
                doc_tit_limpo if (validar_cpf(doc_tit_limpo) or validar_cnpj(doc_tit_limpo)) else "",
                forn_by_doc,
                forn_by_nome,
                forn_lista_norm,
            )
        )
        pix_final = (t.pix_chave or "").strip() or (forn_obj.pix_chave.strip() if forn_obj and forn_obj.pix_chave else "")
        dados_banco_final = (forn_obj.dados_banco.strip() if forn_obj and forn_obj.dados_banco else "")
        forn_tipo = (forn_obj.tipo if forn_obj else "") or ""
        doc_tit_val = doc_tit_limpo if (validar_cpf(doc_tit_limpo) or validar_cnpj(doc_tit_limpo)) else ""
        doc_cad_limpo = limpar_documento(forn_obj.cnpj_cpf or "") if (forn_obj and forn_obj.cnpj_cpf) else ""
        doc_final = doc_tit_val or doc_cad_limpo or (t.favorecido_doc or "").strip()
        candidatos.append({
            "id": t.id,
            "db_id": t.id,
            "numero_nf": t.numero_documento,
            "numero_doc": t.numero_documento,
            "numero_tx": t.numero_tx,
            "fornecedor": t.favorecido_nome,
            "fornecedor_tipo": forn_tipo,
            "favorecido_doc": doc_final,
            "dt_vencimento": t.dt_vencimento.isoformat(),
            "valor_liquido": str(to_dec(t.valor_liquido)),
            "valor_bruto": str(to_dec(t.valor_bruto)),
            "forma_pgto": t.forma_pgto or "",
            "cod_barras": t.cod_barras or "",
            "pix_chave": pix_final,
            "dados_banco": dados_banco_final,
            "categoria": cat_label_t,
            "origem_titulo_id": t.id,
            "origem_titulo_desc": origem_desc_t,
            "finalidade_itau_auto": fin_auto_t,
            "finalidade_itau_rotulo": fin_rot_t,
        })
    return candidatos


def _resolver_conta_remessa(
    db: Session,
    tenant_id: str,
    empresa_id: str,
    conta_bancaria_id: Optional[str],
    banco_codigo_override: Optional[str],
) -> tuple[Optional[ContaBancaria], dict[str, str]]:
    conta = None
    if conta_bancaria_id:
        conta = (
            db.query(ContaBancaria)
            .filter(
                ContaBancaria.tenant_id == tenant_id,
                ContaBancaria.id == conta_bancaria_id,
                ContaBancaria.ativo.is_(True),
            )
            .first()
        )
    if not conta:
        conta = (
            db.query(ContaBancaria)
            .filter(
                ContaBancaria.tenant_id == tenant_id,
                ContaBancaria.empresa_id == empresa_id,
                ContaBancaria.ativo.is_(True),
            )
            .order_by(ContaBancaria.criado_em.asc())
            .first()
        )

    cod = banco_codigo_override or (conta.banco_codigo if conta else "341")
    nome = conta.banco_nome if (conta and not banco_codigo_override) else None
    perfil = obter_perfil_banco(cod, nome)
    return conta, perfil


@router.get("/contas-bancarias")
def compat_listar_contas_bancarias(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    contas = (
        db.query(ContaBancaria)
        .filter(
            ContaBancaria.tenant_id == ctx.tenant_id,
            ContaBancaria.empresa_id == emp.id,
            ContaBancaria.ativo.is_(True),
        )
        .order_by(ContaBancaria.criado_em.asc())
        .all()
    )
    return {
        "success": True,
        "contas": [
            {
                "id": c.id,
                "banco_codigo": c.banco_codigo,
                "banco_nome": c.banco_nome,
                "agencia": c.agencia,
                "conta": c.conta,
                "dac": c.dac,
                "convenio_sispag": c.convenio_sispag or "",
            }
            for c in contas
        ],
        "bancos_suportados": [
            {"codigo": b["codigo"], "label": b["label"], "nome": b["nome"], "sigla": b["sigla"]}
            for b in BANCOS_CNAB240.values()
        ],
    }


@router.post("/contas-bancarias")
def compat_salvar_conta_bancaria(
    req: ContaBancariaCompatRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    perfil = obter_perfil_banco(req.banco_codigo, req.banco_nome)
    ag = re.sub(r"\D", "", req.agencia or "")
    cc = re.sub(r"\D", "", req.conta or "")
    dac = (req.dac or "0").strip()[:2] or "0"
    if not ag or not cc:
        raise HTTPException(status_code=422, detail="Informe Agência e Conta Corrente válidas.")

    conta = ContaBancaria(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        banco_codigo=perfil["codigo"],
        banco_nome=(req.banco_nome or perfil["nome"]).strip()[:80],
        agencia=ag[:10],
        conta=cc[:20],
        dac=dac,
        convenio_sispag=(req.convenio_sispag or "").strip()[:30] or None,
        ativo=True,
    )
    db.add(conta)
    db.flush()
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_CONTA_BANCARIA",
        "contas_bancarias",
        conta.id,
        dados_depois={"banco": conta.banco_codigo, "agencia": conta.agencia, "conta": conta.conta},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "conta": {
            "id": conta.id,
            "banco_codigo": conta.banco_codigo,
            "banco_nome": conta.banco_nome,
            "agencia": conta.agencia,
            "conta": conta.conta,
            "dac": conta.dac,
            "convenio_sispag": conta.convenio_sispag or "",
        },
    }


@router.post("/remessa/preview")
def compat_preview_remessa_multibanco(
    req: RemessaMultibancoRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    conta, perfil = _resolver_conta_remessa(
        db, ctx.tenant_id, emp.id, req.conta_bancaria_id, req.banco_codigo
    )
    candidatos = _carregar_candidatos_remessa(
        db, ctx.tenant_id, emp.id, req.data_pagamento, req.todos_pendentes, req.titulo_ids
    )
    validos, rejeitados = classificar_titulos_cnab(candidatos, banco_pagador=perfil["codigo"])

    lotes_map: dict[str, dict] = {}
    rotulos = {
        "BOLETO_MESMO_BANCO": f"Boletos Mesmo Banco ({perfil['sigla']})",
        "BOLETO_OUTRO_BANCO": "Boletos Outros Bancos",
        "ARRECADACAO": "Concessionárias / Tributos (Seg. O)",
        "PIX_CHAVE": "PIX Transferência por Chave (Seg. A+B)",
        "FOLHA_CREDITO_CC": "Folha Pagamento Crédito C/C (Seg. A+B)",
    }
    validos_out = []
    total_val = 0.0
    for v in validos:
        val_f = round(v["_valor_centavos"] / 100.0, 2)
        total_val += val_f
        tp = v["_tipo_lote"]
        if tp not in lotes_map:
            lotes_map[tp] = {"tipo": tp, "rotulo": rotulos.get(tp, tp), "qtd": 0, "valor": 0.0}
        lotes_map[tp]["qtd"] += 1
        lotes_map[tp]["valor"] = round(lotes_map[tp]["valor"] + val_f, 2)
        validos_out.append({
            "id": v["id"],
            "numero_doc": v["numero_doc"],
            "fornecedor": v["fornecedor"],
            "dt_vencimento": v["dt_vencimento"],
            "valor": val_f,
            "tipo_lote": tp,
            "rotulo_lote": rotulos.get(tp, tp),
            "identificador_pgto": v.get("_identificador_pgto", ""),
            "filial": v.get("filial", ""),
            "categoria": v.get("categoria", ""),
            "origem_titulo_id": v.get("origem_titulo_id", v["db_id"]),
            "origem_titulo_desc": v.get("origem_titulo_desc", ""),
            "finalidade_itau_auto": v.get("finalidade_itau_auto", 14),
            "finalidade_itau_rotulo": v.get("finalidade_itau_rotulo", ""),
        })

    return {
        "success": True,
        "conta_configurada": bool(conta or (config.ITAU_AGENCIA and config.ITAU_CONTA)),
        "banco": perfil,
        "conta": (
            {
                "id": conta.id,
                "banco_codigo": conta.banco_codigo,
                "banco_nome": conta.banco_nome,
                "agencia": conta.agencia,
                "conta": conta.conta,
                "dac": conta.dac,
                "convenio_sispag": conta.convenio_sispag or "",
            }
            if conta
            else None
        ),
        "lotes": list(lotes_map.values()),
        "validos": validos_out,
        "rejeitados": rejeitados,
        "totais": {
            "qtd_validos": len(validos_out),
            "qtd_rejeitados": len(rejeitados),
            "valor_total": round(total_val, 2),
        },
    }


@router.post("/remessa/gerar")
def compat_gerar_remessa_multibanco(
    req: RemessaMultibancoRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    conta, perfil = _resolver_conta_remessa(
        db, ctx.tenant_id, emp.id, req.conta_bancaria_id, req.banco_codigo
    )
    agencia = conta.agencia if conta else config.ITAU_AGENCIA
    num_conta = conta.conta if conta else config.ITAU_CONTA
    dac = conta.dac if conta else (config.ITAU_DAC or "0")
    convenio = (conta.convenio_sispag or "") if conta else ""
    if not agencia or not num_conta:
        raise HTTPException(
            status_code=400,
            detail="Cadastre uma Conta Bancária da empresa (botão '+ Nova Conta') para gerar a remessa CNAB 240.",
        )

    candidatos = _carregar_candidatos_remessa(
        db, ctx.tenant_id, emp.id, req.data_pagamento, req.todos_pendentes, req.titulo_ids
    )
    dt_pgto = (req.data_pagamento or date.today().isoformat())[:10]
    ag_norm = re.sub(r"\D", "", str(agencia or "")).lstrip("0")
    cc_norm = re.sub(r"\D", "", str(num_conta or "")).lstrip("0")
    cnpj_rem = emp.cnpj
    razao_rem = emp.razao_social
    if ag_norm == "334" and cc_norm == "98775":
        cnpj_rem = "10436619000105"
        razao_rem = "BOAH"
    elif ag_norm == "334" and cc_norm == "98936":
        cnpj_rem = "26607445000128"
        razao_rem = "SOLAR SERVICOS DE APOIO ADMINISTRATIVO LTDA"
    try:
        conteudo, resumo = gerar_cnab240_multibanco(
            candidatos,
            banco_codigo=perfil["codigo"],
            banco_nome=perfil["nome"],
            cnpj_empresa=cnpj_rem,
            razao_social=razao_rem,
            agencia=agencia,
            conta=num_conta,
            dac=dac,
            convenio=convenio,
            data_pagamento=dt_pgto,
            cidade=emp.cidade,
            cep=emp.cep,
            uf=emp.uf,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    nome_arquivo = f"R{dt_pgto[8:10]}{dt_pgto[5:7]}{datetime.now().strftime('%M')}.REM"
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_CNAB_MULTIBANCO",
        "titulos",
        nome_arquivo,
        dados_depois=resumo,
        ip=extrair_ip(request),
    )
    db.commit()
    return Response(
        content=conteudo,
        media_type="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/remessa/conferir-pdf-itau")
async def compat_conferir_pdf_itau(
    arquivo: UploadFile = File(...),
    data_pagamento: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Cruza o PDF 'consulta de pagamentos, transferências e Pix' do Itaú com os títulos em aberto no sistema."""
    raw = await arquivo.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Arquivo PDF vazio.")
    try:
        parsed = parse_pdf_consulta_pagamentos_itau(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Erro ao ler PDF do Itaú: {exc}")

    itens_itau = parsed.get("itens") or []
    if not itens_itau:
        raise HTTPException(status_code=400, detail="Nenhum pagamento reconhecido no PDF do Itaú.")

    dt_ini = parsed.get("periodo_ini") or (data_pagamento or date.today().isoformat())[:10]
    dt_fim = parsed.get("periodo_fim") or dt_ini

    abertos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            ~Titulo.status.in_(["PAGO", "CONCILIADO", "CANCELADO"]),
        )
        .order_by(Titulo.dt_vencimento.asc(), Titulo.valor_liquido.desc())
        .all()
    )

    def _norm_txt(s: str) -> str:
        return re.sub(r"[^A-Z0-9]+", " ", (s or "").upper()).strip()

    def _doc_bate(doc_itau_raw: str, doc_sis: str) -> bool:
        d_sis = re.sub(r"\D", "", doc_sis or "")
        if not d_sis:
            return False
        # CPF mascarado do Itaú: ***.144.215-** -> compara os 6 dígitos centrais!
        if "*" in (doc_itau_raw or "") and len(d_sis) == 11:
            miolo = re.sub(r"\D", "", doc_itau_raw)
            return len(miolo) == 6 and d_sis[3:9] == miolo
        d_itau = re.sub(r"\D", "", doc_itau_raw or "")
        return bool(d_itau and d_itau == d_sis)

    def _nome_bate(fav_itau: str, fav_sis: str) -> bool:
        a = set(_norm_txt(fav_itau).split())
        b = set(_norm_txt(fav_sis).split())
        comuns = {w for w in (a & b) if len(w) >= 3}
        return len(comuns) >= 1

    usados_sis: set[str] = set()
    batidos: list[dict[str, Any]] = []
    so_itau: list[dict[str, Any]] = []

    for it in itens_itau:
        val_it = round(float(it["valor"]), 2)
        cands = [
            t for t in abertos
            if t.id not in usados_sis and abs(round(float(t.valor_liquido or 0), 2) - val_it) < 0.02
        ]
        escolhido = None
        if cands:
            # Prioridade: (mesmo CNPJ/CPF ou nome) + (vencimento no período)
            def _score(t: Titulo) -> tuple[int, int, int]:
                s_doc = 1 if _doc_bate(it["doc"], t.favorecido_doc or "") else 0
                s_nome = 1 if _nome_bate(it["favorecido"], t.favorecido_nome or "") else 0
                dt_s = t.dt_vencimento.isoformat() if t.dt_vencimento else ""
                s_dt = 1 if (dt_ini <= dt_s <= dt_fim) else 0
                return (s_doc, s_nome, s_dt)

            cands.sort(key=_score, reverse=True)
            best = cands[0]
            if _doc_bate(it["doc"], best.favorecido_doc or "") or _nome_bate(it["favorecido"], best.favorecido_nome or ""):
                escolhido = best
            elif len(cands) == 1:
                escolhido = best

        if escolhido:
            usados_sis.add(escolhido.id)
            batidos.append({
                "itau": it,
                "sistema": {
                    "id": escolhido.id,
                    "numero_doc": escolhido.numero_documento,
                    "fornecedor": escolhido.favorecido_nome,
                    "cnpj": escolhido.favorecido_doc or "",
                    "dt_vencimento": escolhido.dt_vencimento.isoformat() if escolhido.dt_vencimento else "",
                    "valor": round(float(escolhido.valor_liquido or 0), 2),
                    "forma_pgto": escolhido.forma_pgto,
                },
            })
        else:
            so_itau.append(it)

    so_sistema = []
    for t in abertos:
        if t.id in usados_sis:
            continue
        dt_s = t.dt_vencimento.isoformat() if t.dt_vencimento else ""
        if dt_ini <= dt_s <= dt_fim:
            so_sistema.append({
                "id": t.id,
                "numero_doc": t.numero_documento,
                "fornecedor": t.favorecido_nome,
                "cnpj": t.favorecido_doc or "",
                "dt_vencimento": dt_s,
                "valor": round(float(t.valor_liquido or 0), 2),
                "forma_pgto": t.forma_pgto,
            })

    total_itau = round(sum(x["valor"] for x in itens_itau), 2)
    total_batidos = round(sum(x["itau"]["valor"] for x in batidos), 2)
    total_so_itau = round(sum(x["valor"] for x in so_itau), 2)
    total_so_sistema = round(sum(x["valor"] for x in so_sistema), 2)

    return {
        "resumo": {
            "agencia_conta": parsed.get("agencia_conta") or "",
            "periodo_ini": dt_ini,
            "periodo_fim": dt_fim,
            "qtd_itau": len(itens_itau),
            "qtd_declarada_pdf": parsed.get("qtd_declarada") or len(itens_itau),
            "total_itau": total_itau,
            "total_declarado_pdf": parsed.get("total_declarado") or total_itau,
            "qtd_batidos": len(batidos),
            "total_batidos": total_batidos,
            "qtd_so_itau": len(so_itau),
            "total_so_itau": total_so_itau,
            "qtd_so_sistema": len(so_sistema),
            "total_so_sistema": total_so_sistema,
        },
        "batidos": batidos,
        "so_itau": so_itau,
        "so_sistema": so_sistema,
    }


@router.post("/remessa/importar-retorno-cnab")
async def compat_importar_retorno_cnab(
    request: Request,
    arquivo: UploadFile = File(...),
    aplicar_baixas: bool = Query(True),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Processa arquivo Retorno CNAB 240 (.RET/.TXT), dá baixa automática nos títulos liquidados
    (com trava de período contábil e FOR UPDATE) e sinaliza rejeições bancárias."""
    from ..core.cnab240_retorno_parser import parse_retorno_cnab240
    from ..api.v2.deps import validar_periodo_aberto

    raw = await arquivo.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Arquivo retorno CNAB 240 vazio.")

    parsed = parse_retorno_cnab240(raw)
    itens = parsed["itens"]
    if not itens:
        raise HTTPException(
            status_code=422,
            detail="Nenhum registro de pagamento (Segmentos A, J ou O) encontrado no arquivo retorno.",
        )

    abertos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            Titulo.status.notin_(("PAGO", "CONCILIADO", "REPROVADO")),
        )
        .with_for_update()
        .all()
    )

    by_tx: dict[str, list[Titulo]] = {}
    for t in abertos:
        tx_u = (t.numero_tx or "").strip().upper()
        if tx_u:
            for k in {tx_u, tx_u[:20], tx_u[-20:]}:
                by_tx.setdefault(k, []).append(t)
    by_doc: dict[str, list[Titulo]] = {}
    for t in abertos:
        doc_u = (t.numero_documento or "").strip().upper()
        if doc_u:
            by_doc.setdefault(doc_u, []).append(t)
    usados: set[str] = set()

    baixados: list[dict[str, Any]] = []
    rejeitados: list[dict[str, Any]] = []
    nao_encontrados: list[dict[str, Any]] = []
    agendados: list[dict[str, Any]] = []

    def _pick_match(cands: list[Titulo], val_target: float) -> Optional[Titulo]:
        livres = [c for c in cands if c.id not in usados]
        if not livres:
            return None
        for c in livres:
            if abs(round(float(to_dec(c.valor_liquido)), 2) - val_target) <= 0.01:
                return c
        return livres[0] if len(livres) == 1 else None

    for it in itens:
        seu_num = (it.get("seu_numero") or "").strip().upper()
        val_it = round(float(it.get("valor") or 0), 2)
        fav_it = (it.get("favorecido") or "").strip().upper()

        match_t: Optional[Titulo] = None
        if seu_num and seu_num in by_tx:
            match_t = _pick_match(by_tx[seu_num], val_it)
        if not match_t and seu_num and seu_num in by_doc:
            match_t = _pick_match(by_doc[seu_num], val_it)
        if not match_t:
            for cand in abertos:
                if cand.id in usados:
                    continue
                val_c = round(float(to_dec(cand.valor_liquido)), 2)
                if abs(val_c - val_it) <= 0.01:
                    fav_c = (cand.favorecido_nome or "").strip().upper()
                    if not fav_it or not fav_c or fav_it[:10] in fav_c or fav_c[:10] in fav_it:
                        match_t = cand
                        break

        if not match_t:
            nao_encontrados.append(it)
            continue

        usados.add(match_t.id)
        st_ret = it["status_retorno"]
        if st_ret == "LIQUIDADO":
            dt_pg_str = it.get("data_pagamento") or date.today().isoformat()
            dt_pg = date.fromisoformat(dt_pg_str[:10])
            if aplicar_baixas:
                validar_periodo_aberto(db, ctx.tenant_id, match_t.dt_competencia or match_t.dt_emissao)
                validar_periodo_aberto(db, ctx.tenant_id, dt_pg)
                match_t.status = "PAGO"
                match_t.conciliado = True
                match_t.dt_pagamento = dt_pg
                match_t.valor_pago = to_dec(val_it)
            baixados.append({
                "titulo_id": match_t.id,
                "numero_doc": match_t.numero_documento,
                "favorecido": match_t.favorecido_nome,
                "valor": val_it,
                "data_pagamento": dt_pg_str,
                "motivo": it["motivo"],
            })
        elif st_ret == "AGENDADO":
            agendados.append({
                "titulo_id": match_t.id,
                "numero_doc": match_t.numero_documento,
                "favorecido": match_t.favorecido_nome,
                "valor": val_it,
                "motivo": it["motivo"],
            })
        else:
            tag_rej = f"[RETORNO CNAB REJEITADO: {it['motivo']}]"
            if tag_rej not in (match_t.observacao or ""):
                match_t.observacao = f"{tag_rej} {match_t.observacao or ''}".strip()
            rejeitados.append({
                "titulo_id": match_t.id,
                "numero_doc": match_t.numero_documento,
                "favorecido": match_t.favorecido_nome,
                "valor": val_it,
                "motivo": it["motivo"],
            })

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "IMPORTAR_RETORNO_CNAB240",
        "titulos",
        arquivo.filename or "retorno.ret",
        dados_depois={
            "banco": parsed["banco_codigo"],
            "baixados": len(baixados),
            "agendados": len(agendados),
            "rejeitados": len(rejeitados),
            "nao_encontrados": len(nao_encontrados),
            "aplicar_baixas": aplicar_baixas,
        },
        ip=extrair_ip(request),
    )
    db.commit()

    return {
        "success": True,
        "banco_codigo": parsed["banco_codigo"],
        "resumo": {
            "total_registros": parsed["total_registros"],
            "qtd_baixados": len(baixados),
            "total_baixado": round(sum(x["valor"] for x in baixados), 2),
            "qtd_agendados": len(agendados),
            "qtd_rejeitados": len(rejeitados),
            "qtd_nao_encontrados": len(nao_encontrados),
        },
        "baixados": baixados,
        "agendados": agendados,
        "rejeitados": rejeitados,
        "nao_encontrados": nao_encontrados,
    }


@router.post("/remessa/itau-planilha-salarios")
def compat_gerar_planilha_itau_salarios(
    req: RemessaMultibancoRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Gera planilha Excel (.xlsx) no layout oficial Itaú BBA 'Salários e RH - inclusão de pagamento por arquivo' (7 colunas A-G, sem cabeçalho)."""
    import openpyxl

    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    candidatos = _carregar_candidatos_remessa(
        db, ctx.tenant_id, emp.id, req.data_pagamento, req.todos_pendentes, req.titulo_ids
    )
    finalidade_fixa = req.finalidade_itau if (req.finalidade_itau and 1 <= int(req.finalidade_itau) <= 14) else None
    dt_pgto = (req.data_pagamento or date.today().isoformat())[:10]

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Salarios"

    qtd_linhas = 0
    total_valor = 0.0
    for c in candidatos:
        conta_info = parse_dados_conta_bancaria(c.get("dados_banco") or "", banco_padrao="341")
        if not conta_info or conta_info.get("banco") != "341":
            continue
        val_num = round(float(c.get("valor_liquido") or c.get("valor_bruto") or 0), 2)
        if val_num <= 0:
            continue

        ag = re.sub(r"\D", "", conta_info["agencia"]).zfill(4)[-4:]
        cc = re.sub(r"\D", "", conta_info["conta"]).zfill(5)[-5:]
        dac = (re.sub(r"[^0-9Xx]", "", conta_info["dac"]) or "0")[0].upper()
        nome = re.sub(r"\s+", " ", str(c.get("fornecedor") or "")).strip()[:60]
        cpf = limpar_documento(c.get("favorecido_doc") or "").zfill(11)[-11:]
        fin_linha = finalidade_fixa if finalidade_fixa is not None else int(c.get("finalidade_itau_auto") or 14)

        qtd_linhas += 1
        total_valor = round(total_valor + val_num, 2)
        ws.append([ag, cc, dac, nome, cpf, int(fin_linha), val_num])
        r = qtd_linhas
        ws.cell(row=r, column=1).number_format = "@"
        ws.cell(row=r, column=2).number_format = "@"
        ws.cell(row=r, column=3).number_format = "@"
        ws.cell(row=r, column=5).number_format = "@"
        ws.cell(row=r, column=6).number_format = "0"
        ws.cell(row=r, column=7).number_format = "0.00"

    if qtd_linhas == 0:
        raise HTTPException(
            status_code=400,
            detail="Nenhum colaborador com agência/conta bancária encontrada para gerar a planilha Itaú Salários.",
        )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    nome_arquivo = f"ItauSalarios_{dt_pgto[8:10]}{dt_pgto[5:7]}.xlsx"
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_PLANILHA_ITAU_SALARIOS",
        "titulos",
        nome_arquivo,
        dados_depois={"qtd": qtd_linhas, "total": total_valor, "finalidade": finalidade_fixa or "AUTO"},
        ip=extrair_ip(request),
    )
    db.commit()
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/fornecedores/importar-favorecidos-itau")
async def compat_importar_favorecidos_itau(
    request: Request,
    file: UploadFile = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    import csv
    import zipfile
    import xml.etree.ElementTree as ET
    from html.parser import HTMLParser

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail="Arquivo vazio.")

    def _ler_linhas_tabular(raw_bytes: bytes) -> list[list[str]]:
        if raw_bytes[:4] == b"\xd0\xcf\x11\xe0":
            try:
                import xlrd
                wb = xlrd.open_workbook(file_contents=raw_bytes)
                sh = wb.sheet_by_index(0)
                return [
                    [str(sh.cell_value(r, c)).strip() for c in range(sh.ncols)]
                    for r in range(sh.nrows)
                ]
            except Exception as e_xls:
                raise HTTPException(
                    status_code=422,
                    detail=f"Não foi possível ler o .xls binário ({e_xls}). Abra no Excel e salve como .xlsx ou .csv.",
                )
        # 1. XLSX (ZIP OOXML) usando apenas stdlib
        if raw_bytes[:2] == b"PK":
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    shared: list[str] = []
                    if "xl/sharedStrings.xml" in zf.namelist():
                        root_ss = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                        for si in root_ss.iter():
                            if si.tag.endswith("}si") or si.tag == "si":
                                txt = "".join(t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t")
                                shared.append(txt)
                    sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
                    if sheet_names:
                        root_sh = ET.fromstring(zf.read(sheet_names[0]))
                        rows_out: list[list[str]] = []
                        for row_el in root_sh.iter():
                            if row_el.tag.endswith("}row") or row_el.tag == "row":
                                row_vals: list[str] = []
                                for c_el in row_el:
                                    t_attr = c_el.attrib.get("t", "")
                                    v_txt = ""
                                    for ch in c_el.iter():
                                        if (ch.tag.endswith("}v") or ch.tag == "v" or ch.tag.endswith("}t") or ch.tag == "t") and ch.text:
                                            v_txt += ch.text
                                    if t_attr == "s" and v_txt.isdigit() and int(v_txt) < len(shared):
                                        v_txt = shared[int(v_txt)]
                                    row_vals.append(v_txt.strip())
                                if any(row_vals):
                                    rows_out.append(row_vals)
                        if rows_out:
                            return rows_out
            except Exception:
                pass

        # Decodifica texto para HTML (.xls) ou CSV/TXT
        texto = None
        for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
            try:
                texto = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if texto is None:
            texto = raw_bytes.decode("latin-1", errors="replace")

        # 2. XLS em formato HTML (comum no Itaú)
        if "<table" in texto.lower() and "<tr" in texto.lower():
            class _TblParser(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.rows: list[list[str]] = []
                    self.cur_row: list[str] = []
                    self.cur_cell: list[str] = []
                    self.in_cell = False

                def handle_starttag(self, tag, attrs):
                    if tag in ("tr",):
                        self.cur_row = []
                    elif tag in ("td", "th"):
                        self.in_cell = True
                        self.cur_cell = []

                def handle_endtag(self, tag):
                    if tag in ("td", "th") and self.in_cell:
                        self.cur_row.append("".join(self.cur_cell).strip())
                        self.in_cell = False
                    elif tag == "tr" and self.cur_row:
                        self.rows.append(self.cur_row)

                def handle_data(self, data):
                    if self.in_cell:
                        self.cur_cell.append(data)

            p = _TblParser()
            p.feed(texto)
            if p.rows:
                return p.rows

        # 3. CSV / TXT
        linhas_txt = [ln for ln in texto.splitlines() if ln.strip()]
        delim = ";" if any(ln.count(";") > ln.count(",") for ln in linhas_txt[:15]) else ","
        return list(csv.reader(linhas_txt, delimiter=delim))

    def _extrair_registros_pdf_itau(pdf_bytes: bytes) -> list[dict[str, str]]:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        texto_pdf = "\n".join((pg.extract_text() or "") for pg in reader.pages)
        regs_pdf: list[dict[str, str]] = []
        pat_ag_cc = re.compile(
            r"(?:ag(?:[êe]ncia)?\s*[:\-]?\s*(\d{3,5})\s*[/\-|\s]*(?:c/c|cc|conta)\s*[:\-]?\s*(\d{4,12}\s*[-]?\s*[0-9Xx]?)|(\d{4})\s*/\s*(\d{4,12}-[0-9Xx]))",
            re.IGNORECASE,
        )
        pat_cpf = re.compile(r"\b(\d{3}\.?\d{3}\.?\d{3}-?\d{2})\b")
        for ln in texto_pdf.splitlines():
            ln_clean = " ".join(ln.split())
            if not ln_clean:
                continue
            m_ag = pat_ag_cc.search(ln_clean)
            if not m_ag:
                continue
            ag_val = m_ag.group(1) or m_ag.group(3) or ""
            cc_val = (m_ag.group(2) or m_ag.group(4) or "").replace(" ", "")
            if not ag_val or not cc_val:
                continue
            dados_conta = f"ag: {ag_val.zfill(4)} c/c: {cc_val}"
            m_cpf = pat_cpf.search(ln_clean)
            cpf_val = limpar_documento(m_cpf.group(1)) if m_cpf else ""
            # Extrai nome antes do CPF ou antes da agência
            corte_idx = m_cpf.start() if m_cpf else m_ag.start()
            nome_raw = ln_clean[:corte_idx].strip(" -|:\t0123456789")
            if len(nome_raw) >= 3:
                regs_pdf.append({
                    "nome do funcionário": nome_raw[:120],
                    "cpf": cpf_val,
                    "dados da conta": dados_conta,
                })
        return regs_pdf

    def _extrair_registros_arquivo(raw_bytes: bytes, nome_arq: str = "") -> list[dict[str, str]]:
        # ZIP (que não seja XLSX)
        if raw_bytes[:2] == b"PK":
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    nomes = zf.namelist()
                    if "xl/workbook.xml" not in nomes and not any(n.startswith("xl/worksheets/") for n in nomes):
                        acum: list[dict[str, str]] = []
                        for n in nomes:
                            nl = n.lower()
                            if n.endswith("/") or "__macosx" in nl:
                                continue
                            if nl.endswith((".csv", ".txt", ".xls", ".xlsx", ".pdf")):
                                sub_bytes = zf.read(n)
                                acum.extend(_extrair_registros_arquivo(sub_bytes, n))
                        return acum
            except zipfile.BadZipFile:
                pass

        # PDF
        if raw_bytes[:4] == b"%PDF" or nome_arq.lower().endswith(".pdf"):
            return _extrair_registros_pdf_itau(raw_bytes)

        # Planilha / CSV / TXT / HTML XLS
        rows_tab = _ler_linhas_tabular(raw_bytes)
        idx_hdr = None
        hdrs_norm: list[str] = []
        for i, r in enumerate(rows_tab):
            low_cells = [c.strip().lower() for c in r]
            joined = " ".join(low_cells)
            if ("nome do funcion" in joined or "favorecido" in joined or "nome" in low_cells) and (
                "dados da conta" in joined or "conta" in joined
            ):
                idx_hdr = i
                hdrs_norm = low_cells
                break
        if idx_hdr is None:
            # Suporta CSV/TXT sem cabeçalho no formato: Agencia,Conta,DAC,Nome,CPF (ex.: 334.0,81270.0,8.0,Nome,922.082.905-34)
            regs_sem_hdr: list[dict[str, str]] = []
            for r in rows_tab:
                if len(r) < 4:
                    continue
                ag_raw = re.sub(r"\.0+$", "", r[0].strip())
                cc_raw = re.sub(r"\.0+$", "", r[1].strip())
                if not ag_raw.isdigit() or not cc_raw.isdigit():
                    continue
                if len(r) >= 5:
                    dac_raw = re.sub(r"\.0+$", "", r[2].strip())
                    nome_raw = r[3].strip()
                    cpf_raw = r[4].strip()
                    cc_fmt = f"{cc_raw}-{dac_raw}" if dac_raw else cc_raw
                else:
                    nome_raw = r[2].strip()
                    cpf_raw = r[3].strip()
                    cc_fmt = cc_raw
                if len(nome_raw) >= 3:
                    regs_sem_hdr.append({
                        "nome do funcionário": nome_raw[:120],
                        "cpf": cpf_raw,
                        "dados da conta": f"ag: {ag_raw.zfill(4)} c/c: {cc_fmt}",
                    })
            return regs_sem_hdr
        out_regs: list[dict[str, str]] = []
        for r in rows_tab[idx_hdr + 1:]:
            norm_row = {hdrs_norm[j]: (r[j].strip() if j < len(r) else "") for j in range(len(hdrs_norm))}
            out_regs.append(norm_row)
        return out_regs

    registros = _extrair_registros_arquivo(raw, file.filename or "")
    if not registros:
        eh_pdf_ou_zip = raw[:4] == b"%PDF" or (raw[:2] == b"PK" and (file.filename or "").lower().endswith(".zip"))
        msg_detalhe = (
            "Nenhum funcionário com Agência/Conta (ag/cc) encontrado neste PDF/ZIP. "
            "Exporte a lista de Favorecidos/Funcionários do Itaú Empresas (CSV, XLS, XLSX, ZIP ou PDF com Agência e Conta)."
            if eh_pdf_ou_zip
            else "Cabeçalho 'nome do funcionário, CPF, dados da conta' não encontrado no arquivo (use CSV, TXT, XLS, XLSX, PDF ou ZIP do Itaú)."
        )
        raise HTTPException(status_code=422, detail=msg_detalhe)

    importados = 0
    atualizados = 0
    titulos_vinculados = 0

    for norm_row in registros:
        nome = (
            norm_row.get("nome do funcionário")
            or norm_row.get("nome do funcionario")
            or norm_row.get("favorecido")
            or ""
        ).strip()
        cpf = limpar_documento(norm_row.get("cpf") or norm_row.get("cpf/cnpj") or "")
        dados_conta = norm_row.get("dados da conta") or ""
        if not nome or not dados_conta:
            continue

        forn = None
        if cpf:
            forn = (
                db.query(Fornecedor)
                .filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.cnpj_cpf == cpf)
                .first()
            )
        if not forn:
            forn = (
                db.query(Fornecedor)
                .filter(Fornecedor.tenant_id == ctx.tenant_id, func.lower(Fornecedor.razao_social) == nome.lower())
                .first()
            )

        filial_colab = resolver_filial_colaborador(nome, fallback="")
        if forn:
            forn.tipo = "COLABORADOR"
            forn.dados_banco = dados_conta[:120]
            if not forn.forma_pgto_padrao:
                forn.forma_pgto_padrao = "FOLHA ITAÚ (C/C)"
            if filial_colab and not forn.categoria_padrao:
                forn.categoria_padrao = filial_colab[:100]
            if cpf and not forn.cnpj_cpf:
                forn.cnpj_cpf = cpf
            atualizados += 1
        else:
            forn = Fornecedor(
                tenant_id=ctx.tenant_id,
                razao_social=nome.upper()[:200],
                nome_fantasia=nome.upper()[:200],
                cnpj_cpf=cpf or None,
                tipo="COLABORADOR",
                forma_pgto_padrao="FOLHA ITAÚ (C/C)",
                categoria_padrao=(filial_colab[:100] if filial_colab else None),
                dados_banco=dados_conta[:120],
                ativo=True,
            )
            db.add(forn)
            db.flush()
            importados += 1

        # Vincula títulos em aberto do colaborador que ainda estejam sem fornecedor_id ou CPF
        tits = (
            db.query(Titulo)
            .filter(
                Titulo.tenant_id == ctx.tenant_id,
                Titulo.conciliado.is_(False),
                func.lower(Titulo.favorecido_nome) == nome.lower(),
            )
            .all()
        )
        for t in tits:
            if not t.fornecedor_id:
                t.fornecedor_id = forn.id
            if cpf and not t.favorecido_doc:
                t.favorecido_doc = cpf
            titulos_vinculados += 1

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "IMPORTAR_FAVORECIDOS_ITAU",
        "fornecedores",
        file.filename or "itau_funcionarios.csv",
        dados_depois={"importados": importados, "atualizados": atualizados, "titulos_vinculados": titulos_vinculados},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "importados": importados,
        "atualizados": atualizados,
        "titulos_vinculados": titulos_vinculados,
    }

