/// Changes a real account's details and password against a running Django server, with the app's other requests
/// running into the change.
///
/// Skipped unless `--dart-define=LIVE_ACCOUNT=true` is given:
/// `flutter test test/live_account_test.dart --dart-define=LIVE_ACCOUNT=true --dart-define=API_URL=http://127.0.0.1:8001/api`.
/// It creates accounts: use only a disposable database. With `LIVE_EMAIL` and `LIVE_PASSWORD` naming that database's
/// Super Admin, it also checks that they can end no session.
library;

import 'dart:async';

import 'package:dastkar/api.dart';
import 'package:dastkar/models.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'fakes.dart';

const _live = bool.fromEnvironment('LIVE_ACCOUNT');
const _root = String.fromEnvironment('LIVE_EMAIL'), _rootPassword = String.fromEnvironment('LIVE_PASSWORD');
const _first = 'Live-Horse-12', _second = 'Other-Horse-47', _third = 'Third-Horse-23';

/// The real network, with a say in when a request leaves and whether its answer arrives.
class Wire extends http.BaseClient {
  final _real = http.Client();

  /// The next GET waits for this before it leaves: it then arrives with a token from before.
  Completer<void>? holdGet;

  /// The next POST reaches the server, and its answer is lost.
  bool loseAnswer = false;

  /// The codes of the refusals the server gave.
  final refused = <String>[];

  /// The addresses of the POSTs that left.
  final posts = <String>[];

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    if (request.method == 'POST') posts.add(request.url.path);
    if (request.method == 'GET') {
      if (holdGet case final held?) {
        holdGet = null;
        await held.future;
      }
    }
    final response = await _real.send(request);
    if (request.method == 'POST' && loseAnswer) {
      loseAnswer = false;
      await response.stream.drain<void>();
      throw http.ClientException('connection closed');
    }
    if (response.statusCode != 401) return response;
    final bytes = await response.stream.toBytes();
    refused.add(RegExp(r'"code": ?"(\w+)"').firstMatch(String.fromCharCodes(bytes))!.group(1)!);
    return http.StreamedResponse(Stream.value(bytes), response.statusCode, headers: response.headers);
  }
}

class Device {
  Device() {
    api.onSessionEnded = () => ended++;
  }
  final wire = Wire();
  final store = MemoryStore();
  late final api = ApiClient(store: store, client: wire);
  int ended = 0;
}

Matcher refusedWith(String field, String code) => throwsA(
  isA<ApiError>().having((e) => e.fieldCodes[field], field, [code]),
);

