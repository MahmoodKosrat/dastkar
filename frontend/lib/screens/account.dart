/// What people change about their own account: their details, their password, signing out elsewhere (Phase A.3) and
/// their signed-in devices (Phase A.5b). The server decides who may; these screens only leave out what it would refuse.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'reviews.dart' show PagedList;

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

/// The emailed code and the current password. The code can be entered without asking for one again, so an app the
/// phone closed while the person read the email is not a dead end.
class VerifyEmailScreen extends StatefulWidget {
  const VerifyEmailScreen({super.key, required this.session});

  final Session session;

  @override
  State<VerifyEmailScreen> createState() => _VerifyEmailScreenState();
}

class _VerifyEmailScreenState extends State<VerifyEmailScreen> {
  final _code = TextEditingController();
  final _password = TextEditingController();

  @override
  void dispose() {
    _code.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<bool> _save() async {
    final session = widget.session;
    try {
      await session.verifyEmail(CodeField.digits(_code.text), _password.text);
    } on ApiError catch (error) {
      // It may be done already, or by this request whose answer was lost: the profile says.
      final done = error.fieldCodes['non_field_errors']?.contains('already_verified') ?? false;
      if (!error.refused || done || error.code == 'recovery_required') {
        await session.refreshUser();
        if (session.user?.emailStatus == 'verified') return true;
      }
      rethrow;
    } finally {
      if (mounted) _password.clear();
    }
    return true;
  }

  @override
  Widget build(BuildContext context) => _AccountForm(
    session: widget.session,
    title: T.verifyEmail,
    action: T.verifyEmail,
    done: T.verifyDone,
    save: _save,
    fields: (context, error) => [
      Notice(context.tr(T.verifyExplain)),
      _SendCode(session: widget.session),
      CodeField(controller: _code, errorText: fieldError(context, error, 'code')),
      _CurrentPassword(controller: _password, error: error),
    ],
  );
}

/// Asks for a verification code. Apart from the form, so that a limit here does not stop a code already received.
class _SendCode extends StatefulWidget {
  const _SendCode({required this.session});

  final Session session;

  @override
  State<_SendCode> createState() => _SendCodeState();
}

class _SendCodeState extends State<_SendCode> {
  bool _busy = false;
  bool _asked = false;
  ApiError? _error;

  Future<void> _send() async {
    setState(() {
      _busy = true;
      _asked = false;
      _error = null;
    });
    try {
      await widget.session.api.sendEmailCode();
      if (mounted) setState(() => _asked = true);
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
      // Verified meanwhile, or not to be: the profile catches up.
      if (error.refused && error.status != 429) await widget.session.refreshUser();
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    spacing: 10,
    children: [
      OutlinedButton(onPressed: _busy ? null : _send, child: Text(context.tr(T.resetSendCode))),
      if (_asked) Notice(context.tr(T.verifyMaybeSent, widget.session.user?.email)),
      if (_error case final error?) Notice.error(errorText(context, error)),
    ],
  );
}

/// Objecting to a recovery of one's own account: a deliberate act, with the password.
class DisputeRecoveryScreen extends StatefulWidget {
  const DisputeRecoveryScreen({super.key, required this.session});

  /// The route's name: the recovery warning offers no objection over this screen.
  static const route = 'recovery-dispute';

  final Session session;

  @override
  State<DisputeRecoveryScreen> createState() => _DisputeRecoveryScreenState();
}

class _DisputeRecoveryScreenState extends State<DisputeRecoveryScreen> {
  final _current = TextEditingController();

  @override
  void dispose() {
    _current.dispose();
    super.dispose();
  }

  Future<bool> _save() async {
    final messenger = ScaffoldMessenger.of(context);
    final none = context.tr(T.recoveryNone);
    try {
      final found = await widget.session.disputeRecovery(_current.text);
      if (!found) messenger.showSnackBar(SnackBar(content: Text(none)));
      return found;
    } finally {
      if (mounted) _current.clear();
    }
  }

  @override
  Widget build(BuildContext context) => _AccountForm(
    session: widget.session,
    title: T.recoveryObject,
    action: T.recoveryObject,
    done: T.recoveryObjected,
    save: _save,
    fields: (context, error) => [
      Notice(context.tr(T.recoveryExplain)),
      _CurrentPassword(controller: _current, error: error),
    ],
  );
}

/// The account's own sign-ins (Phase A.5b). Which one is in use is the server's answer, never guessed. The Super Admin
/// may look: the server refuses to end one for them.
class DevicesScreen extends StatefulWidget {
  const DevicesScreen({super.key, required this.session});

