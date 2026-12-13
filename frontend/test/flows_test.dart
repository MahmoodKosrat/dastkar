/// Complete user journeys through the screens, against a fake server.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'app_test.dart'
    show account7, adminAccount, menu, openSection, phone, pumpApp, openStaffMenu, tapText;
import 'fakes.dart';

/// A session whose server is entirely [handler], including `auth/me/`.
Future<Session> serverSession(Handler handler, {MemoryStore? store}) async {
  final storage =
      store ??
      (MemoryStore()..values.addAll({'access': 'a1', 'refresh': 'r1'}));
  final session = Session(
    ApiClient(store: storage, client: MockClient(handler)),
    storage,
  );
  await session.start();
  return session;
}

Future<void> tapButton<B extends Widget>(
  WidgetTester tester,
  String label,
) async {
  final button = find.widgetWithText(B, label).last;
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  await tester.tap(button);
  await tester.pumpAndSettle();
}

Future<void> fill(WidgetTester tester, List<String> values) async {
  for (var i = 0; i < values.length; i++) {
    await tester.enterText(find.byType(TextFormField).at(i), values[i]);
  }
}

/// Signs in as [me] and opens one account's details.
Future<List<http.Request>> openDetails(
  WidgetTester tester,
  Map<String, Object?> me,
  Map<String, Object?> target,
) async {
  phone(tester);
  final log = <http.Request>[];
  final session = await fakeSession((request) async {
    log.add(request);
    final path = request.url.path;
    if (path == '/api/admin/users/') return json(page([target]));
    if (path == '/api/admin/admins/') return json(page([]));
    if (path.startsWith('/api/admin/users/')) return json(target);
    if (path.startsWith('/api/admin/admins/')) {
      return request.method == 'DELETE' ? http.Response('', 204) : json(target);
    }
    return json(page([]));
  }, user: me);
  await pumpApp(tester, session);
  await openSection(tester, 'Users');
  await tester.pumpAndSettle();
  await tapText(tester, target['full_name']! as String);
  return log;
}

Iterable<List<Object?>> writes(List<http.Request> log) => log
    .where((r) => r.method != 'GET')
    .map(
      (r) => [r.method, r.url.path, r.body.isEmpty ? null : jsonDecode(r.body)],
    );

final superAdmin = account(id: 1, roles: ['super_admin'], name: 'Root');

