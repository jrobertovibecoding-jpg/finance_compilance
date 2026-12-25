from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...core.auth_v2 import (
    ACCESS_TOKEN_TTL_SECONDS,
    REFRESH_COOKIE_NAME,
    TenantContext,
    _hash_refresh_token,
    _resolver_role_no_tenant,
    clear_refresh_cookie,
    emitir_par_tokens,
    get_tenant_context,
    require_v2_roles,
    rotacionar_refresh_token,
    set_refresh_cookie,
)
from ...core.security import (
    gerar_hash_senha,
    login_rate_limiter,
    precisa_rehash,
    verificar_senha,
)
from ...core.validators import limpar_documento, validar_cnpj
from ...db.models import (
    CentroCusto,
    Empresa,
    RefreshToken,
    Tenant,
    Usuario,
    UsuarioTenantRole,
)
from ...db.session import get_db, set_rls_context
from .deps import extrair_ip, garantir_seed_plano_contas_padrao, registrar_audit_v2, slugify, to_dec

router = APIRouter(tags=["JR FinCloud v2 - Auth & Workspaces"])


class RegisterTenantRequest(BaseModel):
    nome_empresa: str
    razao_social: Optional[str] = None
    cnpj: str
    regime_tributario: str = "LUCRO_PRESUMIDO"
    is_bpo_partner: bool = False
    parent_bpo_tenant_id: Optional[str] = None
    admin_nome: str
    admin_email: str
    admin_senha: str
    segmento_template: Optional[str] = None
    iniciar_trial: bool = False


class LoginV2Request(BaseModel):
    email: str
    senha: str
    tenant_id: Optional[str] = None


class RefreshV2Request(BaseModel):
    refresh_token: Optional[str] = None


class SwitchTenantRequest(BaseModel):
    target_tenant_id: str


class EmpresaCreateRequest(BaseModel):
    razao_social: str
    nome_fantasia: str
    cnpj: str
    regime_tributario: str = "LUCRO_PRESUMIDO"
    cidade: str = "SALVADOR"
    uf: str = "BA"
    cep: str = "40000000"


class CentroCustoCreateRequest(BaseModel):
    empresa_id: str
    codigo: str
    nome: str
    tipo_unidade: str = "LOJA_SHOPPING"


ROLES_VALIDOS = {"OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA", "SOLICITANTE"}


class UsuarioTenantCreateRequest(BaseModel):
    nome: str
    email: str
    senha: str
    role: str = "FINANCEIRO"


