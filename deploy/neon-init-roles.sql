-- Morphix AI — Idempotent Least-Privilege Role Setup for Neon PostgreSQL 16
--
-- Run ONLY with the Neon migrator / owner role (e.g., `neondb_owner`) over a
-- direct (non-pooler) TLS connection (`sslmode=verify-full`) AFTER applying
-- `backend/app/models/postgres_schema.sql` (or `python -m app.migrate_pg --apply-schema`).
--
-- NEVER hardcode passwords in this file. Pass the runtime password via psql variable:
--   psql "$NEON_MIGRATOR_DSN" -v app_password='<STRONG_RANDOM_PASSWORD>' -f deploy/neon-init-roles.sql
--
-- After running this script, configure Render's `MORPHIX_DATABASE_URL` to connect
-- ONLY as `morphix_app` via Neon's `-pooler` endpoint with `?sslmode=verify-full&sslrootcert=system`.

\set ON_ERROR_STOP on

SELECT CASE
    WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'morphix_app')
    THEN format('CREATE ROLE morphix_app LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'app_password')
    ELSE format('ALTER ROLE morphix_app WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT', :'app_password')
END \gexec

-- Lock down public schema creation so runtime role cannot execute DDL.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM morphix_app;
GRANT USAGE ON SCHEMA public TO morphix_app;

-- Grant only DML privileges required by the control plane on existing tables.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM morphix_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO morphix_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO morphix_app;

-- Ensure future tables created by the current Neon migrator role inherit DML-only access.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO morphix_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO morphix_app;
