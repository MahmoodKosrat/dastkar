/// The Customer's custom requests: the request form, My custom requests and one request.
/// What may be done comes from the server (`canEdit`, `canWithdraw`, `actions`); it checks everything
/// again. Accepting a quotation opens `custom_accept.dart`.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../picker.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'chat.dart';
import 'custom_accept.dart';
import 'marketplace.dart' show signInPrompt;
import 'orders.dart' show OrderScreen;
import 'product_public.dart' show iqd;

const maxPictures = 5;

Future<void> openCustomRequests(BuildContext context, Session session) =>
    Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => CustomRequestsScreen(session: session)));

/// The entry point on a shop or a customizable product.
Future<void> startCustomRequest(BuildContext context, Session session, {required String shopSlug, PublicProduct? product}) {
  if (session.user == null) return signInPrompt(context, session, title: T.crSignInTitle, text: T.crSignInText);
  return Navigator.of(context).push<void>(
    MaterialPageRoute(builder: (_) => CustomRequestForm(session: session, shopSlug: shopSlug, product: product)),
  );
}

/// The button shown on a shop or product; nothing for staff, who have no Customer functions.
class RequestCustomButton extends StatelessWidget {
  const RequestCustomButton({super.key, required this.session, required this.shopSlug, this.product});

  final Session session;
  final String shopSlug;
  final PublicProduct? product;

  @override
  Widget build(BuildContext context) => (session.user?.isAdmin ?? false)
      ? const SizedBox.shrink()
      : OutlinedButton.icon(
          onPressed: () => startCustomRequest(context, session, shopSlug: shopSlug, product: product),
          icon: const Icon(Icons.brush_outlined),
          label: Text(context.tr(T.crRequest)),
        );
}

String _when(DateTime t) {
  String two(int n) => '$n'.padLeft(2, '0');
  return ltr('${t.year}-${two(t.month)}-${two(t.day)} ${two(t.hour)}:${two(t.minute)}');
}

String _iso(DateTime d) => '${d.year}-${'${d.month}'.padLeft(2, '0')}-${'${d.day}'.padLeft(2, '0')}';

T requestStatus(String status) => switch (status) {
  'submitted' => T.crSubmitted,
  'quoted' => T.crQuoted,
  'declined' => T.crDeclined,
  'withdrawn' => T.crWithdrawn,
  'expired' => T.crExpired,
  'ordered' => T.crOrdered,
  _ => T.crDraft,
};

T quoteStatus(String status) => switch (status) {
  'accepted' => T.crqAccepted,
  'declined' => T.crqDeclined,
  'superseded' => T.crqSuperseded,
  'withdrawn' => T.crqWithdrawn,
  'expired' => T.crqExpired,
  _ => T.crqOffered,
};

bool _has(ApiError e, String code) => e.code == code || e.fieldCodes.values.any((c) => c.contains(code));

/// The translated reason for a refusal; the server never shows its English.
String customError(BuildContext context, ApiError e) {
  final key = switch (e) {
    _ when _has(e, 'draft_limit') => T.crErrDraftLimit,
    _ when _has(e, 'request_limit') => T.crErrOpenLimit,
    _ when _has(e, 'shop_request_limit') => T.crErrShopLimit,
    _ when _has(e, 'own_shop') => T.crErrOwnShop,
    _ when _has(e, 'not_customizable') => T.crErrProduct,
    _ when _has(e, 'in_the_past') || _has(e, 'too_far') => T.crErrDate,
    _ when _has(e, 'request_expired') => T.crErrExpired,
    _ when const ['custom_orders_off', 'shop_closed', 'selling_restricted', 'no_available_specialty', 'not_artisan', 'inactive_account']
            .any((c) => _has(e, c)) || (e.fieldCodes['shop']?.contains('unknown') ?? false) =>
      T.crErrShop,
    _ when const ['not_a_draft', 'request_withdrawn', 'request_declined', 'invalid_transition', 'quote_changed', 'quote_expired',
          'quote_withdrawn', 'quote_limit', 'request_expiring', 'request_ordered', 'idempotency_conflict'].any((c) => _has(e, c)) =>
      T.crErrChanged,
    _ => null,
  };
  return key == null ? errorText(context, e) : context.tr(key);
}

