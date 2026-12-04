/// Phase 2 workflow on a device or emulator, against a disposable server.
///
/// Needs the demo accounts demo.admin (manage_artisans), demo.noperm (manage_users
/// only) and demo.artisan2 (an Artisan) @example.com, all with the password passed as
/// `--dart-define=DEMO_PASSWORD=...`, plus `--dart-define=API_URL=http://10.0.2.2:8001/api`.
/// It registers accounts and changes data. The real photo picker is covered by hand;
/// here the picture comes from a stand-in so the run needs no gallery.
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
  ui.Canvas(recorder).drawRect(
    const ui.Rect.fromLTWH(0, 0, 96, 96),
    ui.Paint()..color = const ui.Color(0xFFE8A33D),
  );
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

final _marks = RegExp('[\u2066-\u2069]');

/// A Text containing [part], ignoring the invisible direction marks around numbers.
Finder textLike(String part) => find.byWidgetPredicate(
  (w) => w is Text && (w.data ?? '').replaceAll(_marks, '').contains(part),
);

Finder button<B extends Widget>(String label) => find.widgetWithText(B, label);

Finder menu(String label) =>
    find.descendant(of: find.byType(NavigationBar), matching: find.text(label));

final _base = apiBaseUrl;

Future<(int, dynamic)> call(String method, String path, {String? token, Map<String, Object?>? body}) async {
  final request = http.Request(method, Uri.parse('$_base/$path'))
    ..headers['content-type'] = 'application/json';
  if (token != null) request.headers['authorization'] = 'Bearer $token';
  if (body != null) request.body = jsonEncode(body);
  final response = await http.Response.fromStream(await request.send());
  return (response.statusCode, response.body.isEmpty ? null : jsonDecode(response.body));
}

