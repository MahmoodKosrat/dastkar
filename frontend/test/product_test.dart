/// Products and attributes: My Products, the editor, the public pages and the Super Admin's
/// screens, against a fake server.
library;

import 'package:dastkar/l10n.dart';
import 'package:dastkar/picker.dart' as picker;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart'
    show adminAccount, menu, openSection, phone, pumpApp, openStaffMenu, tapText;
import 'artisan_test.dart' show appJson, body, fillFields, flip, meJson, press, profileJson, sent, textLike;
import 'fakes.dart';
import 'flows_test.dart' show tapButton;
import 'shop_test.dart' show shopJson;

Map<String, Object?> field(String key, String type, {bool required = false, String unit = '', List<String> options = const [], num? min, num? max}) => {
  'key': key, 'type': type, 'required': required, 'unit': unit, 'min': min, 'max': max, 'max_length': null, 'scope': 'category',
  'labels': {'en': 'L $key', 'ckb': 'ک $key', 'ar': 'ع $key'}, 'help': {'en': '', 'ckb': '', 'ar': ''},
  'options': [for (final o in options) {'key': o, 'labels': {'en': 'O $o', 'ckb': 'ک $o', 'ar': 'ع $o'}}],
};

final schema = [
  field('materials', 'short_text', required: true),
  field('story', 'long_text'),
  field('weight', 'measurement', unit: 'g', min: 1, max: 500),
  field('handmade', 'boolean'),
  field('finish', 'single', options: ['glossy', 'matte']),
  field('tags', 'multiple', options: ['red', 'blue']),
];

Map<String, Object?> setupJson({bool eligible = true, List<String> reasons = const []}) => {
  'eligible': eligible,
  'reasons': reasons,
  'max_images': 10,
  'subcategories': eligible
      ? [
          {'id': 21, 'category': 2, 'names': {'en': 'Pottery', 'ckb': 'گڵ', 'ar': 'فخار'}, 'category_names': {'en': 'Craft', 'ckb': 'پیشە', 'ar': 'حرف'}, 'schema': schema},
        ]
      : <Object?>[],
};

Map<String, Object?> previewJson({String title = 'Blue bowl', String state = 'open'}) => {
  'id': 7, 'title': title, 'description': 'Hand-thrown', 'subcategory': {'id': 21, 'name': 'Pottery', 'category': 'Craft'},
  'price_iqd': 15000, 'discount_price_iqd': 12000, 'effective_price_iqd': 12000, 'production_mode': 'ready_made', 'stock_quantity': 3,
  'in_stock': true, 'prep_time': null, 'is_customizable': true, 'is_available': true,
  'images': [{'id': 1, 'url': 'http://x/a.jpg', 'is_cover': true}],
  'attributes': [{'key': 'materials', 'label': 'Materials', 'type': 'short_text', 'unit': '', 'value': 'Clay'}, {'key': 'weight', 'label': 'Weight', 'type': 'measurement', 'unit': 'g', 'value': 250}, {'key': 'handmade', 'label': 'Handmade', 'type': 'boolean', 'unit': '', 'value': true}],
  'shop': {'slug': 'saras-clay', 'business_name': "Sara's Clay", 'city': 'Erbil', 'district': 'Ankawa', 'offers_delivery': true, 'offers_pickup': false, 'availability': {'state': state, 'message': ''}},
};

Map<String, Object?> productJson({
  int id = 7,
  String status = 'draft',
  String title = 'Blue bowl',
  bool visible = false,
  Map<String, String> issues = const {},
  String removedReason = '',
  List<Map<String, Object?>> images = const [],
  Map<String, Object?> attributes = const {},
  int? price = 15000,
  int? discount,
  String mode = 'ready_made',
}) => {
  'id': id, 'status': status, 'title': title, 'description': 'Hand-thrown',
  'subcategory': {'id': 21, 'category': 2, 'names': {'en': 'Pottery', 'ckb': 'گڵ', 'ar': 'فخار'}, 'category_names': {'en': 'Craft', 'ckb': 'پیشە', 'ar': 'حرف'}},
  'price_iqd': price, 'discount_price_iqd': discount, 'effective_price_iqd': discount ?? price,
  'production_mode': mode, 'stock_quantity': mode == 'ready_made' ? 3 : null, 'prep_time': mode == 'ready_made' ? null : {'value': 2, 'unit': 'days'},
  'in_stock': true, 'is_customizable': false, 'is_available': true, 'cover': images.isEmpty ? null : images.first['url'],
  'publicly_visible': visible, 'issues': issues, 'removed_reason': removedReason, 'updated_at': '2026-12-05T10:00:00+03:00',
  'images': images, 'attributes': attributes, 'schema': schema, 'preview': previewJson(title: title),
  'published_at': null,
};

Map<String, Object?> image(int id, {bool cover = false}) => {'id': id, 'url': 'http://x/i$id.jpg', 'is_cover': cover, 'position': id};

