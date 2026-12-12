/// Custom requests as the Artisan's shop receives them: the tabs, one request, and the quotation form.
/// What may be done comes from the server (`actions`); it checks everything again.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'chat.dart';
import 'custom_requests.dart';
import 'orders.dart' show OrderScreen, ReasonDialog;
import 'product_public.dart' show iqd;

String shopCustomError(BuildContext context, ApiError e) =>
    const ['quote_changed', 'quote_expired', 'quote_withdrawn', 'quote_limit', 'request_expiring', 'request_expired', 'request_declined', 'request_withdrawn', 'invalid_transition']
            .any((c) => e.code == c)
        ? context.tr(T.csErrChanged)
        : customError(context, e);

class ShopCustomRequestsScreen extends StatefulWidget {
  const ShopCustomRequestsScreen({super.key, required this.session});

  final Session session;

  @override
  State<ShopCustomRequestsScreen> createState() => _ShopCustomRequestsScreenState();
}

class _ShopCustomRequestsScreenState extends State<ShopCustomRequestsScreen> {
  @override
  void initState() {
    super.initState();
    // Opening the list is seeing the shop's updates: only this account's, only this audience's.
    if (widget.session.user != null) {
      unawaited(widget.session.api.markNotificationsRead(scope: 'shop_custom').catchError((_) {}));
    }
  }

