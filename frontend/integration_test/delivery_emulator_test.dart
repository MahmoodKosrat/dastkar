/// Driver delivery on a device or emulator, against a disposable server: the Customer's disclosure,
/// the Driver's workspace, the shop's steps, the Customer's view, one Super Admin write-off and a
/// right-to-left look. A smoke test, not the full journey.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...` and `--dart-define=STAMP=<up to 8 digits>`. It registers
/// accounts.
library;

import 'package:dastkar/l10n.dart';
import 'package:dastkar/screens/cart.dart';
import 'package:dastkar/screens/delivery_panel.dart';
import 'package:dastkar/screens/driver.dart';
import 'package:dastkar/screens/notifications.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'delivery_setup.dart';
import 'marketplace_emulator_test.dart' show openSection, tap, until;
import 'messaging_emulator_test.dart' show get, shot;
import 'orders_emulator_test.dart' show accept, settle;

const _driverPhone = '07509990001';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('a delivery from checkout to cash, and a write-off', (tester) async {
    final c = await cast(tester);
    final (artisan, buyer, driver) = (c.artisan.token, c.buyer.token, c.drivers.single.token);
    final (artisanEmail, buyerEmail, driverEmail) = (c.artisan.email, c.buyer.email, c.drivers.single.email);
    final driverName = c.drivers.single.name;
    await api('POST', 'cart/items/', buyer, {'product': c.product, 'quantity': 1});

    // --- One app per account, signed in once ----------------------------------------------------
    final apps = Apps(tester);
    Future<Session> app(String email, {AppLanguage language = AppLanguage.en}) => apps.open(email, language);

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
    await tester.ensureVisible(find.text(T.discDriver.en).last);
    await tester.pump(const Duration(seconds: 1));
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
    await tap(tester, find.text(driverName));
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
    final second = await placed(c, 'delivery-$stamp');
    final ref = ((await get(artisan, 'artisans/orders/$second/drivers/?search=$stamp'))['results'] as List<dynamic>).first as Map;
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

    await apps.close();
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
