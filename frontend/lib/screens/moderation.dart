/// The Super Admin's reports and review moderation (Stage 12.5): the queue of reports, a report in detail with what the
/// reporter filed, the evidence candidates and the resolution form; and the review list with hide and restore. Only the
/// Super Admin is offered these (`sectionsFor`) and the server refuses anyone else.
///
/// The screens do not redo what the server decides. A review is hidden or restored with the version the person was looking at,
/// a resolution is exactly the parameters chosen, and a refusal (a stale version, a closed report, evidence that is no
/// longer the current state) reloads the authoritative state and leaves the decision to the person: nothing is ever sent
/// again automatically, and never with a newer version. Product removal, selling restrictions and account changes stay in
/// their own screens; the buttons here only lead to them.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../reports.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'overview.dart' show Nav;
import 'reporting.dart' show reasonText, targetText;
import 'reviews.dart' show PagedList;

T adminStatusText(String status) => switch (status) {
  'open' => T.modStatusOpen,
  'dismissed' => T.modStatusDismissed,
  'action_taken' => T.modStatusActionTaken,
  _ => T.modStatusWithdrawn,
};

Tone adminStatusTone(String status) => switch (status) {
  'open' => Tone.saffron,
  'action_taken' => Tone.success,
  _ => Tone.neutral,
};

T actionText(String action) => switch (action) {
  'hide_review' => T.modActionHide,
  'remove_product' => T.modActionRemove,
  'restrict_shop' => T.modActionRestrict,
  _ => T.modActionSanction,
};

T reviewStateText(String state) => switch (state) {
  'hidden' => T.revStateHidden,
  'withdrawn' => T.revStateWithdrawn,
  _ => T.revStatePublished,
};

/// What each kind of report can be closed with. The server accepts exactly these.
const resolutionActions = {
  'review': ['hide_review'],
  'product': ['remove_product', 'sanction_owner'],
  'shop': ['restrict_shop', 'sanction_owner'],
};

String? _noteProblem(BuildContext context, String text, {int max = 1000, T? short, T? long}) {
  final length = text.trim().runes.length;
  if (length < 3) return context.tr(short ?? T.modNoteShort);
  if (length > max) return context.tr(long ?? T.modNoteLong);
  return null;
}

/// A refused moderation request in words. A lost connection is worded by the caller, who knows what was read afterwards.
String moderationError(BuildContext context, ApiError error) => switch (error.code) {
  'report_closed' => context.tr(T.modErrClosed),
  'review_changed' || 'invalid_transition' => context.tr(T.modErrChanged),
  'evidence_required' => context.tr(T.modEvidenceRequired),
  _ => errorText(context, error),
};

// --- The queue ------------------------------------------------------------------------------------------------

class ReportsAdminView extends StatefulWidget {
  const ReportsAdminView({super.key, required this.session, required this.nav, this.initialStatus, this.initialType});

  final Session session;
  final Nav nav;
  final String? initialStatus;
  final String? initialType;

  @override
  State<ReportsAdminView> createState() => _ReportsAdminViewState();
}

class _ReportsAdminViewState extends State<ReportsAdminView> {
  late String? _status = widget.initialStatus;
  late String? _type = widget.initialType;

  static const _statuses = [null, 'open', 'dismissed', 'action_taken', 'withdrawn'];
  static const _types = [null, 'product', 'shop', 'review'];

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              ChipRow(
                children: [
                  for (final code in _statuses)
                    ChoiceChip(
                      label: Text(context.tr(code == null ? T.all : adminStatusText(code))),
                      selected: _status == code,
                      onSelected: (_) => setState(() => _status = code),
                    ),
                ],
              ),
              ChipRow(
                children: [
                  for (final code in _types)
                    ChoiceChip(
                      label: Text(context.tr(code == null ? T.all : targetText(code))),
                      selected: _type == code,
                      onSelected: (_) => setState(() => _type = code),
                    ),
                ],
              ),
            ],
          ),
        ),
        Expanded(
          child: PagedList<AdminReportRow>(
            key: ValueKey('$_status|$_type'),
            session: session,
            store: session.reports,
            maxWidth: 900,
            load: (page) => session.api.adminReports(status: _status, type: _type, page: page),
            item: (context, row) => AdminReportCard(
              row: row,
              onTap: () => Navigator.of(context).push<void>(
                MaterialPageRoute(
                  builder: (_) => ReportDetailScreen(session: session, id: row.id, nav: widget.nav),
                ),
              ),
            ),
            empty: (context) => MessageState(
              icon: Icons.flag_outlined,
              title: context.tr(T.modReportsNone),
              text: context.tr(T.modReportsNoneText),
            ),
          ),
        ),
      ],
    );
  }
}

