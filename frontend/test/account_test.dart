/// What people change about their own account, on screen (Phase A.3).
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/screens/profile.dart' show ProfileView;
import 'package:dastkar/session.dart';
import 'package:dastkar/widgets.dart' show AppField;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show openSection, phone, pumpApp, tapText;
import 'fakes.dart';
import 'messaging_test.dart' show host, settle;

/// Records what is sent and answers as the server would.
class Server {
  final paths = <String>[];
  final bodies = <Map<String, dynamic>>[];
  http.Response? next; // the answer to the next change, instead of the ordinary one
  Completer<void>? gate;
  String name = 'Sara Ahmed', email = 'sara@example.com';

  Future<http.Response> call(http.Request request) async {
    final path = request.url.path.replaceFirst('/api/', '');
    if (request.method == 'GET' || !path.startsWith('auth/')) return failure('not_found', 404);
    final body = jsonDecode(request.body) as Map<String, dynamic>;
    paths.add(path);
    bodies.add(body);
    await gate?.future;
    if (next case final answer?) {
      next = null;
      return answer;
    }
    if (path == 'auth/me/') {
      name = body['full_name'] as String? ?? name;
      email = body['email'] as String? ?? email;
      return json(account(name: name, email: email));
    }
    return json({'user': account(), 'access': 'a2', 'refresh': 'r2'});
  }
}

Future<Session> profile(
  WidgetTester tester,
  Server server, {
  List<String> roles = const ['customer'],
  AppLanguage language = AppLanguage.en,
  Size size = const Size(390, 844),
}) async {
  phone(tester, size);
  final session = await fakeSession(
    server.call,
    user: account(roles: roles, language: language.code),
    language: language.code,
  );
  await pumpApp(tester, session);
  await openSection(tester, T.profile.text(language));
  return session;
}

Finder field(T label, [AppLanguage language = AppLanguage.en]) => find.descendant(
  of: find.byWidgetPredicate((widget) => widget is AppField && widget.label == label.text(language)),
  matching: find.byType(TextFormField),
);

Future<void> fill(WidgetTester tester, T label, String text) async {
  await tester.ensureVisible(field(label));
  await tester.enterText(field(label), text);
  await tester.pump();
}

String typed(WidgetTester tester, T label) => tester.widget<TextFormField>(field(label)).controller!.text;

/// The screen's own button: it carries the same words as the profile entry that opened it.
Future<void> submit(WidgetTester tester, T label) async {
  final button = find.widgetWithText(FilledButton, label.en);
  await tester.ensureVisible(button);
  await tester.tap(button);
  await tester.pumpAndSettle();
}

/// Disposes the app, so that no polling timer outlives the test.
Future<void> end(WidgetTester tester) => tester.pumpWidget(const SizedBox());

