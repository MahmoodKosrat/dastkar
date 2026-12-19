/// Reporting for the Customer (Stage 12.5): the report form, the places that lead to it, and My reports. The server
/// decides everything that matters: which targets may be reported, who may report, the daily limit, the seven-day
/// cooldown and duplicates. The app only words the refusals; it keeps no count and no calendar of its own.
///
/// Filing keeps the same `Idempotency-Key` for the same request until the server answers (`ReportsStore`), so a lost
/// answer can be sent again without making a second report. Nothing a person typed is stored on the device.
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
import 'product_public.dart';
import 'reviews.dart' show PagedList;
import 'shop.dart';

/// The reasons the server accepts for each kind of target, in the order they are offered.
const reportReasons = {
  'product': ['misleading', 'not_handmade', 'unsafe', 'inappropriate', 'other'],
  'shop': ['fraud', 'impersonation', 'not_handmade', 'inappropriate', 'other'],
  'review': ['abusive', 'spam_or_fake', 'off_topic', 'personal_info', 'other'],
};

T reasonText(String code) => switch (code) {
  'misleading' => T.rsnMisleading,
  'not_handmade' => T.rsnNotHandmade,
  'unsafe' => T.rsnUnsafe,
  'inappropriate' => T.rsnInappropriate,
  'fraud' => T.rsnFraud,
  'impersonation' => T.rsnImpersonation,
  'abusive' => T.rsnAbusive,
  'spam_or_fake' => T.rsnSpam,
  'off_topic' => T.rsnOffTopic,
  'personal_info' => T.rsnPersonalInfo,
  _ => T.rsnOther,
};

T targetText(String type) => switch (type) {
  'product' => T.rptTargetProduct,
  'shop' => T.rptTargetShop,
  _ => T.rptTargetReview,
};

/// Whether the account may be offered a report action at all: a signed-in marketplace account. The server still decides
/// (staff, an owner of the target, a target that is no longer public).
bool mayReport(Session session) => session.user != null && !session.user!.isAdmin;

void openMyReports(BuildContext context, Session session) =>
    Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => MyReportsScreen(session: session)));

/// Opens the form; answers true when a report was sent.
Future<bool?> openReportForm(
  BuildContext context,
  Session session, {
  required String type,
  required Object target,
  required String label,
}) => Navigator.of(context).push<bool>(
  MaterialPageRoute(
    builder: (_) => ReportFormScreen(session: session, type: type, target: target, label: label),
  ),
);

/// The quiet "Report" action under a product, a shop or a public review.
class ReportLink extends StatelessWidget {
  const ReportLink({super.key, required this.session, required this.type, required this.target, required this.label});

  final Session session;
  final String type;
  final Object target;
  final String label;

  @override
  Widget build(BuildContext context) {
    if (!mayReport(session)) return const SizedBox.shrink();
    return Align(
      alignment: AlignmentDirectional.centerEnd,
      child: TextButton.icon(
        onPressed: () => openReportForm(context, session, type: type, target: target, label: label),
        icon: const Icon(Icons.flag_outlined, size: 18),
        label: Text(context.tr(T.rptAction)),
      ),
    );
  }
}

String? detailsFieldError(BuildContext context, ApiError? error) {
  final code = error?.fieldCodes['details']?.firstOrNull;
  return switch (code) {
    null => null,
    'required' => context.tr(T.rptDetailsRequired),
    'too_short' => context.tr(T.rptDetailsShort),
    'too_long' => context.tr(T.rptDetailsLong),
    'invalid_characters' => context.tr(T.rptDetailsBad),
    _ => context.tr(T.fieldInvalid),
  };
}

// --- The form -------------------------------------------------------------------------------------------------

class ReportFormScreen extends StatefulWidget {
  const ReportFormScreen({
    super.key,
    required this.session,
    required this.type,
    required this.target,
    required this.label,
  });

  final Session session;
  final String type; // product, shop or review
  final Object target; // a product id, a shop slug or a review reference
  final String label; // what the person is looking at: shown, never sent

  @override
  State<ReportFormScreen> createState() => _ReportFormScreenState();
}

class _ReportFormScreenState extends State<ReportFormScreen> {
  final _details = TextEditingController();
  String? _reason;
  bool _busy = false;
  String? _message;
  String? _reasonError;
  String? _detailsError;
  bool _openMine = false;

  ReportsStore get _store => widget.session.reports;

  /// An earlier attempt for this very target whose answer was lost.
  bool get _hasPending =>
      _store.pending != null && _store.pending!.type == widget.type && _store.pending!.target == '${widget.target}';