class AdminReportCard extends StatelessWidget {
  const AdminReportCard({super.key, required this.row, required this.onTap});

  final AdminReportRow row;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Tag(context.tr(targetText(row.target.type)), icon: Icons.flag_outlined),
                  Tag(context.tr(adminStatusText(row.status)), tone: adminStatusTone(row.status)),
                  if (row.action.isNotEmpty) Tag(context.tr(actionText(row.action)), tone: Tone.success),
                ],
              ),
              Text(isolated(row.label), style: styles.titleMedium),
              Text(context.tr(reasonText(row.reason)), style: styles.bodyMedium),
              Text(
                [
                  if (row.reporter != null) isolated(row.reporter!.fullName),
                  ltr(formatDateTime(row.createdAt)),
                ].join('  ·  '),
                style: styles.bodySmall,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// --- One report -----------------------------------------------------------------------------------------------

class ReportDetailScreen extends StatefulWidget {
  const ReportDetailScreen({super.key, required this.session, required this.id, required this.nav});

  final Session session;
  final int id;
  final Nav nav;

  @override
  State<ReportDetailScreen> createState() => _ReportDetailScreenState();
}

class _ReportDetailScreenState extends State<ReportDetailScreen> {
  AdminReportDetail? _detail;
  ApiError? _error;
  bool _loading = true;
  int _token = 0;
  late final int _epoch = widget.session.reports.epoch;

  @override
  void initState() {
    super.initState();
    widget.session.reports.addListener(_authorityMoved);
    unawaited(_load());
  }

  @override
  void dispose() {
    widget.session.reports.removeListener(_authorityMoved);
    super.dispose();
  }

  /// A sign-out or a change of role: this screen then draws nothing.
  void _authorityMoved() {
    if (mounted && _epoch != widget.session.reports.epoch) setState(() {});
  }

  Future<void> _load() async {
    final token = ++_token;
    setState(() {
      _loading = _detail == null;
      _error = null;
    });
    try {
      final detail = await widget.session.api.adminReport(widget.id);
      if (!mounted || token != _token || _epoch != widget.session.reports.epoch) return;
      setState(() {
        _detail = detail;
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

  /// Leaves this screen and lets the shell open another section.
  void _go(String section, [Map<String, String> args = const {}]) {
    Navigator.of(context).pop();
    widget.nav(section, args);
  }

  @override
  Widget build(BuildContext context) {
    // The account changed (sign-out, role change): nothing read before may stay on screen.
    if (_epoch != widget.session.reports.epoch) {
      return Scaffold(appBar: AppBar(), body: const SizedBox.shrink());
    }
    final styles = Theme.of(context).textTheme;
    final d = _detail;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.modReports))),
      body: SafeArea(
        top: false,
        child: _loading
            ? const PageBody(children: [Skeleton()])
            : d == null
            ? PageBody(children: [ErrorState(_error!, onRetry: _load)])
            : PageBody(
                maxWidth: 760,
                children: [
                  Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Tag(context.tr(targetText(d.row.target.type)), icon: Icons.flag_outlined),
                      Tag(context.tr(adminStatusText(d.row.status)), tone: adminStatusTone(d.row.status)),
                      if (d.otherOpen > 0) Tag(context.tr(T.modOtherOpen, d.otherOpen), tone: Tone.saffron),
                    ],
                  ),
                  Text(isolated(d.row.label), style: styles.titleLarge),
                  Section(
                    children: [
                      _line(context, T.modReason, context.tr(reasonText(d.row.reason))),
                      _line(context, T.modReporter, d.row.reporter == null ? '-' : isolated(d.row.reporter!.fullName)),
                      _line(context, T.modFiledOn, ltr(formatDateTime(d.row.createdAt))),
                      if (d.row.closedAt != null) _line(context, T.modClosedOn, ltr(formatDateTime(d.row.closedAt!))),
                      Text(context.tr(T.modDetails), style: styles.labelLarge),
                      d.details.isEmpty ? Text(context.tr(T.modNoDetails)) : SelectableText(d.details),
                    ],
                  ),
                  _TargetSection(detail: d, go: _go, session: widget.session),
                  if (d.snapshotRating != null)
                    Section(
                      title: context.tr(T.modSnapshot),
                      children: [
                        Text('${ltr('${d.snapshotRating}')} / ${ltr('5')}', style: styles.titleMedium),
                        if ((d.snapshotBody ?? '').isNotEmpty) SelectableText(d.snapshotBody!),
                        Text(context.tr(T.modSnapshotVersion, d.snapshotVersion ?? 0), style: styles.bodySmall),
                      ],
                    ),
                  if (d.row.isOpen)
                    ResolveForm(
                      key: ValueKey('resolve ${d.row.id}'),
                      session: widget.session,
                      detail: d,
                      onChanged: _load,
                    )
                  else
                    _Resolution(detail: d),
                ],
              ),
      ),
    );
  }
}