void main() {
  for (final (roles, edits, password, note) in [
    (['customer'], true, true, null),
    (['customer', 'artisan'], true, true, null),
    (['customer', 'driver'], true, true, null),
    (['admin'], false, true, T.profileReadOnly),
    (['super_admin'], false, false, T.profileServer),
  ]) {
    testWidgets('$roles sees only what the server allows', (tester) async {
      await profile(tester, Server(), roles: roles);
      expect(find.text(T.sessTitle.en), findsOneWidget); // everyone sees their own signed-in devices
      expect(find.text(T.accEdit.en), edits ? findsOneWidget : findsNothing);
      expect(find.text(T.accPassword.en), password ? findsOneWidget : findsNothing);
      expect(find.text(T.accSignOutOthers.en), password ? findsOneWidget : findsNothing);
      for (final key in [T.profileReadOnly, T.profileServer]) {
        expect(find.text(key.en), key == note ? findsOneWidget : findsNothing);
      }
      await end(tester);
    });
  }

  group('editing details', () {
    testWidgets('a name alone is sent alone, without asking for the password', (tester) async {
      final server = Server();
      final session = await profile(tester, server);
      await tapText(tester, T.accEdit.en);
      await fill(tester, T.fullName, 'Sara Karim');
      expect(field(T.accCurrentPassword), findsNothing);
      await submit(tester, T.save);
      expect(server.paths, ['auth/me/']);
      expect(server.bodies.single, {'full_name': 'Sara Karim'});
      expect(session.user!.fullName, 'Sara Karim');
      expect(find.text(T.saved.en), findsOneWidget);
      expect(find.text('Sara Karim'), findsOneWidget); // back on the profile
      await end(tester);
    });

    testWidgets('a new email asks for the current password', (tester) async {
      final server = Server();
      await profile(tester, server);
      await tapText(tester, T.accEdit.en);
      await fill(tester, T.email, 'new@example.com');
      await submit(tester, T.save);
      expect(server.paths, isEmpty);
      expect(find.text(T.required.en), findsOneWidget);
      await fill(tester, T.accCurrentPassword, 'pw');
      await submit(tester, T.save);
      expect(server.bodies.single, {'email': 'new@example.com', 'current_password': 'pw'});
      await end(tester);
    });

    testWidgets('saving nothing sends nothing', (tester) async {
      final server = Server();
      await profile(tester, server);
      await tapText(tester, T.accEdit.en);
      await fill(tester, T.email, 'SARA@example.com');
      await submit(tester, T.save);
      expect(server.paths, isEmpty);
      expect(field(T.fullName), findsNothing);
      await end(tester);
    });

    testWidgets('what the server refuses is shown under its field', (tester) async {
      final server = Server();
      await profile(tester, server);
      await tapText(tester, T.accEdit.en);
      await fill(tester, T.email, 'taken@example.com');
      await fill(tester, T.accCurrentPassword, 'no');
      server.next = failure('validation_error', 400, codes: {'current_password': ['wrong_password']});
      await submit(tester, T.save);
      expect(find.text(T.accWrongPassword.en), findsOneWidget);
      expect(typed(tester, T.accCurrentPassword), isEmpty); // a secret does not stay once sent
      expect(typed(tester, T.email), 'taken@example.com');
      await fill(tester, T.accCurrentPassword, 'pw');
      server.next = failure('validation_error', 400, codes: {'email': ['unique']});
      await submit(tester, T.save);
      expect(find.text(T.emailTaken.en), findsOneWidget);
      expect(field(T.fullName), findsOneWidget);
      await end(tester);
    });
  });

  group('changing the password', () {
    Future<void> enter(WidgetTester tester, String current, String next, [String? again]) async {
      await fill(tester, T.accCurrentPassword, current);
      await fill(tester, T.accNewPassword, next);
      await fill(tester, T.accRepeatPassword, again ?? next);
      await submit(tester, T.accPassword);
    }

    testWidgets('mistakes are caught before anything is sent', (tester) async {
      final server = Server();
      await profile(tester, server);
      await tapText(tester, T.accPassword.en);
      await enter(tester, 'Old-Horse-12', 'Another-Horse-47', 'Another-Horse-48');
      expect(find.text(T.accMismatch.en), findsOneWidget);
      await enter(tester, 'Old-Horse-12', 'Old-Horse-12');
      expect(find.text(T.accSamePassword.en), findsOneWidget);
      await enter(tester, 'Old-Horse-12', 'short');
      expect(find.text(T.passwordShort.en), findsOneWidget);
      expect(server.paths, isEmpty);
      await end(tester);
    });

    testWidgets('a change keeps the person signed in and says so', (tester) async {
      final server = Server();
      final session = await profile(tester, server);
      await tapText(tester, T.accPassword.en);
      server.next = failure('validation_error', 400, codes: {'new_password': ['password_too_common']});
      await enter(tester, 'Old-Horse-12', 'Another-Horse-47');
      expect(find.text(T.passwordCommon.en), findsOneWidget);
      for (final secret in [T.accCurrentPassword, T.accNewPassword, T.accRepeatPassword]) {
        expect(typed(tester, secret), isEmpty, reason: secret.name);
      }
      await enter(tester, 'Old-Horse-12', 'Another-Horse-47');
      expect(server.bodies.last, {'current_password': 'Old-Horse-12', 'new_password': 'Another-Horse-47'});
      expect(server.paths, ['auth/password/', 'auth/password/']);
      expect(find.text(T.accPasswordChanged.en), findsOneWidget);
      expect(field(T.accNewPassword), findsNothing);
      expect(session.status, SessionStatus.signedIn);
      await end(tester);
    });
  });

  testWidgets('a profile opened on its own page shows the saved name', (tester) async {
    phone(tester);
    final session = await fakeSession(Server().call, user: account());
    await host(tester, session, Scaffold(body: ProfileView(session: session)));
    await tester.pumpAndSettle();
    await tapText(tester, T.accEdit.en);
    await fill(tester, T.fullName, 'Sara Karim');
    await submit(tester, T.save);
    expect(find.text('Sara Karim'), findsOneWidget);
    await end(tester);
  });

  testWidgets('signing out other devices asks for the password', (tester) async {
    final server = Server();
    final session = await profile(tester, server);
    await tapText(tester, T.accSignOutOthers.en);
    await submit(tester, T.accSignOutOthers);
    expect(server.paths, isEmpty);
    await fill(tester, T.accCurrentPassword, 'pw');
    await submit(tester, T.accSignOutOthers);
    expect(server.paths, ['auth/logout-others/']);
    expect(server.bodies.single, {'current_password': 'pw'});
    expect(find.text(T.accOthersDone.en), findsOneWidget);
    expect(session.status, SessionStatus.signedIn);
    await end(tester);
  });

  testWidgets('while it is saving, it cannot be sent twice or left', (tester) async {
    final server = Server()..gate = Completer<void>();
    await profile(tester, server);
    await tapText(tester, T.accSignOutOthers.en);
    await fill(tester, T.accCurrentPassword, 'pw');
    await tester.tap(find.byType(FilledButton));
    await settle(tester);
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    await tester.tap(find.byType(FilledButton));
    await tester.tap(find.byType(BackButton));
    await tester.binding.handlePopRoute();
    await settle(tester);
    expect(server.paths, hasLength(1));
    expect(field(T.accCurrentPassword), findsOneWidget);
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(field(T.accCurrentPassword), findsNothing);
    await end(tester);
  });

  testWidgets('a lost answer is reported as unconfirmed, not as a failure', (tester) async {
    final server = Server();
    await profile(tester, server);
    await tapText(tester, T.accEdit.en);
    await fill(tester, T.fullName, 'Sara Karim');
    server.next = http.Response('<html>', 502);
    await submit(tester, T.save);
    expect(find.text(T.accUnconfirmed.en), findsOneWidget);
    await end(tester);
  });

  testWidgets('a long wait is given in minutes, a short one in seconds', (tester) async {
    final server = Server();
    await profile(tester, server);
    await tapText(tester, T.accSignOutOthers.en);
    for (final (seconds, words) in [
      ('3400', T.throttledMinutes.en.replaceAll('{n}', ltr('57'))),
      ('42', T.throttled.en.replaceAll('{n}', ltr('42'))),
    ]) {
      server.next = json({'error': {'code': 'throttled', 'message': 'x'}}, 429, {'retry-after': seconds});
      await fill(tester, T.accCurrentPassword, 'pw');
      await submit(tester, T.accSignOutOthers);
      expect(find.text(words), findsOneWidget);
      expect(typed(tester, T.accCurrentPassword), isEmpty);
    }
    await end(tester);
  });

  for (final language in AppLanguage.values) {
    testWidgets('the three screens read in ${language.name}, on a narrow phone too', (tester) async {
      for (final size in const [Size(320, 640), Size(390, 844)]) {
        await tester.pumpWidget(const SizedBox());
        await profile(tester, Server(), language: language, size: size);
        for (final (entry, first) in [
          (T.accEdit, T.fullName),
          (T.accPassword, T.accNewPassword),
          (T.accSignOutOthers, T.accCurrentPassword),
        ]) {
          await tapText(tester, entry.text(language));
          expect(
            Directionality.of(tester.element(find.byType(Form))),
            language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl,
          );
          expect(field(first, language), findsOneWidget);
          // Secrets and addresses stay left to right in every language.
          for (final input in tester.widgetList<AppField>(find.byType(AppField))) {
            expect(input.latin, input.label != T.fullName.text(language), reason: input.label);
          }
          expect(tester.takeException(), isNull, reason: entry.name);
          await tester.tap(find.byType(BackButton));
          await tester.pumpAndSettle();
        }
      }
      await end(tester);
    });
  }
}