void main() {
  group('registration, persistence and logout', () {
    testWidgets('a successful registration opens the customer home', (
      tester,
    ) async {
      phone(tester);
      final session = await serverSession(
        (r) async =>
            json({'user': account(), 'access': 'a', 'refresh': 'r'}, 201),
        store: MemoryStore(),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Create account');
      await tapText(tester, 'Customer'); // the account type
      await fill(tester, [
        'Sara Ahmed',
        'sara@example.com',
        '07501234567',
        'a long passphrase',
      ]);
      await tapButton<FilledButton>(tester, 'Create account');
      expect(find.text('Your account is ready. Welcome!'), findsOneWidget);
      expect(find.byType(NavigationBar), findsOneWidget);
    });

    test('a saved session is restored by the next start', () async {
      final store = MemoryStore();
      Future<http.Response> server(http.Request r) async =>
          r.url.path.endsWith('/auth/login/')
          ? json({'user': account(), 'access': 'a', 'refresh': 'r'})
          : json(account());
      final first = await serverSession(server, store: store);
      expect(first.status, SessionStatus.signedOut);
      await first.login('sara@example.com', 'pw');

      final second = await serverSession(server, store: store);
      expect(second.status, SessionStatus.signedIn);
      expect(second.user!.email, 'sara@example.com');
    });

    test('logout revokes the stored refresh token and removes both', () async {
      final log = <http.Request>[];
      final store = MemoryStore()
        ..values.addAll({'access': 'a1', 'refresh': 'r1'});
      final session = await serverSession((r) async {
        log.add(r);
        return r.url.path.endsWith('/auth/logout/')
            ? http.Response('', 204)
            : json(account());
      }, store: store);
      await session.logout();
      expect(writes(log).single, [
        'POST',
        '/api/auth/logout/',
        {'refresh': 'r1'},
      ]);
      expect(store.values.keys, ['language']);
    });

    test('a token issued during logout is revoked as well', () async {
      final gate = Completer<void>();
      final revoked = <String>[];
      final store = MemoryStore()
        ..values.addAll({'access': 'old', 'refresh': 'r1'});
      final api = ApiClient(
        store: store,
        client: MockClient((r) async {
          if (r.url.path.endsWith('/auth/refresh/')) {
            await gate.future;
            return json({'access': 'new', 'refresh': 'r2'});
          }
          if (r.url.path.endsWith('/auth/logout/')) {
            revoked.add((jsonDecode(r.body) as Map)['refresh'] as String);
            return http.Response('', 204);
          }
          return failure('token_not_valid', 401);
        }),
      );
      await api.restore();
      final pending = expectLater(api.me(), throwsA(isA<ApiError>()));
      await Future<void>.delayed(Duration.zero);
      await api.logout();
      gate.complete();
      await pending;
      expect(revoked, ['r1', 'r2']);
      expect(store.values, isEmpty);
    });

    test('logout during a slow token save leaves nothing stored', () async {
      final store = _SlowStore();
      final api = ApiClient(
        store: store,
        client: MockClient(
          (r) async => r.url.path.endsWith('/auth/logout/')
              ? http.Response('', 204)
              : json({'user': account(), 'access': 'a', 'refresh': 'r'}),
        ),
      );
      final signingIn = api.login('sara@example.com', 'pw');
      await Future<void>.delayed(const Duration(milliseconds: 5));
      await api.logout();
      await signingIn.then((_) {}, onError: (_) {});
      await Future<void>.delayed(const Duration(milliseconds: 100));
      expect(store.values, isEmpty);
    });
  });

  group('failures', () {
    testWidgets('no connection at sign in, then success', (tester) async {
      phone(tester);
      var online = false;
      final session = await serverSession((r) async {
        if (!online) throw http.ClientException('offline');
        return json({'user': account(), 'access': 'a', 'refresh': 'r'});
      }, store: MemoryStore());
      await pumpApp(tester, session);
      await tapText(tester, 'Sign in');
      await fill(tester, ['sara@example.com', 'pw']);
      await tapButton<FilledButton>(tester, 'Sign in');
      expect(find.textContaining('No connection'), findsOneWidget);
      online = true;
      await tapButton<FilledButton>(tester, 'Sign in');
      expect(find.byType(NavigationBar), findsOneWidget);
    });

    testWidgets('a server error offers to try again', (tester) async {
      phone(tester);
      var broken = true;
      final session = await fakeSession(
        (r) async => broken
            ? http.Response('<h1>Server Error</h1>', 500)
            : json(page([account7])),
        user: adminAccount(),
      );
      await pumpApp(tester, session);
      await openSection(tester, 'Users');
      await tester.pumpAndSettle();
      expect(find.textContaining('Something went wrong'), findsOneWidget);
      broken = false;
      await tapText(tester, 'Try again');
      expect(find.text('Omer Hassan'), findsOneWidget);
    });

    for (final (name, answer, message) in [
      (
        'a server error',
        () => failure('server_error', 500),
        'Something went wrong',
      ),
      ('the wait limit', () => failure('throttled', 429), 'Too many tries'),
    ]) {
      testWidgets('starting with $name explains it', (tester) async {
        phone(tester);
        final session = await serverSession((r) async => answer());
        await pumpApp(tester, session);
        expect(find.textContaining(message), findsOneWidget);
        expect(find.textContaining('No connection'), findsNothing);
      });
    }

    testWidgets('starting offline can be retried', (tester) async {
      phone(tester);
      var online = false;
      final session = await serverSession((r) async {
        if (!online) throw http.ClientException('offline');
        return json(account());
      });
      await pumpApp(tester, session);
      expect(find.textContaining('No connection'), findsOneWidget);
      online = true;
      await tapText(tester, 'Try again');
      expect(find.byType(NavigationBar), findsOneWidget);
    });
  });

  group('roles stay current', () {
    testWidgets('a refusal reloads the account and leaves admin screens', (
      tester,
    ) async {
      phone(tester);
      var demoted = false;
      final session = await serverSession((r) async {
        if (r.url.path == '/api/auth/me/') {
          return json(demoted ? account(id: 2) : adminAccount());
        }
        return demoted
            ? failure('permission_denied', 403)
            : json(page([account7]));
      });
      await pumpApp(tester, session);
      demoted = true;
      await openSection(tester, 'Users');
      await tester.pumpAndSettle();
      await openStaffMenu(tester);
      expect(menu(tester, 'Home'), findsOneWidget);
      expect(menu(tester, 'Users'), findsNothing);
    });

    testWidgets('returning to the app picks up a new role', (tester) async {
      phone(tester);
      var approved = false;
      final session = await serverSession(
        (r) async =>
            json(account(roles: ['customer', if (approved) 'artisan'])),
      );
      await pumpApp(tester, session);
      await openStaffMenu(tester);
      expect(menu(tester, 'Artisan Studio'), findsNothing);
      approved = true;
      for (final state in [
        AppLifecycleState.inactive,
        AppLifecycleState.hidden,
        AppLifecycleState.paused,
        AppLifecycleState.hidden,
        AppLifecycleState.inactive,
        AppLifecycleState.resumed,
      ]) {
        tester.binding.handleAppLifecycleStateChanged(state);
      }
      await tester.pumpAndSettle();
      await openStaffMenu(tester);
      expect(menu(tester, 'Artisan Studio'), findsOneWidget);
    });

    testWidgets('a guest is offered no signed-in screens', (tester) async {
      phone(tester);
      final session = await serverSession(
        guestServer,
        store: MemoryStore(),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Browse as guest');
      for (final label in ['Profile', 'Users', 'Overview', 'Artisan Studio']) {
        expect(find.text(label), findsNothing, reason: label);
      }
    });
  });

  testWidgets('the audit log uses only characters the app font has', (
    tester,
  ) async {
    phone(tester);
    final session = await fakeSession(
      (r) async => json(
        r.url.path == '/api/admin/audit-logs/'
            ? page([
                {
                  'id': 1,
                  'action': 'account_updated',
                  'actor': {'id': 1, 'email': 'root@example.com'},
                  'target': {'id': 7, 'email': 'omer@example.com'},
                  'changes': {
                    'is_artisan': [false, true],
                  },
                  'created_at': '2026-11-28T10:00:00+03:00',
                },
              ])
            : page([]),
      ),
      user: superAdmin,
    );
    await pumpApp(tester, session);
    await openSection(tester, 'Audit log');
    await tester.pumpAndSettle();
    expect(find.textContaining('No » Yes'), findsOneWidget);
    // Vazirmatn lacks these, so the web app would fetch another font online.
    expect(find.textContaining(RegExp('[←→✓✕]')), findsNothing);
  });

  testWidgets(
    'audit entries written before the Artisan rename still read well',
    (tester) async {
      phone(tester);
      final session = await fakeSession(
        (r) async => json(
          r.url.path == '/api/admin/audit-logs/'
              ? page([
                  {
                    'id': 2,
                    'action': 'account_updated',
                    'actor': {'id': 1, 'email': 'root@example.com'},
                    'target': {'id': 7, 'email': 'omer@example.com'},
                    'changes': {
                      'is_seller': [false, true],
                      'permissions': [
                        [],
                        ['manage_sellers'],
                      ],
                    },
                    'created_at': '2026-11-28T10:00:00+03:00',
                  },
                ])
              : page([]),
        ),
        user: superAdmin,
      );
      await pumpApp(tester, session);
      await openSection(tester, 'Audit log');
      await tester.pumpAndSettle();
      expect(find.textContaining('Artisan'), findsWidgets);
      expect(find.textContaining('Manage artisans'), findsWidgets);
      expect(find.textContaining('Manage drivers'), findsNothing);
    },
  );

  group('user management journeys', () {
    testWidgets('creating a user sends the form and opens it', (tester) async {
      phone(tester);
      final log = <http.Request>[];
      final created = account(
        id: 9,
        name: 'New Person',
        email: 'n@example.com',
      );
      final session = await fakeSession((request) async {
        log.add(request);
        if (request.method == 'POST') return json(created, 201);
        return request.url.path == '/api/admin/users/'
            ? json(page([]))
            : json(created);
      }, user: adminAccount());
      await pumpApp(tester, session);
      await openSection(tester, 'Users');
      await tester.pumpAndSettle();
      await tapText(tester, 'Create user');
      await tapButton<FilledButton>(tester, 'Create user');
      expect(writes(log), isEmpty, reason: 'an empty form is not sent');
      await fill(tester, [
        'New Person',
        'n@example.com',
        '07501112222',
        'a long passphrase',
      ]);
      await tapText(tester, 'Driver: can be given driver features');
      await tapButton<FilledButton>(tester, 'Create user');
      expect(writes(log).single, [
        'POST',
        '/api/admin/users/',
        {
          'full_name': 'New Person',
          'email': 'n@example.com',
          'phone_number': '07501112222',
          'password': 'a long passphrase',
          'preferred_language': 'en',
          'is_driver': true,
        },
      ]);
      expect(find.text('The account was created.'), findsOneWidget);
    });

    testWidgets('deactivating asks first; activating does not', (tester) async {
      var log = await openDetails(tester, adminAccount(), account7);
      await tapText(tester, 'Deactivate');
      expect(find.text('Deactivate this account?'), findsOneWidget);
      await tapText(tester, 'Cancel');
      expect(writes(log), isEmpty);
      await tapText(tester, 'Deactivate');
      await tapButton<FilledButton>(tester, 'Deactivate');
      expect(writes(log).single[2], {'status': 'inactive'});

      await tester.pumpWidget(const SizedBox());
      log = await openDetails(tester, adminAccount(), {
        ...account7,
        'status': 'inactive',
        'is_active': false,
      });
      await tapText(tester, 'Activate');
      expect(find.byType(AlertDialog), findsNothing);
      expect(writes(log).single[2], {'status': 'active'});
    });

    testWidgets('saving roles sends only the changed role', (tester) async {
      final log = await openDetails(tester, adminAccount(), account7);
      await tapText(tester, 'Manage roles');
      await tapText(tester, 'Driver: can be given driver features');
      await tapButton<FilledButton>(tester, 'Save changes');
      expect(writes(log).single, [
        'PATCH',
        '/api/admin/users/7/',
        {'is_driver': true},
      ]);
    });

    testWidgets('the Super Admin makes an admin after confirming', (
      tester,
    ) async {
      final log = await openDetails(tester, superAdmin, account7);
      await tapText(tester, 'Manage roles');
      await tapText(tester, 'Manage drivers');
      await tapButton<OutlinedButton>(tester, 'Make admin');
      expect(writes(log), isEmpty);
      await tapButton<FilledButton>(tester, 'Make admin');
      expect(writes(log).single, [
        'PUT',
        '/api/admin/admins/7/',
        {
          'permissions': ['manage_artisans', 'manage_users'],
        },
      ]);
    });

    testWidgets('revoking an admin asks first', (tester) async {
      final log = await openDetails(tester, superAdmin, {
        ...account7,
        'roles': ['admin'],
        'permissions': ['manage_users'],
      });
      await tapText(tester, 'Manage roles');
      await tapButton<OutlinedButton>(tester, 'Revoke admin role');
      expect(writes(log), isEmpty);
      await tapButton<FilledButton>(tester, 'Revoke admin role');
      expect(writes(log).single[0], 'DELETE');
    });
  });
}

class _SlowStore extends MemoryStore {
  @override
  Future<void> write(String key, String value) async {
    await Future<void>.delayed(const Duration(milliseconds: 20));
    await super.write(key, value);
  }
}
