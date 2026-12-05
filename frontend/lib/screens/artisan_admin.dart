/// Reviewing Artisan applications and specialty requests.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'artisan_apply.dart';
import 'shop.dart';
import 'users.dart' show Pager;

typedef _Data = ({
  ReviewCounts counts,
  Paged<ApplicationRow> list,
  List<CategoryTree> tree,
});

const _statuses = [
  (null, T.all),
  ('pending', T.statusPending),
  ('changes_requested', T.statusChanges),
  ('approved', T.statusApproved),
  ('rejected', T.statusRejected),
  ('withdrawn', T.statusWithdrawn),
];

class ArtisanAdminView extends StatefulWidget {
  const ArtisanAdminView({super.key, required this.session, this.initialStatus});

  final Session session;
  final String? initialStatus;

  @override
  State<ArtisanAdminView> createState() => _ArtisanAdminViewState();
}

class _ArtisanAdminViewState extends State<ArtisanAdminView> {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  late String? _status = widget.initialStatus;
  bool _oldest = false;
  String? _specialty; // 'c<id>' for a category, 's<id>' for a subcategory
  int _page = 1;
  int _version = 0;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  void _filter(VoidCallback change) => setState(() {
    change();
    _page = 1;
  });

  void _typed(String text) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      if (text.trim() != _query && mounted) _filter(() => _query = text.trim());
    });
  }

  Future<_Data> _load() async {
    final api = widget.session.api;
    final specialty = _specialty;
    final results = await Future.wait([
      api.reviewCounts(),
      api.applications(
        search: _query,
        status: _status,
        category: specialty?.startsWith('c') == true ? int.parse(specialty!.substring(1)) : null,
        subcategory: specialty?.startsWith('s') == true ? int.parse(specialty!.substring(1)) : null,
        oldestFirst: _oldest,
        page: _page,
      ),
      api.catalogTree(context.appLanguage.code),
    ]);
    return (
      counts: results[0] as ReviewCounts,
      list: results[1] as Paged<ApplicationRow>,
      tree: results[2] as List<CategoryTree>,
    );
  }

  Future<void> _open(int id) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => ApplicationReviewScreen(session: widget.session, applicationId: id),
      ),
    );
    if (mounted) setState(() => _version++);
  }

  Future<void> _requests() async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => SpecialtyRequestsScreen(session: widget.session)),
    );
    if (mounted) setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return PageBody(
      maxWidth: 1000,
      children: [
        AppField(
          label: context.tr(T.search),
          hint: context.tr(T.searchHint),
          icon: Icons.search,
          controller: _search,
          onChanged: _typed,
        ),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final (code, label) in _statuses)
              ChoiceChip(
                label: Text(context.tr(label)),
                selected: _status == code,
                onSelected: (_) => _filter(() => _status = code),
              ),
          ],
        ),
        Loader<_Data>(
          key: ValueKey('$_query|$_status|$_oldest|$_specialty|$_page|$_version'),
          session: widget.session,
          load: _load,
          builder: (context, data, _) {
            final c = data.counts;
            final cards = [
              (T.totalLabel, c.total, null),
              (T.statusPending, c.pending, null),
              (T.statusApproved, c.approved, null),
              (T.statusRejected, c.rejected, null),
              (T.statusChanges, c.changes, null),
              (T.specialtyRequestsTitle, c.requests, _requests),
            ];
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 12,
              children: [
                LayoutBuilder(
                  builder: (context, box) {
                    final columns = box.maxWidth >= 760 ? 6 : 2;
                    final width = (box.maxWidth - 12 * (columns - 1)) / columns;
                    return Wrap(
                      spacing: 12,
                      runSpacing: 12,
                      children: [
                        for (final (label, value, tap) in cards)
                          SizedBox(
                            width: width,
                            child: Card(
                              clipBehavior: Clip.antiAlias,
                              child: InkWell(
                                onTap: tap,
                                child: Padding(
                                  padding: const EdgeInsets.all(14),
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Text(context.tr(label), style: styles.bodySmall),
                                      Text('$value', style: styles.headlineMedium),
                                    ],
                                  ),
                                ),
                              ),
                            ),
                          ),
                      ],
                    );
                  },
                ),
                Wrap(
                  spacing: 12,
                  runSpacing: 12,
                  children: [
                    SizedBox(
                      width: 260,
                      child: DropdownButtonFormField<String?>(
                        key: ValueKey('specialty $_specialty'),
                        initialValue: _specialty,
                        isExpanded: true,
                        decoration: InputDecoration(labelText: context.tr(T.stepSpecialties)),
                        items: [
                          DropdownMenuItem(value: null, child: Text(context.tr(T.all))),
                          for (final cat in data.tree) ...[
                            DropdownMenuItem(value: 'c${cat.id}', child: Text(cat.name)),
                            for (final s in cat.children)
                              DropdownMenuItem(value: 's${s.id}', child: Text('   ${s.name}')),
                          ],
                        ],
                        onChanged: (v) => _filter(() => _specialty = v),
                      ),
                    ),
                    SegmentedButton<bool>(
                      showSelectedIcon: false,
                      segments: [
                        ButtonSegment(value: false, label: Text(context.tr(T.sortNewest))),
                        ButtonSegment(value: true, label: Text(context.tr(T.sortOldest))),
                      ],
                      selected: {_oldest},
                      onSelectionChanged: (v) => _filter(() => _oldest = v.first),
                    ),
                  ],
                ),
                if (data.list.results.isEmpty)
                  MessageState(icon: Icons.assignment_outlined, title: context.tr(T.noApplications))
                else
                  for (final row in data.list.results)
                    Card(
                      clipBehavior: Clip.antiAlias,
                      child: ListTile(
                        onTap: () => _open(row.id),
                        title: Text(row.businessName.isEmpty ? '—' : row.businessName),
                        subtitle: Text(
                          '${row.applicantName}'
                          '${row.submittedAt == null ? '' : ' · ${ltr(formatDate(row.submittedAt!))}'}',
                        ),
                        trailing: ApplicationStatusTag(row.status),
                      ),
                    ),
                Pager(
                  page: _page,
                  shown: data.list.results.length,
                  total: data.list.count,
                  hasNext: data.list.hasNext,
                  onPage: (p) => setState(() => _page = p),
                ),
              ],
            );
          },
        ),
      ],
    );
  }
}

