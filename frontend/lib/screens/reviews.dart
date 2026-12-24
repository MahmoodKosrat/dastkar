/// Reviews for the Customer: the reviews on a product page, writing and editing one, My Reviews, and the review
/// buttons of a delivered order. Every screen shows what the server answered and offers only what its `actions`
/// and `can_review` allow; nothing here works out eligibility, deadlines or allowances.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../reviews.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'ratings.dart';
import 'reporting.dart' show mayReport, openReportForm;

void openMyReviews(BuildContext context, Session session) =>
    Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => MyReviewsScreen(session: session)));

/// The form to write a review of [product] (or to change [existing]). Answers with the review as the server
/// now has it, or null when nothing was saved.
Future<OwnReview?> openReviewForm(
  BuildContext context,
  Session session, {
  required int product,
  required String title,
  OwnReview? existing,
}) => Navigator.of(context).push<OwnReview>(
  MaterialPageRoute(
    builder: (_) => ReviewFormScreen(session: session, product: product, title: title, existing: existing),
  ),
);

/// The words for a refused review request. Losing the connection says what is and is not known.
String reviewError(BuildContext context, ApiError error, {required bool creating}) {
  if (error.code == ApiError.network) return context.tr(creating ? T.revErrNetwork : T.revErrNetworkChange);
  if (error.code == 'invalid_transition') return context.tr(T.revErrTransition);
  return errorText(context, error);
}

String? _bodyError(BuildContext context, ApiError? error) {
  final code = error?.fieldCodes['body']?.firstOrNull;
  return switch (code) {
    null => null,
    'too_short' => context.tr(T.revTextShort),
    'too_long' => context.tr(T.revTextLong),
    'invalid_characters' || 'required' => context.tr(T.revTextBad),
    _ => context.tr(T.fieldInvalid),
  };
}

// --- On the product page --------------------------------------------------------------------------

/// The distribution and the first public reviews of a product, with the way to all of them.
class ProductReviewsSection extends StatelessWidget {
  const ProductReviewsSection({
    super.key,
    required this.session,
    required this.productId,
    required this.productTitle,
    required this.rating,
  });

  final Session session;
  final int productId;
  final String productTitle;
  final RatingSummary? rating;

  static const _preview = 3;

  @override
  Widget build(BuildContext context) {
    final summary = rating ?? RatingSummary.none;
    final styles = Theme.of(context).textTheme;
    return Section(
      title: context.tr(T.revTitle),
      children: [
        if (!summary.rated)
          Row(
            spacing: 12,
            children: [
              const Icon(Icons.rate_review_outlined, color: Palette.muted),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(context.tr(T.revNone), style: styles.titleSmall),
                    Text(context.tr(T.revNoneText), style: styles.bodySmall),
                  ],
                ),
              ),
            ],
          )
        else ...[
          RatingDistribution(summary),
          Loader<Paged<PublicReview>>(
            session: session,
            load: () => session.api.productReviews(productId),
            builder: (context, data, _) => Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 8,
              children: [
                for (final review in data.results.take(_preview))
                  ReviewTile(
                    review,
                    onReport: mayReport(session)
                        ? () =>
                              openReportForm(context, session, type: 'review', target: review.ref, label: productTitle)
                        : null,
                  ),
                if (summary.count > _preview || data.hasNext)
                  OutlinedButton(
                    onPressed: () => Navigator.of(context).push<void>(
                      MaterialPageRoute(
                        builder: (_) => ProductReviewsScreen(
                          session: session,
                          productId: productId,
                          productTitle: productTitle,
                          rating: summary,
                        ),
                      ),
                    ),
                    child: Text(context.tr(T.revSeeAll)),
                  ),
              ],
            ),
          ),
        ],
      ],
    );
  }
}

/// Every public review of a product, newest first, a page at a time.
class ProductReviewsScreen extends StatelessWidget {
  const ProductReviewsScreen({
    super.key,
    required this.session,
    required this.productId,
    required this.productTitle,
    required this.rating,
  });

