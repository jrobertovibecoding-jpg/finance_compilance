"""Retaguarda Brocollis (SuperAdmin) — Gestão de clientes, planos, acesso e saúde do sistema."""

from datetime import datetime, timedelta, timezone
import os
import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, get_tenant_context
from ...core.config import ENV, VERSION
from ...core.observability import sentry_esta_ativo
from ...core.plan_limits import TEMPLATES_PLANO_CONTAS
from ...core.security import gerar_hash_senha


def normalizar_plano(plano: Optional[str]) -> str:
    p = (plano or "ESSENCIAL").strip().upper()
    if p in {"PRO", "GESTAO_PRO", "ENTERPRISE", "BUSINESS"}:
        return "PRO"
    return "ESSENCIAL"
from ...core.validators import limpar_documento
from ...db.models import (
    AuditLog,
    CentroCusto,
    ContaBancaria,
    Empresa,
    PlanoConta,
    RefreshToken,
    Tenant,
    Titulo,
    Usuario,
    UsuarioTenantRole,
)
from ...db.session import get_db, set_rls_context
from .deps import extrair_ip, registrar_audit_v2, slugify

router = APIRouter(prefix="/superadmin", tags=["Brocollis - Retaguarda SuperAdmin"])

DEFAULT_SUPERADMINS = "jrvibecoding@gmail.com,brocollistecnologia@gmail.com,jrobertodsc@gmail.com"


def is_superadmin_email(email: Optional[str]) -> bool:
    if not email:
        return False
    raw = os.getenv("SUPERADMIN_EMAILS", DEFAULT_SUPERADMINS)
    permitidos = {e.strip().lower() for e in raw.split(",") if e.strip()}
    return email.strip().lower() in permitidos


def require_superadmin(ctx: TenantContext = Depends(get_tenant_context)) -> TenantContext:
    if not is_superadmin_email(ctx.usuario.email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acesso restrito à Retaguarda Brocollis (SuperAdmin).",
        )
    return ctx


class TenantAdminUpdateRequest(BaseModel):
    plano: Optional[str] = None
    status_assinatura: Optional[str] = None
    perfil_modulos: Optional[str] = None
    estender_dias: Optional[int] = None
    asaas_subscription_id: Optional[str] = None
    observacao_interna: Optional[str] = None


class CriarClienteSuperAdminRequest(BaseModel):
    nome_empresa: str
    cnpj: Optional[str] = ""
    admin_nome: str
    admin_email: str
    admin_senha: str
    plano: str = "ESSENCIAL"
    segmento_template: str = "COMERCIO_BAIRRO"
    dias_trial: int = 14


