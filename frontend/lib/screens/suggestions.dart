/// Category suggestions: an Artisan proposes a category that is missing, and a category manager answers.
/// Approving records the answer only; the category itself is made in the Categories section.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'reviews.dart' show PagedList;

(T, Tone) _status(String status) => switch (status) {
  'approved' => (T.statusApproved, Tone.success),
  'rejected' => (T.statusRejected, Tone.neutral),
  _ => (T.statusPending, Tone.saffron),
};

Widget _card(BuildContext context, CategorySuggestion s, {List<Widget> actions = const []}) {
  final styles = Theme.of(context).textTheme;
  final (label, tone) = _status(s.status);
  return Card(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 8,
        children: [
          Row(
            spacing: 10,
            children: [
              Expanded(child: Text(isolated(s.name), style: styles.titleMedium)),
              Tag(context.tr(label), tone: tone),
            ],
          ),
          if (s.artisanName case final name?) Text('${context.tr(T.sugBy)}: ${isolated(name)}', style: styles.bodySmall),
          Text(isolated(s.reason)), // written in any of the three languages
          if (s.note.isNotEmpty) Text('${context.tr(T.sugNote)}: ${isolated(s.note)}', style: styles.bodySmall),
          if (actions.isNotEmpty) Wrap(spacing: 10, runSpacing: 10, children: actions),
        ],
      ),
    ),
  );
}

/// The Artisan's side.
class SuggestionsScreen extends StatefulWidget {
  const SuggestionsScreen({super.key, required this.session});

  final Session session;

  @override
  State<SuggestionsScreen> createState() => _SuggestionsScreenState();
}

class _SuggestionsScreenState extends State<SuggestionsScreen> {
  final _form = GlobalKey<FormState>();
  final _name = TextEditingController();
  final _reason = TextEditingController();
  ApiError? _error;
  bool _busy = false;
  bool _sent = false;
  int _version = 0;

  @override
  void dispose() {
    _name.dispose();
    _reason.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _sent = false;
      _error = null;
    });
    try {
      await widget.session.api.suggestCategory(_name.text.trim(), _reason.text.trim());
      if (!mounted) return;
      _name.clear();
      _reason.clear();
      setState(() {
        _busy = false;
        _sent = true;
        _version++;
      });
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = error;
        // An earlier try whose answer was lost is stored: show it. The form keeps its text.
        if (error.fieldCodes['name']?.contains('already_suggested') ?? false) _version++;
      });
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.sugTitle))),
    body: SafeArea(
      top: false,
      child: PagedList<CategorySuggestion>(
        key: ValueKey(_version),
        session: widget.session,
        load: (page) => widget.session.api.mySuggestions(page: page),
        header: (context) => [
          Text(context.tr(T.sugHelp)),
          if (_sent) Notice.success(context.tr(T.sugSent)),
          // A refusal that names a field is shown under that field instead.
          if (_error != null && _error!.fieldCodes.isEmpty) Notice.error(errorText(context, _error!)),
          Form(
            key: _form,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 14,
              children: [
                AppField(
                  label: context.tr(T.sugName),
                  controller: _name,
                  validator: (v) => validateRequired(context, v),
                  errorText: fieldError(context, _error, 'name'),
                ),
                AppField(
                  label: context.tr(T.sugReason),
                  controller: _reason,
                  maxLines: 3,
                  validator: (v) => validateRequired(context, v),
                  errorText: fieldError(context, _error, 'reason'),
                ),
                FilledButton(onPressed: _busy ? null : _send, child: Text(context.tr(T.sugSend))),
              ],
            ),
          ),
        ],
        item: _card,
        empty: (context) => Text(context.tr(T.sugNone)),
      ),
    ),
  );
}

/// The category manager's side.
class SuggestionReviewScreen extends StatefulWidget {
  const SuggestionReviewScreen({super.key, required this.session});

  final Session session;

  @override
  State<SuggestionReviewScreen> createState() => _SuggestionReviewScreenState();
}

class _SuggestionReviewScreenState extends State<SuggestionReviewScreen> {
  bool _approved = false;
  int _version = 0;

  Future<void> _decide(CategorySuggestion s, bool approve) async {
    final sent = await showDialog<bool>(
      context: context,
      barrierDismissible: false, // a stray tap must not throw the note away
      builder: (_) => _NoteDialog(session: widget.session, suggestion: s, approve: approve),
    );
    if (!mounted) return;
    setState(() {
      _approved = approve && sent == true;
      _version++; // answered, refused or unknown: only the server knows how it stands
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.sugReview))),
    body: SafeArea(
      top: false,
      child: PagedList<CategorySuggestion>(
        key: ValueKey(_version),
        session: widget.session,
        load: (page) => widget.session.api.adminSuggestions(page: page),
        header: (context) => [if (_approved) Notice.success(context.tr(T.sugAddNext))],
        item: (context, s) => _card(
          context,
          s,
          actions: [
            if (s.status == 'pending') ...[
              FilledButton(onPressed: () => _decide(s, true), child: Text(context.tr(T.approve))),
              OutlinedButton(onPressed: () => _decide(s, false), child: Text(context.tr(T.reject))),
            ],
          ],
        ),
        empty: (context) => Text(context.tr(T.sugNone)),
      ),
    ),
  );
}

/// Sends the answer itself and stays open until the server takes it, so a typed note outlives a failure.
/// Returns true once the server has taken it.
class _NoteDialog extends StatefulWidget {
  const _NoteDialog({required this.session, required this.suggestion, required this.approve});

  final Session session;
  final CategorySuggestion suggestion;
  final bool approve;

  @override
  State<_NoteDialog> createState() => _NoteDialogState();
}

class _NoteDialogState extends State<_NoteDialog> {
  final _form = GlobalKey<FormState>();
  final _note = TextEditingController();
  ApiError? _error;
  bool _busy = false;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.session.api.decideSuggestion(widget.suggestion.id, approve: widget.approve, note: _note.text.trim());
      if (mounted) closePage(context, true);
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = error;
      });
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: AlertDialog(
      title: Text(isolated(widget.suggestion.name)),
      scrollable: true,
      content: SizedBox(
        width: 400,
        child: Form(
          key: _form,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            spacing: 12,
            children: [
              // A refusal of the note itself is shown under the field instead.
              if (_error != null && !_error!.fieldCodes.containsKey('note'))
                Notice.error(fieldError(context, _error, 'decision') ?? errorText(context, _error!)),
              AppField(
                label: context.tr(widget.approve ? T.sugNoteHint : T.sugRejectHint),
                controller: _note,
                maxLines: 3,
                validator: widget.approve ? null : (v) => validateRequired(context, v),
                errorText: fieldError(context, _error, 'note'),
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: _busy ? null : () => closePage(context), child: Text(context.tr(T.cancel))),
        FilledButton(onPressed: _busy ? null : _send, child: Text(context.tr(widget.approve ? T.approve : T.reject))),
      ],
    ),
  );
}