// --- One application --------------------------------------------------------------

class ApplicationReviewScreen extends StatefulWidget {
  const ApplicationReviewScreen({super.key, required this.session, required this.applicationId});

  final Session session;
  final int applicationId;

  @override
  State<ApplicationReviewScreen> createState() => _ApplicationReviewScreenState();
}

class _ApplicationReviewScreenState extends State<ApplicationReviewScreen> {
  final _message = TextEditingController();
  final _note = TextEditingController();
  final _reasons = <int, TextEditingController>{};
  Map<int, bool>? _approved;
  int _version = 0;
  bool _busy = false;
  ApiError? _error;
  T? _notice;
  String? _problem;

  ApiClient get _api => widget.session.api;

  @override
  void dispose() {
    _message.dispose();
    _note.dispose();
    for (final c in _reasons.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _decide(ArtisanApplication app, String action) async {
    if (_busy) return;
    final message = _message.text.trim();
    if ((action == 'reject' || action == 'request-changes') && message.isEmpty) {
      setState(() => _problem = context.tr(T.reasonRequired));
      return;
    }
    if (action == 'approve') {
      final yes = await confirm(
        context,
        title: context.tr(T.approveQuestion),
        subject: app.businessName,
        text: context.tr(T.approveSub),
        action: context.tr(T.approve),
        keep: context.tr(T.cancel),
        icon: Icons.verified_outlined,
        destructive: false,
      );
      if (!yes || !mounted) return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _problem = null;
    });
    try {
      await _api.decideApplication(app.id, action, {
        if (action == 'approve')
          'specialties': [
            for (final s in app.specialties)
              {
                'subcategory': s.subcategory,
                'approved': _approved![s.subcategory] ?? false,
                'reason': _reasons[s.subcategory]?.text.trim() ?? '',
              },
          ],
        if (action == 'note') 'note': _note.text.trim() else ...{'message': message, 'note': _note.text.trim()},
      });
      if (!mounted) return;
      _message.clear();
      _note.clear();
      setState(() {
        _notice = T.decisionSaved;
        _approved = null;
        _version++;
      });
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.manageApplications))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 820,
        children: [
          if (_notice != null) Notice.success(context.tr(_notice!)),
          if (_error != null) Notice.error(errorText(context, _error!)),
          Loader<ArtisanApplication>(
            key: ValueKey(_version),
            session: widget.session,
            load: () => _api.reviewApplication(widget.applicationId),
            builder: (context, app, _) => _body(context, app),
          ),
        ],
      ),
    ),
  );

  Widget _body(BuildContext context, ArtisanApplication app) {
    final styles = Theme.of(context).textTheme;
    final language = context.appLanguage.code;
    final applicant = app.applicant!;
    _approved ??= {for (final s in app.specialties) s.subcategory: s.available};
    final pending = app.status == 'pending';
    Widget line(String label, String value) => value.isEmpty
        ? const SizedBox.shrink()
        : Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [Text(label, style: styles.bodySmall), Text(value)],
          );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        Section(
          children: [
            Text(app.businessName, style: styles.titleLarge),
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: ApplicationStatusTag(app.status),
            ),
          ],
        ),
        Section(
          title: context.tr(T.contactInfo),
          children: [
            line(context.tr(T.applicantLabel), applicant['full_name'] as String),
            line(context.tr(T.email), ltr(applicant['email'] as String)),
            line(context.tr(T.phone), ltr(applicant['phone_number'] as String)),
          ],
        ),
        ApplicationSummary(app: app, api: _api),
        if (app.social.isNotEmpty)
          Section(
            title: context.tr(T.socialLinks),
            children: [for (final e in app.social.entries) Latin('${e.key}: ${e.value}')],
          ),
        if (app.portfolio.isNotEmpty)
          Section(
            title: context.tr(T.portfolio),
            children: [
              Wrap(
                spacing: 10,
                runSpacing: 10,
                children: [
                  for (final p in app.portfolio)
                    InkWell(
                      onTap: () => showDialog<void>(
                        context: context,
                        builder: (_) => Dialog(
                          child: PrivateImage(p.url, api: _api, size: 340),
                        ),
                      ),
                      child: PrivateImage(p.url, api: _api, size: 96),
                    ),
                ],
              ),
            ],
          ),
        if (pending)
          Section(
            title: context.tr(T.stepSpecialties),
            children: [
              for (final s in app.specialties)
                Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      title: Text('${s.categoryName(language)} · ${s.name(language)}'),
                      subtitle: s.available ? null : Text(context.tr(T.unavailableNow)),
                      value: _approved![s.subcategory] ?? false,
                      onChanged: s.available
                          ? (v) => setState(() => _approved![s.subcategory] = v)
                          : null,
                    ),
                    if (_approved![s.subcategory] != true)
                      AppField(
                        label: context.tr(T.specialtyReason),
                        controller: _reasons.putIfAbsent(s.subcategory, TextEditingController.new),
                      ),
                  ],
                ),
            ],
          ),
        if (!pending && app.status != 'draft')
          Section(
            title: context.tr(T.stepSpecialties),
            children: [
              for (final s in app.specialties)
                Text('${s.categoryName(language)} · ${s.name(language)} — ${context.tr(switch (s.decision) {
                  'approved' => T.statusApproved,
                  'rejected' => T.statusRejected,
                  _ => T.statusPending,
                })}'),
            ],
          ),
        if (app.profileId != null)
          SellingSection(session: widget.session, profileId: app.profileId!),
        Section(
          title: context.tr(T.history),
          children: [
            for (final h in app.history.reversed)
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${context.tr(actionLabel(h.action))} · ${ltr(h.actor ?? '')} · ${ltr(formatDateTime(h.createdAt))}',
                    style: styles.titleSmall,
                  ),
                  if (h.message.isNotEmpty) Text(h.message),
                  if (h.note.isNotEmpty)
                    Text('${context.tr(T.privateNote)}: ${h.note}', style: styles.bodySmall),
                ],
              ),
          ],
        ),
        Section(
          children: [
            if (_problem != null) Notice.error(_problem!),
            if (pending)
              AppField(
                label: context.tr(T.messageToApplicant),
                controller: _message,
                maxLines: 3,
              ),
            AppField(
              label: context.tr(T.privateNote),
              controller: _note,
              maxLines: 2,
            ),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                if (pending) ...[
                  FilledButton(
                    onPressed: _busy ? null : () => _decide(app, 'approve'),
                    child: Text(context.tr(T.approve)),
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : () => _decide(app, 'request-changes'),
                    child: Text(context.tr(T.requestChanges)),
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : () => _decide(app, 'reject'),
                    child: Text(context.tr(T.reject)),
                  ),
                ],
                TextButton(
                  onPressed: _busy ? null : () => _decide(app, 'note'),
                  child: Text(context.tr(T.addNote)),
                ),
              ],
            ),
          ],
        ),
      ],
    );
  }
}

