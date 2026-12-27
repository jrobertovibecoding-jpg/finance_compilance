from contextlib import asynccontextmanager
import logging
import time
import uuid
from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text

from .core.config import (
    API_PREFIX,
    API_V2_PREFIX,
    BASE_DIR,
    CORS_ORIGIN_REGEX,
    CORS_ORIGINS,
    ENABLE_API_DOCS,
    ENV,
    PROJECT_NAME,
    VERSION,
)
from .core.database import get_connection, init_db
from .core.idempotency import idempotency_http_middleware
from .core.observability import anotar_contexto_sentry, configurar_observabilidade, sentry_esta_ativo
from .core.security import obter_usuario_logado
from .db.models import CertificadoDigital, SefazDocumentoDFe, TituloItem
from .db.session import get_engine
from .api import titulos, previsoes, adiantamentos, auth, fornecedores
from .api.auth import garantir_admin_inicial
from .api.v2 import router as v2_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
configurar_observabilidade()
logger = logging.getLogger("jrfincloud.main")

_PAGE_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "img-src 'self' data: blob: https:; "
    "font-src 'self' data: https://fonts.gstatic.com; "
    "connect-src 'self' https://brasilapi.com.br https://*.onrender.com https://*.supabase.co https://*.brocollis.com.br https://*.r2.cloudflarestorage.com https://*.amazonaws.com http://localhost:* http://127.0.0.1:*; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "frame-src 'self' blob:"
)
_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    try:
        TituloItem.__table__.create(bind=get_engine(), checkfirst=True)
        CertificadoDigital.__table__.create(bind=get_engine(), checkfirst=True)
        SefazDocumentoDFe.__table__.create(bind=get_engine(), checkfirst=True)
    except Exception as exc:
        logger.warning("Aviso ao garantir tabelas auxiliares: %s", exc)
    garantir_admin_inicial()
    yield


app = FastAPI(
    title=PROJECT_NAME,
    version=VERSION,
    description="Backend Oficial JR Solutions (JR FinCloud) - Gestão Financeira, Contas a Pagar e Retenções Tributárias",
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_API_DOCS else None,
    redoc_url="/redoc" if ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
)

allow_all_origins = "*" in CORS_ORIGINS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if allow_all_origins else CORS_ORIGINS,
    allow_origin_regex=None if allow_all_origins else (CORS_ORIGIN_REGEX or None),
    allow_credentials=not allow_all_origins,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Tenant-Id", "Idempotency-Key", "X-Request-Id", "Accept"],
    expose_headers=["X-Request-Id", "X-Process-Time-Ms", "X-Idempotency-Replayed"],
)


@app.middleware("http")
async def _idempotency_middleware(request: Request, call_next):
    return await idempotency_http_middleware(request, call_next)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    request_id = (request.headers.get("X-Request-Id") or uuid.uuid4().hex)[:64]
    request.state.request_id = request_id
    path = request.url.path
    anotar_contexto_sentry(request_id, path, request.method)
    response: Response = await call_next(request)
    dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    response.headers["X-Request-Id"] = request_id
    response.headers["X-Process-Time-Ms"] = str(dur_ms)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").lower()
    if ENV == "production" or proto == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = _API_CSP
        extra_log = {
            "request_id": request_id,
            "method": request.method,
            "path": path,
            "status_code": response.status_code,
            "duration_ms": dur_ms,
        }
        if response.status_code >= 500:
            logger.error("HTTP %s %s -> %s (%.1fms)", request.method, path, response.status_code, dur_ms, extra=extra_log)
        elif response.status_code >= 400 or dur_ms >= 1500.0:
            logger.warning("HTTP %s %s -> %s (%.1fms)", request.method, path, response.status_code, dur_ms, extra=extra_log)
    elif path not in ("/docs", "/redoc", "/openapi.json"):
        response.headers["Content-Security-Policy"] = _PAGE_CSP

    return response


auth_dependencies = [Depends(obter_usuario_logado)]

app.include_router(auth.router, prefix=f"{API_PREFIX}/auth")
app.include_router(auth.router, prefix="/api/contas-a-pagar/auth")

app.include_router(titulos.router, prefix=API_PREFIX, dependencies=auth_dependencies)
app.include_router(previsoes.router, prefix=API_PREFIX, dependencies=auth_dependencies)
app.include_router(adiantamentos.router, prefix=API_PREFIX, dependencies=auth_dependencies)
app.include_router(fornecedores.router, prefix=API_PREFIX, dependencies=auth_dependencies)

