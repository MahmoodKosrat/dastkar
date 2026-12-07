/// Managing the shop from Artisan Studio: profile, contact, hours, delivery, policies,
/// availability and the public portfolio. Every screen edits real server data; the
/// server decides what is allowed.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../picker.dart';
import '../session.dart';
import '../widgets.dart';
import 'shop.dart';

/// Shared saving: one request, the busy flag, the server's error kept for the fields.
mixin _Saving<W extends StatefulWidget> on State<W> {
  bool busy = false;
  ApiError? error;

  Session get session;

  /// Sends [fields]; true when the server accepted them. The screen stays as it is on failure.
  Future<bool> save(Map<String, Object?> fields) async {
    if (busy) return false;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await session.api.saveShop(fields);
      return true;
    } on ApiError catch (e) {
      if (mounted) setState(() => error = e);
      return false;
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void done() => Navigator.of(context).pop(true);

  /// Messages that belong to no single field; field errors show under their field.
  Widget errorNotice() {
    if (error == null) return const SizedBox.shrink();
    final text = errorText(context, error!);
    return text == context.tr(T.checkFields) ? const SizedBox.shrink() : Notice.error(text);
  }
}

Widget _page(BuildContext context, T title, List<Widget> children) => Scaffold(
  appBar: AppBar(title: Text(context.tr(title))),
  body: SafeArea(top: false, child: PageBody(maxWidth: 620, children: children)),
);

// --- Profile ------------------------------------------------------------------------------

class EditShopScreen extends StatefulWidget {
  const EditShopScreen({super.key, required this.session, required this.shop});

  final Session session;
  final Shop shop;

  @override
  State<EditShopScreen> createState() => _EditShopScreenState();
}

class _EditShopScreenState extends State<EditShopScreen> with _Saving {
  @override
  Session get session => widget.session;

  late Shop _shop = widget.shop;
  late final _name = TextEditingController(text: _shop.name);
  late final _bio = TextEditingController(text: _shop.bio);
  late final _about = TextEditingController(text: _shop.description);
  late final _years = TextEditingController(text: _shop.years?.toString() ?? '');
  late String _place = _shop.operatesFrom;
  late final _social = {
    for (final k in ['instagram', 'facebook', 'tiktok', 'website'])
      k: TextEditingController(text: _shop.social[k] ?? ''),
  };
  final _form = GlobalKey<FormState>();

  @override
  void dispose() {
    for (final c in [_name, _bio, _about, _years, ..._social.values]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _picture(String kind) async {
    final image = await pickImage();
    if (image == null || !mounted) return;
    await _run(() => widget.session.api.uploadShopPicture(kind, image.bytes, image.name));
  }

  Future<void> _run(Future<Shop> Function() action) async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final shop = await action();
      if (mounted) setState(() => _shop = shop);
    } on ApiError catch (e) {
      if (mounted) setState(() => error = e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> _publish(String kind) async {
    final yes = await confirm(
      context,
      title: context.tr(T.makePublicQuestion),
      text: context.tr(T.makePublicText),
      action: context.tr(T.makePublic),
      keep: context.tr(T.cancel),
      icon: Icons.public,
      destructive: false,
    );
    if (yes && mounted) await _run(() => widget.session.api.publishApplicationPicture(kind));
  }

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    final ok = await save({
      'business_name': _name.text.trim(),
      'bio': _bio.text.trim(),
      'description': _about.text.trim(),
      'years_experience': int.tryParse(WesternDigits.convert(_years.text.trim())),
      if (_place.isNotEmpty) 'operates_from': _place,
      'social_links': {
        for (final e in _social.entries)
          if (e.value.text.trim().isNotEmpty) e.key: e.value.text.trim(),
      },
    });
    if (ok && mounted) done();
  }

  Widget _picturePart(String kind, T label, String? url, bool hasPrivate) => Section(
    title: context.tr(label),
    children: [
      Row(
        spacing: 12,
        children: [
          PublicImage(url, width: 72, height: 72),
          Expanded(
            child: Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: busy ? null : () => _picture(kind),
                  icon: const Icon(Icons.image_outlined),
                  label: Text(context.tr(T.chooseImage)),
                ),
                if (hasPrivate)
                  OutlinedButton(
                    onPressed: busy ? null : () => _publish(kind),
                    child: Text(context.tr(T.pickApplicationPicture)),
                  ),
                if (url != null)
                  TextButton(
                    onPressed: busy ? null : () => _run(() => widget.session.api.removeShopPicture(kind)),
                    child: Text(context.tr(T.removeImage)),
                  ),
              ],
            ),
          ),
        ],
      ),
    ],
  );

  @override
  Widget build(BuildContext context) => _page(context, T.shopEditProfile, [
    errorNotice(),
    Form(
      key: _form,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          _picturePart('logo', T.businessLogo, _shop.logo, _shop.privateLogo),
          _picturePart('cover', T.businessCover, _shop.cover, _shop.privateCover),
          AppField(
            label: context.tr(T.businessName),
            controller: _name,
            validator: (v) => validateRequired(context, v),
            errorText: fieldError(context, error, 'business_name'),
          ),
          AppField(label: context.tr(T.shopBio), controller: _bio, maxLines: 4, errorText: fieldError(context, error, 'bio')),
          AppField(
            label: context.tr(T.businessDescription),
            controller: _about,
            maxLines: 4,
            validator: (v) => validateRequired(context, v),
            errorText: fieldError(context, error, 'description'),
          ),
          AppField(
            label: context.tr(T.yearsExperience),
            controller: _years,
            latin: true,
            keyboard: TextInputType.number,
            errorText: fieldError(context, error, 'years_experience'),
          ),
          Wrap(
            spacing: 8,
            children: [
              for (final (code, label) in [('home', T.operatesHome), ('commercial', T.operatesCommercial)])
                ChoiceChip(
                  label: Text(context.tr(label)),
                  selected: _place == code,
                  onSelected: (_) => setState(() => _place = code),
                ),
            ],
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
              errorText: error?.fieldCodes.containsKey('social_links') == true ? context.tr(T.fieldInvalid) : null,
            ),
          BusyButton(label: context.tr(T.save), busy: busy, onPressed: _submit),
        ],
      ),
    ),
  ]);
}

