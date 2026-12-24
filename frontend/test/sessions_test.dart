/// Signed-in devices (Phase A.5b): what the app sends, and what the two screens do with the server's answers.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/widgets.dart' show AppField, formatDateTime;
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show openSection, phone, pumpApp;
import 'fakes.dart';
import 'messaging_test.dart' show settle;

/// One sign-in as `auth/sessions/` describes it.
Map<String, Object?> row(String ref, String platform, {bool current = false, int day = 20}) => {
  'ref': ref,
  'platform': platform,
  'signed_in_at': '2026-12-${day}T09:05:00Z',
  'last_used_at': '2026-12-${day}T17:45:00Z',
  'current': current,
};

/// The session endpoints as the server answers them. Every request is kept.
class Server {
  Server([List<Map<String, Object?>>? rows]) : rows = rows ?? [row('a', 'android', current: true), row('b', 'ios', day: 18)];

  List<Map<String, Object?>> rows;
  final requests = <http.Request>[];
  int size = 100;
  Object? next; // the answer to the next end: a response, or something to throw
  http.Response? listFails; // the answer to the next list
  Completer<void>? listGate, endGate;

  List<http.Request> get ends => [for (final r in requests) if (r.method == 'POST' && r.url.path.endsWith('/end/')) r];
  List<http.Request> get lists => [for (final r in requests) if (r.method == 'GET' && r.url.path == '/api/auth/sessions/') r];

  Future<http.Response> call(http.Request request) async {
    requests.add(request);
    final path = request.url.path.replaceFirst('/api/', '');
    if (request.method == 'GET' && path == 'auth/sessions/') {
      final number = int.parse(request.url.queryParameters['page'] ?? '1');
      final answer = rows.skip((number - 1) * size).take(size).toList();
      final more = number * size < rows.length, total = rows.length;
      await listGate?.future;
      if (listFails case final failed?) {
        listFails = null;
        return failed;
      }
      return json(page(answer, count: total, next: more));
    }
    if (request.method == 'POST' && path.startsWith('auth/sessions/')) {
      await endGate?.future;
      final answer = next;
      next = null;
      if (answer is http.Response) return answer;
      if (answer != null) throw answer;
      rows = [for (final r in rows) if (r['ref'] != path.split('/')[2]) r];
      return http.Response('', 204);
    }
    if (path == 'auth/login/' || path == 'auth/register/') {
      return json({'user': account(id: 2, name: 'Other Person'), 'access': 'access-2', 'refresh': 'refresh-2'});
    }
    if (path == 'auth/refresh/') return failure('token_not_valid', 401);
    return failure('not_found', 404);
  }
}

/// The list, reached the way a person reaches it.
Future<Session> devices(
  WidgetTester tester,
  Server server, {
  List<String> roles = const ['customer'],
  AppLanguage language = AppLanguage.en,
  Size size = const Size(390, 844),
  bool settled = true,
}) async {
  phone(tester, size);
  final session = await fakeSession(server.call, user: account(roles: roles, language: language.code), language: language.code);
  await pumpApp(tester, session);
  await openSection(tester, T.profile.text(language));
  final entry = find.text(T.sessTitle.text(language));
  await tester.ensureVisible(entry);
  await tester.pumpAndSettle();
  await tester.tap(entry);
  settled ? await tester.pumpAndSettle() : await settle(tester);
  return session;
}

/// A time as a row words it: the phone's own zone, left to right inside the sentence.
String said(T key, int day, {int hour = 9, AppLanguage language = AppLanguage.en}) =>
    key.text(language).replaceAll('{n}', ltr(formatDateTime(DateTime.utc(2026, 12, day, hour, hour == 9 ? 5 : 45).toLocal())));

Finder rowButtons([AppLanguage language = AppLanguage.en]) => find.widgetWithText(OutlinedButton, T.sessEnd.text(language));

/// Opens the sign-out page of the first device that has a button.
Future<void> open(WidgetTester tester, [AppLanguage language = AppLanguage.en]) async {
  await tester.ensureVisible(rowButtons(language).first);
  await tester.pumpAndSettle();
  await tester.tap(rowButtons(language).first);
  await tester.pumpAndSettle();
}

Future<void> submit(WidgetTester tester, [String? password, AppLanguage language = AppLanguage.en]) async {
  if (password != null) await tester.enterText(find.byType(TextFormField), password);
  final button = find.widgetWithText(FilledButton, T.sessEnd.text(language));
  await tester.ensureVisible(button);
  await tester.tap(button);
  await tester.pumpAndSettle();
}

