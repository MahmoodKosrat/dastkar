/// What the delivery device tests share: a shop with one product, a Customer with an address and
/// Drivers, all made through the API of a disposable server, and one signed-in app per account.
library;

import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show call, login, upload;
import 'orders_emulator_test.dart' show Memory, png, settle;

const password = String.fromEnvironment('DEMO_PASSWORD');
const stamp = String.fromEnvironment('STAMP');

/// A call that must succeed.
Future<Map<String, dynamic>> api(String method, String path, String token, [Map<String, Object?>? body]) async {
  final (status, answer) = await call(method, path, token: token, body: body ?? (method == 'GET' ? null : {}));
  expect(status, lessThan(300), reason: '$method $path $answer');
  return answer as Map<String, dynamic>? ?? const {};
}

typedef Person = ({String email, String token, int id, String name});

typedef Cast = ({String root, Person artisan, Person buyer, List<Person> drivers, int product, int address, int subcategory, String slug});

Future<Cast> cast(WidgetTester tester, {int drivers = 1, int stock = 5}) async {
  final bytes = (await tester.runAsync(png))!;
  final digits = stamp.padLeft(8, '0');
  Future<Person> register(String tag, String name, String last) async {
    final email = '$tag$stamp@example.test';
    final (status, body) = await call('POST', 'auth/register/', body: {
      'email': email,
      'full_name': name,
      'phone_number': '07$digits$last',
      'password': password,
    }); // fmt: skip
    expect(status, 201, reason: '$body');
    final map = body as Map<String, dynamic>;
    return (email: email, token: map['access'] as String, id: (map['user'] as Map<String, dynamic>)['id'] as int, name: name);
  }

  final artisan = await register('da', 'Maker', '1');
  final buyer = await register('db', 'Buyer Person', '2');
  final team = [for (var i = 0; i < drivers; i++) await register('dd$i', 'Driver ${i + 1} $stamp', '${3 + i}')];
  final root = await login('root@example.test');
  final crafts = ((await api('GET', 'catalog/categories/', artisan.token))['results'] as List<dynamic>)
      .cast<Map<String, dynamic>>()
      .firstWhere((c) => c['name'] == 'Handmade Crafts');
  final pottery = ((await api('GET', 'catalog/categories/${crafts['id']}/', artisan.token))['subcategories'] as List<dynamic>)
      .cast<Map<String, dynamic>>()
      .firstWhere((s) => s['name'] == 'Pottery and ceramics')['id'] as int; // fmt: skip
  await api('POST', 'artisans/application/', artisan.token);
  await api('PATCH', 'artisans/application/', artisan.token, {
    'business_name': 'Delivery $stamp',
    'description': 'Handmade goods',
    'operates_from': 'home',
    'city': 'Erbil',
    'district': 'Ankawa',
    'public_phone': '07501234567',
    'accept_terms': true,
    'accept_public_phone': true,
    'specialties': [pottery],
  });
  final submitted = await api('POST', 'artisans/application/submit/', artisan.token);
  await api('POST', 'admin/artisans/applications/${submitted['id']}/approve/', root, {
    'specialties': [
      {'subcategory': pottery, 'approved': true, 'reason': ''},
    ],
  });
  await api('PATCH', 'artisans/shop/', artisan.token, {'offers_delivery': true, 'delivery_fee_iqd': 2500, 'accepts_custom_orders': true});
  final product = (await api('POST', 'artisans/products/', artisan.token, {
    'subcategory': pottery,
    'title': 'Cup $stamp',
    'description': 'Handmade',
    'price_iqd': 9000,
    'stock_quantity': stock,
    'is_customizable': true,
    'attributes': {'materials': 'Clay'},
  }))['id'] as int; // fmt: skip
  await upload('artisans/products/$product/images/', artisan.token, bytes);
  await api('POST', 'artisans/products/$product/publish/', artisan.token);
  final slug = (await api('GET', 'artisans/shop/', artisan.token))['slug'] as String;
  for (final driver in team) {
    await api('PATCH', 'admin/users/${driver.id}/', root, {'is_driver': true});
  }
  final address = (await api('POST', 'addresses/', buyer.token, {
    'recipient_name': 'Recipient Person',
    'phone': '07501112233',
    'city': 'Erbil',
    'district': 'Iskan',
    'details': 'House 9',
  }))['id'] as int; // fmt: skip
  return (root: root, artisan: artisan, buyer: buyer, drivers: team, product: product, address: address, subcategory: pottery, slug: slug);
}

/// Places a delivery order through the API, as the app does, and has the shop confirm and prepare it.
Future<int> placed(Cast c, String key, {String method = 'cod'}) async {
  await api('POST', 'cart/items/', c.buyer.token, {'product': c.product, 'quantity': 1});
  final choice = {'fulfillment': 'delivery', 'address': c.address, 'payment_method': method};
  final quote = await api('POST', 'orders/preview/', c.buyer.token, choice);
  final response = await http.post(
    Uri.parse('$apiBaseUrl/orders/'),
    headers: {'authorization': 'Bearer ${c.buyer.token}', 'content-type': 'application/json', 'idempotency-key': key.padRight(32, '0')},
    body: jsonEncode({
      ...choice,
      'driver_disclosure': 'v1',
      'items': [
        for (final i in quote['items'] as List<dynamic>)
          {'product': (i as Map)['product'], 'quantity': i['quantity'], 'unit_price_iqd': i['unit_price_iqd']},
      ],
      'delivery_fee_iqd': quote['delivery_fee_iqd'],
      'total_iqd': quote['total_iqd'],
    }),
  ); // fmt: skip
  expect(response.statusCode, 201, reason: response.body);
  final id = (jsonDecode(response.body) as Map<String, dynamic>)['id'] as int;
  if (method == 'simulated') await api('POST', 'orders/$id/pay/', c.buyer.token, {'outcome': 'success'});
  await api('POST', 'artisans/orders/$id/confirm/', c.artisan.token);
  await api('POST', 'artisans/orders/$id/prepare/', c.artisan.token);
  return id;
}

/// One app per account, signed in once and reused: sign-in is rate limited.
class Apps {
  Apps(this.tester);

  final WidgetTester tester;
  final sessions = <String, Session>{};

  Future<Session> open(String email, AppLanguage language) async {
    await tester.pumpWidget(const SizedBox());
    var session = sessions[email];
    if (session == null) {
      final store = Memory(language.code);
      session = Session(ApiClient(store: store), store);
      await session.start();
      await session.login(email, password);
      sessions[email] = session;
    }
    await session.setLanguage(language);
    await tester.pumpWidget(DastkarApp(session: session));
    await tester.pump(const Duration(seconds: 1));
    return session;
  }

  NavigatorState get navigator => tester.state<NavigatorState>(find.byType(Navigator).first);

  Future<void> push(Widget page) async {
    navigator.push<void>(MaterialPageRoute(builder: (_) => page));
    await tester.pump(const Duration(seconds: 1));
    await settle(tester);
  }

  Future<void> close() async {
    await tester.pumpWidget(const SizedBox());
    for (final s in sessions.values) {
      s.notices.reset();
      s.messaging.reset();
    }
  }
}
