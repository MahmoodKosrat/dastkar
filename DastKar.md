# Dastkar — Project Context

**Project name:** Dastkar (also written DastKar; Kurdish branding: دەستکار)

**Full descriptive title:** Dastkar: A Marketplace to Empower Small and Home-Based Businesses

**Project type:** Software Engineering graduation project (CSE401A/B), University of Kurdistan Hewlêr

**Product:** Multilingual mobile marketplace for local homemade and handmade products

**Initial market:** Erbil, Kurdistan Region of Iraq

**Development stack:** Flutter (Dart), Python Django, Django REST Framework (DRF), PostgreSQL

**Planned duration:** Eight months

**Context status:** 25 November 2026; role and account decisions updated 28 November 2026; the Seller role renamed Artisan on 4 December 2026; dynamic categories added (Phase 1) on 4 December 2026; Artisan applications and specialties added (Phase 2) on 5 December 2026

**Current implementation, roadmap and working rules:** [PROGRESS.md](PROGRESS.md), [ROADMAP.md](ROADMAP.md) and [CLAUDE.md](CLAUDE.md). This document holds requirements and decisions; those hold what is built and how to continue.

**Official terminology (permanent decision, 4 December 2026):** The role that earlier documents and the submitted proposal call *Seller* (or *Vendor*) is officially named **Artisan**. The official user types are Guest, Customer, Artisan, Driver, Admin and Super Admin. An Artisan is a small or home-based business owner who sells handmade, homemade, artistic or personalized products, including homemade food.

| Language | Official role name | Plural | Notes |
|---|---|---|---|
| English | Artisan | Artisans | The navigation tab for an Artisan's workspace is *Artisan Studio* |
| Kurdish Sorani | دەستکار | دەستکاران | The same word as the brand name; the role label is *دەستکار*, the workspace tab *ستۆدیۆی دەستکار* |
| Arabic | أُسْطَة | الأُسْطَوات | An intentional branding decision that reflects Dastkar's Iraqi cultural identity. It is the official role name in the interface, not only in promotion. Do not replace it with حرفي, فنان or مبدع. The workspace tab is *مشغل الأُسْطَة* |
| Backend identifier | `artisan` | | Database field `is_artisan`, admin permission `manage_artisans`, API filter `?role=artisan` |

Use these names in all future code, database values, API names, interface text, translations, tests and documentation. In Arabic sentences the word is inflected like any noun (أُسْطَة, الأُسْطَة, الأُسْطَوات, إدارة الأُسْطَوات). The words *seller* and *selling* remain only where they describe an activity in ordinary sentences, in quotations from the submitted proposal, in the description of the original starter code (section 10), and in the audit entries written before the rename. The Kurdish and Arabic wording is otherwise a draft for native-speaker review; the role names above are final.

This document consolidates the submitted graduation proposal, subsequent confirmed project decisions, earlier technical specifications, and the initial VS Code starter projects. It is descriptive project context, not a coding prompt, task list, implementation instruction, or claim that every feature already exists. Confirmed requirements, suggested technical designs, and the starter-code snapshot are distinguished throughout.

## 1. Product vision and purpose

Dastkar is a mobile marketplace that helps individual creators and small home-based businesses establish an online presence and sell products they make themselves. It is intended for people who may have the skills and resources to produce goods but cannot afford a physical retail shop or a dedicated e-commerce website.

Examples include a home baker selling cakes, an artist selling paintings, a craftsperson selling handmade jewelry, and a home business producing embroidered clothing. Each approved artisan can establish a personal storefront, showcase products, receive standard and personalized orders, communicate directly with customers, and manage delivery.

The central purpose is supporting small businesses and entrepreneurship rather than building another general retail marketplace. Customers benefit from a categorized local catalog and the ability to discover, contact, and purchase from independent creators. Dastkar is not limited to homemade food.

The initial geographical scope is Erbil. Expansion to other cities in the Kurdistan Region and eventually Iraq is a possible future development, not a requirement to launch nationally during the graduation project.

The academic deliverable is a functioning, evaluated software prototype. Increased artisan income, employment, business growth, or wider economic benefits are intended possibilities, not measured or guaranteed outcomes of this project.

## 2. Academic context and research

The submitted proposal is titled `DastKar` on its cover page. The longer descriptive title above was agreed in earlier planning. Its original technology selection was Flask, but the current confirmed backend selection is Django. Guest and Super Admin were added after the proposal was prepared. A Driver role, limited to permissions, and a limit of exactly one Super Admin account were added on 28 November 2026. These are subsequent project decisions, not wording from the submitted proposal.

### Research questions

The submitted proposal asks how a multilingual mobile marketplace can support local creators' product listings, tailored orders and customer checkout, and whether the core seller and customer workflows are sufficiently usable.

A clearer formulation discussed during planning is:

> How can a multilingual mobile marketplace be designed, developed, and evaluated to support small and home-based businesses in Erbil in selling products, managing customized orders, and facilitating customer purchases?

Secondary question: Are the core tasks sufficiently usable for potential artisans and customers?

### Evaluation methodology

The project uses iterative prototyping, covering requirements analysis, system design, implementation, integration, functional testing and user-based evaluation. Potential customers and artisans in Erbil are the target evaluation population. The proposal tentatively plans about 12–20 participants, subject to recruitment, voluntary participation and consent. Short interviews or questionnaires may inform requirements and feedback.

Evaluation measures include task completion, time on task, observed errors and satisfaction. Findings are descriptive, using counts, percentages, averages and recurring themes from feedback, rather than statistically generalizing to everyone in Erbil. ISO 9241-11:2018 and Nielsen's usability heuristics are the usability references. Functional and integration testing cover both normal workflows and failures/unauthorized access.

### Related work

- Best Buy: reference for catalog browsing, searching, shopping carts, checkout, order information and general mobile shopping interaction patterns.
- Talabat: reference for local ordering, delivery status and customer notifications. Dastkar differs in that artisans arrange deliveries themselves, and dedicated couriers and live GPS are out of scope.
- Other platforms discussed during planning: Etsy, Kashxa and Iraq Handmade. They provide relevant market context but are not the two main application comparisons selected for the submitted proposal. Dastkar's originality is not a claim that no similar marketplace exists.

Proposal references:

- Best Buy (n.d.), *Benefits of the Best Buy App*: https://www.bestbuy.com/discover-learn/benefits-of-the-best-buy-app/pcmcat1674162066016
- ISO (2018), *ISO 9241-11:2018: Usability — Definitions and concepts*: https://www.iso.org/standard/63500.html
- Nielsen, J. (1994, revised 2024), *10 Usability Heuristics for User Interface Design*: https://www.nngroup.com/articles/ten-usability-heuristics/
- Talabat (n.d.), *Welcome to Talabat Iraq*: https://iraq.talabat.com/
- Talabat (n.d.), *Frequently Asked Questions (Iraq)*: https://www.talabat.com/iraq/faq

These are the references listed in the submitted proposal, rather than newly verified market research.

### Eight-month project timeline

Month numbers are relative to the academic start date; actual calendar dates have not been confirmed. The table reflects the submitted proposal's Gantt chart.

| Activity | M1 | M2 | M3 | M4 | M5 | M6 | M7 | M8 |
|---|---|---|---|---|---|---|---|---|
| Literature review and requirements | X | X | | | | | | |
| System architecture and database design | | X | X | | | | | |
| Backend API and PostgreSQL implementation | | | X | X | X | | | |
| Flutter UI and multilingual workflows | | | X | X | X | X | | |
| Marketplace features and integration | | | | | X | X | | |
| Functional and integration testing | | | | | | X | X | |
| User evaluation and refinements | | | | | | | X | X |
| Report writing and final presentation | | | | | | | X | X |

