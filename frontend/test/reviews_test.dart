/// Customer reviews and ratings against a fake server: the data layer, the store, the product and discovery
/// surfaces, the form, My Reviews, the order's review buttons, account isolation and the three languages.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/models.dart';
import 'package:dastkar/screens/marketplace.dart' show FavoritesScreen;
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/screens/product_public.dart';
import 'package:dastkar/screens/ratings.dart';
import 'package:dastkar/screens/reviews.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, pumpApp, tapText;
import 'cart_test.dart' show open;
import 'fakes.dart';
import 'marketplace_test.dart' show item;

Map<String, Object?> ratingJson({double? average, int count = 0, Map<String, int>? distribution}) => {
  'average': average,
  'count': count,
  'distribution': ?distribution,
};

const stars = {'1': 0, '2': 1, '3': 2, '4': 4, '5': 5};

Map<String, Object?> productJson({int id = 7, Map<String, Object?>? rating, bool noRating = false}) => {
  'id': id,
  'title': 'Blue bowl',
  'description': 'Hand made',
  'subcategory': {'id': 1, 'name': 'Pottery', 'category': 'Craft'},
  'price_iqd': 10000,
  'discount_price_iqd': null,
  'effective_price_iqd': 10000,
  'production_mode': 'ready_made',
  'stock_quantity': 5,
  'in_stock': true,
  'prep_time': null,
  'is_customizable': false,
  'is_available': true,
  'images': <Object?>[],
  'attributes': <Object?>[],
  'shop': {
    'slug': 'saras-clay',
    'business_name': "Sara's Clay",
    'city': 'Erbil',
    'district': 'Ankawa',
    'offers_delivery': true,
    'offers_pickup': false,
    'availability': {'state': 'open', 'message': ''},
  },
  if (!noRating) 'rating': rating ?? ratingJson(average: 3.6, count: 12, distribution: stars),
};

Map<String, Object?> publicReview(
  String ref,
  int rating, {
  String body = '',
  bool edited = false,
  String on = '2026-12-10',
}) => {'ref': ref, 'rating': rating, 'body': body, 'created_on': on, 'edited': edited, 'verified_buyer': true};

String refOf(String c) => c * 24;

Map<String, Object?> own({
  String c = 'a',
  int product = 7,
  String title = 'Blue bowl',
  int rating = 4,
  String body = 'Lovely bowl',
  String state = 'published',
  int version = 1,
  int editsLeft = 3,
  String? until = '2099-01-01T10:00:00Z',
  List<String>? actions,
  String reason = '',
  bool visible = true,
}) => {
  'ref': refOf(c),
  'product': product,
  'product_title': title,
  'rating': rating,
  'body': body,
  'created_at': '2026-12-10T10:00:00Z',
  'created_on': '2026-12-10',
  'edited': false,
  'state': state,
  'hidden_reason': reason,
  'version': version,
  'publicly_visible': visible && state == 'published',
  'edit_until': state == 'hidden' ? null : until,
  'edits_left': state == 'hidden' ? 0 : editsLeft,
  'actions':
      actions ??
      (state == 'published'
          ? ['withdraw', 'edit']
          : state == 'withdrawn'
          ? ['republish']
          : <String>[]),
};

Map<String, Object?> pendingJson({int product = 7, String title = 'Blue bowl', bool visible = true}) => {
  'product': product,
  'title': title,
  'order': 'DK-000007',
  'delivered_on': '2026-12-09',
  'review_until': '2099-03-09T10:00:00Z',
  'product_public': visible,
};

/// A server for the review screens; `log` records `METHOD path?query body` in order.
class Reviews {
  Reviews({List<Map<String, Object?>>? mine}) : mine = mine ?? [];

  Map<String, Object?> product = productJson();
  List<Map<String, Object?>> publicList = [];
  bool publicHasNext = false;
  List<Map<String, Object?>> pending = [];
  List<Map<String, Object?>> mine;
  bool canReviewLine = true;
  Map<String, Object?>? lineReview;
  final log = <String>[];
  final bodies = <Map<String, dynamic>>[];
  Completer<void>? gate;
  FutureOr<http.Response> Function(http.Request)? onCreate;
  FutureOr<http.Response> Function(http.Request)? onChange;
  List<Map<String, Object?>> products = [];
  final productQueries = <Map<String, String>>[];
  List<Map<String, Object?>> saved = [];
  int productReads = 0;

  Map<String, Object?> order() => {
    'id': 7,
    'number': 'DK-000007',
    'status': 'delivered',
    'payment_method': 'cod',
    'payment_status': 'paid',
    'can_pay': false,
    'can_cancel': false,
    'fulfillment': 'pickup',
    'created_at': '2026-12-01T10:00:00Z',
    'expires_at': null,
    'cancel_reason': '',
    'shop': {'business_name': 'Hawler Clay', 'phone': '+9647501234567'},
    'address': null,
    'pickup': {'city': 'Erbil', 'district': 'Ankawa', 'address': 'Street 1', 'instructions': 'Ring'},
    'items': [
      {
        'product': 7,
        'title': 'Blue bowl',
        'quantity': 2,
        'unit_price_iqd': 9000,
        'line_total_iqd': 18000,
        'can_review': canReviewLine && lineReview == null,
        'review_until': canReviewLine && lineReview == null ? '2099-03-09T10:00:00Z' : null,
        'review': lineReview,
      },
    ],
    'subtotal_iqd': 18000,
    'delivery_fee_iqd': 0,
    'total_iqd': 18000,
    'timeline': <Object?>[],
  };

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    final text = r.body.isEmpty ? '' : ' ${r.body}';
    if (path.startsWith('/api/reviews/') || path == '/api/products/7/reviews/' || path == '/api/orders/7/') {
      log.add('${r.method} $path${r.url.query.isEmpty ? '' : '?${r.url.query}'}$text');
      if (r.body.isNotEmpty) bodies.add(jsonDecode(r.body) as Map<String, dynamic>);
    }
    if (gate != null && path.startsWith('/api/reviews/')) await gate!.future;
    if (path == '/api/products/7/') {
      productReads++;
      return json(product);
    }
    if (path == '/api/favorites/products/') return json(page(saved));
    if (path == '/api/favorites/shops/') return json(page([]));
    if (path == '/api/products/7/reviews/') {
      final page = int.parse(r.url.queryParameters['page'] ?? '1');
      return json({
        'count': publicList.length,
        'next': publicHasNext && page == 1 ? 'more' : null,
        'previous': null,
        'results': page == 1 ? publicList : [publicReview('9' * 24, 1, body: 'Second page')],
      });
    }
    if (path == '/api/products/') {
      productQueries.add(r.url.queryParameters);
      return json({'count': products.length, 'next': null, 'previous': null, 'results': products});
    }
    if (path == '/api/orders/7/') return json(order());
    if (path == '/api/reviews/pending/') {
      return json({'count': pending.length, 'next': null, 'previous': null, 'results': pending});
    }
    if (path == '/api/reviews/mine/') {
      return json({'count': mine.length, 'next': null, 'previous': null, 'results': mine});
    }
    if (path == '/api/reviews/' && r.method == 'POST') {
      if (onCreate != null) return await onCreate!(r);
      final sent = jsonDecode(r.body) as Map;
      final created = own(rating: sent['rating'] as int, body: sent['body'] as String? ?? '');
      mine = [created];
      lineReview = {'ref': refOf('a'), 'rating': created['rating'], 'state': 'published', 'version': 1};
      return json(created, 201);
    }
    if (path.startsWith('/api/reviews/')) {
      if (onChange != null) return await onChange!(r);
      return failure('server_error', 500);
    }
    if (path == '/api/favorites/ids/') return json({'products': <int>[], 'shops': <String>[]});
    if (path == '/api/cart/') {
      return json({
        'shop': null,
        'items': <Object?>[],
        'count': 0,
        'subtotal_iqd': 0,
        'ready': false,
        'totals': {'delivery': null, 'pickup': null},
      });
    }
    if (path == '/api/auth/logout/') return http.Response('', 204);
    if (path == '/api/catalog/categories/' || path == '/api/shops/') return json(page([]));
    return failure('not_found', 404);
  }
}

