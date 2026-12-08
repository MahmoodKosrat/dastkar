/// My Orders: active and past orders, and one order with its payment, cancellation and history.
/// What may be done with an order comes from the server (`canPay`, `canCancel`).
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'checkout.dart' show OrderTotals;
import 'product_public.dart' show iqd;

Future<void> openOrders(BuildContext context, Session session) =>
    Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => OrdersScreen(session: session)));

String _when(DateTime t) {
  String two(int n) => '$n'.padLeft(2, '0');
  return ltr('${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}');
}

T _status(String? status) => switch (status) {
  'confirmed' => T.ordConfirmed,
  'preparing' => T.ordPreparing,
  'out_for_delivery' => T.ordOut,
  'ready_for_pickup' => T.ordReady,
  'delivered' => T.ordDelivered,
  'rejected' => T.ordRejected,
  'cancelled' => T.ordCancelledState,
  _ => T.ordPending,
};

T _payment(String? status) => switch (status) {
  'paid' => T.coPaid,
  'failed' => T.coDeclined,
  'refunded' => T.coRefunded,
  'voided' => T.coVoided,
  _ => T.coUnpaid,
};

T _cancelled(String reason) => switch (reason) {
  'payment_expired' => T.coExpiredPay,
  'confirmation_expired' => T.coExpiredConfirm,
  'customer' => T.ordYouCancelled,
  _ => T.coCancelled,
};

class OrdersScreen extends StatelessWidget {
  const OrdersScreen({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) => DefaultTabController(
    length: 2,
    child: Scaffold(
      appBar: AppBar(
        title: Text(context.tr(T.ordTitle)),
        bottom: TabBar(tabs: [Tab(text: context.tr(T.ordActive)), Tab(text: context.tr(T.ordPast))]),
      ),
      body: SafeArea(
        top: false,
        child: TabBarView(children: [_OrderList(session: session, past: false), _OrderList(session: session, past: true)]),
      ),
    ),
  );
}

class _OrderList extends StatefulWidget {
  const _OrderList({required this.session, required this.past});

  final Session session;
  final bool past;

  @override
  State<_OrderList> createState() => _OrderListState();
}

class _OrderListState extends State<_OrderList> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  List<OrderSummary> _items = const [];
  int _page = 0;
  bool _more = false;
  bool _loading = true;
  int _asked = 0; // only the newest request is applied
  ApiError? _error;

  @override
  void initState() {
    super.initState();
    unawaited(_load(1));
  }

