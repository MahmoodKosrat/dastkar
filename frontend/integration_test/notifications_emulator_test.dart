/// Stage 10.5 on a device or emulator, against a disposable server, in English: the notification
/// centre for the Customer and then the Artisan on one phone. Real actions make the notices; the
/// test reads the bell and both lists, marks all read, opens a conversation from a message
/// notice, follows notices to their screens, sees a grouped notice come back, and switches
/// accounts.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...` and `--dart-define=STAMP=<up to 8 digits>`. It registers
/// accounts.
library;

import 'dart:convert';

import 'package:dastkar/models.dart';
import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/screens/chat.dart';
import 'package:dastkar/screens/notifications.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/screens/shop_custom.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, login, tap, until, upload;
import 'messaging_emulator_test.dart'
    show eventually, expectDirection, get, language, say, shot, tr;
import 'orders_emulator_test.dart' show png, settle;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _stamp = String.fromEnvironment('STAMP');

String trn(T key, String number) => tr(key).replaceAll('{n}', ltr(number));

/// The unread counts the server reports to one account.
Future<(int, int, int, int)> counts(String token) async {
  final body = await get(token, 'notifications/summary/');
  final customer = body['customer'] as Map<String, dynamic>;
  final shop = body['shop'] as Map<String, dynamic>;
  return (
    customer['unread'] as int,
    customer['unread_messages'] as int,
    shop['unread'] as int,
    shop['unread_messages'] as int,
  );
}

