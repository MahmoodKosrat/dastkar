# Dastkar

Multilingual marketplace for homemade and handmade products. Project background is in [DastKar.md](DastKar.md).

Built so far: accounts, roles and user management, categories, Artisan applications and shops, products, the marketplace with favorites, orders and checkout with simulated payment, custom orders, in-app messaging, the notification centre and Driver delivery ([PROGRESS.md](PROGRESS.md) has the state of each phase). Reviews are in progress (Phase 12: the backend and API of Stage 12.2 are written, nothing is shown in the app and nothing is releasable); reports, moderation, push notifications and a production deployment are not built. Details: [authentication API](docs/api-auth.md), [role-based access control](docs/rbac.md), [user management](docs/user-management.md), [UI design](docs/ui-design.md), the [Flutter app](frontend/README.md), [categories](docs/catalog.md) and [Artisans and everything built on them](docs/artisans.md). Test results and a demonstration script are in the [testing report](docs/testing-report.md).

```text
backend/            Django + Django REST Framework API
frontend/           Flutter app (Android, iOS, web)
docker-compose.yml  PostgreSQL for local development
```

For a new session or contributor: [CLAUDE.md](CLAUDE.md) (rules and conventions), [PROGRESS.md](PROGRESS.md) (what is built, Git state, limits) and [ROADMAP.md](ROADMAP.md) (next phases).

Commands below are for Windows PowerShell.

## Prerequisites

- Python 3.12 or newer (checked with 3.14)
- Flutter 3.50 or newer, with its `bin` folder on `PATH`
- Docker Desktop, running (or your own PostgreSQL server)

## 1. Configure

From the project root, only if `backend\.env` does not exist yet:

```powershell
Copy-Item backend\.env.example backend\.env
```

Then replace both `change-me` values. A secret key can be generated with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Required |
| `DJANGO_DEBUG` | `true` for development; defaults to `false`. Also enables localhost CORS |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names |
| `DJANGO_NUM_PROXIES` | Reverse proxies in front of Django, for rate limiting; defaults to `0` |
| `DJANGO_TRUSTED_PROXIES` | Those proxies' addresses or networks, comma-separated; `X-Forwarded-For` from anyone else is ignored |
| `DJANGO_MEDIA_ROOT`, `DJANGO_PRIVATE_MEDIA_ROOT` | Picture folders; a server must set both, absolute and not inside each other |
| `DJANGO_DB_USER`, `DJANGO_DB_PASSWORD` | Optional: run as a database role with fewer rights ([database security](docs/database-security.md)) |
| `DJANGO_HSTS_SECONDS` | Server only; defaults to 30 days |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Required database credentials |
| `POSTGRES_HOST`, `POSTGRES_PORT` | Default to `127.0.0.1` and `5432` |

## 2. Start PostgreSQL

From the project root:

```powershell
docker compose --env-file backend/.env up -d --wait
```

Stop it with `docker compose --env-file backend/.env stop`. Data persists in a Docker volume. The user, password and database name are applied only when that volume is first created.

**Never run `docker compose down -v` unless you mean to delete every account.** Nothing backs the database up automatically: see [backup and recovery](docs/database-backup.md) and the [database security review](docs/database-security.md).

To use your own PostgreSQL server instead, point the `POSTGRES_*` variables at it. The user needs permission to create databases so that tests can run.

## 3. Run the backend

