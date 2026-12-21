# Dastkar progress

**Phase 12 (reviews, reports and moderation) is complete, technically accepted and owner-approved (21 December 2026). This is not a claim of production readiness; the limits and the Phase 13 obligations stand. By stage: Stage 12.1 (architecture) and Stage 12.2 (the reviews backend and API) are complete, technically accepted and owner-approved (15 December 2026), `reviews` 0001 is applied to the real development database (59 migrations), and Stage 12.2 is committed and pushed to `main`; Stage 12.3 (the Customer review and rating screens, Flutter) is **complete, technically accepted and owner-approved (18 December 2026), committed and pushed**, and **Stage 12.4 (reports and Super Admin moderation, backend and API) is **complete, technically accepted and owner-approved (19 December 2026); its two migrations are applied to the real development database (61 migrations); committed and pushed; Stage 12.5 (the reporting and moderation screens, Flutter) is **complete, technically accepted and owner-approved (19 December 2026); committed and pushed**, and **Stage 12.6 (the final integration and security verification) is complete and owner-approved (21 December 2026); no defect found, no code changed**; see "Phase 12.5" below**; see "Phase 12.3" below and "Phase 12.2" for the backend.** **State at 14 December 2026:** Phase 0 (Artisan terminology) approved and pushed; commit `972379f` is its end point on `main` of the private repository `MahmoodKosrat/dastkar`. **Phase 1 (dynamic categories and subcategories) is complete, approved by the owner and pushed; the real development database holds the 7 seeded categories and 37 subcategories (all active).** **Phase 3 (Artisan shops and Artisan Studio) is complete, approved and committed as `6661663`; Phase 4 (product publishing and dynamic attributes) is complete and owner-approved; Phase 5 (customer marketplace and discovery) is complete, approved and committed as `16d8797`; Phase 6 (Super Admin control center) is complete, approved and committed as `b488557`; Phase 7 (integration and security review) is complete, approved and committed as `38f5486`; Stage 8.2 (cart, addresses, inventory foundation) is complete and owner-approved; Stage 8.3 (checkout and order creation) is complete and owner-approved; Stage 8.4 (payment and reservation safety) is complete and owner-approved; Stage 8.5 (Customer order management) is complete and owner-approved; Stage 8.6 (Artisan order management) is complete and owner-approved; Stage 8.7 (administration and order notices) is complete and owner-approved; Stage 8.8 (Phase 8 integration and security review) is complete and owner-approved, which completes Phase 8 (orders and checkout, approved 9 December 2026); Phase 9 is in progress: Stage 9.1 (architecture) is owner-approved and Stage 9.2 (custom orders foundation, backend only) is complete and owner-approved (10 December 2026); Stage 9.3 (the Customer's custom request interface) is complete and owner-approved (10 December 2026); Stage 9.4 (Artisan quotations and negotiation) is complete and owner-approved (10 December 2026); Stage 9.5 (quotation acceptance and order conversion) is complete and owner-approved, its two migrations applied to the real database (10 December 2026); Stage 9.6 (custom order administration and notifications) is complete and owner-approved (11 December 2026); Stage 9.7 (final integration and security review) is complete and owner-approved (11 December 2026), which completes Phase 9 (custom orders).** **Phase 10 (messaging and notifications) is complete and owner-approved (13 December 2026): the Stage 10.1 architecture is owner-approved (11 December 2026) and Stage 10.2 (the messaging backend foundation, no endpoints) is complete and owner-approved (11 December 2026), its two migrations applied to the real database (53 migrations); Stage 10.3 (the messaging REST API) is complete and owner-approved (12 December 2026); Stage 10.4 (the Flutter messaging screens) is complete and owner-approved (13 December 2026); Stage 10.5 (the notification centre) is complete and owner-approved (13 December 2026); push notifications moved to Stage 13.1 and remain a confirmed, unimplemented requirement; Stage 10.7 (integration and security review) is complete and owner-approved (13 December 2026), which completes Phase 10.** **Phase 11 (delivery) is complete and owner-approved (15 December 2026): Stage 11.1 (architecture) and Stage 11.2 (backend foundation) are complete and owner-approved (14 December 2026), and so are Stage 11.3 (Driver assignment and notifications) and Stage 11.4 (delivery fulfilment and permanent session invalidation), with 58 migrations on the real development database.** **Stage 11.5 (the delivery screens) and Stage 11.6 (final integration and security review, with its final focused correction) are complete and owner-approved (15 December 2026), which completes Phase 11. This is not a claim of production readiness or of freedom from deadlocks; the deferred obligations remain (Stage 11.6 section).** **Phase 2 (Artisan registration, specialties and approval) is complete, approved by the owner, migrated on the development database and committed as `2fc6f54`.** Other marketplace features are not built. Next steps: [ROADMAP.md](ROADMAP.md). Rules for sessions: [CLAUDE.md](CLAUDE.md).

## Built so far

| Area | What exists | Details |
|---|---|---|
| Foundation | Django project, PostgreSQL in Docker (named volume, bound to 127.0.0.1), Flutter app for Android, iOS (untested) and web | [README.md](README.md) |
| Accounts | Custom user (email login, E.164 phone, preferred language `ckb`/`ar`/`en`), soft delete, status (active, inactive, suspended, deleted) | [README.md](README.md#user-accounts) |
| Authentication | JWT: 15-minute access, 7-day refresh that rotates and is blacklisted after use; password change revokes old access tokens; rate limits | [docs/api-auth.md](docs/api-auth.md) |
| Roles | Guest, Customer, Artisan, Driver, Admin, Super Admin; admin permissions `manage_users`, `manage_artisans`, `manage_drivers` | [docs/rbac.md](docs/rbac.md) |
| Administration API | User list, search, filter, create, edit, status, roles, delete; admins; audit log | [docs/user-management.md](docs/user-management.md) |
| Super Admin | Exactly one, enforced by constraint and triggers; created with `createsuperuser`; reset with `manage.py recover_superadmin` | [docs/user-management.md](docs/user-management.md#super-admin) |
| Flutter app | Welcome, guest home, sign in and register, role dashboards (Customer, Artisan Studio, Driver), profile and language, user management, role management, admin dashboard, Super Admin audit log; three languages | [docs/ui-design.md](docs/ui-design.md), [frontend/README.md](frontend/README.md) |
| Artisans | `artisans` app: Customer or Artisan sign-up choice, application wizard (personal, business, specialties, location and contact, review), draft resume, review queue for Admins with `manage_artisans`, partial specialty approval, specialty requests, business profile, in-app decision notices, private portfolio pictures, reusable publishing-eligibility check; Flutter wizard, status, Artisan Studio specialties and review screens | [docs/artisans.md](docs/artisans.md) |
| Catalog | Two-level taxonomy (categories, subcategories) in the `catalog` app: admin API, public API, pictures, seed command, audit, `manage_categories` permission; Flutter Categories section | [docs/catalog.md](docs/catalog.md) |
| Operations | Verified backup script, restore and recovery guide, security review, GitHub guide | [docs/database-backup.md](docs/database-backup.md), [docs/database-security.md](docs/database-security.md), [docs/github.md](docs/github.md) |

Not built at that point (later phases built some of these, see the sections below): shops, products, media, catalog, favorites, orders, payments, custom orders, messaging, reviews, reports, notifications, password reset, profile editing beyond language.

## Phase 12.4: Reports and review moderation, backend and API (complete and owner-approved 19 December 2026; migrated; committed and pushed)

**At that time Phase 12 stayed in progress until Stage 12.6 was approved (approved 21 December 2026).** Backend and API only; committed and pushed as `feat: implement reporting and review moderation backend` (the commit follows `b96e139` on `main`; `git log` has its hash). **Migrated on 19 December 2026** after a fresh verified backup (`dastkar-20261219-130832.dump`): `accounts` 0014 (a state-only change of audit action choices) and `moderation` 0001 were applied to the real development database, **59 to 61 migrations**, none pending. The migration added one table (`moderation_report`, empty) and nothing else: 44 of the 46 existing tables are byte-identical (the two that differ are Django's own, `auth_permission` 172 to 176 and `django_content_type` 42 to 43), the media folders are unchanged, and no test data was created. Details: [docs/testing-report.md](docs/testing-report.md#stage-124-real-database-migration-19-december-2026). The cooldown is **seven days, final** (18 December 2026).

- **Built** (`backend/moderation/`, new; small changes elsewhere): the `Report` model and its constraints and triggers; filing and withdrawing with an `Idempotency-Key`, a transactional ten-a-day quota and the seven-day cooldown under the reporter's cart lock; My reports; the Super Admin's queue, detail, evidence candidates and resolution; review hide and restore (one service, strict versions); the refusal to republish a reported review (service and trigger); evidence rules that never rest on audit ids; three audit actions and three Customer-audience notices; the overview's `reports` and `reviews` groups; the lock-order audit; direct-SQL, race, security and live tests. Contracts, rules and locks: [docs/artisans.md](docs/artisans.md#reports-and-review-moderation-phase-12-stage-124).
- **Changed existing code:** `reviews` (a read of open reports in `republish` and in the author's `actions`, `review_under_report` in the answers; `reviews.services.LOCKS` is unchanged), `accounts` (three audit actions, five allowlist keys), `artisans` (notice vocabulary; the legacy default notification scope leaves the new kinds out), `notifications` (audience and targets), `marketplace` (overview), `dastkar` (app, URLs, two throttle scopes), the notification inventory test and `e2e/integrity.sql` (eleven report and moderation checks, which need the migration).
- **Tests, on the final code:** `moderation` 164 tests (reports 28, review moderation 13, resolution 28, API 26, notices 9, direct SQL 22, lock audit 8, races 22, security 8), all passed; the affected apps one after another: reviews 125, accounts 163, marketplace 69, notifications 44, artisans 124, messaging 233, orders 141, customorders 143, deliveries 178, all passed (1,384 tests with `moderation`; `catalog` was not run, its code did not change). Live: `e2e/moderation_e2e.py` 70 of 70 on a fresh disposable database and again on a restored copy of a fresh verified backup; `e2e/integrity.sql` all checks pass on both. Migration rehearsal on that copy and a separate reversal rehearsal: [docs/testing-report.md](docs/testing-report.md#phase-124-reports-and-review-moderation-backend-and-api-18-december-2026).
- **Defects found by the tests and fixed in this stage:** a CHECK passes on NULL, so a review report without a snapshot passed the constraint and the trigger's comparison (explicit `IS NOT NULL` and `IS DISTINCT FROM` now); a NUL in the admin review search was a `500` (now a `400`); the inline hide locked the review a second time after the report lock (found by the lock audit; removed).
- **Not done or not claimed:** (the screens and the app's use of the new notice kinds and overview groups are Stage 12.5, below); exact quota and cooldown boundaries on a live server (the server's clock cannot move; the unit tests move it exactly); other staff roles, a physical device, several server processes (throttle counters are per process), a real PostgreSQL role with fewer rights, production web-server limits; no deadlock-freedom claim; the in-flight boundary for specialties approved after the catalog read; the global `StrictSerializer` correction (R-19) and the earlier security follow-ups stand; coordinated abuse by many accounts is not limited (the quota is per reporter).
- **Obligations carried forward:** Stage 12.5 (screens), Stage 12.6 (the comprehensive regression), native-speaker review of the Kurdish and Arabic texts, visual inspection, physical-device and screen-reader testing, Phase 13 and the earlier Phase 11 and 12 follow-ups.
- **Next (at that time):** the owner's decision on Stage 12.5 (below), then Stage 12.6 only on instruction. Both are approved; Phase 12 closed on 21 December 2026.

## Stage 12.6: final integration and security verification (run 19 December 2026; technically accepted and owner-approved 21 December 2026)

Verification only: no production code, migration or test changed, the real database untouched (61 migrations, 0 reports, 0 reviews). Backend suite 1,443 OK; Flutter analyzer clean, 574 passed and 4 skipped; e2e scripts (reviews 58, moderation 70, notifications 37, security 316, pagination 24) and the 52 integrity checks passed; report and review journeys passed on the emulator in English, Kurdish and Arabic; an ordinary Admin was refused everywhere; rating and moderation queries show no regression; the running app was inspected visually. The restart-safe fingerprint needs no correction; R-19 and the missing `Content-Length` are not Phase 12 blockers. Details and limits: [docs/testing-report.md](docs/testing-report.md#stage-126-phase-12-final-integration-and-security-verification-19-december-2026). **The owner approved Stage 12.6 and accepted Phase 12 as complete on 21 December 2026. This is not production readiness:** the visual inspection did not cover the report form, the resolve, hide and restore sheets, a rating distribution or a written review; the unsalted retry fingerprint outlives sign-out on the device; R-19 stays a follow-up; native-speaker review, a physical device, screen readers, several server processes, production request-size limits and the other Phase 13 obligations remain. **Phase 13 is not started.**

## Phase 12.5: reporting and moderation screens (complete and owner-approved 19 December 2026; committed and pushed as `feat: add reporting and moderation experience`)

Flutter only: no backend change, no migration, the real database untouched (61 migrations). Customer: a Report action on product pages, shop pages and public reviews (staff and guests do not see it), the report form with the server's reasons per target, My reports in the profile with withdrawal after the seven-day explanation. Super Admin (a regular Admin never gets these): Moderation menu group with Reports (status and kind filters, detail with the filing snapshot and the item as it is now, dismissal or action taken with a mandatory private note, inline review hiding or an action on record) and Reviews (search, state filter, detail, hide, restore). The overview shows the open-report attention item and the reports and reviews groups; the three notices read in the reader's language and open My reviews or My reports. Contracts and safeguards: [docs/artisans.md](docs/artisans.md#reporting-and-moderation-screens-phase-12-stage-125). Results: [docs/testing-report.md](docs/testing-report.md#stage-125-reporting-and-moderation-screens-flutter-20-december-2026).

- **Verified:** `flutter analyze` no issues; 54 new widget and unit tests (`test/reports_test.dart`); the whole suite 574 passed, 4 skipped (the live tests), none failed; the live client test (`test/live_reports_test.dart`) passed against a disposable server with the real backend; the emulator journey (`integration_test/reports_emulator_test.dart`) passed in English, Kurdish and Arabic, one language per run.
- **Not done or not claimed:** screenshots and visual inspection (Stage 12.6; the screenshot route returns blank frames under the test harness); native-speaker review of the new Kurdish and Arabic drafts; a physical device and screen readers; the seven-day cooldown, the ten-a-day quota and the lost-answer paths on a live server (only fixtures and unit tests: the server's clock cannot move and its answers cannot be dropped); other staff roles on the emulator (a regular Admin's exclusion is a unit test); the Android build with the default Gradle heap (a temporary 2 GB heap was used, then removed).
- **Retry identity and the cooldown, as clarified at the final checkpoint:** the device keeps, per account (`report_<id>`), only the random key, a 64-bit non-cryptographic fingerprint of the request (type, target, reason and details), the type and the target; the details themselves are never written. The fingerprint is not encryption: a short guessed text could be confirmed against it by someone who reads the device's secure storage. After a restart the same request must be entered again to reuse the key, and any other request gets a new key; the server still refuses one key with two different bodies (`idempotency_conflict`, shown live). The slot is read only for the signed-in account. Live runs showed the real `report_cooldown` refusal after a withdrawal; the exact expiry at seven days was not tested live or in Flutter (the app holds no clock logic; the backend unit tests move the clock).
- **Obligations carried forward:** Stage 12.6 (done and approved 21 December 2026), native-speaker review, visual inspection, physical-device and screen-reader testing, Phase 13 and the earlier follow-ups.

## Phase 12.3: Customer review and rating screens (complete and owner-approved 18 December 2026)

**At that time Phase 12 stayed in progress until Stage 12.6 was approved (approved 21 December 2026).** Stage 12.3 is Flutter only (frontend, tests, documentation): no backend production code, no migration, no change to the real database (59 migrations, 0 reviews) or to any media folder. Technically accepted and owner-approved on 18 December 2026, then committed and pushed as `feat: add customer reviews and ratings experience` (the commit follows `8abd982` on `main`; `git log` has its hash).

- **Built** (`frontend/`): the models and the account-scoped store (`lib/review_models.dart`, `lib/reviews.dart`), the rating widgets and the public product reviews (`lib/screens/ratings.dart`), the review form, My Reviews and the order-detail buttons (`lib/screens/reviews.dart`), seven API client methods and a refused-change summary on `ApiError` (`lib/api.dart`), rating on every product card, favorites, shop and discovery lists with `sort=rating` and a minimum-rating filter (`lib/screens/marketplace.dart`), the rating and reviews on the product page (`lib/screens/product_public.dart`), the Customer's review buttons on a delivered order (`lib/screens/orders.dart`), a "My reviews" entry in the profile, about 80 new texts in three languages. Details: [docs/artisans.md](docs/artisans.md#review-screens-stage-123), [docs/ui-design.md](docs/ui-design.md#reviews-and-ratings-phase-123).
- **The server decides, the app shows.** Eligibility, the buttons (`actions`), the editing window, the number of edits left, renewal and visibility come only from the API; edit, withdraw and republish send the strict `expected_version`; `409 review_changed` refreshes the review and never repeats a request; withdrawal is never blocked by an expired window; republishing is explained as using one edit; an unanswered create is reconciled against the Customer's own reviews before anything is sent again; no review text or history is kept after sign-out, in memory or on disk.
- **Tests, run on the final code:** `flutter analyze` no issues; `test/reviews_test.dart` 55 of 55 (54 at the first run, one added at the final verification: an answer that arrives after signing out); the whole Flutter suite, run once, **before** `live_reviews_test.dart` and that one test were added: 519 passed, 2 skipped (the two `live_*` files). That run is not a comprehensive run of the final test files; no production Flutter file changed after it (checked by modification times at the final verification), and only test files, the emulator test and documentation did; `test/live_reviews_test.dart` (the client against a disposable server) passed; `integration_test/reviews_emulator_test.dart` passed on the Android emulator in English, Kurdish and Arabic (final run 2 min 45 s). Dated results, the failures met on the way and what was not tested: [docs/testing-report.md](docs/testing-report.md#phase-123-customer-review-and-rating-screens-15-december-2026).
- **Defects found by the tests and fixed in this stage:** the filter sheet dropped the minimum rating when it was reopened; the rating line overflowed the home carousel cards (the carousel is 30 px taller); the distribution bars overflowed at 360 px and 1.6x text; a paged list that never reloaded after a change.
- **Not done or not claimed:** no screenshots (the emulator showed blank frames of the app under the test harness; see the testing report), so **visual inspection of the screens on a device is outstanding**; the final English, Kurdish and Arabic emulator journey passed without screenshots; one earlier three-language emulator run stopped making progress in the Arabic pass and was ended by its time limit, cause undetermined; no physical device; no screen-reader testing; the 30-day and 90-day windows closing and a moderator's hiding were tested with server answers faked in widget tests only (hiding needs Stage 12.4); Kurdish and Arabic texts are drafts for native-speaker review; no reports, moderation, shop ratings, Artisan replies, custom-order feedback or push (later stages or deferred).
- **Open decisions kept:** the security follow-ups of Stage 12.2 stand. (The report cooldown was reconciled on 18 December 2026: seven days, final.)
- **Obligations carried forward:** native-speaker review of the Kurdish and Arabic texts, physical-device and screen-reader testing, the visual inspection above, and the comprehensive regression of Stage 12.6.
- **Next:** Stage 12.4 followed (below).

## Phase 12.2: Reviews backend and API (complete, technically accepted and owner-approved 15 December 2026; migrated; committed and pushed)

**At that time Phase 12 was in progress until Stage 12.6 was approved (approved 21 December 2026).** Stage 12.1 (architecture, correction report and final addendum) was owner-approved on 15 December 2026 ([decisions](DastKar.md#review-decisions-approved-15-december-2026)). Stage 12.2 was accepted by the owner on 15 December 2026 after technical review, and `reviews` 0001 was **applied to the real development database that day** (see below). It was committed and pushed to `main` on 15 December 2026 as "feat: implement purchase-verified product reviews and ratings", on top of `bb4f0f6`.
- **Real migration (15 December 2026):** fresh backup first, verified by restoring it into a throwaway container (`dastkar-20261215-200427.dump`: 4 accounts, 11 audit entries, 58 migrations; the earlier `dastkar-20261215-164014.dump` is kept). Only `reviews` 0001 was applied: **58 to 59 migrations**, none pending. 43 of the 45 existing tables have the same row count and row hash before and after; the other two are Django's own (`auth_permission` 168 to 172, `django_content_type` 41 to 42); `reviews_review` exists and is empty. The accounts (4, all active), the one Super Admin, the 11 audit entries, the one delivered order with its items, events, payment and stock, and both media folders (0 files, and 1 private file) are unchanged. The new indexes, seven named check constraints, unique constraints, foreign keys, the two review triggers, the delivered-terminal trigger and both functions exist and are enabled. `check` and `makemigrations --check` are clean. No review, order, account or file was created in the real environment. Details: [testing report](docs/testing-report.md#stage-122-real-database-migration-15-december-2026).

- **Built:** the `reviews` app (model, migration 0001 with its triggers and the delivered guard on `orders_order`, eligibility, services with renewable editing windows, strict versions, query-based ratings, input and text policy, nine endpoints), rating on every public product list and detail, `sort=rating` and `min_rating`, review information in the Customer's own order responses, throttles, documentation. No Flutter, no reports, no moderation, no notices (Stages 12.3 to 12.5). Reference: [docs/artisans.md](docs/artisans.md#reviews-phase-12); results: [docs/testing-report.md](docs/testing-report.md#phase-122-reviews-backend-and-api-15-december-2026).
- **Tests:** `reviews` 124 of 124 on the final production code; one test of the older order and stock rules was added afterwards at the migration checkpoint (125 tests in all), and only `test_database` (29 of 29) ran after that, so the 125 were not run together; the focused regression of nine apps ran 1,075 tests with three failures that were test expectations (fixed; the groups and modules affected then passed 19 of 19 and 92 of 92); live `reviews_e2e.py` 58 of 58; `security_e2e.py` 316 of 316; `integrity.sql` 41 PASS. `accounts` and `catalog` 227 of 227 with `reviews.test_api`, run alone; live `orders_e2e.py` 181, `deliveries_e2e.py` 172 and `custom_e2e.py` 95, all passed. Not run: the full Django suite together after the corrections, the Flutter suites and the emulator.
- **Migration rehearsal (before the real one):** a restored copy of the verified backup `dastkar-20261215-164014.dump`: 43 of 45 existing tables identical (only Django's `auth_permission` and `django_content_type` grew), reversal refused while a review exists and without losing anything, reversal and forward again worked on an empty copy.
- **Changed existing tests:** `artisans.test_products` (the shop list carries `rating`), `deliveries.tests.LostStockTests` (a delivered order is refused earlier, by the new guard), `marketplace.tests` and `e2e/security_e2e.py` (`sort=rating` is valid now; the refusals moved to `sort=stars`, `min_rating=0`, `min_rating=6`).
- **Deferred:** reports and moderation (12.4), the screens (12.3 and 12.5), the three notices, the refusal to republish while a report is open, shop ratings, custom-order feedback, Artisan replies, push. The report cooldown is recorded, not built: seven days in the Stage 12.2 authorization (14 in the Stage 12.1 report); **its duration is to be reconciled with the owner before Stage 12.4.**
- **Next:** Stage 12.3 (the Customer Flutter screens) when the owner instructs it; Phase 12 stayed in progress until Stage 12.6 was approved (21 December 2026). **Open owner decision before Stage 12.4 (historical; resolved 18 December 2026: seven days, final):** the report cooldown, seven days in the Stage 12.2 authorization and 14 in the Stage 12.1 report.

## Phase 11.6: Final integration and security review (completed and owner-approved 15 December 2026; Phase 11 complete)

An independent review of Phase 11 and its corrections, in the working tree: private contacts hidden after 90 seconds without confirmation, reads behind dialogs, a `400` for a NUL in `search`, `revoked` on an attempt, a limit of 20 failed-try reports per attempt (final correction, no migration), backend tests, `e2e/deliveries_e2e.py`, a second device test, and wording and document fixes. No migration. No critical, high or open medium finding. Verification: the full Django suite (1,141) and the full Flutter suite ran before the corrections; after them only targeted runs, the live scripts and the device journeys; the clock check restored on two screens and the failed-try limit are verified by widget and backend tests, not on the device; one smoke-test timeout stays undetermined. Decisions of the final correction, follow-up obligations and what stays required (native-speaker review, physical devices, Phase 13): "Stage 11.6 review" in [docs/artisans.md](docs/artisans.md#delivery-phase-11); findings and exact results: [testing-report.md](docs/testing-report.md#phase-116-final-integration-and-security-review-15-december-2026).

## Phase 11.5: Delivery screens (completed and owner-approved 15 December 2026)

Flutter only: the Driver workspace, the shop's and Super Admin's delivery controls in the order screen, the pickup point, the delivery disclosure and the Customer's view of the Driver, a Driver notification tab, and the audit entries, in three languages. No backend change, no migration, no new package. Reference: [docs/artisans.md](docs/artisans.md#delivery-phase-11); results: [docs/testing-report.md](docs/testing-report.md#phase-115-delivery-screens-15-december-2026) (446 Flutter tests, clean analyzer, emulator smoke test). What 11.6 still owes is in the reference.

## Phase 11.4: Delivery fulfilment and exceptional resolution (completed and owner-approved 14 December 2026)

Readiness, collection, delivery with exact cash, failed tries, verified returns, the Super Admin's recorded delivery and write-off, revocation notices, and timeline roles. Also fixed: a sign-in overlapping a suspension no longer leaves a session, and deactivation, suspension or deletion now ends sessions for good (`User.auth_version`).

Two migrations, `accounts` 0012 (state only) and 0013, applied to the real database after a fresh verified backup (58 migrations). **Tokens issued before 0013 are refused, so everyone signs in again.** Going back to unversioned tokens is restricted and unsafe ([tokens](docs/api-auth.md#tokens)). Full backend suite 1,138 of 1,141; the three failures were tests reusing an ended session, and their modules then passed 149 of 149 with test-only corrections. No Flutter change, no new package. Reference: [docs/artisans.md](docs/artisans.md#delivery-phase-11) (it lists what 11.5 and 11.6 still owe); results: [docs/testing-report.md](docs/testing-report.md#phase-114-delivery-fulfilment-and-exceptional-resolution-14-december-2026).

## Phase 11.3: Driver assignment and notifications (completed and owner-approved 14 December 2026)

A Driver directory, offers, withdrawal and reassignment for the shop and the Super Admin; accept, decline and release for the Driver; the delivery disclosure at checkout and quotation acceptance; orders close and respect attempts; a Driver notification audience. One state-only migration (`accounts` 0011, two audit actions), applied to the real database after a fresh verified backup (56 migrations). No Flutter change, no new package. Reference: [docs/artisans.md](docs/artisans.md#delivery-phase-11); results: [docs/testing-report.md](docs/testing-report.md#phase-113-driver-assignment-and-notifications-14-december-2026).

- **Since:** the 11.4 obligations are built (above); those for 11.5 are in [docs/artisans.md](docs/artisans.md#delivery-phase-11).

## Phase 11.2: Delivery backend foundation (completed and owner-approved 14 December 2026)

A `deliveries` app (Driver work profile, private pickup point, delivery attempts) with its database rules, two API resources, and `orders` 0006 (`lost` stock, delivery disclosure, event actor role). No assignment or fulfilment, no Flutter change, no new package. Reference: [docs/artisans.md](docs/artisans.md#delivery-phase-11); results: [docs/testing-report.md](docs/testing-report.md#phase-112-delivery-backend-foundation-14-december-2026).

- **Real database:** `orders` 0006 and `deliveries` 0001 applied after a fresh verified backup (55 migrations). Business records and media unchanged; no order disclosed, no delivery record.
- **Since:** the five obligations this stage left for 11.3 are built (below). `lost` stays unused until Stage 11.4.
- **Open:** a partial password hash of the Super Admin remains in local logs outside the repository ([details](docs/testing-report.md#stage-112-real-database-migration-and-approval-14-december-2026)).
- **Owner decisions:** [DastKar.md](DastKar.md#delivery-decisions-approved-14-december-2026).

## Super Admin navigation and dashboard redesign (13 December 2026)

Presentation only, technically approved by the owner: a grouped staff menu with a short bottom bar, a compact dashboard and tidier admin screens. No backend, permission, package name or logo change. 420 Flutter tests passed with 2 skipped, the staff walkthrough passed on the emulator in English, Kurdish and Arabic, and 112 affected tests passed after the last placeholder correction. Results and limitations: [docs/testing-report.md](docs/testing-report.md#super-admin-navigation-and-dashboard-redesign-13-december-2026).

## Phase 10.7: Integration, security and regression review (completed and owner-approved 13 December 2026; Phase 10 complete)

No new feature or migration. Before the final targeted corrections: Django 955 of 955, Flutter 409 passed and 2 skipped, security E2E 314 of 314, the live HTTP workflows, and the messaging and notification emulator journeys in English, Kurdish and Arabic. Results and findings: [docs/testing-report.md](docs/testing-report.md#phase-107-integration-security-and-regression-review-13-december-2026).

- **Fixed (all Low):** an absurdly long number in a messaging query answered 500; a late inbox answer could bring an unread badge back; a late page or send answer could reopen a closed conversation's composer; one deadline test depended on timing.
- **Final targeted corrections (same day):** seven older list endpoints now answer 400, not 500, to an oversized number; the 96 px minimum message area applies with the keyboard down too; the eight Stage 10.1 documentation inconsistencies were reconciled. Afterwards: 404 backend tests of the touched apps and Flutter 411 passed, 2 skipped; the full Django suite was not repeated.
- **Last correction:** the Super Admin's order and custom-request `shop=` filters answer 400, not 500, to a superscript digit (38 relevant tests, live 24 of 24).
- **Other results of record:** database integrity 29 of 29, parallel pagination 24 of 24, orders 180 of 180, custom orders 95 of 95, messaging 46 of 46, notifications 37 of 37, all twelve emulator journey and language combinations, 2,520 randomized operations.
- **Outstanding:** push notifications (Stage 13.1); scheduling the two expiry commands; the deployment prerequisites; the Driver scope (Phase 11). Production readiness and complete security are not claimed.

## Phase 10.5: Notification centre (complete, owner-approved 13 December 2026)

A `notifications` app with four endpoints over `artisans.Notification` (no models, no migration, no new package), and a bell and centre in the app with Customer and Artisan tabs. Order, custom-request and product moderation notices now carry their target. Legacy counters and endpoints are unchanged. Reference: [docs/artisans.md](docs/artisans.md#notification-centre-stage-105); results: [docs/testing-report.md](docs/testing-report.md#phase-105-notification-centre-13-december-2026).

- **Tests on the final code:** `notifications` 40 of 40; Flutter 405 passed, 2 skipped (31 of 31 in the notification file); live HTTP 37 of 37; emulator journey passed in English.
- **Tests run before the final corrections:** full Django suite 934 passed; security E2E 314 of 314.
- **Carried into Stage 10.7:** the Artisan Studio banner reload has no test; full Django and security E2E regression; messaging and restart emulator journeys (`messaging.dart` changed); order and custom-order live workflows (their notices now carry targets); emulator in all three languages; parallel-thread HTTP pagination; messaging integrity SQL; stronger privacy assertions and the recorded recovery scenarios.
- **Not done:** push (13.1).

## Phase 10.4: Flutter messaging screens (complete, owner-approved 13 December 2026)

Customer and Artisan Studio inboxes, conversations, entry points, unread badges, read markers, closing and reopening, adaptive polling and recovery of unanswered sends, in English, Kurdish Sorani and Arabic. No backend change, migration or new package. Reference: [docs/artisans.md](docs/artisans.md#messaging-screens-stage-104); results: [docs/testing-report.md](docs/testing-report.md#phase-104-flutter-messaging-screens-12-december-2026).

- **Tests:** Flutter analyze clean; 374 passed, 2 skipped (69 of them new messaging tests); emulator journey and a two-launch restart recovery passed in English against a disposable server, before the last two corrections, which only widget tests verify. Django suites not rerun.
- **Carried into Stage 10.7:** emulator runs in Kurdish and Arabic, remaining cross-feature regression, parallel-thread HTTP pagination, the incomplete contextual-lookup test assertion, structured privacy assertions and minor cleanup.
- **Not done at the time:** notification centre (10.5, since completed), push (13.1).

## Phase 10.3: Messaging REST API (complete, owner-approved 12 December 2026)

Implemented, verified and approved on 12 December 2026. Eleven endpoints under `/api/messages/` over the Stage 10.2 services: summary, inbox, lookup, create, conversation, history, send, acknowledge, close, reopen and submission recovery, with throttles of 30 sends a minute, 10 creations an hour and 120 reads a minute. No migration, no screens. Contract: [docs/artisans.md](docs/artisans.md#messaging-rest-api-stage-103); results: [docs/testing-report.md](docs/testing-report.md#phase-103-messaging-rest-api-12-december-2026).

- **Tests:** focused Django regression (`messaging`, `accounts`, `dastkar`, `artisans.tests`) 434 passed, 216 of them messaging; then 8 more focused API tests, 8 of 8 (the messaging app has 224 tests, **not yet run together in one run**); messaging live HTTP 46 of 46; security E2E with the new safeguards 298 of 298; the full Django and Flutter suites not rerun.
- **Database:** 53 applied migrations on the real one, none pending, business data unchanged; no new migration.
- **Customer labels (Stage 10.1, O-1):** all shop-facing messaging output, general and custom, carries a per-conversation label and no Customer name. Recipient information on the shop's ordinary orders is unchanged.
- **Carried into Stage 10.7:** HTTP pagination with messages inserted from parallel threads (so far only page reads interleaved with sends).

## Phase 10.2: Messaging backend foundation (complete, owner-approved 11 December 2026)

Implemented, verified, migrated and approved on 11 December 2026 after the owner approved the Stage 10.1 architecture (decisions O-1 to O-14, with R-2 rejected: close, reopen and acknowledgement revalidate access under locks). Backend only; **no endpoints, screens, polling, notification centre or push**. Details: [docs/artisans.md](docs/artisans.md#messaging-phase-10); results: [docs/testing-report.md](docs/testing-report.md#phase-102-messaging-backend-foundation-11-december-2026).

- **Built:** app `messaging` (`Conversation`, `Message`, access predicate, validation, context-specific lock sequences, services for start, send, lookup, acknowledge, close, reopen and state); migrations `messaging` 0001 (tables, constraints, three trigger functions, two commit-time checks) and `artisans` 0006 (`Notification.target_type`, `target_id`, `activity_at`, indexes, one unread message notice per recipient and conversation); `artisans/notices.py` and the legacy default-scope exclusion of message kinds. Real foreign keys kept.
- **Tests (11 December):** Django full suite 817/817 passed (alone, before the final correction; **not repeated afterwards**); `messaging` 152/152 passed after the final verification (139 at first, plus 13 focused tests and one correction: replay and lookup now judge access from the current account), including 24 deterministic concurrency scenarios and the lock-sequence audit and static inventory; `check` and `makemigrations --check` clean. Flutter and E2E not run (nothing changed there).
- **Migrations:** **applied to the real development database on 11 December 2026** (`artisans` 0006, then `messaging` 0001) after a verified backup (`dastkar-20261211-163826.dump`: 3 accounts, 3 audit entries, 51 migrations): 53 applied migrations, none pending; 38 of the 41 existing tables identical by row hash (the other three are Django's own `auth_permission` +8, `django_content_type` +2, `django_migrations` +2); `messaging_conversation` and `messaging_message` exist and are empty; one Super Admin; 3 accounts, 3 audit entries. Rehearsed first on a restored copy of the verified backup `dastkar-20261211-035320.dump` (applied, reversed and reapplied with identical tables). Reversing `messaging` 0001 after messages exist drops them all, and `artisans` 0006 then removes the message notices.
- **Stage plan:** 10.3 API and conversation management; 10.4 Flutter; 10.5 notification centre; 10.7 integration and security review. The former 10.6 (push) moved to **Stage 13.1**, a confirmed requirement that is **not implemented**.
- **Not built / accepted limits:** the relaxations R-1, R-3, R-4 and R-5 of the Stage 10.1 review; push; the HTTP throttles; deletion or erasure of messages.

## Phase 9.7: Phase 9 integration and security review (completed; Phase 9 complete)

Completed and owner-approved on 11 December 2026, which completes Phase 9 (custom orders). No migration. Results: [docs/testing-report.md](docs/testing-report.md#phase-97-phase-9-integration-and-security-review-11-december-2026). One Low defect fixed (picture access by a shop owner without the Artisan role); no Critical, High or Medium. Added `customorders/test_invariants.py`, `PictureRaceTests`, 18 security E2E checks, emulator tests `custom_emulator_test.dart` and `custom_restart_emulator_test.dart`. Flutter 305 passed, 2 skipped; security E2E 254/254; live 180/180 and 95/95; integrity 10 PASS; emulator in three languages passed. Full Django suite, run alone: 677 of 678 first (one failure, a UTC-versus-Baghdad date in a new admin test), then **678 of 678 after the fix**. Deployment blockers unchanged: schedule `expire_orders` and `expire_custom_requests` every five minutes.

## Phase 9.6: Custom order administration and notifications (completed)

Completed and owner-approved on 11 December 2026. No migration; the real database was not touched. Results (not rerun for the approval): Django `customorders`, `marketplace` and notification tests 206 passed (the full regression was not repeated), Flutter 305 passed and 2 skipped, live workflow 95 of 95. Reference: [docs/artisans.md](docs/artisans.md#super-admin-view-statistics-and-notices-stage-96); results: [docs/testing-report.md](docs/testing-report.md#phase-96-custom-order-administration-and-notifications-10-december-2026).

- **API (Super Admin only, read only):** `admin/custom/requests/` (search by number, status, shop and dates, pages), `admin/custom/requests/<id>/` (requirements, versions, timeline, linked order; no picture, contact detail or key), `admin/custom/statistics/`; the overview gains `custom_requests`.
- **Statistics:** submitted, awaiting quotation, quoted, ordered, declined, withdrawn, expired, decided and a conversion rate (ordered of decided); drafts excluded; one query.
- **Notices:** audited across Stages 9.3 to 9.5; every step already notified the right side once, so no code changed.
- **App:** Super Admin section Custom requests (statistics, search, filters, pages, read-only request, View order) and the same statistics on the overview.
- **Privacy:** no reference picture or its address, storage path, Customer email or phone, idempotency key or fingerprint; drafts never listed or counted. Conversion rate = ordered / decided (ordered + declined + withdrawn + expired), `null` until one is decided.
- **Not built:** messaging, reviews; a shop picker for the app's shop filter.
- **Carried into Stage 9.7:** emulator, physical phone, iOS and gallery picker; concurrent uploads and orphan cleanup; real media pairing and destructive orphan cleanup stay disabled.

## Phase 9.5: Quotation acceptance and order conversion (completed)

Completed and owner-approved on 10 December 2026. Owner decisions (10 December 2026): a custom order's simulated payment is refused with nothing paid when the seller is no longer eligible; payment and confirmation are one transaction; closed and vacation shops may convert existing eligible quotations (the exception to `can_accept_orders`, in CLAUDE.md); the shop may reject an unpaid pending custom order with a reason; the Super Admin sees the written agreement only. Reference: [docs/artisans.md](docs/artisans.md#quotation-acceptance-and-order-conversion-stage-95); results: [docs/testing-report.md](docs/testing-report.md#phase-95-quotation-acceptance-and-order-conversion-10-december-2026).

- **Migrations:** `orders` 0005 (`OrderItem.product` nullable, `OrderItem.custom` copy, `order_item_custom_shape`) and `customorders` 0002 (`Quote.order` one-to-one, accepted exactly when set, one accepted quotation per request, commit-time triggers tying the order, its one line and the request together). Both reversible without losing a row (custom lines and links are set aside and brought back). Rehearsed on a restored copy, then **applied to the real database on 10 December 2026** after the verified backup `dastkar-20261210-214130.dump`: every existing table identical except `django_migrations` (51); 3 accounts, 3 audit entries, 0 orders, 0 requests.
- **API:** `custom/requests/<id>/quotes/<quote id>/accept/preview/` and `.../accept/`; the request names its order. Cash orders start confirmed; simulated ones confirm themselves when paid (Option B). Custom lines hold no stock; fulfilment, cancellation, refunds and administration are the Phase 8 services, unchanged in behaviour for ordinary orders.
- **App:** Accept quotation (agreed requirements and quotation, delivery or pickup, payment, the server's final price, explicit confirmation, one send, lost-answer check), View order from the request, and a Custom order label with what was agreed in My Orders, Shop orders and the Super Admin's orders. English, Kurdish and Arabic.
- **Tests:** the first integration run (full Django regression 654 passed, Flutter 297 passed and 2 skipped, live custom workflow 82 of 82, live ordinary orders 196 of 196, `integrity.sql` 10 PASS) came before the review corrections; the final verification after them was targeted: `orders` and `customorders` 267 passed (including deterministic payment, rejection and deadline race tests), Flutter analyze clean and the affected Flutter tests 84 passed. The live workflows were not rerun after the corrections.
- **Not built:** administration of requests (9.6), messaging, reviews.
- **Carried into Stage 9.7:** emulator, physical phone, iOS and gallery picker; concurrent uploads and orphan cleanup; the shop's order and custom-request lists on the real database once it has an Artisan.

## Phase 9.4: Artisan quotations and negotiation (completed)

Approved by the owner on 10 December 2026, including two decisions: the shop's endpoints live under `api/custom/shop/requests/`, and the shop sees no Customer identity before order conversion. No migration. Emulator, phone, iOS, gallery picker, concurrent-upload and orphan-cleanup verification are carried into Stage 9.7. Reference: [docs/artisans.md](docs/artisans.md#custom-orders-foundation-phase-92); results: [docs/testing-report.md](docs/testing-report.md#phase-94-artisan-quotations-and-negotiation-10-december-2026).

- **Shop API:** `api/custom/shop/requests/` (New, Quoted and Closed with pages; details with server-calculated `actions`, versions left and form rules; send a quotation or a new version with the version seen; withdraw it; decline the request with a reason). Views only call the Stage 9.2 services.
- **Customer:** declining the quotation on offer, with an optional note (`custom/requests/<id>/quotes/<quote id>/decline/`); quotation details and history were already shown.
- **Notices:** the shop owner's `shop_custom_*` kinds (new request, quotation declined, quotation ran out, request withdrawn, request expired) and the Customer's new `custom_quote_revised`; a `shop_custom` scope and `unread_shop_custom_notices`.
- **App:** Artisan Studio Custom requests (tabs, details, pictures, quotation form with a live total, withdraw and decline with confirmation, home counter); the Customer's decline with a note. English, Kurdish and Arabic.
- **Not built:** accepting a quotation and order conversion (9.5), administration (9.6), messaging.

## Phase 9.3: Customer custom request interface (completed, owner-approved 10 December 2026)

Approved by the owner on 10 December 2026. The first integration run (262 Django tests in the touched apps, 269 Flutter tests, live workflow 38 of 38) came before the review corrections; the final verification after them ran the full Flutter suite (274 passed, 2 skipped) and `customorders.test_api` (14 passed). Reference: [docs/artisans.md](docs/artisans.md#custom-orders-foundation-phase-92); results: [docs/testing-report.md](docs/testing-report.md#phase-93-customer-custom-request-interface-10-december-2026).

- **API:** `api/custom/requests/` (list with Open and Closed and pages, create, view, edit and delete drafts, submit, withdraw, add, view and remove pictures). Views only translate to the Stage 9.2 services; no business rule was added or changed. No migration.
- **Notices:** five Customer kinds written with the event (`custom_quoted`, `custom_quote_withdrawn`, `custom_quote_expired`, `custom_declined`, `custom_expired`), a `custom` scope and `unread_custom_notices`.
- **App:** request form from shops and customizable products, My custom requests (profile entry and home counter), request details with pictures, quotations and history; English, Kurdish and Arabic.
- **Security:** foreign requests and pictures are `404`; pictures only through the API with `no-store`; private pictures are cached per session and an answer arriving after a sign-out is refused (all `PrivateImage` uses); the picture cache is emptied on sign-in and sign-out; stale answers dropped; a picture-upload throttle (60 an hour per account, tested). A lost draft-creation answer offers My custom requests instead of a retry. Real media pairing and destructive orphan cleanup stay disabled.
- **Not built:** declining or accepting a quotation, conversion, the shop's side and its notices, administration (Stages 9.4 to 9.6).
- **Carried into Stage 9.7:** emulator, gallery picker and full integration verification; concurrent uploads and orphan cleanup. Real media pairing and destructive orphan cleanup stay disabled.

## Phase 9.1 and 9.2: Custom orders architecture and foundation (completed, owner-approved 10 December 2026)

Stage 9.1 (architecture proposal, planning only) and Stage 9.2 (backend foundation) are owner-approved. Backend only; nothing is exposed (no endpoint, screen or order conversion). Architecture and rules: [docs/artisans.md](docs/artisans.md#custom-orders-foundation-phase-92); results: [docs/testing-report.md](docs/testing-report.md#phase-92-custom-orders-foundation-10-december-2026).

- **Built:** the `customorders` app: `CustomRequest`, `RequestImage`, `Quote`, `CustomEvent`; one migration (`customorders` 0001) with check constraints, partial unique indexes and six PostgreSQL trigger functions (frozen submitted requests, pictures and quotation terms; transition table; no deletion of history; "quoted exactly while a quotation is on offer" checked at commit); the transactional state machine (`services.py`); private picture upload, access and cleanup (`images.py`); request and quotation expiry, stale-draft purge and the `expire_custom_requests` command.
- **Decisions applied:** the owner's Stage 9.1 decisions (confirmed order on cash acceptance, 14-day requests, 3 to 14 day quotations, 5 versions, one fixed line, optional budget, read-only Super Admin without pictures) and the nine corrections: shared Customer serialisation through the cart row, transactional limits, one lock order, a conversion key that cannot collide with checkout's, a database-enforced `Quote.order` link planned for 9.5 (not an integer on `Order`), no change to `Order` or `OrderItem` yet, frozen records, consistent expiry transitions, and amount limits checked against the order columns.
- **Not built:** API, Flutter screens, notices, conversion, administration (Stages 9.3 to 9.6).
- **Deployment blocker added:** schedule both `python manage.py expire_orders` and `python manage.py expire_custom_requests` every five minutes; nothing schedules either yet.
- **Migration:** `customorders` 0001 was rehearsed on a restored copy, then **applied to the real database on 10 December 2026** after a verified backup (`dastkar-20261210-014509.dump`): 49 migrations; every existing table unchanged except Django's own `django_content_type` (+4) and `auth_permission` (+16); 4 tables, 6 triggers, 21 constraints and 8 indexes exist; 3 accounts, 3 audit entries, 0 orders, 0 requests.
- **Tests:** the full Django regression of 592 tests (alone, before the last change) passed; the later file-removal change was verified with the targeted 61 `customorders` tests only, not the full suite.
- **File removal safety (real pairing and destructive cleanup stay disabled for now):** `--delete-orphans` needs the folder paired with the database (`--pair-media`, once); the real database is not paired yet, so it deletes nothing there. Concurrent-upload and orphan-cleanup verification is carried into Stage 9.7.

## Phase 8.8: Phase 8 integration and security review (completed)

Approved by the owner on 9 December 2026, which completes Phase 8. A verification stage: no new features. Details and results: [docs/testing-report.md](docs/testing-report.md#phase-88-phase-8-integration-and-security-review-9-december-2026).

- **Audit:** no critical or high defects. Two small ones fixed: one administrator request could expire an unbounded number of overdue orders (now at most 200, oldest first), and returning to My Orders reloaded only the first page and lost the scroll position (now only the opened order is read again). Regression tests added for both.
- **New verification tools:** `orders/test_invariants.py` (a seeded random walk of 320 lifecycle steps checking stock, payments, timelines, notices and audit entries after every step), `backend/e2e/orders_e2e.py` (the ten Phase 8 workflows over HTTP with database checks), and two emulator tests (`integration_test/orders_emulator_test.dart`, `orders_restart_emulator_test.dart`).
- **Results (9 December):** Django 535 passed (alone); Flutter 259 passed, 2 skipped, analyze clean; security E2E 236 of 236; integrity 10 PASS; `live_api_test` and `live_ui_test` passed; Phase 8 workflows 180 of 180; emulator workflows passed in English, Kurdish and Arabic, and checkout recovery passed across a real app restart. Migration `accounts` 0010 and `orders` 0003/0004 reverse and reapply with identical row hashes on a disposable database holding orders, and on a restored copy of the real database (0010 and orders).
- **Real database after all of it:** 3 accounts, 3 audit entries, 48 migrations, 0 orders, 37 subcategories, no `orders_kept_*` tables.
- **Deployment blockers:** schedule `python manage.py expire_orders` every five minutes; nothing schedules it yet. No production hosting, push provider or real payment provider exists (out of scope).
- **Not verified:** a physical phone, iOS, tablet or desktop layouts on a device, and the emulator at a small screen size (small widths are covered by widget tests at 360).

## Phase 8.7: Order administration and notices (completed)

Approved by the owner on 9 December 2026. Reference: [docs/artisans.md](docs/artisans.md#order-administration-and-notices-phase-87). One state-only migration, `accounts` 0010 (a new audit action choice; no SQL), applied to the real database after a verified backup (`dastkar-20261209-193443.dump`): 3 accounts, 3 audit entries unchanged.

- **Backend:** Super Admin order list and details (search by number; status, payment, shop and date filters; stuck orders), exceptional cancellation with audit entry, order statistics in the overview, and in-app notices for order events through the existing `Notification` rows.
- **Flutter:** Orders section for the Super Admin (list, filters, details, cancellation), order statistics and an attention entry in the overview, order-update notices on the Customer home and in Artisan Studio.
- **Tests (9 December):** Django 533 passed; Flutter 258 passed, 2 skipped; live HTTP workflow 24 of 24; security E2E 236 of 236; integrity 10 PASS.
- **Rehearsal exception (owner-approved):** `accounts` 0010 was applied after a verified backup but without a restored-copy rehearsal, because `sqlmigrate` shows it executes no SQL (a state-only choices change). Stage 8.8 verification must re-check that `sqlmigrate accounts 0010` is still a no-op, that the migration applies and reverses on a restored copy of the database, and that the real database's row counts match.
- **Rules:** only the Super Admin (not an Admin with every permission); no phone or street address in administrative responses; delivered value is the sum of delivered order totals, not revenue.
- **Limitations:** no notification centre (a counter leads to the orders screens); notices are in-app only, no push; the admin list and overview expire overdue orders first because nothing schedules `expire_orders`; the admin sees the reasons Artisans wrote as written; pickup and made-to-order live workflows stay for 8.8.

## Phase 8.6: Artisan order management (completed)

Approved by the owner on 9 December 2026. Reference: [docs/artisans.md](docs/artisans.md#shop-orders-phase-86). No migration.

- **Backend:** the shop's order list and detail, and confirm, reject, prepare, dispatch, ready, complete and cancel, with stock, cash settlement and simulated refunds.
- **Flutter:** Shop orders in Artisan Studio (New, Active, Past); Customer screens show the shop's steps and reasons.
- **Earlier full regression (9 December, before the shop-closure correction):** Django 510 passed; Flutter 248 passed, 2 skipped; live checkout-to-fulfillment run passed; security E2E 229 of 229; integrity 10 PASS.
- **Final targeted verification (after the correction):** Django `orders` 117 passed, `check` and `makemigrations --check` clean, Flutter analyze clean, four affected Flutter files 73 passed. The full suites, live run and security run were not repeated.
- **Rule (owner-confirmed 9 December):** closing the shop or vacation mode stops new checkouts, not confirming or fulfilling existing orders; restricted Artisans cannot confirm but may reject, finish or cancel.
- **Resolved in Stage 8.7:** Super Admin cancellation of confirmed orders whose Artisan is suspended or lost the role.
- **Deferred to Stage 8.8:** full pickup and made-to-order live workflows.
- **Limitations:** the Artisan gets no Customer phone for pickup orders, and the name shown for them is the account's current name, not a copy; confirmed orders of a suspended account or removed role stay held until 8.7; no notifications; no emulator, phone or iOS run.

## Phase 8.5: Customer order management (completed)

Approved by the owner on 9 December 2026. Reference: [docs/artisans.md](docs/artisans.md#my-orders-phase-85). No migration.

- **Backend:** paginated order list with active and past filters; every order answer carries the timeline, `can_pay`, `can_cancel` and, once confirmed, pickup details.
- **Flutter:** My Orders (from the profile and after checkout), order details with continue or retry payment, cancellation, history, expiry and refund notices.
- **Tests (9 December):** Django 491 passed; Flutter 241 passed, 2 skipped; security E2E 224 of 224; integrity 10 PASS.
- **Not verified:** `live_api_test` and `live_ui_test`, emulator, physical phone, iOS. Confirmed orders could not be produced at that stage (they can since 8.6).
- **Limitations:** returning from an order reloads only the first page of the list; several accounts can still hold stock until their deadlines; nothing schedules `expire_orders` yet; the new Kurdish and Arabic texts are drafts.

## Phase 8.4: Payment methods and reservation safety (completed)

Approved by the owner on 9 December 2026. Reference: [docs/artisans.md](docs/artisans.md#payment-expiry-and-recovery-phase-84).

- **Backend:** simulated payment, 30-minute and 24-hour expiry, 50 pending units per product and Customer, `expire_orders` command, lookup and abandon for unanswered checkouts.
- **Flutter:** payment method choice, payment simulation, deadlines and expiry messages, check, send again or give up. This replaces the 8.3 follow-up on late recovery.
- **Migrations:** `orders` 0003 and 0004, applied to the real database. 0004 keeps history when rolling back (0003 alone could not be reversed once an order had expired).
- **Latest regression (8 December):** full Django suite 481 passed; `orders` 88 passed after one more race test; Flutter 231 passed, 2 skipped.
- **Earlier results (7 December, before the final corrections, not rerun):** security E2E 219 of 219, integrity 10 PASS, live suites passed. No emulator run.
- **Deployment:** `manage.py expire_orders` must be scheduled; nothing schedules it yet.
- **Deferred to 8.5:** returning to an unfinished payment (My Orders). **Open:** real-device restart verification.

## Phase 8.3: Checkout and order creation (completed)

Approved by the owner on 7 December 2026. Reference: [docs/artisans.md](docs/artisans.md#checkout-and-orders-phase-83).

- **Backend:** `Order`, `OrderItem`, `OrderEvent` with immutable copies; checkout preview and idempotent placement; stock reservation, release and consumption; Customer cancellation of a pending order (API only). Cash on delivery only.
- **Flutter:** checkout from the cart (delivery or pickup, address, review, confirmation), order-placed screen, retry with the same key after a lost answer.
- **Migration:** `orders` 0002, applied to the real database.
- **Full regression (before the review corrections):** full Django suite 436 passed; Flutter 226 passed, 2 skipped; security E2E 211 of 211; integrity 9 PASS; live suites passed. No emulator run.
- **Review corrections:** checkout is serialised with account, category and subcategory changes; an unanswered submission survives an app restart. Final targeted results: `orders catalog` 97 passed, product and shop tests 72 passed, Flutter 227 passed, 2 skipped. The full suite, security E2E and live suites were not rerun after the corrections.
- **Follow-up (Stage 8.4 or final integration):** late checkout recovery (a request that never arrived is placed when checked again, possibly much later; a waiting submission cannot be discarded and never expires); verify on a real device that recovery survives an app restart.
- **Missing until later stages:** payments, order lists and details, Artisan fulfilment, notices, administration. Until then an order can only be cancelled through the API.

## Phase 8.2: Cart, addresses and inventory foundation (completed)

Approved by the owner on 7 December 2026. Phase 8 is built in stages (8.2 to 8.8); the approved rules are in [DastKar.md](DastKar.md#ordering-decisions-approved-7-december-2026), the reference in [docs/artisans.md](docs/artisans.md#cart-addresses-and-inventory-phase-82). No orders, reservations or payments existed at this stage.

- **Backend:** new app `orders` (`Address`, `Cart`, `CartItem`); `Product.reserved_quantity` and `BusinessProfile.delivery_fee_iqd`; every stock display and the availability filter use available stock.
- **Flutter:** Add to cart on the product page, cart badge and screen, saved addresses (from the cart and the profile), delivery fee in the shop settings, reserved units in the product editor.
- **Migrations:** `artisans` 0005 and `orders` 0001. Backup `dastkar-20261207-181410.dump`, rehearsed, reversed and reapplied on a restored copy with identical hashes, then applied to the real database (hashes identical).
- **Tests:** affected Django modules 155 passed (19 in `orders/tests.py`; full suite not rerun); Flutter 220 passed, 2 skipped; security E2E 204 of 204; integrity 9 PASS; live suites passed.
- **Deferred verification:** the full Django suite (last full run: 394, Phase 7) and the Android emulator were not run for this stage.

## Phase 7: Marketplace integration and security review (completed)

Full report: [docs/testing-report.md](docs/testing-report.md#phase-7-marketplace-integration-and-security-review-5-december-2026). Approved by the owner on 5 December 2026. No migration, real database untouched.

- **Corrections:** audit output is now an explicit allowlist (`accounts/audit_safe.py`; it showed picture storage names before); the lost "session ended" notice on the Customer home; N+1 queries in the public shop directory, saved shops and the administrative shop list; the shop `state` filter is exact SQL (`shop.state_q`).
- **Added:** `marketplace/test_security.py` (attack cases, the whole lifecycle through the API, four race tests, query-count tests), `e2e/perf_probe.py` and `scripts/demo-env.sh probe`, emulator `crossrole_i18n_test.dart`, 7 security E2E checks.
- **Results:** Django 394, Flutter 211 (2 skipped), security E2E 194, integrity 9 PASS, live suites and both emulator workflows passed.
- **Performance (15,000 temporary products, one machine, in-process):** public list 131 ms, one-word search 329 ms, price sort 141 ms, attribute filter 71 ms, public shop directory 16 ms (27 queries before, 3 now), admin shop list 61 ms, overview 66 ms. Full table in the testing report.
- **Production deployment requirements (not done, required before any real deployment):** `DEBUG` off; HTTPS with secure cookies and headers; least-privilege PostgreSQL roles instead of the bootstrap superuser (written and tested in [docs/database-security.md](docs/database-security.md), not applied); a shared rate-limit cache (the counters are per process) before running more than one server process. Also from Phase 13: media served by a web server, `private_media/` never served, backups of the database and both media folders.
- **Open risks:** search is a substring scan (about 0.33 s at 15,000 products; add `pg_trgm` before much larger catalogues); network-loss behaviour was not exercised on the emulator; no physical device, iOS or multi-user load testing.

## Phase 6: Super Admin control center (completed)

Full reference: [docs/user-management.md](docs/user-management.md#super-admin-control-center-phase-6). Approved by the owner on 5 December 2026. No migration, no change to the real database.

- **Backend:** `GET /api/admin/overview/` (Super Admin; exact aggregates, overlapping roles as subsets, attention list, recent activity); audit log filters (action, actor, target, object type, dates, search) with a secrets and path scrub; the shops list for reviewers (state, eligibility, specialties, product counts, filters); product oversight (`visible` filter, availability, moderation history, labelled attributes).
- **Flutter:** Overview (replaces the Super Admin counts; cards open the matching filtered screen; attention list; refresh, loading, error and empty states), new Artisan shops section with a detail screen that reuses the existing selling restriction and application review, audit filters and reasons, product filters (visibility, one shop), moderation history and attributes in the product detail. The Dashboard label is now Overview.
- **Decisions:** the overview and the existing Super Admin only sections stay Super Admin only (no implicit widening); regular Admins keep their dashboard; no global settings (deferred, see the doc); categories and attributes screens were reviewed and kept (they already have search, status filters, reordering, lifecycle actions and confirmations), only linked from the overview.
- **Tests:** full Django 371 passed (first full run since the Phase 5 corrections); Flutter 210 passed, 2 skipped, analyze clean; `security_e2e.py` 187 of 187; `integrity.sql` 9 PASS; live suites and the emulator workflow passed. Details: [docs/testing-report.md](docs/testing-report.md#phase-6-super-admin-control-center-5-december-2026).
- **Accepted limitations:** no Kurdish or Arabic emulator run, no physical phone or iOS, no volume measurements.
- **Phase 7 review items:** (1) shop-query performance: the shops list runs the eligibility check per page row and was not measured; (2) the shops `state` filter evaluates the computed state in Python over all matching shops, so pagination of that filter does not scale; (3) audit sanitization is a key-name deny list (`password`, `token`, `secret`, `path`, `hash`, `file`), so review what future audit entries store instead of relying on it.

## Phase 5: Customer marketplace and discovery (completed)

Full reference: [docs/artisans.md](docs/artisans.md#marketplace-and-favorites-phase-5). Approved by the owner on 5 December 2026. Real development database: 0 products, 0 approved shops, so the real app shows the intentional empty marketplace.

- **Backend:** new app `marketplace` (`FavoriteProduct`, `FavoriteShop`, discovery query, favorites API); `dastkar/search.py` (multi-word Unicode search, used by products and the shop directory). `GET /api/products/` (search, category, subcategory, effective-price range, city, district, mode, customization, availability, sort, dynamic `attr` filters by definition and option id), `GET /api/products/filters/`, `/api/favorites/...`. Visibility is only `public_products()` and `public_profiles()`.
- **Migrations:** `artisans` 0004 (discovery index) and `marketplace` 0001. Backup `dastkar-20261205-150001.dump` verified (3 accounts, 3 audit entries, 40 migrations), restored into a temporary database, migrated, reversed and reapplied with identical hashes of accounts, audit rows, categories, subcategories and attribute definitions, then applied to the real database; the hashes were identical afterwards and again after all tests.
- **Flutter:** `screens/marketplace.dart` (home section replacing the "coming soon" card and fixed category tiles, product list with search, filters sheet with server-driven attribute controls, sort, category chips, applied-filter chips, pagination, product cards, hearts, Favorites screen with Products and Shops tabs) and `favorites.dart` (one store for every heart; optimistic, serialised per item, cleared on sign-out and account switch). The shop directory, storefront and product page got hearts; categories on the home are tappable.
- **Decisions:** `marketplace` is its own app (it depends on `artisans`, not the reverse); favorites use `IsCustomer` (Customers, Artisans and Drivers; staff refused); a retained favorite is a stub with no listing data and can only be removed; hearts load lazily when the first heart appears; search is substring matching (no `pg_trgm`) that ignores Arabic vowel marks and treats ك/ک and ي/ی as the same letters, in both the query and the stored text; city and district are free text; "Load more" instead of endless scrolling; no rating sort, popularity or fake discounts.
- **Final review corrections:** `scripts/demo-env.sh` and `backend/e2e/require_disposable.py` (fail-closed disposable database guard, see CLAUDE.md); ك/ک and ي/ی search folding; a slow favorite request from a previous account can no longer touch or report to the next account; a Favorites page loaded for a previous account is dropped. Details in [docs/testing-report.md](docs/testing-report.md).
- **Tests:** the last **full** Django run (before the review corrections) was 351 passed; after them only `manage.py test marketplace artisans.test_shop` was run (51 passed). Flutter 198 passed, 2 skipped, analyze clean (final code); live suites, security E2E 175 of 175 and the emulator run were repeated on the final code. Earlier full-run figures: Django 351 passed (26 in `marketplace/tests.py`); Flutter 197 passed, 2 skipped, analyze clean; `security_e2e.py` 175 of 175; `integrity.sql` 9 PASS, 0 FAIL; live API and live UI suites passed; emulator `marketplace_emulator_test.dart` passed (including the filter sheet). Details and gaps in [docs/testing-report.md](docs/testing-report.md).

## Phase 4: Product publishing and dynamic attributes (completed)

Full reference: [docs/artisans.md](docs/artisans.md#products-phase-4) and [docs/catalog.md](docs/catalog.md#product-attributes-phase-4). Approved by the owner on 5 December 2026. Accepted limitations: no physical phone, iOS or Kurdish and Arabic device testing, no replace-picture control, product videos deferred. The development database holds 34 active attribute definitions and 28 options (seed run twice, no products).

- **Backend:** `catalog` gets `AttributeDefinition` and `AttributeOption` (Super Admin API under `/api/admin/catalog/attributes/`, `seed_attributes`); `artisans` gets `Product`, `ProductImage`, `ProductAttributeValue` with the lifecycle, eligibility, protected pictures, public API (`/api/products/<id>/`, `/api/shops/<slug>/products/`) and Super Admin moderation (`/api/admin/artisans/products/`). Migrations `accounts` 0009 (audit actions), `catalog` 0002, `artisans` 0003.
- **Migration:** backup `dastkar-20261205-120840.dump` verified (3 accounts, 3 audit entries, 37 migrations), restored into a temporary database, counts checked before migrating (the script stops if the restore is empty), rehearsed, reversed and reapplied with identical hashes, then applied to the real database; hashes of accounts, grants, audit rows, categories and subcategories identical afterwards. There was no public or private media to back up (no product, application or shop pictures exist in the project folders).
- **Flutter:** My Products and the six-step editor (specialty, details, pictures, price and availability, dynamic attributes, preview and publish) in Artisan Studio; the public shop lists real products and has a product page; Super Admin sections Product attributes and Products.
- **Decisions:** products live in `artisans` (circular import otherwise); duplicate does not copy pictures; removal and attribute management are Super Admin only; a product edit cannot make a live listing invalid; a new required attribute does not unpublish; restoring a removed product returns it hidden; product videos deferred.
- **Review corrections (5 December 2026):** lock order made explicit (shop, product, category) with deterministic PostgreSQL race tests; availability confirmed not to affect visibility and tested for pages and pictures; attribute seed reviewed (shelf life optional, measurement limits, clash check) and run on the real development database (34 definitions, 28 options); the real Android photo picker verified by hand; a rule in CLAUDE.md against recursive cleanup of real media folders.
- **Patch after approval (5 December 2026):** archived attribute options could be reused through a different definition with the same key (a held selection was matched by key, across scopes). Held options are now keyed by definition id and `apply_values` accepts only options of the exact definition that are usable or already held on that value; history is kept, a removed historical option cannot return. See the testing report.
- **Tests:** Django 327 passed (46 in `artisans/test_products.py`); Flutter 177 passed, 2 skipped, analyze clean; `security_e2e.py` 160 of 160; `integrity.sql` all PASS; live suites passed; emulator `product_emulator_test.dart` passed with an injected picture and the real photo picker verified separately. Details in [docs/testing-report.md](docs/testing-report.md).

## Phase 3: Artisan shops and Artisan Studio (completed)

Full reference: [docs/artisans.md](docs/artisans.md#the-shop-phase-3). Approved by the owner on 5 December 2026. Remaining for final integration and security testing: the real photo picker for shop pictures, Kurdish and Arabic on a device, `media/` served outside `DEBUG`, two live connections racing the profile lock, a physical phone and iOS.

- **Backend:** the approved `BusinessProfile` is the shop (no second model). Migration `artisans` 0002 adds shop columns and `ShopImage`. `artisans/shop.py` (rules, output, changes, `shop_state`, `can_accept_orders`), `shop_views.py`. Owner API `/api/artisans/shop/...`, public API `/api/shops/` (list with search, city and specialty filters, detail, portfolio), reviewer API `/api/admin/artisans/profiles/`.
- **Migration:** backup `dastkar-20261205-013639.dump` verified, rehearsed on a restored copy (hashes of accounts, grants, audit rows, categories and subcategories identical, reversible), then applied to the real database; hashes identical afterwards.
- **Flutter:** Artisan Studio dashboard (logo, name, approval, availability, visibility, specialty and picture counts, completeness, entries for every management screen); screens `shop_studio.dart` (profile, contact and location, working hours, delivery and pickup, policies, availability, portfolio) and `shop.dart` (public directory and storefront, reachable from the guest and Customer homes). Reviewers see availability and visibility in the Selling status section.
- **Decisions:** restricted, suspended, deleted and role-less accounts and shops without an available specialty are not public (404); closed and vacation shops stay visible with their message; a restriction always wins over the Artisan's setting; the exact address and pickup instructions are public only after an explicit confirmation; changing the public phone needs a new acknowledgement; application pictures become public only as an explicitly confirmed, re-encoded copy; working hours are one or more same-day intervals in `Asia/Baghdad`; products, orders, favorites and ratings were not built.
- **Tests:** Django 281 passed (23 new in `artisans/test_shop.py`); Flutter 152 passed, 2 skipped (23 new in `test/shop_test.dart`), analyze clean; `security_e2e.py` 124 of 124; live suites passed; emulator `shop_emulator_test.dart` passed. Details in [docs/testing-report.md](docs/testing-report.md).

## Phase 2: Artisan applications and specialties (completed)

Full reference: [docs/artisans.md](docs/artisans.md).

- **Backend:** app `artisans` (`Application`, `ApplicationSpecialty`, `PortfolioImage`, `ApplicationReview`, `BusinessProfile`, `ApprovedSpecialty`, `SpecialtyRequest`, `Notification`); services for every change; `eligibility.py` (`publishing_eligibility`) for the product phase; applicant API `/api/artisans/` and reviewer API `/api/admin/artisans/`.
- **Migrations:** `accounts` 0008 (audit actions) and `artisans` 0001, applied to the development database after a verified backup (`dastkar-20261204-203642.dump`) and a rehearsal on a restored copy; hashes of accounts, grants, audit rows, tokens, categories and subcategories identical before and after.
- **Existing Artisans:** the role is not eligibility. An Artisan without a profile is not eligible and is guided to apply from Artisan Studio. Manual role management is unchanged and grants only the role.
- **Decisions:** parents derive from subcategories; every requested specialty is decided at approval; approvals survive deactivation and work again after restoring the category; pictures are private (`private_media/`, API-only); the public phone needs consent with a stored version and time; consent and terms texts are drafts, not legally reviewed; applications are reviewed by `manage_artisans`; in-app notices only (no push or email); one open application per account.

### Phase 2 follow-up (5 December 2026, completed)

- **Wizard:** Back saves the step first; leaving with unsaved changes asks (save draft, discard, keep editing); a failed save keeps the applicant on the step with what they typed; a saved draft resumes after signing out and in.
- **Selling restriction screen:** "Selling status" section on an approved application's review screen (eligibility and reasons, Restrict with a mandatory reason, Restore after confirmation, history). `GET profiles/<id>/restriction/` added; audit entries carry the reason; the Artisan gets an in-app notice and sees the reason in Artisan Studio. Restoring only lifts the flag. No new migration.
- **History and reuse:** `GET artisans/applications/`; `POST application/ {copy_from}` copies business details and still-available specialties, never decisions, pictures or consent.
- **Backup:** `docs/database-backup.md` now covers `media/` and `private_media/`.
- **Tests:** Django 254 passed (258 after the security fixes below); Flutter 129 passed, 2 skipped, analyze clean; targeted emulator test `artisan_followup_test.dart` passed; `security_e2e.py` 99 of 99 (38 new Artisan checks); live suites passed (the live UI test now goes through the account-type screen); see [docs/testing-report.md](docs/testing-report.md).

## Phase 1: categories and subcategories (completed)

Full reference: [docs/catalog.md](docs/catalog.md).

- **Backend:** new app `catalog` (`Category`, `Subcategory`: three languages, slug, picture, icon key, order, `is_active`, `archived_at`). Admin API under `/api/admin/catalog/`, public read-only API under `/api/catalog/` (`?lang=`), `PUT` picture upload checked by content, `seed_catalog` command (7 categories, 37 subcategories, idempotent, never overwrites).
- **Permission and audit:** `manage_categories` joins the other admin permissions (the Super Admin always has it; Admins only when granted, never pre-ticked). Catalog changes are written to the existing audit log, which now allows entries without a target account (`object_type`, `object_id`).
- **Migrations:** `accounts` 0007 and `catalog` 0001, applied to the development database after a verified backup and a rehearsal on a restored copy. The real database was seeded on 4 December 2026 (backup `dastkar-20261204-191855.dump` first).
- **Flutter:** the old fixed `CategoryGrid` tiles (and their `T.cat*` texts) are replaced by tiles from `/api/catalog/categories/`; Categories section (dashboard with server counts, search, status filter, reorder arrows, details, forms for both levels, picture and icon, confirmations), audit text for catalog entries, `manage_categories` in the role screens. New package: `image_picker`; dev dependency `integration_test` (Flutter SDK).
- **Final improvements (after review):** uploaded pictures are decoded and re-encoded by the shared `backend/dastkar/images.py` (no EXIF/GPS/ICC, orientation applied, bombs and malformed files refused) and are reusable for Artisan and product pictures; `seed_catalog` identifies records by slug, stops with a clear list on name clashes and rolls back on any failure; the media folder is `DJANGO_MEDIA_ROOT` (default `backend/media/`, permanent data to back up with the database); the real database was seeded after a verified backup.
- **Decisions:** a new record is an inactive draft; `name_en` always required, Kurdish and Arabic required before activating; slug and parent never change; archiving keeps `is_active`; public visibility is computed from the record and its parent, nothing cascades; no delete endpoints; reorder takes every id of the group; the app reorders only the unfiltered list.

## Phase 0: Seller renamed Artisan

Official names: English Artisan; Kurdish Sorani دەستکار; Arabic أُسْطَة (plural الأُسْطَوات); Arabic Artisan Studio tab مشغل الأُسْطَة; English tab Artisan Studio; backend `artisan`. The Arabic word is a deliberate branding choice (see [DastKar.md](DastKar.md)).

- **Migration `0006_seller_to_artisan`** (reversible): removes the `user_staff_is_not_seller` check, renames column `is_seller` to `is_artisan`, adds `user_staff_is_not_artisan`, updates permission options, and renames the `manage_sellers` permission row in place so grants keep their ID.
- **Result on the real database:** 3 accounts, 3 grants, 3 audit rows and the token table have identical checksums before and after; there were 0 sellers, so none were converted. The conversion was proved on a restored copy and by `test_artisan_migration.py`. Backup taken first (verified by restoring it).
- **API contract:** role `artisan`, field `is_artisan`, filter `?role=artisan`, permission `manage_artisans`. Old names are refused with 400. No URL contained "seller".
- **Audit rows are untouched.** Old entries keep `is_seller` and `manage_sellers`; `audit.dart` maps them to Artisan.
- **Flutter:** `isArtisan`, `Permission.artisans`, `AppSection.studio`, `T.artisanStudio`; the old Selling tab is Artisan Studio.

## Migrations (`backend/accounts/migrations/`)

| # | Purpose |
|---|---|
| 0001, 0002 | User model, preferred language |
| 0003, 0004 | Roles, audit log, driver, status and single Super Admin constraint |
| 0005 | Triggers: the Super Admin cannot be deleted or demoted, even by SQL |
| 0006 | Seller to Artisan (above) |
| `accounts` 0007 | `manage_categories` permission; audit entries may name a catalog object instead of an account |
| `catalog` 0001 | `Category`, `Subcategory` |

The development database holds 61 applied migrations; the newest are `accounts` 0014 (audit actions) and `moderation` 0001 (Stage 12.4); the Phase 11.4 ones are `accounts` 0012 and 0013. Never edit applied migrations. The table above covers the first ones; later phases describe their own.

## Tests (latest runs)

The latest full backend run is that of [Stage 11.4](docs/testing-report.md#stage-114-permanent-session-invalidation-14-december-2026); Stage 12.4 ran ten backend apps one after another (every one that changed or depends on a change, `catalog` excepted): 1,384 tests, [testing report](docs/testing-report.md#phase-124-reports-and-review-moderation-backend-and-api-18-december-2026); the latest whole Flutter run (every test but the two `live_*` files) is that of [Stage 12.3](docs/testing-report.md#phase-123-customer-review-and-rating-screens-15-december-2026), taken before the last test files were added (519 passed); the last comprehensive run of the earlier areas is that of [Stage 11.6](docs/testing-report.md#phase-116-final-integration-and-security-review-15-december-2026). Earlier runs are listed there by phase. After backend or Flutter changes, rerun the suites; the full Django suite takes about half an hour.

## Git

- Remote `origin`: private repository `MahmoodKosrat/dastkar`, branch `main`, tracking and in sync.
- History: `git log` (one commit per approved phase or stage).
- Tracked sensitive files: none. Only `backend/.env.example` and `backend/e2e/integrity.sql` match the secret patterns, as intended. Local-only: `.env`, backups in `%USERPROFILE%\DastkarBackups`, `.claude/`, `graphify-out/`.
- Git warns "LF will be replaced by CRLF"; it is harmless.

## Start the application (Windows PowerShell)

Full guide: [README.md](README.md). Open Docker Desktop first.

```powershell
docker compose --env-file backend/.env up -d --wait
```

```powershell
cd backend
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py runserver
```

```powershell
cd frontend
flutter run
```

Health check: `http://127.0.0.1:8000/api/health/`. First-time setup, `.env` and the Super Admin are in the README. Docker Desktop is not always running after a restart, and then the backend returns 503.

## Known limitations

- **Security:** Django connects as the PostgreSQL bootstrap superuser. Least-privilege roles are written and tested but not applied ([docs/database-security.md](docs/database-security.md)). The refresh-token table holds whole tokens (the library's default), so whoever can read the database or a later backup could use an unexpired one. `DEBUG` is on, no HTTPS, rate-limit counters are per process, and the project and its `.env` sit inside OneDrive. Two stopped containers (`DastKar`, `compassionate_spence`) remain from earlier runs.
- **Follow-ups from the Phase 11 review (not scheduled; each needs its own instruction):** a lone surrogate as an unknown field name answers `500`; a NUL in the `city` and `district` product filters and the audit-log search may fail the same way (not verified); `OrdersScreen` retries the next page after a failed refresh; "Sold by" is translated with the word for seller. Details: [docs/artisans.md](docs/artisans.md#delivery-phase-11).
- **Backups** are manual (`scripts/backup-db.ps1`) and unencrypted.
- **Accounts:** no password reset or change, and no profile editing except language.
- **Translations:** Kurdish and Arabic are drafts for native-speaker review, except the role names. In Kurdish, دەستکاری means both "crafts" and "approved artisan"; context decides.
- **Platforms:** tested on web and an Android emulator only. No physical phone, no release build, no iOS. The application ID is still the placeholder `com.example.dastkar`.
- **Categories:** the welcome, guest and customer home tiles now load from the public API (nothing when it cannot be reached). Kurdish and Arabic category names are drafts. `seed_catalog` matches existing records by English name only, so a manual record sharing only a Kurdish or Arabic name makes it stop (nothing is changed). Django serves `/media/` only in `DEBUG`; `backend/media/` is not in the database backup. The device gallery picker was not driven on the emulator (the test supplied the picture); the upload itself was.
- **Artisans:** consent and terms texts are drafts without legal review; applicants' pictures are private and only the owner and reviewers can fetch them, the public shop (Phase 3) shows separate copies published on purpose; no push or email, only in-app notices; a new application copies no pictures; `private_media/` is not in the database dump and must be copied with it ([docs/database-backup.md](docs/database-backup.md)); the real database has no applications yet.
- **Operations not done:** nothing schedules `expire_orders` or `expire_custom_requests`; real media pairing and destructive orphan cleanup stay disabled; no push notifications; rate-limit counters are per process; production deployment is not certified by any local test.

## Lessons from Phase 2

- A field with `minLines` above `maxLines` asserts in Flutter; `AppField` now clamps it.
- Controllers owned by a dialog must be disposed by the dialog's own `State`, not right after `showDialog` returns.
- Numbers placed in `{n}` texts are wrapped in direction marks, so tests must match text without them.
- Gradle crashes when memory is short and the emulator may disappear mid-run; reset the throwaway database before each rerun.
- An accessibility dump (`uiautomator`) during an integration test makes Flutter report an open semantics handle: do not touch the device while it runs.

## Lessons from Phase 1

- A grouped query ignores `Meta.ordering`; the annotated category list needed an explicit `order_by`.
- A DRF serializer already has a `parent` attribute; storing something else under that name silently breaks it.
- In widget tests a focused text field scrolls itself back into view and undoes `ensureVisible`; drop the focus first.
- The machine has little free memory with the emulator open: Gradle's 8 GB heap crashed the JVM. A temporary `~/.gradle/gradle.properties` with a 2 GB heap fixed it (removed afterwards); `gradlew --stop` before and after.
- `flutter install` has no `--dart-define`; build the APK with `flutter build apk` and install it with `adb`.

## Lessons from the Phase 0 session

- Renaming a permission through `Meta.permissions` alone leaves the old row and creates a second one. Rename the row in a `RunPython` step.
- Do not rewrite audit history to match a new name. Keep rows and map old names at display time.
- Rehearse migrations on a restored backup, checksum the tables before and after, and keep the real database read-only until the code is ready. A running dev server breaks when a column is renamed under it.
- A blind text replacement damaged "resellers"; review each changed line, and keep history, quotations and the old starter description unchanged.
- Alphabetical permission lists in tests change when a name changes.
- The Arabic diacritics render correctly in the bundled font; the longer Arabic tab labels fit a 360-pixel phone.
- Local helper scripts for the demo database and emulator driving were temporary and are not in the repository; recreate them when needed.
