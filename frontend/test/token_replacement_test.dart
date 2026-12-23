/// A password change and "sign out everywhere else" end every token and answer with new ones (docs/api-auth.md).
/// These run the other requests of the app into that moment.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'fakes.dart';

/// The server as the app sees it: which tokens it accepts, and control over when it works and when it answers.
class Server {
  Server({this.retiredCode = 'password_changed'});

  /// What an access token ended by a change gets: `password_changed` after a password change, `token_not_valid`
  /// after "sign out everywhere else".
  final String retiredCode;

  int _issued = 1;
  var valid = {'a1'};
  final retired = <String>{};
  String refresh = 'r1';

  int changes = 0;
  String name = 'Sara Ahmed';
  final seen = <String>[]; // 'METHOD path token'
  final revoked = <String>[];

  /// The next request to this path is refused once with `token_not_valid` (its token just expired).
  final refuseOnce = <String>{};

  /// How the change's reply is lost: `'network'` or `'500'`, after the change unless [lostBefore].
  String? lose;
  bool lostBefore = false;

  final _work = <String, List<Completer<void>?>>{};
  final _reply = <String, List<Completer<void>?>>{};

  /// Holds the server's work on a request (it arrives late), or only its reply.
  Completer<void> holdWork(String path, {int skip = 0}) => _hold(_work, path, skip);
  Completer<void> holdReply(String path) => _hold(_reply, path, 0);
  Completer<void> _hold(Map<String, List<Completer<void>?>> holds, String path, int skip) {
    final completer = Completer<void>();
    holds[path] = [...List.filled(skip, null), completer];
    return completer;
  }

  Future<void>? _held(Map<String, List<Completer<void>?>> holds, String path) {
    final queue = holds[path];
    return queue == null || queue.isEmpty ? null : queue.removeAt(0)?.future;
  }

  /// Requests seen for [path], whatever the method.
  List<String> to(String path) => [
    for (final line in seen)
      if (line.split(' ')[1] == path) line,
  ];

  (String, String) _issue() {
    _issued++;
    return ('a$_issued', 'r$_issued');
  }

  Future<http.Response> call(http.Request request) async {
    final path = request.url.path.replaceFirst('/api/', '');
    final token = request.headers['authorization']?.replaceFirst('Bearer ', '');
    seen.add('${request.method} $path ${token ?? '-'}');
    final reply = _held(_reply, path);
    if (_held(_work, path) case final wait?) await wait;
    final response = _answer(request, path, token);
    if (reply != null) await reply;
    return response;
  }

  http.Response _answer(http.Request request, String path, String? token) {
    final body = request.body.isEmpty ? const <String, dynamic>{} : jsonDecode(request.body) as Map<String, dynamic>;
    if (path == 'auth/login/') {
      return json({'user': account(id: 2), 'access': 'b1', 'refresh': 'rb1'});
    }
    if (path == 'auth/logout/') {
      revoked.add(body['refresh'] as String);
      return http.Response('', 204);
    }
    if (path == 'auth/refresh/') {
      if (body['refresh'] != refresh) return failure('token_not_valid', 401);
      final (access, next) = _issue();
      valid.add(access); // a refresh ends no earlier access token
      refresh = next;
      return json({'access': access, 'refresh': next});
    }
    if (refuseOnce.remove(path)) return failure('token_not_valid', 401);
    if (retired.contains(token)) return failure(retiredCode, 401);
    if (!valid.contains(token)) return failure('token_not_valid', 401);
    if (path == 'auth/password/' || path == 'auth/logout-others/') {
      if (body['current_password'] != 'pw') {
        return failure('validation_error', 400, codes: {'current_password': ['wrong_password']});
      }
      if (lose != null && lostBefore) return _lost();
      final (access, next) = _issue();
      retired.addAll(valid);
      valid = {access};
      refresh = next;
      changes++;
      if (lose != null) return _lost();
      return json({'user': account(), 'access': access, 'refresh': next});
    }
    if (request.method == 'PATCH') name = body['full_name'] as String? ?? name;
    return json(account(name: name));
  }

