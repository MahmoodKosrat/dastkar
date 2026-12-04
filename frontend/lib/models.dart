/// Typed forms of the Django API responses (see docs/api-auth.md).
library;

List<String> _strings(Object? value) =>
    (value as List<dynamic>? ?? const []).cast<String>();

DateTime? _date(Object? value) =>
    value == null ? null : DateTime.parse(value as String).toLocal();

/// The `auth/me/` profile. Admin endpoints also fill [status] and [lastLogin].
class Account {
  Account.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      email = json['email'] as String,
      fullName = json['full_name'] as String,
      phoneNumber = json['phone_number'] as String,
      language = json['preferred_language'] as String,
      roles = _strings(json['roles']),
      permissions = _strings(json['permissions']),
      status = json['status'] as String?,
      lastLogin = _date(json['last_login']),
      createdAt = _date(json['created_at'])!,
      updatedAt = _date(json['updated_at'])!;

  final int id;
  final String email;
  final String fullName;
  final String phoneNumber;
  final String language;
  final List<String> roles;
  final List<String> permissions;
  final String? status;
  final DateTime? lastLogin;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get isSuperAdmin => roles.contains('super_admin');
  bool get isAdmin => isSuperAdmin || roles.contains('admin');
  bool get isArtisan => roles.contains('artisan');
  bool get isDriver => roles.contains('driver');
  bool get isDeleted => status == 'deleted';

  /// Used only to show or hide controls; the server decides every request.
  bool can(String permission) =>
      isSuperAdmin || (isAdmin && permissions.contains(permission));

  String get initial =>
      fullName.isEmpty ? '?' : String.fromCharCode(fullName.runes.first);
}

abstract final class Permission {
  static const users = 'manage_users';
  static const artisans = 'manage_artisans';
  static const drivers = 'manage_drivers';
  static const categories = 'manage_categories';
  static const all = [users, artisans, drivers, categories];
}

class Paged<T> {
  Paged.fromJson(
    Map<String, dynamic> json,
    T Function(Map<String, dynamic>) item,
  ) : count = json['count'] as int,
      hasNext = json['next'] != null,
      results = (json['results'] as List<dynamic>)
          .map((e) => item(e as Map<String, dynamic>))
          .toList();

  final int count;
  final bool hasNext;
  final List<T> results;
}

class AuditEntry {
  AuditEntry.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      action = json['action'] as String,
      actorEmail =
          (json['actor'] as Map<String, dynamic>?)?['email'] as String?,
      targetEmail =
          (json['target'] as Map<String, dynamic>?)?['email'] as String?,
      objectType = json['object_type'] as String? ?? '',
      objectId = json['object_id'] as int?,
      changes = json['changes'] as Map<String, dynamic>,
      createdAt = _date(json['created_at'])!;

  final int id;
  final String action;
  final String? actorEmail;
  /// Null for catalog changes, which name [objectType] and [objectId] instead.
  final String? targetEmail;
  final String objectType;
  final int? objectId;
  final Map<String, dynamic> changes;
  final DateTime createdAt;
}

/// A category or subcategory as the administration API returns it: every
/// translation, and its state.
class CatalogItem {
  CatalogItem.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      slug = json['slug'] as String,
      status = json['status'] as String,
      isActive = json['is_active'] as bool,
      isPublic = json['is_public'] as bool,
      displayOrder = json['display_order'] as int,
      names = {
        for (final code in _codes) code: json['name_$code'] as String? ?? '',
      },
      descriptions = {
        for (final code in _codes)
          code: json['description_$code'] as String? ?? '',
      },
      icon = json['icon'] as String? ?? '',
      imageUrl = json['image'] as String?,
      categoryId = json['category'] as int?,
      subcategoryCount = json['subcategory_count'] as int? ?? 0,
      children = [
        for (final child in json['subcategories'] as List<dynamic>? ?? const [])
          CatalogItem.fromJson(child as Map<String, dynamic>),
      ],
      createdAt = _date(json['created_at'])!,
      updatedAt = _date(json['updated_at'])!;

  static const _codes = ['en', 'ckb', 'ar'];

  final int id;
  final String slug;

  /// `active`, `inactive` or `archived`.
  final String status;
  final bool isActive;

  /// Whether guests can see it (it and its category are active, not archived).
  final bool isPublic;
  final int displayOrder;
  final Map<String, String> names;
  final Map<String, String> descriptions;
  final String icon;
  final String? imageUrl;

  /// The parent's id; null for a category.
  final int? categoryId;
  final int subcategoryCount;
  final List<CatalogItem> children;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get isArchived => status == 'archived';

  /// The name in [code], or English while that translation is a blank draft.
  String name(String code) =>
      names[code]?.isNotEmpty == true ? names[code]! : names['en']!;
}

