# Documentação Técnica & Manual de Operação — Brocollis Gestão

**Versão:** 2.0.0  
**Empresa:** Brocollis Tecnologia (Salvador/BA)  
**Repositório:** `github.com/jrobertovibecoding-jpg/finance_compilance` (branch `main`)  
**Produção:** `https://jr-fincloud.onrender.com` | **Landing Page:** `/site` | **Retaguarda:** `/#superadmin`

---

## 1. Visão Geral da Arquitetura

O **Brocollis Gestão** é um sistema **SaaS Multi-Tenant** (várias empresas isoladas na mesma infraestrutura em nuvem) desenvolvido para gestão financeira e comercial de pequenas e médias empresas.

```text
[ Navegador / Celular / PC ]
            │ HTTPS
            ▼
┌──────────────────────────────────────────────────────────┐
│                 Render (Container Docker)                │
│                                                          │
│  FastAPI (Python 3.12 / Uvicorn)                         │
│   ├── /               -> Frontend React 19 (SPA estática)│
│   ├── /assets/*       -> Bundle JS/CSS/Logo (Vite)       │
│   ├── /site           -> Landing Page pública            │
│   ├── /health         -> Healthcheck (Render + Cron)     │
│   └── /api/v2/*       -> API REST Multi-Tenant (~250 r.) │
└───────────────────────────┬──────────────────────────────┘
                            │ SSL / Pool SQLAlchemy
                            ▼
┌──────────────────────────────────────────────────────────┐
│             Supabase (PostgreSQL Gerenciado)             │
│   ├── Tabelas isoladas por tenant_id + RLS               │
│   ├── Migrações versionadas via Alembic (no boot)        │
│   └── Auditoria encadeada imutável (SHA-256)             │
└──────────────────────────────────────────────────────────┘
```

### Stack Tecnológica
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic, Pydantic, PyJWT, Passlib/Bcrypt.
- **Frontend:** React 19, TypeScript, Tailwind CSS, Vite 6, Lucide Icons.
- **Banco de Dados:** PostgreSQL gerenciado no **Supabase** (com Row Level Security / RLS).
- **Empacotamento & Deploy:** `Dockerfile` multi-stage (Node 22 para build do Vite + Python 3.12 Slim para runtime) com deploy contínuo no **Render** (`render.yaml`).
- **Observabilidade:** Logs estruturados + integração opcional com **Sentry** (`SENTRY_DSN`).

---

## 2. Estrutura de Pastas do Projeto

```text
JR FINCLOUD/
├── backend/
│   ├── alembic/                 # Migrações de banco de dados (executadas no boot)
│   ├── app/
│   │   ├── api/v2/              # Rotas oficiais multi-tenant
│   │   │   ├── auth_workspaces.py  # Login, JWT, Refresh HttpOnly, Registro Trial 14d
│   │   │   ├── superadmin.py       # Retaguarda Brocollis (planos, onboarding, trava)
│   │   │   ├── billing.py          # Planos, limites e reset de demo (restrito a SuperAdmin)
│   │   │   ├── cadastros.py        # Empresas, Plano de Contas, Centros de Custo, Contas
│   │   │   ├── titulos.py          # Contas a Pagar, NF-e XML, anexos, aprovações
│   │   │   ├── receber.py          # Contas a Receber, Fechamento de Caixa em 30s, Fluxo 30/60/90d
│   │   │   ├── operacional.py      # Conciliação Bancária (OFX), gastos fixos/recorrências
│   │   │   ├── relatorios.py       # Painel do Dono (Cockpit), DRE, Relatórios PDF/Excel/ZIP
│   │   │   ├── orcamento.py        # Metas e orçamento mensal
│   │   │   ├── sefaz.py            # Consulta SEFAZ DF-e (Certificado A1)
│   │   │   ├── storage.py          # Upload/download de anexos (R2/S3 ou local)
│   │   │   └── ...                 # Rotas auxiliares (compras, retencoes, gnre, jobs, erp_compat)
│   │   ├── core/                # config.py, security.py, idempotency.py, observability.py, plan_limits.py
│   │   ├── db/                  # models.py (ORM), session.py (pool + set_rls_context)
│   │   └── services/            # Parsers OFX, pacotes ZIP contábeis, integrações
│   └── requirements.txt
├── frontend-v2/
│   └── src/
│       ├── assets/              # logo-brocollis.webp (empacotado pelo Vite em /assets/)
│       ├── components/          # Telas oficiais (CockpitCfoView, FechamentoCaixaModal, SuperAdminView...)
│       └── lib/                 # api.ts (apiFetch com refresh automático), formatadores, parser XML
├── brocollis/                   # Marca, Landing Page (/site), folders, cartão, crachá, contratos, manuais
├── docs/                        # Documentação técnica (este arquivo)
├── scripts/                     # Scripts auxiliares de banco (RLS PostgreSQL)
├── _arquivo/                    # Arquivos legados preservados apenas para consulta
├── Dockerfile                   # Build único Frontend + Backend
└── render.yaml                  # Infraestrutura declarativa no Render
```

