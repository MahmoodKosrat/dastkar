# Dastkar roadmap

Status: **proposed order**, derived from [DastKar.md](DastKar.md). The owner gives the instructions for each phase and approves it before the next begins. Phases 0 to 3 are done and pushed; Phase 4 (product publishing and dynamic attributes) is approved and committed; Phase 5 (customer marketplace and discovery) is complete and committed (`16d8797`); Phase 6 is complete and committed (`b488557`). Phases 7 to 11 are complete and owner-approved (Phase 10 on 13 December 2026, Phase 11 on 15 December 2026); Phase 12 (reviews, reports and moderation) is in progress and not releasable. See [PROGRESS.md](PROGRESS.md) for what exists and [CLAUDE.md](CLAUDE.md) for the rules.

Every phase keeps the same rules: back up first, new migrations only, three languages, one Super Admin, Driver role intact, tests run before anything is called done.

| Phase | Goal | Needs | Main content |
|---|---|---|---|
| 0 | Artisan terminology | | **Done**, commit `972379f` |
| 1 | Dynamic categories and subcategories | 0 | **Done and approved on 4 December 2026.** `catalog` app, Super Admin Categories section, public read API, `manage_categories`, seed command. See [docs/catalog.md](docs/catalog.md) |
| A | Account completion (can run in parallel) | 0 | Edit name, email, phone; change and reset password; session list; replaces "not available yet" notices. **In progress** (decisions 23 December 2026): A.1 plan approved; A.2 backend (own details, password change, sign out everywhere else) built and approved; A.3 app screens built and approved; A.4a email verification and reset backend built and approved; A.4b its screens built and approved; A.5a session management backend built and approved (24 December 2026); A.5b its screens built and approved (24 December 2026); then the [audit remediation](#audit-remediation-approved-before-a6) stages, then A.6 review, which must run the final integrated regression and the restore drill and verify navigation and the recovery warning on Android, all on the final code |
| 2 | Artisan registration, specialties and approval | 1 | **Done (approved 5 December 2026), with selling restriction screen, application history and wizard draft protection.** `artisans` app: application wizard, review queue, approved specialties, specialty requests, publishing-eligibility check, private portfolio pictures. See [docs/artisans.md](docs/artisans.md) |
| 3 | Artisan shops and Artisan Studio | 2 | **Done (approved 5 December 2026).** Shop profile, public logo, cover and portfolio, contact and privacy choices, availability and vacation, working hours, delivery and pickup, policies, public directory and storefront, reviewer view. Products were moved to the next phase by the owner. See [docs/artisans.md](docs/artisans.md#the-shop-phase-3) |
| 4 | Product publishing and dynamic category-specific attributes | 3 | **Done (approved 5 December 2026).** Products owned by the shop, lifecycle (draft, published, hidden, archived, removed), eligibility per approved subcategory, protected product pictures, Super Admin attribute definitions with inheritance and a seed, product editor, My Products, public product pages, product moderation. Product videos are deferred, not removed. See [docs/artisans.md](docs/artisans.md#products-phase-4) and [docs/catalog.md](docs/catalog.md#product-attributes-phase-4) |
| 5 | Customer marketplace and discovery | 4 | **Done (approved 5 December 2026).** Marketplace home, product search, filters (category, price, area, availability, dynamic attributes), sorting, pagination, favorites for products and shops, shop directory favorites. Rating sort and product videos stay deferred. See [docs/artisans.md](docs/artisans.md#marketplace-and-favorites-phase-5) |
| 6 | Advanced Super Admin control center | 4 | **Done (approved 5 December 2026).** Overview with real statistics, shops oversight, audit filters, product oversight; global settings deferred. Original scope: Statistics, global settings, delegation of attribute and product moderation, final decision on the admin interface (Flutter, web or Django admin) |
| 7 | Marketplace integration and security testing | 5, 6 | **Done (approved 5 December 2026).** Integration and security review of everything built by then; it does not complete the graduation project |
| 8 | Orders and checkout | 7 | **Done (approved 9 December 2026).** Built in stages: 8.2 cart, addresses and inventory foundation (completed, owner-approved 7 December 2026); 8.3 checkout (completed, owner-approved 7 December 2026; follow-up for 8.8: real-device restart verification); 8.4 payments and reservation safety (completed, owner-approved 9 December 2026); 8.5 Customer orders (completed, owner-approved 9 December 2026); 8.6 Artisan orders (completed, owner-approved 9 December 2026); 8.7 administration and order notices (completed, owner-approved 9 December 2026); 8.8 integration and security review (completed, owner-approved 9 December 2026: pickup and made-to-order workflows verified live, the `accounts` 0010 check done). Original scope: Single-shop cart, delivery details, cash on delivery and simulated online payment (clearly labeled), server-side totals and price snapshot, status progression with history, Artisan order management, `shop.can_accept_orders` before accepting |
| 9 | Custom orders | 8 | **Done (approved 11 December 2026).** Mandatory request form, reference images, quote and acceptance, no duplicate orders from one quote. Stages (architecture approved 10 December 2026, [docs/artisans.md](docs/artisans.md#custom-orders-foundation-phase-92)): 9.1 architecture and **9.2** backend foundation (models, triggers, state machine, private pictures, expiry; both completed, owner-approved 10 December 2026; concurrent-upload and orphan-cleanup verification carried into 9.7); **9.3** Customer request API and Flutter screens, Customer notices (completed, owner-approved 10 December 2026; emulator, gallery picker and full integration verification carried into 9.7); **9.4** Artisan side (list, pictures, quotations, revisions, withdrawals, declines, shop notices) and the Customer's quotation decline (completed, owner-approved 10 December 2026; emulator and integration verification carried into 9.7); **9.5** acceptance and conversion (shared Customer serialisation with checkout, `custom:<id>` keys, `Quote.order` one-to-one, nullable `OrderItem.product` after an audit of its consumers, confirmed-on-payment; completed, owner-approved 10 December 2026, migrations applied to the real database; emulator and integration verification carried into 9.7); **9.6** read-only Super Admin requests and statistics, notice audit (completed, owner-approved 11 December 2026); **9.7** integration and security review (completed, owner-approved 11 December 2026; Android emulator in three languages, populated rollback rehearsal, randomized lifecycle) |
| 10 | Messaging and notifications | 8, 9 | **Done (approved 13 December 2026).** Stage 10.1 architecture and business rules owner-approved (11 December 2026; [docs/artisans.md](docs/artisans.md#messaging-phase-10)). In-app only, plain-text one-to-one conversations (Customer and shop; one per pair, one per submitted custom request), REST polling. Stages: **10.2** backend foundation (complete and owner-approved 11 December 2026; both migrations applied to the real database, 53 migrations; no endpoints); **10.3** REST API (complete and owner-approved 12 December 2026); **10.4** Flutter screens (complete and owner-approved 13 December 2026); **10.5** notification centre (complete and owner-approved 13 December 2026); **10.7** integration and security review (complete and owner-approved 13 December 2026; [results](docs/testing-report.md#phase-107-integration-security-and-regression-review-13-december-2026)), including parallel-thread HTTP pagination, coverage of the Artisan Studio reload of its older banners, a full Django and security E2E regression after the final Stage 10.5 corrections, a rerun of the messaging and restart emulator journeys after the Stage 10.5 acknowledgement listener in `messaging.dart`, the incomplete contextual-lookup test assertion, more structured privacy assertions, three-language emulator runs, comprehensive Phase 8, 9 and 10 regression (including a rerun of `orders_e2e.py` and `custom_e2e.py` after the Stage 10.5 notice targets), messaging database integrity queries, recovery-conflict and replacement-key integration verification, final text-preservation recovery scenarios, approved documentation corrections, the existing concurrency and scalability limitations and remaining minor cleanup (the former 10.6, push, moved to Stage 13.1) |
| 11 | Delivery | 8 | **Complete (owner-approved 15 December 2026).** In-house Driver delivery (scope change of 14 December 2026; no GPS, couriers or settlement). Six stages: 11.1 architecture (approved); 11.2 backend foundation (done, approved and migrated 14 December 2026); 11.3 offers and assignment (done, approved and migrated 14 December 2026); 11.4 collection, delivery, returns, cash and Super Admin exceptions (done, approved and migrated 14 December 2026); 11.5 Flutter screens in three languages (done and approved 15 December 2026); 11.6 integration and security review (done and approved 15 December 2026) |
| 12 | Reviews, reports and moderation | 8 | **Complete, technically accepted and owner-approved (21 December 2026); not a claim of production readiness.** Stage 12.1 (architecture, correction report and final addendum) is owner-approved (15 December 2026; [decisions](DastKar.md#review-decisions-approved-15-december-2026)). Stages: **12.2** reviews backend and API (complete, technically accepted and owner-approved 15 December 2026; `reviews` 0001 applied to the real development database, 59 migrations; committed and pushed); **12.3** Customer Flutter screens (complete, technically accepted and owner-approved 18 December 2026; committed and pushed); **12.4** reports and Super Admin moderation backend and API (implemented, tested, complete, technically accepted and owner-approved, migrated on 19 December 2026 (61 migrations), committed and pushed; the cooldown is final at seven days); **12.5** reporting and moderation screens and the three Customer notices (complete, technically accepted and owner-approved 19 December 2026; committed and pushed; **12.6** followed); **12.6** integration and security review (complete and owner-approved 21 December 2026; run 19 December 2026, no defect found; visual inspection partial, R-19 and the Phase 13 obligations remain). Purchase-verified product reviews, ratings and rating discovery, reports and Super Admin moderation. Deferred: custom-order feedback, shop ratings, Artisan replies. See [docs/artisans.md](docs/artisans.md#reviews-phase-12) |
| 13 | Hardening, release and deployment | any | **Required, confirmed by the Phase 7 review:** `DEBUG` off, HTTPS, least-privilege database access and a shared rate-limit cache. Original scope: Least-privilege database roles, HTTPS, `DEBUG` off, shared rate-limit cache, serve `media/` from a web server and keep `private_media/` unserved, move the project out of OneDrive, real application ID, scheduled encrypted backups of the database and both media folders, physical Android and iOS tests. **From the Phase 11 review:** two database checks against raw SQL (a delivered attempt's cash equals the order's cash total; a recorded failure reason cannot be rewritten), stored refresh tokens in the database and backups. **Stages (architecture conditionally approved, 21 December 2026):** 13.2 local hardening (complete and owner-approved 21 December 2026), 13.3 local production rehearsal (complete and owner-approved 22 December 2026), 13.4 iOS compile check (complete and owner-approved 22 December 2026; compilation only, [results](docs/testing-report.md#stage-134-ios-compile-check-22-december-2026)), 13.5 free server (**not complete**: preparation complete and owner-approved 22 December 2026, no server yet; mandatory authenticated off-site transfer of backups and backup signing are built and rehearsed), 13.6 iOS device checkpoint (**not complete**: local preparation complete and owner-approved 23 December 2026, compiled for iOS unsigned; the physical iPhone test is deferred, [results](docs/testing-report.md#stage-136-local-ios-preparation-22-december-2026)), 13.1 push, 13.7 pilot readiness |
| 13.1 | Production push notification integration | 10, 13 | **Stage 13.1A (backend) complete and owner-approved 22 December 2026; 13.1B (Android app) accepted 22 December 2026; nothing is sent yet; a live Firebase test is open** ([docs/artisans.md](docs/artisans.md#push-notifications-phase-13-stage-131)). Still needed (13.1C): a Firebase project, a server the phone can reach and a live test; iOS later (moved from Phase 10 on 11 December 2026, owner-approved). Needs: a chosen provider, the real application ID (`io.github.mahmoodkosrat.dastkar`), production HTTPS, app signing and a scheduled-job runner. Design points already agreed: device tokens owned by one account and removed at sign-out, generic localized payloads with an opaque target and no message text, sent after commit from an outbox. Phase 10 does not deliver it, and no document may say push exists until it does |
| 14 | Evaluation and report | 5, 8 | Usability tasks with 12 to 20 participants, findings, final report and presentation |

## Audit remediation (approved, before A.6)

Two read-only code audits of 24 December 2026 found no Critical defect. The owner approved stages 1 to 9 (subject to rehearsal results), then stages 10 to 17 with their order and safeguards. **All of it finishes before A.6**, so that the restore drill covers the final code. Stages 10 and 1 are done; stage 1's health target with 2 workers is now a stage 2 requirement. The plan was written by reading code before Stage A.5b, category suggestions and stage 10 were added: check each claim again before its stage. Items marked *proposed* or *unconfirmed* still need the owner's yes when their stage starts.

**Order (approved):** 10, then 1 and 2, then 12, then the rest; 11 comes after 10. No order was set inside "the rest"; the table lists it by number. Stage 9 happens only if stage 2's slow tests stall, or by the owner's choice if its health requirement fails.

| Stage | Fix | Severity | Blocks go-live | Migration |
|---|---|---|---|---|
| 10 | Stale stock edits: **done**, `883c3f3` ([PROGRESS.md](PROGRESS.md)) | High | Not rated | No |
| 1 | Picture limits: **done** ([PROGRESS.md](PROGRESS.md)) | High | Yes | No |
| 2 | Slow requests | High | Yes | No |
| 12 | Rollback safety | Medium | Not rated | **Yes, two** |
| 3 | Recovery reopening | Medium | Yes | No |
| 4 | Backup archive check | Medium | Yes | No |
| 5a | Log limits | Medium | Yes | No |
| 5b | Health checks and `security.log` | Medium | Yes | No |
| 6 | Security-action limits | Medium | Before real users | No |
| 7 | Sign-in lockout | Medium | Before real users | No |
| 8 | Refresh replay | Medium | Before real users | No |
| 11 | Product editor | Medium | Not rated | No |
| 13 | Lists skip rows | Low | Not rated | No |
| 14 | Favorites and lost answers | Low | Not rated | No |
| 15 | Artisan server fixes | Low | Not rated | No |
| 16 | Product list query cost | Low | Not rated | No |
| 17 | Order rows cannot be deleted | Hardening | Not rated | No |
| 9 | Threaded workers | Conditional | If stage 2's slow tests or health requirement fail | No |

### Rules for every stage

- The owner gives the go-ahead for each stage. One stage at a time, each one revertible change, on a separate branch and working folder outside OneDrive.
- New tests must fail on the old code first. Disposable databases and media folders only.
- Keep existing functionality. No paid service and no new package.
- One rehearsal at a time, never parallel. A change under `deploy/` also reruns `rehearse.sh offsite` and the drill.
- Every real `migrate` first lists what is pending, and stops if stage 12's migrations appear without their own authorization.

### 1. Picture limits

Any account can force unthrottled picture decoding.

- New uploads: at most 2048 px (`IMAGE_MAX_SIDE`) and 2 MB as now.
- Publishing a stored application picture (`publish_application_picture`, `clean_image`) keeps 4096 px, through an argument, with its own byte limit (12 MB, confirmed 25 December 2026): the 2 MB cap also applies to stored files today (read, not tested). Never resize, re-encode or delete stored originals.
- 20 a minute and 120 an hour per account, the minute checked first so that refused tries do not use up the hour. Uploads and publishing, not `DELETE`. Custom-request pictures keep 60 an hour and gain the minute limit. (`moderation_e2e.py` uploads 12 in a burst.)
- Container memory caps at the measured peak plus about 25%, all of them fitting the server.
- Memory test: 2 and 3 workers; concurrent 2048 px JPEG, transparent PNG and WebP and a 4096 px publish, with browsing, the expiry job and the mail worker; read each container's peak memory and out-of-memory count. Pass: nothing killed, no server error, health under 2 s. If legacy publishing does not fit, allow one large publish at a time (it did not: added, 25 December 2026).
- Tests: stored 3000 px and stored over-2 MB pictures still publish; new 2049 px refused, 2048 accepted; a refused upload is never decoded.

### 2. Slow requests (`deploy/Caddyfile`)

A few slow requests can stall all the workers.

- Buffers: JSON 200 KB (cap 160 KB); real upload paths and methods only, 4 MB (cap 3 MB, now 11 MB); responses 4 MB. A buffer must exceed its cap.
- Timeouts: keep `read_header 10s`, `read_body 30s`, `idle 2m`; add `write 2m` (it also covers receiving the request and waiting for the app, so it must not be short) and `response_header_timeout 40s`. No transport `read_timeout` or `write_timeout` (not verified in Caddy's documentation).
- Cap Caddy's memory (a connection flood can still restart it) and pin Caddy 2.11. An oversized picture gets the app's existing `image_too_large` error from the proxy, so the app does not change.
- Tests: slow logins, uploads and downloads leave health under 2 s; every upload path works through the proxy; memory with 20 uploads at once. Buffering adds `Content-Length` to chunked bodies, so the chunked checks in `proxy_e2e.py` may change.
- If a slow test stalls, stage 9 blocks go-live. Legacy pictures over 4 MB still stream and can hold a worker.

**Required from stage 1 (both must pass; neither is met now):**

- **Every answer reaches the app through the proxy,** also one sent before the upload is read: a limit (`429`), a bad or expired token (`401`) and, not tested, a permission refusal (`403`). Today, with an upload paced like a slow link (about 2 s for 1.9 MB), the app's own transport (`dart:io`) got no answer for 10 of 10 `429`s and 20 of 20 `401`s; sent at full speed over loopback they all arrived. `403`s decided after the body is read arrived. The `401` and custom-picture `429` cases are older than stage 1. Test with a slow sender that reads the answer as the app does. Buffering should cure it: not verified.
- **Health checks stay under 2 s under picture load,** in `rehearse.sh memory` `mix` and `burst`, with 2 and with 3 workers, over several runs. Today 3 workers pass and 2 do not. Buffering does not shorten re-encoding, so passing the slow-request tests does not meet this: if it still fails, either stage 9 or requiring 3 workers is the owner's decision.

### 3. Recovery reopening

`finish-recovery` leaves the site closed. In `deploy/dastkar.sh`, `unset ALLOW_FROM` before it runs `reopen`. The drill first deletes the `ALLOW_FROM` line from the environment file, and must fail on the old code.

### 4. Backup archive check

The restore check accepts some picture archives cut short before encryption. Compute `media_tree` and `private_tree` from the archive stream and compare them with the manifest before a restore writes anything, and in `offsite.sh sign`. The backup format does not change. Tests: archives cut at a file boundary and inside a header are refused; good and empty sets pass. Rebuild the tools image on the owner's computer and on the server.

### 5a. Log limits

Unlimited logs can fill the disk and stop the database. Compose keeps 3 files of 10 MB for each of db, web, caddy, push and mail (container output only).

### 5b. Health checks and `security.log`

Jobs, backups and email can stop without anyone knowing. Built with no provider and tested against a local stand-in; the check takes no maintenance lock. The account, secret addresses (never in Git), timer and alert test wait for deployment (Stage 13.5); until then results are only logged and nobody is alerted.

- Checks: public health, containers, failed jobs, backup age, free disk, email or push rows overdue 15 minutes, and the size and growth of `security.log` (warn at 50 MB, 5 MB a day, or under 15% free disk). `offsite.sh pull` reports its growth too.
- Stalled maintenance must be detected (thresholds *proposed*): backup running 30 min; expiry running 15 min; no successful expiry outside a backup 20 min; no successful backup 26 h (tokens 26 h, picture check 8 days); web stopped with no backup running, at once; recovery pending 24 h. Quiet during a backup or recovery only within these.
- Why: a skipped job exits 0, the one unit timeout is 2 h, the lock clears only after 3 h, and a killed or rebooted backup can leave the site stopped. `offsite.sh pull` has only a connect timeout: add SSH keepalives and a time limit on the Windows task.
- Design: judge by the lock folder's age; keep the job name beside the lock, never inside it; record the last real success in a systemd `StateDirectory`; run the health check before the recovery and lock checks in `job)`, with its own short timeout; detect only, never kill a job or remove a lock.
- `security.log` is append only: never rotate, truncate or compress it, and no logrotate. Checks only read it (confirm the job account can); monitoring state is kept elsewhere. To archive it by hand: stop the app, pull, sign, verify, and join the parts in order for `list_security_actions`.
- *Proposed:* the newest audit entry older than a few minutes must have a line in the file (skip entries older than the file's first line).

### 6. Security-action limits

A stolen session can use up the owner's security actions. Limits: 10 an hour per sign-in (account and `sid`), then 30 an hour per account, stopping at the first refusal (one throttle class). Tests: a thief's 50 tries leave the owner's other session working; refreshing does not reset the count. Left over: three stolen sessions can still block the account, and verification-code requests stay per account.

### 7. Sign-in lockout

Anyone who knows an email can block its sign-in for an hour. New limits: 5 an hour and 30 a day per email and address (success clears that count, a password reset clears both), 20 an hour per email as now, stopping at the first refusal. Blocking someone then takes 4 addresses; an IPv6 block makes that cheap, so this reduces lockout rather than preventing it. Super Admin fallback: clear that email's counter from the server shell. The reset test in `test_email_flows.py` must use several addresses.

### 8. Refresh replay

A reused refresh token is refused, but its session stays alive. When a signed, unexpired refresh token of the current version, with a live session, has already been used: under the account lock delete that session and its push registration, commit, then answer 401. Logout with such a token does the same. Any other bad token is only refused.

- Only that sign-in ends. No grace period, migration or app change. Log it to the container log, not to `security.log`.
- A stale web tab then signs out every tab sharing that sign-in; a lost refresh answer still signs the user out, as today.
- Tests that change: the rotation test in `test_api.py`, logging out with the old token in `test_session_list.py`, the simultaneous refresh in `security_e2e.py`. Run `test_session_list`, `push/tests`, `rehearse.sh roles` and `rehearse.sh push`.

### 9. Threaded workers (only if stage 2's slow tests or health requirement fail)

gthread, one picture decode per process, a Caddy write timeout, and database lock and statement limits. They go together, because with threads Gunicorn's 30-second timeout no longer limits one request. This raises the cost of an attack; it does not make the server immune.

### 11. Product editor (after stage 10)

Clearing a choice is never saved, and a newly required attribute locks a live product in the editor.

- One save sends every changed field, with `null` for a cleared choice; the app then reloads the fields from the answer.
- If only attribute errors come back, the person can continue to that step with the edits unsaved. "Save draft" and "Publish" save everything.
- Retired options that a product still holds become removable entries, so the server must send their names (without this a single-choice field fails a check in debug builds; read, not run).
- Server validation does not change. Tests: clearing choices, a retired option, a newly required attribute, Continue with no changes.

### 12. Rollback safety

`migrate orders 0002` or `0004`, documented as recoverable, would now also drop every conversation (read in the code; whether another safeguard stops it first was not checked). Two new migrations that do nothing forward and refuse to reverse:

- `messaging` 0002, while any conversation exists, ordinary or custom request. It depends on `orders` 0006, so it refuses before order data is reversed.
- `dastkar` 0002, while any custom request exists, drafts included, which protects quotations, history and picture records (*unconfirmed* reading of the safeguard for custom-request conversation data). It cannot live in `customorders`: there it would also block the custom-order rollback that loses nothing, which an existing test relies on.

Safeguards:

- Developed and tested on disposable databases only. Applying them to the real database needs separate authorization, and that step includes the backup, the rehearsal on a restored copy and `migrate --plan` to confirm the order.
- Once merged, any ordinary `migrate` would apply both, so list what is pending before every real `migrate`.
- Correct `docs/artisans.md`, which still describes these rollbacks as recoverable: a real rollback means restoring a backup.
- A refused rollback may already have reversed earlier steps. So before any rollback stop the app and save the `showmigrations` output; after a refusal compare the two and keep the app stopped; run `migrate` forward, confirm that nothing is pending and no `*_kept_*` table remains, and on a server run `roles.sql` again.
- Tests: `migrate orders 0004` and `0002` are refused while a message exists.

### 13. Lists do not skip rows

"Load more" skips a row after an order is handled or a favorite removed. Counting the rows on screen is not enough: expiry, Drivers and other devices change the list too.

- Orders and custom requests ask for rows older than the last one received, sorted by newest ID (stated in the query). Favorites use a server cursor sorted by save time, then row ID, so the order is unique and the position survives that row's deletion.
- A request with both a page number and a cursor is refused. Returning from an order no longer cancels a page that is loading, and the order list's "Load more" can no longer stay disabled.
- The Driver list and My reviews need no change; chat and notifications already use cursors. Still able to skip: marketplace search, public reviews and screens with page buttons. A row that enters above your position appears after a refresh.
- Tests: change or remove a row, then load more.

### 14. Favorites and lost answers

A favorite can stop saving after a failed first load; and if the Super Admin's request on a report is lost and the reporter withdraws, the app says it was saved. Reloading favorites gets its own counter and never undoes a save. A lost answer counts as saved only if the result matches what was sent; a report closed another way shows "already closed". Tests: a reload during a save, and a lost answer on a withdrawn report.

### 15. Artisan server fixes

The old notices endpoint still shows shop order numbers to a former Artisan, and two copied applications with one business name, started at the same instant, can cause a server error.

- Without the Artisan role, the old notices endpoint returns no shop notices, marks none read and counts zero.
- When two applications with one business name start at once, pick another web address instead of failing. Existing uniqueness rules stay: shop names may repeat, only the web address is unique, and it never changes once reserved (*unconfirmed* reading: making names unique would be a new rule).
- Tests: role removal, and a forced address clash.

### 16. Product list query cost

The Artisan product list runs several queries for each product. Measure queries and time first, at 1, 25 and 100 products, with and without choice fields. If queries grow with the number of products, fix it (the project rules forbid that). Test: the same query count for 1 and 25 products, with unchanged results.

### 17. Order rows cannot be deleted

Remove `DELETE` on orders, order lines and timeline entries from the server's database role; keep `UPDATE`, which locking needs. Update `roles_e2e.py`, then run the roles rehearsal, the offsite rehearsal and the drill. This protects the deployed setup only, not the development database.

### Also due before A.6, not yet numbered

While an account waits for activation or recovery, `migrate accounts 0015` can stop halfway and lose every sign-in ([Known limitations](PROGRESS.md#known-limitations)). No fix is designed; it likely needs a migration.

### Not scheduled

Thumbnails that download full-size pictures; private pictures that can show placeholders; an upload timeout that can duplicate a picture; one catalog request per category; the documented limits of the development computer; registration revealing that an email or phone has an account; the first audit's optional improvements.

## Dependencies in short

`0 → 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8`, then `8 → 9`, `9 → 10`, `8 → 11`, `8 → 12`, and `10, 13 → 13.1`. Phases A and 13 can start at any time. Phase 14 needs the marketplace and the ordering flow. Phase 7 reviews what exists by then; later phases still add ordering, custom orders, messaging, delivery, reviews, reporting, evaluation and deployment.

## Open decisions (from DastKar.md section 12)

Media provider and limits; push provider; messaging transport (polling or WebSockets); cart rules across shops, delivery fees and cancellation; fulfillment exceptions and disputes; review editing and shop rating; area list for discovery; business model; production hosting. Ask the owner before building on any of these.
