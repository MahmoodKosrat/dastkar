/// Checkout against a fake server: review, confirm, simulated payment, recovery, account safety.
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
  bool placed = false; // the server holds an order for the key
  String payment = 'unpaid';
  String status = 'pending';
  String reason = '';
  final lookups = <String>[];
  final abandoned = <String>[];
  final payments = <String>[];
  bool expirePayment = false;

  Map<String, Object?> order({bool simulated = false}) => {
    ...summary('delivery', number: 'DK-000007'),
    'id': 7,
    'status': status,
    'payment_method': simulated ? 'simulated' : 'cod',
    'payment_status': payment,
    'can_pay': simulated && status == 'pending' && payment != 'paid',
    'can_cancel': status == 'pending',
    'expires_at': status == 'pending' ? '2026-12-07T18:30:00Z' : null,
    'cancel_reason': reason,
  };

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
        if (r.method == 'GET') return json({'count': 0, 'next': null, 'results': []});
        keys.add(r.headers['idempotency-key']!);
        bodies.add(r.body);
        if (gate != null) await gate!.future;
        if (drop) throw http.ClientException('lost');
        return answer?.call() ??
            json({...order(simulated: body['payment_method'] == 'simulated'), 'fulfillment': body['fulfillment']}, 201);
      case '/api/orders/lookup/':
        lookups.add(r.headers['idempotency-key']!);
        if (drop) throw http.ClientException('lost');
        return placed ? json(order()) : failure('not_found', 404);
      case '/api/orders/abandon/':
        abandoned.add(r.headers['idempotency-key']!);
        return placed ? json(order()) : http.Response('', 204);
      case '/api/orders/7/':
        return json(order(simulated: true));
      case '/api/orders/7/pay/':
        payments.add(body['outcome'] as String);
        if (expirePayment) {
          status = 'cancelled';
          payment = 'voided';
          reason = 'payment_expired';
          return failure('order_expired', 409);
        }
        payment = body['outcome'] == 'success' ? 'paid' : 'failed';
        return json(order(simulated: true));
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
      'driver_disclosure': 'v1', // the delivery notice this app showed
      'items': [
        {'product': 7, 'quantity': 2, 'unit_price_iqd': 9000},
      ],
      'delivery_fee_iqd': 2500,
      'total_iqd': 20500,
    });
    expect(server.keys.single, hasLength(32));
    expect(find.textContaining('DK-000007'), findsOneWidget);
  });

  testWidgets('the placed order leads to My orders', (tester) async {
    await start(tester, Server());
    await place(tester);
    await tester.pumpAndSettle();
    await tapText(tester, 'My orders');
    expect(find.text('No orders in progress'), findsOneWidget);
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
    expect(sent.containsKey('driver_disclosure'), isFalse, reason: 'nothing is shared with a Driver for pickup');
  });

  testWidgets('after a lost answer, checking creates nothing; sending again is explicit', (tester) async {
    final server = Server()..drop = true;
    await start(tester, server);
    await place(tester);
    await tester.pumpAndSettle();
    expect(find.text('Place order'), findsNothing);
    expect(find.text('Send again'), findsNothing); // not before a check
    server.drop = false;
    await tapText(tester, 'Check status');
    await tapText(tester, 'Check status');
    expect((server.lookups.length, server.bodies.length), (2, 1)); // nothing was sent again
    expect(find.textContaining('No order was found'), findsOneWidget);
    await tapText(tester, 'Send again');
    expect(server.keys.toSet(), hasLength(1));
    expect(server.bodies.toSet(), hasLength(1));
    expect(find.textContaining('DK-000007'), findsOneWidget);
  });

  testWidgets('an unanswered order saved by the earlier app is sent again exactly as it was', (tester) async {
    phone(tester, const Size(390, 1600));
    final saved = {
      'fulfillment': 'delivery',
      'address': 1,
      'payment_method': 'cod',
      'items': [
        {'product': 7, 'quantity': 2, 'unit_price_iqd': 9000},
      ],
      'delivery_fee_iqd': 2500,
      'total_iqd': 20500,
    };
    final store = MemoryStore()..values['checkout_1'] = jsonEncode({'key': 'k' * 32, 'body': saved});
    final server = Server();
    final session = await fakeSession(server.call, user: account(), store: store);
    await open(tester, session, CheckoutScreen(session: session));
    await tapText(tester, 'Check status');
    await tapText(tester, 'Send again');
    // Adding the disclosure now would change the request's fingerprint and be refused.
    expect(jsonDecode(server.bodies.single), saved);
  });

  testWidgets('a check that finds the order shows it', (tester) async {
    final server = Server()..drop = true;
    await start(tester, server);
    await place(tester);
    await tester.pumpAndSettle();
    server
      ..drop = false
      ..placed = true;
    await tapText(tester, 'Check status');
    expect(server.bodies, hasLength(1));
    expect(find.textContaining('DK-000007'), findsOneWidget);
  });

  testWidgets('giving up retires the key and the next order gets a new one', (tester) async {
    final server = Server()..drop = true;
    await start(tester, server);
    await place(tester);
    await tester.pumpAndSettle();
    server.drop = false;
    await tapText(tester, 'Check status');
    await tapText(tester, 'Give up this attempt');
    expect(server.abandoned, server.keys);
    expect(server.bodies, hasLength(1));
    await place(tester);
    await tester.pumpAndSettle();
    expect(server.keys.toSet(), hasLength(2));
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

    server
      ..drop = false
      ..placed = true;
    final again = await fakeSession(server.call, user: account(), store: store);
    expect(again.cart.unconfirmed, isNotNull);
    await open(tester, again, Scaffold(body: CartButton(session: again)));
    expect(find.text('!'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    await open(tester, again, CartScreen(session: again));
    await tapText(tester, 'Check status'); // opens checkout
    await tapText(tester, 'Check status'); // looks it up
    expect(server.lookups, server.keys);
    expect(server.bodies, hasLength(1));
    expect(find.textContaining('DK-000007'), findsOneWidget);
    expect(store.values.containsKey('checkout_1'), isFalse);
  });

  testWidgets('simulated payment: decline, retry and success', (tester) async {
    final server = Server();
    await start(tester, server);
    await tapText(tester, 'Online (simulated)');
    expect(find.textContaining('no card is asked for'), findsOneWidget);
    await place(tester);
    await tester.pumpAndSettle();
    expect(jsonDecode(server.bodies.single)['payment_method'], 'simulated');
    expect(find.textContaining('Pay before'), findsOneWidget);
    await tapText(tester, 'Simulate declined payment');
    expect(find.text('Payment: declined. You can try again.'), findsOneWidget);
    await tapText(tester, 'Simulate successful payment');
    expect(server.payments, ['decline', 'success']);
    expect(find.text('Payment: paid (simulated)'), findsOneWidget);
    expect(find.text('Simulate successful payment'), findsNothing);
    expect(find.textContaining('Pay before'), findsNothing);
    expect(find.textContaining('does not confirm before'), findsOneWidget); // a new deadline
    expect(find.byType(TextField), findsNothing); // no card field anywhere
  });

  testWidgets('a payment after the deadline says the order expired', (tester) async {
    final server = Server()..expirePayment = true;
    await start(tester, server);
    await tapText(tester, 'Online (simulated)');
    await place(tester);
    await tester.pumpAndSettle();
    await tapText(tester, 'Simulate successful payment');
    expect(find.text('This order was not paid in time and was cancelled.'), findsOneWidget);
    expect(find.text('Simulate successful payment'), findsNothing);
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
