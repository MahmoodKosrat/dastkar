/// Phone notifications (Stage 13.1B). The server sends one generic sentence and a random reference
/// (docs/artisans.md); this registers the phone for the signed-in account, releases it again, and hands a tapped
/// reference to the app. Nothing here may delay or fail signing in or out.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'models.dart';
import 'storage.dart';

/// What the phone's push service does for the app: Firebase on Android (push_firebase.dart), nothing elsewhere.
abstract class PushProvider {
  /// The server's name for the platform.
  String get platform;

  /// False when this build or phone has no push; nothing else is then asked of it.
  Future<bool> start();

  /// Whether the phone lets the app show notifications; [ask] puts the system's question first.
  Future<bool> permitted({bool ask = false});

  /// Registers with the push service and answers the installation ID. Only with permission.
  Future<String> register();

  Future<void> unregister();

  /// A new installation ID.
  Stream<String> get renewed;

  /// The reference of a tapped push, also of the one that started the app.
  Stream<String> get tapped;

  /// A push arrived while the app is open.
  Stream<void> get received;
}

/// No push: the default, and every test that is not about push.
class NoPush implements PushProvider {
  const NoPush();

  @override
  String get platform => 'android';
  @override
  Future<bool> start() async => false;
  @override
  Future<bool> permitted({bool ask = false}) async => false;
  @override
  Future<String> register() async => throw StateError('no push');
  @override
  Future<void> unregister() async {}
  @override
  Stream<String> get renewed => const Stream.empty();
  @override
  Stream<String> get tapped => const Stream.empty();
  @override
  Stream<void> get received => const Stream.empty();
}

enum PushState { off, on, blocked, failed }

/// A tapped reference comes from outside the app (any app can start the activity), so only this shape is used.
final _reference = RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$');

const _secretKey = 'push_secret'; // one per installation
const _registrationKey = 'push_registration'; // the live registration
const _releaseKey = 'push_release'; // one still to be removed from the server
const _serviceKey = 'push_service'; // the push service may hold a registration of this phone
String _preference(int account) => 'push_on_$account';
const _patience = Duration(seconds: 30); // how long a step waits for an unregistration

class PushStore extends ChangeNotifier {
  PushStore(this.api, this._store, this.provider, {this.onReceived}) {
    provider.tapped.listen(_tapped);
    provider.renewed.listen(_renewed);
    provider.received.listen((_) => onReceived?.call());
  }

  final ApiClient api;
  final KeyValueStore _store;
  final PushProvider provider;
  final VoidCallback? onReceived;

  /// This phone has push and this account may use it.
  bool available = false;

  /// The one question after sign-in is waiting to be asked.
  bool ask = false;
  bool busy = false;
  PushState state = PushState.off;
  ApiError? error;
  bool get on => state == PushState.on;

  String? _tap;
  String? get tap => _tap;

  int? _account; // the signed-in account that may use push
  int _epoch = 0; // changes with the account
  bool _closed = false; // signed out, or staff: a tap now is for no one
  String? _sent; // the installation ID last registered
  Future<bool>? _ready;
  Future<void> _queue = Future.value();
  Future<void>? _leaving; // an unregistration still running at the push service

  Future<bool> _start() => _ready ??= provider.start().catchError((Object _) => false);

  /// One step after another, so that a late release or registration never overtakes a newer one.
  Future<void> _next(Future<void> Function() step) => _queue = _queue.then((_) => step()).catchError((Object _) {});

  Future<void> signedIn(Account account) {
    if (account.isAdmin) return signedOut(); // staff have none, and a phone used before is released
    if (_account == account.id) return Future.value();
    _account = account.id;
    _closed = false;
    _reset();
    final epoch = ++_epoch;
    return _next(() async {
      final works = await _start();
      final wanted = await _store.read(_preference(account.id));
      // Wanted: only a release left by an offline sign-out is sent. Otherwise anything left behind is ended.
      await (wanted == '1' ? _release() : _drop());
      if (!works || epoch != _epoch) return;
      available = true;
      switch (wanted) {
        case '1':
          await _register(epoch);
        case null:
          ask = true;
      }
      if (epoch == _epoch) notifyListeners();
    });
  }

  Future<void> signedOut() {
    _account = null;
    _closed = true;
    _tap = null;
    _reset();
    _epoch++;
    notifyListeners();
    return _next(() async {
      await _start(); // a tap that started the app is announced now, while it is for no one
      await _drop();
    });
  }

  void _reset() {
    available = false;
    ask = false;
    busy = false;
    state = PushState.off;
    error = null;
  }

  Future<void> turnOn() => _choose(true);

  /// Also "not now": the account is not asked again on this phone.
  Future<void> turnOff() => _choose(false);