Widget _line(BuildContext context, T label, String value) => Wrap(
  spacing: 8,
  children: [
    Text('${context.tr(label)}:', style: Theme.of(context).textTheme.labelLarge),
    Text(value),
  ],
);

/// The reported object as it is now, and the ways to the screens that can act on it.
class _TargetSection extends StatelessWidget {
  const _TargetSection({required this.detail, required this.go, required this.session});

  final AdminReportDetail detail;
  final void Function(String section, [Map<String, String> args]) go;
  final Session session;

  @override
  Widget build(BuildContext context) {
    final t = detail.target;
    final styles = Theme.of(context).textTheme;
    return Section(
      title: context.tr(T.modTargetNow),
      children: [
        switch (t.type) {
          'product' => Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              Text(isolated(t.title), style: styles.titleMedium),
              Tag(t.status, tone: Tone.neutral),
            ],
          ),
          'shop' => Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              Text(isolated(t.title), style: styles.titleMedium),
              if (t.restricted) Tag(context.tr(T.modActionRestrict), tone: Tone.saffron),
            ],
          ),
          _ => Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 4,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 4,
                children: [
                  Tag(context.tr(reviewStateText(t.status)), tone: t.status == 'hidden' ? Tone.saffron : Tone.teal),
                  if (t.version != null) Text(context.tr(T.modVersionNow, t.version!), style: styles.bodySmall),
                ],
              ),
              if (t.reviewer != null) _line(context, T.modReviewAuthor, isolated(t.reviewer!.fullName)),
              if (t.product != null) _line(context, T.modReviewProduct, isolated(t.product!)),
              if ((t.rating ?? 0) > 0) Text('${ltr('${t.rating}')} / ${ltr('5')}', style: styles.titleMedium),
              if (t.body.isNotEmpty) SelectableText(t.body),
            ],
          ),
        },
        Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            if (t.type == 'product' && t.shop != null)
              OutlinedButton(
                onPressed: () => go('products', {'shop': '${t.shop}'}),
                child: Text(context.tr(T.modOpenProducts)),
              ),
            if (t.type == 'shop') OutlinedButton(onPressed: () => go('shops'), child: Text(context.tr(T.modOpenShops))),
            if (t.type == 'review')
              OutlinedButton(
                onPressed: () => Navigator.of(context).push<void>(
                  MaterialPageRoute(
                    builder: (_) => ReviewDetailScreen(session: session, id: t.id),
                  ),
                ),
                child: Text(context.tr(T.rptOpenTarget)),
              ),
            if (t.type == 'review' && t.productId != null)
              OutlinedButton(
                onPressed: () => go('reviews', {'product': '${t.productId}'}),
                child: Text(context.tr(T.modOpenReviewsOfProduct)),
              ),
          ],
        ),
      ],
    );
  }
}