  final Session session;
  final int productId;
  final String productTitle;
  final RatingSummary rating;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.revTitle))),
    body: SafeArea(
      top: false,
      child: PagedList<PublicReview>(
        session: session,
        load: (page) => session.api.productReviews(productId, page: page),
        header: (context) => [
          Text(productTitle, style: Theme.of(context).textTheme.titleLarge),
          if (rating.rated) Section(children: [RatingDistribution(rating)]),
        ],
        item: (context, review) => ReviewTile(
          review,
          onReport: mayReport(session)
              ? () => openReportForm(context, session, type: 'review', target: review.ref, label: productTitle)
              : null,
        ),
        empty: (context) => MessageState(
          icon: Icons.rate_review_outlined,
          title: context.tr(T.revNone),
          text: context.tr(T.revNoneText),
        ),
      ),
    ),
  );
}

// --- The form -------------------------------------------------------------------------------------------

class ReviewFormScreen extends StatefulWidget {
  const ReviewFormScreen({super.key, required this.session, required this.product, required this.title, this.existing});

  final Session session;
  final int product;
  final String title;
  final OwnReview? existing;

  @override
  State<ReviewFormScreen> createState() => _ReviewFormScreenState();
}

class _ReviewFormScreenState extends State<ReviewFormScreen> {
  late final _body = TextEditingController(text: widget.existing?.body ?? '');
  late int _rating = widget.existing?.rating ?? 0;
  late OwnReview? _current = widget.existing; // the newest version the server told us about
  bool _busy = false;
  String? _message;
  String? _ratingError;
  String? _textError;
  bool _openMine = false;

  bool get _editing => widget.existing != null;

  @override
  void dispose() {
    _body.dispose();
    super.dispose();
  }

  int get _length => _body.text.trim().runes.length;

  bool _validate() {
    final ratingError = _rating == 0 ? context.tr(T.revRatingRequired) : null;
    final textError = _length == 0 || (_length >= 3 && _length <= 1000)
        ? null
        : context.tr(_length < 3 ? T.revTextShort : T.revTextLong);
    setState(() {
      _ratingError = ratingError;
      _textError = textError;
    });
    return ratingError == null && textError == null;
  }

