/// Accepting a custom quotation against a fake server: the review, one acceptance under double taps, lost
/// answers checked before anything is sent again, refusals, and custom orders (no catalog product) in
/// the Customer's, the shop's and the Super Admin's order screens.
library;

import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'package:dastkar/l10n.dart' show ltr;
import 'package:dastkar/screens/custom_accept.dart';
import 'package:dastkar/screens/custom_requests.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/session.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'custom_requests_test.dart' show quote;
import 'fakes.dart';

const address = {'id': 3, 'recipient_name': 'Sara', 'phone': '07501112233', 'city': 'Erbil', 'district': 'Ankawa',
  'details': 'House 4', 'is_default': true};

class Server {
  bool ordered = false;
  bool loseAccept = false; // the answer never arrives
  bool acceptMakesOrder = true; // with [loseAccept]: was the order made before the answer was lost?
  http.Response? refuse; // the next acceptance answers this
  Completer<void>? gate; // holds the acceptance
  final calls = <String>[];
  final bodies = <String>[];

  Map<String, Object?> request() => {
    'id': 5,
    'number': 'CR-000005',
    'status': ordered ? 'ordered' : 'quoted',
    'shop': {'slug': 'saras-clay', 'business_name': "Sara's Clay"},
    'subcategory': {'id': 21, 'names': {'en': 'Pottery', 'ckb': 'گۆزە', 'ar': 'فخار'}},
    'product': null,
    'title': 'A named bowl',
    'description': 'Blue, with my name',
    'quantity': 2,
    'budget_iqd': 40000,
    'preferred_date': null,
    'instructions': '',
    'created_at': '2026-12-10T10:00:00Z',
    'submitted_at': '2026-12-10T11:00:00Z',
    'expires_at': '2026-12-24T11:00:00Z',
    'decided_at': null,
    'decline_reason': '',
    'can_edit': false,
    'can_withdraw': !ordered,
    'actions': ordered ? <String>[] : ['accept_quote', 'decline_quote'],
    'order': ordered ? {'id': 9, 'number': 'DK-000009'} : null,
    'images': <Object>[],
    'quotes': [quote(status: ordered ? 'accepted' : 'offered')],
    'timeline': <Object>[],
  };

  Map<String, Object?> review(Map<String, dynamic> choice) {
    final delivery = choice['fulfillment'] == 'delivery';
    return {
      'shop': {'slug': 'saras-clay', 'business_name': "Sara's Clay"},
      'fulfillment': choice['fulfillment'],
      'payment_method': choice['payment_method'],
      'address': delivery ? address : null,
      'items': [
        {'product': null, 'title': 'A named bowl', 'quantity': 2, 'unit_price_iqd': 25000, 'line_total_iqd': 50000, 'custom': null},
      ],
      'subtotal_iqd': 50000,
      'delivery_fee_iqd': delivery ? 2500 : 0,
      'total_iqd': delivery ? 52500 : 50000,
      'starts_as': choice['payment_method'] == 'cod' ? 'confirmed' : 'pending',
    };
  }

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (path == '/api/auth/logout/') return http.Response('', 204);
    if (path == '/api/artisans/notifications/') return http.Response('', 204);
    calls.add('${r.method} $path');
    if (path == '/api/addresses/') return json({'results': [address]});
    if (path == '/api/custom/requests/5/') return json(request());
    if (path.endsWith('/accept/preview/')) return json(review(jsonDecode(r.body) as Map<String, dynamic>));
    if (path.endsWith('/accept/')) {
      bodies.add(r.body);
      if (gate != null) await gate!.future;
      if (refuse != null) {
        final answer = refuse!;
        refuse = null;
        return answer;
      }
      if (loseAccept) {
        ordered = acceptMakesOrder;
        throw http.ClientException('answer lost');
      }
      ordered = true;
      return json(customOrder(), 201);
    }
    if (path == '/api/orders/9/') return json(customOrder());
    return failure('not_found', 404);
  }
}