// --- My custom requests -------------------------------------------------------------------------

class CustomRequestsScreen extends StatefulWidget {
  const CustomRequestsScreen({super.key, required this.session});

  final Session session;

  @override
  State<CustomRequestsScreen> createState() => _CustomRequestsScreenState();
}

class _CustomRequestsScreenState extends State<CustomRequestsScreen> {
  @override
  void initState() {
    super.initState();
    // Opening the list is seeing the updates: only this account's, only custom requests.
    if (widget.session.user != null) {
      unawaited(widget.session.api.markNotificationsRead(scope: 'custom').catchError((_) {}));
    }
  }

  @override
  Widget build(BuildContext context) => DefaultTabController(
    length: 2,
    child: Scaffold(
      appBar: AppBar(
        title: Text(context.tr(T.crTitle)),
        bottom: TabBar(tabs: [Tab(text: context.tr(T.crOpen)), Tab(text: context.tr(T.crClosed))]),
      ),
      body: SafeArea(
        top: false,
        child: TabBarView(
          children: [
            for (final closed in [false, true])
              CustomRequestList(
                session: widget.session,
                load: (page) => widget.session.api.customRequests(closed: closed, page: page),
                detail: (r) => CustomRequestScreen(session: widget.session, id: r.id),
                empty: closed ? T.crNoClosed : T.crNoOpen,
              ),
          ],
        ),
      ),
    ),
  );
}

/// One tab of requests, the Customer's or the shop's: pages, refresh, and the opened request read again on return.
class CustomRequestList extends StatefulWidget {
  const CustomRequestList({super.key, required this.session, required this.load, required this.detail, required this.empty});

  final Session session;
  final Future<Paged<CustomRequestData>> Function(int page) load;
  final Widget Function(CustomRequestData) detail;
  final T empty;

  @override
  State<CustomRequestList> createState() => _CustomRequestListState();
}

class _CustomRequestListState extends State<CustomRequestList> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  List<CustomRequestData> _items = const [];
  int _page = 0;
  bool _more = false;
  bool _loading = true;
  int _asked = 0; // only the newest answer is applied
  ApiError? _error;

  @override
  void initState() {
    super.initState();
    unawaited(_load(1));
  }

  bool _stale(int asked) => !mounted || asked != _asked || session.user?.id != _user;

  Future<void> _load(int page) async {
    final asked = ++_asked;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await widget.load(page);
      if (_stale(asked)) return;
      setState(() {
        final seen = {if (page > 1) for (final r in _items) r.id}; // a new request shifts the pages
        _items = [if (page > 1) ..._items, ...data.results.where((r) => !seen.contains(r.id))];
        _page = page;
        _more = data.hasNext;
        _loading = false;
      });
    } on ApiError catch (error) {
      if (_stale(asked)) return;
      setState(() {
        _error = error;
        _loading = false;
      });
    }
  }

  Future<void> _open(CustomRequestData r) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => widget.detail(r)),
    );
    if (mounted && session.user?.id == _user) await _load(1); // it may have moved tab or gone
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => session.user?.id != _user
        ? const SizedBox.shrink()
        : RefreshIndicator(
            onRefresh: () => _load(1),
            child: PageBody(
              maxWidth: 720,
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
                for (final r in _items) CustomRequestCard(r, onTap: () => _open(r)),
                if (!_loading && _error == null && _items.isEmpty)
                  MessageState(icon: Icons.brush_outlined, title: context.tr(widget.empty)),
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
  );
}

class CustomRequestCard extends StatelessWidget {
  const CustomRequestCard(this.request, {super.key, required this.onTap});

