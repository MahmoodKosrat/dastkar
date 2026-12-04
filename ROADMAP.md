# Dastkar roadmap

Status: **proposed order**, derived from [DastKar.md](DastKar.md). The owner gives the instructions for each phase and approves it before the next begins. Phases 0 and 1 are done; Phase 2 is approved and committed; Phase 3 is not started. See [PROGRESS.md](PROGRESS.md) for what exists and [CLAUDE.md](CLAUDE.md) for the rules.

Every phase keeps the same rules: back up first, new migrations only, three languages, one Super Admin, Driver role intact, tests run before anything is called done.

| Phase | Goal | Needs | Main content |
|---|---|---|---|
| 0 | Artisan terminology | | **Done**, commit `972379f` |
| 1 | Dynamic categories and subcategories | 0 | **Done and approved on 4 December 2026.** `catalog` app, Super Admin Categories section, public read API, `manage_categories`, seed command. See [docs/catalog.md](docs/catalog.md) |
| A | Account completion (can run in parallel) | 0 | Edit name, email, phone; change and reset password; session list; replaces "not available yet" notices |
| 2 | Artisan registration, specialties and approval | 1 | **Done (approved 5 December 2026), with selling restriction screen, application history and wizard draft protection.** `artisans` app: application wizard, review queue, approved specialties, specialty requests, publishing-eligibility check, private portfolio pictures. See [docs/artisans.md](docs/artisans.md) |
| 3 | Shops, products and media | 2 | `Shop` (reusing the approved `BusinessProfile`; call `artisans.eligibility.publishing_eligibility` before publishing), shop screen, product pictures (reuse `dastkar/images.py`), public portfolio and business display (the `is_public` flag exists, nothing reads it),  Artisan Studio shop screen, product create/edit/unpublish using categories and subcategories, integer IQD prices, images (videos optional), media storage decision and limits, category suggestions and review |
| 4 | Public catalog | 3 | Guest browsing (replacing the fixed category tiles), search, filters (category, price, area, rating), sorting, product and shop pages, favorites for customers, pagination |
| 5 | Orders and checkout | 4 | Single-shop cart, delivery details, cash on delivery and simulated online payment (clearly labeled), server-side totals and price snapshot, status progression `pending` to `delivered` with history, Artisan order management, order history for customers |
| 6 | Custom orders | 5 | Mandatory request form, reference images, quote and acceptance, no duplicate orders from one quote |
| 7 | Messaging and notifications | 5, 6 | In-app messages between participants only, unread state, in-app notifications; push later once a provider is chosen |
| 8 | Reviews, reports and moderation | 5 | Reviews only for delivered purchases, reports, Admin moderation of products, reviews and accounts |
| 9 | Administration completion | 1 to 8 | Order inspection, statistics, global settings, final decision on the admin interface (Flutter, web or Django admin) |
| 10 | Hardening and release | any | Apply least-privilege database roles, HTTPS, `DEBUG` off, shared rate-limit cache, serve media from a web server, move the project out of OneDrive, real application ID, scheduled encrypted backups, physical Android and iOS testing, native-speaker review of translations (including category names) |
| 11 | Evaluation and report | 4 to 8 | Usability tasks with 12 to 20 participants, findings, final report and presentation |

## Dependencies in short

`0 → 1 → 2 → 3 → 4 → 5 → 6`, and `5 → 7`, `5 → 8`. Phase 9 comes after the features it manages. Phases A and 10 can start at any time. Phase 11 needs a usable catalog and ordering flow.

## Open decisions (from DastKar.md section 12)

Media provider and limits; push provider; messaging transport (polling or WebSockets); cart rules across shops, delivery fees and cancellation; fulfillment exceptions and disputes; what Drivers will do; review editing and shop rating; area list for discovery; business model; production hosting. Ask the owner before building on any of these.
