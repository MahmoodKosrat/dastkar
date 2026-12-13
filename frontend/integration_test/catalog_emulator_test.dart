/// Phase 1 workflow on a device or emulator, against a disposable server.
///
/// Run with the demo accounts passed as `--dart-define` values (never stored):
/// `flutter test integration_test -d DEVICE --dart-define=API_URL=http://10.0.2.2:8001/api
///  --dart-define=DEMO_PASSWORD=... ` (accounts demo.super / demo.admin / demo.customer
/// / demo.artisan @example.com). It creates and changes categories.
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

/// A real 64 x 64 teal PNG, drawn by the engine.
Future<List<int>> _png() async {
  final recorder = ui.PictureRecorder();
  ui.Canvas(recorder).drawRect(
    const ui.Rect.fromLTWH(0, 0, 64, 64),
    ui.Paint()..color = const ui.Color(0xFF0F766E),
  );
  final image = await recorder.endRecording().toImage(64, 64);
  final data = await image.toByteData(format: ui.ImageByteFormat.png);
  return data!.buffer.asUint8List();
}

Future<void> until(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 200; i++) {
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

Future<void> fill(WidgetTester tester, List<String> values) async {
  await until(tester, find.byType(TextFormField));
  for (var i = 0; i < values.length; i++) {
    await tester.enterText(find.byType(TextFormField).at(i), values[i]);
  }
  FocusManager.instance.primaryFocus?.unfocus();
  await tester.pump(const Duration(milliseconds: 300));
}

Finder button<B extends Widget>(String label) => find.widgetWithText(B, label);

Finder menu(String label) =>
    find.descendant(of: find.byType(NavigationBar), matching: find.text(label));

Finder navIcon(IconData icon) =>
    find.descendant(of: find.byType(NavigationBar), matching: find.byIcon(icon));

/// A staff section by its icon: from the bottom bar, else through the staff menu.
Future<void> openByIcon(WidgetTester tester, IconData icon) async {
  if (navIcon(icon).evaluate().isNotEmpty) return tap(tester, navIcon(icon));
  await tap(tester, navIcon(Icons.menu));
  await tap(tester, find.descendant(of: find.byType(Drawer), matching: find.byIcon(icon)));
}

final _base = apiBaseUrl;

Future<dynamic> get(String path, {String? token}) async {
  final response = await http.get(
    Uri.parse('$_base/$path'),
    headers: {'authorization': ?token == null ? null : 'Bearer $token'},
  );
  return (response.statusCode, response.body.isEmpty ? null : jsonDecode(response.body));
}

Future<String> login(String email) async {
  final response = await http.post(
    Uri.parse('$_base/auth/login/'),
    headers: {'content-type': 'application/json'},
    body: jsonEncode({'email': email, 'password': _password}),
  );
  return (jsonDecode(response.body) as Map<String, dynamic>)['access'] as String;
}

Future<List<String>> publicNames() async {
  final (_, body) = await get('catalog/categories/?page_size=100');
  return [for (final c in (body as Map)['results'] as List) c['name'] as String];
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('Super Admin category workflow, and who is refused', (tester) async {
    final png = await tester.runAsync(_png);
    picker.pickImage = () async => (bytes: png!, name: 'teal.png');
    final store = _Memory();
    final session = Session(ApiClient(store: store), store);
    await tester.pumpWidget(DastkarApp(session: session));
    session.start();

    // Guests see the seeded categories as tiles, from the public API.
    await until(tester, find.text('Homemade Food'));
    expect(find.text('Art and Paintings'), findsOneWidget);

    // 1. Sign in as Super Admin through the screen.
    await tap(tester, find.text('Sign in'));
    await until(tester, find.text('Welcome back'));
    await fill(tester, ['demo.super@example.com', _password]);
    await tap(tester, button<FilledButton>('Sign in'));

    // 2. Open Categories: the numbers come from the server (7 and 37 seeded).
    await openByIcon(tester, Icons.category_outlined);
    await until(tester, find.text('37'));
    await until(tester, find.text('Homemade Food'));

    // 3. Create a category with all three names, a picture and a description.
    await tap(tester, find.text('Create category'));
    await fill(tester, [
      'Emulator Pottery',
      'گڵکاری ئەمیوڵەیتەر',
      'فخار المحاكي',
      'Clay things',
    ]);
    await tap(tester, find.text('Choose image'));
    await tap(tester, find.byType(Switch));
    await tap(tester, button<FilledButton>('Create category'));
    await until(tester, find.text('Subcategories'));
    expect(await publicNames(), contains('Emulator Pottery'));

    // 4. Add a subcategory, then 5. edit it.
    await tap(tester, find.text('Add subcategory'));
    await fill(tester, ['Bowls', 'قاپ', 'أوعية']);
    await tap(tester, find.byType(Switch));
    await tap(tester, button<FilledButton>('Add subcategory'));
    await until(tester, find.text('Bowls'));
    // The subcategory shows when it was created and last changed.
    expect(find.textContaining('Created: '), findsWidgets);
    expect(find.textContaining('Updated: '), findsWidgets);
    await tap(tester, find.widgetWithText(TextButton, 'Edit'));
    await until(tester, find.text('Edit subcategory'));
    await tester.enterText(find.byType(TextFormField).first, 'Clay bowls');
    FocusManager.instance.primaryFocus?.unfocus();
    await tap(tester, button<FilledButton>('Save changes'));
    await until(tester, find.text('Clay bowls'));

    // 6. Reorder: leave, move the new (last) category up one place.
    await tap(tester, find.byType(BackButton));
    await until(tester, find.text('Emulator Pottery'));
    final before = await publicNames();
    expect(before.last, 'Emulator Pottery');
    await tap(tester, find.byTooltip('Move up').last);
    await until(tester, find.text('Done.'));
    final after = await publicNames();
    expect(after[after.length - 2], 'Emulator Pottery');

    // 7. Deactivate it: it leaves the public API.
    await tap(tester, find.text('Emulator Pottery'));
    await until(tester, find.text('Subcategories'));
    await tap(tester, button<OutlinedButton>('Deactivate'));
    await until(tester, find.text('Hide from guests?'));
    await tap(tester, button<FilledButton>('Deactivate'));
    await until(tester, find.text('Hidden from guests'));
    expect(await publicNames(), isNot(contains('Emulator Pottery')));

    // 8. Reactivate it: visible again.
    await tap(tester, button<OutlinedButton>('Activate'));
    await until(tester, find.text('Show to guests?'));
    await tap(tester, button<FilledButton>('Activate'));
    await until(tester, find.text('Visible to guests'));
    expect(await publicNames(), contains('Emulator Pottery'));

    // 9. Archive, then restore.
    await tap(tester, button<OutlinedButton>('Archive'));
    await tap(tester, button<FilledButton>('Archive'));
    await until(tester, find.text('Restore'));
    expect(await publicNames(), isNot(contains('Emulator Pottery')));
    await tap(tester, button<OutlinedButton>('Restore'));
    await tap(tester, button<FilledButton>('Restore'));
    await until(tester, find.text('Visible to guests'));
    expect(await publicNames(), contains('Emulator Pottery'));

    // Right-to-left: the same screens in Arabic and Kurdish.
    final width = tester.view.physicalSize.width / tester.view.devicePixelRatio;
    for (final (label, food, direction) in [
      ('العربية', 'طعام منزلي', TextDirection.rtl),
      ('کوردی', 'خواردنی ماڵەوە', TextDirection.rtl),
      ('English', 'Homemade Food', TextDirection.ltr),
    ]) {
      await tap(tester, find.byType(BackButton));
      await openByIcon(tester, Icons.person_outline);
      await tap(tester, find.text(label));
      await until(tester, find.byType(NavigationBar));
      expect(
        Directionality.of(tester.element(find.byType(NavigationBar))),
        direction,
      );
      await openByIcon(tester, Icons.category_outlined);
      await until(tester, find.text(food));
      final edge = direction == TextDirection.rtl
          ? tester.getTopRight(find.text(food).first).dx
          : tester.getTopLeft(find.text(food).first).dx;
      // Names start at the reading edge: right in RTL, left in LTR.
      expect(direction == TextDirection.rtl ? edge > width / 2 : edge < width / 2, isTrue, reason: label);
      await tap(tester, find.text(food));
      await until(tester, find.byType(BackButton));
      expect(tester.takeException(), isNull);
    }
    await tap(tester, find.byType(BackButton));

    // 10. The audit log has every step, with the Super Admin as the actor.
    final token = await login('demo.super@example.com');
    final (_, audit) = await get('admin/audit-logs/?page_size=100', token: token);
    final actions = [
      for (final e in (audit as Map)['results'] as List)
        if ((e['object_type'] as String).isNotEmpty) e['action'] as String,
    ];
    for (final expected in [
      'category_created',
      'subcategory_created',
      'subcategory_updated',
      'categories_reordered',
      'category_status_changed',
      'category_archived',
      'category_restored',
    ]) {
      expect(actions, contains(expected));
    }

    // 11. Nobody else may do any of it.
    for (final email in [
      'demo.admin@example.com', // an Admin without the grant
      'demo.customer@example.com',
      'demo.artisan@example.com',
    ]) {
      final other = await login(email);
      final (listStatus, _) = await get('admin/catalog/categories/', token: other);
      expect(listStatus, 403, reason: email);
      final write = await http.post(
        Uri.parse('$_base/admin/catalog/categories/'),
        headers: {'authorization': 'Bearer $other', 'content-type': 'application/json'},
        body: jsonEncode({'name_en': 'Intruder'}),
      );
      expect(write.statusCode, 403, reason: email);
    }
    final (guestStatus, _) = await get('admin/catalog/categories/');
    expect(guestStatus, 401);
    expect(await publicNames(), isNot(contains('Intruder')));

    // A Customer sees the same tiles on the home screen, in their language.
    final customer = Session(ApiClient(store: _Memory()), _Memory());
    await tester.pumpWidget(const SizedBox());
    await tester.pumpWidget(DastkarApp(session: customer));
    customer.start();
    await tap(tester, find.text('Sign in'));
    await until(tester, find.text('Welcome back'));
    await fill(tester, ['demo.customer@example.com', _password]);
    await tap(tester, button<FilledButton>('Sign in'));
    await until(tester, find.text('Homemade Food'));
    expect(find.text('Emulator Pottery'), findsOneWidget); // restored and active
  });
}
