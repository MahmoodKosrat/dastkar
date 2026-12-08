/// Checkout: choose delivery or pickup and how to pay, review the server's prices, confirm.
/// Online payment is a labelled simulation: no money moves and no card is ever asked for.
/// After an answer that never arrived, the Customer first checks (which creates nothing) and only
/// then may send it again or give it up.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'addresses.dart';
import 'product_public.dart' show iqd;

T _failure(ApiError error) => switch (error.code) {
  'price_changed' => T.coPriceChanged,
  'cart_changed' => T.coCartChanged,
  'checkout_blocked' when !error.fieldCodes.values.any((c) => c.contains('pending_limit')) => T.cartNeedsFix,
  'shop_cannot_accept_orders' => T.cartShopClosed,
  'cart_empty' => T.cartEmpty,
  'order_limit' => T.coOrderLimit,
  'unpaid_limit' => T.coUnpaidLimit,
  'attempt_abandoned' => T.coAbandoned,
  _ when error.fieldCodes.values.any((c) => c.contains('pending_limit')) => T.coPendingLimit,
  'validation_error' when error.fieldCodes.containsKey('fulfillment') => T.coFulfillmentGone,
  'validation_error' when error.fieldCodes.containsKey('address') => T.coChooseAddress,
  _ => T.coFailed,
};

class CheckoutScreen extends StatefulWidget {
  const CheckoutScreen({super.key, required this.session});

  final Session session;

  @override
  State<CheckoutScreen> createState() => _CheckoutScreenState();
}

