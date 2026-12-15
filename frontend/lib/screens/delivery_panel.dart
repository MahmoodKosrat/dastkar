/// Driver delivery around an order: the shop's and the Super Admin's controls, the Customer's view of
/// the Driver, and the shop's private pickup point. Buttons come from the server's `actions`.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../messaging.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'driver.dart';
import 'product_public.dart' show iqd;

/// Reads again while its screen is in front, so contact details do not outlive the permission to see them.
mixin _Watched<W extends StatefulWidget> on ConfirmedContacts<W> {
  late final int? user = session.user?.id;
  late final Poller _poller;

  bool get mine => mounted && session.user?.id == user;

  Future<void> read();

  @override
  void initState() {
    super.initState();
    // Also while something is on top: a dialog must not keep what was taken away, nor show it on return.
    // By the clock first: a sleeping phone's timer may not have run, and the read may take a while to answer.
    _poller = session.messaging.poll(() {
      expireContacts();
      return read();
    }, () => deliveryReadEvery);
  }

  @override
  void dispose() {
    session.messaging.stop(_poller);
    super.dispose();
  }

  Future<void> reload() async {
    try {
      await read();
    } on ApiError {
      // Already shown.
    }
  }
}

/// The delivery section of an order, for its shop or (with [admin]) the Super Admin.
class DeliveryPanel extends StatefulWidget {
  const DeliveryPanel({super.key, required this.session, required this.order, required this.admin, required this.onChanged});

  final Session session;
  final OrderSummary order;
  final bool admin;

  /// Something changed: the order is read again, and this with it.
  final Future<void> Function() onChanged;

  @override
  State<DeliveryPanel> createState() => _DeliveryPanelState();
}

class _DeliveryPanelState extends State<DeliveryPanel> with ConfirmedContacts, _Watched {
  @override
  Session get session => widget.session;
  DeliveryAttempts? _data;
  ApiError? _error;
  String? _message;
  bool _busy = false;
  int _asked = 0;

  int get _order => widget.order.id!;

  @override
  void didUpdateWidget(DeliveryPanel old) {
    super.didUpdateWidget(old);
    if (!identical(old.order, widget.order)) unawaited(reload());
  }

  @override
  Future<void> read() async {
    if (!mine) return;
    final asked = ++_asked;
    try {
      final data = await session.api.deliveryAttempts(_order, admin: widget.admin);
      if (!mine || asked != _asked) return;
      String? latest(DeliveryAttempts? of) => of == null || of.results.isEmpty ? null : '${of.results.last.number} ${of.results.last.state}';
      final before = _data;
      setState(() {
        confirmContacts();
        _data = data;
        _error = null;
      });
      // The Driver moved on: the order's status and buttons above are read again.
      if (before != null && latest(before) != latest(data)) unawaited(widget.onChanged());
    } on ApiError catch (error) {
      if (!mine || asked != _asked) return;
      if (error.status == 403) unawaited(session.refreshUser());
      setState(() {
        _error = error;
        if (error.status == 403 || error.status == 404) _data = null;
      });
      rethrow;
    }
  }

