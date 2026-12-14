/// Accepting a custom quotation: what was agreed, delivery or pickup, how to pay, the server's final
/// price, then an explicit confirmation. The server keys the order by the quotation, so a repeat can
/// never make a second order; an answer that never arrived is resolved by reading the request again,
/// which names its order once there is one.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'addresses.dart';
import 'checkout.dart' show OrderTotals;
import 'custom_requests.dart';
import 'orders.dart';
import 'product_public.dart' show iqd;

const _changed = {
  'quote_changed', 'quote_expired', 'quote_withdrawn', 'request_expired', 'request_withdrawn', 'request_declined',
  'request_ordered', 'invalid_transition', 'idempotency_conflict', 'not_found',
};
const _seller = {'selling_restricted', 'inactive_account', 'not_artisan', 'no_business_profile', 'specialty_not_approved',
  'specialty_unavailable', 'no_available_specialty'};

T _failure(ApiError e) => switch (e.code) {
  'price_changed' => T.coPriceChanged,
  'order_limit' => T.coOrderLimit,
  'unpaid_limit' => T.coUnpaidLimit,
  _ when _seller.contains(e.code) => T.caShopCannot,
  'validation_error' when e.fieldCodes.containsKey('fulfillment') => T.coFulfillmentGone,
  'validation_error' when e.fieldCodes.containsKey('address') => T.coChooseAddress,
  _ => T.coFailed,
};

class AcceptQuoteScreen extends StatefulWidget {
  const AcceptQuoteScreen({super.key, required this.session, required this.request, required this.quote});

  final Session session;
  final CustomRequestData request;
  final CustomQuote quote;

  @override
  State<AcceptQuoteScreen> createState() => _AcceptQuoteScreenState();
}

