/// Becoming an Artisan: account type, the application wizard and its status.
library;

import 'dart:async';
import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../picker.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'custom_requests.dart' show CustomRequestsScreen;
import 'shop_custom.dart' show ShopCustomRequestsScreen;
import 'orders.dart';
import 'entry.dart';
import 'specialties.dart';

T statusLabel(String status) => switch (status) {
  'pending' => T.statusPending,
  'changes_requested' => T.statusChanges,
  'approved' => T.statusApproved,
  'rejected' => T.statusRejected,
  'withdrawn' => T.statusWithdrawn,
  _ => T.statusDraft,
};

Tone statusTone(String status) => switch (status) {
  'approved' => Tone.success,
  'rejected' => Tone.danger,
  'changes_requested' => Tone.saffron,
  'pending' => Tone.teal,
  _ => Tone.neutral,
};

class ApplicationStatusTag extends StatelessWidget {
  const ApplicationStatusTag(this.status, {super.key});

  final String status;

  @override
  Widget build(BuildContext context) =>
      Tag(context.tr(statusLabel(status)), tone: statusTone(status));
}

/// What the history entry says, in words.
T actionLabel(String action) => switch (action) {
  'submitted' => T.actionSubmitted,
  'resubmitted' => T.actionResubmitted,
  'approved' => T.actionApproved,
  'rejected' => T.actionRejected,
  'changes_requested' => T.actionChanges,
  'withdrawn' => T.actionWithdrawn,
  _ => T.actionNote,
};

// --- Account type -----------------------------------------------------------------

/// Customer or Artisan, before the sign-up form. Both create a Customer account.
class AccountTypeScreen extends StatelessWidget {
  const AccountTypeScreen({super.key, required this.session});

  final Session session;

  void _go(BuildContext context, {required bool artisan}) =>
      Navigator.of(context).push<void>(
        MaterialPageRoute(
          builder: (_) => RegisterScreen(session: session, asArtisan: artisan),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    Widget card(IconData icon, Tone tone, T title, T text, bool artisan) =>
        Card(
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: () => _go(context, artisan: artisan),
            child: Padding(
              padding: const EdgeInsets.all(18),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 10,
                children: [
                  Align(
                    alignment: AlignmentDirectional.centerStart,
                    child: Medal(icon, tone: tone),
                  ),
                  Text(context.tr(title), style: styles.titleLarge),
                  Text(context.tr(text)),
                  FilledButton(
                    onPressed: () => _go(context, artisan: artisan),
                    child: Text(context.tr(title)),
                  ),
                ],
              ),
            ),
          ),
        );
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.createAccount))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 520,
          children: [
            Text(context.tr(T.accountTypeTitle), style: styles.headlineSmall),
            Text(context.tr(T.accountTypeSub)),
            card(
              Icons.shopping_bag_outlined,
              Tone.teal,
              T.customer,
              T.customerCardSub,
              false,
            ),
            card(
              Icons.storefront_outlined,
              Tone.saffron,
              T.artisan,
              T.artisanCardSub,
              true,
            ),
            Text(context.tr(T.accountThenApply), style: styles.bodySmall),
          ],
        ),
      ),
    );
  }
}

// --- The wizard ---------------------------------------------------------------------

const _steps = [
  T.stepPersonal,
  T.stepBusiness,
  T.stepSpecialties,
  T.stepLocation,
  T.stepReview,
];

class ArtisanWizard extends StatefulWidget {
  const ArtisanWizard({super.key, required this.session, this.copyFrom});

  final Session session;

  /// An earlier application whose business details pre-fill a new draft.
  final int? copyFrom;

  @override
  State<ArtisanWizard> createState() => _ArtisanWizardState();
}

class _ArtisanWizardState extends State<ArtisanWizard> {
  final _form = GlobalKey<FormState>();
  ArtisanApplication? _app;
  ApiError? _loadError;
  ApiError? _error;
  int _step = 0;
  bool _busy = false;
  bool _termsOk = false;
  bool _phoneOk = false;
  bool _consentMissing = false;
  bool _saveFailed = false;

