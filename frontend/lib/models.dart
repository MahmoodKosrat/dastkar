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