  final CustomRequestData request;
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
                  Expanded(child: Text(request.title, style: styles.titleMedium)),
                  Text(ltr(request.number)),
                ],
              ),
              Text(request.shopName, style: styles.bodySmall),
              Text(context.tr(requestStatus(request.status)), style: styles.titleSmall?.copyWith(color: Palette.primary)),
              Text(_when(request.submittedAt ?? request.createdAt), style: styles.bodySmall),
            ],
          ),
        ),
      ),
    );
  }
}

// --- One request -------------------------------------------------------------------------------

class CustomRequestScreen extends StatefulWidget {
  const CustomRequestScreen({super.key, required this.session, required this.id});

  final Session session;
  final int id;

  @override
  State<CustomRequestScreen> createState() => _CustomRequestScreenState();
}

class _CustomRequestScreenState extends State<CustomRequestScreen> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  CustomRequestData? _request;
  bool _busy = false; // a step is on its way: no second tap
  int _asked = 0;
  String? _message;
  ApiError? _loadError;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  bool _stale(int asked) => !mounted || asked != _asked || session.user?.id != _user;

  Future<void> _load() async {
    if (_busy) return; // the step's answer is newer
    final asked = ++_asked;
    setState(() => _loadError = null);
    try {
      final request = await session.api.customRequest(widget.id);
      if (_stale(asked)) return;
      setState(() {
        _request = request;
        _message = null;
      });
    } on ApiError catch (error) {
      if (_stale(asked)) return;
      setState(() {
        _loadError = error;
        if (error.status == 403 || error.status == 404) _request = null; // no longer ours to show
      });
    }
  }

  /// Submits or withdraws. A lost answer or a refusal: the screen then shows what the server has.
  Future<void> _act(Future<CustomRequestData> Function() action) async {
    if (_busy) return;
    final asked = ++_asked;
    setState(() {
      _busy = true;
      _message = null;
    });
    CustomRequestData? fresh;
    String? message;
    try {
      fresh = await action();
    } on ApiError catch (error) {
      if (!mounted || _stale(asked)) return;
      message = error.code == ApiError.network ? context.tr(T.offline) : customError(context, error);
      try {
        fresh = await session.api.customRequest(widget.id);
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

  Future<void> _submit() async {
    final yes = await confirm(
      context,
      title: context.tr(T.crSubmitQ),
      text: context.tr(T.crFreezeNote),
      action: context.tr(T.crSubmit),
      keep: context.tr(T.crKeepEditing),
      destructive: false,
      icon: Icons.send_outlined,
    );
    if (yes && mounted && session.user?.id == _user) await _act(() => session.api.submitCustomRequest(widget.id));
  }

  Future<void> _withdraw() async {
    final yes = await confirm(
      context,
      title: context.tr(T.crWithdrawQ),
      text: context.tr(T.crWithdrawText),
      action: context.tr(T.crWithdraw),
      keep: context.tr(T.crKeep),
      icon: Icons.undo,
    );
    if (yes && mounted && session.user?.id == _user) await _act(() => session.api.withdrawCustomRequest(widget.id));
  }

  Future<void> _delete() async {
    final yes = await confirm(
      context,
      title: context.tr(T.crDeleteQ),
      text: context.tr(T.crDeleteText),
      action: context.tr(T.crDelete),
      keep: context.tr(T.crKeep),
      icon: Icons.delete_outline,
    );
    if (!yes || !mounted || session.user?.id != _user || _busy) return;
    setState(() => _busy = true);
    try {
      await session.api.deleteCustomRequest(widget.id);
      if (mounted && session.user?.id == _user) Navigator.of(context).pop();
    } on ApiError catch (error) {
      if (!mounted || session.user?.id != _user) return;
      setState(() {
        _busy = false;
        _message = error.status == 404 ? null : customError(context, error);
      });
      if (error.status == 404) Navigator.of(context).pop(); // already gone
    }
  }

  Future<void> _edit(CustomRequestData r) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => CustomRequestForm(session: session, shopSlug: r.shopSlug, existing: r)),
    );
    if (mounted && session.user?.id == _user) await _load();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) {
      final r = _request;
      return Scaffold(
        appBar: AppBar(
          title: Text(r == null ? context.tr(T.crTitle) : ltr(r.number)),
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
    return [
      Text(r.title, style: styles.headlineSmall),
      Text(context.tr(requestStatus(r.status)), style: styles.titleMedium?.copyWith(color: Palette.primary)),
      Text('${context.tr(T.crShop)}: ${r.shopName}'),
      if (r.status == 'declined' && r.declineReason.isNotEmpty) Notice.error(context.tr(T.crShopReason, r.declineReason)),
      if (r.expiresAt != null && !r.closed) Notice(context.tr(T.crOpenUntil, _when(r.expiresAt!)), tone: Tone.saffron),
      if (r.canEdit) ...[Notice(context.tr(T.crFreezeNote)), Notice(context.tr(T.crPrivacy), tone: Tone.saffron)],
      if (_message != null) Notice.error(_message!),
      if (r.orderId != null)
        FilledButton.icon(
          onPressed: () => Navigator.of(context).push<void>(
            MaterialPageRoute(builder: (_) => OrderScreen(session: session, id: r.orderId!)),
          ),
          icon: const Icon(Icons.receipt_long_outlined),
          label: Text(context.tr(T.crViewOrder, r.orderNumber)),
        ),
      ...requestDetails(context, r, session.api),
      if (r.status != 'draft')
        ChatButton(
          session: session,
          label: T.chatMessageShop,
          target: ChatTarget.request(r.id, shop: false, title: r.shopName, canStart: const ['submitted', 'quoted', 'ordered'].contains(r.status)),
        ),
      if (r.canEdit) ...[
        BusyButton(label: context.tr(T.crSubmit), busy: _busy, onPressed: _submit),
        OutlinedButton(onPressed: _busy ? null : () => _edit(r), child: Text(context.tr(T.crEdit))),
        OutlinedButton(
          style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
          onPressed: _busy ? null : _delete,
          child: Text(context.tr(T.crDelete)),
        ),
      ],
      if (r.quotes.isNotEmpty)
        Section(
          title: context.tr(T.crQuotes),
          children: [
            for (final q in r.quotes) QuoteCard(q),
            if (live != null && r.actions.contains('accept_quote'))
              FilledButton.icon(
                onPressed: _busy ? null : () => _accept(r, live),
                icon: const Icon(Icons.handshake_outlined),
                label: Text(context.tr(T.crAccept)),
              ),
            if (live != null && r.actions.contains('decline_quote'))
              OutlinedButton(onPressed: _busy ? null : () => _declineQuote(live), child: Text(context.tr(T.crDeclineQuote))),
          ],
        ),
      if (r.canWithdraw)
        OutlinedButton(
          style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
          onPressed: _busy ? null : _withdraw,
          child: Text(context.tr(T.crWithdraw)),
        ),
      if (r.timeline.isNotEmpty)
        Section(
          title: context.tr(T.crHistory),
          children: [for (final e in r.timeline) Text('${_when(e.at)}\n${customEventText(context, e, shop: false)}')],
        ),
    ];
  }

  /// The acceptance screen answers with a message when the quotation stopped being on offer; whatever
  /// happened there, the request is read again.
  Future<void> _accept(CustomRequestData r, CustomQuote quote) async {
    final message = await Navigator.of(context).push<String>(
      MaterialPageRoute(builder: (_) => AcceptQuoteScreen(session: session, request: r, quote: quote)),
    );
    if (!mounted || session.user?.id != _user) return;
    await _load();
    if (message != null && mounted) setState(() => _message = message);
  }

  Future<void> _declineQuote(CustomQuote quote) async {
    final note = await showDialog<String>(context: context, builder: (_) => const NoteDialog());
    if (note != null && mounted && session.user?.id == _user) {
      await _act(() => session.api.declineQuote(widget.id, quote.id, note));
    }
  }
}

/// The request's requirements and reference pictures, as both the Customer and the shop read them.
List<Widget> requestDetails(BuildContext context, CustomRequestData r, ApiClient api) {
  final language = context.appLanguage.code;
  return [
    Section(
      children: [
        Text(r.description),
        Text('${context.tr(T.crSubcategory)}: ${r.subcategoryNames[language] ?? r.subcategoryNames['en'] ?? ''}'),
        Text('${context.tr(T.crQuantity)}: ${ltr('${r.quantity}')}'),
        if (r.budget != null) Text('${context.tr(T.crBudget)}: ${iqd(context, r.budget!)}'),
        if (r.preferredDate != null) Text('${context.tr(T.crDate)}: ${ltr(r.preferredDate!)}'),
        if (r.instructions.isNotEmpty) Text('${context.tr(T.crInstructions)}: ${r.instructions}'),
        if (r.productTitle != null) Text(context.tr(T.crInspiration, r.productTitle)),
      ],
    ),
    if (r.images.isNotEmpty)
      Section(
        title: context.tr(T.crPictures, r.images.length),
        children: [
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [for (final i in r.images) PrivateImage(i.url, api: api, size: 96)],
          ),
        ],
      ),
  ];
}

