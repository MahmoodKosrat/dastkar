/// Driver delivery against a fake server: the workspace, the shop's and Super Admin's controls, the
/// Customer's view, what stays private, notices, ended sessions and narrow right-to-left layouts.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/models.dart';
import 'package:dastkar/screens/audit.dart';
import 'package:dastkar/screens/driver.dart';
import 'package:dastkar/screens/notifications.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/theme.dart';
import 'package:dastkar/session.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'fakes.dart';

const _driverPhone = '+9647509990001';
const _recipientPhone = '+9647501112233';

class Server {
  // The Driver's own delivery.
  String state = 'offered';
  bool ready = false;
  int failures = 0;
  String failureReason = '';
  int cash = 20500;
  bool gone = false;
  int refused = 0; // 403 from the delivery: the role is gone
  Completer<void>? gate; // holds the delivery's answer back
  bool offline = false; // the delivery reads get no answer
  bool limit = false; // the next report of a failed try is refused as one too many
  int failList = 0; // how many of the next list reads get no answer
  int historyCount = 0;
  String outcome = 'delivered'; // of a closed delivery
  bool lose = false; // the next step is applied but its answer never arrives
  String workPhone = '';
  bool available = false;

  // The shop's or the Super Admin's order.
  String orderStatus = 'preparing';
  String payment = 'cod';
  List<Map<String, Object?>> attempts = [];
  String? blocked;

  // The Customer's view.
  Map<String, Object?>? customer;
  int customerStatus = 200;

  bool driverRole = true;
  List<Map<String, Object?>> notices = [];

  final log = <String>[];
  final queries = <Map<String, String>>[];
  final bodies = <Map<String, dynamic>>[];

  Map<String, Object?> delivery() {
    final accepted = state != 'offered';
    return {
      'id': 5,
      'state': state,
      'outcome': state == 'closed' ? outcome : '',
      'order_number': 'DK-000007',
      'shop_name': "Sara's Clay",
      'dropoff': {'city': 'Erbil', 'district': 'Ankawa'},
      'offered_at': '2026-12-14T10:00:00Z',
      'closed_at': null,
      'actions': switch (state) {
        'offered' => ['accept', 'decline'],
        'accepted' => [if (ready) 'collect', 'release'],
        'collected' => ['deliver', if (failures < 20) 'fail'],
        _ => <String>[],
      },
      if (state != 'closed') ...{
        'pickup': {
          'city': 'Erbil',
          'district': 'Iskan',
          if (accepted) 'address': 'Workshop lane 3',
          if (accepted) 'directions': 'Blue door',
        },
        'item_count': 2,
        'cash_to_collect_iqd': cash,
      },
      if (accepted && state != 'closed') ...{
        'shop_phone': '+9647500000001',
        'ready_at': ready ? '2026-12-14T11:00:00Z' : null,
        'items': [
          {'custom': false, 'title': 'Blue bowl', 'quantity': 2},
        ],
      },
      if (state == 'collected') ...{
        'recipient': {'name': 'Recipient Person', 'phone': _recipientPhone, 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House 9'},
        'failures': {'count': failures, 'reason': failureReason},
      },
    };
  }

  Map<String, Object?> order() => {
    'id': 7,
    'number': 'DK-000007',
    'status': orderStatus,
    'payment_method': payment,
    'payment_status': payment == 'cod' ? 'unpaid' : 'paid',
    'fulfillment': 'delivery',
    'shop': {'business_name': "Sara's Clay"},
    'customer_name': 'Recipient Person',
    'area': {'city': 'Erbil', 'district': 'Ankawa'},
    'address': {'recipient_name': 'Recipient Person', 'phone': _recipientPhone, 'city': 'Erbil', 'district': 'Iskan', 'details': 'House 9'},
    'items': [
      {'product': 7, 'title': 'Blue bowl', 'quantity': 2, 'unit_price_iqd': 9000, 'line_total_iqd': 18000},
    ],
    'subtotal_iqd': 18000,
    'delivery_fee_iqd': 2500,
    'total_iqd': 20500,
    'actions': <String>[],
    'timeline': [
      {'at': '2026-12-14T09:00:00Z', 'from_status': '', 'status': 'pending', 'payment_status': '', 'reason': '', 'by': 'customer'},
      {'at': '2026-12-14T12:00:00Z', 'from_status': 'preparing', 'status': 'out_for_delivery', 'payment_status': '', 'reason': '', 'by': 'driver'},
      {'at': '2026-12-14T13:00:00Z', 'from_status': 'out_for_delivery', 'status': 'out_for_delivery', 'payment_status': '', 'reason': 'delivery_failed:unreachable', 'by': 'driver'},
    ],
  };

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path.replaceFirst('/api/', '');
    final body = r.body.isEmpty ? <String, dynamic>{} : jsonDecode(r.body) as Map<String, dynamic>;
    log.add('${r.method} $path');
    queries.add(r.url.queryParameters);
    if (r.method != 'GET') bodies.add(body);
    if (offline && r.method == 'GET' && (path.endsWith('/delivery/') || path.endsWith('/driver/') || path == 'driver/deliveries/5/')) {
      throw http.ClientException('offline');
    }
    switch (path) {
      case 'driver/profile/':
        if (r.method == 'PATCH') {
          workPhone = body['work_phone'] as String? ?? workPhone;
          available = body['available'] as bool? ?? available;
        }
        return json({'available': available, 'work_phone': workPhone, 'consent_version': 'v1', 'consent_at': null, 'blocked': null});
      case 'driver/deliveries/':
        if (failList > 0) {
          failList--;
          throw http.ClientException('offline');
        }
        final tab = r.url.queryParameters['state'];
        final here = tab == 'offers' && state == 'offered' || tab == 'active' && state != 'offered' && state != 'closed';
        return json(page([if (here) delivery()], count: tab == 'history' ? historyCount : null));
      case 'driver/deliveries/5/':
        if (gate != null) await gate!.future;
        if (refused > 0) return failure('permission_denied', refused);
        return gone ? failure('not_found', 404) : json(delivery());
      case 'auth/logout/':
        return http.Response('', 204);
      case 'artisans/orders/7/' || 'admin/orders/7/' || 'orders/7/':
        return json(order());
      case 'artisans/orders/7/driver/' || 'admin/orders/7/driver/':
        if (gate != null) await gate!.future;
        if (r.method == 'POST') return json({}, 201);
        return json({'results': attempts, 'next_attempt': attempts.length + 1, 'blocked': blocked});
      case 'artisans/orders/7/drivers/':
        return json({
          'results': [
            {'driver': 'ref-1', 'name': 'Karwan Driver'},
          ],
        });
      case 'orders/7/delivery/':
        if (gate != null) await gate!.future;
        return customerStatus == 200 ? json({'delivery': customer}) : failure('not_found', customerStatus);
      case 'artisans/notifications/':
        return json({});
      case 'messages/summary/' || 'messaging/summary/':
        return json({'customer': {'unread': 0}, 'shop': {'unread': 0}});
      case 'notifications/summary/':
        return json({
          'customer': {'unread': 1, 'unread_messages': 0},
          'shop': {'unread': 2, 'unread_messages': 0},
          if (driverRole) 'driver': {'unread': notices.length, 'unread_messages': 0},
        });
      case 'notifications/':
        return json({'results': r.url.queryParameters['audience'] == 'driver' ? notices : [], 'next': null});
    }
    if (path.startsWith('driver/deliveries/5/')) {
      final action = path.split('/')[3];
      switch (action) {
        case 'accept':
          state = 'accepted';
        case 'collect':
          state = 'collected';
        case 'deliver':
          state = 'closed';
        case 'fail':
          if (limit) return failure('failure_limit', 409);
          failures = body['failure'] as int;
          failureReason = body['reason'] as String;
      }
      if (lose) {
        lose = false;
        throw http.ClientException('lost');
      }
      return json(delivery());
    }
    if (path.contains('/driver/')) return json({});
    if (path.startsWith('messag') || path.startsWith('chat')) return failure('not_found', 404);
    return failure('not_found', 404);
  }
}