class _CheckoutScreenState extends State<CheckoutScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  late bool _delivery = session.cart.data?.totalDelivery != null;
  List<Address> _addresses = const [];
  int? _address;
  OrderSummary? _quote;
  ApiError? _loadError;
  T? _message;
  bool _loading = true;
  int _asked = 0; // only the newest review is shown
  bool _simulated = false;
  bool _notFound = false; // the last check found no order for the unresolved attempt

  bool get _mine => mounted && session.user?.id == _user;

  Map<String, Object?> get _choice => {
    'fulfillment': _delivery ? 'delivery' : 'pickup',
    'address': _delivery ? _address : null,
    'payment_method': _simulated ? 'simulated' : 'cod',
  };

  @override
  void initState() {
    super.initState();
    if (session.cart.unconfirmed == null) _review();
  }

  Future<void> _review() async {
    final turn = ++_asked;
    setState(() {
      _loading = true;
      _quote = null;
      _loadError = null;
    });
    try {
      if (_delivery) {
        final addresses = await session.api.addresses();
        if (!_mine || turn != _asked) return;
        _addresses = addresses;
        if (!addresses.any((a) => a.id == _address)) _address = addresses.firstOrNull?.id;
      }
      if (!_delivery || _address != null) {
        final quote = await session.api.previewOrder(_choice);
        if (!_mine || turn != _asked) return;
        _quote = quote;
      }
    } on ApiError catch (error) {
      if (!_mine || turn != _asked) return;
      _loadError = error;
    }
    setState(() => _loading = false);
  }

  Future<void> _confirm() async {
    final quote = _quote!;
    final yes = await confirm(
      context,
      title: context.tr(T.coConfirmQ),
      text: '${context.tr(T.coTotal)}: ${iqd(context, quote.total)}\n${context.tr(_simulated ? T.coSimulated : T.coCod)}',
      action: context.tr(T.coPlace),
      keep: context.tr(T.cancel),
      icon: Icons.shopping_bag_outlined,
      destructive: false,
    );
    if (!yes || !_mine) return;
    await _submit({
      ..._choice,
      'items': [
        for (final i in quote.items) {'product': i.product, 'quantity': i.quantity, 'unit_price_iqd': i.unitPrice},
      ],
      'delivery_fee_iqd': quote.deliveryFee,
      'total_iqd': quote.total,
    });
  }

  Future<void> _submit(Map<String, Object?> body) => _run(() => session.cart.placeOrder(body));

  /// Runs one step towards an order and shows whatever came of it.
  Future<void> _run(Future<OrderSummary?> Function() step, {bool checking = false, bool giveUp = false}) async {
    final navigator = Navigator.of(context);
    setState(() {
      _message = null;
      _notFound = false;
    });
    try {
      final order = await step();
      if (!_mine) return;
      if (order != null) {
        await navigator.pushReplacement<void, void>(
          MaterialPageRoute(builder: (_) => OrderPlacedScreen(session: session, order: order)),
        );
      } else if (checking) {
        setState(() => _notFound = true);
      } else if (giveUp) {
        await _review();
      }
    } on ApiError catch (error) {
      if (!_mine) return;
      if (session.cart.unconfirmed != null) {
        setState(() => _message = error.code == ApiError.network ? T.offline : null);
      } else {
        _message = _failure(error);
        await _review();
      }
    }
  }

  List<Widget> _unresolved(BuildContext context, bool placing) => [
    if (_message != null) Notice.error(context.tr(_message!)),
    Notice(context.tr(placing ? T.coPlacing : _notFound ? T.coNotFound : T.coUnconfirmed), tone: Tone.saffron),
    BusyButton(
      label: context.tr(T.coCheckStatus),
      busy: placing,
      onPressed: () => _run(session.cart.checkOrder, checking: true),
    ),
    if (_notFound && !placing) ...[
      OutlinedButton(onPressed: () => _run(session.cart.retryOrder), child: Text(context.tr(T.coSendAgain))),
      TextButton(onPressed: () => _run(session.cart.abandonOrder, giveUp: true), child: Text(context.tr(T.coAbandon))),
    ],
  ];

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: Listenable.merge([session, session.cart]),
    builder: (context, _) {
      final placing = session.cart.placing;
      return PopScope(
        canPop: !placing,
        child: Scaffold(
          appBar: AppBar(title: Text(context.tr(T.coTitle))),
          body: SafeArea(
            top: false,
            child: PageBody(
              maxWidth: 720,
              children: session.user?.id != _user
                  ? const []
                  : session.cart.unconfirmed != null
                  ? _unresolved(context, placing)
                  : _form(context),
            ),
          ),
        ),
      );
    },
  );

  List<Widget> _form(BuildContext context) {
    final cart = session.cart.data;
    final quote = _quote;
    return [
      if (_message != null) Notice.error(context.tr(_message!)),
      SegmentedButton<bool>(
        segments: [
          ButtonSegment(value: true, label: Text(context.tr(T.coDelivery)), enabled: cart?.totalDelivery != null),
          ButtonSegment(value: false, label: Text(context.tr(T.coPickup)), enabled: cart?.totalPickup != null),
        ],
        selected: {_delivery},
        onSelectionChanged: (s) {
          _delivery = s.first;
          _message = null;
          _review();
        },
      ),
      if (_delivery) ...[
        for (final a in _addresses)
          ListTile(
            leading: Icon(a.id == _address ? Icons.radio_button_checked : Icons.radio_button_unchecked),
            selected: a.id == _address,
            title: Text(a.recipientName),
            subtitle: Text([a.details, a.district, a.city].join(' · ')),
            onTap: () {
              _address = a.id;
              _review();
            },
          ),
        if (!_loading && _addresses.isEmpty && _loadError == null) Notice(context.tr(T.coChooseAddress)),
        OutlinedButton.icon(
          onPressed: () async {
            await Navigator.of(context).push<void>(
              MaterialPageRoute(builder: (_) => AddressesScreen(session: session)),
            );
            if (_mine) await _review();
          },
          icon: const Icon(Icons.location_on_outlined),
          label: Text(context.tr(T.addrTitle)),
        ),
      ] else
        Notice(context.tr(T.coPickupLater)),
      if (_loading)
        const Skeleton()
      else if (_loadError != null && _loadError!.code == ApiError.network)
        ErrorState(_loadError!, onRetry: _review)
      else if (_loadError != null) ...[
        if (_message == null) Notice.error(context.tr(_failure(_loadError!))),
        OutlinedButton(onPressed: _review, child: Text(context.tr(T.retry))),
      ] else if (quote != null) ...[
        SegmentedButton<bool>(
          segments: [
            ButtonSegment(value: false, label: Text(context.tr(T.coPayCash))),
            ButtonSegment(value: true, label: Text(context.tr(T.coPayOnline))),
          ],
          selected: {_simulated},
          onSelectionChanged: (s) => setState(() => _simulated = s.first),
        ),
        if (_simulated) Notice(context.tr(T.coSimNote), tone: Tone.saffron),
        _Summary(quote, simulated: _simulated),
        FilledButton(onPressed: _confirm, child: Text(context.tr(T.coPlace))),
      ],
    ];
  }
}

/// Lines, fee, total and payment of a review or of a placed order.
class _Summary extends StatelessWidget {
  const _Summary(this.order, {required this.simulated});

