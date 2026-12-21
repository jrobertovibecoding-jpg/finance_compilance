"""Helpers compartilhados entre os serviços de domínio do JR FinCloud."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Any, Optional
import unicodedata

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core import config
from ..core.validators import limpar_documento, validar_documento
from ..db.models import (
    CentroCusto,
    ContaBancaria,
    DespesaRecorrente,
    Empresa,
    Fornecedor,
    PlanoConta,
    Titulo,
    TituloRateio,
)
from ..api.v2.deps import garantir_seed_plano_contas_padrao, slugify, to_dec

MAX_OFX_BYTES = 10 * 1024 * 1024


_TIPOS_DOC_FISCAL_UNICOS = ("NFE", "NFSE", "CTE")


def _checar_duplicidade_documento(db: Session, tenant_id: str, doc: "DocumentoCompatEntrada") -> None:
    """Bloqueia NF-e/NFS-e/CT-e duplicada (mesmo CNPJ + mesmo número) e boleto/linha digitável já lançada.

    Ignora títulos cancelados/reprovados. Pode ser liberado conscientemente com
    `forcar_duplicidade=True` (ex.: séries diferentes com mesmo número).
    """
    # 1. Bloqueio de linha digitável / código de barras duplicado (qualquer tipo de documento)
    linhas_candidatas: list[str] = []
    if doc.linha_dig:
        dig = re.sub(r"\D+", "", doc.linha_dig)
        if len(dig) >= 36 and not doc.linha_dig.strip().startswith("000201"):
            linhas_candidatas.append(dig)
    for p in (doc.parcelas or []):
        if p.linha_dig and not p.linha_dig.strip().startswith("000201"):
            dig_p = re.sub(r"\D+", "", p.linha_dig)
            if len(dig_p) >= 36:
                linhas_candidatas.append(dig_p)

    if linhas_candidatas:
        ativos_com_barras = (
            db.query(Titulo)
            .filter(
                Titulo.tenant_id == tenant_id,
                Titulo.tipo_movimento == "PAGAR",
                Titulo.cod_barras.isnot(None),
                Titulo.cod_barras != "",
                ~Titulo.status.in_(["CANCELADO", "REPROVADO"]),
            )
            .all()
        )
        mapa_barras = {
            re.sub(r"\D+", "", t.cod_barras or ""): t
            for t in ativos_com_barras
            if len(re.sub(r"\D+", "", t.cod_barras or "")) >= 36
        }
        for dig_cand in linhas_candidatas:
            dup_b = mapa_barras.get(dig_cand)
            if dup_b:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"DUPLICIDADE: esta linha digitável / código de barras já está lançada no documento "
                        f"{dup_b.numero_documento} ({dup_b.favorecido_nome}, venc. {dup_b.dt_vencimento.strftime('%d/%m/%Y')}, status {dup_b.status})."
                    ),
                )

    # 2. Bloqueio de documento fiscal (NF-e / NFS-e / CT-e) por CNPJ + número
    if (doc.tipo_doc or "").strip().upper() not in _TIPOS_DOC_FISCAL_UNICOS:
        return
    cnpj_limpo = limpar_documento(doc.cnpj) if doc.cnpj else ""
    numero = (doc.numero_doc or "").strip()
    if not cnpj_limpo or not numero:
        return
    existente = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == tenant_id,
            Titulo.tipo_movimento == "PAGAR",
            Titulo.favorecido_doc == cnpj_limpo,
            Titulo.tipo_documento.in_(_TIPOS_DOC_FISCAL_UNICOS),
            ~Titulo.status.in_(["CANCELADO", "REPROVADO"]),
            or_(Titulo.numero_documento == numero, Titulo.numero_documento.like(f"{numero} (%")),
        )
        .order_by(Titulo.criado_em.asc())
        .first()
    )
    if existente:
        raise HTTPException(
            status_code=409,
            detail=(
                f"DUPLICIDADE: o documento {numero} de {existente.favorecido_nome} já está lançado "
                f"(vencimento {existente.dt_vencimento.strftime('%d/%m/%Y')}, status {existente.status})."
            ),
        )


def _parse_date(raw_str: Optional[str], default: Optional[date] = None) -> Optional[date]:
    txt = (raw_str or "").strip()
    if not txt:
        return default
    if "T" in txt:
        txt = txt.split("T", 1)[0]
    if "/" in txt and len(txt) >= 10:
        parts = txt[:10].split("/")
        if len(parts) == 3 and len(parts[2]) == 4:
            txt = f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
    try:
        return date.fromisoformat(txt[:10])
    except ValueError:
        return default


def _strip_ref_id(id_ref: str) -> tuple[str, str]:
    raw = (id_ref or "").strip()
    if raw.startswith("IMP_"):
        return "IMPOSTO", raw[4:].strip()
    if raw.startswith("NOTA_"):
        return "NOTA", raw[5:].strip()
    return "NOTA", raw


def _resolver_empresa_padrao(db: Session, tenant_id: str) -> Empresa:
    emp = (
        db.query(Empresa)
        .filter(Empresa.tenant_id == tenant_id, Empresa.ativo.is_(True))
        .order_by(Empresa.criado_em.asc())
        .first()
    )
    if not emp:
        emp = db.query(Empresa).filter(Empresa.tenant_id == tenant_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Nenhuma empresa configurada para este workspace.")
    return emp


def _resolver_plano_e_ccusto(
    db: Session, tenant_id: str, empresa_id: str, texto_ref: Optional[str]
) -> tuple[Optional[CentroCusto], Optional[PlanoConta]]:
    raw = (texto_ref or "").strip()
    if not raw:
        return None, None

    prefixo = raw.split("-", 1)[0].strip() if "-" in raw else raw
    nome_parte = raw.split("-", 1)[1].strip() if "-" in raw else raw
    tem_codigo_num = prefixo.isdigit() and len(prefixo) in (4, 5)
    pc = None
    if tem_codigo_num:
        pc = (
            db.query(PlanoConta)
            .filter(
                PlanoConta.tenant_id == tenant_id,
                PlanoConta.codigo == prefixo,
            )
            .first()
        )
        if not pc:
            pc = PlanoConta(
                tenant_id=tenant_id,
                codigo=prefixo[:30],
                nome=(nome_parte or raw)[:150],
                macro_grupo="DESPESAS OPERACIONAIS",
                tipo="DESPESA",
                dre_grupo="DESPESAS_OPERACIONAIS",
                ativo=True,
            )
            db.add(pc)
            db.flush()
    else:
        pc = (
            db.query(PlanoConta)
            .filter(
                PlanoConta.tenant_id == tenant_id,
                or_(
                    PlanoConta.codigo == prefixo,
                    PlanoConta.nome.ilike(raw),
                    PlanoConta.nome.ilike(nome_parte),
                ),
            )
            .first()
        )

    cod_cc = slugify(prefixo or raw).upper()[:30]
    cc = (
        db.query(CentroCusto)
        .filter(
            CentroCusto.tenant_id == tenant_id,
            or_(
                CentroCusto.id == raw,
                CentroCusto.codigo == raw[:30],
                CentroCusto.codigo == cod_cc,
                CentroCusto.nome.ilike(raw[:150]),
            ),
        )
        .first()
    )
    if not cc:
        raw_up = "".join(
            ch for ch in unicodedata.normalize("NFKD", raw.upper()) if not unicodedata.combining(ch)
        )
        alias_cc_rules = [
            (("ONLINE", "ECOMMERCE", "E-COMMERCE", "VNDA", "DIRECT"), "106", ("E-COMMERCE", "ONLINE", "VNDA")),
            (("BARRA",), "101", ("BARRA",)),
            (("SDB", "SALVADOR SHOPPING"), "102", ("SDB",)),
            (("PASEO",), "103", ("PASEO",)),
            (("VILAS",), "104", ("VILAS",)),
            (("HORTO",), "105", ("HORTO",)),
            (("SOLAR",), "107", ("SOLAR",)),
            (("ATELIER", "ATELIE", "PRODUCAO"), "204", ("ATELIER", "PRODUCAO")),
            (("MATRIZ", "CORPORATIVO", "GERAL"), "307", ("MATRIZ", "CORPORATIVO")),
        ]
        for chaves_in, cod_alvo, chaves_nome in alias_cc_rules:
            if any(k in raw_up for k in chaves_in):
                ativos_cc = (
                    db.query(CentroCusto)
                    .filter(CentroCusto.tenant_id == tenant_id, CentroCusto.ativo.is_(True))
                    .all()
                )
                ativos_reais = [
                    c for c in ativos_cc if not (c.codigo and c.codigo.isdigit() and len(c.codigo) == 5)
                ]
                cc = next((c for c in ativos_reais if c.codigo == cod_alvo), None)
                if not cc:
                    cc = next(
                        (
                            c
                            for c in ativos_reais
                            if any(
                                kn
                                in "".join(
                                    ch
                                    for ch in unicodedata.normalize("NFKD", (c.nome or "").upper())
                                    if not unicodedata.combining(ch)
                                )
                                for kn in chaves_nome
                            )
                        ),
                        None,
                    )
                if cc:
                    break
    if not cc:
        cc = CentroCusto(
            tenant_id=tenant_id,
            empresa_id=empresa_id,
            codigo=cod_cc,
            nome=raw[:150],
            tipo_unidade="OPERACIONAL",
            ativo=True,
        )
        db.add(cc)
        db.flush()
    return cc, pc


def _upsert_fornecedor_v2(
    db: Session,
    tenant_id: str,
    razao_social: str,
    nome_fantasia: Optional[str] = None,
    cnpj_cpf: Optional[str] = None,
    tipo: str = "FORNECEDOR",
    categoria: Optional[str] = None,
    forma_pgto: Optional[str] = None,
    pix_chave: Optional[str] = None,
    dados_banco: Optional[str] = None,
    cod_operacao: Optional[str] = None,
    cnae: Optional[str] = None,
    item_lc116: Optional[str] = None,
    optante_simples: Optional[bool] = None,
    regime_tributario: Optional[str] = None,
) -> Fornecedor:
    razao = razao_social.strip()[:200]
    doc_raw = (cnpj_cpf or "").strip()
    doc_limpo: Optional[str] = None
    if doc_raw:
        if not validar_documento(doc_raw):
            raise HTTPException(status_code=422, detail=f"CPF/CNPJ inválido: {doc_raw}")
        doc_limpo = limpar_documento(doc_raw)

    forn = None
    if doc_limpo:
        forn = (
            db.query(Fornecedor)
            .filter(Fornecedor.tenant_id == tenant_id, Fornecedor.cnpj_cpf == doc_limpo)
            .first()
        )
    if not forn:
        forn = (
            db.query(Fornecedor)
            .filter(Fornecedor.tenant_id == tenant_id, func.lower(Fornecedor.razao_social) == razao.lower())
            .first()
        )

    if forn:
        eh_emp_grupo_forn = bool(doc_limpo and doc_limpo.startswith(("10436619", "26607445"))) or any(
            k in (forn.razao_social or "").upper() for k in ("SOLAR SERV", "LALUA COMERCIO", "BOAH")
        )
        if not eh_emp_grupo_forn:
            forn.razao_social = razao or forn.razao_social
            if nome_fantasia:
                forn.nome_fantasia = nome_fantasia.strip()[:200]
        if doc_limpo and not forn.cnpj_cpf:
            forn.cnpj_cpf = doc_limpo
        if categoria:
            eh_colab_fil = forn.tipo == "COLABORADOR" and (forn.categoria_padrao or "").startswith(("Boah -", "Solar -"))
            eh_emp_grupo = bool(doc_limpo and doc_limpo.startswith(("10436619", "26607445"))) or any(
                k in razao.upper() for k in ("SOLAR SERV", "LALUA COMERCIO", "BOAH")
            )
            # Não sobrescreve lotação do colaborador nem trava empresas do grupo (ex.: Solar) em uma única categoria como 22701 Mútuo
            if not eh_colab_fil and (not eh_emp_grupo or not (forn.categoria_padrao or "").strip()):
                forn.categoria_padrao = categoria.strip()[:120]
        if forma_pgto:
            forn.forma_pgto_padrao = forma_pgto.strip()[:30]
        if pix_chave:
            forn.pix_chave = pix_chave.strip()[:140]
        if dados_banco:
            forn.dados_banco = dados_banco.strip()
        if cod_operacao:
            forn.cod_operacao = cod_operacao.strip()[:120]
        if cnae:
            forn.cnae = cnae.strip()[:40]
        if item_lc116:
            forn.item_lc116 = item_lc116.strip()[:20]
        if optante_simples is not None:
            forn.optante_simples = optante_simples
        if regime_tributario:
            forn.regime_tributario = regime_tributario.strip()[:40]
    else:
        forn = Fornecedor(
            tenant_id=tenant_id,
            razao_social=razao,
            nome_fantasia=(nome_fantasia or razao).strip()[:200],
            cnpj_cpf=doc_limpo,
            tipo=(tipo or "FORNECEDOR").strip().upper()[:30],
            regime_tributario=regime_tributario.strip()[:40] if regime_tributario else None,
            optante_simples=bool(optante_simples),
            categoria_padrao=categoria.strip()[:120] if categoria else None,
            forma_pgto_padrao=forma_pgto.strip()[:30] if forma_pgto else None,
            pix_chave=pix_chave.strip()[:140] if pix_chave else None,
            dados_banco=dados_banco.strip() if dados_banco else None,
            cod_operacao=cod_operacao.strip()[:120] if cod_operacao else None,
            cnae=cnae.strip()[:40] if cnae else None,
            item_lc116=item_lc116.strip()[:20] if item_lc116 else None,
            ativo=True,
        )
        try:
            with db.begin_nested():
                db.add(forn)
                db.flush()
        except IntegrityError:
            if doc_limpo:
                forn = (
                    db.query(Fornecedor)
                    .filter(Fornecedor.tenant_id == tenant_id, Fornecedor.cnpj_cpf == doc_limpo)
                    .first()
                )
            if not forn:
                forn = (
                    db.query(Fornecedor)
                    .filter(Fornecedor.tenant_id == tenant_id, func.lower(Fornecedor.razao_social) == razao.lower())
                    .first()
                )
            if not forn:
                raise
    db.flush()
    return forn


def _to_cents(val: Any) -> int:
    return int((to_dec(val) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _ratear_cents_titulos(titulos: list[Titulo], extrato_valor: Decimal) -> list[dict]:
    ext_cents = _to_cents(extrato_valor)
    nominais_cents = [max(0, _to_cents(t.valor_liquido)) for t in titulos]
    soma_cents = sum(nominais_cents)
    diff_cents = ext_cents - soma_cents
    n = len(titulos)

    pagos_cents: list[int] = []
    if soma_cents > 0:
        alocado = 0
        for idx, nom in enumerate(nominais_cents):
            if idx == n - 1:
                pagos_cents.append(ext_cents - alocado)
            else:
                parc = int(round((Decimal(ext_cents) * Decimal(nom)) / Decimal(soma_cents)))
                pagos_cents.append(parc)
                alocado += parc
    else:
        base = ext_cents // n
        resto = ext_cents - base * n
        pagos_cents = [base + (1 if idx == n - 1 else 0) * resto for idx in range(n)]

    resultados = []
    for idx, t in enumerate(titulos):
        p_c = pagos_cents[idx]
        n_c = nominais_cents[idx]
        d_c = p_c - n_c if abs(diff_cents) > 5 else 0
        resultados.append({
            "titulo": t,
            "valor_pago": Decimal(p_c) / Decimal(100),
            "juros_multa": Decimal(d_c) / Decimal(100) if d_c > 0 else Decimal("0.00"),
            "desconto": Decimal(abs(d_c)) / Decimal(100) if d_c < 0 else Decimal("0.00"),
        })
    return resultados


def _obter_ou_criar_conta_ofx(db: Session, tenant_id: str) -> ContaBancaria:
    conta = (
        db.query(ContaBancaria)
        .filter(ContaBancaria.tenant_id == tenant_id, ContaBancaria.ativo.is_(True))
        .order_by(ContaBancaria.criado_em.asc())
        .first()
    )
    if conta:
        return conta
    emp = _resolver_empresa_padrao(db, tenant_id)
    conta = ContaBancaria(
        tenant_id=tenant_id,
        empresa_id=emp.id,
        banco_codigo="341",
        banco_nome="Banco Itaú",
        agencia=(config.ITAU_AGENCIA or "0000")[:10],
        conta=(config.ITAU_CONTA or "00000")[:20],
        dac=(config.ITAU_DAC or "0")[:2],
        saldo_inicial=Decimal("0.00"),
        ativo=True,
    )
    db.add(conta)
    db.flush()
    return conta


_RUBRICA_PLANO_FALLBACK = {
    "ALUGUEL": ("21101", "21101 - Aluguel"),
    "ALUGUEL_PERCENTUAL": ("22205", "22205 - Aluguel Percentual"),
    "CONDOMINIO": ("21102", "21102 - Condominio"),
    "AGUA": ("21103", "21103 - Agua E Esgotos"),
    "AGUA_E_ESGOTOS": ("21103", "21103 - Agua E Esgotos"),
    "ENERGIA": ("21104", "21104 - Energia Eletrica"),
    "ENERGIA_ELETRICA": ("21104", "21104 - Energia Eletrica"),
    "FPP": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "FUNDO_PROMOCAO": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "FUNDO_DE_PROMOCAO": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "PROMOCAO": ("21106", "21106 - Fundo De Promoção/Reserva"),
    "SEGURO": ("21109", "21109 - Seguros Loja/Imóvel"),
    "SEGUROS": ("21109", "21109 - Seguros Loja/Imóvel"),
    "IPTU": ("21901", "21901 - IPTU"),
}


def _norm_rubrica_key(texto: str) -> str:
    sem_acento = "".join(
        ch for ch in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(ch)
    )
    return re.sub(r"[^A-Z0-9]+", "_", sem_acento.upper()).strip("_")


def _rotulo_categoria_rateio(
    r: TituloRateio,
    pc_map: dict[str, str],
    pc_by_code: dict[str, str],
    cc_map: dict[str, str],
    cc_fallback: str,
) -> str:
    if r.plano_conta_id and r.plano_conta_id in pc_map:
        return pc_map[r.plano_conta_id]

    obs_first = (r.observacao or "").split(" • ", 1)[0].strip()
    if obs_first:
        m_obs = re.match(r"^(\d{3,6})\s*-\s*(.+)$", obs_first)
        if m_obs:
            cod_obs = m_obs.group(1).strip()
            return pc_by_code.get(cod_obs) or obs_first

    rub_raw = (r.rubrica or "").strip()
    if rub_raw:
        rub_norm = _norm_rubrica_key(rub_raw)
        if rub_norm in _RUBRICA_PLANO_FALLBACK:
            cod_map, label_padrao = _RUBRICA_PLANO_FALLBACK[rub_norm]
            return pc_by_code.get(cod_map) or label_padrao

        m_rub = re.match(r"^(\d{3,6})\b", rub_raw)
        if m_rub and m_rub.group(1) in pc_by_code:
            return pc_by_code[m_rub.group(1)]

        cc_nome = (cc_map.get(r.centro_custo_id or "") or "").strip()
        if rub_raw.upper() not in ("RATEIO", "OUTROS") and rub_raw.lower() != cc_nome.lower():
            return rub_raw

    return cc_fallback


def _reverter_previsoes_por_titulos(db: Session, tenant_id: str, titulo_ids: list[str]) -> int:
    ids_limpos = [str(tid).strip() for tid in titulo_ids if tid and str(tid).strip()]
    if not ids_limpos:
        return 0
    recs = (
        db.query(DespesaRecorrente)
        .filter(
            DespesaRecorrente.tenant_id == tenant_id,
            DespesaRecorrente.ativo.is_(True),
            DespesaRecorrente.titulo_efetivado_id.in_(ids_limpos),
        )
        .all()
    )
    for rec in recs:
        rec.status = "PREVISAO"
        rec.titulo_efetivado_id = None
    return len(recs)


def _norm_nome_forn(s: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(s or ""))
    sem = "".join(c for c in nfkd if not unicodedata.combining(c))
    toks = [t for t in re.sub(r"[^A-Za-z0-9\s]", " ", sem).upper().split() if t not in {"DE", "DA", "DO", "DOS", "DAS"}]
    return " ".join(toks)

