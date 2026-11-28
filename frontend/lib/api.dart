import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import 'models.dart';
import 'storage.dart';

/// Override with `--dart-define=API_URL=http://host:8000/api` (no trailing slash).
const _apiUrlOverride = String.fromEnvironment('API_URL');

/// The Android emulator reaches the development computer through 10.0.2.2;
/// web, desktop and the iOS simulator use the loopback address.
String get apiBaseUrl {
  if (_apiUrlOverride.isNotEmpty) return _apiUrlOverride;
  final isAndroidApp =
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;
  return 'http://${isAndroidApp ? '10.0.2.2' : '127.0.0.1'}:8000/api';
}

/// A failed request, described by the API's machine-readable codes. The
/// server's English messages are never shown to people.
class ApiError implements Exception {
  const ApiError(
    this.code, {
    this.status,
    this.fieldCodes = const {},
    this.retryAfter,
  });

  /// The server could not be reached.
  static const network = 'network';

  final String code;
  final int? status;
  final Map<String, List<String>> fieldCodes;
  final int? retryAfter;

  @override
  String toString() => 'ApiError($status, $code, $fieldCodes)';
}

class ApiClient {
  ApiClient({required this._store, http.Client? client})
    : _client = client ?? http.Client();

  final KeyValueStore _store;
  final http.Client _client;

  /// Called when the server no longer accepts this session.
  void Function()? onSessionEnded;

  String? _access;
  String? _refresh;
  Future<void>? _refreshing;
  Future<void> _storing = Future.value();
  int _generation = 0; // changes whenever the signed-in session changes

  bool get hasSession => _refresh != null;

  Future<void> restore() async {
    _access = await _store.read('access');
    _refresh = await _store.read('refresh');
  }

  // --- Authentication -------------------------------------------------------

  Future<Account> login(String email, String password) =>
      _signIn('auth/login/', {'email': email, 'password': password});

  Future<Account> register(Map<String, Object?> fields) =>
      _signIn('auth/register/', fields);

  Future<Account> _signIn(String path, Map<String, Object?> body) async {
    final json = await _send('POST', path, body: body, auth: false);
    _generation++;
    await _saveTokens(json['access'] as String, json['refresh'] as String);
    return Account.fromJson(json['user'] as Map<String, dynamic>);
  }

  /// Always signs out locally; revoking on the server is best effort.
  Future<void> logout() async {
    final token = _refresh;
    await _clear();
    if (token != null) await _revoke(token);
  }

  Future<void> _revoke(String refresh) async {
    try {
      await _send(
        'POST',
        'auth/logout/',
        body: {'refresh': refresh},
        auth: false,
      );
    } on ApiError {
      // Offline, or already revoked. Nothing more can be done here.
    }
  }

  Future<Account> me() async => _account(await _send('GET', 'auth/me/'));

  Future<Account> saveLanguage(String code) async => _account(
    await _send('PATCH', 'auth/me/', body: {'preferred_language': code}),
  );

  // --- Administration -------------------------------------------------------