  Future<void> _step(String action, Map<String, Object?> body) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    String? message;
    try {
      await session.api.deliveryStep(_order, action, body, admin: widget.admin);
    } on ApiError catch (error) {
      if (!mounted || !mine) return;
      message = errorText(context, error);
    }
    if (!mine) return;
    setState(() {
      _busy = false;
      _message = message;
    });
    await widget.onChanged();
  }

  Future<void> _ask(String action, T label, String question, DeliveryAttempt a, {bool destructive = false}) async {
    final yes = await confirm(
      context,
      title: context.tr(label),
      text: question,
      action: context.tr(label),
      keep: context.tr(T.ordBack),
      icon: Icons.local_shipping_outlined,
      destructive: destructive,
    );
    if (yes && mine) await _step(action, {'attempt': a.number, if (action == 'returned') 'confirm': true});
  }

  /// The Super Admin's three: a reason, what will happen, and for cash the exact amount.
  Future<void> _exception(String action, DeliveryAttempt a) async {
    final cash = action == 'delivered' && !widget.order.simulated ? widget.order.total : null;
    final reason = await showDialog<String>(
      context: context,
      builder: (context) => _ExceptionDialog(
        title: context.tr(switch (action) {
          'delivered' => T.dlvRecord,
          'returned' => T.dlvReturned,
          _ => T.dlvWriteOff,
        }),
        points: switch (action) {
          'delivered' => [context.tr(T.dlvRecordQ)],
          'returned' => [context.tr(T.dlvReturnedQ)],
          _ => [context.tr(T.dlvWriteOffCancel), context.tr(T.dlvWriteOffStock), context.tr(T.dlvWriteOffPayment)],
        },
        cash: cash == null ? null : context.tr(T.dlvCashReceived, iqd(context, cash)),
        destructive: action == 'write-off',
      ),
    );
    if (reason == null || !mine) return;
    await _step(action, {'attempt': a.number, 'confirm': true, 'reason': reason, 'cash_iqd': ?cash});
  }

  Future<void> _choose(int attempt) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => DriverPickerScreen(session: session, order: _order, attempt: attempt, admin: widget.admin)),
    );
    if (mine) await widget.onChanged();
  }

  Future<void> _pickup() async {
    await openPickupPoint(context, session);
    if (mine) await reload();
  }

  @override
  Widget build(BuildContext context) {
    final data = _data;
    final styles = Theme.of(context).textTheme;
    if (data == null) {
      if (_error == null) return const Skeleton(cards: 1);
      return ErrorState(_error!, onRetry: reload);
    }
    // Why an order that never had a Driver cannot get one: said only where an offer would be expected.
    final waiting = widget.order.status == 'confirmed' || widget.order.status == 'preparing';
    if (data.results.isEmpty && data.blocked == 'order_not_assignable' && !waiting) return const SizedBox.shrink();
    return Section(
      title: context.tr(T.dlvDriverDelivery),
      children: [
        if (_error != null) Notice.error(errorText(context, _error!)),
        if (_message != null) Notice.error(_message!),
        if (contactsHidden && data.results.any((a) => a.workPhone != null)) ...hiddenContacts(context, reload),
        for (final a in data.results.reversed) ..._attempt(context, a),
        if (data.blocked == null)
          FilledButton.icon(
            onPressed: _busy ? null : () => _choose(data.next),
            icon: const Icon(Icons.local_shipping_outlined),
            label: Text(context.tr(T.dlvAssign)),
          )
        else if (data.blocked == 'order_not_assignable' && data.results.isEmpty)
          Text(context.tr(T.dlvNotEligible), style: styles.bodySmall)
        else if (data.blocked == 'pickup_point_required') ...[
          Notice(context.tr(widget.admin ? T.dlvPickupMissing : T.dlvPickupNeeded), tone: Tone.saffron),
          if (!widget.admin) OutlinedButton(onPressed: _pickup, child: Text(context.tr(T.pickupTitle))),
        ] else if (data.blocked != 'driver_assigned' && data.blocked != 'order_not_assignable')
          Notice(context.tr(deliveryCode(data.blocked!)), tone: Tone.saffron),
        if (_busy) const Center(child: CircularProgressIndicator()),
      ],
    );
  }

  List<Widget> _attempt(BuildContext context, DeliveryAttempt a) {
    final styles = Theme.of(context).textTheme;
    return [
      Text(context.tr(T.dlvAttempt, a.number), style: styles.titleSmall),
      Text(
        context.tr(deliveryState(a.state, a.outcome, ready: a.readyAt != null)),
        style: styles.bodyMedium?.copyWith(color: Palette.primary),
      ),
      Text(a.workPhone == null || contactsHidden ? a.driverName : '${a.driverName}  ${ltr(a.workPhone!)}'),
      if (a.failureCount > 0) Text(failureText(context, a.failureCount, a.failureReason)),
      // Goods held by someone who is no longer a Driver. The Super Admin, who may not be able to confirm a
      // return, is told at the top of the order already when the server says it is stuck for this.
      if (a.revoked && !(widget.admin && widget.order.stuckReason == 'driver_revoked'))
        Notice(context.tr(widget.admin ? T.ordStuckDriver : T.dlvHeldRevoked), tone: Tone.saffron),
      for (final action in a.actions)
        switch (action) {
          'ready' => FilledButton(
            onPressed: _busy ? null : () => _ask(action, T.dlvReady, context.tr(T.dlvReadyQ, isolated(a.driverName)), a),
            child: Text(context.tr(T.dlvReady)),
          ),
          'withdraw' => OutlinedButton(
            style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
            onPressed: _busy
                ? null
                : () => _ask(action, T.dlvWithdraw, context.tr(T.dlvWithdrawQ, isolated(a.driverName)), a, destructive: true),
            child: Text(context.tr(T.dlvWithdraw)),
          ),
          'returned' => OutlinedButton(
            onPressed: _busy
                ? null
                : () => widget.admin ? _exception(action, a) : _ask(action, T.dlvReturned, context.tr(T.dlvReturnedQ), a),
            child: Text(context.tr(T.dlvReturned)),
          ),
          'delivered' => OutlinedButton(
            onPressed: _busy ? null : () => _exception(action, a),
            child: Text(context.tr(T.dlvRecord)),
          ),
          'write_off' => OutlinedButton(
            style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
            onPressed: _busy ? null : () => _exception('write-off', a),
            child: Text(context.tr(T.dlvWriteOff)),
          ),
          _ => const SizedBox.shrink(),
        },
      const Divider(),
    ];
  }
}

