/// Stage 12.3 on a device or emulator, against a disposable server: the real app as a Customer who receives an
/// order, reviews it, edits, withdraws and publishes again, meets a stale version, sees a renewed allowance after
/// another delivery, filters the marketplace by rating, and cannot reach another account's review; in the languages
/// named by `--dart-define=LANGS=en,ckb,ar`.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, with the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...` (the password of every account used). It registers accounts and places and
/// completes orders, so use only a disposable database. A line `SHOT <name>` is printed (and the test waits a few
/// seconds) where a screenshot is taken from outside by `adb`.
library;

import 'dart:convert';
import 'dart:ui' as ui;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/screens/marketplace.dart' show ProductsScreen;
import 'package:dastkar/screens/orders.dart' show OrderScreen;
import 'package:dastkar/screens/product_public.dart' show PublicProductScreen;
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show login, openSection, tap, until, upload;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _languages = String.fromEnvironment('LANGS', defaultValue: 'en');
const _shots = bool.fromEnvironment('SHOTS');

class Memory implements KeyValueStore {
  Memory(String language) {
    values['language'] = language;
  }

  final values = <String, String>{};
  @override
  Future<String?> read(String key) async => values[key];
  @override
  Future<void> write(String key, String value) async => values[key] = value;
  @override
  Future<void> delete(String key) async => values.remove(key);
}

Future<List<int>> png() async {
  final recorder = ui.PictureRecorder();
  ui.Canvas(recorder).drawRect(const ui.Rect.fromLTWH(0, 0, 96, 96), ui.Paint()..color = const ui.Color(0xFFE8A33D));
  final image = await recorder.endRecording().toImage(96, 96);
  final data = await image.toByteData(format: ui.ImageByteFormat.png);
  return data!.buffer.asUint8List();
}

int _keys = 0;

Future<(int, dynamic)> send(
  String method,
  String path, {
  String? token,
  Map<String, Object?>? body,
  String? key,
}) async {
  final request = http.Request(method, Uri.parse('$apiBaseUrl/$path'))..headers['content-type'] = 'application/json';
  if (token != null) request.headers['authorization'] = 'Bearer $token';
  if (key != null) request.headers['idempotency-key'] = key;
  if (body != null) request.body = jsonEncode(body);
  final response = await http.Response.fromStream(await request.send());
  return (response.statusCode, response.body.isEmpty ? null : jsonDecode(response.body));
}

/// A pickup order for [product], placed by the Customer and taken to `delivered` by the shop.
Future<int> deliver(String customer, String artisan, int product, int price) async {
  final (added, _) = await send('POST', 'cart/items/', token: customer, body: {'product': product, 'quantity': 1});
  expect(added, 200);
  final (placed, order) = await send(
    'POST',
    'orders/',
    token: customer,
    key: 'review-key-${DateTime.now().microsecondsSinceEpoch}-${_keys++}',
    body: {
      'fulfillment': 'pickup',
      'address': null,
      'payment_method': 'cod',
      'delivery_fee_iqd': 0,
      'total_iqd': price,
      'items': [
        {'product': product, 'quantity': 1, 'unit_price_iqd': price},
      ],
    },
  );
  expect(placed, 201, reason: '$order');
  final id = (order as Map<String, dynamic>)['id'] as int;
  for (final action in ['confirm', 'prepare', 'ready', 'complete']) {
    final (status, answer) = await send('POST', 'artisans/orders/$id/$action/', token: artisan, body: {});
    expect(status, 200, reason: '$action: $answer');
  }
  return id;
}

/// A line `SHOT <name>` is printed (and the test waits a moment) where a screenshot is taken from outside by `adb`.
Future<void> shot(WidgetTester tester, String name) async {
  if (!_shots) return;
  await tester.pump(const Duration(milliseconds: 600));
  debugPrint('SHOT $name');
  await tester.runAsync(() => Future<void>.delayed(const Duration(seconds: 4)));
}

Future<void> settle(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 600));
  await tester.pump(const Duration(milliseconds: 600));
  expect(tester.takeException(), isNull);
}

