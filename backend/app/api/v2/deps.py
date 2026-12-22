import hashlib
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from ...db.models import (
    AuditLog,
    CentroCusto,
    ContaBancaria,
    Empresa,
    Fornecedor,
    PlanoConta,
    Titulo,
    Usuario,
)


def extrair_ip(request: Request) -> str:
    """Extrai o IP real considerando TRUSTED_PROXY_COUNT a partir da direita de X-Forwarded-For
    para impedir spoofing de rate-limiting via cabeçalho forjado."""
    import os

    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        parts = [p.strip() for p in xff.split(",") if p.strip()]
        if parts:
            trusted_hops = max(1, int(os.getenv("TRUSTED_PROXY_COUNT", "1")))
            idx = max(0, len(parts) - trusted_hops)
            return parts[idx]
    return request.client.host if request.client else "unknown"


def slugify(texto: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (texto or "").lower()).strip("-")
    return slug or "tenant"


def to_dec(val) -> Decimal:
    return Decimal(str(val or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validar_periodo_aberto(db: Session, tenant_id: str, dt_ref: Optional[object]) -> None:
    """Bloqueia mutações financeiras em competências já fechadas contabilmente (HTTP 423 Locked)."""
    if not dt_ref:
        return
    from fastapi import HTTPException
    from ...db.models import PeriodoContabil

    fechado = (
        db.query(PeriodoContabil)
        .filter(
            PeriodoContabil.tenant_id == tenant_id,
            PeriodoContabil.ano == dt_ref.year,
            PeriodoContabil.mes == dt_ref.month,
            PeriodoContabil.status == "FECHADO",
        )
        .first()
    )
    if fechado:
        raise HTTPException(
            status_code=423,
            detail=(
                f"Período contábil {dt_ref.month:02d}/{dt_ref.year} está FECHADO. "
                "Solicite ao OWNER a reabertura da competência antes de alterar lançamentos."
            ),
        )


def _calcular_hash_audit(
    prev_hash: str,
    tenant_id: str,
    usuario_id: Optional[str],
    acao: str,
    entidade: str,
    entidade_id: str,
    dados_antes: Optional[dict],
    payload_depois: dict,
) -> str:
    base = {
        "prev": prev_hash,
        "tenant_id": tenant_id,
        "usuario_id": usuario_id or "",
        "acao": acao,
        "entidade": entidade,
        "entidade_id": entidade_id,
        "dados_antes": dados_antes,
        "dados_depois": payload_depois,
    }
    raw = json.dumps(base, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def registrar_audit_v2(
    db: Session,
    tenant_id: str,
    usuario: Optional[Usuario],
    acao: str,
    entidade: str,
    entidade_id: str,
    dados_antes: Optional[dict] = None,
    dados_depois: Optional[dict] = None,
    ip: str = "",
) -> None:
    acao_limpa = str(acao or "")[:60]
    entidade_limpa = str(entidade or "")[:60]
    entidade_id_limpo = str(entidade_id or "")[:64]
    usuario_id = usuario.id if usuario else None

    # Blindagem P0: serializa escrita na cadeia SHA-256 por tenant no PostgreSQL
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        from sqlalchemy import text as _sa_text

        db.execute(
            _sa_text("SELECT pg_advisory_xact_lock(hashtext(:tid))"),
            {"tid": f"audit_chain:{tenant_id}"},
        )

    ultimo = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.criado_em.desc(), AuditLog.id.desc())
        .first()
    )
    prev_hash = "GENESIS"
    if ultimo and isinstance(ultimo.dados_depois, dict):
        integ = ultimo.dados_depois.get("_integrity")
        if isinstance(integ, dict) and integ.get("sha256"):
            prev_hash = str(integ["sha256"])

    payload_sem_hash = dict(dados_depois) if isinstance(dados_depois, dict) else ({"valor": dados_depois} if dados_depois is not None else {})
    payload_sem_hash.pop("_integrity", None)
    sha = _calcular_hash_audit(
        prev_hash,
        tenant_id,
        usuario_id,
        acao_limpa,
        entidade_limpa,
        entidade_id_limpo,
        dados_antes,
        payload_sem_hash,
    )
    payload_final = {**payload_sem_hash, "_integrity": {"prev": prev_hash, "sha256": sha}}

    db.add(
        AuditLog(
            tenant_id=tenant_id,
            usuario_id=usuario_id,
            usuario_email=(usuario.email or "")[:180] if usuario and usuario.email else None,
            acao=acao_limpa,
            entidade=entidade_limpa,
            entidade_id=entidade_id_limpo,
            dados_antes=dados_antes,
            dados_depois=payload_final,
            ip_origem=(ip or "")[:64],
        )
    )


def verificar_cadeia_audit_v2(db: Session, tenant_id: str, limit: int = 500) -> dict:
    """Verifica a integridade da cadeia SHA-256 nos logs de auditoria v2 do tenant."""
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == tenant_id)
        .order_by(AuditLog.criado_em.asc(), AuditLog.id.asc())
        .limit(limit)
        .all()
    )
    verificados = 0
    legados_sem_hash = 0
    inconsistencias: list[dict] = []
    esperado_prev: Optional[str] = None

    for log in logs:
        if not isinstance(log.dados_depois, dict) or not isinstance(log.dados_depois.get("_integrity"), dict):
            legados_sem_hash += 1
            continue
        integ = log.dados_depois["_integrity"]
        prev_gravado = str(integ.get("prev") or "")
        sha_gravado = str(integ.get("sha256") or "")
        payload_sem_hash = {k: v for k, v in log.dados_depois.items() if k != "_integrity"}
        sha_calc = _calcular_hash_audit(
            prev_gravado,
            log.tenant_id,
            log.usuario_id,
            log.acao,
            log.entidade,
            log.entidade_id,
            log.dados_antes,
            payload_sem_hash,
        )
        if sha_calc != sha_gravado:
            inconsistencias.append({"log_id": log.id, "motivo": "HASH_ADULTERADO"})
        elif esperado_prev is not None and prev_gravado != esperado_prev:
            inconsistencias.append({"log_id": log.id, "motivo": "CADEIA_QUEBRADA"})
        esperado_prev = sha_gravado
        verificados += 1

    return {
        "integro": len(inconsistencias) == 0,
        "total_analisados": len(logs),
        "verificados_com_hash": verificados,
        "legados_sem_hash": legados_sem_hash,
        "inconsistencias": inconsistencias,
    }


