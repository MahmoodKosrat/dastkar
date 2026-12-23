/// Creating an account (user or admin) and editing an existing one.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'roles.dart';

class UserFormScreen extends StatefulWidget {
  const UserFormScreen({
    super.key,
    required this.session,
    this.existing,
    this.asAdmin = false,
  });

  final Session session;

  /// The account being edited; null to create one.
  final Account? existing;

  /// Create an admin instead of an ordinary account (Super Admin only).
  final bool asAdmin;

  @override
  State<UserFormScreen> createState() => _UserFormScreenState();
}

class _UserFormScreenState extends State<UserFormScreen> {
  final _form = GlobalKey<FormState>();
  late final _name = TextEditingController(text: widget.existing?.fullName);
  late final _email = TextEditingController(text: widget.existing?.email);
  late final _phone = TextEditingController(text: widget.existing?.phoneNumber);
  final _password = TextEditingController();
  late String _language =
      widget.existing?.language ?? widget.session.language.code;
  bool _artisan = false;
  bool _driver = false;
  // Category access is never pre-ticked: the Super Admin grants it deliberately.
  Set<String> _permissions = {...Permission.all}..remove(Permission.categories);
  bool _busy = false;
  ApiError? _error;

  bool get _editing => widget.existing != null;

  @override
  void dispose() {
    for (final c in [_name, _email, _phone, _password]) {
      c.dispose();
    }
    super.dispose();
  }

  /// Only what changed is sent, so unchanged fields need no extra permission.
  Map<String, Object?> _changes(Account old) => {
    if (_name.text.trim() != old.fullName) 'full_name': _name.text.trim(),
    if (_email.text.trim().toLowerCase() != old.email)
      'email': _email.text.trim(),
    if (_phone.text.trim() != old.phoneNumber)
      'phone_number': _phone.text.trim(),
    if (_language != old.language) 'preferred_language': _language,
  };

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = widget.session.api;
    final navigator = Navigator.of(context);
    try {
      final Account result;
      final old = widget.existing;
      if (old != null) {
        final changes = _changes(old);
        if (changes.isEmpty) return navigator.pop();
        result = await api.updateUser(old.id, changes);
      } else {
        final fields = <String, Object?>{
          'full_name': _name.text.trim(),
          'email': _email.text.trim(),
          'phone_number': _phone.text.trim(),
          'preferred_language': _language,
        };
        // An ordinary account gets no password from an Admin: its holder chooses one by proving the address is theirs.
        result = widget.asAdmin
            ? await api.createAdmin({
                ...fields,
                'password': _password.text,
                'permissions': _permissions.toList()..sort(),
              })
            : await api.createUser({
                ...fields,
                if (_artisan) 'is_artisan': true,
                if (_driver) 'is_driver': true,
              });
      }
      if (mounted) navigator.pop(result);
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = error;
      });
      if (error.code == 'permission_denied') {
        unawaited(widget.session.refreshUser());
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final me = widget.session.user!;
    final title = _editing
        ? T.editUser
        : widget.asAdmin
        ? T.createAdmin
        : T.createUser;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(title))),
      body: SafeArea(
        top: false,
        child: Form(
          key: _form,
          child: PageBody(
            maxWidth: 600,
            children: [
              if (_error != null) Notice.error(errorText(context, _error!)),
              AppField(
                label: context.tr(T.fullName),
                controller: _name,
                icon: Icons.person_outline,
                validator: (v) => validateRequired(context, v),
                errorText: fieldError(context, _error, 'full_name'),
              ),
              AppField(
                label: context.tr(T.email),
                controller: _email,
                icon: Icons.mail_outline,
                latin: true,
                keyboard: TextInputType.emailAddress,
                validator: (v) => validateEmail(context, v),
                errorText: fieldError(context, _error, 'email'),
              ),
              AppField(
                label: context.tr(T.phone),
                controller: _phone,
                icon: Icons.phone_android,
                latin: true,
                hint: phoneExample,
                keyboard: TextInputType.phone,
                validator: (v) => validatePhone(context, v),
                errorText: fieldError(context, _error, 'phone_number'),
              ),
              Text(
                context.tr(T.preferredLanguage),
                style: Theme.of(context).textTheme.labelLarge,
              ),
              LanguagePicker(
                value: AppLanguage.fromCode(_language),
                onChanged: (v) => setState(() => _language = v.code),
              ),
              if (_editing)
                Notice(context.tr(T.noPasswordEdit))
              else if (widget.asAdmin) ...[
                AppField(
                  label: context.tr(T.initialPassword),
                  controller: _password,
                  icon: Icons.lock_outline,
                  latin: true,
                  secret: true,
                  helper: context.tr(T.passwordHelp),
                  validator: (v) => validateNewPassword(context, v),
                  errorText: fieldError(context, _error, 'password'),
                ),
                Text(
                  context.tr(T.passwordHandover),
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                PermissionBoxes(
                  value: _permissions,
                  onChanged: (v) => setState(() => _permissions = v),
                ),
              ] else ...[
                Notice(context.tr(T.inviteExplain)),
                MarketRoleBoxes(
                  me: me,
                  artisan: _artisan,
                  driver: _driver,
                  onArtisan: (v) => setState(() => _artisan = v),
                  onDriver: (v) => setState(() => _driver = v),
                ),
              ],
              BusyButton(
                label: context.tr(_editing ? T.save : title),
                busy: _busy,
                onPressed: _submit,
              ),
              TextButton(
                onPressed: () => Navigator.of(context).pop(),
                child: Text(context.tr(T.cancel)),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
