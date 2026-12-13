# Instructions for coding sessions on Dastkar

Dastkar is a multilingual marketplace for handmade and homemade products (graduation project, Erbil). Stack: Django 5.2 + DRF + PostgreSQL, Flutter. Read these first, in order:

1. [PROGRESS.md](PROGRESS.md): what exists, test results, Git state, how to start the app, known limits.
2. [ROADMAP.md](ROADMAP.md): remaining phases and their dependencies.
3. [DastKar.md](DastKar.md): confirmed requirements and decisions. It separates confirmed facts from proposals.
4. [README.md](README.md) and [docs/](docs/): setup, API, roles, backup, security. Link to them; do not copy them.

## Rules that never change

- **Start no phase until the user gives its instructions.** The user approves each phase. Do not add features that were not asked for.
- **Official terminology.** Use these names in code, database values, API, interface text, translations, tests and docs. Never substitute other words. Never call the role Seller.

  | | Name |
  |---|---|
  | English | Artisan |
  | Kurdish Sorani | دەستکار |
  | Arabic | أُسْطَة (plural الأُسْطَوات) |
  | Arabic Artisan Studio tab | مشغل الأُسْطَة |
  | English Artisan Studio tab | Artisan Studio |
  | Backend identifier | `artisan` (`is_artisan`, `manage_artisans`, `?role=artisan`) |

  The Arabic word is a deliberate branding decision. Do not replace it with حرفي, فنان or مبدع.
- **Exactly one Super Admin.** The database enforces it. Do not weaken the constraint or the triggers. Keep the **Driver** role (assigned by an Admin; permissions only for now).
- **Never reset or delete data.** No `docker compose down -v`, no dropping the `dastkar` database, no deleting accounts. Run `scripts/backup-db.ps1` before every migration. Rehearse risky migrations on a restored copy.
- **Real media folders are never cleaned recursively.** `backend/media/` and `backend/private_media/` (and the folders `DJANGO_MEDIA_ROOT` and `DJANGO_PRIVATE_MEDIA_ROOT` name) hold real pictures. Every test, script or demo that can write pictures must point both settings at a directory it created itself (`tempfile.mkdtemp()`, or a scratch folder) and may delete only that directory. Never `rm -rf`, `shutil.rmtree` or replace a real media folder, even to remove files a test left behind: list them and decide first.
- **Migrations:** only add new ones. Never edit applied migrations (`accounts` 0001 to 0010, `catalog` 0001 and 0002, `artisans` 0001 to 0006, `marketplace` 0001, `orders` 0001 to 0005, `customorders` 0001 and 0002, `messaging` 0001). Keep them reversible and non-destructive. Do not add a migration for wording changes. Rename in place when rows must survive (see 0006).
- **Audit history is not edited.** Entries written before the rename keep `is_seller` and `manage_sellers`; the Flutter audit screen maps them.
- **Secrets:** never commit `.env`, passwords, tokens, keys or database dumps. Never print the real Super Admin's password or ask for it; the owner signs in themselves. Check with `git ls-files "*.env*" "*.dump" "*.sql" "*.pem" "*.key"`: only `backend/.env.example` and `backend/e2e/integrity.sql` may appear.
- **Git:** commit only when asked; push only when asked. The remote is a private repository, branch `main`. Commit messages carry no attribution trailer, and tracked files do not mention the tools used. The repository's local Git config already holds the owner's noreply address.
- **Be honest about tests.** Say a test passed only after running it. State what was not tested.

## Conventions