  final Session session;

  @override
  State<DevicesScreen> createState() => _DevicesScreenState();
}

class _DevicesScreenState extends State<DevicesScreen> {
  int _round = 0; // a new list after every visit to the sign-out page

  Future<void> _end(DeviceSession target) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => EndSessionScreen(session: widget.session, target: target)),
    );
    if (mounted) setState(() => _round++); // what happened there is the server's to say
  }

  @override
  Widget build(BuildContext context) {
    final mayEnd = !(widget.session.user?.isSuperAdmin ?? true);
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.sessTitle))),
      body: SafeArea(
        top: false,
        child: PagedList<DeviceSession>(
          key: ValueKey(_round),
          session: widget.session,
          load: (page) => widget.session.api.sessions(page: page),
          id: (device) => device.ref,
          empty: (context) => const SizedBox.shrink(), // never: the one in use is always there
          header: (context) => [
            Notice(context.tr(T.sessNote)),
            if (mayEnd) Text(context.tr(T.sessAdvice), style: Theme.of(context).textTheme.bodySmall),
          ],
          item: (context, device) => _DeviceCard(
            device,
            onEnd: mayEnd && !device.current ? () => _end(device) : null,
          ),
        ),
      ),
    );
  }
}

class _DeviceCard extends StatelessWidget {
  const _DeviceCard(this.device, {this.onEnd});

  final DeviceSession device;
  final VoidCallback? onEnd;

  @override
  Widget build(BuildContext context) {
    final (icon, name) = switch (device.platform) {
      'android' => (Icons.android, T.sessAndroid),
      'ios' => (Icons.phone_iphone, T.sessIos),
      'web' => (Icons.language, T.sessWeb),
      _ => (Icons.devices_other, T.sessUnknown),
    };
    return Section(
      children: [
        Row(
          spacing: 12,
          children: [
            Icon(icon),
            Expanded(child: Text(context.tr(name), style: Theme.of(context).textTheme.titleMedium)),
          ],
        ),
        if (device.current)
          Align(alignment: AlignmentDirectional.centerStart, child: Tag(context.tr(T.sessThis), tone: Tone.saffron)),
        Text(context.tr(T.sessSignedIn, formatDateTime(device.signedInAt))),
        Text(context.tr(T.sessUsed, formatDateTime(device.lastUsedAt))),
        if (onEnd != null) OutlinedButton(onPressed: onEnd, child: Text(context.tr(T.sessEnd))),
      ],
    );
  }
}

/// Ends one other sign-in, with the password. The answer may be lost: nothing is sent again by itself, and the list is
/// read again on the way back.
class EndSessionScreen extends StatefulWidget {
  const EndSessionScreen({super.key, required this.session, required this.target});

  final Session session;
  final DeviceSession target;

  @override
  State<EndSessionScreen> createState() => _EndSessionScreenState();
}

class _EndSessionScreenState extends State<EndSessionScreen> {
  final _current = TextEditingController();

  @override
  void dispose() {
    _current.dispose();
    super.dispose();
  }

  Future<bool> _save() async {
    final messenger = ScaffoldMessenger.of(context);
    final gone = context.tr(T.sessGone);
    try {
      await widget.session.api.endSession(widget.target.ref, _current.text);
    } on ApiError catch (error) {
      // Ended meanwhile, perhaps by a request whose answer was lost: that is what was asked for.
      if (error.code == 'not_found') {
        messenger.showSnackBar(SnackBar(content: Text(gone)));
        return false;
      }
      // The one in use is ended with Log out. No button offers it, so the list was out of date.
      if (error.fieldCodes['non_field_errors']?.contains('current_session') ?? false) return false;
      rethrow;
    } finally {
      if (mounted) _current.clear();
    }
    return true;
  }

  @override
  Widget build(BuildContext context) => _AccountForm(
    session: widget.session,
    title: T.sessEndTitle,
    action: T.sessEnd,
    done: T.sessEnded,
    save: _save,
    fields: (context, error) => [
      _DeviceCard(widget.target),
      Notice(context.tr(T.sessEndExplain)),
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
    final messenger = ScaffoldMessenger.of(context);
    final done = context.tr(widget.done);
    try {
      final sent = await widget.save();
      if (!mounted) return; // the session ended, and every screen with it
      closePage(context);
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
