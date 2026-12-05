/// Phase 4 on a device or emulator, against a disposable server: publishing a product,
/// the public product page, editing, hiding and the specialty limits. Needs the demo accounts of
/// `artisan_emulator_test.dart`, `seed_catalog` and `seed_attributes` run, (demo.admin with manage_artisans, demo.artisan2 holding
/// the Artisan role without an approved profile) and the same `--dart-define` values.
/// It registers accounts and changes data; pictures come from a stand-in.
library;

import 'dart:convert';
import 'dart:ui' as ui;

import 'package:dastkar/api.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/picker.dart' as picker;
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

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

Future<void> until(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 240; i++) {
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 50)));
    await tester.pump(const Duration(milliseconds: 300));
    if (finder.evaluate().isNotEmpty) return;
  }
  fail('Did not appear: $finder');
}

Future<void> tap(WidgetTester tester, Finder finder) async {
  await until(tester, finder);
  await tester.ensureVisible(finder.last);
  await tester.pump(const Duration(milliseconds: 500));
  await tester.tap(finder.last);
  await tester.pump(const Duration(milliseconds: 500));
}

Future<void> fillAt(WidgetTester tester, Map<int, String> values) async {
  await until(tester, find.byType(TextFormField));
  for (final e in values.entries) {
    await tester.enterText(find.byType(TextFormField).at(e.key), e.value);
  }
  FocusManager.instance.primaryFocus?.unfocus();
  await tester.pump(const Duration(milliseconds: 300));
}

Finder button<B extends Widget>(String label) => find.widgetWithText(B, label);

Finder menu(String label) => find.descendant(of: find.byType(NavigationBar), matching: find.text(label));

Future<(int, dynamic)> call(String method, String path, {String? token, Map<String, Object?>? body}) async {
  final request = http.Request(method, Uri.parse('$apiBaseUrl/$path'))..headers['content-type'] = 'application/json';
  if (token != null) request.headers['authorization'] = 'Bearer $token';
  if (body != null) request.body = jsonEncode(body);
  final response = await http.Response.fromStream(await request.send());
  return (response.statusCode, response.body.isEmpty ? null : jsonDecode(response.body));
}