// --- Contact and location ---------------------------------------------------------------

class ContactScreen extends StatefulWidget {
  const ContactScreen({super.key, required this.session, required this.shop});

  final Session session;
  final Shop shop;

  @override
  State<ContactScreen> createState() => _ContactScreenState();
}

class _ContactScreenState extends State<ContactScreen> with _Saving {
  @override
  Session get session => widget.session;

  late final _city = TextEditingController(text: widget.shop.city);
  late final _district = TextEditingController(text: widget.shop.district);
  late final _phone = TextEditingController(text: widget.shop.phone);
  late final _address = TextEditingController(text: widget.shop.addressDetail);
  late bool _public = widget.shop.addressPublic;
  bool _phoneOk = false;
  final _form = GlobalKey<FormState>();

  @override
  void dispose() {
    for (final c in [_city, _district, _phone, _address]) {
      c.dispose();
    }
    super.dispose();
  }

  bool get _phoneChanged => _phone.text.trim() != widget.shop.phone;

  Future<void> _submit() async {
    if (!_form.currentState!.validate()) return;
    final newlyPublic = _public && !widget.shop.addressPublic;
    if (newlyPublic) {
      final yes = await confirm(
        context,
        title: context.tr(T.publicAddressQuestion),
        subject: _address.text.trim(),
        text: context.tr(T.publicAddressWarn),
        action: context.tr(T.makePublic),
        keep: context.tr(T.cancel),
        icon: Icons.warning_amber_outlined,
      );
      if (!yes || !mounted) return;
    }
    final ok = await save({
      'city': _city.text.trim(),
      'district': _district.text.trim(),
      if (_phoneChanged) ...{'public_phone': _phone.text.trim(), 'accept_public_phone': _phoneOk},
      'address_detail': _address.text.trim(),
      'address_public': _public,
      if (newlyPublic) 'confirm_address_public': true,
    });
    if (ok && mounted) done();
  }

