/// The Super Admin's custom requests against a fake server: statistics, search, filters, pages, a read-only
/// request with its versions, history and order, the menu entry, account switching and right to left.
library;

import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'package:dastkar/l10n.dart' show ltr;
import 'package:dastkar/screens/custom_admin.dart';
import 'package:dastkar/session.dart';

import 'admin_center_test.dart' show superAdmin;
import 'app_test.dart' show phone, pumpApp, tapText;
import 'cart_test.dart' show open;
import 'custom_accept_test.dart' show customOrder;
import 'custom_requests_test.dart' show quote;
import 'fakes.dart';

Map<String, Object?> adminRequest({int id = 5, String status = 'ordered'}) => {
  'id': id,
  'number': 'CR-${'$id'.padLeft(6, '0')}',
  'status': status,
  'shop': {'id': 3, 'slug': 'saras-clay', 'business_name': "Sara's Clay"},
  'subcategory': {'id': 21, 'names': {'en': 'Pottery', 'ckb': 'گۆزە', 'ar': 'فخار'}},
  'product': null,
  'title': 'A named bowl',
  'description': 'Blue, with my name',
  'quantity': 2,
  'budget_iqd': 40000,
  'preferred_date': null,
  'instructions': 'Matte glaze',
  'created_at': '2026-12-10T10:00:00Z',
  'submitted_at': '2026-12-10T11:00:00Z',
  'expires_at': '2026-12-24T11:00:00Z',
  'decided_at': null,
  'decline_reason': '',
  'can_edit': false,
  'can_withdraw': false,
  'actions': <String>[],
  'order': status == 'ordered' ? {'id': 9, 'number': 'DK-000009'} : null,
  'customer_name': 'Dara',
  'images': <Object>[],
  'quotes': [quote(status: status == 'ordered' ? 'accepted' : 'offered')],
  'timeline': [
    {'at': '2026-12-10T11:00:00Z', 'subject': 'request', 'from_status': 'draft', 'status': 'submitted', 'revision': null, 'note': '', 'by': 'customer'},
    {'at': '2026-12-11T09:00:00Z', 'subject': 'quote', 'from_status': '', 'status': 'offered', 'revision': 1, 'note': '', 'by': 'shop'},
  ],
};

const stats = {
  'submitted': 9, 'awaiting_quotation': 2, 'quoted': 1, 'ordered': 3, 'declined': 1, 'withdrawn': 1, 'expired': 1, 'decided': 6,
  'conversion_rate': 50.0,
};

class Server {
  bool empty = false;
  bool fail = false;
  Completer<void>? gate;
  final queries = <String>[];
  final paths = <String>[];

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (path == '/api/auth/logout/') return http.Response('', 204);
    paths.add('${r.method} $path');
    if (gate != null) await gate!.future;
    if (fail) return failure('server_error', 500);
    switch (path) {
      case '/api/admin/custom/statistics/':
        return json(stats);
      case '/api/admin/custom/requests/':
        queries.add(r.url.query);
        if (empty) return json(page([]));
        final at = int.parse(r.url.queryParameters['page'] ?? '1');
        return json({...page([adminRequest(id: at == 1 ? 5 : 6)]), 'count': 26, 'next': at == 1 ? 'next' : null});
      case '/api/admin/custom/requests/5/':
        return json(adminRequest());
      case '/api/admin/orders/9/':
        return json(customOrder(pictures: false, admin: true));
      case '/api/admin/overview/':
        return failure('server_error', 500);
    }
    return failure('not_found', 404);
  }
}