  Future<void> _load(int page) async {
    final asked = ++_asked;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await session.api.orders(past: widget.past, page: page);
      if (!mounted || asked != _asked || session.user?.id != _user) return;
      setState(() {
        // A new order since the last page shifts rows: never show one twice.
        final seen = {if (page > 1) for (final o in _items) o.id};
        _items = [if (page > 1) ..._items, ...data.results.where((o) => !seen.contains(o.id))];
        _page = page;
        _more = data.hasNext;
        _loading = false;
      });
    } on ApiError catch (error) {
      if (!mounted || asked != _asked || session.user?.id != _user) return;
      setState(() {
        _error = error;
        _loading = false;
      });
    }
  }

  Future<void> _open(OrderSummary order) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => OrderScreen(session: session, id: order.id!)),
    );
    if (mounted && session.user?.id == _user) await _load(1);
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => session.user?.id != _user
        ? const SizedBox.shrink()
        : RefreshIndicator(
            onRefresh: () => _load(1),
            child: LayoutBuilder(
              // Pullable even when the list is shorter than the screen.
              builder: (context, box) => SingleChildScrollView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.all(20),
                child: ConstrainedBox(
                  constraints: BoxConstraints(minHeight: box.maxHeight),
                  child: Align(
                    alignment: Alignment.topCenter,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 720),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        spacing: 12,
                        children: [
                          Align(
                            alignment: AlignmentDirectional.centerEnd,
                            child: IconButton(
                              tooltip: context.tr(T.ordRefresh),
                              onPressed: _loading ? null : () => _load(1),
                              icon: const Icon(Icons.refresh),
                            ),
                          ),
                          if (_loading && _items.isEmpty) const Skeleton(),
                          if (_error != null) ErrorState(_error!, onRetry: () => _load(_items.isEmpty ? 1 : _page + 1)),
                          for (final order in _items) _OrderCard(order, onTap: () => _open(order)),
                          if (!_loading && _error == null && _items.isEmpty)
                            MessageState(
                              icon: Icons.receipt_long_outlined,
                              title: context.tr(widget.past ? T.ordNoPast : T.ordNoActive),
                            ),
                          if (_more)
                            Center(
                              child: OutlinedButton(
                                onPressed: _loading ? null : () => _load(_page + 1),
                                child: Text(context.tr(T.loadMore)),
                              ),
                            ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
  );
}

class _OrderCard extends StatelessWidget {
  const _OrderCard(this.order, {required this.onTap});

  final OrderSummary order;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Card(
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              Row(
                spacing: 12,
                children: [
                  Expanded(child: Text(order.shopName, style: styles.titleMedium)),
                  Text(ltr(order.number!)),
                ],
              ),
              Text(context.tr(_status(order.status)), style: styles.titleSmall?.copyWith(color: Palette.primary)),
              if (order.canPay) Text(context.tr(_payment(order.paymentStatus))),
              Row(
                spacing: 12,
                children: [
                  Expanded(child: Text(order.createdAt == null ? '' : _when(order.createdAt!), style: styles.bodySmall)),
                  Text(iqd(context, order.total), style: styles.titleMedium),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// One order. Right after checkout [placed] is the server's answer; otherwise it is loaded.
class OrderScreen extends StatefulWidget {
  const OrderScreen({super.key, required this.session, required this.id, this.placed});

  final Session session;
  final int id;
  final OrderSummary? placed;

  @override
  State<OrderScreen> createState() => _OrderScreenState();
}

class _OrderScreenState extends State<OrderScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  late OrderSummary? _order = widget.placed;
  bool _busy = false; // a payment or cancellation is on its way
  int _asked = 0; // only the newest answer is applied
  T? _message;
  ApiError? _loadError;
  Timer? _deadline;

  @override
  void initState() {
    super.initState();
    if (_order == null) {
      unawaited(_load());
    } else {
      _watch();
    }
  }

  @override
  void dispose() {
    _deadline?.cancel();
    super.dispose();
  }

  bool _stale(int asked) => !mounted || asked != _asked || session.user?.id != _user;

  /// Asks again just after the deadline, so an expired order does not keep its buttons.
  void _watch() {
    _deadline?.cancel();
    final left = _order?.expiresAt?.difference(DateTime.now());
    if (left != null && !left.isNegative) _deadline = Timer(left + const Duration(seconds: 2), _load);
  }

  Future<void> _load() async {
    if (_busy) return; // the action's answer is newer
    final asked = ++_asked;
    setState(() => _loadError = null);
    try {
      final order = await session.api.order(widget.id);
      if (_stale(asked)) return;
      setState(() {
        _order = order;
        _message = null;
      });
      _watch();
    } on ApiError catch (error) {
      if (_stale(asked)) return;
      setState(() => _loadError = error);
    }
  }

  /// Pays or cancels. Whatever goes wrong, the screen then shows what the server has.
  Future<void> _act(Future<OrderSummary> Function() action, T failed) async {
    if (_busy) return;
    final asked = ++_asked;
    setState(() {
      _busy = true;
      _message = null;
      _loadError = null;
    });
    OrderSummary? order;
    T? message;
    try {
      order = await action();
    } on ApiError catch (error) {
      if (_stale(asked)) return;
      message = error.code == ApiError.network ? T.offline : failed;
      try {
        order = await session.api.order(widget.id);
        if (error.status == 409) message = null; // the order itself explains it
      } on ApiError {
        // Keep what is shown, with the message.
      }
    }
    if (_stale(asked)) return;
    setState(() {
      _order = order ?? _order;
      _message = message;
      _busy = false;
    });
    _watch();
  }

  Future<void> _cancel() async {
    final yes = await confirm(
      context,
      title: context.tr(T.ordCancelQ),
      text: context.tr(T.ordCancelText),
      action: context.tr(T.ordCancel),
      keep: context.tr(T.ordKeep),
      icon: Icons.cancel_outlined,
    );
    if (yes && mounted && session.user?.id == _user) {
      await _act(() => session.api.cancelOrder(widget.id), T.ordCancelFailed);
    }
  }

  Future<void> _pay(String outcome) => _act(() => session.api.payOrder(widget.id, outcome), T.coPayFailed);

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) {
      final order = _order;
      return Scaffold(
        appBar: AppBar(
          title: Text(context.tr(order?.canPay == true ? T.coSimulated : T.ordDetails)),
          actions: [
            IconButton(tooltip: context.tr(T.ordRefresh), onPressed: _busy ? null : _load, icon: const Icon(Icons.refresh)),
          ],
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
                      if (order != null) ..._details(context, order) else if (_loadError == null) const Skeleton(),
                    ],
            ),
          ),
        ),
      );
    },
  );

  List<Widget> _details(BuildContext context, OrderSummary order) {
    final styles = Theme.of(context).textTheme;
    final cancelled = order.status == 'cancelled';
    final place = order.pickup ? order.pickupPlace : order.address;
    return [
      if (cancelled)
        Notice.error(context.tr(_cancelled(order.cancelReason)))
      else if (widget.placed != null)
        Notice.success(context.tr(T.coPlaced)),
      Text(ltr(order.number!), style: styles.headlineSmall, textAlign: TextAlign.center),
      if (order.createdAt != null) Text(_when(order.createdAt!), textAlign: TextAlign.center),
      Text(context.tr(_status(order.status)), style: styles.titleMedium, textAlign: TextAlign.center),
      Text(context.tr(_payment(order.paymentStatus)), style: styles.titleMedium, textAlign: TextAlign.center),
      if (order.expiresAt != null)
        Notice(context.tr(order.canPay ? T.coPayBefore : T.coConfirmBefore, _when(order.expiresAt!)), tone: Tone.saffron),
      if (order.status == 'pending' && !order.canPay)
        Text(context.tr(order.pickup ? T.coPickupLater : T.coWaiting), textAlign: TextAlign.center),
      if (_message != null) Notice.error(context.tr(_message!)),
      OrderTotals(order, simulated: order.simulated),
      if (place.isNotEmpty || order.shopPhone != null)
        Section(
          children: [
            if (order.shopPhone != null) Text('${order.shopName}  ${ltr(order.shopPhone!)}'),
            if (place.isNotEmpty) Text(context.tr(order.pickup ? T.ordPickup : T.ordAddress), style: styles.titleMedium),
            for (final line in place) Text(line),
          ],
        ),
      if (order.canPay) ...[
        Notice(context.tr(T.coSimNote)),
        BusyButton(label: context.tr(T.coSimSuccess), busy: _busy, onPressed: () => _pay('success')),
        OutlinedButton(onPressed: _busy ? null : () => _pay('decline'), child: Text(context.tr(T.coSimDecline))),
      ],
      if (order.canCancel)
        OutlinedButton(
          style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
          onPressed: _busy ? null : _cancel,
          child: Text(context.tr(T.ordCancel)),
        ),
      if (order.timeline.isNotEmpty)
        Section(
          title: context.tr(T.ordTimeline),
          children: [for (final e in order.timeline) Text('${_when(e.at)}\n${_event(context, e)}')],
        ),
      if (widget.placed != null) ...[
        OutlinedButton(
          onPressed: () {
            final navigator = Navigator.of(context)..popUntil((r) => r.isFirst);
            navigator.push<void>(MaterialPageRoute(builder: (_) => OrdersScreen(session: session)));
          },
          child: Text(context.tr(T.ordTitle)),
        ),
        TextButton(
          onPressed: () => Navigator.of(context).popUntil((r) => r.isFirst),
          child: Text(context.tr(T.coDone)),
        ),
      ],
    ];
  }

  String _event(BuildContext context, OrderEventRow e) {
    if (e.fromStatus.isEmpty) return context.tr(T.ordPlacedEvent);
    if (e.status == 'cancelled') {
      final refund = e.paymentStatus == 'refunded' ? '\n${context.tr(T.coRefunded)}' : '';
      return '${context.tr(_cancelled(e.reason))}$refund';
    }
    if (e.fromStatus == e.status) {
      // Not the current-state text: "you can try again" would be wrong in a history.
      return context.tr(e.paymentStatus == 'failed' ? T.ordDeclinedEvent : _payment(e.paymentStatus));
    }
    return context.tr(_status(e.status));
  }
}
