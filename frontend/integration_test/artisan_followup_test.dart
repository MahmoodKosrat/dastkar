/// Phase 2 follow-up on a device or emulator, against a disposable server: the wizard's
/// leave protection and draft resume, the selling restriction screen, and reusing an
/// earlier application. Same demo accounts and defines as `artisan_emulator_test.dart`
/// (demo.admin with manage_artisans). It registers accounts and changes data.
library;

import 'dart:convert';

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

final _marks = RegExp('[${String.fromCharCode(0x2066)}-${String.fromCharCode(0x2069)}]');
Finder textLike(String part) => find.byWidgetPredicate(
  (w) => w is Text && (w.data ?? '').replaceAll(_marks, '').contains(part),
);

Future<(int, dynamic)> call(String method, String path, {String? token, Map<String, Object?>? body}) async {
  final request = http.Request(method, Uri.parse('$apiBaseUrl/$path'))
    ..headers['content-type'] = 'application/json';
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

  testWidgets('leave protection, restriction screen and reusing an application', (tester) async {
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    var n = 0;
    Future<(String, String)> register(String tag) async {
      final email = '$tag$stamp@example.test';
      final (code, body) = await call('POST', 'auth/register/', body: {
        'email': email,
        'full_name': 'FU $tag',
        'phone_number': '07$digits${++n}',
        'password': _password,
      });
      expect(code, 201, reason: '$body');
      return (email, (body as Map<String, dynamic>)['access'] as String);
    }

    final (_, categories) = await call('GET', 'catalog/categories/');
    final categoryId = (categories as Map<String, dynamic>)['results'][0]['id'];
    final (_, detail) = await call('GET', 'catalog/categories/$categoryId/');
    final sub = (detail as Map<String, dynamic>)['subcategories'][0]['id'] as int;
    final reviewer = await login('demo.admin@example.com');

    Future<int> applied(String token, String name) async {
      await call('POST', 'artisans/application/', token: token, body: {});
      final (code, _) = await call('PATCH', 'artisans/application/', token: token, body: {
        'business_name': name, 'description': 'Handmade goods', 'operates_from': 'home',
        'city': 'Erbil', 'district': 'Ankawa', 'public_phone': '07501234567',
        'accept_terms': true, 'accept_public_phone': true, 'specialties': [sub],
      });
      expect(code, 200);
      final (_, sent) = await call('POST', 'artisans/application/submit/', token: token, body: {});
      return (sent as Map<String, dynamic>)['id'] as int;
    }

    // Prepared through the API: an approved Artisan and a rejected applicant.
    final (_, approvedToken) = await register('approved');
    final approvedApp = await applied(approvedToken, 'FU Clay $stamp');
    final (code, _) = await call('POST', 'admin/artisans/applications/$approvedApp/approve/', token: reviewer, body: {
      'specialties': [{'subcategory': sub, 'approved': true, 'reason': ''}],
    });
    expect(code, 200);
    final (rejectedEmail, rejectedToken) = await register('rejected');
    final rejectedApp = await applied(rejectedToken, 'FU Rejected $stamp');
    await call('POST', 'admin/artisans/applications/$rejectedApp/reject/', token: reviewer, body: {'message': 'Photos are unclear'});
    final (leaverEmail, leaverToken) = await register('leaver');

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

    // 1. Leaving the wizard with unsaved typing, then resuming after signing out and in.
    await until(tester, find.text('Sign in'));
    await signIn(leaverEmail);
    await tap(tester, find.text('Become an Artisan'));
    await until(tester, textLike('Step 1 / 5'));
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, textLike('Step 2 / 5'));
    await fillAt(tester, {0: 'Leave Test Co'});
    await tester.pageBack();
    await until(tester, find.text('Leave without saving?'));
    await tap(tester, find.text('Keep editing'));
    expect(find.text('Leave Test Co'), findsOneWidget);
    await tester.pageBack();
    await until(tester, find.text('Leave without saving?'));
    await tap(tester, find.text('Save draft and leave'));
    await until(tester, find.text('Resume your application'));
    final (_, saved) = await call('GET', 'artisans/application/', token: leaverToken);
    expect((saved as Map<String, dynamic>)['business_name'], 'Leave Test Co');
    await signOut();
    await signIn(leaverEmail);
    await tap(tester, find.text('Resume your application'));
    await until(tester, textLike('Step 1 / 5'));
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('Leave Test Co')); // the draft survived signing out and in
    await tester.pageBack(); // nothing changed since the last save: no question
    await until(tester, find.text('Resume your application'));
    await signOut();

    // 2. Restricting and restoring selling as a reviewer.
    await signIn('demo.admin@example.com');
    await tap(tester, find.text('Artisan Applications'));
    await tap(tester, find.widgetWithText(ChoiceChip, 'Approved'));
    await tap(tester, find.text('FU Clay $stamp'));
    await until(tester, find.text('Selling status'));
    expect(find.text('Eligible to publish'), findsOneWidget);
    await tap(tester, button<OutlinedButton>('Restrict selling'));
    await until(tester, find.text('Reason (shown to the Artisan)'));
    await tap(tester, button<FilledButton>('Restrict selling'));
    await until(tester, find.text('This is required.')); // a reason is mandatory
    await tap(tester, button<OutlinedButton>('Restrict selling'));
    await fillAt(tester, {find.byType(TextFormField).evaluate().length - 1: 'Checking complaints'}); // the dialog's field is the last
    await tap(tester, button<FilledButton>('Restrict selling'));
    await until(tester, find.text('Not eligible to publish'));
    final (_, mine) = await call('GET', 'artisans/me/', token: approvedToken);
    expect((mine as Map<String, dynamic>)['profile']['restricted'], true);
    expect(mine['unread_notifications'], greaterThan(0));
    final (_, notices) = await call('GET', 'artisans/notifications/', token: approvedToken);
    expect((notices as List<dynamic>).first['kind'], 'selling_restricted');
    expect(find.text('Restriction history'), findsOneWidget);
    await tap(tester, button<FilledButton>('Restore selling'));
    await until(tester, find.text('Restore selling for this Artisan?'));
    await tap(tester, button<FilledButton>('Restore selling'));
    await until(tester, find.text('Eligible to publish'));
    final (_, after) = await call('GET', 'artisans/me/', token: approvedToken);
    expect((after as Map<String, dynamic>)['profile']['restricted'], false);
    await signOut();

    // 3. A rejected applicant sees the history and starts from the earlier details.
    await signIn(rejectedEmail);
    await tap(tester, find.text('Application status'));
    await until(tester, find.text('Photos are unclear'));
    await tap(tester, button<FilledButton>('Apply again'));
    await until(tester, find.text('Your earlier business details are filled in. Check them and accept the terms again.'));
    await tap(tester, button<FilledButton>('Continue'));
    await until(tester, find.text('FU Rejected $stamp'));
    final (_, copy) = await call('GET', 'artisans/application/', token: rejectedToken);
    expect((copy as Map<String, dynamic>)['terms_accepted'], false); // consent is asked again
    expect(copy['status'], 'draft');
  });
}