Future<String> login(String email) async {
  final (_, body) = await call('POST', 'auth/login/', body: {'email': email, 'password': _password});
  return (body as Map<String, dynamic>)['access'] as String;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('publish, show, edit and hide a product; the specialty limit holds', (tester) async {
    final png = (await tester.runAsync(_png))!;
    picker.pickImage = () async => (bytes: png, name: 'bowl.png');
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final title = 'Bowl $stamp';

    // 1. An Artisan approved for Pottery only (Candles, in the same category, is refused).
    final email = 'prod$stamp@example.test';
    final (code, reg) = await call('POST', 'auth/register/', body: {
      'email': email, 'full_name': 'Product Owner', 'phone_number': '07${digits}2', 'password': _password,
    });
    expect(code, 201, reason: '$reg');
    final token = (reg as Map<String, dynamic>)['access'] as String;
    final reviewer = await login('demo.admin@example.com');
    final (_, cats) = await call('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere((c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts') as Map<String, dynamic>;
    final (_, detail) = await call('GET', 'catalog/categories/${crafts['id']}/');
    final subs = ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>();
    final pottery = subs.firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int;
    final candles = subs.firstWhere((s) => s['name'] == 'Candles')['id'] as int;
    await call('POST', 'artisans/application/', token: token, body: {});
    await call('PATCH', 'artisans/application/', token: token, body: {
      'business_name': 'Shop $stamp', 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil', 'district': 'Ankawa',
      'public_phone': '07501234567', 'accept_terms': true, 'accept_public_phone': true, 'specialties': [pottery, candles],
    });
    final (_, submitted) = await call('POST', 'artisans/application/submit/', token: token, body: {});
    final (approve, _) = await call('POST', 'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/', token: reviewer, body: {
      'specialties': [
        {'subcategory': pottery, 'approved': true, 'reason': ''},
        {'subcategory': candles, 'approved': false, 'reason': 'Not yet'},
      ],
    });
    expect(approve, 200);
    final (_, shopJson) = await call('GET', 'artisans/shop/', token: token);
    final slug = (shopJson as Map<String, dynamic>)['slug'] as String;

    final store = _Memory();
    final session = Session(ApiClient(store: store), store);
    await tester.pumpWidget(DastkarApp(session: session));
    session.start();

    Future<void> signIn(String who) async {
      await tap(tester, find.text('Sign in'));
      await until(tester, find.text('Welcome back'));
      await fillAt(tester, {0: who, 1: _password});
      await tap(tester, button<FilledButton>('Sign in'));
    }

    Future<void> signOut() async {
      await session.logout();
      await until(tester, find.text('Create account'));
    }

    // 2. Artisan Studio -> My Products -> a new product with the dynamic form.
    await until(tester, find.text('Sign in'));
    await signIn(email);
    await tap(tester, menu('Artisan Studio'));
    await until(tester, find.text('My Products'));
    await tap(tester, find.text('My Products'));
    await until(tester, find.text('You have no products yet.'));
    await tap(tester, find.text('Add product'));
    await until(tester, find.text('Handmade Crafts · Pottery and ceramics'));
    expect(find.text('Handmade Crafts · Candles'), findsNothing); // approved subcategories only
    await tap(tester, find.text('Handmade Crafts · Pottery and ceramics'));
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Product name'));
    await fillAt(tester, {0: title, 1: 'A hand-thrown bowl.'});
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Add a picture'));
    await tap(tester, find.text('Add a picture'));
    await until(tester, find.text('Make cover').evaluate().isEmpty ? find.byIcon(Icons.delete_outline) : find.text('Make cover'));
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Price (IQD)'));
    await fillAt(tester, {0: '15000', 1: '12000', 2: '5'});
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Materials *')); // required, from the server's schema
    await fillAt(tester, {0: 'Clay'});
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('This is how customers will see it.'));
    expect(find.text(title), findsWidgets);
    await tap(tester, find.widgetWithText(FilledButton, 'Publish'));
    await until(tester, find.text('Publish this product?'));
    final (_, before) = await call('GET', 'artisans/products/', token: token);
    expect(((before as Map<String, dynamic>)['results'] as List<dynamic>).first['status'], 'draft'); // nothing public before the confirmation
    await tap(tester, button<FilledButton>('Publish'));
    await until(tester, find.text('Product published.'));

    // 3. The server shows it publicly, picture included.
    final (publicCode, pub) = await call('GET', 'shops/$slug/products/');
    expect(publicCode, 200);
    final row = ((pub as Map<String, dynamic>)['results'] as List<dynamic>).single as Map<String, dynamic>;
    final productId = row['id'] as int;
    expect([row['title'], row['effective_price_iqd'], row['price_iqd']], [title, 12000, 15000]);
    final imageUrl = (row['cover'] as String).replaceFirst(RegExp(r'^https?://[^/]+/api/'), '');
    final image = await http.get(Uri.parse('$apiBaseUrl/$imageUrl'));
    expect((image.statusCode, image.headers['cache-control']), (200, 'private, no-store'));
    await signOut();

    // 4. A guest finds the shop, the product and its details; nothing private.
    await tap(tester, find.text('Browse as guest'));
    await tap(tester, find.text('Artisans'));
    await until(tester, find.text('Shop $stamp'));
    await tap(tester, find.text('Shop $stamp'));
    await until(tester, find.text(title));
    await tap(tester, find.text(title));
    await until(tester, find.text('Craft · Pottery'.replaceAll('Craft', 'Handmade Crafts').replaceAll('Pottery', 'Pottery and ceramics')));
    expect(find.text('Clay'), findsOneWidget);
    expect(find.text('In stock'), findsOneWidget);
    expect(find.textContaining(email), findsNothing);
    await tester.pageBack();
    await tester.pumpAndSettle();
    await tester.pageBack();
    await tester.pumpAndSettle();
    await tester.pageBack();
    await tester.pumpAndSettle();
    await signOut2(tester, session);

    // 5. Edit the listing from the Artisan's side.
    await signIn(email);
    await tap(tester, menu('Artisan Studio'));
    await tap(tester, find.text('My Products'));
    await tap(tester, find.text(title));
    await until(tester, find.text('Edit product'));
    await tap(tester, button<OutlinedButton>('Edit product'));
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Product name'));
    await fillAt(tester, {0: '$title v2'});
    await tap(tester, find.text('Save draft'));
    await until(tester, find.text('My Products'));
    final (_, edited) = await call('GET', 'products/$productId/');
    expect((edited as Map<String, dynamic>)['title'], '$title v2');

    // 6. Hide it: the page and the picture stop being served at once.
    await tap(tester, find.text('$title v2'));
    await until(tester, find.text('Hide'));
    await tap(tester, button<OutlinedButton>('Hide'));
    await until(tester, find.text('Hide this product?'));
    await tap(tester, button<FilledButton>('Hide'));
    await until(tester, find.text('Product hidden.'));
    expect((await call('GET', 'products/$productId/')).$1, 404);
    expect((await http.get(Uri.parse('$apiBaseUrl/$imageUrl'))).statusCode, 404);
    expect((await call('GET', 'shops/$slug/products/')).$2['results'], isEmpty);

    // 7. The specialty limit holds against direct requests too.
    expect((await call('POST', 'artisans/products/', token: token, body: {'subcategory': candles, 'title': 'x'})).$1, 400);
    expect((await call('POST', 'artisans/products/', token: await login('demo.noperm@example.com'), body: {'subcategory': pottery})).$1, 403);
    expect((await call('POST', 'artisans/products/', body: {'subcategory': pottery})).$1, 401);
    expect((await call('PATCH', 'artisans/products/$productId/', token: token, body: {'status': 'published'})).$1, 400);
    expect((await call('POST', 'artisans/products/$productId/publish/', token: await login('demo.artisan2@example.com'))).$1, 403);
  });
}

Future<void> signOut2(WidgetTester tester, Session session) async {
  await session.logout();
  await until(tester, find.text('Create account'));
}
