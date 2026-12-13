/// Phase 9 on a device or emulator, against a disposable server: the real app as the Customer (a custom
/// request from a customizable product, pictures, draft editing, submission, accepting a cash quotation
/// and paying a simulated one after a decline), as the Artisan (Artisan Studio custom requests, a
/// quotation and a new version, the custom order from new to collected), and as the Super Admin (Custom
/// requests and the linked order), with notices, account switching and private-picture isolation, in
/// the languages named by `--dart-define=LANGS=en,ckb,ar`.
///
/// With `--dart-define=REAL_PICKER=true` the first picture of each run comes from the device's own photo
/// picker (something must choose a photo there, see docs/testing-report.md); otherwise the test supplies
/// the bytes. Needs a disposable server whose Super Admin is `root@example.test`, the catalog seeded,
/// and `--dart-define=DEMO_PASSWORD=...`. It registers accounts.
library;

import 'package:dastkar/api.dart' show ApiError;
import 'package:dastkar/l10n.dart';
import 'package:dastkar/picker.dart' as picker;
import 'package:dastkar/widgets.dart' show BusyButton, PrivateImage;
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, fillAt, login, openSection, tap, until, upload;
import 'orders_emulator_test.dart' show accept, closeApp, openApp, png, settle;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _languages = String.fromEnvironment('LANGS', defaultValue: 'en');
const _realPicker = bool.fromEnvironment('REAL_PICKER');