/// A custom order as the Customer (or, with [shop], the shop) reads it.
Map<String, Object?> customOrder({String status = 'confirmed', bool pictures = true, bool shop = false, bool admin = false}) => {
  'id': 9,
  'number': 'DK-000009',
  'status': status,
  'payment_method': 'cod',
  'payment_status': 'unpaid',
  'fulfillment': 'pickup',
  'created_at': '2026-12-10T12:00:00Z',
  'expires_at': null,
  'cancel_reason': '',
  'can_pay': false,
  'can_cancel': false,
  'custom': true,
  'shop': admin ? {'id': 3, 'business_name': "Sara's Clay"} : {'business_name': "Sara's Clay", 'phone': '+9647501234567'},
  if (shop || admin) 'customer_name': 'Dara',
  if (shop) 'actions': ['prepare', 'cancel'],
  if (admin) ...{'stuck': false, 'stuck_reason': '', 'actions': ['cancel']},
  'address': null,
  'pickup': null,
  'items': [
    {
      'product': null,
      'title': 'A named bowl',
      'quantity': 2,
      'unit_price_iqd': 25000,
      'line_total_iqd': 50000,
      'custom': {
        'request': 5, 'request_number': 'CR-000005', 'quote': 1, 'revision': 1, 'subcategory': 21,
        'description': 'Blue, with my name', 'instructions': 'Matte glaze', 'budget_iqd': 40000, 'preferred_date': null,
        'inspiration': null, 'completion_days': 10, 'terms': 'Paint included', 'valid_until': '2026-12-13T09:00:00Z',
        'accepted_at': '2026-12-10T12:00:00Z', if (pictures) 'images': [1],
      },
    },
  ],
  'subtotal_iqd': 50000,
  'delivery_fee_iqd': 0,
  'total_iqd': 50000,
  'timeline': [
    {'at': '2026-12-10T12:00:00Z', 'from_status': '', 'status': 'confirmed', 'payment_status': 'unpaid', 'reason': '', 'by': 'customer'},
  ],
};