/// How a closed report was closed. Private: it is shown here and nowhere the reporter or the public can reach.
class _Resolution extends StatelessWidget {
  const _Resolution({required this.detail});

  final AdminReportDetail detail;

  @override
  Widget build(BuildContext context) {
    final e = detail.evidence;
    return Section(
      title: context.tr(T.modResolution),
      children: [
        Wrap(children: [Tag(context.tr(adminStatusText(detail.row.status)), tone: adminStatusTone(detail.row.status))]),
        if (detail.resolver != null) _line(context, T.modResolver, isolated(detail.resolver!.fullName)),
        if (detail.note.isNotEmpty) ...[
          Text(context.tr(T.modNote), style: Theme.of(context).textTheme.labelLarge),
          SelectableText(detail.note),
        ],
        if (e != null) ...[
          Text(context.tr(T.modEvidence), style: Theme.of(context).textTheme.labelLarge),
          Text('${context.tr(actionText(e.action))}  ·  ${ltr(formatDateTime(e.createdAt))}'),
          if (e.reason.isNotEmpty) Text(isolated(e.reason)),
        ],
      ],
    );
  }
}

// --- The resolution form --------------------------------------------------------------------------------------

class ResolveForm extends StatefulWidget {
  const ResolveForm({super.key, required this.session, required this.detail, required this.onChanged});

  final Session session;
  final AdminReportDetail detail;

  /// Called when the authoritative state should be read again (a closure, a conflict).
  final Future<void> Function() onChanged;

  @override
  State<ResolveForm> createState() => _ResolveFormState();
}

class _ResolveFormState extends State<ResolveForm> {
  final _note = TextEditingController();
  final _hideReason = TextEditingController();
  String _outcome = 'dismissed';
  String? _action;
  bool _inline = true;
  int? _evidence;
  bool _busy = false;
  String? _message;
  String? _noteError;
  String? _reasonError;
  String? _evidenceError;
  List<EvidenceItem>? _candidates;
  ApiError? _candidatesError;
  bool _loadingCandidates = false;

  AdminReportDetail get _d => widget.detail;
  String get _type => _d.row.target.type;
  List<String> get _actions => resolutionActions[_type] ?? const [];

  /// Hiding in the same step needs a review that is not hidden and the version this screen read.
  bool get _canHideNow => _type == 'review' && _d.target.status != 'hidden' && _d.target.version != null;

  @override
  void initState() {
    super.initState();
    _action = _actions.first;
    _inline = _canHideNow;
  }

  @override
  void didUpdateWidget(ResolveForm old) {
    super.didUpdateWidget(old);
    if (!_canHideNow && _inline) _inline = false; // the review changed under us: the person chooses again
  }

  @override
  void dispose() {
    _note.dispose();
    _hideReason.dispose();
    super.dispose();
  }

  bool get _needsEvidence => _outcome == 'action_taken' && !(_action == 'hide_review' && _inline);