  /// What the server holds for each step, to tell when something is unsaved.
  final _saved = <int, String>{};
  String _place = '';
  Set<int> _specialties = {};
  T? _notice;

  final _name = TextEditingController();
  final _about = TextEditingController();
  final _years = TextEditingController();
  final _city = TextEditingController();
  final _district = TextEditingController();
  final _address = TextEditingController();
  final _phone = TextEditingController();
  final _social = {
    for (final k in ['instagram', 'facebook', 'tiktok', 'website'])
      k: TextEditingController(),
  };
  bool _delivery = false;
  bool _pickup = false;
  bool _custom = false;

  ApiClient get _api => widget.session.api;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final c in [
      _name, _about, _years, _city, _district, _address, _phone,
      ..._social.values,
    ]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loadError = null);
    try {
      final app = await _api.startApplication(copyFrom: widget.copyFrom);
      if (!mounted) return;
      setState(() {
        _app = app;
        _name.text = app.businessName;
        _about.text = app.description;
        _years.text = app.yearsExperience?.toString() ?? '';
        _city.text = app.city.isEmpty ? 'Erbil' : app.city; // a start, editable
        _district.text = app.district;
        _address.text = app.address;
        _phone.text = app.publicPhone;
        for (final e in _social.entries) {
          e.value.text = app.social[e.key] ?? '';
        }
        _place = app.operatesFrom;
        _specialties = {for (final s in app.specialties) s.subcategory};
        _delivery = app.delivery;
        _pickup = app.pickup;
        _custom = app.custom;
        _termsOk = app.termsAccepted;
        _phoneOk = app.phoneConsent;
      });
      for (var s = 1; s <= 4; s++) {
        _saved[s] = _snapshot(s);
      }
    } on ApiError catch (error) {
      if (mounted) setState(() => _loadError = error);
    }
  }

  String _snapshot(int step) => jsonEncode(_fields(step));

  /// Something typed or chosen that the server has not got yet.
  bool get _dirty =>
      _app != null && [for (var s = 1; s <= 4; s++) s].any((s) => _saved[s] != _snapshot(s));

  Map<String, Object?> _fields(int step) => switch (step) {
    1 => {
      'business_name': _name.text.trim(),
      'description': _about.text.trim(),
      'years_experience': int.tryParse(
        WesternDigits.convert(_years.text.trim()),
      ),
      'social_links': {
        for (final e in _social.entries)
          if (e.value.text.trim().isNotEmpty) e.key: e.value.text.trim(),
      },
      if (_place.isNotEmpty) 'operates_from': _place,
    },
    2 => {'specialties': _specialties.toList()},
    3 => {
      'city': _city.text.trim(),
      'district': _district.text.trim(),
      'address_detail': _address.text.trim(),
      'public_phone': _phone.text.trim(),
      'accept_public_phone': _phoneOk,
      'offers_delivery': _delivery,
      'offers_pickup': _pickup,
      'accepts_custom_orders': _custom,
    },
    4 => {'accept_terms': _termsOk},
    _ => const {},
  };

  /// Saves the fields of [step]; false if the server refused them.
  Future<bool> _save(int step) async {
    final fields = _fields(step);
    if (fields.isEmpty) return true;
    final sent = _snapshot(step);
    setState(() {
      _busy = true;
      _error = null;
      _saveFailed = false;
    });
    try {
      final app = await _api.saveApplication(fields);
      _saved[step] = sent; // what was typed meanwhile (nothing: the form is locked) stays dirty
      if (mounted) setState(() => _app = app);
      return true;
    } on ApiError catch (error) {
      // The form keeps everything typed; the applicant decides what to do next.
      if (mounted) {
        setState(() {
          _error = error;
          _saveFailed = true;
        });
      }
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _next() async {
    if (_busy) return;
    final form = _form.currentState;
    if (form != null && !form.validate()) return;
    if (_step == 1 && _place.isEmpty) {
      setState(() => _error = const ApiError('validation_error', fieldCodes: {
        'operates_from': ['required'],
      }));
      return;
    }
    if (_step == 2 && _specialties.isEmpty) {
      setState(() => _error = const ApiError('validation_error', fieldCodes: {
        'specialties': ['required'],
      }));
      return;
    }
    setState(() => _consentMissing = false);
    if (_step == 3 && !_phoneOk) {
      setState(() => _consentMissing = true);
      return;
    }
    if (await _save(_step) && mounted) {
      setState(() {
        _step++;
        _notice = null;
      });
    }
  }

  /// Moves to [step], saving the one being left first. A failed save keeps the
  /// applicant here with everything they typed.
  Future<void> _goTo(int step) async {
    if (_busy) return;
    if (_saved[_step] != _snapshot(_step) && !await _save(_step)) return;
    if (mounted) setState(() => _step = step);
  }

  /// The system or app-bar back button: asks before dropping unsaved changes.
  Future<void> _askLeave() async {
    final choice = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        icon: const Icon(Icons.edit_note),
        title: Text(context.tr(T.leaveTitle)),
        content: Text(context.tr(T.leaveText)),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, 'keep'),
            child: Text(context.tr(T.leaveKeep)),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, 'discard'),
            child: Text(context.tr(T.leaveDiscard)),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, 'save'),
            child: Text(context.tr(T.leaveSave)),
          ),
        ],
      ),
    );
    if (!mounted) return;
    if (choice == 'discard') Navigator.of(context).pop();
    if (choice == 'save') await _saveAndLeave();
  }

  Future<void> _saveAndLeave() async {
    if (_busy) return;
    if (_step == 0 || await _save(_step)) {
      if (mounted) Navigator.of(context).pop(T.draftSaved);
    }
  }

  Future<void> _submit() async {
    if (_busy) return;
    if (!_termsOk) {
      setState(() => _error = const ApiError('validation_error', fieldCodes: {
        'accept_terms': ['required'],
      }));
      return;
    }
    if (!await _save(4)) return;
    setState(() => _busy = true);
    try {
      await _api.submitApplication();
      if (!mounted) return;
      await Navigator.of(context).pushReplacement<void, void>(
        MaterialPageRoute(
          builder: (_) => ApplicationStatusScreen(
            session: widget.session,
            justSubmitted: true,
          ),
        ),
      );
    } on ApiError catch (error) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = error;
        });
      }
    }
  }

  Future<void> _image(String kind) async {
    final image = await pickImage();
    if (image == null || !mounted) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final app = await _api.uploadApplicationImage(
        kind,
        image.bytes,
        image.name,
      );
      if (mounted) setState(() => _app = app);
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _removeImage(String kind, [int? id]) async {
    setState(() => _busy = true);
    try {
      final app = await _api.removeApplicationImage(kind, id);
      if (mounted) setState(() => _app = app);
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _picture(String kind, T label, String? url) => Section(
    title: context.tr(label),
    children: [
      Row(
        spacing: 12,
        children: [
          PrivateImage(url, api: _api),
          Expanded(
            child: Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: _busy ? null : () => _image(kind),
                  icon: const Icon(Icons.image_outlined),
                  label: Text(context.tr(T.chooseImage)),
                ),
                if (url != null)
                  TextButton(
                    onPressed: _busy ? null : () => _removeImage(kind),
                    child: Text(context.tr(T.removeImage)),
                  ),
              ],
            ),
          ),
        ],
      ),
    ],
  );

  AppField _field(
    T label,
    TextEditingController controller,
    String code, {
    bool required = false,
    bool latin = false,
    int lines = 1,
    TextInputType? keyboard,
    IconData? icon,
  }) => AppField(
    label: context.tr(label),
    controller: controller,
    latin: latin,
    maxLines: lines,
    keyboard: keyboard,
    icon: icon,
    validator: required ? (v) => validateRequired(context, v) : null,
    errorText: fieldError(context, _error, code),
  );

  Widget _stepBody(ArtisanApplication app) {
    final me = widget.session.user!;
    switch (_step) {
      case 0:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            Notice(context.tr(T.personalNote)),
            Section(
              children: [
                for (final (label, value) in [
                  (T.fullName, me.fullName),
                  (T.email, me.email),
                  (T.phone, me.phoneNumber),
                ])
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        context.tr(label),
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                      Latin(value),
                    ],
                  ),
              ],
            ),
            Text(
              context.tr(T.preferredLanguage),
              style: Theme.of(context).textTheme.labelLarge,
            ),
            LanguagePicker(
              value: widget.session.language,
              onChanged: (v) => widget.session.setLanguage(v),
            ),
          ],
        );
      case 1:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            _field(T.businessName, _name, 'business_name', required: true),
            _field(
              T.businessDescription,
              _about,
              'description',
              required: true,
              lines: 4,
            ),
            _field(
              T.yearsExperience,
              _years,
              'years_experience',
              latin: true,
              keyboard: TextInputType.number,
            ),
            Text(
              context.tr(T.operatesFrom),
              style: Theme.of(context).textTheme.labelLarge,
            ),
            Wrap(
              spacing: 8,
              children: [
                for (final (code, label) in [
                  ('home', T.operatesHome),
                  ('commercial', T.operatesCommercial),
                ])
                  ChoiceChip(
                    label: Text(context.tr(label)),
                    selected: _place == code,
                    onSelected: (_) => setState(() => _place = code),
                  ),
              ],
            ),
            if (fieldError(context, _error, 'operates_from') != null)
              Notice.error(context.tr(T.required)),
            Text(
              context.tr(T.socialLinks),
              style: Theme.of(context).textTheme.labelLarge,
            ),
            for (final (key, label) in [
              ('instagram', 'Instagram'),
              ('facebook', 'Facebook'),
              ('tiktok', 'TikTok'),
              ('website', 'Website'),
            ])
              AppField(
                label: label,
                controller: _social[key]!,
                latin: true,
                keyboard: TextInputType.url,
                hint: 'https://',
                errorText: _error?.fieldCodes.containsKey('social_links') == true
                    ? context.tr(T.fieldInvalid)
                    : null,
              ),
            _picture('logo', T.businessLogo, app.logoUrl),
            _picture('cover', T.businessCover, app.coverUrl),
          ],
        );
      case 2:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            Notice(context.tr(T.specialtiesHelp)),
            SpecialtyPicker(
              session: widget.session,
              selected: _specialties,
              onChanged: (v) => setState(() {
                _specialties = v;
                _error = null;
              }),
            ),
            if (_error?.fieldCodes.containsKey('specialties') == true)
              Notice.error(
                context.tr(
                  _error!.fieldCodes['specialties']!.first == 'required'
                      ? T.pickOne
                      : T.specialtyUnavailable,
                ),
              ),
          ],
        );
      case 3:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            _field(T.city, _city, 'city', required: true),
            _field(T.district, _district, 'district', required: true),
            _field(T.addressDetail, _address, 'address_detail'),
            Text(
              context.tr(T.addressPrivate),
              style: Theme.of(context).textTheme.bodySmall,
            ),
            _field(
              T.publicPhone,
              _phone,
              'public_phone',
              required: true,
              latin: true,
              keyboard: TextInputType.phone,
              icon: Icons.phone_android,
            ),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: Text(context.tr(T.phoneConsent)),
              value: _phoneOk,
              onChanged: (v) => setState(() => _phoneOk = v ?? false),
            ),
            if (_consentMissing) Notice.error(context.tr(T.required)),
            for (final (label, value, set) in [
              (T.offersDelivery, _delivery, (bool v) => _delivery = v),
              (T.offersPickup, _pickup, (bool v) => _pickup = v),
              (T.acceptsCustom, _custom, (bool v) => _custom = v),
            ])
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(context.tr(label)),
                value: value,
                onChanged: (v) => setState(() => set(v)),
              ),
            Section(
              title: context.tr(T.portfolio),
              children: [
                Text(
                  context.tr(T.portfolioHelp),
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final p in app.portfolio)
                      Stack(
                        children: [
                          PrivateImage(p.url, api: _api, size: 84),
                          PositionedDirectional(
                            top: 0,
                            end: 0,
                            child: IconButton.filledTonal(
                              iconSize: 16,
                              tooltip: context.tr(T.removeImage),
                              onPressed: _busy
                                  ? null
                                  : () => _removeImage('portfolio', p.id),
                              icon: const Icon(Icons.close),
                            ),
                          ),
                        ],
                      ),
                  ],
                ),
                OutlinedButton.icon(
                  onPressed: _busy ? null : () => _image('portfolio'),
                  icon: const Icon(Icons.add_photo_alternate_outlined),
                  label: Text(context.tr(T.addPhoto)),
                ),
                if (fieldError(context, _error, 'image') != null)
                  Notice.error(fieldError(context, _error, 'image')!),
              ],
            ),
          ],
        );
      default:
        return ApplicationSummary(
          app: app,
          api: _api,
          onEdit: _goTo,
          footer: [
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: Text(context.tr(T.termsAccept)),
              value: _termsOk,
              onChanged: (v) => setState(() => _termsOk = v ?? false),
            ),
            Text(
              context.tr(T.termsDraftNote),
              style: Theme.of(context).textTheme.bodySmall,
            ),
            if (_error?.fieldCodes.containsKey('accept_terms') == true ||
                _error?.fieldCodes.containsKey('accept_public_phone') == true)
              Notice.error(context.tr(T.required)),
          ],
        );
    }
  }

  @override
  Widget build(BuildContext context) {
    final app = _app;
    final last = _step == _steps.length - 1;
    return PopScope(
      // Typing does not rebuild this widget, so the route is always held and asked here.
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (didPop) return;
        if (_dirty) {
          _askLeave();
        } else {
          Navigator.of(context).pop();
        }
      },
      child: Scaffold(
      appBar: AppBar(title: Text(context.tr(T.becomeArtisan))),
      body: SafeArea(
        top: false,
        child: _loadError != null
            ? PageBody(children: [ErrorState(_loadError!, onRetry: _load)])
            : app == null
            ? const PageBody(children: [Skeleton()])
            : Form(
                key: _form,
                child: PageBody(
                  maxWidth: 620,
                  children: [
                    Text(
                      '${context.tr(T.stepOf, '${_step + 1} / ${_steps.length}')}'
                      ' · ${context.tr(_steps[_step])}',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    LinearProgressIndicator(
                      value: (_step + 1) / _steps.length,
                      color: Palette.primary,
                    ),
                    if (_notice != null) Notice.success(context.tr(_notice!)),
                    if (widget.copyFrom != null && _step == 0)
                      Notice(context.tr(T.reuseNote)),
                    if (_saveFailed) Notice.error(context.tr(T.saveFailedKeep)),
                    if (_error != null &&
                        _error!.fieldCodes.isEmpty)
                      Notice.error(errorText(context, _error!))
                    else if (_error != null &&
                        !const {
                          'business_name', 'description', 'operates_from',
                          'years_experience', 'social_links', 'specialties',
                          'city', 'district', 'public_phone', 'address_detail',
                          'accept_terms', 'accept_public_phone', 'image',
                        }.any(_error!.fieldCodes.containsKey))
                      Notice.error(errorText(context, _error!)),
                    _stepBody(app),
                    Row(
                      spacing: 12,
                      children: [
                        if (_step > 0)
                          Expanded(
                            child: OutlinedButton(
                              onPressed: _busy ? null : () => _goTo(_step - 1),
                              child: Text(context.tr(T.back)),
                            ),
                          ),
                        Expanded(
                          child: BusyButton(
                            label: context.tr(
                              last ? T.submitApplication : T.continueLabel,
                            ),
                            busy: _busy,
                            onPressed: last ? _submit : _next,
                          ),
                        ),
                      ],
                    ),
                    TextButton(
                      onPressed: _busy ? null : _saveAndLeave,
                      child: Text(context.tr(T.saveDraft)),
                    ),
                  ],
                ),
              ),
      ),
    ),
    );
  }
}

