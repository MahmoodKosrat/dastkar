import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:path_provider/path_provider.dart';

/// Holds the session tokens and the chosen language.
abstract class KeyValueStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

/// Android Keystore and iOS Keychain. On the web the values are encrypted in
/// browser storage, which scripts on the same origin could still reach.
class SecureStore implements KeyValueStore {
  SecureStore({this.support = getApplicationSupportDirectory});

  /// A folder that is deleted together with the app.
  final Future<Directory> Function() support;

  static const _storage = FlutterSecureStorage();

  /// iOS keeps the Keychain when an app is deleted, so a reinstall would open as
  /// the previous account. A marker file goes with the app: without it, whatever
  /// the Keychain holds is left over. False when that could not be checked or
  /// removed: then nothing is read, and the next start tries again.
  late final Future<bool> _ready = _forgetPreviousInstall();

  Future<bool> _forgetPreviousInstall() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.iOS) return true;
    try {
      final marker = File('${(await support()).path}/installed');
      if (!await marker.exists()) {
        await _storage.deleteAll();
        await marker.create(recursive: true);
      }
      return true;
    } catch (_) {
      return false;
    }
  }

  @override
  Future<String?> read(String key) async {
    if (!await _ready) return null;
    try {
      return await _storage.read(key: key);
    } catch (_) {
      // Unreadable data (for example restored without its key) means signed out.
      await _storage.delete(key: key);
      return null;
    }
  }

  @override
  Future<void> write(String key, String value) async {
    await _ready;
    await _storage.write(key: key, value: value);
  }

  @override
  Future<void> delete(String key) async {
    await _ready;
    await _storage.delete(key: key);
  }
}
