/// Typed forms of the Django API responses (see docs/api-auth.md).
library;

import 'review_models.dart';

export 'report_models.dart';
export 'review_models.dart';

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
      emailStatus = json['email_status'] as String?,
      recoveryOpen = json['recovery_open'] == true,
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

  /// `verified`, `unverified` or `unchecked`, and whether a recovery of the account can still be disputed. Only in a
  /// person's own profile; what Admins see has neither.
  final String? emailStatus;
  final bool recoveryOpen;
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

/// An Artisan's proposed category. [artisanName] is sent to category managers only.
class CategorySuggestion {
  CategorySuggestion.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      name = json['name'] as String,
      reason = json['reason'] as String,
      status = json['status'] as String,
      note = json['note'] as String? ?? '',
      artisanName = json['artisan_name'] as String?;

  final int id;
  final String name;
  final String reason;
  final String status;
  final String note;
  final String? artisanName;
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

/// One of the account's own sign-ins (`auth/sessions/`).
class DeviceSession {
  DeviceSession.fromJson(Map<String, dynamic> json)
    : ref = json['ref'] as String,
      platform = json['platform'] as String,
      signedInAt = _date(json['signed_in_at'])!,
      lastUsedAt = _date(json['last_used_at'])!,
      current = json['current'] == true;

  final String ref;

  /// `android`, `ios`, `web` or `unknown`: what the app named at sign-in.
  final String platform;
  final DateTime signedInAt;
  final DateTime lastUsedAt;

  /// The one asking: only the server knows.
  final bool current;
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
      state = (json['availability'] as Map<String, dynamic>?)?['state'] as String?,
      visible = json['publicly_visible'] as bool?,
      slug = json['slug'] as String?,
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

  /// The shop's availability state and whether guests can see it (null from old servers).
  final String? state;
  final bool? visible;
  final String? slug;

  /// Codes such as `inactive_account` or `no_available_specialty`.
  final List<String> reasons;
  final List<({bool restricted, String reason, String? actor, DateTime at})> history;
}

/// One public portfolio picture of a shop.
class ShopPicture {
  ShopPicture.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      url = json['url'] as String?,
      caption = json['caption'] as String? ?? '',
      published = json['is_published'] as bool? ?? true;

  final int id;
  final String? url;
  final String caption;
  final bool published;
}

/// A shop as the owner, a reviewer or the public sees it. The owner-only fields are
/// null or empty in a public answer.
class Shop {
  Shop.fromJson(Map<String, dynamic> json)
    : slug = json['slug'] as String,
      name = json['business_name'] as String,
      description = json['description'] as String? ?? '',
      bio = json['bio'] as String? ?? '',
      years = json['years_experience'] as int?,
      logo = json['logo'] as String?,
      cover = json['cover'] as String?,
      city = json['city'] as String? ?? '',
      district = json['district'] as String? ?? '',
      address = json['address'] as String? ?? '',
      operatesFrom = json['operates_from'] as String? ?? '',
      phone = json['public_phone'] as String? ?? '',
      social = {
        for (final e in (json['social_links'] as Map<String, dynamic>? ?? const {}).entries)
          e.key: e.value as String,
      },
      specialties = [
        for (final s in json['specialties'] as List<dynamic>? ?? const [])
          Specialty.fromJson(s as Map<String, dynamic>),
      ],
      portfolio = [
        for (final p in json['portfolio'] as List<dynamic>? ?? const [])
          ShopPicture.fromJson(p as Map<String, dynamic>),
      ],
      hours = {
        for (final e in (json['working_hours'] as Map<String, dynamic>? ?? const {}).entries)
          e.key: [
            for (final i in e.value as List<dynamic>)
              [for (final t in i as List<dynamic>) t as String],
          ],
      },
      byArrangement = json['by_arrangement'] as bool? ?? false,
      state = (json['availability'] as Map<String, dynamic>)['state'] as String,
      stateMessage = (json['availability'] as Map<String, dynamic>)['message'] as String? ?? '',
      withinHours = (json['availability'] as Map<String, dynamic>)['within_hours'] as bool?,
      delivery = json['offers_delivery'] as bool? ?? false,
      pickup = json['offers_pickup'] as bool? ?? false,
      custom = json['accepts_custom_orders'] as bool? ?? false,
      serviceAreas = [for (final a in json['service_areas'] as List<dynamic>? ?? const []) a as String],
      deliveryInfo = json['delivery_info'] as String? ?? '',
      deliveryFee = json['delivery_fee_iqd'] as int? ?? 0,
      pickupInstructions = json['pickup_instructions'] as String? ?? '',
      preparationInfo = json['preparation_info'] as String? ?? '',
      policies = {
        for (final e in (json['policies'] as Map<String, dynamic>? ?? const {}).entries)
          e.key: e.value as String,
      },
      addressDetail = json['address_detail'] as String? ?? '',
      addressPublic = json['address_public'] as bool? ?? false,
      setting = json['availability_setting'] as String? ?? 'open',
      vacationStart = json['vacation_start'] as String?,
      vacationEnd = json['vacation_end'] as String?,
      restricted = json['restricted'] as bool? ?? false,
      restrictionReason = json['restriction_reason'] as String? ?? '',
      visible = json['publicly_visible'] as bool? ?? true,
      specialtyCount = json['specialty_count'] as int? ?? 0,
      publishedImages = json['published_images'] as int? ?? 0,
      percent = (json['completeness'] as Map<String, dynamic>?)?['percent'] as int?,
      portfolioLimit = json['portfolio_limit'] as int? ?? 12,
      privateLogo = (json['application_pictures'] as Map<String, dynamic>?)?['logo'] as bool? ?? false,
      privateCover = (json['application_pictures'] as Map<String, dynamic>?)?['cover'] as bool? ?? false,
      privatePortfolio = [
        for (final i in (json['application_pictures'] as Map<String, dynamic>?)?['portfolio'] as List<dynamic>? ?? const [])
          i as int,
      ];

  final String slug;
  final String name;
  final String description;
  final String bio;
  final int? years;
  final String? logo;
  final String? cover;
  final String city;
  final String district;
  final String address;
  final String operatesFrom;
  final String phone;
  final Map<String, String> social;
  final List<Specialty> specialties;
  final List<ShopPicture> portfolio;
  final Map<String, List<List<String>>> hours;
  final bool byArrangement;

  /// `open`, `temporarily_closed`, `vacation` or `restricted`.
  final String state;
  final String stateMessage;
  final bool? withinHours;
  final bool delivery;
  final bool pickup;
  final bool custom;
  final List<String> serviceAreas;
  final String deliveryInfo;
  final int deliveryFee;
  final String pickupInstructions;
  final String preparationInfo;
  final Map<String, String> policies;