// --- Summary (wizard review and applicant's own view) --------------------------------

class ApplicationSummary extends StatelessWidget {
  const ApplicationSummary({
    super.key,
    required this.app,
    required this.api,
    this.onEdit,
    this.footer = const [],
  });

  final ArtisanApplication app;
  final ApiClient api;

  /// Shows a Change button per section, going to that wizard step.
  final ValueChanged<int>? onEdit;
  final List<Widget> footer;

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    Widget line(T label, String value) => value.isEmpty
        ? const SizedBox.shrink()
        : Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                context.tr(label),
                style: Theme.of(context).textTheme.bodySmall,
              ),
              Text(value),
            ],
          );
    Section block(int step, T title, List<Widget> children) => Section(
      title: context.tr(title),
      children: [
        ...children,
        if (onEdit != null)
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: TextButton(
              onPressed: () => onEdit!(step),
              child: Text(context.tr(T.edit2)),
            ),
          ),
      ],
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        block(1, T.stepBusiness, [
          Row(
            spacing: 12,
            children: [
              PrivateImage(app.logoUrl, api: api, size: 56),
              Expanded(
                child: Text(
                  app.businessName,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
              ),
            ],
          ),
          line(T.businessDescription, app.description),
          line(T.yearsExperience, app.yearsExperience?.toString() ?? ''),
          line(
            T.operatesFrom,
            app.operatesFrom.isEmpty
                ? ''
                : context.tr(
                    app.operatesFrom == 'home'
                        ? T.operatesHome
                        : T.operatesCommercial,
                  ),
          ),
        ]),
        block(2, T.stepSpecialties, [
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final s in app.specialties)
                Tag(
                  '${s.categoryName(language)} · ${s.name(language)}',
                  tone: switch (s.decision) {
                    'approved' => Tone.success,
                    'rejected' => Tone.danger,
                    _ => Tone.teal,
                  },
                ),
            ],
          ),
        ]),
        block(3, T.stepLocation, [
          line(T.city, app.city),
          line(T.district, app.district),
          line(T.addressDetail, app.address),
          line(T.publicPhone, ltr(app.publicPhone)),
          Wrap(
            spacing: 6,
            children: [
              if (app.delivery) Tag(context.tr(T.offersDelivery)),
              if (app.pickup) Tag(context.tr(T.offersPickup)),
              if (app.custom) Tag(context.tr(T.acceptsCustom)),
            ],
          ),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final p in app.portfolio)
                PrivateImage(p.url, api: api, size: 64),
            ],
          ),
        ]),
        ...footer,
      ],
    );
  }
}

