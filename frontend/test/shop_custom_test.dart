/// The shop's custom requests against a fake server: tabs, details, the quotation form and its total,
/// withdrawal, decline, refusals, lost answers and account safety.
library;

import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'package:dastkar/screens/shop_custom.dart';
import 'package:dastkar/session.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'custom_requests_test.dart' show quote;
import 'fakes.dart';

class ShopServer {
  String status = 'submitted';
  List<Map<String, Object?>> quotes = [];
  List<String> actions = ['quote', 'decline'];
  bool down = false;
  bool lost = false; // the quotation is made but its answer never arrives
  Completer<void>? gate;
  http.Response? refuse;
  final calls = <String>[];
  final bodies = <String>[];
  final reads = <String>[];

  Map<String, Object?> request() => {
    'id': 5,
    'number': 'CR-000005',
    'status': status,
    'shop': {'slug': 'saras-clay', 'business_name': "Sara's Clay"},
    'subcategory': {'id': 21, 'names': {'en': 'Pottery', 'ckb': 'گۆزە', 'ar': 'فخار'}},
    'product': null,
    'title': 'A named bowl',
    'description': 'Blue, with my name',
    'quantity': 2,
    'budget_iqd': 40000,
    'preferred_date': '2026-12-30',
    'instructions': 'Gift wrap',
    'created_at': '2026-12-10T10:00:00Z',
    'submitted_at': '2026-12-10T11:00:00Z',
    'expires_at': '2026-12-24T11:00:00Z',
    'decided_at': null,
    'decline_reason': status == 'declined' ? 'Not this month' : '',
    'can_edit': false,
    'can_withdraw': true,
    'actions': actions,
    'expected_revision': quotes.length,
    'versions_left': 5 - quotes.length,
    'rules': {'max_versions': 5, 'max_completion_days': 180, 'default_valid_days': 3, 'max_valid_days': 14},
    'images': [],
    'quotes': quotes,
    'timeline': [
      {'at': '2026-12-10T11:00:00Z', 'subject': 'request', 'from_status': 'draft', 'status': 'submitted', 'revision': null, 'note': '', 'by': 'customer'},
    ],
  };

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (path == '/api/artisans/notifications/') {
      reads.add(r.url.query);
      return http.Response('', 204);
    }
    if (path == '/api/auth/logout/') return http.Response('', 204);
    if (!path.startsWith('/api/custom/shop/')) return failure('not_found', 404);
    final query = r.url.query.isEmpty ? '' : '?${r.url.query}';
    calls.add('${r.method} ${path.substring(17)}$query');
    if (r.method == 'POST') bodies.add(r.body);
    if (gate != null) await gate!.future;
    if (down) throw http.ClientException('down');
    if (r.method == 'POST' && refuse != null) {
      final answer = refuse!;
      refuse = null;
      return answer;
    }
    if (path == '/api/custom/shop/requests/') {
      final state = r.url.queryParameters['state'];
      final mine = state == (status == 'quoted' ? 'quoted' : status == 'submitted' ? 'new' : 'closed');
      return json(page([if (mine) request()]));
    }
    if (path.endsWith('/quote/')) {
      final body = jsonDecode(r.body) as Map<String, dynamic>;
      quotes = [
        {...quote(revision: quotes.length + 1), 'unit_price_iqd': body['unit_price_iqd'], 'total_iqd': (body['unit_price_iqd'] as int) * 2},
        for (final q in quotes) {...q, 'status': 'superseded'},
      ];
      status = 'quoted';
      actions = ['quote', 'withdraw_quote', 'decline'];
      if (lost) throw http.ClientException('answer lost');
    }
    if (path.endsWith('/withdraw/')) {
      status = 'submitted';
      quotes = [for (final q in quotes) {...q, 'status': q['status'] == 'offered' ? 'withdrawn' : q['status']}];
      actions = ['quote', 'decline'];
    }
    if (path.endsWith('/decline/')) {
      status = 'declined';
      actions = [];
    }
    return json(request());
  }
}

