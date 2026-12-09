/// My Orders against a fake server: lists, details, payment, cancellation and account safety.
library;

import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/session.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'fakes.dart';

class Server {
  Server({this.status = 'pending', this.payment = 'unpaid', this.reason = ''});

  String status;
  String payment;
  String reason;
  bool simulated = true;
  String by = 'system';
  bool empty = false;
  bool down = false;
  Completer<void>? gate;
  DateTime? expiresAt;
  final calls = <String>[];
  final reads = <String>[];

  Map<String, Object?> order() => {
    'id': 7,
    'number': 'DK-000007',
    'status': status,
    'payment_method': simulated ? 'simulated' : 'cod',
    'payment_status': payment,
    'can_pay': simulated && status == 'pending' && (payment == 'unpaid' || payment == 'failed'),
    'can_cancel': status == 'pending',
    'fulfillment': 'delivery',
    'created_at': '2026-12-01T10:00:00Z',
    'expires_at': status == 'pending' ? expiresAt?.toUtc().toIso8601String() : null,
    'cancel_reason': reason,
    'shop': {'business_name': 'Hawler Clay', 'phone': '+9647501234567'},
    'address': {'recipient_name': 'Dara', 'phone': '+9647500000000', 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House 4'},
    'pickup': null,
    'items': [
      {'product': 1, 'title': 'Blue bowl', 'quantity': 2, 'unit_price_iqd': 9000, 'line_total_iqd': 18000},
    ],
    'subtotal_iqd': 18000,
    'delivery_fee_iqd': 2500,
    'total_iqd': 20500,
    'timeline': [
      {'at': '2026-12-01T10:00:00Z', 'from_status': '', 'status': 'pending', 'payment_status': 'unpaid', 'reason': '', 'by': 'customer'},
      if (status == 'cancelled' || status == 'rejected')
        {'at': '2026-12-02T10:00:00Z', 'from_status': 'pending', 'status': status, 'payment_status': payment, 'reason': reason, 'by': by},
    ],
  };

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (path == '/api/artisans/notifications/') {
      reads.add(r.url.query);
      return http.Response('', 204);
    }
    if (!path.startsWith('/api/orders/')) {
      return path == '/api/auth/logout/' ? http.Response('', 204) : failure('not_found', 404);
    }
    final query = r.url.query.isEmpty ? '' : '?${r.url.query}';
    calls.add('${r.method} ${path.substring(5)}$query');
    if (gate != null) await gate!.future;
    if (down) throw http.ClientException('down');
    if (path == '/api/orders/') {
      final past = r.url.queryParameters['state'] == 'past';
      final mine = !empty && past == (status == 'cancelled');
      return json({'count': mine ? 1 : 0, 'next': null, 'results': [if (mine) order()]});
    }
    if (path.endsWith('/pay/')) payment = 'paid';
    if (path.endsWith('/cancel/')) {
      payment = payment == 'paid' ? 'refunded' : 'voided';
      status = 'cancelled';
      reason = 'customer';
    }
    return json(order());
  }
}

