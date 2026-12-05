/// Phase 3 on a device or emulator, against a disposable server: Artisan Studio shop
/// management and the public storefront. Needs the demo accounts of
/// `artisan_emulator_test.dart` (demo.admin with manage_artisans, demo.artisan2 holding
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

  testWidgets('shop management, public storefront and refusals', (tester) async {
    final png = (await tester.runAsync(_png))!;
    picker.pickImage = () async => (bytes: png, name: 'work.png');
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final shopName = 'Shop $stamp';

    // 1. An Artisan created and approved with the existing API (as in Phase 2).
    final email = 'shop$stamp@example.test';
    final (code, reg) = await call('POST', 'auth/register/', body: {
      'email': email, 'full_name': 'Shop Owner', 'phone_number': '07${digits}1', 'password': _password,
    });
    expect(code, 201, reason: '$reg');
    final token = (reg as Map<String, dynamic>)['access'] as String;
    final reviewer = await login('demo.admin@example.com');
    final (_, cats) = await call('GET', 'catalog/categories/');
    final categoryId = (cats as Map<String, dynamic>)['results'][0]['id'];
    final (_, detail) = await call('GET', 'catalog/categories/$categoryId/');
    final sub = (detail as Map<String, dynamic>)['subcategories'][0]['id'] as int;
    await call('POST', 'artisans/application/', token: token, body: {});
    await call('PATCH', 'artisans/application/', token: token, body: {
      'business_name': shopName, 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil',
      'district': 'Ankawa', 'address_detail': 'Private Lane 7', 'public_phone': '07501234567',
      'accept_terms': true, 'accept_public_phone': true, 'specialties': [sub],
    });
    final upload = http.MultipartRequest('POST', Uri.parse('$apiBaseUrl/artisans/application/portfolio/'))
      ..headers['authorization'] = 'Bearer $token'
      ..files.add(http.MultipartFile.fromBytes('image', png, filename: 'old.png'));
    expect((await http.Response.fromStream(await upload.send())).statusCode, 201); // a private application picture
    final (_, submitted) = await call('POST', 'artisans/application/submit/', token: token, body: {});
    final appId = (submitted as Map<String, dynamic>)['id'];
    final (approve, _) = await call('POST', 'admin/artisans/applications/$appId/approve/', token: reviewer, body: {
      'specialties': [{'subcategory': sub, 'approved': true, 'reason': ''}],
    });
    expect(approve, 200);
    final (_, mine) = await call('GET', 'artisans/shop/', token: token);
    final slug = (mine as Map<String, dynamic>)['slug'] as String;
    expect(mine['application_pictures']['portfolio'], isNotEmpty);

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

    // 2. Artisan Studio: the shop panel with real data.
    await until(tester, find.text('Sign in'));
    await signIn(email);
    await tap(tester, menu('Artisan Studio'));
    await until(tester, find.text(shopName));
    expect(find.text('Visible to the public'), findsOneWidget);
    expect(find.text('Edit shop profile'), findsOneWidget);

    // 3. Edit the profile; upload a logo and a cover.
    await tap(tester, find.text('Edit shop profile'));
    await until(tester, find.text('Logo or profile picture (optional)'));
    await tap(tester, button<OutlinedButton>('Choose image').first);
    await tester.pump(const Duration(seconds: 2));
    await tap(tester, button<OutlinedButton>('Choose image').last);
    await tester.pump(const Duration(seconds: 2));
    await fillAt(tester, {1: 'Potter from Erbil'});
    await tap(tester, button<FilledButton>('Save changes'));
    await until(tester, find.text('Changes saved.'));
    final (_, afterEdit) = await call('GET', 'artisans/shop/', token: token);
    expect((afterEdit as Map<String, dynamic>)['bio'], 'Potter from Erbil');
    expect(afterEdit['logo'], isNotNull);
    expect(afterEdit['cover'], isNotNull);

    // 4. Portfolio: publish the private application picture explicitly, then add a new one.
    await tap(tester, find.text('Manage portfolio'));
    await until(tester, find.text('No pictures yet'));
    await tap(tester, button<OutlinedButton>('1'));
    await until(tester, find.text('Make this picture public?'));
    final (_, beforeConfirm) = await call('GET', 'artisans/shop/', token: token);
    expect((beforeConfirm as Map<String, dynamic>)['portfolio'], isEmpty); // nothing published before the confirmation
    await tap(tester, button<FilledButton>('Make public'));
    await until(tester, find.text('1 / 12'));
    await fillAt(tester, {0: 'Fresh bowl'});
    await tap(tester, find.text('Add a photo'));
    await until(tester, find.text('2 / 12'));
    await tester.pageBack();
    await tester.pumpAndSettle();

    // 5. Working hours and availability.
    await tap(tester, find.text('Working hours'));
    await until(tester, find.text('Monday'));
    await tap(tester, find.text('Add hours').first);
    await tap(tester, button<FilledButton>('Save changes'));
    await until(tester, find.text('Changes saved.'));
    await tap(tester, find.text('Vacation mode and availability'));
    await tap(tester, find.widgetWithText(ChoiceChip, 'On vacation'));
    await fillAt(tester, {0: 'Away this week'});
    await tap(tester, button<FilledButton>('Save changes'));
    await until(tester, find.text('Changes saved.'));
    final (_, vacation) = await call('GET', 'shops/$slug/');
    expect((vacation as Map<String, dynamic>)['availability']['state'], 'vacation');
    expect(vacation['working_hours']['mon'], [['09:00', '17:00']]);
    await tap(tester, find.text('Vacation mode and availability'));
    await tap(tester, find.widgetWithText(ChoiceChip, 'Open for business'));
    await tap(tester, button<FilledButton>('Save changes'));
    await until(tester, find.text('Changes saved.'));
    final (_, reopened) = await call('GET', 'shops/$slug/');
    expect((reopened as Map<String, dynamic>)['availability']['state'], 'open');
    await signOut();

    // 6. A guest finds the shop; nothing private is on screen or in the API answer.
    await tap(tester, find.text('Browse as guest'));
    await tap(tester, find.text('Artisans'));
    await until(tester, find.text(shopName));
    await tap(tester, find.text(shopName));
    await until(tester, find.text('Approved Artisan'));
    expect(find.textContaining('Potter from Erbil'), findsOneWidget);
    expect(find.text('Fresh bowl'), findsNothing); // captions show in the enlarged picture only
    await tester.ensureVisible(find.text('Products'));
    expect(find.text('No products yet. Products will appear here soon.'), findsOneWidget);
    expect(find.textContaining('Private Lane'), findsNothing);
    expect(find.textContaining(email), findsNothing);
    final (_, publicJson) = await call('GET', 'shops/$slug/');
    final text = jsonEncode(publicJson);
    for (final secret in ['Private Lane', email, '07${digits}1', 'private_media', 'restriction']) {
      expect(text.contains(secret), isFalse, reason: secret);
    }

    // 7. Refusals.
    expect((await call('PATCH', 'artisans/shop/', body: {'bio': 'x'})).$1, 401);
    final other = await login('demo.artisan2@example.com'); // the role without an approved profile
    expect((await call('GET', 'artisans/shop/', token: other)).$1, 403);
    expect((await call('PATCH', 'artisans/shop/', token: other, body: {'bio': 'x'})).$1, 403);
    expect((await call('PATCH', 'artisans/shop/', token: await login('demo.noperm@example.com'), body: {'bio': 'x'})).$1, 403);
    for (final field in ['slug', 'is_artisan', 'restricted_at', 'specialties']) {
      expect((await call('PATCH', 'artisans/shop/', token: token, body: {field: 1})).$1, 400, reason: field);
    }

    // 8. An administrative restriction cannot be overridden by the Artisan.
    final profileId = (mine['id'] as int);
    expect((await call('POST', 'admin/artisans/profiles/$profileId/restriction/', token: reviewer, body: {'reason': 'Checking'})).$1, 200);
    expect((await call('PATCH', 'artisans/shop/', token: token, body: {'availability': 'open', 'availability_message': 'Open!'})).$1, 200);
    expect((await call('GET', 'shops/$slug/')).$1, 404);
    final (_, ownerView) = await call('GET', 'artisans/shop/', token: token);
    expect((ownerView as Map<String, dynamic>)['availability']['state'], 'restricted');
    expect(ownerView['publicly_visible'], false);
    expect((await call('DELETE', 'admin/artisans/profiles/$profileId/restriction/', token: reviewer)).$1, 200);
    expect((await call('GET', 'shops/$slug/')).$1, 200);
  });
}
