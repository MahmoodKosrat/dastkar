# Dastkar roadmap

Status: **proposed order**, derived from [DastKar.md](DastKar.md). The owner gives the instructions for each phase and approves it before the next begins. Phase 0 is done; Phase 1 is not started. See [PROGRESS.md](PROGRESS.md) for what exists and [CLAUDE.md](CLAUDE.md) for the rules.

Every phase keeps the same rules: back up first, new migrations only, three languages, one Super Admin, Driver role intact, tests run before anything is called done.

| Phase | Goal | Needs | Main content |
|---|---|---|---|
| 0 | Artisan terminology | | **Done**, commit `972379f` |
| A | Account completion (can run in parallel) | 0 | Edit name, email, phone; change and reset password; session list; replaces "not available yet" notices |
| 1 | Artisan applications and shops | 0 | `ArtisanApplication` (name, phone, area, public-phone acknowledgement, state), `Shop`, Admin review queue and decision feedback, Artisan Studio shop screen. Resolves: how a customer becomes an Artisan; Admin permission `manage_artisans` gets its real use |
| 2 | Categories and products | 1 | Seven seeded categories, category suggestions and review, product create/edit/unpublish, integer IQD prices, images (videos optional), media storage decision and limits |
| 3 | Public catalog | 2 | Guest browsing, search, filters (category, price, area, rating), sorting, product and shop pages, favorites for customers, pagination |
| 4 | Orders and checkout | 3 | Single-shop cart, delivery details, cash on delivery and simulated online payment (clearly labeled), server-side totals and price snapshot, status progression `pending` to `delivered` with history, Artisan order management, order history for customers |
| 5 | Custom orders | 4 | Mandatory request form, reference images, quote and acceptance, no duplicate orders from one quote |
| 6 | Messaging and notifications | 4, 5 | In-app messages between participants only, unread state, in-app notifications; push later once a provider is chosen |
| 7 | Reviews, reports and moderation | 4 | Reviews only for delivered purchases, reports, Admin moderation of products, reviews and accounts |
| 8 | Administration completion | 1 to 7 | Order inspection, statistics, global settings, final decision on the admin interface (Flutter, web or Django admin) |
| 9 | Hardening and release | any | Apply least-privilege database roles, HTTPS, `DEBUG` off, shared rate-limit cache, move the project out of OneDrive, real application ID, scheduled encrypted backups, physical Android and iOS testing, native-speaker review of translations |
| 10 | Evaluation and report | 3 to 7 | Usability tasks with 12 to 20 participants, findings, final report and presentation |

## Dependencies in short

`0 → 1 → 2 → 3 → 4 → 5`, and `4 → 6`, `4 → 7`. Phase 8 comes after the features it manages. Phases A and 9 can start at any time. Phase 10 needs a usable catalog and ordering flow.

## Open decisions (from DastKar.md section 12)

Media provider and limits; push provider; messaging transport (polling or WebSockets); cart rules across shops, delivery fees and cancellation; fulfillment exceptions and disputes; what Drivers will do; review editing and shop rating; area list for discovery; business model; production hosting. Ask the owner before building on any of these.
