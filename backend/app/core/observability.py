from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from typing import Any

from .config import ENV, LOG_JSON, SENTRY_DSN, SENTRY_TRACES_SAMPLE_RATE, VERSION

logger = logging.getLogger("jrfincloud.observability")

_SENTRY_ATIVADO = False


class JsonLogFormatter(logging.Formatter):
    """Formata logs estruturados em JSON para ingestão em Railway / Datadog / Grafana."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "env": ENV,
            "version": VERSION,
        }
        for campo in ("request_id", "tenant_id", "method", "path", "status_code", "duration_ms"):
            val = getattr(record, campo, None)
            if val is not None:
                payload[campo] = val
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configurar_observabilidade() -> bool:
    """Configura logging estruturado e inicializa Sentry SDK quando SENTRY_DSN estiver definido."""
    global _SENTRY_ATIVADO

    root = logging.getLogger()
    if LOG_JSON:
        fmt = JsonLogFormatter()
        if not root.handlers:
            h = logging.StreamHandler()
            h.setFormatter(fmt)
            root.addHandler(h)
        else:
            for h in root.handlers:
                h.setFormatter(fmt)
    root.setLevel(logging.INFO)

    if not SENTRY_DSN or _SENTRY_ATIVADO:
        return _SENTRY_ATIVADO

    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            environment=ENV,
            release=f"jr-fincloud@{VERSION}",
            traces_sample_rate=SENTRY_TRACES_SAMPLE_RATE,
            send_default_pii=False,
            integrations=[FastApiIntegration(), SqlalchemyIntegration()],
        )
        _SENTRY_ATIVADO = True
        logger.info("Sentry SDK inicializado com sucesso (env=%s)", ENV)
    except Exception as exc:
        logger.warning("Sentry SDK indisponível ou não inicializado: %s", exc)
    return _SENTRY_ATIVADO


def sentry_esta_ativo() -> bool:
    return _SENTRY_ATIVADO


def anotar_contexto_sentry(request_id: str, path: str, method: str) -> None:
    if not _SENTRY_ATIVADO:
        return
    try:
        import sentry_sdk

        sentry_sdk.set_tag("request_id", request_id)
        sentry_sdk.set_tag("http.method", method)
        sentry_sdk.set_tag("http.path", path)
    except Exception:
        pass