**Backend** (`backend/accounts/`)
- The server decides every permission. The app hides controls only for convenience.
- Roles are derived from flags (`is_artisan`, `is_driver`, `is_staff`, `is_superuser`), never stored twice. Rules live in PostgreSQL constraints as well as Python.
- Change another person's account only through `services.change_account`, which locks the row, checks rank, validates and writes the audit entry in one transaction.
- Every error is `{"error": {"code", "message", "fields"?, "codes"?}}`. The app translates by `code`; it never shows server English.
- Use `accounts/permissions.py` classes (`IsCustomer`, `IsApprovedArtisan`, `IsDriver`, `IsAdmin`, `IsSuperAdmin`). Limit records to their owner inside the view.
- Registration cannot grant privileges. Unknown fields are refused (400).
- Each area has a test module; add tests beside the change.
- Artisan applications, profiles and specialties live in `backend/artisans/` ([docs/artisans.md](docs/artisans.md)). The `is_artisan` flag is only the role: product code must call `artisans.eligibility.publishing_eligibility`. Applicants' pictures are private (`PRIVATE_MEDIA_ROOT`, served only by the API); every upload goes through `dastkar/images.py`.
- Shops (Phase 3): the approved `BusinessProfile` is the shop; do not add a second shop model. Public visibility comes only from `artisans/shop.py` (`public_profiles`); ordering must call `shop.can_accept_orders`, publishing `publishing_eligibility`. Public shop pictures (`media/shops/`) are separate re-encoded copies; application pictures stay private and become public only through the confirmed publish endpoint. The exact address, the account email and personal phone are never in public responses ([docs/artisans.md](docs/artisans.md#the-shop-phase-3)).
- Products (Phase 4): `Product` belongs to the shop (`BusinessProfile`) and one `Subcategory`; do not add another shop or ownership model. Every selling change calls `publishing_eligibility(user, subcategory)` inside its transaction; publicly visible products come only from `products.public_products()`; lifecycle changes are dedicated validated actions, never a generic status field, and products are never hard-deleted. Product pictures are protected files served only by the API (never `MEDIA_ROOT`). Attribute forms come from the server schema (`catalog/attributes.py`); no screen hardcodes a category. Attribute management and product moderation are Super Admin only and not part of `manage_categories` or `manage_artisans` ([docs/artisans.md](docs/artisans.md#products-phase-4), [docs/catalog.md](docs/catalog.md#product-attributes-phase-4)).
- Audit output goes through `accounts/audit_safe.py` (an allowlist): when a new audit entry stores a new key, add it there on purpose; never show `changes` raw. List endpoints must not query per row (prefetch, then pass the rows in).
- Ordering (Phase 8, `backend/orders/`, in stages): available stock is `Product.available_stock` (`stock_quantity - reserved_quantity`); never compute stock from `stock_quantity` alone. Cart and addresses belong to the authenticated account; lock the user or cart row for every change ([docs/artisans.md](docs/artisans.md#cart-addresses-and-inventory-phase-82)). Checkout locks cart, accounts, shop, products, categories, subcategories (each by ascending id); order changes lock the order, then products, and move stock only through `checkout.release_stock` / `consume_stock`. Order copies are immutable (database triggers). Call `checkout.expire_overdue` before judging stock, never inside another transaction. The shop's steps go only through `orders/fulfillment.act`, the Super Admin's exceptional cancellation only through `orders/administration.cancel`; every timeline entry is written by `checkout.record_event`, which also writes the notices.
- Custom orders (Phase 9, `backend/customorders/`, in stages): requests and quotations change only through `customorders/services.py`; pictures only through `customorders/images.py` (private, owner and addressed shop only, never a URL). Lock order: the Customer's cart row, accounts, shop, category, subcategory (`FOR SHARE`), then request, then quotations; ordinary and custom orders share the cart row as the Customer serialisation point. Submitted requests, their pictures and quotation terms are frozen by database triggers; do not weaken them. The conversion key is `custom:<quote id>`. Schedule `expire_custom_requests` with `expire_orders`; its file removal is list-only unless `--delete-orphans` ([docs/artisans.md](docs/artisans.md#custom-orders-foundation-phase-92)). Conversion (Stage 9.5) goes only through `services.accept_quote`. **The one exception to `can_accept_orders`:** a closed or vacation shop may still turn an existing quotation into an order, but the seller must still pass `publishing_eligibility`; every other ordering path calls `can_accept_orders`. A custom order's simulated payment is refused, with nothing paid, when the seller is no longer eligible; a successful one is paid and confirmed in one transaction ([docs/artisans.md](docs/artisans.md#quotation-acceptance-and-order-conversion-stage-95)).
- Messaging (Phase 10, `backend/messaging/`, in stages; 10.2 backend, 10.3 REST API, 10.4 Flutter screens): the API views only translate, output comes from the allowlists in `serializers.py`, the shop's side never gets a Customer's identity, and the writability hint `reading.judge` changes only together with `services._judge` (`test_api.py` compares them). Conversations and messages change only through `messaging/services.py`; access only through `messaging/access.py` (the Artisan side needs the current role **and** the shop, never `IsApprovedArtisan` or ownership alone; staff never). Sending never moves the sender's read marker; only an acknowledgement does. Every send takes its locks from `messaging/locking.py` (S-G, S-P, S-O order first, S-C, toggles; the conversation row last; the cart row only when a Customer creates a conversation by slug) and reads every rule again after them; change none of those orders without rerunning `test_lock_audit.py` and `test_concurrency.py`. Keep the real foreign keys. Message notices are `message_new` and `shop_message_new` (constants in `artisans/notices.py`): they belong to no legacy scope, and nothing outside messaging marks them read. A custom conversation exposes no Customer identity and no identifier shared with a `shop` conversation. Push is Stage 13.1, not Phase 10 ([docs/artisans.md](docs/artisans.md#messaging-phase-10)). In the app, state lives in `frontend/lib/messaging.dart`: acknowledge only messages actually on screen, never resend an unanswered message by itself, and write no message history to disk ([docs/artisans.md](docs/artisans.md#messaging-screens-stage-104)).
- Notifications (Stage 10.5, `backend/notifications/`): one centre over `artisans.Notification`, no second table. Audience and visibility live only in `notifications/audience.py`; items are an allowlist; a message notice is never marked read there. Nothing imports `notifications`. A new notice kind must be added to the inventory in `notifications/tests.py` ([docs/artisans.md](docs/artisans.md#notification-centre-stage-105)).
- Marketplace (Phase 5, `backend/marketplace/`): discovery is one query over `products.public_products()` and favorites reuse it and `public_profiles()`; never add another visibility rule. Attribute filters use definition and option **ids**, never keys. Favorites belong to the authenticated account (`IsCustomer`), saving is idempotent and refused for nonpublic targets, a retained bookmark shows no listing data ([docs/artisans.md](docs/artisans.md#marketplace-and-favorites-phase-5)).
- Categories live in `backend/catalog/` ([docs/catalog.md](docs/catalog.md)); the category administration screens hardcode no taxonomy data (the old `CategoryGrid` tiles do, until the public catalog phase). Gradle may crash with little free memory (see PROGRESS.md, Lessons from Phase 1).

**Flutter** (`frontend/lib/`, layout in [frontend/README.md](frontend/README.md))
- Every user-visible string is an entry of the `T` enum in `l10n.dart` with English, Kurdish and Arabic text. A test fails if one is missing.
- Kurdish and Arabic are right to left (own `ckb` delegate); use start/end, not left/right. Digits are Western (0-9).
- State is `ChangeNotifier`, navigation is `Navigator`. Added packages so far: `http`, `material_ui`, `flutter_secure_storage`, `image_picker`. Add none without need.
- Translations are drafts for native-speaker review, except the role names above.

**Docs:** keep them short. Update the existing document instead of adding a new one. Dated test results go in `docs/testing-report.md`.

## Working in this environment (Windows, PowerShell)

- Flutter is not on `PATH` on the owner's machine: `C:\flutter_windows_3.50.1-stable\flutter\bin\flutter.bat`. Emulator: `Medium_Phone_API_37.0`; the app reaches the host at `http://10.0.2.2:8000/api`.
- Backend commands run from `backend/` with `.venv\Scripts\python`. Tests need PostgreSQL running.
- The desktop app that hosts the coding session is packaged so that its tool shells see a private copy of `%LOCALAPPDATA%`. Install packages and verify user-facing steps in the Terminal panel, not only in tool shells.
- Terminal-panel commands must be literal single lines (no pipes or variables); put longer logic in a script file.
- For live tests, e2e scripts and emulator checks, create a throwaway database (for example `dastkar_demo_x`) and server on port 8001, then drop them. Never point mutating tests at the real database. Use `scripts/demo-env.sh up|server|down <suffix>`: it only accepts `dastkar_demo_*`, stops at the first failure, and runs `backend/e2e/require_disposable.py` before every migrate, seed or server start. That guard asks PostgreSQL which database is really connected and refuses anything but `dastkar_demo_*` or a media folder that is not a throwaway one. Never chain such commands with `;` after `&&`, and never run `manage.py` seed or test-data commands without the guard.
- Never print values from `backend/.env`. The project folder lives in OneDrive; see [docs/database-security.md](docs/database-security.md).
- Avoid blind global find-and-replace: it once turned "resellers" into "reartisans". Review every replaced line.