  final OrderSummary order;
  final bool simulated;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    Widget row(String label, String value, {TextStyle? style}) => Row(
      spacing: 12,
      children: [Expanded(child: Text(label)), Text(value, style: style)],
    );
    return Section(
      children: [
        Text(order.shopName, style: styles.titleMedium),
        for (final i in order.items)
          row('${i.title}\n${ltr('${i.quantity}')} × ${iqd(context, i.unitPrice)}', iqd(context, i.lineTotal)),
        row(context.tr(T.cartSubtotal), iqd(context, order.subtotal)),
        row(context.tr(T.cartDeliveryFee), iqd(context, order.deliveryFee)),
        row(context.tr(T.coTotal), iqd(context, order.total), style: styles.titleMedium?.copyWith(color: Palette.primary)),
        Text(context.tr(simulated ? T.coSimulated : T.coCod), style: styles.bodySmall),
      ],
    );
  }
}

/// The order just made. While a simulated payment is wanted, this is the payment simulation.
class OrderPlacedScreen extends StatefulWidget {
  const OrderPlacedScreen({super.key, required this.session, required this.order});

  final Session session;
  final OrderSummary order;

  @override
  State<OrderPlacedScreen> createState() => _OrderPlacedScreenState();
}

class _OrderPlacedScreenState extends State<OrderPlacedScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  late OrderSummary _order = widget.order;
  bool _busy = false;
  T? _message;

  bool get _mine => mounted && session.user?.id == _user;

  Future<void> _pay(String outcome) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    try {
      final order = await session.api.payOrder(_order.id!, outcome);
      if (!_mine) return;
      _order = order;
    } on ApiError catch (error) {
      if (!_mine) return;
      _message = error.code == ApiError.network ? T.offline : T.coPayFailed;
      // Expired or changed elsewhere: show what the server has now.
      if (error.status == 409) {
        try {
          final order = await session.api.order(_order.id!);
          if (!_mine) return;
          _order = order;
          _message = null;
        } on ApiError {
          if (!_mine) return;
        }
      }
    }
    setState(() => _busy = false);
  }

  String _when(DateTime t) {
    String two(int n) => '$n'.padLeft(2, '0');
    return ltr('${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}');
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) {
      final order = _order;
      final cancelled = order.status == 'cancelled';
      return Scaffold(
        appBar: AppBar(title: Text(context.tr(order.payable ? T.coSimulated : T.coPlaced))),
        body: SafeArea(
          top: false,
          child: PageBody(
            maxWidth: 720,
            children: session.user?.id != _user
                ? const []
                : [
                    if (cancelled)
                      Notice.error(context.tr(switch (order.cancelReason) {
                        'payment_expired' => T.coExpiredPay,
                        'confirmation_expired' => T.coExpiredConfirm,
                        _ => T.coCancelled,
                      }))
                    else
                      Notice.success(context.tr(T.coPlaced)),
                    Text(ltr(order.number!), style: Theme.of(context).textTheme.headlineSmall, textAlign: TextAlign.center),
                    Text(
                      context.tr(switch (order.paymentStatus) {
                        'paid' => T.coPaid,
                        'failed' => T.coDeclined,
                        'refunded' => T.coRefunded,
                        'voided' => T.coVoided,
                        _ => T.coUnpaid,
                      }),
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    if (order.expiresAt != null)
                      Notice(
                        context.tr(order.payable ? T.coPayBefore : T.coConfirmBefore, _when(order.expiresAt!)),
                        tone: Tone.saffron,
                      ),
                    if (!cancelled && !order.payable)
                      Text(context.tr(order.pickup ? T.coPickupLater : T.coWaiting), textAlign: TextAlign.center),
                    if (_message != null) Notice.error(context.tr(_message!)),
                    _Summary(order, simulated: order.simulated),
                    if (order.payable) ...[
                      Notice(context.tr(T.coSimNote)),
                      BusyButton(label: context.tr(T.coSimSuccess), busy: _busy, onPressed: () => _pay('success')),
                      OutlinedButton(
                        onPressed: _busy ? null : () => _pay('decline'),
                        child: Text(context.tr(T.coSimDecline)),
                      ),
                    ],
                    TextButton(
                      onPressed: () => Navigator.of(context).popUntil((r) => r.isFirst),
                      child: Text(context.tr(T.coDone)),
                    ),
                  ],
          ),
        ),
      );
    },
  );
}