  // Owner only.
  final String addressDetail;
  final bool addressPublic;
  final String setting;
  final String? vacationStart;
  final String? vacationEnd;
  final bool restricted;
  final String restrictionReason;
  final bool visible;
  final int specialtyCount;
  final int publishedImages;
  final int? percent;
  final int portfolioLimit;
  final bool privateLogo;
  final bool privateCover;
  final List<int> privatePortfolio;
}

/// A row of the public shop directory.
class ShopRow {
  ShopRow.fromJson(Map<String, dynamic> json)
    : slug = json['slug'] as String,
      name = json['business_name'] as String,
      logo = json['logo'] as String?,
      city = json['city'] as String,
      district = json['district'] as String,
      state = json['state'] as String,
      specialties = [
        for (final s in json['specialties'] as List<dynamic>)
          ((s as Map<String, dynamic>)['names'] as Map<String, dynamic>).map((k, v) => MapEntry(k, v as String)),
      ];

  final String slug;
  final String name;
  final String? logo;
  final String city;
  final String district;
  final String state;
  final List<Map<String, String>> specialties;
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
      unread = json['unread_notifications'] as int,
      unreadOrders = json['unread_order_notices'] as int? ?? 0,
      unreadShopOrders = json['unread_shop_order_notices'] as int? ?? 0,
      unreadCustom = json['unread_custom_notices'] as int? ?? 0,
      unreadShopCustom = json['unread_shop_custom_notices'] as int? ?? 0;

  final ArtisanProfile? profile;
  final ArtisanApplication? application;
  final bool canApply;
  final int unread;

  /// Order updates not yet seen: as a Customer, and as the shop's owner.
  final int unreadOrders;
  final int unreadShopOrders;

  /// Custom-request updates from shops and deadlines, not yet seen.
  final int unreadCustom;

  /// Custom-request updates for the shop's owner, not yet seen.
  final int unreadShopCustom;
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


// --- Products and attributes ---------------------------------------------------------------

Map<String, String> _labels(Object? json) => {
  for (final e in (json as Map<String, dynamic>? ?? const {}).entries) e.key: e.value as String,
};

String _pickLabel(Map<String, String> labels, String code) =>
    labels[code]?.isNotEmpty == true ? labels[code]! : labels['en'] ?? '';

/// One field of the effective schema, rendered by the product editor.
class AttrField {
  AttrField.fromJson(Map<String, dynamic> json)
    : key = json['key'] as String,
      type = json['type'] as String,
      required = json['required'] as bool,
      unit = json['unit'] as String? ?? '',
      min = json['min'] as num?,
      max = json['max'] as num?,
      maxLength = json['max_length'] as int?,
      labels = _labels(json['labels']),
      help = _labels(json['help']),
      options = [
        for (final o in json['options'] as List<dynamic>)
          (key: (o as Map<String, dynamic>)['key'] as String, labels: _labels(o['labels'])),
      ];

  final String key;

  /// `short_text`, `long_text`, `number`, `measurement`, `boolean`, `single` or `multiple`.
  final String type;
  final bool required;
  final String unit;
  final num? min;
  final num? max;
  final int? maxLength;
  final Map<String, String> labels;
  final Map<String, String> help;
  final List<({String key, Map<String, String> labels})> options;

  String label(String code) => _pickLabel(labels, code);
  String helpText(String code) => _pickLabel(help, code);
  String optionLabel(String optionKey, String code) {
    for (final o in options) {
      if (o.key == optionKey) return _pickLabel(o.labels, code);
    }
    return optionKey;
  }
}

/// A subcategory the Artisan may sell in now, with its effective attribute schema.
class SellableSpecialty {
  SellableSpecialty.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      names = _labels(json['names']),
      categoryNames = _labels(json['category_names']),
      schema = [for (final f in json['schema'] as List<dynamic>) AttrField.fromJson(f as Map<String, dynamic>)];

  final int id;
  final Map<String, String> names;
  final Map<String, String> categoryNames;
  final List<AttrField> schema;

  String label(String code) => '${_pickLabel(categoryNames, code)} · ${_pickLabel(names, code)}';
}

class ProductSetup {
  ProductSetup.fromJson(Map<String, dynamic> json)
    : eligible = json['eligible'] as bool,
      reasons = [for (final r in json['reasons'] as List<dynamic>) r as String],
      specialties = [
        for (final s in json['subcategories'] as List<dynamic>) SellableSpecialty.fromJson(s as Map<String, dynamic>),
      ],
      maxImages = json['max_images'] as int;

  final bool eligible;
  final List<String> reasons;
  final List<SellableSpecialty> specialties;
  final int maxImages;
}

class ProductImageRef {
  ProductImageRef.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      url = json['url'] as String,
      isCover = json['is_cover'] as bool? ?? false;

  final int id;
  final String url;
  final bool isCover;
}

/// A product as its owner (or the Super Admin) sees it.
class Product {
  Product.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      status = json['status'] as String,
      title = json['title'] as String,
      description = json['description'] as String? ?? '',
      subcategoryId = (json['subcategory'] as Map<String, dynamic>)['id'] as int,
      subcategoryNames = _labels((json['subcategory'] as Map<String, dynamic>)['names']),
      categoryNames = _labels((json['subcategory'] as Map<String, dynamic>)['category_names']),
      price = json['price_iqd'] as int?,
      discount = json['discount_price_iqd'] as int?,
      effective = json['effective_price_iqd'] as int?,
      mode = json['production_mode'] as String,
      stock = json['stock_quantity'] as int?,
      reserved = json['reserved_quantity'] as int? ?? 0,
      updatedAt = json['updated_at'] as String?,
      prepValue = (json['prep_time'] as Map<String, dynamic>?)?['value'] as int?,
      prepUnit = (json['prep_time'] as Map<String, dynamic>?)?['unit'] as String? ?? '',
      customizable = json['is_customizable'] as bool,
      available = json['is_available'] as bool,
      cover = json['cover'] as String?,
      visible = json['publicly_visible'] as bool? ?? false,
      issues = {
        for (final e in (json['issues'] as Map<String, dynamic>? ?? const {}).entries) e.key: e.value as String,
      },
      removedReason = json['removed_reason'] as String? ?? '',
      images = [
        for (final i in json['images'] as List<dynamic>? ?? const []) ProductImageRef.fromJson(i as Map<String, dynamic>),
      ],
      attributes = Map<String, Object?>.from(json['attributes'] as Map<String, dynamic>? ?? const {}),
      schema = [
        for (final f in json['schema'] as List<dynamic>? ?? const []) AttrField.fromJson(f as Map<String, dynamic>),
      ],
      preview = json['preview'] == null ? null : PublicProduct.fromJson(json['preview'] as Map<String, dynamic>),
      shopName = (json['shop'] as Map<String, dynamic>?)?['business_name'] as String?;

  final int id;

  /// `draft`, `published`, `hidden`, `archived` or `removed`.
  final String status;
  final String title;
  final String description;
  final int subcategoryId;
  final Map<String, String> subcategoryNames;
  final Map<String, String> categoryNames;
  final int? price;
  final int? discount;
  final int? effective;

  /// `ready_made` or `made_to_order`.
  final String mode;
  final int? stock;
  final int reserved;

  /// Changes when the product is saved; a delivery moving stock leaves it.
  final String? updatedAt;
  final int? prepValue;
  final String prepUnit;
  final bool customizable;
  final bool available;
  final String? cover;
  final bool visible;

