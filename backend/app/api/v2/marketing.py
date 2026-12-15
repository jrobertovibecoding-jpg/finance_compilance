import base64
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
import re
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...core.auth_v2 import TenantContext, require_v2_roles
from ...core.marketing_inbox import (
    _fornecedor_eh_invalido,
    _split_csv_tokens,
    buscar_emails_imap,
    criptografar_segredo_imap,
    descriptografar_segredo_imap,
    detectar_decisao_coordenador,
    extrair_dados_anexo_marketing,
    extrair_dados_pdf_marketing,
    extrair_dados_texto_marketing,
    normalizar_assunto,
    normalizar_thread_key,
    parse_eml_bytes,
)
from ...db.models import (
    Empresa,
    MarketingAnexo,
    MarketingConfig,
    MarketingSolicitacao,
    Titulo,
)
from ...db.session import get_db
from .deps import extrair_ip, registrar_audit_v2, to_dec

router = APIRouter(prefix="/marketing", tags=["Marketing (Inbox E-mail & Aprovação)"])


class MarketingConfigRequest(BaseModel):
    imap_host: str = Field(default="outlook.office365.com", max_length=120)
    imap_port: int = Field(default=993, ge=1, le=65535)
    imap_user: str = Field(default="", max_length=180)
    imap_password: Optional[str] = Field(default=None, max_length=300)
    imap_pasta: str = Field(default="INBOX", max_length=120)
    coordenador_emails: str = Field(default="")
    remetentes_marketing: str = Field(default="")
    palavras_aprovacao: str = Field(
        default="podemos seguir,aprovado,aprovada,autorizado,autorizada,de acordo,pode seguir,pode pagar,ok pode,liberado"
    )
    palavras_reprovacao: str = Field(
        default="reprovado,reprovada,nao aprovo,não aprovo,cancelar,cancelado,recusado,segurar"
    )
    orcamento_mensal: float = Field(default=0.0, ge=0.0)


class DecisaoSolicitacaoRequest(BaseModel):
    acao: str = Field(..., pattern="^(APROVAR|REPROVAR|ARQUIVAR|REABRIR)$")
    observacao: Optional[str] = Field(default="", max_length=500)


class LancarTituloMarketingRequest(BaseModel):
    fornecedor: Optional[str] = Field(default=None, max_length=200)
    valor: Optional[float] = Field(default=None, gt=0)
    dt_vencimento: Optional[str] = Field(default=None, max_length=20)
    forma_pgto: Optional[str] = Field(default=None, max_length=30)
    cod_barras: Optional[str] = Field(default=None, max_length=120)
    pix_chave: Optional[str] = Field(default=None, max_length=500)
    filial: Optional[str] = Field(default=None, max_length=80)
    observacao: Optional[str] = Field(default=None, max_length=1000)


def _obter_ou_criar_config(db: Session, tenant_id: str) -> MarketingConfig:
    cfg = db.query(MarketingConfig).filter(MarketingConfig.tenant_id == tenant_id).first()
    if not cfg:
        env_user = os.getenv("MARKETING_IMAP_USER") or os.getenv("EMAIL_REMETENTE") or ""
        env_host = os.getenv("MARKETING_IMAP_HOST") or os.getenv("IMAP_HOST") or ("mail.boah.com.br" if env_user.endswith("@boah.com.br") else "mail.boah.com.br")
        env_port = int(os.getenv("MARKETING_IMAP_PORT") or "993")
        env_pass = os.getenv("MARKETING_IMAP_SENHA") or os.getenv("EMAIL_SENHA") or ""
        cfg = MarketingConfig(
            tenant_id=tenant_id,
            imap_host=env_host,
            imap_port=env_port,
            imap_user=env_user.strip().lower(),
            imap_password_enc=criptografar_segredo_imap(env_pass) if env_pass else None,
            imap_pasta="INBOX",
            coordenador_emails="",
            remetentes_marketing="",
            orcamento_mensal=Decimal("0.00"),
        )
        db.add(cfg)
        db.flush()
    return cfg


