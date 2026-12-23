import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/painting.dart';

import 'api.dart';
import 'cart.dart';
import 'favorites.dart';
import 'l10n.dart';
import 'messaging.dart';
import 'models.dart';
import 'notices.dart';
import 'push.dart';
import 'reports.dart';
import 'reviews.dart';
import 'storage.dart';

enum SessionStatus { loading, signedOut, signedIn, offline }

typedef PendingReset = ({String email, String request});

/// Who is using the app, and in which language.
class Session extends ChangeNotifier {
  Session(this.api, this._store, {PushProvider push = const NoPush()}) : _phone = push {
    api.onSessionEnded = () => _signedOut(api.passwordUncertain ? T.passwordUncertain : T.sessionEnded);
  }

  final ApiClient api;
  final KeyValueStore _store;
  final PushProvider _phone;
  late final push = PushStore(api, _store, _phone, onReceived: notices.summaryNow);
  late final favorites = FavoritesStore(api);
  late final cart = CartStore(api, _store);
  late final messaging = MessagingStore(
    api,
    _store,
    onRoleRefused: refreshUser,
  );

  late final notices = NotificationStore(api, messaging);
  late final reviews = ReviewsStore(api);
  late final reports = ReportsStore(api, _store);

  SessionStatus status = SessionStatus.loading;
  Account? user;
  int _edits = 0; // changes to the account made here: a reload read before one must not undo it
  AppLanguage language = AppLanguage.en;

  /// Why a saved session could not be checked at start-up.
  ApiError? startError;

  /// Set when someone signs up through the Artisan option: the home screen then
  /// opens the application once.
  bool applyAfterSignIn = false;

  /// A one-time message for the next screen.
  T? notice;

  Future<void> start() async {
    status = SessionStatus.loading;
    notifyListeners();
    final saved = await _store.read('language');
    language = AppLanguage.fromCode(
      saved ?? PlatformDispatcher.instance.locale.languageCode,
    );
    await pendingReset(); // an expired one does not stay on the phone
    await api.restore();
    if (!api.hasSession) return _signedOut(null);
    try {
      await _signedIn(await api.me());
    } on ApiError catch (error) {
      if (!api.hasSession) {
        _signedOut(T.sessionEnded);
      } else {
        // Keep the tokens: the server may simply be unreachable.
        startError = error;
        status = SessionStatus.offline;
        notifyListeners();
      }
    }
  }

  Future<void> login(String email, String password) async =>
      _signedIn(await api.login(email, password));

  Future<void> register({
    required String fullName,
    required String email,
    required String phone,
    required String password,
  }) async {
    final account = await api.register({
      'full_name': fullName,
      'email': email,
      'phone_number': phone,
      'password': password,
      'preferred_language': language.code,
    });
    await _signedIn(account, notice: T.accountReady);
  }

  Future<void> logout() async {
    await messaging.signOut(); // unanswered messages do not stay on the phone
    if (user case final account?) await reports.signOut(account.id);
    await api.logout();
    _signedOut(null);
  }

  /// Reloads roles and permissions: after a refusal, or on returning to the app.
  Future<void> refreshUser() async {
    if (user == null) return;
    try {
      final wasArtisan = user!.isArtisan;
      final wasDriver = user!.isDriver;
      final generation = api.generation;
      final edits = _edits;
      bool overtaken() => generation != api.generation || edits != _edits;
      final account = await api.me();
      if (overtaken()) return;
      if (wasArtisan && !account.isArtisan) messaging.dropShop();
      if (wasArtisan != account.isArtisan || wasDriver != account.isDriver) notices.rolesChanged();
      if (account.isAdmin != user!.isAdmin || account.isSuperAdmin != user!.isSuperAdmin) {
        reports.clear(); // what was read under the old authority must not stay reachable
      }
      if (account.isAdmin != user!.isAdmin) {
        if (account.isAdmin) notices.reset();
        account.isAdmin
            ? messaging.reset()
            : await messaging.restore(account.id, artisan: account.isArtisan);
        unawaited(push.signedIn(account));
      }
      if (overtaken()) return;
      user = account;
      notifyListeners();
    } on ApiError {
      // A rejected session is already handled; anything else can wait.
    }
  }

