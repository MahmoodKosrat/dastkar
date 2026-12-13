/// Phase 8 on a device or emulator, against a disposable server: the real app as a Customer (cart,
/// cash and simulated checkout, declined and successful payment, My Orders, cancelling), as the
/// Artisan (Shop orders: confirm to delivered), as the Super Admin (Orders), with notices and account
/// switching, in the languages named by `--dart-define=LANGS=en,ckb,ar`.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, with the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...` (the password of every account used). It registers accounts.
library;

import 'dart:ui' as ui;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, login, openSection, tap, until, upload;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _languages = String.fromEnvironment('LANGS', defaultValue: 'en');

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

final _sessions = <String, Session>{};

/// A signed-in app in [language]. Each account signs in once (sign-in is rate limited) and is reused.
Future<Session> openApp(WidgetTester tester, AppLanguage language, String email) async {
  var session = _sessions[email];
  if (session == null) {
    final store = Memory(language.code);
    session = Session(ApiClient(store: store), store);
    await session.start();
    await session.login(email, _password);
    _sessions[email] = session;
  }
  await session.setLanguage(language); // the account's own language wins over the device's
  await tester.pumpWidget(DastkarApp(session: session));
  await tester.pump(const Duration(seconds: 1));
  return session;
}

Future<void> closeApp(WidgetTester tester, Session session) => tester.pumpWidget(const SizedBox());

Future<void> settle(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 600));
  await tester.pump(const Duration(milliseconds: 600));
  expect(tester.takeException(), isNull);
}

