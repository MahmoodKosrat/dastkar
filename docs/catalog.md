# Categories and subcategories

Added in Phase 1 (4 December 2026). Django app `catalog`. A two-level taxonomy, Category and Subcategory, managed by the Super Admin and read by guests. Products, specialties and shops will refer to these records later; none do yet.

## Models

Both levels share these fields (`catalog/models.py`):

| Field | Rule |
|---|---|
| `id` | Never changes |
| `slug` | Made from the English name on creation (or given), `a-z`, `0-9`, `-`; **never changes**. Category slugs are unique; subcategory slugs are unique within their category |
| `name_en`, `name_ckb`, `name_ar` | Whitespace trimmed and collapsed, Unicode NFC. Unique ignoring case (per level; subcategories per parent). `name_en` is always required; `name_ckb` and `name_ar` are required before the record can be active |
| `description_en`, `_ckb`, `_ar` | Optional, up to 500 characters |
| `image` | Optional JPEG, PNG or WebP, stored under a random name |
| `icon` | Optional key from a fixed list (`ICONS` in `catalog/models.py`; the app maps each key to its own icon) |
| `display_order` | Smaller first; ties by `id` |
| `is_active` | Default `false`. A new record is a draft until activated |
| `archived_at` | Set when archived. `is_active` is **not** changed, so a restore returns the record as it was |
| `created_at`, `updated_at` | Set by the server |

A `Subcategory` has exactly one `category` (`PROTECT`, fixed at creation, never changed). There is no third level. The database enforces the unique names, the English-name requirement and "active needs all three names" with constraints; the API checks the same rules first to give field errors.

Records are never deleted: there is no delete endpoint, and the foreign key blocks deleting a category that has subcategories.

## Lifecycle

- **Public** (guests): active and not archived. A subcategory also needs an active, non-archived parent.
- Deactivating or archiving a category hides its subcategories **without changing them**. Reactivating or restoring the category does not wake a subcategory that was switched off or archived on its own.
- Archived records cannot be edited (restore first). A subcategory cannot be created under, or restored into, an archived category.
- Reordering takes every id of the group, archived ones included, in the new order.

## Migrations

| # | Purpose |
|---|---|
| `accounts` 0007 `catalog_audit_and_permission` | Adds the `manage_categories` permission option; makes `AuditLog.target` optional; adds `AuditLog.object_type` and `object_id`; adds the check `auditlog_has_subject` (a target or an object type); adds the catalog audit actions. Existing rows are unchanged |
| `catalog` 0001 `initial` | `Category` and `Subcategory` with their constraints |

Both are reversible. They were rehearsed on a restored backup (checksums of accounts, grants, audit rows and tokens identical before and after) before the real database was migrated.

## Permission

`manage_categories` is a fourth admin permission next to `manage_users`, `manage_artisans` and `manage_drivers`. The Super Admin always has it. An Admin has it only when the Super Admin grants it (`PUT /api/admin/admins/<id>/`); the app never pre-ticks it. Customers, Artisans, Drivers and Guests cannot use the administration endpoints (403, or 401 without a token).

## Administration API

Base `/api/admin/catalog/`. All need `manage_categories`. Bodies are JSON. Errors use the usual `{"error": {...}}` shape; codes are listed below.

| Method | Path | Does |
|---|---|---|
| GET | `summary/` | Counts for the dashboard: `categories` and `subcategories`, each with `total`, `active`, `inactive`, `archived` |
| GET | `categories/` | Page of categories with `subcategory_count`. `?search=` (any language and slug), `?status=active\|inactive\|archived` |
| POST | `categories/` | Create |
| GET, PATCH | `categories/<id>/` | Details with all `subcategories`; change any field except `slug` |
| POST | `categories/<id>/archive/`, `restore/` | Archive, restore |
| PUT, DELETE | `categories/<id>/image/` | Upload (multipart field `image`) or remove the picture |
| POST | `categories/reorder/` | `{"ids": [...]}` every category, new order |
| GET, POST | `categories/<id>/subcategories/` | List (search and status as above) or create |
| POST | `categories/<id>/subcategories/reorder/` | `{"ids": [...]}` every subcategory of the category |
| GET, PATCH | `subcategories/<id>/` | Details, change |
| POST | `subcategories/<id>/archive/`, `restore/` | Archive, restore |
| PUT, DELETE | `subcategories/<id>/image/` | Picture |

Activation is `PATCH {"is_active": true|false}`. Unknown fields are refused. Record fields: `id`, `slug`, `status` (`active`, `inactive`, `archived`), `is_active`, `is_public`, `archived_at`, `display_order`, the three names and descriptions, `icon`, `image` (absolute URL or `null`), `created_at`, `updated_at`; subcategories add `category`.