void main() {
  Future<Session> start(WidgetTester tester, Server server, Widget Function(Session) screen, {String language = 'en'}) async {
    phone(tester, const Size(1000, 2400));
    final session = await fakeSession(server.call, user: superAdmin(language: language));
    final page = screen(session);
    await open(tester, session, page is CustomRequestAdminScreen ? page : Scaffold(body: page), language: language);
    return session;
  }

  testWidgets('statistics, search, status and pages, each read from the server', (tester) async {
    final server = Server();
    await start(tester, server, (s) => CustomRequestsAdminView(session: s));
    expect(find.text('Submitted requests'), findsOneWidget);
    expect(find.text(ltr('9')), findsOneWidget);
    expect(find.textContaining('${ltr('50.0')}% of decided requests'), findsOneWidget);
    expect(find.text('A named bowl'), findsOneWidget);
    expect(find.text(ltr('CR-000005')), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'cr-12');
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pumpAndSettle();
    expect(server.queries.last, 'search=cr-12');
    await tester.ensureVisible(find.widgetWithText(ChoiceChip, 'Declined by the shop'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ChoiceChip, 'Declined by the shop'));
    await tester.pumpAndSettle();
    expect(server.queries.last, 'search=cr-12&status=declined');
    await tapText(tester, 'Next');
    expect(server.queries.last, 'search=cr-12&status=declined&page=2');
    expect(find.text(ltr('CR-000006')), findsOneWidget);
  });

  testWidgets('a statistic opens the list filtered by its status', (tester) async {
    final server = Server();
    await start(tester, server, (s) => CustomRequestsAdminView(session: s, initialShop: 3));
    expect(server.queries.first, 'shop=3');
    expect(find.text('Shop ${ltr('3')}'), findsOneWidget);
    await tester.tap(find.text('Ordered').first);
    await tester.pumpAndSettle();
    expect(server.queries.last, 'status=ordered&shop=3');
  });

  testWidgets('empty and failing lists explain themselves', (tester) async {
    final server = Server()..empty = true;
    await start(tester, server, (s) => CustomRequestsAdminView(session: s));
    expect(find.text('No custom requests found'), findsOneWidget);
    await tester.pumpWidget(const SizedBox());
    final failing = Server()..fail = true;
    await start(tester, failing, (s) => CustomRequestsAdminView(session: s));
    expect(find.text('Try again'), findsWidgets);
  });

  testWidgets('a request is read only, with versions, history and its order', (tester) async {
    final server = Server();
    await start(tester, server, (s) => CustomRequestAdminScreen(session: s, id: 5));
    expect(find.textContaining('Read only'), findsOneWidget);
    expect(find.text('Customer: ${ltr('Dara')}'), findsOneWidget);
    expect(find.textContaining('Matte glaze'), findsOneWidget);
    expect(find.textContaining('by the shop'), findsOneWidget);
    expect(find.textContaining('by the Customer'), findsOneWidget);
    expect(find.byType(Image), findsNothing); // no reference picture, ever
    for (final action in ['Accept quotation', 'Decline quotation', 'Withdraw request', 'Send quotation']) {
      expect(find.text(action), findsNothing, reason: action);
    }
    expect(server.paths.where((p) => !p.startsWith('GET')), isEmpty);
    await tapText(tester, 'View order ${ltr('DK-000009')}');
    expect(server.paths.last, 'GET /api/admin/orders/9/');
    expect(find.text('Custom order'), findsOneWidget);
  });

  testWidgets('an answer for the previous account is not shown', (tester) async {
    final server = Server()..gate = Completer<void>();
    final session = await start(tester, server, (s) => CustomRequestAdminScreen(session: s, id: 5));
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.text('A named bowl'), findsNothing);
    expect(find.textContaining('Dara'), findsNothing);
  });

  testWidgets('the Super Admin menu has Custom requests', (tester) async {
    phone(tester, const Size(1280, 900));
    final server = Server();
    await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
    await tester.ensureVisible(find.widgetWithText(ListTile, 'Custom requests'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, 'Custom requests'));
    await tester.pumpAndSettle();
    expect(server.paths, containsAll(['GET /api/admin/custom/statistics/', 'GET /api/admin/custom/requests/']));
  });

  testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
    for (final language in ['ckb', 'ar']) {
      await start(tester, Server(), (s) => CustomRequestsAdminView(session: s), language: language);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
      await start(tester, Server(), (s) => CustomRequestAdminScreen(session: s, id: 5), language: language);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });
}
