/// What people change about their own account: their details, their password, and signing out elsewhere
/// (Phase A.3). The server decides who may; these screens only leave out what it would refuse.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../session.dart';
import '../widgets.dart';

class EditDetailsScreen extends StatefulWidget {
  const EditDetailsScreen({super.key, required this.session});

  final Session session;

  @override
  State<EditDetailsScreen> createState() => _EditDetailsScreenState();
}

class _EditDetailsScreenState extends State<EditDetailsScreen> {
  late final _user = widget.session.user!;
  late final _name = TextEditingController(text: _user.fullName);
  late final _email = TextEditingController(text: _user.email);
  late final _phone = TextEditingController(text: _user.phoneNumber);
  final _password = TextEditingController();

  @override
  void dispose() {
    for (final controller in [_name, _email, _phone, _password]) {
      controller.dispose();
    }
    super.dispose();
  }

  /// Only what changed is sent: an email or phone, even unchanged, counts against the limit on password checks.
  Map<String, Object?> get _changes => {
    if (_name.text.trim() != _user.fullName) 'full_name': _name.text.trim(),
    if (_email.text.trim().toLowerCase() != _user.email) 'email': _email.text.trim(),
    if (_phone.text.trim() != _user.phoneNumber) 'phone_number': _phone.text.trim(),
  };

  bool get _sensitive => _changes.keys.any(const {'email', 'phone_number'}.contains);

  Future<bool> _save() async {
    final changes = _changes;
    if (changes.isEmpty) return false;
    try {
      await widget.session.updateProfile({...changes, if (_sensitive) 'current_password': _password.text});
    } finally {
      if (mounted) _password.clear(); // a secret does not stay on screen once sent
    }
    return true;
  }

  @override
  Widget build(BuildContext context) => _AccountForm(
    session: widget.session,
    title: T.accEdit,
    action: T.save,
    done: T.saved,
    save: _save,
    fields: (context, error) => [
      AppField(
        label: context.tr(T.fullName),
        controller: _name,
        icon: Icons.person_outline,
        autofill: const [AutofillHints.name],
        validator: (v) => validateRequired(context, v),
        errorText: fieldError(context, error, 'full_name'),
      ),
      Text(context.tr(T.accPastOrders), style: Theme.of(context).textTheme.bodySmall),
      AppField(
        label: context.tr(T.email),
        controller: _email,
        icon: Icons.mail_outline,
        latin: true,
        keyboard: TextInputType.emailAddress,
        autofill: const [AutofillHints.email],
        onChanged: (_) => setState(() {}),
        validator: (v) => validateEmail(context, v),
        errorText: fieldError(context, error, 'email'),
      ),
      AppField(
        label: context.tr(T.phone),
        controller: _phone,
        icon: Icons.phone_android,
        latin: true,
        hint: phoneExample,
        keyboard: TextInputType.phone,
        onChanged: (_) => setState(() {}),
        validator: (v) => validatePhone(context, v),
        errorText: fieldError(context, error, 'phone_number'),
      ),
      if (_sensitive)
        _CurrentPassword(controller: _password, error: error, helper: context.tr(T.accCurrentForDetails)),
    ],
  );
}

class ChangePasswordScreen extends StatefulWidget {
  const ChangePasswordScreen({super.key, required this.session});

  final Session session;

  @override
  State<ChangePasswordScreen> createState() => _ChangePasswordScreenState();
}

class _ChangePasswordScreenState extends State<ChangePasswordScreen> {
  final _current = TextEditingController();
  final _next = TextEditingController();
  final _again = TextEditingController();

  @override
  void dispose() {
    for (final controller in [_current, _next, _again]) {
      controller.dispose();
    }
    super.dispose();
  }

  Future<bool> _save() async {
    try {
      await widget.session.changePassword(_current.text, _next.text);
    } finally {
      if (mounted) {
        for (final controller in [_current, _next, _again]) {
          controller.clear();
        }
      }
    }
    return true;
  }

