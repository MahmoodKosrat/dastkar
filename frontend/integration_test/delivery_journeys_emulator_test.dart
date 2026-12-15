/// The delivery journeys the smoke test does not drive, on a device or emulator against a disposable
/// server: the Super Admin's offer, decline, give back, withdraw, a failed try, return and collection
/// again, a prepaid delivery, a custom order accepted in the app, a recorded delivery, an ended
/// session and a removed Driver role.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...`, `--dart-define=STAMP=<up to 8 digits>` and optionally
/// `--dart-define=LANG_CODE=en|ckb|ar`. It registers accounts.
library;

import 'package:dastkar/l10n.dart';
import 'package:dastkar/screens/audit.dart';
import 'package:dastkar/screens/custom_accept.dart';
import 'package:dastkar/screens/custom_requests.dart';
import 'package:dastkar/screens/delivery_panel.dart';
import 'package:dastkar/screens/driver.dart';
import 'package:dastkar/screens/entry.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'delivery_setup.dart';
import 'marketplace_emulator_test.dart' show openSection, tap, until;
import 'messaging_emulator_test.dart' show get, language, shot, tr;
import 'orders_emulator_test.dart' show accept;

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('the remaining delivery journeys', (tester) async {
    final c = await cast(tester, drivers: 3, stock: 8);
    final [first, second, third] = c.drivers;
    for (final (i, d) in c.drivers.indexed) {
      await api('PATCH', 'driver/profile/', d.token, {'work_phone': '0750999000${i + 1}', 'accept_work_phone': true, 'available': true});
    }
    await api('PUT', 'artisans/pickup-point/', c.artisan.token, {'city': 'Erbil', 'district': 'Ankawa', 'address': 'Workshop lane 3', 'directions': 'Blue door'});
    final apps = Apps(tester);
    Future<void> open(String email) => apps.open(email, language);
    Finder button(String label) => find.widgetWithText(FilledButton, label);
    Finder outlined(String label) => find.widgetWithText(OutlinedButton, label);
    Finder part(String text) => find.textContaining(text);

    Future<Map<String, dynamic>> offeredTo(Person driver) async =>
        ((await get(driver.token, 'driver/deliveries/?state=offers'))['results'] as List<dynamic>).first as Map<String, dynamic>;
    Future<int> activeOf(Person driver) async =>
        (((await get(driver.token, 'driver/deliveries/?state=active'))['results'] as List<dynamic>).first as Map<String, dynamic>)['id'] as int;

    /// The shop (or with [admin] the Super Admin) offers the order from its screen.
    Future<void> offer(int order, Person driver, {bool admin = false}) async {
      await open(admin ? 'root@example.test' : c.artisan.email);
      await apps.push(OrderScreen(session: apps.sessions[admin ? 'root@example.test' : c.artisan.email]!, id: order, artisan: !admin, admin: admin));
      await tap(tester, button(tr(T.dlvAssign)));
      await tap(tester, find.text(driver.name));
      await accept(tester, tr(T.dlvOffer));
      await until(tester, find.text(tr(T.dlvOffered)));
    }

    Future<void> driverScreen(Person driver, int delivery) async {
      await open(driver.email);
      await apps.push(DriverDeliveryScreen(session: apps.sessions[driver.email]!, id: delivery));
      await until(tester, part(stamp));
    }

    Future<void> shopScreen(int order) async {
      await open(c.artisan.email);
      await apps.push(OrderScreen(session: apps.sessions[c.artisan.email]!, id: order, artisan: true));
      await until(tester, find.byType(DeliveryPanel));
    }

    // --- A prepaid order: every way an offer ends, then a failed try and a return -------------------
    final prepaid = await placed(c, 'journey-a-$stamp', method: 'simulated');
    await offer(prepaid, first, admin: true);
    await shot(tester, 'admin-offered');

    var row = await offeredTo(first);
    await driverScreen(first, row['id'] as int);
    await tap(tester, outlined(tr(T.dlvDecline)));
    await accept(tester, tr(T.dlvDecline));
    await until(tester, find.text(tr(T.dlvDeclined)));

    await offer(prepaid, second);
    row = await offeredTo(second);
    await driverScreen(second, row['id'] as int);
    await tap(tester, button(tr(T.dlvAccept)));
    await accept(tester, tr(T.dlvAccept));
    await tap(tester, outlined(tr(T.dlvRelease)));
    await accept(tester, tr(T.dlvRelease));
    await until(tester, find.text(tr(T.dlvReleased)));
    await shot(tester, 'driver-released');

    await offer(prepaid, third);
    await shopScreen(prepaid);
    await tap(tester, outlined(tr(T.dlvWithdraw)));
    await accept(tester, tr(T.dlvWithdraw));
    await until(tester, find.text(tr(T.dlvWithdrawn)));
    await shot(tester, 'shop-withdrawn');

    await offer(prepaid, third);
    row = await offeredTo(third);
    final delivery = row['id'] as int;
    await driverScreen(third, delivery);
    await tap(tester, button(tr(T.dlvAccept)));
    await accept(tester, tr(T.dlvAccept));
    await shopScreen(prepaid);
    await tap(tester, button(tr(T.dlvReady)));
    await accept(tester, tr(T.dlvReady));
    await driverScreen(third, delivery);
    await tap(tester, button(tr(T.dlvCollect)));
    await accept(tester, tr(T.dlvCollect));
    await until(tester, part('Recipient Person'));
    await tap(tester, outlined(tr(T.dlvFail)));
    await tap(tester, find.text(tr(T.failAddress)));
    await tap(tester, button(tr(T.dlvFailSend)));
    await until(tester, part(tr(T.failAddress)));
    await shot(tester, 'driver-failed');

    await shopScreen(prepaid);
    await tap(tester, outlined(tr(T.dlvReturned)));
    await accept(tester, tr(T.dlvReturned));
    await until(tester, find.text(tr(T.dlvReturnedState)));
    await shot(tester, 'shop-returned');

    await offer(prepaid, third);
    row = await offeredTo(third);
    final again = row['id'] as int;
    await api('POST', 'driver/deliveries/$again/accept/', third.token);
    await api('POST', 'artisans/orders/$prepaid/driver/ready/', c.artisan.token, {'attempt': 5});
    await driverScreen(third, again);
    await tap(tester, button(tr(T.dlvCollect)));
    await accept(tester, tr(T.dlvCollect));
    await until(tester, find.text(tr(T.dlvPrepaid)));
    await tap(tester, button(tr(T.dlvDeliver)));
    await accept(tester, tr(T.dlvDeliver));
    await until(tester, find.text(tr(T.ordDelivered)));
    expect(part('Recipient Person'), findsNothing);
    await shot(tester, 'driver-prepaid-delivered');
    expect((await get(c.buyer.token, 'orders/$prepaid/'))['payment_status'], 'paid');

    // --- A custom order: accepted in the app, then recorded as delivered by the Super Admin ----------
    final request = (await api('POST', 'custom/requests/', c.buyer.token, {
      'shop': c.slug,
      'subcategory': c.subcategory,
      'title': 'Named bowl $stamp',
      'description': 'With my name',
      'quantity': 1,
    }))['id'] as int; // fmt: skip
    await api('POST', 'custom/requests/$request/submit/', c.buyer.token);
    await api('POST', 'custom/shop/requests/$request/quote/', c.artisan.token, {'unit_price_iqd': 25000, 'completion_days': 5, 'terms': 'As agreed', 'expected_revision': 0});
    await open(c.buyer.email);
    await apps.push(CustomRequestScreen(session: apps.sessions[c.buyer.email]!, id: request));
    await tap(tester, button(tr(T.crAccept)));
    await until(tester, find.byType(AcceptQuoteScreen));
    await until(tester, find.text(tr(T.discDriver)));
    await shot(tester, 'custom-accept');
    await tap(tester, button(tr(T.crAccept)));
    await accept(tester, tr(T.crAccept));
    await until(tester, find.byType(OrderScreen));
    final custom = (await get(c.buyer.token, 'custom/requests/$request/'))['order'] as Map<String, dynamic>;
    final customOrder = custom['id'] as int;
    await api('POST', 'artisans/orders/$customOrder/prepare/', c.artisan.token);
    await api('POST', 'artisans/orders/$customOrder/driver/', c.artisan.token,
        {'driver': ((await get(c.artisan.token, 'artisans/orders/$customOrder/drivers/?search=$stamp'))['results'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere((d) => d['name'] == first.name)['driver'], 'attempt': 1}); // fmt: skip
    row = await offeredTo(first);
    await api('POST', 'driver/deliveries/${row['id']}/accept/', first.token);
    await api('POST', 'artisans/orders/$customOrder/driver/ready/', c.artisan.token, {'attempt': 1});
    await api('POST', 'driver/deliveries/${row['id']}/collect/', first.token);
    await driverScreen(first, row['id'] as int);
    await until(tester, part(tr(T.dlvCustomItem)));
    expect(part('Named bowl'), findsNothing, reason: 'the Customer\'s own words are not the Driver\'s');
    await shot(tester, 'driver-custom');
    await api('POST', 'driver/deliveries/${row['id']}/fail/', first.token, {'failure': 1, 'reason': 'unreachable'});
    await open('root@example.test');
    await apps.push(OrderScreen(session: apps.sessions['root@example.test']!, id: customOrder, admin: true));
    await tap(tester, outlined(tr(T.dlvRecord)));
    await until(tester, find.byType(CheckboxListTile));
    await tester.enterText(find.byType(TextFormField), 'Confirmed by phone');
    await tap(tester, find.byType(CheckboxListTile));
    await shot(tester, 'admin-record');
    await accept(tester, tr(T.dlvRecord));
    await until(tester, part(tr(T.evRecorded)));
    apps.navigator.pop();
    await tester.pump(const Duration(seconds: 1));
    await openSection(tester, tr(T.auditLog));
    await until(tester, find.byType(AuditTile));
    expect(part(tr(T.ordPaidCash)), findsWidgets);
    await shot(tester, 'admin-audit-record');

    // --- Goods with a Driver when the account is suspended: the app is signed out --------------------
    final held = await placed(c, 'journey-b-$stamp');
    final secondRef = ((await get(c.artisan.token, 'artisans/orders/$held/drivers/?search=$stamp'))['results'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((d) => d['name'] == second.name)['driver']; // fmt: skip
    await api('POST', 'artisans/orders/$held/driver/', c.artisan.token, {'driver': secondRef, 'attempt': 1});
    row = await offeredTo(second);
    await api('POST', 'driver/deliveries/${row['id']}/accept/', second.token);
    await api('POST', 'artisans/orders/$held/driver/ready/', c.artisan.token, {'attempt': 1});
    await api('POST', 'driver/deliveries/${row['id']}/collect/', second.token);
    final heldDelivery = await activeOf(second);
    await driverScreen(second, heldDelivery);
    await until(tester, part('Recipient Person'));
    await api('PATCH', 'admin/users/${second.id}/', c.root, {'status': 'suspended'});
    await until(tester, find.byType(WelcomeScreen)); // at the next read
    await until(tester, find.text(tr(T.sessionEnded)));
    expect(part('Recipient Person'), findsNothing);
    await shot(tester, 'session-ended');
    final ended = apps.sessions[second.email]!;
    await api('PATCH', 'admin/users/${second.id}/', c.root, {'status': 'active'});
    expect(ended.api.hasSession, isFalse, reason: 'reactivating brings nothing back');
    await ended.login(second.email, password);
    await tester.pump(const Duration(seconds: 2));
    await openSection(tester, tr(T.deliveries));
    await until(tester, find.text(tr(T.drvBlocked)));
    await shot(tester, 'driver-blocked');
    await shopScreen(held);
    await until(tester, find.text(tr(T.dlvHeldRevoked)));
    await shot(tester, 'shop-revoked');

    // --- The role removed while the goods are on screen ----------------------------------------------
    final last = await placed(c, 'journey-c-$stamp');
    final thirdRef = ((await get(c.artisan.token, 'artisans/orders/$last/drivers/?search=$stamp'))['results'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((d) => d['name'] == third.name)['driver']; // fmt: skip
    await api('POST', 'artisans/orders/$last/driver/', c.artisan.token, {'driver': thirdRef, 'attempt': 1});
    row = await offeredTo(third);
    await api('POST', 'driver/deliveries/${row['id']}/accept/', third.token);
    await api('POST', 'artisans/orders/$last/driver/ready/', c.artisan.token, {'attempt': 1});
    await api('POST', 'driver/deliveries/${row['id']}/collect/', third.token);
    await driverScreen(third, row['id'] as int);
    await until(tester, part('Recipient Person'));
    await api('PATCH', 'admin/users/${third.id}/', c.root, {'is_driver': false});
    // The next read is refused, the account is read again and the Driver screens go.
    for (var i = 0; i < 240 && part('Recipient Person').evaluate().isNotEmpty; i++) {
      await tester.pump(const Duration(milliseconds: 500));
    }
    expect(part('Recipient Person'), findsNothing);
    await until(tester, find.byType(NavigationBar));
    expect(find.descendant(of: find.byType(NavigationBar), matching: find.text(tr(T.deliveries))), findsNothing);
    await shot(tester, 'driver-removed');

    await apps.close();
  }, timeout: const Timeout(Duration(minutes: 20)));
}