/// Answers with the reason, once every requirement is met.
class _ExceptionDialog extends StatefulWidget {
  const _ExceptionDialog({required this.title, required this.points, required this.cash, required this.destructive});

  final String title;
  final List<String> points;
  final String? cash; // the statement to tick when cash was due
  final bool destructive;

  @override
  State<_ExceptionDialog> createState() => _ExceptionDialogState();
}

class _ExceptionDialogState extends State<_ExceptionDialog> {
  final _reason = TextEditingController();
  bool _received = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final reason = _reason.text.trim();
    return AlertDialog(
      title: Text(widget.title),
      content: SizedBox(
        width: 400,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 10,
            children: [
              for (final point in widget.points) Text(point),
              // Not `ordReason`: that one is read by the Customer, this one is not.
              AppField(label: context.tr(T.auditReason), controller: _reason, maxLines: 3, onChanged: (_) => setState(() {})),
              Text(context.tr(T.dlvReasonNote), style: Theme.of(context).textTheme.bodySmall),
              if (widget.cash != null)
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  controlAffinity: ListTileControlAffinity.leading,
                  title: Text(widget.cash!),
                  value: _received,
                  onChanged: (v) => setState(() => _received = v ?? false),
                ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr(T.ordBack))),
        FilledButton(
          style: widget.destructive ? FilledButton.styleFrom(backgroundColor: Palette.danger) : null,
          onPressed: reason.isEmpty || (widget.cash != null && !_received)
              ? null
              : () => Navigator.pop(context, reason.length > 500 ? reason.substring(0, 500) : reason),
          child: Text(widget.title),
        ),
      ],
    );
  }
}

/// Choosing whom to offer the delivery to: a name is all there is to see.
class DriverPickerScreen extends StatefulWidget {
  const DriverPickerScreen({super.key, required this.session, required this.order, required this.attempt, required this.admin});

  final Session session;
  final int order;
  final int attempt;
  final bool admin;

  @override
  State<DriverPickerScreen> createState() => _DriverPickerScreenState();
}

