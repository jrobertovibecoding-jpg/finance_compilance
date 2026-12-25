"""Ponte de compatibilidade ERP v2 — Core Contas a Pagar + montagem dos serviços de domínio (Onda 3)."""

from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import io
import re
from typing import Any, List, Optional, Union
import unicodedata

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ...core import config
from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...core.itau_sispag import filtrar_titulos_cnab_validos, gerar_cnab240_sispag_itau
from ...core.security import gerar_hash_senha, verificar_senha
from ...core.validators import limpar_documento, validar_documento
from ...db.models import (
    CentroCusto,
    ContaBancaria,
    DespesaRecorrente,
    DocumentoAnexo,
    Empresa,
    Fornecedor,
    PlanoConta,
    Titulo,
    TituloImposto,
    TituloItem,
    TituloRateio,
)
from ...db.session import get_db
from .auth_workspaces import LoginV2Request, login_v2
from .deps import extrair_ip, garantir_seed_plano_contas_padrao, registrar_audit_v2, slugify, to_dec

from ...services.compat_common import (
    MAX_OFX_BYTES,
    _RUBRICA_PLANO_FALLBACK,
    _TIPOS_DOC_FISCAL_UNICOS,
    _checar_duplicidade_documento,
    _norm_nome_forn,
    _norm_rubrica_key,
    _obter_ou_criar_conta_ofx,
    _parse_date,
    _ratear_cents_titulos,
    _resolver_empresa_padrao,
    _resolver_plano_e_ccusto,
    _reverter_previsoes_por_titulos,
    _rotulo_categoria_rateio,
    _strip_ref_id,
    _to_cents,
    _upsert_fornecedor_v2,
)
from ...services import (
    anexos_service,
    conciliacao_service,
    pessoal_dp_service,
    previsoes_adiantamentos_service,
    remessa_service,
)
# Re-exports de compatibilidade para testes existentes
from ...services.remessa_service import (
    _buscar_forn_colaborador,
    _carregar_candidatos_remessa,
    _indexar_fornecedores,
)

router = APIRouter(tags=["JR FinCloud v2 - Ponte Compatibilidade ERP"])
router.include_router(previsoes_adiantamentos_service.router)
router.include_router(conciliacao_service.router)
router.include_router(anexos_service.router)
router.include_router(remessa_service.router)
router.include_router(pessoal_dp_service.router)

class AlterarSenhaV2Request(BaseModel):
    senha_atual: str
    nova_senha: str


class FornecedorCompatRequest(BaseModel):
    id: Optional[str] = None
    razao_social: str
    nome_fantasia: Optional[str] = ""
    cnpj_cpf: Optional[str] = ""
    tipo: Optional[str] = "FORNECEDOR"
    categoria: Optional[str] = ""
    ccusto: Optional[str] = ""
    responsavel: Optional[str] = ""
    forma_pgto: Optional[str] = ""
    pix_chave: Optional[str] = ""
    dados_banco: Optional[str] = ""
    cod_operacao: Optional[str] = ""
    cnae: Optional[str] = ""
    item_lc116: Optional[str] = ""
    optante_simples: Optional[bool] = False
    regime_tributario: Optional[str] = None
    ativo: Optional[int] = 1


class ImpostoCompatItem(BaseModel):
    tipo: str
    aliquota: Optional[float] = 0.0
    valor: float
    dt_venc_imp: Optional[str] = None
    historico: Optional[str] = None


class ItemNFCompatItem(BaseModel):
    numero_item: Optional[int] = 1
    codigo_produto: Optional[str] = ""
    descricao: str
    ncm: Optional[str] = ""
    cfop: Optional[str] = ""
    unidade: Optional[str] = "UN"
    quantidade: float = 1.0
    valor_unitario: float = 0.0
    valor_total: float = 0.0


class ParcelaCompatItem(BaseModel):
    numero: Optional[str] = ""
    vencimento: str
    valor: float
    linha_dig: Optional[str] = ""
    forma_pgto: Optional[str] = ""


class RateioCompatItem(BaseModel):
    loja: Optional[str] = ""
    categoria: Optional[str] = ""
    rubrica: Optional[str] = ""
    valor: float = 0.0
    percentual: Optional[float] = 0.0
    observacao: Optional[str] = ""


class DocumentoCompatEntrada(BaseModel):
    tipo_doc: str = Field(..., description="NFSE, NFE, RECIBO, CONTRATO, FATURA, DESPESA_INTERNA")
    numero_doc: str
    favorecido: str
    cnpj: str
    data_emissao: str
    data_entrada: Optional[str] = None
    vencimento: str
    valor_bruto: float
    historico: Optional[str] = ""
    descricao: Optional[str] = ""
    ccusto: Optional[str] = "Geral"
    categoria_dre: Optional[str] = None
    solicitante: Optional[str] = ""
    contrato: Optional[str] = ""
    forma_pgto: Optional[str] = "PIX"
    pix_chave: Optional[str] = ""
    dados_banco: Optional[str] = ""
    linha_dig: Optional[str] = ""
    cod_operacao: Optional[str] = "1.933 - Aquisição de serviço tributado pelo ISSQN"
    cnae: Optional[str] = ""
    item_lc116: Optional[str] = ""
    impostos: Optional[List[ImpostoCompatItem]] = []
    itens: Optional[List[ItemNFCompatItem]] = []
    parcelas: Optional[List[ParcelaCompatItem]] = []
    modo_retencao_parcelas: Optional[str] = "PROPORCIONAL"
    rateios: Optional[List[RateioCompatItem]] = []
    forcar_duplicidade: Optional[bool] = False


class TituloCompatEdicao(BaseModel):
    numero_doc: Optional[str] = None
    tipo_doc: Optional[str] = None
    favorecido: Optional[str] = None
    cnpj: Optional[str] = None
    cod_operacao: Optional[str] = None
    cnae: Optional[str] = None
    item_lc116: Optional[str] = None
    categoria: Optional[str] = None
    descricao: Optional[str] = None
    historico: Optional[str] = None
    ccusto: Optional[str] = None
    solicitante: Optional[str] = None
    vencimento: Optional[str] = None
    data_emissao: Optional[str] = None
    valor: Optional[float] = None
    forma_pgto: Optional[str] = None
    linha_dig: Optional[str] = None
    pix_chave: Optional[str] = None
    dados_banco: Optional[str] = None
    impostos: Optional[List[ImpostoCompatItem]] = None


