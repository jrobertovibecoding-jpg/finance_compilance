from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import logging
import os
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from ..db.models import BackgroundJob
from ..db.session import commit_com_rls, get_sessionmaker, set_rls_context

logger = logging.getLogger("jrfincloud.jobs")

_JOB_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="jr-job")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def serializar_job(job: BackgroundJob) -> dict[str, Any]:
    resultado: Any = None
    if job.resultado_json:
        try:
            resultado = json.loads(job.resultado_json)
        except Exception:
            resultado = None
    return {
        "id": job.id,
        "tipo_job": job.tipo_job,
        "status": job.status,
        "progresso_pct": int(job.progresso_pct or 0),
        "etapa_atual": job.etapa_atual or "",
        "resultado": resultado,
        "erro_msg": job.erro_msg or "",
        "criado_em": job.criado_em.isoformat() if job.criado_em else None,
        "iniciado_em": job.iniciado_em.isoformat() if job.iniciado_em else None,
        "finalizado_em": job.finalizado_em.isoformat() if job.finalizado_em else None,
    }


def criar_job(
    db: Session,
    tenant_id: str,
    tipo_job: str,
    criado_por_id: Optional[str] = None,
    payload: Optional[dict[str, Any]] = None,
    etapa_inicial: str = "Na fila para processamento...",
) -> BackgroundJob:
    job = BackgroundJob(
        tenant_id=tenant_id,
        tipo_job=tipo_job[:60],
        status="PENDING",
        progresso_pct=0,
        etapa_atual=etapa_inicial[:240],
        criado_por_id=criado_por_id,
        payload_json=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
    )
    db.add(job)
    commit_com_rls(db, tenant_id)
    return job


def atualizar_progresso_job(
    db: Session,
    tenant_id: str,
    job_id: str,
    progresso_pct: int,
    etapa_atual: str,
    status: str = "RUNNING",
) -> None:
    job = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.id == job_id, BackgroundJob.tenant_id == tenant_id)
        .first()
    )
    if not job:
        return
    job.status = status
    if status == "RUNNING" and job.iniciado_em is None:
        job.iniciado_em = _utc_now()
    job.progresso_pct = max(0, min(100, int(progresso_pct)))
    job.etapa_atual = (etapa_atual or "")[:240]
    commit_com_rls(db, tenant_id)


def finalizar_job_sucesso(
    db: Session,
    tenant_id: str,
    job_id: str,
    resultado: dict[str, Any],
    etapa_final: str = "Concluído com sucesso.",
) -> None:
    job = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.id == job_id, BackgroundJob.tenant_id == tenant_id)
        .first()
    )
    if not job:
        return
    job.status = "DONE"
    job.progresso_pct = 100
    job.etapa_atual = etapa_final[:240]
    job.resultado_json = json.dumps(resultado, ensure_ascii=False)
    job.erro_msg = None
    job.finalizado_em = _utc_now()
    commit_com_rls(db, tenant_id)


def finalizar_job_erro(
    db: Session,
    tenant_id: str,
    job_id: str,
    erro_msg: str,
) -> None:
    job = (
        db.query(BackgroundJob)
        .filter(BackgroundJob.id == job_id, BackgroundJob.tenant_id == tenant_id)
        .first()
    )
    if not job:
        return
    job.status = "FAILED"
    job.etapa_atual = "Falha durante o processamento."
    job.erro_msg = str(erro_msg)[:2000]
    job.finalizado_em = _utc_now()
    commit_com_rls(db, tenant_id)


def disparar_job_background(
    tenant_id: str,
    job_id: str,
    fn: Callable[[Session, str, str], None],
) -> None:
    """
    Executa a rotina em background usando sessão isolada com RLS ativo.
    Em TESTING=1 executa de forma síncrona para determinismo em testes (ou via ThreadPool em produção).
    """

    def _runner() -> None:
        SessionLocal = get_sessionmaker()
        db = SessionLocal()
        try:
            set_rls_context(db, tenant_id)
            atualizar_progresso_job(db, tenant_id, job_id, 5, "Iniciando processamento...")
            fn(db, tenant_id, job_id)
        except Exception as exc:
            logger.exception("Erro no background job %s (tenant=%s): %s", job_id, tenant_id, exc)
            try:
                db.rollback()
                set_rls_context(db, tenant_id)
                finalizar_job_erro(db, tenant_id, job_id, str(exc))
            except Exception:
                logger.exception("Falha ao registrar erro do job %s", job_id)
        finally:
            db.close()

    if os.getenv("TESTING", "").strip().lower() in ("1", "true"):
        _runner()
    else:
        _JOB_EXECUTOR.submit(_runner)
