/// The Admin and Super Admin dashboards.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'audit.dart';
import 'overview.dart';
import 'user_detail.dart';
import 'user_form.dart';

typedef _Overview = ({List<(T, int)> counts, List<AuditEntry> recent});

Future<_Overview> _load(ApiClient api, Account me) async {
  Future<int> count({String? role, String? status}) async =>
      (await api.users(role: role, status: status, pageSize: 1)).count;

  // Future.wait reports the first failure as it is, so the screen can explain it.
  final counts = await Future.wait([
    count(),
    count(role: 'artisan'),
    count(role: 'driver'),
    count(status: 'suspended'),
    if (me.isSuperAdmin) api.admins(pageSize: 1).then((p) => p.count),
  ]);
  final recent = me.isSuperAdmin
      ? (await api.auditLogs(pageSize: 3)).results
      : <AuditEntry>[];
  return (
    counts: [
      (me.isSuperAdmin ? T.allAccounts : T.ordinaryUsers, counts[0]),
      if (me.isSuperAdmin) (T.admins, counts[4]),
      (T.artisans, counts[1]),
      (T.drivers, counts[2]),
      (T.suspended, counts[3]),
    ],
    recent: recent,
  );
}

class AdminHome extends StatefulWidget {
  const AdminHome({
    super.key,
    required this.session,
    required this.onUsers,
    required this.onAudit,
    required this.onCategories,
    required this.nav,
  });

  final Session session;
  final void Function({String? status}) onUsers;
  final VoidCallback onAudit;
  final VoidCallback onCategories;
  final Nav nav;

  @override
  State<AdminHome> createState() => _AdminHomeState();
}

class _AdminHomeState extends State<AdminHome> {
  int _version = 0;

  Future<void> _create({bool admin = false}) async {
    final navigator = Navigator.of(context);
    final created = await navigator.push<Account>(
      MaterialPageRoute(
        builder: (_) => UserFormScreen(session: widget.session, asAdmin: admin),
      ),
    );
    if (created == null || !mounted) return;
    await navigator.push<String>(
      MaterialPageRoute(
        builder: (_) => UserDetailScreen(
          session: widget.session,
          userId: created.id,
          notice: admin ? T.userCreated : T.userInvited,
        ),
      ),
    );
    if (mounted) setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) {
    final me = widget.session.user!;
    final styles = Theme.of(context).textTheme;
    final canCreate = me.can(Permission.users);

    final quickActions = Section(
      title: context.tr(T.quickActions),
      children: [
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            if (me.isSuperAdmin)
              FilledButton(
                onPressed: () => _create(admin: true),
                child: Text(context.tr(T.createAdmin)),
              ),
            if (me.isSuperAdmin)
              OutlinedButton(
                onPressed: _create,
                child: Text(context.tr(T.createUser)),
              )
            else
              FilledButton(
                onPressed: canCreate ? _create : null,
                child: Text(context.tr(T.createUser)),
              ),
            if (me.isSuperAdmin) ...[
              OutlinedButton(
                onPressed: () => widget.nav('applications', {'status': 'pending'}),
                child: Text(context.tr(T.manageApplications)),
              ),
              OutlinedButton(
                onPressed: () => widget.nav('orders'),
                child: Text(context.tr(T.adminOrders)),
              ),
            ] else ...[
              OutlinedButton(
                onPressed: () => widget.onUsers(),
                child: Text(context.tr(T.viewUsers)),
              ),
              if (me.can(Permission.artisans))
                OutlinedButton(
                  onPressed: () => widget.nav('applications', {'status': 'pending'}),
                  child: Text(context.tr(T.manageApplications)),
                ),
            ],
            if (me.can(Permission.categories))
              OutlinedButton(
                onPressed: widget.onCategories,
                child: Text(context.tr(T.manageCategories)),
              ),
            if (!me.isSuperAdmin)
              OutlinedButton(
                onPressed: () => widget.onUsers(status: 'suspended'),
                child: Text(context.tr(T.reviewSuspended)),
              ),
          ],
        ),
        if (!canCreate)
          Text(context.tr(T.needsPermission), style: styles.bodySmall),
      ],
    );

    return PageBody(
      maxWidth: 1100,
      padding: 16,
      children: [
        if (me.isSuperAdmin)
          OverviewView(key: ValueKey('overview $_version'), session: widget.session, nav: widget.nav, actions: quickActions),
        if (!me.isSuperAdmin)
        Loader<_Overview>(
          key: ValueKey(_version),
          session: widget.session,
          load: () => _load(widget.session.api, me),
          builder: (context, data, _) => Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 14,
            children: [
              StatGrid([
                for (final (label, value) in data.counts)
                  (label: context.tr(label), value: '$value', tone: Tone.teal, onTap: null),
              ]),
              quickActions,
              if (me.isSuperAdmin)
                Section(
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            context.tr(T.recentActivity),
                            style: styles.titleMedium,
                          ),
                        ),
                        TextButton(
                          onPressed: widget.onAudit,
                          child: Text(context.tr(T.viewAll)),
                        ),
                      ],
                    ),
                    if (data.recent.isEmpty) Text(context.tr(T.noEntries)),
                    for (final entry in data.recent) AuditTile(entry),
                  ],
                ),
            ],
          ),
        ),
        if (!me.isSuperAdmin)
          Section(
            title: context.tr(T.yourPermissions),
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final (code, label) in [
                    (Permission.users, T.manageUsers),
                    (Permission.artisans, T.manageArtisans),
                    (Permission.drivers, T.manageDrivers),
                    (Permission.categories, T.manageCategories),
                  ])
                    Tag(
                      context.tr(label),
                      tone: me.can(code) ? Tone.success : Tone.neutral,
                      icon: me.can(code) ? Icons.check : Icons.close,
                    ),
                ],
              ),
              Text(context.tr(T.onlySuperChanges), style: styles.bodySmall),
            ],
          )
        else
          Notice(context.tr(T.recoveryNote)),
      ],
    );
  }
}