@router.post("/auth/login")
def compat_login(
    req: LoginV2Request,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    res = login_v2(req=req, request=request, response=response, db=db)
    usuario = dict(res.get("usuario") or {})
    usuario["perfil"] = res.get("role")
    usuario["role"] = res.get("role")
    if res.get("tenant"):
        usuario["tenant_id"] = res["tenant"]["id"]
    res["usuario"] = usuario
    return res


@router.get("/auth/me")
def compat_me(ctx: TenantContext = Depends(get_tenant_context)):
    return {
        "success": True,
        "usuario": {
            "id": ctx.usuario.id,
            "nome": ctx.usuario.nome,
            "email": ctx.usuario.email,
            "perfil": ctx.role,
            "role": ctx.role,
            "tenant_id": ctx.tenant_id,
        },
    }


@router.post("/auth/alterar-senha")
def compat_alterar_senha(
    dados: AlterarSenhaV2Request,
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    if len(dados.nova_senha or "") < 8:
        raise HTTPException(status_code=400, detail="A nova senha deve ter no mínimo 8 caracteres.")
    if not verificar_senha(dados.senha_atual, ctx.usuario.senha_hash):
        raise HTTPException(status_code=400, detail="Senha atual incorreta.")

    ctx.usuario.senha_hash = gerar_hash_senha(dados.nova_senha)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SENHA_ALTERADA_V2",
        "usuarios",
        ctx.usuario.id,
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "message": "Senha alterada com sucesso!"}


@router.get("/fornecedores")
def compat_listar_fornecedores(
    busca: Optional[str] = Query(None),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    q = db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.ativo.is_(True))
    if busca and busca.strip():
        termo = f"%{busca.strip()}%"
        q = q.filter(
            or_(
                Fornecedor.razao_social.ilike(termo),
                Fornecedor.nome_fantasia.ilike(termo),
                Fornecedor.cnpj_cpf.ilike(termo),
            )
        )
    itens = q.order_by(Fornecedor.razao_social.asc()).all()
    return {
        "success": True,
        "total": len(itens),
        "fornecedores": [
            {
                "id": f.id,
                "razao_social": f.razao_social,
                "nome_fantasia": f.nome_fantasia or f.razao_social,
                "cnpj_cpf": f.cnpj_cpf or "",
                "tipo": f.tipo,
                "filial": (f.categoria_padrao or "") if (f.categoria_padrao or "").startswith(("Boah -", "Solar -")) else "",
                "categoria": "" if (f.tipo == "COLABORADOR" and (f.categoria_padrao or "").startswith(("Boah -", "Solar -"))) else (f.categoria_padrao or ""),
                "ccusto": "",
                "responsavel": "",
                "forma_pgto": f.forma_pgto_padrao or "",
                "pix_chave": f.pix_chave or "",
                "dados_banco": f.dados_banco or "",
                "cod_operacao": f.cod_operacao or "",
                "cnae": f.cnae or "",
                "item_lc116": f.item_lc116 or "",
                "optante_simples": f.optante_simples,
                "regime_tributario": f.regime_tributario,
                "ativo": 1 if f.ativo else 0,
            }
            for f in itens
        ],
    }


@router.post("/fornecedores")
def compat_salvar_fornecedor(
    f: FornecedorCompatRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not (f.razao_social or "").strip():
        raise HTTPException(status_code=400, detail="Razão Social é obrigatória.")

    forn = _upsert_fornecedor_v2(
        db=db,
        tenant_id=ctx.tenant_id,
        razao_social=f.razao_social,
        nome_fantasia=f.nome_fantasia,
        cnpj_cpf=f.cnpj_cpf,
        tipo=f.tipo or "FORNECEDOR",
        categoria=f.categoria,
        forma_pgto=f.forma_pgto,
        pix_chave=f.pix_chave,
        dados_banco=f.dados_banco,
        cod_operacao=f.cod_operacao,
        cnae=f.cnae,
        item_lc116=f.item_lc116,
        optante_simples=f.optante_simples,
        regime_tributario=f.regime_tributario,
    )
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "SALVAR_FORNECEDOR_ERP",
        "fornecedores",
        forn.id,
        dados_depois={"razao_social": forn.razao_social, "cnpj_cpf": forn.cnpj_cpf},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": forn.id}


@router.get("/fornecedores/memoria")
def compat_memoria_fornecedor(
    cnpj: Optional[str] = Query(None),
    nome: Optional[str] = Query(None),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    """Retorna a classificação aprendida do último lançamento do fornecedor (Centro de Custo,
    Plano de Contas, Forma de Pagamento e Chave PIX) para auto-preenchimento no lançamento."""
    cnpj_dig = limpar_documento(cnpj or "")
    nome_clean = (nome or "").strip()
    if not cnpj_dig and len(nome_clean) < 3:
        return {"encontrado": False}

    q = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "PAGAR")
    if cnpj_dig:
        q = q.filter(Titulo.favorecido_doc == cnpj_dig)
    else:
        q = q.filter(Titulo.favorecido_nome.ilike(f"%{nome_clean}%"))

    ultimo = q.order_by(Titulo.criado_em.desc()).first()
    forn = (
        db.query(Fornecedor).filter(Fornecedor.tenant_id == ctx.tenant_id, Fornecedor.cnpj_cpf == cnpj_dig).first()
        if cnpj_dig
        else None
    )
    if not ultimo and not forn:
        return {"encontrado": False}

    cc_nome = ""
    if ultimo and ultimo.centro_custo_id:
        cc = (
            db.query(CentroCusto)
            .filter(CentroCusto.id == ultimo.centro_custo_id, CentroCusto.tenant_id == ctx.tenant_id)
            .first()
        )
        if cc:
            cc_nome = cc.nome
    pc_nome = ""
    categoria_dre_mem = ""
    if ultimo and ultimo.plano_conta_id:
        pc = (
            db.query(PlanoConta)
            .filter(PlanoConta.id == ultimo.plano_conta_id, PlanoConta.tenant_id == ctx.tenant_id)
            .first()
        )
        if pc:
            pc_nome = f"{pc.codigo} - {pc.nome}" if pc.codigo and not pc.nome.startswith(str(pc.codigo)) else pc.nome
            from ...core import dre_engine
            cls_mem = dre_engine.classificar_conta_dre(
                codigo=pc.codigo,
                nome_conta=pc.nome,
                dre_grupo_db=pc.dre_grupo,
            )
            categoria_dre_mem = cls_mem.get("secao") or ""

    return {
        "encontrado": True,
        "favorecido": (forn.razao_social if forn else None) or (ultimo.favorecido_nome if ultimo else ""),
        "ccusto": cc_nome,
        "plano_conta": pc_nome,
        "categoria_dre": categoria_dre_mem,
        "forma_pgto": (ultimo.forma_pgto if ultimo else "") or "PIX",
        "pix_chave": (forn.pix_chave if forn and forn.pix_chave else None) or (ultimo.pix_chave if ultimo else "") or "",
        "qtd_historico": q.count(),
    }


@router.get("/titulos")
def compat_listar_titulos(
    status: Optional[str] = Query(None),
    filtro_data: Optional[str] = Query(None),
    busca: Optional[str] = Query(None),
    limit: Optional[int] = Query(None, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    hoje_date = date.today()
    semana_date = hoje_date + timedelta(days=7)
    mes_atual_str = hoje_date.strftime("%Y-%m")

    q_tit = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.tipo_movimento == "PAGAR")
        .order_by(Titulo.dt_vencimento.asc())
    )
    if offset > 0:
        q_tit = q_tit.offset(offset)
    if limit is not None:
        q_tit = q_tit.limit(limit)
    titulos_db = q_tit.all()
    tit_ids = [t.id for t in titulos_db]

    impostos_map: dict[str, list[TituloImposto]] = {}
    itens_map: dict[str, list[TituloItem]] = {}
    rateios_map: dict[str, list[TituloRateio]] = {}
    anexos_count: dict[str, int] = {}
    primeiro_anexo_map: dict[str, tuple[str, str]] = {}
    if tit_ids:
        for imp in (
            db.query(TituloImposto)
            .filter(TituloImposto.tenant_id == ctx.tenant_id, TituloImposto.titulo_id.in_(tit_ids))
            .all()
        ):
            impostos_map.setdefault(imp.titulo_id, []).append(imp)
        for it in (
            db.query(TituloItem)
            .filter(TituloItem.tenant_id == ctx.tenant_id, TituloItem.titulo_id.in_(tit_ids))
            .order_by(TituloItem.numero_item.asc())
            .all()
        ):
            itens_map.setdefault(it.titulo_id, []).append(it)
        for rat in (
            db.query(TituloRateio)
            .filter(TituloRateio.tenant_id == ctx.tenant_id, TituloRateio.titulo_id.in_(tit_ids))
            .order_by(TituloRateio.id.asc())
            .all()
        ):
            rateios_map.setdefault(rat.titulo_id, []).append(rat)
        # Consulta única de anexos para contagem + anexo de exibição (elimina query duplicada)
        for ax in (
            db.query(DocumentoAnexo.id, DocumentoAnexo.entidade_id, DocumentoAnexo.nome_original)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO",
                DocumentoAnexo.entidade_id.in_(tit_ids),
            )
            .order_by(DocumentoAnexo.criado_em.asc())
            .all()
        ):
            anexos_count[ax.entidade_id] = anexos_count.get(ax.entidade_id, 0) + 1
            primeiro_anexo_map[ax.entidade_id] = (ax.id, ax.nome_original)

    colab_item_ids = [
        it.id
        for lista_it in itens_map.values()
        for it in lista_it
        if str(it.unidade or "").upper() == "FOLHA_COLAB"
    ]
    comprovante_colab_map: dict[str, tuple[str, str]] = {}
    if colab_item_ids:
        for ax in (
            db.query(DocumentoAnexo.id, DocumentoAnexo.entidade_id, DocumentoAnexo.nome_original)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO_COLAB",
                DocumentoAnexo.entidade_id.in_(colab_item_ids),
            )
            .order_by(DocumentoAnexo.criado_em.asc())
            .all()
        ):
            comprovante_colab_map[ax.entidade_id] = (ax.id, ax.nome_original)

    garantir_seed_plano_contas_padrao(db, ctx.tenant_id)
    cc_map = {
        c.id: c.nome
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    }
    planos_db = db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()

    def _fmt_pc(p: PlanoConta) -> str:
        cod = str(p.codigo or "").strip()
        nom = str(p.nome or "").strip()
        if not cod:
            return nom
        if nom.startswith(f"{cod} -") or nom.startswith(f"{cod}-") or nom == cod:
            return nom
        return f"{cod} - {nom}"

    pc_map = {p.id: _fmt_pc(p) for p in planos_db}
    pc_by_code = {str(p.codigo).strip(): _fmt_pc(p) for p in planos_db}

    saida = []
    for t in titulos_db:
        is_pago = bool(t.conciliado) or t.status in ("PAGO", "CONCILIADO")
        n_status = "CONCILIADO" if is_pago else "PENDENTE"
        n_situacao = "BAIXADO" if is_pago else "ABERTO"
        cc_label = pc_map.get(t.plano_conta_id or "") or cc_map.get(t.centro_custo_id or "") or "Geral"
        rats_t = rateios_map.get(t.id, [])
        itens_t = itens_map.get(t.id, [])
        itens_colab_t = [it for it in itens_t if str(it.unidade or "").upper() == "FOLHA_COLAB"]
        fav_exibir = t.favorecido_nome
        if (t.tipo_documento or "").upper() == "FOLHA_LOTE" and len(itens_colab_t) >= 2:
            fav_norm = _norm_nome_forn(fav_exibir or "")
            nomes_col = {_norm_nome_forn(it.descricao or "") for it in itens_colab_t if (it.descricao or "").strip()}
            eh_op_ext = any(op in (fav_exibir or "").upper() for op in ("TICKET", "SALVADOR", "TRANSCARD", "METROPASSE", "CAIXA", "FGTS", "INSS", "DARF", "SIND", "SST", "RIOMED"))
            if not eh_op_ext and fav_norm and fav_norm in nomes_col:
                desc_base = (t.descricao or "").split("•")[0].split("|")[0].strip()
                fav_exibir = desc_base or f"Lote Multi-Beneficiários ({len(itens_colab_t)} ganhadores)"

        saida.append({
            "id": f"NOTA_{t.id}",
            "db_id": t.id,
            "v2_id": t.id,
            "empresa_id": t.empresa_id,
            "centro_custo_id": t.centro_custo_id,
            "plano_conta_id": t.plano_conta_id,
            "rateios_count": len(rats_t),
            "rateios": [
                {
                    "id": r.id,
                    "centro_custo_id": r.centro_custo_id,
                    "plano_conta_id": r.plano_conta_id,
                    "loja": cc_map.get(r.centro_custo_id or "") or "",
                    "categoria": _rotulo_categoria_rateio(r, pc_map, pc_by_code, cc_map, cc_label),
                    "rubrica": r.rubrica or "",
                    "valor": float(to_dec(r.valor)),
                    "percentual": float(r.percentual or 0),
                    "observacao": r.observacao or "",
                }
                for r in rats_t
            ],
            "anexos_count": anexos_count.get(t.id, 0),
            "primeiro_anexo_id": (primeiro_anexo_map.get(t.id) or ("", ""))[0],
            "primeiro_anexo_nome": (primeiro_anexo_map.get(t.id) or ("", ""))[1],
            "origem": "NOTA",
            "tipo": "FORNECEDOR",
            "tipo_doc": t.tipo_documento or "NFSE",
            "numero_doc": t.numero_documento or t.numero_tx,
            "cod_operacao": t.cod_operacao or "1.933 - Aquisição de serviço tributado pelo ISSQN",
            "cnae": t.cnae or "",
            "item_lc116": t.item_lc116 or "",
            "favorecido": fav_exibir,
            "cnpj": t.favorecido_doc or "",
            "vencimento": t.dt_vencimento.isoformat(),
            "valor": float(to_dec(t.valor_liquido)),
            "valor_bruto": float(to_dec(t.valor_bruto)),
            "total_retencoes": float(sum((to_dec(im.valor) for im in impostos_map.get(t.id, [])), Decimal("0.00"))),
            "impostos": [
                {
                    "id": im.id,
                    "tipo": im.tipo,
                    "aliquota": float(im.aliquota or 0),
                    "valor": float(to_dec(im.valor)),
                    "dt_venc_imp": im.dt_vencimento.isoformat() if im.dt_vencimento else t.dt_vencimento.isoformat(),
                    "status": im.status or "PENDENTE",
                }
                for im in impostos_map.get(t.id, [])
            ],
            "historico": t.observacao or "",
            "descricao": t.descricao or "",
            "ccusto": cc_label,
            "solicitante": t.solicitante or "",
            "forma_pgto": t.forma_pgto or "PIX",
            "linha_dig": t.cod_barras or "",
            "pix_chave": t.pix_chave or "",
            "status": n_status,
            "status_aprovacao": t.status,
            "situacao": n_situacao,
            "conciliada": is_pago,
            "data_baixa": t.dt_pagamento.isoformat() if t.dt_pagamento else None,
            "exportado_microvix_em": t.exportado_microvix_em.isoformat() if getattr(t, "exportado_microvix_em", None) else None,
            "loteId": t.numero_tx,
            "valor_pago": float(to_dec(t.valor_pago)) if t.valor_pago else 0.0,
            "juros_multa": float(to_dec(t.juros_multa)),
            "desconto": float(to_dec(t.desconto)),
            "data_emissao": t.dt_emissao.isoformat() if t.dt_emissao else None,
            "itens": [
                {
                    "id": it.id,
                    "numero_item": it.numero_item,
                    "codigo": it.codigo_produto or "",
                    "descricao": it.descricao,
                    "ncm": it.ncm or "",
                    "cfop": it.cfop or "",
                    "unidade": it.unidade or "UN",
                    "quantidade": float(it.quantidade or 0),
                    "valor_unitario": float(it.valor_unitario or 0),
                    "valor_total": float(it.valor_total or 0),
                    "comprovante_id": (comprovante_colab_map.get(it.id) or ("", ""))[0],
                    "comprovante_nome": (comprovante_colab_map.get(it.id) or ("", ""))[1],
                }
                for it in itens_map.get(t.id, [])
            ],
        })

        for imp in impostos_map.get(t.id, []):
            venc_imp = imp.dt_vencimento or t.dt_vencimento
            imp_pago = imp.status in ("PAGO", "CONCILIADO")
            saida.append({
                "id": f"IMP_{imp.id}",
                "db_id": imp.id,
                "v2_id": imp.id,
                "nota_pai_id": t.id,
                "origem": "IMPOSTO",
                "tipo": f"IMPOSTO_{imp.tipo}",
                "tipo_doc": "GUIA_TRIBUTO",
                "numero_doc": t.numero_documento or t.numero_tx,
                "favorecido": f"Guia de Retenção - {imp.tipo} ({t.favorecido_nome})",
                "cnpj": t.favorecido_doc or "",
                "vencimento": venc_imp.isoformat(),
                "valor": float(to_dec(imp.valor)),
                "valor_bruto": float(to_dec(t.valor_bruto)),
                "historico": f"Vlr. ref. retenção de {imp.tipo} s/ doc {t.numero_documento} de {t.favorecido_nome}",
                "descricao": f"Retenção Tributária {imp.tipo}",
                "ccusto": cc_label,
                "solicitante": t.solicitante or "",
                "forma_pgto": "BOLETO",
                "status": "CONCILIADO" if imp_pago else "PENDENTE",
                "status_aprovacao": imp.status,
                "situacao": "BAIXADO" if imp_pago else "ABERTO",
                "conciliada": imp_pago,
                "loteId": t.numero_tx,
            })

    if status:
        saida = [x for x in saida if x["status"].upper() == status.upper()]
    if filtro_data:
        filtrados = []
        for x in saida:
            vd = _parse_date(x.get("vencimento"))
            if not vd:
                continue
            if filtro_data == "vencidos" and vd < hoje_date and x["status"] == "PENDENTE":
                filtrados.append(x)
            elif filtro_data == "hoje" and vd == hoje_date:
                filtrados.append(x)
            elif filtro_data == "semana" and hoje_date <= vd <= semana_date:
                filtrados.append(x)
            elif filtro_data == "mes" and x["vencimento"][:7] == mes_atual_str:
                filtrados.append(x)
        saida = filtrados
    if busca:
        b_low = busca.lower()
        saida = [
            x
            for x in saida
            if b_low in str(x["favorecido"]).lower() or b_low in str(x["numero_doc"]).lower()
        ]

    saida.sort(key=lambda x: x.get("vencimento") or "9999-99-99")
    return {"success": True, "total": len(saida), "titulos": saida}