  /// What stops it from being public, `{field: code}`.
  final Map<String, String> issues;
  final String removedReason;
  final List<ProductImageRef> images;
  final Map<String, Object?> attributes;
  final List<AttrField> schema;
  final PublicProduct? preview;
  final String? shopName;

  String specialty(String code) => '${_pickLabel(categoryNames, code)} · ${_pickLabel(subcategoryNames, code)}';
}

/// A product row of a public shop.
class ProductRow {
  ProductRow.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      title = json['title'] as String,
      subcategory = json['subcategory'] as String,
      price = json['price_iqd'] as int?,
      effective = json['effective_price_iqd'] as int?,
      inStock = json['in_stock'] as bool,
      available = json['is_available'] as bool,
      cover = json['cover'] as String?,
      shopName = (json['shop'] as Map<String, dynamic>?)?['business_name'] as String?,
      shopCity = (json['shop'] as Map<String, dynamic>?)?['city'] as String?,
      shopState = (json['shop'] as Map<String, dynamic>?)?['state'] as String?,
      rating = RatingSummary.fromJson(json['rating']);

  /// The public rating: unrated (no average) for a product nobody reviewed, or when an answer lacks it.
  final RatingSummary rating;

  /// Only the marketplace lists carry the shop; a shop's own list does not.
  final String? shopName;
  final String? shopCity;
  final String? shopState;
  final int id;
  final String title;
  final String subcategory;
  final int? price;
  final int? effective;
  final bool inStock;
  final bool available;
  final String? cover;
}

/// A product as customers see it: allowlisted fields only.
class PublicProduct {
  PublicProduct.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      title = json['title'] as String,
      description = json['description'] as String,
      subcategory = (json['subcategory'] as Map<String, dynamic>)['name'] as String,
      subcategoryId = (json['subcategory'] as Map<String, dynamic>)['id'] as int?,
      category = (json['subcategory'] as Map<String, dynamic>)['category'] as String,
      price = json['price_iqd'] as int?,
      discount = json['discount_price_iqd'] as int?,
      effective = json['effective_price_iqd'] as int?,
      mode = json['production_mode'] as String,
      stock = json['stock_quantity'] as int?,
      inStock = json['in_stock'] as bool,
      prepValue = (json['prep_time'] as Map<String, dynamic>?)?['value'] as int?,
      prepUnit = (json['prep_time'] as Map<String, dynamic>?)?['unit'] as String? ?? '',
      customizable = json['is_customizable'] as bool,
      available = json['is_available'] as bool,
      images = [for (final i in json['images'] as List<dynamic>) ProductImageRef.fromJson(i as Map<String, dynamic>)],
      attributes = [
        for (final a in json['attributes'] as List<dynamic>)
          (
            label: (a as Map<String, dynamic>)['label'] as String,
            unit: a['unit'] as String? ?? '',
            value: a['value'],
          ),
      ],
      shopSlug = (json['shop'] as Map<String, dynamic>)['slug'] as String,
      shopName = (json['shop'] as Map<String, dynamic>)['business_name'] as String,
      city = (json['shop'] as Map<String, dynamic>)['city'] as String,
      district = (json['shop'] as Map<String, dynamic>)['district'] as String,
      delivery = (json['shop'] as Map<String, dynamic>)['offers_delivery'] as bool,
      pickup = (json['shop'] as Map<String, dynamic>)['offers_pickup'] as bool,
      shopState = ((json['shop'] as Map<String, dynamic>)['availability'] as Map<String, dynamic>)['state'] as String,
      shopMessage = ((json['shop'] as Map<String, dynamic>)['availability'] as Map<String, dynamic>)['message'] as String? ?? '',
      rating = json['rating'] == null ? null : RatingSummary.fromJson(json['rating']);

  /// Null in the owner's private preview, which is not a public page and has no reviews.
  final RatingSummary? rating;

  final int id;
  final String title;
  final String description;
  final String subcategory;
  final int? subcategoryId;
  final String category;
  final int? price;
  final int? discount;
  final int? effective;
  final String mode;
  final int? stock;
  final bool inStock;
  final int? prepValue;
  final String prepUnit;
  final bool customizable;
  final bool available;
  final List<ProductImageRef> images;
  final List<({String label, String unit, Object? value})> attributes;
  final String shopSlug;
  final String shopName;
  final String city;
  final String district;
  final bool delivery;
  final bool pickup;
  final String shopState;
  final String shopMessage;
}

/// An attribute definition as the Super Admin manages it.
class AttrDefinition {
  AttrDefinition.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      key = json['key'] as String,
      type = json['type'] as String,
      category = json['category'] as int?,
      subcategory = json['subcategory'] as int?,
      labelEn = json['label_en'] as String,
      labelCkb = json['label_ckb'] as String,
      labelAr = json['label_ar'] as String,
      required = json['is_required'] as bool,
      unit = json['unit'] as String,
      minValue = json['min_value'] as num?,
      maxValue = json['max_value'] as num?,
      maxLength = json['max_length'] as int?,
      order = json['display_order'] as int,
      active = json['is_active'] as bool,
      archived = json['archived'] as bool,
      inUse = json['in_use'] as bool,
      options = [
        for (final o in json['options'] as List<dynamic>)
          (
            id: (o as Map<String, dynamic>)['id'] as int,
            key: o['key'] as String,
            labelEn: o['label_en'] as String,
            labelCkb: o['label_ckb'] as String,
            labelAr: o['label_ar'] as String,
            active: o['is_active'] as bool,
            archived: o['archived'] as bool,
          ),
      ];

  final int id;
  final String key;
  final String type;
  final int? category;
  final int? subcategory;
  final String labelEn;
  final String labelCkb;
  final String labelAr;
  final bool required;
  final String unit;
  final num? minValue;
  final num? maxValue;
  final int? maxLength;
  final int order;
  final bool active;
  final bool archived;
  final bool inUse;
  final List<({int id, String key, String labelEn, String labelCkb, String labelAr, bool active, bool archived})> options;
}

/// A row of the Super Admin's product list.
class AdminProductRow {
  AdminProductRow.fromJson(Map<String, dynamic> json)
    : available = json['is_available'] as bool? ?? true,
      inStock = json['in_stock'] as bool? ?? true,
      id = json['id'] as int,
      status = json['status'] as String,
      title = json['title'] as String,
      shopName = (json['shop'] as Map<String, dynamic>)['business_name'] as String,
      visible = json['publicly_visible'] as bool,
      price = json['effective_price_iqd'] as int?;

  final bool available;
  final bool inStock;
  final int id;
  final String status;
  final String title;
  final String shopName;
  final bool visible;
  final int? price;
}


// --- Marketplace (Phase 5) --------------------------------------------------------------------

/// What the customer chose in the product list. The server validates everything again.
class ProductFilters {
  ProductFilters({
    this.search = '',
    this.category,
    this.subcategory,
    this.minPrice = '',
    this.maxPrice = '',
    this.city = '',
    this.mode,
    this.customizable = false,
    this.available = false,
    this.sort = 'newest',
    this.minRating = 0,
    Map<int, String>? attributes,
  }) : attributes = attributes ?? {};

  String search;
  int? category;
  int? subcategory;
  String minPrice;
  String maxPrice;
  String city;
  String? mode;
  bool customizable;
  bool available;
  String sort;