  /// The account language wins after sign-in; guests keep theirs on the device.
  Future<void> setLanguage(AppLanguage value) async {
    final previous = language;
    language = value;
    notifyListeners();
    if (user != null) {
      try {
        final updated = await api.saveLanguage(value.code);
        _edits++;
        user = updated;
      } on ApiError {
        language = previous;
        notifyListeners();
        rethrow;
      }
    }
    await _store.write('language', value.code);
    notifyListeners();
  }

  /// The caller's own name, email and phone; only what changed is sent.
  Future<void> updateProfile(Map<String, Object?> changes) => _edit(() => api.updateMe(changes));

  /// This device stays signed in and every other session ends. Not a sign-in: nothing is reloaded or re-registered.
  Future<void> changePassword(String current, String next) => _edit(() => api.changePassword(current, next));

  Future<void> signOutOthers(String current) => _edit(() => api.signOutOthers(current));

  Future<void> verifyEmail(String code, String current) => _edit(() => api.verifyEmail(code, current));

  /// False: nothing was open. It was closed meanwhile, so the profile is read again and the banner goes. Nothing is
  /// remembered after an objection: the server does not say which recovery is open, and a later one must be objectable.
  Future<bool> disputeRecovery(String current) async {
    final found = await api.disputeRecovery(current);
    if (!found) await refreshUser();
    return found;
  }

  // --- A forgotten password ---------------------------------------------------

  /// A reset asked for and not finished, kept for the 15 minutes its code lasts, because Android may close the app
  /// while the person reads the email: the address and the server's request number, never a code or a password.
  static const _resetKey = 'password_reset';
  static const resetLifetime = Duration(minutes: 15);

  Future<PendingReset?> pendingReset() async {
    final saved = await _store.read(_resetKey);
    if (saved == null) return null;
    try {
      final json = jsonDecode(saved) as Map<String, dynamic>;
      final age = DateTime.now().difference(DateTime.parse(json['at'] as String));
      if (!age.isNegative && age < resetLifetime) {
        return (email: json['email'] as String, request: json['request'] as String);
      }
    } on FormatException {
      // Not ours, or damaged: thrown away.
    } on TypeError {
      // The same.
    }
    await _store.delete(_resetKey);
    return null;
  }

  /// Asks for a code. An earlier request is replaced only once the server has answered this one.
  Future<PendingReset> askReset(String email) async {
    final request = await api.forgotPassword(email);
    final at = DateTime.now().toIso8601String();
    await _store.write(_resetKey, jsonEncode({'email': email, 'request': request, 'at': at}));
    return (email: email, request: request);
  }

  Future<void> finishReset(String request, String code, String newPassword) async {
    await api.resetPassword(request, code, newPassword);
    await _store.delete(_resetKey);
  }

  Future<void> _edit(Future<Account> Function() change) async {
    final generation = api.generation;
    final account = await change();
    // The session may have ended while the answer was being saved: nothing is restored.
    if (generation != api.generation || user == null) return;
    _edits++;
    user = account;
    notifyListeners();
  }

  Future<void> _signedIn(Account account, {T? notice}) async {
    user = account;
    language = AppLanguage.fromCode(account.language);
    await _store.write('language', language.code);
    await _store.delete(_resetKey);
    this.notice = notice;
    status = SessionStatus.signedIn;
    favorites.clear(); // never carry the previous account's hearts over
    reviews.clear();
    reports.clear();
    cart.reset();
    notices.reset();
    messaging.reset();
    _forgetPictures();
    await cart.restore(account.id);
    if (!account.isAdmin) await reports.restore(account.id); // an unanswered filing of this account only
    // Staff have no messaging.
    await messaging.restore(
      account.id,
      artisan: account.isArtisan,
      staff: account.isAdmin,
    );
    unawaited(push.signedIn(account)); // never waited for: push must not delay a sign-in
    notifyListeners();
  }

  /// Private pictures are cached by address, not by account: another account must never see them.
  void _forgetPictures() => PaintingBinding.instance.imageCache
    ..clear()
    ..clearLiveImages();

  // A pending reset is not dropped here: this also runs at every start without a session.
  void _signedOut(T? reason) {
    user = null;
    favorites.clear();
    reviews.clear();
    reports.clear();
    cart.reset();
    notices.reset();
    messaging.reset();
    unawaited(push.signedOut());
    _forgetPictures();
    notice = reason;
    status = SessionStatus.signedOut;
    notifyListeners();
  }
}
