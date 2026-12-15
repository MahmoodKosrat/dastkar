/// The Driver's workspace: availability and work phone, offers, deliveries in hand and history. What
/// may be done comes from the server (`actions`), and only what it sends is shown: the recipient
/// appears from collection and goes when the delivery closes or is taken away.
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
import 'home.dart' show accountCard;
import 'product_public.dart' show iqd;

/// How often an open delivery is read again, so a withdrawal or revocation does not stay on screen.
const deliveryReadEvery = Duration(seconds: 30);

/// How long private contacts stay on screen without the server confirming them again: long enough for one
/// failed read and its retry, short enough that a withdrawn permission does not linger.
const contactsFor = Duration(seconds: 90);

/// Contacts are shown only while recently confirmed, whatever stopped the reads: no network, a screen on top
/// of this one, or a sleeping phone.
mixin ConfirmedContacts<W extends StatefulWidget> on State<W> {
  Session get session;
  Timer? _expiry;
  DateTime? _confirmedAt;
  bool contactsHidden = false;

  /// After a read or a step the server answered.
  void confirmContacts() {
    _confirmedAt = session.messaging.now();
    contactsHidden = false;
    _expiry?.cancel();
    _expiry = Timer(contactsFor, _hideContacts);
  }

  /// By the clock too: a sleeping phone's timer may not have run.
  void expireContacts() {
    final at = _confirmedAt;
    if (at != null && !contactsHidden && session.messaging.now().difference(at) >= contactsFor) _hideContacts();
  }

  void _hideContacts() {
    if (mounted) setState(() => contactsHidden = true);
  }

  @override
  void dispose() {
    _expiry?.cancel();
    super.dispose();
  }
}

/// Says why contacts are missing and asks again.
List<Widget> hiddenContacts(BuildContext context, VoidCallback onRetry) => [
  Notice(context.tr(T.dlvHidden), tone: Tone.saffron, icon: Icons.lock_clock_outlined),
  OutlinedButton(onPressed: onRetry, child: Text(context.tr(T.retry))),
];

T deliveryState(String state, String outcome, {bool ready = false}) => switch (state) {
  'offered' => T.dlvOffered,
  'accepted' => ready ? T.dlvReadyState : T.dlvAccepted,
  'collected' => T.dlvCollected,
  _ => switch (outcome) {
    'declined' => T.dlvDeclined,
    'released' => T.dlvReleased,
    'withdrawn' => T.dlvWithdrawn,
    'order_cancelled' => T.ordCancelledState,
    'revoked' => T.dlvRevoked,
    'delivered' => T.ordDelivered,
    'returned' => T.dlvReturnedState,
    _ => T.dlvLost,
  },
};

const failureReasons = {
  'unreachable': T.failUnreachable,
  'wrong_address': T.failAddress,
  'refused': T.failRefused,
  'damaged': T.failDamaged,
  'lost': T.failLost,
  'other': T.failOther,
};

/// "Failed tries: 2" and why the last one failed.
String failureText(BuildContext context, int count, String reason) =>
    '${context.tr(T.dlvFailures, count)}\n${context.tr(failureReasons[reason] ?? T.failOther)}';

/// "Ankawa, Erbil", with the comma of the language being read.
String _place(BuildContext context, String district, String city) =>
    '$district${context.appLanguage == AppLanguage.en ? ', ' : '، '}$city';

class DriverHome extends StatefulWidget {
  const DriverHome({super.key, required this.session, required this.onProfile});

  final Session session;
  final VoidCallback onProfile;

  @override
  State<DriverHome> createState() => _DriverHomeState();
}