  /// 0 means no minimum; 1 to 5 is sent as `min_rating` and the server compares its exact average.
  int minRating;

  /// Filter definition id -> the value text the API expects (`id1,id2`, `true`, `min~max`).
  Map<int, String> attributes;

  ProductFilters copy() => ProductFilters(
    search: search, category: category, subcategory: subcategory, minPrice: minPrice, maxPrice: maxPrice,
    city: city, mode: mode, customizable: customizable, available: available, sort: sort, minRating: minRating,
    attributes: Map.of(attributes),
  );

  /// Chosen filters other than the search words, the category and the sort.
  int get applied =>
      (minPrice.isNotEmpty || maxPrice.isNotEmpty ? 1 : 0) + (city.isNotEmpty ? 1 : 0) + (mode != null ? 1 : 0) +
      (customizable ? 1 : 0) + (available ? 1 : 0) + (minRating > 0 ? 1 : 0) + attributes.length;

  bool get isEmpty => applied == 0 && search.isEmpty && category == null && subcategory == null && sort == 'newest';

  Map<String, Object> query(String language, int page, int pageSize) => {
    'lang': language,
    if (page > 1) 'page': '$page',
    'page_size': '$pageSize',
    if (search.trim().isNotEmpty) 'search': search.trim(),
    if (subcategory != null) 'subcategory': '$subcategory' else if (category != null) 'category': '$category',
    if (minPrice.isNotEmpty) 'min_price': minPrice,
    if (maxPrice.isNotEmpty) 'max_price': maxPrice,
    if (city.trim().isNotEmpty) 'city': city.trim(),
    'mode': ?mode,
    if (customizable) 'customizable': 'true',
    if (available) 'available': 'true',
    if (sort != 'newest') 'sort': sort,
    if (minRating > 0) 'min_rating': '$minRating',
    if (attributes.isNotEmpty) 'attr': [for (final e in attributes.entries) '${e.key}:${e.value}'],
  };
}

/// A category-specific filter control, from the server's schema.
class FilterDef {
  FilterDef.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      type = json['type'] as String,
      label = json['label'] as String,
      unit = json['unit'] as String? ?? '',
      options = [
        for (final o in json['options'] as List<dynamic>) (id: (o as Map<String, dynamic>)['id'] as int, label: o['label'] as String),
      ];

  final int id;
  final String type;
  final String label;
  final String unit;
  final List<({int id, String label})> options;
}

/// A bookmarked product: its card while public, only its id once it is not.
class SavedProduct {
  SavedProduct.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      available = json['available'] as bool,
      row = json['available'] as bool ? ProductRow.fromJson(json) : null;

  final int id;
  final bool available;
  final ProductRow? row;
}

class SavedShop {
  SavedShop.fromJson(Map<String, dynamic> json)
    : slug = json['slug'] as String,
      available = json['available'] as bool,
      row = json['available'] as bool ? ShopRow.fromJson(json) : null;

  final String slug;
  final bool available;
  final ShopRow? row;
}

// --- Super Admin control center (Phase 6) ---------------------------------------------------------

/// The Super Admin overview: the server's counts exactly as sent. [n] reads one number by path.
class AdminOverview {
  AdminOverview.fromJson(Map<String, dynamic> json)
    : raw = json,
      attention = [
        for (final a in json['attention'] as List<dynamic>) (key: (a as Map<String, dynamic>)['key'] as String, count: a['count'] as int),
      ],
      recent = [for (final e in json['recent'] as List<dynamic>) AuditEntry.fromJson(e as Map<String, dynamic>)];

  final Map<String, dynamic> raw;
  final List<({String key, int count})> attention;
  final List<AuditEntry> recent;

  /// `n('products.by_status.draft')`
  int n(String path) {
    Object? value = raw;
    for (final part in path.split('.')) {
      value = (value as Map<String, dynamic>)[part];
    }
    return value as int;
  }

  /// Whether the server sent this number (an older server has no `reports` or `reviews` group).
  bool has(String path) {
    Object? value = raw;
    for (final part in path.split('.')) {
      if (value is! Map<String, dynamic>) return false;
      value = value[part];
    }
    return value is int;
  }

  /// A time the server sent, or null (no open report has no oldest one).
  DateTime? when(String path) {
    Object? value = raw;
    for (final part in path.split('.')) {
      if (value is! Map<String, dynamic>) return null;
      value = value[part];
    }
    return value is String ? DateTime.tryParse(value) : null;
  }

  /// What needs attention: the server's list, plus the open reports from their own statistic. The backend keeps them
  /// out of `attention` on purpose (an app that did not know the key would mislabel it), so the app adds them here, with
  /// their own label and target, from the number the server really sent.
  List<({String key, int count})> get attentionAll {
    final open = has('reports.open') ? n('reports.open') : 0;
    return [...attention, if (open > 0 && !attention.any((a) => a.key == 'open_reports')) (key: 'open_reports', count: open)];
  }
}

/// A row of the Artisan shops list for reviewers.
class ShopAdminRow {
  ShopAdminRow.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      applicationId = json['application_id'] as int?,
      name = json['business_name'] as String,
      applicant = (json['applicant'] as Map<String, dynamic>)['email'] as String,
      city = json['city'] as String? ?? '',
      state = json['state'] as String,
      visible = json['publicly_visible'] as bool,
      restricted = json['restricted'] as bool,
      eligible = json['eligible_to_publish'] as bool,
      specialties = [for (final s in json['specialties'] as List<dynamic>) s as String],
      products = json['products'] as Map<String, dynamic>;

  final int id;
  final int? applicationId;
  final String name;
  final String applicant;
  final String city;
  final String state;
  final bool visible;
  final bool restricted;
  final bool eligible;
  final List<String> specialties;
  final Map<String, dynamic> products;
}

/// One moderation entry of a product: who removed or restored it, and why.
class ModerationEntry {
  ModerationEntry.fromJson(Map<String, dynamic> json)
    : removed = json['action'] == 'product_removed',
      reason = json['reason'] as String? ?? '',
      actor = json['actor'] as String?,
      at = _date(json['created_at'])!;

  final bool removed;
  final String reason;
  final String? actor;
  final DateTime at;
}

// --- Cart and addresses (Phase 8.2) ----------------------------------------------------------------

class CartLine {
  CartLine.fromJson(Map<String, dynamic> json)
    : productId = json['product_id'] as int,
      quantity = json['quantity'] as int,
      issues = [for (final i in json['issues'] as List<dynamic>) i as String],
      title = json['title'] as String?,
      price = json['price_iqd'] as int?,
      unitPrice = json['unit_price_iqd'] as int?,
      lineTotal = json['line_total_iqd'] as int?,
      maxQuantity = json['max_quantity'] as int?,
      cover = json['cover'] as String?;

  final int productId;
  final int quantity;
  final List<String> issues;