def obter_empresa_tenant(db: Session, tenant_id: str, empresa_id: str) -> Empresa:
    emp = db.query(Empresa).filter(Empresa.id == empresa_id, Empresa.tenant_id == tenant_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empresa não encontrada neste workspace.")
    return emp


def obter_ccusto_tenant(db: Session, tenant_id: str, ccusto_id: str) -> CentroCusto:
    cc = db.query(CentroCusto).filter(CentroCusto.id == ccusto_id, CentroCusto.tenant_id == tenant_id).first()
    if not cc:
        raise HTTPException(status_code=404, detail="Centro de custo não encontrado neste workspace.")
    return cc


def obter_conta_tenant(db: Session, tenant_id: str, conta_id: str) -> ContaBancaria:
    conta = db.query(ContaBancaria).filter(ContaBancaria.id == conta_id, ContaBancaria.tenant_id == tenant_id).first()
    if not conta:
        raise HTTPException(status_code=404, detail="Conta bancária não encontrada neste workspace.")
    return conta


def obter_fornecedor_tenant(db: Session, tenant_id: str, fornecedor_id: str) -> Fornecedor:
    forn = db.query(Fornecedor).filter(Fornecedor.id == fornecedor_id, Fornecedor.tenant_id == tenant_id).first()
    if not forn:
        raise HTTPException(status_code=404, detail="Fornecedor não encontrado neste workspace.")
    return forn


def obter_plano_conta_tenant(db: Session, tenant_id: str, plano_conta_id: str) -> PlanoConta:
    pc = db.query(PlanoConta).filter(PlanoConta.id == plano_conta_id, PlanoConta.tenant_id == tenant_id).first()
    if not pc:
        raise HTTPException(status_code=404, detail="Conta do plano de contas não encontrada neste workspace.")
    return pc


def obter_titulo_tenant(db: Session, tenant_id: str, titulo_id: str) -> Titulo:
    tit = db.query(Titulo).filter(Titulo.id == titulo_id, Titulo.tenant_id == tenant_id).first()
    if not tit:
        raise HTTPException(status_code=404, detail="Título não encontrado neste workspace.")
    return tit


def garantir_seed_plano_contas_padrao(db: Session, tenant_id: str) -> int:
    """Popula e mantém atualizadas as contas padrão do workspace."""
    existentes = {
        p.codigo
        for p in db.query(PlanoConta.codigo).filter(PlanoConta.tenant_id == tenant_id).all()
    }

    caminho_json = Path(__file__).resolve().parent.parent.parent / "core" / "grupos_categorias.json"
    if not caminho_json.exists():
        return 0

    itens = json.loads(caminho_json.read_text(encoding="utf-8"))
    codigos_vistos: set[str] = set(existentes)
    criados = 0
    for item in itens:
        codigo = str(item.get("codigo") or "").strip()
        if not codigo or codigo in codigos_vistos:
            continue
        codigos_vistos.add(codigo)

        nome = str(item.get("nome") or codigo).strip()[:180]
        macro = str(item.get("grupo") or item.get("macro") or "DESPESAS OPERACIONAIS").strip()[:100]
        grupo_up = macro.upper()
        if "RECEITA" in grupo_up:
            tipo = "RECEITA"
            dre_grupo = "RECEITA_BRUTA"
        elif "CUSTO" in grupo_up or "FORNECEDOR" in grupo_up:
            tipo = "CUSTO"
            dre_grupo = "CUSTO_OPERACIONAL"
        else:
            tipo = "DESPESA"
            dre_grupo = "DESPESAS_OPERACIONAIS"

        db.add(
            PlanoConta(
                tenant_id=tenant_id,
                codigo=codigo[:30],
                nome=nome,
                macro_grupo=macro,
                tipo=tipo,
                dre_grupo=dre_grupo,
                ativo=True,
            )
        )
        criados += 1

    if criados:
        db.flush()
    return criados


def exigir_tenant_autorizado_credencial_global(db: Session, tenant_id: str, servico: str) -> None:
    """Bloqueia em produção o uso de credenciais globais do servidor (Itaú/Asaas CR) por tenants externos."""
    import os
    from ...db.models import Tenant

    env = (os.getenv("ENV") or os.getenv("RAILWAY_ENVIRONMENT") or "development").strip().lower()
    forcar = os.getenv("REQUIRE_PER_TENANT_CREDENTIALS", "").strip().lower() in ("1", "true", "yes")
    if env != "production" and not forcar:
        return

    permitidos = {
        s.strip().lower()
        for s in os.getenv(
            "FOUNDER_TENANT_SLUGS",
            "boah,lalua,solar,lalua-comercio-de-modas,solar-servicos-administrativos",
        ).split(",")
        if s.strip()
    }
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    slug = (tenant.slug if tenant else "").strip().lower()
    if not slug or not any(slug == p or slug.startswith(f"{p}-") for p in permitidos):
        raise HTTPException(
            status_code=403,
            detail=f"Credenciais próprias de {servico} ainda não configuradas para este workspace.",
        )


def calcular_saldo_bancario_real(db: Session, tenant_id: str) -> Decimal:
    """Calcula saldo bancário real contínuo via SQL:
    SUM(ContaBancaria.saldo_inicial) + Recebimentos liquidados - Pagamentos liquidados (excluindo soft-deleted)."""
    from sqlalchemy import case, func, or_
    from ...db.models import ContaBancaria, Titulo

    saldo_ini = (
        db.query(func.coalesce(func.sum(ContaBancaria.saldo_inicial), 0))
        .filter(ContaBancaria.tenant_id == tenant_id, ContaBancaria.ativo.is_(True))
        .scalar()
    )
    is_liq = or_(Titulo.conciliado.is_(True), Titulo.status.in_(("PAGO", "CONCILIADO")))
    val_efetivo = case((Titulo.valor_pago > 0, Titulo.valor_pago), else_=Titulo.valor_liquido)

    mov = (
        db.query(
            func.coalesce(func.sum(case((Titulo.tipo_movimento == "RECEBER", val_efetivo), else_=0)), 0),
            func.coalesce(func.sum(case((Titulo.tipo_movimento == "PAGAR", val_efetivo), else_=0)), 0),
        )
        .filter(
            Titulo.tenant_id == tenant_id,
            Titulo.deleted_at.is_(None),
            is_liq,
        )
        .one()
    )
    return to_dec(saldo_ini) + to_dec(mov[0]) - to_dec(mov[1])
