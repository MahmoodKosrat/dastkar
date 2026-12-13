/// Phase 5 on a device or emulator, against a disposable server: a guest browses, searches,
/// filters and sorts; opens a product and a shop; is asked to sign in when saving; a Customer
/// saves a product and a shop, finds them in Favorites and removes them; a product that is
/// hidden afterwards cannot leak through discovery or favorites.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, with the catalog seeded
/// (`seed_catalog`), and the same `--dart-define` values as the other emulator tests
/// (`DEMO_PASSWORD` is the password of every account used here, including the Super Admin).
/// It registers accounts and changes data; pictures come from a stand-in.
library;

import 'dart:convert';
import 'dart:ui' as ui;

import 'package:dastkar/api.dart';
import 'package:dastkar/main.dart';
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

/// A section of the signed-in app: from the bottom bar, else through the staff menu.
Future<void> openSection(WidgetTester tester, String label) async {
  await until(tester, find.byType(NavigationBar));
  var entry = find.descendant(of: find.byType(NavigationBar), matching: find.text(label));
  if (entry.evaluate().isEmpty) {
    await tap(tester, find.descendant(of: find.byType(NavigationBar), matching: find.byIcon(Icons.menu)));
    entry = find.descendant(of: find.byType(Drawer), matching: find.widgetWithText(ListTile, label));
  }
  await tap(tester, entry);
}

Future<void> fillAt(WidgetTester tester, Map<int, String> values) async {
  await until(tester, find.byType(TextFormField));
  for (final e in values.entries) {
    await tester.enterText(find.byType(TextFormField).at(e.key), e.value);
  }
  FocusManager.instance.primaryFocus?.unfocus();
  await tester.pump(const Duration(milliseconds: 300));
}

/// The heart in the top screen's app bar (cards below it have hearts too).
Finder appBarHeart(IconData icon) => find.descendant(of: find.byType(AppBar).last, matching: find.byIcon(icon));

Finder button<B extends Widget>(String label) => find.widgetWithText(B, label);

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

Future<void> upload(String path, String token, List<int> bytes) async {
  final request = http.MultipartRequest('POST', Uri.parse('$apiBaseUrl/$path'))
    ..headers['authorization'] = 'Bearer $token'
    ..files.add(http.MultipartFile.fromBytes('image', bytes, filename: 'p.png'));
  final response = await http.Response.fromStream(await request.send());
  expect(response.statusCode, 201, reason: response.body);
}

