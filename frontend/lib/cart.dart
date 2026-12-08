/// The signed-in account's cart, shared by the badge, the product page and the cart screen.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'models.dart';
import 'storage.dart';

class CartStore extends ChangeNotifier {
  CartStore(this._api, this._store);

  final ApiClient _api;
  final KeyValueStore _store;
  int? _user;
  CartData? data;
  ApiError? loadError;
  int _epoch = 0; // changes with the account: answers for an earlier one are dropped
  int _pending = 0;
  bool _asked = false;
  Future<void> _queue = Future.value();

  /// A submitted order whose answer never arrived; it can be looked up, sent again or given up.
  /// Also kept in secure storage under the account's id, so it survives a restart. It holds
  /// ids, quantities and prices only; the address is its id.
  ({String key, Map<String, Object?> body})? unconfirmed;
  bool placing = false;

  bool get busy => _pending > 0;
  int get count => data?.count ?? 0;

  /// Loaded when the first cart badge appears, so other screens cost no request.
  void ensureLoaded() {
    if (!_asked) unawaited(load());
  }

  Future<ApiError?> load() {
    _asked = true;
    return _run(_api.cart, isLoad: true);
  }

  Future<ApiError?> add(int product, {bool replace = false}) => _run(() => _api.addToCart(product, replace: replace));
  Future<ApiError?> setQuantity(int product, int quantity) => _run(() => _api.setCartQuantity(product, quantity));
  Future<ApiError?> remove(int product) => _run(() => _api.removeFromCart(product));
  Future<ApiError?> clear() => _run(_api.clearCart);

  static String _slot(int user) => 'checkout_$user';

  /// After [reset], on signing in: brings back this account's unanswered submission, if any.
  Future<void> restore(int user) async {
    final epoch = _epoch;
    _user = user;
    try {
      final saved = await _store.read(_slot(user));
      if (saved == null || epoch != _epoch) return;
      final json = jsonDecode(saved) as Map<String, dynamic>;
      unconfirmed = (key: json['key'] as String, body: json['body'] as Map<String, dynamic>);
      notifyListeners();
    } catch (_) {
      // Unreadable storage must not block signing in.
    }
  }

  Future<void> _remember(int? user, ({String key, Map<String, Object?> body})? attempt) async {
    if (user == null) return;
    try {
      attempt == null
          ? await _store.delete(_slot(user))
          : await _store.write(_slot(user), jsonEncode({'key': attempt.key, 'body': attempt.body}));
    } catch (_) {
      // Ordering still works; only recovery after a restart is lost.
    }
  }

  /// A new submission. Null when one is being sent, an earlier one is unresolved, or the account
  /// changed meanwhile.
  Future<OrderSummary?> placeOrder(Map<String, Object?> body) {
    if (placing || unconfirmed != null) return Future.value();
    unconfirmed = (key: _newKey(), body: body);
    return retryOrder();
  }

  /// Sends the unresolved submission again; the server checks it against what is true now.
  Future<OrderSummary?> retryOrder() => _resolve((attempt, user) async {
    await _remember(user, attempt); // before sending: the app may not live to see the answer
    try {
      return (await _api.placeOrder(attempt.key, attempt.body), true);
    } on ApiError catch (error) {
      // No answer, a server fault, a rate limit or a refused session says nothing about the
      // order: keep the key. Anything else is a definite refusal.
      final status = error.status ?? 0;
      final unknown = status == 0 || const [401, 403, 429].contains(status) || status >= 500 || error.code == 'server_error';
      if (!unknown) await _forget(user);
      rethrow;
    }
  });

  /// Asks whether the submission made an order. Never creates one. Null: none found (yet).
  Future<OrderSummary?> checkOrder() => _resolve((attempt, _) async {
    try {
      return (await _api.lookupOrder(attempt.key), true);
    } on ApiError catch (error) {
      if (error.code == 'not_found') return (null, false);
      rethrow;
    }
  });

  /// Gives the submission up, so it can never become an order. Returns the order if it already had.
  Future<OrderSummary?> abandonOrder() => _resolve((attempt, _) async => (await _api.abandonOrder(attempt.key), true));

  /// One resolution at a time, for the account that started it. `done` clears the attempt.
  Future<OrderSummary?> _resolve(
    Future<(OrderSummary?, bool done)> Function(({String key, Map<String, Object?> body}) attempt, int? user) action,
  ) async {
    final attempt = unconfirmed;
    if (placing || attempt == null) return null;
    final epoch = _epoch;
    final user = _user;
    placing = true;
    notifyListeners();
    try {
      final (order, done) = await action(attempt, user);
      if (epoch != _epoch) return null; // still stored: its own account recovers it
      if (done) await _forget(user);
      return epoch == _epoch ? order : null;
    } on ApiError {
      if (epoch != _epoch) return null;
      rethrow;
    } finally {
      if (epoch == _epoch) {
        placing = false;
        notifyListeners();
      }
    }
  }

  Future<void> _forget(int? user) async {
    final epoch = _epoch;
    await _remember(user, null);
    if (epoch != _epoch) return;
    unconfirmed = null;
    unawaited(load());
  }

  static String _newKey() {
    final random = Random.secure();
    return [for (var i = 0; i < 16; i++) random.nextInt(256).toRadixString(16).padLeft(2, '0')].join();
  }

  /// Sign-out and account switching: nothing of the previous account stays.
  void reset() {
    _epoch++;
    _asked = false;
    _pending = 0;
    _user = null;
    unconfirmed = null;
    placing = false;
    _queue = Future.value();
    data = null;
    loadError = null;
    notifyListeners();
  }

  /// One request at a time, in the order asked, so an older answer never replaces a newer one.
  /// Returns the failure, if any; for a previous account it returns nothing at all.
  Future<ApiError?> _run(Future<CartData> Function() request, {bool isLoad = false}) {
    final epoch = _epoch;
    final result = Completer<ApiError?>();
    _pending++;
    scheduleMicrotask(notifyListeners);
    _queue = _queue.then((_) async {
      ApiError? failure;
      if (epoch == _epoch) {
        try {
          final next = await request();
          if (epoch == _epoch) {
            data = next;
            loadError = null;
          }
        } on ApiError catch (error) {
          failure = error;
          if (epoch == _epoch && isLoad) {
            loadError = error;
            _asked = false; // the next badge or screen asks again
          }
        }
      }
      if (epoch == _epoch) {
        _pending--;
        notifyListeners();
      }
      result.complete(epoch == _epoch ? failure : null);
    });
    return result.future;
  }
}