```powershell
cd backend
```

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
.venv\Scripts\python manage.py migrate
```

```powershell
.venv\Scripts\python manage.py runserver
```

`requirements.txt` gives the allowed versions; `requirements-lock.txt` pins the tested and audited set, which a server installs.

### On a server (`DJANGO_DEBUG` not `true`)

The WSGI application (`gunicorn dastkar.wsgi`) refuses to start with a weak secret or database password, open `ALLOWED_HOSTS`, unset proxy settings or unsafe media folders; `manage.py check --deploy` lists each. It redirects to HTTPS and sends HSTS. Three warnings remain on purpose: no CSRF middleware (no cookies; requests carry a bearer token), and HSTS without subdomains or preload (the parent of a free host name is not ours). Errors and the record of security actions (`dastkar.security`) go to stderr.

A server must also name `DJANGO_SECURITY_LOG`, a file that receives the record of audited actions (`dastkar.security`, also on stderr); the application will not start without it.

Run every five minutes: `expire_orders`, `expire_custom_requests`, `prune_throttles`; daily: `flushexpiredtokens`; nightly, a backup; weekly, `check_media`. [`deploy/systemd/`](deploy/systemd/) has the timers (checked with `systemd-analyze verify`, never run under systemd yet).

### The production stack (Docker, Caddy, Gunicorn)

[`deploy/`](deploy/) is what a server runs, and the rehearsal of it on this computer: `compose.yml` (PostgreSQL, Gunicorn and Caddy; only Caddy is published), `Caddyfile` (HTTPS, public pictures at `/media/`, size limits, closed mode after a restore), `roles.sql` (the three database roles), `dastkar.sh` (build, up, migrate, jobs, backup, restore, rotate-key), `tools/` (encrypted backup, restore and retention), `systemd/` and `environment.example`. Nothing in it reads `backend/.env`.

The rehearsal needs Docker and uses its own database, secrets, pictures and certificate authority in `~/DastkarRehearsal`, reachable only on 127.0.0.1. From the project root, in Git Bash:

```bash
deploy/rehearse.sh init
deploy/rehearse.sh up
deploy/rehearse.sh proxy
deploy/rehearse.sh roles
deploy/rehearse.sh jobs
deploy/rehearse.sh logs
deploy/rehearse.sh e2e security_e2e.py
deploy/drill.sh
deploy/rehearse.sh destroy
```

`up` creates the Super Admin (password in `~/DastkarRehearsal/secrets/pw.txt`). `drill.sh` takes a backup, tries damaged copies and a failing backup, loses the server, restores it (the site stays closed until the key is replaced and the record is done) and does again what was done after the backup. What each step proves, and what has not been tried, is in the [testing report](docs/testing-report.md#stage-133-local-production-rehearsal-22-december-2026).

Health check: <http://127.0.0.1:8000/api/health/>

| Result | Response |
|---|---|
| API and database up | `200 {"status": "ok", "database": "postgresql"}` |
| Database unreachable | `503 {"status": "error", "database": "unavailable"}` |

Tests (PostgreSQL must be running):

```powershell
.venv\Scripts\python manage.py test
```

### Create the Super Admin

Run this yourself in a terminal, after `migrate`:

```powershell
.venv\Scripts\python manage.py createsuperuser
```

It asks for email, full name, phone number (for example `+9647501234567`) and a hidden password. Weak passwords are refused, even if you answer `y` to Django's "bypass password validation" question.

Only one Super Admin is allowed, so a second attempt fails. If its password is lost, run `.venv\Scripts\python manage.py recover_superadmin` ([details](docs/user-management.md#password-recovery)).

For an unattended setup, set `DJANGO_SUPERUSER_EMAIL`, `DJANGO_SUPERUSER_FULL_NAME`, `DJANGO_SUPERUSER_PHONE_NUMBER` and `DJANGO_SUPERUSER_PASSWORD`, run the command with `--noinput`, then remove the password from the environment. Do not store it in `.env` or in a script.

## 4. Run the frontend

In a second terminal:

```powershell
cd frontend
```

```powershell
flutter pub get
```

```powershell
flutter run -d chrome
```

The app opens on the Welcome screen. Start the backend first, and create the Super Admin to use the administration screens.

### Backend base URL

| Target | Default |
|---|---|
| Android emulator | `http://10.0.2.2:8000/api` |
| Web, iOS simulator | `http://127.0.0.1:8000/api` |

Override it (no trailing slash):

```powershell
flutter run --dart-define=API_URL=http://127.0.0.1:8000/api
```

- **Physical Android phone over USB:** run `adb reverse tcp:8000 tcp:8000`, then use the command above.
- **Release builds:** they need `--dart-define=API_URL=https://...` (no default, no HTTP) and, on Android, `android/key.properties` (copy `key.properties.example`); they are never signed with the debug key. Plain HTTP is allowed only in Android debug builds.
- **iOS:** building requires macOS and Xcode. Without a Mac, the [iOS unsigned build](.github/workflows/ios-build.yml) workflow compiles the app on GitHub: start it by hand from the Actions tab. It uses macOS minutes and shows compilation only.

Checks:

```powershell
flutter analyze
```

```powershell
flutter test
```

## User accounts

`accounts.User` (table `accounts_user`) is the Django user model. People log in with their email. Guests are anonymous visitors and have no row.

| Column | Meaning | Rules |
|---|---|---|
| `id` | User ID | Auto-increment primary key |
| `full_name` | Full name | Required, not blank, up to 150 characters |
| `email` | Login | Required, unique, stored in lowercase |
| `phone_number` | Private contact number | Required, unique, international format `+` and 8-15 digits |
| `password` | Salted PBKDF2 hash | Never plain text |
| `preferred_language` | App language | `ckb` (Sorani Kurdish), `ar` or `en`; default `en` |
| `is_active` | Account status | Default `true`; inactive accounts cannot log in |
| `is_artisan` | Artisan role | Default `false`; staff cannot be artisans |
| `is_driver` | Driver role | Default `false`; staff cannot be drivers |
| `is_staff` | Admin role | Default `false` |
| `is_superuser` | Super Admin role | Default `false`; one account at most, always staff and active |
| `suspended_at`, `deleted_at` | Suspension and soft deletion | Empty normally; either one requires `is_active` false |
| `created_at`, `updated_at` | Timestamps | Set automatically |
| `last_login` | Last login | Empty until login records it |

PostgreSQL enforces the uniqueness, format and role rules with constraints.

### Roles

Guest, Customer, Artisan, Driver, Admin and Super Admin. `user.roles` is derived from the account flags, so there is no separate role table. See [roles and permissions](docs/rbac.md) for the permission matrix, the admin API and the audit log.

A customer becomes an artisan or driver on the same account. `roles` does not check `is_active`; use the classes in `accounts/permissions.py`, which do.

The audit log is the `accounts_auditlog` table, linked to the acting and the affected user.

### Relationships

- `accounts_user` to `auth_group`: many-to-many through `accounts_user_groups`
- `accounts_user` to `auth_permission`: many-to-many through `accounts_user_user_permissions`
- `auth_group` to `auth_permission`: many-to-many through `auth_group_permissions`
- `auth_permission` to `django_content_type`: many-to-one

These are Django's built-in permission tables. Admin permissions are stored in them.

### Notes for later work

- `create_user()` does not check password strength. The registration API does; any other code that sets a password must call `validate_password()`.
- Models store phone numbers in international format only. The registration API converts Iraqi `07...` input.
- `QuerySet.update()` skips `updated_at` and email lowercasing; the database still rejects invalid values.

## App ID

The Android and iOS application ID is still the placeholder `com.example.dastkar`. Change it before distributing the app.