  Future<void> _submit() async {
    if (_busy) return; // one request at a time: a second tap changes nothing
    if (!_validate()) return;
    setState(() {
      _busy = true;
      _message = null;
      _openMine = false;
    });
    final store = widget.session.reviews;
    final text = _body.text.trim();
    final result = _editing
        ? await store.edit(_current!.ref, _current!.version, rating: _rating, body: text)
        : await store.create(product: widget.product, rating: _rating, body: text);
    if (!mounted) return;
    if (result.stale) {
      closePage(context); // another account now: nothing of this belongs on screen
      return;
    }
    if (result.ok) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(context.tr(_editing ? T.revUpdated : T.revCreated))));
      closePage(context, result.review);
      return;
    }
    final error = result.error!;
    setState(() {
      _busy = false;
      // The refusal may carry the review as it is now: its version is the one to build on, the typed text stays.
      if (result.current != null) _current = result.current;
      _message = reviewError(context, error, creating: !_editing);
      _textError = _bodyError(context, error);
      _openMine = error.code == 'review_exists' || error.code == ApiError.network;
    });
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final current = _current;
    final blocked = _editing && current != null && (current.isHidden || current.isWithdrawn);
    final changed = !_editing || _rating != current!.rating || _body.text.trim() != current.body;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(_editing ? T.revFormEdit : T.revFormNew))),
      body: SafeArea(
        top: false,
        child: PageBody(
          children: [
            Text(widget.title, style: styles.titleLarge),
            if (_editing && current != null && !blocked)
              Notice(
                [
                  context.tr(T.revEditNote),
                  if (current.editUntil != null) context.tr(T.revEditUntil, formatDateTime(current.editUntil!)),
                  context.tr(T.revEditsLeft, current.editsLeft),
                ].join('\n'),
                tone: Tone.saffron,
              ),
            if (blocked) Notice.error(context.tr(current.isHidden ? T.revErrHidden : T.revErrWithdrawn)),
            Section(
              title: context.tr(T.revYourRating),
              children: [
                StarPicker(
                  value: _rating,
                  enabled: !_busy && !blocked,
                  onChanged: (n) => setState(() {
                    _rating = n;
                    _ratingError = null;
                  }),
                ),
                if (_ratingError != null) Text(_ratingError!, style: styles.bodySmall?.copyWith(color: Palette.danger)),
              ],
            ),
            TextField(
              controller: _body,
              enabled: !_busy && !blocked,
              minLines: 4,
              maxLines: 8,
              textInputAction: TextInputAction.newline,
              keyboardType: TextInputType.multiline,
              onChanged: (_) => setState(() => _textError = null),
              decoration: InputDecoration(
                labelText: context.tr(T.revText),
                helperText: context.tr(T.revTextHelp),
                helperMaxLines: 2,
                errorText: _textError,
                errorMaxLines: 3,
                counter: Text(ltr('$_length / 1000'), style: styles.bodySmall),
                alignLabelWithHint: true,
              ),
            ),
            if (_message != null) Notice.error(_message!),
            if (_openMine)
              OutlinedButton(
                onPressed: () => Navigator.of(context).pushReplacement<void, void>(
                  MaterialPageRoute(builder: (_) => MyReviewsScreen(session: widget.session)),
                ),
                child: Text(context.tr(T.revMine)),
              ),
            Row(
              spacing: 10,
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: _busy ? null : () => Navigator.of(context).pop(),
                    child: Text(context.tr(T.cancel)),
                  ),
                ),
                Expanded(
                  child: BusyButton(
                    label: context.tr(_editing ? T.save : T.revPublish),
                    busy: _busy,
                    onPressed: blocked || !changed ? null : _submit,
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

// --- My Reviews -------------------------------------------------------------------------------------------

class MyReviewsScreen extends StatelessWidget {
  const MyReviewsScreen({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) => DefaultTabController(
    length: 2,
    child: Scaffold(
      appBar: AppBar(
        title: Text(context.tr(T.revMine)),
        bottom: TabBar(
          tabs: [
            Tab(text: context.tr(T.revToReview)),
            Tab(text: context.tr(T.revWritten)),
          ],
        ),
      ),
      body: SafeArea(
        top: false,
        child: TabBarView(
          children: [
            _PendingTab(session: session),
            _MineTab(session: session),
          ],
        ),
      ),
    ),
  );
}

class _PendingTab extends StatelessWidget {
  const _PendingTab({required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) => PagedList<PendingReview>(
    session: session,
    load: (page) => session.api.pendingReviews(page: page),
    item: (context, line) => Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 6,
          children: [
            Text(line.title, style: Theme.of(context).textTheme.titleMedium),
            Text(
              '${context.tr(T.revDelivered, formatDate(line.deliveredOn))} · ${context.tr(T.revOrderNumber, line.order)}',
            ),
            Text(
              context.tr(T.revUntil, formatDateTime(line.reviewUntil)),
              style: Theme.of(context).textTheme.bodySmall,
            ),
            if (!line.productPublic) Text(context.tr(T.revUnlisted), style: Theme.of(context).textTheme.bodySmall),
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: FilledButton.icon(
                onPressed: () => openReviewForm(context, session, product: line.product, title: line.title),
                icon: const Icon(Icons.rate_review_outlined),
                label: Text(context.tr(T.revWrite)),
              ),
            ),
          ],
        ),
      ),
    ),
    empty: (context) =>
        MessageState(icon: Icons.task_alt, title: context.tr(T.revPendingNone), text: context.tr(T.revPendingNoneText)),
  );
}

class _MineTab extends StatefulWidget {
  const _MineTab({required this.session});

  final Session session;

  @override
  State<_MineTab> createState() => _MineTabState();
}

class _MineTabState extends State<_MineTab> {
  String? _message;
  bool _busy = false; // one change at a time from this list

  Future<void> _step(Future<ReviewResult> Function() send, T done) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    final result = await send();
    if (!mounted) return;
    setState(() {
      _busy = false;
      if (result.ok) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.tr(done))));
      } else if (!result.stale) {
        _message = reviewError(context, result.error!, creating: false);
      }
    });
  }

  Future<bool> _confirm(T title, T text, T action) async =>
      await showDialog<bool>(
        context: context,
        builder: (dialog) => AlertDialog(
          title: Text(context.tr(title)),
          content: Text(context.tr(text)),
          actions: [
            TextButton(onPressed: () => Navigator.of(dialog).pop(false), child: Text(context.tr(T.cancel))),
            FilledButton(onPressed: () => Navigator.of(dialog).pop(true), child: Text(context.tr(action))),
          ],
        ),
      ) ==
      true;

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    return PagedList<OwnReview>(
      session: session,
      load: (page) => session.api.myReviews(page: page),
      header: (context) => [if (_message != null) Notice.error(_message!)],
      item: (context, review) => OwnReviewCard(
        review: review,
        busy: _busy,
        onEdit: () =>
            openReviewForm(context, session, product: review.product, title: review.productTitle, existing: review),
        onWithdraw: () async {
          if (await _confirm(T.revWithdrawTitle, T.revWithdrawText, T.revWithdraw)) {
            await _step(() => session.reviews.withdraw(review.ref, review.version), T.revWithdrawnDone);
          }
        },
        onRepublish: () async {
          if (await _confirm(T.revRepublishTitle, T.revRepublishText, T.revRepublish)) {
            await _step(() => session.reviews.republish(review.ref, review.version), T.revRepublishedDone);
          }
        },
      ),
      empty: (context) => MessageState(
        icon: Icons.rate_review_outlined,
        title: context.tr(T.revMineNone),
        text: context.tr(T.revMineNoneText),
      ),
    );
  }
}

