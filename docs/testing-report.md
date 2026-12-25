# Dastkar testing report

**Date:** 28 November 2026. **Scope:** authentication, roles and user management (Django API, PostgreSQL, Flutter app). Marketplace features are not built and were not tested.

**Environment:** Windows 11, Python 3.14.5, Django 5.2, Django REST Framework 3.16, SimpleJWT 5.5.1, PostgreSQL 17 (Docker), Flutter 3.50.1 / Dart 3.14, web build in Chromium, Android emulator `Medium_Phone_API_37.0` (x86_64, API 37).

## Summary

| Run (final code) | Result |
|---|---|
| Django tests | **148 passed, 0 failed** |
| Flutter tests (`flutter test`) | **64 passed, 0 failed, 2 skipped** (the two live tests, run separately below) |
| Live API client test against a running server | **Passed** |
| Live screen journey against a running server | **Passed** |
| HTTP security script (privilege escalation, access control) | **61 passed, 0 failed** |
| Database integrity queries | **9 of 9 passed**; 3 forbidden SQL changes were refused |
| `flutter analyze`, `dart format` check | No issues |
| Django `check`, `makemigrations --check` | No issues, no pending migrations |
| Web build | Succeeded |
| Android debug build | **Succeeded** |
| Android emulator, manual checks | **Passed** for the journeys [listed below](#android) |
| Physical Android phone | **Not tested** |
| iOS | **Not tested** (needs macOS) |

The automated runs above were made before the Android checks and were not repeated for them; no application code changed in between.

The live tests, Android checks, security script and integrity queries used temporary databases that were deleted afterwards. The development database was not given any accounts.

The security script ran after the last backend change. Both tools are kept in [`backend/e2e/`](../backend/e2e/): from `backend/`, with the same environment as `scripts/demo-env.sh server`, `python e2e/security_e2e.py <file containing the Super Admin password>` against that server on port 8001, then `integrity.sql` with `psql`. Use only a **disposable** database whose Super Admin is `root@example.test`: the script creates accounts.

## Coverage by requirement

D = Django test, F = Flutter test, L = live test against a running server, S = security script, B = manual check in the browser, A = manual check on the Android emulator.

| Requirement | How verified | Result |
|---|---|---|
| Successful and unsuccessful registration | D, F, L, S, A (successful only) | Passed |
| Duplicate registration | D, F, L | Passed |
| Correct and incorrect credentials | D, F, L, B, A | Passed |
| Login persistence | F, L (new session, same storage), B (page reload), A (app force-stopped and reopened) | Passed |
| Logout removes credentials and revokes the refresh token | D, F, L, B, A | Passed. In the browser and on Android both stored tokens were removed and the server answered `204` |
| Token expiry and refresh | D (expired token), F, L with a **5-second** test lifetime | Passed. The real 15-minute expiry was not waited out |
| One refresh token works once, even when sent simultaneously | D, S | Passed after a fix |
| Role-specific navigation (Guest, Customer, Artisan, Driver, Admin, Super Admin) | F; L for Customer and Super Admin | Passed |
| Unauthorized API access and guest restrictions | D, F, S | Passed |
| Privilege escalation attempts | D, L, S | Passed |
| Create, edit, delete users | D, F, L; B for listing | Passed |
| Activate, deactivate, suspend | D, F, L, S | Passed |
| Role assignment, admin creation and revocation | D, F, L, S | Passed |
| Admin and Super Admin restrictions; one Super Admin | D, F, S, database queries | Passed |
| Form validation and interface behaviour | F, L, B | Passed |
| English, Kurdish Sorani and Arabic, both directions, narrow and wide | F (all three); B for English and Arabic; A (selected screens in all three) | Passed. Kurdish was viewed on Android, and in the browser only in an earlier stage |
| Connection failure | F, B, A | Passed: "No connection", and "Try again" recovers |
| Server error | D, F, B (database stopped) | Passed after a fix |
| Database integrity | D, database queries | Passed |

## Issues found and fixed

No test failed in the final run. These defects were found during this stage; each fix has a regression test.

| # | Problem | Fix | Test |
|---|---|---|---|
| 1 | **Security:** one refresh token sent several times at once returned new sessions each time | Refreshes for one account now take turns (row lock) | `test_robustness.SimultaneousRefreshTests` |
| 2 | **Security:** a refresh did not wait for a suspension or deletion in progress | Same lock | `test_refresh_waits_for_a_change_to_the_account` |
| 3 | Deeply nested JSON caused a server error | Answered as `400 parse_error` | `HostileInputTests` |
| 4 | With the database down in debug mode, answers took 18 s, so the app said "No connection" | Fast `503 service_unavailable` | `DatabaseOutageTests` |
| 5 | **Security:** logging out during a token refresh left the new token usable | The app revokes it too | `a token issued during logout is revoked as well` |
| 6 | Logging out during a slow token save could leave tokens stored | Storage changes run in order | `logout during a slow token save leaves nothing stored` |
| 7 | At start-up, a server error or rate limit was reported as "No connection" | The correct message is shown | `starting with a server error explains it` |
| 8 | A role change appeared only after restarting the app | Roles reload when the app is resumed | `returning to the app picks up a new role` |
| 9 | Audit log symbols were missing from the app font, so the web app downloaded them from Google and could show them blank offline | Replaced with characters the font has and translated Yes/No | `the audit log uses only characters the app font has` |

## Android

An earlier attempt stopped for lack of disk space. After space was freed, the build was repeated with the downloaded components.

**Build:** `flutter build apk --debug` succeeded in 47 seconds. Output: `frontend\build\app\outputs\flutter-apk\app-debug.apk` (about 168 MB). There were deprecation warnings only (`android.builtInKotlin`, `android.newDsl`, the Kotlin Android plugin and old variant APIs); they may need attention after a Flutter or Gradle upgrade.

**Emulator checks** (installed with `adb install`, Django on `127.0.0.1:8000`, reached by the app at `10.0.2.2`):

| Check | Result |
|---|---|
| App starts and shows the Welcome screen | Passed |
| Register a customer | Passed (`201`) |
| Force-stop and reopen: still signed in | Passed (`200` from `/auth/me/`) |
| Stored tokens | Written through Android secure storage (RSA-OAEP key wrap, AES-GCM); no readable token found in app files |
| Change language to Kurdish and to Arabic | Passed: saved to the account (`200`), right-to-left layout |
| Wrong password | Passed: `401` and a clear message |
| Super Admin sign-in and dashboard | Passed |
| User list, user details, suspend a customer | Passed (`200`); the change appeared in the audit log |
| Server stopped, then restarted | Passed: "No connection", and "Try again" recovered |
| Log out (customer and Super Admin) | Passed (`204`); only the language preference stayed stored |
| Flutter errors or crashes in the device log (checked at the end) | None found |

**Not tested on Android:** a physical phone, a release build, guest browsing, Artisan, Driver and Admin screens, creating, editing and deleting users, role assignment, duplicate registration, token refresh after expiry, screen rotation and other screen sizes.

### Run on the emulator

1. Start Docker Desktop. From the project root:

```powershell
docker compose --env-file backend/.env up -d --wait
```

2. From `backend\`:

```powershell
.venv\Scripts\python manage.py migrate
```

The development database had no accounts after these checks, so create the Super Admin once with `.venv\Scripts\python manage.py createsuperuser`. It cannot be deleted, so check the email first. (The checks above used `adb install`. `flutter run` was executed afterwards from a Terminal panel and started the app. Its first attempts failed because the project's Dart packages existed only in an app-private copy of `AppData`, created by the tool that had downloaded them; they were copied into the user's Pub cache. If packages are reported missing again, run `flutter pub get` in your own terminal.)

```powershell
.venv\Scripts\python manage.py runserver
```

3. In a second terminal:

```powershell
$env:Path += ";C:\flutter_windows_3.50.1-stable\flutter\bin"
```

```powershell
flutter emulators --launch Medium_Phone_API_37.0s
```

4. When the emulator has started, from `frontend\`:

```powershell
flutter run
```

The app uses `http://10.0.2.2:8000/api` by default on Android. The emulator needs several gigabytes of free disk space: free space fell from 25 GB to 16 GB when it was started for these checks.

### Run on a physical Android phone (not yet tested)

1. On the phone, enable Developer options and USB debugging, connect it by USB and accept the prompt.
2. Start the database and Django as above, and add Flutter to `PATH`.
3. Forward the phone's port 8000 to the computer (repeat after reconnecting):

```powershell
& "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" reverse tcp:8000 tcp:8000
```

4. From `frontend\`:

```powershell
flutter run --dart-define=API_URL=http://127.0.0.1:8000/api
```

If the emulator is also running, `flutter run` asks which device to use. For `adb`, stop the emulator or add `-s` with the phone's ID. The APK built above points to the emulator address, so do not copy it to a phone. Plain HTTP works only in debug builds.

## Known limitations

- An access token keeps working for up to 15 minutes after logout. Suspension and deletion block it immediately.
- Logging out while offline removes the tokens from the device but cannot revoke them on the server.
- Rate limits are kept in each server process and reset on restart.
- Browser token storage is encrypted but weaker than Android Keystore or iOS Keychain.
- In Kurdish, Flutter's own labels (such as some tooltips) appear in Arabic.
- Kurdish and Arabic wording has not been reviewed by a native speaker.
- No password change or reset for ordinary users, no profile editing beyond language, and no artisan application.
- Admin endpoints have no rate limit.
- The planned user evaluation (task time, errors, satisfaction) has not been carried out.

## Remaining work before a real release

Django's `check --deploy` reports four warnings expected in development (CSRF middleware, HSTS, HTTPS redirect, debug mode). Production needs HTTPS, `DJANGO_DEBUG=false`, a shared cache for rate limits, a production web server, and a real application ID instead of `com.example.dastkar`.

## Repeat the tests

With Docker running, from the project root:

```powershell
docker compose --env-file backend/.env up -d --wait
```

From `backend\`:

```powershell
.venv\Scripts\python manage.py test
```

From `frontend\`:

```powershell
flutter test
```

```powershell
flutter analyze
```

The live tests create accounts, so run them only against a disposable database ([instructions](../frontend/README.md#tests)).

## Demonstration for the professor (about 10 minutes)

### Before the demonstration

1. Add `C:\flutter_windows_3.50.1-stable\flutter\bin` to `PATH` and start Docker Desktop.
2. From the project root:

```powershell
docker compose --env-file backend/.env up -d --wait
```

3. From `backend\`:

```powershell
.venv\Scripts\python manage.py migrate
```

```powershell
.venv\Scripts\python manage.py createsuperuser
```

Create the Super Admin only once. Choose your own password.

```powershell
.venv\Scripts\python manage.py runserver
```

4. In a second terminal, from `frontend\`:

```powershell
flutter run -d chrome
```

Create the Super Admin carefully: the account cannot be deleted, even with SQL, so check the email before confirming.

Rehearse once. Rehearsal leaves reserved emails and phone numbers behind, so rehearse and demonstrate in separate databases instead of deleting anything. **Do not run `docker compose down -v`: it permanently deletes every account.** [Back up](database-backup.md) first.

After step 2, create an empty demonstration database (use a new name, such as `dastkar_demo2`, each time you need a clean one):

```powershell
docker exec dastkar-db-1 sh -c 'createdb -U $POSTGRES_USER dastkar_demo'
```

Then, in the terminal used for step 3, select it before running those commands:

```powershell
$env:POSTGRES_DB = "dastkar_demo"
```

This affects only that terminal; close it to return to the normal database. Do not run `docker compose` in it.

### Script

| Step | Do | Shows |
|---|---|---|
| 1 | **Browse as guest** | Limited access without an account |
| 2 | Register a customer; log out; register the same email again | Validation and duplicate prevention |
| 3 | Switch to Kurdish, then Arabic, then English | Three languages, right-to-left |
| 4 | Sign in with a wrong password, then correctly; reload the page | Error message; the session persists |
| 5 | Log out; sign in as Super Admin | Super Admin dashboard and navigation |
| 6 | **Create admin** with only "Manage users" and "Manage artisans" | Permissions |
| 7 | Open the customer, **Manage roles**, give Artisan and Driver | Role assignment |
| 8 | Sign in as the customer | Artisan Studio and Deliveries tabs, no admin screens |
| 9 | Sign in as the limited admin; open the customer's roles | Driver is disabled; admins and the Super Admin are not listed |
| 10 | Search, filter, create and edit a user | User management |
| 11 | Suspend the customer, then try to sign in as them | Account blocked |
| 12 | Delete a user through the confirmation dialog; filter by "Deleted" | Safe deletion |
| 13 | As Super Admin, open **Audit log** | Accountability |
| 14 | Stop the server, open **Users**, restart it, press **Try again** | Connection failure handling |

Run the automated tests live if asked; the Django suite takes about four minutes.

### If something goes wrong

| Symptom | Fix |
|---|---|
| "Too many tries" | Restart `runserver` (limits: 10 sign-ins per minute, 20 per hour per email, 10 registrations per hour) |
| "No connection" | Check `runserver` is running |
| "Something went wrong on our side" | Check Docker and the database container |
| `flutter` is not recognised | Add the folder above to `PATH` |
| Super Admin password forgotten | `manage.py recover_superadmin` |

## Artisan role migration (4 December 2026)

The Seller role was renamed Artisan in the database, API, Flutter app and documents (migration `0006_seller_to_artisan`). A backup was made first (`dastkar-20261204-163731.dump`, restored into a throwaway container and checked).

| Check | Result |
|---|---|
| Rehearsal on a restored copy, with one account made a seller | Account became an artisan; permission row 26 renamed in place with its grant; audit rows identical; reverse to 0005 and forward again both worked |
| Real database, before and after | Hashes of accounts (3), grants (3), audit rows (3) and the token table (6) identical; column, constraint and permission renamed; 0 sellers existed, so 0 were converted |
| Django tests | **150 passed** (new: migration test, old Seller names refused) |
| Flutter tests, `flutter analyze` | **65 passed, 2 skipped**; no issues (new: audit rows written before the rename) |
| Live API client test and live screen journey, security script | **Passed**; **61 of 61** checks, on a temporary database that was deleted afterwards |
| Android emulator (debug build, temporary database) | Signed in as Super Admin; dashboard "Artisans" tile, Artisan role filter, Artisan role labels and audit text checked |

**Not tested:** signing in to the real accounts on the emulator (their passwords are not known to the tools), Kurdish and Arabic screens of the new wording on the emulator, a physical phone. The Kurdish and Arabic role names used in that run were drafts; the final names, دەستکار (Kurdish) and أُسْطَة (Arabic), are set in `DastKar.md` and were checked in the next section.

### Final terminology check (4 December 2026)

Role names were then fixed as Artisan (English), دەستکار (Kurdish Sorani), أُسْطَة (Arabic) and `artisan` (backend), and the *Selling* tab was renamed *Artisan Studio* (see `DastKar.md`). No database migration was added for this.

| Check | Result |
|---|---|
| `flutter analyze`, `flutter test` | No issues; **65 passed, 2 skipped** |
| Django role, permission, user-management and migration tests | **70 passed**; `makemigrations --check`: no changes |
| Android emulator, English, Kurdish and Arabic, temporary database (since deleted) | Passed: Artisan Studio tab, approved-artisan badge, role chips, Artisans dashboard tile, role management and its warning text, and the admin Users list; the Arabic diacritics display correctly |
| Real Django (port 8000) and real database | App sent a sign-in with a made-up email and got the server's "not correct" answer; Django logged `POST /api/auth/login/ 401`. The real database still holds 3 accounts and 1 Super Admin |

**Not tested:** signing in to the real Super Admin account (left to its owner), notifications (not built yet), a physical phone. The Kurdish دەستکار is also the spelling of the brand name and of "crafts" (دەستکاری), so some labels depend on context.

## Phase 1: categories and subcategories (4 December 2026)

Approved and committed (4 December 2026). Reference: [catalog.md](catalog.md).

| Check | Result |
|---|---|
| Backup before migrating | `dastkar-20261204-184533.dump`, restored into a throwaway container by `scripts/backup-db.ps1` (3 accounts, 3 audit entries, 32 migrations) |
| Rehearsal on a restored copy (`dastkar_rehearsal`, since dropped) | `accounts` 0007 and `catalog` 0001 applied; hashes of accounts (3), grants (3), audit rows (3), outstanding and blacklisted tokens (6 each) identical before and after; reverse to `accounts` 0006 and forward again worked; `seed_catalog` twice gave 7 and 37 |
| Real database | Migrated; `makemigrations --check` no changes. The same hashes were taken on the real database afterwards and are **identical** to the backup's (accounts, grants, audit rows, tokens). The real database was not seeded |
| Django tests | **187 passed** (37 new in `catalog/tests.py`: creation and editing, duplicates ignoring case and spacing, required translations and the database constraints, invalid parents, no delete, visibility rules and parent effects, archive and restore, reorder, search and filters, summary, public language and fields, stale token, permissions for every role and a granted Admin, grant through the Admin API, audit entries, picture checks by content, size limit, seed idempotency and respect for admin changes). One older migration test was updated: it counted all `manage_` permissions and now checks the rename itself |
| Flutter `analyze`, `test` | No issues; **97 passed, 2 skipped** (32 new in `test/catalog_test.dart`, including the guest tiles from the public API, in the chosen language, with no sign-in header, and absent without a dangling heading when the server is down: API client, dashboard counts from the server, search and filter requests, empty, offline and refused states, section visibility by grant, reorder requests, create and edit forms, field and picture errors, confirmations, subcategories, English, Kurdish and Arabic at 360 and 1280 pixels with the reading direction, audit text) |
| Android emulator `Medium_Phone_API_37.0`, debug build, temporary database `dastkar_demo_x` on port 8001 (dropped afterwards) | `integration_test/catalog_emulator_test.dart` **passed**: sign in as the Super Admin; Categories with the seeded counts; create a category with three names and a picture; add and edit a subcategory; move the category up; deactivate (gone from the public API); reactivate (back); archive (gone); restore (back); audit entries for every step; Admin without the grant, Customer and Artisan refused (403) on list and create, no token refused (401). A screenshot showed the picture and Kurdish and Arabic names rendering |
| Existing live suites, temporary database `dastkar_live_x` (dropped) | `live_api_test.dart` (updated: the Super Admin now has 4 permissions) and `live_ui_test.dart` **passed**; `security_e2e.py` (run against port 8001) **61 of 61** |
| Cleanup | Demo database dropped, demo pictures and the throwaway password file deleted, server and emulator stopped, temporary Gradle setting removed |

**Not tested:** the device gallery picker (the test supplied the picture; the upload and the server checks were real); a physical phone; Kurdish and Arabic screens on the emulator other than the detail screenshot; signing in to the real accounts; running `seed_catalog` on the real database; serving pictures outside `DEBUG`. The emulator run was made before the final guest-tile and subcategory-date changes. It needed a temporary 2 GB Gradle heap because of low free memory.

### Phase 1 final review (4 December 2026)

| Check | Result |
|---|---|
| Pictures | `backend/dastkar/images.py` re-encodes every upload; `dastkar/test_images.py` (17 tests) covers GPS, device and owner EXIF removal for JPEG and WebP, orientation, PNG text chunks and appended bytes, animation, quality, CMYK, palette and alpha, non-images, GIF, truncated files, size limits and decompression bombs refused in under a second |
| `seed_catalog` | Found by slug: renamed records kept, no duplicates, edits, pictures, order, inactive and archived state kept, name clashes stop the run with a list and change nothing, a failure halfway rolls back |
| Real database | Verified backup `dastkar-20261204-191855.dump` first. Seeded: **7 categories, 37 subcategories, all active, no blank translations, no pictures**; a second run created 0. Accounts (3), grants, audit rows and tokens have identical hashes before and after; one Super Admin. Public API (checked on a temporary server on port 8001 and on the running real server on 8000): 7 categories and 37 subcategories in English, Kurdish and Arabic |
| Media | `backend/media/` held only demonstration pictures (created by the throwaway server; the real catalog tables did not exist before this phase and hold no pictures). Permanent uploads use `DJANGO_MEDIA_ROOT` (default `backend/media/`); documented in `catalog.md`. Demo runs used a throwaway folder that was deleted |
| Django | **204 passed**; `makemigrations --check`: no changes |
| Flutter | `analyze` no issues; **97 passed, 2 skipped** |
| Android emulator, temporary database `dastkar_demo_x` (dropped) | Integration test passed: guest tiles, Super Admin sign-in, dashboard counts, create with three names and a picture, subcategory with created/updated dates, edit, reorder, deactivate and reactivate (public API follows), archive and restore, Arabic and Kurdish (and back to English) with right-to-left navigation and names starting at the right edge, audit entries, refusals for an Admin without the grant, Customer, Artisan and guest, and the Customer home tiles. By hand: the real Android photo picker chose a JPEG carrying GPS and device EXIF and orientation 6; it uploaded, rendered upright, and the stored file is 420 x 640 with no EXIF |
| Cleanup | Demo database, server, pictures, password files and the temporary Gradle setting removed; emulator stopped. The installed debug app is the default build for `10.0.2.2:8000`; it showed the real categories from the running real server |

**Not tested:** signing in to the real accounts; a physical phone; iOS; serving pictures outside `DEBUG`. The emulator test is slow when memory is short (about 10 minutes), and attaching an accessibility tool during it makes Flutter report an open semantics handle at the end.

## Phase 2: Artisan applications and specialties (5 December 2026)

Approved by the owner. Reference: [artisans.md](artisans.md).

| Check | Result |
|---|---|
| Backup before migrating | `dastkar-20261204-203642.dump`, restored by `scripts/backup-db.ps1` (3 accounts, 3 audit entries, 34 migrations) |
| Rehearsal on a restored copy (since dropped) | `accounts` 0008 and `artisans` 0001 applied; hashes of accounts, grants, audit rows, tokens, categories (7) and subcategories (37) identical before and after; reverse to `accounts` 0007 and forward again worked |
| Real database | Migrated; the same hashes were identical afterwards; `makemigrations --check` no changes. 7 active categories, 37 active subcategories, 3 accounts, 1 Super Admin, 0 applications |
| Django | **240 passed** (34 new in `artisans/tests.py`: who may apply, drafts and slugs, field and specialty validation with inactive, archived and parent-inactive catalog entries, consents with version and time, required information, submit, lock, withdraw and resubmit, permissions for every role and an Admin without the grant, approval creating profile, specialties, role, audit and notice, partial approval and no category-wide rights, decision rules, atomic failure, own application, rejection and changes with private notes hidden from the applicant, list filters, search, ordering and summary, a manually granted role is not eligibility, eligibility after deactivation, archiving and restoring, restriction, suspended accounts, specialty requests and their review, picture cleaning, private storage and access control, invalid and oversized pictures and the picture limit, notifications, audit listing, and two threads approving at once: exactly one succeeds) |
| Flutter | `analyze` no issues; **122 passed, 2 skipped** (25 new in `test/artisan_test.dart`: account type choice, signing up as an Artisan opens the wizard, Become an Artisan and resume, wizard validation and per-step saving, catalog specialty picker with search across categories, consent and terms, portfolio upload, server refusals, status screens, withdrawal confirmation, Artisan Studio specialties and requests, review dashboard, filters, partial approval, message rules, specialty requests, and English, Kurdish and Arabic layouts at 360 and 1280 pixels). Two existing tests changed: sign-up now passes through the account type screen, and one request-log check ignores the new `artisans/me` call |
| Android emulator `Medium_Phone_API_37.0`, temporary database `dastkar_demo_x` with private and public media in throwaway folders (all dropped) | `integration_test/artisan_emulator_test.dart` **passed** (about 2.5 minutes): Customer sign-up; sign-up through the Artisan option opens the wizard; business details; three specialties across two categories from the live catalog; portfolio picture; draft saved and resumed with its values; submission; **no Artisan role and no profile while pending**; a reviewer (Admin with only `manage_artisans`) approved with one specialty declined; the Artisan signed in again: Artisan Studio appeared, Customer home and its tiles stayed, the declined specialty was not granted; an additional specialty was requested and approved, the approved list updated and eligibility became true; the Studio tab in Arabic (مشغل الأُسْطَة) and Kurdish (ستۆدیۆی دەستکار) with right-to-left navigation; refusals: Customer, an Admin without the grant and an old Artisan got 403 on the review endpoints, another person's application 404, guests 401, private pictures 401 for guests and 404 for another account |
| Real Android photo picker, by hand | Sign-up through the Artisan option, wizard to the location step, the system photo picker chose a JPEG with GPS, device and orientation data; it uploaded, showed upright in the portfolio, and the application was submitted. The stored file is a 420 x 640 JPEG with no EXIF, in the private folder; the public media folder stayed empty |
| Cleanup | Demo database, server, pictures, password and photo files and the temporary Gradle setting removed; emulator stopped. The installed debug app is the default build for `10.0.2.2:8000`; it showed the real categories from the running real server, which answers `artisans/me/` with 401 without a token |

**Not tested:** `security_e2e.py` and the live suites were not re-run after Phase 2 (their code paths are unchanged); a physical phone; iOS; signing in to the real accounts; a selling-restriction screen (the API is tested). The wizard run in the integration test used a stand-in picture; the real picker was verified separately by hand.

### Phase 2 follow-up (5 December 2026)

No new migration (`makemigrations --check`: no changes), so no backup or rehearsal was needed; the real database was not touched.

| Check | Result |
|---|---|
| Django (full suite) | **254 passed** (14 new in `artisans/tests.py`: restriction permissions for every role, mandatory reason, restrict and restore keeping the account, notice, audit entry and history, restore not bypassing a suspended account or unavailable specialties; rejected and withdrawn history for both sides; reuse of earlier details without decisions, pictures or consent, foreign ids refused; draft survives sign-out and sign-in; unauthorised approval and privilege fields; suspended account; specialty restrictions; private pictures refused to other Customers, Artisans, Admins without the grant and Drivers; Django's debug media server cannot reach private files) |
| Flutter | `analyze` no issues; **129 passed, 2 skipped** (7 new in `test/artisan_test.dart`: leave dialog with keep, discard and save, Back saves the step, failed save keeps the typing, selling restrict and restore with confirmation, no controls on a pending application, earlier applications and Apply again) |
| `security_e2e.py`, temporary database `dastkar_live_x` on port 8001 (dropped) | **99 of 99** (38 new Artisan checks: guest, Customer and Admin-without-grant refusals on every reviewer endpoint, privilege fields refused, approval by the applicant, a Customer or an Admin without the grant refused, double approval, restriction without a reason, by the Artisan or by an unauthorised Admin refused, restriction visible to the Artisan, specialty requests blocked, restore). `integrity.sql`: all checks PASS and the three protection statements were refused |
| Live suites, same database | `live_api_test.dart` and `live_ui_test.dart` **passed** (the UI test now passes through the account-type screen; the first run hit the login throttle left by the security script, a server restart cleared it) |
| Pictures | Covered by Django tests (see above); backup rules for `media/` and `private_media/` written in [database-backup.md](database-backup.md) |

| Android emulator `Medium_Phone_API_37.0`, temporary database `dastkar_demo_x` on port 8001 (dropped) | `integration_test/artisan_followup_test.dart` **passed** (about 1 minute). The first attempt a day earlier could not start the emulator (insufficient RAM: another program held about 3 GB); it was run once RAM was free. Two mistakes in the test itself were fixed on the way (the reason field index in the dialog, and the notifications response type); no application defect appeared. Covered on the device: Continue then typing, back arrow asks, Keep editing keeps the text, Save draft and leave stores the draft (checked through the API), sign out and in resumes it with the text, an untouched form leaves without asking; a reviewer restricts selling (empty reason refused, then accepted; the Artisan's `restricted` flag and the `selling_restricted` notice checked through the API; history shown), restores after the confirmation; a rejected applicant sees the reviewer's message, taps Apply again, gets the reuse note and the earlier business name, with consent not carried over |
| Cleanup | Emulator and server stopped, `dastkar_demo_x` dropped, demo folders and password file deleted, temporary Gradle setting removed |

**Not tested:** a physical phone; iOS; restoring the dump together with the picture folders; signing in to the real accounts; Kurdish and Arabic on the follow-up screens (English only on the device; the widget tests cover layout in all three).

### Phase 2 security fixes (5 December 2026)

Two findings of an automated review of the Phase 2 commit were fixed: reviewers could see an application that was never submitted once it was withdrawn (list, detail, summary, notes and its private pictures; now everything for reviewers requires `submitted_at`), and logo, cover and portfolio changes could save a stale copy of the application row during a simultaneous submit (now cleaned first, then run on the row-locked open application with the status re-checked and only the picture field saved; a refused upload stores nothing, a failed row save removes its file). No migration. **Django: 258 passed** (4 new in `ReviewerVisibilityAndLockTests`, which fail on the previous code and pass now; one older test's expectation changed because an unsent draft is private). Flutter and the emulator were not rerun: no app code changed.

## Phase 3: Artisan shops and Artisan Studio (5 December 2026)

Approved by the owner and pushed (`6661663`). Reference: [artisans.md](artisans.md#the-shop-phase-3).

| Check | Result |
|---|---|
| Backup before migrating | `dastkar-20261205-013639.dump`, restored by `scripts/backup-db.ps1` (3 accounts, 3 audit entries, 36 migrations) |
| Rehearsal on a restored copy (since dropped) | `artisans` 0002 applied; hashes of accounts (3), audit rows (3), grants (3), categories (7), subcategories (37) identical before and after; reverse to 0001 and forward again worked. A first attempt copied no dump (a path conversion slip) and migrated an empty database: it was noticed because the counts were 0, and the rehearsal was redone correctly |
| Real database | `artisans` 0002 applied after the rehearsal; the same hashes are identical afterwards; `makemigrations --check`: no changes; 0 applications and 0 profiles, as before |
| Django | **281 passed** (23 new in `artisans/test_shop.py`: access for an approved Artisan, a role without a profile, staff, customers and guests; updates and validation; forbidden fields (slug, restriction, role, specialties); ownership; phone consent; private address protection and the explicit address confirmation; public and private picture separation; EXIF removal; bad images storing nothing; publishing an application picture only with confirmation, as an independent copy, leaving the private original and application alone; portfolio add, caption, hide, reorder, remove and limit; working hours validation and normalisation; availability states with `Asia/Baghdad` day boundaries; vacation through the API; restriction not overridable; eligibility for ordering; public visibility for restricted, suspended, role-less and specialty-less shops; search, city and specialty filters; reviewers' list and detail) |
| Flutter | `analyze` no issues; **152 passed, 2 skipped** (23 new in `test/shop_test.dart`: dashboard with real data and no invented statistics, hidden shop, failing shop request, phone consent, address warning and confirmation, editable fields only, hours, refused schedule, vacation with restriction notice, delivery and policies, portfolio actions with confirmation, full portfolio, guest directory with filters and no sign-in header, storefront contents and empty products state, closed message, missing shop, storefront in English, Kurdish and Arabic at 360 and 1280 pixels, reviewer view). Two older expectations changed: the directory card pushed the application card down, and the not-found text became generic |
| `security_e2e.py`, temporary database `dastkar_live_x` on port 8001 (dropped) | **124 of 124** (25 new shop checks: guests, Customers and Admins refused, forbidden fields, consent and confirmation requirements, restricted shop not listed or served and not reopenable, restored shop public without sign-in with no email, personal phone or private address in the answer, unknown shop). `integrity.sql` all PASS |
| Live suites, same database | `live_api_test.dart` and `live_ui_test.dart` **passed** (server restarted first to clear the login throttle) |
| Android emulator `Medium_Phone_API_37.0`, temporary database `dastkar_demo_x` with public and private media in throwaway folders (dropped) | `integration_test/shop_emulator_test.dart` **passed** (about 1 minute): an Artisan created and approved through the API; Artisan Studio shows the shop; profile edited, logo and cover uploaded; an application picture published only after the confirmation (nothing public before it) and a new portfolio picture added with a caption; working hours saved; vacation mode on and off with the public state following; guest storefront shows the Artisan status, bio and the products empty state with no private address or email on screen or in the API answer; refusals (guest 401, the role without a profile 403, forbidden fields 400); a restriction cannot be overridden by setting the shop open, and restoring makes it public again |
| Interruption | The session was interrupted after these runs while Docker Desktop had stopped. On resuming: Docker and the database container were started again (no volume touched), the real database was verified (migration applied, counts and hashes unchanged), `dastkar_demo_x` was dropped, demo folders and the temporary Gradle setting were removed |

**Not tested:** the real Android photo picker for the shop pictures (the integration test used a stand-in); Kurdish and Arabic on the device (covered by the widget layout tests); a physical phone; iOS; serving `media/` outside `DEBUG`; two live connections racing the profile row lock; signing in to the real accounts.

## Phase 4: Product publishing and dynamic attributes (5 December 2026)

Approved by the owner (5 December 2026). Final results after the review corrections (section below): Django 327, Flutter 177 with 2 skipped, `security_e2e.py` 160 of 160, `integrity.sql` 9 PASS. Reference: [artisans.md](artisans.md#products-phase-4), [catalog.md](catalog.md#product-attributes-phase-4).

| Check | Result |
|---|---|
| Backup before migrating | `dastkar-20261205-120840.dump`, restored by `scripts/backup-db.ps1` (3 accounts, 3 audit entries, 37 migrations). No media folders existed to back up |
| Rehearsal on a restored copy (`dastkar_rehearsal`, since dropped) | The rehearsal script now stops if the restored database does not hold the 3 accounts. Restored counts and hashes: accounts 3, audit rows 3, grants 3, categories 7, subcategories 37, all Artisan tables 0. `accounts` 0009, `catalog` 0002, `artisans` 0003 applied; hashes **identical**; reversed to `artisans` 0002, `catalog` 0001 and `accounts` 0008 and forward again: **identical** |
| Real database | The three migrations applied afterwards; the same hashes identical; `makemigrations --check`: no changes; 0 products, 0 attribute definitions, one Super Admin. The product attribute seed was **not** run on the real database (only on temporary ones) |
| Django | **322 passed** (281 before; 41 new in `artisans/test_products.py`: who may create (guest, Customer, Driver, role without a profile, Admin, Super Admin), an approval covering exactly its subcategory and not siblings, forged owner, status and price fields, cross-owner access to list, detail, edit, actions, pictures and files, no hard delete, restricted and ineligible Artisans (only non-selling actions), lifecycle and transitions, publication validation, prices and discounts, database constraints, stock, preparation time and customization, edits that would invalidate a live listing, duplicate without pictures; attribute schema order and inheritance, required values at publication, type, range, unit and option validation, unrelated category attributes, archived options and values kept, subcategory change keeping hidden values, a new required attribute not unpublishing, protection of definitions in use, key clashes, permissions, an idempotent seed that never overwrites; pictures cleaned, private and limited, cover, order, replace, remove, last picture of a live product, owner, public and known-URL access, `/media/` unreachable; public shape with no private data, visibility across hidden, archived, restriction, suspension, role removal, lost approval, deactivated subcategory and category, closed shops and out of stock, a constant query count for the shop list, preview privacy; Super Admin removal with audit entry and notice, no bypass by the Artisan, restore to hidden, list, filters and detail; PostgreSQL threads: parallel uploads against the picture limit, publish racing an administrative removal) |
| Flutter | `analyze` no issues; **176 passed, 2 skipped** (152 before; 24 new in `test/product_test.dart`: My Products with state, price and visibility, filters and empty state, lifecycle actions behind confirmations, removed product shows its reason and no actions, refused publish names what is missing without a success message, only eligible specialties and the no-specialty guidance, draft creation and per-step saving, pictures, price, stock and made-to-order fields, attribute fields rendered from the server schema for every type, unsaved-input protection and a failed save keeping the typing, publish only on the server's confirmation, public product list and page without a sign-in header, Super Admin sections only for the Super Admin, attribute list and form with locked type, archive confirmation, removal needing a reason and confirmation, English, Kurdish and Arabic at two widths). Two existing tests changed: the storefront test now sees real products, and the layout test scrolls |
| `security_e2e.py`, temporary database `dastkar_live_x` on port 8001 (dropped) | **160 of 160** (36 new product checks: guests, Customers and Admins refused, unapproved subcategory, forged fields, bad prices, publish without a picture, drafts not public, no delete, attribute administration and moderation refused to everyone but the Super Admin, removal reason, a removed product that the Artisan cannot publish, hide, archive, duplicate or edit). `integrity.sql`: all PASS. `seed_attributes` created 34 definitions there |
| Live suites, same database | `live_api_test.dart` and `live_ui_test.dart` **passed** |
| Android emulator `Medium_Phone_API_37.0`, temporary database `dastkar_demo_x` with catalog and attribute seeds (dropped) | `integration_test/product_emulator_test.dart` **passed** (about 70 seconds, first attempt). An Artisan approved for Pottery only (Candles refused); Artisan Studio, My Products; only the approved specialty offered; draft created, name and description, a picture, price, discount and stock, the required seeded attribute rendered from the server schema; preview; publish only after the confirmation (still a draft before it); the public API serves the product and its picture (`private, no-store`); a guest finds the shop and the product page with its attribute and stock, nothing private; edit of the title; hide, after which the product page and the picture answer 404 and the shop list is empty; a direct request for the unapproved subcategory, as a Customer-only account, as a guest, with a forged status and by another Artisan is refused. **The picture came from an injected stand-in: the real Android photo picker was not exercised for products** |
| Cleanup | Emulator and server stopped, temporary databases dropped, demo folders and password files deleted, temporary Gradle setting removed. Test runs briefly wrote 16 test pictures into the project's own `backend/private_media` because two concurrency tests did not isolate their media folder: they were test files only (nothing real existed there), the folder was removed and the tests now use temporary folders |

**Not tested:** the real photo picker for products; Kurdish and Arabic on a device (widget layouts cover them); a physical phone; iOS; two live server processes racing a schema change against a publish (the lock exists; the threaded tests cover uploads and a removal); a very large number of products; serving product pictures behind a production web server; restoring a dump together with the product pictures on another machine.

### Phase 4 review corrections (5 December 2026)

| Check | Result |
|---|---|
| Media directory safety | **Uncertain, honestly:** what `backend/private_media` held before the earlier test runs cannot be proved afterwards (it is git-ignored). The evidence: the folder did not exist at the start of Phase 4 (checked before the backup, and after every earlier phase); the 16 removed files were all `artisans/products/<random>.jpg` (none elsewhere); 16 is four files per run of the two concurrency tests over four runs; the real database has **0** rows referencing any media field (product, portfolio, application, shop and catalog pictures), so no real record points at a missing file. No genuine user media was lost as far as can be established. Every test that can write pictures now uses folders it created (`ArtisanTestCase` and the shop and product cases, the catalog tests, the product concurrency tests); the only recursive deletions in the code are of `tempfile.mkdtemp()` folders. A rule was added to CLAUDE.md. Afterwards the full suite left no media folder in `backend/` |
| Availability and visibility | Inspected: `public_products()` never used `is_available`, stock or the shop state, so no code change. New test (every shop state, product unavailable and out of stock: page, list and picture still 200 with `private, no-store`; each real cause hides page and picture and the picture returns with the cause removed; the owner keeps access) and a Flutter test (unavailable product in a closed shop is listed with each state said) |
| Locking | Changed: `_locked` now locks the shop row first and names only its own row; the schema lock is taken before the eligibility check; removal and restore lock only the product. New PostgreSQL tests with separate connections and event synchronisation (no timing guesses beyond a 1.5 s "still blocked" probe): a schema change waits for a publish in flight and the product stays published but flagged; a publish waits for a schema change in flight and is refused with `attributes.materials: required`; the cover stays single under parallel changes. Mutation check: with the schema lock removed both race tests fail |
| Attribute seed | Reviewed (table in the report); changed shelf life to optional, renamed "Preparation information" to "How it is prepared", added measurement limits, added a clash check that stops without partial changes. Tests: idempotency, administrator edits kept, archived and inactive never restored, conflict safe. Also run by hand on a throwaway database (34 created; second and third runs 0; an edit, an archived and a deactivated definition kept; 7 categories and 37 subcategories kept). **Real development database**: backup `dastkar-20261205-131527.dump` verified (3 accounts, 3 audit entries, 40 migrations), seed run twice: first 34, second 0; 34 active, 0 inactive, 0 archived, 28 options; accounts, grants, audit rows, categories and subcategories hashes unchanged; 0 products, applications and profiles; no fake records |
| Real Android photo picker | **Verified by hand** on `Medium_Phone_API_37.0` (temporary database, build pointed at port 8001, two EXIF-carrying JPEGs pushed to the gallery): the system Photo Picker opened from "Add a picture"; **cancelling** returned to the same step with the draft intact (checked on the server); **selecting** a picture and pressing Done uploaded it (cover badge, server image 1); a second pick uploaded as image 2 and removing it left one; the preview step showed the picked image with price, details and shop; the stored file is a 900 x 1200 JPEG with **no EXIF** (the original had make and model), in the private folder, and the public media folder stayed empty. The editor has no "replace" button (the API has one); replacement was exercised as pick, then remove. Driven with `adb` taps and `uiautomator`; the default debug build (port 8000) was reinstalled afterwards |
| Regression | `manage.py check` and `makemigrations --check` clean; Django **327 passed**; Flutter `analyze` clean, **177 passed, 2 skipped**; `security_e2e.py` **160 of 160**; `integrity.sql` 9 PASS, 0 FAIL; live suites passed. No migration changed, so no rehearsal was repeated |

**Not tested (unchanged):** Kurdish and Arabic on a device; a physical phone; iOS; a replace-picture control (not built).

### Phase 4 patch: attribute option eligibility (5 December 2026)

A security review found that `held_options` keyed the options a product holds by the attribute **key**, so a selection held under one definition (another subcategory's, or an archived one) could authorise an archived option of a different definition that reuses the key (keys are unique per scope and per active chain, not globally). Fixed in `catalog/attributes.py`: held options are keyed by definition id, and `apply_values` accepts only options of the exact definition that are active and not archived, or already held on that product's value (kept as history; once removed they cannot return). Three tests added to `artisans/test_products.py` (single and multiple choices follow the same rules; eligibility does not transfer after archiving and recreating at another scope or after a subcategory change; `apply_values` itself refuses foreign options); against the original code two of them fail. Results: `artisans` and `catalog` modules **164 passed**, `manage.py check` and `makemigrations --check` clean. No migration, API or frontend change, so the Flutter, security script and emulator suites were not rerun.


## Phase 5: Customer marketplace and discovery (5 December 2026)

| Run | Result |
|---|---|
| Django `manage.py test` (full, final code) | **351 passed** in 463 s (26 in `marketplace/tests.py`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Migration rehearsal | Backup `dastkar-20261205-150001.dump` restored into a temporary database; `artisans` 0004 and `marketplace` 0001 applied, reversed and reapplied; hashes of accounts, audit rows, categories, subcategories and attribute definitions identical each time; then applied to the real database with identical hashes (re-checked after all tests) |
| Flutter `analyze`, `test` | No issues; **197 passed, 2 skipped** (20 new in `test/marketplace_test.dart`; existing tests adjusted only where the home screens changed) |
| `e2e/security_e2e.py` (disposable database, port 8001), final code | **175 of 175** (15 new Phase 5 checks) |
| `e2e/integrity.sql`, final code | 9 PASS, 0 FAIL; the three refusals at the end are the database refusing the forbidden changes |
| Live API and live UI suites | Passed (the first attempt returned 429 because the security script had used up the throttling counters; they passed after a server restart). They ran before the last search and favorites fixes |
| Android emulator `Medium_Phone_API_37.0`, `integration_test/marketplace_emulator_test.dart`, final code | **Passed** (57 s, debug build, disposable database): guest browses, searches, sorts by price, filters by category and subcategory, applies a price ceiling in the filter sheet (the discounted price counts), clears filters; product page; the guest prompt on the heart; Customer signs in, saves a product and a shop; Favorites lists both; the Artisan hides the product; discovery no longer finds it, the saved item becomes "No longer available" (the API returns only `available`, `id`, `saved_at`), saving it is 404, and Remove clears it |

Backend tests cover: visibility for draft, hidden, archived, removed, restricted-shop, lost-approval and deactivated-category states (list, search, sort, pagination and pictures); Kurdish, Arabic and English search, Arabic vowel marks in the query and in the stored text, shop names and taxonomy names, `%` and `_` as text; discount-aware filter and sort; deterministic pagination with equal prices; combined filters; malformed parameters; attribute filters by definition and option id, inheritance, rejected unrelated, non-filterable, duplicate and archived selections; favorites for each account type, isolation, idempotency, three simultaneous saves, retention and restoration when the target loses and regains visibility, removal of retained items, paging and the ids endpoint. Flutter tests cover the guest and Customer homes, the empty marketplace, retry, debounce and stale responses, category, sort, price and customization filters, server-driven attribute controls, pagination without duplicates, no-result and error states, card state labels, the guest prompt, saving and removing, rapid taps, failed saves, sign-out and account switching (hearts cleared, ids fetched again with the new token), a failing ids request (the Favorites screen still shows saved items), retained items, and Kurdish and Arabic layout at 360 px.

**Order of runs:** the security script, integrity checks and live suites ran against the code as it was before two late fixes (search ignoring marks in stored text; Favorites learning ids from its own list); the security script and integrity checks were then rerun on the final code and passed, the live suites were not.

**Not tested:** a physical phone, iOS, a real photo picker (pictures came from the API), Kurdish and Arabic on the emulator (only in widget tests), the emulator's attribute controls in the filter sheet (the widget test covers them), large catalogues and query speed (no load test; the indexes were not measured), two devices racing saves beyond the threaded test, Kurdish and Arabic letter variants in search (ک/ك, ی/ي are not folded).

**Cleanup and one incident:** the temporary databases (`dastkar_demo_p5`, created twice) were dropped; their media folders were scratch folders outside the project; the temporary Gradle memory file was removed. During setup a shell chain broke and `seed_catalog` and `seed_attributes` ran **against the real database** instead of the disposable one. Both are idempotent and reported 0 created; hashes of accounts, audit rows, categories, subcategories and attribute definitions were identical afterwards, and the attribute option count was still 28 (options are not in the hash).

### Phase 5 final review corrections (5 December 2026)

- **Database safety.** `scripts/demo-env.sh` (up, server, down) accepts only `dastkar_demo_<suffix>`, runs with `set -euo pipefail`, and calls `backend/e2e/require_disposable.py` before migrate, createsuperuser, seeding and the server. The guard asks PostgreSQL `current_database()` (not an environment variable) and refuses anything but `dastkar_demo_*` or media folders that are not existing throwaway folders. Checked by refusal: against the real database ("connected to database 'dastkar'"), with a bad suffix, with a missing database (stops, nothing runs), and with unusable media folders (the first attempt of this run stopped there, right after creating the empty database, which `down` then dropped). `down` refuses the real database name too. Documented in CLAUDE.md.
- **Option contents.** The pre-incident backup `dastkar-20261205-150001.dump` was restored into a temporary database; row-level hashes of `catalog_attributeoption` (28 rows, `a2bbed98...`), attribute definitions (34), categories (7) and subcategories (37) are identical to the real database. The temporary database was dropped. (The original incident used no seed data beyond the existing rows: both seeds created 0.)
- **Search.** ك matches ک and ي matches ی, in the query and in the stored text, on top of the vowel-mark rule; stored values are untouched. Regression tests: cross-variant matches for products (Arabic kaf and yeh against Kurdish ones and mixed in one word, stored title unchanged) and for the shop directory.
- **Favorites and account switching (review, two genuine defects fixed).** A slow save from the previous account, when it finished, could report a failure (a spurious "could not update" message) to the next account's screen, and a Favorites page requested before a switch could still teach the new account's store its ids. Both are now dropped when the account epoch has changed. New tests: a delayed save across a sign-out and sign-in leaves the new account's hearts untouched and sends no follow-up request. The server already ignores the old token's effect on another account (each request is bound to its own account).
- **Attribute filters.** New test: combined choice + boolean + measurement filters by definition and option id return only the public matching product; hidden, draft and removed products with the same values are excluded; another category's definition with the same key is refused. End to end through the Flutter interface against an isolated server (emulator): a single-choice attribute created by the Super Admin, "Finish = Glossy" selected in the filter sheet keeps only the glossy bowl, a hidden glossy product does not appear, and the API call with the exact definition and option ids returns the same single product.
- **Unavailable favorites** reveal only `available`, `id` (or `slug`) and `saved_at`, and Remove works (emulator and widget tests).

| Run (final code) | Result |
|---|---|
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| `manage.py test marketplace artisans.test_shop` | **51 passed**. The full Django suite was last run before these corrections (351 passed); the changes touch search and the favorites module only, so it was not rerun |
| Flutter `analyze`, `test` | No issues; **198 passed, 2 skipped** |
| Live API and live UI suites | **Passed** on the final code (disposable database `dastkar_demo_p5b`) |
| `e2e/security_e2e.py`, `integrity.sql` | **175 of 175**; integrity 9 PASS, 0 FAIL |
| Android emulator `marketplace_emulator_test.dart` | **Passed** (67 s) including the attribute filter |
| Cleanup | `dastkar_demo_p5b` and every other demo database dropped (none left); server and emulator stopped; temporary Gradle file removed; the real database was not touched |

Remaining limits: other letter variants (ى, ە/ه) are not folded; Kurdish and Arabic were not driven on the emulator; no physical phone or iOS; no load test.


## Phase 6: Super Admin control center (5 December 2026)

| Run | Result |
|---|---|
| Django `manage.py test` (full, final code) | **371 passed** in 498 s (18 new in `marketplace/test_admin.py`). This is the first full run since the Phase 5 corrections |
| `manage.py check`, `makemigrations --check` | No issues, no changes (no migration in this phase) |
| Flutter `analyze`, `test` | No issues; **210 passed, 2 skipped** (12 new in `test/admin_center_test.dart`; two existing expectations changed from "Dashboard" to "Overview") |
| `e2e/security_e2e.py` (disposable database `dastkar_demo_p6`, port 8001) | **187 of 187** (12 new control center checks) |
| `e2e/integrity.sql` | 9 PASS, 0 FAIL |
| Live API and live UI suites | Passed |
| Android emulator `integration_test/admin_emulator_test.dart` | **Passed** (debug build, disposable database, temporary Super Admin password): sign in, overview with the server's account total and the roles note, Artisan shops, open a shop, restrict with a reason (its product leaves discovery), restore (it returns), remove a product with a reason (gone from discovery), restore it (hidden, not public), the audit log shows both reasons |

Backend tests cover: overview permissions (guest 401; Customer, Artisan, Driver, a fully granted Admin and a reviewer 403), statuses that add up to the total, overlapping Artisan and Driver roles, exact product, shop, category and favorite counts, a restriction moving products to published-not-visible and into the attention list, applications counted, an empty marketplace (all zeros, no attention items); audit filters (action, object type, actor, target, search, dates), malformed values (400), reasons visible to the Super Admin, secrets and file paths never shown, read-only; shops list permissions (`manage_artisans`), state, counts, eligibility and filters, restriction and restore through the existing endpoints (reason mandatory, one audit entry each), generic edits answering 405; product filters, moderation history, restore-as-hidden, one audit entry per action, no hard delete, Super Admin only; Super Admin singleton (no second Super Admin, no change by others). Flutter tests cover: counts as sent, attention items, the empty overview (no percentages), error with Try again, refresh, cards opening the right section with the right filter, sections per permission (an Admin without `manage_artisans` sees no shops or applications and makes no overview request), the shops list and its filters, audit filters sending only complete dates, and Kurdish and Arabic right-to-left.

**Not tested:** Kurdish and Arabic on the emulator, a physical phone, iOS, large data volumes (the overview does a handful of aggregates and the shops list runs the eligibility check per page row, 25 rows; not measured), the shops list filter `state` on large tables (it evaluates the computed state in Python), the catalog and attribute screens beyond their existing tests.

**Cleanup:** the disposable database `dastkar_demo_p6` was dropped through `scripts/demo-env.sh down`; the guard checked the connected database before every step; the real database was not touched (attribute option hash unchanged, 0 products, 3 accounts).

## Phase 7: Marketplace integration and security review (5 December 2026)

Environment: Windows 11, Intel i7-11800H, 15.7 GB RAM, PostgreSQL 17 in Docker on the same machine, Django development server code path (in-process test client), Python 3.14, Flutter 3.50.1, Android emulator `Medium_Phone_API_37.0`. Measurements are from a single machine and are indications, not capacity figures.

### Final results (final code)

| Run | Result |
|---|---|
| Django `manage.py test` (full) | **394 passed** in 542 s (baseline 371; 23 new: `marketplace/test_security.py`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes (**no migration** in this phase) |
| Flutter `analyze`, `test` | No issues; **211 passed, 2 skipped** (baseline 210; 1 new) |
| `e2e/security_e2e.py` (disposable `dastkar_demo_p7b`) | **194 of 194** (baseline 187; 7 new) |
| `e2e/integrity.sql` | 9 PASS, 0 FAIL |
| Live API and live UI suites | Passed |
| Emulator `crossrole_i18n_test.dart` | **Passed** twice (before and after a test-order edit): Kurdish and Arabic guest browsing, right-to-left direction, search with the translated empty state, filter sheet with a price ceiling and clear-all, guest prompt, refused sign-in with the translated error, Customer sign-in, session ended by suspension with its translated notice, the Super Admin overview and shops list in the same language |
| Emulator `admin_emulator_test.dart` | **Passed** (rerun because the audit and shops code changed) |

Not rerun on this code: the Phase 5 emulator test `marketplace_emulator_test.dart` (nothing it exercises changed except the public shop directory query, covered by the unit tests below).

### Findings and corrections

| # | Severity | Finding | Status |
|---|---|---|---|
| 1 | Low to medium | The audit API passed `changes` through a key-name deny list. Category and subcategory entries carry `image: [old, new]` with the **storage name** of the picture, and any new key would have been shown by default. Only the Super Admin could read it. | **Fixed.** `accounts/audit_safe.py` builds the output from an explicit allowlist of the structures the application writes: pictures become `[is set, is set]`, `permissions` keep only `manage_*` codes, nested objects and unknown keys are dropped, text that looks like a path is hidden (moderation reasons are kept), lengths are capped. Historical rows are untouched; unknown keys in them are simply not shown |
| 2 | Low | When a session ended (suspended account) while a Customer was on the home screen, the "your session ended" notice never appeared: `CustomerHome` cleared the one-time notice when it was disposed, after the sign-out had set the new one. Found on the emulator. | **Fixed** (clears only while signed in). Widget test added |
| 3 | Low (performance) | The public shop directory and the saved-shops list ran one query per shop (27 queries for 25 shops). | **Fixed**: 3 queries; regression test |
| 4 | Low (performance) | The administrative shop list ran the eligibility check and specialty queries per row, and the `state` filter evaluated every matching shop in Python. | **Fixed**: 5 queries regardless of page size (`publishing_eligibility` accepts the already loaded specialties, same rules); `state` is now an exact SQL filter (`shop.state_q`) verified against `shop_state` on every vacation boundary, with restriction precedence, and by multi-page tests |
| 5 | None | Attack cases found **no vulnerability**: expired, garbage and wrongly signed tokens; a rival Artisan reaching another's product, pictures or actions; forged ownership and role fields on shop and account writes; unapproved specialties at creation and by editing; known picture URLs after hide, archive, restriction, category deactivation and removal; an Admin escalating or touching the Super Admin; hostile page sizes. Existing coverage already protects private application pictures, favorites isolation, archived attribute options and the lock order | Verified |

### Integrated workflow (one test through the API only)

Registration, application with two specialties, partial approval, specialty request and expansion, shop set-up, dynamic product with a required choice attribute, picture and publish, guest discovery, exact-option filtering, discounted-price filter, Customer favorites, closed shop and unavailable product (still visible, flagged), restriction (everything hidden, favorites become placeholders, creation refused), restoration (favorites return), category deactivation and restoration, a new required attribute and an archived attribute after publication (no unpublishing, archived value hidden), removal, restore-as-hidden, republish blocked until the new required value exists, audit entries once each with reasons, notifications, and the overview statistics at each step.

### Concurrency (separate PostgreSQL connections)

New: publish against a selling restriction (3 rounds; never public while restricted), removal against an edit (3 rounds; always ends removed, one audit entry), cover selection against deleting that picture (exactly one cover remains), suspension against a role change (both applied, both audited). Already covered earlier and not repeated: schema change against publish, picture limit, simultaneous favorites, concurrent approvals.

### Performance (temporary data, `scripts/demo-env.sh probe`)

Dataset 2: 150 shops, 15,000 products (12,734 published), 7,230 with a choice and a measurement attribute, 200 saved products. Seven runs each, in-process, medians; dataset 1 (60 shops, 3,000 products) in brackets.

| Request | Queries | Median ms (small set) |
|---|---|---|
| Public list, newest | 3 | 131 (36) |
| Public list, page 20 | 3 | 135 (35) |
| Search, one word (Latin) | 3 | 329 (77) |
| Search, Kurdish word | 3 | 340 (78) |
| Search, two words | 3 | 337 (80) |
| Effective-price sort | 3 | 141 (33) |
| Price range and sort | 3 | 56 (23) |
| Category, city, available | 4 | 36 (21) |
| Attribute filter (option and range) | 6 | 71 (32) |
| Filter schema | 3 | 4 |
| Public shop directory | 3 (was 27) | 16 (was 53) |
| One shop's products | 4 | 19 |
| Admin shop list / with `state` | 5 / 5 | 61 / 114 (31 / 45) |
| Admin product list | 3 | 38 |
| Overview aggregation | 13 | 66 (27) |
| Audit list | 2 | 4 |

Search time grows with the table (substring scan, no index). No change was made beyond the fixes above.

### Unresolved risks and untested areas

| Severity | Item |
|---|---|
| Medium | Search is a substring scan: about 0.33 s at 15,000 products, linear growth. Before tens of thousands of products add `pg_trgm` GIN indexes (title, description, shop name) or PostgreSQL full-text search |
| Low | Login and registration rate-limit counters are per process; `DEBUG` is on, no HTTPS, the app connects as the PostgreSQL bootstrap user (all known, Phase 13) |
| Low | The overview does 13 aggregates per call; fine now, cache or materialise only if it becomes slow |
| Low | Favorites ids are capped at 2000 per kind; the audit allowlist hides keys of future entries until they are listed in `audit_safe.py` (intended) |
| Untested | Network loss and a restarting server on the emulator (covered only by widget tests), a physical phone, iOS, many concurrent users, multi-process deployment, backup restore of media, Kurdish and Arabic on forms outside the marketplace and admin paths exercised above |

This review does not show that the system is ready for production or for the graduation evaluation; ordering, payments, delivery, reviews and deployment hardening do not exist yet.

**Cleanup:** all disposable databases (`dastkar_demo_p7`, `p7b`) were dropped through the guarded script; temporary media stayed in scratch folders; the real database was not touched (attribute option hash unchanged, 0 products, 3 accounts, 42 migrations).


## Phase 8.2: Cart, addresses and inventory foundation (7 December 2026)

| Run | Result |
|---|---|
| Django `orders marketplace artisans.test_products artisans.test_shop` | **155 passed** (19 of them in `orders/tests.py`). The full suite was **not** rerun |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Migrations `artisans` 0005, `orders` 0001 | Backup verified; restored copy migrated, reversed and reapplied with identical hashes of accounts, audit, catalog and attribute rows; applied to the real database (0 products, 0 shops) with identical hashes |
| Flutter `analyze`, `test` | No issues; **220 passed, 2 skipped** (9 new in `test/cart_test.dart`) |
| `e2e/security_e2e.py` (disposable `dastkar_demo_p82`) | **204 of 204** (10 new) |
| `e2e/integrity.sql`; live API and UI suites | 9 PASS; passed |

Covered: database constraints on reservations; available stock in public, owner and discovery responses; edits and mode changes against reservations; delivery fee validation; address permissions, ownership, five-address limit and single default (also with parallel requests); cart permissions, own product, single shop and replacement, limits, live prices and totals, hidden, closed, restricted, unavailable and short-stock lines, parallel adds; Flutter totals, quantity controls, problems, clear and replace confirmations, guest prompt, account switching with a slow request, address limit and form errors, Kurdish and Arabic layout.

Owner-approved on 7 December 2026.

**Deferred:** the full Django suite and the Android emulator verification.

**Not tested:** a physical phone or iOS; reservations made by real orders (ordering does not exist, tests set the column directly).

## Phase 8.3: Checkout and order creation (7 December 2026)

| Run | Result |
|---|---|
| Django, full suite | **436 passed** (23 in `orders/test_checkout.py`, 19 in `orders/tests.py`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Migration `orders` 0002 | Backup `dastkar-20261207-203807.dump` verified; restored copy migrated, reversed and reapplied with identical row hashes; applied to the real database with identical hashes |
| Flutter `analyze`, `test` | No issues; **226 passed, 2 skipped** (6 new in `test/checkout_test.dart`) |
| `e2e/security_e2e.py` (disposable `dastkar_demo_p83`) | **211 of 211** (7 new) |
| `e2e/integrity.sql`; live API and UI suites | 9 PASS; passed |
| One-off live checkout through the Flutter client; CORS preflight with `Idempotency-Key` | Passed; header allowed |

Covered: delivery and pickup orders; copies unchanged by later edits and refused by the database; permissions and other accounts' addresses and orders; forged prices, quantities, fees, totals and fields; a price change with an unchanged total; hidden, unavailable, short, ineligible and own products; closed and restricted shops; idempotent repeats and conflicts; both limits; rollback on a failure; release and consumption once; parallel checkouts for the last unit, duplicate requests, two keys, parallel cancellation, and checkout against a stock edit and a restriction.

The table above is the **full regression run before the final review**. Owner-approved on 7 December 2026.

**Final targeted results after the review corrections.** Checkout now locks both accounts, the categories and subcategories; category reorder locks in id order; the app keeps an unanswered submission across restarts. `orders catalog`: **97 passed** (38 in `orders/test_checkout.py`); `artisans.test_products artisans.test_shop`: 72 passed; system and migration checks clean; Flutter `analyze` clean, **227 passed, 2 skipped**. 14 deterministic interleavings on separate connections (category, subcategory, archiving, Customer and Artisan suspension and role removal in both orders; reorder; the tenth order); with the new locks disabled, 13 of them fail. The full suite, security E2E and live suites were not rerun after these corrections.

**Follow-up (Stage 8.4 or final integration):** late checkout recovery; real-device verification that recovery survives a restart.

**Not tested:** the Android emulator, a physical phone or iOS (including secure storage surviving a real restart); the unpaid simulated limit except with simulated payment switched on inside the test.

## Phase 8.4: Payment methods and reservation safety (7 and 8 December 2026)

Approved by the owner on 9 December 2026.

**Latest regression (8 December, after the final corrections)**

| Run | Result |
|---|---|
| Django, full suite | **481 passed** |
| Django `orders` | 88 passed (one race test added after the full run) |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`, `test` | No issues; **231 passed, 2 skipped** |

**Earlier results (7 December, before the final corrections; not rerun)**

| Run | Result |
|---|---|
| `e2e/security_e2e.py` (disposable `dastkar_demo_p84`) | **219 of 219** (8 new) |
| `e2e/integrity.sql` | 10 PASS (new: reserved stock equals the held orders) |
| Live API and UI suites | Passed. The first attempt got `429` because an earlier run had used up the login limit; they passed on a fresh server |
| One-off simulated payment and recovery through the Flutter client | Passed |

Covered: payment ownership, outcomes, repeats and invalid states; no card fields; both deadlines at the boundary; the command twice; expired holds released for other Customers and the owner; the 50-unit cap, also with two checkouts at once; lookup creating nothing; abandoned keys; interleavings of payment, expiry, cancellation, lookup, abandon and placement.

**Final corrections (8 December).** The first full run was lost when Docker stopped. Paid simulated orders now expire 24 hours after payment. A test rolls back and forward twice with an expired paid order and an abandoned key present and compares every event.

**Migrations.** `orders` 0003: backup `dastkar-20261207-222037.dump` verified; restored copy migrated, reversed and reapplied with identical row hashes; applied to the real database with identical hashes. `orders` 0004: backup `dastkar-20261208-221206.dump`; restored copy migrated, rolled back to 0002 and forward, and again to 0003, with identical row hashes (the abandoned-key table does not exist at 0002); applied to the real database with identical hashes.

**Not tested:** the Android emulator, a physical phone or iOS (including recovery after a real restart).

## Phase 8.5: Customer order management (9 December 2026)

Approved by the owner on 9 December 2026.

| Run | Result |
|---|---|
| Django, full suite | **491 passed** (9 new in `orders/test_history.py`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes (no migration in this stage) |
| Flutter `analyze`, `test` | No issues; **241 passed, 2 skipped** (new `orders_test.dart`) |
| `e2e/security_e2e.py` (disposable `dastkar_demo_p85`, dropped) | **224 of 224** (5 new) |
| `e2e/integrity.sql` | 10 PASS |
| One-off Flutter client run against that server: place, list, pay, cancel, refund, timeline | Passed (the first attempt failed on a faulty assertion in the temporary script) |

Covered: ownership (another account gets `404`), newest-first pages and filters, history unchanged by later edits, timeline and eligibility, cancellation releasing stock once, expiry before listing and lookup, constant query count, continued payment, account switch with an answer in flight, loading, empty and error states, Kurdish and Arabic layout.

**Not run:** `live_api_test`, `live_ui_test`, the Android emulator, a physical phone, iOS. Confirmed orders cannot be produced by any action; pickup details were checked with a forced status change.

After these runs only a timeline label (Flutter analyze and tests rerun, same result), documentation and the wording of one security check changed.

**Limitations:** returning from an order reloads only the first page of the list; several accounts can still hold stock until their deadlines; nothing schedules `expire_orders` yet; the new Kurdish and Arabic texts are drafts.

## Phase 8.6: Artisan order management (9 December 2026)

Approved by the owner on 9 December 2026. The table below is the full regression before the shop-closure correction; the final targeted verification is at the end of this section.

| Run | Result |
|---|---|
| Django, full suite, run alone | **510 passed** (19 new in `orders/test_fulfillment.py`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes (no migration in this stage) |
| Flutter `analyze`, `test` | No issues; **248 passed, 2 skipped** (new `artisan_orders_test.dart`; one studio assertion updated for the new entry) |
| Live workflow through the Flutter client, disposable `dastkar_demo_p86` | Passed: cash order delivered (stock 3 to 2, paid), order rejected (stock released), paid order cancelled by the shop (refunded), Customer list matching |
| `e2e/security_e2e.py`, same database | **229 of 229** (5 new) |
| `e2e/integrity.sql` | 10 PASS |

Covered: ownership and roles, every wrong step, delivery against pickup, unpaid, expired and restricted confirmation, reasons, repeats, stock and money, privacy before and after confirmation, constant query count; interleavings of confirmation with Customer cancellation, expiry, payment and restriction; four simultaneous completions.

**Not run:** `live_api_test`, `live_ui_test`, the Android emulator, a physical phone, iOS. Pickup fulfillment and made-to-order lines were not part of the live workflow (deferred to Stage 8.8).

After these runs one Flutter test was added (a shop rejection on the Customer's screen) and the 8.5 pickup test was changed to use a real confirmation; `orders_test.dart` (10) and `orders.test_history` (9) were rerun and passed.

**Correction (9 December): closed and vacation shops may confirm existing orders.** Only a restriction now blocks confirming (`selling_restricted`); checkout still refuses new orders for closed, vacation and restricted shops. `orders.test_fulfillment` (20, including closed and vacation shops, restriction, unpaid and expired orders and the restriction race), the affected Flutter files and Flutter analyze were rerun; results: Django `orders` 117 passed, `check` and `makemigrations --check` clean, Flutter analyze clean, `artisan_orders_test`, `orders_test`, `app_test` and `shop_test` 73 passed. The live workflow and security run above were not repeated; the earlier full-suite count (510) predates this change.

## Phase 8.7: Order administration and notices (9 December 2026)

Approved by the owner on 9 December 2026. The migration rehearsal exception (below) is carried into the Stage 8.8 verification.

| Run | Result |
|---|---|
| Django, full suite, run alone | **533 passed** (22 new in `orders/test_administration.py`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`, `test` | No issues; **258 passed, 2 skipped** (new `admin_orders_test.dart`; the overview fixture, the Artisan Studio entry list and the menu-tapping test updated) |
| Migration `accounts` 0010 (state only: `sqlmigrate` emits no SQL) | Backup `dastkar-20261209-193443.dump` verified; applied to the real database: 3 accounts and 3 audit entries unchanged. No restored-copy rehearsal, because nothing executes (owner-approved exception; to be re-checked in Stage 8.8) |
| Live workflow over HTTP, disposable `dastkar_demo_p87` (dropped) | 24 of 24 checks: paid order, shop confirms, notices counted, Artisan suspended and locked out, order shown as stuck, Super Admin cancels with a reason, refund, repeat changes nothing, audit entry, privacy, statistics, notices marked read per audience |
| `e2e/security_e2e.py`, same database | **236 of 236** (7 new) |
| `e2e/integrity.sql` | 10 PASS |

Covered: Super Admin only (an Admin with every permission refused); no phone, street address or email in administrative responses; search, filters and dates; suspended Artisan and removed role leaving an order stuck, then cancelled with release and refund; reasons, repeats, audit entries, and a rollback leaving no event or notice; interleavings of the cancellation with the Artisan's completion, payment, expiry and the Customer's cancellation, and four cancellations at once; who is notified of each event, no notice for repeats, order numbers only; review-decision and order notices kept apart; statistics and constant query counts.

**Not run:** `live_api_test`, `live_ui_test`, the Android emulator, a physical phone, iOS, pickup and made-to-order live workflows (Stage 8.8).

## Phase 8.8: Phase 8 integration and security review (9 December 2026)

Approved by the owner on 9 December 2026, which completes Phase 8. The limitations and the deployment requirement (scheduling `expire_orders` every five minutes) below stay open.

A verification and hardening stage: the whole order lifecycle was read for authorization, forgery, races, stock, payment, notices and snapshots, then exercised.

**Findings**

| Severity | Finding | Result |
|---|---|---|
| Critical, High | None found | The code review and 320 randomly chosen lifecycle steps found no broken invariant |
| Medium | One administrator request (list, details, cancellation, overview) could expire any number of overdue orders, each in its own transaction | Fixed: at most 200 per request, oldest first; the scheduled command has no limit. Test: `ExpiryLimitTests` |
| Low | Back from an order, My Orders reloaded only its first page: loaded pages and the scroll position were lost (the deferred item from 8.5) | Fixed: only the opened order is read again and it leaves the tab if it moved. Test: `orders_test.dart` |
| Low, accepted | A guest opening a product page can cause expiry writes, and product lists show a lapsed hold until something touches the product or the Customer | One indexed query per page view; each order expires once, so a guest cannot multiply the work. Staleness ends with the five-minute schedule, which is a deployment requirement |
| Info | Sign-in and registration limits are per address, so shared test addresses (the emulator) reach them quickly | Scripts restart the disposable server between suites |

**Final regression**

| Run | Result |
|---|---|
| Django, full suite, run alone | **535 passed** (new: `orders/test_invariants.py`, `ExpiryLimitTests`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`, `test` | No issues; **259 passed, 2 skipped** |
| `e2e/security_e2e.py` (disposable `dastkar_demo_p89`, which held the Phase 8 orders) | **236 of 236** |
| `e2e/integrity.sql` (same database) | 10 PASS |
| `live_api_test`, `live_ui_test` | Passed |
| `e2e/orders_e2e.py` (new, 10 workflows) | **180 of 180** on a fresh database. A first run on another database failed 2 checks that were mistakes in the script (read notices counted as unread) and were fixed; a repeat run on a used database fails 2 checks that assume an empty database |

`orders_e2e.py` covers: ready-made cash delivery; simulated payment with pickup; a made-to-order product; a declined payment then a successful retry; Customer cancellation, Artisan rejection and Artisan cancellation; expiry of an unpaid, a paid-unconfirmed and a cash order (the clock is moved only inside the script); administrative cancellation after suspension and after role removal; a lost checkout response with lookup, retry, abandonment and a refused abandoned key; forged prices and statuses; cross-account access; and the notices, stock, payment, timeline, audit entries and privacy after each step. Order snapshots and events were also confirmed to refuse rewriting.

**Android emulator** (`Medium_Phone_API_37.0`, debug build, disposable server)

| Workflow | Result |
|---|---|
| `orders_emulator_test.dart`: cart, simulated checkout, declined then successful payment, a cash order cancelled from My Orders, the Artisan taking an order from new to delivered, the Customer's notice, the Super Admin finding an order by number without contact details; with account switching | Passed in English, then in Kurdish and Arabic (right to left; no overflow or render error) |
| `orders_restart_emulator_test.dart`: the server makes the order, the app never sees the answer; the app process is stopped; a new process restores the sign-in and the unanswered order, "Check status" finds the order, and exactly one exists | Passed (two launches, the first kept with `--no-uninstall`) |

**Migrations and the database**

| Check | Result |
|---|---|
| `sqlmigrate accounts 0010` | Only `BEGIN; COMMIT;` (no SQL) |
| Disposable database with 26 orders, 97 events, 2 abandoned keys, 19 audit entries and 118 notices | `accounts` to 0009 and back, `orders` to 0002 (61 events and 2 abandoned keys set aside) and forward: row hashes of orders, items, events, abandoned keys, audit entries and notices identical |
| Fresh verified backup of the real database restored into a throwaway database | `accounts` 0010 and `orders` 0003/0004 reversed and reapplied: audit entries and accounts identical, 48 migrations, no model changes pending |
| Real database after the whole stage | 3 accounts, 3 audit entries, 48 migrations, 0 orders, 37 subcategories, no `orders_kept_*` tables |
| Clean-up | All `dastkar_demo_*` databases dropped, port 8001 free, no files in the real media folders |

**Not verified:** a physical phone, iOS, tablets, and the emulator at a small screen size.

**Does Phase 8 meet its documented acceptance criteria?** Yes for what was in scope: a single-shop cart, delivery and pickup, cash on delivery and clearly labelled simulated payment, server-side totals and snapshots, reservations released and consumed once, expiry, Customer and Artisan order management with histories, administration, notices and the audit trail all work end to end in three languages. The open items are deployment (scheduling `expire_orders` every five minutes) and the decisions listed under limitations.

## Phase 9.2: Custom orders foundation (10 December 2026)

Backend only; owner-approved 10 December 2026 (with Stage 9.1). The 592-test result below is the last full regression; the final verification afterwards ran only the 61 `customorders` tests. Concurrent-upload and orphan-cleanup verification is carried into Stage 9.7. Nothing is exposed over HTTP, so no live, emulator or Flutter test applies.

| Run | Result |
|---|---|
| Django, full suite, run alone | **592 passed** (535 before; 57 new in `customorders`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| New tests | `tests.py` (database rules by raw writes, each refused for its own reason; amount limits against the order columns; conversion key), `test_services.py` (transitions, repeats, permissions, validation, limits, deadlines, stale drafts), `test_images.py` (re-encoding, EXIF and appended payloads, SVG/PDF/GIF/truncated/oversize refusals, access matrix, cleanup after commit, rollback, sweep scope and list-only command), `test_concurrency.py` (parallel drafts, submissions, pictures, double-tap quotation, decline against withdraw, expiry by many callers, writers waiting for a held submission or quotation) |
| Backup before the migration | `dastkar-20261210-012125.dump`, restored by `scripts/backup-db.ps1` (3 accounts, 3 audit entries, 48 migrations) |
| Rehearsal on a restored copy (`dastkar_demo_rehearse9`, behind `require_disposable.py`, since dropped) | `customorders` 0001 applied: 6 triggers, 6 functions, 4 tables. Row hashes of every other table identical, except `django_content_type` (+4) and `auth_permission` (+16), which Django adds for the new models and does not remove on reverse. Reverse to zero left 0 triggers, 0 functions, 0 tables; reapply restored them |
| Real database | Migrated afterwards, see the final verification below. Tests used temporary media folders; the real ones were not touched |

**Not tested:** any HTTP path, notices, Flutter, conversion into an order, the Super Admin view. The lock-order tests show writers wait for a held request; the absence of a cycle rests on the order being a subsequence of checkout's, whose order Phase 8 verified. The scheduled command was run only through tests.

### Phase 9.2 final verification (10 December 2026)

| Item | Result |
|---|---|
| File-removal safety | `--delete-orphans` now needs the folder paired with the database (`--pair-media`, a marker with the database oid and name); unpaired, foreign-marker and disposable-database-on-the-real-folder cases delete nothing, and a young file or a row committed after the listing is kept. 4 new tests in `DeletionSafetyTests`, 2 existing ones adapted. `customorders` alone: **61 passed** (the 592-test full run was not repeated; this change touches only `customorders`) |
| Backup | `dastkar-20261210-014509.dump`, restored by `scripts/backup-db.ps1` (3 accounts, 3 audit entries, 48 migrations) |
| Real database migrated | `customorders` 0001 applied; 49 migrations. Row counts and hashes of every other table identical before and after, except `django_content_type` (32 to 36) and `auth_permission` (132 to 148). 4 tables, 6 triggers, 21 constraints, 8 indexes present; 0 requests. `manage.py check` and `makemigrations --check` clean |

**Remaining limits:** no endpoint, notice, Flutter screen or conversion yet; the real database is not paired for file removal; `expire_orders` and `expire_custom_requests` are both unscheduled and must run every five minutes before deployment.

## Phase 9.3: Customer custom request interface (10 December 2026)

Owner-approved on 10 December 2026. No migration. The table below is the first integration run; the final verification after the review corrections is the next section.

| Run | Result |
|---|---|
| Django `customorders`, `artisans`, `marketplace` (the apps touched: new views, notices, the notification scope) | **262 passed**. The full 592-test regression was not repeated |
| New Django tests (`customorders/test_api.py`, 13) | Draft create, edit, delete; submit and withdraw with repeats; refused fields, unknown and non-public shops, own shop, non-customizable product; draft and per-shop limits; every endpoint `404` for another Customer, another Artisan and the shop before submission, `403` for staff, `401` for guests; picture upload, `no-store` viewing, refusals, five-picture cap and removal; Open and Closed tabs, pages, the same number of queries for 1 and 3 rows; a list applying a due deadline; notice recipients, kinds, messages, no duplicates on repeats, no notice for the Customer's own steps, the counter and the scope |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`, `test` | No issues; **269 passed, 2 skipped** (10 new in `custom_requests_test.dart`; `api_test.dart` now starts the test binding because the session empties the picture cache) |
| Live Customer workflow (`e2e/custom_e2e.py`, new, disposable `dastkar_demo_p93`, since dropped) | **38 of 38**: drafts, refusals, the draft limit, pictures and their privacy, submission and the freeze, the shop seeing pictures only after submission, a quotation made through the service (no shop API yet) with its notice, withdrawal, expiry, and the real media folders untouched |

New Flutter tests: tabs, pages and the `custom` scope being marked read; saving a draft once under a double tap, then adding and removing a picture; a lost answer when creating; submitting with the freeze warning, once, then withdrawing; a refusal explained and the request read again; quotations newest first with no accept button; an answer for a signed-out account not shown; the picture cache emptied on sign-out; the shop entry point for guests and Customers; Kurdish and Arabic without overflow (it found and fixed an overflowing quotation header).

**Not tested:** the Android emulator, a physical phone and iOS; the device gallery picker (tests replace it); the upload throttle; concurrent uploads and orphan cleanup (carried into 9.7).

### Phase 9.3 review corrections (10 December 2026)

| Correction | Result |
|---|---|
| Private pictures across accounts | `PrivateImage` now loads through `ApiClient.privateBytes` with a cache identity that includes the session (`PrivateNetworkImage`). An answer arriving after sign-out is refused before decoding or caching, and the token is sent only to the API origin. 4 new Flutter tests: the in-flight refusal, the same session getting the bytes and no request to another host, keys differing across sessions, and a picture loading at sign-out being neither shown nor cached |
| Lost draft-creation answer | The form shows "Open My custom requests", which replaces the form with the list where the draft appears; nothing is retried. 1 new Flutter test |
| Upload throttle | `ThrottleTests`: with the rate set to 2 an hour, the third upload is `429 throttled` with `Retry-After`, no row or file is added, another account still uploads, reading is not limited; the configured rate is 60 an hour |
| Runs | Flutter `analyze` clean; full Flutter suite **274 passed, 2 skipped** (rerun because `PrivateImage` is shared by every private picture); `customorders.test_api` **14 passed**; `manage.py check` and `makemigrations --check` clean. The Django full suite and the live workflow were not repeated (no backend code changed besides the test) |

**Deferred to Stage 9.7:** emulator, gallery picker and full integration verification; concurrent uploads and orphan cleanup.

## Phase 9.4: Artisan quotations and negotiation (10 December 2026)

Owner-approved on 10 December 2026. No migration. The results below were not rerun for the approval.

| Run | Result |
|---|---|
| Django `customorders` and `artisans` (the apps touched: shop views, notices, notification scopes) | **214 passed**. The full regression was not repeated |
| New Django tests | `test_shop_api.py` (12): tabs, details, the same number of queries for 1 and 3 rows, nothing about the Customer in the shop's answer; another shop `404`, Customers and staff `403`, guests `401`, drafts `404`; pictures only once submitted and only for this shop; field refusals (price, days, terms, validity, quantity), the missing and stale `expected_revision`, five versions and earlier versions unchanged; validity clamped to the request; withdraw, decline with a required reason, no revival of declined or expired requests; closed and away shops quote, a restricted one only withdraws and declines; a lost role ends access; the Customer's decline with a note, repeats, refusals and an expired quotation; the shop counter and scope apart from the others. `test_api.py`: the notice table for both audiences, the Customer's withdrawal telling only the shop, and a rolled-back quotation leaving no notice. `test_concurrency.py`: a new version against withdrawing the one on offer (consistent, 2 versions either way), and four simultaneous declines telling the Customer once |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`, `test` | No issues; **285 passed, 2 skipped** (10 new in `shop_custom_test.dart`, 1 new Customer decline test) |
| Live workflow (`e2e/custom_e2e.py`, extended, disposable `dastkar_demo_p94`, since dropped) | **56 of 56**: the Stage 9.3 Customer checks, then the shop's tab and details, a quotation and a refused repeat, the Customer's decline with a note, a new version, the shop's withdrawal, the Customer's withdrawal and no revival, the shop's decline with its reason, expiry, every notice on both sides, and the real media folders untouched |

New Flutter tests: the three tabs and the `shop_custom` scope; requirements and only the server's actions; the live total, one send under a double tap with the version seen; the form's own refusals; a lost answer not resent and the request read again; a conflicting version explained; withdraw and decline with confirmation and reason; the explanation when no quotation may be sent; an answer for a signed-out account not shown; Kurdish and Arabic without overflow (details and form); the Customer's decline with a note, sent once.

**Not tested:** the Android emulator, a physical phone, iOS and the gallery picker (Stage 9.7); concurrent uploads and orphan cleanup (9.7).

## Phase 9.5: Quotation acceptance and order conversion (10 December 2026)

Completed and owner-approved on 10 December 2026. The table below is the **first integration run**, before the review corrections (full regression and live workflows); the **final verification** after the corrections is the next section and was targeted (affected suites only; the full regression and live workflows were not rerun). Migrations `orders` 0005 and `customorders` 0002 were applied to the real database after the corrections.

| Run | Result |
|---|---|
| Full Django suite | **654 passed** (all apps). One import in `orders/checkout.py` was then moved to the top of the file; `orders.test_payments` and `customorders.test_conversion` were rerun after it: 53 passed |
| New Django tests | `test_conversion.py` (22): the preview (agreed price, current fee, reads only); cash starts confirmed with the copy of what was agreed, the cart and stock untouched, one notice; pictures named in the copy; simulated pending, a declined payment, a retry that confirms by itself, a repeat that changes nothing; a payment after a restriction stays paid and pending, then expires with a refund (replaced by the review corrections below: such a payment is now refused); repeats return the first order, other choices conflict, even after a restriction; forged price, quantity, fee, total and unknown fields; superseded, withdrawn, declined, expired quotations and withdrawn or expired requests; owner only (`404`, staff `403`, guests `401`); closed shop converts, restricted or suspended seller does not; delivery and pickup rules; the shared caps; no revision of an ordered request; fulfilment, shop cancellation with refund, the Customer's cancellation rules, the Super Admin's cancellation, all without stock; every order view (lists and details for Customer, shop and Super Admin) with a line without a product, pictures for the Customer and shop only; raw writes refused by the database (rewriting the copy or the link, a line without a product that is not a custom line, a second line, a custom line on an ordinary order, an accepted quotation without its own order). `test_concurrency.py` (7): a quadruple tap makes one order; two devices with different choices make one; acceptance against a new version, the shop's withdrawal, the Customer's withdrawal, the shop's decline and expiry (two rounds each, one consistent outcome); against a restriction and a suspension; ordinary checkout and acceptance against the shared cap (three rounds); acceptance makes every rule writer wait (category, subcategory, archive, suspension, role, restriction); both migrations reversed and reapplied twice with an ordinary and a custom order, every line and link identical |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`, `test` | No issues; **297 passed, 2 skipped** (12 new in `custom_accept_test.dart`; one 9.4 test updated for the accept button) |
| Live workflow (`e2e/custom_e2e.py`, extended, disposable `dastkar_demo_p95`, since dropped) | **82 of 82**: the Stage 9.3 and 9.4 checks, then the review, forged price, fee and field refused, cash conversion confirmed with no product, repeat and conflicting repeat, the request naming its order, the cart untouched, one shop notice, no revision, no Customer cancellation, fulfilment to delivered and paid without stock, the Super Admin's view without pictures, a simulated conversion declined then confirmed by payment, the shop's cancellation refunding, the request staying ordered, and the real media folders untouched |
| Ordinary orders live workflow (`e2e/orders_e2e.py`, same disposable server) | **196 of 196** |
| `integrity.sql` on the disposable database | 10 PASS, 0 FAIL |
| Migration rehearsal | Backup `dastkar-20261210-210015.dump` verified and restored into `dastkar_demo_r95` (behind `require_disposable.py`, since dropped): 3 accounts, 3 audit entries, 0 orders, 0 requests. Forward: every table's row hash identical except `django_migrations` (+2). Reversed to `orders` 0004: identical to the backup, plus the two empty side tables. Forward again: identical to the first forward run (apart from `django_migrations` ids and times). The real database was only read for the backup |

**Not tested:** the Android emulator, a physical phone, iOS and the gallery picker (Stage 9.7); concurrent uploads and orphan cleanup (9.7); the automatic confirmation racing a restriction or suspension (tested one after the other only); expiry exactly at the deadline (the race test moves the clock for the expiring side only). The rehearsal copy held no order or request, so it shows that the migrations run and change no existing data; keeping custom orders through a rollback is shown by `ConversionMigrationTests`.

### Phase 9.5 review corrections and final verification (10 December 2026)

Owner decisions applied: a simulated payment of a custom order whose seller is no longer eligible is **refused with nothing paid** (the order stays unpaid and pending: same deadline, retries and cancellation); a successful one is paid and confirmed in one transaction; closed and vacation shops may convert existing eligible quotations (the one exception to `can_accept_orders`, now in CLAUDE.md); the shop may reject an unpaid pending custom order with a required reason; the Super Admin reads the written agreement without pictures or contact details.

| Run | Result |
|---|---|
| Django `orders` and `customorders` (payment, conversion, concurrency, checkout, fulfilment, administration) | **267 passed**. The 654-test full regression was not repeated |
| New and changed Django tests | `test_conversion.py`: a refused payment for a restricted, role-less or suspended seller writes nothing (still `pending`/`unpaid`, same events, no notice, 30-minute deadline, can pay and cancel; a retry once eligible pays and confirms); the deadline then cancels it with `voided`; the shop rejects an unpaid custom order only with a reason. `test_concurrency.py` `PaymentRaceTests` (deterministic: the first transaction is held until the second is seen waiting on a PostgreSQL lock): payment first, then a restriction, suspension or role removal waits (order confirmed and paid, 3 events); each writer first, then the payment waits and is refused with its reason, the order never newly paid; payment against the shop's rejection, both orders. `BoundaryTests` (clock at the deadline and 1 microsecond before, for both racing callers): payment against expiry (before: paid and confirmed, nothing expired; at: expired once, `order_expired`); acceptance against expiry at the quotation's validity and at the request's expiry (before: one order; at: none, `quote_expired` or `request_expired`) |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`; tests using the changed order code (`orders`, `checkout`, `artisan_orders`, `admin_orders`, `custom_accept`, `custom_requests`, `catalog`) | No issues; **84 passed** (1 new: a refused payment explained, still payable) |

**Real database migration.** Fresh backup `dastkar-20261210-214130.dump`, verified by a restore (3 accounts, 3 audit entries, 49 migrations). `orders` 0005 and `customorders` 0002 applied. Read-only snapshots before and after: every table's row count and hash identical except `django_migrations` (49 to 51); 3 accounts, 3 audit entries, 7 categories, 37 subcategories, 0 orders, 0 order lines, 0 requests, 0 quotations. Added: `order_item_custom_shape`, `custom_quote_accepted_has_order`, the `Quote.order` foreign key and unique key, the `custom_quote_one_accepted` index, and the commit-time triggers `custom_quote_order_check`, `custom_request_order_check`, `custom_item_origin_check`; nothing removed; `product_id` and `custom` nullable; no side table left; `makemigrations --check` clean. **API check without test data:** inside a read-only transaction that was rolled back, existing accounts (authenticated in memory) read `admin/orders/`, `admin/overview/`, `orders/` (both tabs), `custom/requests/` (both tabs) and `cart/`: all `200`. The real database has no Artisan account, so the shop's order and custom-request lists were not probed there. A snapshot after the probe was identical.

**Still not tested:** the Android emulator, a physical phone, iOS and the gallery picker; concurrent uploads and orphan cleanup (Stage 9.7).

## Phase 9.6: Custom order administration and notifications (10 December 2026)

Owner-approved on 11 December 2026. No migration; the real database was not touched. The results below were not rerun for the approval.

| Run | Result |
|---|---|
| Django `customorders`, `marketplace` and `artisans.tests.NotificationTests` (the apps touched: admin views, overview, notice scopes) | **206 passed**. The full regression was not repeated |
| New Django tests (`customorders/test_admin.py`, 9) | Super Admin `200`; an Admin with every permission, a Customer and an Artisan `403`; guests `401`; every write method `405`. No picture, picture address, storage path, email, phone, key or fingerprint in a request with a picture; drafts `404` and never listed; the picture address `403` for staff. Search by number in four spellings, each status, shop, dates, pages and four refused filters. The same number of queries for 1 and 4 rows. Linked order: the request's `order` is the accepted quotation's, and the order's admin view marks it custom without pictures. Statistics for one request in every state (draft excluded): 6 submitted, 1 each, conversion 25.0 of 4 decided, the same in the overview, the custom order counted once in the order total; one query, `null` rate before anything is decided. Notices over a whole life (decline, revision, withdrawal, acceptance, declined then successful payment, repeats) and over submission, both expiries and the shop's decline: exact recipients and kinds in order, the number only, no duplicate from a repeat, and the four counters marked read one audience at a time |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| Flutter `analyze`, `test` | No issues; **305 passed, 2 skipped** (7 new in `custom_admin_test.dart`; the overview fixture gained the statistics) |
| Live workflow (`e2e/custom_e2e.py`, extended, disposable `dastkar_demo_p96`, since dropped) | **95 of 95**: the Stage 9.3 to 9.5 checks, then an Admin with every permission, a Customer and an Artisan refused; the list without drafts; search; status filter; `draft` refused; a request with a picture showing none of it, no contact detail or key; the picture closed to staff; the linked order; no write; statistics equal to the database counts; the overview's copy identical; real media folders untouched |

**Notice audit:** every step of Stages 9.3 to 9.5 already notified the right side once, in its transaction, with the number only; no code changed. **Not tested:** the Android emulator, a physical phone, iOS and the gallery picker; concurrent uploads and orphan cleanup (Stage 9.7).

## Phase 9.7: Phase 9 integration and security review (11 December 2026)

Verification and hardening; completed and owner-approved on 11 December 2026, which completes Phase 9. No migration. The Django result is 677 of 678 in the first run (one test bug) and 678 of 678 in the final rerun, both recorded below.

| Severity | Finding | Result |
|---|---|---|
| Critical, High, Medium | None found | Code review of the whole lifecycle; 600 random steps with invariants; race and boundary tests |
| Low | The picture endpoint let the owner of the addressed shop open a submitted request's pictures after losing the Artisan role (every shop endpoint already refused) | Fixed in `images.open_image`; test `test_a_shop_owner_without_the_artisan_role_sees_nothing` |
| Info, accepted | A commit that fails after an upload wrote its file leaves an orphan; rolling `customorders` past 0001 drops all custom-order data (an initial migration) | The sweep lists orphans; deletion needs pairing (still disabled on the real folder). The reversible rollback path is to `orders` 0004 / `customorders` 0001 |
| Info, accepted | A lost acceptance answer is not persisted across a restart (unlike checkout) | Recovery is through the request, which names its order; verified on the emulator across a real restart |

| Run | Result |
|---|---|
| New Django tests | `customorders/test_invariants.py` (seeded walk, 600 steps: requests, versions, declines, withdrawals, acceptance in cash and online, delivery and pickup, payments, refusals, shop steps, cancellations, administration, restrictions, clock jumps, ordinary orders alongside; after every step: one offered quotation exactly while quoted, one accepted exactly while ordered, revisions in order, terminal requests never change, each accepted quotation's order belongs to its request with one matching custom line and key, one order per accepted quotation, no paid pending custom order, no product-less ordinary line, stock and reservations equal to ordinary held and delivered units, timelines chained, one notice per order and per submission; reached ordered, declined, withdrawn, expired; delivered, cancelled, rejected custom orders; 20 ordinary orders; a refused payment). `PictureRaceTests` (6): uploads against submission, draft deletion and withdrawal, eight uploads keep five, the orphan sweep against uploads removes only an old orphan, deletion refused unpaired or paired elsewhere; every stored file has its row |
| Django full suite, run alone | **678 tests: 677 passed, 1 failed**. The failure was a test bug (the date-filter test in `customorders/test_admin.py` took today's date in UTC while the filter counts Baghdad business days, and the run crossed midnight in Baghdad); fixed, and `customorders.test_admin` then passed (9). The full suite was then **rerun alone against the corrected code: 678 tests, all passed (OK, 1186 s)**; `manage.py check` and `makemigrations --check` clean |
| Flutter `analyze`, `test` | No issues; **305 passed, 2 skipped** |
| `security_e2e.py` (18 new Phase 9 checks; disposable `dastkar_demo_m97`, port 8001) | **254 of 254** |
| `orders_e2e.py`, `custom_e2e.py` (same database) | **180 of 180**, **95 of 95** |
| `integrity.sql` | 10 PASS |
| `live_api_test`, `live_ui_test` | Passed |
| Android emulator `custom_emulator_test.dart` (new) | Passed in English (real system photo picker: a photo chosen in the device gallery), Kurdish, and Arabic on a 360 × 640 dp screen: form from a customizable product, pictures, removal, draft edit, submission; Artisan Studio counter, request with its picture, quotation and new version; a stranger refused the picture; Customer counter, cash acceptance with pickup; online acceptance, declined then successful payment confirmed automatically; shop fulfilment to collected; Super Admin search, read-only request without pictures, linked order without contact details; stock unchanged |
| `custom_restart_emulator_test.dart` (new, two launches) | Passed: answer lost, process ended; restart restored the sign-in, the request led to its order, exactly one exists |
| `orders_emulator_test.dart` (Phase 8, English) | Passed |
| Populated rollback (`dastkar_demo_m97`: 15 orders, 2 custom, 57 order events, 5 requests and quotations, 27 request events, 1 picture, 88 notices) | To `orders` 0004 and forward: 2 lines and 2 links set aside and restored; every table identical except `django_migrations`; 32 constraints and 12 triggers identical; no side table left |
| Restored copy of `dastkar-20261211-002853.dump` | Phase 9 rolled back to zero and reapplied: identical except `django_migrations`; no pending model changes |
| Real database | Only read (backup, read-only snapshot): identical to after the 9.5 migration, 51 migrations, no side table. All disposable databases dropped, port 8001 free, real media folders untouched, emulator photo and temporary Gradle file removed |

**Not verified:** a physical phone, iOS, tablets. **Deployment blockers:** schedule `expire_orders` and `expire_custom_requests` every five minutes; real media pairing and destructive orphan cleanup stay disabled until deliberately enabled.

### Phase 9.7 final verification (11 December 2026)

Full Django suite rerun alone on the final code: **678 passed, 0 failed** (the earlier run was 677 of 678, its one failure a test bug). Already completed and not repeated, with their results in the tables above: the seeded 600-step lifecycle test with invariants (`customorders/test_invariants.py`), the concurrent upload and orphan-sweep tests (`PictureRaceTests`, 6), the populated rollback and reapplication (`dastkar_demo_m97`, and a restored copy of the real backup), the live API and UI suites, the Phase 8 and 9 live workflows, security E2E 254/254, Flutter 305 passed and the emulator runs. The former-Artisan picture fix has its regression test, `test_a_shop_owner_without_the_artisan_role_sees_nothing`. Real media pairing and destructive orphan cleanup remain disabled; both `expire_orders` and `expire_custom_requests` must still be scheduled every five minutes; no physical phone, iOS or tablet run.

## Phase 10.2: Messaging backend foundation (11 December 2026)

Implemented, verified and **owner-approved (11 December 2026)**. Backend only: no endpoint, screen, polling client, notification centre or push. New: app `messaging`, migrations `messaging` 0001 and `artisans` 0006. Reference: [docs/artisans.md](artisans.md#messaging-phase-10).

| Run | Result |
|---|---|
| Django `messaging` (new, 139 tests: validation 11, database rules 24, services 58, notices 14, concurrency 20, lock audit 12) | **139 passed** |
| Django full suite, run alone | **817/817 passed** (OK, 1401 s): the earlier 678 plus the 139 new. Run before the final correction below; **not repeated afterwards** |
| `manage.py check`, `makemigrations --check` | No issues, no changes |
| `git diff --check` | Clean |
| Flutter, security E2E, live workflows, emulator | **Not run** (no Flutter or endpoint change in this stage) |

**What the tests cover.** Constraints, triggers and foreign keys (unique pair and request, no draft, no self-messaging, identity immutable, monotonic counters and markers, commit-time counter and no-empty-conversation checks, immutable messages, sender and reference rules, custom-origin orders only in their request's conversation, real foreign keys and `PROTECT`); Unicode (Sorani, Arabic, emoji, ZWNJ and ZWJ kept; invisible, bidi and control characters refused; visually empty messages refused; 2000 characters counted as characters); authorization (strangers, staff, role loss, suspension, restriction, closed and vacation shops, former Artisans); creation rules; closure with no active-order bypass; idempotency (replay writes nothing, every fingerprint input, cross-conversation key, replay needs only read access, lookup); sequences and unread (a send never moves the sender's marker, acknowledgement validation, badge counts conversations, state survives losing and regaining access); limits (rolling 24 hours, unanswered run and its exemption, creation cap, no lifetime cap); grouped notices (one unread row, activity moved, read when the marker catches up, history kept, nothing for the sender, rollback and replay leave none, no private text) and the five legacy scopes, counters, `artisans/me` and bulk mark-read unchanged; query counts independent of conversation length.

**Deterministic concurrency** (`test_concurrency.py`; a real transaction is held inside its locks, the competing service starts, and the test waits until PostgreSQL reports it blocked): order-referenced send against confirmation and suspension; product-referenced send against checkout and a product change; custom send against quotation acceptance and the deadline; general send against a category change and a selling restriction; each of these in both arrival orders; order termination with the send first and with the cancellation first; a product hidden first; the deferred foreign-key check at commit beside a queued exclusive request; a request converted between the look and the locks (planned again on S-O) and a plan stale twice (`try_again`); close, reopen and acknowledgement racing a loss of access (customer suspended, shop role removed; nothing changes, `404`); send against acknowledgement in both orders; sends, closes, reopens and acknowledgements together (gapless sequences); one conversation from simultaneous creations; one key sent five times at once; one key for two conversations (one conflict, no empty conversation); the creation cap exact at 3 of 6 simultaneous; deadlock retried once, exhausted as `try_again`, other errors not retried. **No deadlock, lost update or lock wait that does not end occurred.**

**Lock audit** (`test_lock_audit.py`): the SQL of real sends matches the declared sequences S-G, S-P, S-O (with and without the catalog tail, and with the request share when a custom conversation is created), S-C and the toggles; the cart is taken only when a Customer creates a conversation by slug; a replay and a lookup take no lock; and every existing service that locks an order (`cancel_pending`, `pay`, `fulfillment.act` for each step, `expire_overdue`, `administration.cancel`) takes it before any other row lock (the precondition of S-O). Read by hand: every `checkout.expire_overdue` call site in `orders/views.py`, `orders/administration.py`, `marketplace/overview.py` and `customorders` runs outside a transaction (no `ATOMIC_REQUESTS`); the two `FOR UPDATE` statements in the custom-order triggers run after the service already holds the request; catalog changes take one row (a subcategory change locks its category first); `approve` and `decide_request` only add specialties.

**Defect found by the tests and fixed:** a message naming a product and an order was refused by the database check but surfaced as an integrity error instead of `400 invalid_reference`; `_plan_send` now validates it. All other first-run failures were test mistakes (a second Super Admin, tests that backdated rows the triggers rightly protect, a fake error without a cause, a query count that included the one-time notice insert).

**An interrupted run, honestly:** the first full-suite run stopped about 170 tests in when Docker Desktop and the database container stopped uncleanly (the machine had been idle for hours); it was not a test failure. PostgreSQL recovered on restart: the real database still holds 3 accounts, 3 audit entries and 51 migrations. The suite was rerun in full.

**Migration rehearsal** (disposable `dastkar_demo_m102`, restored from the verified backup `dastkar-20261211-035320.dump`: 3 accounts, 3 audit entries, 51 migrations; the real database only read):

| Step | Result |
|---|---|
| Apply `artisans` 0006 and `messaging` 0001 | 38 of 41 existing tables identical row for row (hash of every row; notices compared on their old columns); the other 3 are Django's own (`auth_permission` +8, `django_content_type` +2, `django_migrations` +2); 2 new tables |
| Reverse both, unpopulated | 39 of 41 identical (every application table; `django_migrations` back to 51); only `auth_permission` and `django_content_type`, which Django never removes, keep the added rows |
| Reapply | identical to the first forward run except `django_migrations` timestamps; `makemigrations --check` clean |
| Reverse with data (2 conversations, 6 messages, 4 message notices, 2 legacy notices) | the two messaging tables are dropped and the 4 message notices removed; the 2 legacy notices keep their rows and read states; nothing else changes. **This is the destructive boundary.** Migrating forward again leaves the messaging tables empty |

**Not tested / limits.** Flutter, HTTP endpoints, throttles, push (all later stages); the notification centre; physical devices; Android emulator. Specialty approval racing a send was read, not tested (it only adds rows). PostgreSQL's lock queueing is demonstrated by the scenarios above, not proved; the argument is in `locking.py`. Query and polling costs at scale are unmeasured. Throttle counters stay per process.

### Phase 10.2 final verification (11 December 2026)

Focused checks before any real-database migration was authorised. The full suite (817) was not repeated; only the messaging module was rerun after the one correction below.

| Check | Result |
|---|---|
| Foreign keys | New tests: all seven foreign keys of `messaging_message` and `messaging_conversation` are `PROTECT` in Django and `NO ACTION`/`RESTRICT` (never cascade or set null) in PostgreSQL; an order referenced by a message cannot be deleted (Django and PostgreSQL). Product, user, shop, conversation and request were already covered |
| Finished ordinary orders | Already tested: they follow the public-shop rule and never the active-order exception. New: a finished-order reference is not exempt from the unanswered limit, and is read-only for both sides when the shop is restricted. New concurrency: a finished-order send against a category change (both orders) and against a restriction that commits first (S-O with the catalog tail) |
| Lock audit | New static inventory (reads the source as syntax): only five functions lock an order row (`_settle`, `expire_overdue`, `_mine`, `fulfillment.act`, `administration.cancel`); none of the 19 `expire_overdue` call sites, including every one in `orders/views.py`, is inside a transaction and `ATOMIC_REQUESTS` is off; the catalog writers that lock rows are the audited set; the messaging trigger SQL takes no row lock and the only row-locking migration SQL elsewhere is the two known statements in `customorders` 0001. New concurrency scenarios that had been read but not run: catalog reorders (categories and subcategories) against a general send in both orders, with the shop approved in two categories; specialty approval during a send (it does not wait and does not deadlock) |
| Revalidation | Close, reopen and acknowledge: already tested (R-2, locked). **Found and corrected:** idempotent replay and `lookup_submission` judged access from the user object the request was authenticated with; they now read the account as it is now (a stale object whose role was removed or whose account was deactivated is refused, test added). The replay inside a send was already judged on the re-read account under the locks. Rendering reads stay unlocked (accepted) |
| Rehearsal files | `artisans` 0006 and `messaging` 0001 were last modified at 03:32 and 03:34, before the rehearsal at 03:53; their SHA-256 are unchanged by this verification (`fb74a0a0...3a7e7`, `5e5f8155...1958d`) and `makemigrations --check` reports no change |
| Files | 27 changed or new files, all `.py` or `.md`: no log, dump, backup, script or secret; the rehearsal scripts and hash files live outside the repository |
| Django | `messaging`: **152/152 passed** (139 before, 13 new; the full regression was not repeated after this correction); `check`, `makemigrations --check`, `git diff --check` clean |

### Phase 10.2 real-database migration (11 December 2026)

Applied after the owner's written authorisation. Backend only; the real database received no test or demo records.

| Step | Result |
|---|---|
| Checkpoint | HEAD `2ddb8e5`, branch `main`, Stage 10.2 uncommitted; database `dastkar` in the container `dastkar-db-1` (healthy); migration files unchanged from the rehearsal (SHA-256 `fb74a0a0...3a7e7` and `5e5f8155...1958d`) |
| Backup | `scripts/backup-db.ps1`: `dastkar-20261211-163826.dump` (207,677 bytes), restored into a throwaway container: 3 accounts, 3 audit entries, 51 migrations |
| Plan | `showmigrations --plan`: only `artisans.0006_notice_targets` and `messaging.0001_initial` pending |
| Snapshot | Read-only session: row count and md5 of every table (41), 233 constraints, 24 triggers, 163 indexes, 51 migration rows |
| Applied | Both migrations OK; 53 applied, 0 pending |
| Row hashes | 38 of 41 existing tables identical; changed only `auth_permission` 148 to 156, `django_content_type` 36 to 38, `django_migrations` 51 to 53 |
| New | `messaging_conversation` and `messaging_message` exist with 0 rows; `artisans_notification` gained `activity_at`, `target_id`, `target_type` (nullable) and indexes `notice_activity_idx`, `notice_one_unread_message`, `notice_unread_idx`; constraints 233 to 264 (none removed or changed: +29 messaging, +2 on notifications); triggers 24 to 33 (`conversation_guard`, `message_guard`, `conversation_counters_check`, `message_counters_check`, nothing removed); indexes 163 to 186 (none removed) |
| Integrity | One Super Admin; the two `accounts_user` triggers intact; 3 accounts and 3 audit entries; 0 notifications, so no read state could change; 0 orders and 0 custom requests existed (tables unchanged); 0 message notices |
| Media | `backend/media` and `backend/private_media` do not exist; nothing written |
| Checks | `manage.py check` clean; `makemigrations --check` no changes; `git diff --check` clean; `/api/health/` (test client, read-only) 200 `{"status": "ok", "database": "postgresql"}`; no `dastkar_demo*` or `test_*` database left |

**Not repeated:** the full Django suite and the rehearsal (no code or migration changed); no mutating test was run against the real database. **Not tested:** the migration on a real database holding messages, orders or notifications (none exist; the populated reverse was rehearsed on a copy).

## Phase 10.3: Messaging REST API (12 December 2026)

Implemented, verified and **owner-approved (12 December 2026)**. Contract: [docs/artisans.md](artisans.md#messaging-rest-api-stage-103). No migration, no dependency. Every mutating run used a test database or a disposable `dastkar_demo_m103` (dropped afterwards) with its own media folders.

| Run | Result |
|---|---|
| `manage.py test messaging accounts dastkar artisans.tests` | **434 passed** (one run, 623 s): all of `messaging` (the 152 from Stage 10.2 plus 64 new API tests), accounts, core and the artisan notification tests |
| `e2e/messaging_e2e.py` (new, live HTTP, port 8001) | **46 of 46** |
| `e2e/security_e2e.py` (messaging checks added, fresh server) | **298 of 298** |
| `manage.py check`, `makemigrations --check`, `git diff --check` | clean |
| Real database, read-only snapshot | Identical to the snapshot taken after the Stage 10.2 migration (row hashes, constraints, triggers, indexes, 53 migrations, one Super Admin); `media/` and `private_media/` do not exist |

The full Django suite (817 at Stage 10.2) and the Flutter suite were **not** rerun: the change outside `messaging` is one URL include, three throttle rates and e2e scripts, and no Flutter file changed.

**Queries per request** (measured on a test database, including the sign-in query): inbox 3 with 2 and with 12 conversations; history 4 with `limit=5` and `limit=50`; summary 2; conversation 4; lookup 4; submission recovery 7.

**Found and corrected**
- A NUL or lone surrogate in a shop slug or conversation reference returned `500` (seven request shapes). Two lookups in `services.py` (Stage 10.2) and the lookup view now refuse it before the query (`404` or `400`); regression test added. Input refusal only: no lock order, rule or constraint changed, and the lock audit and concurrency tests are part of the 434.
- `security_e2e.py` pointed at port 8000, where the real development server runs. It now targets the disposable server on 8001.
- Two of the new security checks were themselves wrong on their first run (the customer used had been given the Artisan role; a request lacked its key).

**Not tested or limited:** no Flutter client; pagination during new messages was tested by sending between page reads, not from parallel threads; throttle counters are per process; no load or size test of request bodies; query cost at scale unmeasured; accepted relaxations R-1, R-3, R-4 and R-5 unchanged.

### Phase 10.3 final verification (12 December 2026)

No production code changed in this round: tests, a safeguard in one live script and documents only. Totals at approval: focused regression 434 passed (216 messaging) plus 8 of 8 new API tests; the messaging app has **224 tests, not yet run together in one run**; messaging live HTTP 46 of 46; security E2E 298 of 298; real database 53 applied, none pending, business data unchanged; no new migration. Before the commit, a login against a server on port 8001 started by `scripts/demo-env.sh` was seen to update the disposable database's Super Admin record.

| Check | Result |
|---|---|
| New focused tests (`messaging/test_api.py`) | **8 of 8**: a soft-deleted account's earlier token gets `401` on conversations, sending and recovery while the other side keeps read-only history (both sides); a former Artisan learns nothing of a referenced order; a reference outside the pair is a placeholder; every contextual path of a custom order hides the Customer; a malformed reference reaches no conversation query; extreme cursor times do not crash; creations spend the same send budget as sends |
| Live-script safeguards | `security_e2e.py` had none of its own: it now refuses unless its database is `dastkar_demo_*` and the disposable Super Admin can sign in to the server on 8001, both before any write (as `messaging_e2e.py` already did). Both refusals were exercised on both scripts; no account was added |
| `e2e/security_e2e.py` after that change | **298 of 298** on a fresh disposable server |

Reading the staged diff before the commit found one order-dependent test: the custom-privacy test looked for the Customer's numeric id as bare text, so it failed when run alone (a small id matches a timestamp). No response leaks an id; the test now gives that Customer a nine-digit id. After this test-only change `messaging/test_api.py` passed **72 of 72**.

The 434-test run, the messaging live run (46 of 46) and the earlier security run are the previous results above; only the new tests and the changed script were run again. **Not tested:** HTTP pagination with parallel threads (carried into Stage 10.7).

## Phase 10.4: Flutter messaging screens (12 December 2026)

Complete and owner-approved on 13 December 2026. Starting point `30d71fc`, clean; the Flutter baseline before editing was 305 passed, 2 skipped. No backend file changed, so no Django suite was run.

| Check | Result |
|---|---|
| `flutter analyze` | No issues |
| `dart format --set-exit-if-changed` | Clean on the new files and `session.dart`. The other changed files were already not formatter-clean and keep their long-line style |
| `flutter test test/messaging_test.dart` (widget tests against a fake server) | **55 of 55** |
| `flutter test` (all) | **360 passed, 2 skipped** |
| `integration_test/messaging_emulator_test.dart`, `Medium_Phone_API_37.0`, disposable database and server on port 8001, English | **Passed**: a product question, messages from an order and a custom request, Customer and Artisan on one phone, badges, read markers, a message arriving by polling, close (the other side gets `409`) and reopen, mark as read, a restricted shop's order exception, sign-out. No `429` or `5xx` |
| `integration_test/messaging_restart_emulator_test.dart`, two app launches | **Passed**: after the restart the stored message was cleared by lookup, the unsent one was offered and delivered exactly once by **Send again**. The network loss was injected by the test's HTTP client, not by cutting the connection |

**Found and corrected before this report**
- The visibility check could run while the list was being laid out and threw on a small screen.
- Opening at the first unread message then jumped to the newest, skipping unread ones.
- With few unread messages, opening at the boundary left most of the screen blank and hid the earlier messages.
- Discarding did not remove the card from an open conversation; a send whose text the server tidied left the composer full; a long run of one's own messages could stall the read marker.
- The order picker asked again on every rebuild, and filtered by shop name, which a rename would break.
- A short inbox could not be pulled to refresh.
- Unanswered shop messages came back for an account that had lost the Artisan role.

**Existing test changed:** `app_test.dart` records every request, so its fake server now answers the unread-count poll.

**Not tested:** emulator in Kurdish or Arabic (widget tests only, at 320 and 1280 wide); a real network disconnection; a real device or iOS; query load with many conversations; pagination from parallel threads (10.7). The emulator needed a cold boot after its first start hung during installation.

The real database was not used: before and after, 53 migrations, 3 accounts, 3 audit entries, no conversations or messages, and both real media folders empty. The disposable database `dastkar_demo_m104` and its folder were removed.

### Phase 10.4 final verification (13 December 2026)

Defects found by the new checks and corrected:
- With the keyboard up on a 320 by 560 screen the list was about 20 px, and a long message was still marked read. A tall message no longer counts in a list that small, and the context row gives up its room.
- Nothing is now acknowledged while the app is only inactive; a change of keyboard or screen size is rechecked at once.
- After sending from far up, the list stopped short of the newest message.
- A refused retry still said "not confirmed"; a refusal arriving after the screen was left deleted the text; the 24-hour limit applied only at a restart; signing out from the offline start screen left the entry on the phone.
- Editing the field while a send was in flight, then a refusal, lost the original words.

| Check (after those corrections) | Result |
|---|---|
| `flutter analyze`; format check on the new files and `session.dart` | Clean |
| `flutter test test/messaging_test.dart` | **67 of 67** (12 new: long message, inactive/covered/left, jump on send, saved inputs across a restart, definite or uncertain refusals, not-sent card, expiry, offline sign-out, account change, orders beyond the picker, field changed during a refused send) |
| `flutter test` (all) | **372 passed, 2 skipped** |
| Emulator journey (now with a near-maximum message arriving while the real keyboard is up) and the two-launch restart test | **Passed**, before the last correction; 114 messaging requests, no `429` or `5xx` |

The real database is unchanged (53 applied, none pending; no conversations or messages), both real media folders are empty and `dastkar_demo_m105` was removed. **Not live:** the last correction (a refusal after the field was changed), made after the emulator runs and covered by a widget test; and the small-screen keyboard rule (the emulator's list stayed 327 px with the keyboard up).

### Phase 10.4 recovery classification and approval (13 December 2026)

Checked against the server's order: key and body validation, the lookup under the key, planning, locks, the lookup again, then the refusals. Two app defects corrected, no backend or contract change:
- `idempotency_conflict` (a message is stored under the key) was shown as "not sent". The entry now stays unconfirmed and takes a new key.
- On a retry, `try_again` and `parse_error` were treated as proof that nothing was sent. Only the codes listed in [artisans.md](artisans.md#messaging-screens-stage-104) do now.

Final results on the committed tree: `flutter analyze` clean; format check clean on the new files and `session.dart`; `flutter test test/messaging_test.dart` **69 of 69**; `flutter test` **374 passed, 2 skipped**.

**Verified by widget tests only**, because they were made after the last emulator runs: a refusal after the field was changed during a send (with refused texts no longer overwritten) and this classification correction. The emulator journey and restart test were not repeated. Also never run live: the small-screen keyboard rule, throttling, backoff, background and resume, role loss and session expiry.

## Phase 10.5: Notification centre (13 December 2026)

Complete and owner-approved on 13 December 2026. Starting point `683adc7`, clean; 53 applied migrations, none pending. No migration and no new dependency.

| Check | Result |
|---|---|
| `manage.py test` (whole Django suite, one run) | **934 passed**. It includes all 224 messaging tests, run together for the first time |
| `manage.py test notifications`, repeated after one test was tightened | **32 of 32** (29 centre tests and 3 concurrency tests) |
| `check`, `makemigrations --check` | Clean |
| `flutter analyze`; format check on the new files, `messaging.dart`, `session.dart` and the two integration tests | Clean |
| `flutter test test/notifications_test.dart` | **25 of 25** |
| `flutter test` (all) | **399 passed, 2 skipped** |
| `e2e/notifications_e2e.py`, disposable server on 8001 | **36 of 36** |
| `e2e/security_e2e.py`, its own disposable server | **314 of 314** (16 new centre checks) |
| `integration_test/notifications_emulator_test.dart`, `Medium_Phone_API_37.0`, English | **Passed**: real order, custom request and message notices; the bell and both tabs; mark all leaving the message notice; reading a conversation from its notice; a second burst arriving by polling; order and request screens; account switching; sign-out |

**Changed existing behaviour:** the order, custom-request and product moderation producers now write `target_type` and `target_id`. **Changed existing tests:** `app_test.dart`'s fake server answers the new count request; `eventually` in the messaging emulator test gained an optional `tries` limit; its default is unchanged, so that test behaves as before and was not rerun.

**Expected legacy behaviour:** some screens the centre opens still mark their own legacy scope read, as before. An application notice opens the status screen, which clears the whole default scope (product, selling and specialty notices too); an order or request notice without a target opens a list that clears its scope.

**Only in widget tests:** the applicant's path, the 320-wide app bar, polling cadence, background and resume, session expiry, role loss, staff hiding, pagination in the app, "No longer available", right-to-left and narrow or wide layouts. **Not tested:** emulator in Kurdish or Arabic; a real device or iOS; query time with many notices (query counts stay constant at 1, 10 and 50 rows); `messaging_e2e.py` and the order and custom live scripts were not rerun.

The real database was not written: accounts, audit and notification rows hash the same before and after (3, 3, 0), no conversations, messages or orders, 53 migrations; both real media folders empty. The disposable databases `dastkar_demo_m105s` and `dastkar_demo_m105n` and their folders were removed.

### Phase 10.5 final verification (13 December 2026)

No production code had changed after the first passing emulator journey. These checks then found six defects, all corrected:
1. A former Artisan's moderation notices still named the product.
2. An unknown kind shaped like an order or request kind passed its stored text through as a number.
3. A kind the app does not know could open a list or Artisan Studio.
4. A conversation read before messaging had counted it left the bell stale.
5. An answer asked before "mark all" could bring the old counts back.
6. The home and Artisan Studio banners stayed after marking. A test covers the home screen; none covers Studio's reload (10.7).

| Check (after those corrections) | Result |
|---|---|
| `manage.py test notifications` | **40 of 40** (8 new: no orphan when a producer fails after the notice, no second moderation notice, targets and numbers by named kind only, unknown kinds, former Artisan, endpoints a target cannot open, nothing linking two conversations) |
| `flutter test test/notifications_test.dart` | **30 of 30** (5 new: read before counted, stale answer, home banner, unknown kind, one summary request at a time) |
| `flutter test` (all) | **404 passed, 2 skipped** |
| `e2e/notifications_e2e.py` | **37 of 37** |
| `integration_test/notifications_emulator_test.dart` (now also: the home banners clear after "mark all") | **Passed** |
| `check`, `makemigrations --check`, `flutter analyze`, format check, `git diff --check` | Clean |

Existing tests already cover rollback of an order cancellation and of a custom-order step, and that repeated order actions write no notice (all in the 934-test run). The full Django suite, the security script and the messaging emulator journeys were not repeated: the backend correction is confined to the centre's serializer. The real database hashes are unchanged and `dastkar_demo_m105v` was removed.

### Phase 10.5 staged review before commit (13 December 2026)

Reading the staged changes found a seventh defect: an older page asked with **Load more** just before **Mark all as read** was added back as unread. `loadMore` now drops such an answer, as the other two requests do. One new widget test failed before the change. Afterwards: `flutter test test/notifications_test.dart` **31 of 31**, `flutter test` **405 passed, 2 skipped**, analyzer and format check clean, and the notification emulator journey **passed** again (it does not press Load more). No backend code changed. The real database hashes are unchanged and `dastkar_demo_m105c` was removed.

### Phase 10.5 results of record (approved 13 December 2026)

| Run on the final code | Result |
|---|---|
| `manage.py test notifications` | 40 of 40 |
| `flutter test test/notifications_test.dart` | 31 of 31 |
| `flutter test` (all) | 405 passed, 2 skipped |
| `e2e/notifications_e2e.py` | 37 of 37 |
| English notification emulator journey | Passed |

| Run before the final corrections, not repeated | Result |
|---|---|
| `manage.py test` (whole Django suite) | 934 of 934 |
| `e2e/security_e2e.py` | 314 of 314 |

The real database is unchanged: 53 migrations, none pending. No new migration or dependency. Individual and bulk notification marking never marks a message notice read; only reading the conversation does. The remaining obligations are listed under Stage 10.7 in [ROADMAP.md](../ROADMAP.md).

## Phase 10.7: Integration, security and regression review (13 December 2026)

Performed on 13 December 2026; **Stage 10.7 and Phase 10 are completed and owner-approved (13 December 2026)**. Starting point `0e94a67`, clean; 53 applied migrations, none pending. No new feature, migration or package. All mutating runs used test databases or disposable `dastkar_demo_*` databases with their own media folders.

**Push notifications are not implemented.** The former Stage 10.6 moved to Stage 13.1; push remains a confirmed, outstanding requirement. Local tests do not certify a production deployment. Physical devices, iOS and production-scale behaviour are unverified. `expire_orders` and `expire_custom_requests` still have to be scheduled, and the other deployment blockers stand.

### Findings

No Critical, High or Medium defect was found.

| Severity | Finding and evidence | Root cause and correction | Test |
|---|---|---|---|
| Low | A number of thousands of digits in `limit`, `before`, `after` or `lookup/?order=`/`request=` answered `500` | `int()` refuses such strings; the length is now judged first (`reading.digits`) | `HostileNumberTests` (also huge ids in bodies: already refused) |
| Low | An inbox answer asked before **Mark as read** and arriving after it brought the unread badge back until the next poll | No ordering guard; the page is now asked again (`refreshInbox`) | Widget test, failed before |
| Low | A page or send answer asked before **Close** and arriving after it reopened the composer until the next poll | Only the read marker was monotonic; answers older than a toggle no longer change the flags (`ChatController`) | Two widget tests, failed before |
| Low (test) | `test_a_request_expires_with_its_quotation` failed in a full run | The second request had to be submitted within one second of the first; reproduced with a 1.5 s delay; it now uses its own deadline | Same test |
| Minor | Unused imports; a vacuous owner assertion in the lookup test; bare-string privacy assertions | Removed; completed; replaced by field allowlists and nested-value checks | `messaging/test_api.py` |
| Test tools | The new emulator steps typed into an unfocused field, asserted while pumping, and the restart test forced English | Corrected in the integration tests only | Emulator runs below |

**Reported for the owner, and changed afterwards** (see Final targeted corrections). With the keyboard down the message area can be very small (28 px in landscape at double text size, 42 px with a refused-message card, measured in widget tests), and a 1750-character message is still marked read. Applying the 96 px minimum to every layout is a one-line change.

**Older endpoints (Low, from before Phase 10), corrected afterwards** (see Final targeted corrections). On a live server a 5000-digit number answers `500` on `GET /api/products/?category=` and `/api/shops/?category=` (public), and on the audit-log `actor`, application, shop-profile, admin-product `shop` and attribute `category` filters. With `DEBUG` on, that also renders Django's debug page.

### What was added

- `messaging/test_concurrency.py`: a send and two competing writers in all six arrival orders for five combinations (order/confirmation/suspension, product/checkout/hide, custom/conversion/lapse, general/category change/restriction, general/reorder/restriction), with no deadlock, including one retried inside a send; send against closure in both orders.
- `notifications/test_invariants.py`: a seeded walk of messaging and the centre, four seeds of 400 steps, invariants after every step (`MESSAGING_WALK=<seed>:<steps>` repeats one). A walk is evidence, not proof.
- `e2e/pagination_e2e.py`: parallel HTTP clients paging while others write.
- `e2e/integrity.sql`: custom-order, messaging and notification invariants.
- Emulator: `LANG_CODE` for the messaging and notification journeys; `messaging_recovery_emulator_test.dart`.
- The seven Stage 10.5 corrections were each undone temporarily: a test failed for every one.

### Results before the final targeted corrections

| Run | Result |
|---|---|
| `manage.py test` (whole suite, alone) | **955 passed** (1777 s) |
| `flutter test`; `flutter analyze` | 409 passed, 2 skipped; no issues |
| `dart format --set-exit-if-changed` (changed files), `check`, `makemigrations --check`, `git diff --check` | Clean |
| `security_e2e.py` | 314 of 314 |
| `orders_e2e.py`, `custom_e2e.py` | 180 of 180, 95 of 95 |
| `messaging_e2e.py`, `notifications_e2e.py` | 46 of 46, 37 of 37 |
| `pagination_e2e.py` | 24 of 24 |
| `live_api_test`, `live_ui_test` | Passed |
| `integrity.sql` on the messaging data (58 conversations, 543 messages, 72 notices) and on the order data (15 orders, 84 notices) | 29 of 29 both times; the three Super Admin probes refused (seen on the first) |
| Image and upload concurrency (`PictureRaceTests`) | Part of the full suite |

The only `429` answers were the scripts' own limit checks (messaging 3, notifications 1, security 6); no `5xx` and no traceback in any server log. The 29 integrity checks ran only on disposable databases.

**Randomized lifecycles** (from the final full run): messaging and notifications, seeds 1 to 4, 400 operations each (1,600), no failure; refusals outnumber successful sends, as closures, account and role changes and wrong-party attempts are frequent. Orders, seed 88, 320 steps, and custom orders, seed 97, 600 steps, passed unchanged.

**Pagination.** Older history pages and forward polling, during 56 concurrent sends by both sides, held every sequence once. Inbox and notification pages repeated nothing; five inbox rows moved past the reader while they were paged (the accepted deep-page staleness) and a reload held every row once. Cursors of one account reached nothing of another's; after role loss the next pages were refused or held no message notice, and restoring the role restored the same rows.

**Migration rehearsal** (disposable copy of the backup `dastkar-20261213-175530.dump`; files unchanged since their review, same SHA-256). Reversing `messaging` 0001 and `artisans` 0006 unpopulated left every earlier table identical except `django_migrations`, with two old-style notices keeping their read states. Reversing after messages existed dropped both messaging tables and the three message notices; the two legacy notices and the order and custom-request notices kept their rows and read states. Forward again left messaging empty. After the first forward run, constraint and index text differed only as PostgreSQL re-prints the same expressions after a dump restore; a second reverse and forward was identical. `makemigrations --check` clean.

**Emulator** (`Medium_Phone_API_37.0`, debug, disposable server): messaging, two-launch restart recovery, key-conflict and refused-text recovery, and the notification centre passed in **English, Kurdish Sorani and Arabic**, with right-to-left layout and a mixed Sorani, Arabic, English and emoji message. The restart and recovery runs in Kurdish and Arabic followed a test-only language fix, on the data of the already passed main journeys. Network failures were simulated by the test's HTTP client; no connection was cut. **Only in widget or server tests:** the Studio banner reload, inaccessible targets, the applicant without the role, custom-origin order routing, narrow layouts, role loss, session expiry, backoff and background behaviour. Kurdish and Arabic wording was not reviewed by a native speaker.

**Queries** (600 conversations, 5,600 messages, 20,602 notices; in-process, one machine): inbox 3 queries at 5, 30 and 50 rows (9 to 13 ms median), history 5 at every page size (11 to 14 ms), notification list 2 (4 ms), notification summary 2 (15 ms), messaging summary 3, lookups 4 to 6. No per-row query. With the throttle counters per process and no shared cache, this says nothing about capacity.

**Real database and media.** A read-only snapshot after all of it equals the one taken at the start: all 43 tables by row hash, 264 constraints, 18 triggers, 186 indexes, 15 functions and 53 migrations; 3 accounts, 3 audit entries, 7 categories, 37 subcategories, no conversation, message, notification, order or request; one Super Admin; the two real media folders still do not exist. The verified backup made first is `dastkar-20261213-175530.dump`.

**Accepted limits, unchanged:** R-1, R-3, R-4, R-5; deadlock freedom is shown by tests, not proved; throttle counters are per process; notification pages are not a snapshot.

### Final targeted corrections (13 December 2026)

Authorized by the owner after the report above. **The 955-test Django run, the 409-test Flutter run and the live, pagination, integrity and emulator results above preceded these changes**; only what follows was run after them. No migration or dependency.

| Correction | What changed |
|---|---|
| Oversized numbers | Seven endpoints answered `500`: `GET /api/products/` and `/api/shops/` (public), and the Admin lists of the audit log, applications, shop profiles, products and attributes. Seventeen number parameters and the `attr` filter now share `dastkar/params.py` and answer `400`. Text that is not a number is treated as before |
| Small message area | The 96 px minimum applies with the keyboard down too, to every message |
| Documentation | The eight Stage 10.1 inconsistencies were checked: `README.md` and the `ROADMAP.md` header were already current; the default notification scope, stale `PROGRESS.md` statements, `DastKar.md` sections 5.6, 5.8 and 13 and the `IsApprovedArtisan` description were corrected (comments only in code; no permission changed) |

| Focused run | Result |
|---|---|
| `manage.py test dastkar catalog marketplace`, `accounts`, `artisans` | 132, 148 and 124 passed (404), including 5 new tests in `dastkar/test_params.py`, which failed 33 times before the fix |
| Live HTTP on a disposable server: 34 oversized filter requests, ordinary values, guests, `attr` | 61 of 61 |
| `messaging_test.dart` and `notifications_test.dart`; then `flutter test` | 106 passed; 411 passed, 2 skipped. The two new layout tests failed before the change |
| `flutter analyze`, format of the changed files, `check`, `makemigrations --check`, `git diff --check` | Clean |
| Real database, read-only | Equal to the starting snapshot; 53 migrations; only `dastkar` and `postgres` |

The first combined backend run was lost when the database container stopped while the machine was short of memory (1.4 GB free): every one of its 37 failures was a lost connection, and the batches above then passed. The emulator journeys were not repeated: their message areas were 327 to 345 px.

**Found by that live probe and corrected on approval:** `?shop=%C2%B2` (a superscript two) answered `500` on the Super Admin's order and custom-request lists. Both now require decimal digits and answer `400`; other decimal digits and permissions are as before. A new test in `dastkar/test_params.py` failed on both lists first. `manage.py test dastkar.test_params orders.test_administration customorders.test_admin`: 38 passed; live HTTP on a disposable server: 24 of 24, no `5xx`; `check` and `makemigrations --check` clean. No other suite was repeated.

### Stage 10.7 results of record (approved 13 December 2026)

| Run | Result | When |
|---|---|---|
| Django full suite | 955 of 955 | Before the final targeted corrections |
| Django, affected apps | 404 of 404 | After the targeted corrections |
| Django, the two `shop=` filters | 38 of 38; live HTTP 24 of 24 | Last correction |
| Flutter full suite | 411 passed, 2 skipped | After the targeted corrections |
| Targeted live HTTP, oversized numbers | 61 of 61 | After the targeted corrections |
| Security E2E | 314 of 314 | Before the targeted corrections |
| Database integrity | 29 of 29 | Before |
| Parallel pagination | 24 of 24 | Before |
| Ordinary orders; custom orders (live) | 180 of 180; 95 of 95 | Before |
| Messaging; notifications (live) | 46 of 46; 37 of 37 | Before |
| Emulator: four journeys in English, Kurdish Sorani and Arabic | All twelve combinations passed | Before |
| Randomized lifecycles: messaging and notifications 1,600, orders 320, custom orders 600 | 2,520 operations, no failure | Before |

**Still outstanding after Phase 10:** push notifications (Stage 13.1, confirmed and not implemented); scheduling `expire_orders` and `expire_custom_requests`; the deployment prerequisites (`DEBUG` off, HTTPS, least-privilege database roles, a shared rate-limit cache, media served and backed up properly, a real application ID and signing); the unresolved Driver scope (Phase 11). Physical devices, iOS, production-scale behaviour and native-speaker review are not covered. Nothing here certifies production readiness or complete security.

## Super Admin navigation and dashboard redesign (13 December 2026)

Technically approved by the owner. Presentation only: no backend, API, database, permission, dependency, package name or logo change. Starting point `e3ee670`.

| Change | Detail |
|---|---|
| Navigation | A grouped staff menu (drawer on a phone, side menu from 900 wide) and a bottom bar of three sections plus Menu ([layout](ui-design.md#navigation-by-role)). Customers, Artisans and Drivers are unchanged |
| Dashboard | A highlighted Needs attention card, quick actions to already authorized screens, compact count tiles with every earlier figure |
| Admin screens | Filter rows on one scrolling line, the same count tiles, repeated page titles removed; a header row that overflowed at 320 px with double text fixed |
| Search placeholders | Categories now says it matches the name or identifier, Products the product or shop name (three languages) |

| Run | Result |
|---|---|
| `flutter test` (before the placeholder correction) | 420 passed, 2 skipped (the live tests, which need a server) |
| Affected widget tests after it (navigation, control center, catalog, product, app) | 112 passed, including 3 new placeholder tests |
| `flutter analyze`, `git diff --check` | Clean |
| `test/live_ui_test.dart` on a disposable server | Passed |
| `integration_test/admin_navigation_emulator_test.dart`, `Medium_Phone_API_37.0s`: every Super Admin section and an Admin with two permissions | Passed in English, Kurdish Sorani and Arabic (before the placeholder correction, not repeated) |

The new widget tests cover three Admin permission sets and a 320 x 568 screen at double text size in the three languages.

**Limitations.** The six older emulator tests whose navigation steps were updated (`admin`, `catalog`, `crossrole_i18n`, `custom`, `marketplace` helpers, `orders`) were only analyzed, not run. Some filter chips need a sideways swipe. Menu groups do not collapse. The new Kurdish and Arabic labels need a native speaker's review. No physical device or iOS; the wide side menu was checked in widget tests only. Still inaccurate and not changed: the "Name, email or phone" placeholder on the application, shop and audit searches (phone is not searched) and on the public shop directory (it searches the shop's name, description and biography).

## Phase 11.2: Delivery backend foundation (14 December 2026)

Focused runs only; the full Django and Flutter suites, the live workflows and the emulator were not run. No Flutter file changed. Test databases and temporary media folders throughout.

| Run | Result | Code |
|---|---|---|
| `deliveries`, `orders`, `customorders`, `marketplace.test_admin`, `messaging.test_lock_audit`, `accounts.test_artisan_migration` | 362 of 362 | Final |
| `accounts`, `orders`, `customorders`, `messaging.test_lock_audit`, `messaging.test_concurrency`, `artisans.test_shop` | 500 of 501; the failure was the lock audit (below) | Before the last edits |
| `e2e/integrity.sql` on a freshly migrated copy of the database backup | 29 of 29; the three Super Admin probes refused | Final migrations |
| `manage.py check`, `makemigrations --check`, `git diff --check` | Clean | Final |

`accounts` (apart from the migration test), `messaging.test_concurrency` and `artisans.test_shop` passed only on the earlier code. The last edits added a profile guard and a supported-disclosure constraint, showed revoked custody to the Super Admin and updated the lock audit.

**Lock audit.** `test_lock_audit.py` lists every trigger that locks rows. It now declares the offer guard's two shared locks and asserts that the order is locked before the account. The account trigger writes only delivery rows and changes no key column; the attempt guard and the deferred check only read. Django's foreign keys are deferred, so they lock at commit. Deterministic races cover offer and revocation in both orders (with and without the service's locks), acceptance and revocation in both orders, collection before revocation, and availability and role removal in both orders. Revocation before a collection is covered only by the trigger rules. This is not proof that deadlocks cannot occur. Two safeguards were removed on purpose (the guard's account lock, the revocation trigger) and their tests failed.

**Migration rehearsal** on a restored copy of the verified backup, repeated on the final migrations: forward 53 to 55 with every earlier row and column unchanged (new: two columns, three empty tables, and Django's content types and permissions); constraints 264 to 296, triggers 18 to 28, indexes 186 to 199, functions 15 to 24. Reversed: triggers, indexes and functions identical to before; constraints equal apart from how PostgreSQL prints a restored one (the real database already prints the form the reversal leaves). Forward again: identical. Reversal was refused with a driver profile, a disclosed order or a lost order present.

**Real database:** not migrated. A read-only snapshot afterwards matched the one before (53 migrations, table hashes, schema, media).

### Stage 11.2 corrections (14 December 2026)

- **`e2e/integrity.sql` printed row contents** when the database refused the Super Admin probes. It now sets `VERBOSITY terse` and `log_error_verbosity = terse`. On a disposable database with synthetic accounts: the old script printed one row with a hash, the new one none; the 29 check results are identical (29 PASS), planted faults still FAIL, and the three probes are still refused. The server-log setting was checked in a throwaway PostgreSQL container.
- **Revocation before collection:** with and without the services' locks, a collection waiting behind a revocation is refused, and a restored Driver cannot collect. Fails without the revocation trigger.
- **`lost` stock:** held, released and consumed orders cannot become `lost`, no order is born `lost`, a written-off order cannot be settled or cancelled back into stock. Fails without the database check. No bypass found.
- `deliveries` 48 of 48. The revocation trigger had not changed since the earlier account and messaging lock runs, so they were not repeated; nor was the 362-test run.

### Stage 11.2 real-database migration and approval (14 December 2026)

Approved by the owner. `orders` 0006 and `deliveries` 0001 applied to the development database: 53 to 55 migrations.

- **Before:** the earlier backup restored (4 accounts, 11 audit entries, 53 migrations); a fresh verified backup was taken; the plan listed only the two migrations.
- **Data:** every earlier row unchanged, compared on the columns that existed. Added: two columns with blank defaults, three empty tables, and Django's 12 permissions and 3 content types.
- **Media:** 6 public and 1 private files, identical names, sizes and contents.
- **Schema:** constraints 264 to 296, triggers 18 to 28, indexes 186 to 199, functions 15 to 24, the same definitions as the rehearsal (apart from how PostgreSQL prints a restored copy).
- **Checks:** one Super Admin; no disclosed order, stored actor role, `lost` order or delivery record; `check` and `makemigrations --check` clean; the 29 read-only integrity checks pass. The probes that attempt changes were not run against the real database, and no test was.

**Credential exposure, recorded.** Before its correction, `e2e/integrity.sql`, run on a restored copy of real data, printed the Super Admin's account row, including part of the password hash (PostgreSQL cuts long values). It reached the database container's log and a local work-session record, both outside the repository; no project file or commit holds it. The log from 9 December 16:21 to 11 December 08:36 UTC could not be read, so copies from earlier runs cannot be ruled out. The owner chose to leave the password, the record, the container and the server's logging unchanged. Terse server-wide error logging remains an open follow-up: until then, a constraint failure on a restored copy of real data logs the failing row.

## Phase 11.3: Driver assignment and notifications (14 December 2026)

Focused runs on disposable test databases with synthetic accounts and temporary media. The full Django and Flutter suites, live workflows and the emulator were not run; no Flutter file changed. No migration at that point; the [corrections](#stage-113-corrections-14-december-2026) added `accounts` 0011.

| Run | Result |
|---|---|
| `deliveries`, `orders`, `customorders`, `notifications`, `messaging` (lock audit, notices, API), `artisans.tests`, `marketplace.test_admin`, `dastkar.tests` | 606 of 607; the failure was the lock audit's list of order-locking services, not yet naming the three new ones |
| `messaging.test_lock_audit` and `deliveries.test_integration`, after declaring them and adding a lock-order test | 28 of 28 |
| `messaging.test_concurrency` and `deliveries.test_assignment_races`, after adding the commit-time refusal test | 47 of 47 |
| `manage.py check`, `makemigrations --check`, `git diff --check` | Clean |

`deliveries` now holds 104 tests, 56 of them new: 21 assignment and Driver actions, 17 races and commit-time refusal, 12 order integration and disclosure, 6 notices. Production code did not change after the first run started.

**Races** (the second transaction is seen waiting on a lock): two offers for one order; two orders of a shop for one Driver; the fifth outstanding offer; two acceptances at four deliveries; acceptance against withdrawal and against cancellation; offer against cancellation; offer, acceptance and cancellation against revocation. Both orders except the two limit races.

**Safeguards removed on purpose, each caught:** without the Driver's account lock in cancellation, cancellation and revocation deadlock; without the profile lock, the offer races do not serialise; without closing attempts on cancellation, nine tests fail. This is not proof that no other deadlock exists.

**Existing tests changed:** the notice inventory lists the six new kinds and the new producer; the lock audit names the three new order locks; the messaging invariant walk stays on its two audiences.

**Real database:** untouched; rows, schema and media match the state after the Stage 11.2 migration.

### Stage 11.3 corrections (14 December 2026)

Super Admin offers and withdrawals are audited and told to the shop; a Driver cannot clear the work phone while holding accepted or collected work. One migration, `accounts` 0011 (the two audit actions): it changes no table (`sqlmigrate` is a no-op) and was not applied to the real database.

| Run | Result |
|---|---|
| `deliveries.test_corrections`, `test_api`, `test_assignment`, `test_assignment_races`, `notifications.tests.ClassificationTests`, `marketplace.test_security`, `accounts.test_artisan_migration` | 91 of 91 |
| `manage.py check`, `makemigrations --check`, `git diff --check` | Clean |

Six of the ten new tests failed before the change and drove it; four confirm existing behaviour (consent renewal, clearing after a release, clearing before an acceptance, closed, vacation and restricted shops). Together they cover the audit entry and shop notice, repeats and refusals writing nothing, a failed audit or notice rolling back the change, acceptance against clearing the phone in both orders, and offers and acceptance for closed, vacation and restricted shops (no change was needed there). `notifications.tests` and `deliveries.test_concurrency.ProfileRaceTests` then passed too, 39 of 39. The regression suites were not repeated.

### Stage 11.3 real-database migration and approval (14 December 2026)

Approved by the owner. `accounts` 0011 applied to the development database: 55 to 56 migrations.

- **Before:** a fresh verified backup (`dastkar-20261214-165907.dump`, 4 accounts, 11 audit entries, 55 migrations), kept outside the repository with the earlier ones; the plan listed only this migration, whose SQL is empty.
- **After:** one row added to `django_migrations` and no other row changed; constraints (296), triggers (28), indexes (199) and functions (24) identical; 6 public and 1 private media files identical; one Super Admin; no delivery record, profile or pickup point; `check` and `makemigrations --check` clean. No test ran against the real database.

## Phase 11.4: Delivery fulfilment and exceptional resolution (14 December 2026)

Focused runs on disposable test databases with synthetic accounts and temporary media. The full Django and Flutter suites, live workflows and the emulator were not run; no Flutter file changed. One state-only migration, `accounts` 0012, not applied to the real database.

| Run | Result |
|---|---|
| `deliveries`, `orders`, `customorders`, `notifications`, `messaging` (lock audit, concurrency, notices), `accounts` (users, RBAC, Super Admin), `marketplace` (admin, security), `dastkar.tests`, `artisans.tests`, on the final code | 719 of 719 |
| `e2e/integrity.sql` on a synthetic database | 35 of 35 (six new delivery checks); the three probes refused, no row contents in the output |
| `manage.py check`, `makemigrations --check`, `git diff --check` | Clean |

`deliveries` now holds 161 tests, 47 of them new: 25 on behaviour (one added after that run, for a Driver who is also an Artisan, and run on its own), 22 races. The integrity checks also run inside a test after delivered, written-off and offered orders, and two planted faults are caught. The orders and custom-order random walks now count written-off units.

**Races** (the second transaction is seen waiting): collection against cancellation, revocation and shop suspension; two completions; delivery against write-off and against return; a recorded delivery against the Driver's; write-off against cancellation; suspension during delivery; a new offer against the shop completing returned goods; revocation against delivery, write-off, recorded delivery, return, failure report.

**Safeguards removed on purpose:** without the account locks in the resolutions, three revocation races deadlock; without the order lock, a race deadlocks; a collection that writes the order before the attempt is refused. This is not proof that no other deadlock exists.

**Real database:** untouched; rows, schema and media match the state after `accounts` 0011.

### Stage 11.4 corrections (14 December 2026)

- **Simultaneous revocation:** two Artisan-Drivers carrying each other's parcels, revoked at once, deadlocked in both variants tried (two suspensions; a role removal with a deletion). Cause: each change held its account `FOR UPDATE`, and at commit the foreign key of the notice to the other needed it. `change_account` now locks `FOR NO KEY UPDATE`; both commit, each with one audit entry and one notice per person, custody frozen and stock reserved. With the old lock the two tests fail again. A request that also changes both emails still deadlocks: tested, one change is aborted whole. This is not a claim of freedom from deadlocks.
- **Customer notices:** interruption (only after collection, once), return (shop's or Super Admin's), and `order_out` again on collection after a return. `GET orders/<id>/delivery/` now says `interrupted` after a revocation.
- **Run after the change:** `accounts`, `deliveries`, `notifications`, `messaging` (concurrency, lock audit, API), `customorders` (concurrency, conversion), `orders` (checkout, fulfilment, payments, administration), `artisans.tests`, `marketplace` (admin, security): 743 of 743. `check`, `makemigrations --check` and `git diff --check` clean. The other modules of the 719-test run do not change accounts and were not repeated.

### Stage 11.4 authentication check (14 December 2026)

- **Sign-in against suspension: reproduced, fixed.** A sign-in that had passed its password check, or ran while a suspension was uncommitted, kept a refresh token that answered `200` after reactivation (suspension, deactivation; deletion also left the row, though it cannot be reactivated). Older than Phase 11. Cause: the library checks the account, then stores the token with no lock. `LoginSerializer.get_token` now locks the account and reads it again; registration uses it too. The three race tests failed before and pass after.
- **Access tokens after reactivation:** left open in this check, then closed the same day at the owner's direction (below).
- **Email or phone deadlock:** the API answers `503 service_unavailable`, not `500`; the refused change leaves nothing, and the same request then succeeds once. Its log line says the database could not be reached, which is imprecise for a deadlock.
- **Runs:** `accounts` 153 (152 passed and the 1 expected failure; 5 new sign-in tests); `artisans.tests` and `marketplace.test_security`, which also sign in, 80 of 80; the cross-revocation races 4 of 4 (1 new). The 743-test run was not repeated: nothing outside sign-in and registration changed.

### Stage 11.4 permanent session invalidation (14 December 2026)

Directed by the owner: reactivating an account must never restore a session ended by suspension or deactivation.

- **How:** `User.auth_version` (`accounts` 0013). A database trigger raises it whenever an account stops being active, on any path, and never lowers it. Every access and refresh token carries it; authentication and refresh refuse a missing or different value. It reads the account already loaded: no extra query, and no audit-log lookup. Super Admin password recovery raises it too.
- **Legacy sessions:** tokens without the claim are refused, so after the migration everyone signs in again. The app needs no change: on `401 token_not_valid` it tries a refresh, is refused and returns to sign-in (read in the code, not run).
- **Tests:** `accounts` 163 of 163; the earlier expected failure now passes. The full backend suite then ran because every authenticated request goes through the changed class and 13 test files build tokens differently: 1138 of 1141. The three others reused a session from before a suspension or deactivation and were now refused, as intended; each now signs in again, and their modules passed, 149 of 149. No product code changed after the full run. With the access check removed, or the trigger not counting, the new tests fail.
- **Migration rehearsal** on a synthetic database with accounts in every status: forward, back to `accounts` 0011 and forward again with account rows unchanged; triggers 28 to 29 and functions 24 to 25; the same definitions the second time; no version changed by migrating. Reversal is refused once a session has been ended, because the earlier code would accept those tokens again.
- **Not run:** the HTTP end-to-end scripts, Flutter tests and the emulator.

### Stage 11.4 real-database migration and approval (14 December 2026)

Approved by the owner. `accounts` 0012 and 0013 applied to the development database: 56 to 58 migrations.

- **Stored refresh tokens** (checked first, on a throwaway database): the copy stored at sign-in has no version claim and is refused both as a refresh and as an access token; a rotated token's copy is the issued token, and is refused once the account's sessions are ended. The application reads these rows only to revoke them; no token-verify route or Django admin exists.
- **Before:** a fresh verified backup (`dastkar-20261214-204749.dump`, 4 accounts, 11 audit entries, 56 migrations), kept outside the repository with the earlier ones; no server running and no other connection; the plan listed only these two migrations.
- **After:** of 46 tables only `accounts_user` (the new column) and `django_migrations` differ; a hash of the account rows over the earlier columns is unchanged; every version is 0; one check constraint, one trigger and one function added (297, 29, 25), with the definitions rehearsed; indexes identical (199); 6 public and 1 private media files identical; one Super Admin; token tables unchanged, so no session was issued; `check` and `makemigrations --check` clean. No test ran against the real database. That legacy tokens are refused rests on the tests: none was issued from real accounts.

## Phase 11.5: Delivery screens (15 December 2026)

Flutter only; no backend file changed. Fake-server widget tests, one Android emulator smoke test against a guarded disposable database, and no test on the real database.

| Run | Result |
|---|---|
| `flutter analyze` | Clean |
| `flutter test`, every test file but the two `live_*` ones (22 files) | 446 of 446 (before the final-review correction below) |
| `integration_test/delivery_emulator_test.dart` on the emulator, English with Arabic screens | Passed on the fifth run |

The earlier device runs: two failed on the test's own setup (checkout opened without the cart; the test shop offered no delivery), one passed before the wording fixes below, and one hit the disposable server's sign-up limit. After the passing run, an Arabic comma in English address lines was fixed (widget-tested; the screenshots predate it). `notifications_emulator_test.dart` was updated for the new notice sides and analyzed, not run.

`delivery_test.dart` holds 22 new tests: the recipient only from collection and gone after withdrawal or a refused role, exact cash and none when prepaid, a lost failure report not counted twice, work-phone consent, server actions only, offer attempt numbers, the write-off consequences and reason, the Customer's contact removed, the Driver notice tab, one refresh then sign-out for an ended session, and Arabic and Kurdish at 320 wide without overflow. With the private-data drop or the disclosure placement removed on purpose, tests fail.

**Device test:** checkout with the disclosure, work phone and availability, pickup point, offer, notice to delivery, accept, ready, collect, failed try, the Customer's view, cash delivery, a second order written off by the Super Admin (its data set up through the API), the audit entry, and the Driver's screens in Arabic. Not driven on the device: the rest of the actions, custom orders, a prepaid delivery and Kurdish. Screenshots showed three wording faults the tests had passed (the Super Admin's reason labelled as shown to the Customer, "Payment: Payment:" in the audit entry, a bare "Yes" on the write-off button); all fixed and the run repeated.

The Django suite, the live Flutter tests and the live API scripts were not run (Stage 11.6). Kurdish and Arabic wording is a draft.

### Stage 11.5 approval and final review (15 December 2026)

Approved by the owner. The final review of the changed files found one more wording fault: the audit log described a recorded cash delivery as "paid (simulated)". Fixed (it now reads as paid in cash, from the entry's cash amount), with a misplaced code comment; `delivery_test.dart` (22 of 22) and `flutter analyze` were rerun, the full suite and the emulator were not. Real database, read only: 58 migrations, schema, rows and media as after `accounts` 0013 when compared on the same columns; no sign-in since that migration.

## Phase 11.6: Final integration and security review (15 December 2026)

An independent review of Phase 11 at `64f6f92`, with corrections. Five read-only review agents each took one area (backend integrity; authentication, authorization and privacy; Flutter state and privacy; notifications and localization; tests and documents); one writer made every correction. Disposable databases, synthetic accounts and scratch media only; the real database was only read.

**Assessment.** No critical or high finding and no open medium finding. Approved by the owner on 15 December 2026, with the final focused correction below, which closes Phase 11. Not a claim of production readiness or of freedom from deadlocks.

### Findings

| # | Severity | Finding | Result |
|---|---|---|---|
| 1 | Medium | The Driver delivery screen and the shop's section kept recipient, pickup, phone and Driver contact indefinitely while reads failed or were skipped (reproduced: still shown after ten minutes) | Fixed: hidden after 90 seconds without a successful read, by timer and by clock on resume, with a retry |
| 2 | Medium | An open dialog stopped the delivery reads, so private data stayed behind it | Fixed: reads continue |
| 3 | Medium | The Sorani disclosure of what a Driver sees dropped "the package" | Fixed (draft wording) |
| 4 | Low | `search=%00` in the Driver directory (and the product and shop searches) answered `500` | Fixed: `400 invalid_characters` |
| 5 | Low | A shop could not tell that a Driver was removed after a failed try | Fixed: `revoked` on the attempt (no migration) |
| 6 | Low | Driver list: retry asked for the next page; the in-hand count crossed tabs; a retry button and an old error outlived a closed delivery | Fixed |
| 7 | Low | The shop's order header and buttons did not follow its delivery section | Fixed |
| 8 | Low | The Super Admin was told to confirm a return they usually cannot | Fixed |
| 9 | Low | Names inside left-to-right isolates; the third notification tab cut "Customer" at 320 px (reproduced with the real font); a recipient's phone read `9647…+` in right-to-left; Arabic and Sorani wording | Fixed |
| 10 | Low | Stale statements in six documents; missing tests (forged ids on money and recipient steps, stale attempts, custom-order write-off, boundaries) and no HTTP-level delivery coverage | Fixed: documents corrected, 7 backend tests, `e2e/deliveries_e2e.py`, device journeys |
| 11 | Low | A regression of my own, found by the final check: the dialog fix dropped the clock check on resume from the shop section and the Customer's card, leaving the 90-second timer alone | Fixed, with a test for each screen that fails without it |

Decided afterwards (see "Final focused correction" below): the failed-try limit is built; the two database checks go to Phase 13; the in-flight boundary stays; the prepaid replay difference is accepted; disclosure `v1` stays. The Driver's list response carries the recipient of a collected parcel (held in memory, never shown). Follow-ups outside Phase 11: a surrogate field name, the NUL fault in other filters (not verified), the seller wording, the order list retry.

### Tests

| Run | Result |
|---|---|
| Django, full suite, at `64f6f92` | 1,141 of 1,141 (48 minutes, machine busy) |
| Flutter, at `64f6f92`: analyzer, then the whole suite | clean; 446 passed, 2 skipped (the live tests) |
| Django after the corrections: `deliveries`, `marketplace`, `artisans`, `orders` (every module that uses the changed code) | 500 of 501; the failure was a test listing the attempt's exact keys, updated for `revoked`, then its class 11 of 11 |
| Flutter after the corrections: analyzer, then the whole suite | clean; 462 passed, 2 skipped (460 before the last fix below; that fix is covered by widget tests, the emulator was not rerun after it) |
| Django `dastkar` package (the shared search function) | 24 of 24 |
| The two live Flutter tests on a disposable server | 2 of 2 |
| Live scripts on one fresh disposable database (`security` 314, `orders` 188, `custom` 95, `messaging` 46, `notifications` 37, `pagination` 24, `deliveries` 172) | 876 of 876; no traceback or `500` in any server log |
| `e2e/integrity.sql` on that database (2 written-off orders, 15 delivered, 25 attempts) | 35 of 35, the six delivery checks included; the three probes refused, no row content in the output or the server log |
| Emulator, smoke test (English with Arabic screens), on the final code | passed three times; one further run timed out after its first five screenshots (environment, below) and the rerun passed |
| Emulator, journeys test: English once (before the phone display fix), Sorani twice (after it) | passed |
| Emulator, `notifications_emulator_test.dart` and `messaging_emulator_test.dart` (English), after the notice refactor | passed |

The Django suite was **not** rerun in full after the corrections. The other modules (`accounts`, `catalog`, `customorders`, `messaging`, `notifications`) were searched: none uses `search_q`, `fold` or `attempt_data`, and the `dastkar` package that holds the shared function was run. The final state is therefore verified by the lists above, not by one green full run.

Classification of what failed on the way. **Production defects:** the findings above. **Environment:** Docker and the emulator stopped by two machine restarts, interrupting runs that were redone; the emulator screen asleep, which turned the screenshots of three device runs black (the tests passed; repeated with the screen held awake and inspected); the register limit of a reused server. **Undetermined:** one smoke run, right after a cold boot, hung after the notice tap and timed out after 15 minutes with no failed assertion; four other runs of the same code passed, including the rerun on the warm emulator, and the cause was not found. **Test defects:** the `orders` script reused a token from before a suspension (permanent invalidation now ends it; the script signs in again and asserts the old token is dead); the first `deliveries` script run used a wrong endpoint and a wrong expectation for an enormous cash amount (`409`, not `400`); running the scripts twice on one database fails checks that expect a fresh one. None was a production fault.

The deterministic races (assignment, acceptance, withdrawal, cancellation, collection, revocation, delivery, return, write-off), `CrossRevocationRaces` with the controlled `503`, the lock audit and the session tests are part of the full Django run; no general freedom from deadlocks is claimed.

### Emulator (`Medium_Phone_API_37.0s`, disposable server)

Device runs, as distinct from the widget tests: the smoke test (checkout with the disclosure, work phone, offer, accept, ready, collect, failed try, the Customer's view, cash delivery, a write-off, the audit entry, Arabic screens) and the journeys test, in English and in Sorani: the Super Admin's offer, decline, give back, withdraw, a failed try, return and collection again, a prepaid delivery, a custom order accepted in the app and delivered, a recorded delivery with exact cash, an account suspended while its delivery is open (the app returns to Welcome with the session-ended notice; reactivating revives nothing; signing in again works and the work is blocked), and a Driver role removed while the goods are on screen (the recipient and the Deliveries section go). Screenshots were inspected one by one, with the screen held awake: the checkout shows the disclosure above "Place order", the shop's order shows the recipient's phone as `+9647501112233` in Sorani, and the ended session, the blocked custody and the removed role read correctly. Arabic was driven for the Driver's screens only. Notification routing and messaging were re-run on the device.

### Limits of this review

Reading and tests only for Kurdish and Arabic wording: no native speaker. No physical device. The in-flight boundary and the documented limits are unchanged. Offers still never expire (decided).

### Final focused correction (15 December 2026)

**Failed-try limit.** At most 20 reports per attempt, read under the attempt's lock, so there is no migration. The 21st answers `409 failure_limit` (translated in the three languages) before anything is written: no event, no notice, no change. A repeat of the last report still answers `200`; `fail` leaves the Driver's `actions` at the limit; delivering, a verified return and the Super Admin's recorded delivery and write-off still work; a new attempt counts from zero.

| Run | Result |
|---|---|
| New backend tests: the 21st refused without a trace, repeats, delivery, return then a new attempt, the Super Admin's two resolutions, two reports of one try at 20 | 6 of 6 (the test of the 21st report failed before the rule; the rest pin behaviour that must not change) |
| New app tests: the refusal explained in words and no retry offered, the report button gone, the message in every language | 3 of 3 (they could not compile before the message existed; the hidden button follows the server's `actions` and needed no app change) |
| `deliveries.test_fulfillment`, `test_fulfillment_races`, `test_assignment` (the failure step, the attempt's `actions`, the exact-keys test); `check`; `makemigrations --check` | 85 of 85; clean; no migration |
| Flutter `delivery_test`, `app_test`, `api_test`; analyzer | 86 of 86; clean |

The full Django and Flutter suites, the 876 live checks and the device journeys were not repeated: the correction touches the failure step, the attempt's `actions` and one refusal message. Their results above stand for the code they ran on.

**Which results are before and after what.** The emulator runs preceded the restored clock check on the shop section and the Customer's card, and the failed-try limit; the device did not run after them. Those two are verified by widget tests only (462 passed before the limit; the delivery, app and api files 86 passed after it). The smoke-test timeout stays **undetermined**: not shown to be an environment fault.

**Disclosure `v1`.** English: the offered Driver sees city and district; after collecting, also name, phone and street. The original Sorani named all five items, so what is shared was disclosed; it blurred when ("after receiving", with nothing said to be received) and lacked a particle in its first clause. The corrected Sorani restores the English and Arabic meaning (after receiving the package) and changes no policy, so `v1` stays. No real order has a recorded disclosure (one order, no delivery attempt), so no existing order is affected; the version records that the approved notice was shown, not its wording in a language. The wording still needs a native speaker.

**Decisions recorded.** Two database checks against raw SQL go to Phase 13; the approved in-flight boundary is kept; the prepaid replay answering `409` instead of `400` is accepted; the surrogate field name, the NUL in other filters (not verified), the order list retry and the seller wording are follow-up obligations; native-speaker review and physical devices remain required.

### Closure (15 December 2026)

Stage 11.6 and Phase 11 approved by the owner and committed. What each result covers: the full Django suite (1,141) and the full Flutter suite (446 passed, 2 skipped) ran at `64f6f92`, before the corrections; after them the Flutter suite ran in full once (462), then only targeted runs (backend 500 of 501 with a test defect fixed, `dastkar` 24, 85 for the failure step, Flutter 86), the 876 live checks, the integrity checks and the device journeys. The emulator covered the smoke test, the journeys (English once, Sorani twice), notifications and messaging; it did not run after the restored clock check or the failed-try limit, which rest on widget and backend tests. The smoke-test timeout is undetermined. Deferred and required: native-speaker review of the Kurdish and Arabic wording; physical Android and iOS devices; the Phase 13 list, including two database checks against raw SQL; the follow-up obligations recorded above.


## Phase 12.2: Reviews backend and API (15 December 2026)

Status: **complete, technically accepted and owner-approved (15 December 2026); `reviews` 0001 applied to the real development database the same day ([below](#stage-122-real-database-migration-15-december-2026)); committed and pushed to `main`.** Architecture and rules: [docs/artisans.md](artisans.md#reviews-phase-12). All mutating checks ran on throwaway databases (`dastkar_demo_rev`, `dastkar_demo_probe`, `dastkar_demo_rehearse`, the Django test database), each behind `backend/e2e/require_disposable.py`, with throwaway media folders. They were dropped and the folders removed afterwards. The real database and the real media folders were not touched (the verified backup `dastkar-20261215-164014.dump`, 4 accounts, 11 audit entries, 58 migrations, was only read).

| Check | Result |
|---|---|
| `manage.py check`; `makemigrations --check --dry-run` | no issues; no changes |
| `manage.py test reviews` (final production code) | **124 of 124**: `test_database` 28, `test_services` 35, `test_api` 24, `test_ratings` 13, `test_concurrency` 9, `test_lock_audit` 6, `test_paths` 5, `test_text` 4. One test was added afterwards at the migration checkpoint (125 in all; only `test_database`, 29 of 29, ran after that, so the 125 were not run together) |
| Focused regression, `reviews marketplace orders customorders notifications deliveries messaging artisans dastkar` | 1,075 tests, **3 failures**, all test expectations and none a product defect: the shop's product list now carries `rating` (`artisans.test_products`, the field set widened); a `delivered` order moved to `lost` is now refused first by the delivered guard (`deliveries.tests.LostStockTests`, "already consumed": the expected message is now "stays delivered", the refusal itself is unchanged); and one of my own concurrency tests used a rating equal to the stored one, which is a legitimate no-op. After the corrections: those groups 19 of 19, then `reviews` 124 of 124 and `marketplace.tests artisans.test_products deliveries.tests` 92 of 92. The other 1,072 tests of the big run passed before those edits; the whole 1,075 were not run again together. |
| `manage.py test accounts catalog reviews.test_api`, run alone after the final edit to `reviews/inputs.py` (the identifier pattern now ends in `\Z`) | **227 of 227**. They were not in the first run; the URL configuration and the throttle rates they could depend on changed |
| `orders_e2e.py`, `deliveries_e2e.py`, `custom_e2e.py` (one fresh disposable server each, run one after the other) | **181 of 181**, **172 of 172**, **95 of 95**: the order, delivery (Driver, recorded delivery and write-off included) and custom-order workflows, with the delivered guard and the new order-line keys in place |
| `e2e/reviews_e2e.py` (new), live server on port 8001 over a disposable database | **58 of 58** |
| `e2e/security_e2e.py` after the change (two checks added, `sort=rating` now valid) | **316 of 316** (the server was restarted first: a previous script had used up its per-process registration limit) |
| `e2e/integrity.sql` with the new review checks, same database | **41 PASS, 0 FAIL**; the three protection statements at its end were refused |

Not run: the Flutter suites and the emulator (no Flutter code changed).

### What the tests cover

- **Database** (`test_database`): hostile SQL against forged purchase relationships (another Customer's purchase, another product, a missing line, an undelivered order, the shop owner, a delivery time that is not the event's or has no event), a review that does not start clean, rating and body limits, hide fields that disagree, epoch checks, frozen identity, versions that do not rise by one, edits that do not record when or spend one edit, withdrawal and republication rules, hidden-content freeze, a restore that tries to clear a withdrawal, deletion, renewal with forged starts and sources (another Customer, another product, an undelivered purchase, no source), repeated resets and decreases, and the delivered-terminal guard (including a change of status together with the stock state); with the legitimate operation beside each refusal.
- **Services** (`test_services`, `test_paths`): eligibility, quantities, repeat purchases, the latest-line choice with the line-id tie-break, a frozen anchor, the 90-day boundary to the microsecond, replays and conflicts, the edit window to the microsecond, the cap, withdrawal outside the window, stale versions, hidden and withdrawn states, and renewal (the same delivery, ties, overlap, future delivery, no accumulation, with a republication, a late-committed delivery); Driver delivery, a recorded delivery and shop delivery qualify; a write-off, a failed delivery and a pending order do not.
- **API** (`test_api`): authorization, private payloads, public payload allowlist, identical and conflicting creation, strict versions, indistinguishable 404s, the order detail, and the malformed-input matrix (NUL, lone surrogates, invalid UTF-8, bidi and control characters, wrong types, unknown and unsafe field names, 100,000 characters, 40,000-byte bodies, a declared and a missing length, deep nesting, malformed references and parameters).
- **Concurrency** (`test_concurrency`, real PostgreSQL connections, a transaction held inside its locks until the competitor is reported blocked): simultaneous identical and different creations, creation against a suspension in both lock orders, mutation against a suspension in both orders, two edits with one version, edit against withdrawal in both orders, a delivery completing before and after the window was read, and four edits at once. Each finished with the expected outcome, no lost update, no extra row and no extra vote.
- **Lock audit** (`test_lock_audit`): the SQL of the real services equals `services.LOCKS` (creation: `accounts_user` `FOR SHARE`; edit, withdraw, republish: `accounts_user` shared, then `reviews_review` `FOR UPDATE`), a refused mutation took the same locks and wrote nothing, no review service locked an order, order line or event, shop, product or category, and no read locks anything. This is evidence from tests, not a proof of freedom from deadlocks.
- **Aggregates** (`test_ratings`): ordering by exact average, then count, then newest, unrated last; stable pages; the exact minimum filter; one-decimal half-up display from the exact value (4.25 shows 4.3); withdrawn and hidden reviews, non-public products and counts under joins; a query count that is the same for three products as for ten, and the same for one review as for five.
- **Text policy** (`test_text`): parity with the messaging policy on a corpus, and its own rules.

### Migration rehearsal (`dastkar_demo_rehearse`, a restored copy of the verified backup)

1. `migrate`: `reviews.0001` applied; the restored copy first held 4 accounts, 1 order and 58 migrations.
2. 43 of the 45 pre-existing tables (every business table) have the same row hash before and after (`django_migrations` excluded); the two that differ are Django's own, `auth_permission` (168 to 172 rows) and `django_content_type` (41 to 42). `reviews_review` is new. `sqlmigrate` shows 145 lines with three triggers.
3. A review was created through the service in the copy (synthetic shop, product and delivered order).
4. `migrate reviews zero` with that review present: **refused** (`reviews 0001 cannot be reversed: reviews exist`); the table, its one row, both triggers, both functions and the migration record were all still there.
5. In the disposable copy only: the no-delete trigger was dropped, the synthetic row removed and the trigger recreated (a first reversal attempt failed because the migration's own `DROP TRIGGER` found it missing, which is why the documentation says to recreate it). Reversal then succeeded and left no table, trigger or function; forward migration again re-created all of them. The same reverse and forward was also run on the empty `dastkar_demo_rev` before the live checks.

### Performance (`e2e/perf_probe.py`, extended; one machine, in-process, 15,000 products of which 12,744 published; 10,000 reviews on 6,910 products by 100 Customers; the second run, 7 repetitions each, median ms)

| Request | Queries | No reviews | 10,000 reviews |
|---|---|---|---|
| list, newest (rating shown) | 3 | 132 | 130 |
| list, `sort=rating` | 3 | 142 | 162 |
| list, `sort=rating`, page 20 of 20 | 3 | 147 | 167 |
| list, `min_rating=4` | 3 | 13 (nothing matches) | 88 |
| `min_rating=4` + `sort=rating` + search | 3 | 48 | 217 |
| shop products (rating shown) | 4 | 16 | 15 |
| product detail with its distribution (5 reviews) | 8 | | 15 |
| public review list (5 reviews), page 2 of size 2 | 3 | | 7 |
| the author's 100 reviews / pending list | 4 / 1 | | 25 / 11 |

The first run gave the same figures within a few milliseconds. The earlier documented 131 ms for the public list at the same size (Phase 7) is on a different day and state, so it is a reference, not a baseline: the annotation is in every list from now on, so the probe cannot show its cost against the old code. The rating annotation is two correlated subqueries per row over the partial index; a stored aggregate was not introduced and is not justified by these figures.

### Environment failures during this stage (not product defects)

The first focused run was started twice by mistake and the two copies deadlocked on one test database; both were stopped and the run repeated once. The first `security_e2e.py` run got `429` on registration because the previous script had used the server's per-process limit; a restart fixed it (the same restart was used between the live workflow scripts). A first rehearsal reversal failed after the no-delete trigger was dropped by hand (see step 5). The first probe run answered `404` for a page that did not exist, a flaw of the probe, fixed. One shell removal inside a container command was refused by a safety check and changed nothing.

### Limits of this review

Not tested: a physical device or emulator (no Flutter change), a real PostgreSQL role with fewer rights, several server processes (throttle counters are per process), production request-size limits of a real web server, a delivery event committing in the middle of a rating query, and how a real web server treats a body without `Content-Length` (only an empty header was tried). The 30-day and 90-day windows are enforced by the services only, not by the database. A delivery event stamped before an edit but committed after it renews at the next change (accepted, documented). The `StrictSerializer` fault (R-19) remains for the older endpoints.

### Stage 12.2 real database migration (15 December 2026)

Authorized by the owner after technical acceptance of Stage 12.2; commit, push and Stage 12.3 were not part of this authorization (the commit and push followed on their own authorization). Only `reviews` 0001 was applied. Everything against the real database was read-only except the migration itself.

- **Before:** HEAD `bb4f0f6`, `main`, nothing staged, the 20 reported modified files plus the new `reviews` app and `reviews_e2e.py`, no dependency or migration file changed, no server, test process or rehearsal running. The container database and Django's `NAME` are both `dastkar`; 58 migrations applied; the one pending migration was `reviews.0001_reviews_foundation`.
- **Production code after the verification runs:** every production file was last modified at 15:39 to 15:43 on the day, before the first full runs, except `reviews/inputs.py` (16:58, the identifier pattern's end anchor changed from `$` to `\Z`). After that edit these ran: `accounts catalog reviews.test_api` 227 of 227, `orders_e2e.py` 181, `deliveries_e2e.py` 172, `custom_e2e.py` 95, and, at this checkpoint, `manage.py test reviews` 124 of 124. `reviews_e2e.py` (58) and `security_e2e.py` (316) ran before that one-pattern edit and were not repeated.
- **Independent coverage of the order and stock invariants.** The delivered guard now answers first when a *delivered* order is moved to `lost`, so that subtest of `LostStockTests` no longer reaches the older rule. On a disposable database, with the guard switched off inside a rolled-back transaction, the older rules still refused: a delivered order moved to `cancelled` with `lost` stock ("lost stock and a written-off delivery attempt go together"), and one moved to `cancelled` with its stock still `consumed` (`order_status_matches_stock`). A delivered order moved to `cancelled` with `released` stock was accepted by the old rules: only the services stopped that, and the new guard now does. The held and released cases of `LostStockTests` and `test_lost_stock_needs_a_written_off_attempt` keep covering the older rules for orders that are not delivered. To keep the delivered case under an automatic test as well, one test was added (`reviews.test_database.DeliveredTerminalTests`, 29 of 29 in the module): it switches the guard off for its own rolled-back transaction and expects both older refusals. This is a test-only change; no production file changed.
- **Backup:** `C:\Users\mahmo\DastkarBackups\dastkar-20261215-200427.dump` (270,920 bytes), verified by `scripts/backup-db.ps1` (restored into a network-less throwaway container: 4 accounts, 11 audit entries, 58 migrations). The earlier `dastkar-20261215-164014.dump` was kept. The media folders were not copied (this migration touches no product or picture row, and `media/` holds no file; `private_media/` holds one, unchanged).
- **Applied:** `manage.py migrate reviews`: `Applying reviews.0001_reviews_foundation... OK`. **58 to 59 migrations**, none pending (`migrate --plan`: no operations).
- **Preservation:** row count and an md5 of every row, per table, before and after (nothing printed from the rows): 43 of 45 existing tables identical. The two that differ are Django's own, `auth_permission` (168 to 172) and `django_content_type` (41 to 42), as in every earlier migration of a new app. The accounts (4, all active), the single Super Admin (the unique index `user_single_super_admin` still exists), the 11 audit entries, the one delivered paid order with its one item and five events, the stock (0 on hand, 0 reserved, 1 product) and the two media folders (a listing hash of names, sizes and times) are unchanged.
- **Objects created:** `reviews_review` (0 rows) with its primary key, three unique constraints (reference, one review per Customer and product, one review per purchase line), five foreign keys, seven named check constraints plus three of Django's own (positive integers), eleven indexes including the partial public index and the Customer index; the functions `reviews_guard` and `orders_delivered_terminal`; the triggers `reviews_review_insert_update`, `reviews_review_no_delete` and `orders_order_delivered_terminal`, all enabled. `orders_order` kept its five earlier triggers (`delivery_dispatch_guard`, `delivery_order_born_lost`, `delivery_order_changed`, `orders_order_disclosure_frozen`, `orders_order_frozen`).
- **Checks:** `manage.py check` no issues; `makemigrations --check --dry-run` no changes. No review, order, account or file was created in the real environment, and no mutating test touched it.
- **Not repeated:** the whole regression, which stays an obligation of Stage 12.6, and the Flutter suites. Nothing was reversed, restored, reset or removed on the real database.

## Phase 12.3: Customer review and rating screens (15 December 2026)

Flutter only. Technically accepted and owner-approved (18 December 2026); committed and pushed as `feat: add customer reviews and ratings experience` (this report was written before the commit, at HEAD `8abd982`). No backend production code, migration or real-database change: the real database stayed at 59 migrations with 0 reviews, and no real media folder was written.

| What ran | Result |
|---|---|
| `flutter analyze` (final code) | no issues |
| `flutter test test/reviews_test.dart` (the final file: data layer, store, product ratings, discovery, plurals, form, My Reviews, order buttons, accounts, three languages at 360 px and 1.6x text) | **54 of 54 passed**; one test was added at the final verification (below), **55 of 55 passed** |
| The whole Flutter suite, before `live_reviews_test.dart` was added | **519 passed, 2 skipped** (the two `live_*` files) |
| After that, only `reviews_test.dart` and `live_reviews_test.dart` (skipped without a server) were rerun; the whole suite was **not** rerun on the final test files | |
| `flutter test test/live_reviews_test.dart` against a disposable server (`dastkar_demo_lv`, port 8001, behind `scripts/demo-env.sh`) | **passed** (one test: not eligible and invalid rating refused; pending review of a delivered order; create, identical replay, `review_exists` with the author's summary; ratings, distribution and the public list without any name or email (the exact key set); My Reviews; sort and minimum rating with search; edit, identical edit (nothing spent), stale version `review_changed`; withdraw (rating no longer counts), a repeated withdraw refused, publish again using an edit; a second delivery renewing the window and three edits; order lines carrying `review`; another account getting 404 and empty lists; a guest reading the public list) |
| `integration_test/reviews_emulator_test.dart` on the Android emulator `Medium_Phone_API_37.0s` (debug build, `http://10.0.2.2:8001/api`, disposable database) in English, Kurdish and Arabic | **passed** on the final test file (2 min 45 s), and in two earlier full runs (5 min 34 s, 4 min 38 s) |

The emulator journey, per language, in the real app: the delivered order offers "Write a review"; the form (stars, text) publishes; the order shows the review; the product page shows the 4.0 average, the public review and "Verified buyer" and no name; My Reviews: edit (edits left 3 to 2); a stale version (the review changed through the API meanwhile) shows the conflict message and keeps the typed text; withdraw with its confirmation (the product's rating count is 0 on the server); publish again (the screen says no edits remain, as the server holds); another delivered order renews the window and the pull to refresh shows 3 edits left; the product list sorted by rating and filtered by a minimum rating leaves the unrated product out; another account's edit is refused with 404 and its lists are empty. A scan of the run's log found no overflow or layout error.

**What failed on the way, and why.** *Production defects found by tests, fixed:* the filter sheet dropped the minimum rating when reopened; the rating line overflowed the home carousel cards (four existing `marketplace_test` failures; the carousel is 30 px taller); the distribution overflowed by 13 px at 360 px and 1.6x text; the paged list never reloaded after a review change. *Test errors, fixed in the tests:* numbers in translated texts are bidirectionally isolated, so expectations use the isolated form; a snackbar test needed a Scaffold; an ambiguous button finder; the live test's first picture was too small for the server, one tuple comparison on lists, a validation-length body for the other account, search by a run's stamp so earlier data does not interfere; the emulator test's own steps (navigator lookup while a route covers the home screen, one edit fewer than assumed after a republish, a rating of 3 after the other session's change, a search of the run's stamp before sorting). *Environment:* the registration limit of the disposable server (10 an hour per process) meant a restart between runs; the emulator went offline once (restarted); one three-language run, started with screenshot capture on, stopped making progress in the Arabic pass and was ended by its 25 minute limit with no assertion failing (cause not established; the emulator stayed online); the final run, without screenshot capture, then passed.

**Visual inspection is outstanding.** **Screenshots: none kept.** `adb screencap` and the test binding's own screenshot both returned blank frames of the app (only the system navigation handle) while the emulator's home screen captured normally. Layout evidence is therefore the widget tests (three languages, 360 px, 1.6x text, no overflow) and the clean emulator log, not images.

**Not tested:** a physical device; the 30-day edit window and the 90-day review window actually closing, and a moderator's hiding, on a device or against the server (the widget tests use server answers that are faked; hiding needs Stage 12.4); a pending line whose product stopped being public, on a device; screen readers; the Kurdish and Arabic wording by a native speaker; the whole Flutter suite on the final test files; the backend suites (no backend change); the real database (untouched).

**Cleanup.** The disposable database `dastkar_demo_lv` was dropped (only `dastkar` remains, 59 migrations, 0 reviews), the server on port 8001 stopped, the temporary folder `dastkar-demo-lv` (45 test pictures) removed, the temporary Gradle memory setting removed, the emulator stopped, the screen stay-awake setting returned. Nothing was staged, committed or pushed.

### Stage 12.3 final verification (18 December 2026)

- **Git and files:** HEAD and the actual remote `main` (`git ls-remote`) both `8abd982fcd73a9d2a24c8159bf7820dd3473e44c`; the working tree held exactly the 23 reported files (16 modified: nine Flutter files and seven documents; 7 new Flutter files: four in `lib/`, two tests and the emulator test); nothing staged. No backend, migration, dependency (`pubspec`), Android or other configuration file changed; the tracked sensitive-file check lists only `backend/.env.example` and `backend/e2e/integrity.sql`.
- **Real database:** Docker Desktop had stopped (a restart) and was started again with `docker start` of the existing container only. `dastkar` is the only `dastkar*` database; **59** applied migrations (`reviews` 0001 among them); `migrate --plan`: no planned operations; **0** rows in `reviews_review`. No `dastkar_demo_*` database, no server on port 8001, no emulator or `adb` process, no temporary `gradle.properties` and no temporary demo folder remained.
- **Production changes after the 519-test run:** none. The newest production Flutter file (`lib/screens/marketplace.dart`) was last modified about a minute before that run began, and the run's log was written after it; every later change is a test file (`live_reviews_test.dart`, `reviews_emulator_test.dart`), the format of `reviews_test.dart`, or documentation. The navigator fix of the emulator journey was in the emulator test, not in the app; the rating layout, pagination refresh and filter corrections all preceded the 519-test run. The final production code was covered by `flutter analyze` (no issues), `reviews_test.dart` (run again on the final file), the live client test and the final English, Kurdish and Arabic emulator journey, all run after the last production change.
- **Privacy audit across account switch and sign-out (code reading plus tests):** `ReviewsStore` keeps no review content, only an epoch and a revision that `clear()` raises on every sign-in and sign-out, so an answer that arrives later is dropped (`stale`); the app is rebuilt with a new navigator on any change of status, person, roles or permissions (the key of `MaterialApp`), so no earlier screen, form text or list stays reachable; the paged lists check the epoch before showing a result, and an error carries no review content; the form closes itself on a stale answer; nothing about reviews is written to disk (no file, preference or secure-storage write in the review files). Tests: the store drops an answer for the previous account; signing out clears the store; signing out while My Reviews is open leaves nothing on screen; and, added at this verification, **an answer that arrives after signing out closes the form and shows nothing** (`reviews_test.dart`). Limits: the form test runs in a plain app without the real navigation guard, so the guard and the stale answer are tested separately, not together; no device test signs out during a request.
- **Extra tests run:** `flutter analyze` (no issues) and `test/reviews_test.dart` (**55 of 55 passed**). The whole Flutter suite was **not** repeated; the 519-test run is not a comprehensive run of the final test files (it predates `live_reviews_test.dart`, which is skipped without a server, and the one test added above).
- **Obligations that stand:** visual inspection on a device (no screenshots could be captured); the undetermined timeout of one three-language emulator run; native-speaker review of the Kurdish and Arabic texts; physical-device and screen-reader testing; the comprehensive regression of Stage 12.6; the report-cooldown decision (seven days in the Stage 12.2 authorization, fourteen in the Stage 12.1 report), to be reconciled before Stage 12.4.

## Phase 12.4: Reports and review moderation, backend and API (18 December 2026)

Backend and API only. (This section describes the state when the tests ran; the real migration followed on 19 December 2026, see the last subsection.) Not owner-approved at that time, **not migrated** (the real development database stayed at 59 migrations and was never written: it was only read by `makemigrations`, by `scripts/backup-db.ps1` and by two counts), not committed, not pushed (HEAD `b96e139`; the owner approved Stage 12.4 on 19 December 2026 and it was committed and pushed as `feat: implement reporting and review moderation backend`). Docker Desktop had stopped and was started again; the existing container was started with `docker start` only. No Flutter code changed and no Flutter suite or emulator ran.

| What ran | Result |
|---|---|
| `manage.py check`, `makemigrations --check` | no issues, no changes |
| `moderation`, on the final code (after the last import clean-up) | **164 of 164 passed** (366 s): reports and the quota and cooldown boundaries 28, review moderation 13, resolution and evidence 28, HTTP API 26, notices 9, direct SQL 22, lock audit 8, races 22, security 8 |
| `reviews` | **125 of 125** (including `test_lock_audit` and `test_concurrency`, with `services.LOCKS` unchanged) |
| `accounts` / `marketplace` / `notifications` | **163 of 163** / **69 of 69** / **44 of 44** (the inventory test lists the three kinds and the three producers) |
| `artisans` / `messaging` / `orders` | **124 of 124** / **233 of 233** / **141 of 141** |
| `customorders` / `deliveries` | **143 of 143** / **178 of 178** |
| Total run one app after another (never two heavy suites together) | **1,384 passed, 0 failed, 0 skipped** |
| `catalog` | not run: no code of it changed |
| `e2e/moderation_e2e.py` against a real server and a fresh disposable database (`dastkar_demo_mod`, 61 migrations) | **70 of 70** |
| The same script against a restored copy of a fresh verified backup (below) | **70 of 70** |
| `e2e/integrity.sql` with eleven new report and moderation checks, on both databases | every check passes (52 PASS rows each; the three refusals at its end are expected errors) |

**What the live script covers (real HTTP, a threaded server):** guest, Customer, Artisan and Super Admin access; filing for the three target types; replay, `idempotency_conflict`, `already_reported`, `own_content`, a missing target, a bad reason not echoed, `other` without details; **thirteen parallel filings by one reporter ended with exactly ten reports**; My reports (own only, the exact keys), withdrawal and its replay, another account's `404`, the cooldown after a withdrawal, no closure notice for a withdrawal; the queue order, the detail with its snapshot, inline hide, its exact retry and its changed retry, the review gone from the public list and the product's rating, the author's view (reason shown, no actions, `review_hidden`), the reporter's closed status without the outcome, the three notices and their opaque targets, the legacy default scope not listing them; restoration, a stale restore, republication refused with an open report (HTTP and direct SQL) and allowed once it was closed; evidence from the real product removal, shop restriction endpoints; the audit API without the private notes; the overview; the database refusing an update, a deletion and a duplicate open report.

**What the unit, race and SQL tests add.** Exact boundaries with the clock moved: the tenth and eleventh report, `created_at == now - 24 hours` no longer counted, the cooldown refused one microsecond before `closed_at + 7 days` and allowed at it, after withdrawn, dismissed and action-taken closures, an old key replayed after the cooldown never creating a report. Evidence: every action on every target, an entry of another object or kind, an earlier hide, removal, restriction or suspension since reversed (and a second one by another entry), a rename that is not a sanction, a later unrelated update, an owner deletion, the reporter's own suspension, an unavailable target alone, a review report resolved by an account sanction, several reports on one entry, restoration afterwards, atomic rollback when the closure notice fails, exact replays and changed retries. **Races** (separate connections, a transaction held inside its locks until PostgreSQL reports the competitor blocked; both arrival orders where they differ): two filings at quota nine, six at nine, identical requests, one key with different content, one target with different keys, different reporters; a closure against a new filing; a withdrawal against a filing; the reporter's suspension; the author's withdrawal; a hide and a restoration; a republication; a product removal; a shop restriction; the owner's suspension; two resolvers, identical and different; a resolution against the reporter's withdrawal (both orders); an inline hide against the author's withdrawal (both orders); evidence resolution against a product restoration and a restriction being lifted; five concurrent identical inline hides (one hide, one entry of each kind, two notices). The lock audit compares the SQL of each real service with `moderation/locking.py` and checks that every observed sequence follows the one global order and locks no order row. **Direct SQL** (rows written through the ORM, bypassing every service): invalid target combinations, a reason of another target, details length, snapshots, self-reports, staff reporters, public-review-only, duplicate open reports and request keys, every lifecycle field combination, frozen filing, closed reports frozen, no deletion (ORM and SQL), closure only by the Super Admin, `action_taken` evidence by action and object (nine wrong combinations refused), an audit entry that a report rests on cannot be deleted, republication with an open report refused by SQL while the other `reviews` 0001 rules still hold; and a group that records what the database does **not** enforce (the quota, the cooldown, public visibility), plus the reversal guard.

### Migration rehearsal (a restored copy of a fresh verified backup; a separate empty database for the reversal)

1. `scripts/backup-db.ps1` (it only reads the source): `dastkar-20261218-223356.dump`, 289,383 bytes, verified by restoring it into a throwaway container: 4 accounts, 11 audit entries, **59 migrations**. Earlier dumps were kept.
2. Restored into `dastkar_demo_rehearse` (guarded by `require_disposable.py`); `migrate --plan`: `accounts.0014_moderation_audit_actions` and `moderation.0001_reports_foundation` only. `migrate`: **59 to 61 migrations**, `sqlmigrate moderation 0001` is 141 lines.
3. Preservation: row count and an md5 of every row, per table, before and after (nothing printed from the rows): **44 of the 46 existing tables are identical**; the two that differ are Django's own, `auth_permission` (172 to 176 rows) and `django_content_type` (42 to 43), as in every earlier migration of a new app. `moderation_report` is the only new table.
4. Legitimate use on the copy: `e2e/moderation_e2e.py` **70 of 70** (the copy's Super Admin was given a throwaway password in the copy only), leaving 16 reports.
5. `migrate moderation zero` with those reports present: **refused** (`moderation 0001 cannot be reversed: reports exist`). Before and after the refusal: 16 reports and one md5 over all of their rows (identical), 2 reviews, 3 triggers, 2 functions, 35 constraints and one migration row, all unchanged.
6. In a **separate empty disposable database** (`dastkar_demo_rev`; no integrity trigger was disabled or dropped anywhere): `migrate moderation zero` and `migrate accounts 0013` both succeeded and left no table, trigger, function or migration row; `migrate` again re-created 1 table, 3 triggers, 2 functions and 2 migration rows; `makemigrations --check`: no changes. The documentation therefore says: reversing needs an empty `moderation_report` and, with rows, a restore from the verified backup rather than a hand-edit.

### Query counts and plans (`e2e/moderation_probe.py`, 7,016 synthetic reports of which 4,674 open, in-process, median of 5)

| Request | Queries | Median ms |
|---|---|---|
| admin queue (all / open / review and closed / page 40) | 3 / 3 / 3 / 3 | 15.3 / 13.7 / 6.4 / 19.1 |
| admin report detail (review) / its evidence candidates | 3 / 4 | 9.9 / 4.5 |
| admin review list | 3 | 5.4 |
| My reports | 3 | 3.6 |
| admin overview (two of its 21 queries are the new aggregates) | 21 | 34.7 |

The count does not grow with the rows (the same for 2 and 10 reports in a test). Plans on that data: the queue's first page is an index-only scan of `report_queue_idx`; the open-report check of a republication uses the partial index `report_open_review_idx` (no heap fetch); the request-key lookup uses `report_reporter_idx`. No index was added after measuring; the partial cooldown indexes and the unique constraint are in the schema for the cooldown and key lookups, which touch only one reporter's rows.

### What failed on the way, and why

*Defects in the new code, found by the tests and fixed:* (1) a CHECK is satisfied by NULL, so a review report without a snapshot passed `report_review_snapshot`, and the insert trigger compared the snapshot with `<>`, which is also NULL for a NULL: explicit `IS NOT NULL` in the constraint and `IS DISTINCT FROM` in the trigger, the migration rebuilt (it is new and was applied nowhere real); (2) a NUL in the admin review search was a `500` (PostgreSQL text cannot hold it): the search text now refuses control characters and lone surrogates with a `400`; (3) the lock audit showed an inline hide locking the review a second time after the report lock (harmless, it was already held, but out of order): the row locked first is now used. *Test-harness findings:* `pg_stat_activity` is cached for the rest of a transaction, so a race test that held a row from its own transaction saw one blocked backend for the whole wait (the moderation race base clears the snapshot on every look); `make_product` fixes its title; a trigger runs before the CHECK constraints, so tests name the trigger's message where it fires first. *Environment:* the Django test database was reused with `--keepdb` and rebuilt once after the migration changed; the e2e script and probe needed `HTTP_HOST` and an unambiguous SQL placeholder (fixed in the scripts); a first copy of the rehearsal script passed a path in the wrong form to `docker cp` (an empty database it had just created was dropped and the run repeated).

### Limits of this review

Not tested: Flutter (no change; the shipping app was only read: an unknown notice kind is named generically and opens nothing, a `review` or `report` target with a `ref` and no `id` parses, an unknown overview group is ignored, and an `attention` key it does not know would be mislabelled, which is why none was added); the exact quota and cooldown boundaries on a live server (its clock cannot move; the unit tests move it exactly); more than one server process (throttle counters are per process; the quota is database-backed); a real PostgreSQL role with fewer rights; production web-server limits; a specialty approved between the catalog read and the filing (not serialised, by design); coordinated abuse by many accounts (the quota is per reporter); the `catalog` app and the existing live scripts (`reviews_e2e.py`, `security_e2e.py`, `notifications_e2e.py` were not rerun; their apps' suites passed); the real development database (untouched). No test result was inferred from another. The `StrictSerializer` fault (R-19) and the earlier security follow-ups remain.

### Cleanup

The three disposable databases (`dastkar_demo_mod`, `dastkar_demo_rehearse`, `dastkar_demo_rev`) were dropped and their temporary folders (media, private media and password files, all created by the demo script) removed; the server on port 8001 was stopped; the Django test database `test_dastkar` was dropped at the end. Only `dastkar` remains, at 59 migrations. The dump `dastkar-20261218-223356.dump` stays in `%USERPROFILE%\DastkarBackups`. Nothing was staged, committed or pushed.

### Stage 12.4 real database migration (19 December 2026)

Authorized by the owner after technical acceptance of Stage 12.4; the commit, the push and Stage 12.5 were not part of the authorization. Docker Desktop had stopped again and was started, then the existing container only (`docker start`).

**Pre-migration checks.** HEAD and the actual remote `main` (`git ls-remote`) both `b96e1393129fae3715f85978b298710b185fd49f`; nothing staged. The real database is `dastkar`: 59 migrations, no `moderation_report` table, 4 accounts, 11 audit entries, 0 reviews. **Inventory reconciled** by expanding the new directories: **23 modified files** (14 backend, 9 documents) and **28 new files** (`accounts` 0014, `e2e/moderation_e2e.py`, `e2e/moderation_probe.py`, and 25 under `backend/moderation/`: 14 source files, 9 test modules and 2 migration files), **51 in all**. The implementation report's "18 modified, 27 entries" was a miscount (18 is not 14 plus 9, and its second count merged the new directories), not a change of the tree. All 22 race tests passed in the final run of the whole `moderation` suite (164 of 164, finished 22:44 on 18 December, after the last file edit of the production code). The newest production file edit, `moderation/inputs.py` (the search text check), was made at 21:42, before the regression run that began at 21:43; the only later edits to code were the removal of an unused import in `moderation/locking.py` and test files, and the whole `moderation` suite was rerun after them. Evidence that separates actual sanctions from other audit entries is in `test_resolution` (28 tests: a rename and a later unrelated update, an earlier hide, removal, restriction or suspension since reversed and replaced, another object or kind, an account sanction for a review report) and in `test_database` (the matching of action and object in the trigger). The overview's `attention` list gains no entry in Stage 12.4: `marketplace/overview.py` says why, and `test_api` asserts that no `open_reports` key appears (the shipping app would label an unknown key "approved shops not public"); Stage 12.5 adds it. No targeted test was necessary and no suite was repeated. `manage.py check` and `makemigrations --check`: no issues, no changes; `migrate --plan` listed exactly the two migrations.

**Backup.** `scripts/backup-db.ps1` (it only reads the source): `dastkar-20261219-130832.dump`, 289,383 bytes, restored into a throwaway container: 4 accounts, 11 audit entries, 59 migrations. Earlier dumps were kept. Before migrating, a read-only record was made of the row count and an md5 of every row of each of the 46 tables (`django_migrations` excluded) and of a listing hash (names, sizes, times) of the media folders.

**Applied** (`manage.py migrate`, no other command wrote to the real database): `accounts.0014_moderation_audit_actions` and `moderation.0001_reports_foundation`, both OK. **59 to 61 migrations; `migrate --plan` afterwards: no planned operations.**

**Verification (read-only).**
- *Preservation:* of the 46 existing tables, **44 are identical** (same count, same md5 of every row); the two that differ are Django's own, `auth_permission` (172 to 176 rows: the four permissions of the new model) and `django_content_type` (42 to 43), as in every earlier migration of a new app. `django_migrations` gained exactly the two rows. `moderation_report` is the only new table, with **0 rows**. Accounts 4, audit entries 11 (none of the three new actions), reviews 0, one Super Admin and the index `user_single_super_admin` unchanged. The media listing hash is unchanged (`backend/media` absent as before; `private_media` 1 file, unchanged).
- *Objects:* `moderation_report` has 12 check constraints, 2 unique constraints (the reference and the request key), 6 foreign keys, 3 partial unique indexes (one open report per reporter and target) and 21 indexes in all; the triggers `moderation_report_insert_update` and `moderation_report_no_delete` on it and **`reviews_review_report_guard` on `reviews_review`** (the republication guard), the functions `moderation_report_guard` and `moderation_review_republish_guard`, all enabled. The earlier triggers are intact: `reviews_review_insert_update` and `reviews_review_no_delete` (enabled), the delivered-terminal guard on `orders_order` (enabled) and its other five triggers.
- *Checks:* `manage.py check`: no issues; `makemigrations --check --dry-run`: no changes.
- *Not done on the real database, by instruction:* creating any report or other test data, running the integrity script (it ends with deliberately refused writes) or any mutating check. The behaviour of the objects was shown on the restored copy and the disposable databases of the implementation report; here they were confirmed to exist and be enabled.

**Discrepancies and open findings.** The inventory miscount above. Nothing unexpected happened during the migration and nothing was reversed or restored. The limits of the implementation report stand (Flutter not run, exact quota and cooldown boundaries only in unit tests, per-process throttle counters, the specialty in-flight boundary, R-19 and the earlier follow-ups). Not staged, not committed, not pushed.


## Stage 12.5: reporting and moderation screens (Flutter, 19 December 2026)

Authorized by the owner after Stage 12.4 was committed and pushed (`7eda4d7`): Flutter implementation, tests and disposable environments only. No backend change, no migration, no commit, no push. Starting point: HEAD and the remote `main` both `7eda4d7272c9c1046ad4289e11a49a2b5254694d`, clean tree. The real database `dastkar` stayed at 61 migrations and was not connected to by any test of this stage.

**Static analysis.** `flutter analyze`: no issues (new code, new tests and the existing code).

**New tests (`test/reports_test.dart`, 54 tests, all passed).** Models and the overview helpers; request shapes (the `Idempotency-Key` header, no empty details, the queue query); `ReportsStore` (key format and uniqueness, fingerprints, an unanswered filing sent again with the same key including after a restart, no details on the device, a different request gets a new key, a definite refusal ends the attempt, account scoping, two taps send one request, a late answer after a sign-out is dropped, lost resolution and lost hide reconciled and never sent twice); the form (each target's reasons, validation, one request on two taps, a lost answer then the same key, `already_reported`, `report_cooldown`, `report_limit`, `own_content`, `idempotency_conflict`, a vanished target, the action shown only to a signed-in Customer); My reports (statuses, filters, no outcome wording, withdrawal after the seven-day explanation, `report_closed`, an unavailable target, empty and failed states); the Super Admin (queue filters, detail for a review, dismissal needing a note, inline hide with `expected_version`, evidence selection, `evidence_invalid`, `report_closed`, `review_changed` keeping the typed note and never resending, a lost answer reconciled both ways, the closed report's private block, navigation to the existing screens, review hide and restore with the version on screen, a stale hide); a regular Admin with every grant, a Customer, an Artisan and a Driver are not offered the sections; the overview (the open-report item with its own label and target, the groups, an unknown attention key not listed, nothing to attend); the three notices in the reader's language and their routes, a notice without a target opening the list; sign-out during filing, a changed role blanking the admin screens, an account switch emptying the lists; the form, My reports, the queue, a report in detail and the review list in English, Kurdish and Arabic at 360 px width and 1.6 times text without overflow.

**Defects found by these tests and fixed:** after a resolution that left the report open, the resolve form stayed busy forever (the busy flag is now cleared once the report was read again); the paged lists and the admin detail screens kept showing an earlier account's data when the store was cleared under them (they now draw nothing once the epoch changes, and a list no longer reads again for another account); the Super Admin navigation test did not know the two new sections (its lists now include them).

**Regression.** The whole Flutter suite on the final code: 574 passed, 4 skipped (the four live tests, which need a server), none failed. An earlier whole run before the navigation list was updated had one failure, that outdated list; it was the only failure.

**Live client test (`test/live_reports_test.dart`, a disposable database `dastkar_demo_r125`, the real backend):** passed. Filing, replay by key, `idempotency_conflict`, `already_reported` carrying the report, details required for Other, `own_content` for a review and a shop, a missing target, staff refused, withdrawal and its replay, `report_cooldown` after a withdrawal, the reporter's list keys without any outcome, the queue and its kind filter, the detail with the snapshot and version, a stale hide refused with the current review, an invalid resolution refused, hiding in the resolving step with the review leaving the public list and the average (3.0 to 4.0), an exact retry replayed, any other request on the closed report refused, the hidden review in the admin list, the notices `review_hidden`, `report_closed` and `review_restored`, the author unable to republish, restore with the version and the average back, dismissal with a short note refused then accepted, evidence (none before the action, the removal after) and the removed product no longer public, a Customer refused the Super Admin API, the overview groups.

**Emulator journey (`integration_test/reports_emulator_test.dart`, `Medium_Phone_API_37.0s`, `dastkar_demo_r125`):** passed in English, Kurdish and Arabic, one language per run with a fresh server each time (registration is throttled per process). A Customer reports a product and the newest public review from the product page, meets `already_reported`, reads My reports, withdraws the product report after the explanation, meets the cooldown refusal, the Super Admin closes the review report by hiding the review (average 3.0 to 4.0 on the server), restores it from the review list (back to 3.0), the reporter's notice opens My reports (closed, no outcome), the author's notices open My reviews, and the next account on the same session sees none of it.

**What failed on the way, and why.** The test harness: the exact-text finders missed the invisible direction marks around user text; the floating confirmation bar covered the page's last button (the test now waits it out); the English "Back" tooltip does not exist in the other languages; after switching accounts the new account's own language replaced the language under test. The first live run failed on a damaged embedded test picture (replaced by a picture built in code). The registration and login throttles of the disposable server ended runs until it was restarted.

**Not tested, by design or by limit.** Screenshots and visual inspection (the harness returns blank frames; Stage 12.6). The seven-day cooldown boundary and the ten-a-day quota on a live server (the server's clock cannot move; the backend unit tests move it, and the app words the server's answers). A lost answer on a live server (only fixtures). A regular Admin or other staff on the emulator (a unit test covers the exclusion). A physical device and screen readers. Native-speaker review of the new Kurdish and Arabic drafts. The Android build used a temporary 2 GB Gradle heap (removed afterwards).

**Cleanup.** The disposable server stopped, `dastkar_demo_r125` dropped (only `dastkar` remains), its temporary folder, the emulator's stay-awake setting, the temporary Gradle setting, the emulator process and the temporary logs removed. Real media folders were not touched. Git: nothing staged, committed or pushed.


### Stage 12.5 final checkpoint (19 December 2026)

Authorized by the owner after technical acceptance: final verification, commit and push. HEAD and the actual remote `main` both `7eda4d7272c9c1046ad4289e11a49a2b5254694d` before the commit; the changed files were the 15 modified and 8 new `frontend/` files and the docs listed above, with nothing under `backend/`. The real database `dastkar`: 61 migrations, none pending (`showmigrations`, read only), `moderation_report` and `reviews_review` empty. No test was repeated: no `lib/` file is newer than the last edit of the integration fixtures, so the analyzer, the whole suite (574 passed, 4 skipped), the live client test and the three emulator runs all ran on the final production code; only documentation changed after them.

**Restart-safe retries.** The device holds, per account, the random key, a 64-bit non-cryptographic fingerprint of the request (type, target, reason, details), the type and the target. The details are not written. The fingerprint is not encryption: someone who could read the device's secure storage could confirm a short guessed text against it. After a restart the same request has to be entered again to reuse the key; any other request gets a new key, and the server refuses one key with two different bodies (`idempotency_conflict`, shown live). The slot is read only when that account signs in and the in-memory copy is cleared on every sign-in, sign-out and account switch, so nothing is replayed across accounts (unit-tested).

**Cooldown coverage.** Live (client test and all three emulator runs): the real server refused a new report on the same target right after a withdrawal with `report_cooldown`, and the app worded it. Not tested: the exact expiry at seven days and the boundary, either live or in Flutter. The app holds no clock logic; the boundaries are covered only by the Stage 12.4 backend unit tests, which move the clock.


## Stage 12.6: Phase 12 final integration and security verification (19 December 2026)

Verification only, on the code at `acc5e7a` (clean tree, local and remote HEAD). No production code, migration or test was changed; the real database `dastkar` was not written to (61 migrations, 0 reports, 0 reviews before and after) and no real media folder was touched. Every write went to disposable databases (`dastkar_demo_v126`, `_p126`, `_e126`, all dropped) and their own media folders (removed).

| Check | Result |
|---|---|
| `manage.py test --parallel 1` (whole backend, 1,443 tests, 2,918 s) | **OK**, none failed |
| `flutter analyze` | no issues |
| `flutter test` | **574 passed, 4 skipped** (the four live tests, which need a server), none failed |
| `reviews_e2e.py` | **58 of 58** |
| `moderation_e2e.py` | **70 of 70** on a fresh database (first run 69 of 70, see below) |
| `notifications_e2e.py` | **37 of 37** |
| `security_e2e.py` | **316 of 316** |
| `pagination_e2e.py` | **24 of 24** |
| `integrity.sql` (run twice, the second time on the data of the moderation run) | **52 PASS, 0 FAIL**; its deliberate refusals refused |
| Emulator `Medium_Phone_API_37.0s`, `reports_emulator_test.dart` and `reviews_emulator_test.dart`, English, Kurdish and Arabic, one language per run with a fresh server | **6 of 6 passed** |

**Harness problems, not product defects.** (1) Registration is throttled per server process (10 an hour per address): running several e2e scripts against one process returned `429`, and on Windows a second `runserver` on port 8001 can listen beside a stale one, so a "restart" that does not stop the old process keeps the old counters. Each script was run against a process started just before it. (2) The first `moderation_e2e` run failed one check, "two reviews exist: got 8, wanted 2": the script counts every review in the database and `reviews_e2e` had left some. On a fresh database it passed 70 of 70. (3) The first emulator attempt timed out because the app defaults to port 8000; the runs above pass `--dart-define=API_URL=http://10.0.2.2:8001/api`.

**Boundaries and lost answers (deterministic, in the suite above).** 30-day edit window, 90-day creation window and the instant each ends: `reviews/test_services.py`; the seven-day cooldown after any closure (withdrawal included) with its exact boundary, the ten-a-day rolling quota with "strictly after now minus 24 hours", a refused filing using no quota, a delayed retry never creating a report after the cooldown: `moderation/test_reports.py` (all inside the 1,443). Lost answers: the 54 tests of `reports_test.dart` and the review store tests (replay with the same key, a different request with a new key, `idempotency_conflict`, reconciliation by reading). The live server's clock cannot move, so the boundaries were not run live.

**Role and privacy checks against a live server** (a throwaway ordinary Admin, `is_staff` only, created in the disposable database): `403 permission_denied` on all eight report-moderation and review-moderation endpoints, on filing a report, on My reports, on writing a review and on the Admin overview; a guest gets `401`. The Admin overview is Super Admin only (`marketplace/overview.py`, `IsSuperAdmin`): an Admin holding one delegated permission (`manage_artisans`) also gets `403` on it and on the report and review endpoints, so no `reports` or `reviews` group can reach an Admin. In the app that granted Admin (second emulator session, `flutter run`) saw Overview, Users, Artisan Applications and Artisan shops, and **no Moderation entries**; the Super Admin's menu had a Moderation section (Reports, Reviews). The Super Admin's Reports queue (filters, status chips, reporter name) and a closed review report's detail (reason, versions, the review as reported and now, Open actions) were inspected in English. The reviewer-privacy, account-isolation and stale-version checks are in the e2e scripts and unit tests above (`moderation_e2e` sections 1 to 8, `reviews_e2e`, `moderation/test_security.py`).

**Request bodies.** A JSON array answers `400` ("Send a JSON object"); a declared 100 KB report body answers `413` before it is read; `NaN` answers `400`; a chunked body without `Content-Length` (200 KB, and a small valid one) reached the view as an empty body (`400`, every field missing) on Django's development server, on reports and on reviews, so the parser's read bound was **not** exercised by this probe (the bound is shown by the existing unit tests behind `docs/artisans.md`, "no more than the limit is ever read"). How a production web server presents a body without a length is the deployment's (Phase 13).

**Performance (one machine, in process, median).** Moderation probe, 7,016 synthetic reports: queue 3 queries, 6 to 19 ms; detail 3; evidence 4; My reports 3 queries, 3.5 ms; admin overview 21 queries, 34 ms; the plans are index scans (the queue's first page, the open-report check, the request key). Rating probe, 15,000-product marketplace with 6,000 reviews: list newest 3 queries 128 ms, `sort=rating` 152, page 20 of 20 155, `min_rating=4` 70, `min_rating=4` with sort and search 172, shop products 15, product detail with its distribution 7 queries 13 ms, public review list 3 queries 7 ms, the author's 100 reviews 25 ms. Query counts did not grow with the data and the figures are comparable with the Stage 12.2 table (a smaller review dataset, 6,000 against 10,000, so the slowest rows, 172 against 217 ms, are not like for like); no regression seen.

**Visual inspection (the running app, `flutter run`, device screenshots, not the integration-test harness).** Signed in as a Customer who owns a closed review report and a withdrawn product report: the profile and My reports in Arabic, Kurdish and English; right-to-left order, filter chips, status chips, closed-report note, the Open and Withdraw actions, Western digits and the Arabic role name appear as specified; no overflow or clipping at 1080 by 2400. Not inspected visually: the report form, the resolve, hide and restore sheets, a product page with its rating distribution, a written review, tablet or web widths, dark mode, a physical device (the emulator journeys exercised these screens, without screenshots). Requirement 5 is therefore **mostly, not completely, met** visually. No defect found.

**Restart-safe fingerprint.** Read `frontend/lib/reports.dart`. The 32-bit FNV-1a step is exact (`h * 0x193 + ((h & 0xFF) << 24)` equals multiplication by `0x01000193` modulo 2^32, and every intermediate stays below 2^53), two passes with different offsets give 64 bits. *Collision:* the only use is equality between the stored attempt and the next one, on one account, one slot; a false match could reuse a key for a different body, and the server then answers `idempotency_conflict` (`moderation/inputs.py` `filing_fingerprint` is a SHA-256 over the target type, target, reason and normalised details, stored with the key), so the worst case is a visible refusal, never a wrong or duplicate report; the chance is about 2^-64 for non-adversarial text. *Privacy:* the fingerprint is unsalted and not a secret; with read access to the device's secure storage someone could test guesses of short details (type, target and reason are stored in clear anyway). Sign-out deliberately keeps the `report_<id>` slot (Stage 12.5 design, so the same account finds an unanswered filing again), so on a shared device these values outlive the session; this is a **documented limitation, not a blocker**. Salting with the stored key would not help, since the key sits beside it. **No code correction is needed for Phase 12 acceptance.**

**Earlier findings reviewed.** R-19 (the shared `StrictSerializer` correction) is a documented follow-up that the owner did not authorise in Phase 12; the review, report and moderation endpoints do not use that serializer (`reviews/inputs.py`, `moderation/inputs.py`) and the checks above refuse unknown fields on them, so it is **not a Phase 12 blocker**. Missing `Content-Length`: see above; bounded reads, **not a blocker**, the production web server's limits are Phase 13. Unchanged and deferred: per-process throttle counters, coordinated abuse by many accounts (the quota is per reporter), the specialty in-flight boundary, no deadlock-freedom claim, native-speaker review of the Kurdish and Arabic drafts, a physical device and screen readers, push (13.1), a real PostgreSQL role with fewer rights.

**Not done.** Exact cooldown and quota boundaries on a live server; several server processes; Android build with the default Gradle heap (a temporary 2 GB setting was used and removed); other staff roles on the emulator (one Admin holding `manage_artisans` was checked on the emulator and over HTTP, an Admin without permissions over HTTP only).

**Cleanup.** Server and emulator stopped, `dastkar_demo_e126` dropped (the other two were dropped earlier; only `dastkar` remains), temporary folders and the Gradle setting removed (a second disposable database, `dastkar_demo_f126`, was used for the Admin and Super Admin session and dropped too); `pm clear` on the app ran in the second session only. The scripts and logs this verification wrote outside the repository were removed. `manage.py check` (no issues), `makemigrations --check --dry-run` (no changes) and `migrate --plan` (nothing to apply) on the real configuration were read-only.

**Acceptance (21 December 2026).** The owner approved Stage 12.6 and accepted Phase 12 as technically complete. The limits above stand (partial visual inspection, the fingerprint limitation, R-19, the Phase 13 obligations); acceptance is not a claim of production readiness. No test was run for this closure.


## Stage 13.2: local hardening (21 December 2026)

Authorized: code and documentation on the development computer, new migrations rehearsed on disposable databases only. No real migration, deployment, commit or push. The real database has 61 migrations before and after; no real media folder was written.

| Check | Result |
|---|---|
| `manage.py test --parallel 1` (whole backend, 1,472 tests, 2,883 s) | **2 failed**, both from the change in limits and checks, not in the product (below); after the test corrections the two modules were rerun, 5 of 5. The whole suite was not run a second time |
| `flutter analyze` / `flutter test` | no issues / **578 passed, 4 skipped** (the live tests) |
| `security_e2e.py`, fresh disposable database | **316 of 316**, no server traceback; afterwards 7 outstanding-token rows, none holding text |
| `integrity.sql` (restored copy, and after the security run) | 54 PASS, 0 FAIL (one of the 54 duplicated an existing check and was removed afterwards: 53 now) |
| Live: 30 simultaneous registrations over two server processes, limit 10 an hour | exactly **10 admitted**, 20 `429` with `Retry-After` |
| Live: a 200 KB JSON body | declared: `413`; chunked without a length: read as empty (`400`) by the development server |
| Release build (Android) | refused without `key.properties`; refused with an `http://` address; with a **throwaway** key and `https://` it built and `apksigner` showed that certificate. Key, APK and temporary Gradle setting removed |
| `pip-audit` on the pinned set | before: advisories in Django 5.2.19 (7), DRF 3.16.1 (5) and Pillow 12.3.0 (42); after Django 5.2.20, DRF 3.18.3, Pillow 13.0.0: **none known** (as of this date) |

**The two failures.** `test_deeply_nested_json_is_a_bad_request` sent 400 KB of brackets, which the new 128 KB limit refuses first (`413`); it now sends 120 KB, still deeper than Python reads. `IntegrityScriptTests` expects each planted fault to fail one named check, and the cash check added to `integrity.sql` duplicated an existing one; the addition was removed. Afterwards the upload-size test was tightened from "404 or 413" to `413` and `dastkar.test_hostile_input` rerun, 7 of 7.

**Seen failing before the fix.** The previous limiter admitted 8 of 8 simultaneous requests against a limit of 3; the raw token reached the database on every path; a surrogate field name or value, and NUL in `city`, `district` and the audit-log `search` and `object_type`, answered `500`; the database accepted a wrong delivered cash amount and a reworded failure; signing out kept the report retry data.

**Migrations.** On a copy of the real database restored from a fresh verified backup (`dastkar-20261221-185102.dump`): `accounts` 0015, `dastkar` 0001 and `deliveries` 0002, 61 to 64. Differences across all tables: the new empty `dastkar_throttlebucket`, four `auth_permission` rows, one `django_content_type` row, three `django_migrations` rows, and the outstanding-token column (22 stored tokens, all blank afterwards, rows kept); every other table identical. On an empty disposable database all three reversed (no trigger, function or table left) and applied again; `makemigrations --check`: no changes. Reversing 0015 does not bring the token text back.

**Behaviour changes to know.** IPv6 clients are now limited per /64 network, stricter than before. A JSON body over 128 KB and a multipart upload declared over 10 MB are `413`. Restarting a server no longer resets rate limits (`scripts/demo-env.sh reset-throttles <suffix>` does, on disposable databases). DRF 3.18 reads a JSON body through Django, so Django's cap is now the API's limit.

**Not tested or not claimed.** Gunicorn (it does not run on Windows), a real proxy and TLS, the limited database roles with the new tables, the other end-to-end scripts and the emulator journeys (not rerun after this stage), a phone, anything on iOS, picture scaling on a device, a release build signed with a real key. The rate-limit table grows until `prune_throttles` runs, which nothing schedules yet. A server error message from PostgreSQL can quote row values into the log. The backend tests need `DJANGO_DEBUG=true` (otherwise the HTTPS redirect answers `301`). Every rate-limited request now writes a row; its cost was not measured, and the query-count tests set those statements aside (`dastkar.testing.unthrottled`). The NUL and surrogate catch reads psycopg's message text. Deferred to 13.6: the iOS Keychain after a reinstall, and the Kurdish and Arabic iOS photo-permission text.

**Cleanup.** The disposable databases and their media folders, the throwaway keystore and the audit environment were removed. The development virtualenv keeps the upgraded packages. The verified backup is kept in `DastkarBackups`.

**Follow-up checks before migration authorization (21 December 2026).** Throwaway scripts on disposable test databases; no code changed.

- Tokens issued and stored by the committed code, then `accounts` 0015 applied: valid ones (from sign-in and from rotation) still refresh; signed-out, rotated-away and suspended-then-reactivated ones stay `401`; rows and revocations unchanged. No token string in 279 captured log records (with an audit line and a forced `500` traceback) or in 268 SQL statements. Gunicorn, proxy and PostgreSQL server logs were not tested.
- Stored text written at sign-in was never usable (it lacks the `ver` claim); text written at rotation is, and blanking it does not revoke a copy already taken.
- Real database, read-only: 22 rows with text, none unexpired (latest expiry 20 December 2026, 21:49 UTC). Until the migration, every session refresh on the committed code stores a new usable token, and the backup taken before migrating would capture it: either do not use the app until then, or rerun the count just before that backup.
- The query filter in the tests (`dastkar.testing.unthrottled`), recorded over `messaging.test_api` and `notifications.tests` (112 tests OK): it dropped only throttle-table statements and savepoint control.
- No backend or Flutter production source changed after the full suite or the Flutter run that covers it.

## Stage 13.2: migrations applied to the real database (21 December 2026)

Authorized by the owner: `accounts` 0015, `dastkar` 0001 and `deliveries` 0002, including the permanent removal of stored token text. No commit, push or session revocation.

| Step | Result |
|---|---|
| Starting point | HEAD and remote `main` `a8f8482`; 72 changed files (50 modified, 22 new), matched by name; exactly three migrations pending, 61 applied |
| Writers | none found: no Django process, listener on 8000 or 8001, database session or scheduled task |
| Backup | `dastkar-20261221-220027.dump` in `DastkarBackups\premigration-20261221-220004`, readable only by the owner and the system; verified by the backup script; private pictures copied beside it. `backend/media` does not exist and no row refers to a public picture |
| Restore check | restored into a disposable database: every table's content hash equal to the original (the token table compared without its token text). 28 `CHECK` and index definitions were re-spelled by the restore and are identical once the string casts are removed |
| Rehearsal on that copy | 61 to 64; tokens blank; `integrity.sql` 53 of 53, its three write probes refused |
| Applied | 61 to 64 migrations, none pending |
| Compared before and after | nothing removed; existing rows unchanged apart from the stored token text, which was blanked (the token table is compared without that column); added: the throttle table (empty), three triggers and their functions, 4 permissions, 1 content type, 3 migration rows. The same list as the rehearsal |
| Tokens | 22 rows kept, none with text. All had expired before the backup (latest 20 December 2026, 21:49 UTC), so the new backup holds expired text only |
| Private pictures | unchanged (1 file) |
| Checks | `check --database default` no issues; `makemigrations --check` no changes; `integrity.sql` reads 53 of 53 (probes not run on the real database) |

Not done: no sign-in or other request was made against the real database, so the new backend has not been exercised on it. No regression suite was rerun. Both disposable databases were dropped.

**Approval.** On 21 December 2026 the owner approved the Stage 13.2 migration checkpoint and authorized its commit and push. No test was rerun and no production code changed to close the stage; the limits recorded above stand.

## Stage 13.3: local production rehearsal (22 December 2026)

Authorized: the production stack on this computer with disposable data; no real migration, deployment, commit or push; services not exposed beyond 127.0.0.1; no system-wide certificate; no paid account; no existing backup deleted. The real database was not touched (its container was stopped when Docker Desktop was started, and was left stopped); no value of `backend/.env` was used.

**Environment.** Docker Desktop 29.9.3 on Windows. Downloaded: `python:3.14-slim` and `caddy:2-alpine` (Caddy 2.11.9); `postgres:17-alpine` was already there. Built: `dastkar-backend` (305 MB; the lock file's versions, run as an unprivileged user; checked to hold no `.env`, no virtual environment, no pictures and no dump) and `dastkar-tools` (271 MB; age 1.2.1, pg_dump 17.12). Project `dastkar-rehearsal`, database `dastkar_demo_rehearsal`, files in `C:\Users\mahmo\DastkarRehearsal`, Caddy on 127.0.0.1:8080 and :8443 only (checked with `docker ps` and `netstat`: PostgreSQL and Gunicorn publish nothing). Caddy's certificate authority stayed inside its container; clients were given its public certificate.

| What | How | Result |
|---|---|---|
| 64 migrations as the migration role | empty database, `dastkar.sh up` | all applied by `dastkar_owner`; 64 rows in `django_migrations`; every object owned by it |
| The server's role | `e2e/roles_e2e.py` in the container, with the server's own password | **49 of 49**: 26 refused statements, 38 triggers and 32 functions unalterable, every right of 49 tables as intended (also for the backup role), the Super Admin rules and the audit history held (see [database-security.md](database-security.md)) |
| The web container holds no other password | `env` of the container | none of the owner's, the superuser's or the backup role's |
| Proxy, HTTPS, headers, sizes, media | `e2e/proxy_e2e.py` from four containers with four addresses | **42 of 42**: HTTP redirected with the port; TLS 1.3, certificates only for their own names; HSTS, no Server or Via header; an unknown host name `421`; forged `X-Forwarded-For`, `-Proto`, `X-Real-IP` and `Forwarded` change nothing (registration is limited to 10 an hour per real address, whatever is forged); a second address has its own allowance; **40 simultaneous sign-ins: exactly 10 admitted, 30 refused**, through three Gunicorn processes; 100 KB JSON reaches the application, 140 KB gets the application's `413`, 300 KB, 2 MB and 12 MB get Caddy's `413`; chunked bodies (small, 300 KB JSON, 12 MB multipart) get `411 length_required` and are never read, and directly (without the proxy) 20 MB chunked is answered in seconds, not read; a public file is served with `default-src 'none'` and `nosniff`; 11 ways to reach a private file (traversal, encoded, double-encoded, NUL, a link inside the public folder, `/private_media`, `/api/private`) fail, directories are not listed |
| Existing end-to-end scripts through Caddy, as the server's role | `rehearse.sh e2e`, each once on a fresh database | security 316, orders 188, deliveries 172, moderation 70, messaging 46, reviews 58, notifications 37, pagination 24, custom 95: **1,006 of 1,006** |
| `integrity.sql` as the server's role | psql through the network, with its password | **53 of 53**; its three write probes (delete, deactivate, add a Super Admin) refused |
| Logs | `rehearse.sh logs`: a password, a query, a bearer token and a refresh token sent; a 500 caused by withdrawing one table right; the database stopped; the application stopped | none of the four markers in any log; the 500 and `could not be reached` are recorded with the path only; PostgreSQL echoes no statement (`log_min_error_statement=panic`); health `503` and sign-in `503` while the database is down, `200` after; `503` with `Retry-After` from Caddy while the application is down |
| Scheduled jobs | `rehearse.sh jobs` | **17 of 17**: an old counter and an expired session record removed and live ones kept; `media-check` fails (exit 1) when a named picture is missing and passes when it is back; `expire` fails (exit 1) when a command cannot do its work; unknown job exit 2; while the lock is held `expire` waits (exit 0) and `backup` fails (exit 75); a lock older than three hours is removed; during a real backup `expire` does not run; the lock is released |
| systemd | `systemd-analyze verify` in a Debian container, with a stand-in `docker.service` | exit 0 for the four timers and the job template; it found one real error (a comment after a value), fixed. Calendars: every five minutes; 02:30 and 03:10 daily; Monday 04:00 |
| Retention | `prune-sets.sh` on 95 made-up sets over 71 days | 18 kept (one per day for 14 days, one per week for 4 weeks), 77 removed, only `dastkar-set-…` folders touched, a dry run removes nothing |
| Backup | `dastkar.sh job backup`, with the site watched every 0.3 s | one set of five files in 3 seconds; the site answered `503` for part of it (2 of 11 probes) and `200` after; no plaintext (`PGDMP`, an email address or table name) in any file; another key cannot open it; a copy damaged by one byte is refused by its checksum before the database is touched; no private key under the backups, the public key or the log folder |
| Recovery drill (`deploy/drill.sh`, run five times as fixes were made; the last two complete) | a set; after it X suspended, Y deleted, an account registered; the record copied; every volume removed; restore; start | `RESTORE VERIFIED` (64 migrations, 72 accounts, 86 audit entries, both picture folders' hashes equal to the set's); with the old key a user suspended after the backup **has a working token again (HTTP 200)**; after `rotate-key` every old access and refresh token, the Super Admin's included, is `401`; closed mode answers `503` with `Retry-After` and a JSON body to everyone but the allowed address; `list_security_actions` listed exactly the two actions after the set (and skipped the older lines); done again as the Super Admin, X and Y cannot sign in and W can with the password it had; `integrity.sql` 53 of 53 as the server's role; `check_media` 27 named, 0 missing, 0 unnamed; the account registered after the backup is lost, as expected |
| Unit tests | `dastkar`, `accounts`, `catalog`, `reviews.test_api` (scratch PostgreSQL container, `DJANGO_DEBUG=true`) | **286 OK**, including the new ones: `check_media`, the security record, chunked bodies, the production check for `DJANGO_SECURITY_LOG` and the log file |

**Found and fixed while rehearsing** (each by a failing check first): a chunked body was read as empty and answered `400 validation_error` (now `411`, `dastkar/middleware.py`); Caddy's own HTTP redirect dropped the port, answered `200` and an empty page for an unknown host, advertised HTTP/3 and added `Via` (own redirect site, a catch-all `421`, `h1 h2`, header removed); `request_buffers` did not give chunked bodies a length (removed); PostgreSQL logged the text of failed statements, with their values (turned off); Gunicorn 27 tried to open a control socket in a read-only home (turned off); a restore into new volumes could not set the folder's mode and would have left them root-owned (fixed in the tools image, which now also owns them for the application); the retention script read the date at the wrong offset and kept 5 weekly sets instead of 4; a systemd comment after a value; `roles.sql` failed on a database with no tables yet; the health check sent a host name Django rejects. The end-to-end scripts each assume an empty database: run a second time on the same one they fail 11 checks (counts and names left by the first run), which is not a defect; `rehearse.sh destroy` then `up` makes a fresh one.

**Not tested.** The timers firing under systemd (only `verify` and the runner by hand); a second machine, a Linux host, real-sized data or a time over a day; the copy of sets and of the record to the owner's computer (not built); Let's Encrypt (the rehearsal uses Caddy's internal authority); IPv6 clients and a second proxy in front of Caddy; `recover_superadmin` as the limited role (needs a terminal); applying `roles.sql` to the development database (not authorized); the whole backend suite and the Flutter suite (not rerun: no Flutter file and no model changed); push, iOS and the phone (later stages). The gunicorn access log keeps the client address and the path (no query string): rotate it and say so in the privacy page.

### Stage 13.3 closure checks (22 December 2026)

Asked for by the owner before closing the stage ("conditionally technically accepted"). Existing evidence reused; focused checks added where it was missing.

1. **A restored server stays closed until the key is replaced and the record is done.** *Not true as built:* `restore` left everything to the operator, and `reopen` with the old key and the default `ALLOW_FROM` would have admitted everyone. Fixed in `deploy/dastkar.sh`: `restore` writes `RECOVERY_PENDING="restore rotate-key reconcile"` before it starts (a failed restore stays pending); while it holds `restore` or `rotate-key`, `up` and `reopen` refuse; while it holds anything, Caddy answers every address but `RECOVERY_ALLOW_FROM` (nobody if unset) with `503`, even if `ALLOW_FROM` is edited open, and no job runs (a backup exits 75); `finish-recovery --security-actions-redone` is refused until the key was replaced. Drilled (`deploy/drill.sh`, phases 7 to 11, all passing): `reopen` and `up` refused; nothing answers; with the old key a user suspended after the backup has a working token again (checked inside a container, nothing listening); after `rotate-key` the same token is `401`; with `ALLOW_FROM` edited open the site is still `503`; the recovery address is let in and every old access and refresh token is refused; `expire` exits 0 and `backup` 75 without running; the actions are done again; `finish-recovery` is refused without the statement, the site is closed again to a recovery address naming nobody, then open to everyone after it; jobs run. Limits: the tool cannot know the record was really done again (the owner says so), and editing the environment file or calling `docker compose` directly goes around it.
2. **Corrupted or incomplete sets are rejected; a failed backup prunes nothing.** `restore-set.sh` now also checks that all four parts exist, are not empty and are listed in `SHA256SUMS` (before, a set missing a part and its checksum line would have restored the database first and failed at the pictures). Six damaged copies were each refused before the database was touched: one byte changed, cut in half, a part missing, no checksum file, a checksum file omitting a part that is also gone, an empty part. A backup made to fail (the backup role's right to connect withdrawn): exit 1, `BACKUP FAILED; nothing was kept`, the folder byte-for-byte as before (no half-written folder, nothing removed, including three made-up sets old enough to be pruned), the site back up (`200`); the next backup succeeds and then prunes. Retention keeps the newest set of each of the last 14 days and of the 4 most recent weeks that have one. Not possible on the server: opening a set (no private key), so a set that was written wrongly but completely is found only by a restore on the owner's computer. A restore that fails halfway leaves a half-filled database that the next `restore` refuses to use (it demands an empty one); with the recovery flag the site stays down meanwhile.
3. **Which password hashes.** The refused statement is `SELECT rolpassword FROM pg_authid`: PostgreSQL's own role credentials, not Django's. The accounts' hashes in `accounts_user.password` are ordinary data: `roles_e2e.py` now checks that `dastkar_app` can read and update that column (signing in and changing a password need it) and `dastkar_backup` can read but not update it; check labels and the documents say which kind is meant. Roles check: **51 of 51**.
4. **The `411` rule and normal requests.** It fires only when `CONTENT_LENGTH` is empty **and** `Transfer-Encoding` says chunked (`dastkar/middleware.py`). The app's own client code (`lib/api.dart`: `http.Request` for JSON, `http.MultipartRequest` for the picture) was run with its `http` package against a recording server: GET and DELETE send neither header, bodyless POST and PATCH send `Content-Length: 0`, JSON bodies and uploads of 1 KB, 300 KB and 2 MB send their `Content-Length` and never `Transfer-Encoding`; none would get `411`. Through Caddy and Gunicorn, bodyless GET and DELETE and Content-Length POSTs of the nine end-to-end scripts (1,006 checks) are unaffected, and the unit test for a body-less POST passes. Not tried: a browser build of the app (Flutter web) over HTTP/2, where a body of unknown length would be sent without a length and get `411`; browsers set it for the bodies the app sends.
5. **The 50 files.** The same 23 modified and 27 new files as the checkpoint (no new file in this round); no `.env`, `.age`, `.dump`, certificate, key or backup file, no `AGE-SECRET-KEY`, no secret of the rehearsal (the 7 generated values were searched for in every file) in the working tree; the rehearsal's secrets, certificate authority, key pair and backups are all in `C:\Users\mahmo\DastkarRehearsal`, outside the project.
6. **Every part is decrypted and read before a restore writes.** Asked for after items 1 to 5. *Not true as built:* only the manifest was decrypted first. Restored into an empty scratch database, a set with a cut-short dump, one with a picture archive for another key and one with a cut-short private archive (checksums matching each time) failed only after 49 tables had been written, the last also 19 pictures. `restore-set.sh` now decrypts all three parts and has `pg_restore --file=/dev/null` or `tar --list` read each to its end before it creates or writes anything: the same three are refused with **0 tables and 0 files**, and a good set restores and verifies. `deploy/drill.sh` (complete, exit 0) repeats the three refusals on the lost-server machine, then restores the good set. The drill's public picture folder was empty, so one made-up public picture was backed up and restored into the scratch database (28 files, `RESTORE VERIFIED`). The roles and their rights are still set up on the empty database before the check. Limit: a dump that reads to its end but that the server refuses to load still leaves a partial restore; the recovery stays pending and the application closed. A picture archive already cut exactly between two files before encryption also lists without error (tried): the manifest's hashes catch it only after writing. A failing `tar` aborts the backup, and a cut in the encrypted file fails to decrypt. Each part is now decrypted twice; the added time at real data size is untested. Other suites were not rerun.

**Acceptance (22 December 2026).** The owner approved the recovery-gate fix and the added backup safeguards, and Stage 13.3 is complete. The limits and the not-tested list above stand, as do the later Phase 13 stages; nothing is deployed and this is not a claim of production readiness.

### Stage 13.3 correction: a restore without superuser rights (22 December 2026)

Found in a security review of the pushed commit, after closure; the fix was authorized by the owner. The new checks were first run against the old code, through the normal `dastkar.sh restore`:

- a set made with the public key passed every check and read `RESTORE VERIFIED`;
- the restore signed in as the superuser and only switched role (`--role=dastkar_owner`), so code in that set switched back: it **created a superuser, made `dastkar_owner` one and ran a program on the database server**;
- `roles.sql`, run by the superuser on the restored database straight afterwards, called a look-alike `format()` planted in it, a second way up that the review did not name;
- a picture archive holding a link (`x.jpg -> /proc/self/environ`) was written to the pictures folder as a link, which the servers would follow (found while checking; serving through it was not tried).

Changed: the `restore` service signs in as `dastkar_owner` and holds no superuser password; `restore-set.sh` refuses a superuser login and any archive entry that is not a file or folder; `roles.sql` sets `search_path = pg_catalog` before anything else, names its tables with the schema and clears settings stored on the database.

| What | Result |
|---|---|
| Drill step 7b on the old code | failed as above: superusers `dastkar_owner dk_evil dk_shadow rehearsal_admin`, a program run, a setting left on the database |
| Drill, complete, fixed code | 62 steps ok, exit 0. The same forged set still loads and reads `RESTORE VERIFIED`; as `dastkar_owner`, creating a superuser, promoting itself and running a program are refused; resetting the role or session changes nothing; the planted `search_path` is cleared; the look-alike is never called. A link archive is refused with nothing written; the restore container holds no superuser password; a superuser login is refused |
| `rehearse.sh roles`, on a database restored the new way | **62 of 62** (11 new, signed in as the owner) |

**Still true:** encryption and checksums do not establish authenticity. A forged set is accepted and decides the restored data and database code. Signing and authenticated off-site transfer are required in Stage 13.5, and signing will not protect against a source server already compromised. Not rerun: unit tests, end-to-end scripts, proxy and job checks (no application code changed).

## Stage 13.4: iOS compile check (22 December 2026)

One manual run of [`ios-build.yml`](../.github/workflows/ios-build.yml): [run 50993599106](https://github.com/MahmoodKosrat/dastkar/actions/runs/50993599106), commit `86d5de6`, first attempt, no retry.

| What | Result |
|---|---|
| Runner | `macos-26`, Xcode 26.6, Flutter 3.50.1 (archive checksum verified) |
| `flutter pub get --enforce-lockfile` | passed |
| `flutter build ios --release --no-codesign` | **succeeded**: `Runner.app`, 22.9 MB, unsigned |
| Files in the checkout changed by the build | none shown by `git status` and `git diff` |
| Duration | job 2 min 17 s, whole run 2 min 24 s |
| Build warnings | only that code signing is disabled |

No app code needed changing. The server address built in was a placeholder that resolves nowhere, and the run kept no artifact, so there is no app to install. Before the run, on Windows: `flutter analyze` no issues; the Flutter tests were not rerun (no app code changed).

**This shows compilation only.** The app was not launched on a simulator or an iPhone, and nothing was signed. **Still required in Stage 13.6:** a successful test on a physical iPhone, clearing the iOS Keychain after a reinstall, and the Kurdish and Arabic photo-permission text.

## Stage 13.5 preparation: signed off-site backups (22 December 2026)

On the disposable rehearsal only; no server, account, real database, picture or key was touched.

| What | Result |
|---|---|
| Before the change: an unsigned set given to the restore | accepted up to the database step: nothing showed who made it |
| `rehearse.sh offsite` (`offsite-test.sh`): a throwaway SSH server with the real drop-in, sets in Linux volumes | **47 of 47**. Wrong or unknown host key and wrong client key refused; the pull account sees only the export folder, cannot write, remove, run a command or forward a port; an incomplete or changed set and a stale newest set raise an alarm; a rewritten or shortened record is refused and the old copy kept, and a rebuilt server's new record is accepted only once the old one is moved aside; a wrong passphrase signs nothing and the right one signs (given through `SSH_ASKPASS`); unsigned, foreign-signed, renamed, wrong-purpose and altered sets are refused before anything is opened; a set re-encrypted to a one-time key passes and the owner's key no longer opens it |
| `drill.sh`, complete | **72 checks ok**, exit 0: an unsigned forged set is refused with nothing loaded; signed, it still passes (as a compromised source would) and still gains no superuser right; the real set is restored through `restore-key` and `prepare-restore`, the owner's key is not on the new machine, and the one-time key and the prepared copy are removed; integrity 53 of 53; 27 pictures, none missing |
| Memory, two application processes, little data | requests, backup and expiry: peaks 142 MiB application, 103 database, 23 Caddy, 62 a maintenance command; 600 requests under 564 MiB of hard limits all `200`. Two 4096×4096 uploads at once: the application reaches 387 MiB; capped at 300 MiB one answered `503` and a process was killed, capped at 450 MiB both passed |

Found and fixed: the containers' group was 999, not 10001, so a separate account on a Linux server could not have read any set (the Windows folders of the rehearsal hid this); the sets were readable by their owner only; `GUNICORN_WORKERS`, `KEEP_DAILY` and `KEEP_WEEKLY` never reached the containers; a quiet flag hid why a connection was refused. A review before the report found two more that the rehearsal could not show: after a recovery every pull would have raised alarms (the prepared copy left on the server, now removed; the new server's record, now a documented step), and on Linux the job account cannot run the commands that rewrite the environment file (`sed -i` in a root-owned folder fails, confirmed in a container; they are run with `sudo`). The drill had also run out of test accounts and now registers its own.

**Not tested:** a real server, Ubuntu's own SSH server (the test used Debian's), the Windows scheduled task, typing a passphrase at a terminal, `sudo` on a real server, the README's owner setup commands as written, real data sizes, the timers under systemd, Let's Encrypt. The Django and Flutter suites were not run (no application code changed). A signature does not protect against a source server already compromised.

## Stage 13.1: push backend (22 December 2026)

Against a stand-in for Firebase (`push/stub.py`) and disposable databases only: nothing was sent to Google, no Firebase project exists, and the real database was not touched.

| What | Result |
|---|---|
| `push` tests | **40 of 40**: queueing, registration, the worker and its error table, races on real connections, cleanup, server checks. With the trigger's fault handler removed, the "order still commits" test fails |
| `accounts`, `dastkar`, `notifications`, `messaging`, `orders` | 640 run, 1 failure: the guard that nothing imports `notifications`. It now names `push`, the approved exception; `notifications.tests` passed with it |
| `artisans`, `customorders`, `deliveries`, `moderation` | 611 run, 1 failure, not from this stage: a `moderation` notice test looks for internal ids as text, so a random reference or a timestamp can contain them. Run alone, that module fails the same way on the last commit, without push. Left unchanged then; fixed in the closure checks below |
| Migration on a restored copy of a real backup | applied, reversed, reapplied. It adds 4 tables, one trigger and its function, 1 migration record, and Django's 4 content types and 16 permissions; accounts and notices unchanged. Reversing keeps the content types and permissions. (Corrected: this row first said only the migration record changed among existing tables) |
| `rehearse.sh roles` | **78 of 78**, 16 of them for `dastkar_push` |
| `rehearse.sh push` (HTTPS, Gunicorn, the worker as `dastkar_push`) | **16 of 16**; worker about 66 MiB; no installation ID in its log |
| `drill.sh` | **74 checks ok**: no registration or unsent push survives the new signing key |
| Key rotation with the stack running, then push switched off | site and worker stopped and registrations gone; the worker removed |

Found by tests and review, and fixed: the trigger judged a registration by the transaction's start time; the worker's role could read message previews, a shop's telephone and notice texts; an answer about one registration (Apple's key missing, a bare `403` or `404`) paused all sending; a phone that was registering again could be deleted; two accounts registering one phone at once could leave it with the older sign-in; switching push off left the worker running.

The 640-test run came before the last fixes, which changed only `push`, the role grants and the deployment scripts.

**Not tested:** a real Firebase project or phone, so no delivery, background display or permission prompt; the accepted installation ID format is an assumption; a recovery with push switched on (since rehearsed, below); a real server; the Flutter, `catalog`, `marketplace` and `reviews` suites; the other end-to-end scripts; the off-site test.

### Stage 13.1A closure checks (22 December 2026)

Asked for by the owner before the migration decision. Stand-in Firebase and disposable databases only.

| What | Result |
|---|---|
| `push`, `notifications` and seven `accounts` modules | 179 run, all passed; the `accounts` modules again with push switched on, 94 run, all passed |
| `moderation` notice, API and resolution tests | 63 of 63. Four checks that searched a response for internal ids as text now compare the exact response or audit entry; each fails when a leak is planted |
| New: two phones on one account; the Customer's side of one push per unread conversation | passed; the two-phone test fails if sign-out or refresh stops being limited to its session |
| `rehearse.sh push` | **26 of 26**: now includes a real conversation both ways, so the worker judged message notices with only its own database rights; about 65 MiB; no installation ID in its log |
| `rehearse.sh push drill` (new: the recovery drill with push on) | **89 checks ok**, 53 integrity checks: the worker stays stopped from the restore until the recovery is finished; the restored set holds a phone and an unsent push, both gone after `rotate-key`; nothing old is sent; a new sign-in registers and receives |
| `drill.sh` with push off | **74 checks ok**, 53 integrity checks |
| `rehearse.sh roles` | **78 of 78** |

**Found in the drill itself.** Its damaged private archive was made by cutting it in half. With only a few pictures that removes nothing but padding, so the restore rightly accepted it and the drill stopped. It now cuts inside a picture. Also observed: `tar` accepts an archive cut between or inside its entry headers, so the check made before anything is written cannot notice every cut of a picture archive; the picture checksums compared after the restore are what would catch a lost file (read in `tools/restore-set.sh`, not exercised).

The closure checks did not use a real Firebase project or phone, or start the real database. Not run: the Flutter, `catalog`, `marketplace` and `reviews` suites, and the off-site test (its scripts are unchanged).

## Stage 13.1A: migration applied to the real database (22 December 2026)

Authorized by the owner, who approved Stage 13.1A: `push` 0001 only. No commit, push, Firebase registration or Flutter work.

| Step | Result |
|---|---|
| Starting point | HEAD and remote `main` `1f8b507`; 27 changed and 19 new files, matched by name; 64 migrations applied, exactly one pending |
| Writers | none: no Django process, listener on 8000 or 8001 or scheduled task; the database container was stopped and, once started, had no other session |
| Backup | `dastkar-20261222-200352.dump` in `DastkarBackups\premigration-20261222-200338`, readable only by the owner and the system; verified by the backup script; private pictures (1 file) copied beside it. `backend/media` does not exist |
| Restore check | restored into a throwaway database held in memory: all 1527 baseline entries present and every table's content hash equal; 28 `CHECK` and index definitions re-spelled, identical once string casts are removed |
| Rehearsal on that copy | 64 to 65; nothing removed; `integrity.sql` 53 of 53 |
| Applied | 64 to 65, none pending; the same 91 changed or added entries as the rehearsal |
| Before and after | nothing removed; every existing table's content unchanged, accounts, token records, notices and business data included. Changed: the ID counters of permissions, content types and migrations. Added: four empty `push_` tables with their columns, constraints, indexes and three unused ID counters; the `push_enqueue` function and trigger (enabled, `AFTER INSERT FOR EACH ROW` on `artisans_notification`); 16 permissions; 4 content types; 1 migration row. Private pictures identical |
| Push | provider `off`, no push setting in `backend/.env`; every push table empty and its ID counter never used, so nothing was queued |
| Checks | `check --database default` no issues; `makemigrations --check` no changes; `check_media` 1 named, 0 missing; integrity reads 53 of 53 (write probes not run on the real database) |

Not done: no sign-in or other request was made against the real database, so the new code has not been exercised on it. No test suite was rerun and no test data was created. The throwaway database was removed and the database container stopped again.

**Open for Stage 13.5, before live deployment:** the check made before a restore writes anything accepts some picture archives that were cut short **before** they were encrypted (damage to a finished set is still refused by its checksums and encryption; `tar` does not notice a cut between or inside entry headers). The checksum comparison after the restore should catch a lost file; that was read in `deploy/tools/restore-set.sh`, not exercised.

**Approval.** On 22 December 2026 the owner approved the Stage 13.1A migration checkpoint, marking the stage complete, and authorized its commit and push. No test or migration was run to close it. The limits above stand: no real Firebase project or phone; offline sign-out; cleanup scheduled only by the server stack, which is deployed nowhere; and the open backup-archive validation item.

## Stage 13.1B: push in the Android app (22 December 2026)

Authorized: the Flutter side, with no Firebase account, live push, paid service, real migration, commit or push. The phone's push service is simulated (`test/fake_push.dart`).

| What | Result |
|---|---|
| `flutter analyze` | no issues |
| `test/push_test.dart` | 36 of 36. Four safeguards were each removed on purpose and caught: a void release, the reference's shape, a tap while signed out, finishing an offline sign-out |
| The same with the app, notification, messaging, navigation, flow, API, report and cart tests | 286 passed |
| `test/live_push_test.dart`: the app's client against a real server on a throwaway database | passed: register, open a real reference, `404` for an unknown one, off, on, sign-out; then a second account on the same phone after an offline sign-out, and the first one's release arriving late leaves the second's registration. The server's device table checked at each step |
| Android debug build without `google-services.json` | built; merged manifest has the new ID, minimum SDK 24, both Firebase flags, and only the added permissions notifications, wake lock, network state and Firebase receive |
| That build on the emulator (`Medium_Phone_API_37.0s`, Android 17) | starts at the welcome screen; no crash, one expected "no default options" warning |
| `integration_test/push_adapter_emulator_test.dart` | with a temporary fake configuration file the Gradle plugin builds and the real adapter starts and reports no permission; without the file, no push. Nothing was registered |
| Android release build (throwaway key, placeholder HTTPS address) | built, 61.6 MB |

A review then found three gaps the simulated service had hidden: a registration whose answer was lost was never unregistered; a tap that started the app while signed out could open for the next person to sign in; and returning to the app at the welcome screen never retried a release. Each got a test that failed first, then a fix. The analyzer, both test rows and the debug build (from the owner's terminal, then launched on the emulator) were run after the fixes.

**Closing checks (22 December 2026).** The owner asked whether a pending offline unregistration could remove the next account's registration. It could: the adapter stopped waiting for Firebase's `unregister` after 30 seconds, and the SDK (26.0.3, read in its bytecode) runs it apart from `register`, so a late one could take the next account's registration while its switch still said on. The app now keeps the running call and registers nothing until it has ended. The new test fails when that wait is removed. After this change the analyzer, both test rows, the live contract test and the debug build were run again; the release build and adapter test ran before it. The minimum Android version is unchanged: SDK 24 (7.0), Flutter's default; building now also needs SDK Platform 34.

**Approval.** The owner accepted Stage 13.1B on 22 December 2026 on these conditions and authorized its commit and push. Open: a live test with real Firebase, and a new iOS compile check (passed later, see Stage 13.6).

Not tested: a real Firebase project, registration or delivery; a tap on a real notification; the system permission question; the signed-in app with push on a device; iOS, including whether it still compiles with the new packages. The full Flutter and Django suites were not rerun; no backend file changed. The Kurdish and Arabic texts are drafts.

## Stage 13.6: local iOS preparation (22 December 2026)

On Windows only, before the commit: no CI run, no iPhone, no Firebase registration, no database.

| What | Result |
|---|---|
| `test/reinstall_test.dart` (a stand-in Keychain behind the real `SecureStore`) | **7 passed**. Before the change the 5 iPhone cases then written failed and the Android case passed. The seventh pins the removal to the app's own Keychain service; it failed when the removal was deliberately widened |
| `test/ios_permission_text_test.dart` (the three strings files and the Xcode project, read as text) | **2 passed**; both failed before the files existed |
| `flutter analyze` | no issues |
| The two files above with the push, app, API, flows, messaging, notification, cart, checkout, report and admin navigation tests | **307 passed** |
| Before the commit (23 December): the whole Flutter suite | **623 passed**, 5 skipped |
| `flutter build web` (the store now imports `dart:io`) and `flutter build apk --debug` | both succeeded |

**The iOS build (23 December 2026), after the commit.** One manual run of [`ios-build.yml`](../.github/workflows/ios-build.yml): [run 51173360426](https://github.com/MahmoodKosrat/dastkar/actions/runs/51173360426), commit `9e25d1f`, first attempt, no retry.

| What | Result |
|---|---|
| Runner | `macos-26`, Xcode 26.6, Flutter 3.50.1 (archive checksum verified) |
| `flutter pub get --enforce-lockfile` | passed |
| `flutter build ios --release --no-codesign` | **succeeded**: `Runner.app`, 24.9 MB, unsigned; Firebase fetched through Swift Package Manager |
| The three permission texts inside the built app | present (`en`, `ar`, `ckb`) |
| Files in the checkout changed by the build | two untracked `swiftpm` folders made by Xcode's package manager on the runner; no tracked file changed |
| Duration | job 4 min 8 s |
| Build warnings | only that code signing is disabled |

The log does not print the Firebase version. The run kept no artifact, so there is no app to install. **This shows compilation and bundling only.**

**Firebase on iOS, as inspected before the build:** `firebase_core` 5.3.0 and `firebase_messaging` 17.2.0 ask for iOS 15.0, the project's own minimum and Flutter's. On a Mac with Xcode, Flutter uses Swift Package Manager by default (it reads as off on Windows only because Xcode is absent), and they take Firebase 13.3.0, which needs Xcode 26.2 or later; the Stage 13.4 runner had 26.6. That Stage 13.4 went the same way is inferred: there is no Podfile and the build left no changed file. Without a Firebase configuration the messaging plugin still hooks the app delegate at launch but does not register with Apple's push service; the app has no push entitlement or background mode and never starts Firebase on iPhone.

**Found:** on iOS 15 and later the app's photo picker is the system one, which asks for no permission, so the photo permission text may never be shown. It stays because Apple expects it of an app that links the photo library. Whether an iPhone offers Kurdish Sorani as a language for it was not established.

**Not tested:** anything on an iPhone, including the Keychain removal against the real Keychain and whether the permission texts are ever shown. The Django suite (no backend file changed) and the emulator tests were not run (in the emulator tests only `const` became `final`).

**Deferred by the owner, the physical iPhone test** (both installs signed by the same team with the same bundle identifier, or the welcome screen appears without proving anything): sign in; delete the app and install it again, expect the welcome screen; sign in, close and reopen, expect to stay signed in; install a newer build over it, expect to stay signed in.

## Phase A, Stage A.2: account self-service backend (23 December 2026)

Throwaway PostgreSQL and media folders only; the real development database and media were not touched. No migration (`makemigrations --check`: no changes).

| What | Result |
|---|---|
| New: `accounts.test_self_service` (at first 31: own details, password change, sign out everywhere else, push registration, races) and `deliveries.test_names` (6: names on past orders and attempts) | **37 passed**; before the code existed 35 failed and the other two checked too little (one was tightened) |
| The whole backend suite | 1,558 tests, **3 failures**, all in two older tests that assumed only the language can be changed; both were updated to the new rule |
| After that update: `accounts.test_api` with the two new modules | **76 passed** |
| `deploy/rehearse.sh push` on rebuilt images, with a new password-change case under the restricted database roles | **32 passed**, 0 failed |
| Two fixes after review, each with a test seen failing first: staff got a different answer for a right and a wrong password on `PATCH auth/me/`; renames had no rate limit | then all of `accounts` and `push` with `deliveries.test_names`: **248 passed** |
| Check before approval: the whole backend suite on a fresh PostgreSQL 17 database, after every code change above | **1,559 passed**, 0 failed, 0 skipped (about 70 minutes); `check`: no issues; `makemigrations --check`: no changes. The push rehearsal was not repeated: it ran before the two fixes above, which change only `PATCH auth/me/`, and it does not call that |

**Not tested:** the Flutter app (no app file changed, and it has no screens for this yet); `rehearse.sh push drill` (the queue, worker and recovery code did not change); the other live `e2e` scripts.

**Limits:** a name typed into the database from a server shell is not audited, so it shows on old orders too. A restored backup brings back old passwords; the off-server record now says which accounts changed theirs.

## Phase A, Stage A.3: account screens in the app (23 December 2026)

Flutter only: no backend file changed and no migration. The server ran on a throwaway database in a PostgreSQL container of its own, with throwaway media; the development database container stayed stopped.

| What | Result |
|---|---|
| New `test/token_replacement_test.dart` (26: requests running into a change of tokens, lost replies, sign-out while one is in flight, the session) | passed. Run first against a naive version, where they showed the phone signed out by its own change, a change sent without waiting for a running refresh, an orphaned session and a retry under another account |
| New `test/account_test.dart` (19: who sees what, validation, loading, errors, three languages, a narrow phone) and one case in `test/push_test.dart` | passed |
| `flutter analyze` | no issues |
| The whole Flutter suite | **669 passed**, 6 skipped (the live tests), none failed |
| New `test/live_account_test.dart` against a disposable server | passed: the real `password_changed` and `token_not_valid` refusals are retried, other sessions end, requests running across a change succeed, a lost answer signs out and the new password works |
| New `integration_test/account_emulator_test.dart` on the Android emulator, one run per language | passed in English, Kurdish and Arabic, including opening the session again from the phone's secure storage (not a process restart); screenshots checked for right-to-left layout |

A last review found two gaps, each fixed with a test seen failing first: a lost reply arriving after someone else had signed in touched that new session, and a refused password stayed in its field. The live test and the emulator runs came before these two fixes; the analyzer and the whole suite ran after them.

The first English emulator run failed in the journey script, not the app (typing again into the same field after the keyboard closed does nothing); the script now taps the field first.

**Final device check** on the finished code, English: the real app (`flutter build apk --debug`, not a test harness) on the Android emulator, driven through `adb` against a fresh throwaway database. No app code changed, so the suite above was not repeated.

| Step | Result |
|---|---|
| Change the password with a wrong current password | refused (`400`); all three password fields empty |
| Change it with the right one | changed, the app stayed signed in; the server raised the session version and ended both earlier refresh tokens |
| `am force-stop` (no `dastkar` process left), then launch with the app's data untouched | a new process, opened signed in; no sign-in recorded and no new token issued |
| Stopped again, launched after the 15-minute access token had expired | one `401`, the stored refresh token was exchanged, opened signed in; no sign-in recorded |
| Sign in through the API with each password | old refused (`401`), new accepted |

**Not tested:** real push delivery after a password change (no live Firebase; the server's move of the registration was rehearsed in A.2), iPhone, a physical phone, the web build, and the lost-reply message on a device (covered by the unit and live tests). The backend suite was not run again.

## Phase A, Stage A.4a: email verification and password reset, backend (23 December 2026)

Throwaway PostgreSQL, media folders and rehearsal stacks only, with Mailpit; the development database container stayed stopped. One new migration, `accounts` 0016. No real mail provider.

| What | Result |
|---|---|
| New: `accounts.test_email_schema` (11), `test_email_flows` and `test_email_worker` (44), `test_email_staff` (12), `test_email_recovery` (19) | passed; each group seen failing first |
| The whole backend suite, before the recovery-hold fix below | **1,645 passed**, 0 failed, 0 skipped (53 minutes); `makemigrations --check`: no changes |
| Migration rehearsal: a database filled by the previous code, dumped, restored to a copy, then migrated, reversed and reapplied | account data identical at every step; staff-made accounts flagged `unchecked`, nobody verified; old passwords sign in; the reverse is refused while an account waits for activation |
| `rehearse.sh push` | 32 passed |
| `rehearse.sh roles`, with 20 new checks of `dastkar_mail` | 97 passed |
| `rehearse.sh mail` (new): `email_e2e.py` over HTTPS, the worker sending to Mailpit | 25 passed; 12 codes, request ids and passwords searched for in every log, none found |
| `security_e2e.py` and `orders_e2e.py`, each on a fresh stack | 316 and 181 passed |
| `rehearse.sh jobs` and `offsite` | 17 and 47 passed |
| `rehearse.sh push drill`, with email state in the backup | complete: the restore brought that state back, and `rotate-key` replaced the code key and left no code, queued email, verification or open recovery; 53 integrity checks |

The rehearsals ran before two last fixes, found in review and seen failing first: the dispute endpoint answered differently for a right and a wrong staff password (staff are now refused first), and a holder could not see that a recovery of theirs was open (`recovery_open`). Neither touches what the rehearsals exercise; the full suite ran after them.

**Failed first attempts:** the mail script read Mailpit's plain "ok" as JSON; the first rehearsal stack had no product pictures, which the jobs and drill steps damage on purpose; and the aborted drill left that stack marked "recovery not finished", which `up` rightly refused. A rehearsal folder made before this stage (`~/DastkarRehearsal`) has no `DB_MAIL_PASSWORD`: add the line or use a new folder.

**Not tested:** a real mail provider; `accounts` 0016 on a copy of the real database (required before applying it there); the mail worker held back while a restore is unfinished (the drill ran with email off; the start logic is shared with push); the app, where no file changed. The create-account screen and `test/live_api_test.dart` still send a password and are refused until A.4b.

**Limits:** someone with many verified accounts of their own could use up a day's security-notice budget (reset requests cannot); whoever controls the mail worker or the mail provider can read codes; an invitation dropped by a budget or a long outage is not sent again (the holder uses "forgot password"); a wrong code on a reset for a verified address costs one more row lock, a difference of about a query's time; registration and email changes still reveal that an address is taken.

### Final check before approval: the recovery hold (23 December 2026)

**Confirmed defect:** `recover_account start` set the 72-hour deadline whatever happened to the warning, so the hold could run out with the mail worker stopped and nobody told. The warning could also be lost for good: after 24 hours in the queue, three failed sends, a used-up budget, or the daily prune; and a send that reported nothing sent counted as sent. An account whose verified address had since been changed, or cleared by a restore, was treated as never verified.

**Fixed:** the hold starts when the mail server takes the warning; until then `finish` is refused; the warning is never given up; the address last verified is warned; an address verified during the hold stops the recovery. Only an account that never verified an address is held from the request, which `start` says and the audit records. A review of the fix then found that a warning retried without end was charged to the shared notices budget each time, so a long outage would have used up the day's notices and dropped other accounts'; a failed warning now gives its charge back. `accounts` 0016 was edited in place (never applied to the real database): `EmailRequest.recovery` and `sent_at`, and `AccountRecovery.ready_at` may be empty. The mail worker's database rights are unchanged.

| What | Result |
|---|---|
| Eleven new cases in `accounts.test_email_recovery`, time simulated by moving every stored timestamp back | each seen failing first, then passed |
| `accounts` and `dastkar`, on the finished code | **351 passed**; `makemigrations --check`: no changes |
| Migration rehearsal again, on a restored disposable copy | account data and audit history identical at every step; old passwords sign in; an invitation works; the reverse is refused while an account waits |
| `rehearse.sh mail` again, on a fresh stack, now with the worker stopped and started again (before the budget fix, which changes only what a failed send does) | **29 passed**: with it stopped the recovery could not be finished and nothing arrived; once started the warning arrived and the restricted role recorded it. No code, request id or password in any log |

**Not repeated:** the full suite (the change stays inside the email and recovery code) and the other rehearsals; the restore drill's seed SQL was checked against the new columns by reading, not run. **Not tested:** 72 real hours, and a real mail server. If one refuses the old address for good, that recovery cannot finish; if it accepts the warning and returns it later, the hold has still started.

**Approved** by the owner on 23 December 2026. The restore drill is still due, on the final Phase A code, in A.6.

## Phase A, Stage A.4a: email limit hardening (23 December 2026)

A security review of the A.4a commit found three weaknesses: one stranger could use up an address's "forgot password" requests; a few addresses could use up the day's code emails for everyone; and security notices were thrown away once their budget ran out. Disposable databases, media folders and rehearsal stacks only. No migration and no new database right.

**Fixed:** limits by client network, by network and address together (3 an hour, 5 a day) and by address (10 a day), where a refused request counts against nothing further; a daily limit per account (`DJANGO_EMAIL_DAILY_PER_ACCOUNT`), charged together with the shared budget or not at all; notices kept until sent, warnings first with an allowance of their own, accounts taking turns.

**The owner then approved** the limit of 5 a day per network and address, and required that a new request never end a code already sent and that a recovery warning never be discarded for delivery failures. The first needed a change: a fourth live code retired the oldest, so three later requests ended the owner's code; that cap of three is gone. The second already held for the daily cleanup, the budgets and failed sends, except that the attempt counter would have overflowed after 32,767 tries and blocked the warning for good; it now stops there.

| What | Result |
|---|---|
| New limit tests, first run | seen failing first (15 failures and 1 error) |
| `accounts` and `dastkar`, before the two changes above | **365 passed**; `makemigrations --check`: no changes |
| `rehearse.sh mail` on a fresh stack, before the two changes above | **35 passed**, among them: a fourth request refused through the proxy; a notice kept while its budget was used up and sent afterwards; code mail counted per account by the restricted role. No code, request id or password in any log |
| The two changes, first run | the owner's code refused after others' requests, and the counter overflowing, both seen failing first |
| All `accounts.test_email_*`, on the finished code | **115 passed**; `makemigrations --check`: no changes |
| `rehearse.sh mail` on a new stack, on the finished code | **35 passed**, 0 failed; none of the 12 emailed codes, request ids and addresses it searched for is in a log |

One earlier test was changed on purpose: the live-code test now expects every code to stay usable. Sixty failed sends with the daily cleanup in between, and a request over the account's limit, already behaved as required.

**Not repeated:** the full suite (its last run, 1,645 passed, was before the recovery-hold fix) and the other rehearsals. The mail rehearsal does not exercise the last two changes; the focused tests do. **Not tested:** a real mail server.

**Limits:** two client networks, or someone on the owner's public address, can use up an address's day, so no new code is sent until it passes; about 8 accounts can use up the day's reset emails, and 7 the verification and activation ones; notices can wait days while their budget stays used up; an ordinary notice is still given up after three failed sends; failed sends count against an account's daily codes; a warning the mail server always refuses, or a notices budget of 0, means that recovery never finishes.

**Approved** by the owner on 23 December 2026, subject to the last mail rehearsal, which passed.

## Phase A, Stage A.4b: email screens in the app (23 December 2026)

Flutter only: no backend, deployment or package change. A disposable database in a scratch PostgreSQL container, scratch media, Mailpit, the mail worker and an Android emulator. No real email provider.

**Built:** "Forgot password" on the sign-in screen (also the first password of an invited or recovered account), "Verify email" in Profile, the recovery banner and objection, and ordinary accounts created by Admins without a password.

| What | Result |
|---|---|
| New tests of new behaviour | seen failing first; checks of what already held (small screens and right to left, error wording, an Admin account's password) passed when first run |
| Whole Flutter suite, before the corrections below | **706 passed**, 8 live tests skipped (before: 669 and 6); `flutter analyze`: no issues |
| `test/live_email_test.dart`, before the corrections below | **2 passed**: verification, reset, invitation activation and the objection, codes read from Mailpit |
| `test/live_api_test.dart`, `live_ui_test.dart`, updated for accounts without a password | passed; run before later edits to the sign-in step, the text field (digits) and the objection, which the suite, the live email test and the emulator runs cover |
| `integration_test/email_emulator_test.dart`, before the corrections below | passed in English, Kurdish Sorani and Arabic, two app launches each, no layout or runtime exception; all 36 screenshots looked over |

The emulator runs showed that the saved reset survives a real app restart, the Admin's form has no password, and the banner goes once the owner cancels the recovery.

**Found and fixed while verifying:**

- An automatic security review: after an objection the app remembered it, so a later recovery in the same session would have shown as already on hold, without the button. The app now remembers nothing and offers the objection whenever a recovery is open. Test first.
- Two messages said a code was on its way, which a used-up daily budget makes untrue; they now say it should arrive (reworded again below).
- The code field kept Arabic digits on screen (it sent them correctly); it now shows Western digits, as the phone field does.

**Not tested:** a real mail provider, iPhone, a physical phone, a screen reader; unanswered requests only in widget tests; no native-speaker review of the Kurdish and Arabic texts. The backend suite was not run (no backend file changed).

**Limits:** until a mail provider is configured, "Forgot password", "Verify email" and an Admin's creation of an ordinary account answer that email is not available; for 15 minutes "Forgot password" opens on the address of the unfinished reset, whatever is typed on the sign-in screen ("Ask for a new code" changes it); an Admin cannot see who has not activated; no support contact is configured (due before the pilot release).

### Corrections after the conditional approval (23 December 2026)

| Correction | Checked by |
|---|---|
| The recovery warning is part of every signed-in page, so dialogs, sheets and menus cover it | widget tests: three pages over the frame, a dialog, the objection screen (no second button), typed text kept when the warning comes and goes, status bar and open keyboard |
| Audit labels in three languages for verification and recovery entries (started, objected, cancelled, finished, the identity checks, the missing warning) | widget tests with the entries as the server writes them |
| No email message promises delivery | a test of the request messages in all three languages |
| Found in review of this change: with the warning on every page, a page could be opened over a form still saving, and the late answer closed that page and left the form stuck. Pages that close or replace themselves after waiting now remove their own page (`closePage`, `replacePage`), in Customer, Artisan and Driver screens | widget tests: a late save in "Edit your details", and the two helpers with a page on top; the screens' ordinary closing by the existing suite |
| A conversation under the warning on a small phone with the keyboard up | widget test: no overflow, nothing counted as read |

New tests seen failing first, except the dialog check and the conversation check, which passed when first run. Whole suite on the finished code (run again after the closing fix): **720 passed**, 8 live tests skipped; `flutter analyze`: no issues. The backend was not changed. The emulator journeys and live tests were not repeated, so the warning's new place and the new wording have not been seen on a device.

**Approved** by the owner on 23 December 2026. Final Android verification of navigation and the recovery warning is due in A.6, on the final Phase A code.

## Phase A, Stage A.5a: session management, backend (24 December 2026)

Throwaway PostgreSQL, media folders and rehearsal stacks only, with Mailpit; the development database container stayed stopped. One new migration, `accounts` 0017. No app file changed.

| What | Result |
|---|---|
| New `accounts.test_session_list` and new `push` cases | each group seen failing first; the race tests passed when first run, then failed (3) with the re-check under the lock removed |
| The whole backend suite, before the `changepassword` fix below | **1,714 passed**, 0 failed (61 minutes); `makemigrations --check`: no changes |
| Migration rehearsal from `accounts` 0015 and from 0016: apply, reverse, apply | data tables identical at every step; tokens from before refused (`401`), no session row made from them; a new sign-in works |
| `security_e2e.py` and `orders_e2e.py`, each on a fresh stack | 316 and 181 passed |
| `rehearse.sh roles`: the push role reads four columns of the new table and changes nothing, the mail role reads none | 104 passed |
| `rehearse.sh jobs` (an expired session row removed, a live one kept), `push`, `offsite` | 18, 32 and 47 passed |
| One real `rotate-key` | 8 session rows before, 0 after; access (not yet expired) and refresh tokens of three sessions refused; a new sign-in works |
| The unchanged app's live tests against the new server, email on | `live_account` 1, `live_api` 1, `live_email` 2 (the recovery objection included), `live_ui` 1: all passed, no server error; its sessions are stored as `unknown` |
| The mandatory rollback procedure, on a disposable stack, to the previous version (Stage A.4b) | **20 passed, 1 failed** (below). Without the procedure, a session ended on its own was accepted again: access and refresh `200` |

With the procedure, the ended, logged-out and live sessions were all refused (`401`, access tokens not yet expired), also with the old signing key put back, and stayed refused after rolling forward. Only the mail worker was running: push was off, so stopping the push worker was not exercised, and `purge_push` was checked against a row inserted by hand.

**Found by the rollback check:**

- The written step 6 failed: `manage` does not start the database that step 3 stops. The document now runs `migrate` first; the check was run again from a clean stack.
- `finish-recovery` leaves outsiders on `503` until `reopen` is run once more: it exports the recovery's allow-list and the restart inherits it. There since Stage 13.3, after a restore too; the site stays closed, so nothing is exposed. The drill did not see it because it writes `ALLOW_FROM` into its environment file, which overrides the inherited value. **Remedy in use:** run `reopen` again and check from an address outside the allow-list (tried: `200`); written into [database-backup.md](database-backup.md#rolling-back-the-code-past-phase-a5-mandatory). `deploy/dastkar.sh` is not changed in A.5a: the correction (unset `ALLOW_FROM` before that restart, with a drill check that removes the line) is approved as remediation stage 3, before A.6.

**Failed first attempts:** the first full suite had 12 failures and 1 error: the request check also judged the row's expiry by the server clock (removed there, test first), tokens were created inside counted query blocks, one test expected an access token to work after logout, and the notification summary now takes one more query. `rehearse.sh jobs` stopped on a stack with no product pictures (run `orders_e2e.py` first). `rehearse.sh destroy` leaves the mail container of a stack started with email on (removed by hand).

**Not run:** the live tests `live_push_test`, `live_reviews_test` and `live_reports_test`. The push server code changed; it is covered by `push/tests.py` and the 32 push rehearsal checks, not by the app's live test.

**Not tested:** the restore drill, although `rotate-key` now also clears sessions (due in A.6); `accounts` 0016 and 0017 on a copy of the real database (required before applying them there); the rollback on a real server; real push delivery and a real mail server; a physical phone; app screens for sessions (none until A.5b).

**Limits:** ending a session works from the next request; "last used" is accurate to about 15 minutes; a push already handed to Firebase still arrives.

**Approved** by the owner on 24 December 2026, subject to the check below.

### Final check: `manage.py changepassword` (24 December 2026)

A one-off check in a throwaway database, with the real command and the stand-in for Firebase. **It failed: a security defect.** The last commit before A.5a behaves the same, so A.5a did not introduce it.

| After `changepassword` | Result |
|---|---|
| Old access token | refused (`401`) |
| Old refresh token | **accepted** (`200`), and again with the one it returned; the new access tokens are refused |
| Push to a phone registered before | **sent**; refreshing also extends the registration |
| Session list after signing in with the new password | the old session is still listed |
| Then suspending and reactivating the account | old refresh token `401`, no push |

The password hash is checked only for access tokens: refresh and the push worker go by the account's session version and the session row, and `changepassword` changes neither. Every other path that changes a password raises the version. The command needs server access.

### Fix (24 December 2026)

`accounts` now has its own `changepassword`, listed before `django.contrib.auth`: it saves the password, raises the session version once, and ends the sessions and phone registrations the way a password reset does. Disposable databases only.

A first version wrapped Django's command in one transaction. The serious fault: Django's whole-row save put back whatever changed while the password was typed, so an account suspended during the prompt came back active. It also held, at the prompts, the read lock a plain `SELECT` takes on the accounts table: that does not stop sign-ins or updates, but a migration would have had to wait, with later queries queued behind it. The command now asks first, then locks the account, reads it again and saves only the password.

| What | Result |
|---|---|
| New tests: old access and refresh tokens, session rows, Super Admin, other accounts, a mistyped password, phone registrations | the three security cases seen failing first |
| New tests: no transaction or table lock at either prompt; a suspension made meanwhile stands | both seen failing on the first version |
| A password change in the app | raises the version once and keeps this session and its phone |
| `accounts`, `push` and `dastkar`, on the finished code | **458 passed**, 0 failed, 0 skipped; system check clean, `makemigrations --check`: no changes |

**Not repeated:** the full suite (1,714 passed before this change) and the rehearsals, since no push, revocation or deployment code changed. The order of `INSTALLED_APPS` did change, and every app loads it: only `accounts`, `push` and `dastkar` ran after that (building their test database applied every migration in the new order); the upgrade rehearsal from 0015 and 0016 used the old order. **Not tried:** the command on a deployed stack, under the server's database role, or a real phone. **Limit:** it writes no audit entry, as before.

**Approved** by the owner on 24 December 2026. The final integrated regression and the restore drill are due in A.6, on the finished Phase A code.

## Phase A, Stage A.5b: signed-in devices in the app (24 December 2026)

Flutter only: no backend, deployment or package change. A disposable database in a scratch PostgreSQL container, scratch media and an Android emulator. The development database was not used.

**Built:** Profile → "Signed-in devices" (every role), signing one out with the current password, read-only for the Super Admin, the platform named at sign-in and registration, three languages.

| What | Result |
|---|---|
| New `test/sessions_test.dart` (26 tests) and one new line in `account_test.dart` | written first; they did not compile until the calls, strings and screens existed. Only the duplicate-row test was then shown to fail for its own reason (its guard removed) |
| Among them: the platform on sign-in and registration only; paging, with a sign-in that moved to the next page listed once (seen to fail without that guard); every refusal; a lost answer sends exactly one request; a list or a sign-out answered after another account signed in changes nothing; a session ended elsewhere returns to Welcome; three languages at widths 320 and 390 | passed |
| The whole Flutter suite, on the finished code | **746 passed**, 9 live tests skipped (before: 720 and 8; the ninth is the new two-client case); `flutter analyze`: no issues |
| `test/live_account_test.dart` against a disposable server, with a new two-client case (two API clients, not two running apps) | **2 passed**: each lists the other (as Android and as iOS); a wrong password, the session in use and another account's session are refused and change nothing; ending one signs it out on its next request, both ways; an answer thrown away after the server acted was not sent again; the Super Admin can end none |
| `integration_test/sessions_emulator_test.dart`: the app, with the other sign-ins made over HTTP | passed in English, Kurdish Sorani and Arabic, no layout or runtime exception; all 15 screenshots looked over |

An answer for another account is dropped by what was already there: the API client's sign-in counter, the paged list's account epoch and the navigator rebuilt when the account changes. The two tests of it passed on their first run.

**Changed after the emulator runs:** the sign-out page said "That device is signed out." before anything had happened; it now reads "This signs that device out." The English screenshots show the earlier sentence. Kurdish and Arabic are unchanged.

**Not run:** the other live tests (`api`, `ui`, `email`, `reviews`, `reports`, `push`); the backend tests (no backend file changed). **Not tested:** iPhone, a physical phone, a web browser (where the new header needs the A.5a server), a screen reader, more than one page of sessions against a real server or a device, the Super Admin's view on a device; no native-speaker review of the Kurdish and Arabic texts.

**Limits:** phones signed in before this version show "Unknown device" until they sign in again; two devices of one kind differ only by their times; with more than 25 sessions the one in use can be on a later page, and one that moves up to the first page while more are loaded is missed until the list is read again.

**Approved** by the owner on 24 December 2026. The final integrated regression and the restore drill stay due in A.6, on the finished Phase A code.

## Category suggestions (24 December 2026)

On the working tree above `8b075d8`.

- **Backend, full suite:** 1,727 tests, 1,726 passed and 1 failed: `messaging.test_lock_audit`, because `catalog/services.py` gained two row locks. They were checked against the other lock takers and added to the audited list with the reason. `messaging.test_lock_audit` and `catalog` then passed, 61 of 61. The full suite was not run again after that test-only change.
- **Flutter:** analyzer clean; 750 passed, 9 skipped (they need a live server), 4 of them new.
- **Migrations,** on an empty disposable database: `catalog` 0003 and `accounts` 0018 applied, reversed with a suggestion and its audit entry present (the table and its rows go, the audit entry stays) and applied again.
- **Real database,** read-only look: 65 migrations applied; `accounts` 0016 to 0018 and `catalog` 0003 are not.
- **Not run:** a rehearsal on a restored copy of the real database, the database-role rehearsal, `integrity.sql`, live end-to-end scripts, simultaneous requests, and the new screens on a phone or emulator.

### Corrections and verification (later the same day)

Owner's corrections: rejection needs a reason, typed text survives failures, a guard on reversing `catalog` 0003, and proof of the rest. All on a throwaway PostgreSQL container and throwaway media folders.

- **Fixed, each seen failing first:** rejection without a reason was accepted; a second, different answer with the same decision was silently dropped; a suggestion sent while the account was being suspended or losing the role was still stored; reversing 0003 dropped the rows; the manager's note was lost when the request failed; in the other writing direction, user-written text put its full stop at the wrong end (seen on the emulator; fixed on both screens and on the audit entry of a suggestion, other audit reasons are unchanged); closing the manager's box with Android Back after a lost answer left the old list; an Artisan retrying after a lost answer was told the name exists but not shown it.
- **Backend, targeted:** `catalog` (with the new `test_concurrency.py`), `messaging.test_lock_audit`, `accounts.test_rbac`, `dastkar.test_params`, `dastkar.test_hostile_input`: 132 passed.
- **Simultaneous requests:** the five-waiting limit, the last place, one name sent four ways, opposite answers and the same answer twice hold on separate connections (the suggestion and concurrency tests passed three runs in a row).
- **Row locks, read from PostgreSQL** with foreign-key checks forced: a suggestion holds only the Artisan's account (`NO KEY UPDATE`); an answer holds the suggestion (`UPDATE`) and the administrator's key (`KEY SHARE`), nothing on the Artisan.
- **Flutter:** analyzer clean; 256 passed in the suggestion, catalog, app, email, reviews, delivery, marketplace and admin centre test files.
- **Emulator** (API 37, throwaway server): both screens and the audit log in English, Kurdish Sorani and Arabic; a restricted Artisan suggested; with the network off, the Artisan's text and the manager's reason stayed and could be sent again; older application entries read "Waiting for review » Approved" (all three languages). The text-direction fix was checked on the manager's screen in Arabic and English and on the audit log in English. Typing on the device was in English; the repeated-name, five-waiting and already-answered messages, and the two lost-answer fixes, are covered by widget tests only.
- **Not run:** the full suites again (due in A.6), a rehearsal on a restored copy of the real database, the database-role rehearsal, `integrity.sql`, live end-to-end scripts.

### Pre-commit checks (same day, after the owner's technical approval)

On a restore of a fresh verified backup (`scripts/backup-db.ps1`, 65 migrations), in a disposable in-memory PostgreSQL container. The real database was only read (a dump and migration counts).

- **Migrations:** `deploy/roles.sql`, then `migrate` as `dastkar_owner` applied exactly `accounts` 0016, 0017, 0018 and `catalog` 0003, then `roles.sql` again. 50 of the 53 earlier tables are identical over their earlier columns; `django_migrations`, content types and permissions gained rows. 0016 marked one staff-made account `unchecked` (a staff account, not the Super Admin; no effect while it is staff). The one private file is present.
- **Roles:** `e2e/roles_e2e.py` (run from the host against the copy, not inside the compose rehearsal): 104 passed. On the new table the server reads and writes, the backup role reads, push and mail have nothing. As `dastkar_app` a suggestion and its answer work (rolled back), and the database refuses a repeated waiting name, a rejection without a note, an answer without a decider and dropping the table.
- **Integrity:** `e2e/integrity.sql` 53 of 53 before and after; the three changes to the Super Admin are refused.
- **Rollback guards,** on clones: `catalog` 0003 refuses with one suggestion and reverses and reapplies when empty. `accounts` 0016 refuses while an account waits for activation, but 0018 and 0017 are already reversed by then, so every session is gone (0017 has no guard; [rolling back](database-backup.md#rolling-back-the-code-past-phase-a5-mandatory) is the only supported way). With nothing waiting, back to 0015 and forward again works.
- **Evaluation demo database** (read only): 69 migrations recorded and the same table, except `category_suggestion_rejection_reason` is missing. No suggestions stored.
- **Not run:** the full suites (due in A.6), the compose rehearsal and drill, live end-to-end scripts, the emulator.

## Remediation Stage 10: stale stock edits (25 December 2026)

Built on `36341ac`, on a throwaway PostgreSQL container and throwaway media folders.

- **Reproduced first, on unchanged code:** with 5 in stock, 2 delivered, the save an open editor sends answered 200 and the stock went from 3 back to 5.
- **New server tests (7):** five failed first. The other two already held and guard against regressions: new reservations are no conflict, and an edit that commits before a completion loses nothing to it.
- **New app tests (5, and one assertion added to an existing test):** each failed first. One was found in review: a delivery between a save and its answer must not change the figure the editor believes it shows.
- **Older tests:** the calls in nine files that change stock now send the figure; setup calls among them now check the answer.
- **Backend, targeted:** `artisans`, `orders`, `deliveries`, `customorders`, `marketplace` and `messaging.test_lock_audit`: 681 passed; no new migration detected. The modules that share the changed test setups (`dastkar.test_params`, `dastkar.test_hostile_input`, `catalog.test_concurrency`, `push.tests`, `reviews.test_paths`): 79 passed.
- **Flutter:** analyzer clean; 763 passed, 9 skipped (they need a live server).
- **Live check:** the app's own API client against this code's server: a figure changed elsewhere was refused with nothing saved, and the current one was accepted.
- **Not run:** the full backend suite (due in A.6), an emulator or phone, the live end-to-end scripts. Kurdish and Arabic are drafts.

### Corrections after review (same day)

- **A gap in the first version:** stock 5, a save of 7 stored but its reply lost, two delivered (5 again), and the next press sent 7 once more; the server rightly saw a matching figure and two sold units came back. The editor now reads the product first after such a save. Its new tests failed before the change, except the one for a save that never landed, which guards the resend.
- **Concurrency (server, 11 new tests):** two editors and four simultaneous edits from one figure have one winner; a new order or a cancellation against an edit, in both orders, keeps reservations inside the stock; a switch to made to order against a new order or a completion is refused or reserves nothing; a refused figure leaves every field, attribute value and `updated_at` as they were. With the comparison disabled, eight of the conflict tests failed; restored, all passed. No product code on the server changed.
- **Targeted tests only:** `orders.test_fulfillment`, `orders.tests`, `orders.test_checkout`, `artisans.test_products`: 144 passed, no migration detected. App: analyzer clean; product, reports, app and marketplace tests: 146 passed. The wider runs above predate these changes and were not repeated.
- **Emulator** (API 37, a throwaway server from this branch, behind a proxy that can discard a save's reply): in English, Kurdish Sorani and Arabic, the pricing step with reserved units, the lost reply, the next press showing the current figure with no second save, a conflict with another device, and the switch to made to order refused while units are reserved. In English the reserved order was delivered in between, so the stock read the old number again; nothing was resent. In Arabic, after delivery, a switch from the old figure was refused and the next one accepted.
- **After the emulator run:** typing the old number back after a lost reply left the step, or the editor, without reading the product. It now reads first, and leaving asks. Covered by two widget tests that failed before; not seen on the emulator.
- **Found there, older than this stage, not changed:** the refused switch says only that details need attention, not that units are reserved.

## Remediation Stage 1: picture limits (25 December 2026)

Built on `5670ebf`, on a throwaway PostgreSQL container, throwaway media folders and disposable rehearsal folders. Nothing was run against the real database or media folders (read once: they hold no application picture).

- **New tests failed first** on the unchanged code: a picture stored above 2 MiB could not be published (`image_too_large`), a refused upload (no shop, someone else's product, full, submitted) was still decoded, nothing limited uploads, and 2049 px was accepted. A stored 3000 px picture already published; it failed once only the new upload limit was in place. The publish limit's test was checked with the refusal switched off.
- **The 12 MB limit** (taken as 12 MiB): through the earlier 4096 px, 2 MiB pipeline the largest stored file from photo-like input was 3.0 MiB and from noise 7.8 MiB; only a crafted lossless WebP of black-and-white noise passed it (12.16 MiB), and publishing such a picture is refused. At 2048 px a stored file reached 3.4 MiB, above the old 2 MiB publishing cap. The app sends 2048 px pictures at quality 85. An upload of 2 MiB can be stored at several times its size; the new limits bound how many.
- **Memory** (`rehearse.sh memory`, web on 2 CPUs, no swap, mail and push workers on, expiry job running): peaks and caps are in [README](../README.md#what-it-needs). WebP costs most: one 4096 px transparent WebP adds about 590 MiB to decode and re-encode, 410 MiB once the decoded original is freed before encoding. With caps of 800 MiB (2 workers) and 1000 MiB (3), publishing on every worker at once beside three 2048 px uploads got web processes killed (6 each time). With one large publish at a time: nothing killed, every request answered (waiting publishes `429`), web peaks 613 and 757 MiB.
- **Health under 2 seconds:** met with 3 workers (slowest 1.7 s); **not met with 2** (up to 3.1 s, both workers re-encoding).
- **Through the proxy:** refusals sent before the upload is read can be lost (checked further below).
- **Backend:** the whole suite, 1,784 tests, 1 failure: the new ownership check answered before the body was read (`404` for an oversized upload to a missing category, expected `413`); picture views now read the body first. Run before the last three changes (body read first, freeing the original, the publish limit); afterwards `artisans`, `catalog`, `customorders`, `dastkar` and the three lock audits: 435 passed, no migration detected.
- **Rehearsals** (final code, each on a fresh stack): `moderation_e2e.py` 70/70, `custom_e2e.py` 95/95, `security_e2e.py` 316/316, mail 35/35, push 32/32, off-site 47/47, recovery drill with push on complete (93 checks ok, integrity 53/53, 13 pictures none missing). From this worktree the drill needs a `python3` on `PATH` and pictures already in the data (`moderation_e2e.py` first); without them it stops early, which is how the first tries ended.
- **Not tested:** a real server, real data or traffic, the operating system's and Docker's own memory, a phone or emulator (no app file changed), Flutter tests.

### Stage 1: the open points checked again (25 December 2026)

- **Lost answers, with the app's transport** (a `dart:io` client over HTTPS, 1.9 MB uploads, rehearsal on loopback). Sent at full speed, all arrived: 20 `403`, 40 `429`, 40 `401`. Paced over about 2 seconds, as a slow link would: 20 of 20 `403` (decided after the body is read) arrived, and no `429` (0 of 10) or `401` (0 of 20) did. The same Python client as before lost 10 of 40 `429` (19 of 40 the first time). The `401` case and the custom-picture limit are older than this stage. A permission refusal, sent equally early, was not tried. The server log agreed for the full-speed run (20 `403`, 40 `429`, 40 `401`).
- **Health under load, three capped runs with the limit on** (slowest check): 2 workers, mix 2.6, 3.1, 2.6 s and burst 1.2, 2.4, 1.9 s; 3 workers, mix 1.0, 1.7, 1.3 s and burst 0.9, 1.3, 0.9 s. **Not met with 2 workers.** Web peaks reached 617 MiB (2 workers) and 757 MiB (3); nothing was killed. In the first of the three runs, 6 uploads in each burst also got `400` (the test script's one-letter multipart boundary turned up inside the pictures), so its burst load was lighter; in the other two only waiting publishes were refused.
- **2 GiB** is arithmetic, not a measurement: the caps (1,768 MiB) and Caddy's 24 MiB leave about 256 MiB for the operating system and Docker, which were not measured. Provisional until deployment testing.
- No code changed (two comments); no other suite or rehearsal was repeated.

### Stage 1: three checks before the commit (25 December 2026)

- **The 12.16 MiB file really is refused:** a crafted lossless WebP of 1.75 MiB, stored at 12.16 MiB by the earlier limits, was published through the API: `400 image_too_large`, nothing decoded, nothing public, the original unchanged (a temporary test, not kept).
- **The publish lock is released after failures** (2 new tests, real commits, a second database session standing for another server process): free after a success, a damaged picture, an unexpected error, and after the process holding it was killed. With the lock made one that does not release itself, the first test failed.
- **The app's picker** (Android emulator, the real system picker, a temporary test): 4000×3000 came out 2048×1536 (648 KB), 3000×5000 came out 1229×2048 (235 KB), a transparent 3000×3000 PNG came out a 2048×2048 PNG (23 KB). The web and iOS pickers were not run.
