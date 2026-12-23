/// Email verification, forgotten passwords, activation and recovery disputes in the app (Phase A.4b).
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/messages.dart';
import 'package:dastkar/models.dart';
import 'package:dastkar/screens/audit.dart' show AuditTile;
import 'package:dastkar/screens/chat.dart' show ChatScreen, ChatTarget;
import 'package:dastkar/screens/shell.dart' show RecoveryWarningPages;
import 'package:dastkar/theme.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/widgets.dart' show closePage, replacePage;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'account_test.dart' show end, field, fill, submit, typed;
import 'app_test.dart' show openSection, phone, pumpApp, tapText;
import 'fake_messaging.dart';
import 'fakes.dart';

/// Keeps what was sent and answers as the server would.
class Server {
  final sent = <({String path, Map<String, dynamic> body, String? token})>[];
  final next = <String, http.Response>{}; // one answer instead of the ordinary one
  final lost = <String>{}; // the next answer for this path never arrives
  int requests = 0;

  List<String> get paths => [for (final call in sent) call.path];

  Future<http.Response> call(http.Request request) async {
    final path = request.url.path.replaceFirst('/api/', '');
    if (path.startsWith('catalog/') || path == 'products/' || path == 'shops/') return guestServer(request);
    if (!path.startsWith('auth/')) return failure('not_found', 404);
    sent.add((
      path: path,
      body: request.body.isEmpty ? {} : jsonDecode(request.body) as Map<String, dynamic>,
      token: request.headers['authorization'],
    ));
    if (lost.remove(path)) throw http.ClientException('gone');
    if (next.remove(path) case final answer?) return answer;
    return switch (path) {
      'auth/password/forgot/' => json({'request': 'req-${++requests}'}),
      'auth/password/reset/' || 'auth/email/send-code/' => json({}),
      'auth/email/verify/' => json(person(email: 'verified')),
      'auth/recovery/dispute/' => json({'disputed': true}),
      'auth/login/' => json({'user': account(), 'access': 'a2', 'refresh': 'r2'}),
      _ => failure('not_found', 404),
    };
  }
}

const resetKey = 'password_reset';

/// A profile as the server gives it to its owner.
Map<String, Object?> person({String? email = 'unverified', bool recovery = false, List<String> roles = const ['customer']}) =>
    {...account(roles: roles), 'email_status': ?email, 'recovery_open': recovery};

/// The signed-in app. [user] is what `auth/me/` answers; change it to change what the server says.
Future<Session> signedIn(WidgetTester tester, Server server, Map<String, Object?> user, {bool profile = false}) async {
  phone(tester);
  final session = await fakeSession(server.call, user: user);
  await pumpApp(tester, session);
  if (profile) await openSection(tester, T.profile.en);
  return session;
}

String saved(Duration age, {String request = 'req-0', String email = 'sara@example.com'}) =>
    jsonEncode({'email': email, 'request': request, 'at': DateTime.now().subtract(age).toIso8601String()});

/// The signed-out app on the forgotten-password screen.
Future<Session> forgotScreen(WidgetTester tester, Server server, {MemoryStore? store}) async {
  phone(tester);
  final session = await fakeSession(server.call, store: store);
  await pumpApp(tester, session);
  await tapText(tester, T.signIn.en);
  await tapText(tester, T.forgotPassword.en);
  return session;
}

String told(T key, [String? n]) => n == null ? key.en : key.en.replaceAll('{n}', ltr(n));

Future<void> askFor(WidgetTester tester, String email) async {
  await fill(tester, T.email, email);
  await submit(tester, T.resetSendCode);
}

