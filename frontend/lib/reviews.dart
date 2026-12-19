/// The signed-in account's review changes, shared by every screen that shows a review (the product page, the
/// Customer's order, My Reviews). The server is the authority: nothing here edits a rating or an allowance
/// on its own, and a change is only ever reported after the server confirmed it.
///
/// What is held is deliberately small: a counter that moves after every confirmed change, so screens read the
/// new state from the server, and the account epoch, so an answer that arrives after a sign-out or another
/// account's sign-in is dropped instead of reaching the new account. Nothing of a review is kept here.
library;

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'models.dart';

/// The outcome of one change: the review as the server now has it, or why not.
class ReviewResult {
  const ReviewResult.ok(OwnReview this.review) : error = null, current = null, stale = false;
  const ReviewResult.failed(ApiError this.error, {this.current}) : review = null, stale = false;

  /// The account changed while the request was out: its answer belongs to nobody on screen.
  const ReviewResult.stale() : review = null, error = null, current = null, stale = true;

  final OwnReview? review;
  final ApiError? error;

  /// A refusal such as `review_changed` carries the review as it is now.
  final OwnReview? current;
  final bool stale;

  bool get ok => review != null;
}

/// What a list needs to know about an account-scoped store: who it belongs to now (`epoch`, which changes with the
/// account) and whether anything it showed has changed (`revision`). Reviews and reports both are one.
abstract class RevisionStore extends ChangeNotifier {
  int get epoch;
  int get revision;
}

class ReviewsStore extends RevisionStore {
  ReviewsStore(this._api);

  final ApiClient _api;
  int _epoch = 0;
  int _revision = 0;

  /// Changes with the account.
  @override
  int get epoch => _epoch;

  /// Rises after every change the server confirmed (or refused with a newer state): read again when it moves.
  @override
  int get revision => _revision;

  /// Sign-out and account switching: nothing of the previous account may be shown to the next.
  void clear() {
    _epoch++;
    _revision++;
    notifyListeners();
  }

  /// Creates the review. The same request again returns the review it made, so after an answer that never
  /// arrived this looks the review up and, if it stands exactly as sent, reports success without a second try.
  Future<ReviewResult> create({required int product, required int rating, required String body}) async {
    final epoch = _epoch;
    try {
      return _done(epoch, await _api.createReview(product: product, rating: rating, body: body));
    } on ApiError catch (error) {
      if (error.code != ApiError.network) return _refused(epoch, error);
      final found = await _lookup(epoch, product);
      if (epoch != _epoch) return const ReviewResult.stale();
      if (found == null) {
        return ReviewResult.failed(error); // nothing was saved, or it cannot be told: sending it again is safe
      }
      if (found.isPublished && found.rating == rating && found.body == body.trim()) return _done(epoch, found);
      return ReviewResult.failed(const ApiError('review_exists', status: 409), current: found);
    }
  }

  /// Every change below is made from [version]; a stale version is refused by the server and is never sent again.
  Future<ReviewResult> edit(String ref, int version, {required int rating, required String body}) =>
      _change(() => _api.editReview(ref, version, rating: rating, body: body));

  Future<ReviewResult> withdraw(String ref, int version) => _change(() => _api.withdrawReview(ref, version));

  Future<ReviewResult> republish(String ref, int version) => _change(() => _api.republishReview(ref, version));

  Future<ReviewResult> _change(Future<OwnReview> Function() send) async {
    final epoch = _epoch;
    try {
      return _done(epoch, await send());
    } on ApiError catch (error) {
      return _refused(epoch, error);
    }
  }

  ReviewResult _done(int epoch, OwnReview review) {
    if (epoch != _epoch) return const ReviewResult.stale();
    _revision++;
    notifyListeners();
    return ReviewResult.ok(review);
  }

  ReviewResult _refused(int epoch, ApiError error) {
    if (epoch != _epoch) return const ReviewResult.stale();
    final current = _summary(error.review);
    if (current != null) {
      _revision++; // the server's state is not what the screens last showed
      notifyListeners();
    }
    return ReviewResult.failed(error, current: current);
  }

  OwnReview? _summary(Map<String, dynamic>? json) {
    if (json == null) return null;
    try {
      return OwnReview.fromJson(json);
    } on TypeError {
      return null;
    }
  }

  /// The author's review of [product], in any state, or null when there is none or it cannot be read now.
  Future<OwnReview?> _lookup(int epoch, int product) async {
    try {
      for (var page = 1; page <= 20; page++) {
        final data = await _api.myReviews(page: page);
        if (epoch != _epoch) return null;
        for (final review in data.results) {
          if (review.product == product) return review;
        }
        if (!data.hasNext) return null;
      }
    } on ApiError {
      // Unreadable too: the original network failure is what the person is told.
    }
    return null;
  }
}
