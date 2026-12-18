/// Reviews and ratings as the Stage 12.2 API sends them. Pure data: no request is made here.
///
/// The server decides what a review may do now (`actions`), how many edits are left and until when;
/// these classes only carry those answers, they never work them out.
library;

/// A product's rating: the average (null while nobody rated it), the number of reviews and, on the
/// product page only, how many reviews gave each of 1 to 5 stars.
class RatingSummary {
  const RatingSummary({this.average, this.count = 0, this.distribution});

  factory RatingSummary.fromJson(Object? json) {
    if (json is! Map<String, dynamic>) return none;
    final raw = json['distribution'];
    return RatingSummary(
      average: (json['average'] as num?)?.toDouble(),
      count: json['count'] as int? ?? 0,
      distribution: raw is Map<String, dynamic> ? {for (var n = 1; n <= 5; n++) n: raw['$n'] as int? ?? 0} : null,
    );
  }

  /// Nothing is known (an older answer without the key): shown as unrated.
  static const none = RatingSummary();

  final double? average;
  final int count;

  /// Star (1 to 5) -> number of reviews; only the product page carries it.
  final Map<int, int>? distribution;

  /// An unrated product is not a product rated zero.
  bool get rated => average != null && count > 0;
}

/// A review as everyone sees it. Nothing here identifies the buyer: the app says "Verified buyer".
class PublicReview {
  PublicReview.fromJson(Map<String, dynamic> json)
    : ref = json['ref'] as String,
      rating = json['rating'] as int,
      body = json['body'] as String? ?? '',
      createdOn = DateTime.parse(json['created_on'] as String),
      edited = json['edited'] == true;

  final String ref;
  final int rating;
  final String body;
  final DateTime createdOn;
  final bool edited;
}

/// A review as its author sees it: what the server says it is now and what may be done to it.
class OwnReview {
  OwnReview.fromJson(Map<String, dynamic> json)
    : ref = json['ref'] as String,
      product = json['product'] as int,
      productTitle = json['product_title'] as String? ?? '',
      rating = json['rating'] as int,
      body = json['body'] as String? ?? '',
      createdOn = DateTime.parse(json['created_on'] as String),
      edited = json['edited'] == true,
      state = json['state'] as String,
      hiddenReason = json['hidden_reason'] as String? ?? '',
      version = json['version'] as int,
      publiclyVisible = json['publicly_visible'] == true,
      editUntil = DateTime.tryParse(json['edit_until'] as String? ?? '')?.toLocal(),
      editsLeft = json['edits_left'] as int? ?? 0,
      actions = [for (final a in json['actions'] as List<dynamic>? ?? const []) a as String];

  final String ref;
  final int product;
  final String productTitle;
  final int rating;
  final String body;
  final DateTime createdOn;
  final bool edited;

  /// `published`, `withdrawn` (by the author) or `hidden` (by moderators): independent of each other.
  final String state;

  /// Written by a moderator for the author; empty unless [state] is `hidden`.
  final String hiddenReason;

  /// Every change must send the version it was made from.
  final int version;

  /// Published and its product is shown: a published review of an unlisted product is not "withdrawn".
  final bool publiclyVisible;
  final DateTime? editUntil;
  final int editsLeft;

  /// `edit`, `withdraw` and `republish`, exactly as the server allows them now.
  final List<String> actions;

  bool can(String action) => actions.contains(action);
  bool get isPublished => state == 'published';
  bool get isWithdrawn => state == 'withdrawn';
  bool get isHidden => state == 'hidden';
}

/// A purchase the Customer may still review: one line per product, never one per order.
class PendingReview {
  PendingReview.fromJson(Map<String, dynamic> json)
    : product = json['product'] as int,
      title = json['title'] as String,
      order = json['order'] as String,
      deliveredOn = DateTime.parse(json['delivered_on'] as String),
      reviewUntil = DateTime.parse(json['review_until'] as String).toLocal(),
      productPublic = json['product_public'] == true;

  final int product;
  final String title;
  final String order;
  final DateTime deliveredOn;
  final DateTime reviewUntil;
  final bool productPublic;
}

/// The review keys of one line of the Customer's own order.
class LineReview {
  LineReview.fromJson(Map<String, dynamic> json)
    : ref = json['ref'] as String,
      rating = json['rating'] as int,
      state = json['state'] as String;

  final String ref;
  final int rating;
  final String state;
}