  Future<void> _loadCandidates() async {
    if (_loadingCandidates) return;
    final epoch = widget.session.reports.epoch;
    setState(() {
      _loadingCandidates = true;
      _candidatesError = null;
    });
    try {
      final found = await widget.session.api.reportEvidence(_d.row.id);
      if (!mounted || epoch != widget.session.reports.epoch) return;
      setState(() {
        _candidates = found;
        _loadingCandidates = false;
        if (!found.any((e) => e.id == _evidence)) _evidence = null;
      });
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _candidatesError = error;
        _loadingCandidates = false;
      });
    }
  }

  bool _validate() {
    final note = _noteProblem(context, _note.text);
    String? reason;
    String? evidence;
    if (_outcome == 'action_taken') {
      if (_action == 'hide_review' && _inline) {
        reason = _noteProblem(
          context,
          _hideReason.text,
          max: 500,
          short: T.modHideReasonShort,
          long: T.modHideReasonLong,
        );
      } else if (_evidence == null) {
        evidence = context.tr(T.modEvidenceRequired);
      }
    }
    setState(() {
      _noteError = note;
      _reasonError = reason;
      _evidenceError = evidence;
    });
    return note == null && reason == null && evidence == null;
  }

  /// Exactly what the person decided: nothing is added, changed or dropped between the tap and the request.
  Map<String, Object?> _body() => {
    'outcome': _outcome,
    'note': _note.text.trim(),
    if (_outcome == 'action_taken') ...{
      'action': _action,
      if (_action == 'hide_review' && _inline) ...{
        'expected_version': _d.target.version,
        'hide_reason': _hideReason.text.trim(),
      } else
        'evidence': _evidence,
    },
  };

  Future<void> _submit() async {
    if (_busy || !_validate()) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    final result = await widget.session.reports.resolve(_d.row.id, _body());
    if (!mounted) return;
    if (result.stale) {
      Navigator.of(context).pop();
      return;
    }
    if (result.ok) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(context.tr(result.reconciled ? T.modReconciled : T.modClosedDone))));
      await widget.onChanged();
      if (mounted) setState(() => _busy = false); // normally the closed report replaces this form
      return;
    }
    final error = result.error!;
    setState(() {
      _busy = false;
      _message = isUncertain(error)
          ? context.tr(result.notApplied ? T.modNotApplied : T.modUnknown)
          : moderationError(context, error);
    });
    if (error.code == 'evidence_invalid') {
      unawaited(_loadCandidates());
    } else if (error.status == 409) {
      await widget.onChanged(); // the state moved on: read it; what was typed stays
    }
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Section(
      title: context.tr(T.modResolve),
      children: [
        ChipRow(
          children: [
            ChoiceChip(
              label: Text(context.tr(T.modOutcomeDismiss)),
              selected: _outcome == 'dismissed',
              onSelected: _busy ? null : (_) => setState(() => _outcome = 'dismissed'),
            ),
            ChoiceChip(
              label: Text(context.tr(T.modOutcomeAction)),
              selected: _outcome == 'action_taken',
              onSelected: _busy
                  ? null
                  : (_) {
                      setState(() => _outcome = 'action_taken');
                      if (_needsEvidence && _candidates == null) unawaited(_loadCandidates());
                    },
            ),
          ],
        ),
        if (_outcome == 'action_taken') ...[
          Text(context.tr(T.modActionLabel), style: styles.labelLarge),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final a in _actions)
                ChoiceChip(
                  label: Text(context.tr(actionText(a))),
                  selected: _action == a,
                  onSelected: _busy
                      ? null
                      : (_) {
                          setState(() {
                            _action = a;
                            _evidence = null;
                          });
                          if (_needsEvidence && _candidates == null) unawaited(_loadCandidates());
                        },
                ),
            ],
          ),
          if (_action == 'hide_review')
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                ChoiceChip(
                  label: Text(context.tr(T.modHideNow)),
                  selected: _inline,
                  onSelected: _busy || !_canHideNow ? null : (_) => setState(() => _inline = true),
                ),
                ChoiceChip(
                  label: Text(context.tr(T.modUseEvidence)),
                  selected: !_inline,
                  onSelected: _busy
                      ? null
                      : (_) {
                          setState(() => _inline = false);
                          if (_candidates == null) unawaited(_loadCandidates());
                        },
                ),
              ],
            ),
          if (_action == 'hide_review' && _inline)
            TextField(
              controller: _hideReason,
              enabled: !_busy,
              minLines: 2,
              maxLines: 4,
              onChanged: (_) => setState(() => _reasonError = null),
              decoration: InputDecoration(
                labelText: context.tr(T.modHideReason),
                helperText: context.tr(T.modHideReasonHelp),
                errorText: _reasonError,
                counter: Text(ltr('${_hideReason.text.trim().runes.length} / 500'), style: styles.bodySmall),
              ),
            )
          else
            _evidenceChooser(context),
        ],
        TextField(
          controller: _note,
          enabled: !_busy,
          minLines: 3,
          maxLines: 6,
          onChanged: (_) => setState(() => _noteError = null),
          decoration: InputDecoration(
            labelText: context.tr(T.modNoteLabel),
            helperText: context.tr(T.modNoteHelp),
            helperMaxLines: 3,
            errorText: _noteError,
            counter: Text(ltr('${_note.text.trim().runes.length} / 1000'), style: styles.bodySmall),
            alignLabelWithHint: true,
          ),
        ),
        if (_message != null) Notice.error(_message!),
        BusyButton(label: context.tr(T.modResolve), busy: _busy, onPressed: _submit),
      ],
    );
  }

  Widget _evidenceChooser(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final shown = [
      for (final e in _candidates ?? const <EvidenceItem>[])
        if (e.action == _action) e,
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 6,
      children: [
        Row(
          children: [
            Expanded(child: Text(context.tr(T.modEvidenceChoose), style: styles.labelLarge)),
            IconButton(
              tooltip: context.tr(T.ordRefresh),
              icon: const Icon(Icons.refresh),
              onPressed: _busy || _loadingCandidates ? null : _loadCandidates,
            ),
          ],
        ),
        if (_loadingCandidates)
          const LinearProgressIndicator()
        else if (_candidatesError != null)
          Notice.error(errorText(context, _candidatesError!))
        else if (_candidates == null)
          OutlinedButton(onPressed: _loadCandidates, child: Text(context.tr(T.modEvidenceChoose)))
        else if (shown.isEmpty)
          Notice(context.tr(T.modEvidenceNone), tone: Tone.saffron)
        else
          for (final e in shown)
            ListTile(
              contentPadding: EdgeInsets.zero,
              selected: _evidence == e.id,
              leading: Icon(_evidence == e.id ? Icons.radio_button_checked : Icons.radio_button_unchecked),
              title: Text(context.tr(actionText(e.action))),
              subtitle: Text(
                [ltr(formatDateTime(e.createdAt)), if (e.reason.isNotEmpty) isolated(e.reason)].join('  ·  '),
              ),
              onTap: _busy
                  ? null
                  : () => setState(() {
                      _evidence = e.id;
                      _evidenceError = null;
                    }),
            ),
        if (_evidenceError != null) Text(_evidenceError!, style: styles.bodySmall?.copyWith(color: Palette.danger)),
      ],
    );
  }
}