  Future<Paged<Account>> users({
    String search = '',
    String? role,
    String? status,
    int page = 1,
    int? pageSize,
  }) async => Paged.fromJson(
    await _send(
      'GET',
      'admin/users/',
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        'role': ?role,
        'status': ?status,
        if (page > 1) 'page': '$page',
        if (pageSize != null) 'page_size': '$pageSize',
      },
    ),
    Account.fromJson,
  );

  Future<Account> user(int id) async =>
      _account(await _send('GET', 'admin/users/$id/'));

  Future<Account> createUser(Map<String, Object?> fields) async =>
      _account(await _send('POST', 'admin/users/', body: fields));

  Future<Account> updateUser(int id, Map<String, Object?> changes) async =>
      _account(await _send('PATCH', 'admin/users/$id/', body: changes));

  Future<void> deleteUser(int id) => _send('DELETE', 'admin/users/$id/');

  Future<Paged<Account>> admins({int page = 1, int? pageSize}) async =>
      Paged.fromJson(
        await _send(
          'GET',
          'admin/admins/',
          query: {
            if (page > 1) 'page': '$page',
            if (pageSize != null) 'page_size': '$pageSize',
          },
        ),
        Account.fromJson,
      );

  Future<Account> createAdmin(Map<String, Object?> fields) async =>
      _account(await _send('POST', 'admin/admins/', body: fields));

  Future<Account> setAdmin(int id, List<String> permissions) async => _account(
    await _send('PUT', 'admin/admins/$id/', body: {'permissions': permissions}),
  );

  Future<void> revokeAdmin(int id) => _send('DELETE', 'admin/admins/$id/');

  Future<Paged<AuditEntry>> auditLogs({int page = 1, int? pageSize}) async =>
      Paged.fromJson(
        await _send(
          'GET',
          'admin/audit-logs/',
          query: {
            if (page > 1) 'page': '$page',
            if (pageSize != null) 'page_size': '$pageSize',
          },
        ),
        AuditEntry.fromJson,
      );

  Account _account(Map<String, dynamic> json) => Account.fromJson(json);

  // --- Transport ------------------------------------------------------------

  Future<Map<String, dynamic>> _send(
    String method,
    String path, {
    Map<String, Object?>? body,
    Map<String, String>? query,
    bool auth = true,
    bool retried = false,
  }) async {
    final generation = _generation;
    if (auth && _access == null) await _refreshTokens();
    final sentToken = _access;

    var uri = Uri.parse('$apiBaseUrl/$path');
    if (query != null && query.isNotEmpty) {
      uri = uri.replace(queryParameters: query);
    }
    final request = http.Request(method, uri);
    request.headers['accept'] = 'application/json';
    if (auth) request.headers['authorization'] = 'Bearer $sentToken';
    if (body != null) {
      request.headers['content-type'] = 'application/json';
      request.body = jsonEncode(body);
    }

    final http.Response response;
    try {
      response = await http.Response.fromStream(
        await _client.send(request).timeout(const Duration(seconds: 15)),
      ).timeout(const Duration(seconds: 15));
    } on Exception {
      throw const ApiError(ApiError.network);
    }
    // An answer for an earlier session must not be applied to the current one.
    if (auth && generation != _generation) {
      throw const ApiError('session_expired', status: 401);
    }

    final json = _decode(response);
    if (response.statusCode >= 200 && response.statusCode < 300) {
      return json ?? const {};
    }
    final error = _error(response, json);
    if (auth && response.statusCode == 401) {
      if (error.code == 'token_not_valid' && !retried) {
        // Another request may already have replaced the expired token.
        if (sentToken == _access) await _refreshTokens();
        return _send(method, path, body: body, query: query, retried: true);
      }
      await _endSession();
    }
    throw error;
  }

  Map<String, dynamic>? _decode(http.Response response) {
    if (response.bodyBytes.isEmpty) return null;
    try {
      final value = jsonDecode(utf8.decode(response.bodyBytes));
      if (value is Map<String, dynamic>) return value;
    } on FormatException {
      // Fall through: not the API's JSON.
    }
    throw ApiError('server_error', status: response.statusCode);
  }

  ApiError _error(http.Response response, Map<String, dynamic>? json) {
    final error = json?['error'];
    if (error is! Map<String, dynamic>) {
      return ApiError('server_error', status: response.statusCode);
    }
    final codes = error['codes'];
    return ApiError(
      error['code'] as String,
      status: response.statusCode,
      fieldCodes: {
        if (codes is Map<String, dynamic>)
          for (final entry in codes.entries)
            entry.key: _flatten(entry.value).toList(),
      },
      retryAfter: int.tryParse(response.headers['retry-after'] ?? ''),
    );
  }

  Iterable<String> _flatten(Object? value) => switch (value) {
    final String code => [code],
    final List<dynamic> list => list.expand(_flatten),
    final Map<dynamic, dynamic> map => map.values.expand(_flatten),
    _ => const [],
  };

  /// Refresh tokens work once, so concurrent callers share one refresh.
  Future<void> _refreshTokens() =>
      _refreshing ??= _doRefresh().whenComplete(() => _refreshing = null);

  Future<void> _doRefresh() async {
    final token = _refresh;
    final generation = _generation;
    if (token == null) {
      throw const ApiError('session_expired', status: 401);
    }
    final Map<String, dynamic> json;
    try {
      json = await _send(
        'POST',
        'auth/refresh/',
        body: {'refresh': token},
        auth: false,
      );
    } on ApiError catch (error) {
      if (error.status == 401 && generation == _generation) await _endSession();
      rethrow;
    }
    if (generation != _generation) {
      // Signed out while refreshing: the replacement must not stay usable.
      await _revoke(json['refresh'] as String);
      throw const ApiError('session_expired', status: 401);
    }
    await _saveTokens(json['access'] as String, json['refresh'] as String);
  }

  Future<void> _saveTokens(String access, String refresh) {
    _access = access;
    _refresh = refresh;
    return _inOrder(() async {
      await _store.write('refresh', refresh);
      await _store.write('access', access);
    });
  }

  Future<void> _clear() {
    _generation++;
    _access = null;
    _refresh = null;
    return _inOrder(() async {
      await _store.delete('access');
      await _store.delete('refresh');
    });
  }

  /// Storage changes run one after another, so a slow save cannot finish after
  /// a later logout and leave credentials behind.
  Future<void> _inOrder(Future<void> Function() change) =>
      _storing = _storing.then((_) => change(), onError: (_) => change());

  Future<void> _endSession() async {
    if (_refresh == null) return;
    await _clear();
    onSessionEnded?.call();
  }
}