def _serializar_config(cfg: MarketingConfig) -> dict[str, Any]:
    return {
        "imap_host": cfg.imap_host,
        "imap_port": cfg.imap_port,
        "imap_user": cfg.imap_user,
        "tem_senha": bool(cfg.imap_password_enc),
        "imap_pasta": cfg.imap_pasta,
        "coordenador_emails": cfg.coordenador_emails,
        "remetentes_marketing": cfg.remetentes_marketing,
        "palavras_aprovacao": cfg.palavras_aprovacao,
        "palavras_reprovacao": cfg.palavras_reprovacao,
        "orcamento_mensal": float(cfg.orcamento_mensal or 0),
        "ultima_sync": cfg.ultima_sync.isoformat() if cfg.ultima_sync else None,
        "ultimo_status": cfg.ultimo_status or "",
    }


def _serializar_solicitacao(sol: MarketingSolicitacao, anexos: list[MarketingAnexo]) -> dict[str, Any]:
    hoje_str = date.today().isoformat()
    limite_urg_str = (date.today() + timedelta(days=3)).isoformat()
    venc = (sol.dt_vencimento_sugerida or "").strip()
    urgente = bool(
        sol.status == "AGUARDANDO_APROVACAO"
        and venc
        and len(venc) >= 10
        and venc[:10] <= limite_urg_str
    )
    vencido = bool(
        sol.status in ("AGUARDANDO_APROVACAO", "APROVADO_COORDENADOR")
        and venc
        and len(venc) >= 10
        and venc[:10] < hoje_str
    )
    return {
        "id": sol.id,
        "thread_key": sol.thread_key,
        "assunto": sol.assunto,
        "remetente_nome": sol.remetente_nome or "",
        "remetente_email": sol.remetente_email or "",
        "corpo_resumo": sol.corpo_resumo or "",
        "data_email": sol.data_email.isoformat() if sol.data_email else None,
        "fornecedor_sugerido": sol.fornecedor_sugerido or "",
        "valor_sugerido": float(sol.valor_sugerido or 0),
        "dt_vencimento_sugerida": venc,
        "codigo_barras_sugerido": sol.codigo_barras_sugerido or "",
        "pix_sugerido": sol.pix_sugerido or "",
        "filial_sugerida": sol.filial_sugerida or "",
        "status": sol.status,
        "aprovador_nome": sol.aprovador_nome or "",
        "aprovador_email": sol.aprovador_email or "",
        "data_aprovacao": sol.data_aprovacao.isoformat() if sol.data_aprovacao else None,
        "texto_aprovacao": sol.texto_aprovacao or "",
        "titulo_id": sol.titulo_id,
        "urgente": urgente,
        "vencido": vencido,
        "anexos": [
            {
                "id": a.id,
                "nome_arquivo": a.nome_arquivo,
                "content_type": a.content_type,
                "tamanho_bytes": a.tamanho_bytes,
            }
            for a in anexos
        ],
    }


def _aplicar_extracao_solicitacao(
    sol: MarketingSolicitacao,
    dados: dict[str, Any],
    sobrescrever_invalido: bool = False,
) -> bool:
    """Aplica dados extraídos (valor, vencimento, boleto, PIX, fornecedor) sem apagar dados válidos já preenchidos."""
    alterou = False

    if sobrescrever_invalido and sol.codigo_barras_sugerido:
        digs_atual = re.sub(r"\D", "", sol.codigo_barras_sugerido)
        if len(digs_atual) == 44:
            sol.codigo_barras_sugerido = None
            alterou = True

    if sobrescrever_invalido and sol.fornecedor_sugerido and _fornecedor_eh_invalido(sol.fornecedor_sugerido):
        sol.fornecedor_sugerido = None
        alterou = True

    if dados.get("valor") and Decimal(sol.valor_sugerido or 0) <= 0:
        sol.valor_sugerido = dados["valor"]
        alterou = True
    if dados.get("dt_vencimento") and not sol.dt_vencimento_sugerida:
        sol.dt_vencimento_sugerida = dados["dt_vencimento"]
        alterou = True
    if dados.get("codigo_barras") and not sol.codigo_barras_sugerido:
        sol.codigo_barras_sugerido = dados["codigo_barras"]
        alterou = True
    if dados.get("pix") and not sol.pix_sugerido:
        sol.pix_sugerido = dados["pix"]
        alterou = True

    forn_cand = dados.get("fornecedor")
    if forn_cand and not _fornecedor_eh_invalido(forn_cand):
        if (
            not sol.fornecedor_sugerido
            or sol.fornecedor_sugerido == sol.remetente_nome
            or _fornecedor_eh_invalido(sol.fornecedor_sugerido)
        ):
            sol.fornecedor_sugerido = forn_cand[:200]
            alterou = True

    return alterou


