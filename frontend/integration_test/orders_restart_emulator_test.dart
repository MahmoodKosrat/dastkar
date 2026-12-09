/// Checkout recovery across a real app restart, on a device or emulator, against a disposable server.
/// Run it twice, as two separate app launches, with the same `--dart-define` values:
///   STAGE=a  signs in and places an order whose answer is lost (the server makes it, the app never
///            sees the answer), then the process ends;
///   STAGE=b  starts the app again from its secure storage: the sign-in and the unanswered order are
///            still there, "Check status" finds the order, and exactly one exists.
/// Also needs `BUYER` (email), `PID` (a published product with stock) and `DEMO_PASSWORD`.
library;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, login, tap, until;

const _stage = String.fromEnvironment('STAGE');
const _buyer = String.fromEnvironment('BUYER');
const _password = String.fromEnvironment('DEMO_PASSWORD');
const _product = int.fromEnvironment('PID');

/// Forwards everything; for `POST orders/` the server answers and the app is told nothing came back.
class _Losing extends http.BaseClient {
  final _inner = http.Client();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final response = await _inner.send(request);
    if (request.method == 'POST' && request.url.path.endsWith('/orders/')) {
      await response.stream.drain<void>();
      throw http.ClientException('the answer was lost');
    }
    return response;
  }
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  String tr(T key) => key.text(AppLanguage.en);

  testWidgets('stage $_stage', (tester) async {
    const store = SecureStore();
    if (_stage == 'a') {
      final token = await login(_buyer);
      await call('DELETE', 'cart/', token: token);
      await call('POST', 'addresses/', token: token, body: {
        'recipient_name': 'Dara', 'phone': '+9647501112222', 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House 4',
      });
      await call('POST', 'cart/items/', token: token, body: {'product': _product, 'quantity': 1});
      final session = Session(ApiClient(store: store, client: _Losing()), store);
      await session.start();
      await session.login(_buyer, _password);
      await session.setLanguage(AppLanguage.en);
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      await tap(tester, find.byIcon(Icons.shopping_cart_outlined));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.coTitle)));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.coPlace)));
      final yes = find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, tr(T.coPlace)));
      await until(tester, yes);
      await tester.tap(yes.last);
      await until(tester, find.text(tr(T.coCheckStatus)));
      expect(find.text(tr(T.coPlace)), findsNothing); // frozen until it is resolved
      final (_, mine) = await call('GET', 'orders/', token: token);
      expect((mine as Map<String, dynamic>)['count'], 1, reason: 'the server made the order');
    } else {
      final session = Session(ApiClient(store: store), store);
      await session.start();
      expect(session.user?.email, _buyer, reason: 'the sign-in survived the restart');
      expect(session.cart.unconfirmed, isNotNull, reason: 'so did the unanswered order');
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      await tap(tester, find.byIcon(Icons.shopping_cart_outlined));
      await until(tester, find.text(tr(T.coCheckStatus)));
      await tap(tester, find.text(tr(T.coCheckStatus)));
      await tap(tester, find.text(tr(T.coCheckStatus))); // from the cart to checkout, then the lookup
      await until(tester, find.textContaining('DK-'));
      expect(session.cart.unconfirmed, isNull);
      final token = await login(_buyer);
      final (_, mine) = await call('GET', 'orders/', token: token);
      expect((mine as Map<String, dynamic>)['count'], 1, reason: 'recovered, never duplicated');
      await session.logout();
    }
  });
}