// --- Specialty requests -------------------------------------------------------------

class SpecialtyRequestsScreen extends StatefulWidget {
  const SpecialtyRequestsScreen({super.key, required this.session});

  final Session session;

  @override
  State<SpecialtyRequestsScreen> createState() => _SpecialtyRequestsScreenState();
}

class _SpecialtyRequestsScreenState extends State<SpecialtyRequestsScreen> {
  int _version = 0;
  int _page = 1;
  bool _busy = false;
  ApiError? _error;

  Future<void> _decide(SpecialtyRequestRow row, bool approve) async {
    var message = '';
    if (!approve) {
      final reason = await showDialog<String>(
        context: context,
        builder: (_) => const _ReasonDialog(),
      );
      if (reason == null || !mounted) return;
      message = reason.trim();
      if (message.isEmpty) {
        setState(() => _error = const ApiError('validation_error', fieldCodes: {'message': ['required']}));
        return;
      }
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.session.api.decideSpecialtyRequest(row.id, approve, message);
      if (mounted) setState(() => _version++);
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.specialtyRequestsTitle))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 820,
          children: [
            if (_error != null)
              Notice.error(
                _error!.fieldCodes.containsKey('message')
                    ? context.tr(T.reasonRequired)
                    : errorText(context, _error!),
              ),
            Loader<Paged<SpecialtyRequestRow>>(
              key: ValueKey('$_version|$_page'),
              session: widget.session,
              load: () => widget.session.api.specialtyRequests(status: 'pending', page: _page),
              builder: (context, data, _) => data.results.isEmpty
                  ? MessageState(icon: Icons.inbox_outlined, title: context.tr(T.noRequests))
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 10,
                      children: [
                        for (final row in data.results)
                          Section(
                            children: [
                              Text(
                                '${row.specialty.categoryName(language)} · ${row.specialty.name(language)}',
                                style: Theme.of(context).textTheme.titleMedium,
                              ),
                              Text('${row.businessName ?? ''} · ${row.applicantName ?? ''}'),
                              Wrap(
                                spacing: 10,
                                children: [
                                  FilledButton(
                                    onPressed: _busy ? null : () => _decide(row, true),
                                    child: Text(context.tr(T.approve)),
                                  ),
                                  OutlinedButton(
                                    onPressed: _busy ? null : () => _decide(row, false),
                                    child: Text(context.tr(T.reject)),
                                  ),
                                ],
                              ),
                            ],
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
        ),
      ),
    );
  }
}