  @override
  Widget build(BuildContext context) => _page(context, T.shopContact, [
    errorNotice(),
    Form(
      key: _form,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          AppField(
            label: context.tr(T.city),
            controller: _city,
            validator: (v) => validateRequired(context, v),
            errorText: fieldError(context, error, 'city'),
          ),
          AppField(
            label: context.tr(T.district),
            controller: _district,
            validator: (v) => validateRequired(context, v),
            errorText: fieldError(context, error, 'district'),
          ),
          AppField(
            label: context.tr(T.publicPhone),
            controller: _phone,
            latin: true,
            keyboard: TextInputType.phone,
            icon: Icons.phone_android,
            validator: (v) => validatePhone(context, v),
            errorText: fieldError(context, error, 'public_phone'),
            onChanged: (_) => setState(() {}),
          ),
          if (_phoneChanged)
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: Text(context.tr(T.phoneChangeConfirm)),
              value: _phoneOk,
              onChanged: (v) => setState(() => _phoneOk = v ?? false),
            ),
          AppField(
            label: context.tr(T.addressDetail),
            controller: _address,
            errorText: fieldError(context, error, 'address_detail'),
          ),
          Text(context.tr(T.addressPrivate), style: Theme.of(context).textTheme.bodySmall),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(context.tr(T.publicAddressTitle)),
            value: _public,
            onChanged: (v) => setState(() => _public = v),
          ),
          if (_public) Notice(context.tr(T.publicAddressWarn), tone: Tone.saffron, icon: Icons.warning_amber_outlined),
          BusyButton(label: context.tr(T.save), busy: busy, onPressed: _submit),
        ],
      ),
    ),
  ]);
}

// --- Working hours ----------------------------------------------------------------------------

class HoursScreen extends StatefulWidget {
  const HoursScreen({super.key, required this.session, required this.shop});

  final Session session;
  final Shop shop;

  @override
  State<HoursScreen> createState() => _HoursScreenState();
}

class _HoursScreenState extends State<HoursScreen> with _Saving {
  @override
  Session get session => widget.session;

  late final Map<String, List<List<String>>> _hours = {
    for (final k in dayKeys) k: [for (final i in widget.shop.hours[k] ?? const <List<String>>[]) [...i]],
  };
  late bool _arrangement = widget.shop.byArrangement;

  String _fmt(TimeOfDay t) => '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

  Future<void> _pick(String day, int index, int side) async {
    final parts = _hours[day]![index][side].split(':');
    final picked = await showTimePicker(
      context: context,
      initialTime: TimeOfDay(hour: int.parse(parts[0]), minute: int.parse(parts[1])),
    );
    if (picked != null && mounted) setState(() => _hours[day]![index][side] = _fmt(picked));
  }

  Future<void> _submit() async {
    final ok = await save({
      'by_arrangement': _arrangement,
      'working_hours': {
        for (final e in _hours.entries)
          if (e.value.isNotEmpty) e.key: e.value,
      },
    });
    if (ok && mounted) done();
  }

  @override
  Widget build(BuildContext context) => _page(context, T.shopHours, [
    errorNotice(),
    SwitchListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(context.tr(T.byArrangement)),
      value: _arrangement,
      onChanged: (v) => setState(() => _arrangement = v),
    ),
    if (!_arrangement)
      for (var i = 0; i < 7; i++)
        Section(
          title: context.tr(dayNames[i]),
          children: [
            if (_hours[dayKeys[i]]!.isEmpty) Text(context.tr(T.closedDay)),
            for (var n = 0; n < _hours[dayKeys[i]]!.length; n++)
              Row(
                spacing: 8,
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => _pick(dayKeys[i], n, 0),
                      child: Text('${context.tr(T.opensAt)} ${ltr(_hours[dayKeys[i]]![n][0])}'),
                    ),
                  ),
                  Expanded(
                    child: OutlinedButton(
                      onPressed: () => _pick(dayKeys[i], n, 1),
                      child: Text('${context.tr(T.closesAt)} ${ltr(_hours[dayKeys[i]]![n][1])}'),
                    ),
                  ),
                  IconButton(
                    tooltip: context.tr(T.removeImage),
                    onPressed: () => setState(() => _hours[dayKeys[i]]!.removeAt(n)),
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
            if (_hours[dayKeys[i]]!.length < 3)
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: TextButton.icon(
                  onPressed: () => setState(() => _hours[dayKeys[i]]!.add(['09:00', '17:00'])),
                  icon: const Icon(Icons.add),
                  label: Text(context.tr(T.addInterval)),
                ),
              ),
          ],
        ),
    BusyButton(label: context.tr(T.save), busy: busy, onPressed: _submit),
  ]);
}

// --- Delivery, policies, availability -------------------------------------------------------

class DeliveryScreen extends StatefulWidget {
  const DeliveryScreen({super.key, required this.session, required this.shop});

  final Session session;
  final Shop shop;