// --- Status ----------------------------------------------------------------------------

class ApplicationStatusScreen extends StatefulWidget {
  const ApplicationStatusScreen({
    super.key,
    required this.session,
    this.justSubmitted = false,
  });

  final Session session;
  final bool justSubmitted;

  @override
  State<ApplicationStatusScreen> createState() =>
      _ApplicationStatusScreenState();
}

class _ApplicationStatusScreenState extends State<ApplicationStatusScreen> {
  int _version = 0;
  bool _busy = false;
  ApiError? _error;

  ApiClient get _api => widget.session.api;

  List<MyApplicationRow> _earlier = const [];

  Future<ArtisanMe> _load() async {
    final me = await _api.artisanMe();
    // Only a convenience list: its failure must not hide the status itself.
    _earlier = await _api.myApplications().catchError((_) => <MyApplicationRow>[]);
    unawaited(_api.markNotificationsRead().catchError((_) {}));
    if (me.profile != null && !widget.session.user!.isArtisan) {
      unawaited(widget.session.refreshUser()); // the role arrives with approval
    }
    return me;
  }

  Future<void> _wizard({int? copyFrom}) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => ArtisanWizard(session: widget.session, copyFrom: copyFrom),
      ),
    );
    if (mounted) setState(() => _version++);
  }

  Future<void> _withdraw() async {
    final yes = await confirm(
      context,
      title: context.tr(T.withdrawQuestion),
      text: context.tr(T.withdrawSub),
      action: context.tr(T.withdrawApplication),
      keep: context.tr(T.cancel),
      icon: Icons.undo,
    );
    if (!yes || !mounted) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _api.withdrawApplication();
      if (mounted) setState(() => _version++);
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.applicationStatus))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 620,
        children: [
          if (widget.justSubmitted)
            Notice.success(
              '${context.tr(T.submittedTitle)}. ${context.tr(T.submittedSub)}',
            ),
          if (_error != null) Notice.error(errorText(context, _error!)),
          Loader<ArtisanMe>(
            key: ValueKey(_version),
            session: widget.session,
            load: _load,
            builder: (context, me, _) => _body(context, me),
          ),
        ],
      ),
    ),
  );

  Widget _body(BuildContext context, ArtisanMe me) {
    final app = me.application;
    final styles = Theme.of(context).textTheme;
    final language = context.appLanguage.code;
    if (app == null) {
      return MessageState(
        icon: Icons.storefront_outlined,
        title: context.tr(T.becomeArtisan),
        text: context.tr(T.becomeArtisanSub),
        action: me.canApply ? context.tr(T.becomeArtisan) : null,
        onAction: _wizard,
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        Section(
          children: [
            Text(app.businessName.isEmpty ? '—' : app.businessName, style: styles.titleLarge),
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: ApplicationStatusTag(app.status),
            ),
            if (app.submittedAt != null)
              Text(
                '${context.tr(T.submittedOn)}: ${ltr(formatDateTime(app.submittedAt!))}',
                style: styles.bodySmall,
              ),
          ],
        ),
        if (app.message.isNotEmpty &&
            (app.status == 'changes_requested' || app.status == 'rejected' || app.status == 'approved'))
          Section(
            title: context.tr(T.reviewerMessage),
            children: [Text(app.message)],
          ),
        if (app.status == 'approved')
          Notice.success(context.tr(T.businessApproved)),
        Section(
          title: context.tr(T.stepSpecialties),
          children: [
            for (final s in app.specialties)
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    spacing: 8,
                    children: [
                      Expanded(
                        child: Text(
                          '${s.categoryName(language)} · ${s.name(language)}',
                        ),
                      ),
                      Tag(
                        context.tr(switch (s.decision) {
                          'approved' => T.statusApproved,
                          'rejected' => T.statusRejected,
                          _ => T.statusPending,
                        }),
                        tone: switch (s.decision) {
                          'approved' => Tone.success,
                          'rejected' => Tone.danger,
                          _ => Tone.neutral,
                        },
                      ),
                    ],
                  ),
                  if (s.reason.isNotEmpty)
                    Text(s.reason, style: styles.bodySmall),
                ],
              ),
          ],
        ),
        if (app.history.isNotEmpty)
          Section(
            title: context.tr(T.history),
            children: [
              for (final h in app.history.reversed)
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '${context.tr(actionLabel(h.action))} · ${ltr(formatDateTime(h.createdAt))}',
                      style: styles.titleSmall,
                    ),
                    if (h.message.isNotEmpty) Text(h.message),
                  ],
                ),
            ],
          ),
        if (app.editable)
          FilledButton(
            onPressed: _busy ? null : _wizard,
            child: Text(
              context.tr(
                app.status == 'draft' ? T.resumeApplication : T.editResubmit,
              ),
            ),
          ),
        if (app.canWithdraw)
          OutlinedButton(
            onPressed: _busy ? null : _withdraw,
            child: Text(context.tr(T.withdrawApplication)),
          ),
        if (_earlier.where((a) => a.id != app.id).isNotEmpty)
          Section(
            title: context.tr(T.earlierApplications),
            children: [
              for (final a in _earlier.where((a) => a.id != app.id))
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      spacing: 8,
                      children: [
                        Expanded(child: Text(a.businessName.isEmpty ? '—' : a.businessName)),
                        ApplicationStatusTag(a.status),
                      ],
                    ),
                    if (a.submittedAt != null)
                      Text(ltr(formatDateTime(a.submittedAt!)), style: styles.bodySmall),
                    if (a.message.isNotEmpty) Text(a.message, style: styles.bodySmall),
                  ],
                ),
            ],
          ),
        if (!app.canWithdraw && app.status != 'approved' && me.canApply)
          FilledButton(
            onPressed: () => _wizard(copyFrom: app.id),
            child: Text(context.tr(T.applyAgain)),
          ),
      ],
    );
  }
}