/// Asks for the reason shown to the applicant. Owns its field, so closing it is safe.
class _ReasonDialog extends StatefulWidget {
  const _ReasonDialog({this.title = T.reject, this.label = T.specialtyReason, this.text});

  final T title;
  final T label;
  final T? text;

  @override
  State<_ReasonDialog> createState() => _ReasonDialogState();
}

class _ReasonDialogState extends State<_ReasonDialog> {
  final _reason = TextEditingController();

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(context.tr(widget.title)),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        if (widget.text != null) Text(context.tr(widget.text!)),
        AppField(label: context.tr(widget.label), controller: _reason),
      ],
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: Text(context.tr(T.cancel)),
      ),
      FilledButton(
        onPressed: () => Navigator.pop(context, _reason.text),
        child: Text(context.tr(widget.title)),
      ),
    ],
  );
}

// --- Selling status of an approved Artisan --------------------------------------------

/// Eligibility, restriction and its history, with Restrict and Restore.
class SellingSection extends StatefulWidget {
  const SellingSection({super.key, required this.session, required this.profileId});

  final Session session;
  final int profileId;

  @override
  State<SellingSection> createState() => _SellingSectionState();
}

class _SellingSectionState extends State<SellingSection> {
  int _version = 0;
  bool _busy = false;
  ApiError? _error;
  String? _problem;