  @override
  void dispose() {
    _details.dispose();
    super.dispose();
  }

  int get _length => _details.text.trim().runes.length;

  bool _validate() {
    final reasonError = _reason == null ? context.tr(T.rptReasonRequired) : null;
    final required = _reason == 'other';
    final detailsError = _length == 0
        ? (required ? context.tr(T.rptDetailsRequired) : null)
        : _length < 3
        ? context.tr(T.rptDetailsShort)
        : _length > 500
        ? context.tr(T.rptDetailsLong)
        : null;
    setState(() {
      _reasonError = reasonError;
      _detailsError = detailsError;
    });
    return reasonError == null && detailsError == null;
  }

  String _words(ApiError error) {
    if (isUncertain(error)) return context.tr(T.rptErrNetwork);
    if (error.status == 404 || error.code == 'not_found') return context.tr(T.rptErrGone);
    return errorText(context, error);
  }

  Future<void> _submit() async {
    if (_busy) return; // one request at a time: a second tap changes nothing
    if (!_validate()) return;
    setState(() {
      _busy = true;
      _message = null;
      _openMine = false;
    });
    final result = await _store.file(
      ReportDraft(type: widget.type, target: widget.target, reason: _reason!, details: _details.text.trim()),
    );
    if (!mounted) return;
    if (result == null) {
      setState(() => _busy = false);
      return;
    }
    if (result.stale) {
      Navigator.of(context).pop(); // another account now: nothing of this belongs on screen
      return;
    }
    if (result.ok) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.tr(T.rptSent))));
      Navigator.of(context).pop(true);
      return;
    }
    final error = result.error!;
    setState(() {
      _busy = false;
      _message = _words(error);
      _detailsError = _detailsError ?? detailsFieldError(context, error);
      _openMine = error.code == 'already_reported' || error.code == 'report_cooldown';
    });
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final reasons = reportReasons[widget.type] ?? const <String>[];
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.rptFormTitle))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 640,
          children: [
            Section(
              title: context.tr(T.rptAbout),
              children: [
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Tag(context.tr(targetText(widget.type)), icon: Icons.flag_outlined),
                    Text(isolated(widget.label), style: styles.titleMedium),
                  ],
                ),
              ],
            ),
            Notice(context.tr(T.rptRule)),
            if (_hasPending) Notice(context.tr(T.rptPendingNote), tone: Tone.saffron),
            Section(
              title: context.tr(T.rptReasonTitle),
              children: [
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final code in reasons)
                      ChoiceChip(
                        label: Text(context.tr(reasonText(code))),
                        selected: _reason == code,
                        onSelected: _busy
                            ? null
                            : (_) => setState(() {
                                _reason = code;
                                _reasonError = null;
                                _message = null;
                              }),
                      ),
                  ],
                ),
                if (_reasonError != null) Text(_reasonError!, style: styles.bodySmall?.copyWith(color: Palette.danger)),
              ],
            ),
            TextField(
              controller: _details,
              enabled: !_busy,
              minLines: 3,
              maxLines: 6,
              textInputAction: TextInputAction.newline,
              keyboardType: TextInputType.multiline,
              onChanged: (_) => setState(() {
                _detailsError = null;
                _message = null;
              }),
              decoration: InputDecoration(
                labelText: context.tr(T.rptDetails),
                helperText: context.tr(T.rptDetailsHelp),
                helperMaxLines: 3,
                errorText: _detailsError,
                errorMaxLines: 3,
                counter: Text(ltr('$_length / 500'), style: styles.bodySmall),
                alignLabelWithHint: true,
              ),
            ),
            if (_message != null) Notice.error(_message!),
            if (_openMine)
              OutlinedButton(
                onPressed: () => Navigator.of(context).pushReplacement<void, void>(
                  MaterialPageRoute(builder: (_) => MyReportsScreen(session: widget.session)),
                ),
                child: Text(context.tr(T.rptMine)),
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
                  child: BusyButton(label: context.tr(T.rptSend), busy: _busy, onPressed: _submit),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

// --- My reports -----------------------------------------------------------------------------------------------

class MyReportsScreen extends StatefulWidget {
  const MyReportsScreen({super.key, required this.session});

  final Session session;

  @override
  State<MyReportsScreen> createState() => _MyReportsScreenState();
}

class _MyReportsScreenState extends State<MyReportsScreen> {
  String? _status; // null (all), open, closed or withdrawn

  static const _filters = <(String?, T)>[
    (null, T.all),
    ('open', T.rptStatusOpen),
    ('closed', T.rptStatusClosed),
    ('withdrawn', T.rptStatusWithdrawn),
  ];

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.rptMine))),
      body: SafeArea(
        top: false,
        child: PagedList<MyReport>(
          key: ValueKey(_status),
          session: session,
          store: session.reports,
          load: (page) => session.api.myReports(status: _status, page: page),
          header: (context) => [
            ChipRow(
              children: [
                for (final (code, label) in _filters)
                  ChoiceChip(
                    label: Text(context.tr(label)),
                    selected: _status == code,
                    onSelected: (_) => setState(() => _status = code),
                  ),
              ],
            ),
          ],
          item: (context, report) => MyReportCard(session: session, report: report),
          empty: (context) =>
              MessageState(icon: Icons.flag_outlined, title: context.tr(T.rptNone), text: context.tr(T.rptNoneText)),
        ),
      ),
    );
  }
}