@router.get("/resumo")
def superadmin_resumo(
    ctx: TenantContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    t0 = time.perf_counter()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    db_latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    tenants = db.query(Tenant).order_by(Tenant.criado_em.desc()).all()

    # Contagens agregadas em lote (evita N+1)
    emp_counts = dict(
        db.query(Empresa.tenant_id, func.count(Empresa.id)).group_by(Empresa.tenant_id).all()
    )
    usr_counts = dict(
        db.query(UsuarioTenantRole.tenant_id, func.count(UsuarioTenantRole.id))
        .filter(UsuarioTenantRole.ativo.is_(True))
        .group_by(UsuarioTenantRole.tenant_id)
        .all()
    )
    tit_counts = dict(
        db.query(Titulo.tenant_id, func.count(Titulo.id)).group_by(Titulo.tenant_id).all()
    )

    # Último login e dono de cada tenant
    roles_all = (
        db.query(UsuarioTenantRole, Usuario)
        .join(Usuario, Usuario.id == UsuarioTenantRole.usuario_id)
        .filter(UsuarioTenantRole.ativo.is_(True))
        .all()
    )
    dono_por_tenant: dict[str, tuple[str, str]] = {}
    ultimo_acesso_por_tenant: dict[str, Optional[datetime]] = {}
    for role_obj, usr in roles_all:
        tid = role_obj.tenant_id
        if role_obj.role == "OWNER" or tid not in dono_por_tenant:
            dono_por_tenant[tid] = (usr.nome, usr.email)
        if usr.ultimo_login:
            atual = ultimo_acesso_por_tenant.get(tid)
            if atual is None or usr.ultimo_login > atual:
                ultimo_acesso_por_tenant[tid] = usr.ultimo_login

    lista_tenants = []
    ativos = 0
    trials = 0
    suspensos = 0
    mrr_estimado = 0.0

    for t in tenants:
        plano_norm = normalizar_plano(t.plano)
        st = (t.status_assinatura or "ACTIVE").upper()
        eh_demo = "demo" in (t.nome_fantasia or "").lower() or "modelo" in (t.nome_fantasia or "").lower()

        if st == "SUSPENDED":
            suspensos += 1
        elif st == "TRIAL":
            trials += 1
        else:
            ativos += 1
            if not eh_demo:
                mrr_estimado += 167.0 if plano_norm == "PRO" else 97.0

        cfg = dict(t.config_json or {})
        dono_nome, dono_email = dono_por_tenant.get(t.id, ("—", "—"))
        ult = ultimo_acesso_por_tenant.get(t.id)

        lista_tenants.append(
            {
                "id": t.id,
                "nome_fantasia": t.nome_fantasia,
                "slug": t.slug,
                "documento": t.documento or "",
                "plano": plano_norm,
                "status_assinatura": st,
                "trial_ends_at": t.trial_ends_at.isoformat() if t.trial_ends_at else None,
                "asaas_subscription_id": t.asaas_subscription_id or "",
                "perfil_modulos": cfg.get("perfil_modulos") or ("GESTAO_PRO" if plano_norm == "PRO" else "COMERCIO_BAIRRO"),
                "observacao_interna": cfg.get("observacao_interna") or "",
                "qtd_empresas": int(emp_counts.get(t.id, 0)),
                "qtd_usuarios": int(usr_counts.get(t.id, 0)),
                "qtd_titulos": int(tit_counts.get(t.id, 0)),
                "dono_nome": dono_nome,
                "dono_email": dono_email,
                "ultimo_acesso": ult.isoformat() if ult else None,
                "criado_em": t.criado_em.isoformat() if t.criado_em else None,
                "eh_demo": eh_demo,
            }
        )

    total_usuarios = db.query(func.count(Usuario.id)).scalar() or 0
    eventos_raw = db.query(AuditLog).order_by(AuditLog.criado_em.desc()).limit(25).all()
    tenants_map = {t.id: t.nome_fantasia for t in tenants}
    eventos = [
        {
            "id": ev.id,
            "tenant_nome": tenants_map.get(ev.tenant_id, ev.tenant_id[:8]),
            "acao": ev.acao,
            "entidade": ev.entidade,
            "ip": ev.ip_origem or "",
            "criado_em": ev.criado_em.isoformat() if ev.criado_em else None,
        }
        for ev in eventos_raw
    ]

    return {
        "saude": {
            "status": "ONLINE" if db_ok else "DEGRADADO",
            "db_ok": db_ok,
            "db_latency_ms": db_latency_ms,
            "versao": VERSION,
            "ambiente": ENV,
            "sentry_ativo": sentry_esta_ativo(),
        },
        "kpis": {
            "total_clientes": len(tenants),
            "ativos": ativos,
            "trials": trials,
            "suspensos": suspensos,
            "total_usuarios": int(total_usuarios),
            "mrr_estimado": round(mrr_estimado, 2),
        },
        "tenants": lista_tenants,
        "eventos_recentes": eventos,
    }


@router.patch("/tenants/{tenant_id}")
def superadmin_atualizar_tenant(
    tenant_id: str,
    req: TenantAdminUpdateRequest,
    request: Request,
    ctx: TenantContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Empresa/cliente não encontrada.")

    antes = {
        "plano": tenant.plano,
        "status_assinatura": tenant.status_assinatura,
        "trial_ends_at": tenant.trial_ends_at.isoformat() if tenant.trial_ends_at else None,
    }

    cfg = dict(tenant.config_json or {})

    if req.plano is not None:
        plano_norm = normalizar_plano(req.plano)
        tenant.plano = plano_norm
        if req.perfil_modulos is None:
            cfg["perfil_modulos"] = "GESTAO_PRO" if plano_norm == "PRO" else "COMERCIO_BAIRRO"

    if req.perfil_modulos is not None and req.perfil_modulos.upper() in {"COMERCIO_BAIRRO", "GESTAO_PRO"}:
        cfg["perfil_modulos"] = req.perfil_modulos.upper()

    if req.status_assinatura is not None:
        st_novo = req.status_assinatura.strip().upper()
        if st_novo not in {"ACTIVE", "TRIAL", "PAST_DUE", "SUSPENDED"}:
            raise HTTPException(status_code=422, detail="Status inválido.")
        tenant.status_assinatura = st_novo
        if st_novo == "SUSPENDED":
            db.query(RefreshToken).filter(
                RefreshToken.tenant_id == tenant.id,
                RefreshToken.revoked_at.is_(None),
            ).update({"revoked_at": datetime.now(timezone.utc)}, synchronize_session=False)

    if req.estender_dias is not None and req.estender_dias > 0:
        agora = datetime.now(timezone.utc)
        base_dt = tenant.trial_ends_at if (tenant.trial_ends_at and tenant.trial_ends_at > agora) else agora
        tenant.trial_ends_at = base_dt + timedelta(days=int(req.estender_dias))

    if req.asaas_subscription_id is not None:
        tenant.asaas_subscription_id = req.asaas_subscription_id.strip()[:80] or None

    if req.observacao_interna is not None:
        cfg["observacao_interna"] = req.observacao_interna.strip()[:400]

    tenant.config_json = cfg

    registrar_audit_v2(
        db,
        tenant.id,
        ctx.usuario,
        "SUPERADMIN_UPDATE_TENANT",
        "tenants",
        tenant.id,
        dados_antes=antes,
        dados_depois={
            "plano": tenant.plano,
            "status_assinatura": tenant.status_assinatura,
            "trial_ends_at": tenant.trial_ends_at.isoformat() if tenant.trial_ends_at else None,
        },
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "tenant_id": tenant.id, "plano": tenant.plano, "status_assinatura": tenant.status_assinatura}


@router.post("/tenants/criar-cliente", status_code=status.HTTP_201_CREATED)
def superadmin_criar_cliente(
    req: CriarClienteSuperAdminRequest,
    request: Request,
    ctx: TenantContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    nome_emp = (req.nome_empresa or "").strip()
    if len(nome_emp) < 2:
        raise HTTPException(status_code=422, detail="Informe o nome da empresa.")
    if len(req.admin_senha or "") < 6:
        raise HTTPException(status_code=422, detail="A senha inicial deve ter no mínimo 6 caracteres.")

    email_clean = (req.admin_email or "").strip().lower()
    if "@" not in email_clean:
        raise HTTPException(status_code=422, detail="E-mail do cliente inválido.")

    usuario = db.query(Usuario).filter(Usuario.email == email_clean).first()
    if not usuario:
        usuario = Usuario(
            nome=(req.admin_nome or "Administrador").strip(),
            email=email_clean,
            senha_hash=gerar_hash_senha(req.admin_senha),
            ativo=True,
        )
        db.add(usuario)
        db.flush()

    cnpj_limpo = limpar_documento(req.cnpj or "") or "00000000000000"
    base_slug = slugify(nome_emp)
    slug = base_slug
    idx = 1
    while db.query(Tenant).filter(Tenant.slug == slug).first():
        idx += 1
        slug = f"{base_slug}-{idx}"

    plano_norm = normalizar_plano(req.plano)
    dias = max(0, int(req.dias_trial or 0))
    status_ass = "TRIAL" if dias > 0 else "ACTIVE"
    trial_end = (datetime.now(timezone.utc) + timedelta(days=dias)) if dias > 0 else None

    tenant = Tenant(
        nome_fantasia=nome_emp,
        slug=slug,
        documento=cnpj_limpo,
        plano=plano_norm,
        status_assinatura=status_ass,
        trial_ends_at=trial_end,
        config_json={
            "perfil_modulos": "GESTAO_PRO" if plano_norm == "PRO" else "COMERCIO_BAIRRO",
            "criado_via": "SUPERADMIN",
        },
    )
    db.add(tenant)
    db.flush()
    set_rls_context(db, tenant.id)

    empresa = Empresa(
        tenant_id=tenant.id,
        razao_social=nome_emp,
        nome_fantasia=nome_emp,
        cnpj=cnpj_limpo,
        regime_tributario="SIMPLES_NACIONAL",
        cidade="SALVADOR",
        uf="BA",
        cep="40000000",
        ativo=True,
    )
    db.add(empresa)
    db.flush()

    db.add(
        ContaBancaria(
            tenant_id=tenant.id,
            empresa_id=empresa.id,
            banco_codigo="000",
            banco_nome="Caixa / Conta Principal",
            agencia="0001",
            conta="00001",
            digito="0",
            apelido="Caixa / Conta Principal",
            saldo_inicial=0,
            ativo=True,
        )
    )

    db.add(
        CentroCusto(
            tenant_id=tenant.id,
            empresa_id=empresa.id,
            codigo="001",
            nome="Geral",
            tipo_unidade="LOJA_RUA",
            bloco="OPERACIONAL",
            ativo=True,
        )
    )
    db.add(
        UsuarioTenantRole(
            tenant_id=tenant.id,
            usuario_id=usuario.id,
            role="OWNER",
            ativo=True,
        )
    )

    seg_key = (req.segmento_template or "COMERCIO_BAIRRO").strip().upper()
    tpl = TEMPLATES_PLANO_CONTAS.get(seg_key) or TEMPLATES_PLANO_CONTAS.get("COMERCIO_BAIRRO")
    if tpl:
        for codigo, nome_conta, tipo_c, grupo in tpl["contas"]:
            db.add(
                PlanoConta(
                    tenant_id=tenant.id,
                    codigo=codigo,
                    nome=nome_conta,
                    macro_grupo=grupo,
                    tipo=tipo_c,
                    dre_grupo=grupo,
                    ativo=True,
                )
            )

    registrar_audit_v2(
        db,
        tenant.id,
        ctx.usuario,
        "SUPERADMIN_CREATE_CLIENT",
        "tenants",
        tenant.id,
        dados_depois={"nome": nome_emp, "email": email_clean, "plano": plano_norm, "segmento": seg_key},
        ip=extrair_ip(request),
    )
    db.commit()
    return {
        "success": True,
        "tenant_id": tenant.id,
        "nome_fantasia": tenant.nome_fantasia,
        "admin_email": email_clean,
        "plano": plano_norm,
        "status_assinatura": status_ass,
    }
