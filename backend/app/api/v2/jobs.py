from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, get_tenant_context, require_v2_roles
from ...core.jobs_engine import serializar_job
from ...db.models import BackgroundJob, IdempotencyRecord, RefreshToken
from ...db.session import get_db

router = APIRouter(prefix="/jobs", tags=["Background Jobs (Assíncrono)"])


@router.post("/manutencao-banco")
def executar_manutencao_expurgo_banco(
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    """Expurga registros expirados de idempotência, refresh tokens antigos (>30d) e jobs concluídos (>60d)."""
    from datetime import datetime, timedelta, timezone

    agora = datetime.now(timezone.utc)
    corte_30d = agora - timedelta(days=30)
    corte_60d = agora - timedelta(days=60)

    qtd_idem = (
        db.query(IdempotencyRecord)
        .filter(IdempotencyRecord.tenant_id == ctx.tenant_id, IdempotencyRecord.expires_at < agora)
        .delete(synchronize_session=False)
    )
    qtd_tokens = (
        db.query(RefreshToken)
        .filter(RefreshToken.tenant_id == ctx.tenant_id, RefreshToken.expires_at < corte_30d)
        .delete(synchronize_session=False)
    )
    qtd_jobs = (
        db.query(BackgroundJob)
        .filter(
            BackgroundJob.tenant_id == ctx.tenant_id,
            BackgroundJob.status.in_(("COMPLETED", "FAILED")),
            BackgroundJob.criado_em < corte_60d,
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return {
        "success": True,
        "removidos": {
            "idempotency_records": int(qtd_idem or 0),
            "refresh_tokens": int(qtd_tokens or 0),
            "background_jobs": int(qtd_jobs or 0),
        },
    }


@router.get("")
def listar_jobs(
    limit: int = Query(default=20, ge=1, le=100),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    itens = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.tenant_id == ctx.tenant_id)
        .order_by(desc(BackgroundJob.criado_em))
        .limit(limit)
        .all()
    )
    return {"jobs": [serializar_job(j) for j in itens]}


@router.get("/{job_id}")
def obter_job(
    job_id: str,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    job = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.id == job_id, BackgroundJob.tenant_id == ctx.tenant_id)
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job não encontrado.")
    return serializar_job(job)