---

## 3. Segurança, Multi-Tenancy e Integridade de Dados

### 3.1 Isolamento entre Clientes (Multi-Tenant + RLS)
- Toda tabela operacional carrega `tenant_id`.
- As sessões de banco ativam contexto de isolamento (`set_rls_context(db, tenant.id)`) no PostgreSQL.
- As consultas da API validam o `tenant_id` autenticado via JWT + cabeçalho `X-Tenant-Id`, impedindo que uma empresa veja ou altere dados de outra.

### 3.2 Autenticação e Controle de Acesso
- **Access Token (JWT)** de curta duração + **Refresh Token em cookie `HttpOnly` / `Secure` / `SameSite=Lax`** com rotação automática.
- **Bloqueio por Inadimplência (`SUSPENDED`):** validado em 4 pontos críticos (`login_v2`, `rotacionar_refresh_token`, `switch_tenant` e `get_tenant_context`). Quando o dono suspende um cliente na Retaguarda, o acesso é cortado imediatamente.
- **Retaguarda (`SuperAdmin`):** restrita exclusivamente aos e-mails em `SUPERADMIN_EMAILS` (`jrvibecoding@gmail.com`, `brocollistecnologia@gmail.com`, `jrobertodsc@gmail.com`). O formulário público de cadastro (`register-tenant`) bloqueia a criação de contas usando esses e-mails.
- **Reset de Demo:** restrito exclusivamente a `SuperAdmin` (`POST /api/v2/billing/reset-demo-comercio`).

### 3.3 Proteções Adicionais
- **Trilha de Auditoria (AuditLog):** encadeamento de hashes **SHA-256** para rastreabilidade de alterações financeiras e administrativas.
- **Idempotência HTTP:** middleware que evita lançamentos duplicados em caso de clique duplo ou queda momentânea de conexão.
- **Headers de Segurança:** CSP configurado para permitir apenas origens confiáveis (Render, Supabase, BrasilAPI, Brocollis) + `ENABLE_API_DOCS=false` em produção (Swagger/ReDoc ocultos).

---

## 4. Regras de Negócio Financeiras Principais

1. **Fechamento de Caixa em 30 segundos (`receber.py`):**
   - Recebe **Dinheiro** (entra em D+0), **Pix** (D+0), **Cartão Débito** (D+1 com taxa configurável) e **Cartão Crédito** (D+30 com taxa configurável).
   - Gera documentos únicos por método (`DIN`, `PIX`, `DEB`, `CRD`) vinculados ao dia do caixa.
   - **Sangria / Retirada de Caixa:** lançada em categoria dedicada `29901 - Sangria / Retirada de Caixa` (nunca misturada com aluguel ou despesas fixas).
2. **Lucro Real / DRE (`relatorios.py`):**
   - Consolida receitas brutas, deduz automaticamente as **taxas de maquininha (MDR)** registradas nos fechamentos de caixa, custos de mercadoria e despesas operacionais.
   - Exclui títulos cancelados ou com `deleted_at` preenchido.
3. **Fluxo de Caixa 30/60/90 dias (`receber.py`):**
   - Considera saldo bancário atual + títulos em aberto futuros, evitando **dupla contagem** de títulos já baixados ou conciliados.
4. **Conciliação Bancária (`operacional.py`):**
   - Importa arquivos `.OFX` com tratamento seguro contra datas ausentes ou arquivos malformados e trava contra duplicidade de transações.
