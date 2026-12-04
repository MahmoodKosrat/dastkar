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

The security script ran after the last backend change. Both tools are kept in [`backend/e2e/`](../backend/e2e/): `python security_e2e.py <file containing the Super Admin password>` against a server on port 8000, then `integrity.sql` with `psql`. Use only a **disposable** database whose Super Admin is `root@example.test`: the script creates accounts.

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
flutter emulators --launch Medium_Phone_API_37.0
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
