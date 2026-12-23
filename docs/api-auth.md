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

## Errors

All errors from these endpoints share this shape (`/health/` keeps its own `{"status": "error"}` response). `fields` appears only for `validation_error`; errors not tied to one field are under `non_field_errors`.

```json
{ "error": { "code": "...", "message": "...", "fields": { "name": ["..."] } } }
```

For `validation_error`, `codes` has the same shape as `fields` with machine-readable values, for example `{"email": ["unique"], "password": ["password_too_common"]}`. Others include `required`, `blank`, `invalid`, `max_length`, `invalid_choice`, `role_conflict`, `account_deleted`, `wrong_password` and `password_unchanged`.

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
| Password change, sign out everywhere else, email or phone change (shared) | 10 per hour | Account |
| Changing your own name (a `PATCH` with `full_name`) | 10 per hour | Account |

All attempts count, including successful ones. Change the values in `DEFAULT_THROTTLE_RATES` in `backend/dastkar/settings.py`. Counters are kept in PostgreSQL, so server processes share them and simultaneous requests take turns. The client address is the connecting peer, or what a listed trusted proxy says; IPv6 clients are counted per /64 network.

Limitations:

- Someone who knows an email can use up its login limit and block that user for up to an hour.
- Behind a reverse proxy, set `DJANGO_NUM_PROXIES`, or all users share one address.
- Registration reveals whether an email or phone number already has an account.

## Operations

Delete expired token records periodically, for example daily:

```powershell
.venv\Scripts\python manage.py flushexpiredtokens
```

Before production: serve over HTTPS only and use a strong, private `DJANGO_SECRET_KEY`, which signs the tokens. Changing it logs everyone out.

## Not included yet

Email or phone verification, password reset (by email, once delivery and verification exist), a list of signed-in devices, and deleting your own account. After `manage.py changepassword`, old access tokens are rejected, including any obtained by refreshing an old refresh token. The Super Admin recovery command also revokes refresh tokens ([details](user-management.md#password-recovery)).

## Tests

From `backend/`, with PostgreSQL running:

```powershell
.venv\Scripts\python manage.py test accounts.test_api accounts.test_self_service
```