  @override
  Widget build(BuildContext context) => _AccountForm(
    session: widget.session,
    title: T.accPassword,
    action: T.accPassword,
    done: T.accPasswordChanged,
    save: _save,
    fields: (context, error) => [
      Notice(context.tr(T.accPasswordExplain)),
      _CurrentPassword(controller: _current, error: error),
      AppField(
        label: context.tr(T.accNewPassword),
        controller: _next,
        icon: Icons.lock_reset,
        latin: true,
        secret: true,
        autofill: const [AutofillHints.newPassword],
        helper: context.tr(T.passwordHelp),
        validator: (v) =>
            validateNewPassword(context, v) ?? (v == _current.text ? context.tr(T.accSamePassword) : null),
        errorText: fieldError(context, error, 'new_password'),
      ),
      AppField(
        label: context.tr(T.accRepeatPassword),
        controller: _again,
        icon: Icons.lock_reset,
        latin: true,
        secret: true,
        autofill: const [AutofillHints.newPassword],
        validator: (v) => validateRequired(context, v) ?? (v == _next.text ? null : context.tr(T.accMismatch)),
      ),
    ],
  );
}

class SignOutOthersScreen extends StatefulWidget {
  const SignOutOthersScreen({super.key, required this.session});

  final Session session;

  @override
  State<SignOutOthersScreen> createState() => _SignOutOthersScreenState();
}

class _SignOutOthersScreenState extends State<SignOutOthersScreen> {
  final _current = TextEditingController();

  @override
  void dispose() {
    _current.dispose();
    super.dispose();
  }

  Future<bool> _save() async {
    try {
      await widget.session.signOutOthers(_current.text);
    } finally {
      if (mounted) _current.clear();
    }
    return true;
  }

  @override
  Widget build(BuildContext context) => _AccountForm(
    session: widget.session,
    title: T.accSignOutOthers,
    action: T.accSignOutOthers,
    done: T.accOthersDone,
    save: _save,
    fields: (context, error) => [
      Notice(context.tr(T.accOthersExplain)),
      _CurrentPassword(controller: _current, error: error),
    ],
  );
}

class _CurrentPassword extends StatelessWidget {
  const _CurrentPassword({required this.controller, this.error, this.helper});

  final TextEditingController controller;
  final ApiError? error;
  final String? helper;

  @override
  Widget build(BuildContext context) => AppField(
    label: context.tr(T.accCurrentPassword),
    controller: controller,
    icon: Icons.lock_outline,
    latin: true,
    secret: true,
    autofill: const [AutofillHints.password],
    helper: helper,
    // Not trimmed: spaces are part of a password.
    validator: (v) => (v ?? '').isEmpty ? context.tr(T.required) : null,
    errorText: fieldError(context, error, 'current_password'),
  );
}

/// One form for the three: it shows that it is saving, refuses a second press and leaving meanwhile, and says what
/// went wrong.
class _AccountForm extends StatefulWidget {
  const _AccountForm({
    required this.session,
    required this.title,
    required this.action,
    required this.done,
    required this.save,
    required this.fields,
  });

  final Session session;
  final T title, action, done;

  /// False: nothing had changed, so nothing was sent.
  final Future<bool> Function() save;
  final List<Widget> Function(BuildContext context, ApiError? error) fields;

  @override
  State<_AccountForm> createState() => _AccountFormState();
}

class _AccountFormState extends State<_AccountForm> {
  final _form = GlobalKey<FormState>();
  bool _busy = false;
  ApiError? _error;

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final navigator = Navigator.of(context);
    final messenger = ScaffoldMessenger.of(context);
    final done = context.tr(widget.done);
    try {
      final sent = await widget.save();
      if (!mounted) return; // the session ended, and every screen with it
      navigator.pop();
      if (sent) messenger.showSnackBar(SnackBar(content: Text(done)));
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = error;
      });
      if (error.code == 'permission_denied') unawaited(widget.session.refreshUser());
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: Scaffold(
      appBar: AppBar(title: Text(context.tr(widget.title))),
      body: SafeArea(
        top: false,
        child: Form(
          key: _form,
          child: PageBody(
            maxWidth: 600,
            children: [
              if (_error case final error?)
                Notice.error(error.refused ? errorText(context, error) : context.tr(T.accUnconfirmed)),
              ...widget.fields(context, _error),
              BusyButton(label: context.tr(widget.action), busy: _busy, onPressed: _submit),
              TextButton(
                onPressed: _busy ? null : () => Navigator.of(context).pop(),
                child: Text(context.tr(T.cancel)),
              ),
            ],
          ),
        ),
      ),
    ),
  );
}
