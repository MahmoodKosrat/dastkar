# Dastkar frontend (Flutter)

Setup and run instructions are in the [project README](../README.md). The design is in [docs/ui-design.md](../docs/ui-design.md).

## Structure

| Path | Contents |
|---|---|
| `lib/main.dart` | App, theme and the navigation guard |
| `lib/api.dart`, `lib/models.dart` | Typed Django API client and models |
| `lib/session.dart`, `lib/storage.dart` | Signed-in state and secure storage |
| `lib/screens/account.dart` | Your own details, password change and signing out other devices (Phase A.3); signed-in devices and signing one out (Phase A.5b). `integration_test/account_emulator_test.dart` and `sessions_emulator_test.dart` need a disposable server and `DEMO_PASSWORD`, take `LANGS` |
| `lib/screens/entry.dart` (forgot password, activation), `account.dart` (verify email, objecting to a recovery), `shell.dart` (the recovery warning, added to every page through the page transition theme) | Email screens (Phase A.4b, [docs/api-auth.md](../docs/api-auth.md#email-verification-and-forgotten-passwords)). `integration_test/email_emulator_test.dart` needs a disposable server with email on, its mail worker, Mailpit and `DEMO_PASSWORD`; run it twice (`STAGE=a` with `--no-uninstall`, then `STAGE=b` with `RECOVERY_EMAIL`), takes `LANGS` |
| `lib/l10n.dart` | All text in English, Kurdish Sorani and Arabic |
| `lib/messages.dart` | API codes to translated messages, field checks |
| `lib/theme.dart`, `lib/widgets.dart` | Identity and shared widgets |
| `lib/screens/` | One file per area; `categories.dart` holds the category dashboard, details and forms |
| `lib/screens/product_studio.dart`, `product_public.dart`, `product_admin.dart` | My Products, the product editor and product page; the public product list and page; Super Admin attribute definitions and product moderation |
| `lib/screens/overview.dart`, `shops_admin.dart` | Super Admin overview with navigable cards; Artisan shops oversight |
| `lib/screens/shell.dart` | The signed-in frame: bottom bar and, for staff, the grouped menu. `integration_test/admin_navigation_emulator_test.dart` opens every staff section (needs `DEMO_PASSWORD`, takes `LANG_CODE`) |
| `lib/screens/cart.dart`, `addresses.dart`, `lib/cart.dart` | Cart badge, Add to cart, cart screen, saved addresses; the shared cart store |
| `lib/screens/checkout.dart` | Checkout; recovery of an unanswered submission (held by the cart store) |
| `integration_test/orders_emulator_test.dart`, `orders_restart_emulator_test.dart` | Phase 8 on a device: cart to delivery in each language for the Customer, Artisan and Super Admin; checkout recovery across a real app restart (run twice, `--no-uninstall` for the first) |
| `lib/screens/chat.dart`, `lib/messaging.dart` | Message inboxes, conversations and the buttons that lead there; the session's messaging store, polling and unanswered sends ([docs/artisans.md](../docs/artisans.md#messaging-screens-stage-104)) |
| `integration_test/messaging_emulator_test.dart`, `messaging_restart_emulator_test.dart`, `messaging_recovery_emulator_test.dart` | Messaging on a device: Customer and Artisan in turn; recovery across two app launches (`--no-uninstall` for the first); a taken key and a refusal after the field changed (run after the first, same `STAMP`). All need `DEMO_PASSWORD` and `STAMP`; `LANG_CODE=en\|ckb\|ar` picks the language |
| `lib/screens/notifications.dart`, `lib/notices.dart` | The notification bell and centre; its session store ([docs/artisans.md](../docs/artisans.md#notification-centre-stage-105)). `integration_test/notifications_emulator_test.dart` needs `DEMO_PASSWORD` and `STAMP` and takes `LANG_CODE` |
| `lib/push.dart`, `lib/push_firebase.dart` | Phone notifications: the session's push store and the only file that imports Firebase ([docs/artisans.md](../docs/artisans.md#push-notifications-phase-13-stage-131)). `test/fake_push.dart` simulates the phone's push service; `integration_test/push_adapter_emulator_test.dart` starts the real adapter on a device without registering |
| `lib/screens/driver.dart`, `delivery_panel.dart` | Driver delivery: the Driver's workspace and delivery screen; the delivery section of an order (shop, Super Admin), the Customer's delivery card and the shop's pickup point |
| `integration_test/delivery_journeys_emulator_test.dart`, `delivery_setup.dart` | The remaining delivery journeys on a device (offers, give back, withdraw, return, prepaid, custom order, recorded delivery, an ended session, a removed role); `LANG_CODE` picks the language; the setup is shared with the smoke test |
| `integration_test/delivery_emulator_test.dart` | Delivery smoke test on a device: checkout to cash, one write-off, Arabic screens. Needs `DEMO_PASSWORD` and `STAMP` |
| `lib/screens/orders_admin.dart` | Super Admin: all orders with search and filters (the order screen opens in administration mode) |
| `lib/screens/orders.dart` | My Orders, Shop orders and the order screen (also the checkout result): payment simulation, cancellation, the shop's steps, history |
| `lib/screens/marketplace.dart`, `lib/favorites.dart` | Marketplace home section, product list with search, filters and sorting, product cards, hearts and the Favorites screen; the shared favorites store |
| `lib/screens/artisan_apply.dart`, `artisan_studio.dart`, `artisan_admin.dart`, `specialties.dart` | Account type, application wizard and status; Artisan Studio specialties; review screens; the catalog specialty picker |
| `lib/catalog_icons.dart`, `lib/picker.dart` | Icon keys the server accepts; choosing a picture (`image_picker`) |
| `lib/review_models.dart`, `lib/reviews.dart` | Review and rating models; the account-scoped reviews store (a revision counter and reconciliation of unanswered creates, no review text kept) |
| `lib/screens/ratings.dart`, `lib/screens/reviews.dart` | Rating line, stars, distribution and the public review tiles; the review form, My Reviews (to review, written), the product's reviews and the order-detail review buttons ([docs/artisans.md](../docs/artisans.md#review-screens-stage-123)) |
| `lib/report_models.dart`, `lib/reports.dart` | Report and moderation models; the account-scoped reports store (one filing in flight, the retry key and request fingerprint kept per account with no report text, reconciliation of lost moderation answers) |
| `lib/screens/reporting.dart`, `lib/screens/moderation.dart` | The report form, My reports and withdrawal; the Super Admin's report queue and detail, the resolution form, the review list and detail ([docs/artisans.md](../docs/artisans.md#reporting-and-moderation-screens-phase-12-stage-125)) |
| `integration_test/reports_emulator_test.dart`, `integration_test/reports_setup.dart` | Stage 12.5 on a device: report a product and a review, the duplicate and cooldown refusals, My reports, withdrawal, the Super Admin hiding and restoring a review, the notices and their routes, account isolation, in the language of `LANGS` (one language per run). Needs `DEMO_PASSWORD` |
| `integration_test/reviews_emulator_test.dart` | Stage 12.3 on a device: review, edit, stale version, withdraw, publish again, renewal after another delivery, rating sort and filter, another account refused, in the languages of `LANGS`. Needs `DEMO_PASSWORD` and a disposable server |
| `integration_test/` | Phase 1 workflow on an emulator against a disposable server (see [docs/catalog.md](../docs/catalog.md)) |
| `assets/fonts/` | Vazirmatn, Fraunces, Noto Naskh Arabic (SIL OFL) |

State uses Flutter's `ChangeNotifier`; navigation uses `Navigator`. The only added packages are `http`, `material_ui`, `flutter_secure_storage`, `image_picker`, `path_provider`, `firebase_core` and `firebase_messaging`.

## Behaviour

- **Guards:** the app is rebuilt when the person, their roles or permissions change, so earlier screens cannot stay open. Roles reload after a refusal and when the app is resumed. Hidden or disabled controls are a convenience; the server decides.
- **Tokens:** kept in the Android Keystore or iOS Keychain. On the web they are encrypted in browser storage, which is weaker. The iOS Keychain outlives a deleted app, so a new install removes what the app had saved there before reading anything. Refresh happens one at a time; a rejected session returns to Welcome. A password change or signing out other devices replaces both tokens: other signed-in requests wait, one refused on an old token is sent again with the new one, and a change that got no answer is never sent again. Sign-in and registration name the platform (Android, iOS or web) in `X-Dastkar-Platform`, which the list of signed-in devices shows; a server from before Phase A.5 refuses that header in a web browser.
- **Language:** a guest's choice stays on the device. After sign-in the account's language applies, and changing it in Profile saves it to the account.
- **Kurdish:** Flutter has no Sorani strings, so its own widget labels (for example tooltips of built-in controls) appear in Arabic.

## Phone notifications

Android only, and only in a build that has `android/app/google-services.json` from the Firebase project (ignored by Git; the Gradle plugin is applied only when the file is there). Without it the app builds and runs as before, with no push and no switch. Release the app with the same file in place. Building also needs Android SDK Platform 34 (Gradle installs it); the minimum Android version is unchanged (7.0, SDK 24).

## Tests

```powershell
flutter test
```

`test/live_api_test.dart` (client), `test/live_ui_test.dart` (screens) `test/live_reviews_test.dart` and `test/live_reports_test.dart` (reviews, reports and moderation; they need only `LIVE_PASSWORD` of the Super Admin `root@example.test` and `API_URL`) are skipped by default. They run against a running server and **create accounts**, so use only a disposable database. Both take the same values. `test/live_push_test.dart` also needs the server to run with `DJANGO_PUSH_PROVIDER=fcm` and the shell to hold that server's environment (see its header). `test/live_account_test.dart` needs `LIVE_ACCOUNT=true` and `API_URL` (it registers its own accounts; with `LIVE_EMAIL` and `LIVE_PASSWORD` of the Super Admin it also checks that they can end no session). `test/live_email_test.dart` also needs `MAILPIT` and a server with email on and its worker running; so do `live_api_test.dart` and `live_ui_test.dart`, since an Admin creates accounts only then.


```powershell
flutter test test/live_api_test.dart --dart-define=LIVE_EMAIL=<super admin email> --dart-define=LIVE_PASSWORD=<password> --dart-define=API_URL=http://127.0.0.1:8000/api
```