@router.post("/auth/register-tenant", status_code=status.HTTP_201_CREATED)
def register_tenant(
    req: RegisterTenantRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    if len(req.admin_senha or "") < 8:
        raise HTTPException(status_code=422, detail="A senha deve ter no mínimo 8 caracteres.")
    if not validar_cnpj(req.cnpj):
        raise HTTPException(status_code=422, detail="CNPJ da empresa inválido.")

    email_clean = req.admin_email.strip().lower()
    from .superadmin import is_superadmin_email

    if is_superadmin_email(email_clean):
        raise HTTPException(status_code=403, detail="Este e-mail é reservado à administração da plataforma.")
    usuario_existente = db.query(Usuario).filter(Usuario.email == email_clean).first()
    if usuario_existente:
        raise HTTPException(status_code=409, detail="Já existe usuário cadastrado com este e-mail.")

    # Blindagem P0: vincular tenant a um BPO exige autenticação válida do OWNER do BPO pai
    if req.parent_bpo_tenant_id:
        auth_header = (request.headers.get("authorization") or "").strip()
        if not auth_header.lower().startswith("bearer "):
            raise HTTPException(
                status_code=403,
                detail="Criação de tenant vinculado a BPO exige autenticação do OWNER do BPO.",
            )
        from ...core.security import decodificar_token_jwt

        token_raw = auth_header.split(" ", 1)[1].strip()
        payload_bpo = decodificar_token_jwt(token_raw)
        if not payload_bpo or payload_bpo.get("token_type") != "access" or payload_bpo.get("tenant_id") != req.parent_bpo_tenant_id:
            raise HTTPException(
                status_code=403,
                detail="Token não autorizado para criar cliente sob este BPO.",
            )
        parent_bpo = (
            db.query(Tenant)
            .filter(Tenant.id == req.parent_bpo_tenant_id, Tenant.is_bpo_partner.is_(True))
            .first()
        )
        if not parent_bpo:
            raise HTTPException(status_code=403, detail="Tenant BPO pai inválido ou inativo.")
        caller_role = (
            db.query(UsuarioTenantRole)
            .filter(
                UsuarioTenantRole.tenant_id == req.parent_bpo_tenant_id,
                UsuarioTenantRole.usuario_id == payload_bpo.get("sub"),
                UsuarioTenantRole.ativo.is_(True),
                UsuarioTenantRole.role == "OWNER",
            )
            .first()
        )
        if not caller_role:
            raise HTTPException(status_code=403, detail="Apenas OWNER do BPO pode cadastrar empresas clientes.")

    base_slug = slugify(req.nome_empresa)
    slug = base_slug
    idx = 1
    while db.query(Tenant).filter(Tenant.slug == slug).first():
        idx += 1
        slug = f"{base_slug}-{idx}"

    cnpj_limpo = limpar_documento(req.cnpj)
    import os
    from datetime import timedelta

    env_prod = (os.getenv("ENV") or os.getenv("RAILWAY_ENVIRONMENT") or "development").strip().lower() == "production"
    forcar_trial = env_prod or os.getenv("ENFORCE_PUBLIC_SIGNUP_TRIAL", "").strip().lower() in ("1", "true", "yes")
    if env_prod and not req.parent_bpo_tenant_id:
        ip_reg = extrair_ip(request)
        if not login_rate_limiter.permitir(f"register:{ip_reg}"):
            raise HTTPException(
                status_code=429,
                detail="Muitas tentativas de cadastro a partir deste IP. Aguarde alguns minutos.",
            )

    usar_trial = bool(req.iniciar_trial or (forcar_trial and not req.parent_bpo_tenant_id))
    plano_inicial = "TRIAL" if usar_trial else "ESSENCIAL"
    status_inicial = "TRIAL" if usar_trial else "ACTIVE"
    trial_fim = (datetime.now(timezone.utc) + timedelta(days=14)) if usar_trial else None
    bpo_permitido = bool(req.is_bpo_partner) if (not forcar_trial or req.parent_bpo_tenant_id) else False

    tenant = Tenant(
        nome_fantasia=req.nome_empresa.strip(),
        slug=slug,
        documento=cnpj_limpo,
        plano=plano_inicial,
        status_assinatura=status_inicial,
        trial_ends_at=trial_fim,
        is_bpo_partner=bpo_permitido,
        parent_bpo_tenant_id=req.parent_bpo_tenant_id,
        config_json={"perfil_modulos": "COMERCIO_BAIRRO"},
    )
    db.add(tenant)
    db.flush()
    set_rls_context(db, tenant.id)

    empresa = Empresa(
        tenant_id=tenant.id,
        razao_social=(req.razao_social or req.nome_empresa).strip(),
        nome_fantasia=req.nome_empresa.strip(),
        cnpj=cnpj_limpo,
        regime_tributario=req.regime_tributario,
    )
    db.add(empresa)
    db.flush()

    from ...db.models import ContaBancaria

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
            saldo_inicial=Decimal("0.00"),
            ativo=True,
        )
    )

    ccusto = CentroCusto(
        tenant_id=tenant.id,
        empresa_id=empresa.id,
        codigo="MATRIZ",
        nome=f"{req.nome_empresa.strip()} - Matriz",
        tipo_unidade="MATRIZ",
    )
    db.add(ccusto)

    if req.iniciar_trial:
        from ...core.dre_engine import obter_centros_custo_padrao

        for cc_item in obter_centros_custo_padrao(req.nome_empresa):
            cod_cc = str(cc_item["codigo"])
            if cod_cc.upper() == "MATRIZ":
                continue
            db.add(
                CentroCusto(
                    tenant_id=tenant.id,
                    empresa_id=empresa.id,
                    codigo=cod_cc,
                    nome=str(cc_item["nome"]),
                    tipo_unidade=str(cc_item.get("tipo_unidade") or "DEPARTAMENTO"),
                    bloco=cc_item.get("bloco"),
                    responsavel=cc_item.get("responsavel"),
                    ativo=True,
                )
            )

    usuario = Usuario(
        nome=req.admin_nome.strip(),
        email=email_clean,
        senha_hash=gerar_hash_senha(req.admin_senha),
        ativo=True,
    )
    db.add(usuario)
    db.flush()

    db.add(
        UsuarioTenantRole(
            tenant_id=tenant.id,
            usuario_id=usuario.id,
            role="OWNER",
            ativo=True,
        )
    )
    garantir_seed_plano_contas_padrao(db, tenant.id)

    template_aplicado = None
    if req.segmento_template:
        from ...core.plan_limits import TEMPLATES_PLANO_CONTAS
        from ...db.models import PlanoConta

        seg_key = req.segmento_template.strip().upper()
        tpl = TEMPLATES_PLANO_CONTAS.get(seg_key)
        if tpl:
            existentes = {
                p.codigo
                for p in db.query(PlanoConta).filter(PlanoConta.tenant_id == tenant.id).all()
            }
            for codigo, nome_conta, tipo, grupo in tpl["contas"]:
                if codigo in existentes:
                    continue
                db.add(
                    PlanoConta(
                        tenant_id=tenant.id,
                        codigo=codigo,
                        nome=nome_conta,
                        macro_grupo=grupo,
                        tipo=tipo,
                        dre_grupo=grupo,
                        ativo=True,
                    )
                )
            template_aplicado = seg_key

    ip = extrair_ip(request)
    ua = request.headers.get("user-agent", "")
    access_token, raw_refresh, _ = emitir_par_tokens(
        db=db,
        usuario=usuario,
        tenant_id=tenant.id,
        role="OWNER",
        user_agent=ua,
        ip_origem=ip,
    )
    registrar_audit_v2(
        db,
        tenant.id,
        usuario,
        "REGISTER_TENANT",
        "tenants",
        tenant.id,
        dados_depois={"slug": slug, "cnpj": cnpj_limpo, "is_bpo_partner": req.is_bpo_partner},
        ip=ip,
    )
    db.commit()

    set_refresh_cookie(response, raw_refresh)
    return {
        "success": True,
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "usuario": {"id": usuario.id, "nome": usuario.nome, "email": usuario.email},
        "tenant": {
            "id": tenant.id,
            "nome_fantasia": tenant.nome_fantasia,
            "slug": tenant.slug,
            "documento": tenant.documento or "",
            "plano": tenant.plano,
            "status_assinatura": tenant.status_assinatura,
            "is_bpo_partner": tenant.is_bpo_partner,
        },
        "empresa_padrao_id": empresa.id,
        "role": "OWNER",
        "template_aplicado": template_aplicado,
    }


