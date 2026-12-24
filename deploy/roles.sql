-- The database's roles and rights, for a new server and after every migration (it can be run again at any time).
-- Run as the bootstrap superuser, connected to the application's database. Passwords come from the environment of
-- the psql process (DB_OWNER_PASSWORD, DB_APP_PASSWORD, DB_BACKUP_PASSWORD, DB_PUSH_PASSWORD, DB_MAIL_PASSWORD), never
-- from this file or a command line.
--   dastkar_owner   owns every object and runs `migrate`; may create databases (for tests); cannot log in as superuser
--   dastkar_app     the running server: rows only. Cannot change the audit history, the migration record, the
--                   permissions, the triggers or the schema
--   dastkar_backup  reads everything (pg_dump) and changes nothing
--   dastkar_push    the push worker: reads what a push is decided from (of an account, no name, address, telephone or
--                   password) and writes only the push tables
--   dastkar_mail    the mail worker: reads of an account only what decides an email (no name, telephone or password),
--                   may raise its recovery version (that is what locking it needs, and it can only end codes), and writes
--                   only the email tables
\set ON_ERROR_STOP on
\set owner_pw `printenv DB_OWNER_PASSWORD`
\set app_pw `printenv DB_APP_PASSWORD`
\set backup_pw `printenv DB_BACKUP_PASSWORD`
\set push_pw `printenv DB_PUSH_PASSWORD`
\set mail_pw `printenv DB_MAIL_PASSWORD`
-- This runs as the superuser on a database that may have come from a backup set, so names are looked up in pg_catalog
-- only: nothing kept in the database can stand in for a built-in function.
SET search_path = pg_catalog;
SELECT current_database() AS db, (:'owner_pw' = '' OR :'app_pw' = '' OR :'backup_pw' = '' OR :'push_pw' = '' OR :'mail_pw' = '') AS missing,
       (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS super \gset
\if :missing
  \echo 'REFUSED: set DB_OWNER_PASSWORD, DB_APP_PASSWORD, DB_BACKUP_PASSWORD, DB_PUSH_PASSWORD and DB_MAIL_PASSWORD'
  \quit 1
\endif
\if :super
\else
  \echo 'REFUSED: run this as the bootstrap superuser'
  \quit 1
\endif
SET log_statement = 'none';  -- the passwords below are in these statements

SELECT 'CREATE ROLE dastkar_owner LOGIN CREATEDB NOSUPERUSER NOCREATEROLE NOREPLICATION NOBYPASSRLS'
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dastkar_owner') \gexec
SELECT 'CREATE ROLE dastkar_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dastkar_app') \gexec
SELECT 'CREATE ROLE dastkar_backup LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dastkar_backup') \gexec
SELECT 'CREATE ROLE dastkar_push LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dastkar_push') \gexec
SELECT 'CREATE ROLE dastkar_mail LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'dastkar_mail') \gexec
ALTER ROLE dastkar_owner PASSWORD :'owner_pw';
ALTER ROLE dastkar_app PASSWORD :'app_pw';
ALTER ROLE dastkar_backup PASSWORD :'backup_pw';
ALTER ROLE dastkar_push PASSWORD :'push_pw';
ALTER ROLE dastkar_mail PASSWORD :'mail_pw';
ALTER ROLE dastkar_backup SET default_transaction_read_only = on;
GRANT pg_read_all_data TO dastkar_backup;

