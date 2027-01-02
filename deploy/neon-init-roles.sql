-- Morphix AI — Idempotent Least-Privilege Role Setup for Neon PostgreSQL 16
--
-- Run ONLY with the Neon migrator / owner role (e.g., `neondb_owner`) over a
-- direct (non-pooler) TLS connection after running the migrator with
-- --apply-schema --require-tls and confirming --verify-schema --require-tls.
--
-- NEVER hardcode passwords in this file. Pass the runtime password via psql variable:
-- In a protected psql -X session, set app_password from a short-lived secret
-- with \getenv app_password MORPHIX_BOOTSTRAP_PASSWORD, then \i this file.
-- Keep passwords and credential-bearing URLs out of command arguments and logs.
--
-- After running this script, configure Render's `MORPHIX_DATABASE_URL` to connect
-- ONLY as `morphix_app` via Neon's `-pooler` endpoint with `?sslmode=verify-full&sslrootcert=system`.

\set ON_ERROR_STOP on

BEGIN;

-- Do not take over a privileged account or require superuser rights on reruns.
-- PostgreSQL 16 restricts ALTER ROLE even when a flag is already false.
DO $guard$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_catalog.pg_roles
        WHERE rolname = 'morphix_app'
          AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    ) THEN
        RAISE EXCEPTION 'Refusing to reuse a privileged morphix_app role';
    END IF;
END;
$guard$;

SELECT CASE
    WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'morphix_app')
    THEN format('CREATE ROLE morphix_app LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'app_password')
    ELSE format('ALTER ROLE morphix_app WITH LOGIN PASSWORD %L NOINHERIT', :'app_password')
END \gexec

-- Lock down public schema creation so runtime role cannot execute DDL.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM morphix_app;
GRANT USAGE ON SCHEMA public TO morphix_app;

-- Grant only DML privileges required by the control plane on existing tables.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM morphix_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO morphix_app;
-- Migration history belongs to the migrator. Fail the transaction if it is absent.
REVOKE ALL PRIVILEGES ON TABLE public.schema_migrations FROM morphix_app;
GRANT SELECT ON TABLE public.schema_migrations TO morphix_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO morphix_app;

-- Future tables require explicit grants. Undo the previous blanket default on re-run.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM morphix_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    REVOKE USAGE, SELECT ON SEQUENCES FROM morphix_app;

COMMIT;