String customWhen(DateTime t) => _when(t);

/// One history entry, worded for the Customer or for the shop.
String customEventText(BuildContext context, CustomEventRow e, {required bool shop}) {
  if (e.subject == 'quote') {
    final what = context.tr(shop ? shopQuoteStatus(e.status) : quoteStatus(e.status));
    return '${context.tr(T.crVersion, e.revision)}: $what${e.note.isEmpty ? '' : '\n${e.note}'}';
  }
  if (e.fromStatus == 'draft') return context.tr(shop ? T.csEvReceived : T.crEvSubmitted);
  if (e.status == 'submitted') return context.tr(T.crEvWaiting);
  final what = context.tr(requestStatus(e.status));
  return e.status == 'declined' && e.note.isNotEmpty ? '$what\n${context.tr(T.crShopReason, e.note)}' : what;
}

T shopQuoteStatus(String status) => switch (status) {
  'declined' => T.csqDeclined,
  'withdrawn' => T.csqWithdrawn,
  _ => quoteStatus(status),
};

/// An optional note; null when cancelled. Owns its field, so closing it is safe.
class NoteDialog extends StatefulWidget {
  const NoteDialog({super.key});

  @override
  State<NoteDialog> createState() => _NoteDialogState();
}

class _NoteDialogState extends State<NoteDialog> {
  final _note = TextEditingController();

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(context.tr(T.crDeclineQuoteQ)),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        spacing: 10,
        children: [
          Text(context.tr(T.crDeclineQuoteText)),
          AppField(label: context.tr(T.crNote), controller: _note, maxLines: 3),
        ],
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr(T.crKeep))),
      FilledButton(
        onPressed: () {
          final note = _note.text.trim();
          Navigator.pop(context, note.length > 500 ? note.substring(0, 500) : note);
        },
        child: Text(context.tr(T.crDeclineQuote)),
      ),
    ],
  );
}