/// A review as its author sees it: its state, what moderators said, until when it may be edited and what
/// may be done now, all as the server sent it.
class OwnReviewCard extends StatelessWidget {
  const OwnReviewCard({
    super.key,
    required this.review,
    required this.onEdit,
    required this.onWithdraw,
    required this.onRepublish,
    this.busy = false,
  });

  final OwnReview review;
  final VoidCallback onEdit;
  final VoidCallback onWithdraw;
  final VoidCallback onRepublish;
  final bool busy;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final (T stateLabel, Tone tone) = switch (review.state) {
      'hidden' => (T.revStateHidden, Tone.danger),
      'withdrawn' => (T.revStateWithdrawn, Tone.neutral),
      _ => (T.revStatePublished, Tone.success),
    };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 8,
          children: [
            Text(review.productTitle, style: styles.titleMedium),
            Wrap(
              spacing: 8,
              runSpacing: 4,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                RatingStars(review.rating.toDouble()),
                Tag(context.tr(stateLabel), tone: tone),
                Text(ltr(formatDate(review.createdOn)), style: styles.bodySmall),
                if (review.edited) Text(context.tr(T.revEdited), style: styles.bodySmall),
              ],
            ),
            if (review.body.isNotEmpty) ReviewText(review.body),
            // A review can be published and still not shown, because its product is not: that is not a withdrawal.
            if (review.isPublished && !review.publiclyVisible) Text(context.tr(T.revUnlisted), style: styles.bodySmall),
            if (review.isHidden) ...[
              Notice(context.tr(T.revHiddenNote), tone: Tone.danger, icon: Icons.visibility_off_outlined),
              if (review.hiddenReason.isNotEmpty)
                Text('${context.tr(T.revReasonLabel)}: ${isolated(review.hiddenReason)}'),
            ] else ...[
              if (review.editsLeft > 0 && review.editUntil != null) ...[
                Text(context.tr(T.revEditUntil, formatDateTime(review.editUntil!)), style: styles.bodySmall),
                Text(context.tr(T.revEditsLeft, review.editsLeft), style: styles.bodySmall),
              ] else
                Text(context.tr(T.revNoEdits), style: styles.bodySmall),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  if (review.can('edit'))
                    OutlinedButton.icon(
                      onPressed: busy ? null : onEdit,
                      icon: const Icon(Icons.edit_outlined),
                      label: Text(context.tr(T.revEdit)),
                    ),
                  if (review.can('republish'))
                    FilledButton.icon(
                      onPressed: busy ? null : onRepublish,
                      icon: const Icon(Icons.publish),
                      label: Text(context.tr(T.revRepublish)),
                    ),
                  if (review.can('withdraw'))
                    OutlinedButton.icon(
                      style: OutlinedButton.styleFrom(foregroundColor: Palette.danger),
                      onPressed: busy ? null : onWithdraw,
                      icon: const Icon(Icons.visibility_off_outlined),
                      label: Text(context.tr(T.revWithdraw)),
                    ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

// --- On the Customer's order ---------------------------------------------------------------------------------

/// Review buttons for the lines of the Customer's own delivered order. Only the lines the server marks
/// (`can_review`) or already reviewed are drawn; a repeat purchase of a product offers no second review.
class OrderReviewLines extends StatelessWidget {
  const OrderReviewLines({super.key, required this.session, required this.lines, required this.onChanged});

  final Session session;
  final List<OrderLine> lines;
  final VoidCallback onChanged;

  @override
  Widget build(BuildContext context) {
    final shown = [
      for (final line in lines)
        if (line.product != null && (line.canReview || line.review != null)) line,
    ];
    if (shown.isEmpty) return const SizedBox.shrink();
    final styles = Theme.of(context).textTheme;
    return Section(
      title: context.tr(T.revTitle),
      children: [
        for (final line in shown)
          Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              Text(line.title, style: styles.titleSmall),
              if (line.review != null)
                Wrap(
                  spacing: 8,
                  runSpacing: 4,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(context.tr(T.revOrderLine), style: styles.bodySmall),
                    RatingStars(line.review!.rating.toDouble()),
                    Tag(
                      context.tr(switch (line.review!.state) {
                        'hidden' => T.revStateHidden,
                        'withdrawn' => T.revStateWithdrawn,
                        _ => T.revStatePublished,
                      }),
                      tone: switch (line.review!.state) {
                        'hidden' => Tone.danger,
                        'withdrawn' => Tone.neutral,
                        _ => Tone.success,
                      },
                    ),
                    TextButton(onPressed: () => openMyReviews(context, session), child: Text(context.tr(T.revMine))),
                  ],
                )
              else ...[
                if (line.reviewUntil != null)
                  Text(context.tr(T.revUntil, formatDateTime(line.reviewUntil!)), style: styles.bodySmall),
                Align(
                  alignment: AlignmentDirectional.centerStart,
                  child: FilledButton.icon(
                    onPressed: () async {
                      final done = await openReviewForm(context, session, product: line.product!, title: line.title);
                      if (done != null) onChanged();
                    },
                    icon: const Icon(Icons.rate_review_outlined),
                    label: Text(context.tr(T.revWrite)),
                  ),
                ),
              ],
            ],
          ),
      ],
    );
  }
}