def _processar_mensagem_marketing(
    db: Session,
    tenant_id: str,
    cfg: MarketingConfig,
    msg: dict[str, Any],
    forcar_criacao: bool = False,
) -> tuple[bool, bool]:
    """
    Processa um e-mail parseado. Retorna (criou_nova_solicitacao, atualizou_aprovacao).
    """
    thread_key = msg["thread_key"]
    sol = (
        db.query(MarketingSolicitacao)
        .filter(
            MarketingSolicitacao.tenant_id == tenant_id,
            MarketingSolicitacao.thread_key == thread_key,
        )
        .first()
    )

    remetente_email = (msg.get("remetente_email") or "").lower()
    remetentes_filtro = _split_csv_tokens(cfg.remetentes_marketing)
    coordenadores = _split_csv_tokens(cfg.coordenador_emails)

    decisao = detectar_decisao_coordenador(
        msg.get("corpo_novo") or "",
        remetente_email,
        cfg.coordenador_emails,
        cfg.palavras_aprovacao,
        cfg.palavras_reprovacao,
    )

    criou = False
    atualizou_decisao = False

    if sol is None:
        if (
            not forcar_criacao
            and (cfg.imap_pasta or "INBOX").strip().upper() == "INBOX"
            and remetentes_filtro
            and remetente_email not in remetentes_filtro
            and remetente_email not in coordenadores
        ):
            return False, False

        forn_inicial = (msg.get("remetente_nome") or "")[:200]
        if _fornecedor_eh_invalido(forn_inicial):
            forn_inicial = (msg.get("assunto") or "(Sem assunto)")[:200]

        sol = MarketingSolicitacao(
            tenant_id=tenant_id,
            thread_key=thread_key,
            message_id=msg.get("message_id") or None,
            assunto=(msg.get("assunto") or "(Sem assunto)")[:300],
            remetente_nome=(msg.get("remetente_nome") or "")[:180],
            remetente_email=remetente_email[:180],
            corpo_resumo=(msg.get("corpo_resumo") or "")[:2000],
            data_email=msg.get("data_email"),
            fornecedor_sugerido=forn_inicial,
            status="AGUARDANDO_APROVACAO",
        )
        db.add(sol)
        db.flush()
        criou = True

    # Salva anexos inéditos (deduplicados por nome + tamanho) e extrai metadados de PDFs
    existentes_rows = (
        db.query(MarketingAnexo)
        .filter(MarketingAnexo.tenant_id == tenant_id, MarketingAnexo.solicitacao_id == sol.id)
        .all()
    )
    anexos_existentes = {(a.nome_arquivo, a.tamanho_bytes) for a in existentes_rows}
    for anx in msg.get("anexos") or []:
        nome_anx = anx["nome_arquivo"]
        raw_anx = anx["conteudo"]
        chave_anx = (nome_anx, anx["tamanho_bytes"])
        if chave_anx not in anexos_existentes:
            db.add(
                MarketingAnexo(
                    tenant_id=tenant_id,
                    solicitacao_id=sol.id,
                    nome_arquivo=nome_anx,
                    content_type=anx["content_type"],
                    tamanho_bytes=anx["tamanho_bytes"],
                    conteudo_b64=base64.b64encode(raw_anx).decode("ascii"),
                )
            )
            anexos_existentes.add(chave_anx)

        dados_anx = extrair_dados_anexo_marketing(raw_anx, nome_anx, anx.get("content_type") or "")
        if dados_anx:
            _aplicar_extracao_solicitacao(sol, dados_anx, sobrescrever_invalido=True)

    dados_corpo = extrair_dados_texto_marketing(msg.get("corpo_resumo") or "")
    _aplicar_extracao_solicitacao(sol, dados_corpo, sobrescrever_invalido=True)
    if _fornecedor_eh_invalido(sol.fornecedor_sugerido):
        sol.fornecedor_sugerido = (sol.assunto or "")[:200]

    sol.qtd_anexos = len(anexos_existentes)

    if decisao and sol.status in ("AGUARDANDO_APROVACAO", "REPROVADO_COORDENADOR"):
        sol.status = decisao
        sol.aprovador_nome = (msg.get("remetente_nome") or remetente_email)[:180]
        sol.aprovador_email = remetente_email[:180]
        sol.data_aprovacao = msg.get("data_email") or datetime.now(timezone.utc)
        sol.texto_aprovacao = (msg.get("corpo_novo") or "")[:1000]
        atualizou_decisao = True

    return criou, atualizou_decisao


