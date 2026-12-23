/// Phone notifications (Stage 13.1B) with a simulated push service and a fake server: who is asked, what is
/// registered and released, offline and account-switch cases, where a tap leads, and that none of it can get in the
/// way of signing in or out.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/push.dart';
import 'package:dastkar/screens/notifications.dart';
import 'package:dastkar/screens/reporting.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, tapText;
import 'fake_push.dart';
import 'fakes.dart';
import 'messaging_test.dart' show background, foreground, settle;

const ref = '0197f3a0-7b2c-7000-8000-000000000001';

/// The `/api/push/` contract (docs/artisans.md), and as little of the rest as the app needs.
class PushServer {
  int id = 1;
  List<String> roles = ['customer'];
  bool down = false;
  int releaseStatus = 204;
  int registerStatus = 200;
  Completer<void>? gate;
  Map<String, Object?>? opened;
  final calls = <String>[];
  final sent = <Map<String, dynamic>>[];
  int summaries = 0;

  String get registration => 'registration-of-account-$id-0000';
  List<Map<String, dynamic>> to(String path) => [for (var i = 0; i < calls.length; i++) if (calls[i] == path) sent[i]];
  int count(String path) => to(path).length;

  Future<http.Response> call(http.Request request) async {
    final path = request.url.path.replaceFirst('/api/', '');
    if (path == 'auth/me/') return json(account(id: id, roles: roles));
    if (path == 'auth/login/') return json({'access': 'a$id', 'refresh': 'r$id', 'user': account(id: id, roles: roles)});
    if (path == 'notifications/summary/') summaries++;
    if (path.startsWith('push/')) {
      calls.add(path.startsWith('push/open/') ? 'push/open/' : path);
      sent.add(request.body.isEmpty ? {} : jsonDecode(request.body) as Map<String, dynamic>);
    }
    if (down) throw http.ClientException('offline');
    if (path == 'auth/logout/') return http.Response('', 204);
    if (path == 'auth/password/' || path == 'auth/logout-others/') {
      return json({'access': 'a$id-2', 'refresh': 'r$id-2', 'user': account(id: id, roles: roles)});
    }
    if (path == 'push/devices/') {
      final answer = registration; // the server judged the account at the time of the request
      if (gate case final held?) await held.future;
      return registerStatus == 200 ? json({'registration': answer}) : failure('push_unavailable', registerStatus);
    }
    if (path == 'push/release/') {
      return releaseStatus == 204 ? http.Response('', 204) : failure('throttled', releaseStatus);
    }
    if (path.startsWith('push/open/')) {
      if (gate case final held?) await held.future;
      return opened == null ? failure('not_found', 404) : json(opened);
    }
    return failure('not_found', 404);
  }
}

MemoryStore signedInStore({bool? on, int id = 1}) => MemoryStore()
  ..values.addAll({'access': 'a$id', 'refresh': 'r$id', 'language': 'en', 'push_on_$id': ?(on == null ? null : (on ? '1' : '0'))});

Future<Session> open(PushServer server, MemoryStore store, PushProvider provider) async {
  final session = Session(ApiClient(store: store, client: MockClient(server.call)), store, push: provider);
  await session.start();
  await pumpEventQueue();
  return session;
}

Future<void> run(Future<void> action) async {
  await action;
  await pumpEventQueue();
}

