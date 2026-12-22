/// The app's push client against a running Django server, with only the phone's push service simulated.
///
/// Skipped unless a password for new accounts is supplied: `flutter test test/live_push_test.dart
/// --dart-define=LIVE_PASSWORD=... --dart-define=API_URL=http://127.0.0.1:8001/api`, with a server running with
/// `DJANGO_PUSH_PROVIDER=fcm` on a *disposable* database and this shell holding that server's environment (the test
/// reads and writes it through `manage.py shell`, after `e2e/require_disposable.py`). Never use a real database.
library;

import 'dart:io';

import 'package:dastkar/api.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

import 'fake_push.dart';
import 'fakes.dart';

const _password = String.fromEnvironment('LIVE_PASSWORD');

/// A network that can be cut, wholly or for the paths that contain [cut].
class Network extends http.BaseClient {
  final _real = http.Client();
  String? cut;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) {
    if (cut case final part? when request.url.path.contains(part)) throw http.ClientException('offline');
    return _real.send(request);
  }
}

Future<String> django(List<String> arguments) async {
  final done = await Process.run(
    File('../backend/.venv/Scripts/python.exe').absolute.path,
    arguments,
    workingDirectory: '../backend',
  );
  if (done.exitCode != 0) throw StateError('${done.stderr}');
  return (done.stdout as String).trim().split('\n').last.trim();
}

Future<void> until(bool Function() done) async {
  for (var i = 0; i < 100 && !done(); i++) {
    await Future<void>.delayed(const Duration(milliseconds: 100));
  }
  expect(done(), true);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized(); // the session clears the image cache
  HttpOverrides.global = null; // and these requests are real
  test(
    'register, open a pushed reference, release and sign out, against the real API',
    () async {
      await django(['e2e/require_disposable.py']);
      final stamp = DateTime.now().millisecondsSinceEpoch % 10000000;
      final email = 'push$stamp@example.test';
      final store = MemoryStore();
      final fake = FakePush();
      final network = Network();
      final session = Session(ApiClient(store: store, client: network), store, push: fake);
      await session.start();
      await session.register(fullName: 'Push Test', email: email, phone: '+96475${'$stamp'.padLeft(8, '0')}', password: _password);
      await until(() => session.push.ask);

      Future<String> phones() => django([
        'manage.py', 'shell', '-c',
        "from push.models import Device; print(','.join(f'{d.installation_id}/{d.platform}' for d in Device.objects.filter(user__email='$email')) or 'none')",
      ]);
      expect(await phones(), 'none');
      await session.push.turnOn();
      expect((session.push.on, session.push.error), (true, null));
      expect(await phones(), '${fake.id}/android');

      final reference = await django([
        'manage.py', 'shell', '-c',
        "from accounts.models import User; from artisans.models import Notification; from push.models import Outbox; "
            "n = Notification.objects.create(user=User.objects.get(email='$email'), kind='order_confirmed', message='DK-LIVE'); "
            "print(Outbox.objects.get(notice_id=n.pk).ref)",
      ]);
      final notice = await session.api.openPush(reference);
      expect((notice.kind, notice.number), ('order_confirmed', 'DK-LIVE'));
      await expectLater(
        session.api.openPush('00000000-0000-0000-0000-000000000000'),
        throwsA(isA<ApiError>().having((e) => e.status, 'status', 404)),
      );

      await session.push.resumed();
      expect(await phones(), '${fake.id}/android');
      await session.push.turnOff();
      expect(await phones(), 'none');
      await session.push.turnOn();
      expect(await phones(), '${fake.id}/android');
      await session.logout();
      await session.push.resumed(); // waits for the queued release
      expect(await phones(), 'none');
      expect(store.values.keys.where((k) => k.startsWith('push_re')), isEmpty);

      // A second account on the same phone, after the first signed out offline.
      Future<String> owners() => django([
        'manage.py', 'shell', '-c',
        "from push.models import Device; print(','.join(d.user.email for d in Device.objects.filter(installation_id='${fake.id}')) or 'none')",
      ]);
      await session.login(email, _password);
      await until(() => session.push.on); // this account had it on
      final old = store.values['push_registration']!;
      network.cut = '';
      await session.logout();
      await session.push.resumed();
      expect(await owners(), email); // nothing could be removed remotely
      network.cut = 'push/release/'; // and the release still cannot be sent when the next person signs in
      final second = 'push${stamp}b@example.test';
      await session.register(fullName: 'Push Two', email: second, phone: '+96476${'$stamp'.padLeft(8, '0')}', password: _password);
      await until(() => session.push.ask);
      await session.push.turnOn();
      expect(await owners(), second);
      network.cut = null;
      await session.api.releaseDevice(old, store.values['push_secret']!); // the first account's release, late
      await session.push.resumed(); // and the one the app had kept
      expect(await owners(), second);
      expect(session.push.on, true);
    },
    skip: _password.isEmpty ? 'needs a disposable server' : false,
    timeout: const Timeout(Duration(minutes: 3)),
  );
}
