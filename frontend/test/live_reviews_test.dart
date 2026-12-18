/// Exercises the review client, models and discovery parameters against a running Django server.
///
/// Skipped unless the password of a *disposable* database's Super Admin (`root@example.test`) is supplied:
/// `flutter test test/live_reviews_test.dart --dart-define=LIVE_PASSWORD=... --dart-define=API_URL=http://127.0.0.1:8001/api`.
/// It creates accounts, places and completes orders, and reviews: never use a real database.
library;

import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/models.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'fakes.dart';

const _password = String.fromEnvironment('LIVE_PASSWORD');

int _keys = 0;

Future<(int, dynamic)> send(
  String method,
  String path, {
  String? token,
  Map<String, Object?>? body,
  String? key,
}) async {
  final request = http.Request(method, Uri.parse('$apiBaseUrl/$path'))..headers['content-type'] = 'application/json';
  if (token != null) request.headers['authorization'] = 'Bearer $token';
  if (key != null) request.headers['idempotency-key'] = key;
  if (body != null) request.body = jsonEncode(body);
  final response = await http.Response.fromStream(await request.send());
  return (response.statusCode, response.body.isEmpty ? null : jsonDecode(response.body));
}

Future<String> login(String email) async {
  final (_, body) = await send('POST', 'auth/login/', body: {'email': email, 'password': _password});
  return (body as Map<String, dynamic>)['access'] as String;
}

Future<int> deliver(String customer, String artisan, int product) async {
  expect((await send('POST', 'cart/items/', token: customer, body: {'product': product, 'quantity': 1})).$1, 200);
  final (placed, order) = await send(
    'POST',
    'orders/',
    token: customer,
    key: 'live-review-${_keys++}-${DateTime.now().microsecondsSinceEpoch}',
    body: {
      'fulfillment': 'pickup',
      'address': null,
      'payment_method': 'cod',
      'delivery_fee_iqd': 0,
      'total_iqd': 9000,
      'items': [
        {'product': product, 'quantity': 1, 'unit_price_iqd': 9000},
      ],
    },
  );
  expect(placed, 201, reason: '$order');
  final id = (order as Map<String, dynamic>)['id'] as int;
  for (final action in ['confirm', 'prepare', 'ready', 'complete']) {
    expect(
      (await send('POST', 'artisans/orders/$id/$action/', token: artisan, body: {})).$1,
      200,
      reason: action,
    );
  }
  return id;
}