  @override
  State<DeliveryScreen> createState() => _DeliveryScreenState();
}

class _DeliveryScreenState extends State<DeliveryScreen> with _Saving {
  @override
  Session get session => widget.session;

  late bool _delivery = widget.shop.delivery;
  late bool _pickup = widget.shop.pickup;
  late bool _custom = widget.shop.custom;
  late final _areas = TextEditingController(text: widget.shop.serviceAreas.join(', '));
  late final _info = TextEditingController(text: widget.shop.deliveryInfo);
  late final _fee = TextEditingController(text: '${widget.shop.deliveryFee}');
  late final _pickupText = TextEditingController(text: widget.shop.pickupInstructions);
  late final _prep = TextEditingController(text: widget.shop.preparationInfo);

  @override
  void dispose() {
    for (final c in [_areas, _info, _fee, _pickupText, _prep]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    final ok = await save({
      'offers_delivery': _delivery,
      'offers_pickup': _pickup,
      'accepts_custom_orders': _custom,
      'service_areas': [for (final a in _areas.text.split(RegExp('[,،]'))) a.trim()].where((a) => a.isNotEmpty).toList(),
      'delivery_info': _info.text.trim(),
      // Not a number is sent as written, so the server refuses it and the field says why.
      'delivery_fee_iqd': _fee.text.trim().isEmpty ? 0 : int.tryParse(_fee.text.trim()) ?? _fee.text.trim(),
      'pickup_instructions': _pickupText.text.trim(),
      'preparation_info': _prep.text.trim(),
    });
    if (ok && mounted) done();
  }

  @override
  Widget build(BuildContext context) => _page(context, T.shopDelivery, [
    errorNotice(),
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
    AppField(label: context.tr(T.serviceAreas), controller: _areas, errorText: fieldError(context, error, 'service_areas')),
    AppField(label: context.tr(T.deliveryInfo), controller: _info, maxLines: 3, errorText: fieldError(context, error, 'delivery_info')),
    AppField(label: context.tr(T.deliveryFee), controller: _fee, latin: true, keyboard: TextInputType.number, errorText: fieldError(context, error, 'delivery_fee_iqd')),
    AppField(label: context.tr(T.pickupInstructions), controller: _pickupText, maxLines: 3, errorText: fieldError(context, error, 'pickup_instructions')),
    AppField(label: context.tr(T.preparationInfo), controller: _prep, errorText: fieldError(context, error, 'preparation_info')),
    BusyButton(label: context.tr(T.save), busy: busy, onPressed: _submit),
  ]);
}

class PoliciesScreen extends StatefulWidget {
  const PoliciesScreen({super.key, required this.session, required this.shop});

  final Session session;
  final Shop shop;

  @override
  State<PoliciesScreen> createState() => _PoliciesScreenState();
}

class _PoliciesScreenState extends State<PoliciesScreen> with _Saving {
  @override
  Session get session => widget.session;

  static const _keys = [
    ('preparation', T.policyPreparation),
    ('custom', T.policyCustom),
    ('cancellation', T.policyCancellation),
    ('returns', T.policyReturns),
    ('delivery', T.policyDelivery),
  ];
  late final _c = {for (final (k, _) in _keys) k: TextEditingController(text: widget.shop.policies[k] ?? '')};

  @override
  void dispose() {
    for (final c in _c.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    final ok = await save({
      'policies': {for (final e in _c.entries) e.key: e.value.text.trim()},
    });
    if (ok && mounted) done();
  }

  @override
  Widget build(BuildContext context) => _page(context, T.shopPolicies, [
    errorNotice(),
    Notice(context.tr(T.policiesNote)),
    for (final (k, label) in _keys) AppField(label: context.tr(label), controller: _c[k]!, maxLines: 3),
    BusyButton(label: context.tr(T.save), busy: busy, onPressed: _submit),
  ]);
}

class AvailabilityScreen extends StatefulWidget {
  const AvailabilityScreen({super.key, required this.session, required this.shop});

  final Session session;
  final Shop shop;

  @override
  State<AvailabilityScreen> createState() => _AvailabilityScreenState();
}

class _AvailabilityScreenState extends State<AvailabilityScreen> with _Saving {
  @override
  Session get session => widget.session;

  late String _mode = widget.shop.setting;
  late String? _start = widget.shop.vacationStart;
  late String? _end = widget.shop.vacationEnd;
  late final _message = TextEditingController(text: widget.shop.stateMessage);

