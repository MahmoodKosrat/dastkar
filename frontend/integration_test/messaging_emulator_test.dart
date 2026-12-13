/// Phase 10 (Stage 10.4) on a device or emulator, against a disposable server, in the language of
/// `--dart-define=LANG_CODE=en|ckb|ar` (English by default): the
/// real app as the Customer and as the Artisan in turn, on one phone and one secure store. It
/// covers asking about a product, writing from an order and from a custom request, unread badges,
/// read markers, a message arriving while the conversation is open, closing and reopening, a
/// restricted shop's order exception, mark as read, and account switching.
///
/// Needs a disposable server whose Super Admin is `root@example.test`, the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...` and `--dart-define=STAMP=<up to 8 digits>`. It registers
/// accounts; `messaging_restart_emulator_test.dart` uses them afterwards with the same values.
library;

import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/screens/chat.dart';
import 'package:dastkar/screens/custom_requests.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/screens/shop_custom.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, login, tap, until, upload;
import 'orders_emulator_test.dart' show png, settle;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _stamp = String.fromEnvironment('STAMP');
const _code = String.fromEnvironment('LANG_CODE', defaultValue: 'en');

final language = AppLanguage.values.firstWhere((l) => l.code == _code);

String tr(T key) => key.text(language);

/// Kurdish, Arabic, Latin, digits and an emoji in one line.
const mixedText = 'سڵاو! The price is 9,000 IQD؟ مرحبا 👍';

/// Marks a point the runner may photograph (`SHOT <name>` in its output) and waits for it.
Future<void> shot(WidgetTester tester, String name) async {
  await settle(tester);
  debugPrint('SHOT $name-$_code');
  await tester.runAsync(() => Future<void>.delayed(const Duration(seconds: 3)));
  await tester.pump();
}

/// The app reads right to left in Kurdish and Arabic, and left to right in English.
void expectDirection(WidgetTester tester) => expect(
  Directionality.of(tester.element(find.byType(Scaffold).last)),
  language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl,
);

/// A message from the other participant, sent straight to the API.
Future<(int, dynamic)> say(String token, String ref, String text) async {
  final response = await http.post(
    Uri.parse('$apiBaseUrl/messages/conversations/$ref/messages/'),
    headers: {
      'authorization': 'Bearer $token',
      'content-type': 'application/json',
      'idempotency-key': 'it-${DateTime.now().microsecondsSinceEpoch}-$_stamp',
    },
    body: jsonEncode({'body': text}),
  );
  return (response.statusCode, jsonDecode(utf8.decode(response.bodyBytes)));
}

Future<Map<String, dynamic>> get(String token, String path) async {
  final (status, body) = await call('GET', path, token: token);
  expect(status, 200, reason: '$path $body');
  return body as Map<String, dynamic>;
}

Future<List<Map<String, dynamic>>> history(String token, String ref) async =>
    ((await get(token, 'messages/conversations/$ref/messages/'))['results']
            as List<dynamic>)
        .cast<Map<String, dynamic>>();

/// Waits for something the server says, while the app keeps running.
Future<void> eventually(
  WidgetTester tester,
  Future<bool> Function() check,
  String what, {
  int tries = 100,
}) async {
  for (var i = 0; i < tries; i++) {
    if (await check()) return;
    await tester.pump(const Duration(milliseconds: 300));
  }
  fail('Never happened: $what');
}

