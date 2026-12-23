/// Verification, a forgotten password, activation and a recovery dispute through the app's client and session against a
/// running server, reading the codes from Mailpit.
///
/// Skipped unless a *disposable* server with email on and its mail worker are running:
/// `flutter test test/live_email_test.dart --dart-define=LIVE_EMAIL=root@example.test --dart-define=LIVE_PASSWORD=...
/// --dart-define=API_URL=http://127.0.0.1:8001/api --dart-define=MAILPIT=http://127.0.0.1:8025`.
/// It creates accounts. The dispute runs only with `RECOVERY_EMAIL` naming an account (password `LIVE_PASSWORD`) for
/// which `manage.py recover_account start` was run.
library;

import 'dart:convert';
import 'dart:io' show HttpOverrides;

import 'package:dastkar/api.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'fakes.dart';

const _email = String.fromEnvironment('LIVE_EMAIL');
const _password = String.fromEnvironment('LIVE_PASSWORD');
const _mailpit = String.fromEnvironment('MAILPIT');
const _recovery = String.fromEnvironment('RECOVERY_EMAIL');
const _next = 'Another-Horse-47';

/// The newest message to [address] once there are [count] of them.
Future<String> mail(String address, int count) async {
  for (var i = 0; i < 80; i++) {
    final list = jsonDecode((await http.get(Uri.parse('$_mailpit/api/v1/messages?limit=200'))).body) as Map;
    final found = [
      for (final m in list['messages'] as List)
        if ((m['To'] as List).any((to) => to['Address'] == address)) m['ID'] as String,
    ]; // newest first
    if (found.length >= count) {
      final body = await http.get(Uri.parse('$_mailpit/api/v1/message/${found.first}'));
      return (jsonDecode(utf8.decode(body.bodyBytes)) as Map)['Text'] as String;
    }
    await Future<void>.delayed(const Duration(milliseconds: 500));
  }
  throw StateError('no email number $count arrived for $address');
}

/// A code stands alone on its line.
String code(String text) => RegExp(r'^(\d{8})\r?$', multiLine: true).firstMatch(text)![1]!;

Matcher refused(String apiCode, [String? field, String? fieldCode]) {
  var matcher = isA<ApiError>().having((e) => e.code, 'code', apiCode);
  if (field != null) matcher = matcher.having((e) => e.fieldCodes[field], field, contains(fieldCode));
  return throwsA(matcher);
}

Future<Session> app([MemoryStore? store]) async {
  final storage = store ?? MemoryStore();
  final session = Session(ApiClient(store: storage), storage);
  await session.start();
  return session;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized(); // the session clears the picture cache
  HttpOverrides.global = null; // and these requests are real
  final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
  String phone(int n) => '+9647$n${stamp.toString().padLeft(8, '0')}';

  test(
    'verification, forgotten password and activation',
    () async {
      final customer = 'mail$stamp@example.test';
      final store = MemoryStore();
      final client = ApiClient(store: store);
      var account = await client.register({
        'full_name': 'Live Mail',
        'email': customer,
        'phone_number': phone(5),
        'password': _password,
        'preferred_language': 'en',
      });
      expect(account.emailStatus, 'unverified');
      expect(account.recoveryOpen, isFalse);

      await client.sendEmailCode();
      final verification = code(await mail(customer, 1));
      await expectLater(client.verifyEmail(verification, 'not-the-password'), refused('validation_error', 'current_password', 'wrong_password'));
      final wrong = verification == '00000000' ? '00000001' : '00000000';
      await expectLater(client.verifyEmail(wrong, _password), refused('validation_error', 'code', 'invalid_code'));
      account = await client.verifyEmail(verification, _password);
      expect(account.emailStatus, 'verified');
      await expectLater(client.sendEmailCode(), refused('validation_error', 'non_field_errors', 'already_verified'));

      // Forgotten password, from a signed-out app that keeps only the address and the request number.
      final storage = MemoryStore();
      final signedOut = ApiClient(store: storage);
      final request = await signedOut.forgotPassword(customer);
      final reset = code(await mail(customer, 2));
      await expectLater(signedOut.resetPassword(request, reset, 'password'), refused('validation_error', 'new_password', 'password_too_common'));
      await signedOut.resetPassword(request, reset, _next);
      await expectLater(signedOut.resetPassword(request, reset, _next), refused('validation_error', 'code', 'invalid_code'));
      await expectLater(client.me(), refused('password_changed')); // every session ended
      expect(store.values, isEmpty);
      await expectLater(signedOut.login(customer, _password), refused('invalid_credentials'));
      expect((await signedOut.login(customer, _next)).emailStatus, 'verified');

      // An address nobody has is answered the same way.
      expect(await signedOut.forgotPassword('nobody$stamp@example.test'), isNotEmpty);

      // An account made by an Admin: invited without a password, activated through the same two steps.
      final root = ApiClient(store: MemoryStore());
      await root.login(_email, _password);
      final invited = 'invited-mail$stamp@example.test';
      await root.createUser({'full_name': 'Live Invited', 'email': invited, 'phone_number': phone(6), 'preferred_language': 'ar'});
      final invitation = await mail(invited, 1);
      expect(RegExp(r'\d{8}').hasMatch(invitation), isFalse, reason: 'an invitation holds no code');
      await expectLater(signedOut.login(invited, _next), refused('invalid_credentials'));
      final activation = await signedOut.forgotPassword(invited);
      await signedOut.resetPassword(activation, code(await mail(invited, 2)), _next);
      expect((await signedOut.login(invited, _next)).emailStatus, 'verified');
    },
    skip: _mailpit.isEmpty ? 'needs a disposable server with email and Mailpit' : false,
    timeout: const Timeout(Duration(minutes: 3)),
  );

  test(
    'a recovery is announced to its holder, who can object',
    () async {
      final session = await app();
      await session.login(_recovery, _password);
      expect(session.user!.recoveryOpen, isTrue);
      await expectLater(session.disputeRecovery('not-the-password'), refused('validation_error', 'current_password', 'wrong_password'));
      expect(await session.disputeRecovery(_password), isTrue);
      await session.refreshUser();
      expect(session.user!.recoveryOpen, isTrue, reason: 'on hold, not closed');
    },
    skip: _recovery.isEmpty ? 'needs a recovery started on the server' : false,
  );
}