// --- Entry point shown on the Customer and Artisan homes ----------------------------

class ApplyCard extends StatelessWidget {
  const ApplyCard({super.key, required this.session, required this.me, required this.onChanged});

  final Session session;
  final ArtisanMe me;
  final VoidCallback onChanged;

  Future<void> _open(BuildContext context, Widget page) async {
    await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => page));
    onChanged();
  }

  @override
  Widget build(BuildContext context) {
    final app = me.application;
    final open = app != null && const {'draft', 'pending', 'changes_requested'}.contains(app.status);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        if (me.unread > 0)
          InkWell(
            onTap: () => _open(context, ApplicationStatusScreen(session: session)),
            child: Notice(context.tr(T.newDecision), tone: Tone.saffron, icon: Icons.notifications_active_outlined),
          ),
        if (me.unreadOrders > 0)
          InkWell(
            onTap: () async {
              await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => OrdersScreen(session: session)));
              onChanged();
            },
            child: Notice(context.tr(T.ordNewUpdates, me.unreadOrders), tone: Tone.saffron, icon: Icons.receipt_long_outlined),
          ),
        if (me.unreadCustom > 0)
          InkWell(
            onTap: () async {
              await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => CustomRequestsScreen(session: session)));
              onChanged();
            },
            child: Notice(context.tr(T.crNewUpdates, me.unreadCustom), tone: Tone.saffron, icon: Icons.brush_outlined),
          ),
        if (me.unreadShopCustom > 0)
          InkWell(
            onTap: () async {
              await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => ShopCustomRequestsScreen(session: session)));
              onChanged();
            },
            child: Notice(context.tr(T.csNewUpdates, me.unreadShopCustom), tone: Tone.saffron, icon: Icons.brush_outlined),
          ),
        if (me.unreadShopOrders > 0)
          InkWell(
            onTap: () async {
              await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => OrdersScreen(session: session, artisan: true)));
              onChanged();
            },
            child: Notice(context.tr(T.ordNewShopUpdates, me.unreadShopOrders), tone: Tone.saffron, icon: Icons.storefront_outlined),
          ),
        if (open)
          InfoCard(
            icon: Icons.assignment_outlined,
            tone: Tone.saffron,
            title: context.tr(app.status == 'draft' ? T.resumeApplication : T.applicationStatus),
            text: context.tr(statusLabel(app.status)),
            onTap: () => _open(
              context,
              app.status == 'draft'
                  ? ArtisanWizard(session: session)
                  : ApplicationStatusScreen(session: session),
            ),
          )
        else if (app != null && me.profile == null && app.status != 'withdrawn')
          InfoCard(
            icon: Icons.assignment_outlined,
            tone: Tone.saffron,
            title: context.tr(T.applicationStatus),
            text: context.tr(statusLabel(app.status)),
            onTap: () => _open(context, ApplicationStatusScreen(session: session)),
          ),
        if (!open && me.canApply && me.profile == null && (app == null || app.status == 'withdrawn' || app.status == 'rejected'))
          InfoCard(
            icon: Icons.storefront_outlined,
            tone: Tone.saffron,
            title: context.tr(T.becomeArtisan),
            text: context.tr(T.becomeArtisanSub),
            onTap: () => _open(
              context,
              ArtisanWizard(
                session: session,
                // rejected or withdrawn: start from the earlier details
                copyFrom: app != null && const {'rejected', 'withdrawn'}.contains(app.status) ? app.id : null,
              ),
            ),
          ),
      ],
    );
  }
}
