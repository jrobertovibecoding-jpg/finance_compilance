from __future__ import annotations

import json
import logging

from app.core.observability import JsonLogFormatter
from app.db import session as db_session


def test_health_deep_e_headers_observabilidade(client):
    r = client.get("/health/deep", headers={"X-Request-Id": "req-onda1-check"})
    assert r.status_code == 200, r.text
    assert r.headers.get("x-request-id") == "req-onda1-check"
    assert float(r.headers.get("x-process-time-ms", "-1")) >= 0.0

    data = r.json()
    assert data["status"] == "healthy"
    assert data["service"] == "jr-fincloud-api"
    assert data["db"]["status"] == "ok"
    assert data["db"]["dialect"] in ("sqlite", "postgresql")
    assert data["db"]["latency_ms"] >= 0.0
    assert isinstance(data["observability"]["sentry_enabled"], bool)


def test_json_log_formatter_estrutura_valida():
    fmt = JsonLogFormatter()
    rec = logging.LogRecord(
        name="jrfincloud.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=10,
        msg="HTTP %s %s -> %s",
        args=("POST", "/api/v2/gnre/emitir", 500),
        exc_info=None,
    )
    rec.request_id = "abc-123"
    rec.method = "POST"
    rec.path = "/api/v2/gnre/emitir"
    rec.status_code = 500
    rec.duration_ms = 123.4

    parsed = json.loads(fmt.format(rec))
    assert parsed["level"] == "WARNING"
    assert parsed["request_id"] == "abc-123"
    assert parsed["status_code"] == 500
    assert parsed["duration_ms"] == 123.4
    assert "/api/v2/gnre/emitir" in parsed["msg"]


def test_commit_e_rollback_com_rls_restauram_contexto(monkeypatch):
    eventos: list[str] = []

    class _FakeDB:
        def commit(self):
            eventos.append("commit")

        def rollback(self):
            eventos.append("rollback")

    monkeypatch.setattr(db_session, "set_rls_context", lambda db, tid: eventos.append(f"rls:{tid}"))

    fake_db = _FakeDB()
    db_session.commit_com_rls(fake_db, "tenant-xyz")
    db_session.rollback_com_rls(fake_db, "tenant-xyz")
    assert eventos == ["commit", "rls:tenant-xyz", "rollback", "rls:tenant-xyz"]
