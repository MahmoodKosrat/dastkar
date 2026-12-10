import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'fakes.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized(); // the session clears the picture cache on sign-in and sign-out
  group('token refresh', () {
    test('two requests that expire together refresh once and retry', () async {
      var refreshes = 0;
      final store = MemoryStore()
        ..values.addAll({'access': 'old', 'refresh': 'r1'});
      final client = MockClient((request) async {
        if (request.url.path.endsWith('/auth/refresh/')) {
          refreshes++;
          expect(jsonDecode(request.body), {'refresh': 'r1'});
          await Future<void>.delayed(const Duration(milliseconds: 10));
          return json({'access': 'new', 'refresh': 'r2'});
        }
        return request.headers['authorization'] == 'Bearer new'
            ? json(account())
            : failure('token_not_valid', 401);
      });
      final api = ApiClient(store: store, client: client);
      await api.restore();

      final results = await Future.wait([api.me(), api.me()]);

      expect(results.map((a) => a.id), [1, 1]);
      expect(refreshes, 1);
      expect(store.values, {'access': 'new', 'refresh': 'r2'});
    });

    for (final code in [
      'password_changed',
      'user_inactive',
      'user_not_found',
    ]) {
      test('$code ends the session', () async {
        final session = await fakeSession(
          (request) async => failure(code, 401),
          user: account(),
        );
        await expectLater(session.api.users(), throwsA(isA<ApiError>()));
        expect(session.status, SessionStatus.signedOut);
        expect(session.notice, T.sessionEnded);
      });
    }

    test('a rejected refresh token ends the session', () async {
      final store = MemoryStore();
      final session = await fakeSession(
        (request) async => failure('token_not_valid', 401),
        user: account(),
        store: store,
      );
      await expectLater(session.api.users(), throwsA(isA<ApiError>()));
      expect(session.status, SessionStatus.signedOut);
      expect(store.values.containsKey('refresh'), isFalse);
    });

    test('a network failure during refresh keeps the tokens', () async {
      final store = MemoryStore();
      final session = await fakeSession(
        (request) async {
          if (request.url.path.endsWith('/auth/refresh/')) {
            throw http.ClientException('offline');
          }
          return failure('token_not_valid', 401);
        },
        user: account(),
        store: store,
      );
      await expectLater(
        session.api.users(),
        throwsA(
          isA<ApiError>().having((e) => e.code, 'code', ApiError.network),
        ),
      );
      expect(session.status, SessionStatus.signedIn);
      expect(store.values['refresh'], 'refresh-1');
    });

    test('logging out during a refresh does not restore the session', () async {
      final gate = Completer<void>();
      final store = MemoryStore()
        ..values.addAll({'access': 'old', 'refresh': 'r1'});
      final client = MockClient((request) async {
        if (request.url.path.endsWith('/auth/refresh/')) {
          await gate.future;
          return json({'access': 'new', 'refresh': 'r2'});
        }
        if (request.url.path.endsWith('/auth/logout/')) {
          return http.Response('', 204);
        }
        return failure('token_not_valid', 401);
      });
      final api = ApiClient(store: store, client: client);
      await api.restore();
      final pending = expectLater(api.me(), throwsA(isA<ApiError>()));
      await Future<void>.delayed(Duration.zero);
      await api.logout();
      gate.complete();
      await pending;
      expect(store.values, isEmpty);
    });
  });

  group('errors', () {
    test('carry codes and the wait time', () async {
      final api = ApiClient(
        store: MemoryStore(),
        client: MockClient(
          (r) async => json(
            {
              'error': {'code': 'throttled', 'message': 'x'},
            },
            429,
            {'retry-after': '42'},
          ),
        ),
      );
      await expectLater(
        api.login('a@b.com', 'x'),
        throwsA(
          isA<ApiError>()
              .having((e) => e.code, 'code', 'throttled')
              .having((e) => e.retryAfter, 'retryAfter', 42),
        ),
      );
    });

    test('a non-JSON answer is a server error', () async {
      final api = ApiClient(
        store: MemoryStore(),
        client: MockClient((r) async => http.Response('<html>', 502)),
      );
      await expectLater(
        api.login('a@b.com', 'x'),
        throwsA(isA<ApiError>().having((e) => e.code, 'code', 'server_error')),
      );
    });
  });

  group('session', () {
    test('login stores tokens and applies the account language', () async {
      final store = MemoryStore();
      final session = await fakeSession(
        (r) async => json({
          'user': account(language: 'ckb'),
          'access': 'a',
          'refresh': 'r',
        }),
        store: store,
      );
      await session.login('sara@example.com', 'pw');
      expect(session.status, SessionStatus.signedIn);
      expect(session.language, AppLanguage.ckb);
      expect(store.values['refresh'], 'r');
    });

    test('registration sends only accepted fields and the language', () async {
      late Map<String, dynamic> sent;
      final session = await fakeSession((r) async {
        sent = jsonDecode(r.body) as Map<String, dynamic>;
        return json({'user': account(), 'access': 'a', 'refresh': 'r'}, 201);
      }, language: 'ar');
      await session.register(
        fullName: 'Sara',
        email: 'sara@example.com',
        phone: '07501234567',
        password: 'secret-value',
      );
      expect(sent.keys.toSet(), {
        'full_name',
        'email',
        'phone_number',
        'password',
        'preferred_language',
      });
      expect(sent['preferred_language'], 'ar');
    });

    test('logout clears tokens even offline and keeps the language', () async {
      final store = MemoryStore();
      final session = await fakeSession(
        (r) async => throw http.ClientException('offline'),
        user: account(language: 'ar'),
        store: store,
      );
      await session.logout();
      expect(session.status, SessionStatus.signedOut);
      expect(store.values, {'language': 'ar'});
      expect(session.language, AppLanguage.ar);
    });

    test('a failed language save restores the previous language', () async {
      final session = await fakeSession(
        (r) async => failure('server_error', 500),
        user: account(),
      );
      await expectLater(
        session.setLanguage(AppLanguage.ckb),
        throwsA(isA<ApiError>()),
      );
      expect(session.language, AppLanguage.en);
    });

    test('starting offline keeps the session for a retry', () async {
      final store = MemoryStore()
        ..values.addAll({'access': 'a', 'refresh': 'r'});
      final session = Session(
        ApiClient(
          store: store,
          client: MockClient((r) async => throw http.ClientException('x')),
        ),
        store,
      );
      await session.start();
      expect(session.status, SessionStatus.offline);
      expect(store.values['refresh'], 'r');
    });
  });
}