@router.post("/auth/login")
def login_v2(
    req: LoginV2Request,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    email_clean = (req.email or "").strip().lower()
    ip = extrair_ip(request)
    chave_rate = f"v2:{ip}:{email_clean}"

    bloqueio = login_rate_limiter.verificar_bloqueio(chave_rate)
    if bloqueio is not None:
        raise HTTPException(status_code=429, detail=f"Muitas tentativas inválidas. Aguarde {bloqueio}s.")

    usuario = db.query(Usuario).filter(Usuario.email == email_clean, Usuario.ativo.is_(True)).first()
    if not usuario or not verificar_senha(req.senha, usuario.senha_hash):
        login_rate_limiter.registrar_falha(chave_rate)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Credenciais inválidas.")

    login_rate_limiter.limpar(chave_rate)
    if precisa_rehash(usuario.senha_hash):
        usuario.senha_hash = gerar_hash_senha(req.senha)
    usuario.ultimo_login = datetime.now(timezone.utc)

    tenant_id = req.tenant_id
    if tenant_id:
        role_str = _resolver_role_no_tenant(db, usuario.id, tenant_id)
        if not role_str:
            raise HTTPException(status_code=403, detail="Usuário sem acesso ao workspace informado.")
    else:
        membership = (
            db.query(UsuarioTenantRole)
            .filter(UsuarioTenantRole.usuario_id == usuario.id, UsuarioTenantRole.ativo.is_(True))
            .first()
        )
        if not membership:
            raise HTTPException(status_code=403, detail="Usuário não vinculado a nenhum workspace ativo.")
        tenant_id = membership.tenant_id
        role_str = membership.role

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if tenant and (tenant.status_assinatura or "").upper() == "SUSPENDED":
        from .superadmin import is_superadmin_email

        if not is_superadmin_email(usuario.email):
            raise HTTPException(
                status_code=403,
                detail="Acesso temporariamente suspenso. Fale com o suporte Brocollis no WhatsApp (71) 99104-5869.",
            )
    set_rls_context(db, tenant_id)
    access_token, raw_refresh, _ = emitir_par_tokens(
        db=db,
        usuario=usuario,
        tenant_id=tenant_id,
        role=role_str,
        user_agent=request.headers.get("user-agent", ""),
        ip_origem=ip,
    )
    registrar_audit_v2(db, tenant_id, usuario, "LOGIN_V2", "usuarios", usuario.id, ip=ip)
    db.commit()

    set_refresh_cookie(response, raw_refresh)
    return {
        "success": True,
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "usuario": {"id": usuario.id, "nome": usuario.nome, "email": usuario.email},
        "tenant": {"id": tenant.id, "nome_fantasia": tenant.nome_fantasia, "slug": tenant.slug, "documento": tenant.documento or ""} if tenant else None,
        "role": role_str,
    }


@router.post("/auth/refresh")
def refresh_v2(
    request: Request,
    response: Response,
    body: Optional[RefreshV2Request] = None,
    db: Session = Depends(get_db),
):
    raw_token = request.cookies.get(REFRESH_COOKIE_NAME) or (body.refresh_token if body else None)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token ausente.")

    access_token, novo_raw_refresh, usuario, tenant_id, role_str = rotacionar_refresh_token(
        db=db,
        raw_refresh_token=raw_token,
        user_agent=request.headers.get("user-agent", ""),
        ip_origem=extrair_ip(request),
    )
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    set_refresh_cookie(response, novo_raw_refresh)
    return {
        "success": True,
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "tenant_id": tenant_id,
        "tenant": {"id": tenant.id, "nome_fantasia": tenant.nome_fantasia, "slug": tenant.slug, "documento": tenant.documento or ""} if tenant else None,
        "role": role_str,
        "usuario": {"id": usuario.id, "nome": usuario.nome, "email": usuario.email},
    }


@router.post("/auth/logout")
def logout_v2(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    raw_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if raw_token:
        token_hash = _hash_refresh_token(raw_token)
        rt = db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).first()
        if rt and rt.revoked_at is None:
            rt.revoked_at = datetime.now(timezone.utc)
            db.commit()
    clear_refresh_cookie(response)
    return {"success": True, "message": "Sessão encerrada com sucesso."}


@router.get("/workspaces")
def listar_workspaces(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    """Lista workspaces diretos e carteiras de clientes BPO gerenciadas pelo usuário."""
    diretos = (
        db.query(UsuarioTenantRole, Tenant)
        .join(Tenant, Tenant.id == UsuarioTenantRole.tenant_id)
        .filter(UsuarioTenantRole.usuario_id == ctx.usuario.id, UsuarioTenantRole.ativo.is_(True))
        .all()
    )

    workspaces_map: dict[str, dict] = {}
    bpo_ids = []
    for mem, ten in diretos:
        workspaces_map[ten.id] = {
            "tenant_id": ten.id,
            "nome_fantasia": ten.nome_fantasia,
            "slug": ten.slug,
            "documento": ten.documento or "",
            "role": mem.role,
            "via_bpo": False,
            "is_bpo_partner": ten.is_bpo_partner,
            "ativo_atual": ten.id == ctx.tenant_id,
        }
        if ten.is_bpo_partner and mem.role in ("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO", "CONTADOR_LEITURA"):
            bpo_ids.append((ten.id, mem.role))

    for bpo_id, bpo_role in bpo_ids:
        clientes = db.query(Tenant).filter(Tenant.parent_bpo_tenant_id == bpo_id).all()
        for cli in clientes:
            if cli.id not in workspaces_map:
                workspaces_map[cli.id] = {
                    "tenant_id": cli.id,
                    "nome_fantasia": cli.nome_fantasia,
                    "slug": cli.slug,
                    "documento": cli.documento or "",
                    "role": bpo_role,
                    "via_bpo": True,
                    "is_bpo_partner": cli.is_bpo_partner,
                    "ativo_atual": cli.id == ctx.tenant_id,
                }

    return {"success": True, "workspaces": list(workspaces_map.values())}


@router.post("/auth/switch-tenant")
def switch_tenant(
    req: SwitchTenantRequest,
    request: Request,
    response: Response,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    role_alvo = _resolver_role_no_tenant(db, ctx.usuario.id, req.target_tenant_id)
    if not role_alvo:
        raise HTTPException(status_code=403, detail="Você não possui acesso autorizado ao workspace solicitado.")

    tenant = db.query(Tenant).filter(Tenant.id == req.target_tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Workspace não encontrado.")
    if (tenant.status_assinatura or "").upper() == "SUSPENDED":
        from .superadmin import is_superadmin_email

        if not is_superadmin_email(ctx.usuario.email):
            raise HTTPException(
                status_code=403,
                detail="Acesso temporariamente suspenso. Fale com o suporte Brocollis no WhatsApp (71) 99104-5869.",
            )

    set_rls_context(db, tenant.id)
    ip = extrair_ip(request)
    access_token, raw_refresh, _ = emitir_par_tokens(
        db=db,
        usuario=ctx.usuario,
        tenant_id=tenant.id,
        role=role_alvo,
        user_agent=request.headers.get("user-agent", ""),
        ip_origem=ip,
    )
    registrar_audit_v2(
        db,
        tenant.id,
        ctx.usuario,
        "SWITCH_TENANT",
        "tenants",
        tenant.id,
        dados_antes={"tenant_id": ctx.tenant_id},
        dados_depois={"tenant_id": tenant.id, "role": role_alvo},
        ip=ip,
    )
    db.commit()

    set_refresh_cookie(response, raw_refresh)
    return {
        "success": True,
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "tenant": {"id": tenant.id, "nome_fantasia": tenant.nome_fantasia, "slug": tenant.slug, "documento": tenant.documento or ""},
        "role": role_alvo,
    }


@router.get("/empresas")
def listar_empresas_v2(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    empresas = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id).order_by(Empresa.nome_fantasia).all()
    return {
        "success": True,
        "empresas": [
            {
                "id": e.id,
                "razao_social": e.razao_social,
                "nome_fantasia": e.nome_fantasia,
                "cnpj": e.cnpj,
                "regime_tributario": e.regime_tributario,
                "cidade": e.cidade,
                "uf": e.uf,
            }
            for e in empresas
        ],
    }


@router.post("/empresas", status_code=status.HTTP_201_CREATED)
def criar_empresa_v2(
    req: EmpresaCreateRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    if not validar_cnpj(req.cnpj):
        raise HTTPException(status_code=422, detail="CNPJ inválido.")
    cnpj_limpo = limpar_documento(req.cnpj)

    if db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.cnpj == cnpj_limpo).first():
        raise HTTPException(status_code=409, detail="CNPJ já cadastrado neste workspace.")

    from ...core.plan_limits import verificar_limite_plano

    verificar_limite_plano(db, ctx.tenant_id, "empresas")

    empresa = Empresa(
        tenant_id=ctx.tenant_id,
        razao_social=req.razao_social.strip(),
        nome_fantasia=req.nome_fantasia.strip(),
        cnpj=cnpj_limpo,
        regime_tributario=req.regime_tributario,
        cidade=req.cidade,
        uf=req.uf,
        cep=req.cep,
    )
    db.add(empresa)
    db.flush()
    registrar_audit_v2(db, ctx.tenant_id, ctx.usuario, "CRIAR_EMPRESA", "empresas", empresa.id, ip=extrair_ip(request))
    db.commit()
    return {"success": True, "id": empresa.id, "cnpj": empresa.cnpj}


@router.get("/centros-custo")
def listar_centros_custo_v2(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    itens = (
        db.query(CentroCusto)
        .filter(CentroCusto.tenant_id == ctx.tenant_id)
        .order_by(CentroCusto.codigo.asc())
        .all()
    )
    return {
        "success": True,
        "centros_custo": [
            {
                "id": c.id,
                "empresa_id": c.empresa_id,
                "codigo": c.codigo,
                "nome": c.nome,
                "tipo_unidade": c.tipo_unidade,
                "bloco": c.bloco or "LOJAS_CANAIS",
                "orcamento_mensal": float(c.orcamento_mensal or 0),
                "responsavel": c.responsavel or "",
                "ativo": bool(c.ativo),
            }
            for c in itens
        ],
    }


@router.post("/centros-custo", status_code=status.HTTP_201_CREATED)
def criar_centro_custo_v2(
    req: CentroCustoCreateRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    emp = db.query(Empresa).filter(Empresa.id == req.empresa_id, Empresa.tenant_id == ctx.tenant_id).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empresa não encontrada neste workspace.")

    cc = CentroCusto(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        codigo=req.codigo.strip().upper(),
        nome=req.nome.strip(),
        tipo_unidade=req.tipo_unidade,
        bloco=getattr(req, "bloco", "LOJAS_CANAIS") or "LOJAS_CANAIS",
        orcamento_mensal=to_dec(getattr(req, "orcamento_mensal", 0) or 0),
        responsavel=(getattr(req, "responsavel", None) or "").strip()[:120] or None,
    )
    db.add(cc)
    db.flush()
    cc_id = cc.id
    cc_cod = cc.codigo
    db.commit()
    return {"success": True, "id": cc_id, "codigo": cc_cod}


class CentroCustoUpdateRequest(BaseModel):
    nome: Optional[str] = None
    bloco: Optional[str] = None
    orcamento_mensal: Optional[Decimal] = None
    responsavel: Optional[str] = None
    ativo: Optional[bool] = None


@router.put("/centros-custo/{cc_id}")
def atualizar_centro_custo_v2(
    cc_id: str,
    req: CentroCustoUpdateRequest,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cc = db.query(CentroCusto).filter(CentroCusto.id == cc_id, CentroCusto.tenant_id == ctx.tenant_id).first()
    if not cc:
        raise HTTPException(status_code=404, detail="Centro de custo não encontrado.")
    if req.nome is not None and req.nome.strip():
        cc.nome = req.nome.strip()[:150]
    if req.bloco is not None and req.bloco.strip():
        cc.bloco = req.bloco.strip().upper()[:40]
    if req.orcamento_mensal is not None:
        cc.orcamento_mensal = to_dec(req.orcamento_mensal)
    if req.responsavel is not None:
        cc.responsavel = req.responsavel.strip()[:120] or None
    if req.ativo is not None:
        cc.ativo = bool(req.ativo)
    db.flush()
    payload = {
        "id": cc.id,
        "codigo": cc.codigo,
        "nome": cc.nome,
        "bloco": cc.bloco,
        "orcamento_mensal": float(cc.orcamento_mensal or 0),
        "responsavel": cc.responsavel or "",
        "ativo": bool(cc.ativo),
    }
    db.commit()
    return {"success": True, "centro_custo": payload}


@router.post("/centros-custo/padronizar-estrutura")
def padronizar_centros_custo_v2(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """
    Aplica de forma idempotente a árvore oficial de 20 Centros de Custo (Blocos 100/200/300):
      - 101..107: Lojas & Canais de Venda
      - 201..206: Estilo, Planejamento, Compras, Produção, Suprimentos, Logística
      - 301..307: Marketing, Comercial, Adm/Fin, DP, TI, Diretoria, Corporativo
    """
    from ...core.dre_engine import obter_centros_custo_padrao

    tenant_obj = db.query(Tenant).filter(Tenant.id == ctx.tenant_id).first()
    specs_cc = obter_centros_custo_padrao(tenant_obj.nome_fantasia if tenant_obj else "")

    emp = (
        db.query(Empresa)
        .filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True))
        .order_by(Empresa.criado_em.asc())
        .first()
    )
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa encontrada neste workspace.")

    existentes = {
        c.codigo.upper(): c
        for c in db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    }
    criados = 0
    atualizados = 0
    for spec in specs_cc:
        cod = spec["codigo"].upper()
        if cod in existentes:
            row = existentes[cod]
            if not row.bloco or row.bloco == "LOJAS_CANAIS":
                row.bloco = spec["bloco"]
            if not row.responsavel:
                row.responsavel = spec["responsavel"]
            atualizados += 1
        else:
            db.add(
                CentroCusto(
                    tenant_id=ctx.tenant_id,
                    empresa_id=emp.id,
                    codigo=cod,
                    nome=spec["nome"],
                    tipo_unidade=spec["tipo_unidade"],
                    bloco=spec["bloco"],
                    orcamento_mensal=Decimal("0.00"),
                    responsavel=spec["responsavel"],
                    ativo=True,
                )
            )
            criados += 1
    db.flush()
    todos = (
        db.query(CentroCusto)
        .filter(CentroCusto.tenant_id == ctx.tenant_id)
        .order_by(CentroCusto.codigo.asc())
        .all()
    )
    lista = [
        {
            "id": c.id,
            "empresa_id": c.empresa_id,
            "codigo": c.codigo,
            "nome": c.nome,
            "tipo_unidade": c.tipo_unidade,
            "bloco": c.bloco or "LOJAS_CANAIS",
            "orcamento_mensal": float(c.orcamento_mensal or 0),
            "responsavel": c.responsavel or "",
            "ativo": bool(c.ativo),
        }
        for c in todos
    ]
    db.commit()
    return {"success": True, "criados": criados, "atualizados": atualizados, "centros_custo": lista}


@router.get("/usuarios")
def listar_usuarios_tenant(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR")),
    db: Session = Depends(get_db),
):
    membros = (
        db.query(UsuarioTenantRole, Usuario)
        .join(Usuario, Usuario.id == UsuarioTenantRole.usuario_id)
        .filter(UsuarioTenantRole.tenant_id == ctx.tenant_id)
        .order_by(Usuario.nome.asc())
        .all()
    )
    return {
        "success": True,
        "usuarios": [
            {
                "id": usr.id,
                "nome": usr.nome,
                "email": usr.email,
                "role": mem.role,
                "ativo": mem.ativo and usr.ativo,
            }
            for mem, usr in membros
        ],
    }


@router.post("/usuarios", status_code=status.HTTP_201_CREATED)
def criar_usuario_tenant(
    req: UsuarioTenantCreateRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    role_norm = req.role.strip().upper()
    if role_norm not in ROLES_VALIDOS:
        raise HTTPException(status_code=422, detail=f"Papel inválido. Permitidos: {sorted(ROLES_VALIDOS)}")
    if len(req.senha or "") < 8:
        raise HTTPException(status_code=422, detail="A senha deve ter no mínimo 8 caracteres.")

    email_clean = req.email.strip().lower()
    if db.query(Usuario).filter(Usuario.email == email_clean).first():
        raise HTTPException(status_code=409, detail="E-mail já cadastrado no sistema.")

    from ...core.plan_limits import verificar_limite_plano

    verificar_limite_plano(db, ctx.tenant_id, "usuarios")

    usr = Usuario(
        nome=req.nome.strip(),
        email=email_clean,
        senha_hash=gerar_hash_senha(req.senha),
        ativo=True,
    )
    db.add(usr)
    db.flush()

    db.add(
        UsuarioTenantRole(
            tenant_id=ctx.tenant_id,
            usuario_id=usr.id,
            role=role_norm,
            ativo=True,
        )
    )
    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CRIAR_USUARIO_TENANT",
        "usuarios",
        usr.id,
        dados_depois={"email": email_clean, "role": role_norm},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": usr.id, "email": usr.email, "role": role_norm}


class UsuarioTenantUpdateRequest(BaseModel):
    role: Optional[str] = None
    ativo: Optional[bool] = None


@router.patch("/usuarios/{usuario_id}")
def atualizar_usuario_tenant(
    usuario_id: str,
    req: UsuarioTenantUpdateRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    mem = (
        db.query(UsuarioTenantRole)
        .filter(UsuarioTenantRole.tenant_id == ctx.tenant_id, UsuarioTenantRole.usuario_id == usuario_id)
        .first()
    )
    if not mem:
        raise HTTPException(status_code=404, detail="Usuário não encontrado neste workspace.")

    if usuario_id == ctx.usuario.id:
        if req.ativo is False:
            raise HTTPException(status_code=400, detail="Você não pode desativar seu próprio usuário.")
        if req.role and req.role.strip().upper() != "OWNER":
            raise HTTPException(status_code=400, detail="Você não pode remover seu próprio perfil OWNER.")

    antes = {"role": mem.role, "ativo": mem.ativo}
    if req.role is not None:
        role_norm = req.role.strip().upper()
        if role_norm not in ROLES_VALIDOS:
            raise HTTPException(status_code=422, detail=f"Papel inválido. Permitidos: {sorted(ROLES_VALIDOS)}")
        mem.role = role_norm
    if req.ativo is not None:
        mem.ativo = bool(req.ativo)

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "ATUALIZAR_USUARIO_TENANT",
        "usuarios",
        usuario_id,
        dados_antes=antes,
        dados_depois={"role": mem.role, "ativo": mem.ativo},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "id": usuario_id, "role": mem.role, "ativo": mem.ativo}


class SolicitarResetSenhaIn(BaseModel):
    email: str


class RedefinirSenhaIn(BaseModel):
    token: str
    nova_senha: str


@router.post("/auth/solicitar-reset-senha")
def solicitar_reset_senha(
    body: SolicitarResetSenhaIn,
    request: Request,
    db: Session = Depends(get_db),
):
    """Gera token assinado de 30 minutos para recuperação de senha self-service (custo zero)."""
    import os
    from ...core.security import criar_token_jwt

    ip = extrair_ip(request)
    if not login_rate_limiter.permitir(f"reset:{ip}"):
        raise HTTPException(status_code=429, detail="Muitas solicitações de recuperação. Aguarde alguns minutos.")

    email_clean = (body.email or "").strip().lower()
    usr = db.query(Usuario).filter(Usuario.email == email_clean, Usuario.ativo.is_(True)).first()
    token_reset = None
    if usr:
        token_reset = criar_token_jwt(
            {"sub": usr.id, "email": usr.email},
            exp_segundos=1800,
            token_type="password_reset",
        )
        # Se SMTP estiver configurado no ambiente, dispara e-mail sem custo de plataforma
        smtp_host = (os.getenv("SMTP_HOST") or "").strip()
        if smtp_host and os.getenv("SMTP_USER") and os.getenv("SMTP_PASS"):
            try:
                import smtplib
                from email.message import EmailMessage

                msg = EmailMessage()
                msg["Subject"] = "JR FinCloud — Código de Recuperação de Senha"
                msg["From"] = os.getenv("SMTP_FROM") or os.getenv("SMTP_USER")
                msg["To"] = usr.email
                msg.set_content(
                    f"Olá {usr.nome},\n\nUse o código abaixo (válido por 30 minutos) para redefinir sua senha no JR FinCloud:\n\n{token_reset}\n"
                )
                with smtplib.SMTP(smtp_host, int(os.getenv("SMTP_PORT", "587")), timeout=10) as s:
                    s.starttls()
                    s.login(os.getenv("SMTP_USER", ""), os.getenv("SMTP_PASS", ""))
                    s.send_message(msg)
            except Exception:
                pass

    env = (os.getenv("ENV") or os.getenv("RAILWAY_ENVIRONMENT") or "development").strip().lower()
    resp: dict = {
        "success": True,
        "mensagem": "Se o e-mail estiver cadastrado, enviamos as instruções de recuperação válidas por 30 minutos.",
    }
    if env != "production" and token_reset:
        resp["reset_token_dev"] = token_reset
    return resp


@router.post("/auth/redefinir-senha")
def redefinir_senha(
    body: RedefinirSenhaIn,
    db: Session = Depends(get_db),
):
    from ...core.security import decodificar_token_jwt

    if len(body.nova_senha or "") < 8:
        raise HTTPException(status_code=422, detail="A nova senha deve ter no mínimo 8 caracteres.")

    payload = decodificar_token_jwt(body.token.strip(), expected_type="password_reset")
    if not payload or not payload.get("sub"):
        raise HTTPException(status_code=400, detail="Código de recuperação inválido ou expirado.")

    usr = db.query(Usuario).filter(Usuario.id == payload["sub"], Usuario.ativo.is_(True)).first()
    if not usr:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")

    usr.senha_hash = gerar_hash_senha(body.nova_senha)
    # Revoga todos os refresh tokens ativos do usuário por segurança
    db.query(RefreshToken).filter(RefreshToken.usuario_id == usr.id, RefreshToken.revoked_at.is_(None)).update(
        {"revoked_at": datetime.now(timezone.utc)}
    )
    db.commit()
    return {"success": True, "mensagem": "Senha redefinida com sucesso! Faça login com a nova senha."}


@router.get("/assinatura")
def obter_assinatura_v2(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    from ...core.plan_limits import obter_resumo_assinatura

    return {"success": True, **obter_resumo_assinatura(db, ctx.tenant_id)}


@router.get("/auth/onboarding-templates")
def listar_onboarding_templates_publico():
    """Catálogo público de segmentos disponíveis no Wizard Self-Service (Trial 14 dias)."""
    from ...core.plan_limits import TEMPLATES_PLANO_CONTAS

    return {
        "success": True,
        "templates": [
            {
                "codigo": k,
                "nome": v["nome"],
                "descricao": v["descricao"],
                "qtd_contas": len(v["contas"]),
            }
            for k, v in TEMPLATES_PLANO_CONTAS.items()
        ],
    }


@router.get("/workspaces/backup-lgpd")
def exportar_backup_lgpd_tenant(
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    """Exporta pacote portátil LGPD (.ZIP) em memória com todos os dados auditáveis do workspace."""
    import io
    import json
    import zipfile
    from ...db.models import AuditLog, PedidoCompra, PlanoConta, Titulo, TituloRateio

    def _dump(obj: object) -> str:
        return json.dumps(obj, ensure_ascii=False, indent=2, default=str)

    tenant_obj = db.query(Tenant).filter(Tenant.id == ctx.tenant_id).first()
    tenant_nome = tenant_obj.nome_fantasia if tenant_obj else ctx.tenant_id
    tenant_slug = tenant_obj.slug if tenant_obj else ctx.tenant_id[:8]

    empresas = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id).all()
    ccs = db.query(CentroCusto).filter(CentroCusto.tenant_id == ctx.tenant_id).all()
    planos = db.query(PlanoConta).filter(PlanoConta.tenant_id == ctx.tenant_id).all()
    titulos = db.query(Titulo).filter(Titulo.tenant_id == ctx.tenant_id).all()
    rateios = db.query(TituloRateio).filter(TituloRateio.tenant_id == ctx.tenant_id).all()
    pedidos = db.query(PedidoCompra).filter(PedidoCompra.tenant_id == ctx.tenant_id).all()
    audits = (
        db.query(AuditLog)
        .filter(AuditLog.tenant_id == ctx.tenant_id)
        .order_by(AuditLog.criado_em.desc())
        .limit(5000)
        .all()
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "manifest.json",
            _dump({
                "gerado_em_utc": datetime.now(timezone.utc).isoformat(),
                "tenant_id": ctx.tenant_id,
                "tenant_nome": tenant_nome,
                "solicitado_por": ctx.usuario.email,
                "totais": {
                    "empresas": len(empresas),
                    "centros_custo": len(ccs),
                    "plano_contas": len(planos),
                    "titulos": len(titulos),
                    "rateios": len(rateios),
                    "pedidos_compra": len(pedidos),
                    "audit_logs": len(audits),
                },
            }),
        )
        zf.writestr(
            "empresas.json",
            _dump([
                {
                    "id": e.id,
                    "razao_social": e.razao_social,
                    "nome_fantasia": e.nome_fantasia,
                    "cnpj": e.cnpj,
                    "regime_tributario": e.regime_tributario,
                    "ativo": e.ativo,
                }
                for e in empresas
            ]),
        )
        zf.writestr(
            "centros_custo.json",
            _dump([
                {"id": c.id, "empresa_id": c.empresa_id, "codigo": c.codigo, "nome": c.nome, "tipo_unidade": c.tipo_unidade}
                for c in ccs
            ]),
        )
        zf.writestr(
            "plano_contas.json",
            _dump([
                {"id": p.id, "codigo": p.codigo, "nome": p.nome, "tipo": p.tipo, "dre_grupo": p.dre_grupo}
                for p in planos
            ]),
        )
        zf.writestr(
            "titulos.json",
            _dump([
                {
                    "id": t.id,
                    "tipo_movimento": t.tipo_movimento,
                    "tipo_documento": t.tipo_documento,
                    "numero_documento": t.numero_documento,
                    "favorecido_nome": t.favorecido_nome,
                    "dt_emissao": t.dt_emissao.isoformat() if t.dt_emissao else None,
                    "dt_vencimento": t.dt_vencimento.isoformat() if t.dt_vencimento else None,
                    "dt_pagamento": t.dt_pagamento.isoformat() if t.dt_pagamento else None,
                    "valor_bruto": str(t.valor_bruto),
                    "valor_liquido": str(t.valor_liquido),
                    "status": t.status,
                    "conciliado": bool(t.conciliado),
                    "descricao": t.descricao,
                }
                for t in titulos
            ]),
        )
        zf.writestr(
            "rateios.json",
            _dump([
                {
                    "id": r.id,
                    "titulo_id": r.titulo_id,
                    "centro_custo_id": r.centro_custo_id,
                    "plano_conta_id": r.plano_conta_id,
                    "valor": str(r.valor),
                    "rubrica": r.rubrica,
                }
                for r in rateios
            ]),
        )
        zf.writestr(
            "pedidos_compra.json",
            _dump([
                {
                    "id": p.id,
                    "numero_po": p.numero_po,
                    "fornecedor_nome": p.fornecedor_nome,
                    "descricao": p.descricao,
                    "valor_previsto": str(p.valor_previsto),
                    "status": p.status,
                    "role_aprovador_exigido": p.role_aprovador_exigido,
                }
                for p in pedidos
            ]),
        )
        zf.writestr(
            "audit_logs.json",
            _dump([
                {
                    "id": a.id,
                    "acao": a.acao,
                    "entidade": a.entidade,
                    "entidade_id": a.entidade_id,
                    "usuario_email": a.usuario_email,
                    "ip_origem": a.ip_origem,
                    "criado_em": a.criado_em.isoformat() if a.criado_em else None,
                }
                for a in audits
            ]),
        )

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "EXPORTAR_BACKUP_LGPD",
        "tenants",
        ctx.tenant_id,
        dados_depois={"qtd_titulos": len(titulos), "qtd_empresas": len(empresas)},
        ip=extrair_ip(request),
    )
    db.commit()

    nome_arq = f"backup_lgpd_{tenant_slug}_{datetime.now(timezone.utc).strftime('%Y%m%d')}.zip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{nome_arq}"'},
    )


class MfaConfirmarIn(BaseModel):
    codigo: str


@router.post("/auth/mfa/iniciar")
def iniciar_mfa_totp(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    """Gera segredo TOTP (RFC 6238) e URI otpauth:// para ativar 2FA (Google Authenticator / Authy)."""
    from ...core.totp_mfa import gerar_segredo_totp, gerar_uri_totp

    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Workspace não encontrado.")

    segredo = gerar_segredo_totp()
    cfg = dict(tenant.config_json or {})
    mfa_map = dict(cfg.get("mfa_secrets") or {})
    mfa_map[ctx.usuario.id] = segredo
    cfg["mfa_secrets"] = mfa_map
    tenant.config_json = cfg
    db.commit()

    return {
        "success": True,
        "secret": segredo,
        "otpauth_uri": gerar_uri_totp(segredo, ctx.usuario.email),
    }


@router.post("/auth/mfa/confirmar")
def confirmar_mfa_totp(
    body: MfaConfirmarIn,
    request: Request,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
):
    from ...core.totp_mfa import verificar_codigo_totp

    tenant = db.query(Tenant).filter(Tenant.id == ctx.tenant_id).first()
    segredo = ((tenant.config_json or {}).get("mfa_secrets") or {}).get(ctx.usuario.id) if tenant else None
    if not segredo or not verificar_codigo_totp(segredo, body.codigo):
        raise HTTPException(status_code=400, detail="Código 2FA inválido ou expirado.")

    usr = db.query(Usuario).filter(Usuario.id == ctx.usuario.id).first()
    if usr:
        usr.mfa_enabled = True
    registrar_audit_v2(
        db, ctx.tenant_id, ctx.usuario, "ATIVAR_MFA_TOTP", "usuarios", ctx.usuario.id, ip=extrair_ip(request)
    )
    db.commit()
    return {"success": True, "mfa_enabled": True}


@router.post("/workspaces/lgpd/anonimizar")
def anonimizar_dados_lgpd_tenant(
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER")),
    db: Session = Depends(get_db),
):
    """LGPD Art. 18: anonimiza dados pessoais em títulos cancelados/excluídos preservando integridade contábil."""
    from ...db.models import Titulo

    tits_canc = (
        db.query(Titulo)
        .filter(
            Titulo.tenant_id == ctx.tenant_id,
            (Titulo.deleted_at.isnot(None)) | (Titulo.status == "CANCELADO"),
        )
        .all()
    )
    qtd_anon = 0
    for t in tits_canc:
        if t.favorecido_nome != "[ANONIMIZADO LGPD]":
            t.favorecido_nome = "[ANONIMIZADO LGPD]"
            t.favorecido_doc = None
            t.pix_chave = None
            t.observacao = "Dados pessoais anonimizados conforme Art. 18 LGPD"
            qtd_anon += 1

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LGPD_ANONIMIZACAO",
        "tenants",
        ctx.tenant_id,
        dados_depois={"titulos_anonimizados": qtd_anon},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"success": True, "titulos_anonimizados": qtd_anon}