Finder bell(String count) => find.descendant(
  of: find.byType(NotificationBell),
  matching: find.text(count),
);

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('the notification centre for a Customer and an Artisan', (
    tester,
  ) async {
    final bytes = (await tester.runAsync(png))!;
    final digits = _stamp.padLeft(8, '0');
    final artisanEmail = 'na$_stamp@example.test';
    final buyerEmail = 'nb$_stamp@example.test';

    // --- Real actions through the API make the notices ------------------------------------------
    Future<String> register(String email, String name, String phone) async {
      final (status, body) = await call(
        'POST',
        'auth/register/',
        body: {
          'email': email,
          'full_name': name,
          'phone_number': phone,
          'password': _password,
        },
      ); // fmt: skip
      expect(status, 201, reason: '$body');
      return (body as Map<String, dynamic>)['access'] as String;
    }

    final artisan = await register(artisanEmail, 'Maker', '07${digits}8');
    final buyer = await register(buyerEmail, 'Buyer Person', '07${digits}9');
    final root = await login('root@example.test');
    final (_, cats) = await call('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>)
        .cast<Map<String, dynamic>>()
        .firstWhere((c) => c['name'] == 'Handmade Crafts');
    final (_, detail) = await call(
      'GET',
      'catalog/categories/${crafts['id']}/',
    );
    final pottery =
        ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>)
                .cast<Map<String, dynamic>>()
                .firstWhere((s) => s['name'] == 'Pottery and ceramics')['id']
            as int; // fmt: skip
    await call('POST', 'artisans/application/', token: artisan, body: {});
    await call(
      'PATCH',
      'artisans/application/',
      token: artisan,
      body: {
        'business_name': 'Notices $_stamp',
        'description': 'Handmade goods',
        'operates_from': 'home',
        'city': 'Erbil',
        'district': 'Ankawa',
        'public_phone': '07501234567',
        'accept_terms': true,
        'accept_public_phone': true,
        'specialties': [pottery],
      },
    ); // fmt: skip
    final (_, submitted) = await call(
      'POST',
      'artisans/application/submit/',
      token: artisan,
      body: {},
    );
    await call(
      'POST',
      'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/',
      token: root,
      body: {
        'specialties': [
          {'subcategory': pottery, 'approved': true, 'reason': ''},
        ],
      },
    ); // fmt: skip
    await call(
      'PATCH',
      'artisans/shop/',
      token: artisan,
      body: {
        'accepts_custom_orders': true,
        'offers_pickup': true,
        'pickup_instructions': 'Ring',
      },
    ); // fmt: skip
    final (_, product) = await call(
      'POST',
      'artisans/products/',
      token: artisan,
      body: {
        'subcategory': pottery,
        'title': 'Cup $_stamp',
        'description': 'Handmade',
        'price_iqd': 9000,
        'stock_quantity': 5,
        'is_customizable': true,
        'attributes': {'materials': 'Clay'},
      },
    ); // fmt: skip
    final productId = (product as Map<String, dynamic>)['id'] as int;
    await upload('artisans/products/$productId/images/', artisan, bytes);
    expect(
      (await call(
        'POST',
        'artisans/products/$productId/publish/',
        token: artisan,
        body: {},
      )).$1,
      200,
    );
    final shop = await get(artisan, 'artisans/shop/');

    await call(
      'POST',
      'cart/items/',
      token: buyer,
      body: {'product': productId, 'quantity': 1},
    );
    final choice = {
      'fulfillment': 'pickup',
      'address': null,
      'payment_method': 'cod',
    };
    final (_, quote) = await call(
      'POST',
      'orders/preview/',
      token: buyer,
      body: choice,
    );
    final placed = await http.post(
      Uri.parse('$apiBaseUrl/orders/'),
      headers: {
        'authorization': 'Bearer $buyer',
        'content-type': 'application/json',
        'idempotency-key': 'notice-$_stamp-000000',
      },
      body: jsonEncode({
        ...choice,
        'items': [
          for (final i
              in (quote as Map<String, dynamic>)['items'] as List<dynamic>)
            {
              'product': (i as Map)['product'],
              'quantity': i['quantity'],
              'unit_price_iqd': i['unit_price_iqd'],
            },
        ],
        'delivery_fee_iqd': quote['delivery_fee_iqd'],
        'total_iqd': quote['total_iqd'],
      }),
    ); // fmt: skip
    expect(placed.statusCode, 201, reason: placed.body);
    final order = jsonDecode(placed.body) as Map<String, dynamic>;
    final number = order['number'] as String;
    expect(
      (await call(
        'POST',
        'artisans/orders/${order['id']}/confirm/',
        token: artisan,
        body: {},
      )).$1,
      200,
    );
    final (_, draft) = await call(
      'POST',
      'custom/requests/',
      token: buyer,
      body: {
        'shop': shop['slug'],
        'subcategory': pottery,
        'title': 'A named cup',
        'description': 'With my name',
        'quantity': 1,
      },
    ); // fmt: skip
    final requestId = (draft as Map<String, dynamic>)['id'] as int;
    final requestNumber = draft['number'] as String;
    expect(
      (await call(
        'POST',
        'custom/requests/$requestId/submit/',
        token: buyer,
        body: {},
      )).$1,
      200,
    );
    expect(
      (await call(
        'POST',
        'custom/shop/requests/$requestId/quote/',
        token: artisan,
        body: {
          'unit_price_iqd': 12000,
          'completion_days': 7,
          'terms': 'Glazed',
          'expected_revision': 0,
        },
      )).$1,
      200,
    ); // fmt: skip
    final first = await http.post(
      Uri.parse('$apiBaseUrl/messages/conversations/'),
      headers: {
        'authorization': 'Bearer $buyer',
        'content-type': 'application/json',
        'idempotency-key': 'notice-msg-$_stamp-0000',
      },
      body: jsonEncode({
        'kind': 'shop',
        'shop': shop['slug'],
        'body': 'Is the cup safe?',
      }),
    ); // fmt: skip
    expect(first.statusCode, 201, reason: first.body);
    final ref =
        (jsonDecode(first.body) as Map<String, dynamic>)['conversation']['ref']
            as String;
    expect((await say(artisan, ref, 'Yes it is.')).$1, 201);
    expect(await counts(buyer), (3, 1, 0, 0));
    expect(await counts(artisan), (0, 0, 4, 1));

    // --- The Customer -----------------------------------------------------------------------------
    const store = SecureStore();
    final session = Session(ApiClient(store: store), store);
    await session.start();
    await tester.pumpWidget(DastkarApp(session: session));

    Future<void> signIn(String email) async {
      if (session.user != null) await session.logout();
      await tester.pump(const Duration(seconds: 1));
      await session.login(email, _password);
      await session.setLanguage(language);
      await tester.pump(const Duration(seconds: 1));
    }

    NavigatorState navigator() =>
        tester.state<NavigatorState>(find.byType(Navigator).first);
    Future<void> back() async {
      navigator().pop();
      await tester.pump(const Duration(seconds: 1));
      await settle(tester);
    }

    Future<void> openCentre() async {
      navigator().popUntil((r) => r.isFirst);
      await tester.pump(const Duration(seconds: 1));
      await tap(tester, find.byTooltip(tr(T.notifTitle)));
      await until(tester, find.byType(NotificationsScreen));
      await settle(tester);
    }

    await signIn(buyerEmail);
    await until(tester, bell('3'));
    // The home screen's older banners count the same rows.
    final banners = [
      tr(T.ordNewUpdates).replaceAll('{n}', ltr('1')),
      tr(T.crNewUpdates).replaceAll('{n}', ltr('1')),
    ];
    for (final banner in banners) {
      await until(tester, find.text(banner));
    }
    await openCentre();
    await until(tester, find.text(trn(T.notifOrder, number)));
    expectDirection(tester);
    await shot(tester, 'centre-customer');
    expect(find.text(trn(T.notifRequest, requestNumber)), findsOneWidget);
    expect(find.text(tr(T.notifMessages)), findsOneWidget);
    expect(find.text(tr(T.notifQuoted)), findsOneWidget);
    expect(
      find.textContaining('safe'),
      findsNothing,
      reason: 'no message words in the centre',
    );

    await tap(tester, find.text(tr(T.notifMarkAll)));
    await eventually(
      tester,
      () async => await counts(buyer) == (1, 1, 0, 0),
      'mark all leaves the message',
    );
    // The bell is behind the open centre: its count is read from the store.
    await eventually(
      tester,
      () async => session.notices.counts.total == 1,
      'the count drops to one',
    );
    expect(
      (await get(buyer, 'messages/summary/'))['customer_unread_conversations'],
      1,
      reason: 'the conversation is still unread',
    );

    navigator().pop(); // back home: nothing is left for its banners to announce
    await eventually(
      tester,
      () async => banners.every((b) => find.text(b).evaluate().isEmpty),
      'the banners went',
    );
    await openCentre();

    await tap(tester, find.text(tr(T.notifMessages)));
    await until(tester, find.byType(ChatScreen));
    await until(tester, find.text('Yes it is.'));
    await eventually(
      tester,
      () async => await counts(buyer) == (0, 0, 0, 0),
      'reading the conversation clears the notice',
    );
    await back();
    await until(tester, find.byType(NotificationsScreen));
    await eventually(
      tester,
      () async => session.notices.counts.total == 0,
      'the bell follows',
    );

    await tap(tester, find.text(trn(T.notifOrder, number)));
    await until(tester, find.byType(OrderScreen));
    await until(tester, find.text(ltr(number)));
    await back();

    // A second burst while the centre is open: one grouped notice, unread again.
    expect((await say(artisan, ref, 'Ready tomorrow.')).$1, 201);
    expect((await say(artisan, ref, 'At noon.')).$1, 201);
    expect(await counts(buyer), (1, 1, 0, 0));
    await eventually(
      tester,
      () async => session.notices.counts.total == 1,
      'counted by polling alone',
      tries: 250,
    );
    await eventually(
      tester,
      () async =>
          session.notices
              .feed(NoticeSide.customer)
              .rows
              .where((n) => n.isMessage && !n.read)
              .length ==
          1,
      'the list shows the new burst once',
      tries: 200, // the open list asks every 30 seconds
    );
    expect(
      session.notices.feed(NoticeSide.customer).rows.where((n) => n.isMessage),
      hasLength(2),
      reason: 'the read one stays as history',
    );

    // --- The Artisan on the same phone ------------------------------------------------------------
    await signIn(artisanEmail);
    expect(
      session.notices.feed(NoticeSide.customer).rows,
      isEmpty,
      reason: 'nothing of the Customer stays',
    );
    await until(tester, bell('4')); // approval, order, request, message
    await tap(tester, find.text(tr(T.artisanStudio)));
    await tap(tester, find.widgetWithText(ListTile, tr(T.notifTitle)));
    await until(tester, find.text(trn(T.notifShopOrder, number)));
    await shot(tester, 'centre-shop');
    expect(find.text(tr(T.notifNewRequest)), findsOneWidget);
    expect(find.text(tr(T.notifApplication)), findsOneWidget);
    expect(find.textContaining('Buyer'), findsNothing);

    await tap(tester, find.text(trn(T.notifRequest, requestNumber)));
    await until(tester, find.byType(ShopCustomRequestScreen));
    await until(tester, find.text('A named cup'));
    await back();
    await tap(tester, find.text(trn(T.notifShopOrder, number)));
    await until(tester, find.byType(OrderScreen));
    await back();

    await tap(tester, find.text(tr(T.notifMarkAll)));
    await eventually(
      tester,
      () async => await counts(artisan) == (0, 0, 1, 1),
      'only the message is left',
    );
    await tap(tester, find.text(tr(T.notifMessages)));
    await until(tester, find.byType(ChatScreen));
    await until(tester, find.text('Is the cup safe?'));
    await eventually(
      tester,
      () async => await counts(artisan) == (0, 0, 0, 0),
      'the shop read its conversation',
    );
    await back();
    await eventually(
      tester,
      () async => session.notices.counts.total == 0,
      'the bell is clear',
    );
    expect(await counts(buyer), (
      1,
      1,
      0,
      0,
    ), reason: 'the other account is untouched');

    // --- Signing out -----------------------------------------------------------------------------
    await session.logout();
    await tester.pump(const Duration(seconds: 2));
    expect(session.notices.counts.total, 0);
    expect(session.notices.feed(NoticeSide.shop).rows, isEmpty);
    expect(find.byType(NotificationBell), findsNothing);
    await tester.pumpWidget(const SizedBox());
  }, timeout: const Timeout(Duration(minutes: 15)));
}
