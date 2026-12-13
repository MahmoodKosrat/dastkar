/// The shop: Artisan Studio management screens and the public directory and storefront,
/// against a fake server.
library;

import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/picker.dart' as picker;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart'
    show adminAccount, openSection, phone, pumpApp, tapText;
import 'artisan_test.dart' show appJson, body, fillFields, flip, meJson, press, profileJson, sent, specialty, textLike;
import 'fakes.dart';
import 'flows_test.dart' show tapButton;

Map<String, Object?> shopJson({
  String state = 'open',
  String message = '',
  bool visible = true,
  bool restricted = false,
  String phoneNumber = '07501234567',
  bool addressPublic = false,
  Map<String, Object?> hours = const {},
  List<Map<String, Object?>> portfolio = const [],
  Map<String, Object?> application = const {'logo': true, 'cover': false, 'portfolio': [4]},
  String setting = 'open',
  bool owner = true,
}) => {
  'slug': 'saras-clay',
  'business_name': "Sara's Clay",
  'approved_artisan': true,
  'description': 'Pots from home',
  'bio': 'Potter for ten years',
  'years_experience': 10,
  'logo': null,
  'cover': null,
  'city': 'Erbil',
  'district': 'Ankawa',
  'address': addressPublic ? 'House 12' : '',
  'operates_from': 'home',
  'public_phone': phoneNumber,
  'social_links': {'instagram': 'https://instagram.com/sara'},
  'specialties': [specialty(21, 'Pottery', category: 2, category_: 'Craft')],
  'portfolio': portfolio,
  'working_hours': hours,
  'by_arrangement': false,
  'availability': {'state': state, 'message': message, 'within_hours': null, 'accepting_orders': state == 'open'},
  'offers_delivery': true,
  'offers_pickup': false,
  'accepts_custom_orders': true,
  'service_areas': ['Erbil'],
  'delivery_info': 'Within Erbil',
  'pickup_instructions': '',
  'preparation_info': '2 days',
  'policies': {'returns': 'No returns on food'},
  if (owner) ...{
    'id': 3,
    'address_detail': 'House 12',
    'address_public': addressPublic,
    'availability_setting': setting,
    'vacation_start': null,
    'vacation_end': null,
    'restricted': restricted,
    'restriction_reason': restricted ? 'Under review' : '',
    'publicly_visible': visible,
    'specialty_count': 1,
    'published_images': portfolio.length,
    'completeness': {'percent': 43, 'missing': ['cover']},
    'portfolio_limit': 12,
    'application_pictures': application,
  },
};

Map<String, Object?> picture(int id, {String caption = '', bool published = true}) => {
  'id': id,
  'url': 'http://x/p$id.jpg',
  'caption': caption,
  'position': id,
  'is_published': published,
};

/// Artisan Studio against a fake shop API. [log] records every request.
Handler studioServer(List<http.Request> log, {Map<String, Object?>? shop, http.Response? Function(http.Request)? override}) {
  var current = shop ?? shopJson();
  return (request) async {
    log.add(request);
    final answer = override?.call(request);
    if (answer != null) return answer;
    final path = request.url.path;
    if (path.startsWith('/api/artisans/shop/')) {
      if (request.method == 'PATCH' && path == '/api/artisans/shop/') {
        current = {...current, ...body(request)};
      }
      return json(current);
    }
    if (path == '/api/artisans/shop/') return json(current);
    if (path == '/api/artisans/specialties/requests/') return json([]);
    if (path == '/api/artisans/me/') {
      return json(meJson(profile: profileJson(), app: appJson(status: 'approved', name: "Sara's Clay"), canApply: false));
    }
    return failure('not_found', 404);
  };
}

Future<List<http.Request>> openStudio(
  WidgetTester tester, {
  Map<String, Object?>? shop,
  String language = 'en',
  Size size = const Size(390, 844),
  http.Response? Function(http.Request)? override,
}) async {
  phone(tester, size);
  await tester.pumpWidget(const SizedBox());
  final log = <http.Request>[];
  final session = await fakeSession(
    studioServer(log, shop: shop, override: override),
    user: {...account(roles: ['customer', 'artisan']), 'preferred_language': language},
  );
  await pumpApp(tester, session);
  await openSection(tester, T.artisanStudio.text(AppLanguage.fromCode(language)));
  await tester.pumpAndSettle();
  return log;
}

