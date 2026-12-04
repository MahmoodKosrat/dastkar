/// The Super Admin's history of administrative changes.
library;

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'users.dart';

T _actionLabel(String action) => switch (action) {
  'super_admin_created' => T.actionSuperCreated,
  'super_admin_password_recovered' => T.actionSuperRecovered,
  'admin_created' => T.actionAdminCreated,
  'admin_role_set' => T.actionAdminSet,
  'admin_role_revoked' => T.actionAdminRevoked,
  'account_created' => T.actionCreated,
  'account_deleted' => T.actionDeleted,
  _ => T.actionUpdated,
};

const _fields = {
  'full_name': T.fullName,
  'email': T.email,
  'phone_number': T.phone,
  'preferred_language': T.preferredLanguage,
  'status': T.status,
  'is_artisan': T.artisan,
  // Entries written before Seller was renamed to Artisan keep the old key.
  'is_seller': T.artisan,
  'is_driver': T.driver,
  'is_staff': T.admin,
  'is_superuser': T.superAdmin,
  'permissions': T.adminAccess,
  'credentials_reset': T.password,
};

String _value(BuildContext context, String field, Object? value) {
  if (value == null) return '—';
  if (value is bool) return context.tr(value ? T.yes : T.no);
  if (value is List) {
    return value.isEmpty
        ? '—'
        : value
              .map(
                (code) => context.tr(switch (code) {
                  Permission.users => T.manageUsers,
                  // 'manage_sellers' is the name in entries written before the rename.
                  Permission.artisans || 'manage_sellers' => T.manageArtisans,
                  _ => T.manageDrivers,
                }),
              )
              .join('، ');
  }
  if (field == 'status') {
    return context.tr(switch (value) {
      'inactive' => T.inactive,
      'suspended' => T.suspended,
      'deleted' => T.deleted,
      _ => T.active,
    });
  }
  return ltr('$value');
}

class AuditTile extends StatelessWidget {
  const AuditTile(this.entry, {super.key});

  final AuditEntry entry;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    // A mirrored character: it points along the reading direction by itself.
    const arrow = '»';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            context.tr(_actionLabel(entry.action)),
            style: styles.titleMedium,
          ),
          Text(
            '${entry.actorEmail == null ? context.tr(T.server) : ltr(entry.actorEmail!)}'
            ' $arrow ${ltr(entry.targetEmail)}',
          ),
          for (final change in entry.changes.entries)
            if (_fields[change.key] != null && change.value is List)
              Text(
                '${context.tr(_fields[change.key]!)}: '
                '${_value(context, change.key, (change.value as List)[0])} $arrow '
                '${_value(context, change.key, (change.value as List)[1])}',
                style: styles.bodySmall,
              ),
          Text(ltr(formatDateTime(entry.createdAt)), style: styles.bodySmall),
        ],
      ),
    );
  }
}

class AuditView extends StatefulWidget {
  const AuditView({super.key, required this.session});

  final Session session;

  @override
  State<AuditView> createState() => _AuditViewState();
}

class _AuditViewState extends State<AuditView> {
  int _page = 1;

  @override
  Widget build(BuildContext context) => PageBody(
    maxWidth: 760,
    children: [
      Loader<Paged<AuditEntry>>(
        key: ValueKey(_page),
        session: widget.session,
        load: () => widget.session.api.auditLogs(page: _page),
        builder: (context, data, _) => data.results.isEmpty
            ? MessageState(icon: Icons.list_alt, title: context.tr(T.noEntries))
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 12,
                children: [
                  for (final entry in data.results)
                    Section(children: [AuditTile(entry)]),
                  Pager(
                    page: _page,
                    shown: data.results.length,
                    total: data.count,
                    hasNext: data.hasNext,
                    onPage: (page) => setState(() => _page = page),
                  ),
                ],
              ),
      ),
    ],
  );
}