Future<int> _optionId(String root, int definition, String key) async {
  final (_, body) = await call('GET', 'admin/catalog/attributes/$definition/', token: root);
  final options = (body as Map<String, dynamic>)['options'] as List<dynamic>;
  return options.cast<Map<String, dynamic>>().firstWhere((o) => o['key'] == key)['id'] as int;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('guest browsing, the sign-in prompt, saving and removing, and no leaks', (tester) async {
    final png = (await tester.runAsync(_png))!;
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final bowl = 'Bowl $stamp';
    final candle = 'Candle $stamp';
    final shopName = 'Shop $stamp';

    // 1. Data through the API: an approved Artisan with two published products, and a Customer.
    final (_, reg) = await call('POST', 'auth/register/', body: {
      'email': 'mk$stamp@example.test', 'full_name': 'Market Owner', 'phone_number': '07${digits}1', 'password': _password,
    });
    final artisan = (reg as Map<String, dynamic>)['access'] as String;
    final (_, cust) = await call('POST', 'auth/register/', body: {
      'email': 'cu$stamp@example.test', 'full_name': 'Market Customer', 'phone_number': '07${digits}2', 'password': _password,
    });
    final customerEmail = 'cu$stamp@example.test';
    expect((cust as Map<String, dynamic>)['access'], isNotNull);
    final root = await login('root@example.test');
    final (_, cats) = await call('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere((c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts') as Map<String, dynamic>;
    final (_, detail) = await call('GET', 'catalog/categories/${crafts['id']}/');
    final subs = ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>();
    final pottery = subs.firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int;
    final candles = subs.firstWhere((s) => s['name'] == 'Candles')['id'] as int;
    // A single-choice attribute for the whole category, created by the Super Admin.
    final key = 'finish_$stamp';
    final (_, def) = await call('POST', 'admin/catalog/attributes/', token: root, body: {
      'key': key, 'type': 'single', 'label_en': 'Finish', 'label_ckb': 'ک', 'label_ar': 'م', 'category': crafts['id'], 'is_active': false,
    });
    final defId = (def as Map<String, dynamic>)['id'] as int;
    for (final o in ['glossy', 'matte']) {
      final (code, _) = await call('POST', 'admin/catalog/attributes/$defId/options/', token: root, body: {
        'key': o, 'label_en': o == 'glossy' ? 'Glossy' : 'Matte', 'label_ckb': 'ک', 'label_ar': 'م',
      });
      expect(code, 201);
    }
    expect((await call('PATCH', 'admin/catalog/attributes/$defId/', token: root, body: {'is_active': true})).$1, 200);
    await call('POST', 'artisans/application/', token: artisan, body: {});
    await call('PATCH', 'artisans/application/', token: artisan, body: {
      'business_name': shopName, 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil', 'district': 'Ankawa',
      'public_phone': '07501234567', 'accept_terms': true, 'accept_public_phone': true, 'specialties': [pottery, candles],
    });
    final (_, submitted) = await call('POST', 'artisans/application/submit/', token: artisan, body: {});
    final (approve, _) = await call('POST', 'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/', token: root, body: {
      'specialties': [
        {'subcategory': pottery, 'approved': true, 'reason': ''},
        {'subcategory': candles, 'approved': true, 'reason': ''},
      ],
    });
    expect(approve, 200);
    Future<int> publish(String title, int sub, int price, int? discount, String finish) async {
      final (_, p) = await call('POST', 'artisans/products/', token: artisan, body: {
        'subcategory': sub, 'title': title, 'description': 'Handmade $title', 'price_iqd': price, 'discount_price_iqd': ?discount,
        'stock_quantity': 4, 'attributes': {'materials': 'Clay', key: finish},
      });
      final id = (p as Map<String, dynamic>)['id'] as int;
      await upload('artisans/products/$id/images/', artisan, png);
      final (code, body) = await call('POST', 'artisans/products/$id/publish/', token: artisan, body: {});
      expect(code, 200, reason: '$body');
      return id;
    }

    final bowlId = await publish(bowl, pottery, 15000, 12000, 'glossy');
    await publish(candle, candles, 8000, null, 'matte');
    final hiddenId = await publish('Hidden $stamp', pottery, 9000, null, 'glossy'); // matches the filter, but is hidden
    await call('POST', 'artisans/products/$hiddenId/hide/', token: artisan, body: {});

    // 2. A guest browses.
    final store = _Memory();
    final session = Session(ApiClient(store: store), store);
    await tester.pumpWidget(DastkarApp(session: session));
    session.start();
    await until(tester, find.text('Browse as guest'));
    await tap(tester, find.text('Browse as guest'));
    await until(tester, find.text(bowl));
    expect(find.text(candle), findsOneWidget);
    await tap(tester, find.text('Search products, shops, materials'));
    await until(tester, find.byType(TextField));
    await tester.enterText(find.byType(TextField).first, 'bowl');
    await tester.pump(const Duration(milliseconds: 700));
    await until(tester, find.text('Price: low to high'));
    await tester.pump(const Duration(seconds: 2));
    expect(find.text(bowl), findsOneWidget);
    expect(find.text(candle), findsNothing); // search narrows the list
    await tester.enterText(find.byType(TextField).first, '');
    await tester.pump(const Duration(milliseconds: 700));
    await until(tester, find.text(candle));
    await tap(tester, find.text('Price: low to high'));
    await tester.pump(const Duration(seconds: 2));
    final cheaper = tester.getTopLeft(find.text(candle)).dy;
    final dearer = tester.getTopLeft(find.text(bowl)).dy;
    expect(cheaper <= dearer, isTrue, reason: 'the candle (8,000) sorts before the discounted bowl (12,000)');
    await tap(tester, find.text('Handmade Crafts'));
    await tap(tester, find.text('Candles'));
    await tester.pump(const Duration(seconds: 2));
    expect(find.text(bowl), findsNothing);
    expect(find.text(candle), findsOneWidget);
    await tap(tester, find.text('Clear all'));
    await until(tester, find.text(bowl));
    await tap(tester, find.text('Filters')); // the filter sheet: a price ceiling uses the discounted price
    await until(tester, find.text('Highest price (IQD)'));
    await tester.enterText(find.widgetWithText(TextField, 'Highest price (IQD)'), '9000');
    await tap(tester, find.text('Show results'));
    await tester.pump(const Duration(seconds: 2));
    expect(find.text(bowl), findsNothing); // 12,000 after its discount
    expect(find.text(candle), findsOneWidget);
    await tap(tester, find.text('Clear all'));
    await until(tester, find.text(bowl));

    // The dynamic attribute filter, through the interface: Finish = Glossy keeps only the bowl.
    await tap(tester, find.text('Handmade Crafts'));
    await tap(tester, find.text('Filters'));
    await until(tester, find.text('Finish'));
    await tap(tester, find.text('Glossy'));
    await tap(tester, find.text('Show results'));
    await tester.pump(const Duration(seconds: 2));
    expect(find.text(bowl), findsOneWidget);
    expect(find.text(candle), findsNothing);
    expect(find.text('Hidden $stamp'), findsNothing); // hidden products never match
    final (_, byId) = await call('GET', 'products/?category=${crafts['id']}&attr=$defId:${await _optionId(root, defId, 'glossy')}');
    expect(((byId as Map<String, dynamic>)['results'] as List<dynamic>).map((p) => (p as Map<String, dynamic>)['title']), [bowl]);
    await tap(tester, find.text('Clear all'));
    await until(tester, find.text(candle));

    // 3. Product, shop and the guest prompt.
    await tap(tester, find.text(bowl));
    await until(tester, find.text('Sold by'));
    expect(find.textContaining('12,000'), findsWidgets);
    await tap(tester, appBarHeart(Icons.favorite_border));
    await until(tester, find.text('Sign in to save favorites'));
    await tap(tester, button<FilledButton>('Sign in'));
    await until(tester, find.text('Welcome back'));
    await fillAt(tester, {0: customerEmail, 1: _password});
    await tap(tester, button<FilledButton>('Sign in'));

    // 4. A Customer saves the product and the shop.
    await until(tester, find.text(bowl));
    await tap(tester, find.text(bowl));
    await until(tester, find.text('Sold by'));
    await tap(tester, appBarHeart(Icons.favorite_border));
    await until(tester, appBarHeart(Icons.favorite));
    await tap(tester, find.text('Open the shop'));
    await until(tester, find.text(shopName));
    await tap(tester, appBarHeart(Icons.favorite_border)); // the shop's own heart, not a product card's
    await until(tester, appBarHeart(Icons.favorite));
    final customerToken = await login(customerEmail);
    final (_, savedIds) = await call('GET', 'favorites/ids/', token: customerToken);
    expect(((savedIds as Map<String, dynamic>)['products'] as List<dynamic>), [bowlId]);
    expect(savedIds['shops'], hasLength(1));

    // 5. Favorites shows both; the Artisan then hides the bowl and nothing leaks.
    Navigator.of(tester.element(find.byType(Scaffold).first)).popUntil((r) => r.isFirst);
    await tester.pump(const Duration(seconds: 1));
    await tap(tester, find.text('Favorites'));
    await until(tester, find.text(bowl));
    await tap(tester, find.text('Shops'));
    await until(tester, find.text(shopName));
    await call('POST', 'artisans/products/$bowlId/hide/', token: artisan, body: {});
    final (_, afterHide) = await call('GET', 'products/?search=${Uri.encodeComponent(bowl)}');
    expect((afterHide as Map<String, dynamic>)['count'], 0);
    final (_, hiddenList) = await call('GET', 'favorites/products/', token: customerToken);
    final entry = ((hiddenList as Map<String, dynamic>)['results'] as List<dynamic>).single as Map<String, dynamic>;
    expect(entry.keys.toSet(), {'available', 'id', 'saved_at'}); // retained, but nothing about the listing
    final (savePublic, _) = await call('PUT', 'favorites/products/$bowlId/', token: customerToken);
    expect(savePublic, 404);
    await tap(tester, find.text('Products'));
    Navigator.of(tester.element(find.byType(Scaffold).first)).popUntil((r) => r.isFirst);
    await tap(tester, find.text('Favorites'));
    await until(tester, find.text('No longer available'));
    expect(find.text(bowl), findsNothing);
    await tap(tester, find.text('Remove'));
    await until(tester, find.text('No saved products yet'));
    final (_, left) = await call('GET', 'favorites/products/', token: customerToken);
    expect((left as Map<String, dynamic>)['count'], 0);
  });
}