http.Response refused(String code, int status, {Map<String, Object?>? review, Map<String, String>? headers}) => json(
  {
    'error': {'code': code, 'message': 'server text', 'review': ?review},
  },
  status,
  headers,
);

Future<Session> customerSession(Reviews server, {String language = 'en', int id = 1}) => fakeSession(
  server.call,
  user: account(id: id, language: language),
  language: language,
);

Finder starButton(int n) => find.byKey(ValueKey('star-$n'));

/// An English text with its number as the app draws it (isolated, so it stays left to right).
String tn(T key, Object n) => key.en.replaceAll('{n}', ltr('$n'));

void main() {
  group('data layer', () {
    test('rating summaries: unrated, rated, distribution and a missing key', () {
      final none = RatingSummary.fromJson({'average': null, 'count': 0});
      expect((none.rated, none.average, none.count, none.distribution), (false, null, 0, null));
      final rated = RatingSummary.fromJson(ratingJson(average: 3.6, count: 12, distribution: stars));
      expect((rated.rated, rated.average, rated.count), (true, 3.6, 12));
      expect(rated.distribution, {1: 0, 2: 1, 3: 2, 4: 4, 5: 5});
      expect(RatingSummary.fromJson(null).rated, isFalse); // an older answer without the key is unrated, not zero stars
      expect(RatingSummary.fromJson({'average': 4.0, 'count': 0}).rated, isFalse);
    });

    test('product rows and pages carry their rating, and tolerate its absence', () {
      expect(ProductRow.fromJson({...item(1, 'A'), 'rating': ratingJson(average: 4.3, count: 12)}).rating.average, 4.3);
      expect(ProductRow.fromJson(item(1, 'A')).rating.rated, isFalse);
      expect(PublicProduct.fromJson(productJson()).rating!.distribution![5], 5);
      expect(PublicProduct.fromJson(productJson(noRating: true)).rating, isNull);
    });

    test('public and own reviews, with optional text and every state', () {
      final plain = PublicReview.fromJson(publicReview('b' * 24, 5));
      expect((plain.body, plain.edited, plain.createdOn), ('', false, DateTime(2026, 12, 10)));
      final published = OwnReview.fromJson(own());
      expect(
        (published.state, published.version, published.editsLeft, published.can('edit')),
        ('published', 1, 3, true),
      );
      expect((published.can('withdraw'), published.publiclyVisible), (true, true));
      final withdrawn = OwnReview.fromJson(own(state: 'withdrawn'));
      expect((withdrawn.isWithdrawn, withdrawn.can('republish'), withdrawn.can('edit')), (true, true, false));
      final hidden = OwnReview.fromJson(own(state: 'hidden', reason: 'Abusive'));
      expect((hidden.isHidden, hidden.hiddenReason), (true, 'Abusive'));
      expect(hidden.actions, isEmpty);
      expect((hidden.editUntil, hidden.editsLeft), (null, 0));
      final unlisted = OwnReview.fromJson(own(visible: false));
      expect(
        (unlisted.isPublished, unlisted.publiclyVisible),
        (true, false),
      ); // published, only not shown: not withdrawn
      final pending = PendingReview.fromJson(pendingJson(visible: false));
      expect((pending.product, pending.order, pending.productPublic), (7, 'DK-000007', false));
    });

    test("order lines carry the review keys of the Customer's own order, and others do not", () {
      final base = {'product': 7, 'title': 'Bowl', 'quantity': 1, 'unit_price_iqd': 1, 'line_total_iqd': 1};
      expect(OrderLine.fromJson(base).canReview, isFalse);
      final line = OrderLine.fromJson({
        ...base,
        'can_review': true,
        'review_until': '2099-01-01T00:00:00Z',
        'review': null,
      });
      expect((line.canReview, line.review, line.reviewUntil != null), (true, null, true));
      final done = OrderLine.fromJson({
        ...base,
        'can_review': false,
        'review': {'ref': refOf('a'), 'rating': 5, 'state': 'withdrawn', 'version': 3},
      });
      expect((done.review!.state, done.review!.rating), ('withdrawn', 5));
    });

    test('rating sort and minimum rating are sent as the server names them, with the other filters', () {
      final filters = ProductFilters(search: ' bowl ', category: 2, sort: 'rating', minRating: 4, minPrice: '100');
      final query = filters.query('en', 1, 20);
      expect((query['sort'], query['min_rating'], query['search']), ('rating', '4', 'bowl'));
      expect((query['category'], query['min_price']), ('2', '100'));
      expect(filters.applied, 2); // price and minimum rating; the sort and the category are not counted
      expect(filters.isEmpty, isFalse);
      expect(ProductFilters(minRating: 0).query('en', 1, 20).containsKey('min_rating'), isFalse);
      expect(ProductFilters().query('en', 1, 20).containsKey('sort'), isFalse);
      expect(filters.copy().minRating, 4);
      expect(ProductFilters(sort: 'rating').query('en', 3, 20)['page'], '3');
    });

    test('the API client sends what the contract says', () async {
      final server = Reviews(mine: [own()]);
      final session = await customerSession(server);
      final api = session.api;
      await api.createReview(product: 7, rating: 5, body: '');
      expect(server.bodies.last, {'product': 7, 'rating': 5}); // no empty body is sent
      await api.createReview(product: 7, rating: 5, body: 'Lovely');
      expect(server.bodies.last['body'], 'Lovely');
      server.onChange = (r) => json(own(version: 2));
      await api.editReview(refOf('a'), 1, rating: 3, body: '');
      expect(server.bodies.last, {'expected_version': 1, 'rating': 3, 'body': ''});
      await api.withdrawReview(refOf('a'), 2);
      expect(server.bodies.last, {'expected_version': 2});
      await api.republishReview(refOf('a'), 3);
      expect(server.bodies.last, {'expected_version': 3});
      await api.myReviews(state: 'hidden', page: 2);
      await api.pendingReviews();
      await api.productReviews(7, page: 2);
      expect(server.log.where((l) => l.startsWith('GET')), [
        'GET /api/reviews/mine/?state=hidden&page=2',
        'GET /api/reviews/pending/',
        'GET /api/products/7/reviews/?page=2',
      ]);
    });

    test("a refused change carries the author's current review", () async {
      final server = Reviews()..onChange = (r) => refused('review_changed', 409, review: own(version: 5, rating: 2));
      final session = await customerSession(server);
      try {
        await session.api.editReview(refOf('a'), 1, rating: 4, body: 'x');
        fail('expected a refusal');
      } on ApiError catch (error) {
        expect((error.code, error.status, OwnReview.fromJson(error.review!).version), ('review_changed', 409, 5));
      }
    });

    test('public reviews are read without the sign-in header', () async {
      String? auth = 'unset';
      final session = await fakeSession((r) async {
        auth = r.headers['authorization'];
        return json(page([publicReview('c' * 24, 5)]));
      }, user: account());
      await session.api.productReviews(7);
      expect(auth, isNull);
    });

    test('every review text exists in all three languages and keeps its placeholder', () {
      final keys = T.values.where(
        (k) =>
            k.name.startsWith('rev') ||
            k.name.startsWith('rating') ||
            const {'sortRating', 'filterMinRating', 'filterRatingUp'}.contains(k.name),
      );
      expect(keys.length, greaterThan(70));
      for (final key in keys) {
        expect(key.en, isNotEmpty, reason: key.name);
        expect(key.ckb, isNotEmpty, reason: key.name);
        expect(key.ar, isNotEmpty, reason: key.name);
        if (key.en.contains('{n}') && key != T.revCountOne) {
          expect(key.ckb.contains('{n}'), isTrue, reason: '${key.name} ckb');
          if (key != T.revCountTwo) expect(key.ar.contains('{n}'), isTrue, reason: '${key.name} ar');
        }
      }
    });
  });

  group('the store', () {
    test('a confirmed change moves the revision once and a refusal without a review does not', () async {
      final server = Reviews()..onChange = (r) => json(own(version: 2));
      final session = await customerSession(server);
      final store = session.reviews;
      final start = store.revision;
      final created = await store.create(product: 7, rating: 4, body: 'Lovely');
      expect(created.ok, isTrue);
      expect(store.revision, start + 1);
      server.onCreate = (r) => refused('review_not_eligible', 403);
      final refusedResult = await store.create(product: 7, rating: 4, body: 'Lovely');
      expect((refusedResult.ok, refusedResult.error!.code), (false, 'review_not_eligible'));
      expect(store.revision, start + 1);
    });

    test("a stale version is refused, never replayed, and the server's review is handed back", () async {
      var attempts = 0;
      final server = Reviews()
        ..onChange = (r) {
          attempts++;
          return refused('review_changed', 409, review: own(version: 4, rating: 1, body: 'Newer'));
        };
      final session = await customerSession(server);
      final start = session.reviews.revision;
      final result = await session.reviews.edit(refOf('a'), 1, rating: 5, body: 'Mine');
      expect((result.ok, result.error!.code), (false, 'review_changed'));
      expect((result.current!.version, result.current!.body), (4, 'Newer'));
      expect(attempts, 1); // one request, with the version it was made from
      expect(server.bodies.single['expected_version'], 1);
      expect(session.reviews.revision, start + 1); // the screens read the server's state again
    });

    test('after a lost answer the review is looked up: found as sent is success, not a second try', () async {
      final server = Reviews(mine: [own(rating: 4, body: 'Lovely')]);
      server.onCreate = (r) => throw http.ClientException('lost');
      final session = await customerSession(server);
      final result = await session.reviews.create(product: 7, rating: 4, body: 'Lovely');
      expect(result.ok, isTrue);
      expect(server.log.where((l) => l.startsWith('POST /api/reviews/ ')), hasLength(1)); // sent once
      expect(server.log, contains('GET /api/reviews/mine/'));
    });

    test('after a lost answer a different existing review is reported, not overwritten', () async {
      final server = Reviews(mine: [own(rating: 1, body: 'Old')]);
      server.onCreate = (r) => throw http.ClientException('lost');
      final session = await customerSession(server);
      final result = await session.reviews.create(product: 7, rating: 5, body: 'New');
      expect((result.ok, result.error!.code, result.current!.body), (false, 'review_exists', 'Old'));
    });

    test('after a lost answer with nothing found the failure stays a failure and sending again is safe', () async {
      final server = Reviews();
      server.onCreate = (r) => throw http.ClientException('lost');
      final session = await customerSession(server);
      final result = await session.reviews.create(product: 7, rating: 5, body: 'New');
      expect((result.ok, result.error!.code), (false, ApiError.network));
      server.onCreate = null;
      expect((await session.reviews.create(product: 7, rating: 5, body: 'New')).ok, isTrue);
    });

    test('a change lost on the way is not repeated by the app', () async {
      final server = Reviews()..onChange = (r) => throw http.ClientException('lost');
      final session = await customerSession(server);
      final result = await session.reviews.withdraw(refOf('a'), 1);
      expect(result.error!.code, ApiError.network);
      expect(server.log.where((l) => l.contains('withdraw')), hasLength(1));
    });

    test('an answer for the previous account is dropped when it signs out', () async {
      final server = Reviews()..gate = Completer<void>();
      final session = await customerSession(server);
      final pending = session.reviews.create(product: 7, rating: 5, body: 'Mine');
      await Future<void>.delayed(Duration.zero);
      final epoch = session.reviews.epoch;
      await session.logout();
      expect(session.reviews.epoch, greaterThan(epoch)); // signing out cleared it
      final revision = session.reviews.revision;
      server.gate!.complete();
      final result = await pending;
      expect(result.stale, isTrue);
      expect(result.review, isNull);
      expect(session.reviews.revision, revision); // nothing was announced to the next account
    });
  });

  group('product ratings', () {
    testWidgets('cards show the average and count, or say there are no ratings, never zero stars', (tester) async {
      phone(tester, const Size(390, 1600));
      final server = Reviews()
        ..products = [
          {...item(1, 'Rated bowl'), 'rating': ratingJson(average: 4.3, count: 12)},
          {...item(2, 'New bowl'), 'rating': ratingJson()},
          {...item(3, 'One review'), 'rating': ratingJson(average: 5, count: 1)},
        ];
      final session = await customerSession(server);
      await pumpApp(tester, session);
      await tester.tap(find.text('Search products, shops, materials').first);
      await tester.pumpAndSettle();
      expect(find.text(ltr('4.3')), findsOneWidget);
      expect(find.text(ltr('(12)')), findsOneWidget);
      expect(find.text(ltr('5.0')), findsOneWidget);
      expect(find.text('No ratings yet'), findsOneWidget);
      expect(find.text(ltr('0.0')), findsNothing);
    });

    testWidgets('highest-rated sort and the minimum rating are sent with the other filters, order kept', (
      tester,
    ) async {
      phone(tester, const Size(390, 1800));
      final server = Reviews()
        ..products = [
          {...item(2, 'Second by rating'), 'rating': ratingJson(average: 4.0, count: 9)},
          {...item(1, 'First by rating'), 'rating': ratingJson(average: 4.9, count: 3)},
        ];
      final session = await customerSession(server);
      await pumpApp(tester, session);
      await tester.tap(find.text('Search products, shops, materials').first);
      await tester.pumpAndSettle();
      await tapText(tester, 'Top rated');
      expect(server.productQueries.last['sort'], 'rating');
      // the server's order is kept: no local sorting of a paginated result
      final second = tester.getTopLeft(find.text('Second by rating')),
          first = tester.getTopLeft(find.text('First by rating'));
      expect(second.dy < first.dy || (second.dy == first.dy && second.dx < first.dx), isTrue);
      await tapText(tester, 'Filters');
      await tapText(tester, tn(T.filterRatingUp, 4));
      await tapText(tester, 'Show results');
      final last = server.productQueries.last;
      expect((last['sort'], last['min_rating'], last.containsKey('page')), ('rating', '4', false));
      expect(find.text(tn(T.filterRatingUp, 4)), findsWidgets); // the applied chip
      await tester.enterText(find.byType(TextField).first, 'bowl');
      await tester.pump(const Duration(seconds: 1));
      await tester.pumpAndSettle();
      final searched = server.productQueries.last;
      expect((searched['search'], searched['min_rating'], searched['sort']), ('bowl', '4', 'rating'));
      await tapText(tester, 'Clear all');
      expect(server.productQueries.last.containsKey('min_rating'), isFalse);
      expect(server.productQueries.last.containsKey('sort'), isFalse);
    });

    testWidgets('the product page shows the average, the distribution and a few public reviews', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Reviews()
        ..publicList = [
          publicReview('1' * 24, 5, body: 'Wonderful <b>bowl</b>', edited: true),
          publicReview('2' * 24, 4),
          publicReview('3' * 24, 3, body: 'سوپاس بۆ دروستکەر'),
          publicReview('4' * 24, 2, body: 'Fourth'),
        ];
      final session = await customerSession(server);
      await open(tester, session, PublicProductScreen(session: session, id: 7));
      expect(find.text(ltr('3.6')), findsWidgets);
      expect(find.text(tn(T.revCountMany, 12)), findsWidgets);
      expect(find.text('Reviews'), findsOneWidget);
      expect(find.text('Verified buyer'), findsNWidgets(3)); // a preview of three
      expect(find.text('Wonderful <b>bowl</b>'), findsOneWidget); // plain text, never markup
      expect(find.text('Edited'), findsOneWidget);
      expect(find.text('Fourth'), findsNothing);
      expect(find.byType(ReviewTile), findsNWidgets(3));
      expect(find.text('See all reviews'), findsOneWidget);
      // a rating-only review has no empty text area, and nothing identifies a buyer
      expect(find.byType(ReviewText), findsNWidgets(2));
      expect(find.textContaining('Sara Ahmed'), findsNothing);
    });

    testWidgets('saved products show their rating too', (tester) async {
      phone(tester, const Size(390, 1600));
      final server = Reviews()
        ..saved = [
          {
            ...item(1, 'Saved bowl'),
            'available': true,
            'saved_at': '2026-12-01T10:00:00Z',
            'rating': ratingJson(average: 4.5, count: 4),
          },
          {...item(2, 'Saved cup'), 'available': true, 'saved_at': '2026-12-01T10:00:00Z', 'rating': ratingJson()},
        ];
      final session = await customerSession(server);
      await open(tester, session, FavoritesScreen(session: session));
      expect(find.text(ltr('4.5')), findsOneWidget);
      expect(find.text('No ratings yet'), findsOneWidget);
    });

    testWidgets("the product page reads its rating again after the Customer's review is saved", (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Reviews();
      final session = await customerSession(server);
      await open(tester, session, PublicProductScreen(session: session, id: 7));
      expect(server.productReads, 1);
      final result = await session.reviews.create(product: 7, rating: 4, body: 'Nice');
      expect(result.ok, isTrue);
      await tester.pumpAndSettle();
      expect(server.productReads, 2); // the rating is the server's answer, never adjusted on the phone
    });

    testWidgets('an unrated product says so and asks for no reviews list', (tester) async {
      phone(tester, const Size(390, 2000));
      final server = Reviews()
        ..product = productJson(rating: ratingJson(distribution: {for (var n = 1; n <= 5; n++) '$n': 0}));
      final session = await customerSession(server);
      await open(tester, session, PublicProductScreen(session: session, id: 7));
      expect(find.text('No ratings yet'), findsOneWidget);
      expect(find.text('No reviews yet'), findsOneWidget);
      expect(server.log.where((l) => l.contains('/reviews/')), isEmpty);
    });

    testWidgets('all public reviews: pages and load more', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Reviews()
        ..publicList = [for (var i = 1; i <= 4; i++) publicReview('$i' * 24, 5, body: 'Review number $i')]
        ..publicHasNext = true;
      final session = await customerSession(server);
      await open(
        tester,
        session,
        ProductReviewsScreen(
          session: session,
          productId: 7,
          productTitle: 'Blue bowl',
          rating: RatingSummary.fromJson(ratingJson(average: 3.6, count: 12, distribution: stars)),
        ),
      );
      expect(find.text('Review number 1'), findsOneWidget);
      await tapText(tester, 'Load more');
      expect(find.text('Second page'), findsOneWidget);
      expect(find.text('Load more'), findsNothing);
      expect(server.log, contains('GET /api/products/7/reviews/?page=2'));
    });

    testWidgets('a failed list offers a retry', (tester) async {
      phone(tester);
      var fails = true;
      final session = await fakeSession(
        (r) async => fails ? failure('server_error', 500) : json(page([publicReview('5' * 24, 5, body: 'Back')])),
        user: account(),
      );
      await open(
        tester,
        session,
        ProductReviewsScreen(session: session, productId: 7, productTitle: 'Blue bowl', rating: const RatingSummary()),
      );
      expect(find.text('Try again'), findsOneWidget);
      fails = false;
      await tapText(tester, 'Try again');
      expect(find.text('Back'), findsOneWidget);
    });
  });

  group('plural forms', () {
    testWidgets('English, Arabic and Kurdish count reviews in their own forms', (tester) async {
      Future<String> render(String language, int n) async {
        late String text;
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(
          MaterialApp(
            locale: Locale(language),
            supportedLocales: [for (final l in AppLanguage.values) l.locale],
            localizationsDelegates: appLocalizationsDelegates,
            home: Builder(
              builder: (context) {
                text = reviewCountText(context, n);
                return const SizedBox();
              },
            ),
          ),
        );
        await tester.pumpAndSettle();
        return text.replaceAll('\u2066', '').replaceAll('\u2069', '');
      }

      expect(await render('en', 1), '1 review');
      expect(await render('en', 2), '2 reviews');
      expect(await render('en', 12), '12 reviews');
      expect(await render('ar', 1), T.revCountOne.ar);
      expect(await render('ar', 2), T.revCountTwo.ar);
      expect(await render('ar', 5), '5 تقييمات');
      expect(await render('ar', 12), '12 تقييماً');
      expect(await render('ar', 103), '103 تقييمات');
      expect(await render('ar', 111), '111 تقييماً');
      expect(await render('ckb', 12), '12 هەڵسەنگاندن');
    });
  });

  group('the review form', () {
    Future<Session> form(
      WidgetTester tester,
      Reviews server, {
      OwnReview? existing,
      String language = 'en',
      Size size = const Size(390, 1400),
    }) async {
      phone(tester, size);
      final session = await customerSession(server, language: language);
      await open(tester, session, const Scaffold(body: SizedBox()), language: language);
      unawaited(
        Navigator.of(tester.element(find.byType(Scaffold))).push<OwnReview>(
          MaterialPageRoute(
            builder: (_) => ReviewFormScreen(session: session, product: 7, title: 'Blue bowl', existing: existing),
          ),
        ),
      );
      await tester.pumpAndSettle();
      return session;
    }

    testWidgets('a rating is required and the text is empty or 3 to 1,000 characters; nothing is sent before', (
      tester,
    ) async {
      final server = Reviews();
      await form(tester, server);
      await tapText(tester, 'Publish review');
      expect(find.text('Choose a rating from 1 to 5 stars.'), findsOneWidget);
      expect(server.log, isEmpty);
      await tester.tap(starButton(4));
      await tester.pump();
      await tester.enterText(find.byType(TextField), 'ab');
      await tapText(tester, 'Publish review');
      expect(find.text('Write at least 3 characters, or leave it empty.'), findsOneWidget);
      await tester.enterText(find.byType(TextField), 'x' * 1001);
      await tester.pump();
      await tapText(tester, 'Publish review');
      expect(find.text('Use at most 1,000 characters.'), findsOneWidget);
      expect(server.log, isEmpty);
      expect(find.text(ltr('1001 / 1000')), findsOneWidget);
    });

    testWidgets('an answer that arrives after signing out closes the form and shows nothing of the person', (
      tester,
    ) async {
      final server = Reviews()..gate = Completer<void>();
      final session = await form(tester, server);
      await tester.tap(starButton(4));
      await tester.pump();
      await tester.enterText(find.byType(TextField), 'Private words about the bowl');
      await tester.tap(find.widgetWithText(FilledButton, 'Publish review'));
      await tester.pump();
      await session.logout(); // while the request is still out
      server.gate!.complete();
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.byType(ReviewFormScreen), findsNothing);
      expect(find.text('Private words about the bowl'), findsNothing);
      expect(find.text('Thank you. Your review is published.'), findsNothing);
      expect(session.reviews.revision, greaterThan(0));
    });

    testWidgets('a rating-only review is sent without a body and closes the form', (tester) async {
      final server = Reviews();
      await form(tester, server);
      await tester.tap(starButton(5));
      await tester.pump();
      await tapText(tester, 'Publish review');
      expect(server.bodies.single, {'product': 7, 'rating': 5});
      expect(find.byType(ReviewFormScreen), findsNothing);
    });

    testWidgets('two quick taps send one request and the button is off while it is out', (tester) async {
      final server = Reviews()..gate = Completer<void>();
      await form(tester, server);
      await tester.tap(starButton(3));
      await tester.pump();
      await tester.enterText(find.byType(TextField), 'Nice bowl');
      await tester.tap(find.widgetWithText(FilledButton, 'Publish review'));
      await tester.pump();
      expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
      await tester.tap(find.byType(FilledButton), warnIfMissed: false);
      await tester.pump();
      server.gate!.complete();
      await tester.pumpAndSettle();
      expect(server.log.where((l) => l.startsWith('POST /api/reviews/')), hasLength(1));
      expect(find.text('Thank you. Your review is published.'), findsOneWidget);
    });

    testWidgets('the controlled refusals each have their own words', (tester) async {
      for (final (code, status, text) in [
        ('review_not_eligible', 403, 'You can only review a product you have received.'),
        ('review_window_closed', 409, 'The time to review this purchase has passed.'),
        ('review_exists', 409, 'You already reviewed this product. Change it in My reviews.'),
        ('throttled', 429, 'Too many tries'),
        ('permission_denied', 403, 'You don’t have permission'),
      ]) {
        final server = Reviews()
          ..onCreate = (r) => refused(
            code,
            status,
            headers: {if (code == 'throttled') 'retry-after': '30'},
            review: code == 'review_exists' ? own() : null,
          );
        await form(tester, server);
        await tester.tap(starButton(5));
        await tester.pump();
        await tapText(tester, 'Publish review');
        expect(find.textContaining(text), findsOneWidget, reason: code);
        expect(find.byType(ReviewFormScreen), findsOneWidget);
        expect(find.text('My reviews'), code == 'review_exists' ? findsOneWidget : findsNothing, reason: code);
      }
    });

    testWidgets('a lost connection is said plainly, and sending again creates one review', (tester) async {
      final server = Reviews()..onCreate = (r) => throw http.ClientException('lost');
      await form(tester, server);
      await tester.tap(starButton(4));
      await tester.pump();
      await tapText(tester, 'Publish review');
      expect(find.textContaining('could not confirm that your review was saved'), findsOneWidget);
      expect(find.text('Publish review'), findsOneWidget); // the same form, ready to send again
      server.onCreate = null;
      await tapText(tester, 'Publish review');
      expect(find.byType(ReviewFormScreen), findsNothing);
    });

    testWidgets('editing starts from the review, sends its version and says how many edits are left', (tester) async {
      final server = Reviews()..onChange = (r) => json(own(version: 2, rating: 5, body: 'Better', editsLeft: 2));
      await form(tester, server, existing: OwnReview.fromJson(own(editsLeft: 2)));
      expect(find.text('Lovely bowl'), findsOneWidget);
      expect(find.textContaining(tn(T.revEditsLeft, 2)), findsOneWidget);
      expect(find.textContaining('Saving a change uses one of your edits.'), findsOneWidget);
      expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull); // nothing changed yet
      await tester.tap(starButton(5));
      await tester.enterText(find.byType(TextField), 'Better');
      await tester.pump();
      await tapText(tester, 'Save changes');
      expect(server.bodies.single, {'expected_version': 1, 'rating': 5, 'body': 'Better'});
    });

    testWidgets("a stale version keeps the typed text, takes the server's version and waits for the person", (
      tester,
    ) async {
      var calls = 0;
      final server = Reviews()
        ..onChange = (r) {
          calls++;
          return calls == 1
              ? refused(
                  'review_changed',
                  409,
                  review: own(version: 7, rating: 2, body: 'Changed elsewhere', editsLeft: 1),
                )
              : json(own(version: 8, rating: 5, body: 'My words'));
        };
      await form(tester, server, existing: OwnReview.fromJson(own()));
      await tester.tap(starButton(5));
      await tester.enterText(find.byType(TextField), 'My words');
      await tester.pump();
      await tapText(tester, 'Save changes');
      expect(find.textContaining('changed elsewhere and was reloaded'), findsOneWidget);
      expect(find.text('My words'), findsOneWidget); // not lost
      expect(find.textContaining(tn(T.revEditsLeft, 1)), findsOneWidget); // the server's allowance
      expect(calls, 1); // never sent again by itself
      await tapText(tester, 'Save changes');
      expect(server.bodies.map((b) => b['expected_version']), [1, 7]); // the person's second save, the new version
    });

    testWidgets('a review hidden meanwhile blocks the form', (tester) async {
      final server = Reviews()
        ..onChange = (r) => refused(
          'review_hidden',
          409,
          review: own(state: 'hidden', version: 3, reason: 'Abusive'),
        );
      await form(tester, server, existing: OwnReview.fromJson(own()));
      await tester.tap(starButton(1));
      await tester.pump();
      await tapText(tester, 'Save changes');
      expect(find.text('Moderators hid this review. It cannot be changed.'), findsWidgets);
      expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
    });

    testWidgets('the stars are 48 pixel targets with spoken names', (tester) async {
      await form(tester, Reviews());
      for (var n = 1; n <= 5; n++) {
        final size = tester.getSize(starButton(n));
        expect(size.width, greaterThanOrEqualTo(48));
        expect(size.height, greaterThanOrEqualTo(48));
      }
      expect(find.byTooltip('1 star'), findsOneWidget);
      expect(find.byTooltip(tn(T.ratingStarsShort, 4)), findsOneWidget);
    });
  });

  group('My Reviews', () {
    Future<Session> mine(
      WidgetTester tester,
      Reviews server, {
      String language = 'en',
      Size size = const Size(390, 2000),
    }) async {
      phone(tester, size);
      final session = await customerSession(server, language: language);
      await open(tester, session, MyReviewsScreen(session: session), language: language);
      return session;
    }

    testWidgets('purchases to review are offered once each, and writing opens the form', (tester) async {
      final server = Reviews()..pending = [pendingJson(), pendingJson(product: 8, title: 'Red cup', visible: false)];
      await mine(tester, server);
      expect(find.text('Blue bowl'), findsOneWidget);
      expect(find.text('Red cup'), findsOneWidget);
      expect(find.text('Write a review'), findsNWidgets(2));
      expect(find.text('This product is not shown to others now'), findsOneWidget);
      await tester.tap(find.text('Write a review').first);
      await tester.pumpAndSettle();
      expect(find.byType(ReviewFormScreen), findsOneWidget);
    });

    testWidgets('an empty list says so', (tester) async {
      await mine(tester, Reviews());
      expect(find.text('Nothing to review'), findsOneWidget);
      await tapText(tester, 'Written');
      expect(find.text('You have not written a review'), findsOneWidget);
    });

    testWidgets("every state is shown as the server says, and only its actions are offered", (tester) async {
      final server = Reviews(
        mine: [
          own(c: 'a', title: 'Published bowl'),
          own(c: 'b', title: 'Withdrawn bowl', state: 'withdrawn', editsLeft: 2),
          own(c: 'c', title: 'Hidden bowl', state: 'hidden', reason: 'Abusive language'),
          own(c: 'd', title: 'Unlisted bowl', visible: false),
          own(c: 'e', title: 'Closed window', editsLeft: 0, until: null, actions: ['withdraw']),
        ],
      );
      await mine(tester, server, size: const Size(390, 4000));
      await tapText(tester, 'Written');
      expect(find.text('Published'), findsNWidgets(3));
      expect(find.text('Withdrawn'), findsOneWidget);
      expect(find.text('Hidden by moderators'), findsOneWidget);
      expect(find.textContaining('Abusive language'), findsOneWidget); // the reason is for its author
      expect(find.text('Moderators hid this review. You cannot change it.'), findsOneWidget);
      expect(find.text('This product is not shown to others now'), findsOneWidget); // published, not "withdrawn"
      expect(find.text('Publish again'), findsOneWidget); // only the withdrawn one
      expect(find.text('Edit'), findsNWidgets(2)); // not the closed window, not the hidden one
      expect(find.text('Withdraw'), findsNWidgets(3)); // including the closed window: withdrawing needs no edits
      expect(find.textContaining('Editing is closed for now'), findsOneWidget);
      expect(find.textContaining(tn(T.revEditsLeft, 3)), findsNWidgets(2));
    });

    testWidgets('withdrawing explains itself, is not called deletion and works with no edits left', (tester) async {
      final server = Reviews(
        mine: [
          own(editsLeft: 0, until: null, actions: ['withdraw']),
        ],
      )..onChange = (r) => json(own(state: 'withdrawn', version: 2, editsLeft: 0, until: null, actions: <String>[]));
      await mine(tester, server);
      await tapText(tester, 'Written');
      await tapText(tester, 'Withdraw');
      expect(find.text('Withdraw this review?'), findsOneWidget);
      expect(find.textContaining('no longer be shown to others or counted'), findsOneWidget);
      expect(find.textContaining('not deleted'), findsOneWidget);
      await tester.tap(find.widgetWithText(FilledButton, 'Withdraw'));
      await tester.pumpAndSettle();
      expect(server.log, contains('POST /api/reviews/${refOf('a')}/withdraw/ {"expected_version":1}'));
      expect(find.text('Your review was withdrawn.'), findsOneWidget);
    });

    testWidgets('cancelling the confirmation sends nothing', (tester) async {
      final server = Reviews(mine: [own()]);
      await mine(tester, server);
      await tapText(tester, 'Written');
      await tapText(tester, 'Withdraw');
      await tester.tap(find.widgetWithText(TextButton, 'Cancel'));
      await tester.pumpAndSettle();
      expect(server.log.where((l) => l.contains('withdraw')), isEmpty);
    });

    testWidgets('publishing again says it uses one edit, and a refusal is explained and the list is read again', (
      tester,
    ) async {
      final server = Reviews(mine: [own(state: 'withdrawn', editsLeft: 2)]);
      server.onChange = (r) {
        server.mine = [own(state: 'withdrawn', version: 4, editsLeft: 0, until: null, actions: <String>[])];
        return refused('edit_limit', 409, review: server.mine.single);
      };
      await mine(tester, server);
      await tapText(tester, 'Written');
      await tapText(tester, 'Publish again');
      expect(find.textContaining('uses one of your edits'), findsOneWidget);
      await tester.tap(
        find.descendant(of: find.byType(AlertDialog), matching: find.widgetWithText(FilledButton, 'Publish again')),
      );
      await tester.pumpAndSettle();
      expect(find.text('No edits are left in this period.'), findsOneWidget);
      expect(find.text('Publish again'), findsNothing); // the list read the server's new state: no action is offered
      expect(find.textContaining('Editing is closed for now'), findsOneWidget);
    });

    testWidgets('editing opens the form from the review, and a saved change refreshes the list', (tester) async {
      final server = Reviews(mine: [own(body: 'Old words')]);
      server.onChange = (r) {
        server.mine = [own(version: 2, rating: 5, body: 'New words', editsLeft: 2)];
        return json(server.mine.single);
      };
      await mine(tester, server);
      await tapText(tester, 'Written');
      await tapText(tester, 'Edit');
      expect(find.byType(ReviewFormScreen), findsOneWidget);
      expect(find.text('Old words'), findsOneWidget);
      await tester.tap(starButton(5));
      await tester.enterText(find.byType(TextField), 'New words');
      await tester.pump();
      await tapText(tester, 'Save changes');
      expect(find.byType(ReviewFormScreen), findsNothing);
      expect(find.text('New words'), findsOneWidget);
      expect(find.textContaining(tn(T.revEditsLeft, 2)), findsOneWidget);
      expect(server.log.where((l) => l == 'GET /api/reviews/mine/').length, greaterThan(1));
    });

    testWidgets('a renewal appears only when the server says so: pulling to refresh shows the new allowance', (
      tester,
    ) async {
      final server = Reviews(
        mine: [
          own(editsLeft: 0, until: null, actions: ['withdraw']),
        ],
      );
      await mine(tester, server);
      await tapText(tester, 'Written');
      expect(find.text('Edit'), findsNothing);
      expect(find.textContaining('Editing is closed for now'), findsOneWidget);
      // another purchase was delivered: the server now answers with a renewed window; the app works nothing out
      server.mine = [
        own(editsLeft: 3, until: '2099-05-01T10:00:00Z', actions: ['withdraw', 'edit']),
      ];
      await tester.drag(find.byType(SingleChildScrollView).last, const Offset(0, 400));
      await tester.pumpAndSettle();
      expect(find.text('Edit'), findsOneWidget);
      expect(find.textContaining(tn(T.revEditsLeft, 3)), findsOneWidget);
      expect(find.textContaining('Editing is closed for now'), findsNothing);
    });

    testWidgets("the server's renewed allowance is shown as sent, not worked out", (tester) async {
      final server = Reviews(mine: [own(editsLeft: 3, until: '2099-02-01T12:30:00Z')]);
      await mine(tester, server);
      await tapText(tester, 'Written');
      expect(find.textContaining(tn(T.revEditsLeft, 3)), findsOneWidget);
      expect(find.textContaining('You can edit until'), findsOneWidget);
    });
  });

  group("on the Customer's order", () {
    testWidgets('a delivered line offers a review, writing refreshes the order and the review is then shown', (
      tester,
    ) async {
      phone(tester, const Size(390, 2400));
      final server = Reviews();
      final session = await customerSession(server);
      await open(tester, session, OrderScreen(session: session, id: 7));
      expect(find.text('Write a review'), findsOneWidget);
      await tapText(tester, 'Write a review');
      await tester.tap(starButton(5));
      await tester.pump();
      await tapText(tester, 'Publish review');
      expect(find.text('Write a review'), findsNothing); // the order was read again
      expect(find.text('Your review'), findsOneWidget);
      expect(find.text('Published'), findsOneWidget);
      expect(server.log.where((l) => l == 'GET /api/orders/7/').length, 2);
    });

    testWidgets('a line the server does not offer shows no button', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Reviews()..canReviewLine = false;
      final session = await customerSession(server);
      await open(tester, session, OrderScreen(session: session, id: 7));
      expect(find.text('Write a review'), findsNothing);
      expect(find.text('Reviews'), findsNothing);
    });

    testWidgets('a withdrawn review shows its state on the order', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Reviews()..lineReview = {'ref': refOf('a'), 'rating': 4, 'state': 'withdrawn', 'version': 3};
      final session = await customerSession(server);
      await open(tester, session, OrderScreen(session: session, id: 7));
      expect(find.text('Withdrawn'), findsOneWidget);
      expect(find.text('Write a review'), findsNothing);
    });

    testWidgets("the shop's view of an order shows no review buttons", (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Reviews();
      final session = await customerSession(server);
      await open(tester, session, OrderScreen(session: session, id: 7, artisan: true));
      expect(find.text('Write a review'), findsNothing);
    });
  });

  group('accounts', () {
    testWidgets('signing out clears the store for the next account', (tester) async {
      final server = Reviews(mine: [own()]);
      final session = await customerSession(server);
      await session.reviews.create(product: 7, rating: 4, body: 'x');
      final epoch = session.reviews.epoch;
      await session.logout();
      expect(session.reviews.epoch, greaterThan(epoch));
      expect(session.user, isNull);
    });

    testWidgets('signing out while My Reviews is open leaves nothing of it on screen', (tester) async {
      phone(tester, const Size(390, 1800));
      final server = Reviews(mine: [own(title: 'Private title')]);
      final session = await customerSession(server);
      await pumpApp(tester, session);
      Navigator.of(tester.element(find.byType(NavigationBar)))
          .push<void>(MaterialPageRoute(builder: (_) => MyReviewsScreen(session: session)));
      await tester.pumpAndSettle();
      await tapText(tester, 'Written');
      expect(find.text('Private title'), findsOneWidget);
      await session.logout();
      await tester.pumpAndSettle();
      expect(find.text('Private title'), findsNothing);
      expect(find.byType(MyReviewsScreen), findsNothing);
    });

    testWidgets('My Reviews is on the profile for Customers, Artisans and Drivers, not for staff', (tester) async {
      for (final (roles, shown) in [
        (['customer'], true),
        (['customer', 'artisan'], true),
        (['customer', 'driver'], true),
        (['admin'], false),
      ]) {
        phone(tester, const Size(390, 1800));
        final server = Reviews();
        final session = await fakeSession(
          server.call,
          user: account(roles: roles, permissions: roles.contains('admin') ? ['manage_users'] : const []),
        );
        await pumpApp(tester, session);
        await tapText(tester, 'Profile');
        expect(find.text('My reviews'), shown ? findsOneWidget : findsNothing, reason: '$roles');
        await tester.pumpWidget(const SizedBox());
      }
    });
  });

  group('the three languages', () {
    for (final language in ['en', 'ckb', 'ar']) {
      testWidgets('the product page, My Reviews and the form draw in $language at a narrow width and a large text', (
        tester,
      ) async {
        final l = AppLanguage.fromCode(language);
        final rtl = language != 'en';
        phone(tester, const Size(360, 2600));
        tester.platformDispatcher.textScaleFactorTestValue = 1.6;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        final server =
            Reviews(
                mine: [
                  own(body: 'Lovely bowl with a long long long text that must wrap over several lines nicely'),
                  own(c: 'b', state: 'withdrawn'),
                  own(c: 'c', state: 'hidden', reason: 'Abusive'),
                ],
              )
              ..pending = [pendingJson()]
              ..publicList = [
                publicReview('1' * 24, 5, body: 'Wonderful, بەرهەمێکی جوانە ✿'),
                publicReview('2' * 24, 3),
              ];
        final session = await customerSession(server, language: language);
        await open(tester, session, PublicProductScreen(session: session, id: 7), language: language);
        expect(tester.takeException(), isNull);
        expect(find.text(T.revVerified.text(l)), findsWidgets);
        expect(find.text(T.revTitle.text(l)), findsWidgets);
        expect(
          Directionality.of(tester.element(find.text(T.revVerified.text(l)).first)),
          rtl ? TextDirection.rtl : TextDirection.ltr,
        );
        await open(tester, session, MyReviewsScreen(session: session), language: language);
        await tester.tap(find.text(T.revWritten.text(l)));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.text(T.revStateHidden.text(l)), findsOneWidget);
        await open(
          tester,
          session,
          ReviewFormScreen(session: session, product: 7, title: 'Blue bowl'),
          language: language,
        );
        expect(tester.takeException(), isNull);
        expect(find.text(T.revFormNew.text(l)), findsOneWidget);
        expect(find.byTooltip(T.ratingStarsShort.text(l).replaceAll('{n}', ltr('4'))), findsOneWidget);
      });
    }

    test('a review in another script keeps its own direction', () {
      expect(contentDirection('سلام'), TextDirection.rtl);
      expect(contentDirection('Hello'), TextDirection.ltr);
      expect(contentDirection('123 ✿'), isNull);
      expect(contentDirection('1 دەستکار'), TextDirection.rtl);
    });
  });
}
