/// Orders, as the Customer sees them (My Orders) and as the Artisan's shop receives them.
/// What may be done with an order comes from the server (`canPay`, `canCancel`, `actions`).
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
import 'checkout.dart' show OrderTotals;
import 'delivery_panel.dart';
import 'driver.dart' show failureReasons;
import 'product_public.dart' show iqd;
import 'reviews.dart' show OrderReviewLines;

Future<void> openOrders(BuildContext context, Session session) =>
    Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => OrdersScreen(session: session)));

final _number = RegExp(r'^[+0-9 ()-]+$');

String _when(DateTime t) {
  String two(int n) => '$n'.padLeft(2, '0');
  return ltr('${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}');
}

T orderStatus(String? status) => switch (status) {
  'confirmed' => T.ordConfirmed,
  'preparing' => T.ordPreparing,
  'out_for_delivery' => T.ordOut,
  'ready_for_pickup' => T.ordReady,
  'delivered' => T.ordDelivered,
  'rejected' => T.ordRejected,
  'cancelled' => T.ordCancelledState,
  _ => T.ordPending,
};

T orderPayment(String? status, bool simulated) => switch (status) {
  'paid' => simulated ? T.coPaid : T.ordPaidCash,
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

/// How an order was cancelled or rejected. The shop writes free text, so [by] decides, not the text.
String _closed(BuildContext context, String status, String by, String reason, bool artisan) {
  if (by == 'shop') {
    final what = context.tr(status == 'rejected' ? T.ordShopRejected : T.ordShopCancelled);
    return '$what\n${context.tr(T.auditReason)}: $reason';
  }
  if (reason == 'goods_written_off') return context.tr(T.evWrittenOff);
  if (by == 'admin') return '${context.tr(T.ordAdminCancelled)}\n${context.tr(T.auditReason)}: $reason';
  if (by == 'customer' && artisan) return context.tr(T.ordCustomerCancelled);
  return context.tr(_cancelled(reason));
}

const _sellerCodes = {'selling_restricted', 'inactive_account', 'not_artisan', 'no_business_profile', 'specialty_not_approved',
  'specialty_unavailable', 'no_available_specialty'};

T _actionLabel(String action, bool pickup) => switch (action) {
  'confirm' => T.ordConfirm,
  'reject' => T.ordReject,
  'prepare' => T.ordPrepare,
  'dispatch' => T.ordDispatch,
  'ready' => T.ordMarkReady,
  'complete' => pickup ? T.ordCollected : T.ordMarkDelivered,
  _ => T.ordCancel,
};

class OrdersScreen extends StatefulWidget {
  const OrdersScreen({super.key, required this.session, this.artisan = false});

  final Session session;
  final bool artisan;

  @override
  State<OrdersScreen> createState() => _OrdersScreenState();
}

class _OrdersScreenState extends State<OrdersScreen> {
  Session get session => widget.session;
  bool get artisan => widget.artisan;

  @override
  void initState() {
    super.initState();
    // Opening the list is seeing the updates; only this account's, only this audience's.
    if (session.user != null) {
      unawaited(session.api.markNotificationsRead(scope: artisan ? 'shop_orders' : 'orders').catchError((_) {}));
    }
  }

  @override
  Widget build(BuildContext context) {
    final tabs = artisan
        ? [('new', T.ordNew, T.ordNoNew), ('active', T.ordActive, T.ordNoActive), ('past', T.ordPast, T.ordNoPast)]
        : [('active', T.ordActive, T.ordNoActive), ('past', T.ordPast, T.ordNoPast)];
    return DefaultTabController(
      length: tabs.length,
      child: Scaffold(
        appBar: AppBar(
          title: Text(context.tr(artisan ? T.ordShopTitle : T.ordTitle)),
          bottom: TabBar(tabs: [for (final t in tabs) Tab(text: context.tr(t.$2))]),
        ),
        body: SafeArea(
          top: false,
          child: TabBarView(
            children: [for (final t in tabs) _OrderList(session: session, artisan: artisan, state: t.$1, empty: t.$3)],
          ),
        ),
      ),
    );
  }
}

class _OrderList extends StatefulWidget {
  const _OrderList({required this.session, required this.artisan, required this.state, required this.empty});

  final Session session;
  final bool artisan;
  final String state;
  final T empty;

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
      final data = widget.artisan
          ? await session.api.shopOrders(widget.state, page: page)
          : await session.api.orders(past: widget.state == 'past', page: page);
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
      MaterialPageRoute(builder: (_) => OrderScreen(session: session, id: order.id!, artisan: widget.artisan)),
    );
    if (mounted && session.user?.id == _user) await _refresh(order);
  }

  bool _belongs(OrderSummary o) => switch (widget.state) {
    'new' => o.status == 'pending',
    'past' => const ['delivered', 'rejected', 'cancelled'].contains(o.status),
    _ => !const ['delivered', 'rejected', 'cancelled'].contains(o.status) && (!widget.artisan || o.status != 'pending'),
  };

  /// Back from an order: only that order is read again, so the pages already loaded and the
  /// scroll position stay. It leaves the list when it no longer belongs to this tab.
  Future<void> _refresh(OrderSummary order) async {
    final asked = ++_asked;
    try {
      final fresh = await (widget.artisan ? session.api.shopOrder(order.id!) : session.api.order(order.id!));
      if (!mounted || asked != _asked || session.user?.id != _user) return;
      setState(() {
        final at = _items.indexWhere((o) => o.id == order.id);
        if (at < 0) return;
        _items = [..._items]..removeAt(at);
        if (_belongs(fresh)) _items.insert(at, fresh);
      });
    } on ApiError {
      if (mounted && session.user?.id == _user) await _load(1); // gone or refused: start again
    }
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
                          for (final order in _items)
                            OrderCard(order, artisan: widget.artisan, onTap: () => _open(order)),
                          if (!_loading && _error == null && _items.isEmpty)
                            MessageState(
                              icon: Icons.receipt_long_outlined,
                              title: context.tr(widget.empty),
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

class OrderCard extends StatelessWidget {
  const OrderCard(this.order, {super.key, required this.artisan, required this.onTap});

  final OrderSummary order;
  final bool artisan;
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
                  Expanded(child: Text(order.customerName ?? order.shopName, style: styles.titleMedium)),
                  Text(ltr(order.number!)),
                ],
              ),
              if (artisan && order.shopName.isNotEmpty) Text(order.shopName, style: styles.bodySmall),
              if (order.custom) const CustomOrderLabel(),
              Text(context.tr(orderStatus(order.status)), style: styles.titleSmall?.copyWith(color: Palette.primary)),
              if (order.stuckReason == 'driver_revoked') Notice(context.tr(T.ordStuckDriver), tone: Tone.saffron),
              if (artisan || order.canPay) Text(context.tr(orderPayment(order.paymentStatus, order.simulated))),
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

/// Marks an order made from a custom quotation, everywhere an order is listed or shown.
class CustomOrderLabel extends StatelessWidget {
  const CustomOrderLabel({super.key});

  @override
  Widget build(BuildContext context) => Row(
    spacing: 6,
    children: [
      const Icon(Icons.brush_outlined, size: 16, color: Palette.primary),
      Flexible(
        child: Text(context.tr(T.ordCustom), style: Theme.of(context).textTheme.labelLarge?.copyWith(color: Palette.primary)),
      ),
    ],
  );
}

/// What was agreed for a custom order. Reference pictures are shown only when the view carries them (the
/// Customer's and the shop's); they load through the protected request picture address.
Widget agreedTerms(BuildContext context, AgreedTerms terms, ApiClient api) {
  final styles = Theme.of(context).textTheme;
  return Section(
    title: context.tr(T.ordAgreed, terms.requestNumber),
    children: [
      Text(terms.description),
      if (terms.instructions.isNotEmpty) Text('${context.tr(T.crInstructions)}: ${terms.instructions}'),
      if (terms.budget != null) Text('${context.tr(T.crBudget)}: ${iqd(context, terms.budget!)}'),
      if (terms.preferredDate != null) Text('${context.tr(T.crDate)}: ${ltr(terms.preferredDate!)}'),
      if (terms.inspiration != null) Text(context.tr(T.crInspiration, terms.inspiration)),
      Text(context.tr(T.crVersion, terms.revision), style: styles.titleSmall),
      Text(context.tr(T.crDays, terms.completionDays)),
      if (terms.terms.isNotEmpty) Text(terms.terms),
      if (terms.images.isNotEmpty)
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [for (final i in terms.images) PrivateImage(terms.imageUrl(apiBaseUrl, i), api: api, size: 96)],
        ),
    ],
  );
}