  @override
  void dispose() {
    _message.dispose();
    super.dispose();
  }

  String _iso(DateTime d) => '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  Future<void> _date(bool start) async {
    final now = DateTime.now();
    final current = DateTime.tryParse((start ? _start : _end) ?? '');
    final picked = await showDatePicker(
      context: context,
      initialDate: current ?? now,
      firstDate: DateTime(now.year - 1),
      lastDate: DateTime(now.year + 3),
    );
    if (picked != null && mounted) setState(() => start ? _start = _iso(picked) : _end = _iso(picked));
  }

  Future<void> _submit() async {
    final ok = await save({
      'availability': _mode,
      'vacation_start': _mode == 'vacation' ? _start : null,
      'vacation_end': _mode == 'vacation' ? _end : null,
      'availability_message': _mode == 'open' ? '' : _message.text.trim(),
    });
    if (ok && mounted) done();
  }

  @override
  Widget build(BuildContext context) => _page(context, T.shopAvailability, [
    errorNotice(),
    if (widget.shop.restricted) Notice.error(context.tr(T.restrictedNoOverride)),
    Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final (code, label) in [('open', T.stateOpen), ('closed', T.stateClosed), ('vacation', T.stateVacation)])
          ChoiceChip(label: Text(context.tr(label)), selected: _mode == code, onSelected: (_) => setState(() => _mode = code)),
      ],
    ),
    if (_mode == 'vacation')
      Row(
        spacing: 8,
        children: [
          Expanded(
            child: OutlinedButton(
              onPressed: () => _date(true),
              child: Text('${context.tr(T.vacationFrom)}: ${_start == null ? '—' : ltr(_start!)}'),
            ),
          ),
          Expanded(
            child: OutlinedButton(
              onPressed: () => _date(false),
              child: Text('${context.tr(T.vacationTo)}: ${_end == null ? '—' : ltr(_end!)}'),
            ),
          ),
        ],
      ),
    if (_mode == 'vacation' && (_start != null || _end != null))
      TextButton(
        onPressed: () => setState(() {
          _start = null;
          _end = null;
        }),
        child: Text(context.tr(T.clear)),
      ),
    if (_mode != 'open') AppField(label: context.tr(T.availabilityMessage), controller: _message, maxLines: 2),
    BusyButton(label: context.tr(T.save), busy: busy, onPressed: _submit),
  ]);
}

// --- Portfolio -------------------------------------------------------------------------------

class PortfolioScreen extends StatefulWidget {
  const PortfolioScreen({super.key, required this.session});

  final Session session;

  @override
  State<PortfolioScreen> createState() => _PortfolioScreenState();
}

class _PortfolioScreenState extends State<PortfolioScreen> {
  Shop? _shop;
  ApiError? _loadError;
  ApiError? _error;
  bool _busy = false;
  final _caption = TextEditingController();

  ApiClient get _api => widget.session.api;

  @override
  void initState() {
    super.initState();
    _run(_api.myShop);
  }

  @override
  void dispose() {
    _caption.dispose();
    super.dispose();
  }