class QuoteCard extends StatelessWidget {
  const QuoteCard(this.quote, {super.key, this.shop = false});

  final CustomQuote quote;
  final bool shop;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final live = quote.status == 'offered';
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        border: Border.all(color: live ? Palette.primary : Palette.primarySoft, width: live ? 2 : 1),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 4,
        children: [
          Row(
            spacing: 8,
            children: [
              Text(context.tr(T.crVersion, quote.revision), style: styles.titleSmall),
              Expanded(child: Text(context.tr(shop ? shopQuoteStatus(quote.status) : quoteStatus(quote.status)), style: styles.labelLarge, textAlign: TextAlign.end)),
            ],
          ),
          Text('${context.tr(T.crUnitPrice)}: ${iqd(context, quote.unitPrice)} × ${ltr('${quote.quantity}')}'),
          Text('${context.tr(T.crTotal)}: ${iqd(context, quote.total)}', style: styles.titleMedium),
          Text(context.tr(T.crDays, quote.completionDays)),
          if (live) Text(context.tr(T.crValidUntil, _when(quote.validUntil))),
          if (quote.terms.isNotEmpty) Text(quote.terms),
        ],
      ),
    );
  }
}

// --- The request form --------------------------------------------------------------------------

/// A new draft (from a shop, optionally inspired by one of its customizable products) or an
/// existing draft. Pictures are added once the draft exists on the server.
class CustomRequestForm extends StatefulWidget {
  const CustomRequestForm({super.key, required this.session, required this.shopSlug, this.product, this.existing});

