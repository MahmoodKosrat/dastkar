# Dastkar roadmap

Status: **proposed order**, derived from [DastKar.md](DastKar.md). The owner gives the instructions for each phase and approves it before the next begins. Phases 0 to 3 are done and pushed; Phase 4 (product publishing and dynamic attributes) is approved and committed; Phase 5 (customer marketplace and discovery) is complete and committed (`16d8797`); Phase 6 is complete and committed (`b488557`). Phase 7 is complete and owner-approved (5 December 2026); its report covers the Phase 6 review items (shop queries, state filter, audit sanitization). See [PROGRESS.md](PROGRESS.md) for what exists and [CLAUDE.md](CLAUDE.md) for the rules.

Every phase keeps the same rules: back up first, new migrations only, three languages, one Super Admin, Driver role intact, tests run before anything is called done.

| Phase | Goal | Needs | Main content |
|---|---|---|---|
| 0 | Artisan terminology | | **Done**, commit `972379f` |
| 1 | Dynamic categories and subcategories | 0 | **Done and approved on 4 December 2026.** `catalog` app, Super Admin Categories section, public read API, `manage_categories`, seed command. See [docs/catalog.md](docs/catalog.md) |
| A | Account completion (can run in parallel) | 0 | Edit name, email, phone; change and reset password; session list; replaces "not available yet" notices |
| 2 | Artisan registration, specialties and approval | 1 | **Done (approved 5 December 2026), with selling restriction screen, application history and wizard draft protection.** `artisans` app: application wizard, review queue, approved specialties, specialty requests, publishing-eligibility check, private portfolio pictures. See [docs/artisans.md](docs/artisans.md) |
| 3 | Artisan shops and Artisan Studio | 2 | **Done (approved 5 December 2026).** Shop profile, public logo, cover and portfolio, contact and privacy choices, availability and vacation, working hours, delivery and pickup, policies, public directory and storefront, reviewer view. Products were moved to the next phase by the owner. See [docs/artisans.md](docs/artisans.md#the-shop-phase-3) |
| 4 | Product publishing and dynamic category-specific attributes | 3 | **Done (approved 5 December 2026).** Products owned by the shop, lifecycle (draft, published, hidden, archived, removed), eligibility per approved subcategory, protected product pictures, Super Admin attribute definitions with inheritance and a seed, product editor, My Products, public product pages, product moderation. Product videos are deferred, not removed. See [docs/artisans.md](docs/artisans.md#products-phase-4) and [docs/catalog.md](docs/catalog.md#product-attributes-phase-4) |
| 5 | Customer marketplace and discovery | 4 | **Done (approved 5 December 2026).** Marketplace home, product search, filters (category, price, area, availability, dynamic attributes), sorting, pagination, favorites for products and shops, shop directory favorites. Rating sort and product videos stay deferred. See [docs/artisans.md](docs/artisans.md#marketplace-and-favorites-phase-5) |
| 6 | Advanced Super Admin control center | 4 | **Done (approved 5 December 2026).** Overview with real statistics, shops oversight, audit filters, product oversight; global settings deferred. Original scope: Statistics, global settings, delegation of attribute and product moderation, final decision on the admin interface (Flutter, web or Django admin) |
| 7 | Marketplace integration and security testing | 5, 6 | **Done (approved 5 December 2026).** Integration and security review of everything built by then; it does not complete the graduation project |
| 8 | Orders and checkout | 7 | **In stages.** 8.2 cart, addresses and inventory foundation (completed, owner-approved 7 December 2026); 8.3 checkout (completed, owner-approved 7 December 2026; follow-up for 8.8: real-device restart verification); 8.4 payments and reservation safety (completed, owner-approved 9 December 2026); 8.5 Customer orders (completed, owner-approved 9 December 2026); 8.6 Artisan orders (completed, owner-approved 9 December 2026); 8.7 administration (must include Super Admin cancellation of stuck confirmed orders); 8.8 integration (including full pickup and made-to-order live workflows). Original scope: Single-shop cart, delivery details, cash on delivery and simulated online payment (clearly labeled), server-side totals and price snapshot, status progression with history, Artisan order management, `shop.can_accept_orders` before accepting |
| 9 | Custom orders | 8 | Mandatory request form, reference images, quote and acceptance, no duplicate orders from one quote |
| 10 | Messaging and notifications | 8, 9 | In-app messages between participants only, unread state, in-app notifications; push once a provider is chosen |
| 11 | Delivery | 8 | Driver workflows (assignment, status, tracking), the Driver role stays permissions-only until then |
| 12 | Reviews, reports and moderation | 8 | Reviews only for delivered purchases, ratings, reports, full moderation center |
| 13 | Hardening, release and deployment | any | **Required, confirmed by the Phase 7 review:** `DEBUG` off, HTTPS, least-privilege database access and a shared rate-limit cache. Original scope: Least-privilege database roles, HTTPS, `DEBUG` off, shared rate-limit cache, serve `media/` from a web server and keep `private_media/` unserved, move the project out of OneDrive, real application ID, scheduled encrypted backups of the database and both media folders, physical Android and iOS tests |
| 14 | Evaluation and report | 5, 8 | Usability tasks with 12 to 20 participants, findings, final report and presentation |

## Dependencies in short

`0 → 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8`, then `8 → 9`, `8 → 10`, `8 → 11`, `8 → 12`. Phases A and 13 can start at any time. Phase 14 needs the marketplace and the ordering flow. Phase 7 reviews what exists by then; later phases still add ordering, custom orders, messaging, delivery, reviews, reporting, evaluation and deployment.

## Open decisions (from DastKar.md section 12)

Media provider and limits; push provider; messaging transport (polling or WebSockets); cart rules across shops, delivery fees and cancellation; fulfillment exceptions and disputes; what Drivers will do; review editing and shop rating; area list for discovery; business model; production hosting. Ask the owner before building on any of these.