void main() {
  test('the review client and models match the Django API end to end', () async {
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    String phone(int n) => '07$digits$n';

    // An approved Artisan with a shop and two products.
    final (_, reg) = await send(
      'POST',
      'auth/register/',
      body: {'email': 'lm$stamp@example.test', 'full_name': 'Maker', 'phone_number': phone(1), 'password': _password},
    );
    final artisan = (reg as Map<String, dynamic>)['access'] as String;
    final root = await login('root@example.test');
    final (_, cats) = await send('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere(
      (c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts',
    ) as Map<String, dynamic>;
    final (_, detail) = await send('GET', 'catalog/categories/${crafts['id']}/');
    final pottery =
        ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere(
              (s) => s['name'] == 'Pottery and ceramics',
            )['id']
            as int;
    await send('POST', 'artisans/application/', token: artisan, body: {});
    await send(
      'PATCH',
      'artisans/application/',
      token: artisan,
      body: {
        'business_name': 'Live shop $stamp',
        'description': 'd',
        'operates_from': 'home',
        'city': 'Erbil',
        'district': 'Ankawa',
        'public_phone': '07501234567',
        'accept_terms': true,
        'accept_public_phone': true,
        'specialties': [pottery],
      },
    );
    final (_, submitted) = await send('POST', 'artisans/application/submit/', token: artisan, body: {});
    await send(
      'POST',
      'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/',
      token: root,
      body: {
        'specialties': [
          {'subcategory': pottery, 'approved': true, 'reason': ''},
        ],
      },
    );
    await send(
      'PATCH',
      'artisans/shop/',
      token: artisan,
      body: {'offers_pickup': true, 'pickup_instructions': 'Ring twice'},
    );
    Future<int> publish(String title) async {
      final (_, product) = await send(
        'POST',
        'artisans/products/',
        token: artisan,
        body: {
          'subcategory': pottery,
          'title': title,
          'description': 'Handmade',
          'price_iqd': 9000,
          'stock_quantity': 80,
          'attributes': {'materials': 'Clay'},
        },
      );
      final id = (product as Map<String, dynamic>)['id'] as int;
      final request = http.MultipartRequest('POST', Uri.parse('$apiBaseUrl/artisans/products/$id/images/'))
        ..headers['authorization'] = 'Bearer $artisan'
        ..files.add(
          http.MultipartFile.fromBytes(
            'image',
            base64Decode(
              'iVBORw0KGgoAAAANSUhEUgAAAGAAAABgCAIAAABt+uBvAAAA1ElEQVR4nO3SMREAIBDEQMC/DXSCg4+B3fa6zO13F4MzjQiUPCgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWBgkBBoCBQECgIFAQKAgWB1uwD6F0CZKepPW8AAAAASUVORK5CYII=',
            ),
            filename: 'p.png',
          ),
        );
      expect((await http.Response.fromStream(await request.send())).statusCode, 201);
      expect((await send('POST', 'artisans/products/$id/publish/', token: artisan, body: {})).$1, 200);
      return id;
    }

    final bowl = await publish('Live bowl $stamp');
    final cup = await publish('Live cup $stamp');

    // Two Customers, each with a real client and no shared storage.
    final alice = ApiClient(store: MemoryStore());
    final bob = ApiClient(store: MemoryStore());
    await alice.register({
      'full_name': 'Alice Live',
      'email': 'alice$stamp@example.test',
      'phone_number': phone(2),
      'password': _password,
      'preferred_language': 'en',
    });
    await bob.register({
      'full_name': 'Bob Live',
      'email': 'bob$stamp@example.test',
      'phone_number': phone(3),
      'password': _password,
      'preferred_language': 'en',
    });
    final aliceToken = await login('alice$stamp@example.test');

    // Nothing bought: nothing to review and no way in.
    expect((await alice.pendingReviews()).count, 0);
    await expectLater(
      alice.createReview(product: bowl, rating: 5, body: ''),
      throwsA(
        isA<ApiError>().having((e) => e.code, 'code', 'review_not_eligible').having((e) => e.status, 'status', 403),
      ),
    );
    await expectLater(
      alice.createReview(product: bowl, rating: 6, body: ''),
      throwsA(isA<ApiError>().having((e) => e.fieldCodes['rating'], 'rating', contains('out_of_range'))),
    );

    // 1. A delivered order is open to a review, once.
    final first = await deliver(aliceToken, artisan, bowl);
    final pending = await alice.pendingReviews();
    expect((pending.count, pending.results.single.product, pending.results.single.productPublic), (1, bowl, true));
    final line = (await alice.order(first)).items.single;
    expect((line.canReview, line.review, line.reviewUntil != null), (true, null, true));

    // 2. Create it; the same request again is a replay, a different one is refused and never applied.
    final created = await alice.createReview(product: bowl, rating: 4, body: '  Lovely bowl  ');
    expect(
      (created.state, created.version, created.editsLeft, created.body, created.actions.join(',')),
      ('published', 1, 3, 'Lovely bowl', 'withdraw,edit'),
    );
    final replay = await alice.createReview(product: bowl, rating: 4, body: 'Lovely bowl');
    expect((replay.ref, replay.version), (created.ref, 1));
    await expectLater(
      alice.createReview(product: bowl, rating: 1, body: 'Changed my mind'),
      throwsA(
        isA<ApiError>()
            .having((e) => e.code, 'code', 'review_exists')
            .having((e) => OwnReview.fromJson(e.review!).ref, 'review', created.ref),
      ),
    );
    expect((await alice.order(first)).items.single.review!.ref, created.ref);
    expect((await alice.pendingReviews()).count, 0);

    // 3. Ratings and public reviews update; the public review names nobody.
    final page = await alice.publicProduct(bowl, 'en');
    expect((page.rating!.average, page.rating!.count, page.rating!.distribution![4]), (4.0, 1, 1));
    final publicList = await alice.productReviews(bowl);
    expect((publicList.count, publicList.results.single.body, publicList.results.single.rating), (1, 'Lovely bowl', 4));
    final (_, rawPublic) = await send('GET', 'products/$bowl/reviews/');
    final rawText = jsonEncode(rawPublic);
    expect(rawText.contains('Alice'), isFalse);
    expect(rawText.contains('alice$stamp'), isFalse);
    expect(((rawPublic as Map<String, dynamic>)['results'] as List<dynamic>).single.keys.toSet(), {
      'ref',
      'rating',
      'body',
      'created_on',
      'edited',
      'verified_buyer',
    });

    // 4. My Reviews, and rating discovery next to the other filters.
    final mine = await alice.myReviews();
    expect(
      (mine.count, mine.results.single.ref, mine.results.single.productTitle),
      (1, created.ref, 'Live bowl $stamp'),
    );
    final byRating = await alice.products(ProductFilters(sort: 'rating', search: '$stamp'), 'en');
    expect(byRating.results.map((p) => p.id).toList().sublist(0, 2), [bowl, cup]); // rated first, the unrated cup after
    expect(byRating.results.first.rating.average, 4.0);
    expect(byRating.results.last.rating.rated, isFalse);
    final atLeastFour = await alice.products(ProductFilters(minRating: 4, search: '$stamp'), 'en');
    expect(atLeastFour.results.map((p) => p.id), [bowl]);
    expect((await alice.products(ProductFilters(minRating: 5, search: '$stamp'), 'en')).count, 0);

    // 5. Edit with the version; a stale version is refused with the current review and never repeated.
    final edited = await alice.editReview(created.ref, 1, rating: 5, body: 'Even better');
    expect((edited.version, edited.editsLeft, edited.rating, edited.edited), (2, 2, 5, true));
    final same = await alice.editReview(created.ref, 2, rating: 5, body: 'Even better'); // identical: nothing spent
    expect((same.version, same.editsLeft), (2, 2));
    await expectLater(
      alice.editReview(created.ref, 1, rating: 1, body: 'Stale'),
      throwsA(
        isA<ApiError>()
            .having((e) => e.code, 'code', 'review_changed')
            .having((e) => OwnReview.fromJson(e.review!).version, 'version', 2),
      ),
    );

    // 6. Withdraw: the rating no longer counts; an old withdrawal is not repeated; publishing again spends an edit.
    final withdrawn = await alice.withdrawReview(created.ref, 2);
    expect((withdrawn.state, withdrawn.actions.join(','), withdrawn.publiclyVisible), ('withdrawn', 'republish', false));
    expect((await alice.publicProduct(bowl, 'en')).rating!.count, 0);
    expect((await alice.productReviews(bowl)).count, 0);
    await expectLater(
      alice.withdrawReview(created.ref, 2),
      throwsA(isA<ApiError>().having((e) => e.code, 'code', 'review_changed')),
    );
    final again = await alice.republishReview(created.ref, 3);
    expect((again.state, again.editsLeft, again.version), ('published', 1, 4));
    expect((await alice.publicProduct(bowl, 'en')).rating!.average, 5.0);

    // 7. Another delivered purchase of the product renews the window and its three edits.
    await deliver(aliceToken, artisan, bowl);
    final renewed = (await alice.myReviews()).results.single;
    expect((renewed.editsLeft, renewed.version, renewed.can('edit')), (3, 4, true));
    expect(renewed.editUntil!.isAfter(again.editUntil!), isTrue);
    expect((await alice.pendingReviews()).count, 0); // a repeat purchase is no second opportunity
    final (_, orders) = await send('GET', 'orders/', token: aliceToken);
    final lines = [
      for (final o in (orders as Map<String, dynamic>)['results'] as List<dynamic>)
        ...((o as Map<String, dynamic>)['items'] as List<dynamic>).cast<Map<String, dynamic>>(),
    ];
    expect(lines.every((l) => (l['review'] as Map<String, dynamic>?)?['ref'] == created.ref), isTrue);
    expect(lines.where((l) => l['can_review'] == true), isEmpty);

    // 8. Another account reaches nothing of it.
    await expectLater(
      bob.editReview(created.ref, 4, rating: 1, body: 'xyz'),
      throwsA(isA<ApiError>().having((e) => e.status, 'status', 404)),
    );
    await expectLater(
      bob.withdrawReview(created.ref, 4),
      throwsA(isA<ApiError>().having((e) => e.status, 'status', 404)),
    );
    expect((await bob.myReviews()).count, 0);
    expect((await bob.pendingReviews()).count, 0);

    // A guest reads the public list without signing in, and a product that is not public is simply not found.
    final guest = ApiClient(store: MemoryStore());
    expect((await guest.productReviews(bowl)).count, 1);
    await expectLater(guest.productReviews(999999999), throwsA(isA<ApiError>().having((e) => e.status, 'status', 404)));
  }, skip: _password.isEmpty ? 'needs a disposable server and LIVE_PASSWORD' : false);
}
