/// Driver delivery on a device or emulator, against a disposable server: the Customer's disclosure,
/// the Driver's workspace, the shop's steps, the Customer's view, one Super Admin write-off and a
/// right-to-left look. A smoke test, not the full journey.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...` and `--dart-define=STAMP=<up to 8 digits>`. It registers
/// accounts.
library;

import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/screens/cart.dart';
import 'package:dastkar/screens/delivery_panel.dart';
import 'package:dastkar/screens/driver.dart';
import 'package:dastkar/screens/notifications.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, login, openSection, tap, until, upload;
import 'messaging_emulator_test.dart' show get, shot;
import 'orders_emulator_test.dart' show Memory, accept, png, settle;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _stamp = String.fromEnvironment('STAMP');
const _driverPhone = '07509990001';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('a delivery from checkout to cash, and a write-off', (tester) async {
    final bytes = (await tester.runAsync(png))!;
    final digits = _stamp.padLeft(8, '0');

    Future<Map<String, dynamic>> api(String method, String path, String token, [Map<String, Object?>? body]) async {
      final (status, answer) = await call(method, path, token: token, body: body ?? (method == 'GET' ? null : {}));
      expect(status, lessThan(300), reason: '$method $path $answer');
      return answer as Map<String, dynamic>? ?? const {};
    }

    Future<(String, String)> register(String tag, String name, String last) async {
      final email = '$tag$_stamp@example.test';
      final (status, body) = await call('POST', 'auth/register/', body: {
        'email': email,
        'full_name': name,
        'phone_number': '07$digits$last',
        'password': _password,
      }); // fmt: skip
      expect(status, 201, reason: '$body');
      return (email, (body as Map<String, dynamic>)['access'] as String);
    }

    // --- Accounts, a shop with a product, and a Driver ------------------------------------------
    final (artisanEmail, artisan) = await register('da', 'Maker', '1');
    final (buyerEmail, buyer) = await register('db', 'Buyer Person', '2');
    final (driverEmail, driver) = await register('dd', 'Driver Person $_stamp', '3');
    final root = await login('root@example.test');
    final crafts = ((await api('GET', 'catalog/categories/', artisan))['results'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((c) => c['name'] == 'Handmade Crafts');
    final pottery = ((await api('GET', 'catalog/categories/${crafts['id']}/', artisan))['subcategories'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int; // fmt: skip
    await api('POST', 'artisans/application/', artisan);
    await api('PATCH', 'artisans/application/', artisan, {
      'business_name': 'Delivery $_stamp',
      'description': 'Handmade goods',
      'operates_from': 'home',
      'city': 'Erbil',
      'district': 'Ankawa',
      'public_phone': '07501234567',
      'accept_terms': true,
      'accept_public_phone': true,
      'specialties': [pottery],
    });
    final submitted = await api('POST', 'artisans/application/submit/', artisan);
    await api('POST', 'admin/artisans/applications/${submitted['id']}/approve/', root, {
      'specialties': [
        {'subcategory': pottery, 'approved': true, 'reason': ''},
      ],
    });
    await api('PATCH', 'artisans/shop/', artisan, {'offers_delivery': true, 'delivery_fee_iqd': 2500});
    final product = (await api('POST', 'artisans/products/', artisan, {
      'subcategory': pottery,
      'title': 'Cup $_stamp',
      'description': 'Handmade',
      'price_iqd': 9000,
      'stock_quantity': 5,
      'attributes': {'materials': 'Clay'},
    }))['id'] as int; // fmt: skip
    await upload('artisans/products/$product/images/', artisan, bytes);
    await api('POST', 'artisans/products/$product/publish/', artisan);
    final driverId = (await api('GET', 'auth/me/', driver))['id'] as int;
    await api('PATCH', 'admin/users/$driverId/', root, {'is_driver': true});
    final address = (await api('POST', 'addresses/', buyer, {
      'recipient_name': 'Recipient Person',
      'phone': '07501112233',
      'city': 'Erbil',
      'district': 'Iskan',
      'details': 'House 9',
    }))['id'] as int; // fmt: skip
    await api('POST', 'cart/items/', buyer, {'product': product, 'quantity': 1});

    // --- One app per account, signed in once ----------------------------------------------------
    final sessions = <String, Session>{};
    Future<Session> app(String email, {AppLanguage language = AppLanguage.en}) async {
      await tester.pumpWidget(const SizedBox());
      var session = sessions[email];
      if (session == null) {
        final store = Memory(language.code);
        session = Session(ApiClient(store: store), store);
        await session.start();
        await session.login(email, _password);
        sessions[email] = session;
      }
      await session.setLanguage(language);
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      return session;
    }

    NavigatorState navigator() => tester.state<NavigatorState>(find.byType(Navigator).first);
    Future<void> open(Widget page) async {
      navigator().push<void>(MaterialPageRoute(builder: (_) => page));
      await tester.pump(const Duration(seconds: 1));
      await settle(tester);
    }

    Future<void> back() async {
      navigator().pop();
      await tester.pump(const Duration(seconds: 1));
      await settle(tester);
    }

    Finder button(String label) => find.widgetWithText(FilledButton, label);
    Finder part(String text) => find.textContaining(text);

    // --- The Customer: the disclosure is shown and the order records it -------------------------
    var session = await app(buyerEmail);
    await open(CartScreen(session: session));
    await tap(tester, button(T.coTitle.en)); // the way the app gets to checkout
    await until(tester, find.text(T.discDriver.en));
    await shot(tester, 'checkout');
    await tap(tester, button(T.coPlace.en));
    await accept(tester, T.coPlace.en);
    await until(tester, find.byType(OrderScreen));
    final order = ((await api('GET', 'orders/', buyer))['results'] as List<dynamic>).first as Map<String, dynamic>;
    final orderId = order['id'] as int;
    final number = order['number'] as String;
    await api('POST', 'artisans/orders/$orderId/confirm/', artisan);
    await api('POST', 'artisans/orders/$orderId/prepare/', artisan);

    // --- The Driver: work phone with consent, then available ------------------------------------
    session = await app(driverEmail);
    await openSection(tester, T.deliveries.en);
    await until(tester, find.byType(TextFormField));
    await tester.enterText(find.byType(TextFormField), _driverPhone);
    await tester.pump(const Duration(milliseconds: 500));
    await tap(tester, find.text(T.drvPhoneAccept.en));
    await tap(tester, button(T.save.en));
    await until(tester, find.text(T.drvPhoneChange.en));
    await tap(tester, find.byType(Switch));
    await eventually(tester, () async => (await get(driver, 'driver/profile/'))['available'] == true, 'available');
    await shot(tester, 'driver-home');

    // --- The shop: pickup point, then an offer --------------------------------------------------
    session = await app(artisanEmail);
    await open(PickupPointScreen(session: session));
    await until(tester, find.byType(TextFormField));
    final fields = find.byType(TextFormField);
    for (final (i, text) in ['Erbil', 'Ankawa', 'Workshop lane 3', 'Blue door'].indexed) {
      await tester.ensureVisible(fields.at(i));
      await tester.enterText(fields.at(i), text);
    }
    await tester.pump(const Duration(milliseconds: 500));
    await shot(tester, 'pickup-point');
    await tap(tester, button(T.save.en));
    await eventually(tester, () async => (await get(artisan, 'artisans/pickup-point/'))['pickup_point'] != null, 'saved');
    await open(OrderScreen(session: session, id: orderId, artisan: true));
    await tap(tester, find.text(T.dlvAssign.en));
    await tap(tester, find.text('Driver Person $_stamp'));
    await accept(tester, T.dlvOffer.en);
    await until(tester, find.text(T.dlvOffered.en));
    await shot(tester, 'shop-offered');

    // --- The Driver: the notice opens the offer -------------------------------------------------
    session = await app(driverEmail);
    await until(tester, find.byType(NotificationBell));
    await tap(tester, find.byType(NotificationBell));
    await until(tester, find.text(T.notifDrvOffer.en));
    await shot(tester, 'driver-notices');
    await tap(tester, find.text(T.notifDrvOffer.en));
    await until(tester, find.byType(DriverDeliveryScreen));
    await until(tester, find.text(ltr(number)));
    expect(part('Workshop lane'), findsNothing);
    await tap(tester, button(T.dlvAccept.en));
    await accept(tester, T.dlvAccept.en);
    await until(tester, part('Workshop lane'));
    expect(part('Recipient Person'), findsNothing);
    await shot(tester, 'driver-accepted');
    final delivery = ((await get(driver, 'driver/deliveries/?state=active'))['results'] as List<dynamic>).first as Map<String, dynamic>;
    final deliveryId = delivery['id'] as int;

    session = await app(artisanEmail);
    await open(OrderScreen(session: session, id: orderId, artisan: true));
    await tap(tester, button(T.dlvReady.en));
    await accept(tester, T.dlvReady.en);
    await until(tester, find.text(T.dlvReadyState.en));

    session = await app(driverEmail);
    await open(DriverDeliveryScreen(session: session, id: deliveryId));
    await tap(tester, button(T.dlvCollect.en));
    await accept(tester, T.dlvCollect.en);
    await until(tester, part('Recipient Person'));
    await shot(tester, 'driver-collected');
    await tap(tester, find.widgetWithText(OutlinedButton, T.dlvFail.en));
    await tap(tester, find.text(T.failUnreachable.en));
    await tap(tester, button(T.dlvFailSend.en));
    await until(tester, part(T.failUnreachable.en));

    // --- The Customer sees the Driver while the goods are on the way ----------------------------
    session = await app(buyerEmail);
    await open(OrderScreen(session: session, id: orderId));
    await until(tester, find.text(T.dlvCustFailed.en));
    expect(part(_driverPhone.substring(1)), findsOneWidget);
    await shot(tester, 'customer-tracking');

    session = await app(driverEmail);
    await open(DriverDeliveryScreen(session: session, id: deliveryId));
    await tap(tester, button(T.dlvDeliver.en));
    await accept(tester, T.dlvDeliver.en);
    await until(tester, find.text(T.ordDelivered.en));
    expect(part('Recipient Person'), findsNothing, reason: 'closed: nothing private stays');
    await shot(tester, 'driver-delivered');

    session = await app(buyerEmail);
    await open(OrderScreen(session: session, id: orderId));
    await until(tester, find.text(T.ordDelivered.en));
    expect(part(_driverPhone.substring(1)), findsNothing);

    // --- A second order, lost on the way, written off by the Super Admin ------------------------
    await api('POST', 'cart/items/', buyer, {'product': product, 'quantity': 1});
    final choice = {'fulfillment': 'delivery', 'address': address, 'payment_method': 'cod'};
    final quote = await api('POST', 'orders/preview/', buyer, choice);
    final placed = await http.post(
      Uri.parse('$apiBaseUrl/orders/'),
      headers: {'authorization': 'Bearer $buyer', 'content-type': 'application/json', 'idempotency-key': 'delivery-$_stamp-000000'},
      body: jsonEncode({
        ...choice,
        'driver_disclosure': 'v1',
        'items': [
          for (final i in quote['items'] as List<dynamic>)
            {'product': (i as Map)['product'], 'quantity': i['quantity'], 'unit_price_iqd': i['unit_price_iqd']},
        ],
        'delivery_fee_iqd': quote['delivery_fee_iqd'],
        'total_iqd': quote['total_iqd'],
      }),
    ); // fmt: skip
    expect(placed.statusCode, 201, reason: placed.body);
    final second = (jsonDecode(placed.body) as Map<String, dynamic>)['id'] as int;
    await api('POST', 'artisans/orders/$second/confirm/', artisan);
    await api('POST', 'artisans/orders/$second/prepare/', artisan);
    final ref = ((await get(artisan, 'artisans/orders/$second/drivers/?search=$_stamp'))['results'] as List<dynamic>).first as Map;
    await api('POST', 'artisans/orders/$second/driver/', artisan, {'driver': ref['driver'], 'attempt': 1});
    final next = ((await get(driver, 'driver/deliveries/?state=offers'))['results'] as List<dynamic>).first as Map;
    await api('POST', 'driver/deliveries/${next['id']}/accept/', driver);
    await api('POST', 'artisans/orders/$second/driver/ready/', artisan, {'attempt': 1});
    await api('POST', 'driver/deliveries/${next['id']}/collect/', driver);
    await api('POST', 'driver/deliveries/${next['id']}/fail/', driver, {'failure': 1, 'reason': 'lost'});

    session = await app('root@example.test');
    await open(OrderScreen(session: session, id: second, admin: true));
    await tap(tester, find.widgetWithText(OutlinedButton, T.dlvWriteOff.en));
    await until(tester, find.text(T.dlvWriteOffStock.en));
    await tester.enterText(find.byType(TextFormField), 'Lost on the road');
    await tester.pump(const Duration(milliseconds: 500));
    await shot(tester, 'admin-write-off');
    await accept(tester, T.dlvWriteOff.en);
    await until(tester, find.text(T.evWrittenOff.en));
    await back();
    await openSection(tester, T.auditLog.en);
    await until(tester, find.text(T.actionDlvWrittenOff.en));
    await shot(tester, 'admin-audit');

    // --- Right to left: the Driver in Arabic ----------------------------------------------------
    session = await app(driverEmail, language: AppLanguage.ar);
    await openSection(tester, T.deliveries.ar);
    await until(tester, find.text(T.drvOffers.ar));
    await tap(tester, find.text(T.history.ar));
    await until(tester, find.text(ltr(number)));
    expect(Directionality.of(tester.element(find.byType(DriverHome))), TextDirection.rtl);
    await shot(tester, 'driver-home-ar');
    await open(DriverDeliveryScreen(session: session, id: deliveryId));
    await until(tester, find.text(T.ordDelivered.ar));
    await shot(tester, 'driver-delivery-ar');
    await back();
    await tap(tester, find.byType(NotificationBell));
    await until(tester, find.text(T.driver.ar));
    await tap(tester, find.text(T.driver.ar));
    await until(tester, find.text(T.notifDrvWrittenOff.ar));
    await shot(tester, 'driver-notices-ar');

    await tester.pumpWidget(const SizedBox());
    for (final s in sessions.values) {
      s.notices.reset();
      s.messaging.reset();
    }
  }, timeout: const Timeout(Duration(minutes: 15)));
}

/// Waits for the server to show something, while the app keeps running.
Future<void> eventually(WidgetTester tester, Future<bool> Function() check, String what) async {
  for (var i = 0; i < 100; i++) {
    if (await check()) return;
    await tester.pump(const Duration(milliseconds: 300));
  }
  fail('Never happened: $what');
}
