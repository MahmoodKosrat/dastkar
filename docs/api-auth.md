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

## Tokens

| Token | Lifetime | Use |
|---|---|---|
| Access | 15 minutes | `Authorization` header |
| Refresh | 7 days | Get new tokens; log out |

- Every refresh returns a **new refresh token** and revokes the one sent. Store the new one, and never send two refresh requests with the same token.
- A user who refreshes at least once every 7 days stays logged in.
- Logout revokes that refresh token only. Other devices stay logged in.
- **An access token keeps working after logout until it expires (up to 15 minutes).** The app must discard both tokens on logout.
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
  "updated_at": "2026-11-28T12:36:57.981158+03:00"
}
```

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

### Save the language preference

`PATCH /auth/me/`

```json
{ "preferred_language": "ckb" }
```

`preferred_language` is required: `ckb`, `ar` or `en`. It is the only field people can change about their own account; any other field returns `400`. The response is `200 OK` with the updated profile.

## Errors

All errors from these endpoints share this shape (`/health/` keeps its own `{"status": "error"}` response). `fields` appears only for `validation_error`; errors not tied to one field are under `non_field_errors`.

```json
{ "error": { "code": "...", "message": "...", "fields": { "name": ["..."] } } }
```

For `validation_error`, `codes` has the same shape as `fields` with machine-readable values, for example `{"email": ["unique"], "password": ["password_too_common"]}`. Others include `required`, `blank`, `invalid`, `max_length`, `invalid_choice`, `role_conflict` and `account_deleted`.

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

All attempts count, including successful ones. Change the values in `DEFAULT_THROTTLE_RATES` in `backend/dastkar/settings.py`. Counters are kept in PostgreSQL, so server processes share them and simultaneous requests take turns. The client address is the connecting peer, or what a listed trusted proxy says; IPv6 clients are counted per /64 network.

Limitations:

- Someone who knows an email can use up its login limit and block that user for up to an hour.
- Counters are held in each server process and reset on restart. Use a shared cache before running more than one process.
- Behind a reverse proxy, set `DJANGO_NUM_PROXIES`, or all users share one address.
- Registration reveals whether an email or phone number already has an account.

## Operations

Delete expired token records periodically, for example daily:

```powershell
.venv\Scripts\python manage.py flushexpiredtokens
```

Before production: serve over HTTPS only and use a strong, private `DJANGO_SECRET_KEY`, which signs the tokens. Changing it logs everyone out.

## Not included yet

Email or phone verification, password change and reset, other profile editing, and a "sign out everywhere" for users. After `manage.py changepassword`, old access tokens are rejected, including any obtained by refreshing an old refresh token. The Super Admin recovery command also revokes refresh tokens ([details](user-management.md#password-recovery)).

## Tests

From `backend/`, with PostgreSQL running:

```powershell
.venv\Scripts\python manage.py test accounts.test_api
```
