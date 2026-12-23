/// Screens for people who are not signed in.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'artisan_apply.dart';
import 'marketplace.dart';

void _open(BuildContext context, Widget screen) =>
    Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => screen));

/// Opens a sign-in or registration screen without stacking one on another.
void _switchTo(BuildContext context, Widget screen) =>
    Navigator.of(context)
        .pushReplacement(MaterialPageRoute<void>(builder: (_) => screen));

class WelcomeScreen extends StatelessWidget {
  const WelcomeScreen({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    const onDark = TextStyle(color: Palette.surface);
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(
          child: Column(
            children: [
              HeroPanel(
                children: [
                  FittedBox(
                    child: LanguagePicker(
                      value: session.language,
                      onDark: true,
                      onChanged: session.setLanguage,
                    ),
                  ),
                  if (session.notice != null)
                    Notice(context.tr(session.notice!), tone: Tone.saffron),
                  const SizedBox(height: 8),
                  const Lozenge(size: 136),
                  Text(
                    context.tr(T.brand),
                    style: styles.displaySmall?.merge(onDark),
                  ),
                  Text(
                    context.tr(T.tagline),
                    style: styles.titleLarge?.merge(onDark),
                  ),
                  Text(context.tr(T.taglineSub)),
                  const SizedBox(height: 8),
                ],
              ),
              const KilimBand(),
              PageBody(
                maxWidth: 440,
                children: [
                  CategoryGrid.compact(api: session.api),
                  FilledButton(
                    onPressed: () =>
                        _open(context, AccountTypeScreen(session: session)),
                    child: Text(context.tr(T.createAccount)),
                  ),
                  OutlinedButton(
                    onPressed: () =>
                        _open(context, LoginScreen(session: session)),
                    child: Text(context.tr(T.signIn)),
                  ),
                  TextButton.icon(
                    onPressed: () =>
                        _open(context, GuestHomeScreen(session: session)),
                    iconAlignment: IconAlignment.end,
                    icon: const Icon(Icons.arrow_forward),
                    label: Text(context.tr(T.browseGuest)),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// What a visitor without an account can see today.
class GuestHomeScreen extends StatelessWidget {
  const GuestHomeScreen({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(
        title: Text(context.tr(T.brand)),
        bottom: const KilimBand(),
        actions: [
          PopupMenuButton<AppLanguage>(
            tooltip: context.tr(T.language),
            icon: const Icon(Icons.language),
            initialValue: session.language,
            onSelected: session.setLanguage,
            itemBuilder: (context) => [
              for (final language in AppLanguage.values)
                PopupMenuItem(value: language, child: Text(language.label)),
            ],
          ),
        ],
      ),
      body: PageBody(
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(context.tr(T.asGuest), style: styles.labelMedium),
              Text(context.tr(T.guestTitle), style: styles.headlineMedium),
            ],
          ),
          MarketplaceSection(session: session),
          InfoCard(
            icon: Icons.storefront_outlined,
            tone: Tone.saffron,
            title: context.tr(T.sellTitle),
            text: context.tr(T.createFirst),
            onTap: () => _open(
              context,
              RegisterScreen(session: session, asArtisan: true),
            ),
          ),
          FilledButton(
            onPressed: () => _open(context, AccountTypeScreen(session: session)),
            child: Text(context.tr(T.createAccount)),
          ),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: 0,
        onDestinationSelected: (index) {
          if (index == 1) _open(context, LoginScreen(session: session));
        },
        destinations: [
          NavigationDestination(
            icon: const Icon(Icons.home_outlined),
            label: context.tr(T.home),
          ),
          NavigationDestination(
            icon: const Icon(Icons.person_outline),
            label: context.tr(T.signIn),
          ),
        ],
      ),
    );
  }
}

/// Disables submitting until the server's wait time has passed.
mixin _Throttle<W extends StatefulWidget> on State<W> {
  Timer? _timer;
  int waitSeconds = 0;

  bool get isWaiting => waitSeconds > 0;

  void startWait(ApiError error) {
    if (error.code != 'throttled' || error.retryAfter == null) return;
    _timer?.cancel();
    waitSeconds = error.retryAfter!;
    _timer = Timer.periodic(const Duration(seconds: 1), (timer) {
      setState(() => waitSeconds--);
      if (waitSeconds <= 0) timer.cancel();
    });
  }

  String throttleText(ApiError error) => errorText(
    context,
    error.code == 'throttled' && isWaiting
        ? ApiError(error.code, retryAfter: waitSeconds)
        : error,
  );

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }
}

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.session});

  final Session session;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> with _Throttle {
  final _form = GlobalKey<FormState>();
  final _email = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  bool _passwordSet = false; // back from setting a new one
  ApiError? _error;

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || isWaiting || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      // Success rebuilds the app on the role's home, replacing this screen.
      await widget.session.login(_email.text.trim(), _password.text);
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = error;
        startWait(error);
      });
    }
  }

