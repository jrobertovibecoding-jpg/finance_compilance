# Brocollis Gestão — Plataforma SaaS de Gestão Financeira & Comercial

Desenvolvido por **Brocollis Tecnologia** (Salvador/BA).
Sistema em nuvem para pequenas e médias empresas e comércios locais controlarem caixa, contas a pagar/receber, fluxo de caixa, conciliação bancária (OFX), lucro real (DRE) e metas — sem complicação.

---

## Estrutura do Projeto (Organização Limpa)

```text
├── backend/                # API FastAPI (Python 3.12 + SQLAlchemy + Alembic + PostgreSQL/Supabase)
│   ├── app/
│   │   ├── api/v2/         # Rotas principais multi-tenant (auth, receber, titulos, relatorios, superadmin...)
│   │   ├── core/           # Autenticação JWT/Refresh, segurança, motores de cálculo (DRE, Orçamento)
│   │   ├── db/             # Modelos ORM (Tenant, Empresa, Titulo, ContaBancaria, AuditLog...)
│   │   └── services/       # Conciliação OFX, anexos ZIP, SEFAZ DF-e
│   └── alembic/            # Migrações de banco de dados
├── frontend-v2/            # Interface oficial (React 19 + TypeScript + Tailwind + Vite)
│   └── src/
│       ├── components/     # Telas e modais (Painel do Dono, Fechamento de Caixa, DRE, Retaguarda...)
│       └── lib/            # Cliente API, formatadores e parsers XML
├── brocollis/              # Identidade visual, Landing Page (/site), cartão virtual, contrato e kit WhatsApp
├── docs/                   # Documentação técnica e referências
├── scripts/                # Utilitários de infraestrutura (RLS PostgreSQL)
├── _arquivo/               # Histórico legado arquivado para consulta (Railway, Vercel, SQLite antigo, robô antigo)
├── Dockerfile              # Build único (Frontend Vite + Backend FastAPI)
└── render.yaml             # Configuração de deploy automático no Render
```

---

## Ambientes & URLs

- **Produção (Render):** `https://jr-fincloud.onrender.com`
- **Landing Page Pública:** `https://jr-fincloud.onrender.com/site`
- **Retaguarda (Administrador):** `https://jr-fincloud.onrender.com/#superadmin`
- **Healthcheck:** `https://jr-fincloud.onrender.com/health`
- **Banco de Dados:** PostgreSQL gerenciado no **Supabase**

---

## Como Rodar Localmente

### Backend (FastAPI)
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### Frontend (React + Vite)
```bash
cd frontend-v2
npm install
npm run dev
```

### Build de Produção (validação)
```bash
cd frontend-v2
npm run build
```

---

## Planos Oficiais — Brocollis Gestão

- **Plano Essencial:** R$ 97/mês (1 CNPJ, até 2 usuários)
- **Plano Gestão Pro:** R$ 167/mês (até 3 CNPJs, até 5 usuários)
- **Implantação única:** configuração do segmento + treinamento inicial
