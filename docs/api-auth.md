# Authentication API

Base URL in development: `http://127.0.0.1:8000/api` (Android emulator: `http://10.0.2.2:8000/api`).

- Send bodies as JSON with `Content-Type: application/json`.
- Keep the trailing slash on every URL.
- Private endpoints need `Authorization: Bearer <access token>`.

| Method | Path | Auth | Success |
|---|---|---|---|
| POST | `/auth/register/` | none | `201` |
| POST | `/auth/login/` | none | `200` |
| POST | `/auth/refresh/` | refresh token in body | `200` |
| POST | `/auth/logout/` | refresh token in body | `204` |
| GET | `/auth/me/` | access token | `200` |
| PATCH | `/auth/me/` | access token | `200` |
| POST | `/auth/password/` | access token | `200` |
| POST | `/auth/logout-others/` | access token | `200` |
| POST | `/auth/email/send-code/` | access token | `200` |
| POST | `/auth/email/verify/` | access token | `200` |
| POST | `/auth/password/forgot/` | none | `200` |
| POST | `/auth/password/reset/` | none | `200` |
| POST | `/auth/recovery/dispute/` | access token | `200` |
| GET | `/auth/sessions/` | access token | `200` |
| POST | `/auth/sessions/<ref>/end/` | access token | `204` |

## Tokens

| Token | Lifetime | Use |
|---|---|---|
| Access | 15 minutes | `Authorization` header |
| Refresh | 7 days | Get new tokens; log out |