/// The text with its number as the app draws it, left to right inside the sentence.
String withNumber(T key, AppLanguage language, Object n) => key.text(language).replaceAll('{n}', ltr('$n'));

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('review, edit, withdraw, publish again, stale version, renewal and rating discovery in the real app', (
    tester,
  ) async {
    final bytes = (await tester.runAsync(png))!;
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final shop = 'Shop $stamp';

    // An approved Artisan with a shop.
    final (_, reg) = await send(
      'POST',
      'auth/register/',
      body: {
        'email': 'maker$stamp@example.test',
        'full_name': 'Maker',
        'phone_number': '07${digits}1',
        'password': _password,
      },
    );
    final artisan = (reg as Map<String, dynamic>)['access'] as String;
    final root = await login('root@example.test');
    final (_, cats) = await send('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere(
      (c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts',
    ) as Map<String, dynamic>;
    final (_, detail) = await send('GET', 'catalog/categories/${crafts['id']}/');
    final pottery =
        ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere(
              (s) => s['name'] == 'Pottery and ceramics',
            )['id']
            as int;
    await send('POST', 'artisans/application/', token: artisan, body: {});
    await send(
      'PATCH',
      'artisans/application/',
      token: artisan,
      body: {
        'business_name': shop,
        'description': 'Handmade goods',
        'operates_from': 'home',
        'city': 'Erbil',
        'district': 'Ankawa',
        'public_phone': '07501234567',
        'accept_terms': true,
        'accept_public_phone': true,
        'specialties': [pottery],
      },
    );
    final (_, submitted) = await send('POST', 'artisans/application/submit/', token: artisan, body: {});
    await send(
      'POST',
      'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/',
      token: root,
      body: {
        'specialties': [
          {'subcategory': pottery, 'approved': true, 'reason': ''},
        ],
      },
    );
    await send(
      'PATCH',
      'artisans/shop/',
      token: artisan,
      body: {'offers_pickup': true, 'pickup_instructions': 'Ring twice'},
    );

    Future<int> publish(String title) async {
      final (_, product) = await send(
        'POST',
        'artisans/products/',
        token: artisan,
        body: {
          'subcategory': pottery,
          'title': title,
          'description': 'Handmade',
          'price_iqd': 9000,
          'stock_quantity': 80,
          'attributes': {'materials': 'Clay'},
        },
      );
      final id = (product as Map<String, dynamic>)['id'] as int;
      await upload('artisans/products/$id/images/', artisan, bytes);
      final (status, _) = await send('POST', 'artisans/products/$id/publish/', token: artisan, body: {});
      expect(status, 200);
      return id;
    }

    final cup = await publish('Unrated cup $stamp'); // never reviewed: sorts last, never passes a minimum rating
    final strangerEmail = 'stranger$stamp@example.test';
    await send(
      'POST',
      'auth/register/',
      body: {'email': strangerEmail, 'full_name': 'Stranger', 'phone_number': '07${digits}9', 'password': _password},
    );
    final stranger = await login(strangerEmail);

    for (final (index, code) in _languages.split(',').indexed) {
      final language = AppLanguage.fromCode(code);
      final title = 'Bowl ${language.code} $stamp';
      final body1 = 'Lovely bowl $stamp';
      final body2 = 'Even better $stamp';
      final bowl = await publish(title);
      final email = 'buyer$index$stamp@example.test';
      await send(
        'POST',
        'auth/register/',
        body: {
          'email': email,
          'full_name': 'Buyer $index',
          'phone_number': '07$digits${index + 2}',
          'password': _password,
        },
      );
      final customer = await login(email);
      final firstOrder = await deliver(customer, artisan, bowl, 9000);

      // The app, signed in as this Customer, in this language.
      final store = Memory(language.code);
      final session = Session(ApiClient(store: store), store);
      await session.start();
      await session.login(email, _password);
      await session.setLanguage(language);
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      await until(tester, find.byType(NavigationBar));
      final root = Navigator.of(tester.element(find.byType(NavigationBar)));
      NavigatorState navigator() => root; // the home route is offstage once a screen is pushed

      // 1. The delivered order offers a review; write it.
      navigator().push<void>(
        MaterialPageRoute(
          builder: (_) => OrderScreen(session: session, id: firstOrder),
        ),
      );
      await until(tester, find.text(T.revWrite.text(language)));
      await shot(tester, '01-order-offers-review-$code');
      await tap(tester, find.text(T.revWrite.text(language)));
      await until(tester, find.byKey(const ValueKey('star-4')));
      await tester.tap(find.byKey(const ValueKey('star-4')));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.enterText(find.byType(TextField), body1);
      await tester.pump(const Duration(milliseconds: 300));
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump(const Duration(milliseconds: 300));
      await shot(tester, '02-review-form-$code');
      await tap(tester, find.text(T.revPublish.text(language)));
      await until(tester, find.text(T.revOrderLine.text(language)));
      await settle(tester);
      expect(find.text(T.revWrite.text(language)), findsNothing);
      expect(find.text(T.revStatePublished.text(language)), findsWidgets);
      await shot(tester, '03-order-shows-review-$code');

      // 2. The product page: the average, the public review, "Verified buyer", no name.
      navigator().pop();
      await tester.pump(const Duration(seconds: 1));
      navigator().push<void>(
        MaterialPageRoute(
          builder: (_) => PublicProductScreen(session: session, id: bowl),
        ),
      );
      await until(tester, find.text(body1));
      await tester.pump(const Duration(seconds: 1));
      expect(find.text(ltr('4.0')), findsWidgets);
      expect(find.text(T.revVerified.text(language)), findsWidgets);
      expect(find.textContaining('Buyer $index'), findsNothing);
      await tester.ensureVisible(find.text(body1).last);
      await shot(tester, '04-product-reviews-$code');

      // 3. My Reviews, from the profile: edit it.
      navigator().pop();
      await tester.pump(const Duration(seconds: 1));
      await openSection(tester, T.profile.text(language));
      await tap(tester, find.text(T.revMine.text(language)));
      await tap(tester, find.text(T.revWritten.text(language)));
      await until(tester, find.text(body1));
      expect(find.text(withNumber(T.revEditsLeft, language, 3)), findsOneWidget);
      await tap(tester, find.text(T.revEdit.text(language)));
      await until(tester, find.byKey(const ValueKey('star-5')));
      await tester.tap(find.byKey(const ValueKey('star-5')));
      await tester.enterText(find.byType(TextField), body2);
      await tester.pump(const Duration(milliseconds: 300));
      FocusManager.instance.primaryFocus?.unfocus();
      await tap(tester, find.text(T.save.text(language)));
      await until(tester, find.text(body2));
      await settle(tester);
      expect(find.text(withNumber(T.revEditsLeft, language, 2)), findsOneWidget);
      await shot(tester, '05-my-reviews-edited-$code');

      // 4. A stale version: the review changes behind the app's back, and the saved text is not lost or forced.
      final (_, mine) = await send('GET', 'reviews/mine/', token: customer);
      final review = ((mine as Map<String, dynamic>)['results'] as List<dynamic>)
          .cast<Map<String, dynamic>>()
          .firstWhere((r) => r['product'] == bowl);
      await tap(tester, find.text(T.revEdit.text(language)));
      await until(tester, find.byKey(const ValueKey('star-3')));
      final (status, _) = await send(
        'PATCH',
        'reviews/${review['ref']}/',
        token: customer,
        body: {'expected_version': review['version'], 'rating': 3},
      );
      expect(status, 200);
      await tester.tap(find.byKey(const ValueKey('star-1')));
      await tester.enterText(find.byType(TextField), 'Typed before the conflict $stamp');
      await tester.pump(const Duration(milliseconds: 300));
      FocusManager.instance.primaryFocus?.unfocus();
      await tap(tester, find.text(T.save.text(language)));
      await until(tester, find.text(T.revErrChanged.text(language)));
      expect(find.text('Typed before the conflict $stamp'), findsOneWidget); // kept
      await shot(tester, '06-stale-version-$code');
      await tap(tester, find.text(T.cancel.text(language)));
      await until(tester, find.text(T.revWithdraw.text(language)));

      // 5. Withdraw: confirmed, explained, not deletion; the product has no rating again.
      await tap(tester, find.text(T.revWithdraw.text(language)));
      await until(tester, find.text(T.revWithdrawTitle.text(language)));
      await shot(tester, '07-withdraw-confirmation-$code');
      await tap(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(FilledButton, T.revWithdraw.text(language)),
        ),
      );
      await until(tester, find.text(T.revStateWithdrawn.text(language)));
      await settle(tester);
      await shot(tester, '08-withdrawn-$code');
      var (_, product) = await send('GET', 'products/$bowl/');
      expect(((product as Map<String, dynamic>)['rating'] as Map<String, dynamic>)['count'], 0);

      // 6. Publish again: it uses one of the edits, and the screen shows the number the server holds.
      await tap(tester, find.text(T.revRepublish.text(language)));
      await until(tester, find.text(T.revRepublishTitle.text(language)));
      await tap(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(FilledButton, T.revRepublish.text(language)),
        ),
      );
      await until(tester, find.text(T.revStatePublished.text(language)));
      await settle(tester);
      final (_, afterRepublish) = await send('GET', 'reviews/mine/', token: customer);
      final left =
          (((afterRepublish as Map<String, dynamic>)['results'] as List<dynamic>).first
                  as Map<String, dynamic>)['edits_left']
              as int;
      // Two edits and this republication spent all three: the screen says so in words, as the server holds it.
      expect(left, 0);
      expect(find.text(T.revNoEdits.text(language)), findsOneWidget);

      // 7. Another delivered purchase of the product renews the window: the server's new number appears.
      await deliver(customer, artisan, bowl, 9000);
      await tester.drag(find.byType(SingleChildScrollView).last, const Offset(0, 500));
      await until(tester, find.text(withNumber(T.revEditsLeft, language, 3)));
      await shot(tester, '09-renewed-$code');

      // 8. Rating discovery: top rated first, and a minimum rating leaves the unrated cup out.
      navigator().pop();
      await tester.pump(const Duration(seconds: 1));
      navigator().push<void>(MaterialPageRoute(builder: (_) => ProductsScreen(session: session)));
      await until(tester, find.byType(TextField));
      await tester.enterText(find.byType(TextField).first, '$stamp'); // this run's products only
      await tester.pump(const Duration(seconds: 1));
      FocusManager.instance.primaryFocus?.unfocus();
      await tap(tester, find.text(T.sortRating.text(language)));
      await until(tester, find.text(title));
      await until(tester, find.text('Unrated cup $stamp')); // listed, after the rated bowl
      await settle(tester);
      expect(find.text(ltr('3.0')), findsWidgets); // the rating the server holds after the other session's change
      await tap(tester, find.text(T.filters.text(language)));
      await tap(tester, find.text(withNumber(T.filterRatingUp, language, 3)));
      await tap(tester, find.text(T.filtersShow.text(language)));
      await until(tester, find.text(title));
      expect(find.text('Unrated cup $stamp'), findsNothing);
      await shot(tester, '10-top-rated-filter-$code');
      navigator().pop();
      await tester.pump(const Duration(seconds: 1));

      // 9. Another account cannot reach this review or see it in its own lists.
      final (denied, _) = await send(
        'PATCH',
        'reviews/${review['ref']}/',
        token: stranger,
        body: {'expected_version': 1, 'rating': 1},
      );
      expect(denied, 404);
      final (_, strangers) = await send('GET', 'reviews/mine/', token: stranger);
      expect((strangers as Map<String, dynamic>)['count'], 0);
      expect(cup, isPositive);

      await tester.pumpWidget(const SizedBox());
      await session.logout();
    }
  });
}