class _DriverPickerScreenState extends State<DriverPickerScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  final _search = TextEditingController();
  List<({String ref, String name})>? _drivers;
  ApiError? _error;
  String? _message;
  bool _busy = false;
  int _asked = 0;

  bool get _mine => mounted && session.user?.id == _user;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  /// Only on a submitted search: the directory is limited to a few reads an hour.
  Future<void> _load() async {
    final asked = ++_asked;
    setState(() {
      _drivers = null;
      _error = null;
    });
    try {
      final drivers = await session.api.driverDirectory(widget.order, admin: widget.admin, search: _search.text);
      if (!_mine || asked != _asked) return;
      setState(() => _drivers = drivers);
    } on ApiError catch (error) {
      if (!_mine || asked != _asked) return;
      setState(() => _error = error);
    }
  }

  Future<void> _offer(({String ref, String name}) driver) async {
    final yes = await confirm(
      context,
      title: context.tr(T.dlvOffer),
      text: context.tr(T.dlvOfferQ, isolated(driver.name)),
      action: context.tr(T.dlvOffer),
      keep: context.tr(T.ordBack),
      icon: Icons.local_shipping_outlined,
      destructive: false,
    );
    if (!yes || !mounted || !_mine || _busy) return;
    final navigator = Navigator.of(context);
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      await session.api.offerDelivery(widget.order, driver.ref, widget.attempt, admin: widget.admin);
      if (_mine) navigator.pop();
    } on ApiError catch (error) {
      if (!_mine) return;
      // The number this offer was for is taken: the order screen reads the new state.
      if (error.code == 'delivery_changed') return navigator.pop();
      setState(() {
        _busy = false;
        _message = errorText(context, error);
      });
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => Scaffold(
      appBar: AppBar(title: Text(context.tr(T.dlvAssign))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 720,
          children: session.user?.id != _user
              ? const []
              : [
                  AppField(
                    label: context.tr(T.dlvSearchHint),
                    controller: _search,
                    icon: Icons.search,
                    onSubmitted: _load,
                  ),
                  if (_message != null) Notice.error(_message!),
                  if (_busy) const Center(child: CircularProgressIndicator()),
                  if (_error != null)
                    ErrorState(_error!, onRetry: _load)
                  else if (_drivers == null)
                    const Skeleton(cards: 2)
                  else if (_drivers!.isEmpty)
                    MessageState(icon: Icons.local_shipping_outlined, title: context.tr(T.dlvNoDrivers))
                  else
                    for (final d in _drivers!)
                      Card(
                        child: ListTile(
                          leading: const Icon(Icons.person_outline),
                          title: Text(d.name),
                          onTap: _busy ? null : () => _offer(d),
                        ),
                      ),
                ],
        ),
      ),
    ),
  );
}

/// The Customer's own order: who carries it, while the server says they may know.
class CustomerDeliveryCard extends StatefulWidget {
  const CustomerDeliveryCard({super.key, required this.session, required this.order});

  final Session session;
  final OrderSummary order;

  @override
  State<CustomerDeliveryCard> createState() => _CustomerDeliveryCardState();
}

class _CustomerDeliveryCardState extends State<CustomerDeliveryCard> with ConfirmedContacts, _Watched {
  @override
  Session get session => widget.session;
  CustomerDelivery? _delivery;
  int _asked = 0;

  @override
  void didUpdateWidget(CustomerDeliveryCard old) {
    super.didUpdateWidget(old);
    if (!identical(old.order, widget.order)) unawaited(reload());
  }