/// One order. Right after checkout [placed] is the server's answer; otherwise it is loaded.
/// With [artisan], it is the shop's view of an order it received.
class OrderScreen extends StatefulWidget {
  const OrderScreen({super.key, required this.session, required this.id, this.placed, this.artisan = false, this.admin = false});

  final Session session;
  final int id;
  final bool artisan;

  /// The Super Admin's view: no contact details, and one step, cancelling.
  final bool admin;
  final OrderSummary? placed;

  @override
  State<OrderScreen> createState() => _OrderScreenState();
}

class _OrderScreenState extends State<OrderScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  late OrderSummary? _order = widget.placed;
  bool get _shopSide => widget.artisan || widget.admin;
  Future<OrderSummary> _fetch() => widget.admin
      ? session.api.adminOrder(widget.id)
      : widget.artisan
      ? session.api.shopOrder(widget.id)
      : session.api.order(widget.id);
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
      final order = await _fetch();
      if (_stale(asked)) return;
      setState(() {
        _order = order;
        _message = null;
      });
      _watch();
    } on ApiError catch (error) {
      if (_stale(asked)) return;
      setState(() {
        _loadError = error;
        if (error.status == 403 || error.status == 404) _order = null; // no longer ours to show
      });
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
        order = await _fetch();
        if (error.status == 409) {
          message = switch (error.code) {
            // a custom order's payment refused because the shop may no longer sell what was agreed
            _ when !_shopSide && _sellerCodes.contains(error.code) => T.caShopCannot,
            'selling_restricted' => T.ordRestricted,
            'invalid_transition' when _shopSide => T.ordChanged,
            _ => null, // the order itself explains it
          };
        }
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

  /// A step of the shop. Rejecting and cancelling ask for the reason; the others only ask.
  Future<void> _step(String action) async {
    final order = _order!;
    final label = context.tr(_actionLabel(action, order.pickup));
    String? reason;
    if (action == 'reject' || action == 'cancel') {
      reason = await showDialog<String>(context: context, builder: (_) => ReasonDialog(label));
      if (reason == null) return;
    } else {
      final yes = await confirm(
        context,
        title: label,
        text: context.tr(T.ordStepQ, order.number),
        action: label,
        keep: context.tr(T.ordBack),
        destructive: false,
      );
      if (!yes) return;
    }
    if (mounted && session.user?.id == _user) {
      await _act(
        () => widget.admin
            ? session.api.adminCancelOrder(widget.id, reason!)
            : session.api.shopOrderAction(widget.id, action, reason),
        T.ordActionFailed,
      );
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
    final artisan = _shopSide;
    final ended = order.status == 'cancelled' || order.status == 'rejected';
    final closing = order.timeline.where((e) => e.status == order.status).firstOrNull;
    final delivered = order.address.isNotEmpty ? order.address : order.area;
    final place = order.pickup ? order.pickupPlace : delivered;
    final unpaid = order.status == 'pending' && order.simulated && order.paymentStatus != 'paid';
    return [
      if (ended)
        Notice.error(
          closing == null
              ? context.tr(_cancelled(order.cancelReason))
              : _closed(context, order.status!, closing.by, closing.reason, artisan),
        )
      else if (widget.placed != null)
        Notice.success(context.tr(T.coPlaced)),
      Text(ltr(order.number!), style: styles.headlineSmall, textAlign: TextAlign.center),
      if (order.custom) const Center(child: CustomOrderLabel()),
      if (order.createdAt != null) Text(_when(order.createdAt!), textAlign: TextAlign.center),
      Text(context.tr(orderStatus(order.status)), style: styles.titleMedium, textAlign: TextAlign.center),
      Text(context.tr(orderPayment(order.paymentStatus, order.simulated)), style: styles.titleMedium, textAlign: TextAlign.center),
      if (order.expiresAt != null)
        Notice(
          context.tr(
            artisan
                ? (unpaid ? T.ordAwaitPayment : T.ordConfirmBefore)
                : (order.canPay ? T.coPayBefore : T.coConfirmBefore),
            _when(order.expiresAt!),
          ),
          tone: Tone.saffron,
        ),
      if (!artisan && order.status == 'pending' && !order.canPay)
        Text(context.tr(order.pickup ? T.coPickupLater : T.coWaiting), textAlign: TextAlign.center),
      if (order.stuckReason.isNotEmpty)
        Notice.error(
          context.tr(switch (order.stuckReason) {
            'role_removed' => T.ordStuckRole,
            'driver_revoked' => T.ordStuckDriver,
            _ => T.ordStuckSuspended,
          }),
        ),
      if (widget.artisan && order.status == 'pending' && !unpaid && !order.actions.contains('confirm'))
        Notice(context.tr(T.ordRestricted), tone: Tone.saffron),
      if (_message != null) Notice.error(context.tr(_message!)),
      OrderTotals(order, simulated: order.simulated),
      for (final line in order.items)
        if (line.custom != null) agreedTerms(context, line.custom!, session.api),
      // The Customer's own delivered order: the server says which lines may be reviewed now.
      if (!widget.artisan && !widget.admin && order.status == 'delivered')
        OrderReviewLines(session: session, lines: order.items, onChanged: _load),
      if (place.isNotEmpty || order.shopPhone != null || widget.admin)
        Section(
          children: [
            if (widget.admin) Text(order.shopName),
            if (order.shopPhone != null) Text('${order.shopName}  ${ltr(order.shopPhone!)}'),
            if (place.isNotEmpty) Text(context.tr(order.pickup ? T.ordPickup : T.ordAddress), style: styles.titleMedium),
            for (final line in place) Text(_number.hasMatch(line) ? ltr(line) : line), // a phone keeps its + in front
          ],
        ),
      if (!order.pickup && order.id != null)
        if (_shopSide)
          DeliveryPanel(key: const ValueKey('delivery'), session: session, order: order, admin: widget.admin, onChanged: _load)
        else if (order.status == 'out_for_delivery')
          CustomerDeliveryCard(key: const ValueKey('delivery'), session: session, order: order),
      // The Super Admin reads no private messages.
      if (!widget.admin && order.id != null)
        ChatButton(
          session: session,
          label: widget.artisan ? T.chatMessageCustomer : T.chatMessageShop,
          target: ChatTarget.order(
            order.id!,
            shop: widget.artisan,
            title: widget.artisan ? null : order.shopName,
            attach: order.custom ? null : (product: false, id: order.id!, label: ltr(order.number!)),
            canStart: !const ['delivered', 'cancelled', 'rejected'].contains(order.status),
          ),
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
      for (final action in order.actions)
        action == 'reject' || action == 'cancel'
            ? OutlinedButton(
                style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
                onPressed: _busy ? null : () => _step(action),
                child: Text(context.tr(_actionLabel(action, order.pickup))),
              )
            : FilledButton(
                onPressed: _busy ? null : () => _step(action),
                child: Text(context.tr(_actionLabel(action, order.pickup))),
              ),
      if (order.timeline.isNotEmpty)
        Section(
          title: context.tr(T.ordTimeline),
          children: [
            for (final e in order.timeline)
              Text('${_when(e.at)}\n${_event(context, e)}${e.by == 'driver' ? '\n${context.tr(T.evByDriver)}' : ''}'),
          ],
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
    final paidNow = e.paymentStatus.isEmpty ? '' : '\n${context.tr(orderPayment(e.paymentStatus, _order!.simulated))}';
    // Delivery steps carry a code, not words; several of them leave the order's status as it was.
    if (e.reason.startsWith('delivery_failed:')) {
      final why = failureReasons[e.reason.split(':').last] ?? T.failOther;
      return '${context.tr(T.evFailed)}: ${context.tr(why)}';
    }
    final step = switch (e.reason) {
      'delivery_returned' => T.evReturned,
      'delivery_recollected' => T.evRecollected,
      'delivery_recorded' => T.evRecorded,
      'goods_written_off' => T.evWrittenOff,
      _ => null,
    };
    if (step != null) return '${context.tr(step)}$paidNow';
    if (e.fromStatus.isEmpty) return context.tr(e.status == 'confirmed' ? T.ordPlacedConfirmedEvent : T.ordPlacedEvent);
    if (e.status == 'confirmed' && e.by == 'system') return context.tr(T.ordAutoConfirmedEvent); // paid custom order
    if (e.status == 'cancelled' || e.status == 'rejected') {
      final refund = e.paymentStatus == 'refunded' ? '\n${context.tr(T.coRefunded)}' : '';
      return '${_closed(context, e.status, e.by, e.reason, _shopSide)}$refund';
    }
    final paid = context.tr(orderPayment(e.paymentStatus, _order!.simulated));
    if (e.fromStatus == e.status) {
      // Not the current-state text: "you can try again" would be wrong in a history.
      return e.paymentStatus == 'failed' ? context.tr(T.ordDeclinedEvent) : paid;
    }
    return e.paymentStatus == 'paid' ? '${context.tr(orderStatus(e.status))}\n$paid' : context.tr(orderStatus(e.status));
  }
}

/// Asks why; the Customer reads it. Owns its field, so closing it is safe.
class ReasonDialog extends StatefulWidget {
  const ReasonDialog(this.action, {super.key});

  final String action;

  @override
  State<ReasonDialog> createState() => ReasonDialogState();
}

class ReasonDialogState extends State<ReasonDialog> {
  final _reason = TextEditingController();
  bool _empty = false;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.action),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        spacing: 10,
        children: [
          AppField(label: context.tr(T.ordReason), controller: _reason, maxLines: 3),
          if (_empty) Notice.error(context.tr(T.ordReasonRequired)),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr(T.ordBack))),
      FilledButton(
        onPressed: () {
          final reason = _reason.text.trim();
          if (reason.isEmpty) {
            setState(() => _empty = true);
          } else {
            Navigator.pop(context, reason.length > 500 ? reason.substring(0, 500) : reason);
          }
        },
        child: Text(widget.action),
      ),
    ],
  );
}
