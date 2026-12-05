import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class MemoryStore implements KeyValueStore {
  final values = <String, String>{};

  @override
  Future<String?> read(String key) async => values[key];

  @override
  Future<void> write(String key, String value) async => values[key] = value;

  @override
  Future<void> delete(String key) async => values.remove(key);
}

http.Response json(
  Object? body, [
  int status = 200,
  Map<String, String>? headers,
]) => http.Response.bytes(
  utf8.encode(jsonEncode(body)),
  status,
  headers: {'content-type': 'application/json', ...?headers},
);

http.Response failure(String code, int status, {Map<String, Object>? codes}) =>
    json({
      'error': {
        'code': code,
        'message': 'server text',
        'fields': ?codes,
        'codes': ?codes,
      },
    }, status);

Map<String, Object?> account({
  int id = 1,
  List<String> roles = const ['customer'],
  List<String> permissions = const [],
  String status = 'active',
  String language = 'en',
  String name = 'Sara Ahmed',
  String email = 'sara@example.com',
}) => {
  'id': id,
  'email': email,
  'full_name': name,
  'phone_number': '+9647501234567',
  'preferred_language': language,
  'roles': roles,
  'permissions': permissions,
  'status': status,
  'is_active': status == 'active',
  'last_login': null,
  'created_at': '2026-11-28T10:00:00+03:00',
  'updated_at': '2026-11-28T10:00:00+03:00',
};

Map<String, Object?> page(
  List<Object?> results, {
  int? count,
  bool next = false,
}) => {
  'count': count ?? results.length,
  'next': next ? 'more' : null,
  'previous': null,
  'results': results,
};

/// A server that only answers guests' public category list.
Future<http.Response> guestServer(http.Request request) async {
  if (request.url.path == '/api/catalog/categories/') {
    return json(
      page([
        for (final (i, name) in ['Homemade Food', 'Art'].indexed)
          {
            'id': i + 1,
            'slug': 'category-$i',
            'name': name,
            'description': '',
            'icon': 'cake',
            'image': null,
            'display_order': i,
          },
      ]),
    );
  }
  if (request.url.path == '/api/products/' || request.url.path == '/api/shops/') return json(page([]));
  throw StateError('unexpected request ${request.url}');
}

typedef Handler = Future<http.Response> Function(http.Request request);

/// A session backed by a fake server. Signed in when [user] is given.
Future<Session> fakeSession(
  Handler handler, {
  Map<String, Object?>? user,
  MemoryStore? store,
  String? language,
}) async {
  final storage = store ?? MemoryStore();
  if (language != null) storage.values['language'] = language;
  if (user != null) {
    storage.values.addAll({'access': 'access-1', 'refresh': 'refresh-1'});
  }
  final client = MockClient((request) async {
    if (user != null &&
        request.url.path == '/api/auth/me/' &&
        request.method == 'GET') {
      return json(user);
    }
    return handler(request);
  });
  final session = Session(ApiClient(store: storage, client: client), storage);
  await session.start();
  return session;
}