class _AcceptQuoteScreenState extends State<AcceptQuoteScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  bool _delivery = true;
  bool _simulated = false;
  List<Address> _addresses = const [];
  int? _address;
  OrderSummary? _review;
  ApiError? _loadError;
  T? _message;
  bool _loading = true;
  int _asked = 0; // only the newest review is shown
  bool _sending = false; // the acceptance is on its way: no second tap, no leaving
  Map<String, Object?>? _unresolved; // sent, but no answer arrived
  bool _notFound = false; // the last check found no order yet

  bool get _mine => mounted && session.user?.id == _user;

  Map<String, Object?> get _choice => {
    'fulfillment': _delivery ? 'delivery' : 'pickup',
    'address': _delivery ? _address : null,
    'payment_method': _simulated ? 'simulated' : 'cod',
  };

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final turn = ++_asked;
    setState(() {
      _loading = true;
      _review = null;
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
        final review = await session.api.previewAcceptQuote(widget.request.id, widget.quote.id, _choice);
        if (!_mine || turn != _asked) return;
        _review = review;
      }
    } on ApiError catch (error) {
      if (!_mine || turn != _asked) return;
      if (_changed.contains(error.code)) {
        _leave(error);
        return;
      }
      _loadError = error;
    }
    setState(() => _loading = false);
  }

  /// The quotation is no longer on offer (or already became an order): back to the request, which
  /// shows its current state.
  void _leave(ApiError error) => Navigator.of(context).pop(customError(context, error));

  Future<void> _confirm() async {
    final review = _review!;
    final yes = await confirm(
      context,
      title: context.tr(T.caConfirmQ),
      text: '${context.tr(T.coTotal)}: ${iqd(context, review.total)}\n'
          '${context.tr(_simulated ? T.caOnlineNote : T.caCashNote)}\n${context.tr(T.caAgreement)}'
          '${_delivery ? '\n${context.tr(T.discDriver)}' : ''}',
      action: context.tr(T.crAccept),
      keep: context.tr(T.cancel),
      icon: Icons.handshake_outlined,
      destructive: false,
    );
    if (!yes || !_mine) return;
    final line = review.items.single;
    await _send({
      ..._choice,
      if (_delivery) 'driver_disclosure': driverDisclosure,
      'unit_price_iqd': line.unitPrice,
      'quantity': line.quantity,
      'delivery_fee_iqd': review.deliveryFee,
      'total_iqd': review.total,
    });
  }

  Future<void> _send(Map<String, Object?> body) async {
    if (_sending) return;
    final navigator = Navigator.of(context);
    setState(() {
      _sending = true;
      _message = null;
      _notFound = false;
    });
    try {
      final order = await session.api.acceptQuote(widget.request.id, widget.quote.id, body);
      if (!_mine) return;
      await navigator.pushReplacement<void, String>(
        MaterialPageRoute(builder: (_) => OrderScreen(session: session, id: order.id!, placed: order)),
      );
    } on ApiError catch (error) {
      if (!_mine) return;
      setState(() => _sending = false);
      if (error.code == ApiError.network) {
        setState(() => _unresolved = body); // never resent by itself: the Customer checks first
      } else if (_changed.contains(error.code)) {
        _leave(error);
      } else {
        _message = _failure(error);
        await _load();
      }
    }
  }

  /// Reads the request: once it is ordered, its order is opened. Creates nothing.
  Future<void> _check() async {
    if (_sending) return;
    final navigator = Navigator.of(context);
    final changed = context.tr(T.crErrChanged);
    setState(() {
      _sending = true;
      _message = null;
    });
    try {
      final request = await session.api.customRequest(widget.request.id);
      if (!_mine) return;
      if (request.orderId != null) {
        await navigator.pushReplacement<void, String>(
          MaterialPageRoute(builder: (_) => OrderScreen(session: session, id: request.orderId!)),
        );
        return;
      }
      if (!request.actions.contains('accept_quote')) {
        navigator.pop(changed);
        return;
      }
      setState(() {
        _sending = false;
        _notFound = true;
      });
    } on ApiError catch (error) {
      if (!_mine) return;
      setState(() {
        _sending = false;
        _message = error.code == ApiError.network ? T.offline : T.coFailed;
      });
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => PopScope(
      canPop: !_sending,
      child: Scaffold(
        appBar: AppBar(title: Text(context.tr(T.crAccept))),
        body: SafeArea(
          top: false,
          child: PageBody(
            maxWidth: 720,
            children: session.user?.id != _user
                ? const []
                : _unresolved != null
                ? _lost(context)
                : _form(context),
          ),
        ),
      ),
    ),
  );

  List<Widget> _lost(BuildContext context) => [
    if (_message != null) Notice.error(context.tr(_message!)),
    Notice(context.tr(_notFound ? T.caNotFound : T.caLost), tone: Tone.saffron),
    BusyButton(label: context.tr(T.coCheckStatus), busy: _sending, onPressed: _check),
    if (_notFound && !_sending)
      OutlinedButton(onPressed: () => _send(_unresolved!), child: Text(context.tr(T.coSendAgain))),
  ];

  List<Widget> _form(BuildContext context) {
    final review = _review;
    return [
      if (_message != null) Notice.error(context.tr(_message!)),
      ...requestDetails(context, widget.request, session.api),
      QuoteCard(widget.quote),
      SegmentedButton<bool>(
        segments: [
          ButtonSegment(value: true, label: Text(context.tr(T.coDelivery))),
          ButtonSegment(value: false, label: Text(context.tr(T.coPickup))),
        ],
        selected: {_delivery},
        onSelectionChanged: (s) {
          _delivery = s.first;
          _message = null;
          _load();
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
              _load();
            },
          ),
        if (!_loading && _addresses.isEmpty && _loadError == null) Notice(context.tr(T.coChooseAddress)),
        OutlinedButton.icon(
          onPressed: () async {
            await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => AddressesScreen(session: session)));
            if (_mine) await _load();
          },
          icon: const Icon(Icons.location_on_outlined),
          label: Text(context.tr(T.addrTitle)),
        ),
      ] else
        Notice(context.tr(T.coPickupLater)),
      if (_loading)
        const Skeleton()
      else if (_loadError != null && _loadError!.code == ApiError.network)
        ErrorState(_loadError!, onRetry: _load)
      else if (_loadError != null) ...[
        if (_message == null) Notice.error(context.tr(_failure(_loadError!))),
        OutlinedButton(onPressed: _load, child: Text(context.tr(T.retry))),
      ] else if (review != null) ...[
        SegmentedButton<bool>(
          segments: [
            ButtonSegment(value: false, label: Text(context.tr(T.coPayCash))),
            ButtonSegment(value: true, label: Text(context.tr(T.coPayOnline))),
          ],
          selected: {_simulated},
          onSelectionChanged: (s) => setState(() => _simulated = s.first),
        ),
        Notice(context.tr(_simulated ? T.caOnlineNote : T.caCashNote), tone: Tone.saffron),
        if (_simulated) Notice(context.tr(T.coSimNote)),
        OrderTotals(review, simulated: _simulated),
        Notice(context.tr(T.caAgreement)),
        if (_delivery) Notice(context.tr(T.discDriver), icon: Icons.local_shipping_outlined),
        BusyButton(label: context.tr(T.crAccept), busy: _sending, onPressed: _confirm),
      ],
    ];
  }
}