/// The dialog's own button (the page behind has a button with the same label).
Future<void> accept(WidgetTester tester, String label) async {
  final button = find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, label));
  await until(tester, button);
  await tester.tap(button.last);
  await settle(tester);
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('cart to delivery in the real app, for the Customer, the Artisan and the Super Admin', (tester) async {
    final bytes = (await tester.runAsync(png))!;
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final bowl = 'Bowl $stamp';
    final shop = 'Shop $stamp';

    // Data through the API: an approved Artisan with a published product (plenty of stock).
    final (_, reg) = await call('POST', 'auth/register/', body: {
      'email': 'mk$stamp@example.test', 'full_name': 'Maker', 'phone_number': '07${digits}1', 'password': _password,
    });
    final artisan = (reg as Map<String, dynamic>)['access'] as String;
    final root = await login('root@example.test');
    final (_, cats) = await call('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere((c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts') as Map<String, dynamic>;
    final (_, detail) = await call('GET', 'catalog/categories/${crafts['id']}/');
    final pottery = ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int;
    await call('POST', 'artisans/application/', token: artisan, body: {});
    await call('PATCH', 'artisans/application/', token: artisan, body: {
      'business_name': shop, 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil', 'district': 'Ankawa',
      'public_phone': '07501234567', 'accept_terms': true, 'accept_public_phone': true, 'specialties': [pottery],
    });
    final (_, submitted) = await call('POST', 'artisans/application/submit/', token: artisan, body: {});
    await call('POST', 'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/', token: root, body: {
      'specialties': [
        {'subcategory': pottery, 'approved': true, 'reason': ''},
      ],
    });
    await call('PATCH', 'artisans/shop/', token: artisan, body: {
      'offers_delivery': true, 'offers_pickup': true, 'pickup_instructions': 'Ring twice', 'delivery_fee_iqd': 2000,
    });
    final (_, product) = await call('POST', 'artisans/products/', token: artisan, body: {
      'subcategory': pottery, 'title': bowl, 'description': 'Handmade', 'price_iqd': 9000, 'stock_quantity': 60, 'attributes': {'materials': 'Clay'},
    });
    final productId = (product as Map<String, dynamic>)['id'] as int;
    await upload('artisans/products/$productId/images/', artisan, bytes);
    expect((await call('POST', 'artisans/products/$productId/publish/', token: artisan, body: {})).$1, 200);

    for (final code in _languages.split(',')) {
      final language = AppLanguage.values.firstWhere((l) => l.code == code);
      String tr(T key) => key.text(language);
      final tag = '$stamp$code';
      final buyerEmail = 'by$tag@example.test';
      final (_, buyer) = await call('POST', 'auth/register/', body: {
        'email': buyerEmail, 'full_name': 'Buyer $code', 'phone_number': '07$digits${code == 'en' ? 3 : code == 'ckb' ? 4 : 5}',
        'password': _password,
      });
      final buyerToken = (buyer as Map<String, dynamic>)['access'] as String;
      await call('POST', 'addresses/', token: buyerToken, body: {
        'recipient_name': 'Dara $code', 'phone': '+9647501112222', 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House 4',
      });

      // --- Customer: cart, simulated checkout, a declined and a successful payment --------------
      var session = await openApp(tester, language, buyerEmail);
      await tap(tester, find.text(bowl));
      await tap(tester, find.text(tr(T.cartAdd)));
      await tap(tester, find.byIcon(Icons.shopping_cart_outlined));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.coTitle)));
      await tap(tester, find.text(tr(T.coPayOnline)));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.coPlace)));
      await accept(tester, tr(T.coPlace));
      await until(tester, find.text(tr(T.coSimDecline)));
      await tap(tester, find.text(tr(T.coSimDecline)));
      await until(tester, find.text(tr(T.coDeclined)));
      await tap(tester, find.text(tr(T.coSimSuccess)));
      await until(tester, find.text(tr(T.coPaid)));
      expect(find.text(tr(T.coSimSuccess)), findsNothing);
      await tap(tester, find.text(tr(T.coDone)));

      // A second, cash order, cancelled from My Orders.
      await tap(tester, find.text(bowl));
      await tap(tester, find.text(tr(T.cartAdd)));
      await tap(tester, find.byIcon(Icons.shopping_cart_outlined));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.coTitle)));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.coPlace)));
      await accept(tester, tr(T.coPlace));
      await until(tester, find.text(tr(T.ordTitle)));
      await tap(tester, find.widgetWithText(OutlinedButton, tr(T.ordTitle))); // from the order screen to My orders
      await until(tester, find.text(shop));
      await tap(tester, find.text(shop).first);
      await until(tester, find.widgetWithText(OutlinedButton, tr(T.ordCancel)));
      await tap(tester, find.widgetWithText(OutlinedButton, tr(T.ordCancel)));
      await accept(tester, tr(T.ordCancel));
      await until(tester, find.text(tr(T.ordYouCancelled)));
      await closeApp(tester, session);

      // --- Artisan: the paid order, from new to delivered ----------------------------------------
      session = await openApp(tester, language, 'mk$stamp@example.test');
      await tap(tester, find.text(tr(T.artisanStudio)));
      await tap(tester, find.text(tr(T.ordShopTitle)));
      await until(tester, find.text('Buyer $code').evaluate().isNotEmpty ? find.text('Buyer $code') : find.text('Dara $code'));
      await tap(tester, find.text('Dara $code').first);
      for (final label in [T.ordConfirm, T.ordPrepare, T.ordDispatch, T.ordMarkDelivered]) {
        await until(tester, find.widgetWithText(FilledButton, tr(label)));
        await tap(tester, find.widgetWithText(FilledButton, tr(label)));
        await accept(tester, tr(label));
      }
      await until(tester, find.text(tr(T.ordDelivered)));
      expect(find.text(tr(T.ordPaidCash)), findsNothing); // it was paid online
      expect(find.text(tr(T.coPaid)), findsWidgets);
      await closeApp(tester, session);

      // --- Customer again: the notice, and the order as the shop left it -----------------------
      session = await openApp(tester, language, buyerEmail);
      await until(tester, find.textContaining(tr(T.ordNewUpdates).split('{n}').first.trim()));
      await tap(tester, find.textContaining(tr(T.ordNewUpdates).split('{n}').first.trim()));
      await until(tester, find.text(tr(T.ordPast)));
      await tap(tester, find.text(tr(T.ordPast)));
      await until(tester, find.text(tr(T.ordDelivered)));
      await closeApp(tester, session);

      // --- Super Admin: find the cancelled order by its number, with no contact details ---------
      final (_, mine) = await call('GET', 'orders/?state=past', token: await login(buyerEmail)); // one extra sign-in
      final cancelled = ((mine as Map<String, dynamic>)['results'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere((o) => o['status'] == 'cancelled');
      session = await openApp(tester, language, 'root@example.test');
      await openSection(tester, tr(T.adminOrders));
      await until(tester, find.byType(TextField));
      await tester.enterText(find.byType(TextField).first, cancelled['number'] as String);
      await tester.pump(const Duration(seconds: 1));
      await until(tester, find.text('Buyer $code'));
      await tap(tester, find.text('Buyer $code').first);
      await until(tester, find.text(tr(T.ordCancelledState)));
      expect(find.textContaining('+964'), findsNothing);
      expect(find.text('House 4'), findsNothing);
      await settle(tester);
      await closeApp(tester, session);
    }
    await _sessions['root@example.test']!.setLanguage(AppLanguage.en); // leave the shared Super Admin as found
  });
}