- Every refresh returns a **new refresh token** and revokes the one sent. Store the new one, and never send two refresh requests with the same token.
- A user who refreshes at least once every 7 days stays logged in.
- Logout ends that session only: its refresh **and** access tokens are refused from then on. Other devices stay logged in.
- Every sign-in is a [session](#sessions) with a row in the database. A token whose session has no row is refused, and no token ever brings a row back.
- Deactivating, suspending or deleting an account ends every session for good: access and refresh tokens are refused at once, and reactivating the account does not bring them back. Both carry the account's authentication version (claim `ver`), which the database raises when the account stops being active. A token without it (issued before `accounts` 0013) is refused: `401 token_not_valid`, then sign in again.
- Changing a password rejects access tokens issued before the change.
- No refresh token is stored: the outstanding list keeps only its id and expiry, written empty by the application and blanked again by a trigger (`accounts` 0015). Revocation is by id.
- **Do not go back to unversioned tokens.** `accounts` 0013 refuses to reverse once any version has been raised. That does not protect against earlier code running on the newer database, or a restored older backup: neither checks a version, so a session ended by deactivation or suspension could work again after reactivation until it expires (access 15 minutes; a refresh token that was never blacklisted, 7 days), and a restore also forgets later logouts and revocations. If either is unavoidable, change `DJANGO_SECRET_KEY` first, which signs everyone out.

## Profile object

```json
{
  "id": 1,
  "email": "sara@example.com",
  "full_name": "Sara Ahmed",
  "phone_number": "+9647501234567",
  "preferred_language": "en",
  "roles": ["customer"],
  "permissions": [],
  "created_at": "2026-11-28T12:36:57.981128+03:00",
  "updated_at": "2026-11-28T12:36:57.981158+03:00",
  "email_status": "unverified",
  "recovery_open": false
}
```

`recovery_open` says that an account recovery of theirs can still be disputed; the warning email goes to the address last verified, and many accounts have none. Both fields are in a person's own profile only, never in what Admins see. `email_status` is one of: `verified`, `unverified`, or `unchecked` (an account staff made before email verification existed: the owner has to check who holds it first).

`roles` is `["customer"]`, optionally followed by `"artisan"` and `"driver"`, or else `["admin"]` or `["super_admin"]`. See [rbac.md](rbac.md).

`permissions` lists what an admin may do (`manage_users`, `manage_artisans`, `manage_drivers`, `manage_categories`). The Super Admin receives all four; other accounts receive none.

## Register

`POST /auth/register/`

```json
{
  "email": "sara@example.com",
  "full_name": "Sara Ahmed",
  "phone_number": "07501234567",
  "password": "<password>",
  "preferred_language": "ckb"
}
```

| Field | Required | Rules |
|---|---|---|
| `email` | yes | Valid address, unique ignoring case, saved in lowercase |
| `full_name` | yes | Not blank, up to 150 characters |
| `phone_number` | yes | Unique. International (`+9647501234567`) or Iraqi mobile (`07501234567`). Spaces, `-` and brackets are removed. Use Western digits (0-9) |
| `password` | yes | 8-128 characters, not common, not all digits, not too similar to the email, name or phone. Spaces are kept |
| `preferred_language` | no | `ckb`, `ar` or `en` (default `en`) |

Any other field, including `is_staff`, `is_superuser`, `is_artisan` or `roles`, is refused. New accounts are always customers.

`201 Created`:

```json
{ "user": { "...": "profile object" }, "access": "<token>", "refresh": "<token>" }
```

Duplicate account, `400`:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Check the submitted fields.",
    "fields": { "email": ["An account with this email already exists."] }
  }
}
```

Password strength is checked after all other fields are valid, so its errors may appear on a second attempt.

## Login

`POST /auth/login/`

```json
{ "email": "sara@example.com", "password": "<password>" }
```

`200 OK`: same body as registration. The email is not case sensitive.

`401`, for an unknown email, a wrong password or an inactive account alike:

```json
{ "error": { "code": "invalid_credentials", "message": "Invalid email or password." } }
```

## Refresh

`POST /auth/refresh/`

```json
{ "refresh": "<refresh token>" }
```

`200 OK`:

```json
{ "access": "<new token>", "refresh": "<new token>" }
```

`401 token_not_valid`: malformed, expired, already used, logged out, or an access token.
`401 no_active_account`: the account is inactive or deleted.

## Logout

`POST /auth/logout/`

```json
{ "refresh": "<refresh token>" }
```

`204 No Content` with an empty body. No access token is needed.
`401 token_not_valid`: the token is invalid, expired or already revoked. The app can treat this as logged out.

## Current user

`GET /auth/me/` returns `200 OK` with the profile object of the token's owner.

### Change your own account

`PATCH /auth/me/` with at least one of:

| Field | Who | Needs `current_password` |
|---|---|---|
| `preferred_language` (`ckb`, `ar`, `en`) | everyone | no |
| `full_name` | Customers, Artisans, Drivers | no |
| `email`, `phone_number` | Customers, Artisans, Drivers | yes |

Values follow the [registration rules](#register); an email or phone another account holds is refused (`unique`). A value sent back unchanged is not a change. Staff sending a name, email or phone get `403`. Any other field is refused (`400`). The response is `200 OK` with the updated profile, and sessions continue. Name, email and phone changes are written to the audit log with the old and new values; only the Super Admin reads it. Past orders and delivery attempts keep the name used at the time.

### Change the password

`POST /auth/password/`

```json
{ "current_password": "<current>", "new_password": "<new>" }
```

The new password follows the registration rules and differs from the current one. Every session of the account ends at once, access and refresh tokens alike; the response is shaped like a sign-in (`user`, `access`, `refresh`) and is this device's new session. Its push registration moves with it; the account's other phones stop getting pushes. Admins may use it; the Super Admin gets `403` and uses the [server command](user-management.md#password-recovery).

### Sign out everywhere else

`POST /auth/logout-others/` with `current_password`. The same effect and response, with the password unchanged.

A wrong current password is `400` with `codes.current_password` `["wrong_password"]`, never `401`, so a typing mistake signs nobody out. A request whose session ended while it was on its way is `401`.

An access token from before is then refused with `401` `password_changed` after a password change, and `token_not_valid` after signing out everywhere else. A client with requests in flight must treat both the same way. The app holds its other requests while the tokens are replaced, never sends the change a second time, and signs out with its own message when it cannot tell whether a password changed.

## Sessions

One row per sign-in (`accounts_usersession`, Phase A.5), created only when a session starts: register, sign in, a password change and signing out other devices. It is checked on every request and refresh, and deleting it ends the session at once (from the next request; one already running may finish).

`GET /auth/sessions/` lists **your own** sessions that still work, paginated (25 a page), the one used last first:

```json
{ "count": 2, "next": null, "previous": null, "results": [
  { "ref": "7c0d2c1e-6a0a-4b7d-9a55-1f0b5b2f9a10", "platform": "android", "signed_in_at": "...", "last_used_at": "...", "current": true } ] }
