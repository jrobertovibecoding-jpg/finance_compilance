-- ============================================================================
-- JR FinCloud — Hardening P0.4: Role Operacional PostgreSQL (NOBYPASSRLS)
-- ============================================================================
-- Execute este script 1 vez no banco PostgreSQL de produção (Railway / Supabase)
-- conectado como superuser (postgres). Depois, troque a variável DATABASE_URL
-- da API para conectar com o usuário `jr_app_user` e a senha escolhida abaixo.
--
-- Verificação: acesse GET /health/deep -> deve retornar "rls_enforced": true
-- ============================================================================

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'jr_app_user') THEN
        CREATE ROLE jr_app_user
            LOGIN
            PASSWORD 'TROQUE_POR_UMA_SENHA_FORTE_32_CHARS'
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            INHERIT
            NOREPLICATION
            NOBYPASSRLS;
    ELSE
        ALTER ROLE jr_app_user NOSUPERUSER NOBYPASSRLS;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO jr_app_user;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO jr_app_user;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO jr_app_user;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO jr_app_user;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO jr_app_user;

-- Garante que todas as policies existentes (tenant_isolation / backend_app_access)
-- também se apliquem explicitamente ao role jr_app_user
DO $$
DECLARE
    pol RECORD;
BEGIN
    FOR pol IN
        SELECT schemaname, tablename, policyname
        FROM pg_policies
        WHERE schemaname = 'public'
          AND policyname IN ('tenant_isolation', 'backend_app_access')
    LOOP
        EXECUTE format(
            'ALTER POLICY %I ON %I.%I TO PUBLIC',
            pol.policyname, pol.schemaname, pol.tablename
        );
    END LOOP;
END $$;

-- Conferência final (rolsuper deve ser false e rolbypassrls deve ser false):
SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'jr_app_user';