  final Session session;
  final String shopSlug;
  final PublicProduct? product;
  final CustomRequestData? existing;

  @override
  State<CustomRequestForm> createState() => _CustomRequestFormState();
}

class _CustomRequestFormState extends State<CustomRequestForm> {
  Session get session => widget.session;
  late final int? _user = session.user?.id;
  late CustomRequestData? _draft = widget.existing;
  late final _title = TextEditingController(text: widget.existing?.title ?? widget.product?.title ?? '');
  late final _description = TextEditingController(text: widget.existing?.description ?? '');
  late final _quantity = TextEditingController(text: '${widget.existing?.quantity ?? 1}');
  late final _budget = TextEditingController(text: widget.existing?.budget?.toString() ?? '');
  late final _instructions = TextEditingController(text: widget.existing?.instructions ?? '');
  late String? _date = widget.existing?.preferredDate;
  late int? _subcategory = widget.existing?.subcategory ?? widget.product?.subcategoryId;
  late ({int id, String title})? _product = widget.existing?.productId != null
      ? (id: widget.existing!.productId!, title: widget.existing!.productTitle ?? '')
      : widget.product == null
      ? null
      : (id: widget.product!.id, title: widget.product!.title);
  final _form = GlobalKey<FormState>();
  late final Future<Shop> _shop = session.api.shop(widget.shopSlug);
  bool _busy = false; // one save or upload at a time: no duplicate drafts or pictures
  ApiError? _error;
  String? _message;
  bool _saved = false;
  bool _lost = false; // creating may have worked though its answer never came

  @override
  void dispose() {
    for (final c in [_title, _description, _quantity, _budget, _instructions]) {
      c.dispose();
    }
    super.dispose();
  }

  bool _gone() => !mounted || session.user?.id != _user; // signed out or another account

  Map<String, Object?> _fields() => {
    'title': _title.text.trim(),
    'description': _description.text.trim(),
    'subcategory': _subcategory,
    'quantity': int.parse(_quantity.text.trim()),
    'budget_iqd': _budget.text.trim().isEmpty ? null : int.parse(_budget.text.trim()),
    'preferred_date': _date,
    'instructions': _instructions.text.trim(),
    'product': _product?.id,
  };

  Future<void> _save() async {
    if (_busy || !(_form.currentState?.validate() ?? false)) return;
    final creating = _draft == null;
    setState(() {
      _busy = true;
      _error = null;
      _message = null;
      _saved = false;
      _lost = false;
    });
    try {
      final saved = creating
          ? await session.api.createCustomRequest({..._fields(), 'shop': widget.shopSlug})
          : await session.api.saveCustomRequest(_draft!.id, _fields());
      if (_gone()) return;
      setState(() {
        _draft = saved;
        _saved = true;
      });
    } on ApiError catch (error) {
      if (_gone()) return;
      setState(() {
        _error = error;
        // A lost answer may still have made the draft: never let a blind retry make a second one.
        _lost = error.code == ApiError.network && creating;
        _message = _lost ? context.tr(T.crErrLost) : customError(context, error);
      });
    } finally {
      if (!_gone()) setState(() => _busy = false);
    }
  }