class MyReportCard extends StatefulWidget {
  const MyReportCard({super.key, required this.session, required this.report});

  final Session session;
  final MyReport report;

  @override
  State<MyReportCard> createState() => _MyReportCardState();
}

class _MyReportCardState extends State<MyReportCard> {
  bool _busy = false;
  String? _message;

  Future<void> _withdraw() async {
    final sure = await confirm(
      context,
      title: context.tr(T.rptWithdrawTitle),
      subject: isolated(widget.report.label),
      text: context.tr(T.rptWithdrawText),
      action: context.tr(T.rptWithdraw),
      keep: context.tr(T.rptWithdrawKeep),
      icon: Icons.flag_outlined,
    );
    if (!sure || !mounted || _busy) return;
    setState(() {
      _busy = true;
      _message = null;
    });
    final result = await widget.session.reports.withdraw(widget.report.ref);
    if (!mounted) return;
    setState(() {
      _busy = false;
      if (result.ok) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(context.tr(T.rptWithdrawnDone))));
      } else if (!result.stale) {
        final error = result.error!;
        _message = error.code == 'report_closed'
            ? context.tr(T.rptWithdrawErrClosed)
            : isUncertain(error)
            ? context.tr(T.rptErrNetwork)
            : errorText(context, error);
      }
    });
  }

  /// A product or a shop opens only while it is still public; the answer to anything else is the same plain message.
  Future<void> _open() async {
    final session = widget.session;
    final t = widget.report.target;
    final navigator = Navigator.of(context);
    final language = context.appLanguage.code;
    try {
      if (t.type == 'product' && t.id != null) {
        await session.api.publicProduct(t.id!, language);
        await navigator.push<void>(
          MaterialPageRoute(
            builder: (_) => PublicProductScreen(session: session, id: t.id!),
          ),
        );
      } else if (t.type == 'shop' && t.slug != null) {
        await session.api.shop(t.slug!);
        await navigator.push<void>(
          MaterialPageRoute(
            builder: (_) => ShopScreen(session: session, slug: t.slug!),
          ),
        );
      }
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(
        () => _message = error.status == 404 || error.code == 'not_found'
            ? context.tr(T.rptUnavailable)
            : errorText(context, error),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final r = widget.report;
    final status = switch (r.status) {
      'open' => (T.rptStatusOpen, Tone.saffron),
      'withdrawn' => (T.rptStatusWithdrawn, Tone.neutral),
      _ => (T.rptStatusClosed, Tone.teal),
    };
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 8,
          children: [
            Wrap(
              spacing: 8,
              runSpacing: 4,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                Tag(context.tr(targetText(r.target.type)), icon: Icons.flag_outlined),
                Tag(context.tr(status.$1), tone: status.$2),
              ],
            ),
            Text(isolated(r.label), style: styles.titleMedium),
            Text(context.tr(reasonText(r.reason)), style: styles.bodyMedium),
            Text(context.tr(T.rptFiled, formatDate(r.createdAt)), style: styles.bodySmall),
            if (r.status == 'closed') Text(context.tr(T.rptClosedNote), style: styles.bodySmall),
            if (_message != null) Notice.error(_message!),
            Wrap(
              spacing: 8,
              children: [
                if (r.target.type != 'review')
                  OutlinedButton(onPressed: _busy ? null : _open, child: Text(context.tr(T.rptOpenTarget))),
                if (r.canWithdraw)
                  OutlinedButton(onPressed: _busy ? null : _withdraw, child: Text(context.tr(T.rptWithdraw))),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