```

`POST /auth/sessions/<ref>/end/` with `current_password` ends one of your **other** sessions and removes its phone from push notifications. Checked in this order: the Super Admin gets `403` (they can look, not end); a `ref` that is not one of your live sessions gets `404`, someone else's included; the session you are using gets `400` `codes.non_field_errors` `["current_session"]` (log out instead); only then is the password looked at.

- `platform` is `android`, `ios`, `web` or `unknown`. The app names it in an `X-Dastkar-Platform` header at sign-in and registration; anything else is stored as `unknown`. It is the client's claim, for display only. No address, location, browser string or device model is stored.
- `last_used_at` is written at sign-in and at each refresh only, so it is accurate to about 15 minutes.
- In the app: Profile → Signed-in devices (Phase A.5b). Ending one there asks for the password on its own page; a request with no answer is not sent again, and the list is read again on the way back.
- Signing out other devices, a password change or reset, an account recovery, suspension, deactivation, deletion and `recover_superadmin` delete the rows. `dastkar.sh job expire` prunes expired ones; `rotate-key` deletes all of them.
- **Rolling the code back to before Phase A.5 has a [mandatory procedure](database-backup.md#rolling-back-the-code-past-phase-a5-mandatory).** Without it, earlier code accepts a session ended on its own again: its refresh token until it expires (7 days).
- Django's `manage.py changepassword` is replaced by `accounts/management/commands/changepassword.py`: it ends every session and phone registration of the account, as a password reset does. It writes no audit entry. The replacement works only while `accounts` is listed before `django.contrib.auth` in `INSTALLED_APPS`.

## Email verification and forgotten passwords

Email is off unless the server sets `DJANGO_EMAIL_DELIVERY=smtp`; then every endpoint below answers `503 email_unavailable` to everyone. Emailed codes have 8 digits, work once, for 15 minutes, and allow 5 wrong tries. A code dies when the account's email, password, session version or status changes. The server keeps only a keyed hash of it.

- **Verify your address** (signed in; not staff): `POST /auth/email/send-code/`, then `POST /auth/email/verify/` with `{"code", "current_password"}`; the response is the profile. A newer code replaces the earlier one.
- **Forgot password:** `POST /auth/password/forgot/` with `{"email"}` answers `{"request": "<id>"}` for every address, whether or not anything is sent. A code goes only to an active, non-staff account with a verified address, or to one waiting for activation. Keep the `request` id: `POST /auth/password/reset/` takes `{"request", "code", "new_password"}`, answers `{}` and ends every session and push registration; then sign in. Every way a code can fail is the same `400` with `codes.code` `["invalid_code"]`; password errors (`codes.new_password`) come only with a right code and do not use it up.
- **Activation** is the same two steps, for an account an Admin created (it has no password until then) or one the owner recovered; succeeding also verifies the address.
- **Recovery dispute:** `POST /auth/recovery/dispute/` with `current_password` puts an open [account recovery](user-management.md#account-recovery) on hold. Staff get `403` before the password is looked at.

**In the app** (Stage A.4b): "Forgot password" on the sign-in screen does both the reset and the activation; verification is in Profile only; while `recovery_open` is true a warning on every signed-in page, which cannot be dismissed, offers the objection, also after one was made: the profile does not say which recovery is open. An unfinished reset keeps the address, the `request` id and the time in the phone's secure storage for 15 minutes, never a code or a password, and no request without an answer is sent again by itself.

## Errors

All errors from these endpoints share this shape (`/health/` keeps its own `{"status": "error"}` response). `fields` appears only for `validation_error`; errors not tied to one field are under `non_field_errors`.

```json
{ "error": { "code": "...", "message": "...", "fields": { "name": ["..."] } } }
```

For `validation_error`, `codes` has the same shape as `fields` with machine-readable values, for example `{"email": ["unique"], "password": ["password_too_common"]}`. Others include `required`, `blank`, `invalid`, `max_length`, `invalid_choice`, `role_conflict`, `account_deleted`, `wrong_password`, `password_unchanged`, `invalid_code`, `already_verified`, `activation_required` and `recovery_pending`.

Rely on `code`, `codes` and the field names; messages are English and may change.

| Status | Code | Meaning |
|---|---|---|
| 400 | `validation_error` | Missing, invalid, duplicate or disallowed field |
| 400 | `parse_error` | Body is not valid JSON |
| 401 | `not_authenticated` | No access token on a private endpoint |
| 401 | `token_not_valid` | Bad, expired or revoked token |
| 401 | `invalid_credentials` | Login failed |
| 401 | `user_inactive` | Access token of an inactive account |
| 401 | `user_not_found` | Access token of a deleted account |
| 401 | `no_active_account` | Refresh for an inactive or deleted account |
| 401 | `password_changed` | Access token issued before a password change; log in again |
| 401 | `bad_authorization_header` | Malformed `Authorization` header |
| 403 | `permission_denied` | Signed in, but not allowed |
| 403 | `recovery_required` | Email cannot be verified until the owner checks who holds the account |
| 503 | `email_unavailable` | Email is not set up on this server |
| 404 | `not_found` | Unknown API path |
| 405 | `method_not_allowed` | Wrong HTTP method |
| 411 | `length_required` | A body sent chunked, with no length (the app never does; it is never read) |
| 413 | `request_too_large` | A body over the limit (128 KB of JSON, 10 MB of upload; the proxy also stops anything over 160 KB or 11 MB) |
| 415 | `unsupported_media_type` | Body is not JSON |
| 429 | `throttled` | Rate limit reached; see the `Retry-After` header (seconds) |
| 503 | `service_unavailable` | The database cannot be reached |
| 500 | `server_error` | Unexpected failure (with `DJANGO_DEBUG=false`) |

## Rate limits

| Endpoint | Limit | Counted per |
|---|---|---|
| Register | 10 per hour | Client address |
| Login | 10 per minute | Client address |
| Login | 20 per hour | Email address |
| Refresh and logout (shared) | 30 per minute | Client address |
| Password change, sign out everywhere else, email or phone change, ending a session, verifying an address, objecting to a recovery (shared) | 10 per hour | Account |
| Changing your own name (a `PATCH` with `full_name`) | 10 per hour | Account |
| Asking for a verification code | 3 per hour, 10 per day (\*) | Account |
| Forgot password | 10 per hour | Client address |
| Forgot password | 3 per hour, 5 per day (\*) | Client address and email typed, together |
| Forgot password | 10 per day (\*) | Email typed, from anywhere |
| Reset password | 30 per hour (and 5 tries per code) | Client address |
| Sending or publishing a picture, every kind together (removing one is free) | 20 per minute, and 120 per hour; a try the minute refuses does not count against the hour | Account |
| Reference pictures of a custom request (also in the 20 per minute above) | 60 per hour | Account |

(\*) These follow `DJANGO_EMAIL_DAILY_PER_ACCOUNT` (10): the daily figure itself, and half of it for one client address. The limits of "forgot password" are checked in the order shown and stop at the first refusal, so a refused request counts against nothing further down.

The mail worker also has daily budgets, counted by UTC day:

| Setting | Default | Covers |
|---|---|---|
| `DJANGO_EMAIL_DAILY_RESETS` | 80 | Password reset codes |
| `DJANGO_EMAIL_DAILY_CODES` | 70 | Verification, activation, invitations |
| `DJANGO_EMAIL_DAILY_NOTICES` | 50 | Security notices; recovery warnings have an allowance of their own of the same size |
| `DJANGO_EMAIL_DAILY_PER_ACCOUNT` | 10 | What one account may take of the reset budget, and again of the code budget |

An account also gets at most 3 security notices a day, and a new "forgot password" request never ends a code already sent: anyone can ask for one. A code ends after 15 minutes, after 5 wrong tries, when the account changes or when one of its reset codes is used; the limits above bound how many work at once. An account's counter and the shared budget are charged together or not at all. When a code budget is used up the API answers as usual and nothing is sent. **A security notice is never dropped for a budget:** it waits, however long, for a later day. The worker sends recovery warnings first, then the other notices (accounts take turns, so one account's backlog does not delay another's first), then verification codes and invitations, then resets.

All attempts count, including successful ones. Change the values in `DEFAULT_THROTTLE_RATES` in `backend/dastkar/settings.py`. Counters are kept in PostgreSQL, so server processes share them and simultaneous requests take turns. The client address is the connecting peer, or what a listed trusted proxy says; IPv6 clients are counted per /64 network.

Limitations:

- Someone who knows an email can use up its login limit and block that user for up to an hour.
- **Targeted blocking of "forgot password".** Someone who knows an email and uses two client addresses (a larger IPv6 block is enough), or who shares the owner's public address, can use up that address's requests or codes, so its owner gets no new code until the day passes; a code already sent keeps working. It never gives access to the account. Preventing it would need something like a CAPTCHA.
- **Shared budgets.** About 8 accounts can still use up the day's reset emails, and about 7 the verification and activation emails.
- **Delay.** While many accounts keep the notice budget used up, notices wait. A mail server failure still gives a notice up after three tries; only recovery warnings are retried for as long as it takes.
- Behind a reverse proxy, set `DJANGO_NUM_PROXIES`, or all users share one address.
- Registration reveals whether an email or phone number already has an account.

## Operations

Delete expired token records periodically, for example daily:

```powershell
.venv\Scripts\python manage.py flushexpiredtokens
```

Before production: serve over HTTPS only and use a strong, private `DJANGO_SECRET_KEY`, which signs the tokens. Changing it logs everyone out.

## Not included yet

Phone verification and deleting your own account. After `manage.py changepassword` or the Super Admin recovery command, every token from before is refused ([details](user-management.md#password-recovery)).

## Tests

From `backend/`, with PostgreSQL running:

```powershell
.venv\Scripts\python manage.py test accounts
```