// --- A page at a time ----------------------------------------------------------------------------------------------

/// A list loaded a page at a time. It reads again, from the server, when its store (the reviews store, or another
/// account-scoped one such as the reports store) says something changed, and drops an answer that arrives after the account did.
class PagedList<R> extends StatefulWidget {
  const PagedList({
    super.key,
    required this.session,
    required this.load,
    required this.item,
    required this.empty,
    this.header,
    this.store,
    this.id,
    this.maxWidth = 720,
  });

  final Session session;
  final Future<Paged<R>> Function(int page) load;

  /// Names an item. With it, one that has moved to a later page meanwhile is not listed twice.
  final Object Function(R item)? id;
  final Widget Function(BuildContext context, R item) item;
  final Widget Function(BuildContext context) empty;
  final List<Widget> Function(BuildContext context)? header;
  final RevisionStore? store; // the reviews store when none is given
  final double maxWidth;

  @override
  State<PagedList<R>> createState() => PagedListState<R>();
}

class PagedListState<R> extends State<PagedList<R>> {
  RevisionStore get _store => widget.store ?? widget.session.reviews;

  List<R> _items = [];
  int _page = 1;
  bool _more = false;
  bool _loading = true;
  bool _loadingMore = false;
  ApiError? _error;
  int _token = 0; // only the newest request may change the screen
  int _seen = 0; // the store's revision this list was last read at
  late final int _mine = _store.epoch; // the account this list was opened for