-- Everything belongs to the owner, whoever created it (a database made by the image's bootstrap user, or a restore).
ALTER DATABASE :"db" OWNER TO dastkar_owner;
ALTER SCHEMA public OWNER TO dastkar_owner;
ALTER DATABASE :"db" RESET ALL;  -- this project sets nothing on the database; a loaded set may have
SELECT format('ALTER TABLE public.%I OWNER TO dastkar_owner', tablename) FROM pg_tables
  WHERE schemaname = 'public' AND tableowner <> 'dastkar_owner' \gexec
SELECT format('ALTER SEQUENCE public.%I OWNER TO dastkar_owner', sequencename) FROM pg_sequences
  WHERE schemaname = 'public' AND sequenceowner <> 'dastkar_owner' \gexec
SELECT format('ALTER FUNCTION %s OWNER TO dastkar_owner', p.oid::regprocedure) FROM pg_proc p
  WHERE p.pronamespace = 'public'::regnamespace AND p.prokind = 'f' AND pg_get_userbyid(p.proowner) <> 'dastkar_owner' \gexec

-- Nobody else may do anything: no temporary tables, no creating objects, no seeing the catalogue's data.
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO dastkar_app, dastkar_backup, dastkar_push, dastkar_mail;
GRANT USAGE ON SCHEMA public TO dastkar_app, dastkar_backup, dastkar_push, dastkar_mail;

-- The server reads and changes rows, and uses sequences.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM dastkar_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO dastkar_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO dastkar_app;
-- ...but not the record of migrations, the content types and permissions (only `migrate` writes them), and the audit
-- history can only grow.
-- (On a new database these tables do not exist yet; this runs again after `migrate`.)
SELECT format('REVOKE INSERT, UPDATE, DELETE ON public.%I FROM dastkar_app', t)
  FROM unnest(ARRAY['django_migrations', 'django_content_type', 'auth_permission']) t WHERE to_regclass('public.' || t) IS NOT NULL \gexec
SELECT 'REVOKE UPDATE, DELETE ON public.accounts_auditlog FROM dastkar_app' WHERE to_regclass('public.accounts_auditlog') IS NOT NULL \gexec
-- The push worker. Only what exists is granted: a database from before push, or before `migrate`, lacks some of it.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM dastkar_push;
-- Columns, never whole tables: an account's name and password, a notice's words, a shop's address and a conversation's
-- last message are none of the worker's business.
SELECT format('GRANT SELECT (%s) ON public.%I TO dastkar_push', string_agg(quote_ident(c.column_name::text), ', '), w.t)
  FROM (VALUES
    ('accounts_user', ARRAY['id', 'is_active', 'is_staff', 'is_superuser', 'is_artisan', 'is_driver', 'auth_version',
                            'preferred_language']),
    ('artisans_notification', ARRAY['id', 'user_id', 'kind', 'read_at', 'target_type', 'target_id']),
    ('artisans_businessprofile', ARRAY['id', 'user_id']),
    ('messaging_conversation', ARRAY['id', 'customer_id', 'shop_id']),
    ('accounts_usersession', ARRAY['sid', 'user_id', 'auth_version', 'expires_at'])) w (t, cols)
  JOIN information_schema.columns c ON c.table_schema = 'public' AND c.table_name::text = w.t AND c.column_name::text = ANY (w.cols)
  GROUP BY w.t \gexec
SELECT format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO dastkar_push', t)
  FROM unnest(ARRAY['push_outbox', 'push_delivery', 'push_device']) t WHERE to_regclass('public.' || t) IS NOT NULL \gexec
SELECT format('GRANT USAGE ON SEQUENCE public.%I TO dastkar_push', sequencename) FROM pg_sequences
  WHERE schemaname = 'public' AND sequencename LIKE 'push\_%' \gexec
-- The mail worker. Columns of an account only, as above; UPDATE of recovery_version is what SELECT ... FOR UPDATE needs.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM dastkar_mail;
SELECT format('GRANT SELECT (%s) ON public.accounts_user TO dastkar_mail', string_agg(quote_ident(column_name::text), ', '))
  FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'accounts_user'
   AND column_name IN ('id', 'email', 'is_active', 'is_staff', 'is_superuser', 'email_verified_at', 'email_claim',
                       'recovery_version', 'recovery_changed_at', 'preferred_language')
  HAVING count(*) = 10 \gexec
SELECT 'GRANT UPDATE (recovery_version) ON public.accounts_user TO dastkar_mail'
  WHERE EXISTS (SELECT FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'accounts_user'
                AND column_name = 'recovery_version') \gexec
SELECT format('GRANT SELECT, UPDATE ON public.%I TO dastkar_mail', t)
  FROM unnest(ARRAY['accounts_emailrequest']) t WHERE to_regclass('public.' || t) IS NOT NULL \gexec
SELECT format('GRANT SELECT, INSERT, UPDATE ON public.%I TO dastkar_mail', t)
  FROM unnest(ARRAY['accounts_emailbudget']) t WHERE to_regclass('public.' || t) IS NOT NULL \gexec
SELECT format('GRANT USAGE ON SEQUENCE public.%I TO dastkar_mail', sequencename) FROM pg_sequences
  WHERE schemaname = 'public' AND sequencename LIKE 'accounts\_emailbudget%' \gexec
-- A table a later migration creates gives the server row access too; restrict any that should not (and add it above).
ALTER DEFAULT PRIVILEGES FOR ROLE dastkar_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dastkar_app;
ALTER DEFAULT PRIVILEGES FOR ROLE dastkar_owner IN SCHEMA public GRANT USAGE ON SEQUENCES TO dastkar_app;