  Future<void> _pictures(Future<CustomRequestData> Function() change) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _message = null;
      _error = null;
    });
    try {
      final fresh = await change();
      if (_gone()) return;
      setState(() => _draft = fresh);
    } on ApiError catch (error) {
      if (_gone()) return;
      setState(() {
        _error = error;
        _message = fieldError(context, error, 'image') ?? customError(context, error);
      });
    } finally {
      if (!_gone()) setState(() => _busy = false);
    }
  }

  Future<void> _addPicture() async {
    final draft = _draft;
    if (draft == null || _busy) return;
    final picked = await pickImage();
    if (picked == null || _gone()) return;
    await _pictures(() => session.api.addCustomImage(draft.id, picked.bytes, picked.name));
  }

  Future<void> _pickDate() async {
    final today = DateUtils.dateOnly(DateTime.now());
    final current = _date == null ? null : DateTime.tryParse(_date!);
    final picked = await showDatePicker(
      context: context,
      initialDate: current != null && !current.isBefore(today) ? current : today,
      firstDate: today,
      lastDate: today.add(const Duration(days: 365)),
    );
    if (picked != null && mounted) setState(() => _date = _iso(picked));
  }

  void _review() => Navigator.of(context).pushReplacement(
    MaterialPageRoute<void>(builder: (_) => CustomRequestScreen(session: session, id: _draft!.id)),
  );

  String? _whole(String? value, int low, int high, {bool optional = false}) {
    final text = (value ?? '').trim();
    if (text.isEmpty) return optional ? null : context.tr(T.required);
    final n = int.tryParse(text);
    return n == null || n < low || n > high ? context.tr(T.fieldInvalid) : null;
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) => Scaffold(
      appBar: AppBar(title: Text(context.tr(_draft == null ? T.crNewTitle : T.crEditTitle))),
      body: SafeArea(
        top: false,
        child: session.user?.id != _user
            ? const SizedBox.shrink()
            : FutureBuilder<Shop>(
                future: _shop,
                builder: (context, shop) => shop.hasError
                    ? PageBody(
                        children: [ErrorState(shop.error is ApiError ? shop.error! as ApiError : const ApiError('server_error'), onRetry: () => Navigator.of(context).pop())],
                      )
                    : !shop.hasData
                    ? const PageBody(children: [Skeleton()])
                    : Form(key: _form, child: PageBody(maxWidth: 720, children: _fieldsFor(context, shop.data!))),
              ),
      ),
    ),
  );

  List<Widget> _fieldsFor(BuildContext context, Shop shop) {
    final language = context.appLanguage.code;
    final options = [for (final s in shop.specialties) (id: s.subcategory, name: s.names[language] ?? s.names['en'] ?? '')];
    if (_subcategory != null && !options.any((o) => o.id == _subcategory)) {
      final names = widget.existing?.subcategoryNames;
      options.add((id: _subcategory!, name: names?[language] ?? names?['en'] ?? '')); // no longer offered: kept, the server decides
    }
    final draft = _draft;
    return [
      Text('${context.tr(T.crShop)}: ${shop.name}', style: Theme.of(context).textTheme.titleMedium),
      Notice(context.tr(T.crPrivacy), tone: Tone.saffron),
      Notice(context.tr(T.crFreezeNote)),
      if (_message != null) Notice.error(_message!),
      if (_lost)
        OutlinedButton.icon(
          onPressed: () => Navigator.of(context).pushReplacement(
            MaterialPageRoute<void>(builder: (_) => CustomRequestsScreen(session: session)),
          ),
          icon: const Icon(Icons.list_alt_outlined),
          label: Text(context.tr(T.crCheckRequests)),
        ),
      if (_saved) Notice.success(context.tr(T.crSaved)),
      AppField(
        label: context.tr(T.crTitleField),
        controller: _title,
        validator: (v) => (v ?? '').trim().isEmpty ? context.tr(T.required) : (v!.trim().length > 120 ? context.tr(T.tooLong) : null),
        errorText: fieldError(context, _error, 'title'),
      ),
      AppField(
        label: context.tr(T.crDescription),
        controller: _description,
        maxLines: 5,
        validator: (v) => (v ?? '').trim().isEmpty ? context.tr(T.required) : (v!.trim().length > 2000 ? context.tr(T.tooLong) : null),
        errorText: fieldError(context, _error, 'description'),
      ),
      DropdownButtonFormField<int>(
        key: ValueKey('sub $_subcategory ${options.length}'),
        initialValue: _subcategory,
        isExpanded: true,
        decoration: InputDecoration(
          labelText: context.tr(T.crSubcategory),
          errorText: fieldError(context, _error, 'subcategory'),
        ),
        items: [for (final o in options) DropdownMenuItem(value: o.id, child: Text(o.name))],
        onChanged: _busy ? null : (v) => setState(() => _subcategory = v),
        validator: (v) => v == null ? context.tr(T.required) : null,
      ),
      if (_product != null)
        Row(
          children: [
            Expanded(child: Text(context.tr(T.crInspiration, _product!.title))),
            TextButton(onPressed: _busy ? null : () => setState(() => _product = null), child: Text(context.tr(T.crRemoveInspiration))),
          ],
        ),
      AppField(
        label: context.tr(T.crQuantity),
        controller: _quantity,
        keyboard: TextInputType.number,
        validator: (v) => _whole(v, 1, 50),
        errorText: fieldError(context, _error, 'quantity'),
      ),
      AppField(
        label: context.tr(T.crBudget),
        controller: _budget,
        keyboard: TextInputType.number,
        validator: (v) => _whole(v, 1, 5000000000, optional: true),
        errorText: fieldError(context, _error, 'budget_iqd'),
      ),
      Row(
        spacing: 8,
        children: [
          Expanded(child: Text('${context.tr(T.crDate)}: ${_date == null ? '—' : ltr(_date!)}')),
          TextButton(onPressed: _busy ? null : _pickDate, child: Text(context.tr(T.crChooseDate))),
          if (_date != null)
            IconButton(
              tooltip: context.tr(T.crClearDate),
              onPressed: _busy ? null : () => setState(() => _date = null),
              icon: const Icon(Icons.close),
            ),
        ],
      ),
      AppField(
        label: context.tr(T.crInstructions),
        controller: _instructions,
        maxLines: 3,
        validator: (v) => (v ?? '').trim().length > 1000 ? context.tr(T.tooLong) : null,
        errorText: fieldError(context, _error, 'instructions'),
      ),
      BusyButton(label: context.tr(T.crSaveDraft), busy: _busy, onPressed: _save),
      Section(
        title: context.tr(T.crPictures, draft?.images.length ?? 0),
        children: [
          if (draft == null)
            Text(context.tr(T.crPicturesLater))
          else ...[
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final i in draft.images)
                  Stack(
                    children: [
                      PrivateImage(i.url, api: session.api, size: 96),
                      PositionedDirectional(
                        top: 0,
                        end: 0,
                        child: IconButton.filledTonal(
                          tooltip: context.tr(T.crRemovePicture),
                          onPressed: _busy ? null : () => _pictures(() => session.api.deleteCustomImage(draft.id, i.id)),
                          icon: const Icon(Icons.close, size: 18),
                        ),
                      ),
                    ],
                  ),
              ],
            ),
            if (draft.images.length < maxPictures)
              OutlinedButton.icon(
                onPressed: _busy ? null : _addPicture,
                icon: const Icon(Icons.add_photo_alternate_outlined),
                label: Text(context.tr(T.crAddPicture)),
              ),
          ],
        ],
      ),
      if (draft != null) FilledButton.tonal(onPressed: _busy ? null : _review, child: Text(context.tr(T.crReview))),
    ];
  }
}