Map<String, Object?> attempt(String state, List<String> actions, {String? phone, int failures = 0, int number = 1, bool revoked = false}) => {
  'revoked': revoked,
  'attempt': number,
  'state': state,
  'outcome': '',
  'driver': {'name': 'Karwan Driver', 'work_phone': ?phone},
  'offered_at': '2026-12-14T10:00:00Z',
  'accepted_at': null,
  'ready_at': null,
  'collected_at': null,
  'closed_at': null,
  'failures': {'count': failures, 'reason': failures > 0 ? 'refused' : ''},
  'actions': actions,
};

Future<Session> _session(Server server, {List<String> roles = const ['customer', 'driver'], String? language}) => fakeSession(
  server.call,
  user: account(roles: roles, language: language ?? 'en'),
  language: language,
);

/// Screens stop reading once they are gone; nothing is left ticking.
Future<void> _finish(WidgetTester tester, Session session) async {
  await tester.pumpWidget(const SizedBox());
  session.notices.reset();
  session.messaging.reset();
  await tester.pump(const Duration(seconds: 1));
}

Future<Session> _delivery(WidgetTester tester, Server server, {String language = 'en', Size size = const Size(390, 2000)}) async {
  phone(tester, size);
  final session = await _session(server, language: language);
  await open(tester, session, DriverDeliveryScreen(session: session, id: 5), language: language);
  return session;
}