5. **Relatórios & Exportação Contábil (`RelatoriosView.tsx`):**
   - Inclui relatório de **Fechamento de Caixa (Diário / Mensal)**, DRE, Extrato por Fornecedor e Exportação em **PDF A4**, **Excel/CSV** e **Pacote `.ZIP`** para envio ao contador.

---

## 5. Variáveis de Ambiente (Render)

| Variável | Obrigatória | Descrição |
| :--- | :---: | :--- |
| `ENV` | Sim | `production` no Render / `development` local |
| `DATABASE_URL` | Sim | String de conexão PostgreSQL do Supabase (Transaction/Session Pooler com SSL) |
| `JWT_SECRET_KEY` | Sim | Chave secreta longa e aleatória para assinatura de tokens |
| `PROJECT_NAME` | Sim | `Brocollis Gestão` |
| `COMPANY_DISPLAY_NAME` | Sim | `Brocollis Gestão` |
| `APP_PUBLIC_URL` | Sim | URL pública do app (ex.: `https://jr-fincloud.onrender.com`) |
| `CORS_ORIGINS` | Sim | Origens permitidas separadas por vírgula |
| `COOKIE_SECURE` | Sim | `"true"` em produção (HTTPS) |
| `COOKIE_SAMESITE` | Sim | `lax` |
| `ENABLE_API_DOCS` | Sim | `"false"` em produção (oculta `/docs` e `/redoc`) |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | Não | Padrão seguro no Render Free: `3` e `5` |
| `SENTRY_DSN` | Não | Monitoramento automático de erros em produção |
| `STORAGE_ENDPOINT_URL` / `STORAGE_BUCKET` | Não | Cloudflare R2 / AWS S3 para anexos de notas/boletos |

---

## 6. Como Rodar Localmente (Desenvolvimento)

### Backend (FastAPI)
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
- Em ambiente local (`ENV=development`), a documentação interativa da API fica disponível em `http://localhost:8000/docs`.

### Frontend (React + Vite)
```bash
cd frontend-v2
npm install
npm run dev
```
- Validação de build antes de subir para produção:
```bash
cd frontend-v2
npm run build
```

---

## 7. Manual de Operação do Dono (Runbook Prático)

### 7.1 Como Cadastrar um Novo Cliente em 30 Segundos
1. Acesse **`https://jr-fincloud.onrender.com/#superadmin`**.
2. Clique em **+ Novo Cliente**.
3. Preencha Nome da Loja, Nome do Dono, E-mail, Senha inicial, Segmento e Plano (**Essencial R$ 97** ou **Gestão Pro R$ 167**).
4. O sistema já cria automaticamente o isolamento (RLS), a conta `Caixa / Conta Principal` e o Plano de Contas do segmento.
5. Envie o login + o **Manual do Cliente (PDF)** no WhatsApp.

### 7.2 Renovação e Bloqueio por Inadimplência
- Na Retaguarda (`#superadmin`), clique em **`+30d / Ativar`** assim que confirmar o pagamento no Asaas.
- Em caso de inadimplência após aviso, clique em **`Suspender`** — o acesso do cliente é travado instantaneamente sem apagar nenhum dado dele. Assim que pagar, clique em **`+30d / Ativar`** e tudo volta ao normal.

### 7.3 Monitoramento de Disponibilidade & Emergências
- **Verificar se o servidor está de pé:** abra `https://jr-fincloud.onrender.com/health` (deve retornar status OK).
- **Keep-alive (Plano Free Render):** `cron-job.org` faz ping em `/health` a cada 10–15 minutos para evitar hibernação.
- **Se der erro 500 ou tela branca:**
  1. Abra o painel do **Render → Logs** e copie o erro (traceback).
  2. Verifique no **Supabase → Database** se o projeto não pausou por inatividade (no plano pago Supabase Pro não pausa nunca e tem backup diário automático).
  3. Se o erro ocorreu logo após um deploy, use o botão **Rollback** no Render para voltar à versão anterior em 1 clique.

### 7.4 Gatilho de Upgrade de Infraestrutura (Quando Migrar para Planos Pagos)
- **A partir do 1º/2º cliente pagante:** migrar **Supabase** para o plano **Pro (US$ 25/mês)** (backup diário automático + Point-in-Time Recovery + sem pausa) e **Render** para **Starter (US$ 7/mês)** (ou Railway), totalizando ~R$ 195/mês — valor empatado já com 2 clientes no plano Essencial e suportando dezenas de clientes com folga.