class CatalogCounts {
  CatalogCounts.fromJson(Map<String, dynamic> json)
    : total = json['total'] as int,
      active = json['active'] as int,
      inactive = json['inactive'] as int,
      archived = json['archived'] as int;

  final int total;
  final int active;
  final int inactive;
  final int archived;
}

typedef CatalogSummary = ({CatalogCounts categories, CatalogCounts subcategories});

/// A category as guests see it: one language, nothing private.
class PublicCategory {
  PublicCategory.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      name = json['name'] as String,
      icon = json['icon'] as String? ?? '';

  final int id;
  final String name;
  final String icon;
}

/// A specialty (subcategory) as the artisan APIs return it, with its category.
class Specialty {
  Specialty.fromJson(Map<String, dynamic> json)
    : subcategory = json['subcategory'] as int,
      category = json['category'] as int,
      names = _names(json['names']),
      categoryNames = _names(json['category_names']),
      available = json['available'] as bool? ?? true,
      decision = json['decision'] as String? ?? json['status'] as String?,
      reason = json['reason'] as String? ?? '',
      requestId = json['id'] as int?;

  static Map<String, String> _names(Object? value) => {
    for (final e in (value as Map<String, dynamic>).entries)
      e.key: e.value as String,
  };

  final int subcategory;
  final int category;
  final Map<String, String> names;
  final Map<String, String> categoryNames;
  final bool available;

  /// `pending`, `approved` or `rejected` (null for approved specialties).
  final String? decision;
  final String reason;

  /// The request's id, for a specialty request.
  final int? requestId;

  String name(String code) =>
      names[code]?.isNotEmpty == true ? names[code]! : names['en']!;
  String categoryName(String code) => categoryNames[code]?.isNotEmpty == true
      ? categoryNames[code]!
      : categoryNames['en']!;
}

class ReviewEntry {
  ReviewEntry.fromJson(Map<String, dynamic> json)
    : action = json['action'] as String,
      message = json['message'] as String? ?? '',
      note = json['internal_note'] as String? ?? '',
      actor = json['actor'] as String?,
      createdAt = _date(json['created_at'])!;

  final String action;
  final String message;
  final String note;
  final String? actor;
  final DateTime createdAt;
}

class PortfolioItem {
  PortfolioItem.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      url = json['url'] as String;

  final int id;
  final String url;
}

/// An Artisan application. Reviewers also get [applicant] and the private notes
/// in [history].
class ArtisanApplication {
  ArtisanApplication.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      status = json['status'] as String,
      businessName = json['business_name'] as String,
      description = json['description'] as String,
      yearsExperience = json['years_experience'] as int?,
      social = {
        for (final e in (json['social_links'] as Map<String, dynamic>).entries)
          e.key: e.value as String,
      },
      operatesFrom = json['operates_from'] as String,
      city = json['city'] as String,
      district = json['district'] as String,
      address = json['address_detail'] as String,
      publicPhone = json['public_phone'] as String,
      delivery = json['offers_delivery'] as bool,
      pickup = json['offers_pickup'] as bool,
      custom = json['accepts_custom_orders'] as bool,
      phoneConsent = json['public_phone_consent'] as bool,
      termsAccepted = json['terms_accepted'] as bool,
      logoUrl = json['logo'] as String?,
      coverUrl = json['cover'] as String?,
      portfolio = [
        for (final p in json['portfolio'] as List<dynamic>)
          PortfolioItem.fromJson(p as Map<String, dynamic>),
      ],
      specialties = [
        for (final s in json['specialties'] as List<dynamic>)
          Specialty.fromJson(s as Map<String, dynamic>),
      ],
      message = json['applicant_message'] as String? ?? '',
      submittedAt = _date(json['submitted_at']),
      decidedAt = _date(json['decided_at']),
      editable = json['editable'] as bool,
      canWithdraw = json['can_withdraw'] as bool,
      history = [
        for (final h in json['history'] as List<dynamic>)
          ReviewEntry.fromJson(h as Map<String, dynamic>),
      ],
      applicant = json['applicant'] as Map<String, dynamic>?,
      profileId = json['profile_id'] as int?;

  final int id;
  final String status;

  /// Reviewers only: the approved business profile of an approved application.
  final int? profileId;
  final String businessName;
  final String description;
  final int? yearsExperience;
  final Map<String, String> social;
  final String operatesFrom;
  final String city;
  final String district;
  final String address;
  final String publicPhone;
  final bool delivery;
  final bool pickup;
  final bool custom;
  final bool phoneConsent;
  final bool termsAccepted;
  final String? logoUrl;
  final String? coverUrl;
  final List<PortfolioItem> portfolio;
  final List<Specialty> specialties;
  final String message;
  final DateTime? submittedAt;
  final DateTime? decidedAt;
  final bool editable;
  final bool canWithdraw;
  final List<ReviewEntry> history;
  final Map<String, dynamic>? applicant;
}

