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

[`deploy/`](deploy/) is what a server runs, and the rehearsal of it on this computer: `compose.yml` (PostgreSQL, Gunicorn and Caddy; only Caddy is published), `Caddyfile` (HTTPS, public pictures at `/media/`, size limits, closed mode after a restore), `roles.sql` (the database roles), `dastkar.sh` (build, up, migrate, jobs, backup, restore, rotate-key), `tools/` (encrypted backup, restore and retention), `offsite.sh` (the owner's computer: pull, sign, verify), `sshd/` (the server's pull-only account), `systemd/` and `environment.example`. Nothing in it reads `backend/.env`. How to set up a server: [Deploying the pilot server](#deploying-the-pilot-server).

The rehearsal needs Docker and uses its own database, secrets, pictures and certificate authority in `~/DastkarRehearsal`, reachable only on 127.0.0.1. From the project root, in Git Bash:

```bash
deploy/rehearse.sh init
deploy/rehearse.sh up
deploy/rehearse.sh proxy
deploy/rehearse.sh roles
deploy/rehearse.sh jobs
deploy/rehearse.sh offsite
deploy/rehearse.sh push
deploy/rehearse.sh mail
deploy/rehearse.sh push drill
deploy/rehearse.sh logs
deploy/rehearse.sh memory
deploy/rehearse.sh e2e security_e2e.py
deploy/drill.sh
deploy/rehearse.sh destroy
```

`up` creates the Super Admin (password in `~/DastkarRehearsal/secrets/pw.txt`). `drill.sh` takes a backup, tries damaged copies and a failing backup, loses the server, restores it (the site stays closed until the key is replaced and the record is done) and does again what was done after the backup; `rehearse.sh push drill` runs it with push switched on against a stand-in for Firebase. What each step proves, and what has not been tried, is in the [testing report](docs/testing-report.md#stage-133-local-production-rehearsal-22-december-2026).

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

The Android application ID and the iOS bundle identifier are `io.github.mahmoodkosrat.dastkar` (permanent, approved 22 December 2026).

## Deploying the pilot server

Stage 13.5 preparation, complete and owner-approved (22 December 2026); the stage itself is not complete. **Nothing is deployed.** Azure for Students is activated ($100, unused), and the owner has deferred hosting.

### Where to host

1. **A university server**, if the university's IT office confirms all of this in writing: root access and Docker; at least 2 GiB of memory (provisional until deployment testing, below) and 30 GB of disk; a public address with ports 80 and 443 open, and SSH; a DNS name; who else has administrator access (they can read the database and pictures); until when it is available.
2. Otherwise **Azure for Students** ([terms](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0170p/), [free services](https://azure.microsoft.com/en-us/pricing/free-services)): for full-time students aged 18 or more, checked by university email; no credit card; $100 for 12 months, renewable while a student; the subscription is disabled when the credit is spent. **Never upgrade it to pay-as-you-go**, which is what would allow charges. Whether a spending limit applies to it, and whether Iraq is one of its countries, is not stated: check at sign-up, with the allowed regions and VM quota.
   - Virtual machine `B2ats_v2` (2 vCPU, 1 GiB, x86; 750 free hours a month for 12 months; the yearly $100 renews, but the free hours are not said to), Ubuntu LTS. **Its 1 GiB has not been shown to be enough** (the 2 GiB figure below is provisional until deployment testing); a 2 GiB size would be paid from the credit: check the price before choosing.
   - Disk: **Standard SSD, 32 GB** (about $2.40 a month; the portal's default premium disk costs more than double). Static public IPv4: about $3.65 a month. Together about $73 a year of the $100 (West Europe list prices); whether either is free for students is not confirmed. A 64 GB disk would exceed the credit.
3. Not recommended: Oracle Always Free (more memory, but idle machines can be reclaimed and its sign-up terms could not be checked) and Google's free tier (needs a billing account and can charge).

### What it needs

**Plan on 2 GiB of memory: provisional until deployment testing.** The caps below and Caddy add up to about 1.8 GiB with 3 workers, both optional workers and one job, which would leave about 250 MiB for the operating system and Docker; nobody has measured their share. Re-encoding pictures decides it: one transparent 2048 px WebP adds about 120 MiB, one stored 4096 px one about 410 MiB, so only one picture larger than an upload may be is published at a time (without that limit, publishing several at once got web processes killed). Peaks measured by `deploy/rehearse.sh memory` (little data, web limited to 2 CPUs, no swap), with 2 and 3 workers:

| Container | Measured peak | Cap (`deploy/compose.yml`) |
|---|---|---|
| web | 617 and 757 MiB | `WEB_MEM_LIMIT`: 1000m (set 800m for 2 workers) |
| db | up to 224 MiB, `shared_buffers` full | 320m |
| mail, push | about 70 MiB each | 96m each |
| one-off commands, backup, restore | 66 MiB (the five-minute job), under 30 MiB (backup) | 256m |
| caddy | about 24 MiB | none yet |

In three runs, with 3 workers every health check answered within 2 seconds; with 2, checks waited up to 3.1 seconds while both workers were re-encoding. **A 1 GiB machine, the free Azure `B2ats_v2` above included, has not been shown to work:** with a 4096 px publish under way, 2 workers, the database, Caddy and the job need about 900 MiB before the operating system. A new installation holds no such pictures and would need less, but that was not measured. Confirm on the real machine: the operating system's and Docker's own share, real data and real traffic were not measured.

Disk (estimate): each backup set holds a full copy of the pictures. On 32 GB, pictures can reach about 1 GB with the default 18 sets, or about 2 GB with `KEEP_DAILY="7"` and `KEEP_WEEKLY="2"`.

**Choose the host name before building the app**, which has the address compiled in. Use a university name or a free name on its own domain such as DuckDNS. An Azure `*.cloudapp.azure.com` name is not on the public suffix list, so it shares Let's Encrypt's certificate limits with every other Azure user.

### Server checklist

1. Ubuntu LTS; administrator SSH by key only; firewall open for 22, 80 and 443 only; automatic security updates; Docker Engine with the compose plugin; 2 GB swap.
2. Accounts: `sudo groupadd --gid 10001 dastkar-files`; the job account `sudo useradd --system --user-group --groups docker dastkar` (the `docker` group equals root: nobody else belongs in it); the copy account `sudo useradd --system --no-create-home --gid 10001 --shell /usr/sbin/nologin dastkar-pull`, **not** in the `docker` group.
3. Folders: `sudo install -d -m 0755 /srv/dastkar-export`; `sudo install -d -o 10001 -g 10001 -m 0750 /srv/dastkar-export/backups /srv/dastkar-export/record`; `sudo install -d -o 10001 -g 10001 -m 0700 /etc/dastkar/restore-key`; `sudo install -d -m 0755 /etc/dastkar/recipients /etc/dastkar/signers`.
4. The repository at `/opt/dastkar`; `/etc/dastkar/dastkar.env` from [`deploy/environment.example`](deploy/environment.example), owned by `dastkar`, mode 0600, every secret generated on the server; the owner's `recipients.txt` in `/etc/dastkar/recipients/` (mode 0644, as `allowed_signers` must be at a restore). Bring the private repository over with a read-only deploy key or as a copied archive, never with a personal token.
5. Copy [`deploy/sshd/dastkar-pull.conf`](deploy/sshd/dastkar-pull.conf) to `/etc/ssh/sshd_config.d/`; put the owner's `pull_key.pub` in `/etc/dastkar/pull_authorized_keys` (root's, 0644); `sudo sshd -t`, then restart SSH. Read the server's host key **from the provider's console** (`cat /etc/ssh/ssh_host_ed25519_key.pub`).
6. Point the DNS name at the server and open 80 and 443 **before** the first start (failed certificate attempts are rate-limited). Then `sudo env ENV_FILE=/etc/dastkar/dastkar.env /opt/dastkar/deploy/dastkar.sh build` and `... up`. Run `build`, `up`, `restore-key`, `restore`, `rotate-key`, `reopen` and `finish-recovery` this way, with `sudo`: they rewrite the environment file, which the job account cannot do in `/etc/dastkar` (the timers' jobs need no `sudo`). Then create the Super Admin yourself; seed the catalog.
7. Scheduled jobs: copy `deploy/systemd/*` to `/etc/systemd/system/`, `sudo systemctl enable --now dastkar-{expire,tokens,backup,media-check}.timer`, then run one backup by hand (`systemctl start dastkar-job@backup`) and read its log. Times are the server's time zone (on a UTC machine, the 02:30 backup runs at 05:30 in Erbil).
8. Pull, sign and verify once from the owner's computer, and restore that set onto a second, empty machine or a rehearsal before real data arrives. Also before real data, confirm the memory size (above): note what the operating system and Docker use, then send simultaneous picture uploads and watch for killed processes and slow health checks.
9. **Still open, close before real data:** the check made before a restore writes anything accepts some picture archives that were cut short **before** they were encrypted (damage to a finished set is still refused by its checksums and encryption; `tar` does not notice a cut between or inside entry headers). The checksum comparison after the restore should catch a lost file; that was read in `deploy/tools/restore-set.sh`, not exercised.

| Job | When | What |
|---|---|---|
| `expire` | every 5 minutes | overdue orders and custom requests, old rate-limit counters |
| `tokens` | daily 03:10 | expired session records |
| `backup` | daily 02:30 | one encrypted set; the site answers 503 meanwhile |
| `media-check` | Monday 04:00 | every picture a row names exists |

Push notifications ([how they work](docs/artisans.md#push-notifications-phase-13-stage-131)) stay off until a Firebase project exists (the free Spark plan; no card). Then: put the project's `google-services.json` in `frontend/android/app/` (never committed) and build the app; put its `service-account.json` in `PUSH_CREDENTIALS_DIR` (readable by 10001, never in the repository), set `DJANGO_PUSH_PROVIDER="fcm"` and `FCM_PROJECT_ID`, and run `... up`, which starts the worker (about 65 MiB). `DB_PUSH_PASSWORD` is needed in the environment file either way.

Email (address verification and password reset, [how it works](docs/api-auth.md#email-verification-and-forgotten-passwords)) stays off until a provider is chosen. Then set `DJANGO_EMAIL_DELIVERY="smtp"`, a random `DJANGO_EMAIL_CODE_KEY` and the `DJANGO_EMAIL_*` settings of [`environment.example`](deploy/environment.example), and run `... up`, which starts the mail worker; it alone holds the mail password. `DB_MAIL_PASSWORD` is needed in the environment file either way. For local testing run [Mailpit](https://github.com/axllent/mailpit) (`docker run -d -p 127.0.0.1:8025:8025 -p 127.0.0.1:1025:1025 axllent/mailpit`), set the values commented in `backend/.env.example` and run `manage.py send_email` beside the server.

### The owner's computer

Once, in Git Bash, from the project folder. `~/DastkarOffsite` must never be a synced folder; keep a second copy of `identity.txt` and `signing_key` offline. Losing `identity.txt` loses every backup.

```bash
export MSYS_NO_PATHCONV=1
mkdir ~/DastkarOffsite
docker build -t dastkar-tools deploy/tools
ssh-keygen -t ed25519 -N "" -C dastkar-pull -f ~/DastkarOffsite/pull_key
ssh-keygen -t ed25519 -C dastkar-signing -f ~/DastkarOffsite/signing_key   # give this one a passphrase
echo "owner namespaces=\"dastkar-backup\" $(cat ~/DastkarOffsite/signing_key.pub)" > ~/DastkarOffsite/allowed_signers
docker run --rm -v "$(cygpath -m ~/DastkarOffsite):/k" --entrypoint bash dastkar-tools -c 'age-keygen -o /k/identity.txt && age-keygen -y /k/identity.txt > /k/recipients.txt'
```

Then write `~/DastkarOffsite/offsite.env` (`PULL_HOST=name`, `PULL_PORT=22`) and `~/DastkarOffsite/known_hosts` (`name` followed by the host key line read from the console).

- `deploy/offsite.sh pull` fetches new sets and the security record. It raises `ALARM` and fails if a set here differs from the server's, the record was rewritten or shortened, or the newest set is older than 48 hours. It needs no Docker and no private key but the pull key.
- `deploy/offsite.sh sign` and `verify`, by hand, at least weekly. `sign` asks for the passphrase once per new set and once for the record. **A set that was not pulled and signed cannot be restored.**

A daily pull on Windows (not registered by anything here; put your project path in it):

```powershell
Register-ScheduledTask -TaskName 'Dastkar pull' -Trigger (New-ScheduledTaskTrigger -Daily -At 1pm) -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable) -Action (New-ScheduledTaskAction -Execute 'C:\Program Files\Git\bin\bash.exe' -Argument '-lc "/c/path/to/DastKar/deploy/offsite.sh pull >> ~/DastkarOffsite/pull.log 2>&1"')
```

Nobody is told when it fails: read `pull.log`, or the task's last result, regularly.