  /// Null when the product is not public: nothing about it is known then.
  final String? title;
  final int? price;
  final int? unitPrice;
  final int? lineTotal;
  final int? maxQuantity;
  final String? cover;
}

class CartData {
  CartData.fromJson(Map<String, dynamic> json)
    : items = [for (final i in json['items'] as List<dynamic>) CartLine.fromJson(i as Map<String, dynamic>)],
      count = json['count'] as int,
      subtotal = json['subtotal_iqd'] as int,
      ready = json['ready'] as bool,
      totalDelivery = (json['totals'] as Map<String, dynamic>)['delivery'] as int?,
      totalPickup = (json['totals'] as Map<String, dynamic>)['pickup'] as int?,
      shopName = (json['shop'] as Map<String, dynamic>?)?['business_name'] as String?,
      shopSlug = (json['shop'] as Map<String, dynamic>?)?['slug'] as String?,
      accepting = (json['shop'] as Map<String, dynamic>?)?['accepting_orders'] as bool?,
      deliveryFee = (json['shop'] as Map<String, dynamic>?)?['delivery_fee_iqd'] as int?;

  final List<CartLine> items;
  final int count;
  final int subtotal;
  final bool ready;
  final int? totalDelivery;
  final int? totalPickup;
  final String? shopName;
  final String? shopSlug;
  final bool? accepting;
  final int? deliveryFee;
}

class Address {
  Address.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      recipientName = json['recipient_name'] as String,
      phone = json['phone'] as String,
      city = json['city'] as String,
      district = json['district'] as String,
      details = json['details'] as String,
      isDefault = json['is_default'] as bool;

  final int id;
  final String recipientName;
  final String phone;
  final String city;
  final String district;
  final String details;
  final bool isDefault;
}

class OrderLine {
  OrderLine.fromJson(Map<String, dynamic> json)
    : product = json['product'] as int?,
      title = json['title'] as String,
      quantity = json['quantity'] as int,
      unitPrice = json['unit_price_iqd'] as int,
      lineTotal = json['line_total_iqd'] as int,
      custom = json['custom'] == null ? null : AgreedTerms.fromJson(json['custom'] as Map<String, dynamic>),
      canReview = json['can_review'] == true,
      reviewUntil = DateTime.tryParse(json['review_until'] as String? ?? '')?.toLocal(),
      review = json['review'] == null ? null : LineReview.fromJson(json['review'] as Map<String, dynamic>);

  /// Only the Customer's own order answers carry these three: the server says whether this line may
  /// be reviewed now (the latest delivered purchase of the product, not yet reviewed), until when,
  /// and the Customer's review of the product if there is one.
  final bool canReview;
  final DateTime? reviewUntil;
  final LineReview? review;

  /// Null on the line of a custom order, which has no catalog product.
  final int? product;
  final String title;
  final int quantity;
  final int unitPrice;
  final int lineTotal;
  final AgreedTerms? custom;
}

/// What was agreed for a custom order: the request as submitted and the accepted quotation, copied
/// when it was accepted. [images] are reference picture ids (none in the administration's view).
class AgreedTerms {
  AgreedTerms.fromJson(Map<String, dynamic> json)
    : request = json['request'] as int,
      requestNumber = json['request_number'] as String,
      revision = json['revision'] as int,
      description = json['description'] as String,
      instructions = json['instructions'] as String? ?? '',
      budget = json['budget_iqd'] as int?,
      preferredDate = json['preferred_date'] as String?,
      inspiration = (json['inspiration'] as Map<String, dynamic>?)?['title'] as String?,
      completionDays = json['completion_days'] as int,
      terms = json['terms'] as String? ?? '',
      images = [for (final i in json['images'] as List<dynamic>? ?? const []) i as int];

  final int request;
  final String requestNumber;
  final int revision;
  final String description;
  final String instructions;
  final int? budget;
  final String? preferredDate;
  final String? inspiration;
  final int completionDays;
  final String terms;
  final List<int> images;

  /// The protected address of one reference picture; only the Customer and the shop may open it.
  String imageUrl(String apiBase, int image) => '$apiBase/custom/requests/$request/images/$image/';
}

/// One entry of an order's timeline; [by] is customer, shop or system.
class OrderEventRow {
  OrderEventRow.fromJson(Map<String, dynamic> json)
    : at = DateTime.parse(json['at'] as String).toLocal(),
      fromStatus = json['from_status'] as String,
      status = json['status'] as String,
      paymentStatus = json['payment_status'] as String,
      reason = json['reason'] as String,
      by = json['by'] as String;

  final DateTime at;
  final String fromStatus;
  final String status;
  final String paymentStatus;
  final String reason;
  final String by;
}

/// A checkout review, or the placed order (which has an [id] and a [number]).
class OrderSummary {
  OrderSummary.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int?,
      number = json['number'] as String?,
      status = json['status'] as String?,
      simulated = json['payment_method'] == 'simulated',
      paymentStatus = json['payment_status'] as String?,
      expiresAt = DateTime.tryParse(json['expires_at'] as String? ?? '')?.toLocal(),
      cancelReason = json['cancel_reason'] as String? ?? '',
      canPay = json['can_pay'] == true,
      canCancel = json['can_cancel'] == true,
      createdAt = DateTime.tryParse(json['created_at'] as String? ?? '')?.toLocal(),
      shopPhone = (json['shop'] as Map<String, dynamic>?)?['phone'] as String?,
      address = _place(json['address'], const ['recipient_name', 'phone', 'city', 'district', 'details']),
      pickupPlace = _place(json['pickup'], const ['city', 'district', 'address', 'instructions']),
      timeline = [
        for (final e in json['timeline'] as List<dynamic>? ?? const []) OrderEventRow.fromJson(e as Map<String, dynamic>),
      ],
      shopName = (json['shop'] as Map<String, dynamic>?)?['business_name'] as String? ?? '',
      customerName = json['customer_name'] as String?,
      stuckReason = json['stuck_reason'] as String? ?? '',
      area = _place(json['area'], const ['city', 'district']),
      actions = [for (final a in json['actions'] as List<dynamic>? ?? const []) a as String],
      pickup = json['fulfillment'] == 'pickup',
      custom = json['custom'] == true,
      startsAs = json['starts_as'] as String?,
      items = [for (final i in json['items'] as List<dynamic>) OrderLine.fromJson(i as Map<String, dynamic>)],
      subtotal = json['subtotal_iqd'] as int,
      deliveryFee = json['delivery_fee_iqd'] as int,
      total = json['total_iqd'] as int;

  final int? id;
  final String? number;
  final String? status;
  final bool simulated;
  final String? paymentStatus;

  /// When the pending order is cancelled unless paid (online) or confirmed.
  final DateTime? expiresAt;
  final String cancelReason;

  /// Decided by the server; the app only shows the matching buttons.
  final bool canPay;
  final bool canCancel;
  final DateTime? createdAt;
  final String? shopPhone;

  /// Lines of the delivery address, or of the pickup place once the server shows it.
  final List<String> address;
  final List<String> pickupPlace;
  final List<OrderEventRow> timeline;
  final String shopName;

  /// Only in the shop's view of an order: who ordered, where roughly, and what the server allows.
  final String? customerName;

  /// Administration only: why nobody can finish this order (empty when someone can).
  final String stuckReason;
  final List<String> area;
  final List<String> actions;
  final bool pickup;