/// Artisan Studio with the product endpoints. [log] records every request.
Handler productServer(List<http.Request> log, {List<Map<String, Object?>>? products, Map<String, Object?>? setup, http.Response? Function(http.Request)? override}) {
  final list = products ?? [productJson(id: 7, status: 'published', visible: true, images: [image(1, cover: true)])];
  return (request) async {
    log.add(request);
    final answer = override?.call(request);
    if (answer != null) return answer;
    final path = request.url.path;
    Map<String, Object?> find(int id) => list.firstWhere((p) => p['id'] == id);
    if (path == '/api/artisans/products/schema/') return json(setup ?? setupJson());
    if (path == '/api/artisans/products/') {
      if (request.method == 'POST') {
        final made = productJson(id: 50, title: '', price: null, status: 'draft');
        list.add(made);
        return json(made, 201);
      }
      final status = request.url.queryParameters['status'];
      return json(page([for (final p in list) if (status == null || p['status'] == status) p]));
    }
    final one = RegExp(r'^/api/artisans/products/(\d+)/$').firstMatch(path);
    if (one != null) {
      final p = find(int.parse(one.group(1)!));
      if (request.method == 'PATCH') {
        for (final e in body(request).entries) {
          if (e.key == 'subcategory') continue; // the answer keeps its nested subcategory
          if (e.key == 'attributes') {
            p['attributes'] = {...(p['attributes'] as Map<String, Object?>), for (final a in (e.value as Map<String, dynamic>).entries) if (a.value != null) a.key: a.value};
          } else {
            p[e.key] = e.value;
          }
        }
      }
      return json(p);
    }
    final act = RegExp(r'^/api/artisans/products/(\d+)/(publish|hide|archive|duplicate)/$').firstMatch(path);
    if (act != null) {
      final p = find(int.parse(act.group(1)!));
      p['status'] = {'publish': 'published', 'hide': 'hidden', 'archive': 'archived', 'duplicate': 'draft'}[act.group(2)]!;
      return json(p, act.group(2) == 'duplicate' ? 201 : 200);
    }
    if (path.endsWith('/images/')) {
      final p = find(int.parse(RegExp(r'/products/(\d+)/').firstMatch(path)!.group(1)!));
      (p['images'] as List<Object?>).add(image(((p['images'] as List<Object?>).length) + 1, cover: (p['images'] as List<Object?>).isEmpty));
      return json(p, 201);
    }
    if (path.contains('/images/')) return json(find(int.parse(RegExp(r'/products/(\d+)/').firstMatch(path)!.group(1)!)));
    if (path == '/api/artisans/me/') return json(meJson(profile: profileJson(), app: appJson(status: 'approved', name: "Sara's Clay"), canApply: false));
    if (path == '/api/artisans/shop/') return json(shopJson());
    if (path == '/api/artisans/specialties/requests/') return json([]);
    return failure('not_found', 404);
  };
}

Future<List<http.Request>> openProducts(
  WidgetTester tester, {
  List<Map<String, Object?>>? products,
  Map<String, Object?>? setup,
  String language = 'en',
  Size size = const Size(390, 844),
  http.Response? Function(http.Request)? override,
}) async {
  phone(tester, size);
  await tester.pumpWidget(const SizedBox());
  final log = <http.Request>[];
  final session = await fakeSession(
    productServer(log, products: products, setup: setup, override: override),
    user: {...account(roles: ['customer', 'artisan']), 'preferred_language': language},
  );
  await pumpApp(tester, session);
  await openSection(tester, T.artisanStudio.text(AppLanguage.fromCode(language)));
  await tester.pumpAndSettle();
  await flip(tester, find.text(T.myProducts.text(AppLanguage.fromCode(language))));
  return log;
}

Future<void> openEditor(WidgetTester tester, List<http.Request> log) async {
  await flip(tester, find.text('Add product'));
}

