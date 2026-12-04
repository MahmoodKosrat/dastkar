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
  static const all = [users, artisans, drivers];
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
      targetEmail = (json['target'] as Map<String, dynamic>)['email'] as String,
      changes = json['changes'] as Map<String, dynamic>,
      createdAt = _date(json['created_at'])!;

  final int id;
  final String action;
  final String? actorEmail;
  final String targetEmail;
  final Map<String, dynamic> changes;
  final DateTime createdAt;
}