String typed(WidgetTester tester) => tester.widget<TextFormField>(find.byType(TextFormField)).controller!.text;

Future<void> end(WidgetTester tester) => tester.pumpWidget(const SizedBox()); // no polling timer outlives a test

ApiClient client(Server server) {
  final store = MemoryStore()..values.addAll({'access': 'access-1', 'refresh': 'refresh-1'});
  return ApiClient(store: store, client: MockClient(server.call));
}

void main() {
  group('what the app sends', () {
    tearDown(() => debugDefaultTargetPlatformOverride = null);

    for (final (platform, name) in [
      (TargetPlatform.android, 'android'),
      (TargetPlatform.iOS, 'ios'),
      (TargetPlatform.windows, null),
    ]) {
      test('sign-in and registration on $platform name the platform as $name, nothing else does', () async {
        debugDefaultTargetPlatformOverride = platform;
        final server = Server(), api = client(server);
        await api.restore();
        await api.sessions();
        await api.endSession('b', 'pw');
        await api.login('sara@example.com', 'pw');
        await api.register({'email': 'new@example.com'});
        expect(
          [for (final r in server.requests) (r.url.path, r.headers['x-dastkar-platform'])],
          [
            ('/api/auth/sessions/', null),
            ('/api/auth/sessions/b/end/', null),
            ('/api/auth/login/', name),
            ('/api/auth/register/', name),
          ],
        );
      });
    }

    test('the list is read a page at a time', () async {
      final server = Server()..size = 1;
      final api = client(server);
      await api.restore();
      final first = await api.sessions(), second = await api.sessions(page: 2);
      expect([for (final r in server.lists) r.url.query], ['', 'page=2']);
      expect((first.hasNext, second.hasNext), (true, false));
      expect((first.results.single.ref, first.results.single.current), ('a', true));
      final other = second.results.single;
      expect((other.ref, other.platform, other.current), ('b', 'ios', false));
      expect(other.signedInAt, DateTime.utc(2026, 12, 18, 9, 5).toLocal());
      expect(other.lastUsedAt, DateTime.utc(2026, 12, 18, 17, 45).toLocal());
    });

    test('ending one sends the password and nothing else', () async {
      final server = Server(), api = client(server);
      await api.restore();
      await api.endSession('b', ' spaces stay ');
      expect(server.ends.single.url.path, '/api/auth/sessions/b/end/');
      expect(jsonDecode(server.ends.single.body), {'current_password': ' spaces stay '});
    });

    for (final (what, answer) in <(String, Object)>[
      ('no answer', http.ClientException('connection closed')),
      ('a timeout', TimeoutException('slow')),
      ('a server failure', http.Response('<html>', 502)),
    ]) {
      test('$what to ending one is not sent again', () async {
        final server = Server()..next = answer;
        final api = client(server);
        await api.restore();
        await expectLater(api.endSession('b', 'pw'), throwsA(isA<ApiError>().having((e) => e.refused, 'refused', false)));
        expect(server.ends, hasLength(1));
      });
    }
  });

  group('the list', () {
    testWidgets('each sign-in shows its device and times, and only the others can be signed out', (tester) async {
      final server = Server([
        row('a', 'android', current: true),
        row('b', 'ios', day: 18),
        row('c', 'web', day: 17),
        row('d', 'unknown', day: 16),
        row('e', 'fridge', day: 15), // a platform this app does not know
      ]);
      await devices(tester, server);
      expect(find.text(T.sessNote.en), findsOneWidget);
      expect(find.text(T.sessAdvice.en), findsOneWidget);
      final mine = find.ancestor(of: find.text(T.sessThis.en), matching: find.byType(Card));
      expect(find.descendant(of: mine, matching: find.text(T.sessAndroid.en)), findsOneWidget);
      expect(find.descendant(of: mine, matching: find.byType(OutlinedButton)), findsNothing);
      expect(rowButtons(), findsNWidgets(4));
      for (final label in [T.sessAndroid, T.sessIos, T.sessWeb]) {
        expect(find.text(label.en), findsOneWidget);
      }
      expect(find.text(T.sessUnknown.en), findsNWidgets(2));
      expect(find.text(said(T.sessSignedIn, 18)), findsOneWidget);
      expect(find.text(said(T.sessUsed, 18, hour: 17)), findsOneWidget);
      await end(tester);
    });

    testWidgets('the Super Admin may look, not end', (tester) async {
      await devices(tester, Server(), roles: ['super_admin']);
      expect(find.text(T.sessIos.en), findsOneWidget);
      expect(find.text(T.sessNote.en), findsOneWidget);
      expect(find.text(T.sessAdvice.en), findsNothing);
      expect(rowButtons(), findsNothing);
      await end(tester);
    });

    testWidgets('an Admin may end their own', (tester) async {
      await devices(tester, Server(), roles: ['admin']);
      expect(rowButtons(), findsOneWidget);
      await end(tester);
    });

    testWidgets('more are read a page at a time, and one that moved meanwhile is not listed twice', (tester) async {
      final a = row('a', 'web', day: 14), b = row('b', 'ios', day: 15), c = row('c', 'android', current: true, day: 16);
      final server = Server([a, b, c])..size = 2;
      await devices(tester, server);
      expect(find.text(T.sessThis.en), findsNothing); // this one is further down
      server.rows = [row('d', 'web', day: 17), a, b, c]; // a new sign-in pushed `b` to the second page
      await tester.ensureVisible(find.text(T.loadMore.en));
      await tester.pumpAndSettle();
      await tester.tap(find.text(T.loadMore.en));
      await tester.pumpAndSettle();
      expect(server.lists.last.url.query, 'page=2');
      expect(find.text(said(T.sessSignedIn, 15)), findsOneWidget);
      expect(find.text(T.sessThis.en), findsOneWidget);
      expect(find.text(T.loadMore.en), findsNothing);
      await end(tester);
    });

    testWidgets('a list that cannot be read can be tried again', (tester) async {
      final server = Server()..listFails = http.Response('<html>', 502);
      await devices(tester, server);
      expect(find.text(T.sessIos.en), findsNothing);
      await tester.tap(find.text(T.retry.en));
      await tester.pumpAndSettle();
      expect(find.text(T.sessIos.en), findsOneWidget);
      await end(tester);
    });

    testWidgets('a phone signed out elsewhere goes to the welcome screen', (tester) async {
      final server = Server();
      final session = await devices(tester, server);
      await open(tester);
      server.listFails = failure('token_not_valid', 401); // and its refresh is refused too
      await tester.tap(find.byType(BackButton));
      await tester.pumpAndSettle();
      expect(session.status, SessionStatus.signedOut);
      expect(find.text(T.sessionEnded.en), findsOneWidget);
      expect(find.text(T.sessIos.en), findsNothing);
      await end(tester);
    });
  });

  group('signing one out', () {
    testWidgets('shows which device, asks for the password and reads the list again', (tester) async {
      final server = Server();
      await devices(tester, server);
      await open(tester);
      expect(find.text(T.sessEndExplain.en), findsOneWidget);
      expect(find.text(T.sessIos.en), findsOneWidget);
      expect(find.text(said(T.sessSignedIn, 18)), findsOneWidget);
      await submit(tester); // nothing typed
      expect(server.ends, isEmpty);
      await submit(tester, 'pw');
      expect(server.ends.single.url.path, '/api/auth/sessions/b/end/');
      expect(jsonDecode(server.ends.single.body), {'current_password': 'pw'});
      expect(find.text(T.sessEnded.en), findsOneWidget);
      expect(find.byType(TextFormField), findsNothing);
      expect(server.lists, hasLength(2));
      expect(find.text(T.sessIos.en), findsNothing);
      await end(tester);
    });

    testWidgets('a wrong password is said under the field, which is emptied', (tester) async {
      final server = Server()
        ..next = failure('validation_error', 400, codes: {'current_password': ['wrong_password']});
      await devices(tester, server);
      await open(tester);
      await submit(tester, 'nope');
      expect(find.text(T.accWrongPassword.en), findsOneWidget);
      expect(typed(tester), isEmpty);
      await end(tester);
    });

    testWidgets('one already signed out is said so, and the list is read again', (tester) async {
      final server = Server()..next = failure('not_found', 404);
      await devices(tester, server);
      await open(tester);
      await submit(tester, 'pw');
      expect(find.text(T.sessGone.en), findsOneWidget);
      expect(find.text(T.sessEnded.en), findsNothing);
      expect(find.byType(TextFormField), findsNothing);
      expect(server.lists, hasLength(2));
      await end(tester);
    });

    testWidgets('the one in use is left for Log out: the page closes and the list is read again', (tester) async {
      final server = Server()
        ..next = failure('validation_error', 400, codes: {'non_field_errors': ['current_session']});
      await devices(tester, server);
      await open(tester);
      await submit(tester, 'pw');
      expect(find.byType(TextFormField), findsNothing);
      expect(find.text(T.sessEnded.en), findsNothing);
      expect(server.lists, hasLength(2));
      await end(tester);
    });

    testWidgets('too many tries give the wait', (tester) async {
      final server = Server()..next = json({'error': {'code': 'throttled', 'message': 'x'}}, 429, {'retry-after': '3400'});
      await devices(tester, server);
      await open(tester);
      await submit(tester, 'pw');
      expect(find.text(T.throttledMinutes.en.replaceAll('{n}', ltr('57'))), findsOneWidget);
      expect(typed(tester), isEmpty);
      await end(tester);
    });

    testWidgets('a lost answer is reported as unconfirmed and never sent again by itself', (tester) async {
      final server = Server()..next = http.ClientException('connection closed');
      await devices(tester, server);
      await open(tester);
      await submit(tester, 'pw');
      expect(find.text(T.accUnconfirmed.en), findsOneWidget);
      expect(typed(tester), isEmpty);
      await tester.pump(const Duration(seconds: 30));
      await submit(tester); // the button again, with the field still empty
      expect(server.ends, hasLength(1));
      await tester.tap(find.byType(BackButton));
      await tester.pumpAndSettle();
      expect(server.lists, hasLength(2)); // what happened is the server's to say
      await end(tester);
    });

    testWidgets('while it is going out it cannot be sent twice or left', (tester) async {
      final server = Server()..endGate = Completer<void>();
      await devices(tester, server);
      await open(tester);
      await tester.enterText(find.byType(TextFormField), 'pw');
      await tester.tap(find.byType(FilledButton));
      await settle(tester);
      await tester.tap(find.byType(FilledButton));
      await tester.tap(find.byType(BackButton));
      await tester.binding.handlePopRoute();
      await settle(tester);
      expect(server.ends, hasLength(1));
      expect(find.byType(TextFormField), findsOneWidget);
      server.endGate!.complete();
      await tester.pumpAndSettle();
      expect(find.byType(TextFormField), findsNothing);
      await end(tester);
    });
  });

  group('an answer that arrives after the account changed', () {
    testWidgets('a late list shows nothing to the next account', (tester) async {
      final server = Server()..listGate = Completer<void>();
      final session = await devices(tester, server, settled: false);
      expect(server.lists, hasLength(1)); // on its way
      unawaited(session.logout());
      await tester.pumpAndSettle();
      unawaited(session.login('other@example.com', 'pw'));
      await tester.pumpAndSettle();
      server.listGate!.complete();
      await tester.pumpAndSettle();
      expect(session.user!.id, 2);
      expect(find.text(T.sessIos.en), findsNothing);
      expect(find.text(T.sessThis.en), findsNothing);
      expect(tester.takeException(), isNull);
      await end(tester);
    });

    testWidgets('a late answer to signing one out says nothing to the next account', (tester) async {
      final server = Server()..endGate = Completer<void>();
      final session = await devices(tester, server);
      await open(tester);
      await tester.enterText(find.byType(TextFormField), 'pw');
      await tester.tap(find.byType(FilledButton));
      await settle(tester);
      expect(server.ends, hasLength(1)); // on its way
      unawaited(session.logout());
      await tester.pumpAndSettle();
      unawaited(session.login('other@example.com', 'pw'));
      await tester.pumpAndSettle();
      server.endGate!.complete();
      await tester.pumpAndSettle();
      expect(session.user!.id, 2);
      expect(session.status, SessionStatus.signedIn);
      expect(find.text(T.sessEnded.en), findsNothing);
      expect(find.byType(TextFormField), findsNothing);
      expect(tester.takeException(), isNull);
      await end(tester);
    });
  });

  for (final language in AppLanguage.values) {
    testWidgets('both screens read in ${language.name}, on a narrow phone too', (tester) async {
      final direction = language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl;
      for (final size in const [Size(320, 640), Size(390, 844)]) {
        await tester.pumpWidget(const SizedBox());
        final server = Server([row('a', 'android', current: true), row('b', 'unknown', day: 18)])..size = 1;
        await devices(tester, server, language: language, size: size);
        expect(Directionality.of(tester.element(find.text(T.sessNote.text(language)))), direction);
        expect(find.text(said(T.sessSignedIn, 20, language: language)), findsOneWidget);
        await tester.ensureVisible(find.text(T.loadMore.text(language)));
        await tester.pumpAndSettle();
        await tester.tap(find.text(T.loadMore.text(language)));
        await tester.pumpAndSettle();
        await open(tester, language);
        expect(Directionality.of(tester.element(find.byType(Form))), direction);
        expect(tester.widget<AppField>(find.byType(AppField)).latin, isTrue);
        expect(find.text(said(T.sessUsed, 18, hour: 17, language: language)), findsOneWidget);
        expect(tester.takeException(), isNull, reason: '$size');
      }
      await end(tester);
    });
  }
}
