import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Holds the session tokens and the chosen language.
abstract class KeyValueStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);
}

/// Android Keystore and iOS Keychain. On the web the values are encrypted in
/// browser storage, which scripts on the same origin could still reach.
class SecureStore implements KeyValueStore {
  const SecureStore();

  static const _storage = FlutterSecureStorage();

  @override
  Future<String?> read(String key) async {
    try {
      return await _storage.read(key: key);
    } catch (_) {
      // Unreadable data (for example restored without its key) means signed out.
      await _storage.delete(key: key);
      return null;
    }
  }

  @override
  Future<void> write(String key, String value) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);
}