  @override
  Future<void> read() async {
    if (!mine) return;
    final asked = ++_asked;
    try {
      final delivery = await session.api.customerDelivery(widget.order.id!);
      if (!mine || asked != _asked) return;
      setState(() {
        confirmContacts();
        _delivery = delivery;
      });
    } on ApiError {
      // Whatever went wrong, a name and phone that cannot be confirmed are not shown.
      if (!mine || asked != _asked) return;
      setState(() => _delivery = null);
      rethrow;
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = _delivery;
    if (d == null) return const SizedBox.shrink();
    return Section(
      title: context.tr(T.dlvTitle),
      children: [
        Text(
          context.tr(switch (d.state) {
            'failed' => T.dlvCustFailed,
            'returned' => T.dlvCustReturned,
            'interrupted' => T.dlvCustInterrupted,
            _ => T.dlvCustOnWay,
          }),
        ),
        if (contactsHidden && d.driverName != null)
          ...hiddenContacts(context, reload)
        else ...[
          if (d.driverName != null) Text('${context.tr(T.driver)}: ${d.driverName}'),
          if (d.workPhone != null) Text(ltr(d.workPhone!)),
        ],
      ],
    );
  }
}

Future<void> openPickupPoint(BuildContext context, Session session) =>
    Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => PickupPointScreen(session: session)));

/// Where a Driver collects the shop's packages: private, and never part of the public shop.
class PickupPointScreen extends StatefulWidget {
  const PickupPointScreen({super.key, required this.session});

  final Session session;

  @override
  State<PickupPointScreen> createState() => _PickupPointScreenState();
}

class _PickupPointScreenState extends State<PickupPointScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  final _city = TextEditingController();
  final _district = TextEditingController();
  final _address = TextEditingController();
  final _directions = TextEditingController();
  bool _loaded = false;
  bool _busy = false;
  ApiError? _loadError;
  ApiError? _saveError;

  bool get _mine => mounted && session.user?.id == _user;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  @override
  void dispose() {
    for (final c in [_city, _district, _address, _directions]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loadError = null);
    try {
      final point = await session.api.pickupPoint();
      if (!_mine) return;
      setState(() {
        _city.text = point?['city'] as String? ?? '';
        _district.text = point?['district'] as String? ?? '';
        _address.text = point?['address'] as String? ?? '';
        _directions.text = point?['directions'] as String? ?? '';
        _loaded = true;
      });
    } on ApiError catch (error) {
      if (!_mine) return;
      setState(() => _loadError = error);
    }
  }

  Future<void> _save() async {
    if (_busy) return;
    final navigator = Navigator.of(context);
    final messenger = ScaffoldMessenger.of(context);
    final saved = context.tr(T.saved);
    setState(() {
      _busy = true;
      _saveError = null;
    });
    try {
      await session.api.savePickupPoint({
        'city': _city.text.trim(),
        'district': _district.text.trim(),
        'address': _address.text.trim(),
        'directions': _directions.text.trim(),
      });
      if (!_mine) return;
      messenger.showSnackBar(SnackBar(content: Text(saved)));
      navigator.pop();
    } on ApiError catch (error) {
      if (!_mine) return;
      setState(() {
        _busy = false;
        _saveError = error;
      });
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => Scaffold(
      appBar: AppBar(title: Text(context.tr(T.pickupTitle))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 560,
          children: session.user?.id != _user
              ? const []
              : [
                  Notice(context.tr(T.pickupPrivate), icon: Icons.lock_outline),
                  if (_loadError != null)
                    ErrorState(_loadError!, onRetry: _load)
                  else if (!_loaded)
                    const Skeleton(cards: 2)
                  else ...[
                    for (final (label, controller, field, lines) in [
                      (T.addrCity, _city, 'city', 1),
                      (T.addrDistrict, _district, 'district', 1),
                      (T.addrDetails, _address, 'address', 2),
                      (T.dlvDirections, _directions, 'directions', 2),
                    ])
                      AppField(
                        label: context.tr(label),
                        controller: controller,
                        maxLines: lines,
                        errorText: fieldError(context, _saveError, field),
                      ),
                    if (_saveError != null) Notice.error(errorText(context, _saveError!)),
                    BusyButton(label: context.tr(T.save), busy: _busy, onPressed: _save),
                  ],
                ],
        ),
      ),
    ),
  );
}