// --- Reviews ---------------------------------------------------------------------------------------------------

class ReviewsAdminView extends StatefulWidget {
  const ReviewsAdminView({super.key, required this.session, this.initialState, this.initialProduct});

  final Session session;
  final String? initialState;
  final int? initialProduct;

  @override
  State<ReviewsAdminView> createState() => _ReviewsAdminViewState();
}

class _ReviewsAdminViewState extends State<ReviewsAdminView> {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  late String? _state = widget.initialState;
  late int? _product = widget.initialProduct;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              AppField(
                label: context.tr(T.search),
                hint: context.tr(T.modSearchHint),
                icon: Icons.search,
                controller: _search,
                onChanged: (text) {
                  _debounce?.cancel();
                  _debounce = Timer(const Duration(milliseconds: 400), () {
                    if (mounted && text.trim() != _query) setState(() => _query = text.trim());
                  });
                },
              ),
              ChipRow(
                children: [
                  for (final code in const [null, 'published', 'withdrawn', 'hidden'])
                    ChoiceChip(
                      label: Text(context.tr(code == null ? T.all : reviewStateText(code))),
                      selected: _state == code,
                      onSelected: (_) => setState(() => _state = code),
                    ),
                  if (_product != null)
                    InputChip(
                      label: Text(context.tr(T.modReviewProduct)),
                      onDeleted: () => setState(() => _product = null),
                    ),
                ],
              ),
            ],
          ),
        ),
        Expanded(
          child: PagedList<AdminReview>(
            key: ValueKey('$_state|$_query|$_product'),
            session: session,
            store: session.reports,
            maxWidth: 900,
            load: (page) => session.api.adminReviews(state: _state, product: _product, search: _query, page: page),
            item: (context, review) => AdminReviewCard(
              review: review,
              onTap: () => Navigator.of(context).push<void>(
                MaterialPageRoute(
                  builder: (_) => ReviewDetailScreen(session: session, id: review.id),
                ),
              ),
            ),
            empty: (context) => MessageState(icon: Icons.rate_review_outlined, title: context.tr(T.modReviewsNone)),
          ),
        ),
      ],
    );
  }
}

