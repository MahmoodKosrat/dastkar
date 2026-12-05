/// The signed-in account's saved products and shops, shared by every heart on screen.
library;

import 'dart:async';

import 'package:flutter/foundation.dart';

import 'api.dart';

class FavoritesStore extends ChangeNotifier {
  FavoritesStore(this._api);

  final ApiClient _api;
  final _products = <int>{};
  final _shops = <String>{};
  final _wanted = <String, bool>{};
  final _busy = <String>{};
  int _epoch = 0; // changes with the account: answers for an earlier one are dropped
  bool _loaded = false;

  /// Changes with the account; an answer that started under another value is stale.
  int get epoch => _epoch;

  bool hasProduct(int id) => _products.contains(id);
  bool hasShop(String slug) => _shops.contains(slug);

  /// Loaded when the first heart appears, so screens without hearts cost no request.
  void ensureLoaded() {
    if (!_loaded) unawaited(reload());
  }

  Future<void> reload() async {
    final epoch = ++_epoch;
    _loaded = true; // not asked again while this one runs; a failure below allows the next try
    try {
      final ids = await _api.favoriteIds();
      if (epoch != _epoch) return;
      _products
        ..clear()
        ..addAll(ids.products);
      _shops
        ..clear()
        ..addAll(ids.shops);
      notifyListeners();
    } on ApiError {
      if (epoch == _epoch) _loaded = false; // the next heart or list asks again
    }
  }

  /// What a Favorites page just showed as live and saved, so a failed or late ids request
  /// cannot make a saved item look unsaved. Items being changed right now are left alone.
  void learn({Iterable<int> products = const [], Iterable<String> shops = const []}) {
    for (final id in products) {
      if (!_busy.contains('p$id')) _products.add(id);
    }
    for (final slug in shops) {
      if (!_busy.contains('s$slug')) _shops.add(slug);
    }
    notifyListeners();
  }

  /// Sign-out and account switching: nothing of the previous account stays.
  void clear() {
    _epoch++;
    _loaded = false;
    _products.clear();
    _shops.clear();
    _wanted.clear();
    _busy.clear();
    notifyListeners();
  }

  /// Returns the failure, if any; the heart is already back to the last confirmed state then.
  Future<ApiError?> setProduct(int id, bool saved) => _set(
    'p$id',
    saved,
    () => _products.contains(id),
    (on) => on ? _products.add(id) : _products.remove(id),
    (on) => _api.setFavoriteProduct(id, on),
  );

  Future<ApiError?> setShop(String slug, bool saved) => _set(
    's$slug',
    saved,
    () => _shops.contains(slug),
    (on) => on ? _shops.add(slug) : _shops.remove(slug),
    (on) => _api.setFavoriteShop(slug, on),
  );

  /// Optimistic, and safe for rapid taps: one request runs at a time per item and always
  /// ends with the last wish, so the server never ends up opposite to the heart.
  Future<ApiError?> _set(
    String key,
    bool wanted,
    bool Function() has,
    void Function(bool) apply,
    Future<void> Function(bool) send,
  ) async {
    final epoch = _epoch;
    var confirmed = has();
    _wanted[key] = wanted;
    apply(wanted);
    notifyListeners();
    if (!_busy.add(key)) return null; // the running loop sends the latest wish
    ApiError? failure;
    try {
      while (epoch == _epoch && _wanted[key] != confirmed) {
        final target = _wanted[key]!;
        try {
          await send(target);
          confirmed = target;
        } on ApiError catch (error) {
          failure = error;
          break;
        }
      }
      if (epoch != _epoch) return null; // another account now: this outcome is nobody's to see
      apply(confirmed);
      notifyListeners();
    } finally {
      if (epoch == _epoch) {
        _busy.remove(key);
        _wanted.remove(key);
      }
    }
    return failure;
  }
}
