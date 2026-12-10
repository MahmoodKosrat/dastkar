/// Super Admin: custom requests, read only. Statistics, search by number, filters by status, shop and
/// date, and one request with its quotation versions, history and the order made from it. No reference
/// picture and no contact detail ever reaches this screen; nothing here changes a request.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'custom_requests.dart';
import 'orders.dart' show OrderScreen;
import 'users.dart' show Pager;

const _statuses = ['submitted', 'quoted', 'ordered', 'declined', 'withdrawn', 'expired'];

T _status(String code) => code == 'quoted' ? T.cadQuoted : requestStatus(code);

T _by(String by) => switch (by) {
  'customer' => T.cadByCustomer,
  'shop' => T.cadByShop,
  'admin' => T.cadByAdmin,
  _ => T.cadBySystem,
};

class CustomRequestsAdminView extends StatefulWidget {
  const CustomRequestsAdminView({super.key, required this.session, this.initialStatus, this.initialShop});

  final Session session;
  final String? initialStatus;
  final int? initialShop;

  @override
  State<CustomRequestsAdminView> createState() => _CustomRequestsAdminViewState();
}

class _CustomRequestsAdminViewState extends State<CustomRequestsAdminView> {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  late String? _statusFilter = _statuses.contains(widget.initialStatus) ? widget.initialStatus : null;
  late int? _shop = widget.initialShop;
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

  void _filter(VoidCallback change) => setState(() {
    change();
    _page = 1;
  });

  Future<void> _open(int id) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => CustomRequestAdminScreen(session: widget.session, id: id),
      ),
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
    if (range != null && mounted) _filter(() => _range = range);
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    final styles = Theme.of(context).textTheme;
    return PageBody(
      maxWidth: 900,
      children: [
        Row(
          children: [
            Expanded(child: Text(context.tr(T.csTitle), style: styles.titleLarge)),
            IconButton(tooltip: context.tr(T.ordRefresh), icon: const Icon(Icons.refresh), onPressed: () => setState(() => _version++)),
          ],
        ),
        Loader<CustomStats>(
          key: ValueKey('stats $_version'),
          session: session,
          load: session.api.adminCustomStatistics,
          builder: (context, c, _) => CustomStatsSection(c, onStatus: (s) => _filter(() => _statusFilter = s)),
        ),
        AppField(
          label: context.tr(T.search),
          hint: context.tr(T.cadSearchHint),
          icon: Icons.search,
          controller: _search,
          onChanged: (text) {
            _debounce?.cancel();
            _debounce = Timer(const Duration(milliseconds: 400), () {
              if (mounted && text.trim() != _query) _filter(() => _query = text.trim());
            });
          },
        ),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            ActionChip(
              avatar: const Icon(Icons.date_range, size: 18),
              label: Text(_range == null ? context.tr(T.ordDateRange) : ltr('${_day(_range!.start)} – ${_day(_range!.end)}')),
              onPressed: _pickRange,
            ),
            if (_range != null) InputChip(label: Text(context.tr(T.filtersClearAll)), onDeleted: () => _filter(() => _range = null)),
            if (_shop != null) InputChip(label: Text(context.tr(T.cadShopFilter, _shop)), onDeleted: () => _filter(() => _shop = null)),
          ],
        ),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final code in [null, ..._statuses])
              ChoiceChip(
                label: Text(context.tr(code == null ? T.all : _status(code))),
                selected: _statusFilter == code,
                onSelected: (_) => _filter(() => _statusFilter = code),
              ),
          ],
        ),
        Loader<Paged<CustomRequestData>>(
          key: ValueKey('$_query|$_statusFilter|$_shop|$_range|$_page|$_version'),
          session: session,
          load: () => session.api.adminCustomRequests(
            search: _query,
            status: _statusFilter,
            shop: _shop,
            from: _range == null ? null : _day(_range!.start),
            to: _range == null ? null : _day(_range!.end),
            page: _page,
          ),
          builder: (context, data, _) => data.results.isEmpty
              ? MessageState(icon: Icons.brush_outlined, title: context.tr(T.cadNone))
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 8,
                  children: [
                    for (final r in data.results)
                      Card(
                        child: ListTile(
                          onTap: () => _open(r.id),
                          title: Text(r.title),
                          subtitle: Text('${r.shopName} · ${context.tr(_status(r.status))}'),
                          trailing: Text(ltr(r.number)),
                        ),
                      ),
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

/// The counts, each a way into the list filtered by that status.
class CustomStatsSection extends StatelessWidget {
  const CustomStatsSection(this.stats, {super.key, this.onStatus});

  final CustomStats stats;
  final void Function(String? status)? onStatus;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final c = stats;
    Widget stat(String label, int value, String? status, {Tone tone = Tone.teal}) => InkWell(
      onTap: onStatus == null ? null : () => onStatus!(status),
      borderRadius: BorderRadius.circular(12),
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 4),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(ltr('$value'), style: styles.headlineSmall?.copyWith(color: tone.strong)),
            Text(label, style: styles.bodySmall),
          ],
        ),
      ),
    );
    final stats_ = [
      stat(context.tr(T.cadTotal), c.submitted, null),
      stat(context.tr(_status('submitted')), c.awaitingQuotation, 'submitted', tone: Tone.saffron),
      stat(context.tr(_status('quoted')), c.quoted, 'quoted'),
      stat(context.tr(_status('ordered')), c.ordered, 'ordered', tone: Tone.success),
      stat(context.tr(_status('declined')), c.declined, 'declined'),
      stat(context.tr(_status('withdrawn')), c.withdrawn, 'withdrawn'),
      stat(context.tr(_status('expired')), c.expired, 'expired'),
    ];
    return Section(
      title: context.tr(T.csTitle),
      children: [
        LayoutBuilder(
          builder: (context, box) {
            final columns = box.maxWidth >= 520 ? 4 : 2;
            final width = (box.maxWidth - 12 * (columns - 1)) / columns;
            return Wrap(
              spacing: 12,
              runSpacing: 8,
              children: [for (final s in stats_) SizedBox(width: width, child: s)],
            );
          },
        ),
        Text(
          c.conversionRate == null ? context.tr(T.cadNoConversion) : context.tr(T.cadConversion, c.conversionRate!.toStringAsFixed(1)),
          style: styles.bodySmall,
        ),
      ],
    );
  }
}