class _DriverHomeState extends State<DriverHome> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  final _phone = TextEditingController();

  DriverProfileData? _profile;
  ApiError? _profileError;
  String? _message; // why the last change was refused
  bool _busy = false;
  bool _editing = false;
  bool _agreed = false;

  String _tab = 'offers';
  List<DriverDelivery> _rows = const [];
  int _count = 0;
  int _page = 0;
  int _failedPage = 1;
  bool _more = false;
  bool _loading = true;
  ApiError? _error;
  int _askedList = 0;
  int _askedProfile = 0;

  bool get _mine => mounted && session.user?.id == _user;

  @override
  void initState() {
    super.initState();
    unawaited(_refresh());
  }

  @override
  void dispose() {
    _phone.dispose();
    super.dispose();
  }

  Future<void> _refresh() async {
    await Future.wait([_loadProfile(), _load(1)]);
  }

  /// A refusal means the role may be gone: the session asks, and the app drops these screens.
  void _refused(ApiError error) {
    if (error.status == 403) unawaited(session.refreshUser());
  }

  Future<void> _loadProfile() async {
    final asked = ++_askedProfile;
    try {
      final profile = await session.api.driverProfile();
      if (!_mine || asked != _askedProfile) return;
      setState(() {
        _profile = profile;
        _profileError = null;
      });
    } on ApiError catch (error) {
      if (!_mine || asked != _askedProfile) return;
      _refused(error);
      setState(() {
        _profileError = error;
        if (error.status == 403) _profile = null;
      });
    }
  }

  Future<void> _load(int page) async {
    final asked = ++_askedList;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await session.api.driverDeliveries(_tab, page: page);
      if (!_mine || asked != _askedList) return;
      setState(() {
        final seen = {if (page > 1) for (final d in _rows) d.id};
        _rows = [if (page > 1) ..._rows, ...data.results.where((d) => !seen.contains(d.id))];
        _count = data.count;
        _page = page;
        _more = data.hasNext;
        _loading = false;
      });
    } on ApiError catch (error) {
      if (!_mine || asked != _askedList) return;
      _refused(error);
      setState(() {
        _error = error;
        _failedPage = page;
        _loading = false;
        if (error.status == 403) _rows = const [];
      });
    }
  }

  void _show(String tab) {
    setState(() {
      _tab = tab;
      _rows = const [];
      _count = 0;
      _more = false;
    });
    unawaited(_load(1));
  }

  Future<void> _save(Map<String, Object?> changes) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final profile = await session.api.saveDriverProfile(changes);
      if (!_mine) return;
      _askedProfile++; // an earlier read must not put the old value back
      setState(() {
        _profile = profile;
        _editing = false;
        _agreed = false;
        _busy = false;
      });
    } on ApiError catch (error) {
      if (!_mine) return;
      _refused(error);
      setState(() {
        _message = error.fieldCodes['work_phone']?.contains('required') == false
            ? context.tr(T.phoneInvalid, phoneExample)
            : errorText(context, error);
        _busy = false;
      });
      await _loadProfile();
    }
  }

  Future<void> _open(DriverDelivery row) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => DriverDeliveryScreen(session: session, id: row.id)),
    );
    if (_mine) await _refresh();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) {
      final user = session.user;
      if (user == null || user.id != _user) return const SizedBox.shrink();
      return RefreshIndicator(
        onRefresh: _refresh,
        child: PageBody(
          maxWidth: 720,
          physics: const AlwaysScrollableScrollPhysics(),
          children: [
            RoleTags(user),
            ..._availability(context),
            SegmentedButton<String>(
              segments: [
                ButtonSegment(value: 'offers', label: Text(context.tr(T.drvOffers))),
                ButtonSegment(value: 'active', label: Text(context.tr(T.ordActive))),
                ButtonSegment(value: 'history', label: Text(context.tr(T.history))),
              ],
              selected: {_tab},
              showSelectedIcon: false,
              onSelectionChanged: (s) => _show(s.first),
            ),
            Align(
              alignment: AlignmentDirectional.centerEnd,
              child: IconButton(
                tooltip: context.tr(T.ordRefresh),
                onPressed: _loading ? null : _refresh,
                icon: const Icon(Icons.refresh),
              ),
            ),
            if (_tab == 'active' && _count > 0) Notice(context.tr(T.drvInHand, _count)),
            if (_loading && _rows.isEmpty) const Skeleton(cards: 2),
            if (_error != null) ErrorState(_error!, onRetry: () => _load(_failedPage)),
            for (final row in _rows) _card(context, row),
            if (!_loading && _error == null && _rows.isEmpty)
              MessageState(
                icon: Icons.local_shipping_outlined,
                title: context.tr(switch (_tab) {
                  'offers' => T.drvNoOffers,
                  'active' => T.drvNoActive,
                  _ => T.drvNoHistory,
                }),
              ),
            if (_more)
              Center(
                child: OutlinedButton(
                  onPressed: _loading ? null : () => _load(_page + 1),
                  child: Text(context.tr(T.loadMore)),
                ),
              ),
            accountCard(context, widget.onProfile),
          ],
        ),
      );
    },
  );

  List<Widget> _availability(BuildContext context) {
    final profile = _profile;
    if (profile == null) {
      return [_profileError == null ? const Skeleton(cards: 1) : ErrorState(_profileError!, onRetry: _loadProfile)];
    }
    final entering = _editing || profile.workPhone.isEmpty;
    return [
      if (profile.blocked) Notice(context.tr(T.drvBlocked), tone: Tone.saffron),
      Section(
        children: [
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(context.tr(T.drvAvailable)),
            subtitle: Text(context.tr(profile.workPhone.isEmpty ? T.drvNoPhone : T.drvAvailableNote)),
            value: profile.available,
            onChanged: _busy || (!profile.available && (profile.blocked || profile.workPhone.isEmpty))
                ? null
                : (on) => _save({'available': on}),
          ),
          Text(context.tr(T.drvWorkPhone), style: Theme.of(context).textTheme.titleSmall),
          if (!entering) ...[
            Text(ltr(profile.workPhone)),
            Wrap(
              spacing: 8,
              children: [
                TextButton(
                  onPressed: _busy ? null : () => setState(() => _editing = true),
                  child: Text(context.tr(T.drvPhoneChange)),
                ),
                TextButton(
                  // Availability needs a number, so removing it also turns availability off.
                  onPressed: _busy ? null : () => _save({'work_phone': '', 'available': false}),
                  child: Text(context.tr(T.drvPhoneRemove)),
                ),
              ],
            ),
          ] else ...[
            AppField(
              label: context.tr(T.drvWorkPhone),
              controller: _phone,
              latin: true,
              keyboard: TextInputType.phone,
              hint: phoneExample,
              onChanged: (_) => setState(() {}),
            ),
            Notice(context.tr(T.drvPhoneConsent)),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              controlAffinity: ListTileControlAffinity.leading,
              title: Text(context.tr(T.drvPhoneAccept)),
              value: _agreed,
              onChanged: (v) => setState(() => _agreed = v ?? false),
            ),
            BusyButton(
              label: context.tr(T.save),
              busy: _busy,
              onPressed: _agreed && _phone.text.trim().isNotEmpty
                  ? () => _save({'work_phone': _phone.text.trim(), 'accept_work_phone': true})
                  : null,
            ),
            if (profile.workPhone.isNotEmpty)
              TextButton(onPressed: () => setState(() => _editing = false), child: Text(context.tr(T.cancel))),
          ],
          if (_message != null) Notice.error(_message!),
        ],
      ),
    ];
  }

  Widget _card(BuildContext context, DriverDelivery d) {
    final styles = Theme.of(context).textTheme;
    return Card(
      key: ValueKey(d.id),
      child: InkWell(
        onTap: () => _open(d),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              Row(
                spacing: 12,
                children: [
                  Expanded(child: Text(d.shopName, style: styles.titleMedium)),
                  Text(ltr(d.number)),
                ],
              ),
              Text(
                context.tr(deliveryState(d.state, d.outcome, ready: d.readyAt != null)),
                style: styles.titleSmall?.copyWith(color: Palette.primary),
              ),
              Text(_place(context, d.dropoffDistrict, d.dropoffCity)),
              if (d.cash != null) Text(d.cash! > 0 ? '${context.tr(T.dlvCash)}: ${iqd(context, d.cash!)}' : context.tr(T.dlvPrepaid)),
            ],
          ),
        ),
      ),
    );
  }
}

