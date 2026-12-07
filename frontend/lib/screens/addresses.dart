/// Saved delivery addresses of the signed-in account: at most five, one of them the default.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';

const maxAddresses = 5;

class AddressesScreen extends StatefulWidget {
  const AddressesScreen({super.key, required this.session});

  final Session session;

  @override
  State<AddressesScreen> createState() => _AddressesScreenState();
}

class _AddressesScreenState extends State<AddressesScreen> {
  int _version = 0;
  bool _busy = false;

  Future<void> _form([Address? address]) async {
    final saved = await Navigator.of(context).push<bool>(
      MaterialPageRoute(builder: (_) => AddressForm(session: widget.session, address: address)),
    );
    if (saved == true && mounted) setState(() => _version++);
  }

  Future<void> _do(Future<void> Function() action) async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _busy = true);
    try {
      await action();
    } on ApiError catch (error) {
      if (mounted) messenger.showSnackBar(SnackBar(content: Text(errorText(context, error))));
    }
    if (mounted) {
      setState(() {
        _busy = false;
        _version++;
      });
    }
  }

  Future<void> _delete(Address a) async {
    final yes = await confirm(
      context,
      title: context.tr(T.addrDeleteQ),
      subject: a.recipientName,
      action: context.tr(T.addrDelete),
      keep: context.tr(T.cancel),
      icon: Icons.delete_outline,
    );
    if (yes && mounted) await _do(() => widget.session.api.deleteAddress(a.id));
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.addrTitle))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 720,
        children: [
          Loader<List<Address>>(
            key: ValueKey(_version),
            session: widget.session,
            load: widget.session.api.addresses,
            builder: (context, addresses, _) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 10,
              children: [
                if (addresses.isEmpty) MessageState(icon: Icons.location_on_outlined, title: context.tr(T.addrNone)),
                for (final a in addresses)
                  Section(
                    children: [
                      Text(a.recipientName, style: Theme.of(context).textTheme.titleMedium),
                      Text(ltr(a.phone)),
                      Text([a.details, a.district, a.city].join(' · ')),
                      if (a.isDefault) Tag(context.tr(T.addrDefault), tone: Tone.success),
                      Wrap(
                        spacing: 8,
                        children: [
                          if (!a.isDefault)
                            TextButton(
                              onPressed: _busy
                                  ? null
                                  : () => _do(() => widget.session.api.saveAddress(a.id, {'is_default': true})),
                              child: Text(context.tr(T.addrMakeDefault)),
                            ),
                          TextButton(onPressed: _busy ? null : () => _form(a), child: Text(context.tr(T.addrEdit))),
                          TextButton(onPressed: _busy ? null : () => _delete(a), child: Text(context.tr(T.addrDelete))),
                        ],
                      ),
                    ],
                  ),
                if (addresses.length >= maxAddresses) Text(context.tr(T.addrLimit)),
                FilledButton.icon(
                  onPressed: addresses.length >= maxAddresses ? null : _form,
                  icon: const Icon(Icons.add),
                  label: Text(context.tr(T.addrAdd)),
                ),
              ],
            ),
          ),
        ],
      ),
    ),
  );
}

class AddressForm extends StatefulWidget {
  const AddressForm({super.key, required this.session, this.address});

  final Session session;
  final Address? address;

  @override
  State<AddressForm> createState() => _AddressFormState();
}

class _AddressFormState extends State<AddressForm> {
  late final _fields = {
    'recipient_name': (T.addrRecipient, TextEditingController(text: widget.address?.recipientName)),
    'phone': (T.phone, TextEditingController(text: widget.address?.phone)),
    'city': (T.addrCity, TextEditingController(text: widget.address?.city)),
    'district': (T.addrDistrict, TextEditingController(text: widget.address?.district)),
    'details': (T.addrDetails, TextEditingController(text: widget.address?.details)),
  };
  late bool _default = widget.address?.isDefault ?? false;
  ApiError? _error;
  bool _busy = false;

  @override
  void dispose() {
    for (final (_, controller) in _fields.values) {
      controller.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    final navigator = Navigator.of(context);
    try {
      await widget.session.api.saveAddress(widget.address?.id, {
        for (final e in _fields.entries) e.key: e.value.$2.text.trim(),
        // Only ever switched on here: another address must be chosen to switch it off.
        if (_default) 'is_default': true,
      });
      if (mounted) navigator.pop(true);
    } on ApiError catch (error) {
      if (mounted) {
        setState(() {
          _error = error;
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(widget.address == null ? T.addrAdd : T.addrEdit))),
    body: SafeArea(
      top: false,
      child: PageBody(
        children: [
          if (_error != null) Notice.error(errorText(context, _error!)),
          for (final e in _fields.entries)
            AppField(
              label: context.tr(e.value.$1),
              controller: e.value.$2,
              latin: e.key == 'phone',
              keyboard: e.key == 'phone' ? TextInputType.phone : null,
              errorText: fieldError(context, _error, e.key),
            ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(context.tr(T.addrDefault)),
            value: _default,
            onChanged: widget.address?.isDefault ?? false ? null : (v) => setState(() => _default = v),
          ),
          BusyButton(label: context.tr(T.save), busy: _busy, onPressed: _save),
        ],
      ),
    ),
  );
}