void main() {
  Future<Session> start(WidgetTester tester, ShopServer server, Widget Function(Session) screen, {String language = 'en'}) async {
    phone(tester, const Size(390, 2400));
    final session = await fakeSession(server.call, user: account(roles: const ['customer', 'artisan']));
    await open(tester, session, screen(session), language: language);
    return session;
  }

  Future<void> fillQuote(WidgetTester tester, {String price = '25000'}) async {
    await tester.enterText(find.byType(TextFormField).at(0), price);
    await tester.enterText(find.byType(TextFormField).at(1), '10');
    await tester.pump();
  }

  testWidgets('three tabs, and opening them marks only the shop custom updates seen', (tester) async {
    final server = ShopServer();
    await start(tester, server, (s) => ShopCustomRequestsScreen(session: s));
    expect(server.reads, ['scope=shop_custom']);
    expect(find.text('A named bowl'), findsOneWidget);
    await tapText(tester, 'Quoted');
    expect(find.text('No requests with a quotation on offer.'), findsOneWidget);
    await tapText(tester, 'Closed');
    expect(find.text('No closed requests.'), findsOneWidget);
    expect(server.calls, ['GET requests/?state=new', 'GET requests/?state=quoted', 'GET requests/?state=closed']);
  });

  testWidgets('the request shows what the Customer asked, and only the server-listed actions', (tester) async {
    final server = ShopServer();
    await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    expect(find.text('Blue, with my name'), findsOneWidget);
    expect(find.textContaining('40,000'), findsOneWidget);
    expect(find.textContaining('2026-12-30'), findsOneWidget);
    expect(find.textContaining('Gift wrap'), findsOneWidget);
    expect(find.textContaining('Request received'), findsOneWidget);
    expect(find.text('Send a quotation'), findsOneWidget);
    expect(find.text('Decline request'), findsOneWidget);
    expect(find.text('Withdraw quotation'), findsNothing);
  });

  testWidgets('the quotation total follows the price, and it is sent once with the version seen', (tester) async {
    final server = ShopServer();
    await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    await tapText(tester, 'Send a quotation');
    expect(find.textContaining('fixed by the Customer'), findsOneWidget);
    await fillQuote(tester);
    expect(find.textContaining('50,000'), findsOneWidget); // 25,000 x 2, before anything is sent
    await tapText(tester, 'Send quotation');
    server.gate = Completer<void>();
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Send quotation')));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.text('Send quotation').first, warnIfMissed: false); // a second tap while sending
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST requests/5/quote/']);
    final body = jsonDecode(server.bodies.single) as Map<String, dynamic>;
    expect(body, {'unit_price_iqd': 25000, 'completion_days': 10, 'valid_days': 3, 'terms': '', 'expected_revision': 0});
    expect(find.text('Quotation sent.'), findsOneWidget);
    expect(find.text('On offer'), findsOneWidget);
    expect(find.text('Send a new version'), findsOneWidget);
    expect(find.text('Withdraw quotation'), findsOneWidget);
  });

  testWidgets('the form refuses what the server would refuse', (tester) async {
    final server = ShopServer();
    await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    await tapText(tester, 'Send a quotation');
    await fillQuote(tester, price: '0');
    await tester.enterText(find.byType(TextFormField).at(2), '15');
    await tapText(tester, 'Send quotation');
    expect(find.text('Check this field.'), findsNWidgets(2));
    expect(find.byType(AlertDialog), findsNothing);
    expect(server.calls.where((c) => c.startsWith('POST')), isEmpty);
  });

  testWidgets('a lost answer is not resent: the request is read again and says so', (tester) async {
    final server = ShopServer()..lost = true;
    await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    await tapText(tester, 'Send a quotation');
    await fillQuote(tester);
    await tapText(tester, 'Send quotation');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Send quotation')));
    await tester.pumpAndSettle();
    expect(find.textContaining('could not confirm the quotation'), findsOneWidget);
    expect(find.text('On offer'), findsOneWidget); // it did arrive, and the screen shows it
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST requests/5/quote/']);
    expect(server.calls.last, 'GET requests/5/');
  });

  testWidgets('a conflicting version is explained', (tester) async {
    final server = ShopServer()..refuse = failure('quote_changed', 409);
    await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    await tapText(tester, 'Send a quotation');
    await fillQuote(tester);
    await tapText(tester, 'Send quotation');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Send quotation')));
    await tester.pumpAndSettle();
    expect(find.textContaining('The request changed meanwhile'), findsOneWidget);
  });

  testWidgets('withdrawing and declining ask first', (tester) async {
    final server = ShopServer()
      ..status = 'quoted'
      ..quotes = [quote()]
      ..actions = ['quote', 'withdraw_quote', 'decline'];
    await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    await tapText(tester, 'Withdraw quotation');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Withdraw quotation')));
    await tester.pumpAndSettle();
    expect(find.text('You withdrew it'), findsOneWidget);
    await tapText(tester, 'Decline request');
    await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextFormField)), 'Not this month');
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Decline request')));
    await tester.pumpAndSettle();
    expect(server.bodies.last, '{"reason":"Not this month"}');
    expect(find.text('Declined by the shop'), findsOneWidget);
    expect(find.text('Decline request'), findsNothing);
  });

  testWidgets('without the quote action the reasons are shown and no form is offered', (tester) async {
    final server = ShopServer()
      ..status = 'quoted'
      ..quotes = [quote()]
      ..actions = ['withdraw_quote', 'decline'];
    await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    expect(find.textContaining('A quotation cannot be sent now'), findsOneWidget);
    expect(find.text('Send a new version'), findsNothing);
    expect(find.text('Withdraw quotation'), findsOneWidget);
  });

  testWidgets('an answer for the previous account is not shown', (tester) async {
    final server = ShopServer()..gate = Completer<void>();
    final session = await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5));
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.text('A named bowl'), findsNothing);
    expect(find.textContaining('Gift wrap'), findsNothing);
  });

  testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
    for (final language in ['ckb', 'ar']) {
      final server = ShopServer()
        ..status = 'quoted'
        ..quotes = [quote(revision: 2), quote(revision: 1, status: 'declined')]
        ..actions = ['quote', 'withdraw_quote', 'decline'];
      await start(tester, server, (s) => ShopCustomRequestScreen(session: s, id: 5), language: language);
      expect(tester.takeException(), isNull);
      await tester.tap(find.byType(FilledButton).first);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