  @override
  void initState() {
    super.initState();
    _seen = _store.revision;
    _store.addListener(_changed);
    unawaited(_reload());
  }

  @override
  void dispose() {
    _store.removeListener(_changed);
    super.dispose();
  }

  void _changed() {
    if (_store.revision == _seen) return;
    _seen = _store.revision;
    if (_store.epoch != _mine) {
      // Another account, or other authority: nothing read before may stay on screen, and nothing is read again.
      _token++;
      setState(() {
        _items = [];
        _more = false;
        _error = null;
        _loading = false;
      });
      return;
    }
    unawaited(_reload());
  }

  Future<void> _reload() async {
    final token = ++_token;
    final epoch = _store.epoch;
    setState(() {
      _loading = _items.isEmpty; // a list already on screen stays while it is read again
      _loadingMore = false;
      _error = null;
    });
    try {
      final data = await widget.load(1);
      if (!mounted || token != _token || epoch != _store.epoch) return;
      setState(() {
        _items = data.results;
        _more = data.hasNext;
        _page = 1;
        _loading = false;
      });
    } on ApiError catch (error) {
      if (!mounted || token != _token) return;
      setState(() {
        _error = error;
        _loading = false;
      });
    }
  }

  Future<void> _loadMore() async {
    final token = _token;
    final epoch = _store.epoch;
    setState(() {
      _loadingMore = true;
      _error = null;
    });
    try {
      final data = await widget.load(_page + 1);
      if (!mounted || token != _token || epoch != _store.epoch) return;
      final id = widget.id;
      final listed = id == null ? null : _items.map(id).toSet();
      setState(() {
        _items = [..._items, ...data.results.where((item) => listed?.add(id!(item)) ?? true)];
        _more = data.hasNext;
        _page += 1;
        _loadingMore = false;
      });
    } on ApiError catch (error) {
      if (!mounted || token != _token) return;
      setState(() {
        _error = error;
        _loadingMore = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) => _store.epoch != _mine
      ? const SizedBox.shrink()
      : RefreshIndicator(
          onRefresh: _reload,
          child: PageBody(
            physics: const AlwaysScrollableScrollPhysics(),
            maxWidth: widget.maxWidth,
            children: [
              ...?widget.header?.call(context),
              if (_loading)
                const Skeleton()
              else if (_error != null && _items.isEmpty)
                ErrorState(_error!, onRetry: _reload)
              else if (_items.isEmpty)
                widget.empty(context)
              else ...[
                for (final item in _items) widget.item(context, item),
                if (_error != null) Notice.error(errorText(context, _error!)),
                if (_more)
                  Center(
                    child: OutlinedButton(
                      onPressed: _loadingMore ? null : _loadMore,
                      child: Text(context.tr(T.loadMore)),
                    ),
                  ),
              ],
            ],
          ),
        );
}