void main() {
  Future<Session> start(WidgetTester tester, Server server, {Widget Function(Session)? screen, String language = 'en'}) async {
    phone(tester, const Size(390, 1800));
    final session = await fakeSession(server.call, user: account());
    await open(tester, session, screen?.call(session) ?? OrdersScreen(session: session), language: language);
    return session;
  }

  testWidgets('active and past orders, details and back', (tester) async {
    final server = Server();
    await start(tester, server);
    expect(find.text('Hawler Clay'), findsOneWidget);
    expect(find.text('Waiting for confirmation'), findsOneWidget);
    expect(find.textContaining('20,500'), findsOneWidget);
    await tapText(tester, 'Past');
    expect(find.text('No past orders'), findsOneWidget);
    await tapText(tester, 'Active');
    await tapText(tester, 'Hawler Clay');
    expect(find.textContaining('Blue bowl'), findsOneWidget);
    expect(find.text('House 4'), findsOneWidget);
    expect(find.textContaining('Order placed'), findsWidgets);
    expect(server.calls, contains('GET orders/7/'));
    server.calls.clear();
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(server.calls, ['GET orders/7/']); // only that order is read again
  });

  testWidgets('opening My Orders marks only the Customer order updates as seen', (tester) async {
    final server = Server();
    await start(tester, server);
    expect(server.reads, ['scope=orders']);
  });

  testWidgets('back from an order keeps the list and drops an order that moved to the other tab', (tester) async {
    final server = Server();
    await start(tester, server);
    await tapText(tester, 'Hawler Clay');
    await tapText(tester, 'Cancel order');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Cancel order')));
    await tester.pumpAndSettle();
    server.calls.clear();
    await tester.pageBack();
    await tester.pumpAndSettle();
    expect(server.calls, ['GET orders/7/']); // not the whole list again
    expect(find.text('Hawler Clay'), findsNothing);
    expect(find.text('No orders in progress'), findsOneWidget); // dropped without reloading the list
  });

  testWidgets('loading, error with retry, then empty', (tester) async {
    final server = Server()
      ..empty = true
      ..gate = Completer<void>();
    phone(tester, const Size(390, 1800));
    final session = await fakeSession(server.call, user: account());
    await open(tester, session, OrdersScreen(session: session));
    expect(find.bySemanticsLabel('Loading'), findsWidgets);
    server.down = true;
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.text('Try again'), findsOneWidget);
    server
      ..down = false
      ..gate = null;
    await tapText(tester, 'Try again');
    expect(find.text('No orders in progress'), findsOneWidget);
  });

  testWidgets('an unfinished payment is continued from the order', (tester) async {
    final server = Server(payment: 'failed');
    await start(tester, server, screen: (s) => OrderScreen(session: s, id: 7));
    await tapText(tester, 'Simulate successful payment');
    expect(find.text('Payment: paid (simulated)'), findsOneWidget);
    expect(find.text('Simulate successful payment'), findsNothing);
  });

  testWidgets('cancelling asks first, sends once and shows the refund', (tester) async {
    final server = Server(payment: 'paid');
    await start(tester, server, screen: (s) => OrderScreen(session: s, id: 7));
    await tapText(tester, 'Cancel order');
    await tapText(tester, 'Keep order');
    expect(server.calls, ['GET orders/7/']);
    await tapText(tester, 'Cancel order');
    server.gate = Completer<void>();
    await tester.tap(find.widgetWithText(FilledButton, 'Cancel order'));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.widgetWithText(OutlinedButton, 'Cancel order'), warnIfMissed: false);
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST orders/7/cancel/']);
    expect(find.text('You cancelled this order.'), findsOneWidget);
    expect(find.text('Payment: refunded (simulated)'), findsOneWidget);
    expect(find.text('Cancel order'), findsNothing);
  });

  testWidgets('an expired order says so and offers nothing', (tester) async {
    final server = Server(status: 'cancelled', payment: 'refunded', reason: 'confirmation_expired');
    await start(tester, server, screen: (s) => OrderScreen(session: s, id: 7));
    expect(find.textContaining('did not confirm in time'), findsWidgets);
    expect(find.text('Cancel order'), findsNothing);
    expect(find.text('Simulate successful payment'), findsNothing);
  });

  testWidgets('an answer for the previous account is not shown', (tester) async {
    final server = Server()..gate = Completer<void>();
    phone(tester, const Size(390, 1800));
    final session = await fakeSession(server.call, user: account());
    await open(tester, session, OrderScreen(session: session, id: 7));
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.textContaining('DK-000007'), findsNothing);
    expect(find.text('House 4'), findsNothing);
  });

  testWidgets('a rejection by the shop is shown with its reason', (tester) async {
    final server = Server(status: 'rejected', payment: 'voided', reason: 'No clay')..by = 'shop';
    await start(tester, server, screen: (s) => OrderScreen(session: s, id: 7));
    expect(find.textContaining('The shop rejected this order.'), findsWidgets);
    expect(find.textContaining('No clay'), findsWidgets);
    expect(find.text('Cancel order'), findsNothing);
    expect(find.text('Simulate successful payment'), findsNothing);
  });

  testWidgets('a list answer for the previous account is not shown', (tester) async {
    final server = Server()..gate = Completer<void>();
    final session = await start(tester, server);
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.text('Hawler Clay'), findsNothing);
  });

  testWidgets('the order is read again when its deadline passes', (tester) async {
    final server = Server()..expiresAt = DateTime.now().add(const Duration(minutes: 1));
    await start(tester, server, screen: (s) => OrderScreen(session: s, id: 7));
    server
      ..status = 'cancelled'
      ..payment = 'voided'
      ..reason = 'payment_expired';
    await tester.pump(const Duration(minutes: 2));
    await tester.pumpAndSettle();
    expect(server.calls, ['GET orders/7/', 'GET orders/7/']);
    expect(find.text('Simulate successful payment'), findsNothing);
  });

  testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
    for (final language in ['ckb', 'ar']) {
      final server = Server(payment: 'failed');
      await start(tester, server, language: language);
      await tester.tap(find.text('Hawler Clay'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
