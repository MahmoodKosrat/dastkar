/// Super Admin: every order, with search by number, filters and the order screen where an order
/// nobody can finish may be cancelled. The server decides what may be done.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'orders.dart';
import 'users.dart' show Pager;

const _statuses = ['pending', 'confirmed', 'preparing', 'out_for_delivery', 'ready_for_pickup', 'delivered', 'rejected', 'cancelled'];
const _payments = ['unpaid', 'paid', 'failed', 'voided', 'refunded'];

class OrdersAdminView extends StatefulWidget {
  const OrdersAdminView({super.key, required this.session, this.initialStatus, this.initialAttention = false});

  final Session session;
  final String? initialStatus;
  final bool initialAttention;

  @override
  State<OrdersAdminView> createState() => _OrdersAdminViewState();
}

class _OrdersAdminViewState extends State<OrdersAdminView> {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  late String? _status = widget.initialStatus;
  late bool _attention = widget.initialAttention;
  String? _payment;
  DateTimeRange? _range;
  int _page = 1;
  int _version = 0;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  static String _day(DateTime d) => '${d.year}-${'${d.month}'.padLeft(2, '0')}-${'${d.day}'.padLeft(2, '0')}';

  Future<void> _open(int id) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => OrderScreen(session: widget.session, id: id, admin: true)),
    );
    if (mounted) setState(() => _version++);
  }

  Future<void> _pickRange() async {
    final range = await showDateRangePicker(
      context: context,
      firstDate: DateTime(2026),
      lastDate: DateTime.now().add(const Duration(days: 1)),
      initialDateRange: _range,
    );
    if (range != null && mounted) {
      setState(() {
        _range = range;
        _page = 1;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    return PageBody(
      maxWidth: 900,
      children: [
        // The app bar already names the screen; refresh sits at the end of the first filter row.
        AppField(
          label: context.tr(T.search),
          hint: context.tr(T.ordSearchHint),
          icon: Icons.search,
          controller: _search,
          onChanged: (text) {
            _debounce?.cancel();
            _debounce = Timer(const Duration(milliseconds: 400), () {
              if (mounted && text.trim() != _query) {
                setState(() {
                  _query = text.trim();
                  _page = 1;
                });
              }
            });
          },
        ),
        Row(
          children: [
            Expanded(
              child: ChipRow(
                children: [
                  FilterChip(
                    label: Text(context.tr(T.ordNeedsAttention)),
                    selected: _attention,
                    onSelected: (v) => setState(() {
                      _attention = v;
                      _page = 1;
                    }),
                  ),
                  ActionChip(
                    avatar: const Icon(Icons.date_range, size: 18),
                    label: Text(_range == null ? context.tr(T.ordDateRange) : ltr('${_day(_range!.start)} – ${_day(_range!.end)}')),
                    onPressed: _pickRange,
                  ),
                  if (_range != null)
                    InputChip(
                      label: Text(context.tr(T.filtersClearAll)),
                      onDeleted: () => setState(() {
                        _range = null;
                        _page = 1;
                      }),
                    ),
                ],
              ),
            ),
            IconButton(
              tooltip: context.tr(T.ordRefresh),
              icon: const Icon(Icons.refresh),
              onPressed: () => setState(() => _version++),
            ),
          ],
        ),
        ChipRow(
          children: [
            for (final code in [null, ..._statuses])
              ChoiceChip(
                label: Text(context.tr(code == null ? T.all : orderStatus(code))),
                selected: _status == code,
                onSelected: (_) => setState(() {
                  _status = code;
                  _page = 1;
                }),
              ),
          ],
        ),
        ChipRow(
          children: [
            for (final code in [null, ..._payments])
              ChoiceChip(
                label: Text(context.tr(code == null ? T.all : orderPayment(code, true))),
                selected: _payment == code,
                onSelected: (_) => setState(() {
                  _payment = code;
                  _page = 1;
                }),
              ),
          ],
        ),
        Loader<Paged<OrderSummary>>(
          key: ValueKey('$_query|$_status|$_payment|$_attention|$_range|$_page|$_version'),
          session: session,
          load: () => session.api.adminOrders(
            search: _query,
            status: _status,
            payment: _payment,
            attention: _attention,
            from: _range == null ? null : _day(_range!.start),
            to: _range == null ? null : _day(_range!.end),
            page: _page,
          ),
          builder: (context, data, _) => data.results.isEmpty
              ? MessageState(icon: Icons.receipt_long_outlined, title: context.tr(T.ordNone))
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 8,
                  children: [
                    for (final o in data.results) OrderCard(o, artisan: true, onTap: () => _open(o.id!)),
                    Pager(
                      page: _page,
                      shown: data.results.length,
                      total: data.count,
                      hasNext: data.hasNext,
                      onPage: (p) => setState(() => _page = p),
                    ),
                  ],
                ),
        ),
      ],
    );
  }
}
