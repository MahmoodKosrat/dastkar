# User management API

Base path `/api/admin/`. Every request needs `Authorization: Bearer <access token>` from an Admin or the Super Admin. Bodies are JSON. Who may do what is summarised in the [permission matrix](rbac.md#permission-matrix).

| Method | Path | Purpose | Admin needs | Success |
|---|---|---|---|---|
| GET | `users/` | List, search and filter accounts | any admin | 200 |
| POST | `users/` | Create an ordinary account | `manage_users` | 201 |
| GET | `users/<id>/` | One account | any admin | 200 |
| PATCH | `users/<id>/` | Edit information, status or roles | per field | 200 |
| DELETE | `users/<id>/` | Delete an account (soft) | `manage_users` | 204 |
| GET | `admins/` | List admins | Super Admin only | 200 |
| POST | `admins/` | Create an admin account | Super Admin only | 201 |
| PUT | `admins/<id>/` | Promote, or replace admin permissions | Super Admin only | 200 |
| DELETE | `admins/<id>/` | Revoke the Admin role (account is kept) | Super Admin only | 204 |
| GET | `audit-logs/` | History of administrative actions | Super Admin only | 200 |

The Super Admin passes every permission check.

**Who can be managed**

- Admins: ordinary accounts only (Customers, Artisans, Drivers). Staff accounts are invisible to them (`404`), and changing one is refused (`403`).
- Super Admin: ordinary and Admin accounts. Use `users/<id>/` to edit, suspend or delete an admin.
- Nobody, through these endpoints: their own account ([own account](api-auth.md#change-your-own-account)), or the Super Admin account (`403`).

## Account object

```json
{
  "id": 5,
  "email": "sara@example.com",
  "full_name": "Sara Ahmed",
  "phone_number": "+9647501234567",
  "preferred_language": "en",
  "roles": ["customer", "artisan"],
  "created_at": "2026-11-28T12:00:00+03:00",
  "updated_at": "2026-11-28T12:30:00+03:00",
  "status": "active",
  "is_active": true,
  "last_login": null,
  "permissions": []
}
```

`permissions` lists assigned admin permissions. Responses never contain passwords, password hashes or tokens.

## List, search and filter

`GET users/?search=sara&role=artisan&status=active&page=1&page_size=25`

| Parameter | Meaning |
|---|---|
| `search` | Part of a name, email or phone number, ignoring case. Several words must all match. `07...` also matches `+9647...` |
| `role` | `customer` (every non-staff account, including artisans and drivers), `artisan`, `driver`, `admin`, `super_admin` |
| `status` | `active`, `inactive`, `suspended`, `deleted`. Without it, deleted accounts are hidden |
| `page`, `page_size` | 25 per page by default, 100 at most |

```json
{ "count": 31, "next": "http://127.0.0.1:8000/api/admin/users/?page=2", "previous": null, "results": [] }
```

Results are ordered by ID. An unknown `role` or `status` returns `400`; a page past the end returns `404`. Filters never widen what the caller may see: for an Admin, `role=admin` is empty.

## Create

`POST users/`

```json
{
  "email": "sara@example.com",
  "full_name": "Sara Ahmed",
  "phone_number": "07501234567",
  "preferred_language": "ckb",
  "is_artisan": true
}
```

The fields follow the [registration rules](api-auth.md#register). `is_artisan` and `is_driver` are optional; setting one also needs `manage_artisans` or `manage_drivers`. New accounts are active. Any other field is refused, a password included. To create an admin use `POST admins/` ([details](rbac.md#create-an-admin)).

**Nobody sets the password of an ordinary account but its holder.** The new account cannot be signed into until the holder asks for a code at its address ("forgot password") and chooses a password; the address gets an invitation. Without [email](api-auth.md#email-verification-and-forgotten-passwords) the request is refused (`503`); a person can still register themselves and be given a role.

An account staff made with a password (before this, and every Admin) cannot verify its address or reset by email until the owner has checked who holds it ([account recovery](#account-recovery)).

## Edit, status and roles

`PATCH users/<id>/` with any of:

| Field | Values | Admin permission |
|---|---|---|
| `full_name`, `email`, `phone_number`, `preferred_language` | As for registration | `manage_users` |
| `status` | `active`, `inactive`, `suspended` | `manage_users` |
| `is_artisan` | `true` / `false` | `manage_artisans` |
| `is_driver` | `true` / `false` | `manage_drivers` |

If any field needs a missing permission, nothing changes. Passwords cannot be edited.

A new name does not rewrite history: past orders and delivery attempts show the name used when they were made, read from the audit log (`accounts/names.py`). That includes a spelling you correct here. A name typed into the database from a server shell is not audited and does show on old records.

| Status | Meaning | Can log in |
|---|---|---|
| `active` | Normal | yes |
| `inactive` | Switched off, with no fault implied | no |
| `suspended` | Blocked as a moderation measure | no |
| `deleted` | Removed (set only by `DELETE`) | no |

Setting `inactive` or `suspended` ends all of the account's sessions: access stops at once, and old refresh tokens stay revoked after reactivation. Suspensions have no reason field or expiry; an admin lifts them by setting `active`. A sign-in that overlaps the change gets no session, and reactivating never brings back a session from before: the account must sign in again ([tokens](api-auth.md)).

Removing the Driver role, or deactivating, suspending or deleting a Driver, also revokes their deliveries for good and tells the shops concerned ([delivery](artisans.md#delivery-phase-11)).

A new email address is no longer verified, and an address that was is told. An account waiting for activation cannot be made an Admin (`activation_required`); the invitation of a never-activated account follows a new address, and an account the owner recovered cannot be moved by an Admin until its holder activates it (`recovery_pending`).

## Deletion behaviour

`DELETE users/<id>/` is a **soft delete**. The database row stays, so audit history and future related records (orders, reviews) keep working.

| What happens | Detail |
|---|---|
| Status | `deleted`; `deleted_at` is recorded and the account cannot log in |
| Sessions | All refresh tokens revoked |
| Password | Made unusable |
| Roles | Artisan, Driver and Admin roles, permissions and groups removed |
| Personal data | Name, email and phone are **kept** |
| Email and phone | Stay reserved: they cannot register a new account |
| Listing | Hidden unless `status=deleted` |
| Afterwards | Final through the API: any further change returns `400` |

Anonymising or permanently erasing personal data, and restoring deleted accounts, are not built. A retention policy has not been decided.

`DELETE admins/<id>/` is different: it only removes the Admin role.

## Super Admin

- Exactly one is allowed. PostgreSQL enforces this with a unique index, keeps it active with a check constraint, and blocks deleting or demoting it with triggers.
- It is created only on the server: `manage.py createsuperuser`. A second attempt fails.
- The API cannot create, edit, suspend, delete or demote it.

### Password recovery

For a forgotten or exposed password, run in an interactive terminal on the server, from `backend/`:

```powershell
.venv\Scripts\python manage.py recover_superadmin
```

It shows the account's email (the login), asks twice for a hidden new password, applies the password rules, ends all of the Super Admin's sessions and writes an audit entry. There is no web route, and the password cannot be passed as an argument or environment variable. Anyone with server access can run it, so protect that access.

Django's `changepassword` also works and ends every session ([details](api-auth.md#sessions)), but leaves no audit entry.

## Account recovery

For someone who lost both their password and their email address, and for accounts staff made. It runs only on the server; there is no web route, so an Admin cannot do it. It refuses the Super Admin, and an Admin (remove the role first).

First check who is asking. A photo ID checked in person against the name held before any recent edit, **and** one of: a call to a phone number held since before any Admin edit, or facts of their orders or delivery addresses that Admins cannot see. Anything shown on an Admin screen is not evidence. If you cannot, do not recover the account. Only the kind of check is recorded: never store a copy or number of a document.

```powershell
.venv\Scripts\python manage.py recover_account start old@example.com --new-email new@example.com --evidence photo-id phone-call --confirm
```

The address the holder proved last is warned: the present one if it is verified, or else the one from before a change of address or a restore (the audit history says which). The **72 hours start when the mail server takes that warning**, not when you ask. Until it has, `finish` is refused, with `--dispute-reviewed` too. The warning is never given up: a stopped mail worker, a failing mail server or a used-up daily budget only delay it, and `list` says `warning not sent yet`. If the mail server refuses that address for good, the recovery cannot be finished, and there is no override. “Takes” means the server accepts the message: if it is returned later, the hold has still started. Cancelling drops a warning not yet sent.

**The exception: no address was ever verified** (accounts staff made that were never activated, and every account that never verified, which includes all accounts that existed before email). There is nobody to warn, so the 72 hours run from your request and **your identity checks are the only protection**. `start` says `NO WARNING` and the audit entry records `no_verified_address`. If the holder verifies an address during the hold, `finish` is refused: cancel and start again, so that the address is warned.

When the hold is over, `finish <id> --confirm` moves the account to the new address, removes its password, ends every session and push registration and sends the new address an invitation; the holder then sets a password by emailed code. Nobody else ever knows a password. `list` shows open recoveries; `cancel <id>` closes one.

The holder can object in the app ([dispute](api-auth.md#email-verification-and-forgotten-passwords)); `dispute <id>` records an objection made to you. A disputed recovery, or one whose account changed since it was asked for (password, address, status, sessions), is not finished unless you check again and add `--dispute-reviewed`. Signing in and the app's background requests never affect a recovery. The holder's own profile says while one is open (`recovery_open`). On a server: `ENV_FILE=/etc/dastkar/dastkar.env deploy/dastkar.sh manage recover_account ...`.

## Errors

The format and common codes are in [api-auth.md](api-auth.md#errors).

| Case | Status | Code |
|---|---|---|
| Invalid, duplicate or disallowed field; bad filter | 400 | `validation_error` |
| Change to a deleted account; staff made an artisan or driver | 400 | `validation_error` (`non_field_errors`) |
| Not signed in | 401 | `not_authenticated` |
| Missing permission; protected account | 403 | `permission_denied` |
| Unknown ID or page; staff account viewed by an Admin | 404 | `not_found` |

## Audit log

Creating, editing, status and role changes, deletion, admin changes and Super Admin recovery are recorded with actor, target, old and new values, and time. Profile values such as old email addresses appear in it; passwords never do. Reads, refused requests and shell or SQL changes are not recorded. See [rbac.md](rbac.md#audit-log).

## Tests

From `backend/`, with PostgreSQL running:

```powershell
.venv\Scripts\python manage.py test accounts.test_users accounts.test_super_admin
```

## Super Admin control center (Phase 6)

Code: `backend/marketplace/overview.py`, `accounts/views.py` (audit filters), `artisans/shop_views.py` and `product_views.py` (oversight lists); Flutter `screens/overview.dart`, `shops_admin.dart`, `audit.dart`, `product_admin.dart`, `shell.dart`. No migration.

### Navigation

A grouped menu: Overview; Users and Admins; Artisan applications and shops; Categories, Product attributes and Products; Orders and Custom requests; Audit log; Profile ([layout](ui-design.md#navigation-by-role)). A section appears only when the account may open it (`manage_artisans` for applications and shops; Super Admin for attributes, products, admins, audit log and the full overview). The server enforces every endpoint on its own.

### `GET /api/admin/overview/` (Super Admin only)

One call, every number a database aggregate; nothing is estimated, compared over time, or about orders, revenue or ratings.

| Group | Fields and definition |
|---|---|
| `accounts` | `total`; exclusive statuses `active`, `inactive`, `suspended`, `deleted` (deleted wins, then suspended, then `is_active`), which add up to `total`; `super_admins`, `admins` (staff, not Super Admin); `marketplace_accounts` (non-staff); `artisans`, `drivers`, `artisans_and_drivers` are **overlapping subsets** of marketplace accounts, and `customers_only` is the marketplace accounts that are neither |
| `applications` | `pending`, `changes_requested`, `pending_specialty_requests` |
| `shops` | `approved` (business profiles), `public` (`public_profiles()`), `restricted` |
| `products` | `total`, `by_status` (draft, published, hidden, archived, removed), `publicly_visible` (`public_products()`), `published_not_visible` (published minus visible) |
| `categories`, `subcategories`, `attributes` | `total`, `active` (on, not archived), `inactive` (off, not archived), `archived` |
| `favorites` | total saved `products` and `shops` rows |
| `reports`, `reviews` (Stage 12.4) | `reports`: `open`, `oldest_open_at`, `closed` (dismissed or action taken), `withdrawn`; `reviews`: `total`, `hidden`, `withdrawn` (not hidden). Two aggregates. Not an `attention` entry yet: the shipping app labels an unknown attention key "approved shops not public" |
| `attention` | only non-zero items: `pending_applications`, `pending_specialty_requests`, `restricted_artisans`, `suspended_accounts`, `published_not_visible`, `approved_shops_not_public` |
| `recent` | the last 5 audit entries (same shape as the audit list) |

### Audit log: `GET /api/admin/audit-logs/` (Super Admin only, read only)

Filters: `action` (a known action), `object_type`, `actor` and `target` (account ids), `date_from` and `date_to` (`YYYY-MM-DD`, inclusive), `search` (actor or target name or email). Bad values are `400`. Entries show account ids and emails only; reasons for moderation and selling restrictions are in `changes.reason`; any change key that looks like a secret or file path is dropped before output. Entries are never edited or deleted, and the endpoint accepts no write.

### Shops: `GET /api/admin/artisans/profiles/` (`manage_artisans`)

Filters `search`, `restricted`, `public` (true or false), `state` (open, temporarily_closed, vacation, restricted), `specialty` or `category`. Each row: applicant, approved specialties (English names), shop state, `publicly_visible`, `restricted`, `eligible_to_publish` with reasons, product counts (`total`, `published`, `publicly_visible`) and the `application_id`. The detail and the restriction history stay in `profiles/<id>/` and `profiles/<id>/restriction/`. Restricting and restoring use the existing validated action (mandatory reason, audit entry, Artisan notice). There is no endpoint that edits Artisan-authored shop content, consent or specialty approvals; the profile endpoints answer `405` to writes.

### Products: `GET /api/admin/artisans/products/` (Super Admin only)

New filter `visible` (true or false) next to `status`, `shop`, `category`, `subcategory`, `search`; rows include availability, stock state and the removal reason. The detail has `moderation_history` (removals and restorations from the audit log, newest first, with reasons and actors) and `attribute_view` (the labelled values customers see; `?lang=`). Removal and restoration are the existing actions: a restored product is `hidden` until the Artisan publishes it again, and there is no hard delete.

### Global settings

Deferred. DastKar.md confirms no marketplace-wide setting that is both safe and needed yet (commission, delivery fees, cancellation and area lists are open decisions), and nothing from the environment, authentication or database configuration is exposed. Decide the settings with the owner before building any.