@router.get("/config")
def obter_config_marketing(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = _obter_ou_criar_config(db, ctx.tenant_id)
    db.commit()
    return _serializar_config(cfg)


@router.put("/config")
def salvar_config_marketing(
    req: MarketingConfigRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = _obter_ou_criar_config(db, ctx.tenant_id)
    cfg.imap_host = req.imap_host.strip()
    cfg.imap_port = req.imap_port
    cfg.imap_user = req.imap_user.strip().lower()
    if req.imap_password and req.imap_password.strip():
        cfg.imap_password_enc = criptografar_segredo_imap(req.imap_password.strip())
    cfg.imap_pasta = (req.imap_pasta or "INBOX").strip()
    cfg.coordenador_emails = req.coordenador_emails.strip()
    cfg.remetentes_marketing = req.remetentes_marketing.strip()
    cfg.palavras_aprovacao = req.palavras_aprovacao.strip()
    cfg.palavras_reprovacao = req.palavras_reprovacao.strip()
    cfg.orcamento_mensal = to_dec(req.orcamento_mensal)

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "CONFIG_MARKETING_INBOX",
        "marketing_configs",
        cfg.id,
        dados_depois={"imap_user": cfg.imap_user, "imap_pasta": cfg.imap_pasta, "orcamento_mensal": float(cfg.orcamento_mensal)},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True, "config": _serializar_config(cfg)}


@router.post("/sincronizar")
def sincronizar_outlook_marketing(
    dias: int = Query(default=30, ge=1, le=90),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = _obter_ou_criar_config(db, ctx.tenant_id)
    senha = descriptografar_segredo_imap(cfg.imap_password_enc)
    if not cfg.imap_user or not senha:
        raise HTTPException(
            status_code=400,
            detail="Configure o e-mail (ex.: contasapagar@boah.com.br) e a senha/App Password antes de sincronizar.",
        )

    try:
        mensagens = buscar_emails_imap(
            host=cfg.imap_host,
            port=cfg.imap_port,
            user=cfg.imap_user,
            password=senha,
            pasta=cfg.imap_pasta,
            dias_retroativos=dias,
        )
    except ValueError as ve:
        cfg.ultima_sync = datetime.now(timezone.utc)
        cfg.ultimo_status = f"Erro: {str(ve)[:220]}"
        db.commit()
        raise HTTPException(status_code=400, detail=str(ve))

    mensagens.sort(key=lambda m: m.get("data_email") or datetime.min.replace(tzinfo=timezone.utc))
    novos = 0
    aprovacoes = 0
    for msg in mensagens:
        c, a = _processar_mensagem_marketing(db, ctx.tenant_id, cfg, msg, forcar_criacao=False)
        if c:
            novos += 1
        if a:
            aprovacoes += 1

    cfg.ultima_sync = datetime.now(timezone.utc)
    cfg.ultimo_status = f"OK: {len(mensagens)} e-mails lidos, {novos} novas solicitações, {aprovacoes} aprovações detectadas."
    db.commit()
    return {
        "ok": True,
        "emails_lidos": len(mensagens),
        "novos": novos,
        "aprovacoes_detectadas": aprovacoes,
        "mensagem": cfg.ultimo_status,
    }


@router.post("/reanalisar")
def reanalisar_anexos_marketing(
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Reprocessa anexos PDF e corpo dos e-mails já salvos (não lançados) para extrair valor, vencimento e fornecedor."""
    sols = (
        db.query(MarketingSolicitacao)
        .filter(
            MarketingSolicitacao.tenant_id == ctx.tenant_id,
            MarketingSolicitacao.status != "LANCADO",
        )
        .all()
    )
    atualizadas = 0
    for sol in sols:
        mudou = False
        anexos = (
            db.query(MarketingAnexo)
            .filter(MarketingAnexo.tenant_id == ctx.tenant_id, MarketingAnexo.solicitacao_id == sol.id)
            .all()
        )
        vistos: set[tuple[str, int]] = set()
        for anx in anexos:
            chave = (anx.nome_arquivo, anx.tamanho_bytes)
            if chave in vistos:
                db.delete(anx)
                mudou = True
                continue
            vistos.add(chave)

            try:
                raw = base64.b64decode(anx.conteudo_b64.encode("ascii"))
                dados_anx = extrair_dados_anexo_marketing(raw, anx.nome_arquivo, anx.content_type or "")
                if dados_anx and _aplicar_extracao_solicitacao(sol, dados_anx, sobrescrever_invalido=True):
                    mudou = True
            except Exception:
                pass

        dados_corpo = extrair_dados_texto_marketing(sol.corpo_resumo or "")
        if _aplicar_extracao_solicitacao(sol, dados_corpo, sobrescrever_invalido=True):
            mudou = True

        if not sol.fornecedor_sugerido or _fornecedor_eh_invalido(sol.fornecedor_sugerido):
            sol.fornecedor_sugerido = (sol.assunto or "")[:200]
            mudou = True

        if sol.qtd_anexos != len(vistos):
            sol.qtd_anexos = len(vistos)
            mudou = True

        if mudou:
            atualizadas += 1

    db.commit()
    return {
        "ok": True,
        "analisadas": len(sols),
        "atualizadas": atualizadas,
    }


@router.post("/importar-eml")
async def importar_eml_ou_pdf_marketing(
    files: List[UploadFile] = File(...),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Permite arrastar arquivos .eml (salvos do Outlook) ou .pdf direto para a fila de Marketing."""
    cfg = _obter_ou_criar_config(db, ctx.tenant_id)
    novos = 0
    aprovacoes = 0

    for up in files:
        raw = await up.read()
        if not raw:
            continue
        fname = (up.filename or "arquivo").strip()
        lower = fname.lower()
        if lower.endswith(".eml"):
            msg = parse_eml_bytes(raw)
            c, a = _processar_mensagem_marketing(db, ctx.tenant_id, cfg, msg, forcar_criacao=True)
            if c:
                novos += 1
            if a:
                aprovacoes += 1
        elif lower.endswith(".pdf") or lower.endswith(".xml"):
            assunto = normalizar_assunto(fname.rsplit(".", 1)[0])
            ct_file = "application/xml" if lower.endswith(".xml") else "application/pdf"
            msg = {
                "message_id": "",
                "assunto": assunto,
                "thread_key": normalizar_thread_key(assunto),
                "remetente_nome": ctx.usuario.nome or "Importação Manual",
                "remetente_email": ctx.usuario.email,
                "data_email": datetime.now(timezone.utc),
                "corpo_novo": f"Arquivo importado manualmente: {fname}",
                "corpo_resumo": f"Arquivo importado manualmente: {fname}",
                "anexos": [
                    {
                        "nome_arquivo": fname[:240],
                        "content_type": ct_file,
                        "conteudo": raw,
                        "tamanho_bytes": len(raw),
                    }
                ],
            }
            c, _ = _processar_mensagem_marketing(db, ctx.tenant_id, cfg, msg, forcar_criacao=True)
            if c:
                novos += 1

    db.commit()
    return {"ok": True, "novos": novos, "aprovacoes_detectadas": aprovacoes}


@router.post("/solicitacoes/{sol_id}/extrair-anexos")
def extrair_anexos_solicitacao_marketing(
    sol_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    """Lê todos os anexos (PDF/boleto/XML) e corpo de uma solicitação específica e atualiza os valores sugeridos."""
    sol = (
        db.query(MarketingSolicitacao)
        .filter(MarketingSolicitacao.id == sol_id, MarketingSolicitacao.tenant_id == ctx.tenant_id)
        .first()
    )
    if not sol:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada.")

    anexos = (
        db.query(MarketingAnexo)
        .filter(MarketingAnexo.tenant_id == ctx.tenant_id, MarketingAnexo.solicitacao_id == sol.id)
        .all()
    )
    anexos_escaneados: list[str] = []
    for anx in anexos:
        try:
            raw = base64.b64decode(anx.conteudo_b64.encode("ascii"))
            dados_anx = extrair_dados_anexo_marketing(raw, anx.nome_arquivo, anx.content_type or "")
            if dados_anx.get("_texto_vazio"):
                anexos_escaneados.append(anx.nome_arquivo)
            if dados_anx:
                _aplicar_extracao_solicitacao(sol, dados_anx, sobrescrever_invalido=True)
        except Exception:
            pass

    dados_corpo = extrair_dados_texto_marketing(sol.corpo_resumo or "")
    _aplicar_extracao_solicitacao(sol, dados_corpo, sobrescrever_invalido=True)
    db.flush()
    out = {
        "ok": True,
        "valor_sugerido": float(to_dec(sol.valor_sugerido)),
        "dt_vencimento_sugerida": sol.dt_vencimento_sugerida,
        "codigo_barras_sugerido": sol.codigo_barras_sugerido,
        "pix_sugerido": sol.pix_sugerido,
        "fornecedor_sugerido": sol.fornecedor_sugerido,
        "anexos_escaneados": anexos_escaneados,
    }
    db.commit()
    return out


@router.get("/solicitacoes")
def listar_solicitacoes_marketing(
    status: Optional[str] = Query(default=None),
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    cfg = _obter_ou_criar_config(db, ctx.tenant_id)
    todas = (
        db.query(MarketingSolicitacao)
        .filter(MarketingSolicitacao.tenant_id == ctx.tenant_id)
        .order_by(desc(MarketingSolicitacao.data_email), desc(MarketingSolicitacao.criado_em))
        .all()
    )
    sol_ids = [s.id for s in todas]
    anexos_por_sol: dict[str, list[MarketingAnexo]] = {sid: [] for sid in sol_ids}
    if sol_ids:
        for anx in (
            db.query(MarketingAnexo)
            .filter(MarketingAnexo.tenant_id == ctx.tenant_id, MarketingAnexo.solicitacao_id.in_(sol_ids))
            .all()
        ):
            anexos_por_sol.setdefault(anx.solicitacao_id, []).append(anx)

    itens_serializados = [_serializar_solicitacao(s, anexos_por_sol.get(s.id, [])) for s in todas]

    aguardando_total = sum(x["valor_sugerido"] for x in itens_serializados if x["status"] == "AGUARDANDO_APROVACAO")
    aprovado_total = sum(x["valor_sugerido"] for x in itens_serializados if x["status"] == "APROVADO_COORDENADOR")
    lancado_total = sum(x["valor_sugerido"] for x in itens_serializados if x["status"] == "LANCADO")
    orcamento = float(cfg.orcamento_mensal or 0)
    comprometido = aguardando_total + aprovado_total + lancado_total

    filtrados = (
        [x for x in itens_serializados if x["status"] == status]
        if status and status != "TODOS"
        else [x for x in itens_serializados if x["status"] != "ARQUIVADO"]
    )

    return {
        "itens": filtrados,
        "resumo": {
            "orcamento_mensal": round(orcamento, 2),
            "aguardando_total": round(aguardando_total, 2),
            "aprovado_total": round(aprovado_total, 2),
            "lancado_total": round(lancado_total, 2),
            "comprometido_total": round(comprometido, 2),
            "saldo_disponivel": round(orcamento - comprometido, 2) if orcamento > 0 else 0.0,
            "qtd_aguardando": sum(1 for x in itens_serializados if x["status"] == "AGUARDANDO_APROVACAO"),
            "qtd_aprovadas": sum(1 for x in itens_serializados if x["status"] == "APROVADO_COORDENADOR"),
            "qtd_urgentes": sum(1 for x in itens_serializados if x["urgente"] or x["vencido"]),
        },
        "config": _serializar_config(cfg),
    }


@router.get("/anexos/{anexo_id}/download")
def download_anexo_marketing(
    anexo_id: str,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    anx = (
        db.query(MarketingAnexo)
        .filter(MarketingAnexo.id == anexo_id, MarketingAnexo.tenant_id == ctx.tenant_id)
        .first()
    )
    if not anx:
        raise HTTPException(status_code=404, detail="Anexo não encontrado.")
    raw = base64.b64decode(anx.conteudo_b64.encode("ascii"))
    return Response(
        content=raw,
        media_type=anx.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'inline; filename="{anx.nome_arquivo}"'},
    )


@router.post("/solicitacoes/{sol_id}/decisao")
def decidir_solicitacao_marketing(
    sol_id: str,
    req: DecisaoSolicitacaoRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    sol = (
        db.query(MarketingSolicitacao)
        .filter(MarketingSolicitacao.id == sol_id, MarketingSolicitacao.tenant_id == ctx.tenant_id)
        .first()
    )
    if not sol:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada.")

    mapa = {
        "APROVAR": "APROVADO_COORDENADOR",
        "REPROVAR": "REPROVADO_COORDENADOR",
        "ARQUIVAR": "ARQUIVADO",
        "REABRIR": "AGUARDANDO_APROVACAO",
    }
    sol.status = mapa[req.acao]
    if req.acao in ("APROVAR", "REPROVAR"):
        sol.aprovador_nome = ctx.usuario.nome or ctx.usuario.email
        sol.aprovador_email = ctx.usuario.email
        sol.data_aprovacao = datetime.now(timezone.utc)
        if req.observacao:
            sol.texto_aprovacao = req.observacao.strip()

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        f"MARKETING_{req.acao}",
        "marketing_solicitacoes",
        sol.id,
        dados_depois={"status": sol.status},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True, "status": sol.status}


@router.post("/solicitacoes/{sol_id}/lancar")
def lancar_solicitacao_no_contas_a_pagar(
    sol_id: str,
    req: LancarTituloMarketingRequest,
    request: Request,
    ctx: TenantContext = Depends(require_v2_roles("OWNER", "DIRETOR_APROVADOR", "FINANCEIRO")),
    db: Session = Depends(get_db),
):
    sol = (
        db.query(MarketingSolicitacao)
        .filter(MarketingSolicitacao.id == sol_id, MarketingSolicitacao.tenant_id == ctx.tenant_id)
        .first()
    )
    if not sol:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada.")
    if sol.status == "LANCADO" and sol.titulo_id:
        raise HTTPException(status_code=400, detail="Esta solicitação já foi lançada no Contas a Pagar.")

    emp = db.query(Empresa).filter(Empresa.tenant_id == ctx.tenant_id, Empresa.ativo.is_(True)).first()
    if not emp:
        raise HTTPException(status_code=400, detail="Nenhuma empresa ativa cadastrada.")

    valor_dec = to_dec(req.valor if req.valor is not None else sol.valor_sugerido)
    if valor_dec <= 0:
        # Tenta extração automática de emergência nos anexos salvos antes de pedir valor manual
        anexos_em = (
            db.query(MarketingAnexo)
            .filter(MarketingAnexo.tenant_id == ctx.tenant_id, MarketingAnexo.solicitacao_id == sol.id)
            .all()
        )
        for anx in anexos_em:
            try:
                raw = base64.b64decode(anx.conteudo_b64.encode("ascii"))
                dados_anx = extrair_dados_anexo_marketing(raw, anx.nome_arquivo, anx.content_type or "")
                if dados_anx:
                    _aplicar_extracao_solicitacao(sol, dados_anx, sobrescrever_invalido=True)
            except Exception:
                pass
        valor_dec = to_dec(sol.valor_sugerido)
    if valor_dec <= 0:
        raise HTTPException(
            status_code=400,
            detail="Não foi possível ler o valor automaticamente (anexo pode ser imagem escaneada). Informe o valor no card antes de lançar.",
        )

    venc_raw = (req.dt_vencimento or sol.dt_vencimento_sugerida or date.today().isoformat())[:10]
    try:
        dt_venc = date.fromisoformat(venc_raw)
    except ValueError:
        dt_venc = date.today()

    fornecedor = (req.fornecedor or sol.fornecedor_sugerido or sol.remetente_nome or "DESPESA MARKETING").strip()[:200]
    cod_barras = re.sub(r"\D", "", req.cod_barras or sol.codigo_barras_sugerido or "")[:80] or None
    pix_chave = (req.pix_chave or sol.pix_sugerido or "").strip() or None
    forma = (req.forma_pgto or ("BOLETO" if cod_barras else "PIX")).strip().upper()[:30]
    obs_parts = [f"Origem: E-mail Marketing ({sol.remetente_email or '-'})"]
    if sol.aprovador_email:
        obs_parts.append(f"Aprovado por: {sol.aprovador_nome or sol.aprovador_email} ({sol.aprovador_email})")
    if req.observacao:
        obs_parts.append(req.observacao.strip())

    titulo = Titulo(
        tenant_id=ctx.tenant_id,
        empresa_id=emp.id,
        tipo_movimento="PAGAR",
        tipo_documento="MARKETING",
        numero_documento=f"MKT-{sol.id[:8].upper()}",
        favorecido_nome=fornecedor,
        dt_emissao=(sol.data_email.date() if sol.data_email else date.today()),
        dt_vencimento=dt_venc,
        valor_bruto=valor_dec,
        valor_liquido=valor_dec,
        status="PENDENTE",
        forma_pgto=forma,
        cod_barras=cod_barras,
        pix_chave=pix_chave,
        descricao=f"[MARKETING] {sol.assunto}"[:500],
        observacao=" | ".join(obs_parts),
        solicitante=(sol.remetente_nome or "Marketing")[:120],
    )
    db.add(titulo)
    db.flush()

    sol.status = "LANCADO"
    sol.titulo_id = titulo.id
    sol.valor_sugerido = valor_dec
    sol.dt_vencimento_sugerida = dt_venc.isoformat()
    sol.fornecedor_sugerido = fornecedor

    registrar_audit_v2(
        db,
        ctx.tenant_id,
        ctx.usuario,
        "LANCAR_MARKETING_TITULO",
        "titulos",
        titulo.id,
        dados_depois={"solicitacao_id": sol.id, "valor": float(valor_dec), "favorecido": fornecedor},
        ip=extrair_ip(request),
    )
    db.commit()
    return {"ok": True, "titulo_id": titulo.id}
