/// Artisan and driver roles, and (Super Admin only) admin access.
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
import 'user_detail.dart';

Widget _box(
  BuildContext context,
  String label,
  bool value,
  ValueChanged<bool>? onChanged,
) => CheckboxListTile(
  contentPadding: EdgeInsets.zero,
  controlAffinity: ListTileControlAffinity.leading,
  title: Text(label),
  subtitle: onChanged == null ? Text(context.tr(T.needsPermission)) : null,
  value: value,
  onChanged: onChanged == null ? null : (v) => onChanged(v!),
);

/// Artisan and driver; each needs its own permission.
class MarketRoleBoxes extends StatelessWidget {
  const MarketRoleBoxes({
    super.key,
    required this.me,
    required this.artisan,
    required this.driver,
    required this.onArtisan,
    required this.onDriver,
  });

  final Account me;
  final bool artisan;
  final bool driver;
  final ValueChanged<bool> onArtisan;
  final ValueChanged<bool> onDriver;

  @override
  Widget build(BuildContext context) => Section(
    title: context.tr(T.roles),
    children: [
      CheckboxListTile(
        contentPadding: EdgeInsets.zero,
        controlAffinity: ListTileControlAffinity.leading,
        title: Text(context.tr(T.customerAlways)),
        value: true,
        onChanged: null,
      ),
      _box(
        context,
        context.tr(T.artisanHelp),
        artisan,
        me.can(Permission.artisans) ? onArtisan : null,
      ),
      _box(
        context,
        context.tr(T.driverHelp),
        driver,
        me.can(Permission.drivers) ? onDriver : null,
      ),
    ],
  );
}

class PermissionBoxes extends StatelessWidget {
  const PermissionBoxes({
    super.key,
    required this.value,
    required this.onChanged,
  });

  final Set<String> value;
  final ValueChanged<Set<String>> onChanged;

  @override
  Widget build(BuildContext context) => Section(
    title: context.tr(T.adminAccess),
    children: [
      for (final (code, label) in [
        (Permission.users, T.manageUsers),
        (Permission.artisans, T.manageArtisans),
        (Permission.drivers, T.manageDrivers),
        (Permission.categories, T.manageCategories),
      ])
        _box(
          context,
          context.tr(label),
          value.contains(code),
          (on) => onChanged(on ? {...value, code} : ({...value}..remove(code))),
        ),
      Text(
        context.tr(T.viewOnly),
        style: Theme.of(context).textTheme.bodySmall,
      ),
    ],
  );
}

class RolesScreen extends StatefulWidget {
  const RolesScreen({super.key, required this.session, required this.userId});

  final Session session;
  final int userId;

  @override
  State<RolesScreen> createState() => _RolesScreenState();
}

class _RolesScreenState extends State<RolesScreen> {
  int _version = 0;
  T? _notice;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.manageRoles))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 600,
        children: [
          if (_notice != null) Notice.success(context.tr(_notice!)),
          Loader<Account>(
            key: ValueKey(_version),
            session: widget.session,
            load: () => widget.session.api.user(widget.userId),
            builder: (context, account, _) => _RoleEditor(
              session: widget.session,
              account: account,
              onChanged: () => setState(() {
                _notice = T.saved;
                _version++;
              }),
              onEditing: () {
                if (_notice != null) setState(() => _notice = null);
              },
            ),
          ),
        ],
      ),
    ),
  );
}

class _RoleEditor extends StatefulWidget {
  const _RoleEditor({
    required this.session,
    required this.account,
    required this.onChanged,
    required this.onEditing,
  });

  final Session session;
  final Account account;
  final VoidCallback onChanged;
  final VoidCallback onEditing;

  @override
  State<_RoleEditor> createState() => _RoleEditorState();
}

class _RoleEditorState extends State<_RoleEditor> {
  late bool _artisan = widget.account.isArtisan;
  late bool _driver = widget.account.isDriver;
  late Set<String> _permissions = widget.account.isAdmin
      ? {...widget.account.permissions}
      : ({...Permission.all}..remove(Permission.categories));
  bool _busy = false;
  ApiError? _error;

  Future<void> _run(Future<Object?> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    widget.onEditing();
    try {
      await action();
      if (mounted) widget.onChanged();
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() => _error = error);
      if (error.code == 'permission_denied') {
        unawaited(widget.session.refreshUser());
      }
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _confirmThen(
    T title,
    T action,
    Future<Object?> Function() run, {
    T? text,
    bool destructive = false,
  }) async {
    final yes = await confirm(
      context,
      icon: Icons.shield_outlined,
      destructive: destructive,
      title: context.tr(title),
      subject: widget.account.email,
      text: text == null ? null : context.tr(text),
      action: context.tr(action),
      keep: context.tr(T.cancel),
    );
    if (yes && mounted) await _run(run);
  }

  @override
  Widget build(BuildContext context) {
    final me = widget.session.user!;
    final account = widget.account;
    final api = widget.session.api;
    final protection = protectionReason(me, account);
    final changes = <String, Object?>{
      if (_artisan != account.isArtisan) 'is_artisan': _artisan,
      if (_driver != account.isDriver) 'is_driver': _driver,
    };
    final marketplaceRoles = account.isArtisan || account.isDriver;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        Text(account.fullName, style: Theme.of(context).textTheme.titleLarge),
        if (_error != null) Notice.error(errorText(context, _error!)),
        if (protection != null)
          Notice(context.tr(protection), icon: Icons.lock_outline)
        else ...[
          if (!account.isAdmin) ...[
            MarketRoleBoxes(
              me: me,
              artisan: _artisan,
              driver: _driver,
              onArtisan: (v) {
                widget.onEditing();
                setState(() => _artisan = v);
              },
              onDriver: (v) {
                widget.onEditing();
                setState(() => _driver = v);
              },
            ),
            Notice(context.tr(T.rolesApply)),
            BusyButton(
              label: context.tr(T.save),
              busy: _busy,
              onPressed: changes.isEmpty
                  ? null
                  : () => _run(() => api.updateUser(account.id, changes)),
            ),
          ],
          if (me.isSuperAdmin) ...[
            if (!account.isAdmin && marketplaceRoles)
              Notice(
                context.tr(T.roleConflict),
                tone: Tone.saffron,
                icon: Icons.warning_amber_outlined,
              ),
            PermissionBoxes(
              value: _permissions,
              onChanged: (v) => setState(() => _permissions = v),
            ),
            if (account.isAdmin) ...[
              BusyButton(
                label: context.tr(T.save),
                busy: _busy,
                onPressed: () => _run(
                  () => api.setAdmin(account.id, _permissions.toList()..sort()),
                ),
              ),
              OutlinedButton(
                style: OutlinedButton.styleFrom(
                  foregroundColor: Palette.danger,
                  side: const BorderSide(color: Palette.danger, width: 1.5),
                ),
                onPressed: _busy
                    ? null
                    : () => _confirmThen(
                        T.revokeQuestion,
                        T.revokeAdmin,
                        () => api.revokeAdmin(account.id),
                        text: T.revokeSub,
                        destructive: true,
                      ),
                child: Text(context.tr(T.revokeAdmin)),
              ),
            ] else
              OutlinedButton(
                onPressed: _busy || marketplaceRoles
                    ? null
                    : () => _confirmThen(
                        T.makeAdminQuestion,
                        T.makeAdmin,
                        () => api.setAdmin(
                          account.id,
                          _permissions.toList()..sort(),
                        ),
                      ),
                child: Text(context.tr(T.makeAdmin)),
              ),
          ],
        ],
      ],
    );
  }
}