/// One delivery, read again while it is in front.
class DriverDeliveryScreen extends StatefulWidget {
  const DriverDeliveryScreen({super.key, required this.session, required this.id});

  final Session session;
  final int id;

  @override
  State<DriverDeliveryScreen> createState() => _DriverDeliveryScreenState();
}

class _DriverDeliveryScreenState extends State<DriverDeliveryScreen> with ConfirmedContacts {
  @override
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  late final Poller _poller;

  DriverDelivery? _delivery;
  ApiError? _loadError;
  bool _gone = false; // withdrawn, revoked or never the Driver's
  bool _busy = false;
  String? _message;
  int _asked = 0;

  /// A step that got no answer. It is sent again exactly as it was, so it can never count twice.
  ({String action, Map<String, Object?> body})? _unanswered;

  bool get _mine => mounted && session.user?.id == _user;

  @override
  void initState() {
    super.initState();
    _poller = session.messaging.poll(_tick, () => deliveryReadEvery);
  }

  @override
  void dispose() {
    session.messaging.stop(_poller);
    super.dispose();
  }

  /// Also behind a dialog: what it covers may have been taken away meanwhile.
  Future<void> _tick() => _load();

  void _show(DriverDelivery next) {
    confirmContacts();
    _delivery = next;
    _gone = false;
    _loadError = null;
    final waiting = _unanswered;
    if (waiting == null) return;
    final done = next.state == 'closed' ||
        (waiting.action == 'fail'
            ? next.failureCount >= (waiting.body['failure'] as int)
            : !next.actions.contains(waiting.action));
    if (done) {
      _unanswered = null;
      _message = null;
    }
  }