  /// The server ends the old tokens on its own time.
  void endAll() {
    retired.addAll(valid);
    valid = {};
    refresh = 'gone';
  }

  http.Response _lost() {
    if (lose == '500') return http.Response('<html>', 500);
    throw http.ClientException('connection closed');
  }
}

/// A client signed in with the server's first tokens.
Future<(ApiClient, MemoryStore, List<int>)> signedIn(Server server, {MemoryStore? store}) async {
  final storage = (store ?? MemoryStore())..values.addAll({'access': 'a1', 'refresh': 'r1'});
  final api = ApiClient(store: storage, client: MockClient(server.call));
  final ended = <int>[];
  api.onSessionEnded = () => ended.add(1);
  await api.restore();
  return (api, storage, ended);
}

/// A signed-in app talking to [server].
Future<(Session, MemoryStore)> app(Server server) async {
  final store = MemoryStore()..values.addAll({'access': 'a1', 'refresh': 'r1', 'language': 'en'});
  final session = Session(ApiClient(store: store, client: MockClient(server.call)), store);
  await session.start();
  server.seen.clear();
  return (session, store);
}

Future<void> settle() => Future<void>.delayed(const Duration(milliseconds: 20));

Matcher get sessionExpired => throwsA(isA<ApiError>().having((e) => e.code, 'code', 'session_expired'));
Matcher failsWith(String code) => throwsA(isA<ApiError>().having((e) => e.code, 'code', code));

/// A store whose next write waits, as the phone's secure storage can.
class SlowStore extends MemoryStore {
  Completer<void>? hold;