void main() {
  Future<Session> start(WidgetTester tester, Server server, {String language = 'en'}) async {
    phone(tester, const Size(390, 2800));
    final session = await fakeSession(server.call, user: account());
    await open(tester, session, CustomRequestScreen(session: session, id: 5), language: language);
    return session;
  }

  Future<void> toAccept(WidgetTester tester) async {
    await tester.tap(find.widgetWithText(FilledButton, 'Accept quotation'));
    await tester.pumpAndSettle();
  }

  final acceptButton = find.descendant(
    of: find.byType(AcceptQuoteScreen),
    matching: find.widgetWithText(FilledButton, 'Accept quotation'),
  );

  Future<void> acceptReviewed(WidgetTester tester, {bool settle = true}) async {
    await tester.ensureVisible(acceptButton);
    await tester.tap(acceptButton);
    await tester.pumpAndSettle();
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Accept quotation')));
    if (settle) await tester.pumpAndSettle();
  }

  testWidgets('the review shows what was agreed and the final price; one acceptance sends what was reviewed', (tester) async {
    final server = Server();
    await start(tester, server);
    expect(find.text('Accepting a quotation will come in a later version of the app.'), findsNothing);
    await toAccept(tester);
    expect(find.text('Blue, with my name'), findsOneWidget);
    expect(find.textContaining('Paint included'), findsOneWidget);
    expect(find.textContaining('52,500'), findsOneWidget); // delivery: the shop's current fee added
    expect(find.textContaining('confirmed as soon as you accept'), findsOneWidget);
    await tapText(tester, 'Pickup');
    await tapText(tester, 'Online (simulated)');
    expect(find.textContaining('pay within 30 minutes'), findsOneWidget);
    expect(find.textContaining('52,500'), findsNothing);
    server.gate = Completer<void>();
    await acceptReviewed(tester, settle: false);
    await tester.pump(const Duration(milliseconds: 500));
    final busy = find.descendant(of: find.byType(AcceptQuoteScreen), matching: find.byType(FilledButton));
    await tester.tap(busy.last, warnIfMissed: false); // a second tap while sending
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(server.calls.where((c) => c.endsWith('/accept/')), hasLength(1));
    expect(jsonDecode(server.bodies.single), {
      'fulfillment': 'pickup', 'address': null, 'payment_method': 'simulated', 'unit_price_iqd': 25000, 'quantity': 2,
      'delivery_fee_iqd': 0, 'total_iqd': 50000,
    });
    expect(find.text(ltr('DK-000009')), findsOneWidget);
    expect(find.text('Order placed'), findsOneWidget);
    expect(find.text('Custom order'), findsOneWidget);
    expect(find.text('Agreed in ${ltr('CR-000005')}'), findsOneWidget);
  });

  testWidgets('a lost answer is checked first, and the order it made is opened', (tester) async {
    final server = Server()..loseAccept = true;
    await start(tester, server);
    await toAccept(tester);
    await acceptReviewed(tester);
    expect(find.textContaining('do not know whether your order was made'), findsOneWidget);
    expect(find.text('Send again'), findsNothing); // nothing is sent again before checking
    await tapText(tester, 'Check status');
    expect(server.calls.where((c) => c.endsWith('/accept/')), hasLength(1));
    expect(find.text(ltr('DK-000009')), findsOneWidget);
    expect(server.calls, containsAllInOrder(['GET /api/orders/9/', 'GET /api/custom/requests/5/images/1/'])); // the picture: protected address
  });

  testWidgets('when the check finds no order, the same reviewed body may be sent again', (tester) async {
    final server = Server()
      ..loseAccept = true
      ..acceptMakesOrder = false;
    await start(tester, server);
    await toAccept(tester);
    await acceptReviewed(tester);
    await tapText(tester, 'Check status');
    expect(find.textContaining('can never make a second order'), findsOneWidget);
    server.loseAccept = false;
    await tapText(tester, 'Send again');
    expect(server.bodies, hasLength(2));
    expect(server.bodies.first, server.bodies.last);
    final sent = jsonDecode(server.bodies.first) as Map<String, dynamic>;
    // A delivery acceptance carries the notice the app showed; a pickup one does not.
    expect(sent['driver_disclosure'], sent['fulfillment'] == 'delivery' ? 'v1' : null);
    expect(sent['fulfillment'], 'delivery');
    expect(find.text(ltr('DK-000009')), findsOneWidget);
  });

  testWidgets('a quotation that changed sends the Customer back to the request, read again', (tester) async {
    final server = Server()..refuse = failure('quote_changed', 409);
    await start(tester, server);
    await toAccept(tester);
    await acceptReviewed(tester);
    expect(find.text('This request changed in the meantime. Its current state is shown.'), findsOneWidget);
    expect(server.calls.last, 'GET /api/custom/requests/5/');
    expect(find.text('A named bowl'), findsOneWidget); // the request screen again
  });

  testWidgets('a changed price is explained and the review is read again', (tester) async {
    final server = Server()..refuse = failure('price_changed', 409);
    await start(tester, server);
    await toAccept(tester);
    final previews = server.calls.where((c) => c.endsWith('/preview/')).length;
    await acceptReviewed(tester);
    expect(find.text('Prices changed. Review the new total.'), findsOneWidget);
    expect(server.calls.where((c) => c.endsWith('/preview/')).length, previews + 1);
  });

  testWidgets('an ordered request leads to its order', (tester) async {
    final server = Server()..ordered = true;
    await start(tester, server);
    expect(find.widgetWithText(FilledButton, 'Accept quotation'), findsNothing);
    await tapText(tester, 'View order ${ltr('DK-000009')}');
    expect(find.text('Custom order'), findsOneWidget);
    expect(find.textContaining('Order placed and confirmed'), findsOneWidget);
  });

  testWidgets('an answer for the previous account is not shown', (tester) async {
    final server = Server();
    final session = await start(tester, server);
    await toAccept(tester);
    server.gate = Completer<void>();
    await acceptReviewed(tester, settle: false);
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.textContaining('DK-000009'), findsNothing);
  });

  group('a line without a catalog product', () {
    Future<void> show(WidgetTester tester, Map<String, Object?> order, {bool artisan = false, bool admin = false, String language = 'en'}) async {
      phone(tester, const Size(390, 2400));
      final session = await fakeSession((r) async => json(order), user: account());
      await open(tester, session, OrderScreen(session: session, id: 9, artisan: artisan, admin: admin), language: language);
    }

    testWidgets('the Customer sees what was agreed, with the reference pictures', (tester) async {
      await show(tester, customOrder());
      expect(find.text('Custom order'), findsOneWidget);
      expect(find.text('Agreed in ${ltr('CR-000005')}'), findsOneWidget);
      expect(find.text('Ready in ${ltr('10')} days'), findsOneWidget);
      expect(find.textContaining('Matte glaze'), findsOneWidget);
      expect(find.byType(Image), findsOneWidget);
      expect(find.textContaining('Order placed and confirmed'), findsOneWidget);
    });

    testWidgets('the shop sees it with its steps', (tester) async {
      await show(tester, customOrder(shop: true), artisan: true);
      expect(find.text('Custom order'), findsOneWidget);
      expect(find.text('Start preparing'), findsWidgets);
    });

    testWidgets('the Super Admin sees it without pictures', (tester) async {
      await show(tester, customOrder(pictures: false, admin: true), admin: true);
      expect(find.text('Agreed in ${ltr('CR-000005')}'), findsOneWidget);
      expect(find.byType(Image), findsNothing);
    });

    testWidgets('a confirmation after the payment reads as automatic', (tester) async {
      final order = customOrder()
        ..['timeline'] = [
          {'at': '2026-12-10T12:00:00Z', 'from_status': '', 'status': 'pending', 'payment_status': 'unpaid', 'reason': '', 'by': 'customer'},
          {'at': '2026-12-10T12:05:00Z', 'from_status': 'pending', 'status': 'pending', 'payment_status': 'paid', 'reason': 'payment_succeeded', 'by': 'customer'},
          {'at': '2026-12-10T12:05:00Z', 'from_status': 'pending', 'status': 'confirmed', 'payment_status': '', 'reason': '', 'by': 'system'},
        ];
      await show(tester, order);
      expect(find.textContaining('Confirmed automatically after the payment'), findsOneWidget);
    });

    testWidgets('a payment refused because the shop may no longer sell is explained; the order stays unpaid', (tester) async {
      final pending = customOrder(status: 'pending')
        ..['payment_method'] = 'simulated'
        ..['can_pay'] = true
        ..['can_cancel'] = true;
      final posts = <String>[];
      phone(tester, const Size(390, 2400));
      final session = await fakeSession((r) async {
        if (r.method == 'POST') {
          posts.add(r.url.path);
          return failure('selling_restricted', 409);
        }
        return json(pending);
      }, user: account());
      await open(tester, session, OrderScreen(session: session, id: 9));
      await tapText(tester, 'Simulate successful payment');
      expect(posts, ['/api/orders/9/pay/']);
      expect(find.text('This shop cannot take this order now.'), findsOneWidget);
      expect(find.text('Simulate successful payment'), findsOneWidget); // still unpaid: it may be tried again
    });

    testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
      for (final language in ['ckb', 'ar']) {
        await show(tester, customOrder(), language: language);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox());
        final server = Server();
        await start(tester, server, language: language);
        await tester.tap(find.byType(FilledButton).first);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox());
      }
    });
  });
}