app.include_router(titulos.router, prefix="/api/contas-a-pagar", dependencies=auth_dependencies)
app.include_router(previsoes.router, prefix="/api/contas-a-pagar", dependencies=auth_dependencies)
app.include_router(adiantamentos.router, prefix="/api/contas-a-pagar", dependencies=auth_dependencies)
app.include_router(fornecedores.router, prefix="/api/contas-a-pagar", dependencies=auth_dependencies)

app.include_router(v2_router, prefix=API_V2_PREFIX)

_CANDIDATOS_FRONTEND = [
    BASE_DIR / "frontend",
    BASE_DIR.parent / "frontend",
]
FRONTEND_DIR = next((p for p in _CANDIDATOS_FRONTEND if (p / "index.html").exists()), None)

_CANDIDATOS_FRONTEND_V2 = [
    BASE_DIR / "frontend-v2" / "dist",
    BASE_DIR.parent / "frontend-v2" / "dist",
]


def _resolver_frontend_v2_dir():
    return next((p for p in _CANDIDATOS_FRONTEND_V2 if (p / "index.html").exists()), None)


@app.get("/v2")
@app.get("/v2/{full_path:path}")
def frontend_v2_spa(full_path: str = ""):
    dist_dir = _resolver_frontend_v2_dir()
    if dist_dir is None:
        return JSONResponse(
            status_code=503,
            content={"detail": "Frontend v2 (React/TS) ainda não compilado neste ambiente."},
        )
    if full_path:
        alvo = (dist_dir / full_path).resolve()
        try:
            alvo.relative_to(dist_dir.resolve())
        except ValueError:
            return JSONResponse(status_code=404, content={"detail": "Arquivo não encontrado."})
        if alvo.is_file():
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if "/assets/" in f"/{full_path}" else None
            return FileResponse(alvo, headers=headers)
    return FileResponse(
        dist_dir / "index.html",
        media_type="text/html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


def _servir_asset_pwa(filename: str, media_type: str, fallback: str | None = None):
    if FRONTEND_DIR is None:
        return JSONResponse(status_code=404, content={"detail": "Frontend não disponível."})
    alvo = FRONTEND_DIR / filename
    if not alvo.exists() and fallback:
        alvo = FRONTEND_DIR / fallback
    if not alvo.exists():
        return JSONResponse(status_code=404, content={"detail": "Arquivo não encontrado."})
    headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
    } if filename.endswith((".html", ".js")) else None
    return FileResponse(alvo, media_type=media_type, headers=headers)


@app.get("/api/info")
def api_info():
    return {
        "app": PROJECT_NAME,
        "version": VERSION,
        "status": "online",
        "docs": "/docs" if ENABLE_API_DOCS else None,
    }