class AdminReviewCard extends StatelessWidget {
  const AdminReviewCard({super.key, required this.review, required this.onTap});

  final AdminReview review;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Card(
      child: InkWell(
        borderRadius: BorderRadius.circular(16),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Tag(context.tr(reviewStateText(review.state)), tone: review.isHidden ? Tone.saffron : Tone.teal),
                  Text('${ltr('${review.rating}')} / ${ltr('5')}', style: styles.labelLarge),
                  if (review.openReports > 0)
                    Tag(context.tr(T.modOpenReportsCount, review.openReports), tone: Tone.saffron),
                ],
              ),
              Text(isolated(review.productTitle), style: styles.titleMedium),
              if (review.body.isNotEmpty) Text(review.body, maxLines: 3, overflow: TextOverflow.ellipsis),
              Text(
                [
                  if (review.reviewer != null) isolated(review.reviewer!.fullName),
                  ltr(formatDate(review.createdAt)),
                ].join('  ·  '),
                style: styles.bodySmall,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class ReviewDetailScreen extends StatefulWidget {
  const ReviewDetailScreen({super.key, required this.session, required this.id});

  final Session session;
  final int id;

  @override
  State<ReviewDetailScreen> createState() => _ReviewDetailScreenState();
}

class _ReviewDetailScreenState extends State<ReviewDetailScreen> {
  AdminReview? _review;
  ApiError? _error;
  bool _loading = true;
  bool _busy = false;
  String? _message;
  int _token = 0;
  late final int _epoch = widget.session.reports.epoch;

  @override
  void initState() {
    super.initState();
    widget.session.reports.addListener(_authorityMoved);
    unawaited(_load());
  }

  @override
  void dispose() {
    widget.session.reports.removeListener(_authorityMoved);
    super.dispose();
  }

  /// A sign-out or a change of role: this screen then draws nothing.
  void _authorityMoved() {
    if (mounted && _epoch != widget.session.reports.epoch) setState(() {});
  }

  Future<void> _load() async {
    final token = ++_token;
    setState(() {
      _loading = _review == null;
      _error = null;
    });
    try {
      final review = await widget.session.api.adminReview(widget.id);
      if (!mounted || token != _token || _epoch != widget.session.reports.epoch) return;
      setState(() {
        _review = review;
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

  Future<String?> _askReason() => showDialog<String>(context: context, builder: (_) => const _ReasonDialog());

  /// One change, sent once, with the version on screen. What came back (or what was read after a lost answer) is shown.
  Future<void> _change(Future<ModResult<AdminReview>> Function(AdminReview review) send, T done) async {
    final review = _review;
    if (review == null || _busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    final result = await send(review);
    if (!mounted) return;
    if (result.stale) {
      Navigator.of(context).pop();
      return;
    }
    if (result.ok) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(context.tr(result.reconciled ? T.modReconciled : done))));
      setState(() {
        _review = result.value;
        _busy = false;
      });
      return;
    }
    final error = result.error!;
    setState(() {
      _busy = false;
      _message = isUncertain(error)
          ? context.tr(result.notApplied ? T.modNotApplied : T.modUnknown)
          : moderationError(context, error);
    });
    if (error.status == 409) await _load(); // the review is not what was on screen: show what it is now, and stop there
  }

  Future<void> _hide() async {
    final reason = await _askReason();
    if (reason == null || !mounted) return;
    await _change((review) => widget.session.reports.hideReview(review, reason), T.modHiddenDone);
  }

  Future<void> _restore() async {
    final yes = await confirm(
      context,
      title: context.tr(T.modRestoreTitle),
      subject: isolated(_review!.productTitle),
      text: context.tr(T.modRestoreText),
      action: context.tr(T.modRestore),
      keep: context.tr(T.cancel),
      destructive: false,
      icon: Icons.visibility_outlined,
    );
    if (!yes || !mounted) return;
    await _change((review) => widget.session.reports.restoreReview(review), T.modRestoredDone);
  }

  @override
  Widget build(BuildContext context) {
    if (_epoch != widget.session.reports.epoch) return Scaffold(appBar: AppBar(), body: const SizedBox.shrink());
    final styles = Theme.of(context).textTheme;
    final r = _review;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.modReviews))),
      body: SafeArea(
        top: false,
        child: _loading
            ? const PageBody(children: [Skeleton()])
            : r == null
            ? PageBody(children: [ErrorState(_error!, onRetry: _load)])
            : PageBody(
                maxWidth: 760,
                children: [
                  Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Tag(context.tr(reviewStateText(r.state)), tone: r.isHidden ? Tone.saffron : Tone.teal),
                      if (r.openReports > 0) Tag(context.tr(T.modOpenReportsCount, r.openReports), tone: Tone.saffron),
                      if (r.edited) Tag(context.tr(T.revEdited), tone: Tone.neutral),
                    ],
                  ),
                  Text(isolated(r.productTitle), style: styles.titleLarge),
                  Text('${ltr('${r.rating}')} / ${ltr('5')}', style: styles.titleMedium),
                  if (r.body.isNotEmpty) SelectableText(r.body),
                  Section(
                    children: [
                      if (r.reviewer != null) _line(context, T.modReviewAuthor, isolated(r.reviewer!.fullName)),
                      _line(context, T.modFiledOn, ltr(formatDateTime(r.createdAt))),
                      Text(context.tr(T.modVersionNow, r.version), style: styles.bodySmall),
                      if (r.isHidden) ...[
                        if (r.hiddenBy != null) _line(context, T.modHiddenBy, isolated(r.hiddenBy!.fullName)),
                        if (r.hiddenAt != null) _line(context, T.modClosedOn, ltr(formatDateTime(r.hiddenAt!))),
                        _line(context, T.modHiddenReason, isolated(r.hiddenReason)),
                      ],
                    ],
                  ),
                  if (_message != null) Notice.error(_message!),
                  if (r.isHidden)
                    BusyButton(label: context.tr(T.modRestore), busy: _busy, onPressed: _restore)
                  else
                    BusyButton(label: context.tr(T.modHide), busy: _busy, onPressed: _hide),
                ],
              ),
      ),
    );
  }
}