  Future<void> _choose(bool wanted) {
    final account = _account;
    final epoch = _epoch;
    if (account == null || !available) return Future.value();
    ask = false;
    busy = true;
    notifyListeners();
    return _next(() async {
      if (epoch != _epoch) return;
      await _store.write(_preference(account), wanted ? '1' : '0');
      if (wanted) {
        await _register(epoch, ask: true);
      } else {
        state = PushState.off;
        error = null;
        await _drop();
      }
      if (epoch != _epoch) return;
      busy = false;
      notifyListeners();
    });
  }

  /// Back in the app: the phone's settings may have changed, and a release or registration may be waiting.
  Future<void> resumed() {
    final account = _account;
    final epoch = _epoch;
    return _next(() async {
      if (_closed) return _drop(); // signed out: finish what an offline sign-out left
      await _release();
      if (account == null || !available || epoch != _epoch) return;
      if (await _store.read(_preference(account)) != '1') return;
      if (state != PushState.on || !await provider.permitted()) await _register(epoch);
      if (epoch == _epoch) notifyListeners();
    });
  }

  Future<void> _register(int epoch, {bool ask = false}) async {
    try {
      final permitted = await provider.permitted(ask: ask);
      if (epoch != _epoch) return;
      if (!permitted) {
        state = PushState.blocked;
        await _drop();
        return;
      }
      await _release(); // first, so that an old release cannot remove what follows
      if (!await _left()) throw StateError('still unregistering');
      await _store.write(_serviceKey, '1'); // before asking, so that a lost answer is still unregistered
      final id = await provider.register();
      if (epoch == _epoch) await _send(id, epoch);
    } on ApiError catch (failure) {
      _failed(epoch, failure);
    } catch (_) {
      _failed(epoch, null); // the push service could not be reached
    }
  }

  Future<void> _send(String id, int epoch) async {
    final registration = await api.registerDevice(installationId: id, secret: await _secret(), platform: provider.platform);
    // Kept even if push was dropped meanwhile (the account became staff): the queued drop releases it. After a
    // sign-out the client refuses the late answer instead, and unregistering covers that.
    await _store.write(_registrationKey, registration);
    // Within one sign-in the server answers the same registration again: a release still waiting for it is void.
    if (await _store.read(_releaseKey) == registration) await _store.delete(_releaseKey);
    if (epoch != _epoch) return;
    _sent = id;
    state = PushState.on;
    error = null;
  }

  void _failed(int epoch, ApiError? failure) {
    if (epoch != _epoch) return;
    state = PushState.failed;
    error = failure;
  }

  void _renewed(String id) {
    final epoch = _epoch;
    _next(() async {
      // Registering announces the same ID again; only a new one is sent.
      if (epoch != _epoch || state != PushState.on || id == _sent) return;
      try {
        await _send(id, epoch);
      } on ApiError catch (failure) {
        _failed(epoch, failure);
      }
      if (epoch == _epoch) notifyListeners();
    });
  }

  /// Ends whatever this phone holds: releases the registration at the server and unregisters at the push service.
  Future<void> _drop() async {
    _sent = null;
    final live = await _store.read(_registrationKey);
    if (live != null) {
      await _store.write(_releaseKey, live);
      await _store.delete(_registrationKey);
    }
    await _release();
    if (await _store.read(_serviceKey) == null || !await _start()) return;
    _leaving ??= provider.unregister().then((_) => _store.delete(_serviceKey)).whenComplete(() => _leaving = null);
    await _left(); // failed or still running: tried or waited for again at the next step
  }

  /// Waits for a running unregistration. It names the installation, which every account on the phone shares, and the
  /// push service does not order it against a later registration: so nothing registers until it has ended.
  /// False: it has not ended yet.
  Future<bool> _left() async {
    try {
      await _leaving?.timeout(_patience);
    } on TimeoutException {
      return false;
    } catch (_) {
      // It failed, so it is over.
    }
    return true;
  }

  /// Needs no sign-in, so it also finishes a sign-out made offline. Kept until the server has answered.
  Future<void> _release() async {
    final registration = await _store.read(_releaseKey);
    if (registration == null) return;
    try {
      await api.releaseDevice(registration, await _secret());
      await _store.delete(_releaseKey);
    } on ApiError {
      // Offline or throttled: tried again at the next start, sign-in or return to the app.
    }
  }

  /// Kept across sign-outs: it shows the server that a later account is using the same phone.
  Future<String> _secret() async {
    final saved = await _store.read(_secretKey);
    if (saved != null) return saved;
    final random = Random.secure();
    final secret = base64UrlEncode([for (var i = 0; i < 32; i++) random.nextInt(256)]).replaceAll('=', '');
    await _store.write(_secretKey, secret);
    return secret;
  }

  void _tapped(String reference) {
    if (_closed || !_reference.hasMatch(reference)) return;
    _tap = reference;
    notifyListeners();
  }

  /// A tap is used once.
  String? takeTap() {
    final reference = _tap;
    _tap = null;
    return reference;
  }
}