Future<int> _quote(String artisan, int request, int seen, int price) async {
  final (status, body) = await call('POST', 'custom/shop/requests/$request/quote/', token: artisan, body: {
    'unit_price_iqd': price, 'completion_days': 7, 'terms': 'Glazed inside', 'expected_revision': seen,
  });
  expect(status, 200, reason: '$body');
  return ((body as Map<String, dynamic>)['quotes'] as List<dynamic>).first['id'] as int;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('a custom request from the form to a collected order, for every role', (tester) async {
    final bytes = (await tester.runAsync(png))!;
    final original = picker.pickImage;
    final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
    final digits = stamp.toString().padLeft(8, '0');
    final vase = 'Vase $stamp';
    final shop = 'Studio $stamp';
    final makerEmail = 'cm$stamp@example.test';

    // Data through the API: an approved Artisan whose shop takes custom requests, with a customizable product.
    final (_, reg) = await call('POST', 'auth/register/', body: {
      'email': makerEmail, 'full_name': 'Maker', 'phone_number': '07${digits}6', 'password': _password,
    });
    final artisan = (reg as Map<String, dynamic>)['access'] as String;
    final root = await login('root@example.test');
    final (_, cats) = await call('GET', 'catalog/categories/');
    final crafts = ((cats as Map<String, dynamic>)['results'] as List<dynamic>).firstWhere((c) => (c as Map<String, dynamic>)['name'] == 'Handmade Crafts') as Map<String, dynamic>;
    final (_, detail) = await call('GET', 'catalog/categories/${crafts['id']}/');
    final pottery = ((detail as Map<String, dynamic>)['subcategories'] as List<dynamic>).cast<Map<String, dynamic>>().firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int;
    await call('POST', 'artisans/application/', token: artisan, body: {});
    await call('PATCH', 'artisans/application/', token: artisan, body: {
      'business_name': shop, 'description': 'Handmade goods', 'operates_from': 'home', 'city': 'Erbil', 'district': 'Ankawa',
      'public_phone': '07501234567', 'accept_terms': true, 'accept_public_phone': true, 'specialties': [pottery],
    });
    final (_, submitted) = await call('POST', 'artisans/application/submit/', token: artisan, body: {});
    await call('POST', 'admin/artisans/applications/${(submitted as Map<String, dynamic>)['id']}/approve/', token: root, body: {
      'specialties': [
        {'subcategory': pottery, 'approved': true, 'reason': ''},
      ],
    });
    await call('PATCH', 'artisans/shop/', token: artisan, body: {
      'accepts_custom_orders': true, 'offers_delivery': true, 'offers_pickup': true, 'pickup_instructions': 'Ring twice', 'delivery_fee_iqd': 2000,
    });
    final (_, product) = await call('POST', 'artisans/products/', token: artisan, body: {
      'subcategory': pottery, 'title': vase, 'description': 'Handmade', 'price_iqd': 9000, 'stock_quantity': 5,
      'is_customizable': true, 'attributes': {'materials': 'Clay'},
    });
    final productId = (product as Map<String, dynamic>)['id'] as int;
    await upload('artisans/products/$productId/images/', artisan, bytes);
    expect((await call('POST', 'artisans/products/$productId/publish/', token: artisan, body: {})).$1, 200);
    final (_, before) = await call('GET', 'artisans/products/$productId/', token: artisan);
    final (_, myShop) = await call('GET', 'artisans/shop/', token: artisan);
    final slug = (myShop as Map<String, dynamic>)['slug'] as String;

    for (final code in _languages.split(',')) {
      final language = AppLanguage.values.firstWhere((l) => l.code == code);
      String tr(T key) => key.text(language);
      String trn(T key, Object n) => key.text(language).replaceAll('{n}', ltr('$n'));
      final tag = '$stamp$code';
      final buyerEmail = 'cb$tag@example.test';
      final (_, buyer) = await call('POST', 'auth/register/', body: {
        'email': buyerEmail, 'full_name': 'Buyer $code', 'phone_number': '07$digits${code == 'en' ? 7 : code == 'ckb' ? 8 : 9}',
        'password': _password,
      });
      final buyerToken = (buyer as Map<String, dynamic>)['access'] as String;
      await call('POST', 'addresses/', token: buyerToken, body: {
        'recipient_name': 'Dara $code', 'phone': '+9647501112222', 'city': 'Erbil', 'district': 'Ankawa', 'details': 'House 4',
      });

      // --- Customer: the form from a customizable product, pictures, editing, submission --------------
      var session = await openApp(tester, language, buyerEmail);
      await tap(tester, find.text(vase));
      await tap(tester, find.text(tr(T.crRequest)));
      await until(tester, find.text(tr(T.crSaveDraft)));
      await fillAt(tester, {1: 'Blue, with my name $code', 2: '2'});
      await tap(tester, find.text(tr(T.crSaveDraft)));
      await until(tester, find.text(tr(T.crAddPicture)));
      final real = _realPicker && code == _languages.split(',').first; // the device's own photo picker, once
      picker.pickImage = real ? original : () async => (bytes: bytes, name: 'ref.png');
      await tap(tester, find.text(tr(T.crAddPicture)));
      await until(tester, find.text(trn(T.crPictures, 1)));
      picker.pickImage = () async => (bytes: bytes, name: 'second.png');
      await tap(tester, find.text(tr(T.crAddPicture)));
      await until(tester, find.text(trn(T.crPictures, 2)));
      await tap(tester, find.byTooltip(tr(T.crRemovePicture)).first);
      await until(tester, find.text(trn(T.crPictures, 1)));
      await fillAt(tester, {2: '3'}); // an edit of the saved draft (the keyboard is closed before the next tap)
      await tap(tester, find.text(tr(T.crSaveDraft)));
      await tap(tester, find.text(tr(T.crReview)));
      await until(tester, find.text(tr(T.crSubmit)));
      await tap(tester, find.widgetWithText(BusyButton, tr(T.crSubmit)));
      await accept(tester, tr(T.crSubmit));
      await until(tester, find.text(tr(T.crSubmitted)));
      await closeApp(tester, session);
      final (_, mine) = await call('GET', 'custom/requests/', token: buyerToken);
      final request = ((mine as Map<String, dynamic>)['results'] as List<dynamic>).first as Map<String, dynamic>;
      final requestId = request['id'] as int;
      expect((request['quantity'], (request['images'] as List<dynamic>).length), (3, 1));
      final pictureUrl = ((request['images'] as List<dynamic>).first as Map<String, dynamic>)['url'] as String;

      // --- Artisan: the new request with its picture, a quotation and a new version --------------------
      session = await openApp(tester, language, makerEmail);
      await tap(tester, find.text(tr(T.artisanStudio)));
      await until(tester, find.textContaining(tr(T.csNewUpdates).split('{n}').first.trim())); // the shop's counter
      await tap(tester, find.text(tr(T.csTitle)));
      await tap(tester, find.text(vase).first);
      await until(tester, find.byType(PrivateImage));
      await settle(tester);
      expect(find.byIcon(Icons.image_outlined), findsNothing, reason: 'the shop sees the submitted picture');
      await tap(tester, find.widgetWithText(BusyButton, tr(T.csQuote)));
      await fillAt(tester, {0: '25000', 1: '10', 3: 'Glazed inside'});
      await tap(tester, find.widgetWithText(BusyButton, tr(T.csSend)));
      await accept(tester, tr(T.csSend));
      await until(tester, find.widgetWithText(BusyButton, tr(T.csRevise)));
      await tap(tester, find.widgetWithText(BusyButton, tr(T.csRevise)));
      await fillAt(tester, {0: '24000'});
      await tap(tester, find.widgetWithText(BusyButton, tr(T.csSend)));
      await accept(tester, tr(T.csSend));
      await until(tester, find.text(trn(T.crVersion, 2)));
      await closeApp(tester, session);

      // --- A stranger cannot open the picture, even in the same app process (no shared cache) --------
      final strangerEmail = 'cs$tag@example.test';
      await call('POST', 'auth/register/', body: {
        'email': strangerEmail, 'full_name': 'Stranger', 'phone_number': '07$digits${code == 'en' ? 1 : code == 'ckb' ? 2 : 3}', 'password': _password,
      });
      session = await openApp(tester, language, strangerEmail);
      Object? refused;
      await tester.runAsync(() async {
        try {
          await session.api.privateBytes(pictureUrl);
        } on ApiError catch (e) {
          refused = e.status;
        }
      });
      expect(refused, 404);
      await closeApp(tester, session);

      // --- Customer: the notice, accepting with cash and pickup ---------------------------------------
      session = await openApp(tester, language, buyerEmail);
      await tap(tester, find.textContaining(tr(T.crNewUpdates).split('{n}').first.trim()));
      await tap(tester, find.text(vase).first);
      await tap(tester, find.widgetWithText(FilledButton, tr(T.crAccept)));
      await tap(tester, find.text(tr(T.coPickup)));
      await until(tester, find.widgetWithText(BusyButton, tr(T.crAccept)));
      await tap(tester, find.widgetWithText(BusyButton, tr(T.crAccept)));
      await accept(tester, tr(T.crAccept));
      await until(tester, find.text(tr(T.ordCustom)));
      await until(tester, find.textContaining('DK-'));
      await tap(tester, find.text(tr(T.coDone)));

      // A second request, quoted through the API, accepted online: a decline, then a successful payment.
      final (_, second) = await call('POST', 'custom/requests/', token: buyerToken, body: {
        'shop': slug,
        'subcategory': pottery, 'title': 'Cups $code', 'description': 'Four cups', 'quantity': 1,
      });
      final secondId = (second as Map<String, dynamic>)['id'] as int;
      await call('POST', 'custom/requests/$secondId/submit/', token: buyerToken, body: {});
      await _quote(artisan, secondId, 0, 15000);
      await closeApp(tester, session);
      session = await openApp(tester, language, buyerEmail);
      await tap(tester, find.text(tr(T.profile)));
      await tap(tester, find.text(tr(T.crTitle)));
      await tap(tester, find.text('Cups $code'));
      await tap(tester, find.widgetWithText(FilledButton, tr(T.crAccept)));
      await tap(tester, find.text(tr(T.coPayOnline)));
      await tap(tester, find.widgetWithText(BusyButton, tr(T.crAccept)));
      await accept(tester, tr(T.crAccept));
      await until(tester, find.text(tr(T.coSimDecline)));
      await tap(tester, find.text(tr(T.coSimDecline)));
      await until(tester, find.text(tr(T.coDeclined)));
      await tap(tester, find.text(tr(T.coSimSuccess)));
      await until(tester, find.textContaining(tr(T.ordAutoConfirmedEvent)));
      expect(find.text(tr(T.ordConfirmed)), findsWidgets);
      await closeApp(tester, session);

      // --- Artisan: the cash custom order from new to collected ---------------------------------------
      session = await openApp(tester, language, makerEmail);
      await tap(tester, find.text(tr(T.artisanStudio)));
      await tap(tester, find.text(tr(T.ordShopTitle)));
      await tap(tester, find.text(tr(T.ordActive)));
      await until(tester, find.text(tr(T.ordCustom)));
      await tap(tester, find.text('Buyer $code').last);
      for (final label in [T.ordPrepare, T.ordMarkReady, T.ordCollected]) {
        await until(tester, find.widgetWithText(FilledButton, tr(label)));
        await tap(tester, find.widgetWithText(FilledButton, tr(label)));
        await accept(tester, tr(label));
      }
      await until(tester, find.text(tr(T.ordDelivered)));
      await closeApp(tester, session);

      // --- Super Admin: the request by number, read only, and its order without contact details -------
      session = await openApp(tester, language, 'root@example.test');
      await openSection(tester, tr(T.csTitle));
      await until(tester, find.byType(TextField));
      await tester.enterText(find.byType(TextField).first, 'CR-${'$requestId'.padLeft(6, '0')}');
      await tester.pump(const Duration(seconds: 1));
      await tap(tester, find.text(vase));
      await until(tester, find.textContaining(tr(T.cadReadOnly).substring(0, 8)));
      expect(find.byType(PrivateImage), findsNothing, reason: 'no reference picture for the Super Admin');
      await tap(tester, find.textContaining(tr(T.crViewOrder).split('{n}').first.trim()));
      await until(tester, find.text(tr(T.ordCustom)));
      expect(find.textContaining('+964'), findsNothing);
      expect(find.text('House 4'), findsNothing);
      await settle(tester);
      await closeApp(tester, session);

      // Physical stock never moved, and the request is ordered.
      final (_, after) = await call('GET', 'artisans/products/$productId/', token: artisan);
      expect((after as Map<String, dynamic>)['stock_quantity'], before['stock_quantity']);
      final (_, done) = await call('GET', 'custom/requests/$requestId/', token: await login(buyerEmail));
      expect((done as Map<String, dynamic>)['status'], 'ordered');
    }
    picker.pickImage = original;
    await call('POST', 'auth/logout/', token: root);
  });
}