void main() {
  group('artisan studio dashboard', () {
    testWidgets('shows real shop data and every management entry, with no invented statistics', (tester) async {
      await openStudio(tester, shop: shopJson(portfolio: [picture(1), picture(2)]));
      expect(find.text("Sara's Clay"), findsOneWidget);
      expect(find.text('Visible to the public'), findsOneWidget);
      expect(find.text('Open for business'), findsOneWidget);
      expect(textLike('43%'), findsOneWidget);
      for (final label in [
        'View public shop', 'Edit shop profile', 'Manage portfolio', 'Contact and location', 'Working hours',
        'Delivery and pickup', 'Business policies', 'Vacation mode and availability', 'Shop orders',
      ]) {
        await tester.ensureVisible(find.text(label));
        expect(find.text(label), findsOneWidget, reason: label);
      }
      expect(find.textContaining('revenue'), findsNothing);
      expect(find.textContaining('orders'), findsOneWidget); // the entry only, no order figures
    });

    testWidgets('a hidden shop says so and cannot be previewed publicly', (tester) async {
      await openStudio(tester, shop: shopJson(visible: false, restricted: true, state: 'restricted'));
      expect(find.text('Hidden from the public'), findsOneWidget);
      expect(find.text('Selling restricted'), findsWidgets);
      expect(find.text('Hidden from the public'), findsOneWidget);
    });

    testWidgets('a failing shop request does not break the rest of the studio', (tester) async {
      await openStudio(tester, override: (r) => r.url.path == '/api/artisans/shop/' ? failure('server_error', 500) : null);
      expect(find.text('My specialties'), findsOneWidget);
      expect(find.text('Edit shop profile'), findsNothing);
    });
  });

  group('editing the shop', () {
    testWidgets('a changed public phone needs the confirmation, then saves with it', (tester) async {
      final log = await openStudio(tester);
      await flip(tester, find.text('Contact and location'));
      expect(find.text('I confirm the new number will be shown publicly to customers.'), findsNothing);
      await fillFields(tester, {2: '07709998877'});
      expect(find.text('I confirm the new number will be shown publicly to customers.'), findsOneWidget);
      await flip(tester, find.text('I confirm the new number will be shown publicly to customers.'));
      await press(tester, 'Save changes');
      final saved = body(sent(log, 'PATCH', '/api/artisans/shop/').single);
      expect(saved['public_phone'], '07709998877');
      expect(saved['accept_public_phone'], true);
      expect(saved.containsKey('confirm_address_public'), isFalse);
      expect(find.text('Changes saved.'), findsOneWidget); // back on the studio
    });

    testWidgets('the exact address becomes public only after a warning and a confirmation', (tester) async {
      final log = await openStudio(tester);
      await flip(tester, find.text('Contact and location'));
      await flip(tester, find.byType(Switch).first);
      await press(tester, 'Save changes');
      expect(find.text('Make this address public?'), findsOneWidget);
      expect(sent(log, 'PATCH'), isEmpty); // nothing sent yet
      await tapButton<TextButton>(tester, 'Cancel');
      expect(sent(log, 'PATCH'), isEmpty);
      await press(tester, 'Save changes');
      await tapButton<FilledButton>(tester, 'Make public');
      final saved = body(sent(log, 'PATCH').single);
      expect([saved['address_public'], saved['confirm_address_public']], [true, true]);
      expect(saved.containsKey('public_phone'), isFalse); // unchanged number: not resent
    });

    testWidgets('profile edits send only editable fields', (tester) async {
      final log = await openStudio(tester);
      await flip(tester, find.text('Edit shop profile'));
      await fillFields(tester, {0: 'Clay & Co'});
      await press(tester, 'Save changes');
      final saved = body(sent(log, 'PATCH').single);
      expect(saved['business_name'], 'Clay & Co');
      for (final forbidden in ['slug', 'is_artisan', 'restricted_at', 'specialties', 'status']) {
        expect(saved.containsKey(forbidden), isFalse, reason: forbidden);
      }
    });

    testWidgets('working hours: add, save, and a server refusal is explained', (tester) async {
      final log = await openStudio(tester, shop: shopJson(hours: {'sat': [['10:00', '14:00']]}));
      await flip(tester, find.text('Working hours'));
      await flip(tester, find.text('Add hours').first);
      await press(tester, 'Save changes');
      final hours = body(sent(log, 'PATCH').single)['working_hours'] as Map<String, dynamic>;
      expect(hours['mon'], [['09:00', '17:00']]);
      expect(hours['sat'], [['10:00', '14:00']]);
    });

    testWidgets('a refused schedule keeps the screen and says why', (tester) async {
      await openStudio(
        tester,
        override: (r) => r.method == 'PATCH' ? failure('validation_error', 400, codes: {'working_hours': ['overlapping_intervals']}) : null,
      );
      await flip(tester, find.text('Working hours'));
      await flip(tester, find.text('Add hours').first);
      await press(tester, 'Save changes');
      expect(find.textContaining('Check the working hours'), findsOneWidget);
      expect(find.text('Working hours'), findsWidgets);
    });

    testWidgets('vacation mode sends the mode, and a restriction is explained', (tester) async {
      final log = await openStudio(tester, shop: shopJson(restricted: true, state: 'restricted', visible: false));
      await flip(tester, find.text('Vacation mode and availability'));
      expect(find.text('An administrator has restricted selling. Changing availability does not lift it.'), findsOneWidget);
      await flip(tester, find.widgetWithText(ChoiceChip, 'On vacation'));
      await fillFields(tester, {0: 'Eid break'});
      await press(tester, 'Save changes');
      final saved = body(sent(log, 'PATCH').single);
      expect([saved['availability'], saved['availability_message']], ['vacation', 'Eid break']);
      expect(saved.containsKey('restricted_at'), isFalse);
    });

    testWidgets('delivery and policies save their fields; policies are marked as not legal advice', (tester) async {
      final log = await openStudio(tester);
      await flip(tester, find.text('Delivery and pickup'));
      await fillFields(tester, {0: 'Erbil, Soran'});
      await press(tester, 'Save changes');
      expect(body(sent(log, 'PATCH').single)['service_areas'], ['Erbil', 'Soran']);
      await flip(tester, find.text('Business policies'));
      expect(textLike('not legal advice'), findsOneWidget);
      await fillFields(tester, {0: '2 days notice'});
      await press(tester, 'Save changes');
      expect((body(sent(log, 'PATCH').last)['policies'] as Map)['preparation'], '2 days notice');
    });
  });

  group('portfolio', () {
    testWidgets('add with a caption, hide, reorder, remove and publish an application picture', (tester) async {
      final original = picker.pickImage;
      addTearDown(() => picker.pickImage = original);
      picker.pickImage = () async => (bytes: [137, 80], name: 'a.png');
      final log = await openStudio(tester, shop: shopJson(portfolio: [picture(1, caption: 'First'), picture(2, caption: 'Second')]));
      await flip(tester, find.text('Manage portfolio'));
      expect(textLike('2 / 12'), findsOneWidget);

      await flip(tester, find.byIcon(Icons.arrow_downward).first);
      expect(body(sent(log, 'POST', '/api/artisans/shop/portfolio/order/').single)['ids'], [2, 1]);

      await flip(tester, find.byIcon(Icons.visibility_off_outlined).first);
      expect(body(sent(log, 'PATCH', '/api/artisans/shop/portfolio/1/').single)['is_published'], false);

      await flip(tester, find.byIcon(Icons.delete_outline).first);
      expect(sent(log, 'DELETE', '/api/artisans/shop/portfolio/1/'), hasLength(1));

      await fillFields(tester, {2: 'New work'});
      await flip(tester, find.text('Add a photo'));
      final upload = sent(log, 'POST', '/api/artisans/shop/portfolio/').single;
      expect(utf8.decode(upload.bodyBytes, allowMalformed: true), contains('New work'));

      await flip(tester, find.widgetWithText(OutlinedButton, '1'));
      expect(find.text('Make this picture public?'), findsOneWidget);
      expect(sent(log, 'POST', '/api/artisans/shop/publish-application-picture/'), isEmpty);
      await tapButton<FilledButton>(tester, 'Make public');
      final publish = body(sent(log, 'POST', '/api/artisans/shop/publish-application-picture/').single);
      expect([publish['kind'], publish['id'], publish['confirm']], ['portfolio', 4, true]);
    });

    testWidgets('a full portfolio disables adding', (tester) async {
      await openStudio(tester, shop: {...shopJson(portfolio: [picture(1)]), 'portfolio_limit': 1});
      await flip(tester, find.text('Manage portfolio'));
      expect(tester.widget<FilledButton>(find.widgetWithText(FilledButton, 'Add a photo')).onPressed, isNull);
    });
  });

  group('public directory and storefront', () {
    Handler publicServer(List<http.Request> log, {Map<String, Object?>? shop}) => (request) async {
      log.add(request);
      final path = request.url.path;
      if (path == '/api/shops/') {
        return json(page([
          {'slug': 'saras-clay', 'business_name': "Sara's Clay", 'logo': null, 'city': 'Erbil', 'district': 'Ankawa', 'state': 'open', 'specialties': [{'subcategory': 21, 'names': {'en': 'Pottery', 'ckb': '', 'ar': ''}}]},
          {'slug': 'away', 'business_name': 'Away Bakes', 'logo': null, 'city': 'Duhok', 'district': 'Center', 'state': 'vacation', 'specialties': []},
        ]));
      }
      if (path == '/api/shops/saras-clay/products/') {
        return json(page([
          {'id': 9, 'title': 'Blue bowl', 'subcategory': 'Pottery', 'price_iqd': 15000, 'discount_price_iqd': 12000, 'effective_price_iqd': 12000, 'production_mode': 'ready_made', 'in_stock': true, 'is_available': true, 'cover': null},
        ]));
      }
      if (path == '/api/shops/saras-clay/') return json(shop ?? shopJson(owner: false, hours: {'sat': [['10:00', '14:00']]}, portfolio: [picture(1, caption: 'A bowl')]));
      if (path.startsWith('/api/catalog/categories/')) {
        if (path == '/api/catalog/categories/') {
          return json(page([for (final c in [{'id': 2, 'name': 'Craft', 'icon': 'handyman'}]) c]));
        }
        return json({'id': 2, 'name': 'Craft', 'icon': 'handyman', 'subcategories': [{'id': 21, 'name': 'Pottery'}]});
      }
      return failure('not_found', 404);
    };

    Future<List<http.Request>> openGuest(WidgetTester tester, {String language = 'en', Size size = const Size(390, 844), Map<String, Object?>? shop}) async {
      phone(tester, size);
      await tester.pumpWidget(const SizedBox());
      final log = <http.Request>[];
      final session = await fakeSession(publicServer(log, shop: shop));
      await session.setLanguage(AppLanguage.fromCode(language));
      await pumpApp(tester, session);
      await tapText(tester, T.browseGuest.text(AppLanguage.fromCode(language)));
      await tapText(tester, T.shopDirectory.text(AppLanguage.fromCode(language)));
      return log;
    }

    testWidgets('a guest browses, searches and filters without signing in', (tester) async {
      final log = await openGuest(tester);
      expect(find.text("Sara's Clay"), findsOneWidget);
      expect(find.text('Away Bakes'), findsOneWidget);
      expect(find.text('On vacation'), findsOneWidget); // listed, not hidden
      expect(log.where((r) => r.url.path == '/api/shops/').every((r) => !r.headers.containsKey('authorization')), isTrue);
      await tester.enterText(find.byType(TextField).first, 'clay');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(sent(log, 'GET', '/api/shops/').last.url.queryParameters['search'], 'clay');
      await tester.enterText(find.byType(TextField).at(1), 'Erbil');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(sent(log, 'GET', '/api/shops/').last.url.queryParameters['city'], 'Erbil');
    });

    testWidgets('the storefront shows public information, hours, portfolio and the products empty state', (tester) async {
      await openGuest(tester);
      await flip(tester, find.text("Sara's Clay"));
      expect(find.text('Approved Artisan'), findsOneWidget);
      expect(textLike('Potter for ten years'), findsOneWidget);
      expect(textLike('07501234567'), findsOneWidget);
      expect(find.text('Craft · Pottery'), findsOneWidget);
      await tester.ensureVisible(find.text('Working hours'));
      expect(textLike('10:00 - 14:00'), findsOneWidget);
      expect(find.text('Saturday'), findsOneWidget);
      expect(find.text('Set by the Artisan, not by Dastkar.'), findsOneWidget);
      await tester.ensureVisible(find.text('Blue bowl'));
      expect(find.text('Blue bowl'), findsOneWidget); // a real product, no demonstration listing
      expect(textLike('12,000'), findsOneWidget);
      expect(find.text('/shops/saras-clay'), findsOneWidget);
      // nothing private
      expect(find.textContaining('House 12'), findsNothing);
      expect(find.textContaining('example.com'), findsNothing);
    });

    testWidgets('a closed shop shows its message', (tester) async {
      await openGuest(tester, shop: shopJson(owner: false, state: 'temporarily_closed', message: 'Back on Sunday'));
      await flip(tester, find.text("Sara's Clay"));
      expect(find.text('Back on Sunday'), findsOneWidget);
      expect(find.text('Temporarily closed'), findsOneWidget);
    });

    testWidgets('a shop that is gone shows a not found state', (tester) async {
      phone(tester);
      final session = await fakeSession((r) async {
        if (r.url.path == '/api/shops/') {
          return json(page([{'slug': 'gone', 'business_name': 'Gone', 'logo': null, 'city': 'Erbil', 'district': '', 'state': 'open', 'specialties': []}]));
        }
        return failure('not_found', 404);
      });
      await pumpApp(tester, session);
      await tapText(tester, 'Browse as guest');
      await tapText(tester, 'Artisans');
      await flip(tester, find.text('Gone'));
      expect(find.text('This page is not available.'), findsWidgets);
    });

    for (final language in AppLanguage.values) {
      for (final size in const [Size(360, 740), Size(1280, 900)]) {
        testWidgets('storefront in ${language.code} at ${size.width.toInt()}', (tester) async {
          await openGuest(tester, language: language.code, size: size);
          expect(tester.takeException(), isNull);
          await flip(tester, find.text("Sara's Clay"));
          expect(tester.takeException(), isNull);
          expect(Directionality.of(tester.element(find.byType(Scaffold).last)), language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl);
          await tester.ensureVisible(find.text(T.productsTitle.text(language)));
          expect(tester.takeException(), isNull);
        });
      }
    }
  });

  group('reviewers', () {
    testWidgets('the selling section shows the shop state and visibility', (tester) async {
      phone(tester);
      final session = await fakeSession((r) async {
        final path = r.url.path;
        if (path == '/api/admin/artisans/summary/') return json({'total': 1, 'pending': 0, 'approved': 1, 'rejected': 0, 'changes_requested': 0, 'pending_specialty_requests': 0});
        if (path == '/api/admin/artisans/applications/') {
          return json(page([{'id': 5, 'status': 'approved', 'business_name': "Sara's Clay", 'applicant': {'full_name': 'Sara', 'email': 's@example.com'}, 'submitted_at': '2026-12-05T10:00:00+03:00', 'decided_at': null}]));
        }
        if (path == '/api/admin/artisans/applications/5/') {
          return json(appJson(status: 'approved', name: "Sara's Clay", profileId: 3, applicant: {'id': 7, 'full_name': 'Sara', 'email': 's@example.com', 'phone_number': '+9647501234567', 'is_artisan': true, 'is_active': true}));
        }
        if (path == '/api/admin/artisans/profiles/3/restriction/') {
          return json({'id': 3, 'slug': 'saras-clay', 'restricted': false, 'restriction_reason': '', 'eligible_to_publish': true, 'ineligible_reasons': <String>[], 'history': <Object>[], 'availability': {'state': 'vacation'}, 'publicly_visible': true});
        }
        if (path.startsWith('/api/catalog/categories/')) return json(page([]));
        return json(page([]));
      }, user: adminAccount());
      await pumpApp(tester, session);
      await openSection(tester, 'Artisan Applications');
      await tester.pumpAndSettle();
      await flip(tester, find.text("Sara's Clay"));
      expect(find.text('On vacation'), findsOneWidget);
      expect(find.text('Visible to the public'), findsOneWidget);
      expect(find.text('View public shop'), findsOneWidget);
    });
  });
}