  @override
  Widget build(BuildContext context) {
    final tabs = [('new', T.csNew, T.csNoNew), ('quoted', T.csQuoted, T.csNoQuoted), ('closed', T.crClosed, T.crNoClosed)];
    return DefaultTabController(
      length: tabs.length,
      child: Scaffold(
        appBar: AppBar(
          title: Text(context.tr(T.csTitle)),
          bottom: TabBar(tabs: [for (final t in tabs) Tab(text: context.tr(t.$2))]),
        ),
        body: SafeArea(
          top: false,
          child: TabBarView(
            children: [
              for (final t in tabs)
                CustomRequestList(
                  session: widget.session,
                  load: (page) => widget.session.api.shopCustomRequests(t.$1, page: page),
                  detail: (r) => ShopCustomRequestScreen(session: widget.session, id: r.id),
                  empty: t.$3,
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class ShopCustomRequestScreen extends StatefulWidget {
  const ShopCustomRequestScreen({super.key, required this.session, required this.id});

  final Session session;
  final int id;

  @override
  State<ShopCustomRequestScreen> createState() => _ShopCustomRequestScreenState();
}

class _ShopCustomRequestScreenState extends State<ShopCustomRequestScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  CustomRequestData? _request;
  bool _busy = false; // a step is on its way: no second tap
  int _asked = 0;
  String? _message;
  bool _sent = false;
  ApiError? _loadError;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  bool _stale(int asked) => !mounted || asked != _asked || session.user?.id != _user;

  Future<void> _load() async {
    if (_busy) return;
    final asked = ++_asked;
    setState(() => _loadError = null);
    try {
      final request = await session.api.shopCustomRequest(widget.id);
      if (_stale(asked)) return;
      setState(() {
        _request = request;
        _message = null;
      });
    } on ApiError catch (error) {
      if (_stale(asked)) return;
      setState(() {
        _loadError = error;
        if (error.status == 403 || error.status == 404) _request = null;
      });
    }
  }

  /// Withdraws or declines. A lost answer or a refusal: the screen then shows what the server has.
  Future<void> _act(Future<CustomRequestData> Function() action) async {
    if (_busy) return;
    final asked = ++_asked;
    setState(() {
      _busy = true;
      _message = null;
      _sent = false;
    });
    CustomRequestData? fresh;
    String? message;
    try {
      fresh = await action();
    } on ApiError catch (error) {
      if (!mounted || _stale(asked)) return;
      message = error.code == ApiError.network ? context.tr(T.offline) : shopCustomError(context, error);
      try {
        fresh = await session.api.shopCustomRequest(widget.id);
      } on ApiError {
        // Keep what is shown, with the message.
      }
    }
    if (_stale(asked)) return;
    setState(() {
      _request = fresh ?? _request;
      _message = message;
      _busy = false;
    });
  }

  Future<void> _quote(CustomRequestData r) async {
    final result = await Navigator.of(context).push<QuoteResult>(
      MaterialPageRoute(builder: (_) => QuoteFormScreen(session: session, request: r)),
    );
    if (!mounted || session.user?.id != _user) return;
    if (result == null) return _load();
    if (result.request == null) {
      await _load(); // whether the quotation arrived shows in its versions
      if (mounted && session.user?.id == _user) setState(() => _message = result.message);
      return;
    }
    setState(() {
      _request = result.request ?? _request;
      _sent = result.sent;
      _message = result.message;
    });
  }

  Future<void> _withdraw(CustomQuote quote) async {
    final yes = await confirm(
      context,
      title: context.tr(T.csWithdrawQ),
      text: context.tr(T.csWithdrawText),
      action: context.tr(T.csWithdrawQuote),
      keep: context.tr(T.crKeep),
      icon: Icons.undo,
    );
    if (yes && mounted && session.user?.id == _user) await _act(() => session.api.withdrawQuote(widget.id, quote.id));
  }

  Future<void> _decline() async {
    final reason = await showDialog<String>(context: context, builder: (_) => ReasonDialog(context.tr(T.csDecline)));
    if (reason != null && mounted && session.user?.id == _user) {
      await _act(() => session.api.declineCustomRequest(widget.id, reason));
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) {
      final r = _request;
      return Scaffold(
        appBar: AppBar(
          title: Text(r == null ? context.tr(T.csTitle) : ltr(r.number)),
          actions: [IconButton(tooltip: context.tr(T.ordRefresh), onPressed: _busy ? null : _load, icon: const Icon(Icons.refresh))],
        ),
        body: SafeArea(
          top: false,
          child: RefreshIndicator(
            onRefresh: _load,
            child: PageBody(
              maxWidth: 720,
              children: session.user?.id != _user
                  ? const []
                  : [
                      if (_loadError != null) ErrorState(_loadError!, onRetry: _load),
                      if (r != null) ..._details(context, r) else if (_loadError == null) const Skeleton(),
                    ],
            ),
          ),
        ),
      );
    },
  );

  List<Widget> _details(BuildContext context, CustomRequestData r) {
    final styles = Theme.of(context).textTheme;
    final live = r.quotes.where((q) => q.status == 'offered').firstOrNull;
    final open = r.status == 'submitted' || r.status == 'quoted';
    return [
      Text(r.title, style: styles.headlineSmall),
      Text(context.tr(requestStatus(r.status)), style: styles.titleMedium?.copyWith(color: Palette.primary)),
      if (r.expiresAt != null && open) Notice(context.tr(T.crOpenUntil, customWhen(r.expiresAt!)), tone: Tone.saffron),
      if (r.status == 'declined' && r.declineReason.isNotEmpty) Notice(context.tr(T.crShopReason, r.declineReason)),
      if (_sent) Notice.success(context.tr(T.csSent)),
      if (_message != null) Notice.error(_message!),
      if (r.orderId != null)
        FilledButton.icon(
          onPressed: () => Navigator.of(context).push<void>(
            MaterialPageRoute(builder: (_) => OrderScreen(session: session, id: r.orderId!, artisan: true)),
          ),
          icon: const Icon(Icons.receipt_long_outlined),
          label: Text(context.tr(T.crViewOrder, r.orderNumber)),
        ),
      ...requestDetails(context, r, session.api),
      ChatButton(
        session: session,
        label: T.chatMessageCustomer,
        target: ChatTarget.request(r.id, shop: true, canStart: const ['submitted', 'quoted', 'ordered'].contains(r.status)),
      ),
      if (open) Text(context.tr(T.csVersionsLeft, r.versionsLeft)),
      if (open && !r.actions.contains('quote')) Notice(context.tr(T.csCannotQuote), tone: Tone.saffron),
      if (r.actions.contains('quote'))
        BusyButton(label: context.tr(r.quotes.isEmpty ? T.csQuote : T.csRevise), busy: _busy, onPressed: () => _quote(r)),
      if (live != null && r.actions.contains('withdraw_quote'))
        OutlinedButton(onPressed: _busy ? null : () => _withdraw(live), child: Text(context.tr(T.csWithdrawQuote))),
      if (r.actions.contains('decline'))
        OutlinedButton(
          style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
          onPressed: _busy ? null : _decline,
          child: Text(context.tr(T.csDecline)),
        ),
      if (r.quotes.isNotEmpty)
        Section(title: context.tr(T.crQuotes), children: [for (final q in r.quotes) QuoteCard(q, shop: true)]),
      if (r.timeline.isNotEmpty)
        Section(
          title: context.tr(T.crHistory),
          children: [for (final e in r.timeline) Text('${customWhen(e.at)}\n${customEventText(context, e, shop: true)}')],
        ),
    ];
  }
}

/// What the quotation form ends with: the request as the server now has it, and how it went.
typedef QuoteResult = ({CustomRequestData? request, bool sent, String? message});

/// A new quotation version. The quantity is the Customer's; the total is worked out as it is typed.
class QuoteFormScreen extends StatefulWidget {
  const QuoteFormScreen({super.key, required this.session, required this.request});

  final Session session;
  final CustomRequestData request;

  @override
  State<QuoteFormScreen> createState() => _QuoteFormScreenState();
}

class _QuoteFormScreenState extends State<QuoteFormScreen> {
  Session get session => widget.session;
  CustomRequestData get r => widget.request;
  late final int? _user = session.user?.id;
  late final CustomQuote? _last = r.quotes.firstOrNull;
  late final _price = TextEditingController(text: _last?.unitPrice.toString() ?? '');
  late final _days = TextEditingController(text: _last?.completionDays.toString() ?? '');
  late final _valid = TextEditingController(text: '${r.defaultValidDays}');
  late final _terms = TextEditingController(text: _last?.terms ?? '');
  final _form = GlobalKey<FormState>();
  bool _busy = false;
  String? _message;

  @override
  void dispose() {
    for (final c in [_price, _days, _valid, _terms]) {
      c.dispose();
    }
    super.dispose();
  }

  int? get _unit => int.tryParse(WesternDigits.convert(_price.text.trim()));

  String? _whole(String? value, int low, int high) {
    final n = int.tryParse(WesternDigits.convert((value ?? '').trim()));
    return n == null || n < low || n > high ? context.tr(T.fieldInvalid) : null;
  }

  Future<void> _send() async {
    if (_busy || !(_form.currentState?.validate() ?? false)) return;
    final yes = await confirm(
      context,
      title: context.tr(T.csSendQ),
      text: context.tr(T.csSendText),
      action: context.tr(T.csSend),
      keep: context.tr(T.crKeepEditing),
      destructive: false,
      icon: Icons.request_quote_outlined,
    );
    if (!yes || !mounted || session.user?.id != _user) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    final fields = {
      'unit_price_iqd': _unit,
      'completion_days': int.parse(WesternDigits.convert(_days.text.trim())),
      'valid_days': int.parse(WesternDigits.convert(_valid.text.trim())),
      'terms': _terms.text.trim(),
    };
    try {
      final fresh = await session.api.offerQuote(r.id, fields, r.expectedRevision);
      if (!mounted || session.user?.id != _user) return;
      Navigator.of(context).pop<QuoteResult>((request: fresh, sent: true, message: null));
    } on ApiError catch (error) {
      if (!mounted || session.user?.id != _user) return;
      final text = error.code == ApiError.network ? context.tr(T.csLost) : shopCustomError(context, error);
      if (error.status == 400) {
        setState(() {
          _busy = false;
          _message = text; // a field to fix: stay on the form
        });
        return;
      }
      // Uncertain or refused: never send blindly again. The version check makes a resend of the same
      // version impossible; back on the request, its quotations show whether this one arrived.
      Navigator.of(context).pop<QuoteResult>((request: null, sent: false, message: text));
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => Scaffold(
      appBar: AppBar(title: Text(context.tr(r.quotes.isEmpty ? T.csQuote : T.csRevise))),
      body: SafeArea(
        top: false,
        child: session.user?.id != _user
            ? const SizedBox.shrink()
            : Form(
                key: _form,
                child: PageBody(
                  maxWidth: 720,
                  children: [
                    Text(r.title, style: Theme.of(context).textTheme.titleMedium),
                    Text(context.tr(T.csFixedQty, r.quantity)),
                    if (r.budget != null) Text('${context.tr(T.crBudget)}: ${iqd(context, r.budget!)}'),
                    if (r.preferredDate != null) Text('${context.tr(T.crDate)}: ${ltr(r.preferredDate!)}'),
                    if (_message != null) Notice.error(_message!),
                    AppField(
                      label: context.tr(T.csUnitPrice),
                      controller: _price,
                      keyboard: TextInputType.number,
                      validator: (v) => _whole(v, 1, 100000000),
                      onChanged: (_) => setState(() {}),
                    ),
                    Text(
                      context.tr(T.csTotalIs, _unit == null || _unit! < 1 ? '—' : iqd(context, _unit! * r.quantity)),
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    AppField(
                      label: context.tr(T.csDays),
                      controller: _days,
                      keyboard: TextInputType.number,
                      validator: (v) => _whole(v, 1, r.maxCompletionDays),
                    ),
                    AppField(
                      label: context.tr(T.csValidDays),
                      controller: _valid,
                      keyboard: TextInputType.number,
                      validator: (v) => _whole(v, 1, r.maxValidDays),
                    ),
                    if (r.expiresAt != null) Text(context.tr(T.csEndsBy, customWhen(r.expiresAt!))),
                    AppField(
                      label: context.tr(T.csTerms),
                      controller: _terms,
                      maxLines: 4,
                      validator: (v) => (v ?? '').trim().length > 1000 ? context.tr(T.tooLong) : null,
                    ),
                    BusyButton(label: context.tr(T.csSend), busy: _busy, onPressed: _send),
                  ],
                ),
              ),
      ),
    ),
  );
}