  @override
  Future<void> write(String key, String value) async {
    await hold?.future;
    await super.write(key, value);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized(); // the session clears the picture cache

  group('the session', () {
    test('a password change keeps the person signed in', () async {
      final server = Server();
      final (session, _) = await app(server);
      await session.changePassword('pw', 'new');
      expect((session.status, session.notice, session.user!.id), (SessionStatus.signedIn, null, 1));
    });

    test('a reload answered late does not put the old name back', () async {
      final server = Server();
      final (session, _) = await app(server);
      final reply = server.holdReply('auth/me/');
      final reload = session.refreshUser(); // read before the change, answered after it
      await settle();
      await session.updateProfile({'full_name': 'New Name'});
      reply.complete();
      await reload;
      expect(session.user!.fullName, 'New Name');
    });

    test('a password change with a lost reply signs out and says which password to try', () async {
      final server = Server()..lose = 'network';
      final (session, _) = await app(server);
      await expectLater(session.changePassword('pw', 'new'), failsWith(ApiError.network));
      expect((session.status, session.notice, session.user), (SessionStatus.signedOut, T.passwordUncertain, null));
    });

    test('a change that happens after an unanswered request still says which password to try', () async {
      final server = Server()
        ..lose = 'network'
        ..lostBefore = true;
      final (session, _) = await app(server);
      await expectLater(session.changePassword('pw', 'new'), failsWith(ApiError.network));
      expect(session.status, SessionStatus.signedIn);
      server.endAll();
      await session.refreshUser();
      expect((session.status, session.notice), (SessionStatus.signedOut, T.passwordUncertain));
    });

    test('a lost reply to signing out elsewhere says nothing about passwords', () async {
      final server = Server(retiredCode: 'token_not_valid')..lose = 'network';
      final (session, _) = await app(server);
      await expectLater(session.signOutOthers('pw'), failsWith(ApiError.network));
      expect((session.status, session.notice), (SessionStatus.signedOut, T.sessionEnded));
    });

    test('a change answered after signing out restores nothing', () async {
      final server = Server();
      final (session, store) = await app(server);
      final reply = server.holdReply('auth/password/');
      final change = expectLater(session.changePassword('pw', 'new'), sessionExpired);
      await settle();
      await session.logout();
      reply.complete();
      await change;
      expect((session.status, session.user), (SessionStatus.signedOut, null));
      expect(store.values.keys, isNot(contains('refresh')));
    });
  });

  for (final code in ['password_changed', 'token_not_valid']) {
    group('old tokens refused with $code', () {
      test('a request worked on after the change and answered before it is sent again, and nobody is signed out', () async {
        final server = Server(retiredCode: code);
        final (api, _, ended) = await signedIn(server);
        final early = server.holdWork('auth/me/');
        final reply = server.holdReply('auth/password/');
        final request = api.me();
        await settle();
        final change = api.changePassword('pw', 'new');
        await settle();

        early.complete(); // the server reaches it after it has ended the old tokens
        await settle();
        expect(ended, isEmpty);
        reply.complete();

        await change;
        expect((await request).id, 1);
        expect(ended, isEmpty);
        expect(server.to('auth/me/').last, 'GET auth/me/ a2');
      });

      test('a request answered after the change is sent again with the new token', () async {
        final server = Server(retiredCode: code);
        final (api, store, ended) = await signedIn(server);
        final late = server.holdWork('auth/me/');
        final request = api.me();
        await settle();
        await api.changePassword('pw', 'new');
        late.complete();

        expect((await request).id, 1);
        expect(ended, isEmpty);
        expect(store.values, {'access': 'a2', 'refresh': 'r2'});
      });

      test('a request already sent twice still survives the change', () async {
        final server = Server(retiredCode: code)..refuseOnce.add('auth/me/');
        final (api, _, ended) = await signedIn(server);
        final retry = server.holdWork('auth/me/', skip: 1);
        final request = api.me(); // refused, refreshed, sent again, and held
        await settle();
        await api.changePassword('pw', 'new');
        retry.complete();

        expect((await request).id, 1);
        expect(ended, isEmpty);
      });
    });
  }

  test('a request made during the change waits and goes with the new token', () async {
    final server = Server();
    final (api, _, _) = await signedIn(server);
    final reply = server.holdReply('auth/password/');
    final change = api.changePassword('pw', 'new');
    await settle();
    final request = api.me();
    await settle();
    expect(server.to('auth/me/'), isEmpty);
    reply.complete();

    await change;
    await request;
    expect(server.to('auth/me/'), ['GET auth/me/ a2']);
  });

  test('a picture asked for during the change gets the new token', () async {
    final server = Server();
    final (api, _, _) = await signedIn(server);
    await api.imageHeaders(); // now remembered as fresh
    final reply = server.holdReply('auth/password/');
    final change = api.changePassword('pw', 'new');
    await settle();
    final headers = api.imageHeaders();
    reply.complete();
    await change;
    expect((await headers)['authorization'], 'Bearer a2');
  });

  test('a refresh already running finishes first and cannot overwrite the new tokens', () async {
    final server = Server()..refuseOnce.add('auth/me/');
    final (api, store, ended) = await signedIn(server);
    final reply = server.holdReply('auth/refresh/');
    final request = api.me(); // refused: a refresh starts and its reply is held
    await settle();
    final change = api.changePassword('pw', 'new');
    await settle();
    expect(server.to('auth/password/'), isEmpty);
    reply.complete();

    await change;
    await request;
    expect(store.values['refresh'], server.refresh);
    expect(server.valid, contains(store.values['access']));
    expect(ended, isEmpty);
  });

  test('the change refreshes its own expired token and happens once', () async {
    final server = Server()..valid = {};
    final (api, _, ended) = await signedIn(server);
    await api.changePassword('pw', 'new');
    expect(server.changes, 1);
    expect(server.to('auth/refresh/'), hasLength(1));
    expect(ended, isEmpty);
  });

  test('two changes at once go one after the other', () async {
    final server = Server(retiredCode: 'token_not_valid');
    final (api, _, ended) = await signedIn(server);
    await Future.wait([api.signOutOthers('pw'), api.signOutOthers('pw')]);
    expect(server.to('auth/logout-others/'), ['POST auth/logout-others/ a1', 'POST auth/logout-others/ a2']);
    expect(ended, isEmpty);
  });

  test('a refused change keeps the tokens and lets waiting requests through', () async {
    final server = Server();
    final (api, store, ended) = await signedIn(server);
    final reply = server.holdReply('auth/password/');
    final change = expectLater(api.changePassword('wrong', 'new'), failsWith('validation_error'));
    await settle();
    final request = api.me();
    reply.complete();

    await change;
    await request;
    expect(server.to('auth/me/'), ['GET auth/me/ a1']);
    expect(store.values, {'access': 'a1', 'refresh': 'r1'});
    expect(api.passwordUncertain, isFalse);
    expect(ended, isEmpty);
  });

  test('signing out during the change revokes the new token and stores nothing', () async {
    final server = Server();
    final (api, store, _) = await signedIn(server);
    final reply = server.holdReply('auth/password/');
    final change = expectLater(api.changePassword('pw', 'new'), sessionExpired);
    await settle();
    await api.logout();
    reply.complete();

    await change;
    expect(server.revoked, ['r1', 'r2']);
    expect(store.values, isEmpty);
    expect(api.hasSession, isFalse);
  });

  test('a request waiting for the change is never sent once someone else has signed in', () async {
    final server = Server();
    final (api, store, _) = await signedIn(server);
    final reply = server.holdReply('auth/password/');
    final change = expectLater(api.changePassword('pw', 'new'), sessionExpired);
    await settle();
    final waiting = expectLater(api.updateMe({'full_name': 'Not for them'}), sessionExpired);
    await settle();
    await api.logout();
    await api.login('other@example.com', 'x');
    reply.complete();

    await change;
    await waiting;
    expect(server.to('auth/me/'), isEmpty);
    expect(store.values, {'access': 'b1', 'refresh': 'rb1'});
  });

  test('a retry is never sent under a later session', () async {
    final server = Server()..refuseOnce.add('auth/me/');
    final store = SlowStore();
    final (api, _, _) = await signedIn(server, store: store);
    store.hold = Completer<void>(); // saving the refreshed tokens takes a moment
    final request = expectLater(api.me(), sessionExpired);
    await settle();
    final out = api.logout();
    final back = api.login('other@example.com', 'x');
    await settle();
    store.hold!.complete();

    await request;
    await out;
    await back;
    expect(server.to('auth/me/'), ['GET auth/me/ a1']);
  });

  test('a lost answer does not touch a session signed in meanwhile', () async {
    final server = Server()..lose = 'network';
    final (api, _, _) = await signedIn(server);
    final work = server.holdWork('auth/password/');
    final change = expectLater(api.changePassword('pw', 'new'), failsWith(ApiError.network));
    await settle();
    await api.logout();
    await api.login('other@example.com', 'x');
    work.complete();

    await change;
    expect(api.passwordUncertain, isFalse);
    expect(api.hasSession, isTrue);
    expect(server.to('auth/me/'), isEmpty); // nothing is asked with the other account's token
  });

  for (final lost in ['network', '500']) {
    test('a change whose reply is lost ($lost) is never sent again; the session ends if it happened', () async {
      final server = Server()..lose = lost;
      final (api, store, ended) = await signedIn(server);
      await expectLater(api.changePassword('pw', 'new'), throwsA(isA<ApiError>()));
      expect(server.to('auth/password/'), hasLength(1));
      expect(server.changes, 1);
      expect(ended, hasLength(1));
      expect(api.passwordUncertain, isTrue);
      expect(store.values, isEmpty);
    });

    test('a change whose reply is lost ($lost) keeps the session if nothing happened', () async {
      final server = Server()
        ..lose = lost
        ..lostBefore = true;
      final (api, store, ended) = await signedIn(server);
      await expectLater(api.changePassword('pw', 'new'), throwsA(isA<ApiError>()));
      expect(server.to('auth/password/'), hasLength(1));
      expect(ended, isEmpty);
      expect(store.values, {'access': 'a1', 'refresh': 'r1'});
      expect(api.passwordUncertain, isTrue); // it may still happen
    });
  }
}