  Future<void> _change(SellingStatus status) async {
    String? reason;
    if (status.restricted) {
      final yes = await confirm(
        context,
        title: context.tr(T.restoreQuestion),
        text: context.tr(T.restoreSellingSub),
        action: context.tr(T.restoreSelling),
        keep: context.tr(T.cancel),
        icon: Icons.lock_open,
        destructive: false,
      );
      if (!yes || !mounted) return;
    } else {
      reason = await showDialog<String>(
        context: context,
        builder: (_) => const _ReasonDialog(
          title: T.restrictSelling,
          label: T.restrictReason,
          text: T.restrictSub,
        ),
      );
      if (reason == null || !mounted) return;
      if (reason.trim().isEmpty) {
        setState(() => _problem = context.tr(T.required));
        return;
      }
    }
    setState(() {
      _busy = true;
      _error = null;
      _problem = null;
    });
    try {
      await widget.session.api.setSelling(widget.profileId, reason: reason?.trim());
      if (mounted) setState(() => _version++);
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  T _why(String code) => switch (code) {
    'inactive_account' => T.whyInactive,
    'not_artisan' => T.whyNotArtisan,
    'no_business_profile' => T.whyNoProfile,
    'selling_restricted' => T.sellingRestricted,
    _ => T.whyNoSpecialty,
  };

  @override
  Widget build(BuildContext context) => Loader<SellingStatus>(
    key: ValueKey(_version),
    session: widget.session,
    load: () => widget.session.api.sellingStatus(widget.profileId),
    builder: (context, status, _) {
      final styles = Theme.of(context).textTheme;
      return Section(
        title: context.tr(T.sellingStatus),
        children: [
          if (_problem != null) Notice.error(_problem!),
          if (_error != null) Notice.error(errorText(context, _error!)),
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: Tag(
              context.tr(status.eligible ? T.eligibleYes : T.eligibleNo),
              tone: status.eligible ? Tone.success : Tone.danger,
            ),
          ),
          if (status.state != null)
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                Tag(context.tr(stateLabel(status.state!)), tone: stateTone(status.state!)),
                if (status.visible != null)
                  Tag(context.tr(status.visible! ? T.shopPublicVisible : T.shopPublicHidden),
                      tone: status.visible! ? Tone.success : Tone.neutral),
              ],
            ),
          if (status.visible == true && status.slug != null)
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: TextButton.icon(
                onPressed: () => Navigator.of(context).push<void>(
                  MaterialPageRoute(builder: (_) => ShopScreen(session: widget.session, slug: status.slug!)),
                ),
                icon: const Icon(Icons.storefront_outlined),
                label: Text(context.tr(T.shopView)),
              ),
            ),
          for (final code in status.reasons) Text('• ${context.tr(_why(code))}'),
          if (status.restricted && status.reason.isNotEmpty)
            Text(status.reason, style: styles.bodySmall),
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: status.restricted
                ? FilledButton(
                    onPressed: _busy ? null : () => _change(status),
                    child: Text(context.tr(T.restoreSelling)),
                  )
                : OutlinedButton(
                    onPressed: _busy ? null : () => _change(status),
                    child: Text(context.tr(T.restrictSelling)),
                  ),
          ),
          if (status.history.isNotEmpty) ...[
            Text(context.tr(T.restrictionHistory), style: styles.titleSmall),
            for (final h in status.history)
              Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '${context.tr(h.restricted ? T.actionRestricted : T.actionSellingRestored)}'
                    ' · ${ltr(h.actor ?? '')} · ${ltr(formatDateTime(h.at))}',
                  ),
                  if (h.reason.isNotEmpty) Text(h.reason, style: styles.bodySmall),
                ],
              ),
          ],
        ],
      );
    },
  );
}