Finder badge(Finder within, String count) =>
    find.descendant(of: within, matching: find.text(count));

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('messaging between a Customer and an Artisan', (tester) async {
    final bytes = (await tester.runAsync(png))!;
    final digits = _stamp.padLeft(8, '0');
    final vase = 'Vase $_stamp';
    final shopName = 'Studio $_stamp';
    final artisanEmail = 'ma$_stamp@example.test';
    final buyerEmail = 'mb$_stamp@example.test';

    // --- Data through the API -----------------------------------------------------------------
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

    final artisan = await register(artisanEmail, 'Maker', '07${digits}6');
    final buyer = await register(buyerEmail, 'Buyer Person', '07${digits}7');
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
        'business_name': shopName,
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
        'offers_delivery': true,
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
        'title': vase,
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
    final myShop = await get(artisan, 'artisans/shop/');

    final (_, address) = await call(
      'POST',
      'addresses/',
      token: buyer,
      body: {
        'recipient_name': 'Recipient Name',
        'phone': '+9647501112222',
        'city': 'Erbil',
        'district': 'Ankawa',
        'details': 'House 4',
      },
    ); // fmt: skip
    await call(
      'POST',
      'cart/items/',
      token: buyer,
      body: {'product': productId, 'quantity': 1},
    );
    final choice = {
      'fulfillment': 'delivery',
      'address': (address as Map<String, dynamic>)['id'],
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
        'idempotency-key': 'order-$_stamp-000000',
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
    final orderId = order['id'] as int;
    final orderNumber = order['number'] as String;
    final (made, draft) = await call(
      'POST',
      'custom/requests/',
      token: buyer,
      body: {
        'shop': myShop['slug'],
        'subcategory': pottery,
        'product': productId,
        'title': 'A named vase',
        'description': 'With my name',
        'quantity': 1,
      },
    ); // fmt: skip
    expect(made, 201, reason: '$draft');
    final requestId = (draft as Map<String, dynamic>)['id'] as int;
    expect(
      (await call(
        'POST',
        'custom/requests/$requestId/submit/',
        token: buyer,
        body: {},
      )).$1,
      200,
    );

    // --- One phone, one app --------------------------------------------------------------------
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
    Future<void> open(Widget page) async {
      navigator().push<void>(MaterialPageRoute(builder: (_) => page)).ignore();
      await tester.pump(const Duration(seconds: 1));
    }

    Future<void> home() async {
      navigator().popUntil((r) => r.isFirst);
      await tester.pump(const Duration(seconds: 1));
    }

    Future<void> write(String text) async {
      await until(tester, find.byType(TextField));
      // A second message in the same field: enterText alone does not focus it again.
      await tester.tap(find.byType(TextField));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.enterText(find.byType(TextField), text);
      await tester.pump(const Duration(milliseconds: 300));
      await tap(tester, find.byIcon(Icons.send));
      await until(tester, find.text(text));
      await eventually(
        tester,
        () async => tester
            .widget<TextField>(find.byType(TextField))
            .controller!
            .text
            .isEmpty,
        'sent $text',
      );
      FocusManager.instance.primaryFocus?.unfocus();
      await settle(tester);
    }

    final chatButton = find.byTooltip(tr(T.chatTitle));

    // --- The Customer asks about a product, then about the order and the request ----------------
    await signIn(buyerEmail);
    await tap(tester, find.text(vase));
    await tap(tester, find.text(tr(T.chatAskArtisan)));
    await until(tester, find.text(tr(T.chatStartHint)));
    expect(
      (await get(buyer, 'messages/conversations/'))['results'],
      isEmpty,
      reason: 'looking creates nothing',
    );
    expect(find.text(tr(T.chatPrivacy)), findsOneWidget);
    expect(find.byType(InputChip), findsOneWidget);
    expectDirection(tester);
    await write('Is it dishwasher safe?');
    expect(find.byType(InputChip), findsNothing);
    var rows =
        (await get(buyer, 'messages/conversations/'))['results']
            as List<dynamic>;
    expect(rows, hasLength(1));
    final general = (rows.single as Map<String, dynamic>)['ref'] as String;
    expect(
      (await history(buyer, general)).single['reference']['type'],
      'product',
    );

    await home();
    await open(OrderScreen(session: session, id: orderId));
    await tap(tester, find.text(tr(T.chatMessageShop)));
    await until(tester, find.text('Is it dishwasher safe?'));
    expect(
      find.byType(InputChip),
      findsOneWidget,
      reason: 'the order is mentioned',
    );
    await write('When will it arrive?');
    expect(
      (await history(buyer, general)).last['reference']['number'],
      orderNumber,
    );

    await home();
    await open(CustomRequestScreen(session: session, id: requestId));
    await tap(tester, find.text(tr(T.chatMessageShop)));
    await until(tester, find.text(tr(T.chatStartHint)));
    await write('Can you write my name on it?');
    rows =
        (await get(buyer, 'messages/conversations/'))['results']
            as List<dynamic>;
    expect(rows, hasLength(2));
    final custom =
        rows.cast<Map<String, dynamic>>().firstWhere(
              (r) => r['kind'] == 'custom',
            )['ref']
            as String;

    // --- The Artisan on the same phone ----------------------------------------------------------
    await signIn(artisanEmail);
    expect(
      session.messaging.customerUnread,
      0,
      reason: 'nothing of the Customer stays',
    );
    expect(session.messaging.inbox(false).rows, isEmpty);
    await until(tester, badge(find.byType(NavigationBar), '2'));
    await tap(tester, find.text(tr(T.artisanStudio)));
    await tap(tester, find.widgetWithText(ListTile, tr(T.chatShopTitle)));
    await until(tester, find.text('Can you write my name on it?'));
    await shot(tester, 'shop-inbox');
    expect(find.text('When will it arrive?'), findsOneWidget);
    expect(
      find.textContaining('Buyer'),
      findsNothing,
      reason: 'the shop sees no Customer name',
    );
    await tap(tester, find.text('When will it arrive?'));
    await until(tester, find.text('Is it dishwasher safe?'));
    await settle(tester);
    expect(find.textContaining('Buyer'), findsNothing);
    expect(find.textContaining('Recipient'), findsNothing);
    await eventually(
      tester,
      () async =>
          (await get(artisan, 'messages/conversations/$general/'))['unread'] ==
          false,
      'the shop read what it saw',
    );
    await write('Yes, it is.');
    expect((await say(buyer, general, mixedText)).$1, 201);
    await until(tester, find.text(mixedText));
    await write('شكرا جزيلا، زۆر سوپاس 🙏 OK');
    expect(
      (await history(artisan, general)).last['body'],
      'شكرا جزيلا، زۆر سوپاس 🙏 OK',
    );
    await shot(tester, 'conversation-shop');
    expect((await say(buyer, general, 'One more question')).$1, 201);
    await until(tester, find.text('One more question')); // by polling alone
    await eventually(
      tester,
      () async =>
          (await get(artisan, 'messages/conversations/$general/'))['unread'] ==
          false,
      'the arrival was read',
    );

    await tap(tester, find.byType(PopupMenuButton<bool>));
    await tap(tester, find.text(tr(T.chatCloseAction)));
    await until(tester, find.text(tr(T.chatCloseText)));
    await tap(tester, find.widgetWithText(FilledButton, tr(T.chatCloseAction)));
    await until(tester, find.text(tr(T.chatClosedByMe)));
    expect(find.byType(TextField), findsNothing);
    final (refused, why) = await say(buyer, general, 'Still there?');
    expect((refused, why['error']['code']), (409, 'conversation_closed'));
    await tap(tester, find.widgetWithText(OutlinedButton, tr(T.chatReopen)));
    await until(tester, find.byType(TextField));

    await home();
    await open(ShopCustomRequestScreen(session: session, id: requestId));
    await tap(tester, find.text(tr(T.chatMessageCustomer)));
    await until(tester, find.text('Can you write my name on it?'));
    await write('Yes, we can.');

    await home();
    await open(OrderScreen(session: session, id: orderId, artisan: true));
    await tap(tester, find.text(tr(T.chatMessageCustomer)));
    await until(tester, find.text('One more question'));
    expect(find.textContaining('Recipient'), findsNothing);
    await home();

    // --- The Customer again: badges, mark as read, polling, the restricted shop -----------------
    await signIn(buyerEmail);
    await until(tester, badge(find.byType(AppBar), '2'));
    await tap(tester, chatButton);
    await until(tester, find.text('Yes, we can.'));
    expect(find.text(shopName), findsWidgets);
    final customRow = find.ancestor(
      of: find.text('Yes, we can.'),
      matching: find.byType(Card),
    );
    await tap(
      tester,
      find.descendant(
        of: customRow.first,
        matching: find.byType(PopupMenuButton<void>),
      ),
    );
    await tap(tester, find.text(tr(T.chatMarkRead)));
    await eventually(
      tester,
      () async => session.messaging.customerUnread == 1,
      'one unread left',
    );
    expect(
      (await get(buyer, 'messages/conversations/$custom/'))['unread'],
      false,
    );

    // The general conversation's newest message is the Customer's own; the reply above it is unread.
    await tap(tester, find.text('One more question'));
    await until(tester, find.text('Yes, it is.'));
    await until(tester, find.byType(TextField));
    await eventually(
      tester,
      () async => session.messaging.customerUnread == 0,
      'all read',
    );
    expect((await say(artisan, general, 'Anything else?')).$1, 201);
    await until(tester, find.text('Anything else?'));

    // A message near the limit, arriving while the real keyboard is up.
    await tap(tester, find.byType(TextField));
    await tester.pump(const Duration(seconds: 2));
    final inset = tester.view.viewInsets.bottom / tester.view.devicePixelRatio;
    final long = ('long ' * 399).trim();
    expect((await say(artisan, general, long)).$1, 201);
    await until(tester, find.text(long));
    await eventually(
      tester,
      () async =>
          (await get(buyer, 'messages/conversations/$general/'))['unread'] ==
          false,
      'the long message was read',
    );
    debugPrint(
      'KEYBOARD inset=$inset messageArea=${tester.getSize(find.byType(CustomScrollView)).height}',
    );
    await shot(tester, 'long-message-keyboard');
    FocusManager.instance.primaryFocus?.unfocus();
    await settle(tester);

    final profile = myShop['id'];
    expect(
      (await call(
        'POST',
        'admin/artisans/profiles/$profile/restriction/',
        token: root,
        body: {'reason': 'Check'},
      )).$1,
      200,
    );
    await until(tester, find.text(tr(T.chatOrderOnly)));
    await shot(tester, 'restricted-order-only');
    await tester.enterText(find.byType(TextField), 'About my order, please');
    await tester.pump(const Duration(milliseconds: 500));
    expect(
      tester
          .widget<IconButton>(find.widgetWithIcon(IconButton, Icons.send))
          .onPressed,
      isNull,
    );
    await tap(tester, find.text(tr(T.chatChooseOrder)));
    await tap(tester, find.widgetWithText(ListTile, ltr(orderNumber)));
    await tap(tester, find.byIcon(Icons.send));
    await eventually(
      tester,
      () async =>
          (await history(buyer, general)).last['body'] ==
          'About my order, please',
      'the order message was accepted',
    );
    expect(
      (await history(buyer, general)).last['reference']['number'],
      orderNumber,
    );
    expect(
      (await call(
        'DELETE',
        'admin/artisans/profiles/$profile/restriction/',
        token: root,
      )).$1,
      200,
    );
    await eventually(
      tester,
      () async => find.text(tr(T.chatOrderOnly)).evaluate().isEmpty,
      'writable again',
    );
    await settle(tester);

    // --- Signing out ---------------------------------------------------------------------------
    final buyerId = session.user!.id;
    await session.logout();
    await tester.pump(const Duration(seconds: 2));
    expect(session.messaging.customerUnread, 0);
    expect(session.messaging.inbox(false).rows, isEmpty);
    expect(await store.read('messaging_$buyerId'), isNull);
    expect(find.byType(ChatScreen), findsNothing);
    await tester.pumpWidget(const SizedBox());
  }, timeout: const Timeout(Duration(minutes: 15)));
}