  /// Nothing private stays on screen once the server no longer allows it.
  void _drop(ApiError error) {
    if (error.status == 403) unawaited(session.refreshUser());
    if (error.status != 403 && error.status != 404) return;
    _delivery = null;
    _unanswered = null;
    _gone = true;
  }

  Future<void> _load() async {
    expireContacts();
    if (!_mine || _busy) return;
    final asked = ++_asked;
    try {
      final next = await session.api.driverDelivery(widget.id);
      if (!_mine || asked != _asked) return;
      setState(() => _show(next));
    } on ApiError catch (error) {
      if (!_mine || asked != _asked) return;
      setState(() {
        _drop(error);
        _loadError = _gone ? null : error;
      });
      rethrow; // the poller waits longer after a failure
    }
  }

  Future<void> _reload() async {
    try {
      await _load();
    } on ApiError {
      // Already shown.
    }
  }

  Future<void> _step(String action, [Map<String, Object?> body = const {}]) async {
    if (_busy) return;
    final asked = ++_asked;
    setState(() {
      _busy = true;
      _message = null;
      _unanswered = null;
    });
    try {
      final next = await session.api.driverStep(widget.id, action, body);
      if (!_mine || asked != _asked) return;
      setState(() {
        _show(next);
        _busy = false;
      });
    } on ApiError catch (error) {
      if (!_mine || asked != _asked) return;
      setState(() {
        _busy = false;
        _drop(error);
        if (_gone) return;
        _message = errorText(context, error);
        if (error.code == ApiError.network || error.code == 'server_error') {
          _unanswered = (action: action, body: body);
        }
      });
      if (!_gone) await _reload();
    }
  }

  Future<void> _ask(String action, T label, String question, {bool destructive = false, Map<String, Object?> body = const {}}) async {
    final yes = await confirm(
      context,
      title: context.tr(label),
      text: question,
      action: context.tr(label),
      keep: context.tr(T.ordBack),
      icon: Icons.local_shipping_outlined,
      destructive: destructive,
    );
    if (yes && _mine) await _step(action, body);
  }

  Future<void> _report(DriverDelivery d) async {
    final next = d.failureCount + 1;
    final reason = await showDialog<String>(context: context, builder: (_) => const _FailureDialog());
    if (reason != null && _mine) await _step('fail', {'failure': next, 'reason': reason});
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => Scaffold(
      appBar: AppBar(
        title: Text(context.tr(T.dlvTitle)),
        actions: [
          IconButton(tooltip: context.tr(T.ordRefresh), onPressed: _busy ? null : _reload, icon: const Icon(Icons.refresh)),
        ],
      ),
      body: SafeArea(
        top: false,
        child: RefreshIndicator(
          onRefresh: _reload,
          child: PageBody(
            maxWidth: 720,
            physics: const AlwaysScrollableScrollPhysics(),
            children: session.user?.id != _user
                ? const []
                : [
                    if (_gone)
                      MessageState(icon: Icons.lock_outline, tone: Tone.neutral, title: context.tr(T.dlvUnavailable)),
                    if (_loadError != null) ErrorState(_loadError!, onRetry: _reload),
                    if (_delivery != null)
                      ..._details(context, _delivery!)
                    else if (!_gone && _loadError == null)
                      const Skeleton(),
                  ],
          ),
        ),
      ),
    ),
  );