  /// Made from an accepted custom quotation: one line, no catalog product.
  final bool custom;

  /// Only in the review of an acceptance: `confirmed` (cash) or `pending` (until paid).
  final String? startsAs;
  final List<OrderLine> items;
  final int subtotal;
  final int deliveryFee;
  final int total;

  static List<String> _place(Object? json, List<String> keys) => json == null
      ? const []
      : [
          for (final key in keys)
            if (((json as Map<String, dynamic>)[key] as String? ?? '').isNotEmpty) json[key] as String,
        ];
}

// --- Custom requests (Phase 9) ---------------------------------------------------------------

/// One version of a shop's quotation, as the Customer reads it.
class CustomQuote {
  CustomQuote.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      revision = json['revision'] as int,
      status = json['status'] as String,
      unitPrice = json['unit_price_iqd'] as int,
      quantity = json['quantity'] as int,
      total = json['total_iqd'] as int,
      completionDays = json['completion_days'] as int,
      terms = json['terms'] as String? ?? '',
      validUntil = _date(json['valid_until'])!;

  final int id;
  final int revision;
  final String status;
  final int unitPrice;
  final int quantity;
  final int total;
  final int completionDays;
  final String terms;
  final DateTime validUntil;
}

class CustomEventRow {
  CustomEventRow.fromJson(Map<String, dynamic> json)
    : at = _date(json['at'])!,
      subject = json['subject'] as String,
      fromStatus = json['from_status'] as String? ?? '',
      status = json['status'] as String,
      revision = json['revision'] as int?,
      note = json['note'] as String? ?? '',
      by = json['by'] as String;

  final DateTime at;
  final String subject; // request or quote
  final String fromStatus;
  final String status;
  final int? revision;
  final String note;
  final String by; // customer, shop, admin or system
}

/// A custom request of the signed-in Customer. What may be done comes from the server.
class CustomRequestData {
  CustomRequestData.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      number = json['number'] as String,
      status = json['status'] as String,
      shopSlug = (json['shop'] as Map<String, dynamic>)['slug'] as String,
      shopName = (json['shop'] as Map<String, dynamic>)['business_name'] as String,
      subcategory = (json['subcategory'] as Map<String, dynamic>)['id'] as int,
      subcategoryNames = {
        for (final e in ((json['subcategory'] as Map<String, dynamic>)['names'] as Map<String, dynamic>).entries)
          e.key: e.value as String,
      },
      productId = (json['product'] as Map<String, dynamic>?)?['id'] as int?,
      productTitle = (json['product'] as Map<String, dynamic>?)?['title'] as String?,
      title = json['title'] as String,
      description = json['description'] as String,
      quantity = json['quantity'] as int,
      budget = json['budget_iqd'] as int?,
      preferredDate = json['preferred_date'] as String?,
      instructions = json['instructions'] as String? ?? '',
      createdAt = _date(json['created_at'])!,
      submittedAt = _date(json['submitted_at']),
      expiresAt = _date(json['expires_at']),
      declineReason = json['decline_reason'] as String? ?? '',
      canEdit = json['can_edit'] as bool,
      canWithdraw = json['can_withdraw'] as bool,
      actions = [for (final a in json['actions'] as List<dynamic>? ?? const []) a as String],
      orderId = (json['order'] as Map<String, dynamic>?)?['id'] as int?,
      customerName = json['customer_name'] as String?,
      shopId = (json['shop'] as Map<String, dynamic>)['id'] as int?,
      orderNumber = (json['order'] as Map<String, dynamic>?)?['number'] as String?,
      expectedRevision = json['expected_revision'] as int? ?? 0,
      versionsLeft = json['versions_left'] as int? ?? 0,
      defaultValidDays = (json['rules'] as Map<String, dynamic>?)?['default_valid_days'] as int? ?? 3,
      maxValidDays = (json['rules'] as Map<String, dynamic>?)?['max_valid_days'] as int? ?? 14,
      maxCompletionDays = (json['rules'] as Map<String, dynamic>?)?['max_completion_days'] as int? ?? 180,
      images = [
        for (final i in json['images'] as List<dynamic>)
          (id: (i as Map<String, dynamic>)['id'] as int, url: i['url'] as String),
      ],
      quotes = [for (final q in json['quotes'] as List<dynamic>) CustomQuote.fromJson(q as Map<String, dynamic>)],
      timeline = [for (final e in json['timeline'] as List<dynamic>) CustomEventRow.fromJson(e as Map<String, dynamic>)];

  final int id;
  final String number;
  final String status;
  final String shopSlug;
  final String shopName;
  final int subcategory;
  final Map<String, String> subcategoryNames;
  final int? productId;
  final String? productTitle;
  final String title;
  final String description;
  final int quantity;
  final int? budget;
  final String? preferredDate; // YYYY-MM-DD
  final String instructions;
  final DateTime createdAt;
  final DateTime? submittedAt;
  final DateTime? expiresAt;
  final String declineReason;
  final bool canEdit;
  final bool canWithdraw;

  /// What the server would accept now: `accept_quote` and `decline_quote` for the Customer; `quote`, `withdraw_quote`
  /// and `decline` for the shop.
  final List<String> actions;

  /// The Super Admin's view only: the Customer's name (never a contact detail) and the shop's id.
  final String? customerName;
  final int? shopId;

  /// The order made from the accepted quotation, once there is one.
  final int? orderId;
  final String? orderNumber;

  /// The shop's view only: versions sent so far (sent back with a new one) and the rules of the form.
  final int expectedRevision;
  final int versionsLeft;
  final int defaultValidDays;
  final int maxValidDays;
  final int maxCompletionDays;
  final List<({int id, String url})> images;
  final List<CustomQuote> quotes; // newest version first
  final List<CustomEventRow> timeline;

  bool get closed => const {'declined', 'withdrawn', 'expired', 'ordered'}.contains(status);
}

/// The Super Admin's custom request counts. Drafts are private and never counted; [conversionRate] is
/// the share of decided requests (ordered, declined, withdrawn, expired) that became an order, null
/// before any is decided.
class CustomStats {
  CustomStats.fromJson(Map<String, dynamic> json)
    : submitted = json['submitted'] as int,
      awaitingQuotation = json['awaiting_quotation'] as int,
      quoted = json['quoted'] as int,
      ordered = json['ordered'] as int,
      declined = json['declined'] as int,
      withdrawn = json['withdrawn'] as int,
      expired = json['expired'] as int,
      decided = json['decided'] as int,
      conversionRate = (json['conversion_rate'] as num?)?.toDouble();

  final int submitted;
  final int awaitingQuotation;
  final int quoted;
  final int ordered;
  final int declined;
  final int withdrawn;
  final int expired;
  final int decided;
  final double? conversionRate;
}

// --- Messaging ---------------------------------------------------------------

/// Where the viewer stands in a conversation. The server owns every number.
class ChatState {
  ChatState.fromJson(Map<String, dynamic> json)
    : readSeq = json['read_seq'] as int,
      lastSeq = json['last_seq'] as int,
      firstUnread = json['first_unread_seq'] as int?,
      closedByMe = json['closed_by_me'] as bool,
      closedByOther = json['closed_by_other'] as bool;