void main() {
  group('who gets push', () {
    for (final (name, provider) in [('no provider', const NoPush() as PushProvider), ('no configuration or iOS', FakePush(works: false))]) {
      test('$name: nothing is asked, offered or sent', () async {
        final server = PushServer();
        final session = await open(server, signedInStore(on: true), provider);
        expect((session.push.available, session.push.ask, server.calls.length), (false, false, 0));
        await run(session.push.turnOn());
        await run(session.logout());
        expect(server.calls, isEmpty);
      });
    }

    test('changing the password or signing out elsewhere neither releases nor re-registers this phone', () async {
      final server = PushServer();
      final fake = FakePush(granted: true);
      final session = await open(server, signedInStore(on: true), fake);
      expect(server.calls, ['push/devices/']);
      await run(session.changePassword('old', 'new'));
      await run(session.signOutOthers('new'));
      // The server moves the registration to the new sign-in itself.
      expect(server.calls, ['push/devices/']);
      expect((fake.registrations, fake.unregistrations, session.push.on), (1, 0, true));
    });

    test('staff are never asked and never registered', () async {
      final server = PushServer()..roles = ['admin'];
      final fake = FakePush(granted: true);
      final session = await open(server, signedInStore(on: true), fake);
      expect((session.push.available, session.push.ask, fake.registrations, server.calls.length), (false, false, 0, 0));
    });

    test('a new account is asked once, and turning on registers this phone', () async {
      final server = PushServer();
      final fake = FakePush();
      final store = signedInStore();
      final session = await open(server, store, fake);
      expect((session.push.ask, fake.asks, fake.registrations, server.calls.length), (true, 0, 0, 0));
      await run(session.push.turnOn());
      final body = server.to('push/devices/').single;
      expect(body.keys.toSet(), {'installation_id', 'secret', 'platform'});
      expect((body['installation_id'], body['platform']), (fake.id, 'android'));
      expect(body['secret'], matches(RegExp(r'^[A-Za-z0-9_-]{43}$')));
      expect((session.push.on, session.push.ask, fake.asks, store.values['push_on_1']), (true, false, 1, '1'));
    });

    test('"not now" is remembered and asks nothing again', () async {
      final server = PushServer();
      final store = signedInStore();
      final session = await open(server, store, FakePush());
      await run(session.push.turnOff());
      final again = await open(server, store, FakePush());
      expect((again.push.available, again.push.ask, again.push.on, server.calls.length), (true, false, false, 0));
    });

    test('a refused permission registers nothing', () async {
      final server = PushServer();
      final fake = FakePush(grantsWhenAsked: false);
      final session = await open(server, signedInStore(), fake);
      await run(session.push.turnOn());
      expect((session.push.state, fake.registrations, server.calls.length), (PushState.blocked, 0, 0));
    });

    test('a phone that was on registers again at each start without asking', () async {
      final server = PushServer();
      final fake = FakePush(granted: true);
      final session = await open(server, signedInStore(on: true), fake);
      expect((session.push.on, fake.asks, server.count('push/devices/')), (true, 0, 1));
    });
  });

  group('ending a registration', () {
    test('turning off releases this phone with its secret and unregisters', () async {
      final server = PushServer();
      final fake = FakePush(granted: true);
      final store = signedInStore(on: true);
      final session = await open(server, store, fake);
      final secret = server.to('push/devices/').single['secret'];
      await run(session.push.turnOff());
      expect(server.to('push/release/'), [{'registration': server.registration, 'secret': secret}]);
      expect((session.push.on, fake.unregistrations, store.values['push_on_1']), (false, 1, '0'));
    });

    test('signing out releases the phone', () async {
      final server = PushServer();
      final fake = FakePush(granted: true);
      final session = await open(server, signedInStore(on: true), fake);
      await run(session.logout());
      expect((server.count('push/release/'), fake.unregistrations, session.status), (1, 1, SessionStatus.signedOut));
    });

    test('a sign-out made offline is finished at the next start, once', () async {
      final server = PushServer();
      final store = signedInStore(on: true);
      final session = await open(server, store, FakePush(granted: true));
      final secret = server.to('push/devices/').single['secret'];
      server.down = true;
      await run(session.logout());
      expect(session.status, SessionStatus.signedOut);
      server.down = false;
      server.calls.clear();
      server.sent.clear();
      await open(server, store, FakePush(granted: true));
      expect(server.to('push/release/'), [{'registration': server.registration, 'secret': secret}]);
      await open(server, store, FakePush(granted: true));
      expect(server.count('push/release/'), 1);
    });

    test('a release that could not be sent never removes the registration made after it', () async {
      // Within one sign-in the server answers the same registration again.
      final server = PushServer();
      final store = signedInStore(on: true);
      final session = await open(server, store, FakePush(granted: true));
      server.releaseStatus = 429;
      await run(session.push.turnOff());
      await run(session.push.turnOn());
      expect(session.push.on, true);
      server.releaseStatus = 204;
      server.calls.clear();
      server.sent.clear();
      await run(session.push.resumed());
      expect(server.count('push/release/'), 0);
    });

    test('permission taken away in the phone settings releases the phone', () async {
      final server = PushServer();
      final fake = FakePush(granted: true);
      final session = await open(server, signedInStore(on: true), fake);
      fake.granted = false;
      await run(session.push.resumed());
      expect((session.push.state, server.count('push/release/'), fake.asks), (PushState.blocked, 1, 0));
    });
  });

  group('unregistering at the push service', () {
    test('a registration whose answer was lost is still unregistered by an offline sign-out', () async {
      final server = PushServer()..down = true;
      final fake = FakePush(granted: true);
      final session = await open(server, signedInStore(on: true), fake);
      expect((session.push.state, fake.registrations), (PushState.failed, 1));
      await run(session.logout());
      expect(fake.unregistrations, 1);
    });

    test('a failed unregistration is tried again at the next start', () async {
      final server = PushServer();
      final store = signedInStore(on: true);
      final fake = FakePush(granted: true)..unregisterError = StateError('offline');
      final session = await open(server, store, fake);
      await run(session.logout());
      final next = FakePush();
      await open(server, store, next);
      expect(next.unregistrations, 1);
      final third = FakePush();
      await open(server, store, third);
      expect(third.unregistrations, 0);
    });

    test('an account that never turned notifications on causes none', () async {
      final server = PushServer();
      final fake = FakePush();
      final session = await open(server, signedInStore(), fake);
      await run(session.push.turnOff());
      await run(session.logout());
      expect(fake.unregistrations, 0);
    });
  });

  group('the next account keeps its registration', () {
    testWidgets('an unregistration still running is waited for, however long it takes', (tester) async {
      final server = PushServer();
      final store = signedInStore(on: true)..values['push_on_2'] = '1';
      final fake = FakePush(granted: true)..hold = Completer<void>();
      final session = Session(ApiClient(store: store, client: MockClient(server.call)), store, push: fake);
      await session.start();
      await tester.pumpWidget(DastkarApp(session: session));
      await settle(tester);
      await session.logout();
      await tester.pump(const Duration(seconds: 31));
      server.id = 2;
      await session.login('second@example.com', 'password');
      await settle(tester);
      await tester.pump(const Duration(seconds: 31));
      expect((fake.registrations, session.push.state), (1, PushState.failed)); // nothing registers while it runs
      fake.hold!.complete();
      await settle(tester);
      background(tester);
      foreground(tester);
      await settle(tester);
      expect((fake.registered, session.push.on, fake.unregistrations), (true, true, 1));
      await tester.pumpWidget(const SizedBox());
    });

    for (final saved in [true, false]) {
      test('after a failed unregistration, ${saved ? 'an account that had it on' : 'a new account'} stays registered', () async {
        final server = PushServer();
        final store = signedInStore(on: true);
        if (saved) store.values['push_on_2'] = '1';
        final fake = FakePush(granted: true)..unregisterError = StateError('offline');
        final session = await open(server, store, fake);
        await run(session.logout());
        server.id = 2;
        await run(session.login('second@example.com', 'password'));
        if (!saved) await run(session.push.turnOn());
        await run(session.push.resumed());
        expect((fake.registered, session.push.on), (true, true));
      });
    }
  });

  group('two accounts on one phone', () {
    test('the next account releases the previous one first and is asked itself', () async {
      final server = PushServer();
      final store = signedInStore(on: true);
      final session = await open(server, store, FakePush(granted: true));
      final first = server.registration;
      server.down = true;
      await run(session.logout());
      server
        ..down = false
        ..id = 2
        ..calls.clear()
        ..sent.clear();
      await run(session.login('second@example.com', 'password'));
      expect(server.to('push/release/').single['registration'], first);
      expect((session.push.ask, server.count('push/devices/')), (true, 0));
      await run(session.push.turnOn());
      expect((server.count('push/devices/'), store.values['push_on_1'], store.values['push_on_2']), (1, '1', '1'));
    });

    test('an answer that arrives after signing out registers nothing', () async {
      final server = PushServer()..gate = Completer<void>();
      final store = signedInStore(on: true);
      final session = await open(server, store, FakePush(granted: true));
      expect(server.count('push/devices/'), 1);
      await session.logout();
      server.gate!.complete();
      await pumpEventQueue();
      expect((session.push.on, store.values['push_registration']), (false, null));
    });
  });

  group('push never gets in the way', () {
    test('a phone that cannot register still signs in and out', () async {
      final server = PushServer();
      final fake = FakePush(granted: true)..registerError = StateError('no Google services');
      final session = await open(server, signedInStore(on: true), fake);
      expect((session.status, session.push.state), (SessionStatus.signedIn, PushState.failed));
      await run(session.logout());
      expect(session.status, SessionStatus.signedOut);
    });

    test('a server with push switched off is reported as such', () async {
      final server = PushServer()..registerStatus = 503;
      final session = await open(server, signedInStore(on: true), FakePush(granted: true));
      expect((session.push.state, session.push.error?.code, session.status), (PushState.failed, 'push_unavailable', SessionStatus.signedIn));
    });

    test('a new installation ID is registered, the same one is not', () async {
      final server = PushServer();
      final fake = FakePush(granted: true);
      await open(server, signedInStore(on: true), fake);
      fake.renew(fake.id);
      await pumpEventQueue();
      expect(server.count('push/devices/'), 1);
      fake.renew('fid-phone-000000000002');
      await pumpEventQueue();
      expect(server.to('push/devices/').last['installation_id'], 'fid-phone-000000000002');
    });
  });

  group('the app', () {
    Map<String, Object?> closed() => {
      'id': 5, 'kind': 'report_closed', 'audience': 'customer', 'created_at': '2026-12-22T09:00:00+03:00',
      'activity_at': '2026-12-22T09:00:00+03:00', 'read': true, 'can_mark_read': true,
      'target': {'type': 'report', 'ref': 'r'}, 'number': null,
    };

    Future<Session> app(WidgetTester tester, PushServer server, FakePush fake, MemoryStore store) async {
      phone(tester);
      final session = Session(ApiClient(store: store, client: MockClient(server.call)), store, push: fake);
      await session.start();
      await tester.pumpWidget(DastkarApp(session: session));
      await settle(tester);
      return session;
    }

    Future<void> end(WidgetTester tester) => tester.pumpWidget(const SizedBox());

    testWidgets('asks after sign-in, and "Turn on" registers', (tester) async {
      final server = PushServer();
      final session = await app(tester, server, FakePush(), signedInStore());
      expect(find.text(T.pushAskTitle.en), findsOneWidget);
      await tapText(tester, T.pushTurnOn.en);
      await settle(tester);
      expect((session.push.on, server.count('push/devices/')), (true, 1));
      expect(find.text(T.pushAskTitle.en), findsNothing);
      await end(tester);
    });

    testWidgets('"Not now" closes the question and sends nothing', (tester) async {
      final server = PushServer();
      final store = signedInStore();
      await app(tester, server, FakePush(), store);
      await tapText(tester, T.pushNotNow.en);
      await settle(tester);
      expect((store.values['push_on_1'], server.calls.length), ('0', 0));
      await end(tester);
    });

    testWidgets('a tapped push opens what the notice is about, also when it started the app', (tester) async {
      final server = PushServer()..opened = closed();
      final fake = FakePush()..launchTap = ref;
      await app(tester, server, fake, signedInStore(on: false));
      await tester.pumpAndSettle();
      expect(server.count('push/open/'), 1);
      expect(find.byType(MyReportsScreen), findsOneWidget);
      await end(tester);
    });

    testWidgets('a tap for another account opens the notification centre and nothing else', (tester) async {
      final server = PushServer(); // open answers 404
      final fake = FakePush();
      await app(tester, server, fake, signedInStore(on: false));
      fake.tap(ref);
      await settle(tester);
      expect(find.byType(NotificationsScreen), findsOneWidget);
      expect(find.byType(MyReportsScreen), findsNothing);
      expect(find.text(T.notifGoneTitle.en), findsNothing);
      await end(tester);
    });

    testWidgets('a reference that is not one is ignored', (tester) async {
      final server = PushServer()..opened = closed();
      final fake = FakePush();
      await app(tester, server, fake, signedInStore(on: false));
      for (final bad in ['../auth/me', '', 'x' * 36, '$ref/extra']) {
        fake.tap(bad);
      }
      await settle(tester);
      expect(server.count('push/open/'), 0);
      expect(find.byType(NotificationsScreen), findsNothing);
      await end(tester);
    });

    testWidgets('a tap while signed out is dropped, not kept for the next account', (tester) async {
      final server = PushServer()..opened = closed();
      final fake = FakePush();
      final session = await app(tester, server, fake, MemoryStore());
      fake.tap(ref);
      await settle(tester);
      await session.login('sara@example.com', 'password');
      await settle(tester);
      await tester.pumpAndSettle();
      expect(server.count('push/open/'), 0);
      await end(tester);
    });

    testWidgets('a tap that started the app while signed out never opens for the next account', (tester) async {
      final server = PushServer()..opened = closed();
      final fake = FakePush()..launchTap = ref;
      final session = await app(tester, server, fake, MemoryStore());
      await session.login('sara@example.com', 'password');
      await settle(tester);
      await tester.pumpAndSettle();
      expect(server.count('push/open/'), 0);
      expect(find.byType(NotificationsScreen), findsNothing);
      await end(tester);
    });

    testWidgets('an offline sign-out is finished on returning to the welcome screen', (tester) async {
      final server = PushServer();
      final session = await app(tester, server, FakePush(granted: true), signedInStore(on: true));
      server.down = true;
      await session.logout();
      await settle(tester);
      server.down = false;
      final before = server.count('push/release/');
      background(tester);
      foreground(tester);
      await settle(tester);
      expect(server.count('push/release/'), before + 1);
      await end(tester);
    });

    testWidgets('an account change while the notice is being asked opens nothing', (tester) async {
      final server = PushServer()..opened = closed();
      final fake = FakePush();
      final session = await app(tester, server, fake, signedInStore(on: false));
      server.gate = Completer<void>();
      fake.tap(ref);
      await settle(tester);
      await session.logout();
      await settle(tester);
      server.gate!.complete();
      await settle(tester);
      expect(find.byType(NotificationsScreen), findsNothing);
      expect(find.byType(MyReportsScreen), findsNothing);
      await end(tester);
    });

    testWidgets('a push that arrives while the app is open asks for the counts again', (tester) async {
      final server = PushServer();
      final fake = FakePush();
      await app(tester, server, fake, signedInStore(on: false));
      final before = server.summaries;
      fake.arrive();
      await settle(tester);
      expect(server.summaries, greaterThan(before));
      await end(tester);
    });

    testWidgets('returning to the app checks the permission again', (tester) async {
      final server = PushServer();
      final fake = FakePush(granted: true);
      final session = await app(tester, server, fake, signedInStore(on: true));
      fake.granted = false;
      background(tester);
      foreground(tester);
      await settle(tester);
      expect(session.push.state, PushState.blocked);
      await end(tester);
    });

    testWidgets('the profile has the switch, with its state and reason', (tester) async {
      final server = PushServer();
      final fake = FakePush(grantsWhenAsked: false);
      final session = await app(tester, server, fake, signedInStore(on: false));
      await tapText(tester, T.profile.en);
      await tester.ensureVisible(find.byType(SwitchListTile));
      await tester.tap(find.byType(SwitchListTile));
      await settle(tester);
      expect(find.text(T.pushBlocked.en), findsOneWidget);
      fake.grantsWhenAsked = true;
      await tester.ensureVisible(find.byType(SwitchListTile));
      await tester.tap(find.byType(SwitchListTile));
      await settle(tester);
      expect((session.push.on, tester.widget<SwitchListTile>(find.byType(SwitchListTile)).value), (true, true));
      await end(tester);
    });

    testWidgets('without push the profile has no switch', (tester) async {
      final server = PushServer();
      await app(tester, server, FakePush(works: false), signedInStore());
      expect(find.text(T.pushAskTitle.en), findsNothing);
      await tapText(tester, T.profile.en);
      expect(find.byType(SwitchListTile), findsNothing);
      await end(tester);
    });
  });
}