void main() {
  group('Driver', () {
    testWidgets('the recipient is not shown until the package is collected', (tester) async {
      final server = Server()..ready = true;
      final session = await _delivery(tester, server);
      expect(find.textContaining('Workshop lane'), findsNothing, reason: 'an offer names districts only');
      expect(find.textContaining('Recipient Person'), findsNothing);
      expect(find.text('Ankawa, Erbil'), findsOneWidget, reason: 'an English screen has an English comma');

      await tapText(tester, 'Accept');
      await tester.tap(find.widgetWithText(FilledButton, 'Accept').last);
      await tester.pumpAndSettle();
      expect(find.textContaining('Workshop lane'), findsOneWidget);
      expect(find.textContaining('Recipient Person'), findsNothing);

      await tapText(tester, 'I have collected it');
      await tester.tap(find.widgetWithText(FilledButton, 'I have collected it').last);
      await tester.pumpAndSettle();
      expect(find.textContaining('Recipient Person'), findsOneWidget);
      expect(find.textContaining(_recipientPhone), findsOneWidget);

      // Withdrawn or revoked elsewhere: the next read takes everything private off the screen.
      server.gone = true;
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      expect(find.textContaining('Recipient Person'), findsNothing);
      expect(find.textContaining(_recipientPhone), findsNothing);
      expect(find.textContaining('Workshop lane'), findsNothing);
      expect(find.text(T.dlvUnavailable.en), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets('an answer that arrives after signing out shows nothing', (tester) async {
      final server = Server()
        ..state = 'collected'
        ..gate = Completer<void>();
      phone(tester, const Size(390, 2000));
      final session = await _session(server);
      await tester.pumpWidget(MaterialApp(home: DriverDeliveryScreen(session: session, id: 5), localizationsDelegates: appLocalizationsDelegates));
      await tester.pump();
      await session.logout();
      server.gate!.complete();
      await tester.pump(const Duration(milliseconds: 100));
      await tester.pump(const Duration(milliseconds: 100));
      expect(find.textContaining('Recipient Person'), findsNothing);
      expect(find.textContaining(_recipientPhone), findsNothing);
      await _finish(tester, session);
    });

    testWidgets('a refused role takes the delivery off the screen', (tester) async {
      final server = Server()..state = 'collected';
      final session = await _delivery(tester, server);
      expect(find.textContaining(_recipientPhone), findsOneWidget);
      server.refused = 403;
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      expect(find.textContaining(_recipientPhone), findsNothing);
      expect(find.text(T.dlvUnavailable.en), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets('removing the work phone also turns availability off', (tester) async {
      final server = Server()
        ..workPhone = _driverPhone
        ..available = true;
      phone(tester, const Size(390, 2000));
      final session = await _session(server);
      await open(tester, session, Scaffold(body: DriverHome(session: session, onProfile: () {})));
      await tapText(tester, T.drvPhoneRemove.en);
      expect(server.bodies.single, {'work_phone': '', 'available': false});
      await _finish(tester, session);
    });

    testWidgets('cash on delivery confirms the exact amount', (tester) async {
      final server = Server()..state = 'collected';
      final session = await _delivery(tester, server);
      await tapText(tester, 'Confirm delivery');
      expect(find.textContaining('20,500'), findsWidgets);
      await tester.tap(find.widgetWithText(FilledButton, 'Confirm delivery').last);
      await tester.pumpAndSettle();
      expect(server.bodies.single, {'cash_iqd': 20500});
      await _finish(tester, session);
    });

    testWidgets('a prepaid delivery sends no amount', (tester) async {
      final server = Server()
        ..state = 'collected'
        ..cash = 0;
      final session = await _delivery(tester, server);
      expect(find.text(T.dlvPrepaid.en), findsOneWidget);
      await tapText(tester, 'Confirm delivery');
      await tester.tap(find.widgetWithText(FilledButton, 'Confirm delivery').last);
      await tester.pumpAndSettle();
      expect(server.bodies.single, isEmpty);
      await _finish(tester, session);
    });

    testWidgets('a failure report without an answer is sent again with the same number', (tester) async {
      final server = Server()
        ..state = 'collected'
        ..lose = true;
      final session = await _delivery(tester, server);
      await tapText(tester, 'Report a failed try');
      await tester.tap(find.text(T.failAddress.en));
      await tester.pump();
      await tester.tap(find.text(T.dlvFailSend.en));
      await tester.pumpAndSettle();
      expect(server.bodies.single, {'failure': 1, 'reason': 'wrong_address'});
      // The reload shows the server took it, so nothing asks to be sent again.
      expect(find.textContaining('Failed tries'), findsOneWidget);
      expect(find.text(T.retry.en), findsNothing);
      await _finish(tester, session);
    });

    testWidgets('a work phone is saved only with consent', (tester) async {
      final server = Server();
      phone(tester, const Size(390, 2000));
      final session = await _session(server);
      await open(tester, session, Scaffold(body: DriverHome(session: session, onProfile: () {})));
      expect(tester.widget<Switch>(find.byType(Switch)).onChanged, isNull, reason: 'no phone, no availability');
      await tester.enterText(find.byType(TextFormField), _driverPhone);
      await tester.pump();
      final save = find.widgetWithText(FilledButton, T.save.en);
      expect(tester.widget<FilledButton>(save).onPressed, isNull);
      await tapText(tester, T.drvPhoneAccept.en);
      await tester.tap(save);
      await tester.pumpAndSettle();
      expect(server.bodies.single, {'work_phone': _driverPhone, 'accept_work_phone': true});
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      expect(server.bodies.last, {'available': true});
      await _finish(tester, session);
    });
  });

  group('Shop and Super Admin', () {
    Future<Session> order(WidgetTester tester, Server server, {bool admin = false, String language = 'en', Size size = const Size(390, 2400)}) async {
      phone(tester, size);
      final session = await _session(
        server,
        roles: admin ? const ['customer', 'admin', 'super_admin'] : const ['customer', 'artisan'],
        language: language,
      );
      await open(tester, session, OrderScreen(session: session, id: 7, artisan: !admin, admin: admin), language: language);
      return session;
    }

    testWidgets('a Driver is offered with the attempt number shown', (tester) async {
      final server = Server();
      final session = await order(tester, server);
      await tapText(tester, T.dlvAssign.en);
      await tapText(tester, 'Karwan Driver');
      await tester.tap(find.widgetWithText(FilledButton, T.dlvOffer.en));
      await tester.pumpAndSettle();
      expect(server.bodies.single, {'driver': 'ref-1', 'attempt': 1});
      await _finish(tester, session);
    });

    testWidgets('only the actions the server allows are offered; an old order says why there are none', (tester) async {
      final server = Server()..blocked = 'order_not_assignable';
      final session = await order(tester, server);
      expect(find.text(T.dlvNotEligible.en), findsOneWidget);
      expect(find.text(T.dlvAssign.en), findsNothing);
      server
        ..blocked = 'driver_assigned'
        ..attempts = [attempt('accepted', ['ready', 'withdraw'], phone: _driverPhone)];
      await tapTooltip(tester, T.ordRefresh.en);
      expect(find.textContaining(_driverPhone), findsOneWidget);
      expect(find.text(T.dlvReady.en), findsOneWidget);
      expect(find.text(T.dlvReturned.en), findsNothing);
      await tapText(tester, T.dlvReady.en);
      await tester.tap(find.widgetWithText(FilledButton, T.dlvReady.en).last);
      await tester.pumpAndSettle();
      expect(server.bodies.single, {'attempt': 1});
      await _finish(tester, session);
    });

    testWidgets('without a pickup point the shop is sent to set one', (tester) async {
      final server = Server()..blocked = 'pickup_point_required';
      final session = await order(tester, server);
      expect(find.text(T.dlvPickupNeeded.en), findsOneWidget);
      expect(find.text(T.pickupTitle.en), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets('writing goods off spells out the consequences and needs a reason', (tester) async {
      final server = Server()
        ..orderStatus = 'out_for_delivery'
        ..blocked = 'driver_assigned'
        ..attempts = [attempt('collected', ['delivered', 'write_off'], failures: 1)];
      final session = await order(tester, server, admin: true);
      await tapText(tester, T.dlvWriteOff.en);
      for (final consequence in [T.dlvWriteOffCancel, T.dlvWriteOffStock, T.dlvWriteOffPayment]) {
        expect(find.text(consequence.en), findsOneWidget);
      }
      expect(find.text(T.dlvReasonNote.en), findsOneWidget);
      expect(find.text(T.ordReason.en), findsNothing, reason: 'the Customer never reads this reason');
      final confirmButton = find.widgetWithText(FilledButton, T.dlvWriteOff.en);
      expect(tester.widget<FilledButton>(confirmButton).onPressed, isNull);
      await tester.enterText(find.byType(TextFormField), 'Lost on the road');
      await tester.pump();
      await tester.tap(confirmButton);
      await tester.pumpAndSettle();
      expect(server.log, contains('POST admin/orders/7/driver/write-off/'));
      expect(server.bodies.single, {'attempt': 1, 'confirm': true, 'reason': 'Lost on the road'});
      await _finish(tester, session);
    });

    testWidgets('recording a delivery needs the exact cash confirmed', (tester) async {
      final server = Server()
        ..orderStatus = 'out_for_delivery'
        ..blocked = 'driver_assigned'
        ..attempts = [attempt('collected', ['delivered', 'write_off'], revoked: true)];
      final session = await order(tester, server, admin: true);
      expect(find.text(T.ordStuckDriver.en), findsOneWidget, reason: 'the Super Admin is not told to confirm a return');
      expect(find.text(T.dlvHeldRevoked.en), findsNothing);
      await tapText(tester, T.dlvRecord.en);
      await tester.enterText(find.byType(TextFormField), 'Customer confirmed by phone');
      await tester.pump();
      final confirmButton = find.widgetWithText(FilledButton, T.dlvRecord.en);
      expect(tester.widget<FilledButton>(confirmButton).onPressed, isNull);
      await tester.tap(find.byType(CheckboxListTile));
      await tester.pump();
      await tester.tap(confirmButton);
      await tester.pumpAndSettle();
      expect(server.bodies.single, {'attempt': 1, 'confirm': true, 'reason': 'Customer confirmed by phone', 'cash_iqd': 20500});
      await _finish(tester, session);
    });

    testWidgets('the timeline names the Driver and the failed try', (tester) async {
      final server = Server()..orderStatus = 'out_for_delivery';
      final session = await order(tester, server);
      expect(find.textContaining('${T.evFailed.en}: ${T.failUnreachable.en}'), findsOneWidget);
      expect(find.textContaining(T.evByDriver.en), findsNWidgets(2));
      await _finish(tester, session);
    });
  });

  group('Customer', () {
    testWidgets('the Driver is shown only while the server says so', (tester) async {
      final server = Server()
        ..orderStatus = 'out_for_delivery'
        ..customer = {
          'state': 'on_the_way',
          'driver': {'name': 'Karwan Driver', 'work_phone': _driverPhone},
        };
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer']);
      await open(tester, session, OrderScreen(session: session, id: 7));
      expect(find.textContaining(_driverPhone), findsOneWidget);

      server.customer = {'state': 'interrupted', 'driver': null};
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      expect(find.textContaining(_driverPhone), findsNothing);
      expect(find.text(T.dlvCustInterrupted.en), findsOneWidget);

      server.customer = {
        'state': 'on_the_way',
        'driver': {'name': 'Karwan Driver', 'work_phone': _driverPhone},
      };
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      server.customerStatus = 404;
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      expect(find.textContaining(_driverPhone), findsNothing, reason: 'what cannot be confirmed is not shown');
      await _finish(tester, session);
    });
  });

  group('Unconfirmed contacts', () {
    Future<void> wait(WidgetTester tester, int seconds) async {
      for (var passed = 0; passed < seconds; passed += 10) {
        await tester.pump(const Duration(seconds: 10));
        await tester.pump();
      }
    }

    testWidgets('the Driver screen hides them once the server has been silent too long', (tester) async {
      final server = Server()..state = 'collected';
      final session = await _delivery(tester, server);
      server.offline = true;
      await wait(tester, 60);
      expect(find.textContaining(_recipientPhone), findsOneWidget, reason: 'a short gap keeps the Driver working');
      await wait(tester, 600);
      expect(find.textContaining(_recipientPhone), findsNothing);
      expect(find.textContaining('Recipient Person'), findsNothing);
      expect(find.textContaining('House 9'), findsNothing);
      expect(find.textContaining('Workshop lane'), findsNothing);
      expect(find.textContaining('+9647500000001'), findsNothing, reason: 'the shop phone');
      expect(find.text(ltr('DK-000007')), findsOneWidget, reason: 'which delivery it is stays readable');
      server.offline = false;
      await tapText(tester, T.retry.en);
      expect(find.textContaining(_recipientPhone), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets('after a long sleep they are hidden before the first read answers', (tester) async {
      final server = Server()..state = 'collected';
      final session = await _delivery(tester, server);
      var later = Duration.zero;
      session.messaging.now = () => DateTime.now().add(later);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      later = const Duration(minutes: 10); // a phone's timers may not count its sleep
      server.gate = Completer<void>();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
      expect(find.textContaining(_recipientPhone), findsNothing);
      server.gate!.complete();
      server.gate = null;
      await tester.pumpAndSettle();
      expect(find.textContaining(_recipientPhone), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets("the shop's section hides the Driver's work phone the same way", (tester) async {
      final server = Server()
        ..blocked = 'driver_assigned'
        ..attempts = [attempt('accepted', ['ready', 'withdraw'], phone: _driverPhone)];
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer', 'artisan']);
      await open(tester, session, OrderScreen(session: session, id: 7, artisan: true));
      server.offline = true;
      await wait(tester, 600);
      expect(find.textContaining(_driverPhone), findsNothing);
      expect(find.textContaining('Karwan Driver'), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets("the shop's section hides the Driver's work phone after a long sleep, before its read answers", (tester) async {
      final server = Server()
        ..blocked = 'driver_assigned'
        ..attempts = [attempt('accepted', ['withdraw'], phone: _driverPhone)];
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer', 'artisan']);
      await open(tester, session, OrderScreen(session: session, id: 7, artisan: true));
      expect(find.textContaining(_driverPhone), findsOneWidget);
      var later = Duration.zero;
      session.messaging.now = () => DateTime.now().add(later);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      later = const Duration(minutes: 10); // a phone's timers may not count its sleep
      server.gate = Completer<void>();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
      expect(find.textContaining(_driverPhone), findsNothing);
      server.gate!.complete();
      server.gate = null;
      await tester.pumpAndSettle();
      await _finish(tester, session);
    });

    testWidgets("the Customer's card hides the Driver's contact after a long sleep, before its read answers", (tester) async {
      final server = Server()
        ..orderStatus = 'out_for_delivery'
        ..customer = {
          'state': 'on_the_way',
          'driver': {'name': 'Karwan Driver', 'work_phone': _driverPhone},
        };
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer']);
      await open(tester, session, OrderScreen(session: session, id: 7));
      expect(find.textContaining(_driverPhone), findsOneWidget);
      var later = Duration.zero;
      session.messaging.now = () => DateTime.now().add(later);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      later = const Duration(minutes: 10);
      server.gate = Completer<void>();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
      expect(find.textContaining(_driverPhone), findsNothing);
      server.gate!.complete();
      server.gate = null;
      await tester.pumpAndSettle();
      await _finish(tester, session);
    });

    testWidgets("the Customer's card shows no contact it cannot confirm after being covered", (tester) async {
      final server = Server()
        ..orderStatus = 'out_for_delivery'
        ..customer = {
          'state': 'on_the_way',
          'driver': {'name': 'Karwan Driver', 'work_phone': _driverPhone},
        };
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer']);
      await open(tester, session, OrderScreen(session: session, id: 7));
      final navigator = tester.state<NavigatorState>(find.byType(Navigator).first);
      navigator.push(MaterialPageRoute<void>(builder: (_) => const Scaffold()));
      await tester.pumpAndSettle();
      server.offline = true;
      await wait(tester, 600);
      navigator.pop();
      await tester.pumpAndSettle();
      expect(find.textContaining(_driverPhone), findsNothing);
      await _finish(tester, session);
    });
  });

  group('Review findings', () {
    testWidgets('an open dialog does not stop the delivery being read', (tester) async {
      final server = Server()..state = 'collected';
      final session = await _delivery(tester, server);
      await tapText(tester, 'Confirm delivery');
      server.gone = true; // resolved by the shop or the Super Admin meanwhile
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      expect(find.textContaining(_recipientPhone), findsNothing);
      await _finish(tester, session);
    });

    testWidgets('retrying a failed refresh asks for the same page again', (tester) async {
      final server = Server();
      phone(tester, const Size(390, 2000));
      final session = await _session(server);
      await open(tester, session, Scaffold(body: DriverHome(session: session, onProfile: () {})));
      server.failList = 1;
      await tapTooltip(tester, T.ordRefresh.en);
      server.log.clear();
      await tapText(tester, T.retry.en);
      expect(server.log, contains('GET driver/deliveries/'));
      expect(server.queries.last['page'], isNull, reason: 'the page that failed, not the one after it');
      await _finish(tester, session);
    });

    testWidgets('nothing asks to be sent again once the delivery has ended', (tester) async {
      final server = Server()
        ..state = 'collected'
        ..lose = true
        ..offline = true;
      final session = await _delivery(tester, server..offline = false);
      server.offline = true; // the report and the reading after it get no answer
      await tapText(tester, 'Report a failed try');
      await tester.tap(find.text(T.failAddress.en));
      await tester.pump();
      await tester.tap(find.text(T.dlvFailSend.en));
      await tester.pumpAndSettle();
      expect(find.text(T.retry.en), findsWidgets);
      server
        ..offline = false
        ..state = 'closed'
        ..outcome = 'returned';
      await tapTooltip(tester, T.ordRefresh.en);
      expect(find.text(T.retry.en), findsNothing);
      expect(find.text(T.offline.en), findsNothing, reason: 'the old failure is not left on screen');
      await _finish(tester, session);
    });

    testWidgets('the order above the delivery section follows what the section learns', (tester) async {
      final server = Server()
        ..blocked = 'driver_assigned'
        ..attempts = [attempt('accepted', ['withdraw'], phone: _driverPhone)];
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer', 'artisan']);
      await open(tester, session, OrderScreen(session: session, id: 7, artisan: true));
      server
        ..orderStatus = 'out_for_delivery'
        ..attempts = [attempt('collected', [])];
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      expect(find.text(T.ordOut.en), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets('the count in hand belongs to the active list only', (tester) async {
      final server = Server()
        ..state = 'accepted'
        ..historyCount = 40;
      phone(tester, const Size(390, 2000));
      final session = await _session(server);
      await open(tester, session, Scaffold(body: DriverHome(session: session, onProfile: () {})));
      await tapText(tester, T.ordActive.en);
      expect(find.textContaining('of 5 deliveries'), findsOneWidget);
      await tapText(tester, T.history.en);
      server.failList = 1;
      await tapText(tester, T.ordActive.en);
      expect(find.textContaining('of 5 deliveries'), findsNothing);
      await _finish(tester, session);
    });

    testWidgets('the shop is told a Driver was removed, also after a failed try', (tester) async {
      final server = Server()
        ..orderStatus = 'out_for_delivery'
        ..blocked = 'driver_assigned'
        ..attempts = [attempt('collected', ['returned'], failures: 1, revoked: true)];
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer', 'artisan']);
      await open(tester, session, OrderScreen(session: session, id: 7, artisan: true));
      expect(find.text(T.dlvHeldRevoked.en), findsOneWidget);
      server.attempts = [attempt('collected', ['returned'], failures: 1)];
      await tester.pump(const Duration(seconds: 31));
      await tester.pumpAndSettle();
      expect(find.text(T.dlvHeldRevoked.en), findsNothing, reason: 'a failed try alone is not a removal');
      await _finish(tester, session);
    });

    testWidgets('a name keeps its own direction inside a sentence', (tester) async {
      final server = Server();
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer', 'artisan']);
      await open(tester, session, OrderScreen(session: session, id: 7, artisan: true));
      await tapText(tester, T.dlvAssign.en);
      await tapText(tester, 'Karwan Driver');
      expect(find.textContaining('\u2068Karwan Driver\u2069'), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets('three notification tabs fit a narrow phone', (tester) async {
      final fonts = FontLoader('Vazirmatn')..addFont(rootBundle.load('assets/fonts/Vazirmatn.ttf'));
      // Outside the fake clock, so the font-change message has arrived before anything is drawn.
      await tester.runAsync(fonts.load);
      await tester.pump();
      final server = Server();
      phone(tester, const Size(320, 640));
      final session = await _session(server);
      await tester.pumpWidget(
        MaterialApp(
          theme: appTheme(warm: true),
          localizationsDelegates: appLocalizationsDelegates,
          home: NotificationsScreen(session: session),
        ),
      );
      await tester.pumpAndSettle();
      for (final label in [T.customer.en, T.artisan.en, T.driver.en]) {
        final text = tester.renderObject<RenderParagraph>(find.descendant(of: find.widgetWithText(Tab, label), matching: find.text(label)));
        expect(text.size.width, greaterThanOrEqualTo(text.getMaxIntrinsicWidth(double.infinity) - 0.5), reason: '$label is cut off');
      }
      await _finish(tester, session);
    });
  });

  group('Failed-try limit', () {
    testWidgets('the refusal is explained in words, and nothing asks to be sent again', (tester) async {
      final server = Server()
        ..state = 'collected'
        ..failures = 19
        ..failureReason = 'other'
        ..limit = true;
      final session = await _delivery(tester, server);
      await tapText(tester, 'Report a failed try');
      await tester.tap(find.text(T.failAddress.en));
      await tester.pump();
      await tester.tap(find.text(T.dlvFailSend.en));
      await tester.pumpAndSettle();
      expect(find.text(T.errFailureLimit.en), findsOneWidget);
      expect(find.text(T.retry.en), findsNothing, reason: 'a refusal is not a lost answer');
      await _finish(tester, session);
    });

    testWidgets('once the server stops offering the report, the button goes and delivering stays', (tester) async {
      final server = Server()
        ..state = 'collected'
        ..failures = 20
        ..failureReason = 'other';
      final session = await _delivery(tester, server);
      expect(find.text(T.dlvFail.en), findsNothing);
      expect(find.text(T.dlvDeliver.en), findsOneWidget);
      await _finish(tester, session);
    });

    test('every language has the message', () {
      for (final language in AppLanguage.values) {
        expect(T.errFailureLimit.text(language), isNotEmpty);
      }
    });
  });

  group('Wording', () {
    testWidgets('a phone number in the delivery address keeps its plus sign in front, in Arabic too', (tester) async {
      final server = Server()..orderStatus = 'out_for_delivery';
      phone(tester, const Size(390, 2400));
      final session = await _session(server, roles: const ['customer'], language: 'ar');
      await open(tester, session, OrderScreen(session: session, id: 7), language: 'ar');
      expect(find.text(ltr(_recipientPhone)), findsOneWidget);
      await _finish(tester, session);
    });

    test('the Sorani disclosure says the details follow the collection of the package', () {
      expect(T.discDriver.ckb, contains('پاکێجەکە'));
    });
  });

  group('Notices', () {
    test('the bell counts the Driver side once', () {
      final counts = NoticeCounts.fromJson({
        'customer': {'unread': 1, 'unread_messages': 0},
        'shop': {'unread': 2, 'unread_messages': 0},
        'driver': {'unread': 3, 'unread_messages': 0},
      });
      expect((counts.total, counts.of(NoticeSide.driver), counts.markable(NoticeSide.driver)), (6, 3, 3));
    });

    testWidgets('a Driver has a third tab, and a delivery notice opens the delivery', (tester) async {
      final server = Server()
        ..notices = [
          {
            'id': 1,
            'kind': 'delivery_offered',
            'audience': 'driver',
            'activity_at': '2026-12-14T10:00:00Z',
            'read': true,
            'can_mark_read': true,
            'target': {'type': 'delivery', 'id': 5},
            'number': 'DK-000007',
          },
        ];
      phone(tester, const Size(390, 1600));
      final session = await _session(server);
      await open(tester, session, NotificationsScreen(session: session, side: NoticeSide.driver));
      expect(find.byType(Tab), findsNWidgets(3));
      expect(find.text(T.notifDrvOffer.en), findsOneWidget);
      await tapText(tester, T.notifDrvOffer.en);
      expect(find.byType(DriverDeliveryScreen), findsOneWidget);
      await _finish(tester, session);
    });

    testWidgets('without the role there is no Driver tab', (tester) async {
      final server = Server()..driverRole = false;
      final session = await _session(server, roles: const ['customer']);
      await open(tester, session, NotificationsScreen(session: session));
      expect(find.byType(Tab), findsNWidgets(2));
      await _finish(tester, session);
    });
  });

  testWidgets('a write-off reads clearly in the audit log', (tester) async {
    phone(tester);
    final entry = AuditEntry.fromJson({
      'id': 1,
      'action': 'delivery_written_off',
      'actor': {'email': 'root@example.test'},
      'target': null,
      'object_type': 'order',
      'object_id': 2,
      'changes': {
        'attempt': 1,
        'driver': 10,
        'order_status': ['out_for_delivery', 'cancelled'],
        'payment_status': ['unpaid', 'voided'],
        'stock_state': ['held', 'lost'],
        'reason': 'Lost on the road',
      },
      'created_at': '2026-12-15T00:12:00Z',
    });
    await tester.pumpWidget(MaterialApp(localizationsDelegates: appLocalizationsDelegates, home: Scaffold(body: AuditTile(entry))));
    expect(find.text(T.actionDlvWrittenOff.en), findsOneWidget);
    expect(find.textContaining('${T.auditStock.en}: ${T.heldReserved.en}'), findsOneWidget);
    expect(find.textContaining('Payment: Payment'), findsNothing);
    expect(find.text('${T.coUnpaid.en} » ${T.coVoided.en}'), findsOneWidget);
    expect(find.textContaining('Lost on the road'), findsOneWidget);

    // A delivery recorded with its cash was not paid in the simulation.
    final recorded = AuditEntry.fromJson({
      'id': 2,
      'action': 'delivery_recorded',
      'actor': {'email': 'root@example.test'},
      'target': null,
      'object_type': 'order',
      'object_id': 3,
      'changes': {'payment_status': ['unpaid', 'paid'], 'cash_iqd': 11500},
      'created_at': '2026-12-15T00:20:00Z',
    });
    await tester.pumpWidget(MaterialApp(localizationsDelegates: appLocalizationsDelegates, home: Scaffold(body: AuditTile(recorded))));
    expect(find.text('${T.coUnpaid.en} » ${T.ordPaidCash.en}'), findsOneWidget);
    expect(find.textContaining(T.coPaid.en), findsNothing);
  });

  test('a session ended by the server is refreshed once and signed out', () async {
    var refreshes = 0;
    var signedIn = false;
    final session = await fakeSession((r) async {
      if (r.url.path.endsWith('auth/refresh/')) {
        refreshes++;
        return failure('token_not_valid', 401);
      }
      // A token from before the account's sessions were ended.
      return signedIn ? failure('token_not_valid', 401) : failure('not_found', 404);
    }, user: account(roles: ['customer', 'driver']));
    signedIn = true;
    final results = await Future.wait([
      session.api.driverDelivery(5).then((_) => 'ok', onError: (_) => 'refused'),
      session.api.customerDelivery(7).then((_) => 'ok', onError: (_) => 'refused'),
    ]);
    expect(results, ['refused', 'refused']);
    expect(refreshes, 1);
    expect(session.status, SessionStatus.signedOut);
    expect(session.api.hasSession, isFalse);
  });

  group('right to left on a narrow screen', () {
    for (final language in ['ar', 'ckb']) {
      testWidgets('the delivery, the order section and the write-off dialog fit ($language)', (tester) async {
        final server = Server()
          ..state = 'collected'
          ..failures = 2
          ..failureReason = 'unreachable';
        final session = await _delivery(tester, server, language: language, size: const Size(320, 640));
        expect(Directionality.of(tester.element(find.byType(DriverDeliveryScreen))), TextDirection.rtl);
        await tester.drag(find.byType(SingleChildScrollView).first, const Offset(0, -2000));
        await tester.pumpAndSettle();
        await _finish(tester, session);

        server
          ..orderStatus = 'out_for_delivery'
          ..blocked = 'driver_assigned'
          ..attempts = [attempt('collected', ['delivered', 'write_off', 'returned'])];
        final admin = await _session(server, roles: const ['customer', 'admin', 'super_admin'], language: language);
        await open(tester, admin, OrderScreen(session: admin, id: 7, admin: true), language: language);
        final button = find.text(T.dlvWriteOff.text(AppLanguage.fromCode(language)));
        await tester.ensureVisible(button);
        await tester.pumpAndSettle();
        await tester.tap(button);
        await tester.pumpAndSettle();
        expect(find.byType(AlertDialog), findsOneWidget);
        await _finish(tester, admin);
      });
    }
  });

}

Future<void> tapTooltip(WidgetTester tester, String message) async {
  await tester.tap(find.byTooltip(message));
  await tester.pumpAndSettle();
}
