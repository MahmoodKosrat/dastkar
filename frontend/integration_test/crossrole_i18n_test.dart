/// Phase 7 on a device or emulator, against a disposable server: the cross-role marketplace
/// path in Kurdish Sorani and Arabic (text direction, search, filters, empty and error states,
/// the guest prompt, a refused sign-in, a session that ends), and the Super Admin overview in
/// a right-to-left language. Needs a disposable server whose Super Admin is
/// `root@example.test` with the catalog seeded, and `--dart-define=DEMO_PASSWORD=...`.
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

import 'marketplace_emulator_test.dart' show call, fillAt, login, openSection, tap, until, upload;

const _password = String.fromEnvironment('DEMO_PASSWORD');

class _Memory implements KeyValueStore {
  _Memory(String language) {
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

Future<List<int>> _png() async {
  final recorder = ui.PictureRecorder();
  ui.Canvas(recorder).drawRect(const ui.Rect.fromLTWH(0, 0, 96, 96), ui.Paint()..color = const ui.Color(0xFFE8A33D));
  final image = await recorder.endRecording().toImage(96, 96);
  final data = await image.toByteData(format: ui.ImageByteFormat.png);
  return data!.buffer.asUint8List();
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('Kurdish and Arabic: browsing, prompts, errors, session end and the overview', (tester) async {
    final png = (await tester.runAsync(_png))!;
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final title = 'Bowl $stamp';

    // Data through the API: an approved Artisan with a published product and a Customer.
    final (_, reg) = await call('POST', 'auth/register/', body: {
      'email': 'mk$stamp@example.test', 'full_name': 'Maker', 'phone_number': '07${digits}1', 'password': _password,
    });
    final artisan = (reg as Map<String, dynamic>)['access'] as String;
    final customerEmail = 'cu$stamp@example.test';
    await call('POST', 'auth/register/', body: {'email': customerEmail, 'full_name': 'Buyer', 'phone_number': '07${digits}2', 'password': _password});
    final root = await login('root@example.test');
    final (_, cats) = await call('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere((c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts') as Map<String, dynamic>;
    final (_, detail) = await call('GET', 'catalog/categories/${crafts['id']}/');
    final pottery = ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int;
    await call('POST', 'artisans/application/', token: artisan, body: {});
    await call('PATCH', 'artisans/application/', token: artisan, body: {
      'business_name': 'Shop $stamp', 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil', 'district': 'Ankawa',
      'public_phone': '07501234567', 'accept_terms': true, 'accept_public_phone': true, 'specialties': [pottery],
    });
    final (_, submitted) = await call('POST', 'artisans/application/submit/', token: artisan, body: {});
    await call('POST', 'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/', token: root, body: {
      'specialties': [
        {'subcategory': pottery, 'approved': true, 'reason': ''},
      ],
    });
    final (_, product) = await call('POST', 'artisans/products/', token: artisan, body: {
      'subcategory': pottery, 'title': title, 'description': 'Handmade', 'price_iqd': 9000, 'stock_quantity': 3, 'attributes': {'materials': 'Clay'},
    });
    final productId = (product as Map<String, dynamic>)['id'] as int;
    await upload('artisans/products/$productId/images/', artisan, png);
    expect((await call('POST', 'artisans/products/$productId/publish/', token: artisan, body: {})).$1, 200);

    for (final language in [AppLanguage.ckb, AppLanguage.ar]) {
      String tr(T key) => key.text(language);
      final store = _Memory(language.code);
      final session = Session(ApiClient(store: store), store);
      await tester.pumpWidget(DastkarApp(session: session));
      session.start();

      // A guest browses in a right-to-left language.
      await until(tester, find.text(tr(T.browseGuest)));
      await tap(tester, find.text(tr(T.browseGuest)));
      await until(tester, find.text(title));
      expect(Directionality.of(tester.element(find.text(title))), TextDirection.rtl, reason: language.code);
      expect(find.text(tr(T.marketLatest)), findsWidgets);
      await tap(tester, find.text(tr(T.marketSearchHint)));
      await until(tester, find.byType(TextField));
      await tester.enterText(find.byType(TextField).first, 'zzzz$stamp');
      await tester.pump(const Duration(milliseconds: 700));
      await until(tester, find.text(tr(T.marketNoResults))); // the empty state, translated
      await tester.enterText(find.byType(TextField).first, '');
      await tester.pump(const Duration(milliseconds: 700));
      await until(tester, find.text(title));
      await tap(tester, find.text(tr(T.filters)));
      await until(tester, find.text(tr(T.filtersShow)));
      await tester.enterText(find.widgetWithText(TextField, tr(T.priceMax)), '1000'); // below the price: no results
      await tap(tester, find.text(tr(T.filtersShow)));
      await until(tester, find.text(tr(T.marketNoResults)));
      await tap(tester, find.text(tr(T.filtersClearAll)));
      await until(tester, find.text(title));

      // The guest prompt, a refused sign-in with its translated error.
      await tap(tester, find.text(title));
      await until(tester, find.text(tr(T.prodSoldBy)));
      await tap(tester, find.descendant(of: find.byType(AppBar).last, matching: find.byIcon(Icons.favorite_border)));
      await until(tester, find.text(tr(T.favSignInTitle)));
      await tap(tester, find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, tr(T.signIn))));
      await until(tester, find.text(tr(T.welcomeBack)));
      await fillAt(tester, {0: customerEmail, 1: 'wrong-password'});
      await tap(tester, find.widgetWithText(FilledButton, tr(T.signIn)));
      await until(tester, find.text(tr(T.badLogin)));
      await fillAt(tester, {0: customerEmail, 1: _password});
      await tap(tester, find.widgetWithText(FilledButton, tr(T.signIn)));
      await until(tester, find.byType(NavigationBar)); // signed in: the account language applies
      await session.setLanguage(language);
      await until(tester, find.text(tr(T.marketLatest)));

      // The account is suspended while the app is open: the next request ends the session politely.
      final (_, users) = await call('GET', 'admin/users/?search=${Uri.encodeComponent(customerEmail)}', token: root);
      final customerId = ((users as Map<String, dynamic>)['results'] as List<dynamic>).first['id'] as int;
      await call('PATCH', 'admin/users/$customerId/', token: root, body: {'status': 'suspended'});
      await tap(tester, find.text(title));
      await until(tester, find.text(tr(T.prodSoldBy)));
      await tap(tester, find.descendant(of: find.byType(AppBar).last, matching: find.byIcon(Icons.favorite_border)));
      await until(tester, find.text(tr(T.sessionEnded)));
      await call('PATCH', 'admin/users/$customerId/', token: root, body: {'status': 'active'});

      // The Super Admin overview in the same language.
      await tap(tester, find.text(tr(T.signIn)));
      await until(tester, find.text(tr(T.welcomeBack)));
      await fillAt(tester, {0: 'root@example.test', 1: _password});
      await tap(tester, find.widgetWithText(FilledButton, tr(T.signIn)));
      await until(tester, find.byIcon(Icons.refresh)); // the overview is on screen
      await session.setLanguage(language); // the account keeps the chosen language
      await until(tester, find.text(tr(T.ovAttention)));
      expect(find.text(tr(T.ovAttention)), findsOneWidget);
      expect(Directionality.of(tester.element(find.text(tr(T.ovAttention)))), TextDirection.rtl);
      await openSection(tester, tr(T.shopsAdminTitle));
      await until(tester, find.text('Shop $stamp'));
      await session.setLanguage(AppLanguage.en); // leave the shared Super Admin account as it was found
      await session.logout();
      await tester.pump(const Duration(seconds: 1));
    }
  });
}
