/// What the report and moderation API sends (Stage 12.5), parsed and nothing more. The Customer's `MyReport` holds only
/// what the server lets a reporter see: no outcome, note, evidence, resolver or other person. The `Admin*` classes are
/// built only from the Super Admin's answers and are never kept past the screen or the account that read them.
library;

/// The public identifier of what a report is about, as it was filed.
class ReportTarget {
  ReportTarget.fromJson(Map<String, dynamic> json)
    : type = json['type'] as String,
      id = json['id'] as int?,
      slug = json['slug'] as String?,
      ref = json['ref'] as String?;

  final String type; // product, shop or review
  final int? id; // a product
  final String? slug; // a shop
  final String? ref; // a review
}

/// The Customer's summary of a report of theirs.
class MyReport {
  MyReport.fromJson(Map<String, dynamic> json)
    : ref = json['ref'] as String,
      target = ReportTarget.fromJson(json['target'] as Map<String, dynamic>),
      label = json['label'] as String? ?? '',
      reason = json['reason'] as String,
      createdAt = DateTime.parse(json['created_at'] as String),
      status = json['status'] as String,
      canWithdraw = json['can_withdraw'] == true;

  final String ref;
  final ReportTarget target;
  final String label; // copied when it was filed: a title or a name, never a review's text
  final String reason;
  final DateTime createdAt;
  final String status; // open, closed or withdrawn
  final bool canWithdraw;

  bool get isOpen => status == 'open';
}

class PersonRef {
  PersonRef.fromJson(Map<String, dynamic> json) : id = json['id'] as int, fullName = json['full_name'] as String? ?? '';

  final int id;
  final String fullName;

  static PersonRef? maybe(Object? json) => json is Map<String, dynamic> ? PersonRef.fromJson(json) : null;
}

/// One audit entry that shows an action on a report's target (the Super Admin's evidence).
class EvidenceItem {
  EvidenceItem.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      action = json['action'] as String? ?? '',
      auditAction = json['audit_action'] as String? ?? '',
      createdAt = DateTime.parse(json['created_at'] as String),
      changes = json['changes'] is Map<String, dynamic> ? json['changes'] as Map<String, dynamic> : const {};

  final int id;
  final String action; // hide_review, remove_product, restrict_shop or sanction_owner
  final String auditAction;
  final DateTime createdAt;
  final Map<String, dynamic> changes;

  /// The moderator's reason or note the audit entry carries, when it has one (kept as written).
  String get reason => changes['reason'] is String ? changes['reason'] as String : '';
}

/// A line of the Super Admin's queue.
class AdminReportRow {
  AdminReportRow.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      ref = json['ref'] as String,
      status = json['status'] as String,
      target = ReportTarget.fromJson(json['target'] as Map<String, dynamic>),
      label = json['label'] as String? ?? '',
      reason = json['reason'] as String,
      reporter = PersonRef.maybe(json['reporter']),
      createdAt = DateTime.parse(json['created_at'] as String),
      closedAt = json['closed_at'] == null ? null : DateTime.parse(json['closed_at'] as String),
      action = json['action'] as String? ?? '';

  final int id;
  final String ref;
  final String status; // open, dismissed, action_taken or withdrawn
  final ReportTarget target;
  final String label;
  final String reason;
  final PersonRef? reporter;
  final DateTime createdAt;
  final DateTime? closedAt;
  final String action;

  bool get isOpen => status == 'open';
}

/// The reported object as it is now, for the Super Admin only.
class TargetNow {
  TargetNow.fromJson(Map<String, dynamic> json)
    : type = json['type'] as String,
      id = json['id'] as int,
      title = (json['title'] ?? json['business_name']) as String? ?? '',
      status = json['status'] as String? ?? json['state'] as String? ?? '',
      slug = json['slug'] as String?,
      ref = json['ref'] as String?,
      restricted = json['restricted'] == true,
      shop = json['shop'] as int?,
      version = json['version'] as int?,
      rating = json['rating'] as int?,
      body = json['body'] as String? ?? '',
      product = json['product'] is Map<String, dynamic> ? json['product']['title'] as String? : null,
      productId = json['product'] is Map<String, dynamic> ? json['product']['id'] as int? : null,
      reviewer = PersonRef.maybe(json['reviewer']);

  final String type;
  final int id;
  final String title; // a product's title or a shop's name
  final String status; // a product's status, or a review's state
  final String? slug;
  final String? ref;
  final bool restricted;
  final int? shop;
  final int? version; // a review's, which an inline hide must send
  final int? rating;
  final String body;
  final String? product;
  final int? productId;
  final PersonRef? reviewer;
}

class AdminReportDetail {
  AdminReportDetail.fromJson(Map<String, dynamic> json)
    : row = AdminReportRow.fromJson(json),
      details = json['details'] as String? ?? '',
      target = TargetNow.fromJson(json['target_now'] as Map<String, dynamic>),
      otherOpen = json['other_open_reports'] as int? ?? 0,
      snapshotRating = json['snapshot'] is Map<String, dynamic> ? json['snapshot']['rating'] as int? : null,
      snapshotBody = json['snapshot'] is Map<String, dynamic> ? json['snapshot']['body'] as String? : null,
      snapshotVersion = json['snapshot'] is Map<String, dynamic> ? json['snapshot']['review_version'] as int? : null,
      resolver = PersonRef.maybe(json['resolver']),
      note = json['resolution_note'] as String? ?? '',
      evidence = json['evidence'] is Map<String, dynamic>
          ? EvidenceItem.fromJson(json['evidence'] as Map<String, dynamic>)
          : null;

  final AdminReportRow row;
  final String details;
  final TargetNow target;
  final int otherOpen;
  final int? snapshotRating;
  final String? snapshotBody;
  final int? snapshotVersion;
  final PersonRef? resolver;
  final String note; // private: it never reaches the reporter
  final EvidenceItem? evidence;

  bool get isReview => row.target.type == 'review';
}

/// A review as the Super Admin sees it.
class AdminReview {
  AdminReview.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      ref = json['ref'] as String,
      productId = (json['product'] as Map<String, dynamic>)['id'] as int,
      productTitle = (json['product'] as Map<String, dynamic>)['title'] as String? ?? '',
      reviewer = PersonRef.maybe(json['reviewer']),
      rating = json['rating'] as int,
      body = json['body'] as String? ?? '',
      state = json['state'] as String,
      createdAt = DateTime.parse(json['created_at'] as String),
      edited = json['edited'] == true,
      withdrawn = json['withdrawn'] == true,
      hiddenReason = json['hidden_reason'] as String? ?? '',
      hiddenAt = json['hidden_at'] == null ? null : DateTime.parse(json['hidden_at'] as String),
      hiddenBy = PersonRef.maybe(json['hidden_by']),
      version = json['version'] as int,
      openReports = json['open_reports'] as int? ?? 0;

  final int id;
  final String ref;
  final int productId;
  final String productTitle;
  final PersonRef? reviewer;
  final int rating;
  final String body;
  final String state; // published, withdrawn or hidden
  final DateTime createdAt;
  final bool edited;
  final bool withdrawn;
  final String hiddenReason;
  final DateTime? hiddenAt;
  final PersonRef? hiddenBy;
  final int version;
  final int openReports;

  bool get isHidden => state == 'hidden';
}
