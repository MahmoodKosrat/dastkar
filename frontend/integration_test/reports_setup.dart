/// Shared fixtures of the Stage 12.5 live and emulator tests: plain HTTP against a *disposable* server (never a real
/// database) that registers accounts, builds an approved shop with products and takes pickup orders to `delivered`.
library;

import 'dart:convert';
import 'dart:io' show ZLibCodec;
import 'dart:typed_data';

import 'package:dastkar/api.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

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

Future<String> login(String email, String password) async {
  final (_, body) = await send('POST', 'auth/login/', body: {'email': email, 'password': password});
  return (body as Map<String, dynamic>)['access'] as String;
}

/// A new Customer; the token of the first sign-in is returned.
Future<String> register(String email, String name, String phone, String password, {String language = 'en'}) async {
  final (status, body) = await send(
    'POST',
    'auth/register/',
    body: {
      'email': email,
      'full_name': name,
      'phone_number': phone,
      'password': password,
      'preferred_language': language,
    },
  );
  expect(status, 201, reason: '$body');
  return (body as Map<String, dynamic>)['access'] as String;
}

/// An approved shop and what is needed to publish into it.
class Shop {
  Shop(this.token, this.root, this.name, this.slug, this.subcategory, this.password, this.png);
  final String token;
  final String root;
  final String name;
  final String slug;
  final int subcategory;
  final String password;
  final List<int> png;

  Future<int> publish(String title, {int price = 9000}) async {
    final (_, product) = await send(
      'POST',
      'artisans/products/',
      token: token,
      body: {
        'subcategory': subcategory,
        'title': title,
        'description': 'Handmade',
        'price_iqd': price,
        'stock_quantity': 80,
        'attributes': {'materials': 'Clay'},
      },
    );
    final id = (product as Map<String, dynamic>)['id'] as int;
    final request = http.MultipartRequest('POST', Uri.parse('$apiBaseUrl/artisans/products/$id/images/'))
      ..headers['authorization'] = 'Bearer $token'
      ..files.add(http.MultipartFile.fromBytes('image', png, filename: 'p.png'));
    final response = await http.Response.fromStream(await request.send());
    expect(response.statusCode, 201, reason: response.body);
    final (status, _) = await send('POST', 'artisans/products/$id/publish/', token: token, body: {});
    expect(status, 200);
    return id;
  }

  /// A pickup order of one [product] placed by the Customer and taken to `delivered` by this shop.
  Future<int> deliver(String customer, int product, {int price = 9000}) async {
    final (added, _) = await send('POST', 'cart/items/', token: customer, body: {'product': product, 'quantity': 1});
    expect(added, 200);
    final (placed, order) = await send(
      'POST',
      'orders/',
      token: customer,
      key: 'reports-${DateTime.now().microsecondsSinceEpoch}-${_keys++}',
      body: {
        'fulfillment': 'pickup',
        'address': null,
        'payment_method': 'cod',
        'delivery_fee_iqd': 0,
        'total_iqd': price,
        'items': [
          {'product': product, 'quantity': 1, 'unit_price_iqd': price},
        ],
      },
    );
    expect(placed, 201, reason: '$order');
    final id = (order as Map<String, dynamic>)['id'] as int;
    for (final action in ['confirm', 'prepare', 'ready', 'complete']) {
      final (status, answer) = await send('POST', 'artisans/orders/$id/$action/', token: token, body: {});
      expect(status, 200, reason: '$action: $answer');
    }
    return id;
  }
}

/// Registers an Artisan, has the Super Admin approve the application and opens pickup.
Future<Shop> makeShop(String stamp, String password, List<int> png) async {
  final digits = (int.parse(stamp) % 100000000).toString().padLeft(8, '0');
  final token = await register('maker$stamp@example.test', 'Maker', '07${digits}1', password);
  final root = await login('root@example.test', password);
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
  final name = 'Report shop $stamp';
  await send('POST', 'artisans/application/', token: token, body: {});
  await send(
    'PATCH',
    'artisans/application/',
    token: token,
    body: {
      'business_name': name,
      'description': 'Handmade goods',
      'operates_from': 'home',
      'city': 'Erbil',
      'district': 'Ankawa',
      'public_phone': '07501234567',
      'accept_terms': true,
      'accept_public_phone': true,
      'specialties': [pottery],
    },
  );
  final (_, submitted) = await send('POST', 'artisans/application/submit/', token: token, body: {});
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
    token: token,
    body: {'offers_pickup': true, 'pickup_instructions': 'Ring twice'},
  );
  final (_, mine) = await send('GET', 'artisans/shop/', token: token);
  return Shop(token, root, name, (mine as Map<String, dynamic>)['slug'] as String, pottery, password, png);
}

/// A plain 96 x 96 picture the server accepts as a product photograph, built without any rendering engine.
Uint8List solidPng() {
  const size = 96;
  final crcTable = [
    for (var n = 0; n < 256; n++)
      () {
        var c = n;
        for (var k = 0; k < 8; k++) {
          c = c & 1 == 1 ? 0xedb88320 ^ (c >> 1) : c >> 1;
        }
        return c;
      }(),
  ];
  int crc(List<int> bytes) {
    var c = 0xffffffff;
    for (final b in bytes) {
      c = crcTable[(c ^ b) & 0xff] ^ (c >> 8);
    }
    return c ^ 0xffffffff;
  }

  List<int> chunk(String type, List<int> data) {
    final body = [...type.codeUnits, ...data];
    return [
      ...(ByteData(4)..setUint32(0, data.length)).buffer.asUint8List(),
      ...body,
      ...(ByteData(4)..setUint32(0, crc(body))).buffer.asUint8List(),
    ];
  }

  final header = ByteData(13)
    ..setUint32(0, size)
    ..setUint32(4, size)
    ..setUint8(8, 8) // bit depth
    ..setUint8(9, 2); // RGB
  final rows = <int>[
    for (var y = 0; y < size; y++) ...[
      0,
      for (var x = 0; x < size; x++) ...[232, 163 + (y % 40), 61 + (x % 90)],
    ],
  ];
  return Uint8List.fromList([
    0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, //
    ...chunk('IHDR', header.buffer.asUint8List()),
    ...chunk('IDAT', ZLibCodec().encode(rows)),
    ...chunk('IEND', const []),
  ]);
}
