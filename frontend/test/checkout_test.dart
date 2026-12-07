/// Checkout against a fake server: review, confirm, retries with the same key, account safety.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/screens/cart.dart';
import 'package:dastkar/screens/checkout.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show cartJson, line, open;
import 'fakes.dart';

class Server {
  int price = 9000;
  int addresses = 1;
  http.Response? Function()? answer; // instead of placing
  bool drop = false;
  Completer<void>? gate;
  final keys = <String>[];
  final bodies = <String>[];
  int previews = 0;

  Map<String, Object?> summary(String fulfillment, {String? number}) {
    final fee = fulfillment == 'delivery' ? 2500 : 0;
    return {
      'number': ?number,
      'shop': {'business_name': "Sara's Clay"},
      'fulfillment': fulfillment,
      'items': [
        {'product': 7, 'title': 'Blue bowl', 'quantity': 2, 'unit_price_iqd': price, 'line_total_iqd': 2 * price},
      ],
      'subtotal_iqd': 2 * price,
      'delivery_fee_iqd': fee,
      'total_iqd': 2 * price + fee,
    };
  }

  Future<http.Response> call(http.Request r) async {
    final body = r.body.isEmpty ? <String, Object?>{} : jsonDecode(r.body) as Map<String, dynamic>;
    switch (r.url.path) {
      case '/api/cart/':
        return json(cartJson([line(7, 2)]));
      case '/api/addresses/':
        return json({
          'results': [
            for (var i = 1; i <= addresses; i++)
              {'id': i, 'recipient_name': 'Sara $i', 'phone': '+9647501112233', 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House $i', 'is_default': i == 1},
          ],
        });
      case '/api/orders/preview/':
        previews++;
        return json(summary(body['fulfillment'] as String));
      case '/api/orders/':
        keys.add(r.headers['idempotency-key']!);
        bodies.add(r.body);
        if (gate != null) await gate!.future;
        if (drop) throw http.ClientException('lost');
        return answer?.call() ?? json(summary(body['fulfillment'] as String, number: 'DK-000007'), 201);
      case '/api/auth/logout/':
        return http.Response('', 204);
    }
    throw StateError('unexpected request ${r.url}');
  }
}

void main() {
  Future<void> start(WidgetTester tester, Server server, {String language = 'en'}) async {
    phone(tester, const Size(390, 1600));
    final session = await fakeSession(server.call, user: account());
    await session.cart.load();
    await open(tester, session, CheckoutScreen(session: session), language: language);
  }

  Future<void> place(WidgetTester tester) async {
    await tapText(tester, 'Place order');
    expect(find.text('Place this order?'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, 'Place order').last);
    await tester.pump(const Duration(milliseconds: 500));
  }

  testWidgets('delivery: reviewed prices are sent back and the order number is shown', (tester) async {
    final server = Server();
    await start(tester, server);
    expect(find.textContaining('20,500'), findsOneWidget);
    await place(tester);
    await tester.pumpAndSettle();
    expect(jsonDecode(server.bodies.single), {
      'fulfillment': 'delivery',
      'address': 1,
      'payment_method': 'cod',
      'items': [
        {'product': 7, 'quantity': 2, 'unit_price_iqd': 9000},
      ],
      'delivery_fee_iqd': 2500,
      'total_iqd': 20500,
    });
    expect(server.keys.single, hasLength(32));
    expect(find.textContaining('DK-000007'), findsOneWidget);
  });

  testWidgets('pickup sends no address and no fee', (tester) async {
    final server = Server()..addresses = 0;
    await start(tester, server);
    expect(find.text('Add or choose a delivery address.'), findsOneWidget);
    expect(find.text('Place order'), findsNothing);
    await tapText(tester, 'Pickup');
    await place(tester);
    await tester.pumpAndSettle();
    final sent = jsonDecode(server.bodies.single) as Map<String, dynamic>;
    expect((sent['fulfillment'], sent['address'], sent['delivery_fee_iqd']), ('pickup', null, 0));
  });

  testWidgets('a lost answer freezes checkout and repeats the same key and body', (tester) async {
    final server = Server()..drop = true;
    await start(tester, server);
    await place(tester);
    await tester.pumpAndSettle();
    expect(find.text('Place order'), findsNothing);
    server
      ..drop = false
      ..answer = (() => failure('server_error', 500));
    await tapText(tester, 'Check again');
    server.answer = null;
    await tapText(tester, 'Check again');
    expect(server.keys.toSet(), hasLength(1));
    expect(server.bodies.toSet(), hasLength(1));
    expect(server.keys, hasLength(3));
    expect(find.textContaining('DK-000007'), findsOneWidget);
  });

  testWidgets('after a restart the same account recovers the order; another account sees nothing', (tester) async {
    phone(tester, const Size(390, 1600));
    final server = Server()..drop = true;
    final store = MemoryStore();
    final first = await fakeSession(server.call, user: account(), store: store);
    await first.cart.load();
    await open(tester, first, CheckoutScreen(session: first));
    await place(tester);
    await tester.pumpAndSettle();
    final saved = store.values['checkout_1']!;
    expect(saved, isNot(contains('Sara'))); // ids and prices only
    expect(saved, isNot(contains('9647')));
    await tester.pumpWidget(const SizedBox());

    // Another account on the same device.
    final other = await fakeSession(server.call, user: account(id: 2), store: store);
    expect(other.cart.unconfirmed, isNull);
    await other.logout();

    // The first account again, in a new app: the server answers with the order it already made.
    server
      ..drop = false
      ..answer = (() => json(server.summary('delivery', number: 'DK-000007'), 200));
    final again = await fakeSession(server.call, user: account(), store: store);
    expect(again.cart.unconfirmed, isNotNull);
    await open(tester, again, Scaffold(body: CartButton(session: again)));
    expect(find.text('!'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await open(tester, again, CartScreen(session: again));
    await tapText(tester, 'Check again'); // opens checkout
    await tapText(tester, 'Check again'); // repeats the submission
    expect(server.keys.toSet(), hasLength(1));
    expect(server.bodies.toSet(), hasLength(1));
    expect(find.textContaining('DK-000007'), findsOneWidget);
    expect(store.values.containsKey('checkout_1'), isFalse);
  });

  testWidgets('a changed price is explained, reviewed again and sent with a new key', (tester) async {
    final server = Server()..answer = (() => failure('price_changed', 409));
    await start(tester, server);
    server.price = 9500;
    await place(tester);
    await tester.pumpAndSettle();
    expect(find.text('Prices changed. Review the new total.'), findsOneWidget);
    expect(find.textContaining('21,500'), findsOneWidget);
    server.answer = null;
    await place(tester);
    await tester.pumpAndSettle();
    expect(server.keys.toSet(), hasLength(2));
  });

  testWidgets('two submissions at once send one request, and a switched account sees nothing', (tester) async {
    phone(tester, const Size(390, 1600));
    final server = Server()..gate = Completer<void>();
    final session = await fakeSession(server.call, user: account());
    await session.cart.load();
    await open(tester, session, CheckoutScreen(session: session));
    await place(tester);
    expect(await session.cart.placeOrder({}), isNull); // already sending
    expect(server.keys, hasLength(1));
    await session.logout();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.textContaining('DK-000007'), findsNothing);
    expect(session.cart.unconfirmed, isNull);
    expect(session.cart.placing, isFalse);
  });

  testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
    for (final language in ['ckb', 'ar']) {
      await start(tester, Server(), language: language);
      expect(find.text(T.coPlace.text(AppLanguage.values.firstWhere((l) => l.name == language))), findsOneWidget);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
