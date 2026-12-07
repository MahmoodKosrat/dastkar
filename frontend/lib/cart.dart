/// The signed-in account's cart, shared by the badge, the product page and the cart screen.
library;

import 'dart:async';

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'models.dart';

class CartStore extends ChangeNotifier {
  CartStore(this._api);

  final ApiClient _api;
  CartData? data;
  ApiError? loadError;
  int _epoch = 0; // changes with the account: answers for an earlier one are dropped
  int _pending = 0;
  bool _asked = false;
  Future<void> _queue = Future.value();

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

  /// Sign-out and account switching: nothing of the previous account stays.
  void reset() {
    _epoch++;
    _asked = false;
    _pending = 0;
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