void main() {
  test('details, password and other sessions behave as the app expects against the Django API', () async {
    final stamp = DateTime.now().millisecondsSinceEpoch.toString();
    final digits = stamp.substring(stamp.length - 7);
    final email = 'live-a3-$stamp@example.test';
    final here = Device(), there = Device(), other = Device();

    Future<void> register(Device device, String address, String phone) => device.api.register({
      'full_name': 'Live Person',
      'email': address,
      'phone_number': phone,
      'password': _first,
    });
    await register(here, email, '0750$digits');
    await register(other, 'live-a3-other-$stamp@example.test', '0751$digits');
    await there.api.login(email, _first);

    // Own details: a name alone, then an email and phone with the password.
    expect((await here.api.updateMe({'full_name': 'Renamed Person'})).fullName, 'Renamed Person');
    final moved = 'moved-$email';
    await expectLater(
      here.api.updateMe({'email': moved, 'current_password': 'wrong-password'}),
      refusedWith('current_password', 'wrong_password'),
    );
    await expectLater(here.api.updateMe({'email': moved}), refusedWith('current_password', 'required'));
    await expectLater(
      here.api.updateMe({'phone_number': '0751$digits', 'current_password': _first}),
      refusedWith('phone_number', 'unique'),
    );
    expect((await here.api.updateMe({'email': moved, 'current_password': _first})).email, moved);
    expect((await there.api.me()).email, moved); // the other session goes on

    // A password change, with a request that leaves only after it: the server's real refusal, and the retry.
    var held = here.wire.holdGet = Completer<void>();
    var late = here.api.me();
    await here.api.changePassword(_first, _second);
    held.complete();
    expect((await late).email, moved);
    expect(here.wire.refused, ['password_changed']);
    expect(here.ended, 0);

    // The other session is over, and its refresh token with it.
    await expectLater(there.api.me(), throwsA(isA<ApiError>()));
    expect(there.ended, 1);
    expect(there.store.values, isEmpty);
    await expectLater(there.api.login(moved, _first), throwsA(isA<ApiError>()));
    await there.api.login(moved, _second);

    // Signing out elsewhere: the server refuses the old token with the other code.
    here.wire.refused.clear();
    held = here.wire.holdGet = Completer<void>();
    late = here.api.me();
    await here.api.signOutOthers(_second);
    held.complete();
    expect((await late).email, moved);
    expect(here.wire.refused, ['token_not_valid']);
    expect(here.ended, 0);
    await expectLater(there.api.me(), throwsA(isA<ApiError>()));

    // Requests running all the way through a change: none fails, and the session stays.
    final requests = <Future<Object?>>[
      for (var i = 0; i < 20; i++) Future.delayed(Duration(milliseconds: i * 60), here.api.me),
    ];
    final change = Future.delayed(const Duration(milliseconds: 300), () => here.api.changePassword(_second, _third));
    await Future.wait([...requests, change]);
    expect(here.ended, 0);
    await here.api.me();

    // The answer to a change is lost after the server made it: never sent again, signed out, and told why.
    here.wire.loseAnswer = true;
    await expectLater(
      here.api.changePassword(_third, _first),
      throwsA(isA<ApiError>().having((e) => e.code, 'code', ApiError.network)),
    );
    expect(here.ended, 1);
    expect(here.api.passwordUncertain, isTrue);
    expect(here.store.values, isEmpty);
    await here.api.login(moved, _first); // the new password is the one that works
    expect(here.api.passwordUncertain, isFalse);
  }, skip: _live ? false : 'needs a disposable server: --dart-define=LIVE_ACCOUNT=true', timeout: const Timeout(Duration(minutes: 2)));

  test('two signed-in devices: each is listed, and one signs the other out', () async {
    final stamp = DateTime.now().millisecondsSinceEpoch.toString();
    final digits = stamp.substring(stamp.length - 7);
    final email = 'live-a5-$stamp@example.test';
    final here = Device(), there = Device(), stranger = Device();
    await here.api.register({'full_name': 'Live Person', 'email': email, 'phone_number': '0753$digits', 'password': _first});
    await stranger.api.register(
      {'full_name': 'Someone Else', 'email': 'other-$email', 'phone_number': '0754$digits', 'password': _first},
    );
    Future<void> signInThere() async {
      debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
      addTearDown(() => debugDefaultTargetPlatformOverride = null);
      await there.api.login(email, _first);
      debugDefaultTargetPlatformOverride = null;
    }

    Future<List<DeviceSession>> list(Device device) async => (await device.api.sessions()).results;
    Matcher refusal(String code) => throwsA(isA<ApiError>().having((e) => e.code, 'code', code));

    await signInThere();
    final both = await list(here);
    final mine = both.singleWhere((d) => d.current), other = both.singleWhere((d) => !d.current);
    expect((both.length, mine.platform, other.platform), (2, 'android', 'ios'));
    expect((await list(there)).singleWhere((d) => d.current).ref, other.ref);

    // Refused, and nothing changes: a wrong password, the one in use, and someone else's.
    await expectLater(here.api.endSession(other.ref, 'wrong-password'), refusedWith('current_password', 'wrong_password'));
    await expectLater(here.api.endSession(mine.ref, _first), refusedWith('non_field_errors', 'current_session'));
    await expectLater(here.api.endSession((await list(stranger)).single.ref, _first), refusal('not_found'));
    expect(await list(here), hasLength(2));

    await here.api.endSession(other.ref, _first);
    await expectLater(there.api.me(), throwsA(isA<ApiError>())); // its next request
    expect(there.ended, 1);
    expect(there.store.values, isEmpty);
    expect(await list(here), hasLength(1));
    expect(here.ended, 0);
    await expectLater(here.api.endSession(other.ref, _first), refusal('not_found'));

    // The answer is lost after the server did it: it is sent once, and the list says what happened.
    await signInThere();
    final again = (await list(here)).singleWhere((d) => !d.current);
    here.wire.posts.clear();
    here.wire.loseAnswer = true;
    await expectLater(here.api.endSession(again.ref, _first), refusal(ApiError.network));
    expect(here.wire.posts, ['/api/auth/sessions/${again.ref}/end/']);
    expect(await list(here), hasLength(1));
    await expectLater(there.api.me(), throwsA(isA<ApiError>()));
    expect((there.ended, here.ended), (2, 0));

    // The other way round.
    await signInThere();
    await there.api.endSession(mine.ref, _first);
    await expectLater(here.api.me(), throwsA(isA<ApiError>()));
    expect(here.ended, 1);

    // The Super Admin sees their own and can end none.
    if (_root.isNotEmpty) {
      final root = Device(), second = Device();
      await root.api.login(_root, _rootPassword);
      await second.api.login(_root, _rootPassword);
      final ends = (await list(root)).firstWhere((d) => !d.current);
      await expectLater(root.api.endSession(ends.ref, _rootPassword), refusal('permission_denied'));
      expect((await second.api.me()).isSuperAdmin, isTrue);
    }
  }, skip: _live ? false : 'needs a disposable server: --dart-define=LIVE_ACCOUNT=true', timeout: const Timeout(Duration(minutes: 2)));
}