  final int readSeq;
  final int lastSeq;
  final int? firstUnread;
  final bool closedByMe;
  final bool closedByOther;

  Object get fields => (readSeq, lastSeq, firstUnread, closedByMe, closedByOther);
}

/// A product or an order a message points to, as this viewer may see it now.
class ChatReference {
  ChatReference.fromJson(Map<String, dynamic> json)
    : product = json['type'] == 'product',
      available = json['available'] as bool,
      id = json['id'] as int?,
      title = json['title'] as String?,
      price = json['price_iqd'] as int?,
      number = json['number'] as String?,
      status = json['status'] as String?;

  final bool product; // else an order
  final bool available;
  final int? id;
  final String? title;
  final int? price;
  final String? number;
  final String? status;
}

class ChatMessage {
  ChatMessage.fromJson(Map<String, dynamic> json)
    : seq = json['seq'] as int,
      mine = json['mine'] as bool,
      body = json['body'] as String,
      createdAt = _date(json['created_at'])!,
      prevSeq = json['prev_seq'] as int?,
      reference = json['reference'] == null ? null : ChatReference.fromJson(json['reference'] as Map<String, dynamic>);

  /// Its identity inside the conversation.
  final int seq;
  final bool mine;
  final String body;
  final DateTime createdAt;

  /// Given with a send: what the client must already hold before it shows this one.
  final int? prevSeq;
  final ChatReference? reference;
}

/// The header of one conversation.
class ChatHeader {
  ChatHeader.fromJson(Map<String, dynamic> json)
    : ref = json['ref'] as String,
      custom = json['kind'] == 'custom',
      shop = json['side'] == 'shop',
      name = (json['counterpart'] as Map<String, dynamic>)['name'] as String?,
      code = (json['counterpart'] as Map<String, dynamic>)['code'] as String,
      shopSlug = ((json['context'] as Map<String, dynamic>)['shop'] as Map<String, dynamic>?)?['slug'] as String?,
      requestId = ((json['context'] as Map<String, dynamic>)['request'] as Map<String, dynamic>?)?['id'] as int?,
      requestNumber = ((json['context'] as Map<String, dynamic>)['request'] as Map<String, dynamic>?)?['number'] as String?,
      requestStatus = ((json['context'] as Map<String, dynamic>)['request'] as Map<String, dynamic>?)?['status'] as String?,
      orderId = ((json['context'] as Map<String, dynamic>)['order'] as Map<String, dynamic>?)?['id'] as int?,
      orderNumber = ((json['context'] as Map<String, dynamic>)['order'] as Map<String, dynamic>?)?['number'] as String?,
      writable = json['writable'] as bool,
      readOnlyReason = json['read_only_reason'] as String?,
      orderException = json['order_exception'] == true,
      state = ChatState.fromJson(json);

  final String ref;
  final bool custom;

  /// The viewer is on the shop's side. The shop is never given a Customer's name.
  final bool shop;
  final String? name;
  final String code;
  final String? shopSlug;
  final int? requestId;
  final String? requestNumber;
  final String? requestStatus;
  final int? orderId;
  final String? orderNumber;

  /// A hint: every send is judged again by the server.
  final bool writable;
  final String? readOnlyReason;

  /// The shop is not public, but a message about an active order is still accepted.
  final bool orderException;
  final ChatState state;

  Object get fields => (writable, readOnlyReason, orderException, requestStatus, orderId, name, state.fields);
}

class ChatRow {
  ChatRow.fromJson(Map<String, dynamic> json)
    : ref = json['ref'] as String,
      custom = json['kind'] == 'custom',
      shop = json['side'] == 'shop',
      name = (json['counterpart'] as Map<String, dynamic>)['name'] as String?,
      code = (json['counterpart'] as Map<String, dynamic>)['code'] as String,
      preview = json['preview'] as String,
      lastFromMe = json['last_from_me'] as bool,
      lastActivity = _date(json['last_activity_at'])!,
      lastSeq = json['last_seq'] as int,
      unreadCount = json['unread_count'] as int,
      writable = json['writable'] as bool,
      closedByMe = json['closed_by_me'] as bool,
      closedByOther = json['closed_by_other'] as bool;

  final String ref;
  final bool custom;
  final bool shop;
  final String? name;
  final String code;
  final String preview;
  final bool lastFromMe;
  final DateTime lastActivity;
  final int lastSeq;
  final int unreadCount;
  final bool writable;
  final bool closedByMe;
  final bool closedByOther;

  /// The server's inbox order: newest activity first, then the reference.
  bool after(ChatRow other) =>
      lastActivity.isBefore(other.lastActivity) || (lastActivity == other.lastActivity && ref.compareTo(other.ref) > 0);

  Object get fields => (ref, name, preview, lastFromMe, lastActivity, lastSeq, unreadCount, writable, closedByMe, closedByOther);
}

/// A message the server accepted, or had already accepted under the same key.
class ChatSent {
  ChatSent.fromJson(Map<String, dynamic> json)
    : message = ChatMessage.fromJson(json['message'] as Map<String, dynamic>),
      conversation = json['conversation'] == null ? null : ChatHeader.fromJson(json['conversation'] as Map<String, dynamic>),
      state = json['state'] == null ? null : ChatState.fromJson(json['state'] as Map<String, dynamic>);

  final ChatMessage message;
  final ChatHeader? conversation;
  final ChatState? state;
}

class ChatPage {
  ChatPage.fromJson(Map<String, dynamic> json)
    : messages = [for (final m in json['results'] as List<dynamic>) ChatMessage.fromJson(m as Map<String, dynamic>)],
      hasOlder = json['has_older'] as bool,
      hasNewer = json['has_newer'] as bool,
      state = ChatState.fromJson(json['state'] as Map<String, dynamic>);

  final List<ChatMessage> messages;
  final bool hasOlder;
  final bool hasNewer;
  final ChatState state;
}

// --- Notification centre -------------------------------------------------------

/// The notification centre's lists. The Driver's exists for Drivers only.
enum NoticeSide { customer, shop, driver }

/// One entry of the notification centre. It holds what names the event and opens its screen,
/// nothing else.
class AppNotice {
  AppNotice.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      kind = json['kind'] as String,
      side = switch (json['audience']) {
        'shop' => NoticeSide.shop,
        'driver' => NoticeSide.driver,
        _ => NoticeSide.customer,
      },
      activityAt = _date(json['activity_at'])!,
      read = json['read'] as bool,
      canMarkRead = json['can_mark_read'] as bool,
      targetType = (json['target'] as Map<String, dynamic>?)?['type'] as String?,
      targetId = (json['target'] as Map<String, dynamic>?)?['id'] as int?,
      targetRef = (json['target'] as Map<String, dynamic>?)?['ref'] as String?,
      number = json['number'] as String?;

  final int id;
  final String kind;

  final NoticeSide side;

  /// The Artisan and applicant side.
  bool get shop => side == NoticeSide.shop;

  /// When it last happened: a grouped message notice moves up as messages arrive.
  final DateTime activityAt;
  final bool read;

