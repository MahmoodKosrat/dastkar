/// The customer marketplace: home, discovery, filters, favorites, against a fake server.
library;

import 'dart:async';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, pumpApp, tapText;
import 'fakes.dart';

Map<String, Object?> item(int id, String title, {int price = 10000, int? discount, bool inStock = true, bool available = true, String state = 'open'}) => {
  'id': id, 'title': title, 'subcategory': 'Pottery', 'price_iqd': price, 'discount_price_iqd': discount,
  'effective_price_iqd': discount ?? price, 'production_mode': 'ready_made', 'in_stock': inStock, 'is_available': available, 'cover': null,
  'shop': {'slug': 'saras-clay', 'business_name': "Sara's Clay", 'city': 'Erbil', 'district': 'Ankawa', 'state': state},
};

Map<String, Object?> shopItem({String slug = 'saras-clay', String name = "Sara's Clay"}) => {
  'slug': slug, 'business_name': name, 'logo': null, 'city': 'Erbil', 'district': 'Ankawa', 'state': 'open',
  'specialties': [
    {'subcategory': 21, 'names': {'en': 'Pottery', 'ckb': 'گڵ', 'ar': 'فخار'}},
  ],
};

/// A server for the marketplace screens. [products] answers `GET /api/products/`.
class Market {
  Market({this.products, this.shops, this.saved, this.savedShops, this.fail = false});

  FutureOr<http.Response> Function(http.Request request)? products;
  List<Object?>? shops;
  List<Object?>? saved;
  List<Object?>? savedShops;
  bool fail; // saving fails
  Completer<void>? gate; // holds saving requests until completed
  bool idsFail = false; // the saved-ids request fails
  final idsAuth = <String?>[]; // the authorization header of each ids request
  final log = <String>[];
  final productQueries = <Map<String, String>>[];
  final ids = <int>{};
  final shopIds = <String>{};

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (path == '/api/catalog/categories/') {
      return json(page([
        for (final (i, name) in ['Craft', 'Food'].indexed) {'id': i + 1, 'name': name, 'icon': 'brush', 'slug': 'c$i', 'description': '', 'image': null, 'display_order': i},
      ]));
    }
    final detail = RegExp(r'^/api/catalog/categories/(\d+)/$').firstMatch(path);
    if (detail != null) {
      final id = int.parse(detail.group(1)!);
      return json({'id': id, 'name': id == 1 ? 'Craft' : 'Food', 'icon': 'brush', 'subcategories': [{'id': id * 10 + 1, 'name': id == 1 ? 'Pottery' : 'Cakes'}]});
    }
    if (path == '/api/products/filters/') {
      return json({
        'attributes': [
          {'id': 5, 'type': 'single', 'label': 'Color', 'unit': '', 'min': null, 'max': null, 'options': [{'id': 50, 'label': 'Blue'}, {'id': 51, 'label': 'Red'}]},
          {'id': 6, 'type': 'measurement', 'label': 'Width', 'unit': 'cm', 'min': 1, 'max': 100, 'options': <Object?>[]},
          {'id': 7, 'type': 'boolean', 'label': 'Glazed', 'unit': '', 'min': null, 'max': null, 'options': <Object?>[]},
        ],
      });
    }
    if (path == '/api/products/') {
      productQueries.add(r.url.queryParameters);
      log.add('GET products ${r.url.query}');
      return await (products?.call(r) ?? json(page([])));
    }
    if (path == '/api/cart/') {
      return json({'shop': null, 'items': <Object?>[], 'count': 0, 'subtotal_iqd': 0, 'ready': false, 'totals': {'delivery': null, 'pickup': null}});
    }
    if (path == '/api/auth/logout/') return http.Response('', 204);
    if (path == '/api/auth/login/') {
      return json({'access': 'access-2', 'refresh': 'refresh-2', 'user': account(id: 2, email: 'omer@example.com', name: 'Omer')});
    }
    if (path == '/api/shops/') return json(page(shops ?? []));
    if (path == '/api/favorites/ids/') {
      idsAuth.add(r.headers['authorization']);
      if (idsFail) return failure('server_error', 500);
    }
    if (path == '/api/favorites/ids/') return json({'products': ids.toList(), 'shops': shopIds.toList()});
    if (path == '/api/favorites/products/') return json(page(saved ?? []));
    if (path == '/api/favorites/shops/') return json(page(savedShops ?? []));
    final fav = RegExp(r'^/api/favorites/(products|shops)/([^/]+)/$').firstMatch(path);
    if (fav != null) {
      log.add('${r.method} ${fav.group(1)}/${fav.group(2)}');
      if (gate != null) await gate!.future;
      if (fail) return failure('server_error', 500);
      if (fav.group(1) == 'products') {
        final id = int.parse(fav.group(2)!);
        r.method == 'PUT' ? ids.add(id) : ids.remove(id);
      }
      return r.method == 'PUT' ? json({'saved': true}) : http.Response('', 204);
    }
    if (path.startsWith('/api/artisans/')) return failure('not_found', 404);
    if (path == '/api/shops/saras-clay/') return failure('not_found', 404);
    throw StateError('unexpected request ${r.url}');
  }
}