Future<void> enter(WidgetTester tester, String code, String password) async {
  await fill(tester, T.codeLabel, code);
  await fill(tester, T.accNewPassword, password);
  await fill(tester, T.accRepeatPassword, password);
  await submit(tester, T.resetSubmit);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized(); // the session clears the picture cache

  group('a forgotten password', () {
    test('forgot and reset are sent without a token', () async {
      final server = Server();
      final session = await fakeSession(server.call, user: account());
      await session.api.forgotPassword('sara@example.com');
      await session.api.resetPassword('req-1', '12345678', 'a long passphrase');
      expect(server.sent.map((c) => c.token), [null, null]);
      expect(server.sent[0].body, {'email': 'sara@example.com'});
      expect(server.sent[1].body, {'request': 'req-1', 'code': '12345678', 'new_password': 'a long passphrase'});
    });

    test('an unfinished reset keeps only the address, the request number and the time, until it is used', () async {
      final server = Server();
      final store = MemoryStore();
      final session = await fakeSession(server.call, store: store);
      final pending = await session.askReset('sara@example.com');
      expect(pending, (email: 'sara@example.com', request: 'req-1'));
      expect((jsonDecode(store.values[resetKey]!) as Map).keys, unorderedEquals(['email', 'request', 'at']));
      await session.finishReset(pending.request, '12345678', 'a long passphrase');
      expect(store.values, isNot(contains(resetKey)));
    });

    test('a fresh one outlives a restart of the app, signed out', () async {
      final store = MemoryStore()..values[resetKey] = saved(const Duration(minutes: 14));
      final session = await fakeSession(Server().call, store: store);
      expect(session.status, SessionStatus.signedOut);
      expect(await session.pendingReset(), (email: 'sara@example.com', request: 'req-0'));
    });

    for (final (name, value) in [
      ('older than 15 minutes', saved(const Duration(minutes: 16))),
      ('from the future', saved(const Duration(hours: -1))),
      ('not ours', 'not json'),
      ('incomplete', '{"email": "sara@example.com"}'),
    ]) {
      test('one that is $name is thrown away at start', () async {
        final store = MemoryStore()..values[resetKey] = value;
        final session = await fakeSession(Server().call, store: store);
        expect(store.values, isNot(contains(resetKey)));
        expect(await session.pendingReset(), isNull);
      });
    }

    test('signing in drops it', () async {
      final store = MemoryStore()..values[resetKey] = saved(Duration.zero);
      final session = await fakeSession(Server().call, store: store);
      await session.login('sara@example.com', 'a long passphrase');
      expect(store.values, isNot(contains(resetKey)));
    });

    test('a new request that is refused or unanswered keeps the old one', () async {
      final server = Server();
      final store = MemoryStore()..values[resetKey] = saved(const Duration(minutes: 1));
      final session = await fakeSession(server.call, store: store);
      server.next['auth/password/forgot/'] = failure('throttled', 429);
      await expectLater(session.askReset('sara@example.com'), throwsA(isA<ApiError>()));
      server.lost.add('auth/password/forgot/');
      await expectLater(session.askReset('sara@example.com'), throwsA(isA<ApiError>()));
      expect((await session.pendingReset())!.request, 'req-0');
    });

    test('email being off is a refusal, not an unanswered request', () {
      expect(const ApiError('email_unavailable', status: 503).refused, isTrue);
      expect(const ApiError('server_error', status: 500).refused, isFalse);
    });
  });

  group('the forgotten-password screen', () {
    test('its button says exactly what the invitation email says to choose', () {
      final mail = File('../backend/accounts/mail_text.py').readAsStringSync();
      final invite = mail.substring(mail.indexOf('"invite"'), mail.indexOf('"recovered"'));
      final quoted = [for (final m in RegExp('[“«](.+?)[”»]').allMatches(invite)) m[1]];
      expect(quoted, [T.forgotPassword.en, T.forgotPassword.ckb, T.forgotPassword.ar]);
    });

    testWidgets('asks for a code, says nothing was surely sent, sets the password and returns to sign-in', (tester) async {
      final server = Server();
      final store = MemoryStore();
      await forgotScreen(tester, server, store: store);
      await askFor(tester, 'sara@example.com');
      expect(find.text(told(T.resetMaybeSent, 'sara@example.com')), findsOneWidget);
      await enter(tester, '١٢٣٤ 5678', 'a long passphrase'); // Arabic digits and a space
      expect(server.sent.last.body, {'request': 'req-1', 'code': '12345678', 'new_password': 'a long passphrase'});
      expect(find.text(T.resetDone.en), findsOneWidget);
      expect(typed(tester, T.email), 'sara@example.com');
      expect(typed(tester, T.password), '');
      expect(store.values, isNot(contains(resetKey)));
      await end(tester);
    });

    testWidgets('opens on the code after the app was closed', (tester) async {
      final server = Server();
      final store = MemoryStore()..values[resetKey] = saved(const Duration(minutes: 3));
      await forgotScreen(tester, server, store: store);
      expect(find.text(told(T.resetMaybeSent, 'sara@example.com')), findsOneWidget);
      await enter(tester, '12345678', 'a long passphrase');
      expect(server.sent.single.body['request'], 'req-0');
      await end(tester);
    });

    testWidgets('a wrong code and a weak password are said by their fields, and the request is kept', (tester) async {
      final server = Server();
      final store = MemoryStore();
      await forgotScreen(tester, server, store: store);
      await askFor(tester, 'sara@example.com');
      await enter(tester, '1234', 'a long passphrase');
      expect(find.text(T.codeFormat.en), findsOneWidget);
      server.next['auth/password/reset/'] = failure('validation_error', 400, codes: {'code': ['invalid_code']});
      await enter(tester, '12345678', 'a long passphrase');
      expect(find.text(T.errCode.en), findsOneWidget);
      server.next['auth/password/reset/'] = failure('validation_error', 400, codes: {'new_password': ['password_too_common']});
      await enter(tester, '12345678', 'a long passphrase');
      expect(find.text(T.passwordCommon.en), findsOneWidget);
      expect(store.values, contains(resetKey));
      await end(tester);
    });

    testWidgets('an unanswered reset is not sent again, and the advice stays', (tester) async {
      final server = Server();
      await forgotScreen(tester, server);
      await askFor(tester, 'sara@example.com');
      server.lost.add('auth/password/reset/');
      await enter(tester, '12345678', 'a long passphrase');
      await tester.pump(const Duration(seconds: 30));
      expect(server.paths.where((p) => p == 'auth/password/reset/'), hasLength(1));
      expect(find.text(T.resetUnconfirmed.en), findsOneWidget);
      server.next['auth/password/reset/'] = failure('validation_error', 400, codes: {'code': ['invalid_code']});
      await submit(tester, T.resetSubmit);
      expect(find.text(T.resetUnconfirmed.en), findsOneWidget);
      expect(find.text(T.errCode.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('an unanswered request says to ask again', (tester) async {
      final server = Server()..lost.add('auth/password/forgot/');
      final store = MemoryStore();
      await forgotScreen(tester, server, store: store);
      await askFor(tester, 'sara@example.com');
      expect(find.text(T.resetAskAgain.en), findsOneWidget);
      expect(field(T.codeLabel), findsNothing);
      expect(store.values, isNot(contains(resetKey)));
      await end(tester);
    });

    testWidgets('a limit on asking leaves the code that was already sent usable', (tester) async {
      final server = Server();
      await forgotScreen(tester, server);
      await askFor(tester, 'sara@example.com');
      await tapText(tester, T.resetNewCode.en);
      expect(typed(tester, T.email), 'sara@example.com');
      server.next['auth/password/forgot/'] = json(
        {'error': {'code': 'throttled', 'message': 'server text'}},
        429,
        {'retry-after': '82800'},
      );
      await submit(tester, T.resetSendCode);
      expect(find.text(told(T.throttledHours, '23')), findsOneWidget);
      await tapText(tester, T.resetHaveCode.en);
      await enter(tester, '12345678', 'a long passphrase');
      expect(server.sent.last.body['request'], 'req-1');
      expect(find.text(T.resetDone.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('a server without email says so', (tester) async {
      final server = Server()..next['auth/password/forgot/'] = failure('email_unavailable', 503);
      await forgotScreen(tester, server);
      await askFor(tester, 'sara@example.com');
      expect(find.text(T.emailUnavailable.en), findsOneWidget);
      expect(find.text(T.resetAskAgain.en), findsNothing);
      await end(tester);
    });
  });

  testWidgets('each refusal about email and activation has its own words', (tester) async {
    late BuildContext context;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (c) {
            context = c;
            return const SizedBox();
          },
        ),
      ),
    );
    ApiError invalid(String field, String code) => ApiError('validation_error', status: 400, fieldCodes: {field: [code]});
    for (final (error, message) in [
      (invalid('non_field_errors', 'already_verified'), T.errAlreadyVerified),
      (invalid('non_field_errors', 'activation_required'), T.errActivation),
      (const ApiError('recovery_required', status: 403), T.errOwnerCheck),
      (const ApiError('email_unavailable', status: 503), T.emailUnavailable),
    ]) {
      expect(errorText(context, error), message.en, reason: '$error');
    }
    // Refused at the field: an Admin moving the address of an account nobody has activated.
    expect(fieldError(context, invalid('email', 'recovery_pending'), 'email'), T.errRecoveryPending.en);
    expect(fieldError(context, invalid('code', 'invalid_code'), 'code'), T.errCode.en);
  });

  // The server answers the same whether or not it will send anything, so no message may promise an email.
  test('no email message promises delivery', () {
    const asked = [T.resetExplain, T.resetSendCode, T.resetMaybeSent, T.verifyExplain, T.verifyMaybeSent, T.resetAskAgain, T.inviteExplain, T.userInvited];
    final promises = [
      RegExp(r'\b(sent|on its way|should arrive|will (arrive|be (sent|emailed))|send me|to get a code)\b', caseSensitive: false),
      RegExp('لە ڕێگەدایە|دەبێت بەم زووانە|بۆم بنێرە|کۆدێکم بۆ بنێرە|وەرگرتنی کۆدێک'),
      RegExp('في الطريق|سيُرسل|سيصل|المفترض أن يصل|أرسل لي|لتصلك'),
    ];
    for (final key in asked) {
      for (final (language, promise) in [for (var i = 0; i < 3; i++) (AppLanguage.values[i], promises[i])]) {
        expect(promise.hasMatch(key.text(language)), isFalse, reason: '${key.name} in ${language.code}: ${key.text(language)}');
      }
    }
    // What follows a request says that nothing may come.
    for (final key in [T.resetMaybeSent, T.verifyMaybeSent]) {
      expect(key.en, contains(' may '), reason: key.name);
      expect(key.ckb, contains('لەوانەیە'), reason: key.name);
      expect(key.ar, contains('قد '), reason: key.name);
    }
  });

  group('the audit history of verification and recovery', () {
    /// One entry exactly as the server writes it, on screen.
    Future<void> show(WidgetTester tester, Map<String, Object?> changes, [AppLanguage language = AppLanguage.en]) async {
      final entry = AuditEntry.fromJson({
        'id': 1,
        'action': 'account_updated',
        'actor': null,
        'target': {'email': 'sara@example.com'},
        'object_type': '',
        'object_id': null,
        'changes': changes,
        'created_at': '2026-12-23T10:00:00+03:00',
      });
      await tester.pumpWidget(const SizedBox());
      await tester.pumpWidget(
        MaterialApp(
          locale: language.locale,
          supportedLocales: [for (final l in AppLanguage.values) l.locale],
          localizationsDelegates: appLocalizationsDelegates,
          home: Scaffold(body: AuditTile(entry)),
        ),
      );
      await tester.pumpAndSettle();
    }

    String line(T label, String value, [AppLanguage language = AppLanguage.en]) => '${label.text(language)}: $value';

    testWidgets('a verified address', (tester) async {
      await show(tester, {'email_verified': [false, true]});
      expect(find.text(T.emailVerified.en), findsOneWidget);
      expect(find.text(line(T.emailVerified, '${T.no.en} » ${T.yes.en}')), findsOneWidget);
      expect(find.text(T.actionUpdated.en), findsNothing);
    });

    testWidgets('a recovery from its start to its end', (tester) async {
      await show(tester, {'recovery': [null, 'started'], 'evidence': ['photo-id', 'phone-call'], 'no_verified_address': true});
      expect(find.text(T.auditRecoveryStarted.en), findsOneWidget);
      expect(find.text(line(T.auditChecks, '${T.auditPhotoId.en}, ${T.auditPhoneCall.en}')), findsOneWidget);
      expect(find.text(T.auditNoWarning.en), findsOneWidget);
      await show(tester, {'recovery': ['pending', 'disputed']});
      expect(find.text(T.auditRecoveryDisputed.en), findsOneWidget);
      await show(tester, {'recovery': ['pending', 'cancelled']});
      expect(find.text(T.auditRecoveryCancelled.en), findsOneWidget);
      await show(tester, {
        'recovery': ['disputed', 'finished'],
        'email': ['old@example.com', 'new@example.com'],
        'credentials_reset': [false, true],
        'dispute_reviewed': true,
      });
      expect(find.text(T.auditRecoveryFinished.en), findsOneWidget);
      expect(find.textContaining('old@example.com'), findsOneWidget);
      expect(find.text(T.auditCheckedAgain.en), findsOneWidget);
    });

    testWidgets('in Arabic and Kurdish, with the checks named', (tester) async {
      for (final language in [AppLanguage.ar, AppLanguage.ckb]) {
        await show(tester, {'recovery': [null, 'started'], 'evidence': ['photo-id', 'order-facts']}, language);
        expect(find.text(T.auditRecoveryStarted.text(language)), findsOneWidget);
        expect(
          find.text(line(T.auditChecks, '${T.auditPhotoId.text(language)}، ${T.auditOrderFacts.text(language)}', language)),
          findsOneWidget,
        );
      }
    });

    testWidgets('a first password set with an emailed code keeps its plain title', (tester) async {
      await show(tester, {'credentials_reset': [false, true], 'email_verified': [false, true]});
      expect(find.text(T.actionUpdated.en), findsOneWidget);
      expect(find.text(line(T.emailVerified, '${T.no.en} » ${T.yes.en}')), findsOneWidget);
    });
  });

  group('email verification in Profile', () {
    testWidgets('an unverified customer is told and can verify with the code and the password', (tester) async {
      final server = Server();
      final user = person();
      await signedIn(tester, server, user, profile: true);
      expect(find.text(T.emailUnverified.en), findsOneWidget);
      await tapText(tester, T.verifyEmail.en);
      await tapText(tester, T.resetSendCode.en);
      expect(server.paths, ['auth/email/send-code/']);
      expect(server.sent.single.token, 'Bearer access-1');
      expect(find.text(told(T.verifyMaybeSent, 'sara@example.com')), findsOneWidget);
      await fill(tester, T.codeLabel, '۱۲۳۴۵۶۷۸');
      expect(typed(tester, T.codeLabel), '12345678', reason: 'shown in Western digits, as typed');
      await fill(tester, T.accCurrentPassword, 'my password');
      await submit(tester, T.verifyEmail);
      expect(server.sent.last.body, {'code': '12345678', 'current_password': 'my password'});
      expect(find.text(T.verifyDone.en), findsOneWidget);
      expect(find.text(T.emailVerified.en), findsOneWidget);
      expect(find.text(T.verifyEmail.en), findsNothing);
      await end(tester);
    });

    testWidgets('a code already received can be entered without asking for another, even at the sending limit', (tester) async {
      final server = Server()..next['auth/email/send-code/'] = failure('throttled', 429);
      await signedIn(tester, server, person(), profile: true);
      await tapText(tester, T.verifyEmail.en);
      await tapText(tester, T.resetSendCode.en);
      expect(find.text(T.throttledLater.en), findsOneWidget);
      await fill(tester, T.codeLabel, '12345678');
      await fill(tester, T.accCurrentPassword, 'my password');
      await submit(tester, T.verifyEmail);
      expect(find.text(T.verifyDone.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('a wrong code or password is said by its field', (tester) async {
      final server = Server();
      await signedIn(tester, server, person(), profile: true);
      await tapText(tester, T.verifyEmail.en);
      for (final (codes, message) in [
        ({'code': ['invalid_code']}, T.errCode),
        ({'current_password': ['wrong_password']}, T.accWrongPassword),
      ]) {
        server.next['auth/email/verify/'] = failure('validation_error', 400, codes: codes);
        await fill(tester, T.codeLabel, '12345678');
        await fill(tester, T.accCurrentPassword, 'my password');
        await submit(tester, T.verifyEmail);
        expect(find.text(message.en), findsOneWidget);
        expect(typed(tester, T.accCurrentPassword), '', reason: 'a secret does not stay once sent');
      }
      await end(tester);
    });

    testWidgets('an unanswered verification is checked against the profile', (tester) async {
      final server = Server();
      final user = person();
      await signedIn(tester, server, user, profile: true);
      await tapText(tester, T.verifyEmail.en);
      await fill(tester, T.codeLabel, '12345678');
      await fill(tester, T.accCurrentPassword, 'my password');
      server.lost.add('auth/email/verify/');
      user['email_status'] = 'verified'; // it was applied; only the answer was lost
      await submit(tester, T.verifyEmail);
      expect(server.paths, ['auth/email/verify/']);
      expect(find.text(T.emailVerified.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('an account the owner must check first is told so', (tester) async {
      await signedIn(tester, Server(), person(email: 'unchecked'), profile: true);
      expect(find.text(T.errOwnerCheck.en), findsOneWidget);
      expect(find.text(T.verifyEmail.en), findsNothing);
      await end(tester);
    });

    for (final role in ['admin', 'super_admin']) {
      testWidgets('$role sees nothing about verification or recovery', (tester) async {
        phone(tester);
        final session = await fakeSession(
          (request) async => request.url.path.startsWith('/api/admin/') ? json(page([])) : failure('not_found', 404),
          user: person(roles: [role]),
        );
        await pumpApp(tester, session);
        await openSection(tester, T.profile.en);
        for (final text in [T.emailUnverified, T.emailVerified, T.verifyEmail, T.recoveryObject]) {
          expect(find.text(text.en), findsNothing);
        }
        await end(tester);
      });
    }
  });

  group('a recovery of the account', () {
    testWidgets('is announced on every section, and objecting takes the password', (tester) async {
      final server = Server();
      await signedIn(tester, server, person(recovery: true));
      expect(find.text(T.recoveryBanner.en), findsOneWidget);
      await openSection(tester, T.profile.en);
      expect(find.text(T.recoveryBanner.en), findsOneWidget);
      await tapText(tester, T.recoveryObject.en);
      expect(server.paths, isEmpty, reason: 'opening the screen objects to nothing');
      server.next['auth/recovery/dispute/'] = failure('validation_error', 400, codes: {'current_password': ['wrong_password']});
      await fill(tester, T.accCurrentPassword, 'not mine');
      await submit(tester, T.recoveryObject);
      expect(find.text(T.accWrongPassword.en), findsOneWidget);
      await fill(tester, T.accCurrentPassword, 'my password');
      await submit(tester, T.recoveryObject);
      expect(server.sent.last.body, {'current_password': 'my password'});
      expect(find.text(T.recoveryObjected.en), findsOneWidget); // said once
      // Still open on the server, so the banner stays.
      expect(find.text(T.recoveryBanner.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('one opened after an objection can be objected to, even if the app never saw it closed', (tester) async {
      final server = Server();
      final user = person(recovery: true);
      final session = await signedIn(tester, server, user);
      await tapText(tester, T.recoveryObject.en);
      await fill(tester, T.accCurrentPassword, 'my password');
      await submit(tester, T.recoveryObject);
      // The owner closed that one and another was asked for: to the profile, nothing changed.
      await session.refreshUser();
      await tester.pumpAndSettle();
      expect(find.text(T.recoveryBanner.en), findsOneWidget);
      expect(find.text(T.recoveryObject.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('goes when the owner has closed it', (tester) async {
      final server = Server();
      final user = person(recovery: true);
      final session = await signedIn(tester, server, user);
      user['recovery_open'] = false;
      await session.refreshUser();
      await tester.pumpAndSettle();
      expect(find.text(T.recoveryBanner.en), findsNothing);
      await end(tester);
    });

    testWidgets('closed just before the objection: said, and the banner goes', (tester) async {
      final server = Server()..next['auth/recovery/dispute/'] = json({'disputed': false});
      final user = person(recovery: true);
      await signedIn(tester, server, user);
      await tapText(tester, T.recoveryObject.en);
      await fill(tester, T.accCurrentPassword, 'my password');
      user['recovery_open'] = false;
      await submit(tester, T.recoveryObject);
      expect(find.text(T.recoveryNone.en), findsOneWidget);
      expect(find.text(T.recoveryBanner.en), findsNothing);
      expect(find.text(T.recoveryObjected.en), findsNothing);
      expect(find.text(T.recoveryObject.en), findsNothing);
      await end(tester);
    });

    testWidgets('fits a small phone with large text, and offers no way to dismiss it', (tester) async {
      for (final language in AppLanguage.values) {
        tester.platformDispatcher.textScaleFactorTestValue = 2;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        phone(tester, const Size(320, 568));
        final session = await fakeSession(
          Server().call,
          user: {...person(recovery: true), 'preferred_language': language.code},
          language: language.code,
        );
        await end(tester);
        await pumpApp(tester, session);
        await openSection(tester, T.profile.text(language));
        expect(tester.takeException(), isNull, reason: language.code);
        expect(find.text(T.recoveryObject.text(language)), findsOneWidget);
        expect(find.byType(CloseButton), findsNothing);
      }
      await end(tester);
    });
  });

  group('an account made by an Admin', () {
    /// The create form, opened from the user list by [role].
    Future<List<http.Request>> createForm(WidgetTester tester, String role, {bool admins = false, http.Response? answer}) async {
      phone(tester);
      final log = <http.Request>[];
      final session = await fakeSession((request) async {
        log.add(request);
        if (request.method == 'POST') return answer ?? json(account(id: 9), 201);
        if (request.url.path.startsWith('/api/admin/users/9') || request.url.path.startsWith('/api/admin/admins/9')) {
          return json(account(id: 9));
        }
        return json(page([]));
      }, user: account(id: 2, roles: [role], permissions: ['manage_users']));
      await pumpApp(tester, session);
      await openSection(tester, (admins ? T.admins : T.users).en);
      await tapText(tester, (admins ? T.createAdmin : T.createUser).en);
      return log;
    }

    testWidgets('has no password field, and says how one is chosen', (tester) async {
      await createForm(tester, 'admin');
      expect(field(T.initialPassword), findsNothing);
      expect(find.text(T.inviteExplain.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('an Admin account still gets its initial password', (tester) async {
      final log = await createForm(tester, 'super_admin', admins: true);
      await fill(tester, T.fullName, 'New Admin');
      await fill(tester, T.email, 'new@example.com');
      await fill(tester, T.phone, '07501112222');
      await fill(tester, T.initialPassword, 'a long passphrase');
      await submit(tester, T.createAdmin);
      final sent = log.lastWhere((r) => r.method == 'POST');
      expect((jsonDecode(sent.body) as Map)['password'], 'a long passphrase');
      expect(find.text(T.userCreated.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('is not made while the server has no email, and that is said', (tester) async {
      await createForm(tester, 'admin', answer: failure('email_unavailable', 503));
      await fill(tester, T.fullName, 'New Person');
      await fill(tester, T.email, 'new@example.com');
      await fill(tester, T.phone, '07501112222');
      await submit(tester, T.createUser);
      expect(find.text(T.emailUnavailable.en), findsOneWidget);
      await end(tester);
    });
  });

  group('the recovery warning on every page', () {
    final warning = find.text(T.recoveryBanner.en);
    final object = find.widgetWithText(FilledButton, T.recoveryObject.en);

    testWidgets('stays on pages opened over the sections', (tester) async {
      await signedIn(tester, Server(), person(recovery: true), profile: true);
      for (final page in [T.accEdit, T.accPassword, T.accSignOutOthers]) {
        await tapText(tester, page.en);
        expect(find.byType(NavigationBar), findsNothing, reason: 'a page over the frame');
        expect(warning, findsOneWidget, reason: page.name);
        expect(object, findsOneWidget, reason: page.name);
        await tester.pageBack();
        await tester.pumpAndSettle();
      }
      await end(tester);
    });

    testWidgets('is covered by a dialog like the rest of the page', (tester) async {
      await signedIn(tester, Server(), person(recovery: true), profile: true);
      await tapText(tester, T.logOut.en);
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(object.hitTestable(), findsNothing);
      await tapText(tester, T.staySignedIn.en);
      expect(object.hitTestable(), findsOneWidget);
      await end(tester);
    });

    testWidgets('offers no second objection screen over the first', (tester) async {
      await signedIn(tester, Server(), person(recovery: true));
      await tapText(tester, T.recoveryObject.en);
      expect(warning, findsOneWidget);
      expect(object, findsOneWidget, reason: "the screen's own button only");
      await end(tester);
    });

    testWidgets('comes and goes without losing what was typed', (tester) async {
      final user = person(recovery: false);
      final session = await signedIn(tester, Server(), user, profile: true);
      await tapText(tester, T.accEdit.en);
      await fill(tester, T.fullName, 'Half typed');
      for (final open in [true, false]) {
        user['recovery_open'] = open;
        await session.refreshUser();
        await tester.pumpAndSettle();
        expect(warning, open ? findsOneWidget : findsNothing);
        expect(typed(tester, T.fullName), 'Half typed');
      }
      await end(tester);
    });

    testWidgets('sits below the status bar and leaves room with the keyboard up', (tester) async {
      tester.view.padding = const FakeViewPadding(top: 40);
      await signedIn(tester, Server(), person(recovery: true), profile: true);
      await tapText(tester, T.accEdit.en);
      final bar = tester.getRect(find.byType(AppBar));
      expect(tester.getTopLeft(warning).dy, greaterThanOrEqualTo(40));
      expect(bar.height, kToolbarHeight, reason: 'the status bar is not left twice');
      tester.view.viewInsets = const FakeViewPadding(bottom: 320);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(tester.getRect(find.byType(AppBar)).top, lessThan(844 - 320 - kToolbarHeight - 100), reason: 'room for the form');
      await end(tester);
    });
  });

  testWidgets('a conversation under the warning fits a small phone with the keyboard up', (tester) async {
    phone(tester, const Size(320, 560));
    final chat = FakeChat('one')
      ..mine('hi')
      ..receive('word ' * 398);
    final session = await messagingSession(FakeMessaging([chat]), user: person(recovery: true));
    tester.view.viewInsets = const FakeViewPadding(bottom: 300);
    await tester.pumpWidget(
      MaterialApp(
        theme: appTheme(warm: true).copyWith(pageTransitionsTheme: RecoveryWarningPages(session)),
        localizationsDelegates: appLocalizationsDelegates,
        home: ChatScreen(session: session, target: const ChatTarget.conversation('one', shop: false)),
      ),
    );
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(tester.takeException(), isNull);
    expect(find.text(T.recoveryBanner.en), findsOneWidget);
    expect(chat.read, 0, reason: 'nothing under so little room counts as read');
    await tester.pumpWidget(const SizedBox());
    session.messaging.reset();
    await tester.pump(const Duration(seconds: 1));
  });

  group('a page that closes itself after waiting, with another page opened over it', () {
    testWidgets('a save that answers late closes its own form, not the objection screen', (tester) async {
      final answer = Completer<void>();
      final user = person(recovery: true);
      phone(tester);
      final session = await fakeSession((request) async {
        if (request.method != 'PATCH') return Server().call(request);
        await answer.future;
        return json({...user, 'full_name': 'Sara Renamed'});
      }, user: user);
      await pumpApp(tester, session);
      await openSection(tester, T.profile.en);
      await tapText(tester, T.accEdit.en);
      await fill(tester, T.fullName, 'Sara Renamed');
      await tester.ensureVisible(find.widgetWithText(FilledButton, T.save.en));
      await tester.tap(find.widgetWithText(FilledButton, T.save.en));
      await tester.pump();
      await tester.tap(find.widgetWithText(FilledButton, T.recoveryObject.en));
      for (var i = 0; i < 10; i++) {
        await tester.pump(const Duration(milliseconds: 100)); // the form behind goes on showing that it saves
      }
      answer.complete();
      await tester.pumpAndSettle();
      expect(find.text(T.recoveryExplain.en), findsOneWidget, reason: 'the objection screen is still there');
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.byType(NavigationBar), findsOneWidget, reason: 'the finished form is gone');
      expect(find.text('Sara Renamed'), findsOneWidget);
      await end(tester);
    });

    /// A page, [below], with another opened over it; what [below] answered its caller is kept.
    Future<(BuildContext, List<String?>)> twoPages(WidgetTester tester) async {
      late BuildContext below;
      late NavigatorState navigator;
      final answered = <String?>[];
      await tester.pumpWidget(
        MaterialApp(
          home: Builder(
            builder: (context) {
              navigator = Navigator.of(context);
              return const Text('home');
            },
          ),
        ),
      );
      unawaited(
        navigator
            .push<String>(
              MaterialPageRoute(
                builder: (context) {
                  below = context;
                  return const Scaffold(body: Text('below'));
                },
              ),
            )
            .then(answered.add),
      );
      await tester.pumpAndSettle();
      unawaited(navigator.push<void>(MaterialPageRoute(builder: (_) => const Scaffold(body: Text('over')))));
      await tester.pumpAndSettle();
      return (below, answered);
    }

    testWidgets('closePage takes only its own page away, and answers its caller', (tester) async {
      final (below, answered) = await twoPages(tester);
      closePage(below, 'done');
      await tester.pumpAndSettle();
      expect(find.text('over'), findsOneWidget);
      expect(answered, ['done']);
      Navigator.of(tester.element(find.text('over'))).pop();
      await tester.pumpAndSettle();
      expect(find.text('home'), findsOneWidget);
    });

    testWidgets('replacePage puts the new page under the one opened over', (tester) async {
      final (below, _) = await twoPages(tester);
      unawaited(replacePage<void>(below, MaterialPageRoute(builder: (_) => const Scaffold(body: Text('next')))));
      await tester.pumpAndSettle();
      expect(find.text('over'), findsOneWidget);
      Navigator.of(tester.element(find.text('over'))).pop();
      await tester.pumpAndSettle();
      expect(find.text('next'), findsOneWidget);
      expect(find.text('below'), findsNothing);
    });
  });

  group('the new screens in every language', () {
    for (final language in AppLanguage.values) {
      testWidgets('fit a small phone with large text and read the right way in ${language.code}', (tester) async {
        tester.platformDispatcher.textScaleFactorTestValue = 2;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        phone(tester, const Size(320, 568));
        final direction = language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl;
        String text(T key) => key.text(language);
        void check(String screen, T shown) {
          expect(tester.takeException(), isNull, reason: screen);
          expect(Directionality.of(tester.element(find.text(text(shown)).first)), direction, reason: screen);
        }

        // Signed out: both steps of a forgotten password.
        var session = await fakeSession(Server().call, language: language.code);
        await pumpApp(tester, session);
        await tapText(tester, text(T.signIn));
        await tapText(tester, text(T.forgotPassword));
        check('ask for a code', T.resetExplain);
        final email = find.byType(TextFormField).first;
        await tester.enterText(email, 'sara@example.com');
        await tapText(tester, text(T.resetSendCode));
        check('set a password', T.codeLabel);
        expect(tester.widget<EditableText>(find.byType(EditableText).first).textDirection, TextDirection.ltr);
        await end(tester);

        // Signed in: verification from Profile.
        final server = Server();
        session = await fakeSession(
          server.call,
          user: {...person(), 'preferred_language': language.code},
          language: language.code,
        );
        await pumpApp(tester, session);
        await openSection(tester, text(T.profile));
        check('profile', T.emailUnverified);
        await tapText(tester, text(T.verifyEmail));
        check('verify', T.verifyExplain);
        await end(tester);

        // An Admin making an account.
        session = await fakeSession(
          (request) async => json(page([])),
          user: {...account(roles: ['admin'], permissions: ['manage_users']), 'preferred_language': language.code},
          language: language.code,
        );
        await pumpApp(tester, session);
        await openSection(tester, text(T.users));
        await tapText(tester, text(T.createUser));
        check('create', T.inviteExplain);
        await end(tester);
      });
    }
  });
}