  Future<void> _run(Future<Shop> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final shop = await action();
      if (mounted) {
        setState(() {
          _shop = shop;
          _loadError = null;
        });
      }
    } on ApiError catch (e) {
      if (mounted) {
        setState(() {
          if (_shop == null) _loadError = e;
          _error = e;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _add() async {
    final image = await pickImage();
    if (image == null || !mounted) return;
    final caption = _caption.text;
    await _run(() async {
      final shop = await _api.addShopImage(image.bytes, image.name, caption);
      _caption.clear();
      return shop;
    });
  }

  Future<void> _publishPrivate(int id) async {
    final yes = await confirm(
      context,
      title: context.tr(T.makePublicQuestion),
      text: context.tr(T.makePublicText),
      action: context.tr(T.makePublic),
      keep: context.tr(T.cancel),
      icon: Icons.public,
      destructive: false,
    );
    if (yes && mounted) await _run(() => _api.publishApplicationPicture('portfolio', id: id));
  }

  Future<void> _move(int index, int by) {
    final ids = [for (final p in _shop!.portfolio) p.id];
    ids.insert(index + by, ids.removeAt(index));
    return _run(() => _api.reorderShopImages(ids));
  }

  @override
  Widget build(BuildContext context) {
    final shop = _shop;
    return _page(context, T.shopManagePortfolio, [
      if (_error != null && shop != null) Notice.error(errorText(context, _error!)),
      if (_loadError != null)
        ErrorState(_loadError!, onRetry: () => _run(_api.myShop))
      else if (shop == null)
        const Skeleton()
      else ...[
        Text('${shop.portfolio.length} / ${shop.portfolioLimit}'),
        if (shop.portfolio.isEmpty) MessageState(icon: Icons.photo_library_outlined, title: context.tr(T.portfolioEmpty)),
        for (var i = 0; i < shop.portfolio.length; i++)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(10),
              child: Row(
                spacing: 10,
                children: [
                  PublicImage(shop.portfolio[i].url, width: 72, height: 72),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _CaptionField(
                          key: ValueKey('${shop.portfolio[i].id} ${shop.portfolio[i].caption}'),
                          initial: shop.portfolio[i].caption,
                          label: context.tr(T.captionLabel),
                          onSaved: (c) => _run(() => _api.editShopImage(shop.portfolio[i].id, {'caption': c})),
                        ),
                        Wrap(
                          spacing: 4,
                          children: [
                            Tag(context.tr(shop.portfolio[i].published ? T.shopPublicVisible : T.shopPublicHidden),
                                tone: shop.portfolio[i].published ? Tone.success : Tone.neutral),
                          ],
                        ),
                      ],
                    ),
                  ),
                  Column(
                    children: [
                      IconButton(
                        tooltip: context.tr(T.moveUp),
                        onPressed: _busy || i == 0 ? null : () => _move(i, -1),
                        icon: const Icon(Icons.arrow_upward),
                      ),
                      IconButton(
                        tooltip: context.tr(T.moveDown),
                        onPressed: _busy || i == shop.portfolio.length - 1 ? null : () => _move(i, 1),
                        icon: const Icon(Icons.arrow_downward),
                      ),
                    ],
                  ),
                  Column(
                    children: [
                      IconButton(
                        tooltip: context.tr(shop.portfolio[i].published ? T.hidePicture : T.showPicture),
                        onPressed: _busy
                            ? null
                            : () => _run(() => _api.editShopImage(shop.portfolio[i].id, {'is_published': !shop.portfolio[i].published})),
                        icon: Icon(shop.portfolio[i].published ? Icons.visibility_off_outlined : Icons.visibility_outlined),
                      ),
                      IconButton(
                        tooltip: context.tr(T.removeImage),
                        onPressed: _busy ? null : () => _run(() => _api.deleteShopImage(shop.portfolio[i].id)),
                        icon: const Icon(Icons.delete_outline),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        AppField(label: context.tr(T.captionLabel), controller: _caption),
        FilledButton.icon(
          onPressed: _busy || shop.portfolio.length >= shop.portfolioLimit ? null : _add,
          icon: const Icon(Icons.add_photo_alternate_outlined),
          label: Text(context.tr(T.addPhoto)),
        ),
        if (fieldError(context, _error, 'image') != null) Notice.error(fieldError(context, _error, 'image')!),
        if (shop.privatePortfolio.isNotEmpty)
          Section(
            title: context.tr(T.pickApplicationPicture),
            children: [
              Text(context.tr(T.makePublicText), style: Theme.of(context).textTheme.bodySmall),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (var n = 0; n < shop.privatePortfolio.length; n++)
                    OutlinedButton.icon(
                      onPressed: _busy ? null : () => _publishPrivate(shop.privatePortfolio[n]),
                      icon: const Icon(Icons.public),
                      label: Text('${n + 1}'),
                    ),
                ],
              ),
            ],
          ),
      ],
    ]);
  }
}

/// A caption that saves when the field loses focus or the value is submitted.
class _CaptionField extends StatefulWidget {
  const _CaptionField({super.key, required this.initial, required this.label, required this.onSaved});

  final String initial;
  final String label;
  final void Function(String) onSaved;

  @override
  State<_CaptionField> createState() => _CaptionFieldState();
}

class _CaptionFieldState extends State<_CaptionField> {
  late final _c = TextEditingController(text: widget.initial);

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Focus(
    onFocusChange: (focused) {
      if (!focused && _c.text.trim() != widget.initial) widget.onSaved(_c.text.trim());
    },
    child: AppField(label: widget.label, controller: _c),
  );
}