/// One request, read only. Nothing is shown once the account that opened it has signed out.
class CustomRequestAdminScreen extends StatefulWidget {
  const CustomRequestAdminScreen({super.key, required this.session, required this.id});

  final Session session;
  final int id;

  @override
  State<CustomRequestAdminScreen> createState() => _CustomRequestAdminScreenState();
}

class _CustomRequestAdminScreenState extends State<CustomRequestAdminScreen> {
  Session get session => widget.session;
  int get id => widget.id;
  late final int? _user = session.user?.id;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.csTitle))),
    body: SafeArea(
      top: false,
      child: ListenableBuilder(
        listenable: session,
        builder: (context, _) => session.user?.id != _user
            ? const SizedBox.shrink()
            : Loader<CustomRequestData>(
                session: session,
                load: () => session.api.adminCustomRequest(id),
                builder: (context, r, reload) {
                  final styles = Theme.of(context).textTheme;
                  return PageBody(
                    maxWidth: 720,
                    children: [
                      Row(
                        children: [
                          Expanded(child: Text(r.title, style: styles.headlineSmall)),
                          Text(ltr(r.number)),
                          IconButton(tooltip: context.tr(T.ordRefresh), onPressed: reload, icon: const Icon(Icons.refresh)),
                        ],
                      ),
                      Text(context.tr(_status(r.status)), style: styles.titleMedium?.copyWith(color: Palette.primary)),
                      Text('${context.tr(T.crShop)}: ${r.shopName}'),
                      if (r.customerName != null) Text(context.tr(T.cadCustomer, r.customerName)),
                      Notice(context.tr(T.cadReadOnly)),
                      if (r.status == 'declined' && r.declineReason.isNotEmpty) Notice(context.tr(T.crShopReason, r.declineReason)),
                      if (r.orderId != null)
                        FilledButton.icon(
                          onPressed: () => Navigator.of(context).push<void>(
                            MaterialPageRoute(
                              builder: (_) => OrderScreen(session: session, id: r.orderId!, admin: true),
                            ),
                          ),
                          icon: const Icon(Icons.receipt_long_outlined),
                          label: Text(context.tr(T.crViewOrder, r.orderNumber)),
                        ),
                      ...requestDetails(context, r, session.api),
                      if (r.quotes.isNotEmpty)
                        Section(title: context.tr(T.crQuotes), children: [for (final q in r.quotes) QuoteCard(q, shop: true)]),
                      if (r.timeline.isNotEmpty)
                        Section(
                          title: context.tr(T.crHistory),
                          children: [
                            for (final e in r.timeline)
                              Text('${customWhen(e.at)}\n${customEventText(context, e, shop: true)} · ${context.tr(_by(e.by))}'),
                          ],
                        ),
                    ],
                  );
                },
              ),
      ),
    ),
  );
}
