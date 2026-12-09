/// Super Admin orders against a fake server: filters, details without contact data, cancelling.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/screens/orders_admin.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'fakes.dart';

class Server {
  String status = 'confirmed';
  String payment = 'paid';
  String stuck = 'account_suspended';
  String reason = '';
  http.Response? refuse;
  Completer<void>? gate;
  final queries = <String>[];
  final posts = <String>[];

  Map<String, Object?> order() => {
    'id': 7,
    'number': 'DK-000007',
    'status': status,
    'payment_method': 'simulated',
    'payment_status': payment,
    'fulfillment': 'delivery',
    'created_at': '2026-12-01T10:00:00Z',
    'expires_at': null,
    'cancel_reason': reason,
    'shop': {'id': 3, 'business_name': 'Hawler Clay'},
    'customer_name': 'Dara',
    'area': {'city': 'Erbil', 'district': 'Ankawa'},
    'items': [
      {'product': 1, 'title': 'Blue bowl', 'quantity': 2, 'unit_price_iqd': 9000, 'line_total_iqd': 18000},
    ],
    'subtotal_iqd': 18000,
    'delivery_fee_iqd': 2500,
    'total_iqd': 20500,
    'timeline': [
      {'at': '2026-12-01T10:00:00Z', 'from_status': '', 'status': 'pending', 'payment_status': 'unpaid', 'reason': '', 'by': 'customer'},
      if (status == 'cancelled')
        {'at': '2026-12-02T10:00:00Z', 'from_status': 'confirmed', 'status': 'cancelled', 'payment_status': 'refunded', 'reason': reason, 'by': 'admin'},
    ],
    'stuck': status == 'confirmed',
    'stuck_reason': status == 'confirmed' ? stuck : '',
    'actions': status == 'confirmed' ? ['cancel'] : <String>[],
  };

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (!path.startsWith('/api/admin/orders/')) {
      return path == '/api/auth/logout/' ? http.Response('', 204) : failure('not_found', 404);
    }
    if (gate != null) await gate!.future;
    if (path == '/api/admin/orders/') {
      queries.add(r.url.query);
      return json({'count': 1, 'next': null, 'results': [order()]});
    }
    if (r.method == 'POST') {
      posts.add(r.body);
      if (refuse != null) return refuse!;
      status = 'cancelled';
      payment = 'refunded';
      reason = (jsonDecode(r.body) as Map<String, dynamic>)['reason'] as String;
    }
    return json(order());
  }
}

void main() {
  Future<Session> start(WidgetTester tester, Server server, Widget Function(Session) screen, {String language = 'en'}) async {
    phone(tester, const Size(390, 1800));
    final session = await fakeSession(server.call, user: account(roles: ['admin', 'super_admin']));
    await open(tester, session, Scaffold(body: screen(session)), language: language);
    return session;
  }

  testWidgets('the list searches by number and filters, and shows the shop and the customer', (tester) async {
    final server = Server();
    await start(tester, server, (s) => OrdersAdminView(session: s));
    expect(find.text('Dara'), findsOneWidget);
    expect(find.text('Hawler Clay'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'DK-000007');
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pumpAndSettle();
    await tapText(tester, 'Needs attention');
    await tapText(tester, 'Cancelled');
    await tapText(tester, 'Payment: refunded (simulated)');
    expect(server.queries.last, contains('search=DK-000007'));
    expect(server.queries.last, contains('attention=1'));
    expect(server.queries.last, contains('status=cancelled'));
    expect(server.queries.last, contains('payment_status=refunded'));
  });

  testWidgets('the details show why it is stuck, and no contact details', (tester) async {
    final server = Server();
    await start(tester, server, (s) => OrderScreen(session: s, id: 7, admin: true));
    expect(find.textContaining('suspended or inactive'), findsOneWidget);
    expect(find.text('Hawler Clay'), findsWidgets);
    expect(find.text('Ankawa'), findsOneWidget);
    expect(find.textContaining('+964'), findsNothing);
    expect(find.text('Cancel order'), findsOneWidget);
    expect(find.text('Confirm order'), findsNothing);
  });

  testWidgets('cancelling needs a reason and a tap; the refund and who cancelled are shown', (tester) async {
    final server = Server();
    await start(tester, server, (s) => OrderScreen(session: s, id: 7, admin: true));
    await tapText(tester, 'Cancel order');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Cancel order')));
    await tester.pumpAndSettle();
    expect(find.text('Write the reason.'), findsOneWidget);
    expect(server.posts, isEmpty);
    await tester.enterText(find.byType(TextField), 'Artisan unreachable');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Cancel order')));
    await tester.pumpAndSettle();
    expect(server.posts, ['{"reason":"Artisan unreachable"}']);
    expect(find.textContaining('An administrator cancelled this order.'), findsWidgets);
    expect(find.text('Payment: refunded (simulated)'), findsWidgets);
    expect(find.text('Cancel order'), findsNothing);
  });

  testWidgets('a refusal is explained and the order read again', (tester) async {
    final server = Server();
    await start(tester, server, (s) => OrderScreen(session: s, id: 7, admin: true));
    server
      ..refuse = failure('invalid_transition', 409)
      ..status = 'delivered'
      ..payment = 'paid';
    await tapText(tester, 'Cancel order');
    await tester.enterText(find.byType(TextField), 'x');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Cancel order')));
    await tester.pumpAndSettle();
    expect(find.textContaining('The order changed'), findsOneWidget);
    expect(find.text('Cancel order'), findsNothing);
  });

  testWidgets('an answer for the previous account is not shown', (tester) async {
    final server = Server()..gate = Completer<void>();
    final session = await start(tester, server, (s) => OrdersAdminView(session: s));
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.text('Dara'), findsNothing);
  });

  testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
    for (final language in ['ckb', 'ar']) {
      await start(tester, Server(), (s) => OrderScreen(session: s, id: 7, admin: true), language: language);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
      await start(tester, Server(), (s) => OrdersAdminView(session: s), language: language);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