void main() {
  group('My Products', () {
    testWidgets('lists real products with their state, price and visibility', (tester) async {
      await openProducts(tester, products: [
        productJson(id: 7, status: 'published', visible: true, discount: 12000, images: [image(1, cover: true)]),
        productJson(id: 8, status: 'draft', title: 'Draft cup', price: null),
        productJson(id: 9, status: 'published', title: 'Old mug', visible: false, issues: {'attributes.materials': 'required'}),
        productJson(id: 10, status: 'removed', title: 'Bad item', removedReason: 'Not handmade'),
      ]);
      expect(find.text('Blue bowl'), findsOneWidget);
      expect(textLike('12,000'), findsOneWidget);
      expect(find.text('Visible to customers'), findsOneWidget);
      expect(find.text('Published'), findsWidgets);
      expect(find.text('Needs an update to stay valid'), findsOneWidget);
      expect(find.text('Removed by administrator'), findsWidgets);
      expect(find.text('Craft · Pottery'), findsWidgets);
    });

    testWidgets('filters ask the server and an empty state is shown', (tester) async {
      final log = await openProducts(tester, products: []);
      expect(find.text('You have no products yet.'), findsOneWidget);
      await flip(tester, find.widgetWithText(ChoiceChip, 'Hidden'));
      expect(sent(log, 'GET', '/api/artisans/products/').last.url.queryParameters['status'], 'hidden');
      expect(find.text('No products in this state.'), findsOneWidget);
    });

    testWidgets('a product page offers only the actions its state allows, each after a confirmation', (tester) async {
      final log = await openProducts(tester);
      await flip(tester, find.text('Blue bowl'));
      expect(find.text('Hide'), findsOneWidget);
      expect(find.text('Publish again'), findsNothing);
      expect(find.text('This is how customers will see it.'), findsOneWidget);
      await flip(tester, find.widgetWithText(OutlinedButton, 'Hide'));
      expect(find.text('Hide this product?'), findsOneWidget);
      expect(sent(log, 'POST', '/api/artisans/products/7/hide/'), isEmpty);
      await tapButton<FilledButton>(tester, 'Hide');
      expect(sent(log, 'POST', '/api/artisans/products/7/hide/'), hasLength(1));
      expect(find.text('Product hidden.'), findsOneWidget);
      expect(find.widgetWithText(FilledButton, 'Publish again'), findsOneWidget);
    });

    testWidgets('a removed product shows the reason and no way back', (tester) async {
      await openProducts(tester, products: [productJson(id: 10, status: 'removed', title: 'Bad item', removedReason: 'Not handmade')]);
      await flip(tester, find.text('Bad item'));
      expect(textLike('Not handmade'), findsOneWidget);
      for (final label in ['Publish', 'Publish again', 'Hide', 'Archive', 'Duplicate', 'Edit product']) {
        expect(find.widgetWithText(OutlinedButton, label), findsNothing, reason: label);
        expect(find.widgetWithText(FilledButton, label), findsNothing, reason: label);
      }
    });

    testWidgets('duplicating asks first and reports success only after the server answers', (tester) async {
      final log = await openProducts(tester);
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Duplicate'));
      expect(find.textContaining('Pictures are not copied'), findsOneWidget);
      await tapButton<FilledButton>(tester, 'Duplicate');
      expect(sent(log, 'POST', '/api/artisans/products/7/duplicate/'), hasLength(1));
      expect(find.text('A new draft was created.'), findsOneWidget);
    });

    testWidgets('a refused publish shows what is missing and not a success', (tester) async {
      await openProducts(
        tester,
        products: [productJson(id: 8, status: 'draft')],
        override: (r) => r.url.path.endsWith('/publish/') ? failure('validation_error', 400, codes: {'images': ['required'], 'attributes.materials': ['required']}) : null,
      );
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(FilledButton, 'Publish'));
      await tapButton<FilledButton>(tester, 'Publish');
      expect(find.text('Product published.'), findsNothing);
      expect(textLike('This product is not complete or valid yet'), findsOneWidget);
      expect(textLike('At least one picture'), findsOneWidget);
      expect(textLike('L materials'), findsOneWidget);
    });
  });

  group('the editor', () {
    testWidgets('only eligible specialties are offered, and none shows guidance', (tester) async {
      final log = await openProducts(tester);
      await openEditor(tester, log);
      expect(find.text('Craft · Pottery'), findsOneWidget);
      expect(find.text('Food · Cakes'), findsNothing);
      await openProducts(tester, setup: setupJson(eligible: false, reasons: ['selling_restricted']));
      await flip(tester, find.text('Add product'));
      expect(textLike('You have no approved specialty'), findsOneWidget);
      expect(find.text('Selling is restricted on your account.'), findsOneWidget);
    });

    testWidgets('creates the draft on the first Continue and saves each step', (tester) async {
      final log = await openProducts(tester, products: []);
      await openEditor(tester, log);
      await press(tester, 'Continue'); // nothing chosen
      expect(sent(log, 'POST', '/api/artisans/products/'), isEmpty);
      await flip(tester, find.text('Craft · Pottery'));
      await press(tester, 'Continue');
      expect(body(sent(log, 'POST', '/api/artisans/products/').single), {'subcategory': 21});
      await fillFields(tester, {0: 'Blue bowl', 1: 'Hand-thrown'});
      await press(tester, 'Continue');
      expect(body(sent(log, 'PATCH', '/api/artisans/products/50/').first), {'title': 'Blue bowl', 'description': 'Hand-thrown'});
      expect(textLike('Step 3 / 6'), findsOneWidget);
    });

    testWidgets('pictures: add, cover, order and remove go to the server', (tester) async {
      final original = picker.pickImage;
      addTearDown(() => picker.pickImage = original);
      picker.pickImage = () async => (bytes: [137, 80], name: 'a.png');
      final log = await openProducts(tester, products: [productJson(id: 8, status: 'draft', images: [image(1, cover: true), image(2)])]);
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Edit product'));
      for (var i = 0; i < 2; i++) {
        await press(tester, 'Continue');
      }
      expect(textLike('Add up to 10 pictures'), findsOneWidget);
      await flip(tester, find.text('Make cover'));
      expect(sent(log, 'POST', '/api/artisans/products/8/images/2/cover/'), hasLength(1));
      await flip(tester, find.byIcon(Icons.arrow_downward).first);
      expect(body(sent(log, 'POST', '/api/artisans/products/8/images/order/').single)['ids'], [2, 1]);
      await flip(tester, find.byIcon(Icons.delete_outline).first);
      expect(sent(log, 'DELETE', '/api/artisans/products/8/images/1/'), hasLength(1));
      await flip(tester, find.text('Add a picture'));
      expect(sent(log, 'POST', '/api/artisans/products/8/images/'), hasLength(1));
    });

    testWidgets('price, stock and made-to-order fields are sent as whole numbers, server messages explained', (tester) async {
      final log = await openProducts(
        tester,
        products: [productJson(id: 8, status: 'draft', images: [image(1, cover: true)])],
        override: (r) => r.method == 'PATCH' && r.body.contains('discount_price_iqd') && r.body.contains('"production_mode":"ready_made"') && r.body.contains('20000')
            ? failure('validation_error', 400, codes: {'discount_price_iqd': ['discount_not_lower']})
            : null,
      );
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Edit product'));
      for (var i = 0; i < 3; i++) {
        await press(tester, 'Continue');
      }
      expect(textLike('Step 4 / 6'), findsOneWidget);
      await fillFields(tester, {1: '20000'});
      await press(tester, 'Continue');
      expect(textLike('The discounted price must be lower'), findsWidgets);
      expect(find.text(T.saveFailedKeep.en), findsOneWidget); // a refusal: it was certainly not saved
      expect(textLike('Step 4 / 6'), findsOneWidget); // stays, with what was typed
      await fillFields(tester, {1: ''});
      await flip(tester, find.widgetWithText(ChoiceChip, 'Made to order'));
      await fillFields(tester, {2: '2'});
      await flip(tester, find.widgetWithText(ChoiceChip, 'Hours'));
      await press(tester, 'Continue');
      final saved = body(sent(log, 'PATCH', '/api/artisans/products/8/').last);
      expect([saved['production_mode'], saved['stock_quantity'], saved['prep_time_value'], saved['prep_time_unit'], saved['price_iqd']], ['made_to_order', null, 2, 'hours', 15000]);
      expect(saved['expected_stock_quantity'], 3); // switching clears stock: the server is told which figure was on screen
      expect(textLike('Step 5 / 6'), findsOneWidget);
    });

    const url = '/api/artisans/products/8/';

    /// The draft's pricing step; its fields are price, discount and stock.
    Future<void> openPricing(WidgetTester tester) async {
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Edit product'));
      for (var i = 0; i < 3; i++) {
        await press(tester, 'Continue');
      }
      expect(textLike('Step 4 / 6'), findsOneWidget);
    }

    String shown(WidgetTester tester, int at) => tester.widget<TextFormField>(find.byType(TextFormField).at(at)).controller!.text;

    Map<String, Object?> draft() => productJson(id: 8, status: 'draft', images: [image(1, cover: true)]);

    testWidgets('stock is sent only when it was edited, with the figure that filled the field', (tester) async {
      final log = await openProducts(tester, products: [draft()]);
      await openPricing(tester);
      await press(tester, 'Continue'); // nothing edited
      expect(body(sent(log, 'PATCH', url).last).keys, isNot(contains('stock_quantity')));
      expect(body(sent(log, 'PATCH', url).last).keys, isNot(contains('expected_stock_quantity')));

      await press(tester, 'Back');
      await fillFields(tester, {2: '9'});
      await press(tester, 'Continue');
      var last = body(sent(log, 'PATCH', url).last);
      expect([last['stock_quantity'], last['expected_stock_quantity']], [9, 3]);

      await press(tester, 'Back');
      await press(tester, 'Continue'); // saved once: not edited again
      expect(body(sent(log, 'PATCH', url).last).keys, isNot(contains('stock_quantity')));
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('Leave without saving?'), findsNothing);
    });

    testWidgets('an answer that already differs does not become the figure that was on screen', (tester) async {
      final product = draft();
      final log = await openProducts(
        tester,
        products: [product],
        override: (r) {
          if (r.method != 'PATCH' || !r.body.contains('"stock_quantity":9')) return null;
          product['stock_quantity'] = 7; // two delivered between the save and its answer
          return json(product);
        },
      );
      await openPricing(tester);
      await fillFields(tester, {2: '9'});
      await press(tester, 'Continue');
      await press(tester, 'Back');
      await press(tester, 'Continue'); // nothing edited: the field still says 9
      expect(body(sent(log, 'PATCH', url).last).keys, isNot(contains('stock_quantity')));

      await press(tester, 'Back');
      await fillFields(tester, {2: '10'});
      await press(tester, 'Continue');
      expect(body(sent(log, 'PATCH', url).last)['expected_stock_quantity'], 9);
    });

    testWidgets('a later answer does not replace the figure that was on screen', (tester) async {
      final product = draft();
      final log = await openProducts(
        tester,
        products: [product],
        override: (r) {
          if (r.method == 'PATCH' && r.body.contains('New title')) product['stock_quantity'] = 1; // delivered meanwhile
          return null;
        },
      );
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Edit product'));
      await press(tester, 'Continue');
      await fillFields(tester, {0: 'New title'});
      await press(tester, 'Continue'); // this answer carries the new stock
      await press(tester, 'Continue');
      expect(shown(tester, 2), '3');
      await fillFields(tester, {2: '8'});
      await press(tester, 'Continue');
      expect(body(sent(log, 'PATCH', url).last)['expected_stock_quantity'], 3);
    });

    testWidgets('a refused figure is replaced by the current one and not sent again by itself', (tester) async {
      final product = draft();
      final log = await openProducts(
        tester,
        products: [product],
        override: (r) {
          if (r.method != 'PATCH' || !r.body.contains('stock_quantity')) return null;
          product['stock_quantity'] = 1; // two were delivered since the editor opened
          return failure('stock_changed', 409);
        },
      );
      await openPricing(tester);
      await fillFields(tester, {0: '16000', 2: '8'});
      await press(tester, 'Continue');
      expect(textLike('Step 4 / 6'), findsOneWidget);
      expect(find.text(T.errStockChanged.en), findsOneWidget);
      expect(find.text(T.saveFailedKeep.en), findsNothing);
      expect((shown(tester, 0), shown(tester, 2)), ('16000', '1')); // the rest of what was typed stays
      expect(sent(log, 'PATCH', url).where((r) => r.body.contains('stock_quantity')), hasLength(1));

      await press(tester, 'Continue');
      final again = body(sent(log, 'PATCH', url).last);
      expect(again['price_iqd'], 16000);
      expect(again.keys, isNot(contains('stock_quantity')));
      expect(textLike('Step 5 / 6'), findsOneWidget);
    });

    testWidgets('when the current figure cannot be read, the old one is sent again and refused again', (tester) async {
      var refused = false;
      final log = await openProducts(
        tester,
        products: [draft()],
        override: (r) {
          if (r.method == 'PATCH' && r.body.contains('stock_quantity')) {
            refused = true;
            return failure('stock_changed', 409);
          }
          if (refused && r.method == 'GET' && r.url.path == url) throw http.ClientException('offline');
          return null;
        },
      );
      await openPricing(tester);
      await fillFields(tester, {2: '8'});
      await press(tester, 'Continue');
      expect(find.text(T.offline.en), findsOneWidget);
      await press(tester, 'Continue');
      final again = body(sent(log, 'PATCH', url).last);
      expect([again['stock_quantity'], again['expected_stock_quantity']], [8, 3]);
      expect(textLike('Step 4 / 6'), findsOneWidget);
    });

    Iterable<http.Request> stockSaves(List<http.Request> log) => sent(log, 'PATCH', url).where((r) => r.body.contains('stock_quantity'));

    /// The first save that carries stock gets no answer, after being [stored] or not.
    http.Response? Function(http.Request) lostOnce(Map<String, Object?> product, {required bool stored}) {
      var lose = true;
      return (r) {
        if (!lose || r.method != 'PATCH' || !r.body.contains('stock_quantity')) return null;
        lose = false;
        if (stored) {
          product['stock_quantity'] = body(r)['stock_quantity'];
          product['updated_at'] = '2026-12-25T09:00:00+03:00';
        }
        throw http.ClientException('lost');
      };
    }

    Future<void> sendSeven(WidgetTester tester) async {
      await openPricing(tester);
      await fillFields(tester, {2: '7'});
      await press(tester, 'Continue');
    }

    testWidgets('a save that got no answer is not called failed, and nothing is sent again by itself', (tester) async {
      final product = draft();
      final log = await openProducts(tester, products: [product], override: lostOnce(product, stored: true));
      await sendSeven(tester);
      expect(find.text(T.saveUnconfirmed.en), findsOneWidget);
      expect(find.text(T.saveFailedKeep.en), findsNothing);
      expect(shown(tester, 2), '7');
      await tester.pump(const Duration(minutes: 1));
      expect(stockSaves(log), hasLength(1));

      await press(tester, 'Continue'); // reads first: the save had landed
      expect(find.text(T.errStockMaybeSaved.en), findsOneWidget);
      expect(find.text(T.errStockChanged.en), findsNothing);
      expect(textLike('Step 4 / 6'), findsOneWidget);
      expect(stockSaves(log), hasLength(1));

      await press(tester, 'Continue');
      expect(body(sent(log, 'PATCH', url).last).keys, isNot(contains('stock_quantity')));
      expect(textLike('Step 5 / 6'), findsOneWidget);
    });

    testWidgets('a lost save is not sent again even when the stock reads as it did before', (tester) async {
      final product = draft(); // 3 in stock
      final log = await openProducts(tester, products: [product], override: lostOnce(product, stored: true));
      await sendSeven(tester);
      product['stock_quantity'] = 3; // four delivered since: the same number, not the same stock
      await press(tester, 'Continue');
      expect(stockSaves(log), hasLength(1));
      expect(shown(tester, 2), '3');
      expect(find.text(T.errStockMaybeSaved.en), findsOneWidget);
    });

    testWidgets('a save that never landed goes again only on the next press, with the same pair', (tester) async {
      final product = draft();
      final log = await openProducts(tester, products: [product], override: lostOnce(product, stored: false));
      await sendSeven(tester);
      expect(stockSaves(log), hasLength(1));
      await press(tester, 'Continue');
      final again = body(sent(log, 'PATCH', url).last);
      expect([again['stock_quantity'], again['expected_stock_quantity']], [7, 3]);
      expect(textLike('Step 5 / 6'), findsOneWidget);
    });

    testWidgets('nothing is sent while the product cannot be read after a lost answer', (tester) async {
      var offline = false;
      final log = await openProducts(
        tester,
        products: [draft()],
        override: (r) {
          if (r.method == 'PATCH' && r.body.contains('stock_quantity')) {
            offline = true;
            throw http.ClientException('lost');
          }
          if (offline && r.method == 'GET' && r.url.path == url) throw http.ClientException('offline');
          return null;
        },
      );
      await sendSeven(tester);
      await press(tester, 'Continue');
      expect(stockSaves(log), hasLength(1));
      expect(find.text(T.saveUnconfirmed.en), findsOneWidget);
      expect(find.text(T.offline.en), findsOneWidget);
      expect(shown(tester, 2), '7');
      expect(textLike('Step 4 / 6'), findsOneWidget);
    });

    testWidgets('a refusal that follows a lost answer does not claim nothing was saved', (tester) async {
      var tries = 0;
      final product = draft();
      await openProducts(
        tester,
        products: [product],
        override: (r) {
          if (r.method != 'PATCH' || !r.body.contains('stock_quantity')) return null;
          if (++tries == 1) throw http.ClientException('lost');
          product['stock_quantity'] = 7; // the first one was still on its way and has landed now
          return failure('stock_changed', 409);
        },
      );
      await sendSeven(tester);
      await press(tester, 'Continue');
      expect(find.text(T.errStockMaybeSaved.en), findsOneWidget);
      expect(find.text(T.errStockChanged.en), findsNothing);
      expect(shown(tester, 2), '7');
    });

    testWidgets('after a lost answer the step is not left unread, even with the old number typed back', (tester) async {
      final product = draft();
      final log = await openProducts(tester, products: [product], override: lostOnce(product, stored: true));
      await sendSeven(tester);
      await fillFields(tester, {2: '3'});
      await press(tester, 'Back');
      expect(textLike('Step 4 / 6'), findsOneWidget);
      expect(find.text(T.errStockMaybeSaved.en), findsOneWidget);
      expect(shown(tester, 2), '7');
      expect(stockSaves(log), hasLength(1));
    });

    testWidgets('after a lost answer leaving the editor asks first', (tester) async {
      final product = draft();
      await openProducts(tester, products: [product], override: lostOnce(product, stored: true));
      await sendSeven(tester);
      await fillFields(tester, {2: '3'});
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('Leave without saving?'), findsOneWidget);
    });

    testWidgets('attribute fields come from the server schema, whatever the category', (tester) async {
      final log = await openProducts(tester, products: [productJson(id: 8, status: 'draft', images: [image(1, cover: true)], attributes: {'materials': 'Clay'})]);
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Edit product'));
      for (var i = 0; i < 4; i++) {
        await press(tester, 'Continue');
      }
      expect(textLike('Step 5 / 6'), findsOneWidget);
      expect(find.text('L materials *'), findsOneWidget); // required is marked
      expect(find.text('Clay'), findsOneWidget); // the stored value
      expect(find.text('L story'), findsOneWidget);
      expect(find.text('L weight'), findsOneWidget);
      expect(find.byType(Switch), findsOneWidget);
      expect(find.text('L finish'), findsOneWidget);
      expect(find.text('O red'), findsOneWidget);
      await fillFields(tester, {0: 'Glazed clay', 2: '250'});
      await flip(tester, find.byType(Switch));
      await flip(tester, find.text('O red'));
      await flip(tester, find.text('O blue'));
      await press(tester, 'Continue');
      final attrs = body(sent(log, 'PATCH', '/api/artisans/products/8/').last)['attributes'] as Map<String, dynamic>;
      expect([attrs['materials'], attrs['weight'], attrs['handmade'], attrs['tags'], attrs['story']], ['Glazed clay', 250, true, ['red', 'blue'], null]);
    });

    testWidgets('leaving with unsaved typing asks first; a failed save keeps what was typed', (tester) async {
      final log = await openProducts(
        tester,
        products: [productJson(id: 8, status: 'draft')],
        override: (r) => r.method == 'PATCH' && r.body.contains('Precious') ? failure('server_error', 500) : null,
      );
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Edit product'));
      await press(tester, 'Continue');
      await fillFields(tester, {0: 'Precious title'});
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('Leave without saving?'), findsOneWidget);
      await tester.tap(find.text('Save draft and leave'));
      await tester.pumpAndSettle();
      expect(find.text(T.saveUnconfirmed.en), findsOneWidget); // a server fault may follow the save
      expect(find.text('Precious title'), findsOneWidget);
      expect(sent(log, 'PATCH'), isNotEmpty);
    });

    testWidgets('publishing asks first and succeeds only when the server confirms', (tester) async {
      final log = await openProducts(tester, products: [productJson(id: 8, status: 'draft', images: [image(1, cover: true)], attributes: {'materials': 'Clay'})]);
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Edit product'));
      for (var i = 0; i < 5; i++) {
        await press(tester, 'Continue');
      }
      expect(textLike('Step 6 / 6'), findsOneWidget);
      await flip(tester, find.widgetWithText(FilledButton, 'Publish'));
      expect(find.text('Publish this product?'), findsOneWidget);
      expect(sent(log, 'POST', '/api/artisans/products/8/publish/'), isEmpty);
      await tapButton<FilledButton>(tester, 'Publish');
      expect(sent(log, 'POST', '/api/artisans/products/8/publish/'), hasLength(1));
      expect(find.text('Product published.'), findsOneWidget);
    });
  });

  group('public pages', () {
    Handler publicServer(List<http.Request> log, {Map<String, Object?>? product}) => (request) async {
      log.add(request);
      final path = request.url.path;
      if (path == '/api/shops/saras-clay/') return json(shopJson(owner: false));
      if (path == '/api/shops/saras-clay/products/') {
        return json(page([
          {'id': 7, 'title': 'Blue bowl', 'subcategory': 'Pottery', 'price_iqd': 15000, 'discount_price_iqd': 12000, 'effective_price_iqd': 12000, 'production_mode': 'ready_made', 'in_stock': false, 'is_available': true, 'cover': null},
          {'id': 8, 'title': 'Away mug', 'subcategory': 'Pottery', 'price_iqd': 9000, 'discount_price_iqd': null, 'effective_price_iqd': 9000, 'production_mode': 'ready_made', 'in_stock': true, 'is_available': false, 'cover': null},
        ]));
      }
      if (path == '/api/products/7/') return json(product ?? previewJson());
      if (path.startsWith('/api/catalog/')) return json(page([]));
      return failure('not_found', 404);
    };

    testWidgets('a guest sees the shop products and opens one', (tester) async {
      // the directory needs its list
      phone(tester);
      final log = <http.Request>[];
      final server = publicServer(log);
      final session = await fakeSession((r) async {
        if (r.url.path == '/api/shops/') {
          return json(page([{'slug': 'saras-clay', 'business_name': "Sara's Clay", 'logo': null, 'city': 'Erbil', 'district': 'Ankawa', 'state': 'open', 'specialties': []}]));
        }
        return server(r);
      });
      await pumpApp(tester, session);
      await tapText(tester, 'Browse as guest');
      await tapText(tester, 'Artisans');
      await flip(tester, find.text("Sara's Clay"));
      await tester.ensureVisible(find.text('Blue bowl'));
      expect(find.text('Out of stock'), findsOneWidget);
      expect(find.text('Temporarily unavailable'), findsOneWidget);
      expect(log.where((r) => r.url.path.contains('/products/')).every((r) => !r.headers.containsKey('authorization')), isTrue);
      await flip(tester, find.text('Blue bowl'));
      expect(find.text('Blue bowl'), findsWidgets);
      expect(textLike('12,000'), findsWidgets);
      expect(textLike('15,000'), findsWidgets); // the regular price beside the discount
      expect(find.text('Craft · Pottery'), findsOneWidget);
      expect(find.text('In stock'), findsOneWidget);
      expect(find.text('Customization available'), findsOneWidget);
      await tester.ensureVisible(find.text('Materials'));
      expect(find.text('Clay'), findsOneWidget);
      expect(textLike('250 g'), findsOneWidget);
      expect(find.text('Yes'), findsOneWidget); // a boolean attribute
      await flip(tester, find.text('Open the shop'));
      expect(find.text("Sara's Clay"), findsWidgets);
      expect(find.textContaining('House 12'), findsNothing);
    });

  });

  group('availability is not visibility', () {
    testWidgets('an unavailable, out-of-stock product in a closed shop is still shown, with each state said', (tester) async {
      phone(tester);
      final session = await fakeSession((r) async {
        final path = r.url.path;
        if (path == '/api/shops/') {
          return json(page([{'slug': 'saras-clay', 'business_name': "Sara's Clay", 'logo': null, 'city': 'Erbil', 'district': 'Ankawa', 'state': 'temporarily_closed', 'specialties': []}]));
        }
        if (path == '/api/shops/saras-clay/') return json(shopJson(owner: false, state: 'temporarily_closed', message: 'Back Sunday'));
        if (path == '/api/shops/saras-clay/products/') {
          return json(page([{'id': 7, 'title': 'Blue bowl', 'subcategory': 'Pottery', 'price_iqd': 15000, 'discount_price_iqd': null, 'effective_price_iqd': 15000, 'production_mode': 'ready_made', 'in_stock': false, 'is_available': false, 'cover': null}]));
        }
        if (path == '/api/products/7/') {
          return json({...previewJson(state: 'temporarily_closed'), 'is_available': false, 'in_stock': false, 'stock_quantity': 0});
        }
        return failure('not_found', 404);
      });
      await pumpApp(tester, session);
      await tapText(tester, 'Browse as guest');
      await tapText(tester, 'Artisans');
      await flip(tester, find.text("Sara's Clay"));
      await tester.ensureVisible(find.text('Blue bowl'));
      expect(find.text('Temporarily unavailable'), findsOneWidget); // listed, not hidden
      await flip(tester, find.text('Blue bowl'));
      expect(find.text('Temporarily unavailable'), findsOneWidget);
      expect(find.text('Temporarily closed'), findsOneWidget); // the shop's own state
      expect(find.text('Out of stock'), findsNothing); // unavailable takes precedence over the stock tag
      await tester.pageBack();
      await tester.pumpAndSettle();
    });
  });

  group('Super Admin', () {
    Map<String, Object?> defJson({int id = 1, String key = 'materials', String type = 'short_text', bool inUse = false, bool archived = false, bool active = true, List<Map<String, Object?>> options = const []}) => {
      'id': id, 'key': key, 'type': type, 'category': 2, 'subcategory': null, 'label_en': 'Materials', 'label_ckb': 'کەرەستە', 'label_ar': 'مواد',
      'help_en': '', 'help_ckb': '', 'help_ar': '', 'is_required': true, 'unit': '', 'min_value': null, 'max_value': null, 'max_length': null,
      'display_order': 0, 'is_active': active, 'archived': archived, 'in_use': inUse, 'options': options,
    };

    Handler server(List<http.Request> log, {Map<String, Object?>? def, http.Response? Function(http.Request)? override}) {
      var removed = false;
      return (request) async {
      log.add(request);
      final answer = override?.call(request);
      if (answer != null) return answer;
      final path = request.url.path;
      if (path == '/api/admin/catalog/attributes/') {
        if (request.method == 'POST') return json(defJson(id: 5), 201);
        return json(page([def ?? defJson()]));
      }
      if (path.startsWith('/api/admin/catalog/attributes/')) return json(def ?? defJson());
      if (path.startsWith('/api/catalog/categories/')) {
        if (path == '/api/catalog/categories/') return json(page([{'id': 2, 'name': 'Craft', 'icon': 'handyman'}]));
        return json({'id': 2, 'name': 'Craft', 'icon': 'handyman', 'subcategories': [{'id': 21, 'name': 'Pottery'}]});
      }
      if (path == '/api/admin/artisans/products/') {
        return json(page([{'id': 7, 'status': 'published', 'title': 'Blue bowl', 'shop': {'id': 3, 'slug': 's', 'business_name': "Sara's Clay"}, 'publicly_visible': true, 'effective_price_iqd': 12000}]));
      }
      if (path == '/api/admin/artisans/products/7/remove/') removed = true;
      if (path.startsWith('/api/admin/artisans/products/7/')) {
        return json({...(removed ? productJson(status: 'removed', removedReason: 'Not handmade') : productJson(status: 'published', visible: true)), 'shop': {'id': 3, 'business_name': "Sara's Clay"}});
      }
      return json(page([]));
      };
    }

    Future<List<http.Request>> open(WidgetTester tester, T section, {Map<String, Object?>? def, String language = 'en', http.Response? Function(http.Request)? override}) async {
      phone(tester);
      final log = <http.Request>[];
      final session = await fakeSession(server(log, def: def, override: override), user: {...account(id: 1, roles: ['super_admin']), 'preferred_language': language});
      await pumpApp(tester, session);
      await openSection(tester, section.text(AppLanguage.fromCode(language)));
      await tester.pumpAndSettle();
      return log;
    }

    testWidgets('only the Super Admin gets the new sections, even with every grant', (tester) async {
      phone(tester);
      final admin = await fakeSession(server([]), user: adminAccount(['manage_users', 'manage_categories', 'manage_artisans']));
      await pumpApp(tester, admin);
      await openStaffMenu(tester);
      expect(menu(tester, 'Product attributes'), findsNothing);
      expect(menu(tester, 'Products'), findsNothing);
      await tester.pumpWidget(const SizedBox());
      final root = await fakeSession(server([]), user: account(id: 1, roles: ['super_admin']));
      await pumpApp(tester, root);
      await openStaffMenu(tester);
      expect(menu(tester, 'Product attributes'), findsOneWidget);
      expect(menu(tester, 'Products'), findsOneWidget);
    });

    testWidgets('attributes: list, create with translations, in-use definitions keep their type', (tester) async {
      final log = await open(tester, T.attrTitle, def: defJson(inUse: true));
      expect(find.text('Materials  (materials)'), findsOneWidget);
      expect(find.text('In use by products'), findsOneWidget);
      await flip(tester, find.text('Materials  (materials)'));
      expect(tester.widget<ChoiceChip>(find.widgetWithText(ChoiceChip, 'Long text')).onSelected, isNull); // locked
      await tester.pageBack();
      await tester.pumpAndSettle();
      await flip(tester, find.text('Add attribute'));
      await fillFields(tester, {0: 'color', 1: 'Color', 2: 'ڕەنگ', 3: 'اللون'});
      await flip(tester, find.widgetWithText(ChoiceChip, 'Category'));
      await tester.tap(find.byType(DropdownButtonFormField<int>));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Craft').last);
      await tester.pumpAndSettle();
      await press(tester, 'Save changes');
      final created = body(sent(log, 'POST', '/api/admin/catalog/attributes/').single);
      expect([created['key'], created['type'], created['category'], created['label_ckb']], ['color', 'short_text', 2, 'ڕەنگ']);
    });

    testWidgets('archiving an attribute asks first', (tester) async {
      final log = await open(tester, T.attrTitle);
      await flip(tester, find.text('Materials  (materials)'));
      await flip(tester, find.widgetWithText(OutlinedButton, 'Archive'));
      expect(find.text('Archive this attribute?'), findsOneWidget);
      expect(sent(log, 'POST', '/api/admin/catalog/attributes/1/archive/'), isEmpty);
      await tapButton<FilledButton>(tester, 'Archive');
      expect(sent(log, 'POST', '/api/admin/catalog/attributes/1/archive/'), hasLength(1));
    });

    testWidgets('removing a product needs a reason and a confirmation', (tester) async {
      final log = await open(tester, T.adminProducts);
      await flip(tester, find.text('Blue bowl'));
      await flip(tester, find.widgetWithText(FilledButton, 'Remove from the marketplace'));
      await tester.tap(find.widgetWithText(FilledButton, 'Remove from the marketplace').last); // empty reason
      await tester.pumpAndSettle();
      expect(find.text('Write a message for the applicant.'), findsOneWidget);
      expect(sent(log, 'POST', '/api/admin/artisans/products/7/remove/'), isEmpty);
      await flip(tester, find.widgetWithText(FilledButton, 'Remove from the marketplace'));
      await tester.enterText(find.byType(TextFormField).last, 'Not handmade');
      await tester.tap(find.widgetWithText(FilledButton, 'Remove from the marketplace').last);
      await tester.pumpAndSettle();
      expect(find.text('Remove this product?'), findsOneWidget);
      expect(sent(log, 'POST', '/api/admin/artisans/products/7/remove/'), isEmpty);
      await tapButton<FilledButton>(tester, 'Remove from the marketplace');
      expect(body(sent(log, 'POST', '/api/admin/artisans/products/7/remove/').single)['reason'], 'Not handmade');
      expect(find.text('Restore as hidden'), findsOneWidget);
    });
  });

  group('languages and layout', () {
    for (final language in AppLanguage.values) {
      for (final size in const [Size(360, 740), Size(1280, 900)]) {
        testWidgets('My Products and the editor in ${language.code} at ${size.width.toInt()}', (tester) async {
          await openProducts(tester, language: language.code, size: size);
          expect(tester.takeException(), isNull);
          await flip(tester, find.text(T.addProduct.text(language)));
          expect(tester.takeException(), isNull);
          expect(Directionality.of(tester.element(find.byType(Scaffold).last)), language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl);
          await flip(tester, find.text(language == AppLanguage.en ? 'Craft · Pottery' : language == AppLanguage.ckb ? 'پیشە · گڵ' : 'حرف · فخار'));
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
        });
      }
    }
  });
}