  /// False for message notices: only reading the conversation clears them.
  final bool canMarkRead;
  final String? targetType; // order, custom_request, product or conversation
  final int? targetId;
  final String? targetRef;
  final String? number; // the order's or request's own

  bool get isMessage => kind == 'message_new' || kind == 'shop_message_new';

  /// The server's order: newest activity first, then the id.
  bool after(AppNotice other) =>
      activityAt.isBefore(other.activityAt) || (activityAt == other.activityAt && id < other.id);

  Object get fields => (id, activityAt, read);
}

/// Unread notices per audience, message notices among them.
class NoticeCounts {
  const NoticeCounts({this.customer = 0, this.customerMessages = 0, this.shop = 0, this.shopMessages = 0, this.driver = 0});

  factory NoticeCounts.fromJson(Map<String, dynamic> json) {
    final customer = json['customer'] as Map<String, dynamic>;
    final shop = json['shop'] as Map<String, dynamic>;
    return NoticeCounts(
      customer: customer['unread'] as int,
      customerMessages: customer['unread_messages'] as int,
      shop: shop['unread'] as int,
      shopMessages: shop['unread_messages'] as int,
      // Sent to Drivers only, and never part of the other two.
      driver: (json['driver'] as Map<String, dynamic>?)?['unread'] as int? ?? 0,
    );
  }

  final int customer;
  final int customerMessages;
  final int shop;
  final int shopMessages;
  final int driver;

  int get total => customer + shop + driver;
  int of(NoticeSide side) => switch (side) {
    NoticeSide.customer => customer,
    NoticeSide.shop => shop,
    NoticeSide.driver => driver,
  };

  /// What "mark all as read" can clear.
  int markable(NoticeSide side) => switch (side) {
    NoticeSide.customer => customer - customerMessages,
    NoticeSide.shop => shop - shopMessages,
    NoticeSide.driver => driver,
  };

  Object get fields => (customer, customerMessages, shop, shopMessages, driver);
}

/// The version of the delivery notice this app shows; sent when a delivery order is placed.
const driverDisclosure = 'v1';

// --- Delivery (Phase 11). Only what the server sends at each stage: a field it leaves out is null. -------

/// The Driver's own availability and work phone.
class DriverProfileData {
  DriverProfileData.fromJson(Map<String, dynamic> json)
    : available = json['available'] as bool,
      workPhone = json['work_phone'] as String,
      consented = json['consent_at'] != null,
      blocked = json['blocked'] != null;

  final bool available;
  final String workPhone;
  final bool consented;

  /// Goods from a revoked delivery are still unresolved: no new work.
  final bool blocked;
}

/// One of the Driver's deliveries.
class DriverDelivery {
  DriverDelivery.fromJson(Map<String, dynamic> json)
    : id = json['id'] as int,
      state = json['state'] as String,
      outcome = json['outcome'] as String? ?? '',
      number = json['order_number'] as String,
      shopName = json['shop_name'] as String,
      dropoffCity = (json['dropoff'] as Map<String, dynamic>)['city'] as String,
      dropoffDistrict = (json['dropoff'] as Map<String, dynamic>)['district'] as String,
      offeredAt = _date(json['offered_at']),
      closedAt = _date(json['closed_at']),
      readyAt = _date(json['ready_at']),
      actions = _strings(json['actions']),
      pickup = json['pickup'] as Map<String, dynamic>?,
      itemCount = json['item_count'] as int?,
      cash = json['cash_to_collect_iqd'] as int?,
      cashConfirmed = json['cash_confirmed_iqd'] as int?,
      shopPhone = json['shop_phone'] as String?,
      recipient = json['recipient'] as Map<String, dynamic>?,
      failureCount = (json['failures'] as Map<String, dynamic>?)?['count'] as int? ?? 0,
      failureReason = (json['failures'] as Map<String, dynamic>?)?['reason'] as String? ?? '',
      items = [
        for (final i in json['items'] as List<dynamic>? ?? const [])
          (title: (i as Map<String, dynamic>)['title'] as String?, quantity: i['quantity'] as int),
      ];

  final int id;

  /// offered, accepted, collected or closed; [outcome] says how a closed one ended.
  final String state;
  final String outcome;
  final String number;
  final String shopName;
  final String dropoffCity;
  final String dropoffDistrict;
  final DateTime? offeredAt;
  final DateTime? closedAt;
  final DateTime? readyAt;

  /// Decided by the server; the app shows the matching buttons only.
  final List<String> actions;

  /// `city`, `district` and, once accepted, `address` and `directions`.
  final Map<String, dynamic>? pickup;
  final int? itemCount;

  /// Cash to collect; zero for an order paid in advance.
  final int? cash;
  final int? cashConfirmed;
  final String? shopPhone;

  /// Sent only from collection until the delivery closes.
  final Map<String, dynamic>? recipient;
  final int failureCount;
  final String failureReason;

  /// A custom line has no title: it is the Customer's own words.
  final List<({String? title, int quantity})> items;
}

/// An attempt, as the shop or the Super Admin sees it.
class DeliveryAttempt {
  DeliveryAttempt.fromJson(Map<String, dynamic> json)
    : number = json['attempt'] as int,
      state = json['state'] as String,
      outcome = json['outcome'] as String? ?? '',
      driverName = (json['driver'] as Map<String, dynamic>)['name'] as String,
      workPhone = (json['driver'] as Map<String, dynamic>)['work_phone'] as String?,
      offeredAt = _date(json['offered_at']),
      readyAt = _date(json['ready_at']),
      collectedAt = _date(json['collected_at']),
      closedAt = _date(json['closed_at']),
      failureCount = (json['failures'] as Map<String, dynamic>?)?['count'] as int? ?? 0,
      failureReason = (json['failures'] as Map<String, dynamic>?)?['reason'] as String? ?? '',
      actions = _strings(json['actions']),
      revoked = json['revoked'] == true;

  final int number;
  final String state;
  final String outcome;
  final String driverName;
  final String? workPhone;
  final DateTime? offeredAt;
  final DateTime? readyAt;
  final DateTime? collectedAt;
  final DateTime? closedAt;
  final int failureCount;
  final String failureReason;
  final List<String> actions;

  /// The Driver lost the role while holding the goods.
  final bool revoked;
}

class DeliveryAttempts {
  DeliveryAttempts.fromJson(Map<String, dynamic> json)
    : results = [for (final a in json['results'] as List<dynamic>) DeliveryAttempt.fromJson(a as Map<String, dynamic>)],
      next = json['next_attempt'] as int,
      blocked = json['blocked'] as String?;

  final List<DeliveryAttempt> results;

  /// The number a new offer must carry, so a repeated request never makes a second one.
  final int next;

  /// Why nothing can be offered now, or null.
  final String? blocked;
}

/// What the Customer may see of the delivery under way.
class CustomerDelivery {
  CustomerDelivery.fromJson(Map<String, dynamic> json)
    : state = json['state'] as String,
      driverName = (json['driver'] as Map<String, dynamic>?)?['name'] as String?,
      workPhone = (json['driver'] as Map<String, dynamic>?)?['work_phone'] as String?;

  final String state;
  final String? driverName;
  final String? workPhone;
}
