/// Cash-on-delivery checkout: choose delivery or pickup, review the server's prices, confirm.
/// After an answer that never arrived, only "Check again" is offered: it repeats the same request,
/// so the server can answer with the order it may already have made.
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
  'checkout_blocked' => T.cartNeedsFix,
  'shop_cannot_accept_orders' => T.cartShopClosed,
  'cart_empty' => T.cartEmpty,
  'order_limit' => T.coOrderLimit,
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

  bool get _mine => mounted && session.user?.id == _user;

  Map<String, Object?> get _choice => {
    'fulfillment': _delivery ? 'delivery' : 'pickup',
    'address': _delivery ? _address : null,
    'payment_method': 'cod',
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
      text: '${context.tr(T.coTotal)}: ${iqd(context, quote.total)}\n${context.tr(T.coCod)}',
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

  Future<void> _submit(Map<String, Object?> body) async {
    final navigator = Navigator.of(context);
    setState(() => _message = null);
    try {
      final order = await session.cart.placeOrder(body);
      if (order == null || !_mine) return;
      await navigator.pushReplacement<void, void>(
        MaterialPageRoute(builder: (_) => OrderPlacedScreen(order: order)),
      );
    } on ApiError catch (error) {
      if (!_mine || session.cart.unconfirmed != null) return; // the frozen view says it
      _message = _failure(error);
      await _review();
    }
  }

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
                  ? [
                      Notice(context.tr(placing ? T.coPlacing : T.coUnconfirmed), tone: Tone.saffron),
                      BusyButton(
                        label: context.tr(T.coCheckAgain),
                        busy: placing,
                        onPressed: () => _submit(session.cart.unconfirmed!.body),
                      ),
                    ]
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
        _Summary(quote),
        FilledButton(onPressed: _confirm, child: Text(context.tr(T.coPlace))),
      ],
    ];
  }
}

/// Lines, fee, total and payment of a review or of a placed order.
class _Summary extends StatelessWidget {
  const _Summary(this.order);

  final OrderSummary order;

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
        Text(context.tr(T.coCod), style: styles.bodySmall),
      ],
    );
  }
}

class OrderPlacedScreen extends StatelessWidget {
  const OrderPlacedScreen({super.key, required this.order});

  final OrderSummary order;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.coPlaced))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 720,
        children: [
          Notice.success(context.tr(T.coPlaced)),
          Text(ltr(order.number!), style: Theme.of(context).textTheme.headlineSmall, textAlign: TextAlign.center),
          Text(context.tr(order.pickup ? T.coPickupLater : T.coWaiting), textAlign: TextAlign.center),
          _Summary(order),
          FilledButton(
            onPressed: () => Navigator.of(context).popUntil((r) => r.isFirst),
            child: Text(context.tr(T.coDone)),
          ),
        ],
      ),
    ),
  );
}
