/// Phase 6 on a device or emulator, against a disposable server: the Super Admin signs in
/// with the temporary password, reads the overview, opens shops, restricts and restores an
/// Artisan, removes and restores a product, and finds every step in the audit history.
///
/// Needs a disposable server whose Super Admin is `root@example.test` with the catalog seeded,
/// and `--dart-define=DEMO_PASSWORD=...` (the password of every account used here).
library;

import 'dart:ui' as ui;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart' show ltr;
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show button, call, fillAt, login, openSection, tap, until, upload;

const _password = String.fromEnvironment('DEMO_PASSWORD');

class _Memory implements KeyValueStore {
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

  testWidgets('overview, shop restriction, product removal and the audit history', (tester) async {
    final png = (await tester.runAsync(_png))!;
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final shopName = 'Admin Shop $stamp';
    final title = 'Admin Bowl $stamp';

    // 1. Data through the API: an approved Artisan with one published product.
    final (_, reg) = await call('POST', 'auth/register/', body: {
      'email': 'ad$stamp@example.test', 'full_name': 'Admin Fixture', 'phone_number': '07${digits}1', 'password': _password,
    });
    final artisan = (reg as Map<String, dynamic>)['access'] as String;
    final root = await login('root@example.test');
    await call('PATCH', 'auth/me/', token: root, body: {'preferred_language': 'en'}); // other tests may have changed it
    final (_, cats) = await call('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere((c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts') as Map<String, dynamic>;
    final (_, detail) = await call('GET', 'catalog/categories/${crafts['id']}/');
    final pottery = ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int;
    await call('POST', 'artisans/application/', token: artisan, body: {});
    await call('PATCH', 'artisans/application/', token: artisan, body: {
      'business_name': shopName, 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil', 'district': 'Ankawa',
      'public_phone': '07501234567', 'accept_terms': true, 'accept_public_phone': true, 'specialties': [pottery],
    });
    final (_, submitted) = await call('POST', 'artisans/application/submit/', token: artisan, body: {});
    final (approve, _) = await call('POST', 'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/', token: root, body: {
      'specialties': [
        {'subcategory': pottery, 'approved': true, 'reason': ''},
      ],
    });
    expect(approve, 200);
    final (_, product) = await call('POST', 'artisans/products/', token: artisan, body: {
      'subcategory': pottery, 'title': title, 'description': 'Handmade', 'price_iqd': 9000, 'stock_quantity': 3, 'attributes': {'materials': 'Clay'},
    });
    final productId = (product as Map<String, dynamic>)['id'] as int;
    await upload('artisans/products/$productId/images/', artisan, png);
    expect((await call('POST', 'artisans/products/$productId/publish/', token: artisan, body: {})).$1, 200);
    final (_, before) = await call('GET', 'admin/overview/', token: root);

    // 2. The Super Admin signs in on the device and reads the overview.
    final store = _Memory();
    final session = Session(ApiClient(store: store), store);
    await tester.pumpWidget(DastkarApp(session: session));
    session.start();
    await until(tester, find.text('Sign in'));
    await tap(tester, find.text('Sign in'));
    await until(tester, find.text('Welcome back'));
    await fillAt(tester, {0: 'root@example.test', 1: _password});
    await tap(tester, button<FilledButton>('Sign in'));
    await until(tester, find.text('Needs attention'));
    final accounts = (before as Map<String, dynamic>)['accounts'] as Map<String, dynamic>;
    expect(find.text(ltr('${accounts['total']}')), findsWidgets); // the total the server counted
    expect(find.text('Roles overlap: one account can be an Artisan and a Driver, so these are groups, not numbers to add up.'), findsOneWidget);

    // 3. Shops: find the shop, restrict it with a reason, then restore it.
    await openSection(tester, 'Artisan shops');
    await until(tester, find.text(shopName));
    await tap(tester, find.text(shopName));
    await until(tester, find.text('Restrict selling'));
    await tap(tester, find.widgetWithText(OutlinedButton, 'Restrict selling'));
    await until(tester, find.byType(AlertDialog));
    await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)).first, 'Emulator check');
    await tester.pump(const Duration(milliseconds: 300));
    await tap(tester, find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Restrict selling')));
    await until(tester, find.text('Restore selling'));
    final (_, hiddenByRestriction) = await call('GET', 'products/?search=${Uri.encodeComponent(title)}');
    expect((hiddenByRestriction as Map<String, dynamic>)['count'], 0); // a restriction takes the product off the market
    await tap(tester, find.widgetWithText(FilledButton, 'Restore selling'));
    await until(tester, find.byType(AlertDialog));
    await tap(tester, find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Restore selling')));
    await until(tester, find.text('Restrict selling'));
    final (_, back) = await call('GET', 'products/?search=${Uri.encodeComponent(title)}');
    expect((back as Map<String, dynamic>)['count'], 1);

    // 4. Products: remove with a reason, check it is gone, restore it hidden.
    Navigator.of(tester.element(find.byType(Scaffold).first)).popUntil((r) => r.isFirst);
    await tester.pump(const Duration(seconds: 1));
    await openSection(tester, 'Products');
    await until(tester, find.text(title));
    await tap(tester, find.text(title));
    await until(tester, find.text('Remove from the marketplace'));
    await tap(tester, find.widgetWithText(FilledButton, 'Remove from the marketplace'));
    await until(tester, find.byType(AlertDialog));
    await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextField)).first, 'Emulator removal');
    await tester.pump(const Duration(milliseconds: 300));
    await tap(tester, find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Remove from the marketplace')));
    await until(tester, find.text('Remove this product?'));
    await tap(tester, find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Remove from the marketplace')));
    await until(tester, find.text('Restore as hidden'));
    await until(tester, find.text('Reason: Emulator removal'));
    final (_, gone) = await call('GET', 'products/?search=${Uri.encodeComponent(title)}');
    expect((gone as Map<String, dynamic>)['count'], 0);
    await tap(tester, find.widgetWithText(OutlinedButton, 'Restore as hidden'));
    await until(tester, find.text('Remove from the marketplace'));
    final (_, still) = await call('GET', 'products/?search=${Uri.encodeComponent(title)}');
    expect((still as Map<String, dynamic>)['count'], 0); // restored products stay hidden until republished
    final (_, afterRestore) = await call('GET', 'admin/artisans/products/$productId/', token: root);
    expect((afterRestore as Map<String, dynamic>)['status'], 'hidden');

    // 5. The audit history shows every step with its reason.
    Navigator.of(tester.element(find.byType(Scaffold).first)).popUntil((r) => r.isFirst);
    await tester.pump(const Duration(seconds: 1));
    await openSection(tester, 'Audit log');
    await until(tester, find.text('Reason: Emulator removal'));
    await until(tester, find.text('Reason: Emulator check'));
    final (_, log) = await call('GET', 'admin/audit-logs/?search=ad$stamp', token: root);
    expect(((log as Map<String, dynamic>)['count'] as int) >= 3, isTrue);
  });
}
