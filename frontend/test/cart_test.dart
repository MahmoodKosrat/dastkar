/// Cart and saved addresses against a fake server.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/screens/addresses.dart';
import 'package:dastkar/screens/cart.dart';
import 'package:dastkar/screens/product_public.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, pumpApp, tapText;
import 'fakes.dart';

Map<String, Object?> line(int id, int quantity, {String title = 'Blue bowl', List<String> issues = const [], int max = 5}) => {
  'product_id': id, 'quantity': quantity, 'issues': issues, 'title': title, 'price_iqd': 10000, 'unit_price_iqd': 9000,
  'line_total_iqd': 9000 * quantity, 'max_quantity': max, 'production_mode': 'ready_made', 'cover': null,
};

Map<String, Object?> cartJson(List<Map<String, Object?>> items, {bool accepting = true, bool shop = true}) {
  final subtotal = items.fold<int>(0, (s, i) => s + ((i['issues'] as List).isEmpty ? i['line_total_iqd'] as int : 0));
  return {
    'shop': shop && items.isNotEmpty
        ? {'slug': 'saras-clay', 'business_name': "Sara's Clay", 'state': 'open', 'accepting_orders': accepting, 'offers_delivery': true, 'offers_pickup': true, 'delivery_fee_iqd': 2500}
        : null,
    'items': items,
    'count': items.fold<int>(0, (s, i) => s + (i['quantity'] as int)),
    'subtotal_iqd': subtotal,
    'ready': items.isNotEmpty && accepting,
    'totals': shop && items.isNotEmpty ? {'delivery': subtotal + 2500, 'pickup': subtotal} : {'delivery': null, 'pickup': null},
  };
}

class Server {
  List<Map<String, Object?>> items = [];
  List<Map<String, Object?>> addresses = [];
  bool otherShop = false;
  bool fail = false;
  Completer<void>? gate;
  final log = <String>[];

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    final body = r.body.isEmpty ? <String, Object?>{} : jsonDecode(r.body) as Map<String, dynamic>;
    if (path.startsWith('/api/cart/')) {
      log.add('${r.method} $path ${r.body}');
      if (gate != null) await gate!.future;
      if (fail) return failure('server_error', 500);
      final id = int.tryParse(path.split('/').where((s) => s.isNotEmpty).last);
      if (r.method == 'POST') {
        if (otherShop && body['replace'] != true) return failure('different_shop', 409);
        items = [line(body['product'] as int, 1)];
      }
      if (r.method == 'PUT') items = [line(id!, body['quantity'] as int)];
      if (r.method == 'DELETE') items = id == null ? [] : items.where((i) => i['product_id'] != id).toList();
      return json(cartJson(items));
    }
    if (path.startsWith('/api/addresses/')) {
      log.add('${r.method} $path ${r.body}');
      if (r.method == 'GET') return json({'results': addresses});
      if (r.method == 'DELETE') {
        addresses = [];
        return http.Response('', 204);
      }
      if (body['phone'] == 'x') return failure('validation_error', 400, codes: {'phone': ['invalid']});
      return json({...body, 'id': 1}, 201);
    }
    if (path == '/api/auth/logout/') return http.Response('', 204);
    if (path.startsWith('/api/artisans/')) return failure('not_found', 404);
    if (path == '/api/products/' || path == '/api/shops/' || path == '/api/catalog/categories/') return json(page([]));
    if (path == '/api/favorites/ids/') return json({'products': <int>[], 'shops': <String>[]});
    if (path == '/api/products/7/') {
      return json({
        'id': 7, 'title': 'Blue bowl', 'description': 'd', 'subcategory': {'id': 1, 'name': 'Pottery', 'category': 'Craft'},
        'price_iqd': 10000, 'discount_price_iqd': 9000, 'effective_price_iqd': 9000, 'production_mode': 'ready_made', 'stock_quantity': 5,
        'in_stock': true, 'prep_time': null, 'is_customizable': false, 'is_available': true, 'images': <Object?>[], 'attributes': <Object?>[],
        'shop': {'slug': 'saras-clay', 'business_name': "Sara's Clay", 'city': 'Erbil', 'district': 'Ankawa', 'offers_delivery': true, 'offers_pickup': false, 'availability': {'state': 'open', 'message': ''}},
      });
    }
    throw StateError('unexpected request ${r.url}');
  }
}

Future<void> open(WidgetTester tester, Session session, Widget screen, {String language = 'en'}) async {
  await tester.pumpWidget(MaterialApp(
    locale: Locale(language),
    supportedLocales: [for (final l in AppLanguage.values) l.locale],
    localizationsDelegates: appLocalizationsDelegates,
    home: screen,
  ));
  await tester.pumpAndSettle();
}

Future<Session> customer(Server server) => fakeSession(server.call, user: account());