@router.post("/gravar-documento")
def compat_gravar_documento(
    doc: DocumentoCompatEntrada,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "SOLICITANTE")),
    db: Session = Depends(get_db),
):
    if doc.cnpj and doc.cnpj.strip() and not validar_documento(doc.cnpj):
        raise HTTPException(status_code=422, detail=f"CNPJ/CPF inválido: {doc.cnpj}")

    if not doc.forcar_duplicidade:
        _checar_duplicidade_documento(db, ctx.tenant_id, doc)

    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    ccusto_obj, plano_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, doc.ccusto)

    cat_dre_in = (doc.categoria_dre or "").strip().upper()
    if cat_dre_in and cat_dre_in != "AUTO":
        _DRE_MAP = {
            "CMV_PRODUCAO": ("12199", "CMV / Produção / Facção", "121 - Custo Variável - Produção"),
            "DEDUCOES_IMPOSTOS": ("22399", "Impostos sobre Vendas / Tributos", "223 - Despesa Variável - Impostos"),
            "VARIAVEIS_VENDAS": ("22299", "Despesas Variáveis com Vendas", "222 - Despesa Variável - Com Vendas"),
            "PESSOAL_FIXO": ("21499", "Pessoal, Folha & Benefícios", "214 - Despesa Fixa - Pessoal"),
            "FIXAS_OPERACIONAIS": ("21199", "Despesas Fixas Operacionais", "211 - Despesa Fixa - Administrativa"),
            "FINANCEIRAS": ("21699", "Despesas Financeiras & Bancárias", "216 - Despesa Fixa - Financeiras"),
            "INVESTIMENTOS": ("22499", "Investimentos / CAPEX", "224 - Despesa Variável - Investimentos"),
            "RETIRADA_SOCIOS": ("22599", "Retirada de Sócios / Dividendos", "225 - Despesa Variável - Retirada de Sócios"),
        }
        if cat_dre_in in _DRE_MAP:
            # Mantém o plano_obj específico (ex: 12111 - Faccionista) se já pertence à mesma seção DRE
            manter_plano_atual = False
            if plano_obj is not None:
                from ...core import dre_engine
                sec_atual = dre_engine.classificar_conta_dre(
                    codigo=plano_obj.codigo,
                    nome_conta=plano_obj.nome,
                    dre_grupo_db=plano_obj.dre_grupo,
                ).get("secao")
                alvo_sec = "FIXAS_OPERACIONAIS" if cat_dre_in == "PESSOAL_FIXO" else cat_dre_in
                if sec_atual == alvo_sec:
                    manter_plano_atual = True
            if not manter_plano_atual:
                cod_dre, nome_dre, grp_dre = _DRE_MAP[cat_dre_in]
                pc_dre = (
                    db.query(PlanoConta)
                    .filter(PlanoConta.tenant_id == ctx.tenant_id, PlanoConta.codigo == cod_dre)
                    .first()
                )
                if not pc_dre:
                    pc_dre = PlanoConta(
                        tenant_id=ctx.tenant_id,
                        codigo=cod_dre,
                        nome=nome_dre,
                        macro_grupo=grp_dre[:100],
                        tipo="DESPESA",
                        dre_grupo=grp_dre[:60],
                    )
                    db.add(pc_dre)
                    db.flush()
                plano_obj = pc_dre

    dados_banco_raw = (doc.dados_banco or "").strip()
    linha_dig_raw = (doc.linha_dig or "").strip()
    pix_titulo = (doc.pix_chave or "").strip()
    if not pix_titulo and (
        dados_banco_raw.startswith("000201")
        or ("PIX" in (doc.forma_pgto or "").upper() and dados_banco_raw)
    ):
        pix_titulo = dados_banco_raw
    if linha_dig_raw.startswith("000201"):
        if not pix_titulo:
            pix_titulo = linha_dig_raw
        linha_dig_raw = ""

    cat_upper_doc = (doc.ccusto or "").upper()
    tipo_doc_up = (doc.tipo_doc or "").strip().upper()
    cat_forn_upsert = None if (tipo_doc_up in ("RECIBO", "DESPESA_INTERNA") and "MUTUO" not in cat_upper_doc) else doc.ccusto
    forn = _upsert_fornecedor_v2(
        db=db,
        tenant_id=ctx.tenant_id,
        razao_social=doc.favorecido,
        cnpj_cpf=doc.cnpj,
        tipo="PRESTADOR" if tipo_doc_up == "NFSE" else "FORNECEDOR",
        categoria=cat_forn_upsert,
        forma_pgto=doc.forma_pgto,
        dados_banco=None if dados_banco_raw.startswith("000201") else doc.dados_banco,
        cod_operacao=doc.cod_operacao,
        cnae=doc.cnae,
        item_lc116=doc.item_lc116,
    )

    bruto = to_dec(doc.valor_bruto)
    if bruto <= Decimal("0.00"):
        raise HTTPException(status_code=422, detail="O valor bruto deve ser maior que zero.")

    impostos_lista = doc.impostos or []
    total_impostos = sum((to_dec(i.valor) for i in impostos_lista), Decimal("0.00"))
    valor_liquido = max(Decimal("0.00"), bruto - total_impostos)

    dt_emissao = _parse_date(doc.data_emissao, date.today()) or date.today()
    dt_venc = _parse_date(doc.vencimento, dt_emissao) or dt_emissao

    parcelas_lista = [p for p in (doc.parcelas or []) if to_dec(p.valor) > Decimal("0.00")]
    itens_lista = doc.itens or []
    lote_tx = f"TX_{datetime.now().strftime('%Y%m%d%H%M%S')}"
    titulos_criados: list[Titulo] = []

    if len(parcelas_lista) > 1:
        total_parc = len(parcelas_lista)
        soma_parcelas = sum((to_dec(p.valor) for p in parcelas_lista), Decimal("0.00"))
        modo_ret = (doc.modo_retencao_parcelas or "PROPORCIONAL").strip().upper()
        if modo_ret not in ("PROPORCIONAL", "PRIMEIRA_PARCELA", "PARCELAS_JA_LIQUIDAS"):
            modo_ret = "PROPORCIONAL"
        # Auto-detecção: se as parcelas já foram informadas pelo valor líquido, evita dupla dedução
        if (
            total_impostos > Decimal("0.00")
            and modo_ret != "PRIMEIRA_PARCELA"
            and abs(soma_parcelas - valor_liquido) <= Decimal("0.05")
            and abs(soma_parcelas - bruto) > Decimal("0.05")
        ):
            modo_ret = "PARCELAS_JA_LIQUIDAS"

        # Rateio exato de cada imposto entre as parcelas (fechando centavos na última)
        impostos_por_parc: list[list[tuple[ImpostoCompatItem, Decimal]]] = [[] for _ in range(total_parc)]
        if modo_ret == "PRIMEIRA_PARCELA":
            for imp in impostos_lista:
                v_imp = to_dec(imp.valor)
                if v_imp > Decimal("0.00"):
                    impostos_por_parc[0].append((imp, v_imp))
        else:
            for imp in impostos_lista:
                v_imp_total = to_dec(imp.valor)
                if v_imp_total <= Decimal("0.00"):
                    continue
                acum_imp = Decimal("0.00")
                for i_p, parc_it in enumerate(parcelas_lista):
                    if i_p == total_parc - 1:
                        v_imp_p = max(Decimal("0.00"), v_imp_total - acum_imp)
                    else:
                        peso = (to_dec(parc_it.valor) / soma_parcelas) if soma_parcelas > Decimal("0.00") else (Decimal("1") / Decimal(total_parc))
                        v_imp_p = (v_imp_total * peso).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        acum_imp += v_imp_p
                    if v_imp_p > Decimal("0.00"):
                        impostos_por_parc[i_p].append((imp, v_imp_p))

        for idx, parc in enumerate(parcelas_lista, start=1):
            v_parc_in = to_dec(parc.valor)
            tot_imp_p = sum((v for _, v in impostos_por_parc[idx - 1]), Decimal("0.00"))
            if modo_ret == "PARCELAS_JA_LIQUIDAS":
                v_parc_liq = v_parc_in
                v_parc_bruto = v_parc_in + tot_imp_p
            elif modo_ret == "PRIMEIRA_PARCELA":
                v_parc_bruto = v_parc_in
                v_parc_liq = max(Decimal("0.00"), v_parc_bruto - total_impostos) if idx == 1 else v_parc_bruto
            else:
                v_parc_bruto = v_parc_in
                v_parc_liq = max(Decimal("0.00"), v_parc_bruto - tot_imp_p)

            dt_venc_parc = _parse_date(parc.vencimento, dt_venc) or dt_venc
            num_doc_parc = f"{doc.numero_doc.strip()} ({idx}/{total_parc})"[:60]
            parc_linha = (parc.linha_dig or (linha_dig_raw if idx == 1 else "") or "").strip()
            t_parc = Titulo(
                tenant_id=ctx.tenant_id,
                empresa_id=emp.id,
                fornecedor_id=forn.id,
                centro_custo_id=ccusto_obj.id if ccusto_obj else None,
                plano_conta_id=plano_obj.id if plano_obj else None,
                tipo_movimento="PAGAR",
                tipo_documento=(doc.tipo_doc or "NFSE").strip().upper()[:30],
                numero_tx=lote_tx,
                numero_documento=num_doc_parc,
                favorecido_nome=doc.favorecido.strip()[:200],
                favorecido_doc=limpar_documento(doc.cnpj) if doc.cnpj else None,
                dt_emissao=dt_emissao,
                dt_vencimento=dt_venc_parc,
                valor_bruto=v_parc_bruto,
                valor_liquido=v_parc_liq,
                status="PENDENTE",
                forma_pgto=(parc.forma_pgto or doc.forma_pgto or "PIX").strip().upper()[:30],
                cod_barras=(None if parc_linha.startswith("000201") else (parc_linha[:80] or None)),
                pix_chave=(parc_linha if parc_linha.startswith("000201") else (pix_titulo if idx == 1 and pix_titulo else None)),
                cod_operacao=doc.cod_operacao[:120] if doc.cod_operacao else None,
                cnae=doc.cnae[:40] if doc.cnae else None,
                item_lc116=doc.item_lc116[:20] if doc.item_lc116 else None,
                descricao=doc.descricao,
                observacao=(f"[Parcela {idx}/{total_parc} • Total Doc: R$ {bruto:,.2f}] {doc.historico or ''}").strip(),
                solicitante=doc.solicitante[:120] if doc.solicitante else None,
            )
            db.add(t_parc)
            titulos_criados.append(t_parc)
        db.flush()
        titulo = titulos_criados[0]

        for i_p, t_p in enumerate(titulos_criados):
            for imp_item, v_imp_p in impostos_por_parc[i_p]:
                db.add(
                    TituloImposto(
                        tenant_id=ctx.tenant_id,
                        titulo_id=t_p.id,
                        tipo=imp_item.tipo.strip().upper()[:20],
                        aliquota=Decimal(str(imp_item.aliquota or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                        valor=v_imp_p,
                        dt_vencimento=_parse_date(imp_item.dt_venc_imp, t_p.dt_vencimento),
                        status="PENDENTE",
                    )
                )
    else:
        titulo = Titulo(
            tenant_id=ctx.tenant_id,
            empresa_id=emp.id,
            fornecedor_id=forn.id,
            centro_custo_id=ccusto_obj.id if ccusto_obj else None,
            plano_conta_id=plano_obj.id if plano_obj else None,
            tipo_movimento="PAGAR",
            tipo_documento=(doc.tipo_doc or "NFSE").strip().upper()[:30],
            numero_tx=lote_tx,
            numero_documento=doc.numero_doc.strip()[:60],
            favorecido_nome=doc.favorecido.strip()[:200],
            favorecido_doc=limpar_documento(doc.cnpj) if doc.cnpj else None,
            dt_emissao=dt_emissao,
            dt_vencimento=dt_venc,
            valor_bruto=bruto,
            valor_liquido=valor_liquido,
            status="PENDENTE",
            forma_pgto=(doc.forma_pgto or "PIX").strip().upper()[:30],
            cod_barras=linha_dig_raw[:80] if linha_dig_raw else None,
            pix_chave=pix_titulo or None,
            cod_operacao=doc.cod_operacao[:120] if doc.cod_operacao else None,
            cnae=doc.cnae[:40] if doc.cnae else None,
            item_lc116=doc.item_lc116[:20] if doc.item_lc116 else None,
            descricao=doc.descricao,
            observacao=doc.historico,
            solicitante=doc.solicitante[:120] if doc.solicitante else None,
        )
        db.add(titulo)
        db.flush()
        titulos_criados.append(titulo)

        for imp in impostos_lista:
            if to_dec(imp.valor) <= Decimal("0.00"):
                continue
            db.add(
                TituloImposto(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    tipo=imp.tipo.strip().upper()[:20],
                    aliquota=Decimal(str(imp.aliquota or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                    valor=to_dec(imp.valor),
                    dt_vencimento=_parse_date(imp.dt_venc_imp, dt_venc),
                    status="PENDENTE",
                )
            )

    for idx_it, it in enumerate(itens_lista, start=1):
        desc_it = (it.descricao or "").strip()[:300]
        if not desc_it:
            continue
        db.add(
            TituloItem(
                tenant_id=ctx.tenant_id,
                titulo_id=titulo.id,
                numero_item=it.numero_item or idx_it,
                codigo_produto=(it.codigo_produto or "").strip()[:60] or None,
                descricao=desc_it,
                ncm=(it.ncm or "").strip()[:16] or None,
                cfop=(it.cfop or "").strip()[:10] or None,
                unidade=(it.unidade or "UN").strip()[:16] or "UN",
                quantidade=Decimal(str(it.quantidade or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                valor_unitario=Decimal(str(it.valor_unitario or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                valor_total=to_dec(it.valor_total),
                fornecedor_nome=doc.favorecido.strip()[:200],
                numero_nf=doc.numero_doc.strip()[:60],
                dt_emissao=dt_emissao,
            )
        )

    rateios_lista = [r for r in (doc.rateios or []) if to_dec(r.valor) > Decimal("0.00")]
    if rateios_lista:
        soma_rateio = sum((to_dec(r.valor) for r in rateios_lista), Decimal("0.00"))
        if abs(soma_rateio - bruto) > Decimal("0.05"):
            raise HTTPException(
                status_code=422,
                detail=f"A soma do rateio (R$ {soma_rateio}) deve bater com o valor bruto do documento (R$ {bruto}).",
            )
        for r_item in rateios_lista:
            val_r = to_dec(r_item.valor)
            loja_txt = (r_item.loja or "").strip()
            cat_txt = (r_item.categoria or "").strip()
            cc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, loja_txt)[0] if loja_txt else ccusto_obj
            pc_r = _resolver_plano_e_ccusto(db, ctx.tenant_id, emp.id, cat_txt)[1] if cat_txt else plano_obj
            pct_r = ((val_r / bruto) * Decimal("100")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            rubrica_txt = (r_item.rubrica or loja_txt or cat_txt or "RATEIO").strip()[:60]
            obs_parts = [p for p in [cat_txt, (r_item.observacao or "").strip()] if p]
            db.add(
                TituloRateio(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    centro_custo_id=cc_r.id if cc_r else None,
                    plano_conta_id=pc_r.id if pc_r else None,
                    rubrica=rubrica_txt,
                    valor=val_r,
                    percentual=pct_r,
                    observacao=" • ".join(obs_parts)[:255] or None,
                )
            )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "GRAVAR_DOCUMENTO_ERP",
        "titulos",
        titulo.id,
        dados_depois={
            "numero_documento": titulo.numero_documento,
            "valor_bruto": str(bruto),
            "qtd_impostos": len(impostos_lista),
            "qtd_itens": len(itens_lista),
            "qtd_parcelas": len(titulos_criados),
            "qtd_rateios": len(rateios_lista),
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "nota_id": titulo.id,
        "lote_tx": titulo.numero_tx,
        "valor_liquido_fornecedor": float(valor_liquido),
        "impostos_gravados": len(impostos_lista),
        "itens_gravados": len(itens_lista),
        "parcelas_geradas": len(titulos_criados),
        "rateios_gravados": len(rateios_lista),
    }


@router.put("/titulos/{id_ref}/editar")
@router.post("/titulos/{id_ref}/editar")
def compat_editar_titulo(
    id_ref: str,
    dados: TituloCompatEdicao,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if dados.cnpj is not None and dados.cnpj.strip() and not validar_documento(dados.cnpj):
        raise HTTPException(status_code=422, detail=f"CNPJ/CPF inválido: {dados.cnpj}")

    tipo_ref, obj_id = _strip_ref_id(id_ref)
    if tipo_ref == "IMPOSTO":
        imp = (
            db.query(TituloImposto)
            .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
            .first()
        )
        if not imp:
            raise HTTPException(status_code=404, detail="Imposto não localizado.")
        if dados.valor is not None:
            imp.valor = to_dec(dados.valor)
        if dados.vencimento:
            imp.dt_vencimento = _parse_date(dados.vencimento, imp.dt_vencimento)
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "EDITAR_IMPOSTO_ERP",
            "titulo_impostos",
            imp.id,
            ip=extrair_ip(request),
        )
        db.commit()
        return {
            "success": True,
            "message": "Guia tributária atualizada com sucesso!",
            "valor_bruto": float(to_dec(imp.valor)),
            "valor_liquido": float(to_dec(imp.valor)),
        }

    titulo = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            or_(Titulo.id == obj_id, Titulo.numero_documento == id_ref, Titulo.numero_tx == id_ref),
        )
        .first()
    )
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não localizado.")

    if dados.numero_doc:
        titulo.numero_documento = dados.numero_doc.strip()[:60]
    if dados.favorecido:
        titulo.favorecido_nome = dados.favorecido.strip()[:200]
    if dados.cnpj is not None and dados.cnpj.strip():
        titulo.favorecido_doc = limpar_documento(dados.cnpj)
    if dados.vencimento:
        dt_v = _parse_date(dados.vencimento)
        if dt_v:
            titulo.dt_vencimento = dt_v
    if dados.data_emissao:
        dt_e = _parse_date(dados.data_emissao)
        if dt_e:
            titulo.dt_emissao = dt_e
    if dados.cod_operacao is not None:
        titulo.cod_operacao = dados.cod_operacao[:120]
    if dados.cnae is not None:
        titulo.cnae = dados.cnae[:40]
    if dados.item_lc116 is not None:
        titulo.item_lc116 = dados.item_lc116[:20]
    if dados.tipo_doc and dados.tipo_doc.strip():
        titulo.tipo_documento = dados.tipo_doc.strip().upper()[:30]
    if dados.descricao is not None:
        titulo.descricao = dados.descricao.strip()
    if dados.historico is not None:
        titulo.observacao = dados.historico.strip()
    elif dados.descricao is not None:
        titulo.observacao = dados.descricao.strip()
    if dados.solicitante is not None:
        titulo.solicitante = dados.solicitante[:120]
    if dados.forma_pgto:
        titulo.forma_pgto = dados.forma_pgto.strip().upper()[:30]
    if dados.linha_dig is not None:
        titulo.cod_barras = dados.linha_dig.strip()[:80]
    if dados.pix_chave is not None:
        titulo.pix_chave = dados.pix_chave.strip() or None
    cat_ou_cc = (dados.ccusto or dados.categoria or "").strip()
    cc_resolvido_label = ""
    if cat_ou_cc:
        cc_obj, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, titulo.empresa_id, cat_ou_cc)
        if cc_obj:
            titulo.centro_custo_id = cc_obj.id
            cc_resolvido_label = cc_obj.nome
        if pc_obj:
            titulo.plano_conta_id = pc_obj.id
            cc_resolvido_label = f"{pc_obj.codigo} - {pc_obj.nome}"
            # Propaga nova categoria para eventuais rateios do título (reflete em Relatórios, DRE e Orçamento)
            db.query(TituloRateio).filter(
                TituloRateio.tenant_id == ctx.tenant_id,
                TituloRateio.titulo_id == titulo.id,
            ).update({"plano_conta_id": pc_obj.id}, synchronize_session=False)
        elif cc_obj:
            titulo.plano_conta_id = None
        if not cc_resolvido_label:
            cc_resolvido_label = cat_ou_cc

    if dados.impostos is not None:
        impostos_existentes = (
            db.query(TituloImposto)
            .filter(TituloImposto.titulo_id == titulo.id, TituloImposto.tenant_id == ctx.tenant_id)
            .all()
        )
        for imp_ex in impostos_existentes:
            if (imp_ex.status or "").upper() != "PAGO":
                db.delete(imp_ex)
        db.flush()
        for imp_novo in dados.impostos:
            v_imp = to_dec(imp_novo.valor)
            if v_imp <= Decimal("0.00"):
                continue
            db.add(
                TituloImposto(
                    tenant_id=ctx.tenant_id,
                    titulo_id=titulo.id,
                    tipo=(imp_novo.tipo or "IRRF").strip().upper()[:20],
                    aliquota=Decimal(str(imp_novo.aliquota or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                    valor=v_imp,
                    dt_vencimento=_parse_date(imp_novo.dt_venc_imp, titulo.dt_vencimento),
                    status="PENDENTE",
                )
            )
        db.flush()

    impostos_atuais = (
        db.query(TituloImposto)
        .filter(TituloImposto.titulo_id == titulo.id, TituloImposto.tenant_id == ctx.tenant_id)
        .all()
    )
    tot_imp = sum((to_dec(i.valor) for i in impostos_atuais), Decimal("0.00"))
    if dados.valor is not None:
        titulo.valor_bruto = to_dec(dados.valor)
    if dados.valor is not None or dados.impostos is not None:
        titulo.valor_liquido = max(Decimal("0.00"), to_dec(titulo.valor_bruto) - tot_imp)

    if dados.favorecido:
        eh_emv = bool((dados.pix_chave or "").strip().startswith("000201"))
        _upsert_fornecedor_v2(
            db=db,
            tenant_id=ctx.tenant_id,
            razao_social=dados.favorecido,
            cnpj_cpf=dados.cnpj,
            categoria=dados.categoria or dados.ccusto,
            forma_pgto=dados.forma_pgto,
            pix_chave=None if eh_emv else dados.pix_chave,
            dados_banco=dados.dados_banco,
            cod_operacao=dados.cod_operacao,
            cnae=dados.cnae,
            item_lc116=dados.item_lc116,
        )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EDITAR_TITULO_ERP",
        "titulos",
        titulo.id,
        dados_depois={"valor_bruto": str(titulo.valor_bruto), "valor_liquido": str(titulo.valor_liquido)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "message": "Título atualizado com sucesso!",
        "valor_bruto": float(to_dec(titulo.valor_bruto)),
        "valor_liquido": float(to_dec(titulo.valor_liquido)),
        "total_retencoes": float(tot_imp),
        "impostos": [
            {
                "id": im.id,
                "tipo": im.tipo,
                "aliquota": float(im.aliquota or 0),
                "valor": float(to_dec(im.valor)),
                "dt_venc_imp": im.dt_vencimento.isoformat() if im.dt_vencimento else titulo.dt_vencimento.isoformat(),
                "status": im.status or "PENDENTE",
            }
            for im in impostos_atuais
        ],
        "numero_doc": titulo.numero_documento or "",
        "tipo_doc": titulo.tipo_documento or "",
        "favorecido": titulo.favorecido_nome or "",
        "cnpj": titulo.favorecido_doc or "",
        "vencimento": titulo.dt_vencimento.isoformat() if titulo.dt_vencimento else "",
        "forma_pgto": titulo.forma_pgto or "",
        "descricao": titulo.descricao or "",
        "historico": titulo.observacao or "",
        "ccusto": cc_resolvido_label or (dados.ccusto or dados.categoria or ""),
    }


@router.post("/titulos/{id_ref}/baixa")
def compat_baixar_titulo(
    id_ref: str,
    request: Request,
    forcar_baixa: bool = Query(False),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tipo_ref, obj_id = _strip_ref_id(id_ref)
    hoje = date.today()

    if tipo_ref == "IMPOSTO":
        imp = (
            db.query(TituloImposto)
            .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
            .first()
        )
        if not imp:
            raise HTTPException(status_code=404, detail="Imposto não encontrado.")
        novo_status = "PAGO" if (forcar_baixa or imp.status != "PAGO") else "PENDENTE"
        imp.status = novo_status
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "BAIXAR_IMPOSTO_ERP",
            "titulo_impostos",
            imp.id,
            dados_depois={"status": novo_status},
            ip=extrair_ip(request),
        )
        db.commit()
        return {"success": True, "status": "CONCILIADO" if novo_status == "PAGO" else "PENDENTE"}

    titulo = (
        db.query(Titulo)
        .filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id)
        .with_for_update()
        .first()
    )
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não encontrado.")

    from .deps import validar_periodo_aberto

    validar_periodo_aberto(db, ctx.tenant_id, titulo.dt_competencia or titulo.dt_emissao)
    validar_periodo_aberto(db, ctx.tenant_id, titulo.dt_pagamento or hoje)

    ja_pago = bool(titulo.conciliado) or titulo.status in ("PAGO", "CONCILIADO")
    liquidar = True if forcar_baixa else (not ja_pago)
    if liquidar:
        titulo.status = "PAGO"
        titulo.conciliado = True
        titulo.dt_pagamento = hoje
        titulo.valor_pago = to_dec(titulo.valor_liquido)
    else:
        titulo.status = "PENDENTE"
        titulo.conciliado = False
        titulo.dt_pagamento = None
        titulo.valor_pago = Decimal("0.00")

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "BAIXAR_TITULO_ERP" if liquidar else "ESTORNAR_BAIXA_ERP",
        "titulos",
        titulo.id,
        dados_depois={"status": titulo.status, "conciliado": titulo.conciliado},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "status": "CONCILIADO" if liquidar else "PENDENTE"}


@router.delete("/titulos/{id_ref}")
def compat_excluir_titulo(
    id_ref: str,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    tipo_ref, obj_id = _strip_ref_id(id_ref)
    if tipo_ref == "IMPOSTO":
        imp = (
            db.query(TituloImposto)
            .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
            .first()
        )
        if not imp:
            raise HTTPException(status_code=404, detail="Guia tributária não localizada.")
        db.delete(imp)
        registrar_audit_v2(db, ctx.tenant_id, ctx.usuario, "EXCLUIR_IMPOSTO_ERP", "titulo_impostos", obj_id, ip=extrair_ip(request))
        db.commit()
        return {"success": True, "message": "Guia tributária excluída com sucesso."}

    titulo = (
        db.query(Titulo)
        .filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id)
        .with_for_update()
        .first()
    )
    if not titulo:
        raise HTTPException(status_code=404, detail="Título não localizado.")
    from .deps import validar_periodo_aberto

    validar_periodo_aberto(db, ctx.tenant_id, titulo.dt_competencia or titulo.dt_emissao)
    if bool(titulo.conciliado) or titulo.status in ("PAGO", "CONCILIADO", "PARCIAL"):
        raise HTTPException(
            status_code=409,
            detail="Título já pago ou conciliado não pode ser excluído. Estorne a baixa primeiro.",
        )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXCLUIR_TITULO_ERP",
        "titulos",
        titulo.id,
        dados_antes={"numero_documento": titulo.numero_documento, "valor_bruto": str(titulo.valor_bruto)},
        ip=extrair_ip(request),
    )
    _reverter_previsoes_por_titulos(db, ctx.tenant_id, [titulo.id])
    db.delete(titulo)
    db.commit()
    return {"success": True, "message": "Título excluído com sucesso."}


@router.post("/titulos/excluir-lote")
def compat_excluir_titulos_lote(
    payload: dict[str, Any],
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw_ids = payload.get("ids") or payload.get("id_refs") or []
    if not isinstance(raw_ids, list):
        raise HTTPException(status_code=400, detail="Lista de IDs inválida.")

    ids_unicos: list[str] = []
    vistos: set[str] = set()
    for item in raw_ids:
        val = str(item or "").strip()
        if val and val not in vistos:
            vistos.add(val)
            ids_unicos.append(val)

    if not ids_unicos:
        raise HTTPException(status_code=400, detail="Informe ao menos 1 título para excluir em lote.")
    if len(ids_unicos) > 500:
        raise HTTPException(status_code=400, detail="Limite máximo de 500 títulos por exclusão em lote.")

    excluidos_titulos: list[str] = []
    excluidos_impostos: list[str] = []
    bloqueados_pagos: list[str] = []
    amostra_docs: list[str] = []
    nao_encontrados = 0

    for id_ref in ids_unicos:
        tipo_ref, obj_id = _strip_ref_id(id_ref)
        if tipo_ref == "IMPOSTO":
            imp = (
                db.query(TituloImposto)
                .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
                .first()
            )
            if not imp:
                nao_encontrados += 1
                continue
            excluidos_impostos.append(imp.id)
            if len(amostra_docs) < 20:
                amostra_docs.append(f"IMP:{getattr(imp, 'tipo', None) or getattr(imp, 'codigo_receita', None) or imp.id}")
            db.delete(imp)
        else:
            titulo = (
                db.query(Titulo)
                .filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id)
                .with_for_update()
                .first()
            )
            if not titulo:
                nao_encontrados += 1
                continue
            if bool(titulo.conciliado) or titulo.status in ("PAGO", "CONCILIADO", "PARCIAL"):
                bloqueados_pagos.append(str(titulo.numero_documento or titulo.id))
                continue
            excluidos_titulos.append(titulo.id)
            if len(amostra_docs) < 20:
                amostra_docs.append(str(titulo.numero_documento or titulo.id))
            db.delete(titulo)

    if bloqueados_pagos and not excluidos_titulos and not excluidos_impostos:
        raise HTTPException(
            status_code=409,
            detail=f"Exclusão bloqueada: {len(bloqueados_pagos)} título(s) já pago(s) ou conciliado(s). Estorne a baixa primeiro.",
        )

    total_excluidos = len(excluidos_titulos) + len(excluidos_impostos)
    if excluidos_titulos:
        _reverter_previsoes_por_titulos(db, ctx.tenant_id, excluidos_titulos)
    if total_excluidos > 0:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "EXCLUIR_TITULOS_LOTE_ERP",
            "titulos",
            f"lote:{total_excluidos}",
            dados_antes={
                "qtd_titulos": len(excluidos_titulos),
                "qtd_impostos": len(excluidos_impostos),
                "amostra_docs": amostra_docs[:20],
            },
            ip=extrair_ip(request),
        )
    db.commit()
    return {
        "success": True,
        "excluidos": total_excluidos,
        "nao_encontrados": nao_encontrados,
    }


@router.post("/titulos/alterar-lote")
def compat_alterar_titulos_lote(
    payload: dict[str, Any],
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    raw_ids = payload.get("ids") or payload.get("id_refs") or []
    if not isinstance(raw_ids, list):
        raise HTTPException(status_code=400, detail="Lista de IDs inválida.")

    ids_unicos: list[str] = []
    vistos: set[str] = set()
    for item in raw_ids:
        val = str(item or "").strip()
        if val and val not in vistos:
            vistos.add(val)
            ids_unicos.append(val)

    if not ids_unicos:
        raise HTTPException(status_code=400, detail="Selecione ao menos 1 título para alterar em lote.")
    if len(ids_unicos) > 500:
        raise HTTPException(status_code=400, detail="Limite máximo de 500 títulos por alteração em lote.")

    dt_venc_raw = str(payload.get("dt_vencimento") or "").strip()
    dt_emis_raw = str(payload.get("dt_emissao") or "").strip()
    forma_pgto = str(payload.get("forma_pgto") or "").strip().upper()[:30]
    ccusto_raw = str(payload.get("centro_custo") or "").strip()
    solicitante = str(payload.get("solicitante") or "").strip()[:120]
    obs_anexar = str(payload.get("observacao_anexar") or "").strip()

    dt_venc = _parse_date(dt_venc_raw) if dt_venc_raw else None
    dt_emis = _parse_date(dt_emis_raw) if dt_emis_raw else None

    if not any([dt_venc, dt_emis, forma_pgto, ccusto_raw, solicitante, obs_anexar]):
        raise HTTPException(status_code=400, detail="Informe ao menos um campo para alterar em lote.")

    alterados = 0
    nao_encontrados = 0
    amostra_docs: list[str] = []

    for id_ref in ids_unicos:
        tipo_ref, obj_id = _strip_ref_id(id_ref)
        if tipo_ref == "IMPOSTO":
            imp = (
                db.query(TituloImposto)
                .filter(TituloImposto.id == obj_id, TituloImposto.tenant_id == ctx.tenant_id)
                .first()
            )
            if not imp:
                nao_encontrados += 1
                continue
            if dt_venc:
                imp.dt_vencimento = dt_venc
            alterados += 1
            if len(amostra_docs) < 20:
                amostra_docs.append(f"IMP:{imp.tipo_imposto or imp.numero_documento or imp.id}")
        else:
            titulo = (
                db.query(Titulo)
                .filter(Titulo.id == obj_id, Titulo.tenant_id == ctx.tenant_id)
                .first()
            )
            if not titulo:
                nao_encontrados += 1
                continue
            if dt_venc:
                titulo.dt_vencimento = dt_venc
            if dt_emis:
                titulo.dt_emissao = dt_emis
            if forma_pgto:
                titulo.forma_pgto = forma_pgto
            if solicitante:
                titulo.solicitante = solicitante
            if ccusto_raw:
                cc_obj, pc_obj = _resolver_plano_e_ccusto(db, ctx.tenant_id, titulo.empresa_id, ccusto_raw)
                if cc_obj:
                    titulo.centro_custo_id = cc_obj.id
                if pc_obj:
                    titulo.plano_conta_id = pc_obj.id
                    db.query(TituloRateio).filter(
                        TituloRateio.tenant_id == ctx.tenant_id,
                        TituloRateio.titulo_id == titulo.id,
                    ).update({"plano_conta_id": pc_obj.id}, synchronize_session=False)
                elif cc_obj:
                    titulo.plano_conta_id = None
            if obs_anexar:
                titulo.observacao = f"{titulo.observacao} | {obs_anexar}".strip(" |") if titulo.observacao else obs_anexar
            alterados += 1
            if len(amostra_docs) < 20:
                amostra_docs.append(str(titulo.numero_documento or titulo.id))

    if alterados > 0:
        registrar_audit_v2(
            db,
            ctx.tenant_id,
            ctx.usuario,
            "ALTERAR_TITULOS_LOTE_ERP",
            "titulos",
            f"lote:{alterados}",
            dados_depois={
                "alterados": alterados,
                "dt_vencimento": dt_venc.isoformat() if dt_venc else None,
                "dt_emissao": dt_emis.isoformat() if dt_emis else None,
                "forma_pgto": forma_pgto or None,
                "centro_custo": ccusto_raw or None,
                "solicitante": solicitante or None,
                "amostra_docs": amostra_docs,
            },
            ip=extrair_ip(request),
        )
    db.commit()
    return {
        "success": True,
        "alterados": alterados,
        "nao_encontrados": nao_encontrados,
    }


@router.get("/titulos/duplicados")
def compat_listar_titulos_duplicados(
    dt_vencimento: Optional[str] = Query(None),
    modo: str = Query(default="EXATO"),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    q = db.query(Titulo).filter(
        Titulo.tenant_id == ctx.tenant_id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.conciliado.is_(False),
        ~Titulo.status.in_(["PAGO", "CONCILIADO", "CANCELADO"]),
    )
    if dt_vencimento:
        dt_f = _parse_date(dt_vencimento)
        if dt_f:
            q = q.filter(Titulo.dt_vencimento == dt_f)

    rows = q.order_by(Titulo.dt_vencimento.asc(), Titulo.criado_em.asc(), Titulo.id.asc()).all()

    def _norm_fav(nome: str, doc: str) -> str:
        n = re.sub(r"[^A-Z0-9]+", " ", (nome or "").upper()).strip()
        if n:
            return " ".join(n.split()[:3])
        return limpar_documento(doc or "")

    def _norm_doc(num: str) -> str:
        s = re.sub(r"\(\s*1\s*/\s*1\s*\)", "", (num or "").upper())
        return re.sub(r"[^A-Z0-9]+", "", s)

    modo_flex = (modo or "EXATO").strip().upper() == "FLEXIVEL"
    lojas_disc = ("HORTO", "SDB", "BARRA", "PASEO", "VILAS", "MATRIZ", "SOLAR", "ATELIER")
    grupos_map: dict[tuple, list[Titulo]] = {}
    for t in rows:
        fav_key = _norm_fav(t.favorecido_nome or "", t.favorecido_doc or "")
        num_key = "*" if modo_flex else _norm_doc(t.numero_documento or "")
        if not fav_key or (not modo_flex and not num_key):
            continue
        desc_disc = ""
        if (t.tipo_documento or "").strip().upper() in ("FATURA", "CONTRATO"):
            txt_u = f"{t.descricao or ''} {t.observacao or ''}".upper()
            achadas = [lj for lj in lojas_disc if lj in txt_u]
            if achadas:
                desc_disc = "|".join(sorted(achadas))
            else:
                desc_disc = re.sub(r"[^A-Z0-9]+", " ", (t.descricao or "").upper()).strip()[:40]
        chave = (fav_key, num_key, t.dt_vencimento.isoformat() if t.dt_vencimento else "", round(float(t.valor_liquido or 0), 2), desc_disc)
        grupos_map.setdefault(chave, []).append(t)

    grupos_out = []
    ids_remover: list[str] = []
    total_remover = 0.0
    for (_, _, dt_iso, val_num, _), lista in grupos_map.items():
        if len(lista) < 2:
            continue
        manter = lista[0]
        extras = lista[1:]
        for ex in extras:
            ids_remover.append(f"NOTA_{ex.id}")
            total_remover += val_num
        docs_list = [str(x.numero_documento or "-") for x in lista]
        grupos_out.append({
            "fornecedor": manter.favorecido_nome,
            "cnpj": manter.favorecido_doc or "",
            "numero_doc": " | ".join(dict.fromkeys(docs_list)),
            "dt_vencimento": dt_iso,
            "valor": val_num,
            "qtd_total": len(lista),
            "qtd_remover": len(extras),
            "manter_id": f"NOTA_{manter.id}",
            "remover_ids": [f"NOTA_{x.id}" for x in extras],
        })

    return {
        "grupos": grupos_out,
        "qtd_grupos": len(grupos_out),
        "qtd_remover": len(ids_remover),
        "total_remover": round(total_remover, 2),
        "ids_remover": ids_remover,
    }


MICROVIX_FATURAS_HEADERS = [
    "Empresa",
    "Fornecedor",
    "Número documento",
    "Série documento",
    "Emissão",
    "Vencimento",
    "Lançamento",
    "Número da parcela",
    "Total de parcelas",
    "Valor da fatura",
    "Observação",
    "Histórico contábil",
    "Conta Fluxo",
    "Fatura origem importação",
    "Centro de custo",
    "Código Microvix",
    "Forma de Pagamento",
    "Categoria Financeira",
]


class MicrovixExportRequest(BaseModel):
    titulo_ids: List[str] = []
    empresa_override: Optional[str] = ""
    serie_padrao: Optional[str] = ""
    historico_contabil: Optional[str] = ""
    conta_fluxo: Optional[str] = ""
    modo_centro_custo: str = "BRANCO"  # BRANCO | JR | FIXO
    centro_custo_fixo: Optional[str] = ""
    modo_forma_pgto: str = "BRANCO"  # BRANCO | JR | FIXO
    forma_pgto_fixa: Optional[str] = ""
    modo_categoria: str = "BRANCO"  # BRANCO | JR | FIXO
    categoria_fixa: Optional[str] = ""
    preencher_origem: bool = False
    expandir_rateios: bool = True
    usar_valor_bruto: bool = False
    historicos_por_titulo: Optional[dict[str, str]] = None
    contas_fluxo_por_titulo: Optional[dict[str, str]] = None


def _formatar_doc_microvix(doc: Optional[str]) -> str:
    digits = limpar_documento(doc or "")
    if len(digits) == 14:
        return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"
    if len(digits) == 11:
        return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"
    return (doc or "").strip()


_MICROVIX_MAX_DOC_NUM = 2_147_483_647


def _extrair_parcela_microvix(numero_doc: Optional[str]) -> tuple[str, int, int]:
    raw = (numero_doc or "").strip()
    m = re.match(r"^(.*?)\s*\((\d+)\s*/\s*(\d+)\)$", raw)
    if m:
        base = m.group(1).strip() or raw
        return base, max(1, int(m.group(2))), max(1, int(m.group(3)))
    return raw, 1, 1


def _normalizar_numero_doc_microvix(
    base_doc: str,
    dt_ref: date,
    fallback_seed: str,
    chave_dup: tuple[str, str, str, int],
    usados: set[tuple[str, str, str, int, int]],
) -> tuple[int, bool]:
    """Converte o documento para inteiro positivo <= 2.147.483.647 e único por fornecedor/série/parcela."""
    raw = (base_doc or "").strip()
    digs = re.sub(r"\D", "", raw)
    alterado = not (raw.isdigit() and 1 <= int(raw) <= _MICROVIX_MAX_DOC_NUM)

    if digs:
        digs_trunc = digs[-9:] if len(digs) > 9 else digs
        n = int(digs_trunc)
        if n <= 0 or n > _MICROVIX_MAX_DOC_NUM:
            n = int(digs[-8:] or "1") or 1
    else:
        digest = int(hashlib.sha1(fallback_seed.encode("utf-8")).hexdigest()[:4], 16) % 900 + 100
        n = int(f"{dt_ref.strftime('%y%m%d')}{digest}")
        alterado = True

    n = max(1, min(n, _MICROVIX_MAX_DOC_NUM))
    while (chave_dup[0], chave_dup[1], chave_dup[2], chave_dup[3], n) in usados:
        alterado = True
        n = 1 if n >= _MICROVIX_MAX_DOC_NUM else n + 1

    usados.add((chave_dup[0], chave_dup[1], chave_dup[2], chave_dup[3], n))
    return n, alterado


@router.post("/titulos/exportar-microvix")
def compat_exportar_microvix_xlsx(
    req: MicrovixExportRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    ids_limpos: list[str] = []
    vistos: set[str] = set()
    for ref in req.titulo_ids or []:
        tipo_ref, obj_id = _strip_ref_id(str(ref or "").strip())
        if tipo_ref == "IMPOSTO" or not obj_id or obj_id in vistos:
            continue
        vistos.add(obj_id)
        ids_limpos.append(obj_id)

    if not ids_limpos:
        raise HTTPException(status_code=400, detail="Selecione ao menos 1 título válido para exportar.")

    titulos_db = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(ids_limpos))
        .all()
    )
    if not titulos_db:
        raise HTTPException(status_code=404, detail="Nenhum título encontrado neste workspace para exportar.")

    by_id = {t.id: t for t in titulos_db}
    titulos_ord = [by_id[tid] for tid in ids_limpos if tid in by_id]

    emp_map = {
        e.id: e
        for e in db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id).all()
    }
    cc_map = {
        c.id: c.nome
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    }
    planos_db = db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()

    def _fmt_pc(p: PlanoConta) -> str:
        cod = str(p.codigo or "").strip()
        nom = str(p.nome or "").strip()
        if not cod:
            return nom
        if nom.startswith(f"{cod} -") or nom.startswith(f"{cod}-") or nom == cod:
            return nom
        return f"{cod} - {nom}"

    pc_map = {p.id: _fmt_pc(p) for p in planos_db}
    pc_by_code = {str(p.codigo).strip(): _fmt_pc(p) for p in planos_db}

    rateios_map: dict[str, list[TituloRateio]] = {}
    if req.expandir_rateios:
        for r in (
            db.query(TituloRateio)
            .filter(TituloRateio.tenant_id == ctx.tenant_id, TituloRateio.titulo_id.in_(ids_limpos))
            .all()
        ):
            rateios_map.setdefault(r.titulo_id, []).append(r)

    wb = Workbook()
    ws = wb.active
    ws.title = "Faturas"

    header_font = Font(bold=True, color="0F172A")
    header_fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    ws.append(MICROVIX_FATURAS_HEADERS)
    for col_idx in range(1, len(MICROVIX_FATURAS_HEADERS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

    emp_override = (req.empresa_override or "").strip()
    serie_val = (req.serie_padrao or "").strip()
    hist_val = (req.historico_contabil or "").strip()
    conta_fluxo_val = (req.conta_fluxo or "").strip()
    if not hist_val or not conta_fluxo_val:
        faltando = []
        if not conta_fluxo_val:
            faltando.append("Conta Fluxo")
        if not hist_val:
            faltando.append("Histórico contábil")
        raise HTTPException(
            status_code=422,
            detail=f"O Linx Microvix exige o preenchimento obrigatório de: {', '.join(faltando)}.",
        )
    modo_cc = (req.modo_centro_custo or "BRANCO").strip().upper()
    cc_fixo = (req.centro_custo_fixo or "").strip()
    modo_forma = (req.modo_forma_pgto or "BRANCO").strip().upper()
    forma_fixa = (req.forma_pgto_fixa or "").strip()
    modo_cat = (req.modo_categoria or "BRANCO").strip().upper()
    cat_fixa = (req.categoria_fixa or "").strip()

    usados_doc: set[tuple[str, str, str, int, int]] = set()
    row_num = 2
    for t in titulos_ord:
        emp = emp_map.get(t.empresa_id or "")
        empresa_doc = emp_override or _formatar_doc_microvix(emp.cnpj if emp else "")
        fornecedor_doc = _formatar_doc_microvix(t.favorecido_doc) or (t.favorecido_nome or "").strip()
        base_doc, num_parc, tot_parc = _extrair_parcela_microvix(t.numero_documento or t.numero_tx)

        dt_emissao_ref = t.dt_emissao or date.today()
        dt_emissao_str = dt_emissao_ref.strftime("%d/%m/%Y")
        dt_venc_str = (t.dt_vencimento or dt_emissao_ref).strftime("%d/%m/%Y")
        criado_dt = getattr(t, "criado_em", None)
        dt_lanc = criado_dt.date() if isinstance(criado_dt, datetime) else dt_emissao_ref
        dt_lanc_str = dt_lanc.strftime("%d/%m/%Y")

        num_doc_int, doc_alterado = _normalizar_numero_doc_microvix(
            base_doc=base_doc,
            dt_ref=dt_emissao_ref,
            fallback_seed=f"{t.id}:{base_doc}",
            chave_dup=(empresa_doc, fornecedor_doc, serie_val, num_parc),
            usados=usados_doc,
        )

        cat_jr = pc_map.get(t.plano_conta_id or "") or cc_map.get(t.centro_custo_id or "") or ""
        cc_jr = cc_map.get(t.centro_custo_id or "") or ""
        forma_jr = (t.forma_pgto or "").strip()
        obs_base = (t.descricao or t.observacao or "").strip()
        if doc_alterado and base_doc and f"[Doc: {base_doc}]" not in obs_base:
            obs_base = f"{obs_base} [Doc: {base_doc}]".strip()
        obs_base = obs_base[:300]
        origem_val = (t.numero_tx or f"NOTA_{t.id}") if req.preencher_origem else ""

        rats_t = rateios_map.get(t.id, []) if req.expandir_rateios else []
        if rats_t:
            slices = []
            for r in rats_t:
                cat_r = _rotulo_categoria_rateio(r, pc_map, pc_by_code, cc_map, cat_jr)
                cc_r = cc_map.get(r.centro_custo_id or "") or ""
                extra_obs = (r.observacao or r.rubrica or "").strip()
                # Se o rateio veio de beneficiários/filial (ex: "Rateio Beneficiários (Boah - Vilas)")
                # e não tem centro_custo_id próprio (ou herdou o do pai), extrai a loja da observação
                m_loja_rat = re.search(r"Rateio\s+Benefici[aá]rios\s*\(([^)]+)\)", extra_obs, re.IGNORECASE)
                if m_loja_rat and (not r.centro_custo_id or r.centro_custo_id == t.centro_custo_id):
                    cc_r = m_loja_rat.group(1).strip()
                if not cc_r:
                    cc_r = cc_jr
                obs_r = f"{obs_base} | {extra_obs}".strip(" |")[:300] if extra_obs else obs_base
                slices.append((to_dec(r.valor), obs_r, cc_r, cat_r))
        else:
            val_t = to_dec(t.valor_bruto) if req.usar_valor_bruto else to_dec(t.valor_liquido)
            slices = [(val_t, obs_base, cc_jr, cat_jr)]

        hist_titulo = ((req.historicos_por_titulo or {}).get(t.id) or hist_val).strip()
        cf_titulo = ((req.contas_fluxo_por_titulo or {}).get(t.id) or conta_fluxo_val).strip()
        slices_validos = [s for s in slices if s[0] > Decimal("0.00")]
        total_slices = len(slices_validos)
        for idx_s, (val_dec, obs_item, cc_item, cat_item) in enumerate(slices_validos, start=1):
            cc_final = cc_fixo if modo_cc == "FIXO" else (cc_item if modo_cc == "JR" else "")
            forma_final = forma_fixa if modo_forma == "FIXO" else (forma_jr if modo_forma == "JR" else "")
            cat_final = cat_fixa if modo_cat == "FIXO" else (cat_item if modo_cat == "JR" else "")

            # Evita chave duplicada no Linx Microvix quando um título com rateio gera múltiplas linhas
            if total_slices > 1:
                parc_row = idx_s
                tot_parc_row = total_slices
                if idx_s == 1:
                    doc_row = num_doc_int
                    usados_doc.add((empresa_doc, fornecedor_doc, serie_val, parc_row, doc_row))
                else:
                    chave_s = (empresa_doc, fornecedor_doc, serie_val, parc_row, num_doc_int)
                    if chave_s in usados_doc:
                        doc_row, _ = _normalizar_numero_doc_microvix(
                            base_doc=base_doc,
                            dt_ref=dt_emissao_ref,
                            fallback_seed=f"{t.id}:{base_doc}:{idx_s}",
                            chave_dup=(empresa_doc, fornecedor_doc, serie_val, parc_row),
                            usados=usados_doc,
                        )
                    else:
                        doc_row = num_doc_int
                        usados_doc.add(chave_s)
            else:
                parc_row = num_parc
                tot_parc_row = tot_parc
                doc_row = num_doc_int

            val_float = float(val_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            ws.append([
                empresa_doc,
                fornecedor_doc,
                doc_row,
                serie_val,
                dt_emissao_str,
                dt_venc_str,
                dt_lanc_str,
                parc_row,
                tot_parc_row,
                val_float,
                obs_item,
                hist_titulo,
                cf_titulo,
                origem_val,
                cc_final,
                "",
                forma_final,
                cat_final,
            ])
            ws.cell(row=row_num, column=3).number_format = "0"
            ws.cell(row=row_num, column=10).number_format = "#,##0.00"
            row_num += 1

    # Ajuste automático de largura das colunas para facilitar conferência antes de importar
    for idx_col, hdr in enumerate(MICROVIX_FATURAS_HEADERS, start=1):
        col_letter = ws.cell(row=1, column=idx_col).coordinate[:-1]
        max_len = len(hdr)
        for r_i in range(2, row_num):
            v = ws.cell(row=r_i, column=idx_col).value
            if v is not None:
                max_len = max(max_len, min(len(str(v)), 48))
        ws.column_dimensions[col_letter].width = max(max_len + 3, 14)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    from datetime import timezone as _tz

    agora_export = datetime.now(_tz.utc)
    for t in titulos_ord:
        t.exportado_microvix_em = agora_export

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_MICROVIX_XLSX",
        "titulos",
        f"lote:{row_num - 2}",
        dados_depois={"qtd_titulos": len(titulos_ord), "qtd_linhas": row_num - 2},
        ip=extrair_ip(request),
    )
    db.commit()

    fname = f"Importacao_Faturas_Microvix_{date.today().isoformat()}.xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/exportar-lote-itau")
@router.post("/exportar-lote-itau")
def compat_exportar_lote_itau(
    request: Request,
    data_pagamento: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = _resolver_empresa_padrao(db, ctx.tenant_id)
    conta = (
        db.query(ContaBancaria)
        .filter(ContaBancaria.tenant_id == ctx.tenant_id, ContaBancaria.empresa_id == emp.id, ContaBancaria.ativo.is_(True))
        .first()
    )
    agencia = conta.agencia if conta else config.ITAU_AGENCIA
    num_conta = conta.conta if conta else config.ITAU_CONTA
    dac = conta.dac if conta else (config.ITAU_DAC or "0")
    if not agencia or not num_conta:
        raise HTTPException(
            status_code=400,
            detail="Cadastre uma Conta Bancária da empresa na Central SaaS v2 (ou defina ITAU_AGENCIA/ITAU_CONTA) para gerar remessa CNAB 240.",
        )

    q = db.query(Titulo).filter(
        Titulo.tenant_id == ctx.tenant_id,
        Titulo.empresa_id == emp.id,
        Titulo.tipo_movimento == "PAGAR",
        Titulo.conciliado.is_(False),
        Titulo.status.in_(["PENDENTE", "APROVADO"]),
    )
    if data_pagamento:
        dt_alvo = _parse_date(data_pagamento)
        if dt_alvo:
            q = q.filter(Titulo.dt_vencimento == dt_alvo)

    candidatos = [
        {
            "id": t.id,
            "numero_nf": t.numero_documento,
            "numero_tx": t.numero_tx,
            "fornecedor": t.favorecido_nome,
            "dt_vencimento": t.dt_vencimento.isoformat(),
            "valor_liquido": str(to_dec(t.valor_liquido)),
            "valor_bruto": str(to_dec(t.valor_bruto)),
            "cod_barras": t.cod_barras or "",
        }
        for t in q.all()
    ]
    validos, _ = filtrar_titulos_cnab_validos(candidatos)
    if not validos:
        raise HTTPException(status_code=404, detail="Nenhum título pendente com código de barras válido encontrado.")

    dt_pgto = (data_pagamento or date.today().isoformat())[:10]
    try:
        remessa = gerar_cnab240_sispag_itau(
            validos,
            cnpj_empresa=emp.cnpj,
            razao_social=emp.razao_social,
            agencia=agencia,
            conta=num_conta,
            dac=dac,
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
        "EXPORTAR_CNAB_ERP",
        "titulos",
        nome_arquivo,
        dados_depois={"qtd_titulos": len(validos)},
        ip=extrair_ip(request),
    )
    db.commit()
    return Response(
        content=remessa,
        media_type="text/plain",
        headers={
            "Content-Disposition": f'attachment; filename="{nome_arquivo}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@router.post("/disparar-whatsapp-diretoria")
def compat_disparar_whatsapp(
    request: Request,
    numero: Optional[str] = Query(None),
    data_pagamento: Optional[str] = Query(None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not config.WHATSAPP_API_URL:
        raise HTTPException(
            status_code=503,
            detail="Integração WhatsApp não configurada. Defina WHATSAPP_API_URL no ambiente.",
        )
    destino = (numero or config.WHATSAPP_DEFAULT_NUMBER or "").strip()
    if not destino:
        raise HTTPException(status_code=400, detail="Número de destino do WhatsApp não informado.")

    dt_alvo = _parse_date(data_pagamento, date.today()) or date.today()
    titulos = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.conciliado.is_(False),
            Titulo.status.in_(["PENDENTE", "APROVADO", "AGUARDANDO_APROVACAO"]),
            Titulo.dt_vencimento == dt_alvo,
        )
        .all()
    )
    total = sum((to_dec(t.valor_liquido) for t in titulos), Decimal("0.00"))
    msg = (
        f"*{config.COMPANY_DISPLAY_NAME} - AUTORIZAÇÃO DE PAGAMENTOS*\n"
        f"Data: {dt_alvo.isoformat()}\n\n"
        f"Total a Pagar: R$ {float(total):,.2f}\n"
        f"Quantidade de Títulos: {len(titulos)}\n\n"
        f"Acesse o painel para conferência e aprovação:\n"
        f"{config.APP_PUBLIC_URL}\n"
    )
    headers = {"Content-Type": "application/json"}
    if config.WHATSAPP_API_TOKEN:
        headers["Authorization"] = f"Bearer {config.WHATSAPP_API_TOKEN}"
    resp = requests.post(config.WHATSAPP_API_URL, json={"number": destino, "message": msg}, headers=headers, timeout=10)
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "DISPARAR_WHATSAPP_ERP",
        "notificacoes",
        destino,
        dados_depois={"qtd_titulos": len(titulos), "total": str(total)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": resp.status_code < 400,
        "mensagem_enviada": msg,
        "whatsapp_status": resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text,
    }


class MigrarTitulosWorkspaceRequest(BaseModel):
    titulo_ids: List[str] = Field(..., min_length=1)
    destino_tenant_id: str = Field(..., min_length=10)


@router.post("/titulos/migrar-workspace")
def compat_migrar_titulos_workspace(
    req: MigrarTitulosWorkspaceRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Migra títulos selecionados (com impostos, itens, rateios e anexos) para outro workspace autorizado, sem redigitar."""
    from ...db.models import Tenant
    from ...db.session import set_rls_context
    from .auth_workspaces import _resolver_role_no_tenant

    destino_id = req.destino_tenant_id.strip()
    if destino_id == ctx.tenant_id:
        raise HTTPException(status_code=422, detail="O workspace de destino deve ser diferente do workspace atual.")

    role_dest = _resolver_role_no_tenant(db, ctx.usuario.id, destino_id)
    if role_dest not in ("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO"):
        raise HTTPException(status_code=403, detail="Sem permissão de escrita no workspace de destino.")

    tenant_dest = db.query(Tenant).filter(Tenant.id == destino_id).first()
    if not tenant_dest:
        raise HTTPException(status_code=404, detail="Workspace de destino não encontrado.")
    destino_nome = tenant_dest.nome_fantasia

    # Normaliza IDs (aceita NOTA_<uuid> ou <uuid>)
    raw_ids = []
    for raw in req.titulo_ids:
        s = str(raw or "").strip()
        if s.startswith("NOTA_"):
            s = s[5:]
        if s and not s.startswith("IMP_"):
            raw_ids.append(s)
    if not raw_ids:
        raise HTTPException(status_code=422, detail="Selecione ao menos 1 título principal (não guia avulsa) para migrar.")

    titulos_src = (
        db.query(Titulo)
        .filter(Titulo.tenant_id == ctx.tenant_id, Titulo.id.in_(raw_ids))
        .all()
    )
    if not titulos_src:
        raise HTTPException(status_code=404, detail="Nenhum dos títulos selecionados foi encontrado neste workspace.")

    cc_src_map = {c.id: f"{c.codigo} - {c.nome}" for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()}
    pc_src_map = {p.id: f"{p.codigo} - {p.nome}" for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()}

    pacotes: list[dict] = []
    origem_ids: list[str] = []
    for t in titulos_src:
        origem_ids.append(t.id)
        imps = [
            {
                "tipo": i.tipo,
                "aliquota": i.aliquota,
                "valor": i.valor,
                "dt_vencimento": i.dt_vencimento,
                "status": i.status,
                "codigo_receita": i.codigo_receita,
            }
            for i in db.query(TituloImposto).filter(TituloImposto.tenant_id == ctx.tenant_id, TituloImposto.titulo_id == t.id).all()
        ]
        its = [
            {
                "numero_item": it.numero_item,
                "codigo_produto": it.codigo_produto,
                "descricao": it.descricao,
                "ncm": it.ncm,
                "cfop": it.cfop,
                "unidade": it.unidade,
                "quantidade": it.quantidade,
                "valor_unitario": it.valor_unitario,
                "valor_total": it.valor_total,
                "fornecedor_nome": it.fornecedor_nome,
                "numero_nf": it.numero_nf,
                "dt_emissao": it.dt_emissao,
            }
            for it in db.query(TituloItem).filter(TituloItem.tenant_id == ctx.tenant_id, TituloItem.titulo_id == t.id).all()
        ]
        rats = [
            {
                "cc_label": cc_src_map.get(r.centro_custo_id or "", ""),
                "pc_label": pc_src_map.get(r.plano_conta_id or "", ""),
                "rubrica": r.rubrica,
                "valor": r.valor,
                "percentual": r.percentual,
                "observacao": r.observacao,
            }
            for r in db.query(TituloRateio).filter(TituloRateio.tenant_id == ctx.tenant_id, TituloRateio.titulo_id == t.id).all()
        ]
        anexos_src = (
            db.query(DocumentoAnexo)
            .filter(
                DocumentoAnexo.tenant_id == ctx.tenant_id,
                DocumentoAnexo.entidade_tipo == "TITULO",
                DocumentoAnexo.entidade_id == t.id,
            )
            .all()
        )
        anxs = [
            {
                "nome_arquivo": a.nome_arquivo,
                "mime_type": a.mime_type,
                "tamanho_bytes": a.tamanho_bytes,
                "storage_provider": a.storage_provider,
                "storage_key": a.storage_key,
                "sha256": a.sha256,
            }
            for a in anexos_src
        ]
        pacotes.append({
            "tipo_movimento": t.tipo_movimento,
            "tipo_documento": t.tipo_documento,
            "numero_tx": t.numero_tx,
            "numero_documento": t.numero_documento,
            "favorecido_nome": t.favorecido_nome,
            "favorecido_doc": t.favorecido_doc,
            "dt_emissao": t.dt_emissao,
            "dt_vencimento": t.dt_vencimento,
            "dt_pagamento": t.dt_pagamento,
            "valor_bruto": t.valor_bruto,
            "valor_liquido": t.valor_liquido,
            "valor_pago": t.valor_pago,
            "juros_multa": t.juros_multa,
            "desconto": t.desconto,
            "status": t.status,
            "forma_pgto": t.forma_pgto,
            "cod_barras": t.cod_barras,
            "pix_chave": t.pix_chave,
            "cod_operacao": t.cod_operacao,
            "cnae": t.cnae,
            "item_lc116": t.item_lc116,
            "descricao": t.descricao,
            "observacao": t.observacao,
            "solicitante": t.solicitante,
            "conciliado": t.conciliado,
            "cc_label": pc_src_map.get(t.plano_conta_id or "") or cc_src_map.get(t.centro_custo_id or "") or "Geral",
            "impostos": imps,
            "itens": its,
            "rateios": rats,
            "anexos": anxs,
        })
        for a in anexos_src:
            db.delete(a)
        db.delete(t)

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "MIGRAR_TITULO_OUT",
        "titulos",
        origem_ids[0],
        dados_antes={"origem_ids": origem_ids},
        dados_depois={"destino_tenant_id": destino_id, "destino_nome": destino_nome, "qtd": len(pacotes)},
        ip=extrair_ip(request),
    )
    db.flush()

    # Troca contexto RLS para o workspace de destino na mesma transação atômica
    set_rls_context(db, destino_id)
    emp_dest = _resolver_empresa_padrao(db, destino_id)
    novos_ids: list[str] = []

    for p in pacotes:
        cc_dest, pc_dest = _resolver_plano_e_ccusto(db, destino_id, emp_dest.id, p["cc_label"])
        forn_dest = _upsert_fornecedor_v2(
            db=db,
            tenant_id=destino_id,
            razao_social=p["favorecido_nome"],
            cnpj_cpf=p["favorecido_doc"] or "",
            tipo="PRESTADOR" if p["tipo_documento"] == "NFSE" else "FORNECEDOR",
            categoria=p["cc_label"],
            forma_pgto=p["forma_pgto"],
            cod_operacao=p["cod_operacao"] or "",
            cnae=p["cnae"] or "",
            item_lc116=p["item_lc116"] or "",
        )
        novo_t = Titulo(
            tenant_id=destino_id,
            empresa_id=emp_dest.id,
            fornecedor_id=forn_dest.id,
            centro_custo_id=cc_dest.id if cc_dest else None,
            plano_conta_id=pc_dest.id if pc_dest else None,
            tipo_movimento=p["tipo_movimento"],
            tipo_documento=p["tipo_documento"],
            numero_tx=p["numero_tx"],
            numero_documento=p["numero_documento"],
            favorecido_nome=p["favorecido_nome"],
            favorecido_doc=p["favorecido_doc"],
            dt_emissao=p["dt_emissao"],
            dt_vencimento=p["dt_vencimento"],
            dt_pagamento=p["dt_pagamento"],
            valor_bruto=p["valor_bruto"],
            valor_liquido=p["valor_liquido"],
            valor_pago=p["valor_pago"],
            juros_multa=p["juros_multa"],
            desconto=p["desconto"],
            status=p["status"],
            forma_pgto=p["forma_pgto"],
            cod_barras=p["cod_barras"],
            pix_chave=p["pix_chave"],
            cod_operacao=p["cod_operacao"],
            cnae=p["cnae"],
            item_lc116=p["item_lc116"],
            descricao=p["descricao"],
            observacao=p["observacao"],
            solicitante=p["solicitante"],
            conciliado=p["conciliado"],
        )
        db.add(novo_t)
        db.flush()
        novos_ids.append(novo_t.id)

        for imp in p["impostos"]:
            db.add(TituloImposto(tenant_id=destino_id, titulo_id=novo_t.id, **imp))
        for it in p["itens"]:
            db.add(TituloItem(tenant_id=destino_id, titulo_id=novo_t.id, **it))
        for r in p["rateios"]:
            cc_r, pc_r = _resolver_plano_e_ccusto(db, destino_id, emp_dest.id, r["pc_label"] or r["cc_label"] or p["cc_label"])
            db.add(
                TituloRateio(
                    tenant_id=destino_id,
                    titulo_id=novo_t.id,
                    centro_custo_id=cc_r.id if cc_r else None,
                    plano_conta_id=pc_r.id if pc_r else None,
                    rubrica=r["rubrica"],
                    valor=r["valor"],
                    percentual=r["percentual"],
                    observacao=r["observacao"],
                )
            )
        for a in p["anexos"]:
            db.add(
                DocumentoAnexo(
                    tenant_id=destino_id,
                    entidade_tipo="TITULO",
                    entidade_id=novo_t.id,
                    **a,
                )
            )

    registrar_audit_v2(
        db,
        destino_id,
        ctx.usuario,
        "MIGRAR_TITULO_IN",
        "titulos",
        novos_ids[0],
        dados_depois={"origem_tenant_id": ctx.tenant_id, "novos_ids": novos_ids, "qtd": len(novos_ids)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "qtd_migrados": len(novos_ids),
        "destino_tenant_id": destino_id,
        "destino_nome": destino_nome,
        "novos_ids": novos_ids,
    }

