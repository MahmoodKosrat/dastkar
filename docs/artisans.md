# Artisan applications and specialties

Phase 2 (5 December 2026). Django app `artisans`. It builds on [accounts](rbac.md) and the [catalog](catalog.md). Shops and products come later; nothing here publishes anything.

## Four different things

| Term | Meaning | Where it lives |
|---|---|---|
| **Artisan role** | The account may use Artisan Studio | `User.is_artisan` (set by an approved application, or by an administrator on an older account) |
| **Business profile** | Approved business information | `BusinessProfile` (one per account) |
| **Approved specialties** | The subcategories this Artisan may sell in | `ApprovedSpecialty` rows |
| **Publishing eligibility** | Role + active account + profile + an approved specialty whose subcategory and category are active + no selling restriction | `artisans/eligibility.py`, `publishing_eligibility(user, subcategory=None)` |

Giving someone the role by hand (`PATCH admin/users/<id>/` with `manage_artisans`, as before) grants **only the role**: such an account has no profile, so it is **not eligible** to publish and has an onboarding path (it can apply like anyone else). Removing the role also ends eligibility. Existing accounts and grants were not touched. The future product phase must call `publishing_eligibility`, never `is_artisan` alone.

## Models (`artisans/models.py`)

- `Application`: one account's request. Draft business fields, location, consents, status, review fields. Constraint: **one open application** (draft, pending or changes requested) per account; statuses are checked by the database; the slug is reserved when the business name is first saved, unique, never changed (display names may repeat).
- `ApplicationSpecialty`: the requested subcategory (FK, the authority) plus a label snapshot, with the reviewer's `decision` and a reason for the applicant. Parent categories are not stored: they follow from the subcategory.
- `PortfolioImage`: a past-work picture, private (`is_public` is the applicant's choice for later; nothing public reads it).
- `ApplicationReview`: the history: actor, action, statuses, a `message` for the applicant and an `internal_note` for reviewers.
- `BusinessProfile`: the approved copy of the business data (name, description, links, place, address, public phone with consent version and time, options, `restricted_at`). The source application and its pictures stay.
- `ApprovedSpecialty`: unique per (profile, subcategory); never deleted; who approved and from where (`application` or `request`).
- `SpecialtyRequest`: an Artisan's request for another subcategory; one pending request per subcategory.
- `Notification`: in-app notice of a decision (applications and specialty requests only).

Migrations: `accounts` 0008 (new audit actions) and `artisans` 0001, new and reversible; rehearsed on a restored backup before the real database was migrated.

## Lifecycle

`draft → pending → approved | rejected | changes_requested`; `changes_requested → pending` (resubmit); `draft | pending | changes_requested → withdrawn`. Approved, rejected and withdrawn are final: a rejected or withdrawn applicant may start a new application (an approved account cannot). The applicant edits only in draft and changes requested. Every move is written to the history; the transition table is `Application.TRANSITIONS`.

## History and starting again

Nothing is deleted. Rejected and withdrawn applications stay in the applicant's own list (`GET applications/`, with the message they were sent) and in the reviewers' list and detail (history, decisions, private notes). A new application can start from an earlier one: `POST application/` with `{"copy_from": <id>}` (an earlier, submitted application of the same account; anything else is refused with `not_found`) copies only the business details (`REUSED` in `services.py`) and the specialties that are still available. It never copies status, decisions, review history, pictures, the slug, **or consent**: terms and the public phone must be accepted again. The old record is untouched. In the app, "Apply again" does this, and the wizard says the details came from the earlier application.

## Selling restriction

A reviewer with `manage_artisans` (or the Super Admin) can stop an approved Artisan from publishing without touching the account.

- **Restrict** (`POST profiles/<id>/restriction/`, a non-blank `reason` of up to 500 characters is required) sets `restricted_at` and the reason. **Restore** (`DELETE`) clears them. Doing either twice is `invalid_transition`.
- Only the flag changes: the account stays active and signed in, `is_artisan` stays, Customer functions work, specialties and the profile are kept. Specialty requests are refused while restricted (`selling_restricted`).
- **Restoring only lifts the flag.** `publishing_eligibility` still decides: a suspended account, a missing profile or no available approved specialty keep the Artisan ineligible, and the response lists the remaining reasons.
- `GET profiles/<id>/restriction/` returns the profile, `eligible_to_publish`, `ineligible_reasons`, `account_active` and the history of restrictions and restorations (who, when, reason), read from the audit log. The reviewer's application detail carries `profile_id` once the application is approved; that is how the app reaches it.
- Every change writes an audit entry (`selling_restricted` with the reason, `selling_restored`) and an in-app notice to the Artisan (`selling_restricted` with the reason, `selling_restored`); Artisan Studio shows the restriction and its reason. Nobody can restrict their own account.
- App: the review screen of an approved application has a **Selling status** section (eligible or not and why, Restrict, Restore, history). Restricting asks for the reason in a dialog that says what will happen; restoring asks for confirmation.

## The shop (Phase 3)

A shop is the approved `BusinessProfile` plus its public pictures: no second model. Code: `artisans/shop.py` (rules, output, changes) and `shop_views.py`. Migration `artisans` 0002 only adds columns with defaults and the `ShopImage` table; existing rows are untouched.

**Added to `BusinessProfile`:** `bio`, `logo`, `cover` (public, `MEDIA_ROOT/shops/`), `address_public` and `address_public_at`, `availability` (`open`, `closed`, `vacation`), `vacation_start`, `vacation_end`, `availability_message`, `working_hours`, `by_arrangement`, `service_areas`, `delivery_info`, `pickup_instructions`, `preparation_info`, `policies`. **`ShopImage`**: a public portfolio picture (`image`, `caption`, `position`, `is_published`). The slug is set at approval and never changes.

### Owner API (`/api/artisans/shop/`, approved Artisans only)

Requires an active, non-staff account with the Artisan role **and** an approved profile; a manually granted role without a profile gets 403 and keeps the onboarding path. A restricted Artisan may still edit (nothing becomes public, see below).

| Method | Path | Does |
|---|---|---|
| GET, PATCH | `shop/` | the shop as its owner sees it (private address, consent record, completeness, counts, eligibility, which application pictures could be published); change any subset of the editable fields |
| PUT, DELETE | `shop/logo/`, `shop/cover/` | multipart `image`; replacing or removing deletes the old file after commit |
| POST | `shop/portfolio/` | multipart `image` and optional `caption`; at most `SHOP_PORTFOLIO_MAX_IMAGES` (default 12) |
| PATCH, DELETE | `shop/portfolio/<id>/` | `caption`, `is_published` (hide or show); remove |
| POST | `shop/portfolio/order/` | `{"ids": [...]}` every picture exactly once |
| POST | `shop/publish-application-picture/` | `{"kind": "logo"\|"cover"\|"portfolio", "id", "confirm": true}`: an independent, re-encoded public copy of the Artisan's own application picture; without `confirm` it is refused; the private original and its application are untouched. A stored picture over 2048 px answers `429` with `Retry-After: 5` while another one is being published |

Editable fields: `business_name`, `description`, `bio`, `years_experience`, `social_links`, `operates_from`, `city`, `district`, `address_detail`, `address_public` (+ `confirm_address_public`), `public_phone` (+ `accept_public_phone`), `offers_delivery`, `offers_pickup`, `accepts_custom_orders`, `service_areas`, `delivery_info`, `pickup_instructions`, `preparation_info`, `policies` (`preparation`, `custom`, `cancellation`, `returns`, `delivery`), `availability`, `vacation_start`, `vacation_end`, `availability_message`, `working_hours`, `by_arrangement`. Anything else (`slug`, `restricted_at`, `is_artisan`, `specialties`, status, approval dates) is refused with 400. Specialties change only through the specialty request workflow.

Rules enforced by the server: changing the public phone needs `accept_public_phone` (error `consent_required`) and stores the consent version and time again; making the exact address public needs `confirm_address_public` and a non-empty address (`confirmation_required`, `required`); vacation end not before start (`end_before_start`) and not in the past (`date_in_past`); working hours as below. Every change runs in a transaction on the row-locked profile; image uploads are cleaned first, so a refused upload stores nothing, and a failed row save removes its file.

### Public API (no sign-in; `/api/shops/`)

| Path | Does |
|---|---|
| `GET /api/shops/` | paginated list: `slug`, `business_name`, `logo`, `city`, `district`, `state`, a few specialties. `search` (name), `city` (city or neighborhood), `specialty` (subcategory id), `category` |
| `GET /api/shops/<slug>/` | the storefront |
| `GET /api/shops/<slug>/portfolio/` | published pictures in order |

**Who is public.** An active, non-staff account that still has the Artisan role, a profile with **no selling restriction**, and at least one approved specialty that is available now (subcategory and category active, not archived). Temporarily closed and vacation shops stay visible with their message. Restricted, suspended, deleted and role-less accounts, and shops whose specialties are all unavailable, return 404 everywhere (list, detail, portfolio); the owner and reviewers still see them with the reason. Filters count only available specialties.

**What is public.** Names, logo and cover, description, bio, years, city and neighborhood, the public business phone (consented), social links, available specialties (three languages), published portfolio, working hours, availability, delivery and pickup options, service areas, delivery information, preparation time, policies, `path` (`/shops/<slug>`; no deep link is configured). **Never public:** the account email or personal phone, application records, notes, restriction reason, private pictures or their paths. The exact address and the pickup instructions appear only while `address_public` is on, because instructions can reveal a home address.

### Availability

`shop_state(profile, now)` returns `state` (`restricted`, `vacation`, `temporarily_closed`, `open`), the Artisan's `message`, `within_hours` and `accepting_orders` (true only when the state is `open`). A restriction always wins: the Artisan's setting is stored but cannot reopen the shop. Vacation is active between `vacation_start` and `vacation_end` (calendar days in `Asia/Baghdad`, both ends inclusive; open ended if blank); a future start shows as open with `vacation_scheduled`. Scheduled working hours never change the state: they only drive `within_hours`. **For the ordering phase:** call `shop.can_accept_orders(profile)` (eligible to publish **and** open), never the Artisan's setting.

### Working hours

`{"mon": [["09:00", "13:00"], ["16:00", "20:00"]], ...}` with keys `mon`..`sun`, `HH:MM`, at most three intervals a day, opening before closing within the day (no overnight), sorted and non-overlapping; a missing day is closed. `by_arrangement` replaces the schedule for appointment-only shops. No booking system exists.

### Reviewers

`GET /api/admin/artisans/profiles/` (paginated; `search`, `restricted=true|false`) and `GET /api/admin/artisans/profiles/<id>/` (private fields, eligibility, restriction history and the public preview, `null` when not public) for the Super Admin or an Admin with `manage_artisans`. Restriction and restoration stay in `profiles/<id>/restriction/`, which now also returns `availability` and `publicly_visible`; the app shows them in the "Selling status" section with a link to the public shop. The shop owner's own edits are not audited (only restrictions and decisions are).

### Future product publishing (Phase 4)

A product must call `publishing_eligibility(user, subcategory)` to publish and `can_accept_orders(profile)` to take an order. The storefront already has a products section with an empty state; nothing fabricated is shown.

### Pictures

Private application pictures stay in `private_media/` (API only). Public shop pictures are separate files in `media/shops/`, always re-encoded by `dastkar/images.py` (no EXIF, content and size checks); publishing an application picture creates a new file, and removing a public picture never touches the application. New uploads are at most 2 MiB and 2048 px a side; publishing a stored application picture accepts up to 4096 px and 12 MiB, and never changes the original. Uploads and publishing share one limit per account, and a refused one is never decoded ([picture limits](catalog.md#pictures)). Under `DEBUG` Django serves `/media/`; in production the web server must, and must not serve `private_media/`.

## Products (Phase 4)

A product belongs to the shop (`BusinessProfile`) and to one `Subcategory` (the category follows from it). Models `Product`, `ProductImage`, `ProductAttributeValue` in `artisans/models.py` (migration `artisans` 0003; attribute definitions are in `catalog`, see [catalog.md](catalog.md#product-attributes-phase-4)). They live in `artisans`, not `catalog`, because `artisans` already imports `catalog`; the other direction would be circular. Code: `artisans/products.py` (rules and services), `product_views.py` (API).

**Money and stock.** Prices are whole IQD integers (`price_iqd` 1 to 100,000,000, optional `discount_price_iqd` strictly below it); `effective_price_iqd` is computed by the server and cannot be sent. Booleans, fractions and strings are refused. Database checks repeat the rules. `production_mode` is `ready_made` (stock quantity, zero or more) or `made_to_order` (preparation time in hours or days); `is_customizable` is independent of both; `is_available=false` marks it temporarily unavailable without hiding it. Switching mode clears the other mode's field. Ordering (Phase 8) later added reservations and deductions.

**Changing stock.** A `PATCH` that changes the stock (or switches to made to order while a figure is stored) also sends `expected_stock_quantity`, the figure the person saw (`null` if there was none). The server compares it under the product lock: a different figure answers `409 stock_changed` and saves nothing, so deliveries made meanwhile are not undone. Reservations are not part of the figure, so a new order is no conflict. A missing figure is `400 required`; a figure with no stock change is `400 not_applicable`. The app sends stock only when it was edited; after a refusal it shows the current figure and does not send again by itself. After a stock save that got no real answer (a lost connection or a server fault) it sends nothing by itself either: on the next press it reads the product first, and if anything was saved since the screen was filled it shows the current figure and sends nothing. The figure alone could not show that, since deliveries may bring the stock back to the old number; `updated_at` can, because deliveries leave it. App and server must be updated together.

**Lifecycle** (`Product.TRANSITIONS`, one validated action per change, no generic status field, no delete endpoint):

| From | Artisan action | To |
|---|---|---|
| draft | publish | published (needs a valid, complete listing) |
| published | hide | hidden |
| hidden | publish ("publish again") | published (validated again) |
| draft, published, hidden | archive | archived (final for the Artisan) |
| any but removed | duplicate | a new draft |
| any but removed | (Super Admin) remove, with a reason | removed |
| removed | (Super Admin) restore | hidden, never straight to published |

An administratively removed product cannot be edited, published, hidden, archived or duplicated by its Artisan, who can still read it and the reason. **Duplicate** copies the fields and attribute values into a new draft and does **not** copy pictures (no shared files); the Artisan adds them again. There is no individual approval queue: publishing is direct after validation.

**Eligibility** is `publishing_eligibility(user, subcategory)`, reused as is and checked inside the transaction, for create, any content edit, a subcategory change, picture changes, duplicate, publish and republish (`not_eligible` reasons come back as codes such as `specialty_not_approved`, `specialty_unavailable`, `selling_restricted`). Approving one subcategory approves neither its siblings nor the category. A manually granted role without a profile gets 403. Drafts and listings stay stored when eligibility is lost; an Artisan with a profile can still read them and **hide or archive** them, but cannot edit, add pictures, duplicate or publish. Owner, shop and status come from the account and the endpoint, never from the request (unknown fields are refused).

**Listing validation** (`listing_errors`): title, description, price, stock (ready-made) or preparation time (made to order), at least one picture with a cover, and every required attribute of the effective schema. A **published** product is validated after every edit and the edit is refused if it would leave the listing invalid, except that the schema may have grown: see the attribute policy. Changing the subcategory validates the new schema; values of attributes that do not apply there stay stored, hidden, and return if the subcategory is changed back.

**Availability is not visibility.** `is_available`, stock and the shop's closed or vacation state never enter the visibility query: such a product stays public, its pictures stay served, and the app says "Temporarily unavailable", "Out of stock" or the shop state (unavailable takes precedence over the stock tag). Only publication status, eligibility and the catalog hide a product.

**Locking.** Every Artisan change takes locks in one order, each naming only its own row (`of=("self",)`): the shop (so a selling restriction cannot slip in between check and write), then the product, then the category (`products._lock_schema`, before the eligibility check). Schema changes in `catalog/attributes.py` take only the category row, so a publish and a schema change are serialised: the publish validates the schema wholly before or wholly after the change. If the change comes first the publish is refused with `attributes.<key>: required`; if the publish comes first the product stays published (a new required attribute never unpublishes) and is flagged `issues`. Administrative removal locks only the product. Visibility itself is evaluated on every read, so a concurrent category deactivation, restriction or suspension can never expose a product, it can only hide one.

**Public visibility** is one query, `products.public_products()`: status `published`, shop in `shop.public_profiles()` (active non-staff Artisan, no restriction, an available specialty), the **exact** subcategory approved for that shop, and subcategory and category active and not archived. Lists, details and pictures all use it, so restriction, suspension, role removal, a lost approval, a deactivated category or an administrative removal hide a product at once, and restoring the cause shows it again (a product the Artisan hid, archived or that was removed never returns by itself). Closed and vacation shops keep their products visible with the shop state; out-of-stock and unavailable products stay visible with that indication; none of these implies that ordering exists.

**Pictures** use `dastkar/images.py` and are stored in **protected storage** (`private_media/artisans/products/`, no URL, no `MEDIA_ROOT`). Up to `PRODUCT_MAX_IMAGES` (10); the first picture is the cover; a cover is exactly one (database constraint); order, replace, remove and cover changes run on the row-locked product; a refused upload stores nothing, a failed save removes its file, replaced and removed files go after the commit; the last picture of a published product cannot be removed (hide it first). Private application pictures are never reused. Served only by the API with `Cache-Control: private, no-store`: the owner's file endpoint (any status), the Super Admin's, and the public one that applies the visibility query on every request, so a known URL stops working when the product is hidden. Already downloaded copies cannot be revoked. **Product videos are deferred** (policy, duration and processing not decided), not removed from the project.

### Product API

Artisan (`/api/artisans/`, IsCustomer + an approved profile): `GET products/schema/` (eligible subcategories, each with its effective attribute schema and the image limit; no admin access needed), `GET, POST products/` (`status` filter, paginated), `GET, PATCH products/<id>/` (the detail includes `preview`, exactly the public view, `issues`, `schema`, `attributes`), `POST products/<id>/publish|hide|archive|duplicate/`, `POST products/<id>/images/`, `PUT, DELETE products/<id>/images/<image>/`, `POST products/<id>/images/<image>/cover/`, `POST products/<id>/images/order/` (every id exactly once), `GET products/<id>/images/<image>/file/`.

Public (no sign-in, `?lang=en|ckb|ar` for taxonomy and attribute labels; Artisan-written text is not translated): `GET /api/products/<id>/`, `GET /api/products/<id>/images/<image>/`, `GET /api/shops/<slug>/products/` (paginated). Responses are allowlisted: no owner, account contact, address, notes, restriction or file paths.

Super Admin only (`/api/admin/artisans/`): `GET products/` (`status`, `shop`, `category`, `subcategory`, `search`), `GET products/<id>/`, `GET products/<id>/images/<image>/`, `POST products/<id>/remove/` (`{"reason"}`, required) and `restore/`. Removal hides the product and its pictures at once, writes a `product_removed` audit entry (actor, product, status change, reason) and an in-app notice to the Artisan. Attribute and product moderation are **not** part of `manage_categories` or `manage_artisans` and are not delegated.

## Marketplace and favorites (Phase 5)

Code: `backend/marketplace/` (`discovery.py`, `views.py`, `models.py`), `backend/dastkar/search.py`. Flutter: `frontend/lib/screens/marketplace.dart`, `frontend/lib/favorites.dart`.

**Visibility.** Every discovery query starts from `public_products()`; favorites reuse `public_products()` and `public_profiles()`. Nothing in this phase decides visibility itself. Draft, hidden, archived, removed and ineligible listings, and shops that are restricted or lost their approval, never appear in search, filters, pages, favorites or pictures. Unavailable, out-of-stock, closed-shop and vacation-shop products stay listed with `is_available`, `in_stock` and `shop.state`.

### Product list: `GET /api/products/` (no sign-in)

Paginated (`page`, `page_size` up to 100) with the usual `count`, `next`, `previous`, `results`. Items: `id`, `title`, `subcategory`, the three prices, `production_mode`, `in_stock`, `is_available`, `cover` (public picture URL) and `shop` (`slug`, `business_name`, `city`, `district`, `state`). No owner, stock count or private field.

| Parameter | Meaning |
|---|---|
| `search` | Every word (max 6, 100 characters) must appear, case-insensitively, in the title, description, shop name or a category or subcategory name in any language. Arabic vowel marks and tatweel are ignored in the query and in the stored text (`NoMarks` in `dastkar/search.py`); the Arabic-keyboard letters ك and ي also match the Kurdish ک and ی (query and stored text are folded the same way in `fold` and its SQL twin `Folded`; stored and displayed text never change). Other variants (for example ى, ە/ه) are not folded. `%` and `_` are plain text. |
| `category`, `subcategory` | Public ids; a subcategory outside the category is `400 not_in_category`. A subcategory implies its category. |
| `min_price`, `max_price` | Whole IQD, compared with the **effective** price (the discount when there is one). Minimum above maximum is `400`. |
| `city`, `district` | Case-insensitive substring of the shop's public city or district. |
| `mode` | `ready_made` or `made_to_order`. |
| `customizable`, `available` | `true` or `false`. `available=true`: the product is marked available and is made to order or in stock. |
| `sort` | `newest` (default), `price_asc`, `price_desc`. Ties break on id, so a page never repeats or skips a product. |
| `lang` | `en`, `ckb`, `ar` (names in the response). |
| `attr` | Repeatable attribute filter, below. |

`GET /api/products/filters/?category=&subcategory=&lang=` returns the filter controls for that scope: `{"attributes": [{id, type, label, unit, min, max, options: [{id, label}]}]}`. Only active, unarchived definitions of types boolean, single, multiple, number and measurement, and only their active options. A category gives that category's definitions; a subcategory also gives its own. Text attributes are not filterable.

**Attribute filters** use exact identities: `attr=<definition id>:<value>`, combined with AND, one per definition (max 8). Choice: option ids joined by commas (any of them). Boolean: `true` or `false`. Number and measurement: `min~max`, either side optional. A filter needs a `category` or `subcategory`; a definition outside that scope (including another category's definition with the same key), a non-filterable type, an option of another definition or an archived option is `400`. Products keep their archived selections; they just cannot be filtered by them (the Phase 4.1 rule is unchanged).

### Favorites: `/api/favorites/` (signed-in marketplace accounts)

Allowed: active, non-staff accounts (Customers, Artisans, Drivers). Guests get `401`; Admins and the Super Admin get `403`.

| Request | Result |
|---|---|
| `GET ids/` | Currently public saved `products` (ids) and `shops` (slugs), newest first, at most 2000 each. The app uses it for the hearts. |
| `GET products/`, `GET shops/` | Paginated, newest first. A public target is the card plus `available: true`, `saved_at`. A target that is not public now is only `{"available": false, "id" or "slug", "saved_at"}`. |
| `PUT products/<id>/`, `PUT shops/<slug>/` | Save; `{"saved": true}`. Idempotent. A target that is not public now is `404`, including a retained one. |
| `DELETE products/<id>/`, `DELETE shops/<slug>/` | Remove; always `204`, also for a hidden or unknown target. |

Policy: the owner is always the authenticated account. `FavoriteProduct` and `FavoriteShop` have a unique `(user, target)` constraint; saving uses `INSERT ... ON CONFLICT DO NOTHING`, so concurrent saves leave one row. A bookmark survives its target losing visibility, shows no listing data meanwhile, can be removed, and shows the full card again when `public_products()` or `public_profiles()` includes the target again (nothing is copied or restored by hand). Favorites are not deleted by lifecycle changes.

Migrations: `artisans` 0004 (index `product_discovery_idx` on `status, -published_at, -id`) and `marketplace` 0001 (the two models). Both reversible; no data is touched.

### Limits

Search is substring matching without ranking or stemming (no `pg_trgm`); the price sort has no expression index. Fine for a catalogue of thousands, to revisit before large scale. `city`/`district` are free text because the area list is an open decision. Rating sort, popularity and discounts beyond the real prices do not exist (no reviews yet). The Flutter list pages with a "Load more" button, not endless scrolling.

## Cart, addresses and inventory (Phase 8.2)

Code: `backend/orders/`; Flutter `lib/cart.dart`, `screens/cart.dart`, `screens/addresses.dart`. Placing orders: [below](#checkout-and-orders-phase-83). Business decisions: [DastKar.md](../DastKar.md#ordering-decisions-approved-7-december-2026).

**Inventory.** `Product.stock_quantity` is what is physically there; `reserved_quantity` (written only by ordering) is the part held for orders. Available = stock minus reserved. The database keeps `0 <= reserved <= stock` and allows no reservation on made-to-order products. Public responses give only the available number as `stock_quantity`; the owner and Super Admin also see `reserved_quantity` and `available_quantity`. An edit below the reserved units is `stock_quantity: below_reserved`; switching to made to order while reserved is `production_mode: has_reservations`. Shops have `delivery_fee_iqd` (0 to 1,000,000, default 0), set in the shop settings and public.

**API** (signed-in Customers, Artisans and Drivers; guests `401`, staff `403`):

| Request | Result |
|---|---|
| `GET addresses/`, `POST addresses/` | The account's addresses (default first); fields `recipient_name`, `phone`, `city`, `district`, `details`, `is_default`. At most 5 (`too_many_addresses`); the first becomes the default |
| `GET`, `PATCH`, `DELETE addresses/<id>/` | Owner only (`404` otherwise). Exactly one default: it cannot be switched off (`default_required`); deleting it makes the oldest remaining one the default |
| `GET cart/`, `DELETE cart/` | The cart; clearing it |
| `POST cart/items/` `{product, quantity=1, replace=false}` | Adds to the line. Another shop's product is `409 different_shop` unless `replace` (a refused add removes nothing). Not public: `404`. Codes: `own_product`, `unavailable`, `insufficient_stock`, `max_quantity` (50), `cart_full` (30 lines) |
| `PUT cart/items/<product>/` `{quantity}`, `DELETE` | Lowering is always allowed; raising needs the product purchasable in that number |

Cart response: `shop` (name, slug, state, `accepting_orders` from `can_accept_orders`, delivery and pickup flags, fee; `null` when the shop is not public), `items` (`product_id`, `quantity`, `issues`, and for public products title, prices, `line_total_iqd`, `max_quantity`, cover), `count`, `subtotal_iqd` (lines without issues), `totals.delivery` and `totals.pickup` (`null` when not offered), `ready`. A line whose product is not public shows only `product_id`, `quantity` and `["not_available"]`. Issues: `not_available`, `unavailable`, `out_of_stock`, `insufficient_stock`, `own_product`. Nothing is priced from the client and nothing is reserved. Pickup is offered only when the shop also has `pickup_instructions`.

Every change locks one row of the account (the user for addresses, the cart for lines), so parallel requests cannot break a limit.

## Checkout and orders (Phase 8.3)

Code: `backend/orders/checkout.py`; Flutter `screens/checkout.dart`. Payment is cash on delivery or a labelled simulation ([below](#payment-expiry-and-recovery-phase-84)). The shop's actions are [below](#shop-orders-phase-86); administration and notices are in [Phase 8.7](#order-administration-and-notices-phase-87).

**Records.** `Order` (number `DK-000001` from the id; customer, shop and its name and phone; `status`, `payment_status` and `stock_state` separately; delivery address or pickup details; subtotal, fee, total in whole IQD; idempotency key and request fingerprint), `OrderItem` (title, subcategory names, list and unit price, quantity, line total, production mode, preparation time; no pictures) and `OrderEvent` (the timeline). Database triggers refuse any change to the copied values, items and events; only statuses move.

**API** (same accounts as the cart; another account's order is `404`):

| Request | Result |
|---|---|
| `POST orders/preview/` `{fulfillment, address, payment_method="cod"}` | What would be ordered now: items with prices, fee, total. Reads only |
| `POST orders/` with header `Idempotency-Key` (16 to 64 letters, digits, `-`, `_`) and `{fulfillment, address, payment_method, items: [{product, quantity, unit_price_iqd}], delivery_fee_iqd, total_iqd}` | `201` with the order. The same key and payload: `200` with the first order, even though the cart is empty by then |
| `POST orders/<id>/cancel/` | The Customer's pending order: cancelled, payment voided (refunded if paid), stock released. Repeating it changes nothing |

Errors: `409` `cart_empty`, `attempt_abandoned`, `cart_changed` (products or quantities differ), `price_changed` (any unit price, the fee or the total differs), `shop_cannot_accept_orders`, `order_limit` (10 in progress), `unpaid_limit` (3 unpaid simulated), `idempotency_conflict`, `invalid_transition`; `400 checkout_blocked` with `items.<product>` codes (`not_available`, `unavailable`, `out_of_stock`, `insufficient_stock`, `own_product`, `pending_limit`); `400` field codes `delivery_unavailable`, `pickup_unavailable` (`fulfillment`), `required`, `unknown_address`, `not_allowed` (`address`). Delivery needs one of the account's addresses; pickup has no fee, and its details are copied but not returned before confirmation.

**Transaction and locks.** Placing locks, in order: the cart; the Customer's and Artisan's accounts; the shop; the products; their categories; their subcategories (each group by ascending id). Every rule is read **after the last lock**, which is the serialisation point; the order, reservations, items and first event are then written and the cart emptied, or nothing is. Accounts, categories and subcategories are locked `FOR SHARE`, so checkouts do not queue on them. The cart lock serialises one account's repeats and limit counts.

| Writer | Locks | With checkout |
|---|---|---|
| Artisan product changes | shop, product, category | Same order: one waits |
| Shop settings, selling restriction | shop | One waits |
| Product removal and restore | product | One waits |
| Category and subcategory changes | the row; reorder locks all siblings by ascending id | One waits; a change committed first refuses the order |
| Suspension or role removal (Customer or Artisan) | account | Same |
| Address changes | account | Same |
| Cancel, release, consume | order, then products | Checkout never locks an existing order, so no cycle |

**Reserved stock.** `release_stock` and `consume_stock` act only on an order whose `stock_state` is `held` (the caller holds the order lock); the database ties that state to the status. Completing an order consumes it.

## Payment, expiry and recovery (Phase 8.4)

**API** (owner only; another account's order is `404`):

| Request | Result |
|---|---|
| `GET orders/<id>/` | The order, with `expires_at` (or null) and `cancel_reason` |
| `POST orders/<id>/pay/` `{outcome: success\|decline}` | Simulated payment of a pending simulated order. No other field is accepted; no card data exists. Repeating an outcome changes nothing; a declined order can be retried. `409 order_expired`, or `invalid_transition` (cash, cancelled, or declining a paid order) |
| `GET orders/lookup/` + `Idempotency-Key` | The order that key made, else `404`. Creates nothing; waits for a placement still in progress |
| `POST orders/abandon/` + `Idempotency-Key` | The order if one exists; otherwise `204` and the key can never make one (`409 attempt_abandoned`) |

**Rules.** Fulfilment status and payment status are separate. A simulated order cannot be confirmed or later unless paid (database constraint, and `can_confirm`); cancelling a paid one records `refunded`; `settle_cod` marks cash paid on completion. At most **50 pending ready-made units of one product** per Customer across their pending orders (`pending_limit`).

**Deadlines:** unpaid or declined simulated orders 30 minutes after creation (a retry gets no extra time); paid simulated orders 24 hours after the successful payment; cash orders 24 hours after creation. Confirmed orders never expire. Expiry cancels with reason `payment_expired` or `confirmation_expired`, voids the payment (a paid one is recorded `refunded`), records an event with no actor and releases the stock once.

**When expiry happens.** Lazily, before stock is judged: cart read, add and raise; checkout preview and placement (the cart's products and the Customer's own orders); the public product page; the Artisan's product read and edit; order list and read; lookup and abandon; payment and cancellation. Product lists and the `available` filter do not trigger it. Globally and safely repeatable: `python manage.py expire_orders`. **Deployment requirement:** schedule it **every five minutes**; nothing schedules it yet. Until it is scheduled, a hold that lapsed keeps stock out of product lists and the `available` filter until something touches that product or Customer. The product views in `artisans` call `orders` through a local import, the one place that dependency runs backwards. A guest opening a product page can therefore cause these writes: each overdue order is expired once, by one indexed query per page view, so a guest cannot multiply the work.

**Locks.** Expiry, payment and cancellation lock the order, then (to move stock) its products by id, and re-check under the lock. A successful payment of a custom order (Stage 9.5) takes, after the order, the accounts, shop, category and subcategory `FOR SHARE` instead, as the shop's confirmation does. Each expired order has its own transaction, run **before** checkout takes any lock, never inside it. Lookup and abandon lock the cart, as placement does.

**Rolling back.** `orders` 0004 makes `migrate orders 0002` safe: it sets the payment history, the system events and the abandoned keys aside in `orders_kept_*` tables, and migrating forward puts them back. While rolled back, expired orders remain but their expiry events are hidden. Reverse 0004 together with 0003: reversing 0004 alone also sets the events aside, so expired orders show no reason until it is applied again.

An unfinished payment is continued from [My Orders](#my-orders-phase-85) until its deadline.

**Lost answers.** Before sending, the app saves the key and request (ids, quantities, prices, fee, total, payment method; no names, phones or addresses) in secure storage under the account's id. "Check status" only looks up. If nothing is found the Customer may send it again (checked against current data) or give it up, which retires the key on the server first. Another account never sees it.

## My Orders (Phase 8.5)

| Request | Result |
|---|---|
| `GET orders/?state=active\|past&page=` | The account's orders, newest first, 25 a page (`page_size` up to 100). `past` is delivered, rejected or cancelled; no `state` means all; another value is `400` |
| `GET orders/<id>/` | One order; another account's is `404` |

Every order answer (list, detail, place, pay, cancel, lookup, abandon) has the copied shop, items, prices and delivery address, `can_pay`, `can_cancel`, `expires_at`, `cancel_reason`, `timeline` (`at`, `from_status`, `status`, `payment_status`, `reason`, `by`: customer, shop or system; never an account) and `pickup`, which is null until the order is confirmed and again if it is rejected or cancelled. The Customer's overdue orders are expired before the answer. The list costs the same number of queries for any number of orders (expiring overdue ones aside).

The app shows payment and cancel buttons only from `can_pay` and `can_cancel`, reads the order again after a refused or unanswered action and when its deadline passes, and ignores answers meant for a previous account. Code: `frontend/lib/screens/orders.dart`.

`deadline` reads `order.events.all()`: lock and fetch an order before judging it (`_overdue`, `can_confirm`); never prefetch it first.

## Shop orders (Phase 8.6)

Code: `backend/orders/fulfillment.py`; Flutter `screens/orders.dart`. An active Artisan with an approved profile, and only its own shop; another shop's order is `404`.

| Request | Result |
|---|---|
| `GET artisans/orders/?state=new\|active\|past&status=&page=` | The shop's orders, newest first. `new` is pending, `active` confirmed to out or ready, `past` terminal |
| `GET artisans/orders/<id>/` | One order with `actions`, what may be done now |
| `POST artisans/orders/<id>/<action>/` | `confirm`, `prepare`, `dispatch`, `ready`, `complete` (no body), `reject`, `cancel` (`{reason}`, required, 500 characters, shown to the Customer) |

**Transitions.** pending: confirm or reject. confirmed: prepare. preparing: dispatch (delivery) or ready (pickup). out for delivery or ready: complete. Anything confirmed and not finished may be cancelled (this is also how a failed delivery ends). Repeating a step the Artisan already took changes nothing; any other is `409 invalid_transition`.

**Confirming** needs an unrestricted shop (`409 selling_restricted`), a paid simulated payment or cash (`payment_required`) and a deadline not passed (the order is expired, `order_expired`). Closing the shop or vacation mode stops new checkouts only (`shop_cannot_accept_orders` at placement); orders already placed may still be confirmed and fulfilled. A restricted shop may still reject, and finish or cancel what it had confirmed.

**Money and stock.** Reject and cancel release stock once and record `voided` or `refunded`. Complete consumes ready-made stock once and marks cash paid. Made-to-order lines hold no stock.

**Stuck orders.** A confirmed order never expires. If its Artisan is suspended or loses the role, nobody can finish it; the Super Admin cancels it ([8.7](#order-administration-and-notices-phase-87)).

**What the shop sees.** Pending, rejected and cancelled: a name (the recipient, or for pickup the account's name) and the delivery city and district. Confirmed to delivered: the recipient, phone and address copied into the order. Never the account's email or phone. For pickup the shop gets no phone; the Customer has the shop's.

**Locks.** An action locks the order; confirming then locks the Artisan's account and the shop `FOR SHARE` (the same order as checkout) and reads the restriction after that; nothing that holds those locks waits for an existing order; completing, rejecting and cancelling lock the products by id. Overdue orders of the shop are expired before reads.

## Order administration and notices (Phase 8.7)

Code: `backend/orders/administration.py`, `checkout.record_event`; Flutter `screens/orders_admin.dart`, `orders.dart`. **Super Admin only**: an Admin holding every permission gets `403`.

| Request | Result |
|---|---|
| `GET admin/orders/?search=&status=&payment_status=&shop=&from=&to=&attention=1&page=` | All orders, newest first. `search` is an order number (`DK-000012`, `dk-12` or `12`), anything else finds nothing; dates are `YYYY-MM-DD` business days (Baghdad); unknown values are `400` |
| `GET admin/orders/<id>/` | One order: shop, customer name, delivery city and district, items, totals, payment, timeline (`by`: customer, shop, driver, admin or system), `stuck`, `stuck_reason`, `actions` |
| `POST admin/orders/<id>/cancel/` `{reason}` | Exceptional cancellation, any order not finished. `reason` is required (500 characters) |

**Privacy.** Never a phone number, street address, pickup address, email, idempotency key or fingerprint.

**Stuck.** Confirmed, preparing, out for delivery or ready, and the Artisan's account is suspended, inactive or deleted, or has lost the role. A restricted Artisan can still finish, and a pending order expires by itself, so neither is stuck. From Stage 11.2 an order is also stuck when a revoked Driver still holds its goods (`stuck_reason` `driver_revoked`), and `actions` is empty on any unfinished order while a Driver holds them, because cancelling is refused.

**Cancelling.** Reuses `checkout._close`: stock released once, a paid simulated payment refunded, status, payment and timeline updated, and an `order_cancelled` audit entry (`object_type=order`, status, payment status and reason) written in the same transaction. Repeating it, or cancelling an order already cancelled, changes nothing; delivered and rejected orders are `409 invalid_transition`; an overdue pending order is expired instead (`409 order_expired`). No other request changes a status. It locks the order, then the products, never an account or shop, so it cannot cycle with payment, expiry, the shop's steps or the Customer's cancellation; none of the racing ones can run twice.

**Statistics** (`orders` in the overview, two aggregates): total, pending, active, delivered, cancelled, rejected, `delivered_value_iqd` (the sum of the totals of delivered orders, delivery fees included; **not platform revenue**; cancelled, rejected and refunded orders are not in it) and `needs_attention` (stuck orders, also an overview attention entry).

**Notices.** `checkout.record_event` is the only way a timeline entry is written, and it writes the notices in the same transaction: a rollback removes them and a repeated request, which makes no event, makes none. The message is the order number only. Kinds `order_*` are the Customer's, `shop_order_*` the shop owner's (the same account may hold both):

| Event | Notified |
|---|---|
| Placed, payment succeeded | shop: `shop_order_placed`, `shop_order_paid` |
| Confirmed, preparing, out, ready, delivered, rejected, cancelled by the shop | Customer: `order_confirmed`, `order_preparing`, `order_out`, `order_ready`, `order_delivered`, `order_rejected`, `order_cancelled` |
| Cancelled by the Customer | shop: `shop_order_cancelled` |
| Expired | both: `order_expired`, `shop_order_expired` |
| Cancelled by the Super Admin | both: `order_admin_cancelled`, `shop_order_admin` |
| Payment refunded | Customer: `order_refunded` |

A declined payment notifies nobody. `artisans/me` has `unread_order_notices` and `unread_shop_order_notices` besides `unread_notifications` (the default scope: application and specialty decisions, selling restriction and restoration, and product removal and restoration); `artisans/notifications/?scope=orders|shop_orders` lists and marks one audience, with no scope only that default scope. The app shows a counter on the Customer home and in Artisan Studio that opens My Orders or Shop orders, which marks that audience read.

**Overdue orders.** The admin list, details, cancellation and the overview expire overdue orders first, at most 200 per request (oldest first), so one request never does unbounded work; the scheduled command has no limit.

## Custom orders foundation (Phase 9.2)

Code: `backend/customorders/` (`models.py`, `services.py`, `images.py`, `views.py`, `shop_views.py`, migration `0001_custom_requests`, command `expire_custom_requests`). The Customer's API and screens are Stage 9.3, the shop's side and the quotation decline Stage 9.4, order conversion Stage 9.5 (below); administration is Stage 9.6. The decisions below were confirmed by the owner on 10 December 2026 after the Stage 9.1 proposal.

**What a request is.** A Customer's structured request to one shop (`CustomRequest`: shop, subcategory, optional inspiration product, title, description, quantity 1 to 50, optional whole-IQD budget, optional advisory date, instructions, up to 5 reference pictures). It holds no stock and has no catalog product. A quotation (`Quote`) is one version of the shop's offer: unit price (1 to 100,000,000 IQD, the catalog ceiling, so a line fits an order's 32-bit unit price and its 64-bit totals), the request's quantity, completion days (1 to 180), terms, and validity. `CustomEvent` is the history, written from submission on (a draft has none).

| Rule | Value |
|---|---|
| Request life | 14 days from submission, then `expired` |
| Quotation validity | 3 days by default, 14 at most, never beyond the request's expiry (clamped); at most 5 versions in all, so after the fifth the Artisan can only decline |
| Limits per Customer | 3 drafts, 10 open requests (submitted or quoted), 2 open requests to one shop |
| Drafts | untouched for 30 days are deleted with their pictures; submitted requests are never deleted |
| New requests | refused for a closed or away shop, a restricted shop, a shop with custom requests off, the Customer's own shop, a subcategory the shop cannot sell, an inspiration product that is not the shop's customizable one. Judged when the draft is made and again at submission |
| Quoting | needs the account active and `publishing_eligibility` for the subcategory (so a restriction or a lost specialty blocks it); a closed or away shop may still quote. Declining and withdrawing are closing actions and stay allowed |

**States.** Request: `draft` -> `submitted` -> `quoted` (and back to `submitted` when the quotation on offer is declined, withdrawn or expires) -> `declined` (Artisan), `withdrawn` (Customer), `expired` (system), `ordered` (a later stage). Quotation: `offered` -> `accepted` (later stage), `declined` (Customer), `superseded` (a newer version), `withdrawn` (Artisan, or its request was withdrawn or declined), `expired`. A request is `quoted` exactly while one quotation is `offered`; a terminal request never keeps an actionable quotation. Every refusal is a `409` with a code (`request_expired`, `request_withdrawn`, `quote_expired`, `quote_changed`, `quote_limit`, `request_expiring`, `draft_limit`, `request_limit`, `shop_request_limit`, `not_a_draft`, `invalid_transition`). Repeating withdraw, decline or submit on a request already there changes nothing; offering a quotation takes the newest version the Artisan has seen, so a double tap conflicts.

**The database enforces** (triggers in migration 0001, checked again by the services, which give the readable code): a request is created as a draft; once submitted its shop, product, subcategory, text, quantity, budget, date, instructions and deadlines never change, and it is never deleted; the transition table; a closed request or quotation never changes; a quotation's terms are frozen, it is created `offered`, numbered in order, with the request's quantity and no later than its expiry, and is never deleted; pictures are capped at 5, positions are unique, and they are frozen and kept once the request is submitted; history is never edited or deleted; "quoted exactly while a quotation is on offer" is checked when the transaction commits. Not enforced by the database: the draft and open-request limits (they need the Customer lock below).

**Locks** (one order everywhere, a subsequence of checkout's: cart, accounts, shop, products, categories, subcategories):

1. the Customer's `Cart` row, the shared Customer serialisation point (conversion in Stage 9.5 takes it first and counts ordinary and custom orders together against the existing active and unpaid caps);
2. the Customer's and the Artisan's accounts, then the shop, the category and the subcategory, `FOR SHARE`, ascending ids; rules are read after them;
3. the request, then its quotations.

An Artisan's change skips 1, a deadline or a withdrawal skips 2. Existing writers of these rows (`set_restriction`, `change_account`, `catalog.update` and `set_archived`) lock one row each and never a second one in a crossing order; `LockOrderTests` shows each waits for a held submission or quotation and finishes. Order services lock an order, then products, and never a request. A deadline is applied by `lapse(pk)` in its own transaction before every action, so an action sees an expired request as expired and refuses with its code; never call it inside another transaction.

**Pictures.** `images.py`: private storage (`PRIVATE_MEDIA_ROOT/customorders/requests/`), no URL; `dastkar/images.clean_image` re-encodes every upload (JPEG, PNG or WebP only, metadata removed, size and dimension limits); names are random. Only the owner Customer (drafts too) and, after submission, the shop's owner while holding the Artisan role (Stage 9.7) can open one; anyone else, a Super Admin included, gets `404`. Files are removed after the commit of the transaction that deleted their row, one named file at a time; the folder is never emptied recursively. A rolled-back upload can leave a file: `sweep_orphans` lists unreferenced files older than an hour. The default run only lists. `expire_custom_requests --delete-orphans` deletes, and only when the folder is **paired** with the connected database: a marker file `customorders/.paired-database` holding the database's oid and name, written once and never overwritten by `expire_custom_requests --pair-media`. A restored copy, a disposable database or a database with another name finds a missing or foreign marker and deletes nothing; a `dastkar_demo_*` database is refused outright on the real `private_media/` folder, even with the flag. A file being uploaded is young and its row is not yet visible, so age protects it, and every file is checked against the rows again just before removal. **The real database is not paired yet**: run `--pair-media` once, on purpose, before ever using `--delete-orphans`.

**Expiry.** `expire_custom_requests` applies due deadlines (each request in its own transaction, judged again under its lock), deletes stale drafts and lists orphan files. **Deployment: schedule it every five minutes with `expire_orders`; nothing schedules either yet.**

**The Customer's API (Stage 9.3)** (`customorders/views.py`, `IsCustomer`: staff get `403`; another account's request or picture is `404`, the same as one that does not exist):

| Request | Result |
|---|---|
| `GET custom/requests/?state=open\|closed&page=` | The account's own requests, newest first (open: drafts, submitted, quoted). Applies at most 200 due deadlines of this Customer first |
| `POST custom/requests/` | A draft. `shop` is the public slug (a shop guests cannot see is `unknown`); the other fields as in the form above; unknown fields `400` |
| `GET` / `PATCH` / `DELETE custom/requests/<id>/` | One request (a due deadline applied first); edit or delete a draft only (`409 not_a_draft`) |
| `POST custom/requests/<id>/submit/`, `.../withdraw/` | Empty body. Repeating either changes nothing |
| `POST custom/requests/<id>/images/` (multipart `image`), `GET` / `DELETE .../images/<image id>/` | Add (throttle `custom_images`, 60 an hour per account, and the account's 20 pictures a minute), view or remove a reference picture. Viewing answers `Cache-Control: private, no-store` and `nosniff`; the addressed shop may view it once submitted |

`POST custom/requests/<id>/quotes/<quote id>/decline/` `{note?}` (500 characters, Stage 9.4) turns the quotation on offer down; the request waits for a new version; repeating it changes nothing. The detail holds the shop's slug and name, the subcategory names, the inspiration product, the fields, `can_edit`, `can_withdraw`, `actions` (`decline_quote` while a quotation is on offer), picture URLs (API paths, never storage paths), every quotation version (newest first) and the timeline (`by`: customer, shop, admin or system). No contact detail of anyone. Accepting a quotation: [Stage 9.5](#quotation-acceptance-and-order-conversion-stage-95).

**Notices** (`services._notices`, written by `_record` with the event: a rollback removes them, a repeat makes none, nobody hears about their own step; the message is the request number only):

| Change | Customer (`custom_*`) | Shop owner (`shop_custom_*`) |
|---|---|---|
| Submitted | | `shop_custom_new` |
| Quotation sent | `custom_quoted` (version 1), `custom_quote_revised` (later versions) | |
| Quotation declined by the Customer | | `shop_custom_quote_declined` |
| Quotation withdrawn by the shop | `custom_quote_withdrawn` | |
| Quotation ran out | `custom_quote_expired` | `shop_custom_quote_expired` |
| Request withdrawn by the Customer | | `shop_custom_withdrawn` |
| Request declined by the shop | `custom_declined` | |
| Request expired | `custom_expired` | `shop_custom_expired` |

A quotation replaced by a newer version says nothing (the newer one does). `artisans/me` has `unread_custom_notices` and `unread_shop_custom_notices`; `artisans/notifications/?scope=custom|shop_custom` lists and marks one audience; neither is mixed into the default scope (review decisions) or the order scopes.

**The shop's API (Stage 9.4)** (`customorders/shop_views.py`, `IsApprovedArtisan` and the account's own shop: another shop's request, a draft, or a picture of either is `404`; a Customer or staff `403`):

| Request | Result |
|---|---|
| `GET custom/shop/requests/?state=new\|quoted\|closed&page=` | The shop's requests, newest first (new: submitted; quoted: a quotation on offer; closed: declined, withdrawn, expired, ordered). Applies at most 200 due deadlines of the shop first |
| `GET custom/shop/requests/<id>/` | Requirements (quantity, budget, preferred date, instructions, inspiration product), pictures, every version, timeline, `actions`, `expected_revision` (versions so far), `versions_left` and `rules` (5 versions, 1 to 180 days, validity 3 by default and 14 at most). Nothing names or reaches the Customer |
| `POST .../<id>/quote/` `{unit_price_iqd, completion_days, terms?, valid_days?, expected_revision}` | A new version; the version before it, if on offer, is superseded. A stale `expected_revision` is `409 quote_changed`, so a repeat cannot make two. The quantity is the request's and cannot be sent |
| `POST .../<id>/quotes/<quote id>/withdraw/`, `POST .../<id>/decline/` `{reason}` | Withdraw the quotation on offer; decline the request (reason required, 500 characters). Repeats change nothing |

`actions` lists `quote` only when the account may sell in the subcategory (not restricted, specialty available), fewer than 5 versions exist and the request has more than a minute left; `withdraw_quote` while one is on offer; `decline` while open. A closed or away shop keeps `quote`; a restricted one keeps only `withdraw_quote` and `decline`. Expired and closed requests list nothing and are refused with their code. Pictures use the Customer's picture address (`custom/requests/<id>/images/<image id>/`), which the addressed shop may open once submitted.

**Artisan Studio** (`frontend/lib/screens/shop_custom.dart`): Custom requests (New, Quoted, Closed; a counter on the home screen), the request with the Customer's requirements, protected pictures, versions and history, and only the server's `actions`; the quotation form fills the last version in, shows the fixed quantity, works the total out as the price is typed, and confirms before sending with the version seen. A lost or refused answer is never resent: the form closes and the request is read again, so its versions show whether the quotation arrived. Withdrawing asks first; declining asks for the reason.

**The app (Customer)** (`frontend/lib/screens/custom_requests.dart`; the decline of a quotation, with an optional note, since Stage 9.4): "Request a custom order" on an open shop that takes custom requests and on its customizable products (guests are asked to sign in; staff see nothing); the form (subcategory from the shop's specialties, optional inspiration product, quantity, budget, date, instructions, up to 5 pictures once the draft is saved, with the freeze and no-contact-details warnings); My custom requests (profile, Open and Closed tabs, pages, a counter on the Customer home); the request with its pictures, quotations and history, and submit, edit, delete and withdraw, each confirmed. Every step disables its button while it is on its way; a lost answer on creating a draft says so, never retries, and offers "Open My custom requests" (replacing the form) to find a draft it may have made; answers for an earlier account are dropped. **Private pictures** (every `PrivateImage`: application, product and custom-request pictures) load through `ApiClient.privateBytes`: the token goes only to the API's own origin, an answer that arrives after the session changed is refused before it is decoded or cached, and the cache identity (`PrivateNetworkImage`) holds the session, so one account's picture can never be found for the next; signing in or out also empties the picture cache.

### Quotation acceptance and order conversion (Stage 9.5)

Code: `customorders/services.py` (`accept_preview`, `accept_quote`), `orders/checkout.py` (`delivery_terms`, `pickup_copy`, `check_limits`, `custom_line`, `_check_custom_seller`, `items_data`), migrations `orders` 0005 and `customorders` 0002; Flutter `screens/custom_accept.dart`.

| Request (Customer, `IsCustomer`; another account's request or quotation `404`) | Result |
|---|---|
| `POST custom/requests/<id>/quotes/<quote id>/accept/preview/` `{fulfillment, address?, payment_method}` | What accepting would make now, in checkout's preview shape (one line without a product), plus `quote` and `starts_as` (`confirmed` for cash, `pending` for simulated). Reads only |
| `POST .../accept/` the same plus what was reviewed: `{unit_price_iqd, quantity, delivery_fee_iqd, total_iqd}` | `201` with the order (checkout's order shape). The same body again: `200` with the first order. No other field is accepted |

Errors (`409` unless said): `quote_changed` (another version, or a price or quantity that is not the quotation's), `price_changed` (the fee or total differs, e.g. the shop changed its fee after the review), `quote_expired`, `quote_withdrawn`, `request_expired`, `request_withdrawn`, `request_declined`, `request_ordered`, `invalid_transition`, `idempotency_conflict` (accepted already with other choices), `order_limit`, `unpaid_limit`, the seller's eligibility reason (`selling_restricted`, `inactive_account`, `not_artisan`, `specialty_*`), and checkout's `400` field codes for delivery, pickup and address. The request then answers `order` (`id`, `number`) and lists no action; `customer_actions` lists `accept_quote` and `decline_quote` while a quotation is on offer. A shop that tries to revise, withdraw or decline an ordered request gets `request_ordered`.

**Transaction.** Outside it: the Customer's overdue orders are expired (`checkout.expire_overdue`) and the request's deadline applied (`lapse`). Inside, the Customer lock order: the **cart row** (shared with checkout, so limits count ordinary and custom orders together; the cart's lines are never touched), then the key `custom:<quote id>` is looked up first (a repeat returns the order even if a later restriction would now refuse it), then accounts, shop, category, subcategory `FOR SHARE`, the request, the quotation. Under those locks: the Customer is active and not staff; the quotation is the one on offer and `now` is before its validity and the request's expiry; `check_limits` (10 in progress, 3 unpaid simulated); `publishing_eligibility` for the request's subcategory. **`can_accept_orders` is deliberately not asked**: a closed or vacation shop may still turn its own quotation into an order (approved in Stage 9.1 and again on 10 December 2026; the one exception, recorded in CLAUDE.md). Delivery or pickup comes from `checkout.delivery_terms` (the shop's current fee and the Customer's own address, as checkout). Then, in one transaction: the order (cash `confirmed`, simulated `pending`), its one line, the first timeline event (the shop's `shop_order_placed` notice; nobody else is told about their own step), the quotation `accepted` with its order, the request `ordered` with its history.

**The order line.** `product` null, `production_mode` "custom", `prep_time_value` the completion days (unit `days`), the request title and subcategory names, list and unit price the quotation's, and `custom`: the request number and id, the quotation id and version, subcategory id, description, instructions, budget, preferred date, inspiration product, completion days, terms, validity, acceptance time and the reference picture ids (the pictures themselves stay where they are, frozen since submission, behind the request's picture address). Every order view adds `custom` (true or false) and each line's `custom`; the Super Admin's has no picture ids.

**The database enforces** (`orders` 0005, `customorders` 0002): a line without a product is exactly a custom line with its copy, and an ordinary line keeps its product; order lines are never rewritten (0002 trigger); `Quote.order` is one-to-one, set exactly when the quotation is accepted, at most one accepted quotation per request, and never changed (a closed quotation is frozen); at commit: an accepted quotation's request is `ordered`, its order belongs to the request's Customer and shop with the subtotal of price times quantity and has exactly one line, the copy of this quotation (price, quantity, days, terms, ids); a request is `ordered` exactly while one quotation is accepted; a custom line exists only on the order of an accepted quotation, and no line is ever added to such an order.

**Payment (Option B).** Cash orders start confirmed and cannot be cancelled by the Customer. A simulated order stays pending with the usual 30 minutes to pay (a decline can be retried). Before a successful payment is recorded, `_check_custom_seller` locks, after the order, the accounts, shop, category and subcategory `FOR SHARE` (the order the shop's confirmation uses) and reads `publishing_eligibility` again. **If the shop may no longer sell what was agreed (restricted, suspended, role removed, specialty unavailable), the payment is refused** (`409` with that reason) and nothing is written: the order stays unpaid and pending, with the same 30-minute deadline, retries and Customer cancellation (owner decision, 10 December 2026). Otherwise the payment and the confirmation are one transaction: the payment event, then a confirmation event with no actor (shown as "by system") that tells the Customer `order_confirmed`. A repeated successful payment changes nothing. The shop may reject an unpaid pending custom order, with a required reason (the Phase 8 rule, kept on purpose). The Super Admin reads the written agreement, never the reference pictures or a contact detail. `orders` never imports `customorders`: the subcategory id it needs is in the line's copy.

**After that it is an order.** Fulfilment (`prepare`, `dispatch` or `ready`, `complete`), the shop's cancellation and rejection, the Customer's cancellation of a pending order, the Super Admin's cancellation, simulated refunds, notices and statistics are the Phase 8 services; stock moves only for `ready_made` lines, so a custom line never reserves, releases or consumes anything. A cancelled or rejected custom order never reopens its request (it stays `ordered`, the quotation `accepted`).

**Audit of `OrderItem.product` before it became nullable.** Backend: stock settlement (`_settle`), the pending-units cap and `integrity.sql` filter `ready_made` lines; `expire_overdue(product_ids=...)` is a join; the three order views returned the id (now null for a custom line). Flutter: only `OrderLine.product`, read by checkout's ordinary review; it is now `int?`. Nothing else reads it.

**Rolling back.** `migrate orders 0004` first unapplies `customorders` 0002 (its links are copied into `customorders_kept_quote_order`) and then `orders` 0005 (custom lines into `orders_kept_custom_item`); while rolled back, custom orders exist without lines and accepted quotations without links. Migrating forward puts both back (the quotation guard is switched off for that one statement) and drops the side tables.

**The app.** On a quotation on offer, "Accept quotation" opens the review: the requirements and the quotation, delivery (with the Customer's addresses) or pickup, cash or the simulated payment with what each means, the server's final price, and a confirmation before anything is sent. The button is disabled while sending and the screen cannot be left. A lost answer is never resent by itself: "Check status" reads the request and opens its order if one was made; otherwise the same reviewed body may be sent again, which can never make a second order. A refusal because the quotation changed returns to the request, read again; a price change reviews again. An ordered request shows "View order"; My Orders, Shop orders and the Super Admin's orders mark custom orders and show what was agreed (with pictures for the Customer and the shop).

### Super Admin view, statistics and notices (Stage 9.6)

Code: `customorders/admin_views.py`, `admin_urls.py`; `marketplace/overview.py`; Flutter `screens/custom_admin.dart`. **Super Admin only** (`IsSuperAdmin`): an Admin holding every permission, a Customer or an Artisan gets `403`, a guest `401`. Read only: every other method is `405`; requests and quotations are never changed here, and an order made from one is cancelled, if ever, through the order administration.

| Request | Result |
|---|---|
| `GET admin/custom/requests/?search=&status=&shop=&from=&to=&page=` | Submitted requests, newest first, 25 a page. `search` is a request number (`CR-000012`, `cr-12` or `12`), anything else finds nothing; `status` is any state but draft; `shop` an id; dates are Baghdad business days on the submission time; unknown values `400`. At most 200 due deadlines are applied first |
| `GET admin/custom/requests/<id>/` | One request: the shop (id and name), the Customer's **name**, the written requirements, every quotation version, the timeline (`by`: customer, shop, admin or system) and the linked `order` (id and number). A draft is `404` |
| `GET admin/custom/statistics/` | The counts below (also in `admin/overview/` as `custom_requests`) |

**Privacy.** Never a reference picture or its address (`images` is always empty), a storage path, the Customer's email or phone, an idempotency key or a fingerprint. The Customer's picture address stays closed to staff (`403`). Drafts are the Customer's private work: neither listed nor counted.

**Statistics** (one aggregate, drafts excluded): `submitted` (every request ever submitted), `awaiting_quotation` (submitted), `quoted` (a quotation on offer), `ordered`, `declined`, `withdrawn`, `expired`, `decided` (ordered + declined + withdrawn + expired) and `conversion_rate` = `ordered / decided` as a percentage with one decimal, `null` while nothing is decided. Requests still waiting or quoted are not in the denominator. Custom orders are counted once, in the order statistics; no custom order value is added anywhere.

**Notices (audit of Stages 9.3 to 9.5, no change needed).** Each step writes its notices with its history entry, in its transaction (a rollback removes them, a repeat writes none), to the other side only, with the request or order number only:

| Step | Customer | Shop owner |
|---|---|---|
| Submitted | | `shop_custom_new` |
| Quotation sent / new version | `custom_quoted` / `custom_quote_revised` | |
| Customer declines the quotation | | `shop_custom_quote_declined` |
| Shop withdraws the quotation | `custom_quote_withdrawn` | |
| Quotation ran out | `custom_quote_expired` | `shop_custom_quote_expired` |
| Customer withdraws the request | | `shop_custom_withdrawn` |
| Shop declines the request | `custom_declined` | |
| Request expired | `custom_expired` | `shop_custom_expired` |
| Accepted (the order is made) | | `shop_order_placed` (one notice, the order's) |
| Paid online (confirmed by the payment) | `order_confirmed` | `shop_order_paid` |

After that the order's own notices apply ([Phase 8.7](#order-administration-and-notices-phase-87)). The four audiences (`custom`, `shop_custom`, `orders`, `shop_orders`) have their own counters in `artisans/me` and are marked read separately.

**The app.** Super Admin menu "Custom requests": the statistics (each opens the list with that status), search by number, status chips, dates, a shop filter when opened for one shop, pages, and the read-only request with its versions, history and "View order" (the Super Admin's order screen). The overview shows the same statistics. Nothing is shown once the account that opened a request has signed out.

## Messaging (Phase 10)

Code: `backend/messaging/` (`models.py`, `validation.py`, `access.py`, `locking.py`, `services.py`, migration `0001_initial`). Status (11 December 2026): the Stage 10.1 architecture and business rules are **owner-approved**; **Stage 10.2 (backend foundation) is complete and owner-approved (11 December 2026); its migrations are applied to the real database**. **Stage 10.3 (the [REST API](#messaging-rest-api-stage-103)) is complete and owner-approved (12 December 2026).** **Stage 10.4 (the [Flutter screens](#messaging-screens-stage-104)) is complete and owner-approved (13 December 2026).** **Stage 10.5 (the [notification centre](#notification-centre-stage-105)) is complete and owner-approved (13 December 2026).** **Stage 10.7 (the integration and security review) is complete and owner-approved (13 December 2026), which completes Phase 10** ([results](testing-report.md#phase-107-integration-security-and-regression-review-13-december-2026)). There is **no push** yet. The former Stage 10.6 (push) moved to **Stage 13.1, Production Push Notification Integration**; push remains a confirmed, **unimplemented** requirement (it needs a provider, the real application ID, production HTTPS, signing and a scheduled-job runner).

**Conversations.** Two kinds, both between one Customer and one shop (`BusinessProfile`, never a second shop model). `shop`: one per Customer and shop; a message may reference a product of the shop or an ordinary order of the pair. `custom`: one per submitted request, never a draft. Each has a random public `ref` (96 bits), its own per-conversation sequence numbers, and shares no identifier with any other conversation, so nothing links an unconverted request to its Customer's `shop` conversation. A custom order is discussed only in its request's conversation: starting from a custom-origin order resolves to it, and a custom-origin order reference in a `shop` conversation is refused. The shop never receives the Customer's name, contact or a stable alias; it sees the request number. Identity is not hidden from what the Customer types, and timing can still correlate (the approved limits of the design). Old references are checked again on every future display (a product no longer public or an order the viewer cannot see shows nothing); nothing is copied into a message.

**Who may use it** (`access.py`, one predicate for every read; the future inbox, summary and notification centre use it as a subquery). Customer side: an active, non-staff account (Artisans and Drivers keep it). Shop side: the same, the account currently holds the Artisan role, and it owns the shop; never `IsApprovedArtisan` or ownership alone. Staff (Admin, Super Admin) and strangers get `404`. A participant who lost access (suspended, deactivated, deleted, role removed) cannot read or act, and gets `404` even for close, reopen and read acknowledgements (judged again under the locks); the other side keeps read-only history, and everything is exactly as it was when access returns. Who may start: a Customer with a public shop (by slug; a hidden shop is `404`), either side from an active ordinary order of the pair, either side for a custom conversation once the request is submitted. Nobody messages their own shop.

**When it is writable.** Both flags clear, both accounts usable, and: `shop` conversation, no reference or a product: the shop is public (`public_profiles`; closed and vacation shops are public); an active ordinary order reference (pending to ready for pickup) is the one exception while the shop is not public; a finished order may be referenced only while the shop is public; custom, request open: `publishing_eligibility` for its subcategory; custom, request converted: until the linked order is finished, with only account, role and profile checks (a restricted shop may finish its order); every other request state is read-only. **The server cannot tell whether a message with an order reference is about fulfilment**; the exception is structural only. Read-only reasons: `shop_not_public`, `not_eligible`, `context_closed`, `participant_unavailable`.

**Closing.** Either participant may close; while either flag is set **nobody** may send, order references included. Each side clears only its own flag; sending resumes only when both are clear. History and unread state are kept; closing never touches an order, a request or a shop.

**Sending** (`services.start`, `services.send`). Plain text, normalised (`validation.py`): NFC, one line-break form, trimmed, at most one blank line in a row, 1 to 2000 characters; control characters, bidi embedding, override and isolate controls and invisible fillers refused; ZWNJ, ZWJ, LRM, RLM and emoji kept; at least one letter, number, punctuation mark or symbol. Idempotency key (16 to 64 characters) per sender; the fingerprint covers the operation, the target as sent, the normalised body and both references. The same key replays the first message (needing only read access, creating nothing, no notice); anything else with it is `idempotency_conflict`. A first message and its conversation are one savepoint, so a losing duplicate leaves no empty conversation, and PostgreSQL refuses a conversation without a message at commit. `lookup_submission(user, key)` supports recovery after a lost answer. Limits (initial, tune after measuring): 200 messages per sender per conversation in any rolling 24 hours; 10 consecutive unanswered messages (an active order is exempt, never from the daily limit or closure); 20 new Customer-started shop conversations by slug in any rolling 24 hours, counted under the Customer's cart row (exact; creation from an order is exempt). No lifetime cap. The HTTP throttles are part of the [REST API](#messaging-rest-api-stage-103).

**Unread.** Per conversation, `seq` is gapless and allocated under the conversation's row lock. `customer_read_seq` and `shop_read_seq` hold the highest sequence that side has **acknowledged as received and displayed**; only `services.acknowledge` moves them (`GREATEST`; zero, negative and future sequences are `invalid_cursor`); **sending never does**. A side has unread messages when the other side's latest sequence is above its marker; the badge counts conversations, not messages. `services.state` gives `read_seq`, `last_seq`, `first_unread_seq` and the closure flags; a send returns `prev_seq` so a client that lacks a gap fetches it before it acknowledges anything.

**Notices.** `artisans.Notification` gains `target_type`, `target_id` and `activity_at` (migration `artisans` 0006, additive). A send writes, in its transaction, one unread notice for the recipient only per conversation (`message_new` for the Customer side, `shop_message_new` for the shop's; partial unique index); further unread messages move its `activity_at`; it is marked read in the acknowledging transaction when that side's marker catches up; completed bursts stay as history. It holds a kind and a target, never text, identity, address or path. The prefixes are owned by `artisans/notices.py` and excluded from the legacy default scope; the five legacy scopes, their counters, `artisans/me` and their bulk mark-read are unchanged, and message notices are never marked read by them. The notification centre is Stage 10.5.

**Locking** (`locking.py`; every rule is read again after the locks). Cart X only when a Customer creates a conversation by slug. S-G: users S, shop S, the shop's approved-specialty categories then subcategories S (ascending), conversation X. S-P: users, shop, product, categories, subcategories, conversation. S-O (an ordinary order reference, or a converted custom conversation): **order S first**, as fulfilment, payment, cancellation and expiry take it, then users, shop, [catalog when the order is finished], [request when a custom conversation is created], conversation. S-C (unconverted request): users, shop, category, subcategory, request, conversation. Toggles (close, reopen, acknowledge): users, shop, conversation. A plan made before the locks that is stale under them (a request became an order, another transaction created the conversation) rolls back and is planned again once. A deadlock PostgreSQL detects is retried once, then `409 try_again`. `test_lock_audit.py` compares the SQL of real sends with these sequences and checks that every existing service locking an order takes it first; `test_concurrency.py` holds transactions at their locks and runs each competing writer in each arrival order. Real foreign keys are kept (`PROTECT`); holding the explicit share first means the deferred check at commit asks for a lock already held. **This is evidence from tests, not a proof of deadlock freedom.** Accepted relaxations: rendering reads take no locks; deep inbox pages may be stale until a full reload; a submission already on the wire can arrive after the user discarded it; a specialty approved concurrently can only make a refused message succeed a moment later.

**Database rules** (migration `messaging` 0001; they read other tables but take no row locks): one `shop` conversation per pair and one per request; a custom conversation belongs to its non-draft request's Customer and shop; no self-messaging; a conversation starts empty and open, its identity never changes, it is never deleted, counters and read markers never decrease and never exceed `last_seq`; commit-time check that the counters equal the messages and that no conversation is empty; messages are immutable, take the next sequence, come from the right side, and may reference only a product of the shop, an order of the pair that is not custom-origin (or, in a custom conversation, only its own order), at most one of them; unique `(conversation, seq)` and `(sender, key)`; 1 to 2000 characters.

**Migrations and rollback.** `artisans` 0006 and `messaging` 0001 are new and add only. Rehearsed on a restored copy of the real database (see the testing report): reversing both on an unpopulated copy leaves every pre-existing table identical. **Reversing `messaging` 0001 after messages exist drops every conversation and message, and reversing `artisans` 0006 then removes the message notices** (their targets are gone); every other notice keeps its row and read state. Migrating forward again leaves the messaging tables empty. Since Stage 10.5 the order, custom-request and product moderation producers fill `target_type` and `target_id`, so reversing `artisans` 0006 also drops those values: the rows and their read state stay, and the notification centre then opens the matching list. Back up first.

### Messaging REST API (Stage 10.3)

Code: `messaging/views.py`, `urls.py` (mounted at `/api/messages/`), `reading.py` (unlocked reads, cursors, the writability hint) and `serializers.py` (allowlisted output). Views only translate: every change goes through `services.py`. JWT and the usual error envelope. No migration.

**Who.** Any active, non-staff account. A guest gets `401`; staff, including the Super Admin, get `403` on every endpoint. A conversation or submission the account is not part of, or can no longer use on that side, is `404`, the same answer as a missing one. A suspended, deactivated or deleted account is stopped by sign-in (`401`). Conversations are named only by their random `ref`.

| Method and path | Body or query | Success |
|---|---|---|
| `GET summary/` | | `{customer_unread_conversations, shop_unread_conversations}` (conversations, not messages) |
| `GET conversations/` | `audience=customer` (default) or `shop`, `limit`, `cursor` | `{results, next}`; `audience=shop` without the Artisan role is `403` |
| `GET conversations/lookup/` | exactly one of `shop=<slug>`, `order=<id>`, `request=<id>` | `{conversation}` or `{conversation: null}`; never creates; a stranger and "none yet" look alike |
| `POST conversations/` | `Idempotency-Key`; `{kind: "shop", shop, body, product?}`, `{kind: "shop", order, body}` or `{kind: "custom", request, body}` | `201` (`200` replay) `{message, replayed, conversation}` |
| `GET conversations/<ref>/` | | the conversation |
| `GET conversations/<ref>/messages/` | `before` or `after`, `limit` | `{results, has_older, has_newer, before, after, state}` |
| `POST conversations/<ref>/messages/` | `Idempotency-Key`; `{body, product? or order?}` | `201` (`200` replay) `{message, replayed, state}` |
| `POST conversations/<ref>/read/` | `{through: seq}` | `200`, the conversation |
| `POST conversations/<ref>/close/`, `reopen/` | empty | `200`, the conversation |
| `GET submissions/<key>/` | | `{message, replayed: true, conversation}`; only the sender's own key while they can still read, else `404` |

**Shapes.**
- *Conversation:* `ref`, `kind` (`shop`, `custom`), `side` (the viewer's), `counterpart {kind, name, code}`, `context`, `writable`, `read_only_reason`, `order_exception`, `created_at`, `last_activity_at`, plus *state*.
- *State:* `read_seq`, `last_seq`, `first_unread_seq`, `unread`, `closed_by_me`, `closed_by_other`.
- *Context:* `{type: "shop", shop: {slug, name} or null}`, or `{type: "custom", request: {id, number, status}, order: {...} or null}`.
- *Message:* `seq`, `side`, `mine`, `body`, `created_at`, `reference`; a send, replay or recovery adds `prev_seq` (fetch the gap before acknowledging).
- *Reference:* `null`, `{type: "product", available: true, id, title, price_iqd}`, `{type: "order", available: true, id, number, status}`, or `{type, available: false}` with nothing else. It is judged again on every display.
- *Inbox row:* `ref`, `kind`, `side`, `counterpart`, `preview`, `last_from_me`, `last_activity_at`, `last_seq`, `unread`, `unread_count` (messages), `writable`, `read_only_reason`, `closed_by_me`, `closed_by_other`.

**Privacy.** The Customer sees the shop's name and slug. In all shop-facing messaging output, general and custom, the Customer is a per-conversation label (Stage 10.1, O-1): the shop sees **no Customer name, contact or id** (recipient information on its ordinary orders is unchanged): `name` is `null` and `code` is the request number (custom) or the first six characters of that conversation's own `ref` (general). A custom conversation shares no value with the Customer's general one.

Numbers in the query are refused by length before they are read, so an absurdly long one is `400`, not a server error.

**Writability is a hint.** `reading.judge` mirrors the send path for a whole page without per-row queries; the send decides again under its locks. `read_only_reason`: `participant_unavailable`, `conversation_closed`, `shop_not_public`, `not_eligible`, `context_closed`. With `shop_not_public`, `order_exception: true` means a message referencing an active ordinary order is still accepted (conversation header only, not the inbox).

**Paging.** History is keyed on `seq` and always ascending: no parameter gives the newest page; `before=N` (1 or more) the messages below `N`; `after=N` (0 or more) those above. `limit` is 30 by default, 50 at most. `before` in the answer is the value for the older page (`null` when there is none); `after` is the highest `seq` seen, to poll with. A message arriving between pages is neither repeated nor skipped. The inbox is keyed on (`last_activity_at` descending, `ref`); `next` is an opaque cursor holding a time and a `ref`. Deeper pages can go stale as conversations move up: reload from the top to refresh (accepted in Stage 10.1). Reading anything acknowledges nothing and writes nothing.

**Errors.** `400 validation_error` with field codes `required`, `unknown`, `invalid`, `too_long`, `invalid_characters`, `invalid_reference`, `not_allowed`, `own_shop`, `invalid_cursor`, `incompatible_cursor`; `400 parse_error`; `415`; `404 not_found`; `409` `read_only`, `conversation_closed`, `awaiting_reply`, `message_limit`, `conversation_limit`, `idempotency_conflict`, `try_again`; `429 throttled` with `Retry-After`. A `409 read_only` carries no reason: read the conversation for it.

**Recovery.** After a lost answer, `GET submissions/<key>/`, or repeat the `POST` with the same key and body (`200`, nothing written, no second notice). Replays need only read access, so they work on a closed or read-only conversation. There is no abandonment endpoint.

**Throttles** (per account; counters are rows in PostgreSQL, shared by every process):

| Scope | Rate | Counts |
|---|---|---|
| `messages_send` | 30 a minute | every `POST` of a message, including a conversation's first |
| `messages_create` | 10 an hour | every `POST conversations/` |
| `messages_read` | 120 a minute | every `GET`, plus acknowledge, close, reopen and recovery |

Every request counts, including replays and refused (`400`) ones, and a `POST conversations/` that lands in an existing conversation still counts as a creation: a client should look up first and then send to `<ref>/messages/`. Both limits are evaluated on a create, so a request one of them refuses can still use a slot of the other.

### Messaging screens (Stage 10.4)

Code: `frontend/lib/messaging.dart` (the session's store, the open conversation, polling and unanswered sends) and `lib/screens/chat.dart` (inboxes, conversation, entry button). The screens use the Stage 10.3 API as it is: no backend change, no migration, no new package. Owner-approved on 13 December 2026.

**Where.** A chat icon with the unread count in the app bar opens the Customer inbox; Artisan Studio has **Shop messages** and its navigation icon counts the shop's unread conversations. A button on the product page, the shop page, an order (both sides) and a submitted custom request (both sides) looks the conversation up first; one is created only by a successful first message. Where the server would refuse a first message (a finished order, a closed request) there is no composer. Guests are asked to sign in; staff see none of it.

**State.** `Session.messaging` keeps the two inboxes apart and drops everything on a session change. Losing the Artisan role drops the shop side only. Message history and previews are never written to disk.

**Reading.** A conversation opens at the first unread message, or at the newest. Only the unbroken run of incoming messages that was actually on screen (app active, conversation on top) is acknowledged; sending and loading history acknowledge nothing. The inbox menu has **Mark as read**.

**Unanswered sends.** Saved in secure storage under the account (`messaging_<id>`: key, conversation, exact body, time) before sending. Removed on success, on a refusal while the composer still holds the text, on **Discard**, on an explicit sign-out (also from the offline start screen), or 24 hours after it was written; an expired session keeps it for the same account. A refusal that settles it otherwise (on **Send again**, or after the screen was left) keeps it marked **not sent**, with the whole text, **Edit** where there is an empty composer, and no discard warning; writing something else leaves it there. A separate key, `messaging_owner`, holds only the last signed-in account id (staff too, so an offline sign-out never touches another account's entries) and is removed on explicit sign-out. Any refusal settles a first try. While an earlier try is unanswered only `validation_error` (the same bytes are judged every time) and `read_only`, `conversation_closed`, `awaiting_reply`, `message_limit` and `conversation_limit` (given after the server found nothing under the key) do; `try_again`, `parse_error`, `403`, `404` and `429` do not. `idempotency_conflict` means another message is stored under the key: the entry stays **not confirmed** and takes a new key, so that a lookup never reports the other message as this one. A request still on the wire can arrive after any refusal (an accepted relaxation). After a restart each is looked up; nothing is ever sent again by itself, and **Send again** reuses the key. Editing the text makes a new message, after a warning.

**Polling** (only while the app is in front):

| What | Every |
|---|---|
| Open conversation | 5 s; 15 s after 3 minutes without activity |
| Visible inbox | 20 s; reloaded from the top on pull, after more than 2 minutes away, or when a conversation is gone |
| Unread counts | 30 s |

Failures back off with jitter up to 60 s; `429` waits for `Retry-After`; one request of a kind at a time.

**Restricted shop.** When only an active order may be mentioned, **Choose an order** lists the orders the server confirms belong to this conversation (number and status only). The API has no list of a conversation's orders, so each candidate costs one lookup from the shared read budget: the app checks at most 15 from the first page of new and active orders. This limits only the picker; any active order is written to from its own order screen, with the order already mentioned.

**Long messages** (approved 13 December 2026). A message counts as seen when at least 60% of it is visible; a taller one when it fills at least 60% of a usable message area, so it need not be read to its end. The screen must be active and on top, and the marker never passes an incoming message that was not seen. A message area under 96 px is not usable, whether or not the keyboard is up (landscape, large text, a tall card below): nothing in it is marked read, short or long, until there is room or the person uses **Mark as read** in the inbox.

**Late answers** (Stage 10.7). An inbox answer asked before an acknowledgement is asked again, and a page, acknowledgement or send answer asked before a close or reopen does not undo it.

**Limits.** A message passed in a single fast jump counts only when shown again. On a short screen the context row is hidden while typing. No search or new-message jump button. Only the new inbox was made pullable when its content is short; older screens with the same pattern were not checked. Kurdish and Arabic wording is a draft; built-in Flutter labels appear in Arabic for Kurdish.

### Notification centre (Stage 10.5)

Code: `backend/notifications/` (`audience.py`, `serializers.py`, `views.py`; **no models, no migration**: the rows are `artisans.Notification`), `frontend/lib/notices.dart` and `lib/screens/notifications.dart`. **Complete and owner-approved** (13 December 2026). It may import `artisans`, `messaging.access` and `deliveries.driver`; nothing imports it.

**Audiences.** Built from the legacy scopes and the message kinds, so they cannot drift:

| Audience | Kinds | Who sees them |
|---|---|---|
| `customer` | `order_*`, `custom_*`, `message_new` | the account they were sent to; `message_new` only while its conversation is readable |
| `driver` | `delivery_*` | the account they were sent to, only while it is a current Driver |
| `shop` (Artisan and applicant) | `application_*`, `specialty_*`, `selling_*`, `product_*` and any unknown kind but `delivery_*` (the legacy default scope) | the account they were sent to, applicant and former Artisan included |
| | `shop_order_*`, `shop_custom_*` | only while the account holds the Artisan role |
| | `shop_message_new` | only while `messaging.access` shows the conversation |

A hidden row is never deleted or marked read; it comes back with the access. Staff, the Super Admin too, get `403`; a guest, suspended or deleted account `401`.

**API** (`/api/notifications/`, throttle `notifications`, 120 a minute per account, `429` with `Retry-After`):

| Method and path | Body or query | Success |
|---|---|---|
| `GET ''` | `audience=customer` (default), `shop` or `driver` ([delivery](#delivery-phase-11)), `limit` (20, at most 50), `cursor` | `{results, next}` |
| `GET summary/` | | `{customer: {unread, unread_messages}, shop: {unread, unread_messages}}`, plus `driver` for a current Driver |
| `POST <id>/read/` | empty | the item; `409 message_notice` for a message notice; `404` for another's, hidden or missing |
| `POST read/` | `{audience}` | the summary. Marks every visible notice of that audience except message notices |

An item is `id`, `kind`, `audience`, `created_at`, `activity_at`, `read`, `can_mark_read`, `target`, `number` and nothing else: no free text, names or internal conversation ids. `target` is `{type: "conversation", ref}`, `{type: "order" | "custom_request" | "product", id}` or `null`; `number` is the order's or request's own. Only the kinds listed in `serializers.py` get a number or an order, request or product target; an unknown kind gets neither, is named generically by the app and opens nothing. A product target is given only while the account holds the Artisan role. The order, custom-request and moderation producers now write `target_type` and `target_id` in the same transaction; older rows have none and are not backfilled. Errors: `400 validation_error` with `unknown`, `invalid`, `required` or `invalid_cursor`.

**Order and pages.** Keyset on (`activity_at` or `created_at`, `id`), both descending; the cursor holds only those two, and every page is filtered by account and audience again. It is not a snapshot: a grouped notice bumped between pages moves to the front and is seen on the next reload.

**Read state.** A message notice follows its conversation's read marker and nothing else, so for each audience: visible unread message notices = `messages/summary/` = unread inbox rows. Opening the centre or tapping a message notice reads nothing.

**Legacy.** `artisans/me`, its five counters, `artisans/notifications/` (scopes, order by id, mark read) and `messages/summary/` are unchanged, and share the same rows: a notice marked here lowers its legacy counter, and the existing list screens still mark their own scope read when opened. One difference by design: the legacy `unread_shop_order_notices` and `unread_shop_custom_notices` still count a former Artisan's rows that the centre hides.

**App.** A bell in the app bar (everyone but staff) with the unread total; Artisan Studio has a **Notifications** row. Two tabs, Customer and Artisan, and a third for a Driver. A tap marks an ordinary notice read and opens its screen, which checks access itself; an order, request or product that answers `403` or `404`, or an Artisan screen for an account without the role, shows **No longer available** and keeps the notice. Older notices without a target open the matching list. **Mark all as read** and the row menu never touch message notices, and the list says why. The store runs on the messaging store's pollers, so it pauses in the background, backs off and stops with the session; nothing is written to disk. The bell asks every 60 s; an open list asks for its first page and the counts every 30 s (notices are not urgent, and chats have their own badge), and both again on resume, after marking, on return from a screen, after a conversation is acknowledged and when messaging's unread counts change. An answer asked before something was marked is dropped. After marking, the home and Studio screens reload their older banners, which count the same rows.

**Limits.** A message notice does not say which conversation it is until opened. The application status screen and the list screens still mark their whole legacy scope read on opening, so opening one application notice also clears product, selling and specialty notices. A count above the first page is correct but its rows need **Load more**. Query cost at scale is unmeasured; throttle counters are per process until Phase 13.

## Specialty rules

- At least one **active** subcategory (in an active, non-archived category) is needed to submit, and it is checked again when saving, submitting and approving.
- Approval decides **every** requested specialty (approve or reject with a reason); at least one must be approved and active. Only approved subcategories are granted. A category-wide permission never exists.
- A deactivated or archived subcategory, or one whose category is deactivated or archived, is **unavailable**: the approval stays in the database and is shown as "Unavailable now"; eligibility fails for it. **Restoring** it makes the same approval work again, nothing needs approving twice.
- More specialties are requested later from Artisan Studio (active subcategories not already held or waiting). A rejected one may be requested again. Approval adds an `ApprovedSpecialty`; no new account.

## Approval (one transaction)

`services.approve` locks the application row (a second reviewer gets `invalid_transition`), refuses the applicant's own application, requires an active, non-staff applicant without a profile, revalidates the specialties, then creates the profile and approved specialties, sets `is_artisan` **through `accounts.services.change_account`** (so it is locked, validated and audited as `account_updated`), records the decision and history, writes the audit entry `application_approved` (no phone, address or other personal values) and a notification. Any failure rolls everything back.

## API

Applicant (`/api/artisans/`, active non-staff accounts; others get 401/403):

| Method | Path | Does |
|---|---|---|
| GET | `me/` | profile, latest application, `can_apply`, unread count, terms versions |
| GET, POST, PATCH | `application/` | read the open application; start a draft (returns the existing one; optional `copy_from`); save (any subset of fields; unknown or server fields are refused) |
| GET | `applications/` | your submitted applications, newest first, any status |
| POST | `application/submit/`, `application/withdraw/` | |
| PUT, DELETE | `application/logo/`, `application/cover/` | multipart field `image` |
| POST | `application/portfolio/` | add a picture (at most `ARTISAN_PORTFOLIO_MAX_IMAGES`, default 8) |
| PATCH, DELETE | `application/portfolio/<id>/` | `{"is_public": bool}` (the owner, any time); remove (editable only) |
| GET | `applications/<id>/` | one of your own |
| GET | `applications/<id>/logo\|cover/`, `.../portfolio/<pid>/` | the picture: owner, or a reviewer once submitted; everyone else 404 |
| GET | `specialties/` | the profile with approved specialties and availability |
| GET, POST | `specialties/requests/` | history; `{"subcategories": [ids]}` |
| GET, POST | `notifications/` | list; POST marks all read |

Editable fields: `business_name`, `description`, `years_experience`, `social_links` (instagram, facebook, tiktok, website; URLs), `operates_from` (`home`/`commercial`), `city`, `district`, `address_detail`, `public_phone`, `offers_delivery`, `offers_pickup`, `accepts_custom_orders`, `accept_terms`, `accept_public_phone`, `specialties` (subcategory ids). Submission needs the business name, description, place, city, district, public phone, both acceptances and at least one valid specialty.

Reviewers (`/api/admin/artisans/`, Super Admin, or an Admin with `manage_artisans`; others 403):

| Method | Path | Does |
|---|---|---|
| GET | `summary/` | total, pending, approved, rejected, changes_requested, pending_specialty_requests |
| GET | `applications/` | submitted applications (never drafts); `search`, `status`, `category`, `subcategory`, `ordering=submitted_at\|-submitted_at`, paginated |
| GET | `applications/<id>/` | everything: applicant contact, address, pictures, history with private notes |
| POST | `applications/<id>/approve/` | `{"specialties": [{"subcategory", "approved", "reason"}], "message", "note"}` |
| POST | `applications/<id>/reject/`, `request-changes/` | `{"message" (required), "note"}` |
| POST | `applications/<id>/note/` | `{"note"}` private |
| GET | `specialty-requests/` | `status` filter, paginated |
| POST | `specialty-requests/<id>/approve\|reject/` | `{"message", "note"}` (message required to reject) |
| GET, POST, DELETE | `profiles/<id>/restriction/` | status, eligibility and history; `{"reason"}` (required) restricts selling; DELETE restores it ([Selling restriction](#selling-restriction)) |

Error codes (field `codes`): `required`, `unavailable_specialty`, `not_editable`, `invalid_transition`, `already_approved`, `decision_mismatch`, `none_approved`, `applicant_unavailable`, `duplicate_request`, `not_an_artisan`, `selling_restricted`, `too_many_images`, plus the image codes of [catalog.md](catalog.md#pictures).

## Privacy and consent

- The personal account phone stays private. The **public business phone** is stored only with the applicant's consent: the accepted text version (`public-phone-2026-12-draft-1`) and time are saved, and unticking clears them. The **terms** version (`artisan-terms-2026-12-draft-1`) and time are saved too. **These texts are drafts and have not been legally reviewed.**
- `address_detail` is private: only the applicant and reviewers get it; no public endpoint exists. Internal notes and the reviewer's identity never reach the applicant.
- Pictures go through `dastkar/images.py` (content checks, re-encoding, no metadata, limits `IMAGE_*`) and are stored in `PRIVATE_MEDIA_ROOT` (`backend/private_media/`, or `DJANGO_PRIVATE_MEDIA_ROOT`), outside the public `/media/` folder and with no URL; only the API streams them with `Cache-Control: private, no-store`. Only images are accepted. **Back this folder up with the database** (and `media/`): see [backup](database-backup.md#uploaded-pictures-are-not-in-the-dump).
- Who may fetch a picture: the owner at any time; reviewers with `manage_artisans` once the application has been **submitted** (`submitted_at` set, so a draft withdrawn unsent stays private, and the same rule hides it from the reviewers' list, detail, summary and notes); everyone else gets 404 (401 without a token). Tests cover guests, other Customers, other Artisans, Admins without the permission and Drivers, the cache headers, the removal of EXIF data, and that Django's debug media server (which serves only `MEDIA_ROOT`) cannot reach a private file. Picture uploads, portfolio additions and removals are cleaned first, then run on the row-locked open application (status re-checked, only the picture field saved), so a submit or decision happening at the same moment is respected and a refused upload stores nothing. The application wizard keeps what was typed: Back saves the step before leaving it, and leaving with unsaved changes asks whether to save the draft, discard or keep editing; a failed save keeps the applicant on the step with everything typed.
- Audit entries (`application_approved`, `application_rejected`, `application_changes_requested`, `specialty_request_approved`, `specialty_request_rejected`, `selling_restricted`, `selling_restored`) name the actor, the applicant and ids and statuses only.

## Registration

Public registration is unchanged and only creates Customers. The app's account-type screen offers Customer or Artisan; the Artisan choice registers a Customer and then opens the application wizard. Customers apply from their home screen ("Become an Artisan"); an unfinished draft is resumed from the same card. An approved Artisan keeps all Customer functions on the same account.

## Tests

```powershell
.venv\Scripts\python manage.py test artisans
```

## Delivery (Phase 11)

Decisions: [DastKar.md](../DastKar.md#delivery-decisions-approved-14-december-2026). Code: `backend/deliveries/`. Built: the foundation (11.2), offers, assignment and notices (11.3), fulfilment with the exceptional resolutions (11.4) and the app's screens (11.5).

**Records.** `DriverProfile` (availability, off by default; consented work phone; a random reference shops will see instead of the user id), `PickupPoint` (one private address per shop) and `Delivery` (one attempt: order, attempt number, Driver, pickup copy, step timestamps, outcome). An attempt has no status column: it is offered until `accepted_at`, then `ready_at`, `collected_at`, and `closed_at` with `outcome`. `Order.driver_disclosure` records the delivery notice shown at placement; the app sends it on delivery orders since 11.5, so earlier orders and older apps are not eligible. `OrderEvent.actor_role` is the capacity the actor acted in; blank keeps the earlier inference.

**Database rules** (`deliveries` 0001, `orders` 0006):

- One open attempt per order; attempt numbers unique; identity and pickup copy frozen; steps recorded once; closed attempts frozen; no deletion.
- A new attempt is an offer of a disclosed delivery order that is confirmed or preparing, or whose collected goods came back; never to the Customer or the shop owner.
- Orders and attempts must agree at commit: no open attempt on a finished order; collected goods mean `out_for_delivery`; `lost` stock only with a written-off attempt. Only the Driver's collection dispatches an offered order.
- Losing the role or the account (removed, suspended, deactivated, deleted) closes uncollected attempts as `revoked`, marks collected ones `revoked_at` (still open, stock still reserved) and switches availability off. A restored Driver gets nothing back and can be neither offered work nor available while revoked goods are unresolved.

**Locks.** Delivery writes lock the order, then the accounts, then delivery rows. The account trigger writes only the delivery tables, after the user row. Django's foreign keys are checked at commit, so the offer trigger takes its own shared locks on the order and the Driver.

**API.** Errors use the common format.

| Request | Who | Result |
|---|---|---|
| `GET driver/profile/` | Driver | `available`, `work_phone`, `consent_version`, `consent_at`, `blocked` (`unresolved_delivery` or null). Writes nothing |
| `PATCH driver/profile/` `{available?, work_phone?, accept_work_phone?}` | Driver | A new number needs `accept_work_phone` (`consent_required`); availability needs a number (`work_phone: required`); `409 unresolved_delivery`; the number can be replaced (with consent) but not cleared while a delivery is accepted or collected, revoked custody included (`409 work_phone_in_use`); other fields refused |
| `GET artisans/pickup-point/` | Artisan with an approved shop | `{"pickup_point": null}` or `city`, `district`, `address`, `directions`, `updated_at` |
| `PUT artisans/pickup-point/` `{city, district, address, directions?}` | the same | Replaces it; the first three are required |

Guests get `401`; Customers, staff and (for the pickup point) a role without a profile get `403`. No other response includes the pickup point, and it is not written to the audit log or notices.

**Rolling back.** `deliveries` 0001 refuses to reverse while any delivery, driver profile or pickup point exists, or an order is `lost`. `orders` 0006 refuses while an order is `lost` or disclosed, and otherwise discards `actor_role`. Reverse `deliveries` first; if `orders` 0006 then refuses, run `migrate` to restore the delivery tables. Django's permission and content-type rows for the app remain.

**`lost`** is set only by the Super Admin's write-off (below): the units leave the shop in the same transaction that writes off the attempt and cancels the order.

**Disclosure.** `POST orders/` and the quotation's accept request take an optional `driver_disclosure` (`v1`). It is recorded only when sent; on pickup or any other value the request is `400` on that field. Previews do not take it. It joins the request fingerprint only when present, so earlier orders and older apps replay as before; the same key with it added or removed is `409 idempotency_conflict`.

**Offering** (shop: own orders; Super Admin: the same paths under `admin/orders/`):

| Request | Result |
|---|---|
| `GET artisans/orders/<id>/drivers/?search=` | `{results: [{driver, name}]}`, at most 20, no total; `driver` is an opaque reference. 30 an hour |
| `GET artisans/orders/<id>/driver/` | `results` (the attempts), `next_attempt`, `blocked` (why nothing can be offered now, or null) |
| `POST artisans/orders/<id>/driver/` `{driver, attempt}` | `201` a new offer. 20 an hour |
| `POST artisans/orders/<id>/driver/withdraw/` `{attempt}` | Closes an offer or an accepted, uncollected attempt; repeating it changes nothing |

**By the Super Admin.** An offer or withdrawal also writes an audit entry (`delivery_offered`, `delivery_withdrawn`: the order, the attempt number and the Driver's id) and a shop notice (`shop_order_admin_offer`, `shop_order_admin_withdraw`), in the same transaction. A repeat or a refused request writes neither; the shop's own offers are not audited.

An attempt is `attempt`, `state`, `outcome`, `driver` (`name`; `work_phone` for the shop only, from acceptance until it closes), `offered_at`, `accepted_at`, `closed_at`, `revoked` (goods held by someone who is no longer a Driver), `actions`. Reassignment is a withdrawal and a new offer.

`attempt` is the number the caller means to create. Repeating it for the same Driver returns that attempt (`200`), even if closed; a stale or skipped number, or the same number for another Driver, is `409 delivery_changed`. So a delayed request never makes a second attempt.

An order can be offered when it is a disclosed delivery order, confirmed or preparing (or its collected goods came back), with no open attempt, an active Artisan and a pickup point (`order_not_assignable`, `driver_assigned`, `shop_unavailable`, `pickup_point_required`), and fewer than five offers in the last 24 hours (`offer_limit`). A Driver can be offered it when eligible and available, not the Customer or the shop's owner, not one who declined or released it, with no unresolved revoked goods, fewer than five accepted or collected deliveries, fewer than five unanswered offers and none from this shop. Every other case is the one answer `driver_unavailable`.

**Driver.** `GET driver/deliveries/?state=offers|active|history` (paged; default `offers`), `GET driver/deliveries/<id>/`, `POST driver/deliveries/<id>/accept|decline|release/`. Another Driver's or a revoked attempt is `404`. Repeating a step taken changes nothing; a closed attempt is `409 delivery_closed`, a wrong step `invalid_transition`. Accepting also checks the limit (`delivery_limit`), the work phone (`work_phone_required`), the shop (`shop_unavailable`) and custody (`unresolved_delivery`), not availability, which governs new offers only.

| Stage | The Driver sees |
|---|---|
| Offered | order number, shop name, pickup and drop-off city and district, item count, cash to collect |
| Accepted | plus the pickup address and directions, the shop's public phone, items and quantities (a custom line has no title) |
| Closed | order number, dates, shop name, drop-off district, outcome |

The recipient's name, street and phone are sent from collection (below).

**With orders.** Every cancellation closes an open uncollected attempt (`order_cancelled`) in its transaction, before stock moves. While an attempt is open the shop's `dispatch` and `complete` are absent from `actions` and answer `409 driver_assigned`; once goods are collected nobody can cancel (`409 goods_with_driver`). If a database guard is ever reached, `dastkar/errors.py` answers its known refusals `409`; anything else stays a server error.

Request limits are counted in PostgreSQL (`dastkar/throttling.py`), so every server process shares them (Stage 13.2).

**Notices.** Drivers: `delivery_offered`, `delivery_withdrawn`, `delivery_cancelled`, in the notification centre's `driver` audience only, in none of the five older scopes. The audience (and its `summary` entry) exists only for a current Driver; a target opens only the reader's own unrevoked attempt. Shop: `shop_order_driver_accepted`, `_declined`, `_released`, ordinary shop order notices. All carry the order number only. A revocation tells the shop (below).

**Fulfilment** (11.4). One attempt runs `accepted → ready → collected → closed`; the order's status stays the only record of completion.

| Request | Who | Effect |
|---|---|---|
| `POST artisans/orders/<id>/driver/ready/` `{attempt}` | the shop only | The attempt is ready; the order must be `preparing`, or `out_for_delivery` with returned goods. A new attempt starts not ready |
| `POST driver/deliveries/<id>/collect/` | its Driver | Needs readiness and an active Artisan (closed, vacation and restricted shops still hand over). `preparing → out_for_delivery`; after a return the status stays |
| `POST driver/deliveries/<id>/deliver/` `{cash_iqd?}` | its Driver | Cash on delivery: the exact total (`409 amount_mismatch`); a prepaid order refuses the field. `delivered`, stock consumed, cash marked paid. The shop's state is not asked |
| `POST driver/deliveries/<id>/fail/` `{failure, reason}` | its Driver | `failure` numbers the try (1, 2, ...); `reason` is `unreachable`, `wrong_address`, `refused`, `damaged`, `lost` or `other`. The order stays `out_for_delivery` with its stock reserved; the Driver may try again, up to 20 reports for one attempt: the 21st answers `409 failure_limit`, writes no event or notice and removes `fail` from `actions`, while a repeat of the last report still answers `200`. Delivering, a verified return and the Super Admin's resolutions are not limited, and a new attempt counts from zero |
| `POST artisans/orders/<id>/driver/returned/` `{attempt, confirm}` | the shop | Goods back in sellable condition, after a failure or revocation. The order stays `out_for_delivery`, stock reserved |
| `POST admin/orders/<id>/driver/returned/` `{attempt, confirm, reason}` | Super Admin | Only when the Artisan is inactive, staff or without the role (`409 shop_must_confirm`) |
| `POST admin/orders/<id>/driver/delivered/` `{attempt, confirm, reason, cash_iqd?}` | Super Admin | Records a delivery the Driver cannot confirm, after a failure or revocation; exact cash where due |
| `POST admin/orders/<id>/driver/write-off/` `{attempt, confirm, reason}` | Super Admin | Lost, damaged or never coming back, after a failure or revocation |
| `GET orders/<id>/delivery/` | the Customer | `{"delivery": null}` or `state` (`on_the_way`, `failed`, `returned`, `interrupted` after a revocation) and `driver` (`name`, `work_phone`; null when returned or interrupted) |

Every step repeats safely and authorization comes first. Refusals: `not_ready`, `failure_limit`, `resolution_not_allowed`, `delivery_closed`, `invalid_transition`, `shop_unavailable`, `delivery_changed`, `amount_mismatch`; `confirm` not true is `400 confirmation_required`.

**After a verified return** the shop may offer the order again (readiness and collection anew), deliver it itself with `complete`, or cancel it (stock released once).

**Write-off** (`checkout.write_off`, never a cancellation): the attempt closes `lost`, the order is `cancelled` with stock `lost`, reserved and physical stock both fall once, unpaid cash is voided or a paid simulation refunded. Made-to-order and custom lines move no stock. Whole orders only; no compensation is recorded.

**While a Driver holds goods** nobody cancels, withdraws or releases (`409 goods_with_driver`).

**Privacy.** The Driver sees the recipient's name, phone, city, district and street from collection until the attempt closes; a revoked attempt is `404`. The Customer sees the Driver's name and work phone over the same period and loses them on revocation. The shop keeps a revoked Driver's phone while goods are held. The Super Admin's free text stays in the audit log; the timeline carries a code (`delivery_recorded`, `goods_written_off`).

**Timeline.** Driver and Super Admin steps store `actor_role`. Reason codes: `delivery_failed:<reason>`, `delivery_returned`, `delivery_recollected`, `delivery_recorded`, `goods_written_off`.

**Audit** (Super Admin): `delivery_returned`, `delivery_recorded`, `delivery_written_off` (`accounts` 0012) with the attempt, Driver id, statuses, cash and reason.

**Notices.** Driver: `delivery_ready`, `delivery_returned`, `delivery_recorded`, `delivery_written_off`. Customer: `order_delivery_failed`, `order_delivery_returned`, `order_delivery_interrupted`, and `order_out` again when returned goods are collected. Shop: `shop_order_collected`, `shop_order_delivered`, `shop_order_delivery_failed`, `shop_order_admin_return`, `shop_order_driver_revoked`. A write-off uses the Super Admin cancellation notices.

**Revocation notices** come from a `pre_save`/`post_save` pair in `deliveries`, so `accounts` imports nothing and the account trigger still writes only delivery rows. The shop owner is told once per open attempt that closed or froze; the Customer only when the goods had been collected (`order_delivery_interrupted`, no reason given). A `QuerySet.update()` or raw SQL revokes without a notice.

`change_account` locks the account `FOR NO KEY UPDATE`, so two Drivers carrying each other's parcels can be revoked at once (their cross notices deadlocked under a full lock). The case that remains: a request that also changes the email or phone of both (unique columns lock the row fully); PostgreSQL then aborts one change entirely; the API answers `503 service_unavailable` and the same request can be sent again. No general freedom from deadlocks is claimed.

**Screens** (11.5, `frontend/lib/screens/driver.dart` and `delivery_panel.dart`; the app shows only what the server sends and offers only its `actions`):

- **Driver:** the Deliveries section (availability, work phone with consent, offers, active with the five-delivery limit, history) and one delivery, read again every 30 seconds. On `403` or `404` everything private leaves the screen. A step that got no answer is sent again unchanged (a failed try keeps its number).
- **Artisan:** the pickup point (Artisan Studio) and a delivery section in the shop's order: choose a Driver, withdraw, package ready, goods back.
- **Customer:** the disclosure at checkout and quotation acceptance (added only to the body that is placed, never to a preview or a retried earlier body), and the Driver's name and phone on the order, removed when they cannot be confirmed.
- **Super Admin:** the same section in the order screen with record-as-delivered, write-off and return, each with a reason kept in the audit log; a mark on orders whose Driver lost the role; the audit entries.
- **Notices:** a Driver tab, counted in the bell.

**How soon the app knows.** The server refuses a step at once. The screen learns at its next read: the open Driver delivery, the shop or Super Admin delivery section and the Customer's delivery card read every 30 seconds (behind a dialog or another screen too) and at once when the app returns to the foreground. Contacts and addresses fail closed: without a successful read for 90 seconds (no network, or a phone that slept) the recipient, the pickup address, the shop phone and the Driver's work phone are hidden behind a retry, judged by a timer and by the clock on resume. So a withdrawn contact can stay visible for about 30 seconds while the server is reachable, and at most 90 seconds when it is not; nothing is pushed. The Driver's lists show no recipient details (the list response carries them for collected parcels; they are held in memory, not shown) and are read on opening, pulling or returning; the bell reads every 60 seconds.

**Phase 13 note.** One integrity test plants faults with `session_replication_role`, so it needs a superuser test database; least-privilege database access must keep the tests' role separate.

**Stage 11.6 review** (15 December 2026, owner-approved; Phase 11 complete; results and findings in [testing-report.md](testing-report.md#phase-116-final-integration-and-security-review-15-december-2026)). No critical, high or open medium finding. Corrected: private contacts hidden after 90 seconds without a successful read (they were kept indefinitely while reads failed), reads that continue behind a dialog, `search` with a NUL answers `400`, the `revoked` flag on an attempt, a limit of 20 failed-try reports per attempt (final correction), and smaller app, wording and documentation faults.

**Decided (final correction, 15 December 2026):**

- **Failed-try reports:** at most 20 per attempt, enforced under the attempt's lock with no migration (see the table above).
- **Disclosure `v1` stays.** The original Sorani text named every item the approved English names (city and district for the offered Driver; name, phone and street after collection), so it did not hide what is shared. What it blurred was when: "after receiving" with nothing said to be received, and a missing particle in the first clause. The corrected text says after receiving the package, as the English and Arabic do. The policy is unchanged. No real order has a recorded disclosure (the real database holds one order and no delivery attempt), so no existing order is affected.
- **Two database checks** (a delivered attempt's cash equals the order's cash total; a recorded failure reason and time cannot be rewritten while the count stands): built in Stage 13.2 (`deliveries` 0002, applied to the real database on 21 December 2026). Both guard only against raw SQL.
- **The in-flight boundary is kept:** a shop's `ready`, `returned` and `withdraw` already past authorization may finish after the Artisan is suspended. The Driver's steps and new offers re-check after their locks.
- **Accepted as cosmetic:** a prepaid delivery replayed with a cash amount answers `409` where the first call answered `400`.

**Follow-up obligations** (not Phase 11; each needs its own instruction): (the surrogate field name and the NUL in `city`, `district`, `search` and `object_type`, all confirmed `500`s, were fixed in Stage 13.2); `OrdersScreen` retries the next page after a failed refresh; "Sold by" is translated with the word for seller.

**Still required:** native-speaker review of the Kurdish and Arabic delivery wording, the corrected disclosure included; physical Android and iOS devices; and the Phase 13 list: production deployment and the recorded credential exposure (request limits and stored refresh tokens were dealt with in Stage 13.2).

**Later.** Nothing further for request limits.

## Reviews (Phase 12)

Decisions: [DastKar.md](../DastKar.md#review-decisions-approved-15-december-2026). Code: `backend/reviews/`. **Phase 12 is in progress and is not releasable before Stage 12.6 is approved.** Stage 12.2 (this section: the reviews backend and API) is **complete, technically accepted and owner-approved (15 December 2026), its migration is applied to the real development database (59 migrations), and it is committed and pushed to `main`. Stage 12.3 (the Customer screens) followed and is owner-approved (below). Stage 12.4 (reports and Super Admin moderation, backend and API) is implemented and has its own section at the end of this part. The screens for them are Stage 12.5.**

**What exists.** One `Review` per Customer and product, written from the Customer's latest qualifying delivered purchase. Purchase eligibility, the lifecycle (create, edit, withdraw, republish), the renewable editing window, public lists with rating aggregates, the Customer's own lists and review information in the Customer's order responses. The hidden state (a moderator's) is part of the schema and its database rules; Stage 12.4 sets it (Super Admin only, see "Reports and review moderation").

**Eligibility** (`eligibility.py`). A purchase qualifies when its order is the Customer's, is `delivered`, belongs to a shop the Customer does not own, the line is an ordinary product line (a custom line never qualifies), and the order has a `delivered` timeline event; that event, the earliest if there were two, is the only clock. Pickup, shop delivery, Driver delivery and the Super Admin's recorded delivery all end in `fulfillment.finish`, so all qualify; cancelled, rejected, expired and written-off orders never reach `delivered`. The request carries only the product, a rating and an optional text: the server chooses the **latest** qualifying line (newest delivery, then the highest line id), which must be within 90 days of its delivery (the instant 90 days after is already closed), and stores that line and its delivery time. Quantity and repeat purchases never add a review or a vote. Nothing about the purchase comes from the client, and the product's visibility, shop or owner today play no part in eligibility.

**Permanent in PostgreSQL** (reviews 0001, `reviews_guard`): the review belongs to the Customer and product of its line, the order is `delivered`, the shop is not the Customer's own, the stored delivery time equals the delivery event's, a review starts published, unedited and at version 1, the identity and purchase never change, the version rises by exactly one on every update, an update must change something, a hidden review keeps its content and the author's state (so restoring cannot clear a withdrawal), a withdrawn review cannot be edited, each edit and republication spends exactly one edit of the active window (or opens a renewed window with its first), a renewal needs a later delivered purchase of the same Customer and product whose event time is the new window's start, no deletion. Constraints: one review per Customer and product, rating 1 to 5, text empty or 3 to 1,000 characters, hide fields all set or all empty, at most three edits, the window never starts before the creation. A second trigger on `orders_order` refuses any update that moves a `delivered` order to another status, whatever else the same statement changes (other updates are untouched). **Resting on the order services:** that `delivered` is reached only through `fulfillment.finish` (which also writes the event), and the self-purchase refusals at ordering. Deleting a `delivered` event by raw SQL makes its line stop qualifying and is not otherwise guarded.

**Lifecycle.** Published at once; no moderation queue. `withdrawn_at` (the author's) and `hidden_at`, `hidden_by`, `hidden_reason` (a moderator's, Stage 12.4) are independent: public means both empty **and** the product in `public_products()`. A withdrawn review is not editable until it is republished; a hidden one allows its author nothing; withdrawing needs no window and no allowance; a restore (12.4) leaves a withdrawal as it was. Reviews are never deleted, and they stay stored whatever happens to the product, the shop or the reviewer's account; they are public again with the product, and a suspended or deleted reviewer's reviews still count (a moderator hides explicitly).

**Editing window** (`services.edit_state`, the one place that decides it). It begins at the creation, lasts 30 days (the instant it ends is closed) and allows three edits. A purchase of the same product delivered **after** the review was created renews it: the new window begins at that delivery event, with a fresh three edits (unused edits never accumulate; it is not three times the number of purchases). Overlapping purchases and equal times use the latest event (then the highest line id), so there is one window. A renewal is recorded only inside an edit or a republication, in the same update that spends the first edit of the new window; an own-review read computes it without writing, a no-op writes nothing, and the same delivery cannot renew twice (it must be newer than the stored window and the database checks its time). Republishing spends one edit. Accepted residual: a delivery event stamped before an edit but committed after it renews at the next change, giving that author at most one extra allowance and never another vote. The clock is the server's `timezone.now()`; the database trigger does not read it.

**API** (`/api/`; errors are the usual envelope):

| Request | Who | Result |
|---|---|---|
| `GET products/<id>/reviews/` | anyone | Public reviews of a public product, newest first, paged: `ref`, `rating`, `body`, `created_on` (date, Asia/Baghdad), `edited`, `verified_buyer`. `404` otherwise, the same for a missing product |
| `GET products/<id>/` | anyone | Gains `rating`: `average` (one decimal, or null), `count`, `distribution` (`"1"` to `"5"`) |
| `GET reviews/pending/` | Customer | One line per product the Customer may still review (latest purchase only, none already reviewed, within 90 days): `product`, `title`, `order` (their own number), `delivered_on`, `review_until`, `product_public` |
| `POST reviews/` `{product, rating, body?}` | Customer | `201` the review; the same request again while it stands as sent `200`; anything else against an existing review `409 review_exists` with the author's summary, never an overwrite. `403 review_not_eligible`, `409 review_window_closed` |
| `GET reviews/mine/?state=` | Customer | The author's reviews (`published`, `withdrawn`, `hidden`): `ref`, `product`, `product_title`, `rating`, `body`, dates, `state`, `hidden_reason`, `version`, `publicly_visible`, `edit_until`, `edits_left`, `actions` |
| `PATCH reviews/<ref>/` `{expected_version, rating?, body?}` | the author | An edit; the same content writes nothing (the version is still judged first) |
| `POST reviews/<ref>/withdraw/`, `.../republish/` `{expected_version}` | the author | The step |

`expected_version` is required and strict: a stale one is `409 review_changed` carrying the author's current summary, never repeated because the end state looks alike; a hidden review is `409 review_hidden` first. Other conflicts: `review_withdrawn`, `invalid_transition`, `edit_window_closed`, `edit_limit`. Another account's review and a missing one are the same `404`, whatever the state. A reference that is not 24 lowercase hex digits is not a route (`404`). Rated lists: `GET products/` takes `sort=rating` (highest exact average, then most reviews, then the newest product; unrated last) and `min_rating` (1 to 5, on the exact average), and every product list item (marketplace, shop, favorites) carries `rating: {average, count}`. The Customer's own order list and detail gain per line `can_review`, `review_until` and `review` (`ref`, `rating`, `state`, `version`); only the latest purchase of a product offers a review, so a repeat purchase shows no second opportunity. These keys are on `GET orders/` and `GET orders/<id>/` only: the answers of placing, paying, cancelling, looking up and abandoning an order do not carry them (the app reads the order again, as it already does after a payment).

**Public privacy.** A public review has no name, initial, account, order or purchase identifier, no moderation state and no version; the reviewer is "Verified buyer" (the app's text). The date is a day, not a time. **Limit:** the review's own words and the purchase timing can still let a shop guess who wrote it, and the shop already knows its customers by order.

**Input.** The review endpoints use `inputs.py` and `text.py`, not the shared serializer: a body is a JSON object of at most 32 KiB (a declared length above it is `413` before anything is read, and no more than the limit is ever read; a request whose `Content-Length` is empty reaches Django as an empty body and is a missing-field `400`, which the tests show with an empty header only: how a real web server treats a body without a length is deployment-dependent and not verified; its own limits are the deployment's), types are checked first (a rating is a JSON integer, never a boolean, float or numeric string), an unknown field is named only when it is a plain identifier, nothing sent is echoed, and the text follows the messaging policy (NFC, no control characters, NUL, lone surrogates, bidi or invisible characters; empty, or 3 to 1,000 characters with a letter, number, punctuation or symbol). The policy is copied here on purpose so `messaging/` stays unchanged; `test_text.py` compares the two. The shared `StrictSerializer` fault (R-19) is not corrected.

**Locks** (`services.LOCKS`, audited by `test_lock_audit.py`): creation locks the author's account `FOR SHARE`; edit, withdraw and republish lock the account `FOR SHARE`, then the author's review `FOR UPDATE`. No order, shop, product or category is locked; two creations at once are settled by the unique constraint inside a savepoint. The account is read again after its lock (a suspension waits for it); a request past that check commits, as in the Phase 11 in-flight boundary. `test_concurrency.py` runs the competing pairs in both arrival orders. This is evidence from tests, not a proof of deadlock freedom.

**Migration and rollback.** `reviews` 0001 adds the table, its triggers and the delivered guard on `orders_order`; no existing table, column or migration changes. Reversing it is **refused while any review exists**; with none it drops the table and both guards. Reviews are never thrown away by a rollback; in a disposable database remove rows first (a trigger forbids DELETE, so drop and recreate it there). No automatic reversal of the real database is authorized.

**Not built here (later stages or deferred):** reports and review moderation are Stage 12.4 (the last section of this part); the app's screens for them, its handling of the new notice kinds and the overview figures (12.5), the comprehensive regression (12.6), shop ratings, custom-order feedback, Artisan replies, push.

### Review screens (Stage 12.3)

Flutter only; status and evidence: [PROGRESS.md](../PROGRESS.md#phase-123-customer-review-and-rating-screens-complete-and-owner-approved-18-december-2026), [testing report](testing-report.md#phase-123-customer-review-and-rating-screens-15-december-2026). Technically accepted and owner-approved (18 December 2026), committed and pushed. Reports, moderation, shop ratings, Artisan replies and custom-order reviews are not part of it.

**State.** `ReviewsStore` (`frontend/lib/reviews.dart`) belongs to the `Session` and holds no review content: only an `epoch` and a `revision`, both raised by `clear()` on sign-in, sign-out, an ended session and an account switch. Screens read the server and reload when the revision changes; an answer that arrives after the epoch changed is dropped (`ReviewResult.stale`). Nothing is written to disk.

**Rules the app follows.** The server decides eligibility, the buttons (`actions`), the editing window, `edits_left`, renewal and visibility; the app computes none of them. Edit, withdraw and republish send `expected_version`; a `409 review_changed` carries the author's current review, which the screen adopts (typed text is kept) and the request is never repeated; `review_hidden` and `review_withdrawn` block the form. Withdrawal is offered whenever the server offers it, whatever the window; republishing says it uses one edit. Creating: a request whose answer is lost is looked up in the Customer's own reviews; found as sent is success, found different is shown as `review_exists`, not found is a network error and sending again is safe. A form cannot be submitted twice while a request is open. Controlled refusals use the real codes (`review_not_eligible`, `review_window_closed`, `review_exists`, `review_changed`, `review_hidden`, `review_withdrawn`, `edit_window_closed`, `edit_limit`, `request_too_large`, `throttled`, `permission_denied`, and the `body` codes `too_short`, `too_long`, `invalid_characters`, `required`); the app also checks the text before sending (empty, or 3 to 1000 characters, trimmed).

**Where it appears.** A rating line (average and count, or "No ratings yet", never zero stars) on every product card (home, product list, favorites, shop) and on the product page, whose rating section adds the five-star distribution, a preview of three public reviews and "See all" (paged). A public review shows only "Verified buyer", the rating, the text, the day and "edited". The product list sorts by rating and filters by a minimum rating (`sort=rating`, `min_rating`) next to the other filters and search; the order is the server's, never re-sorted locally. A delivered order of the Customer shows a "Write a review" button or the review's state, from `can_review` and `review`. The profile has "My reviews" (to review, written) for every account except staff. Every text is in English, Kurdish and Arabic (plural forms included); the Kurdish and Arabic texts are drafts for native-speaker review.

**Not covered here:** a physical device, screenshots, a moderator's hiding on a device (Stage 12.4), the 30 and 90 day windows closing on a device (widget tests with faked answers only).

## Reports and review moderation (Phase 12, Stage 12.4)

Decisions: [DastKar.md](../DastKar.md#review-decisions-approved-15-december-2026) (R-10 to R-15, R-19). Code: `backend/moderation/`, with three small changes in `reviews`, `artisans`, `notifications`, `accounts` and `marketplace`. **Backend and API only; complete, technically accepted and owner-approved; migrated to the real development database on 19 December 2026 (61 migrations); committed and pushed. Stage 12.5 is next.** Phase 12 stays in progress and not releasable before Stage 12.6. The screens are Stage 12.5. Evidence: [testing report](testing-report.md#phase-124-reports-and-review-moderation-backend-and-api-18-december-2026).

**The cooldown is final: seven days after any closure, voluntary withdrawal included** (owner, 18 December 2026; it replaces the fourteen days of the Stage 12.1 report, the earlier "seven days to be reconciled" wording and every other reference).

**Rules.**
- Targets are public products, public Artisan shops (by slug) and public reviews (by reference), each with its own reasons: product `misleading`, `not_handmade`, `unsafe`, `inappropriate`, `other`; shop `fraud`, `impersonation`, `not_handmade`, `inappropriate`, `other`; review `abusive`, `spam_or_fake`, `off_topic`, `personal_info`, `other`. Details are optional (3 to 500 characters after normalisation) and required for `other`; the review text policy is reused (`reviews/text.py`, `reviews/inputs.py`).
- Reporters: active, non-staff accounts (Customers, Artisans and Drivers). Guests and every staff account cannot. Nobody reports their own product, shop or review (`403 own_content`, only for something public they own; a missing or non-public target is one `404` whoever asks). A shop owner may report a review of their own product.
- One open report per reporter and target (`409 already_reported`, with the reporter's own report). A seven-day cooldown after `dismissed`, `action_taken` and `withdrawn` (`409 report_cooldown`: the report may be filed again from `closed_at + 7 days` exactly). At most ten new reports in any rolling 24 hours, counted as `created_at > now - 24 hours`, every status, withdrawn included (`409 report_limit`); a replay and a refused request use none.
- Reports never hide anything, change a rating, restrict selling or suspend an account. Super Admin only: handling reports and moderating reviews; no `manage_reports` or any other delegated permission exists, and a regular Admin is refused (`403`) whatever it has been granted.

**Idempotency.** `POST /api/reports/` needs `Idempotency-Key` (16 to 64 of `A-Za-z0-9_-`, as for orders), unique per reporter. The fingerprint covers the target type, the target as sent, the reason and the normalised details. The same key and fingerprint returns the original report (`200`, whatever its status now, no current target data); the same key with other content is `409 idempotency_conflict`; a new key on a reported target is *not* a replay. A delayed retry never creates a report after a closure.

**Reporter API (`/api/reports/`, `IsCustomer`).** `POST /` (201 or 200), `GET mine/?status=open|closed|withdrawn` (stable newest first, paged), `POST <ref>/withdraw/` (the reporter's own open report; the same request again is a replay; a report an administrator closed is `409 report_closed` and the outcome is never said). My reports holds only `ref`, `target` (`{type, id | slug | ref}` as filed), `label` (copied at filing: a product title, a shop name, the title of the reviewed product, never a review's text or author), `reason`, `created_at`, a coarse `status` (`open`, `closed`, `withdrawn`) and `can_withdraw`. Throttles `reports_write` (30 an hour, refused attempts included) and `reports_read` are only a blunt extra layer: the quota is the database-backed, transactional one.

**Super Admin API (`/api/admin/`, `IsSuperAdmin`).** `GET reports/` (`status`, `target_type`, `page`, `page_size`; open reports oldest first, then closed ones by latest closure), `GET reports/<id>/` (reporter, the filed snapshot of a review, the target as it is now, other open reports on it, the resolver, the private note and the evidence), `GET reports/<id>/evidence/` (advisory: the audit entries that would be accepted now), `POST reports/<id>/resolve/`, `GET reviews/` (`state`, `product`, `q`, paged), `GET reviews/<id>/`, `POST reviews/<id>/hide/` `{expected_version, reason}`, `POST reviews/<id>/restore/` `{expected_version}`. Invalid filters, pages and text are `400` and never echoed.

**Review moderation** (`moderation/reviewmod.py`, the one service behind the direct endpoints and report resolution). Hiding writes only `hidden_at`, `hidden_by`, `hidden_reason` and the version; the content, the author's withdrawal, the editing window and the purchase never change (the `reviews` 0001 triggers refuse anything else). A published or a withdrawn review may be hidden; restoring clears only the moderator's hide, so a withdrawal survives it. Both calls need the current `expected_version`: a stale one is `409 review_changed` with the review, and an old hide sent after a restoration cannot hide again. A hidden review gives its author nothing to do (`review_hidden`). The Super Admin cannot moderate a review of their own account. Each success writes its audit entry (`review_hidden`, `review_restored`) and the author's notice in the same transaction.

**Republication while reported.** A withdrawn review with an open report is not offered `republish` and `POST republish` is `409 review_under_report`; the author may still withdraw a reported review and the report stays open. The service reads the open reports under the review's own lock; `moderation` 0001 adds a trigger on `reviews_review` as the backstop. A report can only be filed while it holds the review's share lock and a republication holds the exclusive one, so they cannot both succeed.

**Resolution** (`moderation/resolution.py`). `outcome` is `dismissed` (a private note of 3 to 1,000 characters, nothing else) or `action_taken` with `action` and either evidence or, for a review, an inline hide. Evidence is an audit entry that shows the action on the target *now* (`moderation/evidence.py`, checked under the target's locks; the candidate list is never trusted):

| Report on | `action` | Accepted entry |
|---|---|---|
| review | `hide_review` | `review_hidden` on that review, recording the version the review reached, which must be its version now and hidden (an older hide can never match again). Or `hide_review` with `expected_version` and `hide_reason`: the same transaction hides the review and links the new entry |
| product | `remove_product` | `product_removed` on it, the product removed now and the entry not older than `removed_at` |
| product, shop | `sanction_owner` | an account update or deletion of the owner whose `status` changed to `suspended` or `deleted`, the owner in that status now and the entry not older than `suspended_at` / `deleted_at` |
| shop | `restrict_shop` | `selling_restricted` on the profile, restricted now and the entry not older than `restricted_at` |

Chronology never rests on audit ids: a version for reviews, and for the others the timestamp the producer sets just before its entry (one clock, one transaction). An entry about another object or of another kind, a lifted restriction, a removal or suspension since reversed, a rename that is not a sanction and any account sanction for a review report are refused (`409 evidence_invalid`). A target that is merely unavailable is not evidence. Several reports may share one entry, and restoring afterwards rewrites nothing. A report is closed with a protected reference to its entry, the resolver, the private note and a fingerprint of every material parameter. The exact request again returns the stored result and writes no entry and no notice; any other request on a closed report is `409 report_closed`, whatever changed (note, reason, version). Closing writes `report_resolved` (`object_type` `report`: outcome, status change, target type, report reference, evidence id; never the note, the snapshot or the details) and the reporter's generic `report_closed` notice, with a withdrawal sending none. The product removal, selling restriction and account endpoints are unchanged and used first.

**Notices.** `review_hidden`, `review_restored` and `report_closed` (`artisans/notices.py`) are Customer-audience: in `notifications/audience.py` they join the Customer side (so never the Artisan's or the Driver's, whatever else the account is), and `artisans/views._scoped` leaves them out of the legacy default scope, so the five legacy scopes and their unread counters are unchanged. They carry no text. The centre's item holds the kind, the times and `target: {type: "review" | "report", ref}` for a review or report the reader owns (one batched query, no id ever sent; a row that is not the reader's has no target): Stage 12.5 opens My Reviews or My reports from it. The shipping app lists a kind it does not know as a plain item.

**Overview.** `GET /api/admin/overview/` gains `reports` (`open`, `oldest_open_at`, `closed`, `withdrawn`) and `reviews` (`total`, `hidden`, `withdrawn`). They are **not** added to `attention`: the shipping app labels every attention key it does not know "approved shops not public" and opens that list. Stage 12.5 teaches it.

**Database** (`moderation` 0001, after `accounts` 0014, a state-only change that adds three audit actions). `moderation_report`: a random reference, real protected foreign keys to the reporter and the three targets, exactly one target, the reason of that target, details at most 500 and required for `other`, one request key per reporter, one open report per reporter and target (three partial unique indexes), the lifecycle fields of each status (open carries none; withdrawn a closing time; dismissed a resolver, note and fingerprint; action_taken also an action and an audit entry), a review snapshot that matches the review at filing, a label and a key that are not empty. Triggers: a report starts open and with a random reference; nobody reports their own product, shop or review and staff do not report; a reported review is public and the snapshot is the review as it is; the filing, the request key and the fingerprint never change; a closed report is frozen; nothing is deleted; administrative closure is by the Super Admin and not the reporter; `action_taken` needs an audit entry whose action and object match. The quota, the cooldown, public visibility and whether evidence is still the current state are the services' (a test records this split). Reversing the migration is refused while any report exists.

**Locks** (`moderation/locking.py`; `test_lock_audit.py` compares real SQL with the declared sequences). One global order, the one checkout, messaging and reviews follow, extended at its end: cart X, accounts S (one statement, ascending), shop S, product S, categories S, subcategories S, review (S to file, X to hide, restore or republish), report X. A filing takes the reporter's cart row first, which serialises that reporter, so the quota and the cooldown are counted under one lock, then judges the target's visibility again under the locks it holds. Withdrawing takes the cart, the reporter and the report. Resolving looks at the report without a lock only to learn its target (which never changes), locks the people and the target, then the report last. No flow here locks an order. What is serialised: a filing against a product edit, removal or restoration, a shop restriction, an owner's suspension, a review hide, restoration or withdrawal. What is not: a specialty approved after the catalog read (only ever added, so a refusal might become an acceptance a moment later). This is tested, not a claim of deadlock freedom.

**Not built here (later stages or deferred):** the screens (Stage 12.5, next section), the comprehensive regression (12.6), shop ratings, custom-order feedback, Artisan replies, reporting a private conversation, push (13.1) and the shared `StrictSerializer` correction (R-19).


## Reporting and moderation screens (Phase 12, Stage 12.5)

Flutter only; the contracts are those of Stage 12.4 above. Complete and owner-approved (19 December 2026). Code: `frontend/lib/report_models.dart`, `reports.dart`, `screens/reporting.dart`, `screens/moderation.dart` (file table in [frontend/README.md](../frontend/README.md)).

**Customer.** A *Report* action on a public product page, a shop page and each public review (not shown to guests or staff). The form offers the target's reasons, details of 3 to 500 characters (required for Other) and says in words that a closed or withdrawn report can be filed again after seven days. The app never counts the quota or the cooldown itself: it sends and words the server's answers (`already_reported` with the existing report and a *My reports* button, `report_cooldown`, `report_limit`, `own_content`, `idempotency_conflict`, a target that is no longer there). *My reports* (profile) lists the Customer's reports with a coarse status (open, closed, withdrawn), the reason and the filing date, never the outcome, the note, the evidence, a reviewer or a sanction; an open one can be withdrawn after a confirmation that explains the seven days; a report a moderator closed meanwhile answers `report_closed`.

**Retry safety.** `ReportsStore` keeps one filing in flight (a second tap does nothing). Before sending it remembers the `Idempotency-Key`, a fingerprint of the request and the target, in the account's own slot (`report_<id>` on the device); the details are never written. An answer that did not arrive keeps the key: the same request is sent again with it, even after a restart; a different request gets a new key; a definite refusal or success removes the slot. The fingerprint is a 64-bit non-cryptographic hash of the request, not encryption; after a restart the same request must be entered again to reuse the key. Another account never sees or sends it, and an answer that arrives after a sign-out, a role change or an account switch is dropped (`epoch`, as for reviews).

**Super Admin** (only `is_superuser`; a regular Admin, whatever it is granted, gets neither section). Menu group *Moderation*: **Reports** (status and kind filters sent to the server, paging; detail with the reporter, details, the item as it is now and, for a review, the snapshot; buttons that go to the existing product, shop, review and account screens instead of repeating their actions; evidence candidates from the server) and **Reviews** (search, state filter, detail, hide with a reason, restore). Resolution sends exactly what was chosen: a dismissal takes a private note; an action taken names the action and either hides the review in the same step (`expected_version` read on the screen and a reason) or one action on record (`evidence`). Review hide and restore always send the version on screen. A stale answer (`review_changed`, `report_closed`, `evidence_invalid`) reloads the authoritative state, keeps what was typed and never sends again with a newer version. A resolution or hide whose answer was lost is reconciled by reading the report or review afterwards (closed or changed: shown as done; unchanged: told that nothing was saved) and is never replayed as a new request.

**Overview and notices.** The overview shows an *Open reports* attention item (derived from `reports.open`, because the server deliberately leaves it out of `attention`; unknown attention keys are skipped, not mislabelled) that opens the open queue, and a *Reports and reviews* group with its figures. The notices `review_hidden`, `review_restored` and `report_closed` read in the reader's language; the first two open My reviews, the last opens My reports (never an item by id). Customer audience, unread counts and the legacy scope are unchanged; no push.

**Account isolation.** Lists (`PagedList`) and the admin detail screens show nothing once the store's epoch changes (sign-out, account switch, a change of staff status), and a late answer is ignored.

**Not built here:** screenshots and visual inspection, native-speaker review, physical device and screen readers (Stage 12.6), push (13.1).

## Push notifications (Phase 13, Stage 13.1)

**Stage 13.1A, the backend, is complete and owner-approved (22 December 2026); nothing is sent yet.** No Firebase project exists, so no build of the app can register yet, and `DJANGO_PUSH_PROVIDER` is `off` unless a server sets `fcm`. A push only announces a notice of the [notification centre](#notification-centre-stage-105): what the notice says, who may read it and whether it was read stay there. Code: `backend/push/`, the one app allowed to import `notifications`.

**Queueing.** A database trigger (`push` 0001) adds one `push_outbox` row for each new notice whose account has a live registration, in the notice's own transaction. A rollback removes it; a fault in the trigger is warned about and never fails that transaction (the table has no foreign key for the same reason). A grouped message notice is inserted once, so there is **one push per unread conversation**.

**Registration** (`/api/push/`, marketplace accounts only; staff never):

| Call | Signed in | What it does |
|---|---|---|
| `POST devices/` `{installation_id, secret, platform}` | yes | registers this phone to the account and the sign-in; answers `{registration}`. Call on every app start |
| `POST release/` `{registration, secret}` | no | removes that one registration (a sign-out made offline); always `204` |
| `GET open/<ref>/` | yes | the notice a push referred to, if this account may see it now; else `404` |

- The account and the sign-in come from the token. Tokens carry `sid`, one UUIDv7 per sign-in, kept through every rotation; it names the [session](api-auth.md#sessions), and a token whose session has no row is refused.
- A registration ends with its sign-in: signing out removes it and refuses a late registration (`session_ended`); a refresh moves its expiry with the refresh token, so it lasts as long as the seven-day session. A suspension, deletion or role change is judged at send time.
- `installation_id` is the Firebase installation ID. `secret` is a random value the installation makes once and keeps: another account can take the phone over only with it and from a **later** sign-in (`device_mismatch`, `stale_session`). Takeover deletes the old row, and whatever waited to be sent with it. One phone per sign-in, five per account.

**Worker** (`manage.py send_push`, its own container and database role, which reads only the columns a push is decided from). It claims with `SKIP LOCKED` and a lease, sends outside any transaction, and records only while the claim is still its own: delivery is **at least once**, and the push's reference is the Android `tag`, so a repeat replaces the first. Just before sending it checks: the phone still belongs to the notice's account; the account is active, not staff and at the same authentication version; the session is not over; the notice is unread and visible (`audience.visible`); and, last of all, the phone's session is still recorded, so an ended one gets nothing even if removing its registration failed.

**What a push says:** the title `Dastkar`, one sentence in the account's language ("You have a new notification."; Kurdish and Arabic are drafts), and a random reference. No kind, number, name or id. Time to live: an hour, never past the session.

| FCM answers | The worker |
|---|---|
| `UNREGISTERED`, `SENDER_ID_MISMATCH` | deletes that registration, unless it registered again meanwhile |
| `429`, `5xx`, no answer, a bare `403` or `404` | retries after `Retry-After` or an exponential delay, at most six attempts and only within the hour |
| a refused access token, `401` | pauses all sending for five minutes; deletes nothing |
| `THIRD_PARTY_AUTH_ERROR` (Apple's key), `400` and anything else | fails that push and logs its code |

Only a refusal of the credential itself stops everyone: one installation, however it was registered, cannot.

Logs name the delivery number and Firebase's code, never an installation ID. The five-minute job removes finished work (`prune_push`); a new signing key or a restore removes every registration and unsent push (`purge_push`). That job belongs to the server stack, which is deployed nowhere: on the development computer nothing schedules it, so ended-session marks stay until `prune_push` is run by hand.

**In the app (Stage 13.1B, Android).** `frontend/lib/push.dart` holds the rules; only `push_firebase.dart` imports Firebase (`firebase_messaging` 17, registration by installation ID). The manifest turns that on and auto-initialisation off, so Firebase hears of the phone only after the person turns notifications on.

- **Asking:** once per account on this phone, just after sign-in, with a short explanation that Google delivers the push; "Turn on" then shows Android's permission question. A switch in the profile changes it. The choice is stored on the phone, never for staff, and without Firebase configuration (or on iOS and the web) there is no question and no switch.
- **Registering:** after sign-in, at each start and for a new installation ID; on return to the app only if it is not registered or the permission has changed. Signing in and out never wait for it.
- **One phone, several accounts:** a release names one registration, so it cannot remove the next account's. Unregistering at Firebase names the installation, which all accounts on the phone share, and Firebase does not order it against a later registration: nothing registers while one is still running.
- **Releasing:** on switching off, sign-out, a lost session or a withdrawn permission. The release is saved first and repeated at the next start, sign-in or return to the app (signed out too) until the server answers, so a sign-out made offline is finished later; unregistering at Firebase is retried the same way whenever the phone may hold a registration; a release that the server's answer shows to be the live registration is dropped. A sign-out made offline removes nothing remotely at that moment: the server's registration and Firebase's both stay until the app is next opened or resumed with a connection (or the seven-day session ends), and generic pushes can arrive meanwhile.
- **Taps:** the reference must have a UUID's shape; it waits for a restored sign-in, is used once and dropped when signed out. The app asks `open/<ref>/` and lets the notification centre's own routing open the notice; on `404` it opens the centre. A push received while the app is open only refreshes the bell.

**Limits.** A push already on its way can arrive after a sign-out or an account switch (it is generic, and its reference opens nothing for another account). A phone that signed out offline and never reconnects gets generic pushes until the session expires, seven days at most. If the app is killed while an unregistration is in flight, Google may still process it late; the next start of the app registers again. If a registration's answer is lost and the sign-out is offline too, the app cannot name it, so only its own unregistering at Firebase or the session's end stops it. A live send to a real phone is not done (Stage 13.1C), and iOS push is off. A password change or signing out everywhere else moves the registration of the phone it was made on to its new session and forgets the account's other phones.
