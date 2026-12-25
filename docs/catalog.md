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
- Upload limits are settings, also read from the environment: `IMAGE_MAX_BYTES` (2 MiB), `IMAGE_MIN_SIDE` (64) and `IMAGE_MAX_SIDE` (2048) pixels per side; the app scales to 2048 before sending. Publishing a picture that is already stored accepts `STORED_IMAGE_MAX_SIDE` (4096) and `STORED_IMAGE_MAX_BYTES` (12 MiB): uploads could be 4096 px before, and re-encoding can make a file larger than its upload.
- An account sends or publishes at most 20 pictures a minute and 120 an hour ([rate limits](api-auth.md#rate-limits)). A request that is refused (limit, owner, state or a full gallery) is refused before anything is decoded.
- Error codes for `image`: `required`, `image_too_large`, `invalid_image`, `unsupported_image_format`, `image_dimensions`.

### Where pictures live

Saved as `<MEDIA_ROOT>/catalog/<level>/<random>.<ext>` (random name, never the client's). `MEDIA_ROOT` is `backend/media/` unless `DJANGO_MEDIA_ROOT` names another folder; Git ignores `backend/media/`. This folder is **permanent data** next to the database: `scripts/backup-db.ps1` backs up only the database, so copy the media folder with it, and restore both together (a database row points at a file by path). A replaced or removed picture's file is deleted after the change commits. Tests use temporary folders; demo servers and emulator runs set `DJANGO_MEDIA_ROOT` to a throwaway folder. Never empty the real media folder during tests or cleanup. The project folder sits in OneDrive, so before production move the media folder out of it (see ROADMAP, hardening). Django serves `/media/` only while `DEBUG` is on; a real server must serve it.

## Category suggestions

An Artisan who finds no fitting category proposes a name and a reason. A category manager answers it once.

- **Approval records the answer only.** It never creates a category: creating one, with its three names, is a separate action in Categories.
- **A rejection needs a reason;** a note on approval is optional. The database holds this too.
- **Any active Artisan may suggest,** also one whose selling is restricted. The account is read again under its lock, so a suspension or a lost role that arrives during the request refuses it.
- At most 5 waiting, and no repeated waiting name (any spacing or case). After an answer the name may be suggested again.
- **Only the Super Admin and Admins with `manage_categories`** list and answer. Sending exactly the same answer again (same administrator, decision and note) changes nothing; anything else is `already_decided`.
- The audit entry `category_suggestion_decided` (Super Admin only) holds the administrator, the name, the status change and the note, never the Artisan or their reason.
- There is no notice: the Artisan sees the answer in their list. In the app the entry is in the Artisan Studio shop menu, and managers open it from Categories. Typed text stays after a refusal or a lost connection.

API: `GET`/`POST /api/catalog/suggestions/` (own rows only); `GET /api/admin/catalog/suggestions/?status=`; `POST .../<id>/decide/` with `decision` (`approved`, `rejected`) and `note`. Codes: `already_suggested`, `suggestion_limit`, `already_decided`, and `blank` for a rejection without a note.

Locks: a suggestion takes the Artisan's account `FOR NO KEY UPDATE`; an answer takes the suggestion row `FOR UPDATE`, and at commit its foreign keys take `FOR KEY SHARE` on the administrator's account. `catalog/test_concurrency.py` reads these from PostgreSQL.

Migrations: `catalog` 0003 adds the table and `accounts` 0018 the audit action (no SQL). Reversing 0003 is refused while any suggestion exists (in a disposable database, delete the rows first); audit entries stay.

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

## Product attributes (Phase 4)

The product editor shows the fields the Super Admin defines here, per category or per subcategory; no screen or form knows a category name, slug or id. Code: `catalog/attributes.py` (rules), `catalog/attribute_views.py` (API), models `AttributeDefinition` and `AttributeOption` (migration `catalog` 0002).

**A definition** has a stable `key` (never changes), a type, English, Kurdish and Arabic labels and help, `is_required`, a `unit` (measurements), numeric limits, a text length limit, a display order, `is_active` and `archived_at`. Types: `short_text`, `long_text`, `number`, `measurement` (a number in a fixed unit), `boolean`, `single`, `multiple`. Options have their own stable `key`, three labels, an order, and the same active and archived flags.

**Scope and inheritance.** Exactly one of `category` or `subcategory` is set (database check). The effective schema of a subcategory is its category's active definitions, then its own, each by display order. A key must be unique along that chain (`duplicate_key`): a category key cannot clash with a subcategory key beneath it, and nothing silently overrides anything. Restoring an archived definition re-checks the key.

**Changing definitions that products use.**
- Labels, help, order, required, active and numeric or length limits can change at any time; stored values are untouched.
- The key and the scope never change. The **type and unit cannot change once values exist** (`in_use`): archive the old definition and create a new one.
- Nothing is deleted (no delete endpoint). Archived definitions and options stay stored and linked to the products that hold them (foreign keys are `PROTECT`).
- An archived definition is no longer asked for or shown to customers. An archived option cannot be chosen again, but a product that already holds it keeps it, and may resend it unchanged.
- Adding a required attribute does **not** unpublish anything. Products that no longer satisfy the schema stay public, are flagged `issues` for their owner, and must satisfy current requirements the next time their selling content is edited, published or republished.
- Schema changes lock the category row; publishing locks it after the product, so a publish and a schema change cannot interleave.

**Values** (`ProductAttributeValue`, in `artisans`) are typed columns (text, decimal, boolean, options through a many-to-many), unique per product and definition. Validation: type, option membership and activity, numeric bounds (default 0 to 1,000,000,000, three decimals), text length, no duplicates, no keys outside the effective schema (so another category's attributes are refused). Values of a definition that stopped applying (another subcategory, archived) stay stored and are not shown.

**API (Super Admin only, `/api/admin/catalog/`).** `GET, POST attributes/` (filters `status` active, inactive or archived, `category`, `subcategory` (its effective set), `search`), `GET, PATCH attributes/<id>/`, `POST attributes/<id>/archive/`, `restore/`, `POST attributes/<id>/options/`, `PATCH attribute-options/<id>/`, `POST attribute-options/<id>/archive/`, `restore/`. `manage_categories` does not include this: it is not delegated. Every change writes an `attribute_*` audit entry.

**Seed.** `manage.py seed_attributes` (after `seed_catalog`) adds the missing initial definitions, found by category slug and key, creating them active with three-language labels. It never edits, reactivates or restores an existing definition. The Kurdish and Arabic labels are drafts for native-speaker review. The definitions are examples to review and change, not fixed forms; the food fields are information, not a food-safety certification:

| Category | Required | Optional |
|---|---|---|
| Homemade Food | ingredients | allergens (gluten, tree nuts, peanuts, dairy, eggs, sesame), serving size, shelf life, storage instructions, how it is prepared |
| Art and Paintings | art medium (oil, acrylic, watercolor, pencil or charcoal, digital, mixed), original or print, width, height (cm) | framing |
| Handmade Crafts | materials | width, height (cm), weight (g), care instructions |
| Accessories and Jewelry | material or metal | gemstone, length or size (cm), color, care instructions |
| Clothing and Embroidery | fabric, size | measurements, color, washing instructions |
| Personalized Gifts | materials | what can be personalized, packaging, occasion |
| Other Handmade Products | none | materials, width, height (cm), care or additional information |

Preparation time and customization are not attributes: they are fields of the product itself. Measurements carry sensible limits (for example width and height 0.1 to 1000 cm, weight 1 to 100,000 g), not zero to a billion. If a missing definition's key would clash with one that already applies to the same products (for example an administrator's subcategory attribute `materials`), the command stops and changes nothing, naming the clash.

The seed was run on the real development database on 5 December 2026 after a verified backup (`dastkar-20261205-131527.dump`): 34 definitions (34 active, 0 inactive, 0 archived) and 28 options; a second run created 0. It writes no audit entries. Accounts, grants, audit rows, categories and subcategories are unchanged.