Error codes (field `codes`): `duplicate` (a name is taken), `required_to_activate` (`name_ckb` or `name_ar` blank), `archived` (edit of an archived record), `parent_archived`, `already_archived`, `not_archived`, `order_mismatch` (`ids` incomplete), `conflict` (clash found at save time), and for `image`: `required`, `image_too_large`, `invalid_image`, `unsupported_image_format`, `image_dimensions`.

## Public API

Base `/api/catalog/`. No sign-in; a bad or expired token is ignored. Read only. Paginated like the other lists (25, at most 100). `?lang=ckb|ar|en` (default `en`; anything else is 400) selects the language of `name` and `description`; a blank translation falls back to English.

| Path | Returns |
|---|---|
| `categories/` | Visible categories |
| `categories/<id>/` | One category with its visible `subcategories` (404 if not visible) |
| `categories/<id>/subcategories/` | Its visible subcategories (404 if the category is not visible) |
| `subcategories/<id>/` | One visible subcategory |

The app's guest, sign-in and customer home screens use `categories/` for their tiles (nothing is shown if it cannot be reached). Fields: `id`, `slug`, `name`, `description`, `icon`, `image`, `display_order` (subcategories also `category`). No state, timestamps or other languages.

## Pictures

Processing is in `backend/dastkar/images.py` (`clean_image`), shared by every feature that takes a picture; Artisan profile and product uploads should call it too. The uploaded bytes are never stored. The file is checked by content, then decoded and **written again**:

- Only JPEG, PNG and WebP are accepted (SVG, GIF, documents and executables are refused, whatever the file name or declared type). The size is checked first, the format and pixel dimensions from the header before decoding (so a "decompression bomb" is refused without being decoded), then the file structure and a full decode (damaged or truncated files fail).
- The new file has **no metadata**: EXIF (GPS position, device, owner), ICC profile, text chunks, thumbnails and anything appended to the file are gone. The orientation is applied first, so the picture stays upright.
- Quality stays reasonable: same format, JPEG and WebP at quality 88, PNG lossless (transparency and palettes kept). CMYK becomes RGB. Animations keep their first frame.
- Limits are settings, also read from the environment: `IMAGE_MAX_BYTES` (2 MiB), `IMAGE_MIN_SIDE` (64) and `IMAGE_MAX_SIDE` (4096) pixels per side.
- Error codes for `image`: `required`, `image_too_large`, `invalid_image`, `unsupported_image_format`, `image_dimensions`.

### Where pictures live

Saved as `<MEDIA_ROOT>/catalog/<level>/<random>.<ext>` (random name, never the client's). `MEDIA_ROOT` is `backend/media/` unless `DJANGO_MEDIA_ROOT` names another folder; Git ignores `backend/media/`. This folder is **permanent data** next to the database: `scripts/backup-db.ps1` backs up only the database, so copy the media folder with it, and restore both together (a database row points at a file by path). A replaced or removed picture's file is deleted after the change commits. Tests use temporary folders; demo servers and emulator runs set `DJANGO_MEDIA_ROOT` to a throwaway folder. Never empty the real media folder during tests or cleanup. The project folder sits in OneDrive, so before production move the media folder out of it (see ROADMAP, hardening). Django serves `/media/` only while `DEBUG` is on; a real server must serve it.

## Audit log

Written in the same transaction as the change. Entries have no `target` account; they carry `object_type` (`category` or `subcategory`) and `object_id`, and `changes` holds the `slug` and old/new values. Actions: `category_created`, `category_updated`, `category_status_changed`, `category_archived`, `category_restored`, `categories_reordered` and the same six for `subcategory` (`subcategories_reordered`). A reorder entry holds `{"order": [old ids, new ids]}`; its `object_id` is the parent category for subcategories and empty for categories. Changes that alter nothing are not recorded. Picture changes are recorded as `*_updated` with an `image` entry.

## Initial data

```powershell
.venv\Scripts\python manage.py seed_catalog
```

Optional and safe to repeat. It adds the 7 categories and 37 subcategories of `catalog/seed_data.py` (active, with English, Kurdish and Arabic names) that are missing. A record is identified by its **slug**, which never changes, so a seeded record that was renamed is still found and left alone. It never edits, reactivates or un-archives anything (names, translations, pictures, order and state stay as administrators set them) and writes no audit entries. If a new record's name is already used by another record, the command changes **nothing** and lists each clash (for example `category 'art-and-paintings': the English name 'Art and Paintings' is already used by 'mine'`). Any failure rolls the whole run back. **The Kurdish Sorani and Arabic names are drafts for native-speaker review.**

Run on the real development database on 4 December 2026 after a verified backup: 7 categories, 37 subcategories, all active; the public API returns 7 and 37 in all three languages.

## Tests

```powershell
.venv\Scripts\python manage.py test catalog
```