/// Asks for the reason a hidden review's author will see (3 to 500 characters) and answers it, or null on cancel.
class _ReasonDialog extends StatefulWidget {
  const _ReasonDialog();

  @override
  State<_ReasonDialog> createState() => _ReasonDialogState();
}

class _ReasonDialogState extends State<_ReasonDialog> {
  final _reason = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(context.tr(T.modHideTitle)),
    content: SizedBox(
      width: 400,
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            Text(context.tr(T.modHideText)),
            TextField(
              controller: _reason,
              autofocus: true,
              minLines: 2,
              maxLines: 4,
              onChanged: (_) => setState(() => _error = null),
              decoration: InputDecoration(
                labelText: context.tr(T.modHideReason),
                helperText: context.tr(T.modHideReasonHelp),
                errorText: _error,
                counter: Text(ltr('${_reason.text.trim().runes.length} / 500')),
              ),
            ),
          ],
        ),
      ),
    ),
    actions: [
      TextButton(onPressed: () => Navigator.of(context).pop(), child: Text(context.tr(T.cancel))),
      FilledButton(
        onPressed: () {
          final problem = _noteProblem(
            context,
            _reason.text,
            max: 500,
            short: T.modHideReasonShort,
            long: T.modHideReasonLong,
          );
          if (problem != null) {
            setState(() => _error = problem);
          } else {
            Navigator.of(context).pop(_reason.text.trim());
          }
        },
        child: Text(context.tr(T.modHide)),
      ),
    ],
  );
}