@app.get("/")
def root():
    dist_v2 = _resolver_frontend_v2_dir()
    if dist_v2 is not None:
        return FileResponse(
            dist_v2 / "index.html",
            media_type="text/html",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    if FRONTEND_DIR is not None:
        return FileResponse(
            FRONTEND_DIR / "index.html",
            media_type="text/html",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    return {
        "app": PROJECT_NAME,
        "version": VERSION,
        "status": "online",
        "docs": "/docs" if ENABLE_API_DOCS else None,
    }


def _resolver_brocollis_dir():
    for cand in (BASE_DIR / "brocollis", BASE_DIR.parent / "brocollis"):
        if (cand / "landing-page-brocollis.html").exists():
            return cand
    return None


@app.get("/site")
@app.get("/site/")
def landing_page_brocollis():
    bdir = _resolver_brocollis_dir()
    if bdir is None:
        return JSONResponse({"detail": "Landing page não encontrada."}, status_code=404)
    return FileResponse(
        bdir / "landing-page-brocollis.html",
        media_type="text/html",
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.get("/ajuda")
@app.get("/ajuda/")
def central_ajuda_brocollis():
    bdir = _resolver_brocollis_dir()
    alvo = (bdir / "ajuda-brocollis.html") if bdir else None
    if alvo is None or not alvo.exists():
        return JSONResponse({"detail": "Central de ajuda não encontrada."}, status_code=404)
    return FileResponse(
        alvo,
        media_type="text/html",
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.get("/site/logo-brocollis.webp")
@app.get("/logo-brocollis.webp")
def landing_page_logo():
    bdir = _resolver_brocollis_dir()
    if bdir is None or not (bdir / "logo-brocollis.webp").exists():
        return JSONResponse({"detail": "Logo não encontrada."}, status_code=404)
    return FileResponse(
        bdir / "logo-brocollis.webp",
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/site/img/{filename}")
@app.get("/img/{filename}")
def landing_page_img(filename: str):
    permitidos = {"screen-painel.webp", "screen-caixa.webp", "screen-relatorio.webp"}
    if filename not in permitidos:
        return JSONResponse({"detail": "Imagem não encontrada."}, status_code=404)
    bdir = _resolver_brocollis_dir()
    alvo = (bdir / "img" / filename) if bdir else None
    if alvo is None or not alvo.exists():
        return JSONResponse({"detail": "Imagem não encontrada."}, status_code=404)
    return FileResponse(
        alvo,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/classic")
def frontend_classic():
    return _servir_asset_pwa("index.html", "text/html")


@app.get("/favicon.ico")
def pwa_favicon_ico():
    return _servir_asset_pwa("favicon.png", "image/png", fallback="icon-192.png")


@app.get("/index.html")
def pwa_index():
    return _servir_asset_pwa("index.html", "text/html")


@app.get("/manifest.json")
def pwa_manifest():
    return _servir_asset_pwa("manifest.json", "application/manifest+json")


@app.get("/sw.js")
def pwa_sw():
    return _servir_asset_pwa("sw.js", "application/javascript")


@app.get("/gnre_module.js")
def gnre_module_js():
    return _servir_asset_pwa("gnre_module.js", "application/javascript")


@app.get("/vnda_auditoria_module.js")
def vnda_auditoria_module_js():
    return _servir_asset_pwa("vnda_auditoria_module.js", "application/javascript")


@app.get("/dre_module.js")
def dre_module_js():
    return _servir_asset_pwa("dre_module.js", "application/javascript")


@app.get("/orcamento_module.js")
def orcamento_module_js():
    return _servir_asset_pwa("orcamento_module.js", "application/javascript")


@app.get("/retencoes_guias_module.js")
def retencoes_guias_module_js():
    return _servir_asset_pwa("retencoes_guias_module.js", "application/javascript")


@app.get("/encargos_pessoal_module.js")
def encargos_pessoal_module_js():
    return _servir_asset_pwa("encargos_pessoal_module.js", "application/javascript")


@app.get("/receber_module.js")
def receber_module_js():
    return _servir_asset_pwa("receber_module.js", "application/javascript")


@app.get("/ui_modern_shell.js")
def ui_modern_shell_js():
    return _servir_asset_pwa("ui_modern_shell.js", "application/javascript")


@app.get("/grupos_categorias.json")
def pwa_grupos_categorias():
    fonte_oficial = BASE_DIR / "app" / "core" / "grupos_categorias.json"
    if fonte_oficial.exists():
        return FileResponse(
            fonte_oficial,
            media_type="application/json",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    return _servir_asset_pwa("grupos_categorias.json", "application/json")


@app.get("/icon-192.png")
def pwa_icon_192():
    return _servir_asset_pwa("icon-192.png", "image/png")


@app.get("/icon-512.png")
def pwa_icon_512():
    return _servir_asset_pwa("icon-512.png", "image/png")


@app.get("/favicon.png")
def pwa_favicon():
    return _servir_asset_pwa("favicon.png", "image/png", fallback="icon-192.png")


@app.get("/health")
def health_check():
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1")
        cur.fetchone()
        conn.close()
        with get_engine().connect() as sa_conn:
            sa_conn.execute(text("SELECT 1"))
        return {"status": "healthy", "service": "jr-fincloud-api", "db": "ok", "db_v2": "ok"}
    except Exception as exc:
        logger.error("Healthcheck falhou ao conectar ao banco: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "service": "jr-fincloud-api", "db": "error"},
        )


@app.get("/health/deep")
def health_check_deep():
    """Diagnóstico detalhado para observabilidade: dialeto SQL, revisão Alembic, latência e Sentry."""
    t0 = time.perf_counter()
    try:
        eng = get_engine()
        dialect = eng.dialect.name
        alembic_rev = None
        rls_enforced = None
        with eng.connect() as sa_conn:
            sa_conn.execute(text("SELECT 1"))
            try:
                row = sa_conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).fetchone()
                alembic_rev = row[0] if row else None
            except Exception:
                alembic_rev = None
            if dialect == "postgresql":
                try:
                    r_role = sa_conn.execute(
                        text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
                    ).fetchone()
                    if r_role is not None:
                        rls_enforced = (not bool(r_role[0])) and (not bool(r_role[1]))
                except Exception:
                    rls_enforced = None
        db_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "status": "healthy",
            "service": "jr-fincloud-api",
            "version": VERSION,
            "env": ENV,
            "db": {
                "status": "ok",
                "dialect": dialect,
                "alembic_revision": alembic_rev,
                "rls_enforced": rls_enforced,
                "latency_ms": db_ms,
            },
            "observability": {
                "sentry_enabled": sentry_esta_ativo(),
            },
        }
    except Exception as exc:
        logger.error("Healthcheck profundo falhou: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "service": "jr-fincloud-api", "error": "db_unreachable"},
        )