  Future<void> _forgot() async {
    final email = await Navigator.of(context).push<String>(
      MaterialPageRoute(builder: (_) => ForgotPasswordScreen(session: widget.session, email: _email.text.trim())),
    );
    if (email == null || !mounted) return;
    setState(() {
      _email.text = email;
      _password.clear();
      _passwordSet = true;
      _error = null;
    });
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(),
      body: SingleChildScrollView(
        child: Column(
          children: [
            HeroPanel(
              children: [
                const Lozenge(size: 72),
                Text(
                  context.tr(T.welcomeBack),
                  style: styles.headlineMedium?.copyWith(
                    color: Palette.surface,
                  ),
                ),
                Text(context.tr(T.signInSub)),
              ],
            ),
            const KilimBand(),
            Form(
              key: _form,
              child: AutofillGroup(
                child: PageBody(
                  maxWidth: 440,
                  children: [
                    if (_passwordSet) Notice.success(context.tr(T.resetDone)),
                    if (_error != null) Notice.error(throttleText(_error!)),
                    AppField(
                      label: context.tr(T.email),
                      controller: _email,
                      icon: Icons.mail_outline,
                      latin: true,
                      keyboard: TextInputType.emailAddress,
                      autofill: const [AutofillHints.email],
                      validator: (v) => validateEmail(context, v),
                    ),
                    AppField(
                      label: context.tr(T.password),
                      controller: _password,
                      icon: Icons.lock_outline,
                      latin: true,
                      secret: true,
                      autofill: const [AutofillHints.password],
                      validator: (v) =>
                          (v ?? '').isEmpty ? context.tr(T.required) : null,
                      onSubmitted: _submit,
                    ),
                    BusyButton(
                      label: context.tr(T.signIn),
                      busy: _busy,
                      onPressed: isWaiting ? null : _submit,
                    ),
                    TextButton(onPressed: _busy ? null : _forgot, child: Text(context.tr(T.forgotPassword))),
                    TextButton(
                      onPressed: () => _switchTo(
                        context,
                        AccountTypeScreen(session: widget.session),
                      ),
                      child: Text(context.tr(T.noAccount)),
                    ),
                    TextButton(
                      onPressed: () => _switchTo(
                        context,
                        GuestHomeScreen(session: widget.session),
                      ),
                      child: Text(context.tr(T.browseGuest)),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// A forgotten password, and the first password of an account made by an Admin or recovered by the owner: ask for a
/// code, then use it. The server answers the same for every address, so this never says that a code was sent.
class ForgotPasswordScreen extends StatefulWidget {
  const ForgotPasswordScreen({super.key, required this.session, this.email = ''});

  final Session session;
  final String email;

  @override
  State<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends State<ForgotPasswordScreen> with _Throttle {
  final _form = GlobalKey<FormState>();
  late final _email = TextEditingController(text: widget.email);
  final _code = TextEditingController();
  final _password = TextEditingController();
  final _again = TextEditingController();
  PendingReset? _pending;
  bool _asking = true; // the first step, also when asking again while a code is still usable
  bool _loading = true;
  bool _busy = false;
  bool _unconfirmed = false; // a reset got no answer: the new password may already work
  ApiError? _error;

  @override
  void initState() {
    super.initState();
    widget.session.pendingReset().then((pending) {
      if (!mounted) return;
      setState(() {
        _pending = pending;
        if (pending != null) _email.text = pending.email;
        _asking = pending == null;
        _loading = false;
      });
    });
  }

  @override
  void dispose() {
    for (final c in [_email, _code, _password, _again]) {
      c.dispose();
    }
    super.dispose();
  }

  /// Changing step leaves the other step's complaint and wait behind: the server holds its own limits.
  void _step(bool asking) => setState(() {
    _asking = asking;
    _error = null;
    _timer?.cancel();
    waitSeconds = 0;
  });

  Future<void> _run(Future<void> Function() send, void Function(ApiError) failed) async {
    if (_busy || isWaiting || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await send();
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error;
        failed(error);
        startWait(error);
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _ask() => _run(() async {
    final pending = await widget.session.askReset(_email.text.trim().toLowerCase());
    if (!mounted) return;
    setState(() {
      _pending = pending;
      _asking = false;
      _unconfirmed = false;
      _code.clear();
    });
  }, (_) {});

  Future<void> _reset() => _run(() async {
    final pending = _pending!;
    await widget.session.finishReset(pending.request, CodeField.digits(_code.text), _password.text);
    if (mounted) Navigator.of(context).pop(pending.email);
  }, (error) {
    if (!error.refused) _unconfirmed = true; // never sent again by itself
  });

  String _message(ApiError error) {
    if (error.refused) return throttleText(error);
    return context.tr(T.resetAskAgain);
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: Scaffold(
      appBar: AppBar(title: Text(context.tr(T.forgotPassword)), bottom: const KilimBand()),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : Form(
              key: _form,
              child: AutofillGroup(child: PageBody(maxWidth: 440, children: _asking ? _askFields() : _codeFields())),
            ),
    ),
  );

  List<Widget> _askFields() => [
    Text(context.tr(T.resetExplain)),
    if (_error case final error?) Notice.error(_message(error)),
    AppField(
      key: const ValueKey('reset-email'),
      label: context.tr(T.email),
      controller: _email,
      icon: Icons.mail_outline,
      latin: true,
      keyboard: TextInputType.emailAddress,
      autofill: const [AutofillHints.email],
      validator: (v) => validateEmail(context, v),
      errorText: fieldError(context, _error, 'email'),
      onSubmitted: _ask,
    ),
    BusyButton(label: context.tr(T.resetSendCode), busy: _busy, onPressed: isWaiting ? null : _ask),
    if (_pending != null) TextButton(onPressed: _busy ? null : () => _step(false), child: Text(context.tr(T.resetHaveCode))),
  ];

  List<Widget> _codeFields() => [
    Notice(context.tr(T.resetMaybeSent, _pending!.email)),
    if (_unconfirmed) Notice.error(context.tr(T.resetUnconfirmed)),
    if (_error case final error? when error.refused) Notice.error(throttleText(error)),
    CodeField(key: const ValueKey('reset-code'), controller: _code, errorText: fieldError(context, _error, 'code')),
    AppField(
      label: context.tr(T.accNewPassword),
      controller: _password,
      icon: Icons.lock_reset,
      latin: true,
      secret: true,
      autofill: const [AutofillHints.newPassword],
      helper: context.tr(T.passwordHelp),
      validator: (v) => validateNewPassword(context, v),
      errorText: fieldError(context, _error, 'new_password'),
    ),
    AppField(
      label: context.tr(T.accRepeatPassword),
      controller: _again,
      icon: Icons.lock_reset,
      latin: true,
      secret: true,
      autofill: const [AutofillHints.newPassword],
      validator: (v) => validateRequired(context, v) ?? (v == _password.text ? null : context.tr(T.accMismatch)),
    ),
    BusyButton(label: context.tr(T.resetSubmit), busy: _busy, onPressed: isWaiting ? null : _reset),
    TextButton(onPressed: _busy ? null : () => _step(true), child: Text(context.tr(T.resetNewCode))),
  ];
}

class RegisterScreen extends StatefulWidget {
  const RegisterScreen({
    super.key,
    required this.session,
    this.asArtisan = false,
  });

  final Session session;

  /// Continue to the Artisan application after signing up. The account itself
  /// is always a Customer.
  final bool asArtisan;

  @override
  State<RegisterScreen> createState() => _RegisterScreenState();
}

class _RegisterScreenState extends State<RegisterScreen> with _Throttle {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _email = TextEditingController();
  final _phone = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  ApiError? _error;

  @override
  void dispose() {
    for (final c in [_name, _email, _phone, _password]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || isWaiting || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    widget.session.applyAfterSignIn = widget.asArtisan;
    try {
      await widget.session.register(
        fullName: _name.text.trim(),
        email: _email.text.trim(),
        phone: _phone.text.trim(),
        password: _password.text,
      );
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = error;
        startWait(error);
      });
    }
  }

  /// Editing a field clears the server's complaint about the old value.
  void _edited(String field) {
    final error = _error;
    if (error == null || !error.fieldCodes.containsKey(field)) return;
    setState(() {
      _error = ApiError(
        error.code,
        status: error.status,
        fieldCodes: {...error.fieldCodes}..remove(field),
      );
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: Text(context.tr(T.createAccount)),
      bottom: const KilimBand(),
    ),
    body: Form(
      key: _form,
      child: AutofillGroup(
        child: PageBody(
          maxWidth: 440,
          children: [
            Text(context.tr(T.joinSub)),
            if (_error != null) Notice.error(throttleText(_error!)),
            AppField(
              label: context.tr(T.fullName),
              controller: _name,
              icon: Icons.person_outline,
              autofill: const [AutofillHints.name],
              validator: (v) => validateRequired(context, v),
              errorText: fieldError(context, _error, 'full_name'),
              onChanged: (_) => _edited('full_name'),
            ),
            AppField(
              label: context.tr(T.email),
              controller: _email,
              icon: Icons.mail_outline,
              latin: true,
              hint: 'name@example.com',
              keyboard: TextInputType.emailAddress,
              autofill: const [AutofillHints.email],
              validator: (v) => validateEmail(context, v),
              errorText: fieldError(context, _error, 'email'),
              onChanged: (_) => _edited('email'),
            ),
            AppField(
              label: context.tr(T.phone),
              controller: _phone,
              icon: Icons.phone_android,
              latin: true,
              hint: phoneExample,
              helper: context.tr(T.phonePrivate),
              keyboard: TextInputType.phone,
              autofill: const [AutofillHints.telephoneNumber],
              validator: (v) => validatePhone(context, v),
              errorText: fieldError(context, _error, 'phone_number'),
              onChanged: (_) => _edited('phone_number'),
            ),
            AppField(
              label: context.tr(T.password),
              controller: _password,
              icon: Icons.lock_outline,
              latin: true,
              secret: true,
              helper: context.tr(T.passwordHelp),
              autofill: const [AutofillHints.newPassword],
              validator: (v) => validateNewPassword(context, v),
              errorText: fieldError(context, _error, 'password'),
              onChanged: (_) => _edited('password'),
            ),
            Text(
              context.tr(T.language),
              style: Theme.of(context).textTheme.labelLarge,
            ),
            LanguagePicker(
              value: widget.session.language,
              onChanged: widget.session.setLanguage,
            ),
            BusyButton(
              label: context.tr(T.createAccount),
              busy: _busy,
              onPressed: isWaiting ? null : _submit,
            ),
            TextButton(
              onPressed: () =>
                  _switchTo(context, LoginScreen(session: widget.session)),
              child: Text(context.tr(T.signIn)),
            ),
          ],
        ),
      ),
    ),
  );
}