  List<Widget> _details(BuildContext context, DriverDelivery d) {
    final styles = Theme.of(context).textTheme;
    // Unconfirmed for too long: districts stay, addresses, names and phones go.
    final pickup = d.pickup;
    final recipient = contactsHidden ? null : d.recipient;
    final cash = d.cash ?? 0;
    String part(Map<String, dynamic> from, String key) => from[key] as String? ?? '';
    return [
      Text(ltr(d.number), style: styles.headlineSmall, textAlign: TextAlign.center),
      Text(d.shopName, textAlign: TextAlign.center),
      Text(
        context.tr(deliveryState(d.state, d.outcome, ready: d.readyAt != null)),
        style: styles.titleMedium,
        textAlign: TextAlign.center,
      ),
      if (d.state == 'accepted')
        Notice(context.tr(d.readyAt == null ? T.dlvAwaitReady : T.dlvReadyNow), tone: Tone.saffron),
      if (d.failureCount > 0) Notice(failureText(context, d.failureCount, d.failureReason), tone: Tone.saffron),
      if (contactsHidden && d.state != 'closed') ...hiddenContacts(context, _reload),
      if (pickup != null)
        Section(
          title: context.tr(T.dlvPickupFrom),
          children: [
            Text(_place(context, part(pickup, 'district'), part(pickup, 'city'))),
            if (!contactsHidden) ...[
              if (part(pickup, 'address').isNotEmpty) Text(part(pickup, 'address')),
              if (part(pickup, 'directions').isNotEmpty) Text('${context.tr(T.dlvDirections)}: ${part(pickup, 'directions')}'),
              if (d.shopPhone != null) Text('${context.tr(T.dlvShopPhone)}: ${ltr(d.shopPhone!)}'),
            ],
          ],
        ),
      Section(
        title: context.tr(T.dlvDropoff),
        children: [
          Text(_place(context, d.dropoffDistrict, d.dropoffCity)),
          if (recipient != null) ...[
            Text('${context.tr(T.dlvRecipient)}: ${part(recipient, 'name')}'),
            Text(ltr(part(recipient, 'phone'))),
            Text(part(recipient, 'details')),
          ] else if (d.state != 'closed' && d.recipient == null)
            Text(context.tr(T.dlvRecipientLater), style: styles.bodySmall),
        ],
      ),
      if (d.itemCount != null)
        Section(
          title: context.tr(T.dlvItems, d.itemCount),
          children: [
            for (final i in d.items) Text('${ltr('${i.quantity}')} × ${i.title ?? context.tr(T.dlvCustomItem)}'),
          ],
        ),
      if (d.cash != null)
        Notice(cash > 0 ? '${context.tr(T.dlvCash)}: ${iqd(context, cash)}' : context.tr(T.dlvPrepaid), tone: Tone.saffron),
      if (d.cashConfirmed != null) Text('${context.tr(T.dlvCashConfirmed)}: ${iqd(context, d.cashConfirmed!)}'),
      if (_message != null) Notice.error(_message!),
      if (_unanswered case final waiting?)
        BusyButton(label: context.tr(T.retry), busy: _busy, onPressed: () => _step(waiting.action, waiting.body)),
      if (_busy) const Center(child: CircularProgressIndicator()),
      for (final action in d.actions)
        switch (action) {
          'accept' => FilledButton(
            onPressed: _busy ? null : () => _ask(action, T.dlvAccept, context.tr(T.dlvAcceptQ, d.number)),
            child: Text(context.tr(T.dlvAccept)),
          ),
          'decline' => _danger(T.dlvDecline, () => _ask(action, T.dlvDecline, context.tr(T.dlvDeclineQ), destructive: true)),
          'release' => _danger(T.dlvRelease, () => _ask(action, T.dlvRelease, context.tr(T.dlvDeclineQ), destructive: true)),
          'collect' => FilledButton(
            onPressed: _busy ? null : () => _ask(action, T.dlvCollect, context.tr(T.dlvCollectQ)),
            child: Text(context.tr(T.dlvCollect)),
          ),
          'deliver' => FilledButton(
            onPressed: _busy
                ? null
                : () => _ask(
                    action,
                    T.dlvDeliver,
                    cash > 0 ? context.tr(T.dlvCashQ, iqd(context, cash)) : context.tr(T.dlvPrepaidQ),
                    // A prepaid order takes no amount, not even zero.
                    body: {if (cash > 0) 'cash_iqd': cash},
                  ),
            child: Text(context.tr(T.dlvDeliver)),
          ),
          'fail' => OutlinedButton(onPressed: _busy ? null : () => _report(d), child: Text(context.tr(T.dlvFail))),
          _ => const SizedBox.shrink(),
        },
    ];
  }

  Widget _danger(T label, VoidCallback onPressed) => OutlinedButton(
    style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
    onPressed: _busy ? null : onPressed,
    child: Text(context.tr(label)),
  );
}

class _FailureDialog extends StatefulWidget {
  const _FailureDialog();

  @override
  State<_FailureDialog> createState() => _FailureDialogState();
}

class _FailureDialogState extends State<_FailureDialog> {
  String? _reason;

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(context.tr(T.dlvFailTitle)),
    content: SizedBox(
      width: 400,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(context.tr(T.dlvFailNote)),
            RadioGroup<String>(
              groupValue: _reason,
              onChanged: (v) => setState(() => _reason = v),
              child: Column(
                children: [
                  for (final entry in failureReasons.entries)
                    RadioListTile<String>(value: entry.key, title: Text(context.tr(entry.value))),
                ],
              ),
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr(T.ordBack))),
      FilledButton(
        onPressed: _reason == null ? null : () => Navigator.pop(context, _reason),
        child: Text(context.tr(T.dlvFailSend)),
      ),
    ],
  );
}
