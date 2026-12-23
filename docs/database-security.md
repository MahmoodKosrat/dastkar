# Database security

Reviewed on 28 November 2026. **The development database still runs as the superuser: nothing here has been applied to it.** The roles were built into the production rehearsal in Stage 13.3 ([`deploy/roles.sql`](../deploy/roles.sql), tested over all 64 migrations and the end-to-end scripts; results in the [testing report](testing-report.md#stage-133-local-production-rehearsal-22-december-2026)).

## Current access

Django connects as `dastkar`, the user created by the PostgreSQL image. It is a **superuser**, with every right, including creating roles and databases and bypassing row security. If the application or `backend\.env` is compromised, an attacker can read or delete everything, disable the triggers that protect the Super Admin, rewrite the audit log, and run programs inside the database container.

## Recommended configuration

| Role | Used by | Rights |
|---|---|---|
| `dastkar` | Administration and backups only | Superuser. PostgreSQL does not allow this first user to be demoted |
| `dastkar_owner` | `migrate`, `test` and a server's restore | Owns the database and tables; may create databases for tests; not a superuser |
| `dastkar_app` | `runserver` | Reads and changes rows only. The audit log is add and read only; the migration, content type and permission tables are read only |
| `dastkar_push` | The push worker, on a server only | Reads named columns of four tables (no name, address, telephone, password, message or notice text); writes only the push tables |
| `dastkar_mail` | The mail worker, on a server only | Reads the columns of an account that decide an email (no name, telephone or password); may only raise `recovery_version`, which locking a row requires and which can at worst end emailed codes; writes only the email tables |

### 1. Let Django use its own credentials

Docker Compose and the backup script need `POSTGRES_USER` to stay `dastkar`, so Django needs separate variables. In `backend/dastkar/settings.py`:

```python
"USER": os.getenv("DJANGO_DB_USER") or os.environ["POSTGRES_USER"],
"PASSWORD": os.getenv("DJANGO_DB_PASSWORD") or os.environ["POSTGRES_PASSWORD"],
```

Add `DJANGO_DB_USER=dastkar_app` and `DJANGO_DB_PASSWORD=` with a new random password to `backend\.env`, and both names without real values to `.env.example`. Do this after step 2.

The settings now read `DJANGO_DB_USER` and `DJANGO_DB_PASSWORD` (Stage 13.2), so the code change above is done; only the two lines in `.env` remain. The migrations added since the first test (`dastkar` 0001, `accounts` 0015, `deliveries` 0002) were tested with the roles in Stage 13.3.

**The maintained version of the SQL below is [`deploy/roles.sql`](../deploy/roles.sql)**: it can be run again after every `migrate`, adds `dastkar_backup` (read only, for `pg_dump`), withdraws every right from `PUBLIC` (temporary tables included), and reads the passwords from the environment. Use it instead of pasting the block.

### 2. Create the roles

[Back up](database-backup.md) first and stop Django. Open a database session:

```powershell
docker exec -it dastkar-db-1 sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB'
```

Paste this. The changes run as one transaction: if a statement fails, nothing is applied. Then type `\q` and look at the error.

```sql
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE dastkar_owner LOGIN CREATEDB NOSUPERUSER NOCREATEROLE;
CREATE ROLE dastkar_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;

-- Hand the database, tables (their sequences follow) and functions to the owner role.
ALTER DATABASE dastkar OWNER TO dastkar_owner;
SELECT format('ALTER TABLE public.%I OWNER TO dastkar_owner', tablename)
FROM pg_tables WHERE schemaname = 'public' \gexec
SELECT format('ALTER FUNCTION %s OWNER TO dastkar_owner', oid::regprocedure)
FROM pg_proc WHERE pronamespace = 'public'::regnamespace \gexec

-- The running app may read and change rows, and nothing else.
REVOKE ALL ON DATABASE dastkar FROM PUBLIC;
GRANT CONNECT ON DATABASE dastkar TO dastkar_app;
GRANT USAGE ON SCHEMA public TO dastkar_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO dastkar_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO dastkar_app;
REVOKE INSERT, UPDATE, DELETE ON django_migrations, django_content_type, auth_permission FROM dastkar_app;
REVOKE UPDATE, DELETE ON accounts_auditlog FROM dastkar_app;

-- Tables created by later migrations get row access too.
ALTER DEFAULT PRIVILEGES FOR ROLE dastkar_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO dastkar_app;
ALTER DEFAULT PRIVILEGES FOR ROLE dastkar_owner IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO dastkar_app;
COMMIT;
```

Then set the two passwords in the same session. `\password` asks for each one without showing it:

```text
\password dastkar_owner
\password dastkar_app
```

### 3. Run migrations and tests as the owner

In a separate terminal, set `DJANGO_DB_USER` to `dastkar_owner` and `DJANGO_DB_PASSWORD` to its password, then run `migrate` or `test`. Close the terminal afterwards. New tables automatically give `dastkar_app` read and write access; restrict any that should be read only.

To go back, remove the two variables from `.env`. Django then uses `dastkar` again, which still has full access.

### Test results

The SQL above was tried on an **empty** temporary PostgreSQL 17 database, migrated the same way as the development one:

- `dastkar_app` was refused: changing or deleting audit entries, disabling triggers, dropping, truncating or creating tables, recording migrations, running programs, reading role password hashes, and creating roles. Deleting the Super Admin was stopped by its trigger.
- The 61 HTTP security checks passed against a server running as `dastkar_app`, and `flushexpiredtokens` ran.
- The 148 Django tests passed as `dastkar_owner`.

Stage 13.3, on a disposable server of the production shape (Docker, PostgreSQL 17, Gunicorn, Caddy), with `dastkar_owner` running all 64 migrations on an empty database and Gunicorn connecting as `dastkar_app`:

- `dastkar_app` was refused 26 statements (SQLSTATE `42501`): changing, deleting or truncating the audit history; writing the migration record, permissions or content types; creating, dropping or altering tables, indexes and triggers; creating temporary tables; disabling or dropping any of the 38 triggers or dropping any of the 32 functions; switching triggers off for a session; becoming the owner or a superuser; reading or writing server files; running a program; reading the database roles' own password hashes (`pg_authid`: PostgreSQL logins); changing server settings; creating extensions or roles. Each right of each of the 49 tables is exactly as intended, for the application and the backup role alike.
- **Two different kinds of password hash.** The refusal above is about PostgreSQL's own logins (`pg_authid`). The accounts' Django password hashes (`accounts_user.password`) are ordinary data: signing in and changing a password need them, so `dastkar_app` reads and updates them (checked: it can) and `dastkar_backup` reads them (the dump holds them) but cannot change them. Their protection is the hashing and, in backups, the encryption of the sets; database rights cannot hide them from the server that checks them.
- Against the running data (72 accounts), deleting or deactivating the Super Admin and making a second one are refused by the database's own rules, and the authentication version cannot be lowered. `integrity.sql`, write probes included, passes (53 of 53) as `dastkar_app`.
- **A restore signs in as `dastkar_owner`** (corrected 22 December 2026: it used to sign in as the superuser and only switch role, which the SQL in a set could undo). Signed in as the owner, becoming the superuser, promoting itself, creating roles, running programs, reading server files or password hashes, loading native code, creating outside extensions and event triggers are all refused (`roles_e2e.py`, now 62 checks). The superuser still runs `roles.sql` on the restored database, with `search_path = pg_catalog` so that nothing in it can stand in for a built-in.
- **The push worker (Stage 13.1, 22 December 2026)** signs in as `dastkar_push`. It is refused passwords, email addresses, telephone numbers, names, a conversation's last message, a shop's telephone, a notice's words, the audit history, messages, and any change outside the push tables; `deploy/roles.sql` grants columns, never whole tables of others. 78 of 78 role checks, and the worker ran under that role in the rehearsal.
- All nine end-to-end scripts (1,006 checks) pass through the proxy as `dastkar_app`; `createsuperuser`, the seed commands, `flushexpiredtokens`, `prune_throttles`, `expire_orders`, `expire_custom_requests` and `check_media` ran as it.

Not tested: applying it to the development database, `recover_superadmin` as `dastkar_app` (it needs a terminal; every statement it makes is a right the role has), the owner's passwords after a rotation, and a later migration that adds tables (default privileges are set for them; one that must not be writable needs a line in `roles.sql`). Anyone can still connect to the `postgres` database of the cluster (PostgreSQL's default), which holds nothing of ours; encryption between the application and the database is not used (they share a private Docker network).

## `.env` inside OneDrive

The project is in the `OneDrive\Desktop` folder. On 28 November 2026 no OneDrive program, process, startup entry or signed-in account was found on this computer, so nothing appeared to be syncing it. Other sync or backup tools were not checked.

If OneDrive is installed or signed in later and takes over this folder:

- `backend\.env` (the Django signing key and database password) is uploaded to the cloud, and to other computers syncing that account.
- Copies can remain in version history and the online recycle bin after you delete the file.
- Anyone who gets into the Microsoft account, or receives a share of the folder, can read it. With the signing key, an attacker who can reach the server can forge login tokens.
- `.gitignore` does **not** stop OneDrive.
- Syncing can also lock or damage `.git`, `.venv` and build folders.

Recommended: move the project outside OneDrive, for example to `C:\dev\DastKar`. After moving, recreate `backend\.venv`, then run `flutter clean` and `flutter pub get`. The database is in a Docker volume named after the Compose project (`dastkar`), so it does not move or change. If the folder was ever synced, replace `DJANGO_SECRET_KEY` (everyone signs in again) and the database password (with `ALTER ROLE`, because editing `.env` alone does not change it).

## Other settings for a real server

Use HTTPS and `DJANGO_DEBUG=false`, require encrypted database connections, log database connections, keep the database off public networks, and keep secrets outside the project folder.