Future<Session> guest(Market market, {String? language}) => fakeSession(market.call, language: language);
Future<Session> customer(Market market, {String? language}) => fakeSession(market.call, user: account(language: language ?? 'en'), language: language);

Future<void> openList(WidgetTester tester) async {
  await tester.tap(find.text('Search products, shops, materials').first);
  await tester.pumpAndSettle();
}

void main() {
  group('home', () {
    testWidgets('an empty marketplace stays usable and intentional', (tester) async {
      phone(tester);
      await pumpApp(tester, await guest(Market()));
      await tapText(tester, 'Browse as guest');
      expect(find.text('The marketplace is getting ready'), findsOneWidget);
      expect(find.text('Craft'), findsWidgets); // categories still browse
      expect(find.text('Artisans'), findsWidgets); // so does the directory
    });

    testWidgets('latest products and shops come from the server', (tester) async {
      phone(tester);
      final market = Market(
        products: (r) => json(page([item(1, 'Blue bowl', price: 20000, discount: 15000)])),
        shops: [shopItem()],
      );
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      expect(find.text('Blue bowl'), findsOneWidget);
      expect(find.text("Sara's Clay"), findsWidgets);
      expect(find.textContaining('15,000'), findsOneWidget);
      expect(find.textContaining('20,000'), findsOneWidget); // the struck-through regular price
    });

    testWidgets('a network failure offers a retry that recovers', (tester) async {
      phone(tester);
      var up = false;
      final market = Market(products: (r) => up ? json(page([item(1, 'Blue bowl')])) : throw http.ClientException('down'));
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      expect(find.text('Try again'), findsOneWidget);
      up = true;
      await tapText(tester, 'Try again');
      expect(find.text('Blue bowl'), findsOneWidget);
    });
  });

  group('discovery', () {
    testWidgets('search is debounced and a stale answer never replaces a newer one', (tester) async {
      phone(tester);
      final slow = Completer<http.Response>();
      final market = Market(
        products: (r) {
          final q = r.url.queryParameters['search'];
          if (q == 'bo') return slow.future;
          return json(page([item(q == 'bowl' ? 2 : 1, q == 'bowl' ? 'Bowl result' : 'Everything')]));
        },
      );
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      await openList(tester);
      expect(find.text('Everything'), findsOneWidget);
      await tester.enterText(find.byType(TextField).first, 'bo');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.enterText(find.byType(TextField).first, 'bowl');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(find.text('Bowl result'), findsOneWidget);
      slow.complete(json(page([item(9, 'Stale result')])));
      await tester.pumpAndSettle();
      expect(find.text('Stale result'), findsNothing);
      expect(find.text('Bowl result'), findsOneWidget);
      expect(market.productQueries.skip(1).map((q) => q['search']), [null, 'bo', 'bowl']); // the home loaded once before the list
    });

    testWidgets('category, subcategory, price, sort and clear all', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])));
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      await tester.tap(find.text('Craft').first);
      await tester.pumpAndSettle();
      expect(market.productQueries.last['category'], '1');
      await tapText(tester, 'Pottery');
      expect(market.productQueries.last['subcategory'], '11');
      expect(market.productQueries.last.containsKey('category'), isFalse); // the subcategory already implies it
      await tapText(tester, 'Price: low to high');
      expect(market.productQueries.last['sort'], 'price_asc');
      await tapText(tester, 'Filters');
      await tester.enterText(find.widgetWithText(TextField, 'Lowest price (IQD)'), '5000');
      await tester.enterText(find.widgetWithText(TextField, 'Highest price (IQD)'), '20000');
      await tester.tap(find.text('Customizable only'));
      await tester.pump();
      await tapText(tester, 'Show results');
      final q = market.productQueries.last;
      expect([q['min_price'], q['max_price'], q['customizable'], q['sort']], ['5000', '20000', 'true', 'price_asc']);
      expect(find.text('Filters (2)'), findsOneWidget); // price range and customizable
      await tapText(tester, 'Clear all');
      final cleared = market.productQueries.last;
      expect(cleared.keys.toSet(), {'lang', 'page_size'});
    });

    testWidgets('filters come from the server schema and use ids', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])));
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      await tester.tap(find.text('Craft').first);
      await tester.pumpAndSettle();
      await tapText(tester, 'Filters');
      await tester.ensureVisible(find.text('Blue'));
      await tester.tap(find.text('Blue'));
      await tester.tap(find.text('Red'));
      await tester.pump();
      await tester.ensureVisible(find.text('Glazed'));
      await tester.tap(find.widgetWithText(ChoiceChip, 'Yes'));
      await tester.pump();
      await tester.enterText(find.widgetWithText(TextField, 'From').last, '10');
      await tapText(tester, 'Show results');
      final attrs = Uri.parse('?${market.log.last.split(' ').last}').queryParametersAll['attr']!;
      expect(attrs.toSet(), {'5:50,51', '6:10~', '7:true'});
      // Changing category drops the filters of the previous one.
      await tapText(tester, 'Food');
      expect(market.productQueries.last.containsKey('attr'), isFalse);
    });

    testWidgets('pagination appends and never duplicates', (tester) async {
      phone(tester);
      final market = Market(
        products: (r) => r.url.queryParameters['page'] == '2'
            ? json(page([item(2, 'Second page'), item(1, 'First page')]))
            : json(page([item(1, 'First page')], count: 3, next: true)),
      );
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      await openList(tester);
      await tapText(tester, 'Load more');
      expect(find.text('First page'), findsOneWidget);
      expect(find.text('Second page'), findsOneWidget);
      expect(find.text('Load more'), findsNothing);
    });

    testWidgets('no matches and server errors have their own states', (tester) async {
      phone(tester);
      var broken = false;
      final market = Market(products: (r) => broken ? failure('server_error', 500) : json(page([])));
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      await openList(tester);
      await tester.enterText(find.byType(TextField).first, 'zzz');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(find.text('No products match'), findsOneWidget);
      broken = true;
      await tapText(tester, 'Clear all');
      expect(find.text('Try again'), findsOneWidget);
    });

    testWidgets('cards say when a product is unavailable, out of stock or its shop is away', (tester) async {
      phone(tester);
      final market = Market(
        products: (r) => json(page([
          item(1, 'Gone', available: false),
          item(2, 'Sold out', inStock: false),
          item(3, 'Away', state: 'vacation'),
        ])),
      );
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      await openList(tester);
      expect(find.text('Temporarily unavailable'), findsOneWidget);
      expect(find.text('Out of stock'), findsOneWidget);
      expect(find.text('On vacation'), findsOneWidget);
    });
  });

  group('favorites', () {
    testWidgets('a guest gets a friendly prompt, not an error', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])));
      await pumpApp(tester, await guest(market));
      await tapText(tester, 'Browse as guest');
      await tester.tap(find.byIcon(Icons.favorite_border).first);
      await tester.pumpAndSettle();
      expect(find.text('Sign in to save favorites'), findsOneWidget);
      expect(find.text('Create account'), findsWidgets);
      expect(market.log.where((l) => l.startsWith('PUT')), isEmpty);
    });

    testWidgets('a Customer saves and removes, and every heart agrees', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])));
      await pumpApp(tester, await customer(market));
      await tester.tap(find.byIcon(Icons.favorite_border).first);
      await tester.pumpAndSettle();
      expect(market.log, contains('PUT products/1'));
      expect(find.byIcon(Icons.favorite), findsOneWidget);
      await openList(tester); // the same product on another screen is already saved
      expect(find.byIcon(Icons.favorite), findsOneWidget);
      await tester.tap(find.byIcon(Icons.favorite));
      await tester.pumpAndSettle();
      expect(market.log.last, 'DELETE products/1');
      expect(find.byIcon(Icons.favorite), findsNothing);
    });

    testWidgets('rapid taps end with the last wish and one request at a time', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])));
      await pumpApp(tester, await customer(market));
      final heart = find.byIcon(Icons.favorite_border).first;
      await tester.tap(heart);
      await tester.pump();
      await tester.tap(find.byIcon(Icons.favorite).first);
      await tester.pump();
      await tester.tap(find.byIcon(Icons.favorite_border).first);
      await tester.pumpAndSettle();
      expect(market.ids, {1}); // the server ended where the heart did
      expect(find.byIcon(Icons.favorite), findsOneWidget);
    });

    testWidgets('a failed save puts the heart back and says so', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])), fail: true);
      await pumpApp(tester, await customer(market));
      await tester.tap(find.byIcon(Icons.favorite_border).first);
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.favorite), findsNothing);
      expect(find.text('Could not update your favorites. Try again.'), findsOneWidget);
    });

    testWidgets('signing out clears the hearts of that account', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])));
      market.ids.add(1);
      final session = await customer(market);
      await pumpApp(tester, session);
      expect(find.byIcon(Icons.favorite), findsOneWidget);
      expect(session.favorites.hasProduct(1), isTrue);
      await session.logout();
      expect(session.favorites.hasProduct(1), isFalse);
    });

    testWidgets('switching accounts never shows hearts of the previous account', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([item(1, 'Blue bowl')])));
      market.ids.add(1);
      final session = await customer(market);
      session.favorites.ensureLoaded();
      await tester.pumpAndSettle();
      expect(session.favorites.hasProduct(1), isTrue);
      await session.logout();
      market.ids.clear(); // the second account has saved nothing
      await session.login('omer@example.com', 'pw');
      expect(session.favorites.hasProduct(1), isFalse); // nothing carried over
      session.favorites.ensureLoaded();
      await tester.pumpAndSettle();
      expect(market.idsAuth, ['Bearer access-1', 'Bearer access-2']); // asked again, as the new account
      expect(session.favorites.hasProduct(1), isFalse);
    });

    testWidgets('a slow save from the previous account changes nothing for the next one', (tester) async {
      phone(tester);
      final market = Market(products: (r) => json(page([])));
      final session = await customer(market);
      market.gate = Completer<void>();
      final slow = session.favorites.setProduct(1, true); // account A taps a heart; the server is slow
      await tester.pump();
      expect(session.favorites.hasProduct(1), isTrue); // optimistic
      final late = session.favorites.setProduct(1, false); // and changes their mind meanwhile
      await session.logout();
      await session.login('omer@example.com', 'pw');
      expect(session.favorites.hasProduct(1), isFalse);
      market.gate!.complete();
      expect(await slow, isNull); // nobody is told about it
      expect(await late, isNull);
      await tester.pumpAndSettle();
      expect(session.favorites.hasProduct(1), isFalse); // B's hearts are untouched
      expect(market.log.where((l) => l.contains('products/1')), ['PUT products/1']); // no follow-up under B's token
    });

    testWidgets('the Favorites screen shows saved items even when the ids request fails', (tester) async {
      phone(tester);
      final market = Market(
        products: (r) => json(page([])),
        saved: [
          {'available': true, 'saved_at': 'x', ...item(1, 'Blue bowl')},
        ],
      );
      market.idsFail = true;
      await pumpApp(tester, await customer(market));
      await tapText(tester, 'Favorites');
      expect(find.text('Blue bowl'), findsOneWidget);
      expect(find.byIcon(Icons.favorite), findsOneWidget); // learned from the saved list itself
      expect(find.text('No saved products yet'), findsNothing);
    });

    testWidgets('the Favorites screen lists, removes and shows retained items without details', (tester) async {
      phone(tester);
      final market = Market(
        products: (r) => json(page([])),
        saved: [
          {'available': true, 'saved_at': 'x', ...item(1, 'Blue bowl')},
          {'available': false, 'id': 2, 'saved_at': 'y'},
        ],
        savedShops: [
          {'available': true, 'saved_at': 'x', ...shopItem()},
        ],
      );
      market.ids.add(1);
      market.shopIds.add('saras-clay');
      await pumpApp(tester, await customer(market));
      await tapText(tester, 'Favorites');
      expect(find.text('Blue bowl'), findsOneWidget);
      expect(find.text('No longer available'), findsOneWidget);
      await tapText(tester, 'Remove');
      expect(market.log.last, 'DELETE products/2');
      expect(find.text('No longer available'), findsNothing);
      await tester.tap(find.byIcon(Icons.favorite).first); // un-save the live one from the list
      await tester.pumpAndSettle();
      expect(find.text('Blue bowl'), findsNothing);
      expect(find.text('No saved products yet'), findsOneWidget);
      await tapText(tester, 'Shops');
      expect(find.text("Sara's Clay"), findsOneWidget);
    });
  });

  group('session end', () {
    testWidgets('a session that ends while a Customer is browsing leaves the explanation on the welcome screen', (tester) async {
      phone(tester);
      final session = await customer(Market(products: (r) => json(page([item(1, 'Blue bowl')]))));
      await pumpApp(tester, session);
      expect(find.text('Blue bowl'), findsOneWidget);
      session.api.onSessionEnded!(); // what the client does when the server refuses the sign-in for good
      await tester.pumpAndSettle();
      expect(session.status, SessionStatus.signedOut);
      expect(find.text(T.sessionEnded.en), findsOneWidget);
    });
  });

  group('languages', () {
    for (final language in ['ckb', 'ar']) {
      testWidgets('the marketplace draws right to left in $language', (tester) async {
        phone(tester, const Size(360, 780));
        final market = Market(
          products: (r) => json(page([item(1, 'Blue bowl', price: 20000, discount: 15000)])),
          shops: [shopItem()],
        );
        await pumpApp(tester, await customer(market, language: language));
        expect(tester.takeException(), isNull);
        final l = AppLanguage.fromCode(language);
        expect(find.text(T.marketLatest.text(l)), findsWidgets);
        expect(Directionality.of(tester.element(find.text('Blue bowl'))), TextDirection.rtl);
        await tester.tap(find.text(T.marketSearchHint.text(l)).first);
        await tester.pumpAndSettle();
        await tester.tap(find.text(T.filters.text(l)).first);
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.text(T.filtersShow.text(l)), findsOneWidget);
      });
    }

    test('every marketplace text exists in all three languages', () {
      for (final key in T.values) {
        expect(key.en, isNotEmpty);
        expect(key.ckb, isNotEmpty);
        expect(key.ar, isNotEmpty);
      }
    });
  });
}
