from datetime import datetime, timedelta, timezone
import hashlib
import logging

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from .security import decodificar_token_jwt
from ..db.models import IdempotencyRecord
from ..db.session import get_sessionmaker, set_rls_context

logger = logging.getLogger("jrfincloud.idempotency")

MAX_IDEMPOTENCY_BODY_BYTES = 2 * 1024 * 1024
IDEMPOTENCY_TTL_HOURS = 24


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def idempotency_http_middleware(request: Request, call_next):
    """Garante execução idempotente por tenant+rota+método quando o header Idempotency-Key é enviado."""
    if request.method not in ("POST", "PUT", "PATCH"):
        return await call_next(request)

    path = request.url.path
    if not path.startswith("/api/v2/") or path.startswith("/api/v2/auth/"):
        return await call_next(request)

    raw_key = request.headers.get("Idempotency-Key")
    if raw_key is None or not raw_key.strip():
        return await call_next(request)

    idem_key = raw_key.strip()
    if len(idem_key) > 128:
        return JSONResponse(status_code=400, content={"detail": "Idempotency-Key excede o limite de 128 caracteres."})

    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type:
        return await call_next(request)

    auth_header = request.headers.get("authorization") or ""
    if not auth_header.lower().startswith("bearer "):
        return await call_next(request)

    token = auth_header.split(" ", 1)[1].strip()
    payload = decodificar_token_jwt(token, expected_type="access")
    if not payload or payload.get("v") != 2:
        return await call_next(request)

    tenant_id = str(payload.get("tenant_id") or "").strip()
    if not tenant_id:
        return await call_next(request)

    body_bytes = await request.body()
    if len(body_bytes) > MAX_IDEMPOTENCY_BODY_BYTES:
        return await call_next(request)

    request_hash = hashlib.sha256(body_bytes).hexdigest()
    method = request.method.upper()
    agora = datetime.now(timezone.utc)

    SessionLocal = get_sessionmaker()
    reserved = False
    db = SessionLocal()
    try:
        set_rls_context(db, tenant_id)
        rec = (
            db.query(IdempotencyRecord)
            .filter(
                IdempotencyRecord.tenant_id == tenant_id,
                IdempotencyRecord.idem_key == idem_key,
                IdempotencyRecord.method == method,
                IdempotencyRecord.path == path,
            )
            .first()
        )
        if rec:
            if _ensure_utc(rec.expires_at) <= agora:
                db.delete(rec)
                db.commit()
                rec = None
            elif rec.request_hash != request_hash:
                return JSONResponse(
                    status_code=409,
                    content={"detail": "Idempotency-Key já utilizada com payload diferente."},
                )
            elif rec.status_code == 0:
                return JSONResponse(
                    status_code=409,
                    content={"detail": "Requisição idêntica já está em processamento."},
                )
            else:
                return Response(
                    content=rec.response_body,
                    status_code=rec.status_code,
                    media_type="application/json",
                    headers={"X-Idempotency-Replayed": "true"},
                )

        # Blindagem P0: reserva atômica antes de call_next para eliminar race condition (double-click)
        db.add(
            IdempotencyRecord(
                tenant_id=tenant_id,
                idem_key=idem_key,
                method=method,
                path=path,
                request_hash=request_hash,
                status_code=0,
                response_body="",
                expires_at=agora + timedelta(hours=IDEMPOTENCY_TTL_HOURS),
            )
        )
        db.commit()
        reserved = True
    except IntegrityError:
        db.rollback()
        return JSONResponse(
            status_code=409,
            content={"detail": "Requisição idêntica já está em processamento."},
        )
    except Exception as exc:
        db.rollback()
        logger.warning("Falha ao reservar chave de idempotência: %s", exc)
    finally:
        db.close()

    try:
        response = await call_next(request)
    except Exception:
        if reserved:
            db_clean = SessionLocal()
            try:
                set_rls_context(db_clean, tenant_id)
                db_clean.query(IdempotencyRecord).filter(
                    IdempotencyRecord.tenant_id == tenant_id,
                    IdempotencyRecord.idem_key == idem_key,
                    IdempotencyRecord.method == method,
                    IdempotencyRecord.path == path,
                    IdempotencyRecord.status_code == 0,
                ).delete(synchronize_session=False)
                db_clean.commit()
            except Exception:
                db_clean.rollback()
            finally:
                db_clean.close()
        raise

    resp_ct = (response.headers.get("content-type") or "").lower()
    if not (200 <= response.status_code < 300 and "application/json" in resp_ct):
        if reserved:
            db_clean = SessionLocal()
            try:
                set_rls_context(db_clean, tenant_id)
                db_clean.query(IdempotencyRecord).filter(
                    IdempotencyRecord.tenant_id == tenant_id,
                    IdempotencyRecord.idem_key == idem_key,
                    IdempotencyRecord.method == method,
                    IdempotencyRecord.path == path,
                    IdempotencyRecord.status_code == 0,
                ).delete(synchronize_session=False)
                db_clean.commit()
            except Exception:
                db_clean.rollback()
            finally:
                db_clean.close()
        return response

    chunks: list[bytes] = []
    async for chunk in response.body_iterator:
        chunks.append(chunk)
    raw_body = b"".join(chunks)

    db_save = SessionLocal()
    try:
        set_rls_context(db_save, tenant_id)
        rec_upd = (
            db_save.query(IdempotencyRecord)
            .filter(
                IdempotencyRecord.tenant_id == tenant_id,
                IdempotencyRecord.idem_key == idem_key,
                IdempotencyRecord.method == method,
                IdempotencyRecord.path == path,
            )
            .first()
        )
        if rec_upd:
            rec_upd.status_code = response.status_code
            rec_upd.response_body = raw_body.decode("utf-8")
            rec_upd.expires_at = datetime.now(timezone.utc) + timedelta(hours=IDEMPOTENCY_TTL_HOURS)
        else:
            db_save.add(
                IdempotencyRecord(
                    tenant_id=tenant_id,
                    idem_key=idem_key,
                    method=method,
                    path=path,
                    request_hash=request_hash,
                    status_code=response.status_code,
                    response_body=raw_body.decode("utf-8"),
                    expires_at=datetime.now(timezone.utc) + timedelta(hours=IDEMPOTENCY_TTL_HOURS),
                )
            )
        db_save.commit()
    except IntegrityError:
        db_save.rollback()
    except Exception as exc:
        db_save.rollback()
        logger.warning("Falha ao persistir chave de idempotência: %s", exc)
    finally:
        db_save.close()

    clean_headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
    return Response(
        content=raw_body,
        status_code=response.status_code,
        headers=clean_headers,
        media_type=response.media_type,
    )
