# Dastkar progress

**State at 4 December 2026:** Phase 0 (Artisan terminology) approved and pushed. Commit `972379f` is the Phase 0 end point on `main` of the private repository `MahmoodKosrat/dastkar`; later commits only add these handover documents. Marketplace features are not built. Next steps: [ROADMAP.md](ROADMAP.md). Rules for sessions: [CLAUDE.md](CLAUDE.md).

## Built so far

| Area | What exists | Details |
|---|---|---|
| Foundation | Django project, PostgreSQL in Docker (named volume, bound to 127.0.0.1), Flutter app for Android, iOS (untested) and web | [README.md](README.md) |
| Accounts | Custom user (email login, E.164 phone, preferred language `ckb`/`ar`/`en`), soft delete, status (active, inactive, suspended, deleted) | [README.md](README.md#user-accounts) |
| Authentication | JWT: 15-minute access, 7-day refresh that rotates and is blacklisted after use; password change revokes old access tokens; rate limits | [docs/api-auth.md](docs/api-auth.md) |
| Roles | Guest, Customer, Artisan, Driver, Admin, Super Admin; admin permissions `manage_users`, `manage_artisans`, `manage_drivers` | [docs/rbac.md](docs/rbac.md) |
| Administration API | User list, search, filter, create, edit, status, roles, delete; admins; audit log | [docs/user-management.md](docs/user-management.md) |
| Super Admin | Exactly one, enforced by constraint and triggers; created with `createsuperuser`; reset with `manage.py recover_superadmin` | [docs/user-management.md](docs/user-management.md#super-admin) |
| Flutter app | Welcome, guest home, sign in and register, role dashboards (Customer, Artisan Studio, Driver), profile and language, user management, role management, admin dashboard, Super Admin audit log; three languages | [docs/ui-design.md](docs/ui-design.md), [frontend/README.md](frontend/README.md) |
| Operations | Verified backup script, restore and recovery guide, security review, GitHub guide | [docs/database-backup.md](docs/database-backup.md), [docs/database-security.md](docs/database-security.md), [docs/github.md](docs/github.md) |

Not built: artisan applications, shops, categories, products, media, catalog, favorites, orders, payments, custom orders, messaging, reviews, reports, notifications, password reset, profile editing beyond language.

## Phase 0: Seller renamed Artisan

Official names: English Artisan; Kurdish Sorani دەستکار; Arabic أُسْطَة (plural الأُسْطَوات); Arabic Artisan Studio tab مشغل الأُسْطَة; English tab Artisan Studio; backend `artisan`. The Arabic word is a deliberate branding choice (see [DastKar.md](DastKar.md)).

- **Migration `0006_seller_to_artisan`** (reversible): removes the `user_staff_is_not_seller` check, renames column `is_seller` to `is_artisan`, adds `user_staff_is_not_artisan`, updates permission options, and renames the `manage_sellers` permission row in place so grants keep their ID.
- **Result on the real database:** 3 accounts, 3 grants, 3 audit rows and the token table have identical checksums before and after; there were 0 sellers, so none were converted. The conversion was proved on a restored copy and by `test_artisan_migration.py`. Backup taken first (verified by restoring it).
- **API contract:** role `artisan`, field `is_artisan`, filter `?role=artisan`, permission `manage_artisans`. Old names are refused with 400. No URL contained "seller".
- **Audit rows are untouched.** Old entries keep `is_seller` and `manage_sellers`; `audit.dart` maps them to Artisan.
- **Flutter:** `isArtisan`, `Permission.artisans`, `AppSection.studio`, `T.artisanStudio`; the old Selling tab is Artisan Studio.

## Migrations (`backend/accounts/migrations/`)

| # | Purpose |
|---|---|
| 0001, 0002 | User model, preferred language |
| 0003, 0004 | Roles, audit log, driver, status and single Super Admin constraint |
| 0005 | Triggers: the Super Admin cannot be deleted or demoted, even by SQL |
| 0006 | Seller to Artisan (above) |

The development database is at 0006. Never edit applied migrations.

## Tests (latest runs)

| Run | Result |
|---|---|
| Django `manage.py test` | 150 passed (full, after Phase 0 code); 70 role, permission, user and migration tests passed again after the translation changes |
| `makemigrations --check` | No changes |
| `flutter analyze`, `flutter test` | No issues; 65 passed, 2 skipped (live tests need a disposable server) |
| Live API and screen tests, security script | Passed (61 of 61) on a temporary database |
| Android emulator (debug) | English, Kurdish and Arabic checked on a temporary database; the app also reached the real backend |

Details and what was not tested: [docs/testing-report.md](docs/testing-report.md). After backend or Flutter changes, rerun the suites; the full Django suite takes about four minutes.

## Git

- Remote `origin`: private repository `MahmoodKosrat/dastkar`, branch `main`, tracking and in sync.
- Commits: `5cca9e7` Initial commit; `2722b43` Rename the Seller role to Artisan; `972379f` Arabic Artisan Studio label; then the handover documents.
- Tracked sensitive files: none. Only `backend/.env.example` and `backend/e2e/integrity.sql` match the secret patterns, as intended. Local-only: `.env`, backups in `%USERPROFILE%\DastkarBackups`, `.claude/`, `graphify-out/`.
- Git warns "LF will be replaced by CRLF"; it is harmless.

## Start the application (Windows PowerShell)

Full guide: [README.md](README.md). Open Docker Desktop first.

```powershell
docker compose --env-file backend/.env up -d --wait
```

```powershell
cd backend
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py runserver
```

```powershell
cd frontend
flutter run
```

Health check: `http://127.0.0.1:8000/api/health/`. First-time setup, `.env` and the Super Admin are in the README. Docker Desktop is not always running after a restart, and then the backend returns 503.

## Known limitations

- **Security:** Django connects as the PostgreSQL bootstrap superuser. Least-privilege roles are written and tested but not applied ([docs/database-security.md](docs/database-security.md)). `DEBUG` is on, no HTTPS, rate-limit counters are per process, and the project and its `.env` sit inside OneDrive. Two stopped containers (`DastKar`, `compassionate_spence`) remain from earlier runs.
- **Backups** are manual (`scripts/backup-db.ps1`) and unencrypted.
- **Accounts:** no password reset or change, no profile editing except language, no applying to become an Artisan (an Admin sets the role).
- **Translations:** Kurdish and Arabic are drafts for native-speaker review, except the role names. In Kurdish, دەستکاری means both "crafts" and "approved artisan"; context decides.
- **Platforms:** tested on web and an Android emulator only. No physical phone, no release build, no iOS. The application ID is still the placeholder `com.example.dastkar`.
- **Not done:** a code audit was started and stopped before any finding; no audit report exists.

## Lessons from the Phase 0 session

- Renaming a permission through `Meta.permissions` alone leaves the old row and creates a second one. Rename the row in a `RunPython` step.
- Do not rewrite audit history to match a new name. Keep rows and map old names at display time.
- Rehearse migrations on a restored backup, checksum the tables before and after, and keep the real database read-only until the code is ready. A running dev server breaks when a column is renamed under it.
- A blind text replacement damaged "resellers"; review each changed line, and keep history, quotations and the old starter description unchanged.
- Alphabetical permission lists in tests change when a name changes.
- The Arabic diacritics render correctly in the bundled font; the longer Arabic tab labels fit a 360-pixel phone.
- Local helper scripts for the demo database and emulator driving were temporary and are not in the repository; recreate them when needed.
