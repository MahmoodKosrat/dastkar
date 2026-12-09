/// The shop's orders against a fake server: the server's actions, reasons, errors, account safety.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'fakes.dart';

const _next = {
  'pending': ['confirm', 'reject'],
  'confirmed': ['prepare', 'cancel'],
  'preparing': ['dispatch', 'cancel'],
  'out_for_delivery': ['complete', 'cancel'],
};
const _target = {
  'confirm': 'confirmed',
  'prepare': 'preparing',
  'dispatch': 'out_for_delivery',
  'complete': 'delivered',
  'reject': 'rejected',
  'cancel': 'cancelled',
};

class Server {
  String status = 'pending';
  String reason = '';
  bool restricted = false;
  http.Response? refuse;
  Completer<void>? gate;
  final posts = <String>[];
  final lists = <String>[];

  Map<String, Object?> order() => {
    'id': 7,
    'number': 'DK-000007',
    'status': status,
    'payment_method': 'cod',
    'payment_status': status == 'delivered' ? 'paid' : 'unpaid',
    'fulfillment': 'delivery',
    'created_at': '2026-12-01T10:00:00Z',
    'expires_at': null,
    'cancel_reason': reason,
    'actions': restricted && status == 'pending' ? ['reject'] : _next[status] ?? <String>[],
    'customer_name': 'Dara',
    'area': {'city': 'Erbil', 'district': 'Ankawa'},
    'address': ['pending', 'rejected', 'cancelled'].contains(status)
        ? null
        : {'recipient_name': 'Dara', 'phone': '+9647500000000', 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House 4'},
    'items': [
      {'product': 1, 'title': 'Blue bowl', 'quantity': 2, 'unit_price_iqd': 9000, 'line_total_iqd': 18000},
    ],
    'subtotal_iqd': 18000,
    'delivery_fee_iqd': 2500,
    'total_iqd': 20500,
    'timeline': [
      {'at': '2026-12-01T10:00:00Z', 'from_status': '', 'status': 'pending', 'payment_status': 'unpaid', 'reason': '', 'by': 'customer'},
    ],
  };

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (!path.startsWith('/api/artisans/orders/')) {
      return path == '/api/auth/logout/' ? http.Response('', 204) : failure('not_found', 404);
    }
    if (r.method == 'POST') posts.add('${path.split('/')[5]} ${r.body}');
    if (gate != null) await gate!.future;
    if (path == '/api/artisans/orders/') {
      final state = r.url.queryParameters['state']!;
      lists.add(state);
      final mine = state == 'new' && status == 'pending';
      return json({'count': mine ? 1 : 0, 'next': null, 'results': [if (mine) order()]});
    }
    if (r.method == 'POST') {
      if (refuse != null) return refuse!;
      status = _target[path.split('/')[5]]!;
      reason = (jsonDecode(r.body) as Map<String, dynamic>)['reason'] as String? ?? '';
    }
    return json(order());
  }
}

void main() {
  Future<Session> start(WidgetTester tester, Server server, {Widget Function(Session)? screen, String language = 'en'}) async {
    phone(tester, const Size(390, 1800));
    final session = await fakeSession(server.call, user: account(roles: ['customer', 'artisan']));
    await open(tester, session, screen?.call(session) ?? OrderScreen(session: session, id: 7, artisan: true), language: language);
    return session;
  }

  /// The dialog's own button, which has the same label as the one that opened it.
  Future<void> accept(WidgetTester tester, String label) async {
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, label)));
    await tester.pumpAndSettle();
  }

  testWidgets('new, active and past tabs list the shop orders', (tester) async {
    final server = Server();
    await start(tester, server, screen: (s) => OrdersScreen(session: s, artisan: true));
    expect(find.text('Shop orders'), findsOneWidget);
    expect(find.text('Dara'), findsOneWidget);
    await tapText(tester, 'Active');
    expect(find.text('No orders in progress'), findsOneWidget);
    await tapText(tester, 'Past');
    expect(server.lists, ['new', 'active', 'past']);
  });

  testWidgets('from confirmation to delivery; the address appears only after confirming', (tester) async {
    final server = Server();
    await start(tester, server);
    expect(find.text('Ankawa'), findsOneWidget);
    expect(find.text('House 4'), findsNothing);
    for (final label in ['Confirm order', 'Start preparing', 'Send out for delivery', 'Mark delivered']) {
      await tapText(tester, label);
      await accept(tester, label);
    }
    expect(find.text('House 4'), findsOneWidget);
    expect(find.text('Payment: paid in cash'), findsOneWidget);
    expect(find.text('Cancel order'), findsNothing);
    expect(server.posts.map((p) => p.split(' ').first), ['confirm', 'prepare', 'dispatch', 'complete']);
  });

  testWidgets('rejecting needs a reason', (tester) async {
    final server = Server();
    await start(tester, server);
    await tapText(tester, 'Reject order');
    await accept(tester, 'Reject order');
    expect(find.text('Write the reason.'), findsOneWidget);
    expect(server.posts, isEmpty);
    await tester.enterText(find.byType(TextField), 'No clay');
    await accept(tester, 'Reject order');
    expect(server.posts, ['reject {"reason":"No clay"}']);
    expect(find.text('Rejected'), findsOneWidget);
  });

  testWidgets('going back from a dialog sends nothing; a second tap sends nothing more', (tester) async {
    final server = Server();
    await start(tester, server);
    await tapText(tester, 'Confirm order');
    await tapText(tester, 'Back');
    expect(server.posts, isEmpty);
    await tapText(tester, 'Confirm order');
    server.gate = Completer<void>();
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.byType(FilledButton)));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.widgetWithText(FilledButton, 'Confirm order').first, warnIfMissed: false);
    await tester.tap(find.widgetWithText(OutlinedButton, 'Reject order'), warnIfMissed: false);
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(server.posts, hasLength(1));
  });

  testWidgets('a refusal is explained and the order is read again', (tester) async {
    final server = Server();
    await start(tester, server);
    server.refuse = failure('selling_restricted', 409);
    await tapText(tester, 'Confirm order');
    await accept(tester, 'Confirm order');
    expect(find.textContaining('Selling is restricted'), findsOneWidget);
    server
      ..refuse = failure('invalid_transition', 409)
      ..status = 'cancelled';
    await tapText(tester, 'Confirm order');
    await accept(tester, 'Confirm order');
    expect(find.textContaining('The order changed'), findsOneWidget);
    expect(find.text('Confirm order'), findsNothing);
  });

  testWidgets('a restricted shop is told why it can only reject', (tester) async {
    await start(tester, Server()..restricted = true);
    expect(find.text('Confirm order'), findsNothing);
    expect(find.text('Reject order'), findsOneWidget);
    expect(find.textContaining('Selling is restricted'), findsOneWidget);
  });

  testWidgets('a closed shop still sees Confirm: the server decides', (tester) async {
    await start(tester, Server());
    expect(find.text('Confirm order'), findsOneWidget);
    expect(find.textContaining('Selling is restricted'), findsNothing);
  });

  testWidgets('an answer for the previous account is not shown', (tester) async {
    final server = Server()..status = 'confirmed';
    server.gate = Completer<void>();
    phone(tester, const Size(390, 1800));
    final session = await fakeSession(server.call, user: account(roles: ['customer', 'artisan']));
    await open(tester, session, OrderScreen(session: session, id: 7, artisan: true));
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.text('House 4'), findsNothing);
  });

  testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
    for (final language in ['ckb', 'ar']) {
      await start(tester, Server()..status = 'confirmed', language: language);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
