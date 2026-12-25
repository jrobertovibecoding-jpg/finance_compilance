"""
Motor de Planos, Limites SaaS e Templates de Plano de Contas por Vertical.
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..db.models import Empresa, Tenant, UsuarioTenantRole

PLANOS_SAAS: dict[str, dict[str, Any]] = {
    "TRIAL": {
        "nome": "Teste Grátis (14 dias)",
        "preco_mensal_brl": 0.0,
        "max_empresas": 1,
        "max_usuarios": 2,
        "modulos": ["CONTAS_PAGAR", "CONTAS_RECEBER", "CAIXA_DIA", "FIXAS", "FLUXO_CAIXA", "OFX", "DRE", "RELATORIOS"],
    },
    "ESSENCIAL": {
        "nome": "Plano Essencial",
        "preco_mensal_brl": 97.0,
        "max_empresas": 1,
        "max_usuarios": 2,
        "modulos": ["CONTAS_PAGAR", "CONTAS_RECEBER", "CAIXA_DIA", "FIXAS", "FLUXO_CAIXA", "OFX", "DRE", "RELATORIOS"],
    },
    "GESTAO_PRO": {
        "nome": "Plano Gestão Pro",
        "preco_mensal_brl": 167.0,
        "max_empresas": 3,
        "max_usuarios": 5,
        "modulos": [
            "CONTAS_PAGAR", "CONTAS_RECEBER", "CAIXA_DIA", "FIXAS", "FLUXO_CAIXA",
            "OFX", "DRE", "ORCAMENTO", "RELATORIOS", "INTEGRACOES", "SEFAZ_DFE",
        ],
    },
    # Aliases legados mantidos para retrocompatibilidade
    "STARTER": {
        "nome": "Plano Essencial",
        "preco_mensal_brl": 97.0,
        "max_empresas": 1,
        "max_usuarios": 2,
        "modulos": ["CONTAS_PAGAR", "CONTAS_RECEBER", "CAIXA_DIA", "FIXAS", "FLUXO_CAIXA", "OFX", "DRE", "RELATORIOS"],
    },
    "CORE": {
        "nome": "Plano Essencial",
        "preco_mensal_brl": 97.0,
        "max_empresas": 1,
        "max_usuarios": 2,
        "modulos": ["CONTAS_PAGAR", "CONTAS_RECEBER", "CAIXA_DIA", "FIXAS", "FLUXO_CAIXA", "OFX", "DRE", "RELATORIOS"],
    },
    "PRO": {
        "nome": "Plano Gestão Pro",
        "preco_mensal_brl": 167.0,
        "max_empresas": 3,
        "max_usuarios": 5,
        "modulos": [
            "CONTAS_PAGAR", "CONTAS_RECEBER", "CAIXA_DIA", "FIXAS", "FLUXO_CAIXA",
            "OFX", "DRE", "ORCAMENTO", "RELATORIOS", "INTEGRACOES", "SEFAZ_DFE",
        ],
    },
    "ENTERPRISE": {
        "nome": "Multi-Loja (Sob Medida)",
        "preco_mensal_brl": 297.0,
        "max_empresas": 10,
        "max_usuarios": 15,
        "modulos": ["*"],
    },
    "BPO_PARTNER": {
        "nome": "Parceiro / Consultor (por CNPJ)",
        "preco_mensal_brl": 69.0,
        "preco_por_cnpj_brl": 69.0,
        "max_empresas": 50,
        "max_usuarios": 25,
        "modulos": ["*"],
    },
}

PERFIS_MODULOS: dict[str, dict[str, Any]] = {
    "COMERCIO_BAIRRO": {
        "nome": "Plano Essencial (Comércio Local)",
        "descricao": "Gestão simples e direta: Painel do Dono, Contas a Pagar/Receber, Caixa do Dia, Gastos Fixos, Fluxo de Caixa, Bancos e Lucro Real.",
        "modulos_menu": [
            "cockpit", "contas-a-pagar", "contas-a-receber", "fixas",
            "fluxo-caixa", "bancos-ofx", "dre", "relatorios", "admin",
        ],
    },
    "GESTAO_PRO": {
        "nome": "Plano Gestão Pro (Estratégico)",
        "descricao": "Tudo do Essencial + Metas & Orçamento por área, Notas Fiscais SEFAZ (A1) e Integrações automáticas de maquininhas.",
        "modulos_menu": [
            "cockpit", "contas-a-pagar", "contas-a-receber", "fixas",
            "fluxo-caixa", "bancos-ofx", "dre", "orcamento", "relatorios", "sefaz", "admin",
        ],
    },
}

TEMPLATES_PLANO_CONTAS: dict[str, dict[str, Any]] = {
    "COMERCIO_BAIRRO": {
        "nome": "Comércio de Bairro (Geral)",
        "descricao": "Categorias em português simples para qualquer loja ou comércio local começar em 2 minutos.",
        "contas": [
            ("11001", "Compra de Mercadorias para Revenda", "DESPESA", "CMV"),
            ("11002", "Embalagens, Sacolas e Etiquetas", "DESPESA", "CMV"),
            ("11003", "Taxas de Maquininha (Cartão / PIX)", "DESPESA", "FINANCEIRO"),
            ("11004", "Entregas e Motoboy", "DESPESA", "LOGISTICA"),
            ("21001", "Aluguel do Ponto", "DESPESA", "OCUPACAO"),
            ("21002", "Energia Elétrica, Água e Internet", "DESPESA", "OCUPACAO"),
            ("21003", "Salários, Comissões e Encargos", "DESPESA", "PESSOAL"),
            ("21004", "Retirada de Sócios (Pró-Labore)", "DESPESA", "PESSOAL"),
            ("21005", "Impostos (Simples Nacional / MEI / DAS)", "DESPESA", "TRIBUTOS"),
            ("21006", "Contabilidade e Jurídico", "DESPESA", "ADMINISTRATIVO"),
            ("21007", "Manutenção, Limpeza e Despesas da Loja", "DESPESA", "ADMINISTRATIVO"),
            ("21008", "Divulgação, Redes Sociais e Panfletos", "DESPESA", "MARKETING"),
        ],
    },
    "MERCADINHO": {
        "nome": "Mercadinho, Mercearia & Padaria",
        "descricao": "Pensado para mercados de bairro: atacadão, hortifruti, açougue, energia de freezers e quebras.",
        "contas": [
            ("11301", "Mercadorias (Atacadão / Mercearia / Secos)", "DESPESA", "CMV"),
            ("11302", "Hortifruti, Açougue, Frios e Padaria", "DESPESA", "CMV"),
            ("11303", "Sacolas, Bandejas e Embalagens", "DESPESA", "CMV"),
            ("11304", "Perdas e Quebras de Estoque", "DESPESA", "CMV"),
            ("11305", "Taxas de Maquininha / Vale-Alimentação", "DESPESA", "FINANCEIRO"),
            ("21301", "Energia Elétrica (Freezers / Câmara Fria)", "DESPESA", "OCUPACAO"),
            ("21302", "Aluguel e Água do Ponto", "DESPESA", "OCUPACAO"),
            ("21303", "Funcionários (Caixa / Repositor / Açougue)", "DESPESA", "PESSOAL"),
            ("21304", "Manutenção de Freezers, Balanças e PDV", "DESPESA", "ADMINISTRATIVO"),
            ("21305", "Impostos (DAS / Simples / ICMS)", "DESPESA", "TRIBUTOS"),
            ("21306", "Contador e Sistemas", "DESPESA", "ADMINISTRATIVO"),
            ("21307", "Pró-Labore (Retirada dos Donos)", "DESPESA", "PESSOAL"),
        ],
    },
    "DEPOSITO_BEBIDAS": {
        "nome": "Depósito de Bebidas & Conveniência",
        "descricao": "Ideal para distribuidoras e adegas: bebidas, gelo, câmara fria, motoboys e apps de entrega.",
        "contas": [
            ("11401", "Compra de Bebidas (Distribuidoras / Ambev)", "DESPESA", "CMV"),
            ("11402", "Gelo, Carvão, Petiscos e Conveniência", "DESPESA", "CMV"),
            ("11403", "Motoboys e Entregas Delivery", "DESPESA", "LOGISTICA"),
            ("11404", "Taxas de Maquininha e Apps (Zé / iFood)", "DESPESA", "FINANCEIRO"),
            ("21410", "Energia Elétrica (Câmara Fria / Freezers)", "DESPESA", "OCUPACAO"),
            ("21411", "Aluguel do Galpão / Ponto", "DESPESA", "OCUPACAO"),
            ("21412", "Funcionários e Balconistas", "DESPESA", "PESSOAL"),
            ("21413", "Combustível e Manutenção de Motos/Veículos", "DESPESA", "LOGISTICA"),
            ("21414", "Impostos (Simples / ICMS-ST)", "DESPESA", "TRIBUTOS"),
            ("21415", "Contador e Despesas Administrativas", "DESPESA", "ADMINISTRATIVO"),
            ("21416", "Pró-Labore (Retirada dos Donos)", "DESPESA", "PESSOAL"),
        ],
    },
    "MATERIAL_CONSTRUCAO": {
        "nome": "Material de Construção & Ferragens",
        "descricao": "Focado em lojas de construção: cimento/ferragens, frete, caminhão de entrega e avarias.",
        "contas": [
            ("11501", "Compra de Materiais (Cimento, Ferragens, Tintas)", "DESPESA", "CMV"),
            ("11502", "Frete e Carreto de Materiais", "DESPESA", "LOGISTICA"),
            ("11503", "Taxas de Cartão e Boletos", "DESPESA", "FINANCEIRO"),
            ("11504", "Perdas e Avarias de Material", "DESPESA", "CMV"),
            ("21510", "Combustível e Manutenção do Caminhão/Frota", "DESPESA", "LOGISTICA"),
            ("21511", "Aluguel do Depósito / Loja", "DESPESA", "OCUPACAO"),
            ("21512", "Funcionários (Balcão, Vendedores e Motoristas)", "DESPESA", "PESSOAL"),
            ("21513", "Energia, Água e Internet", "DESPESA", "OCUPACAO"),
            ("21514", "Impostos (Simples Nacional / ICMS)", "DESPESA", "TRIBUTOS"),
            ("21515", "Contador e Sistemas", "DESPESA", "ADMINISTRATIVO"),
            ("21516", "Marketing Local e Divulgação", "DESPESA", "MARKETING"),
            ("21517", "Pró-Labore (Retirada dos Donos)", "DESPESA", "PESSOAL"),
        ],
    },
    "MODA_VAREJO": {
        "nome": "Moda & Varejo Multi-Loja (Shopping)",
        "descricao": "Estrutura completa para redes de moda com produção/facção, aluguel/FPP de shopping e logística.",
        "contas": [
            ("11101", "Tecidos e Malhas", "DESPESA", "CMV"),
            ("11102", "Aviamentos e Etiquetas", "DESPESA", "CMV"),
            ("11103", "Facção / Mão de Obra Terceirizada", "DESPESA", "CMV"),
            ("11104", "Embalagens e Sacolas", "DESPESA", "CMV"),
            ("21101", "Aluguel de Loja / Shopping", "DESPESA", "OCUPACAO"),
            ("21102", "Condomínio Shopping", "DESPESA", "OCUPACAO"),
            ("21103", "Fundo de Promoção (FPP)", "DESPESA", "OCUPACAO"),
            ("21104", "Energia Elétrica", "DESPESA", "OCUPACAO"),
            ("21401", "Salários e Ordenados", "DESPESA", "PESSOAL"),
            ("21405", "Vale Alimentação / Refeição", "DESPESA", "PESSOAL"),
            ("21406", "FGTS", "DESPESA", "PESSOAL"),
            ("21407", "INSS / Previdência", "DESPESA", "PESSOAL"),
            ("22101", "Bonificações e Premiações Comerciais", "DESPESA", "COMERCIAL"),
            ("22201", "Fretes e Entregas (E-commerce / Lojas)", "DESPESA", "LOGISTICA"),
            ("22301", "GNRE / DIFAL Interestadual", "DESPESA", "TRIBUTOS"),
        ],
    },
    "ECOMMERCE": {
        "nome": "E-commerce & D2C / Marketplaces",
        "descricao": "Contas focadas em performance digital, comissões de marketplace, gateway e fulfillment.",
        "contas": [
            ("11201", "Compra de Mercadoria para Revenda", "DESPESA", "CMV"),
            ("11202", "Embalagens de Envio e Caixas", "DESPESA", "CMV"),
            ("22110", "Mídia Paga (Meta Ads / Google Ads)", "DESPESA", "MARKETING"),
            ("22111", "Influenciadores e Produção de Conteúdo", "DESPESA", "MARKETING"),
            ("22112", "Comissões de Plataforma / Marketplace", "DESPESA", "COMERCIAL"),
            ("22210", "Frete Correios / Transportadoras", "DESPESA", "LOGISTICA"),
            ("22211", "Fulfillment / Armazenagem", "DESPESA", "LOGISTICA"),
            ("22401", "Taxas de Gateway / Adquirente (MDR)", "DESPESA", "FINANCEIRO"),
            ("22402", "Antecipação de Recebíveis", "DESPESA", "FINANCEIRO"),
            ("21501", "Sistemas SaaS / ERP / Plataforma", "DESPESA", "TECNOLOGIA"),
        ],
    },
    "SERVICOS_BPO": {
        "nome": "Serviços, Consultoria & BPO",
        "descricao": "Plano enxuto para prestadores de serviço, agências, clínicas e escritórios BPO.",
        "contas": [
            ("21401", "Salários e Pró-Labore", "DESPESA", "PESSOAL"),
            ("21402", "Prestadores PJ / Terceiros", "DESPESA", "PESSOAL"),
            ("21406", "FGTS e Encargos", "DESPESA", "PESSOAL"),
            ("21407", "INSS", "DESPESA", "PESSOAL"),
            ("21110", "Aluguel e Coworking", "DESPESA", "ADMINISTRATIVO"),
            ("21112", "Serviços Contábeis e Jurídicos", "DESPESA", "ADMINISTRATIVO"),
            ("21501", "Softwares, Cloud e Licenças", "DESPESA", "TECNOLOGIA"),
            ("22101", "Comercial e Marketing", "DESPESA", "COMERCIAL"),
            ("22302", "ISS / Simples Nacional / Tributos", "DESPESA", "TRIBUTOS"),
            ("22405", "Tarifas Bancárias", "DESPESA", "FINANCEIRO"),
        ],
    },
}


def obter_config_plano(plano_codigo: str | None) -> dict[str, Any]:
    cod = (plano_codigo or "PRO").strip().upper()
    return PLANOS_SAAS.get(cod, PLANOS_SAAS["PRO"])


def verificar_assinatura_ativa(db: Session, tenant_id: str) -> Tenant:
    from datetime import datetime, timezone

    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Workspace não encontrado.")
    st = (tenant.status_assinatura or "ACTIVE").strip().upper()
    if st in ("SUSPENDED", "CANCELED", "PAST_DUE_BLOCKED", "TRIAL_EXPIRED"):
        raise HTTPException(
            status_code=402,
            detail=f"Assinatura do workspace está {st}. Regularize o plano para continuar criando registros.",
        )
    if st == "TRIAL" and tenant.trial_ends_at is not None:
        exp = tenant.trial_ends_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=402,
                detail="Período de teste de 14 dias encerrado. Escolha um plano para continuar operando.",
            )
    return tenant


def verificar_limite_plano(db: Session, tenant_id: str, recurso: str) -> None:
    tenant = verificar_assinatura_ativa(db, tenant_id)
    cfg = obter_config_plano("BPO_PARTNER" if tenant.is_bpo_partner else tenant.plano)

    if recurso == "empresas":
        atual = db.query(Empresa).filter(Empresa.tenant_id == tenant_id).count()
        limite = int(cfg["max_empresas"])
        if atual >= limite:
            raise HTTPException(
                status_code=402,
                detail=f"Limite do plano {cfg['nome']} atingido ({atual}/{limite} empresas). Faça upgrade para adicionar mais CNPJs.",
            )
    elif recurso == "usuarios":
        atual = (
            db.query(UsuarioTenantRole)
            .filter(UsuarioTenantRole.tenant_id == tenant_id, UsuarioTenantRole.ativo.is_(True))
            .count()
        )
        limite = int(cfg["max_usuarios"])
        if atual >= limite:
            raise HTTPException(
                status_code=402,
                detail=f"Limite do plano {cfg['nome']} atingido ({atual}/{limite} usuários ativos). Faça upgrade para adicionar mais usuários.",
            )


def obter_resumo_assinatura(db: Session, tenant_id: str) -> dict[str, Any]:
    tenant = db.query(Tenant).filter(Tenant.id == tenant_id).first()
    if not tenant:
        raise HTTPException(status_code=404, detail="Workspace não encontrado.")

    plano_cod = "BPO_PARTNER" if tenant.is_bpo_partner else (tenant.plano or "PRO").strip().upper()
    cfg = obter_config_plano(plano_cod)
    empresas_ativas = db.query(Empresa).filter(Empresa.tenant_id == tenant_id).count()
    usuarios_ativos = (
        db.query(UsuarioTenantRole)
        .filter(UsuarioTenantRole.tenant_id == tenant_id, UsuarioTenantRole.ativo.is_(True))
        .count()
    )

    cfg_json = tenant.config_json if isinstance(tenant.config_json, dict) else {}
    perfil_mod = str(cfg_json.get("perfil_modulos") or "GESTAO_PRO").strip().upper()
    if perfil_mod not in PERFIS_MODULOS:
        perfil_mod = "GESTAO_PRO"

    return {
        "tenant_id": tenant.id,
        "nome_fantasia": tenant.nome_fantasia,
        "plano_codigo": plano_cod,
        "plano_nome": cfg["nome"],
        "status_assinatura": (tenant.status_assinatura or "ACTIVE").upper(),
        "trial_ends_at": tenant.trial_ends_at.isoformat() if tenant.trial_ends_at else None,
        "asaas_subscription_id": tenant.asaas_subscription_id,
        "is_bpo_partner": bool(tenant.is_bpo_partner),
        "preco_mensal_brl": cfg["preco_mensal_brl"],
        "perfil_modulos": perfil_mod,
        "perfis_disponiveis": [
            {"codigo": k, "nome": v["nome"], "descricao": v["descricao"]}
            for k, v in PERFIS_MODULOS.items()
        ],
        "uso": {
            "empresas_ativas": empresas_ativas,
            "max_empresas": cfg["max_empresas"],
            "usuarios_ativos": usuarios_ativos,
            "max_usuarios": cfg["max_usuarios"],
        },
        "modulos": cfg["modulos"],
        "templates_disponiveis": [
            {"codigo": k, "nome": v["nome"], "descricao": v["descricao"], "qtd_contas": len(v["contas"])}
            for k, v in TEMPLATES_PLANO_CONTAS.items()
        ],
    }
