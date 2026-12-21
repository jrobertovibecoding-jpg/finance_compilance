from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, get_tenant_context
from ...core.jobs_engine import serializar_job
from ...db.models import BackgroundJob
from ...db.session import get_db

router = APIRouter(prefix="/jobs", tags=["Background Jobs (Assíncrono)"])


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