Future<String> token(String email) async {
  final (_, body) = await call('POST', 'auth/login/', body: {'email': email, 'password': _password});
  return (body as Map<String, dynamic>)['access'] as String;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('Artisan registration, review, specialties and who is refused', (tester) async {
    final png = await tester.runAsync(_png);
    picker.pickImage = () async => (bytes: png!, name: 'work.png');
    final store = _Memory();
    final session = Session(ApiClient(store: store), store);
    await tester.pumpWidget(DastkarApp(session: session));
    session.start();

    Future<void> signIn(String email) async {
      await tap(tester, find.text('Sign in'));
      await until(tester, find.text('Welcome back'));
      await fillAt(tester, {0: email, 1: _password});
      await tap(tester, button<FilledButton>('Sign in'));
    }

    Future<void> signOut() async {
      await session.logout();
      await until(tester, find.text('Create account'));
    }

    // 1. Register as a Customer.
    await until(tester, find.text('Create account'));
    await tap(tester, find.text('Create account'));
    await until(tester, find.text('Choose your account type'));
    await tap(tester, button<FilledButton>('Customer'));
    await fillAt(tester, {0: 'Demo Customer One', 1: 'demo.customer1@example.com', 2: '07700000011', 3: _password});
    await tap(tester, button<FilledButton>('Create account'));
    await until(tester, find.text('Become an Artisan'));
    expect(menu('Artisan Studio'), findsNothing);
    await signOut();

    // 2. Register another account through the Artisan option: the wizard opens.
    await tap(tester, find.text('Create account'));
    await until(tester, find.text('Choose your account type'));
    await tap(tester, button<FilledButton>('Artisan'));
    await fillAt(tester, {0: 'Sara Clay Maker', 1: 'demo.sara@example.com', 2: '07700000012', 3: _password});
    await tap(tester, button<FilledButton>('Create account'));
    await until(tester, find.textContaining('Personal details'));

    // 3-4. The wizard: personal details, business, specialties across categories.
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Business or shop name'));
    await fillAt(tester, {0: "Sara's Clay Studio", 1: 'Hand-built pottery and candles from my home studio.', 2: '6'});
    await tap(tester, find.text('Home'));
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Search specialties'));
    await tap(tester, find.text('Handmade Crafts'));
    await tap(tester, find.text('Pottery and ceramics'));
    await tap(tester, find.text('Candles'));
    await tap(tester, find.text('Homemade Food'));
    await tap(tester, find.text('Cakes and desserts'));
    await until(tester, textLike('3 selected'));
    await tap(tester, button<FilledButton>('Continue'));

    // 5. A portfolio picture, then 6. save the draft and resume it.
    await until(tester, find.text('Public business phone number'));
    await fillAt(tester, {1: 'Ankawa', 2: 'House 12 (private)', 3: '07501234567'});
    await tap(tester, find.text('I understand this number will be shown to customers.'));
    await tap(tester, find.text('I can deliver'));
    await tap(tester, find.text('Add a photo'));
    await tap(tester, find.text('Save draft'));
    await until(tester, find.text('Resume your application'));
    await tap(tester, find.text('Resume your application'));
    await until(tester, find.textContaining('Personal details'));
    for (var i = 0; i < 3; i++) {
      await tap(tester, button<FilledButton>('Continue'));
      await tester.pump(const Duration(seconds: 1));
    }
    await until(tester, find.text('Public business phone number'));
    expect(find.text('Ankawa'), findsOneWidget); // the saved draft came back
    await tap(tester, button<FilledButton>('Continue'));

    // 7. Review, accept the terms and submit.
    await until(tester, find.text("Sara's Clay Studio"));
    await tap(tester, find.text('I accept the Artisan terms (draft).'));
    await tap(tester, button<FilledButton>('Submit application'));
    await until(tester, find.text('Waiting for review'));

    // 8. No Artisan privileges before approval.
    final sara = await token('demo.sara@example.com');
    var (_, me) = await call('GET', 'auth/me/', token: sara);
    expect((me as Map)['roles'], ['customer']);
    var (_, mine) = await call('GET', 'artisans/me/', token: sara);
    expect((mine as Map)['profile'], isNull);
    expect(mine['application']['status'], 'pending');
    expect((await call('GET', 'artisans/specialties/', token: sara)).$1, 404);
    await signOut();

    // 9-10. An administrator with manage_artisans reviews: one specialty is declined.
    await signIn('demo.admin@example.com');
    await tap(tester, menu('Artisan Applications'));
    await until(tester, find.text("Sara's Clay Studio"));
    await tap(tester, find.text("Sara's Clay Studio"));
    await until(tester, find.text('Approve'));
    expect(find.text('Sara Clay Maker'), findsOneWidget);
    expect(find.text('Message to the applicant'), findsOneWidget);
    await tap(tester, find.byType(Switch).last); // turn the last specialty off
    await fillAt(tester, {0: 'Cakes need a food licence check first'});
    await tap(tester, button<FilledButton>('Approve'));
    await until(tester, find.text('Approve this application?'));
    await tap(tester, button<FilledButton>('Approve').last);
    await until(tester, find.text('Decision saved.'));
    await signOut();

    // 11-13. The approved Artisan signs in again: Studio opens, Customer features stay.
    await signIn('demo.sara@example.com');
    await until(tester, menu('Artisan Studio'));
    expect(menu('Home'), findsOneWidget);
    expect(find.text('Homemade Food'), findsWidgets); // customer home tiles still there
    await tap(tester, menu('Artisan Studio'));
    await until(tester, find.text('My specialties'));
    expect(find.textContaining('Pottery and ceramics'), findsWidgets);
    expect(find.textContaining('Cakes and desserts'), findsNothing); // declined, not granted
    (_, me) = await call('GET', 'auth/me/', token: sara);
    expect((me as Map)['roles'], contains('artisan'));

    // 14. Request an additional specialty.
    await tap(tester, find.text('Request additional specialties'));
    await until(tester, find.text('Search specialties'));
    await tap(tester, find.text('Homemade Food'));
    await tap(tester, find.text('Bread and baked goods'));
    await tap(tester, button<FilledButton>('Request additional specialties'));
    await until(tester, find.text('Request sent.'));
    expect(find.text('Waiting for review'), findsWidgets);
    await signOut();

    // 15. Approve the request.
    await signIn('demo.admin@example.com');
    await tap(tester, menu('Artisan Applications'));
    await until(tester, find.text('Specialty requests'));
    await tap(tester, find.text('Specialty requests').last);
    await until(tester, find.textContaining('Bread and baked goods'));
    await tap(tester, button<FilledButton>('Approve'));
    await until(tester, find.text('No requests found'));
    await signOut();

    // 16. The approved list updates.
    await signIn('demo.sara@example.com');
    await tap(tester, menu('Artisan Studio'));
    await until(tester, find.textContaining('Bread and baked goods'));
    expect(find.text('Waiting for review'), findsNothing);
    final (_, specialties) = await call('GET', 'artisans/specialties/', token: sara);
    expect(((specialties as Map)['specialties'] as List).length, 3);
    expect(specialties['eligible_to_publish'], isTrue);

    // Right to left: the official names of the studio, in Kurdish and Arabic.
    for (final (language, studio) in [('العربية', 'مشغل الأُسْطَة'), ('کوردی', 'ستۆدیۆی دەستکار'), ('English', 'Artisan Studio')]) {
      await tap(tester, menu('Profile').evaluate().isNotEmpty ? menu('Profile') : find.byIcon(Icons.person_outline).last);
      await tap(tester, find.text(language));
      await until(tester, find.byType(NavigationBar));
      expect(find.descendant(of: find.byType(NavigationBar), matching: find.text(studio)), findsOneWidget);
      expect(
        Directionality.of(tester.element(find.byType(NavigationBar))),
        language == 'English' ? TextDirection.ltr : TextDirection.rtl,
      );
      expect(tester.takeException(), isNull);
    }
    await signOut();

    // 17. Who is refused.
    final customer = await token('demo.customer1@example.com');
    final noperm = await token('demo.noperm@example.com');
    final artisan2 = await token('demo.artisan2@example.com');
    final (_, listed) = await call('GET', 'admin/artisans/applications/', token: await token('demo.admin@example.com'));
    final appId = ((listed as Map)['results'] as List).first['id'];
    for (final other in [customer, noperm, artisan2]) {
      expect((await call('GET', 'admin/artisans/applications/', token: other)).$1, 403);
      expect((await call('POST', 'admin/artisans/applications/$appId/approve/', token: other, body: {'specialties': []})).$1, 403);
      // Someone else's application is hidden (404); staff accounts have no applications (403).
      expect((await call('GET', 'artisans/applications/$appId/', token: other)).$1, other == noperm ? 403 : 404);
    }
    expect((await call('GET', 'admin/artisans/summary/')).$1, 401);
    final portfolio = (mine['application']['portfolio'] as List).first['url'] as String;
    expect((await http.get(Uri.parse(portfolio))).statusCode, 401); // private pictures need a sign-in
    expect((await http.get(Uri.parse(portfolio), headers: {'authorization': 'Bearer $customer'})).statusCode, 404);
    expect((await http.get(Uri.parse(portfolio), headers: {'authorization': 'Bearer $sara'})).statusCode, 200);
    expect((await call('PATCH', 'artisans/application/', token: customer, body: {'status': 'approved'})).$1, 400);
  });
}