class ArtisanProfile {
  ArtisanProfile.fromJson(Map<String, dynamic> json)
    : businessName = json['business_name'] as String,
      restricted = json['restricted'] as bool,
      restrictionReason = json['restriction_reason'] as String? ?? '',
      eligible = json['eligible_to_publish'] as bool,
      specialties = [
        for (final s in json['specialties'] as List<dynamic>)
          Specialty.fromJson(s as Map<String, dynamic>),
      ];

  final String businessName;
  final bool restricted;
  final String restrictionReason;
  final bool eligible;
  final List<Specialty> specialties;
}

/// What a reviewer sees of an Artisan's selling eligibility.
class SellingStatus {
  SellingStatus.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      restricted = json['restricted'] as bool,
      reason = json['restriction_reason'] as String? ?? '',
      eligible = json['eligible_to_publish'] as bool,
      reasons = [for (final r in json['ineligible_reasons'] as List<dynamic>) r as String],
      history = [
        for (final h in json['history'] as List<dynamic>)
          (
            restricted: (h as Map<String, dynamic>)['restricted'] as bool,
            reason: h['reason'] as String? ?? '',
            actor: h['actor'] as String?,
            at: _date(h['created_at'])!,
          ),
      ];

  final int id;
  final bool restricted;
  final String reason;
  final bool eligible;

  /// Codes such as `inactive_account` or `no_available_specialty`.
  final List<String> reasons;
  final List<({bool restricted, String reason, String? actor, DateTime at})> history;
}

/// A row of the applicant's own application history.
class MyApplicationRow {
  MyApplicationRow.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      status = json['status'] as String,
      businessName = json['business_name'] as String,
      message = json['applicant_message'] as String? ?? '',
      submittedAt = _date(json['submitted_at']);

  final int id;
  final String status;
  final String businessName;
  final String message;
  final DateTime? submittedAt;
}

/// `artisans/me/`: where this account stands.
class ArtisanMe {
  ArtisanMe.fromJson(Map<String, dynamic> json)
    : profile = json['profile'] == null
          ? null
          : ArtisanProfile.fromJson(json['profile'] as Map<String, dynamic>),
      application = json['application'] == null
          ? null
          : ArtisanApplication.fromJson(
              json['application'] as Map<String, dynamic>,
            ),
      canApply = json['can_apply'] as bool,
      unread = json['unread_notifications'] as int;

  final ArtisanProfile? profile;
  final ArtisanApplication? application;
  final bool canApply;
  final int unread;
}

/// A row of the reviewers' application list.
class ApplicationRow {
  ApplicationRow.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      status = json['status'] as String,
      businessName = json['business_name'] as String,
      applicantName = (json['applicant'] as Map<String, dynamic>)['full_name']
          as String,
      submittedAt = _date(json['submitted_at']);

  final int id;
  final String status;
  final String businessName;
  final String applicantName;
  final DateTime? submittedAt;
}

/// A specialty request, as the Artisan and the reviewers see it.
class SpecialtyRequestRow {
  SpecialtyRequestRow.fromJson(Map<String, dynamic> json)
    : specialty = Specialty.fromJson(json),
      id = json['id'] as int,
      status = json['status'] as String,
      reason = json['reason'] as String? ?? '',
      businessName = json['business_name'] as String?,
      applicantName =
          (json['applicant'] as Map<String, dynamic>?)?['full_name'] as String?;

  final Specialty specialty;
  final int id;
  final String status;
  final String reason;
  final String? businessName;
  final String? applicantName;
}

class ReviewCounts {
  ReviewCounts.fromJson(Map<String, dynamic> json)
    : total = json['total'] as int,
      pending = json['pending'] as int,
      approved = json['approved'] as int,
      rejected = json['rejected'] as int,
      changes = json['changes_requested'] as int,
      requests = json['pending_specialty_requests'] as int;

  final int total;
  final int pending;
  final int approved;
  final int rejected;
  final int changes;
  final int requests;
}

/// A public category with its visible subcategories, for choosing specialties.
class CategoryTree {
  CategoryTree.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      name = json['name'] as String,
      icon = json['icon'] as String? ?? '',
      children = [
        for (final s in json['subcategories'] as List<dynamic>? ?? const [])
          (id: (s as Map<String, dynamic>)['id'] as int, name: s['name'] as String),
      ];

  final int id;
  final String name;
  final String icon;
  final List<({int id, String name})> children;
}