The backend row reflects the updated Django choice instead of the Flask wording in the submitted document.

## 3. Scope at a glance

| Area | Current project scope |
|---|---|
| Marketplace | Local, creator-focused, multi-vendor mobile marketplace |
| Eligible artisans | Individuals and small home-based businesses producing their own goods; not ordinary commercial resellers |
| Buyer access | Guests can browse; authenticated customers can transact |
| Artisan access | Basic administrator-reviewed artisan approval |
| Catalog | Seven initial categories, approved artisan suggestions, product search/filter/sort |
| Media | Images and optional short product videos; reference images on custom requests |
| Orders | Standard purchases and mandatory structured custom-order requests |
| Payments | Cash on delivery and simulated online checkout |
| Fulfillment | Artisan-managed delivery and order-status tracking |
| Communication | In-app messages and mandatory public artisan contact numbers |
| Trust | Purchase-verified reviews, reports and administrative moderation |
| Convenience | Favorite products and shops, in-app and push notifications |
| Languages | Kurdish (Sorani), Arabic and English |
| Administration | Admin and Super Admin; final interface platform undecided |

### Explicit exclusions from version 1

- Real financial transactions or live payment gateway integration.
- A delivery-driver system: driver delivery workflows, courier dispatch services, or live GPS driver tracking. (A Driver role exists for permissions only.) In-house Driver delivery was added to the scope on 14 December 2026 ([delivery decisions](#delivery-decisions-approved-14-december-2026)); courier services and live GPS stay excluded.
- Document uploads (including PDFs and identity documents).
- General commercial reselling as an artisan business model.
- Automatic verification of food hygiene or product safety.
- A nationwide commercial release or long-term economic-impact study.

Food safety, applicable legal requirements, artisan responsibility and consumer disclosure remain considerations before a real commercial launch. Basic artisan approval is not a certificate of identity, food safety, product quality or regulatory compliance.

## 4. User roles and access model

Dastkar has six actors. The first three established in the proposal are Customer, Seller and Admin; the proposal's Seller is now named Artisan (see the official terminology above). Guest, Super Admin and Driver are later confirmed additions. The following specific permission boundaries were developed in subsequent design discussions and are the planned model, not proof of current functionality.

### Guest

An unauthenticated visitor who can browse public categories, search/filter/sort published products, view public product details and approved shop profiles, see the publicly disclosed artisan contact number, and access registration/login. A guest has no stored account role and cannot order, save favorites, send messages, submit authenticated reports or write reviews.

### Customer (Buyer)

An authenticated marketplace user with access to public browsing, account management, favorite products and shops, standard checkout, custom-order requests, quotation acceptance, personal order history and tracking, in-app messaging, notifications, eligible reviews and reporting. Customers can apply to become artisans.

### Artisan (Vendor)

An approved independent creator or home-based business. Artisan capabilities include applying for approval, managing the artisan's own shop, maintaining public contact information, creating/editing/removing product listings and media, proposing categories, managing incoming orders, responding to custom requests, issuing quotations, communicating with customers, arranging delivery and updating statuses, and receiving notifications. Pending or rejected applicants cannot operate as approved artisans.

The preferred account model from the technical discussions is one marketplace account that can hold both Customer and approved Artisan capabilities. A separate customer account is not necessary to become an artisan. Artisans retain normal customer capabilities when buying from other shops. This is a recommended model rather than a separately confirmed business rule.

### Driver

A role that an Admin assigns to an ordinary marketplace account, which keeps its Customer abilities and may also be an Artisan. Public registration cannot grant it, and staff accounts cannot hold it. Version 1 establishes only the role and its backend permission check. What drivers can do with deliveries is not defined; artisans still arrange deliveries.

Phase 11 defines Driver delivery: see the [delivery decisions](#delivery-decisions-approved-14-december-2026) of 14 December 2026.

### Admin (Administrator)

A privileged platform moderator. Responsibilities include reviewing artisan applications, approving/rejecting artisans, managing categories and category suggestions, moderating products and reviews, reviewing user reports and complaints, managing or suspending ordinary accounts, and inspecting orders for support/moderation. Admin cannot grant staff privileges or change Super Admin accounts. General monitoring does not automatically authorize arbitrary changes to customer orders or access to private messages.

### Super Admin (Super Administrator)

Highest privileged system administrator. The planned responsibilities include all Admin moderation functions, creating/managing Admin accounts, assigning/revoking administrative permissions, monitoring administrative activity, audit-log access, system-wide statistics and global application settings. Public registration does not offer staff or Super Admin roles. The first Super Admin is created through trusted system setup; Django's existing superuser mechanism is used in the starter.

**Confirmed rules (28 November 2026):** Dastkar has only one Super Admin account.

- It is created only from the Django server terminal, and a second one cannot be created. The limit is enforced by both the backend and the database.
- The API cannot delete, suspend, deactivate or demote it, and Admins cannot manage or change it.
- The Super Admin creates, edits, suspends and deletes regular Admin accounts.
- A forgotten password is reset with a command run on the server (`manage.py recover_superadmin`).

### Permission matrix (planned)

| Capability | Guest | Customer | Artisan* | Driver† | Admin | Super Admin |
|---|---|---|---|---|---|---|
| Public catalog and shop browsing | Yes | Yes | Yes | Yes | Yes | Yes |
| Account registration/login | Yes | Yes | Yes | Yes | Staff login | Staff login |
| Purchase products and request custom orders | No | Yes | Yes* | Yes | No | No |
| Favorite products and shops | No | Yes | Yes* | Yes | No | No |
| Review own delivered purchases | No | Yes | Yes* | Yes | No | No |
| Apply to become artisan | No | Yes | Already approved | Yes | No | No |
| Manage own shop and products | No | No | Yes | No | No (moderation only) | No (moderation only) |
| Suggest categories | No | No | Yes | No | Reviews suggestions | Reviews suggestions |
| Manage own incoming orders | No | No | Yes | No | Inspect | Inspect |
| Messaging | No | Own conversations | Own conversations | Own conversations | Not routine access | Not routine access |
| Submit reports | No | Yes | Yes | Yes | Handles reports | Handles reports |
| Approve artisans/manage categories | No | No | No | No | Yes | Yes |
| Moderate listings/reviews/accounts | No | No | No | No | Yes | Yes |
| Manage Admin accounts/permissions | No | No | No | No | No | Yes |
| Change the Super Admin account through the API | No | No | No | No | No | No |
| Audit logs/global settings/statistics | No | No | No | No | Not assumed | Yes |
| Assign or remove the Driver role | No | No | No | No | Yes | Yes |

*Artisan customer capabilities reflect the preferred shared-account model. All personal resources are ownership- or participation-scoped; roles alone do not grant access to other users' private records.

†A Driver who is also an Artisan has both columns. Admin abilities over ordinary accounts, artisans and drivers depend on the permissions a Super Admin grants.

## 5. Functional requirements and business workflows

### 5.1 Accounts, authentication and artisan approval

Registration, login, logout and personal account management are core functions. Public registration is for ordinary marketplace accounts. Artisan registration/application includes name, contact phone number, location/area and shop details. Basic verification is performed by an administrator; identity-document upload was explicitly removed from scope. An artisan application has a pending state until an administrator reviews it. Approval/rejection and decision feedback are part of the planned flow.

The artisan's contact phone number is mandatory and publicly displayed on the shop profile. During artisan registration, the application clearly discloses the public visibility of this number and obtains explicit acknowledgement. A dedicated business contact number is encouraged. Private customer contact data, account details and delivery addresses are not public. Public artisan area is distinct from a private residential address. Phone OTP verification is not a confirmed requirement.

### 5.2 Artisan shops and product catalog

An approved artisan can establish a personal storefront with shop name, bio/description, location, mandatory public phone number, and product listings. Product information includes title, description, price, category, media and availability. Artisans manage their own listings and can add, edit or remove them. Public discovery shows eligible published products from approved shops.

The seven originally agreed categories are:

1. Homemade Food — cakes, pastries, bread, cookies and traditional food.
2. Art and Paintings — paintings, drawings and portraits.
3. Handmade Crafts — pottery, candles, crochet and decorations.
4. Accessories and Jewelry — handmade jewelry, bracelets and bags.
5. Clothing and Embroidery — handmade clothing and traditional embroidery.
6. Personalized Gifts — custom gifts and gift boxes.
7. Other Handmade Products — additional eligible products not covered above.

Since Phase 1 these are data, not code: a two-level taxonomy (category and subcategory, with Kurdish Sorani and Arabic names) managed by the Super Admin, and the `seed_catalog` command creates the seven categories with 37 subcategories ([docs/catalog.md](docs/catalog.md)). Artisans will later pick their approved specialties from it.

The submitted proposal uses slightly different category wording (including cosmetics in one combined label); the list above is the earlier explicitly confirmed category set. Exact catalog labels and subcategories can evolve. Artisan eligibility remains tied to original/home-produced goods.

Artisans can suggest a new category when the existing categories do not fit their products. The suggested workflow includes a proposed name, reason and pending review. An administrator can approve or reject the suggestion. Artisans cannot create unrestricted public categories themselves.

**Owner's decision (24 December 2026):** approving a suggestion creates no category; a category manager creates it as a separate action. A rejection needs a reason. An Artisan whose selling is restricted may still suggest ([docs/catalog.md](docs/catalog.md#category-suggestions)).

### 5.3 Media

Artisans can upload product images and optionally short videos to show the product, its details or the craft process. Customers can upload reference images for customized orders. Documents are not supported. File size, count, duration, supported formats, compression and storage service are still design decisions. Custom-order images are private to relevant authorized users; product media is publicly visible when the listing is published.

### 5.4 Discovery and favorites

The catalog supports keyword search by product name/description and filtering by category, price range, artisan location and rating. Sorting includes newest listings, price and ratings. Location discovery initially concerns areas within Erbil; live location/GPS is not required for this function. The exact area taxonomy and distance-based searching have not been finalized.

Customers can save and remove individual products and shops. Favorites are account-specific and accessible from a dedicated section. This is bookmarking, not a confirmed social following or feed feature.

### 5.5 Standard orders and checkout

Customers select eligible products and quantities, provide delivery information, select a payment method, and confirm an order. They can view their own order details and status. Artisans receive incoming orders and manage fulfillment. Product availability, price, total and artisan approval are validated by the backend. Purchase totals are calculated server-side, with a snapshot of purchased price to preserve historical order amounts.

Cash on delivery and simulated online payment are the only confirmed version-1 payment methods. The current starter uses single-product checkout. A single-shop cart with multiple items is a suggested expansion; multi-shop basket and order splitting are undecided. Cart and inventory rules, delivery charges, taxes, minimum quantities, cancellation and refund policies are not finalized.

### 5.6 Customized orders (mandatory request form)

The custom-order feature is a core differentiator. A customer requesting a personalized cake, painting, handmade garment or gift submits a dedicated structured form. In-app messaging alone cannot replace this mandatory form.

Planned form information: description of requested product, quantity, preferred completion/delivery date, additional instructions, and optional reference images. The artisan reviews the request and can accept/reject it or propose a quotation with a price and completion date. Buyer and artisan can communicate through chat to clarify or adjust details. The buyer explicitly agrees to the proposed details before the request is converted into a confirmed order. A quote cannot produce duplicate orders. Request/quotation states are separate from delivery and payment states. Exact state codes, quote revision and expiry policy remain technical design choices.

**Confirmed decisions for custom orders (owner, 10 December 2026; previously "technical design choices").** The request has an optional whole-IQD budget and up to 5 private reference pictures; a request lives 14 days; a quotation is valid 3 days by default and 14 at most, never beyond its request, with at most 5 versions; quantity is fixed after submission and a request has one custom line; closed and vacation shops take no new requests but may quote and convert existing eligible ones, while restrictions, suspension and lost authorization still block; an accepted cash quotation creates a confirmed order and a simulated one confirms when its payment succeeds; a Customer can cancel pending orders only; the Super Admin sees requests read-only, without the private pictures; no deposits, partial payments or messaging in Phase 9 (messaging was implemented afterwards, in Phase 10). Architecture: [docs/artisans.md](docs/artisans.md#custom-orders-foundation-phase-92).

### 5.7 Payment system

Cash on delivery (COD): payment is arranged at delivery. No real electronic funds are transferred by Dastkar in the prototype.

Simulated online payment: demonstrates electronic checkout, clearly labeled as a simulation. It does not collect real card details, bank credentials or perform actual payment transactions. Payment status is conceptually separate from fulfillment status. The current starter records the payment method only; a complete simulated-payment workflow is still part of the target scope.

Potential future integrations include First Iraqi Bank (FIB) and FastPay, subject to provider API availability, access, approval and applicable commercial/legal requirements. Neither integration is included in the initial prototype.

### 5.8 Delivery and tracking

Artisans are responsible for arranging delivery rather than a dedicated driver system. They update order status, and customers can view those updates. The Driver role does not change this in version 1.

From Phase 11 the shop may instead offer a delivery to a Driver ([delivery decisions](#delivery-decisions-approved-14-december-2026)).

| Order status code | Display meaning |
|---|---|
| `pending` | Order placed, awaiting artisan action |
| `confirmed` | Artisan has confirmed the order |
| `preparing` | Product is being prepared |
| `out_for_delivery` | Product is on its way |
| `delivered` | Product has been delivered |

This is the agreed core progression. Artisan ownership and valid transitions are enforced server-side. The initial proposal does not define cancellation, failed delivery or dispute transitions; these are unresolved design matters. A historical timeline of status events is a suggested data-model improvement. In the initial proposal customer pickup was considered but not selected as a confirmed initial delivery method. **Later decision:** Phase 8 implemented delivery and optional pickup, with a `ready_for_pickup` status ([Ordering decisions](#ordering-decisions-approved-7-december-2026)). Tracking is status-based, not GPS-based.

### 5.9 Customer–artisan communication

In-app messaging is available for product inquiries, standard-order questions and custom-order clarification. Conversation participants have access to their own messages; unrelated users do not. The planned interface includes conversation history, timestamps and unread indicators. Real-time delivery via WebSockets versus polling is not decided.

All approved artisans also display their mandatory public contact phone number with prior explicit disclosure and acknowledgement. Customers can call the artisan directly (a tap-to-call control is a proposed UI convenience). An external phone call does not replace the mandatory custom-order form.

### 5.10 Ratings, reviews and reports

Only buyers whose purchased orders have reached `delivered` status are eligible to review the purchased product. Reviews support a one-to-five-star rating and written feedback. The eligibility condition is checked by the backend, not just by the mobile UI. One review per eligible order item is a suggested rule. Product rating aggregates support discovery and filtering. A separate shop-rating aggregation policy is not finalized. **Later decisions (15 December 2026):** see [Review decisions](#review-decisions-approved-15-december-2026); they replace "suggested" and "not finalized" above.

Customers and artisans can report suspicious or inappropriate products, artisans and reviews for administrative evaluation. The proposed report includes target, reason and review state; moderators may remove misleading listings or inappropriate reviews and suspend ordinary accounts when appropriate. Reports are not publicly exposed. Moderation decisions and any account restrictions are separate from review eligibility and fulfillment states.

### 5.11 Notifications

Both in-app notifications and mobile push notifications are confirmed. In-app notification history persists within Dastkar. Push alerts depend on device connectivity and notification permissions. Relevant events include incoming orders, order-status changes, new messages, custom-order requests or quotations, and artisan-approval decisions. The provider and exact delivery implementation are undecided.

### 5.12 Administrative management

Administrative functions include artisan application review, category management, evaluation of suggested categories, moderation of products/reviews, handling reports, and ordinary account management. Super Admin adds administrator account/permission management and the proposed audit, statistics and global-settings capabilities.

The final administrative interface (mobile Flutter, separate web dashboard, Django admin or another arrangement) was explicitly deferred. The starter's browser-based Django admin is a provisional development interface, not a confirmed final design.

## 6. Localization, user experience and accessibility

Dastkar supports Kurdish (Sorani), Arabic and English. Kurdish and Arabic are right-to-left (RTL); English is left-to-right (LTR). Users select their preferred language. The planned localization covers navigation, buttons, labels, forms, statuses, feedback and validation messages. Artisan-written descriptions and messages are not automatically translated unless a separate feature is later specified. The starter does not yet implement the full translation system.

The intended UI is simple and beginner-friendly, especially for home-based artisans with little e-commerce experience. Product photos are a central visual element. Readable typography, Arabic/Sorani glyph coverage, responsive layout, accessible interaction targets, contrast, and meaningful loading/error/empty states are relevant usability considerations. Figma was discussed but is optional; design can be carried out directly in Flutter. No final color palette, design system, logo or visual identity has been approved.

### Planned screen inventory (conceptual, not a fixed navigation design)

| Area | Screens/views |
|---|---|
| Public | Home/catalog, categories, search/filter/sort results, product details, shop profile, language selection |
| Account | Login, registration, profile/account settings, artisan application and application status |
| Customer | Favorites, checkout, order history/detail/tracking, custom request form and request/quote detail, chat, notifications, review/report forms |
| Artisan | Artisan workspace, shop profile editing, product listing/editor, image/video uploads, incoming order details/status actions, custom requests/quotation screens, category suggestions, chat, notifications |
| Admin | Artisan application queue/detail, category and suggestion management, product/review/account moderation, reports, order inspection |
| Super Admin | Admin functions plus staff account/permission management, audit history, global settings, system statistics |

The exact screen names, bottom tabs, router, dashboard layout and staff UI platform are not final. A customer who becomes an artisan can access the artisan workspace without necessarily losing customer features, consistent with the preferred shared-account design.

## 7. Current technology and architecture

| Component | Selection/status |
|---|---|
| Mobile frontend | Flutter using Dart (confirmed) |
| Target devices | Android and iOS; actual iOS testing depends on available Apple tools/hardware |
| Backend | Python Django (confirmed replacement for Flask) |
| REST API | Django REST Framework (adopted in starter) |
| Production-target database | PostgreSQL (confirmed) |
| Development database | PostgreSQL 17 in Docker (the original starter used SQLite) |
| Data exchange | HTTP/JSON; multipart media uploads are a proposed convention |
| Authorization | Role-based permissions plus object-level ownership/participation checks |
| Development environment | VS Code; Flutter SDK, Android SDK/emulator, Python environment, Git; Xcode/macOS if iOS builds needed |
| External services | No confirmed production hosting, storage, push, messaging or payment provider |

Conceptual architecture:

```text
Flutter mobile application (Guest / Customer / Artisan)
                  |
                  | HTTP REST API / JSON
                  v
Django + Django REST Framework <--- Admin/Super Admin interface (TBD)
                  |
                  | Django ORM
                  v
              PostgreSQL

Potential supporting services: media storage and push notifications (TBD).
```

Django is the authority for authentication, permissions, product/order validation, business rules and persistent data. Flutter presents the role-appropriate experience and communicates with the API. Sensitive configuration is stored outside source code. The project does not require a microservice architecture.

### Proposed backend domain organization

Earlier specifications suggested modules for accounts/authentication, shops, catalog/media/favorites, orders/custom requests/quotations, messaging, reviews, notifications and moderation. This modular separation is a design suggestion. The actual starter currently uses a single `market` Django app.

### Proposed Flutter domain organization

Earlier specifications suggested feature areas for authentication, catalog, shops, favorites, cart/checkout, orders, custom orders, messaging, reviews/reports, notifications, artisan management, optional administration, and shared API/auth/localization components. This is conceptual architecture; a state-management framework, routing package and final folder structure have not been selected.

## 8. Conceptual data model (target, not existing database schema)

The following entities describe the intended business domain. Specific table names, columns, primary keys and relationships are preliminary technical designs except where established by the starter.

| Entity | Main information / relationships |
|---|---|
| User | Account identifier, name, password hash, preferred language, active state and permissions |
| ArtisanApplication | Applicant, shop details, contact phone, area, public-phone acknowledgement, decision/reviewer |
| Shop | Owner, name, bio, public business contact number, public location, approval/publication state |
| Category | Slug, names and descriptions in three languages, picture, icon, order, active and archived state (built) |
| Subcategory | Same fields, belongs to one category (built) |
| CategorySuggestion | Artisan, proposed name, reason, review state, reviewer |
| Product | Shop, category, title, description, price (IQD), availability, publication state, timestamps |
| ProductMedia | Product, image/video type, file reference, display order |
| FavoriteProduct | Customer-to-product association |
| FavoriteShop | Customer-to-shop association |
| Order | Customer, shop, delivery address, totals, fulfillment state, payment method/status |
| OrderItem | Order, product reference, quantity, purchase-time title/price snapshot |
| OrderStatusEvent | Order, prior/new state, actor, timestamp |
| CustomRequest | Buyer, artisan/shop, description, quantity, requested date, optional instructions/reference images, state |
| Quote | Custom request, proposed price, completion date, terms, state |
| Conversation | Participating accounts, optional related order/request |
| Message | Conversation, sender, content, timestamp, read state |
| Review | Customer, eligible delivered purchase/item, product, rating, feedback, moderation state |
| Report | Reporter, target, reason, handling state and moderator |
| Notification | Recipient, event type, related resource, read state, timestamp |
| DeviceToken | Account and device push registration |
| AuditLog | Administrative actor, action, target and timestamp |
| SystemSetting | Global application settings (proposed Super Admin capability) |

Prices are in Iraqi dinars (IQD). Exact integer or decimal money storage is preferred over floating-point values. Ownership relationships, uniqueness of favorites, review eligibility, approved-artisan publishing restrictions, and transaction integrity are relevant database/API constraints. Administrative account deletion is a soft delete: the record and its history are kept, access and roles are removed, and the email and phone stay reserved. Personal-data erasure, archival and retention policies have not been finalized.

## 9. API and security context

The intended client/server interface is a REST API serving JSON, with authenticated access for private resources. Public catalog endpoints do not require an account. The final API versioning scheme, exact endpoint names, pagination, response/error schema, token lifecycle and transport for real-time messaging remain subject to design. Earlier requirements files proposed `/api/v1/` and token refresh; these are not the current starter contract.

Planned API resource groups include authentication/profile, artisan applications, shops, products/categories/media, favorites, orders/statuses, simulated payments, custom requests/quotes, conversations/messages, reviews, reports, notifications/device registration, moderation and Super Admin management.

The security model includes server-enforced role and object-level authorization, password hashing through Django, input validation, protection against unauthorized access and unsafe uploads, private delivery/contact information, and explicit consent for public artisan phone visibility. Admin actions are distinct from ordinary marketplace activity. Credentials, database secrets and production configuration are not embedded in the client. HTTPS, secure token handling, upload validation, request throttling and auditability are relevant production requirements; the starter is not a security-audited or production-hardened system.

## 10. Existing VS Code starter snapshot

This section describes the previously generated starter archives, `dastkar_backend.zip` and `dastkar_frontend.zip`, at the time of their creation, and keeps their original *Seller* wording (`seller/...` routes, the `seller` role code). Those names are historical: the current project uses Artisan. It is not a guarantee that a local repository still matches these files. Both starters are partial implementations. Django runtime and Flutter compilation were not verified in the generation environment; Python syntax was checked. No claim of successful end-to-end testing is made.

### Backend starter

```text
dastkar_backend/
  manage.py
  requirements.txt
  .env.example
  README.md
  REQUIREMENTS_SPEC.md
  dastkar/
    settings.py
    urls.py
    wsgi.py
  market/
    models.py
    api.py
    admin.py
    migrations/
    management/commands/seed_categories.py
  .vscode/launch.json
```

Dependencies in the starter: Django `>=5.2,<5.3`, DRF `>=3.16,<3.17`, psycopg binary `>=3.2,<4`, and python-dotenv `>=1.0,<2`. The existing models are `User` (custom AbstractUser), `Shop`, `Category`, `Product`, and `Order`. A shop has a single owner, a consent flag and an approval flag; seller approval currently operates through the Shop record instead of a separate SellerApplication entity. A Product has one category, integer IQD price and a published flag. An Order references a single product and snapshots its unit price. Django staff/superuser permissions provide provisional administration. The starter uses DRF's ordinary token authentication, not JWT or refresh tokens.

Current starter API routes (relative to `/api/`):

| Method | Route | Function |
|---|---|---|
| POST | `auth/register/` | Username/password registration |
| POST | `auth/login/` | Username/password login |
| GET | `auth/me/` | Current identity, roles, shop status |
| POST | `auth/logout/` | Token invalidation |
| GET | `categories/` | Public category list |
| GET | `products/` | Published approved-shop products and basic filtering |
| POST | `seller/apply/` | Submit shop details and required public-phone consent |
| GET, POST | `seller/products/` | Own product list/create for approved seller |
| GET, PATCH, PUT, DELETE | `seller/products/<id>/` | Own product detail/update; DELETE unpublishes |
| GET, POST | `orders/` | Own purchase history and single-product order creation |
| GET | `seller/orders/` | Incoming orders for own approved shop |
| POST | `seller/orders/<id>/status/` | Advance to next valid delivery status |

The Django admin is at `/admin/`, outside `/api/`. The current authentication response is `{token, user}`; identity contains `id`, `username`, `roles`, and `shop_status`. Authenticated requests use `Authorization: Token <token>`. Public catalog query parameters in the starter are `q`, `category`, `area`, `min_price`, `max_price`, and `sort` (`price`, `-price`, or default newest). Rating filtering is not present. Product responses include `shop_name`, `shop_phone` and `area`. The order-creation payload includes product ID, quantity, address and `payment_method`; server sets unit price/status and calculates total. Existing role codes are `customer`, `seller`, `admin` and `super_admin`; anonymous Guest is not stored. The starter does not represent all proposed permissions, workflows or final API resources.

### Flutter starter

```text
dastkar_frontend/
  pubspec.yaml
  lib/
    main.dart
    api.dart
  setup_android.py
  README.md
  REQUIREMENTS_SPEC.md
  .vscode/launch.json
```

Starter dependencies include Flutter SDK, Dart `>=3.5.0 <4.0.0`, `http ^1.2.2`, and `flutter_secure_storage ^9.2.4`. The API client uses JSON and DRF token authentication; the token is stored using Flutter secure storage. The default development API URL is `http://10.0.2.2:8000/api` for an Android emulator, with an `API_URL` Dart environment override. Native Android/iOS project scaffolding was not generated in the original environment and is described in the starter README. The provisional staff interface is browser-based Django admin, not Flutter staff screens.

### Implementation coverage at starter creation

| Feature | Backend starter | Flutter starter |
|---|---|---|
| Registration/login/logout | Basic | Basic |
| Guest catalog | Basic | Basic |
| Seller application and approval | Basic approval/consent through Shop + Django admin | Application and profile status |
| Five-role model | Basic anonymous/customer/seller/staff/superuser mapping | Marketplace roles; staff use browser admin |
| Seven categories | Seed command and list | Catalog category display/filter |
| Product management | Own product list/create/update/unpublish | Basic product creation; full editing absent |
| Search/filter/sort | Keyword, category, area, price, price/newest sorting | Basic keyword/category search |
| Standard orders | Single-product checkout, price snapshot, next-status progression | Basic checkout/order list/status progression |
| Payment | Method recorded only | COD/simulation choice only |
| Product images/videos | Not implemented | Not implemented |
| Structured custom requests/quotes | Not implemented | Not implemented |
| Messaging | Not implemented | Not implemented |
| Favorites | Not implemented | Not implemented |
| Ratings and reviews | Not implemented | Not implemented |
| Category suggestions/report workflows | Not implemented | Not implemented |
| In-app/push notifications | Not implemented | Not implemented |
| Three-language UI | Language field only | Not implemented |
| Audit/staff statistics/settings | Not implemented | Not implemented |
| PostgreSQL | Optional environment configuration | Not directly accessed |

The original starter uses SQLite for local convenience, whereas PostgreSQL is the selected final database. The earlier requirements documents describe the larger target project, not the exact starter schema or routes. They contain suggested future APIs that do not yet exist.

## 11. Non-functional requirements and testing

- **Usability:** Simple product discovery, checkout, custom requests and artisan operations; language choice and RTL/LTR behavior; understandable errors and feedback.
- **Security/privacy:** Role-based access and ownership checks, safe authentication, protection of private data, explicit public-phone disclosure, appropriate upload and input validation, and restricted staff permissions.
- **Reliability:** Valid order transitions, consistent data, authoritative totals, prevention of duplicate order creation, error recovery and meaningful status information.
- **Maintainability:** Modular Flutter and Django code, relational data model, documented API behavior, reproducible environments and version control.
- **Extensibility:** Support for future geographical expansion, additional categories and possible payment-service integration without treating those integrations as implemented.
- **Performance/accessibility:** Practical mobile responsiveness, reasonable media handling, accessible controls, readable layouts and pagination where useful. No numeric service-level targets have been confirmed.

Testing covers authentication, guest access restrictions, artisan approval and public phone consent, cross-account ownership boundaries, category management, product listing/media, search and filters, standard and custom checkout, quote acceptance, status updates, messaging privacy, favorites, review eligibility, reporting and moderation, staff privilege boundaries, notification behavior and localization. Negative cases include missing custom-order fields, invalid inputs, expired sessions, unauthorized requests, invalid status transitions and unavailable products. Planned evaluation also includes representative customer and artisan tasks with potential users in Erbil. The prototype uses simulated payments and test records during evaluation.

Hardware context from the submitted proposal: Intel Core i7 11th-generation development laptop, 16 GB RAM, 512 GB storage; Android device or emulator, and macOS/Xcode plus an iOS device or simulator where available for iOS testing.

## 12. Open decisions and future enhancements

| Topic | Current status |
|---|---|
| Admin/Super Admin interface | Final mobile versus web choice deferred; starter Django admin provisional |
| Account and staff design | Shared customer/artisan account preferred; detailed staff groups and permission policy not finalized |
| Authentication | JWT implemented (see section 13). **Decided 23 December 2026:** password reset by email, disabled until email delivery and verification exist; Customers (Artisans and Drivers included) edit their name, email and phone, with the current password for the sensitive changes, and past order and delivery information stays as it was; Admins change only their own password; the Super Admin restrictions stand; after a password change the current device stays signed in and every other session ends; a list of signed-in devices belongs to Phase A. The backend part (Stage A.2) was approved the same day, with the choices listed in [PROGRESS.md](PROGRESS.md). **Email verification (approved 23 December 2026):** codes by email; only a verified address can reset a password; Admins set no password for the accounts they make (the holder activates by email); only the owner recovers an account, on the server, after two kinds of identity check and a 72-hour hold that starts only when the mail server takes the warning to the address last verified (an account that never verified one has nobody to warn: the hold runs from the request; there is no override); one client network may ask "forgot password" for one address 3 times an hour and 5 times a day, of the address's 10 a day, and no new request ends a code already sent; no real email provider until deployment. **App (approved 23 December 2026):** an unfinished reset is kept in secure storage for 15 minutes, never a code or a password; verification is in Profile only; the recovery warning stays, on every signed-in page and without getting in a dialog's way, until the recovery is resolved; no message promises that an email will arrive; no support contact is invented, one is configured before the pilot release. **Sessions (approved 23 December 2026):** one record per sign-in; everyone signs in again once when it first runs; ending one of your other sessions takes the current password; a device is named by its platform and two times only (no address, location, browser string or model); the Super Admin may see their sessions but not end them; no audit entry for ending one. Phone verification: undecided |
| Media | Images and short videos confirmed; provider, limits, processing and storage policy undecided |
| Notifications | In-app built (Phase 10); push uses Firebase Cloud Messaging on the free plan (22 December 2026): built in the backend and the Android app, not yet tried with Firebase |
| Messaging | In-app confirmed; WebSockets, polling, read receipts and retention details undecided |
| Checkout | Standard and custom orders confirmed; final cart/multi-shop, inventory, delivery fee and COD settlement policy undecided |
| Fulfillment exceptions | Cancellation, rejection after confirmation and dispute policy undecided; failed Driver delivery is decided (delivery decisions below) |
| Driver role | Delivery decisions approved 14 December 2026; backend foundation (11.2) done, offers and assignment (11.3) done, fulfilment (11.4) done, screens (11.5) done, integration review (11.6) done; Phase 11 complete and approved 15 December 2026 |
| Reviews | Delivered-purchase eligibility confirmed. **Decided 15 December 2026** ([review decisions](#review-decisions-approved-15-december-2026)): one review per Customer and product, renewable editing, query-based ratings, anonymous "Verified buyer"; separate shop ratings and Artisan replies deferred |
| Discovery | Area filtering confirmed; exact area catalog and proximity logic undecided |
| Business model | Goal is low barriers for creators; no final commission, subscription or promotion model selected |
| UI | Beginner-friendly multilingual UI confirmed; exact branding, navigation, state management and design system undecided |
| Infrastructure | Production hosting, database deployment, media service and API contract details undecided |
| Future payments | FIB/FastPay possible; real integration explicitly outside initial prototype |
| Future expansion | Other Kurdistan and Iraqi cities possible; Erbil remains initial scope |
| Food safety/commercial release | No automatic hygiene verification; actual legal, artisan and consumer-protection policies require separate consideration before launch |
| Academic calendar | Eight-month duration confirmed; exact dates pending university schedule |

## 13. Implemented architecture and decisions (4 December 2026)

Confirmed by the owner through the approved phases. Details: [PROGRESS.md](PROGRESS.md) and the linked documents.

- **Backend:** Django apps under `/api/` (no version prefix): `accounts` first, then `catalog`, `artisans`, `marketplace`, `orders`, `customorders`, `messaging` and `notifications` as their phases were approved. Errors are `{"error": {"code", "message", "fields"?, "codes"?}}`; the app translates by `code`. Pagination 25 per page, at most 100.
- **Authentication:** JWT, 15-minute access token, 7-day refresh token that rotates and is blacklisted after use; a password change invalidates older access tokens; scoped rate limits on register, login and refresh.
- **Accounts:** email login, E.164 phone numbers (Iraqi `07...` input is converted), unique email and phone, preferred language `ckb`, `ar` or `en`. Registration only creates Customers.
- **Roles** are derived from flags (`is_artisan`, `is_driver`, `is_staff`, `is_superuser`); there is no role table. Admin permissions are Django permissions: `manage_users`, `manage_artisans`, `manage_drivers`. Staff accounts cannot be Artisans or Drivers. The server enforces everything; the app only hides controls.
- **Super Admin:** exactly one, enforced by a unique constraint and database triggers; created only on the server; password reset with `manage.py recover_superadmin`.
- **Deletion** is soft; the record and history stay and the email and phone remain reserved. The audit log records role, status and permission changes in the same transaction; entries written before the Seller rename keep the old names.
- **Flutter:** `ChangeNotifier` state, `Navigator`, a typed API client, secure token storage, all text in one `T` enum in three languages, Vazirmatn, Fraunces and Noto Naskh Arabic fonts, Western digits, right-to-left for Kurdish and Arabic. Administration is inside the Flutter app for now (the final choice remains open in section 12).
- **Categories (Phase 1):** app `catalog`. Two levels only; records are archived, never deleted; slugs and parents never change; a record is public only when it and its parent are active and not archived. Managed with the new admin permission `manage_categories` (Super Admin always, an Admin only when granted); changes go to the audit log, which now also holds entries about catalog objects. Public read API at `/api/catalog/` with `?lang=`. Pictures are checked by content, decoded and written again without metadata (JPEG, PNG, WebP, size and dimension limits; shared code for later Artisan and product pictures). `seed_catalog` identifies records by slug. Kurdish and Arabic names are drafts for review.
- **Artisan applications (Phase 2):** app `artisans` ([docs/artisans.md](docs/artisans.md)). Public registration still creates Customers; the app offers Customer or Artisan at sign-up and Artisans continue to an application. An application (draft, pending, changes requested, approved, rejected, withdrawn) is reviewed by the Super Admin or an Admin with `manage_artisans`, who decide each requested specialty (subcategories are authoritative). Approval creates the `BusinessProfile` and `ApprovedSpecialty` rows and sets `is_artisan` through the account service, in one transaction. The Artisan role, the profile, approved specialties and publishing eligibility are four different things; the product phase must use `publishing_eligibility`. The public business phone needs consent (version and time stored); consent and terms texts are drafts. Portfolio pictures are private and re-encoded without metadata. Applicants get in-app decision notices only. Rejected and withdrawn applications stay in the history; a new application may reuse earlier business details but never decisions or consent. Reviewers can restrict and restore an Artisan's selling (mandatory reason, audit entry, in-app notice) without suspending the account; restoring does not bypass eligibility. The wizard never silently drops typed information. Backups must include `media/` and `private_media/` as well as the database.
- **Artisan shops (Phase 3):** the approved `BusinessProfile` is the shop. Public shops (`/api/shops/`) list only eligible Artisans: restricted, suspended, deleted and role-less accounts and shops without an available approved specialty are hidden; closed and vacation shops stay visible with a message and a restriction can never be overridden by the Artisan. Public data excludes the account email and personal phone, notes and private pictures; the exact address is public only after an explicit confirmation, and a changed public phone needs a new acknowledgement. Public pictures are separate re-encoded files in `media/shops/`; application pictures are published only as confirmed copies. Working hours use `Asia/Baghdad`; policies are the Artisan's own, not platform terms. `shop.can_accept_orders` is the check for the ordering phase.
- **Products (Phase 4):** a product belongs to the shop and to one subcategory (the category derives from it) and can only be created and edited while the Artisan is eligible for that exact subcategory (`publishing_eligibility`); an approved subcategory never authorizes its siblings or its category. Lifecycle: draft, published, hidden, archived, removed (by the Super Admin, with a reason); no hard delete, no individual approval queue. Prices are whole IQD; the effective price is computed by the server. Public visibility is a single predicate (published, public shop, the exact subcategory approved, subcategory and category active and unarchived) used for lists, details and pictures. Category-specific fields are attribute definitions managed by the Super Admin, inherited from category to subcategory, typed and validated, never deleted, with conservative rules once products hold values. Product pictures are protected files served only by the API. Product videos are deferred, still required. Attribute management and product moderation are Super Admin only.
- **Official role terminology** is in the table near the top of this document. The Arabic Artisan Studio tab is مشغل الأُسْطَة.

### Ordering decisions (approved 7 December 2026)

Approved by the owner for Phase 8; where they differ from sections 5.5, 5.8 or 12, these apply. Built in stages: the inventory foundation, addresses, cart, checkout, simulated payment, expiry, Customer order management, Artisan fulfillment, Super Admin order administration and in-app order notices exist.

- Single-shop cart; whole IQD; at most 50 units a line, 30 lines, 5 saved addresses. Cart additions reserve nothing.
- Ready-made stock is reserved at order placement (`reserved_quantity`), released on rejection or cancellation and consumed at fulfillment; made-to-order uses preparation time only.
- Per-shop delivery fee, default 0 IQD. Delivery and optional pickup, with a `ready_for_pickup` status. Delivery areas are informational.
- Customers cancel only while pending; Artisans may cancel with a mandatory reason. The owning Artisan sees full delivery details only after confirmation.
- At most 10 active orders and 3 unpaid simulated orders per Customer; unpaid simulated orders expire after 30 minutes by safe lazy expiration.
- Checkout must check each price, quantity, the delivery fee and the total against what the Customer saw.
- Unconfirmed cash orders expire after 24 hours, and paid simulated orders 24 hours after payment if unconfirmed; at most 50 pending units of one product per Customer (added with Stage 8.4).
- Payments are cash on delivery or clearly labelled simulation; no card data. The Driver role stays permissions only.

### Delivery decisions (approved 14 December 2026)

A change of scope approved by the owner after the Stage 11.1 architecture review. It replaces, from Phase 11, the exclusion of a delivery-driver system in section 3, the Driver description in section 4, section 5.8 and "the Driver role stays permissions only" above. Those passages record what was agreed before and what was built up to Phase 10. Reference: [docs/artisans.md](docs/artisans.md#delivery-phase-11).

- **Still excluded:** live GPS, external couriers, route optimisation, Driver wallets, commissions and any financial settlement. Delivery fees and simulated payments are unchanged.
- **Still available:** Artisan-managed delivery (the default) and Customer pickup, for ordinary and custom orders. Driver delivery is optional.
- **Role:** assigned and removed by an Admin with `manage_drivers` or the Super Admin. A Driver keeps the Customer and Artisan abilities and never delivers their own order or their own shop's order.
- **Availability and limits:** off by default, affects new offers only. At most 5 accepted or collected deliveries per Driver; offers are capped separately (5 outstanding per Driver, 1 per shop and Driver, 5 per order in 24 hours; a Driver who declined or gave back an order is not offered it again).
- **Offers:** the shop owner offers an order that is confirmed or preparing (or whose goods came back); the Super Admin may too. The Driver accepts or declines; offers do not expire.
- **Handover:** the shop confirms the package is ready, then only the Driver confirms collection, which moves the order to `out_for_delivery`.
- **Completion:** the Driver confirms the exact cash for cash on delivery. No delivery code, no handover ledger.
- **While the Driver holds the goods** no cancellation may release stock, the Super Admin's included. A failed delivery keeps the order `out_for_delivery` until the shop confirms the goods are back; then it can be offered again, delivered by the Artisan or cancelled.
- **Exceptions (Super Admin only, confirmed, with a reason and an audit record):** record a delivery the Driver cannot confirm, with exact cash confirmation where it applies, or write off lost or damaged goods (order cancelled, units leave stock, payment voided or refunded).
- **Lost eligibility** (role removed, suspended, deactivated, deleted) blocks the Driver at once, closes uncollected attempts and permanently revokes collected ones. A restored Driver never regains them and takes no new work while revoked custody is unresolved. After collection, the Driver may finish even if the shop becomes unavailable.
- **Privacy:** the Driver sees districts and cash at offer, the pickup address and items after accepting, and the recipient only from collection. The shop sees the Driver's consented work phone from acceptance, the Customer from collection. The pickup address is a private record of its own, never part of the shop profile. Drivers get no access to conversations.
- **Disclosure:** only orders that recorded the delivery-information notice can be given to a Driver. Older orders and older apps are not eligible.
- **Notices:** Drivers get their own tab in the notification centre.
- **Added with Stage 11.3:** a Driver with five deliveries is left out of the directory; accepting needs a work phone and an active Artisan (a closed, away or restricted shop still hands over confirmed orders); the Driver notice count appears only for Drivers; the Super Admin's offers and withdrawals are audited and told to the shop; a work phone cannot be cleared while a delivery is held.

### Messaging decisions (approved 11 December 2026)

Approved by the owner after the Stage 10.1 architecture review; where they differ from sections 5.9, 5.11 or 12, these apply. Reference: [docs/artisans.md](docs/artisans.md#messaging-phase-10).

- In-app, plain-text, one-to-one conversations between a Customer and a shop, persistent. Two kinds: one `shop` conversation per Customer and shop (its messages may reference a product or an ordinary order) and one `custom` conversation per submitted custom request. No attachments, voice, groups, typing or presence indicators, or automatic translation.
- Before a custom request becomes an order the shop learns nothing about the Customer from messaging, and a custom conversation shares no identifier with the Customer's other conversations. Voluntary disclosure and timing cannot be prevented.
- In everything messaging shows a shop, the Customer is a per-conversation label, never a name (Stage 10.1, O-1); recipient information on ordinary orders is unaffected.
- Closed and vacation shops stay messageable. When a shop is not public, general conversations become read-only for both sides, except messages referencing an active ordinary order (a structural exception: message content cannot be policed). Either participant closing a conversation blocks everyone, order references included; closing never affects an order.
- Transport is REST polling. Message notices are grouped (one unread notice per recipient and conversation, its read state following the conversation's read marker). Messages are kept indefinitely for now; a reviewed erasure policy is a later decision.
- **Push notifications remain a confirmed requirement and are not part of Phase 10.** They move to Stage 13.1 (Production Push Notification Integration), after the provider, the real application ID, production HTTPS and signing are decided. Section 12 still lists the provider as undecided.

### Review decisions (approved 15 December 2026)

Approved by the owner after the Stage 12.1 architecture review, its correction report and its final addendum; where they differ from sections 5.4, 5.10, 5.12 or 12, these apply. Reference: [docs/artisans.md](docs/artisans.md#reviews-phase-12). **Phase 12 is in progress and is not releasable before Stage 12.6 is approved.**

- **Eligibility (R-1).** Ordinary, delivered purchases of the Customer, historical ones included within the creation window. Custom-order feedback is deferred (R-5), as are separate shop ratings (R-6) and public Artisan responses (R-9).
- **One review per Customer and product (R-2).** Repeat purchases and quantities never add a vote. The qualifying purchase (the latest delivered one at creation, found by the server) is frozen as the anchor.
- **Content and windows (R-3).** A required integer rating from 1 to 5 and an optional text of 3 to 1,000 characters. Creation within 90 days of the delivery. Editing: 30 days from creation with three edits; **each later qualifying purchase delivered after the review was created renews the window from its delivery event with a fresh three edits** (A1, A2); unused edits never accumulate; republishing spends one edit; withdrawing is always possible unless a moderator hid the review (A3).
- **Lifecycle (R-4).** Published at once; the author's withdrawal and a moderator's hiding are independent facts; no hard deletion. A moderator's restoration never clears a withdrawal.
- **Ratings (R-7).** Computed by query: average (shown to one decimal, ordered by the exact value), count, a five-star distribution on the product page, sort by rating (then review count, then the newest product, unrated last) and a minimum rating filter.
- **Reviewer identity (R-8).** Public reviews show "Verified buyer": no name, initial, account or purchase identifier. The Super Admin sees the reviewer only in moderation (Stage 12.4).
- **Reports (R-10 to R-12, built from Stage 12.4).** Targets are public products, public Artisan shops and public reviews, with target-specific reasons and optional details of up to 500 characters (required for `other`). Active non-staff accounts report; no self-reports; one open report per reporter and target; at most ten new reports per rolling 24 hours (withdrawn ones count, a duplicate does not); **a cooldown of seven days after any closure, voluntary withdrawal included, before the same reporter may report the same target again** (the owner changed this from 14 days on 15 December 2026 and **confirmed seven days as final on 18 December 2026**; every earlier mention of fourteen days or of a duration still to be reconciled is superseded). Stage 12.4 adds the `Idempotency-Key` on filing and the rules of [docs/artisans.md](docs/artisans.md#reports-and-review-moderation-phase-12-stage-124). Report states: open, dismissed, action_taken, withdrawn; reporters see their own reports and a generic closure notice, never confidential moderation information.
- **Authority (R-13).** Report handling and review moderation are Super Admin only; no new delegated permission, and the existing permissions are untouched.
- **Audit and notices (R-14, R-15).** Mandatory moderation reasons and resolution notes, durable audit evidence; Customer-audience notices `review_hidden`, `review_restored` and `report_closed`; no push, no new administrative audience, and the five legacy notification scopes are preserved.
- **Availability (R-16).** Reviews persist through product, shop and account changes; public visibility is derived. Reviewer suspension, deactivation or soft deletion do not remove a rating. **Public references (R-17)** are random.
- **Stages (R-18).** 12.2 to 12.6 are separate; Flutter and backend stages are not merged; messaging is unchanged. **R-19** (the global `StrictSerializer` correction) is not authorized in Phase 12 and stays a documented follow-up.
- **Database.** A `delivered` order may never leave `delivered` (an additive PostgreSQL trigger, reviews 0001).

### Phase 13 decisions (21 December 2026)

The owner conditionally approved the architecture and gave these decisions; where they differ from earlier sections, these apply.

- **Release.** A closed pilot on Android and iOS, not a public store release. No fixed deadline.
- **Money.** No purchases or paid subscriptions are authorized. Hosting: free; a university server first, Azure for Students second.
- **Equipment.** A Windows laptop, an Android phone and an iPhone; no Mac. iOS builds need borrowed Mac access or free cloud CI, and nothing about iOS counts as verified before a successful device test. Without Apple's paid program there is no TestFlight and no iOS push.
- **Order of work.** 13.2 local hardening, 13.3 local production rehearsal, 13.4 iOS compile check, 13.5 free server, 13.6 iOS device checkpoint, 13.1 push, 13.7 pilot readiness. Each stage waits for approval.
- **Stage 13.2.** Complete and owner-approved (21 December 2026), with **R-19** done as read there: unsafe field names and characters answer `400` on every endpoint. Stage 13.3 is not authorized.
- **Stage 13.3.** Complete and owner-approved (22 December 2026), then corrected the same day: a restore signs in as the migration owner, never as the superuser.
- **Stage 13.4.** Complete and owner-approved (22 December 2026): an unsigned iOS release build succeeded on free cloud CI. This shows compilation only; the device test of Stage 13.6 is still required.
- **Owner decision (22 December 2026).** Live Firebase testing and cloud deployment are deferred. Stage 13.6 starts with local iOS preparation; iOS push stays off and the physical iPhone test is still required.
- **Stage 13.6, local preparation.** Complete and owner-approved (23 December 2026); an unsigned iOS build of it succeeded. The physical iPhone test is deferred, so Stage 13.6 is not complete.
- **Stage 13.1 push (22 December 2026).** Firebase Cloud Messaging on the free plan; one generic sentence in the account's language; one push per unread conversation; Customers, Artisans and Drivers, never staff; the seven-day session rule applies. External hosting is deferred (Azure for Students activated, unused). Stage 13.1A, the backend, is complete and owner-approved (22 December 2026), its migration applied; permanent application and bundle identifier `io.github.mahmoodkosrat.dastkar` (approved 22 December 2026).
- **Required in Stage 13.5 (22 December 2026).** Authenticated off-site transfer of backups and the security record to the owner's computer, and backup signing. Encryption and checksums do not establish that a backup is genuine. Signing is not protection against a source server that is already compromised. Both are built and rehearsed locally (22 December 2026); no server exists yet.
- **Stage 13.5.** The deployment preparation is complete and owner-approved (22 December 2026). The stage is not complete: the hosting choice, a server and a pull and restore on it remain.

## 14. Source and decision provenance

- Submitted proposal: `1449_Mahmood_Kosrat_Akram_DastKar_54744_1457204442.docx`, especially Objectives (p. 3), Scope (p. 4), Methodology (pp. 5–6), Requirements (pp. 6–7), and Gantt/references (pp. 7–9).
- Subsequent confirmed decisions: Django instead of Flask; Flutter retained; PostgreSQL retained; Guest and Super Admin added to Customer, Seller and Admin; Driver role (permissions only) added on 28 November 2026; single Super Admin and soft account deletion decided on 28 November 2026; Seller renamed Artisan throughout the database, API, app and documentation on 4 December 2026 (migration `0006_seller_to_artisan`; audit entries written earlier keep the old names).
- Prior design specifications: `Dastkar_Backend_Requirements.md` and `Dastkar_Frontend_Requirements.md`. These contributed conceptual models, permissions and workflows, which are proposals where not separately confirmed.
- Phase 4 (product publishing and dynamic category-specific attributes) was specified by the owner on 5 December 2026; implemented and approved; details in [docs/artisans.md](docs/artisans.md#products-phase-4) and [docs/catalog.md](docs/catalog.md#product-attributes-phase-4). Product videos remain a confirmed requirement, deferred.
- Phase 3 (Artisan shops and Artisan Studio) was specified by the owner on 5 December 2026; products moved to the next phase; details in [docs/artisans.md](docs/artisans.md#the-shop-phase-3).
- Phase 2 (Artisan registration, specialties and approval) was specified by the owner on 5 December 2026; details in [docs/artisans.md](docs/artisans.md).
- Phase 1 (dynamic categories and subcategories) was specified by the owner on 4 December 2026 and implemented in the `catalog` app; details in [docs/catalog.md](docs/catalog.md).
- Starter implementation snapshot: `dastkar_backend.zip` and `dastkar_frontend.zip` and their README/source files.

Student ID, supervisor details and other personal academic cover-page information are intentionally omitted because they are unnecessary for software development. This context distinguishes what Dastkar is intended to become from what its initial code currently provides.
