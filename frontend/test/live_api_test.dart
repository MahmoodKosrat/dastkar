/// Exercises the typed client against a running Django server.
///
/// Skipped unless a Super Admin of a *disposable* database is supplied:
/// `flutter test test/live_api_test.dart --dart-define=LIVE_EMAIL=...
/// --dart-define=LIVE_PASSWORD=... --dart-define=API_URL=http://127.0.0.1:8000/api`.
/// It creates accounts, and the server must have email on (an Admin can make accounts only then).
library;

import 'package:dastkar/api.dart';
import 'package:flutter_test/flutter_test.dart';

import 'fakes.dart';

const _email = String.fromEnvironment('LIVE_EMAIL');
const _password = String.fromEnvironment('LIVE_PASSWORD');

/// Set when the server issues access tokens that live this long.
const _expirySeconds = int.fromEnvironment('LIVE_EXPIRY');

void main() {
  test(
    'the client matches the Django API',
    () async {
      final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
      String phone(int n) => '+9647$n${stamp.toString().padLeft(8, '0')}';
      Matcher apiError(String code, [String? field, String? fieldCode]) {
        var matcher = isA<ApiError>().having((e) => e.code, 'code', code);
        if (field != null) {
          matcher = matcher.having(
            (e) => e.fieldCodes[field],
            field,
            contains(fieldCode),
          );
        }
        return throwsA(matcher);
      }

      // Public registration, profile, language, refresh and logout.
      final store = MemoryStore();
      final client = ApiClient(store: store);
      final fields = {
        'full_name': 'Live Customer',
        'email': 'live$stamp@example.test',
        'phone_number': phone(1),
        'password': _password,
        'preferred_language': 'ckb',
      };
      final customer = await client.register(fields);
      expect(customer.roles, ['customer']);
      expect(customer.language, 'ckb');
      await expectLater(
        client.register(fields),
        apiError('validation_error', 'email', 'unique'),
      );
      await expectLater(
        client.register({...fields, 'password': '1234'}),
        apiError('validation_error', 'email', 'unique'),
      );
      expect((await client.saveLanguage('ar')).language, 'ar');
      await expectLater(client.users(), apiError('permission_denied'));

      // An expired access token is refreshed without the caller noticing.
      final refresh = store.values['refresh'];
      store.values['access'] = 'broken';
      final restored = ApiClient(store: store);
      await restored.restore();
      expect((await restored.me()).id, customer.id);
      expect(store.values['refresh'], isNot(refresh));
      final lastRefresh = store.values['refresh']!;
      await restored.logout();
      expect(store.values, isEmpty);
      // The server, not only the app, must refuse the logged-out token.
      final replay = MemoryStore()..values['refresh'] = lastRefresh;
      final stolen = ApiClient(store: replay);
      await stolen.restore();
      await expectLater(stolen.me(), apiError('token_not_valid'));
      expect(replay.values, isEmpty);

      // A short-lived access token expires naturally and is replaced.
      if (_expirySeconds > 0) {
        final waiting = MemoryStore();
        final expiring = ApiClient(store: waiting);
        await expiring.login(customer.email, _password);
        final before = waiting.values['refresh'];
        await Future<void>.delayed(const Duration(seconds: _expirySeconds + 2));
        final answers = await Future.wait([expiring.me(), expiring.me()]);
        expect(answers.map((a) => a.id), [customer.id, customer.id]);
        expect(waiting.values['refresh'], isNot(before));
      }

      await expectLater(
        client.login(customer.email, 'wrong-password'),
        apiError('invalid_credentials'),
      );

      // Administration.
      final root = ApiClient(store: MemoryStore());
      final me = await root.login(_email, _password);
      expect(me.isSuperAdmin, isTrue);
      expect(me.permissions, hasLength(4));

      // An account made here has no password: only its holder can set one (`live_email_test.dart` does).
      final invited = await root.createUser({
        'full_name': 'Live Invited',
        'email': 'invited$stamp@example.test',
        'phone_number': phone(4),
        'preferred_language': 'en',
      });
      await expectLater(
        ApiClient(store: MemoryStore()).login(invited.email, _password),
        apiError('invalid_credentials'),
      );

      // The rest needs an account that can sign in.
      final managedId = (await ApiClient(store: MemoryStore()).register({
        'full_name': 'Live Managed',
        'email': 'managed$stamp@example.test',
        'phone_number': phone(2),
        'password': _password,
        'preferred_language': 'en',
      })).id;
      final created = await root.updateUser(managedId, {'is_artisan': true});
      expect(created.roles, ['customer', 'artisan']);
      expect(created.status, 'active');
      final found = await root.users(search: 'managed$stamp', role: 'artisan');
      expect(found.results.single.id, created.id);

      final updated = await root.updateUser(created.id, {
        'full_name': 'Renamed',
        'is_driver': true,
        'status': 'suspended',
      });
      expect(updated.status, 'suspended');
      expect(updated.isDriver, isTrue);
      await expectLater(
        root.setAdmin(created.id, []),
        apiError('validation_error', 'non_field_errors', 'role_conflict'),
      );
      // Deactivation blocks sign-in and old sessions; activation restores sign-in
      // but not the old session.
      await root.updateUser(created.id, {'status': 'active'});
      final managedStore = MemoryStore();
      final managed = ApiClient(store: managedStore);
      await managed.login(created.email, _password);
      final oldRefresh = managedStore.values['refresh']!;
      await root.updateUser(created.id, {'status': 'inactive'});
      await expectLater(
        managed.login(created.email, _password),
        apiError('invalid_credentials'),
      );
      await root.updateUser(created.id, {'status': 'active'});
      final revived = ApiClient(
        store: MemoryStore()..values['refresh'] = oldRefresh,
      );
      await revived.restore();
      await expectLater(revived.me(), apiError('token_not_valid'));
      expect((await managed.login(created.email, _password)).id, created.id);

      await root.deleteUser(created.id);
      expect((await root.user(created.id)).isDeleted, isTrue);
      await expectLater(
        root.deleteUser(created.id),
        apiError('validation_error', 'non_field_errors', 'account_deleted'),
      );

      final admin = await root.createAdmin({
        'full_name': 'Live Admin',
        'email': 'admin$stamp@example.test',
        'phone_number': phone(3),
        'password': _password,
        'preferred_language': 'en',
        'permissions': ['manage_users'],
      });
      expect(admin.permissions, ['manage_users']);
      final asAdmin = ApiClient(store: MemoryStore());
      expect((await asAdmin.login(admin.email, _password)).permissions, [
        'manage_users',
      ]);
      await expectLater(
        asAdmin.updateUser(customer.id, {'is_artisan': true}),
        apiError('permission_denied'),
      );
      await expectLater(asAdmin.auditLogs(), apiError('permission_denied'));
      expect((await root.setAdmin(admin.id, ['manage_drivers'])).permissions, [
        'manage_drivers',
      ]);
      expect(
        (await root.admins()).results.map((a) => a.id),
        contains(admin.id),
      );
      await root.revokeAdmin(admin.id);
      await expectLater(asAdmin.users(), apiError('permission_denied'));

      final audit = await root.auditLogs(pageSize: 5);
      expect(audit.results.first.action, 'admin_role_revoked');
      expect(audit.count, greaterThan(5));
      await expectLater(root.users(page: 99), apiError('not_found'));
    },
    skip: _email.isEmpty ? 'needs a disposable server' : false,
    timeout: const Timeout(Duration(minutes: 2)),
  );
}
