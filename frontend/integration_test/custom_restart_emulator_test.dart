/// Acceptance recovery across a real app restart, on a device or emulator, against a disposable server.
/// Run it twice, as two separate app launches, with the same `--dart-define` values:
///   STAGE=a  makes an Artisan, a Customer and a quoted request through the API, then accepts the quotation
///            in the app; the server makes the order but the app never sees the answer; the process ends;
///   STAGE=b  starts the app again from its secure storage: the sign-in is still there, the request names
///            its order, the order opens, and exactly one exists.
/// Also needs `TAG` (a fresh number for the account names) and `DEMO_PASSWORD`.
library;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:dastkar/widgets.dart' show BusyButton;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, login, tap, until;

const _stage = String.fromEnvironment('STAGE');
const _tag = String.fromEnvironment('TAG');
const _password = String.fromEnvironment('DEMO_PASSWORD');

/// Forwards everything; for an acceptance the server answers and the app is told nothing came back.
class _Losing extends http.BaseClient {
  final _inner = http.Client();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final response = await _inner.send(request);
    if (request.method == 'POST' && request.url.path.endsWith('/accept/')) {
      await response.stream.drain<void>();
      throw http.ClientException('the answer was lost');
    }
    return response;
  }
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  String tr(T key) => key.text(AppLanguage.en);
  const buyer = 'rb$_tag@example.test';

  Future<void> openRequest(WidgetTester tester) async {
    await tap(tester, find.text(tr(T.profile)));
    await tap(tester, find.text(tr(T.crTitle)));
  }

  testWidgets('stage $_stage', (tester) async {
    const store = SecureStore();
    if (_stage == 'a') {
      final (_, reg) = await call('POST', 'auth/register/', body: {
        'email': 'rm$_tag@example.test', 'full_name': 'Maker', 'phone_number': '07${_tag}1', 'password': _password,
      });
      final artisan = (reg as Map<String, dynamic>)['access'] as String;
      final root = await login('root@example.test');
      final (_, cats) = await call('GET', 'catalog/categories/');
      final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere((c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts') as Map<String, dynamic>;
      final (_, detail) = await call('GET', 'catalog/categories/${crafts['id']}/');
      final pottery = ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int;
      await call('POST', 'artisans/application/', token: artisan, body: {});
      await call('PATCH', 'artisans/application/', token: artisan, body: {
        'business_name': 'Restart $_tag', 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil', 'district': 'Ankawa',
        'public_phone': '07501234567', 'accept_terms': true, 'accept_public_phone': true, 'specialties': [pottery],
      });
      final (_, submitted) = await call('POST', 'artisans/application/submit/', token: artisan, body: {});
      await call('POST', 'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/', token: root, body: {
        'specialties': [
          {'subcategory': pottery, 'approved': true, 'reason': ''},
        ],
      });
      await call('PATCH', 'artisans/shop/', token: artisan, body: {'accepts_custom_orders': true, 'offers_pickup': true, 'pickup_instructions': 'Ring'});
      final (_, shop) = await call('GET', 'artisans/shop/', token: artisan);
      final (_, reg2) = await call('POST', 'auth/register/', body: {
        'email': buyer, 'full_name': 'Buyer', 'phone_number': '07${_tag}2', 'password': _password,
      });
      final token = (reg2 as Map<String, dynamic>)['access'] as String;
      final (_, request) = await call('POST', 'custom/requests/', token: token, body: {
        'shop': (shop as Map<String, dynamic>)['slug'], 'subcategory': pottery, 'title': 'Jug $_tag', 'description': 'Tall', 'quantity': 1,
      });
      final id = (request as Map<String, dynamic>)['id'] as int;
      await call('POST', 'custom/requests/$id/submit/', token: token, body: {});
      final (status, _) = await call('POST', 'custom/shop/requests/$id/quote/', token: artisan, body: {
        'unit_price_iqd': 18000, 'completion_days': 5, 'expected_revision': 0,
      });
      expect(status, 200);

      final session = Session(ApiClient(store: store, client: _Losing()), store);
      await session.start();
      await session.login(buyer, _password);
      await session.setLanguage(AppLanguage.en);
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      await openRequest(tester);
      await tap(tester, find.text('Jug $_tag'));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.crAccept)));
      await tap(tester, find.text(tr(T.coPickup)));
      await tap(tester, find.widgetWithText(BusyButton, tr(T.crAccept)));
      final yes = find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, tr(T.crAccept)));
      await until(tester, yes);
      await tester.tap(yes.last);
      await until(tester, find.text(tr(T.coCheckStatus)));
      expect(find.textContaining('do not know whether'), findsOneWidget);
      final (_, mine) = await call('GET', 'orders/', token: token);
      expect((mine as Map<String, dynamic>)['count'], 1, reason: 'the server made the order');
    } else {
      final session = Session(ApiClient(store: store), store);
      await session.start();
      expect(session.user?.email, buyer, reason: 'the sign-in survived the restart');
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      await openRequest(tester);
      await tap(tester, find.text(tr(T.crClosed))); // ordered: a closed request now
      await tap(tester, find.text('Jug $_tag'));
      await tap(tester, find.textContaining('View order'));
      await until(tester, find.text(tr(T.ordCustom)));
      final (_, mine) = await call('GET', 'orders/', token: await login(buyer));
      expect((mine as Map<String, dynamic>)['count'], 1, reason: 'recovered, never duplicated');
      await session.logout();
    }
  });
}
