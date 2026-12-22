import 'dart:io';

import 'package:dastkar/storage.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

/// The iOS Keychain, which keeps its entries when the app is deleted.
class Keychain {
  final entries = <String, String>{'access': 'old-access', 'refresh': 'old-refresh'};
  int wipes = 0;
  bool locked = false;
  Map<Object?, Object?>? wipedWith;

  Future<Object?> handle(MethodCall call) async {
    final args = call.arguments as Map<Object?, Object?>;
    final key = args['key'] as String?;
    switch (call.method) {
      case 'read':
        return entries[key];
      case 'write':
        entries[key!] = args['value'] as String;
      case 'delete':
        entries.remove(key);
      case 'deleteAll':
        if (locked) throw PlatformException(code: 'Unexpected security result code');
        wipes++;
        wipedWith = args['options'] as Map<Object?, Object?>;
        entries.clear();
    }
    return null;
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
  late Keychain keychain;
  late Directory sandbox; // goes with the app when it is deleted

  setUp(() {
    keychain = Keychain();
    sandbox = Directory.systemTemp.createTempSync('dastkar_reinstall_');
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, keychain.handle);
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
  });

  tearDown(() {
    debugDefaultTargetPlatformOverride = null;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
    sandbox.deleteSync(recursive: true);
  });

  /// One run of the app.
  SecureStore launch() => SecureStore(support: () async => sandbox);

  File marker() => File('${sandbox.path}/installed');

  test('a reinstalled app does not find the previous sign-in', () async {
    final store = launch();

    expect(await store.read('refresh'), isNull);
    expect(await store.read('access'), isNull);
    expect(keychain.entries, isEmpty);
    expect(marker().existsSync(), isTrue);
  });

  test('only the entries the app saved itself are removed', () async {
    await launch().read('refresh');

    // Without a service name the removal would reach every password the app can
    // see, those its libraries keep included.
    expect(keychain.wipedWith?['accountName'], 'flutter_secure_storage_service');
    expect(keychain.wipedWith?['groupId'], isNull);
  });

  test('later launches keep what was saved', () async {
    await launch().write('refresh', 'mine');

    expect(await launch().read('refresh'), 'mine');
    expect(keychain.wipes, 1);
  });

  test('calls made at the same moment wait for one removal', () async {
    final store = launch();

    await Future.wait([store.write('refresh', 'new'), store.read('access'), store.delete('language')]);

    expect(keychain.wipes, 1);
    expect(keychain.entries, {'refresh': 'new'});
  });

  test('what cannot be removed is not read, and is removed the next time', () async {
    keychain.locked = true;
    final first = launch();

    expect(await first.read('refresh'), isNull);
    expect(marker().existsSync(), isFalse);
    expect(keychain.entries['refresh'], 'old-refresh'); // still there, but never handed out

    keychain.locked = false;
    expect(await launch().read('refresh'), isNull);
    expect(keychain.entries, isEmpty);
  });

  test('nothing is removed when the app cannot tell whether it was reinstalled', () async {
    final store = SecureStore(support: () async => throw const FileSystemException('unavailable'));

    expect(await store.read('refresh'), isNull);
    expect(keychain.wipes, 0);
  });

  test('other systems remove their storage with the app, so nothing is removed here', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    final store = SecureStore(support: () async => fail('Android needs no marker'));

    expect(await store.read('refresh'), 'old-refresh');
    expect(keychain.wipes, 0);
  });
}
