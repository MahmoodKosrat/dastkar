/// One account: details, status changes and deletion.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'roles.dart';
import 'user_form.dart';

/// Why [me] may not change [target] at all, or null if the account is open to
/// changes. Mirrors the server's rules; the server still decides.
T? protectionReason(Account me, Account target) {
  if (target.isSuperAdmin) return T.protectedSuper;
  if (target.id == me.id) return T.ownAccount;
  if (target.isDeleted) return T.accountDeleted;
  if (target.isAdmin && !me.isSuperAdmin) return T.noPermission;
  return null;
}

class UserDetailScreen extends StatefulWidget {
  const UserDetailScreen({
    super.key,
    required this.session,
    required this.userId,
    this.notice,
  });

  final Session session;
  final int userId;
  final T? notice;

  @override
  State<UserDetailScreen> createState() => _UserDetailScreenState();
}

class _UserDetailScreenState extends State<UserDetailScreen> {
  late T? _notice = widget.notice;
  ApiError? _error;
  bool _busy = false;
  int _version = 0;

  Future<void> _run(Future<void> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      await action();
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() => _error = error);
      if (error.code == 'permission_denied') {
        unawaited(widget.session.refreshUser());
      }
    }
    if (mounted) setState(() => _busy = false);
  }

  void _reload(T? notice) => setState(() {
    _notice = notice;
    _version++;
  });

  Future<void> _setStatus(Account account, String status) async {
    if (status != 'active') {
      final suspend = status == 'suspended';
      final yes = await confirm(
        context,
        icon: suspend ? Icons.pause : Icons.block,
        title: context.tr(suspend ? T.suspendQuestion : T.deactivateQuestion),
        subject: account.email,
        text: context.tr(T.signedOutEverywhere),
        action: context.tr(suspend ? T.suspend : T.deactivate),
        keep: context.tr(T.cancel),
      );
      if (!yes || !mounted) return;
    }
    await _run(() async {
      await widget.session.api.updateUser(account.id, {'status': status});
      if (mounted) _reload(T.saved);
    });
  }

  Future<void> _delete(Account account) async {
    final yes = await confirm(
      context,
      icon: Icons.delete_outline,
      title: context.tr(T.deleteQuestion),
      subject: account.email,
      points: [
        context.tr(T.deleteNoLogin),
        context.tr(T.deleteRoles),
        context.tr(T.deleteRecords),
      ],
      warning: context.tr(T.deleteNoUndo),
      action: context.tr(T.deleteAccount),
      keep: context.tr(T.keepAccount),
    );
    if (!yes || !mounted) return;
    await _run(() async {
      await widget.session.api.deleteUser(account.id);
      if (mounted) Navigator.of(context).pop('deleted');
    });
  }

  Future<void> _edit(Account account) async {
    final updated = await Navigator.of(context).push<Account>(
      MaterialPageRoute(
        builder: (_) =>
            UserFormScreen(session: widget.session, existing: account),
      ),
    );
    if (updated != null && mounted) _reload(T.saved);
  }

  Future<void> _roles(Account account) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) =>
            RolesScreen(session: widget.session, userId: account.id),
      ),
    );
    if (mounted) _reload(null);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.userDetails))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 760,
        children: [
          if (_notice != null) Notice.success(context.tr(_notice!)),
          if (_error != null) Notice.error(errorText(context, _error!)),
          Loader<Account>(
            key: ValueKey(_version),
            session: widget.session,
            load: () => widget.session.api.user(widget.userId),
            builder: (context, account, _) => _content(context, account),
          ),
        ],
      ),
    ),
  );

  Widget _content(BuildContext context, Account account) {
    final me = widget.session.user!;
    final styles = Theme.of(context).textTheme;
    final protection = protectionReason(me, account);
    final canManage = me.can(Permission.users);
    final canRoles =
        me.isSuperAdmin ||
        me.can(Permission.artisans) ||
        me.can(Permission.drivers);
    final enabled = canManage && !_busy;

    Widget fact(T label, String value) => SizedBox(
      width: 260,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(context.tr(label), style: styles.bodySmall),
          Text(value),
        ],
      ),
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        Row(
          spacing: 14,
          children: [
            Avatar(account, radius: 30),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 6,
                children: [
                  Text(account.fullName, style: styles.headlineMedium),
                  Wrap(
                    spacing: 6,
                    runSpacing: 6,
                    children: [
                      RoleTags(account),
                      StatusTag(account.status ?? 'active'),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ),
        if (protection != null)
          Notice(context.tr(protection), icon: Icons.lock_outline),
        Section(
          children: [
            Wrap(
              spacing: 16,
              runSpacing: 12,
              children: [
                fact(T.email, ltr(account.email)),
                fact(T.phone, ltr(account.phoneNumber)),
                fact(
                  T.preferredLanguage,
                  AppLanguage.fromCode(account.language).label,
                ),
                fact(T.created, ltr(formatDate(account.createdAt))),
                fact(T.updated, ltr(formatDate(account.updatedAt))),
                fact(
                  T.lastSignIn,
                  account.lastLogin == null
                      ? context.tr(T.never)
                      : ltr(formatDateTime(account.lastLogin!)),
                ),
              ],
            ),
          ],
        ),
        if (protection == null) ...[
          OutlinedButton.icon(
            onPressed: enabled ? () => _edit(account) : null,
            icon: const Icon(Icons.edit_outlined),
            label: Text(context.tr(T.edit)),
          ),
          Section(
            title: context.tr(T.roles),
            children: [
              OutlinedButton(
                onPressed: canRoles && !_busy ? () => _roles(account) : null,
                child: Text(context.tr(T.manageRoles)),
              ),
              if (!canRoles)
                Text(context.tr(T.needsPermission), style: styles.bodySmall),
            ],
          ),
          Section(
            title: context.tr(T.accountStatus),
            children: [
              Text(context.tr(T.statusHelp), style: styles.bodySmall),
              Wrap(
                spacing: 10,
                runSpacing: 10,
                children: [
                  for (final (status, label) in [
                    ('active', T.activate),
                    ('inactive', T.deactivate),
                    ('suspended', T.suspend),
                  ])
                    if (account.status != status)
                      OutlinedButton(
                        onPressed: enabled
                            ? () => _setStatus(account, status)
                            : null,
                        child: Text(context.tr(label)),
                      ),
                  OutlinedButton.icon(
                    style: OutlinedButton.styleFrom(
                      foregroundColor: Palette.danger,
                      side: BorderSide(
                        color: enabled ? Palette.danger : Palette.line,
                        width: 1.5,
                      ),
                    ),
                    onPressed: enabled ? () => _delete(account) : null,
                    icon: const Icon(Icons.delete_outline),
                    label: Text(context.tr(T.deleteAccount)),
                  ),
                ],
              ),
              if (!canManage)
                Text(context.tr(T.needsPermission), style: styles.bodySmall),
              if (_busy) const LinearProgressIndicator(),
            ],
          ),
        ],
      ],
    );
  }
}