void main() {
  testWidgets('the cart shows server prices, totals and changes quantity', (tester) async {
    phone(tester);
    final server = Server()..items = [line(7, 2)];
    final session = await customer(server);
    await open(tester, session, CartScreen(session: session));
    expect(find.text('Blue bowl'), findsOneWidget);
    expect(find.textContaining('18,000'), findsWidgets);
    expect(find.textContaining('20,500'), findsOneWidget); // with the delivery fee
    expect(tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Checkout')).onPressed, isNotNull);
    await tester.tap(find.byTooltip('One more'));
    await tester.pumpAndSettle();
    expect(server.log.last, 'PUT /api/cart/items/7/ {"quantity":3}');
    expect(find.textContaining('27,000'), findsWidgets);
    await tapText(tester, 'Remove');
    expect(find.text('Your cart is empty'), findsOneWidget);
  });

  testWidgets('problems are shown and a hidden product reveals nothing', (tester) async {
    phone(tester, const Size(390, 1200));
    final server = Server()
      ..items = [line(7, 4, issues: ['insufficient_stock'], max: 2)];
    server.items.add({'product_id': 8, 'quantity': 1, 'issues': ['not_available'], 'line_total_iqd': 0});
    final session = await customer(server);
    await open(tester, session, CartScreen(session: session));
    expect(find.textContaining('Only'), findsOneWidget);
    expect(find.text('This product is no longer available'), findsOneWidget);
    expect(find.text('Fix the marked items before ordering.'), findsOneWidget);
    // the "one more" button is off above the available number
    expect(tester.widget<IconButton>(find.widgetWithIcon(IconButton, Icons.add_circle_outline)).onPressed, isNull);
  });

  testWidgets('clearing asks first, and a failed change says so and reloads', (tester) async {
    phone(tester);
    final server = Server()..items = [line(7, 1)];
    final session = await customer(server);
    await open(tester, session, CartScreen(session: session));
    server.fail = true;
    await tester.tap(find.byTooltip('One more'));
    await tester.pumpAndSettle();
    expect(find.text('Could not update your cart. Try again.'), findsOneWidget);
    server.fail = false;
    await tapText(tester, 'Clear cart');
    expect(find.text('Remove everything from your cart?'), findsOneWidget);
    await tapText(tester, 'Clear cart');
    expect(find.text('Your cart is empty'), findsOneWidget);
  });

  testWidgets('adding from another shop asks before replacing', (tester) async {
    phone(tester, const Size(390, 1600));
    final server = Server()..otherShop = true;
    final session = await customer(server);
    await pumpApp(tester, session);
    Navigator.of(tester.element(find.byType(NavigationBar))).push<void>(
      MaterialPageRoute(builder: (_) => PublicProductScreen(session: session, id: 7)),
    );
    await tester.pumpAndSettle();
    await tapText(tester, 'Add to cart');
    expect(find.text('Start a new cart?'), findsOneWidget);
    await tapText(tester, 'Replace cart');
    expect(server.log.last, contains('"replace":true'));
    expect(find.text('Added to your cart.'), findsOneWidget);
    expect(session.cart.count, 1);
  });

  testWidgets('a guest who adds is asked to sign in and sends nothing', (tester) async {
    phone(tester, const Size(390, 1600));
    final server = Server();
    final session = await fakeSession(server.call);
    await open(tester, session, PublicProductScreen(session: session, id: 7));
    await tapText(tester, 'Add to cart');
    expect(find.text('Sign in to use the cart'), findsOneWidget);
    expect(server.log, isEmpty);
  });

  testWidgets('a slow answer for the previous account never reaches the next one', (tester) async {
    final server = Server();
    final session = await customer(server);
    server.gate = Completer<void>();
    final slow = session.cart.add(7);
    final queued = session.cart.setQuantity(7, 3);
    await tester.pump();
    await session.logout();
    server.gate!.complete();
    expect(await slow, isNull);
    expect(await queued, isNull);
    expect(session.cart.data, isNull);
    expect(session.cart.busy, isFalse);
    expect(server.log.where((l) => l.startsWith('PUT')), isEmpty); // the old account's wish was dropped
  });

  testWidgets('addresses: list, limit, form errors and delete with confirmation', (tester) async {
    phone(tester, const Size(390, 1600));
    final server = Server()
      ..addresses = [
        for (var i = 1; i <= 5; i++) {'id': i, 'recipient_name': 'Sara $i', 'phone': '+9647501112233', 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House $i', 'is_default': i == 1},
      ];
    final session = await customer(server);
    await open(tester, session, AddressesScreen(session: session));
    expect(find.text('You can keep up to 5 addresses.'), findsOneWidget);
    expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
    expect(find.text('Default address'), findsOneWidget);
    await tester.tap(find.text('Delete').first);
    await tester.pumpAndSettle();
    await tapText(tester, 'Delete');
    expect(server.log.any((l) => l.startsWith('DELETE /api/addresses/1/')), isTrue);
    await tapText(tester, 'Add address');
    await tester.enterText(find.byType(TextFormField).at(1), 'x');
    await tapText(tester, T.save.en);
    expect(find.byType(AddressForm), findsOneWidget); // stayed, with the server's field error
  });

  for (final language in ['ckb', 'ar']) {
    testWidgets('the cart and addresses draw right to left in $language', (tester) async {
      phone(tester, const Size(360, 900));
      final server = Server()..items = [line(7, 2)];
      final session = await customer(server);
      final l = AppLanguage.fromCode(language);
      await open(tester, session, CartScreen(session: session), language: language);
      expect(Directionality.of(tester.element(find.text('Blue bowl'))), TextDirection.rtl);
      expect(find.text(T.cartSubtotal.text(l)), findsOneWidget);
      await tapText(tester, T.addrTitle.text(l));
      expect(find.text(T.addrNone.text(l)), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  }
}
