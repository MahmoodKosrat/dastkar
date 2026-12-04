/// Choosing specialties from the live catalog: search, categories that expand to
/// their subcategories, and a review of what is selected.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';

class SpecialtyPicker extends StatefulWidget {
  const SpecialtyPicker({
    super.key,
    required this.session,
    required this.selected,
    required this.onChanged,
    this.hide = const {},
  });

  final Session session;
  final Set<int> selected;
  final ValueChanged<Set<int>> onChanged;

  /// Subcategories that cannot be chosen (already owned or waiting).
  final Set<int> hide;

  @override
  State<SpecialtyPicker> createState() => _SpecialtyPickerState();
}

class _SpecialtyPickerState extends State<SpecialtyPicker> {
  final _search = TextEditingController();
  Future<List<CategoryTree>>? _tree;
  String? _language;
  int _version = 0;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final language = context.appLanguage.code;
    if (language != _language) {
      _language = language;
      _tree = widget.session.api.catalogTree(language);
    }
  }

  void _toggle(Iterable<int> ids, bool on) {
    final next = {...widget.selected};
    on ? next.addAll(ids) : next.removeAll(ids);
    widget.onChanged(next);
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final term = _search.text.trim().toLowerCase();
    return FutureBuilder<List<CategoryTree>>(
      key: ValueKey(_version),
      future: _tree,
      builder: (context, snapshot) {
        if (snapshot.hasError) {
          final error = snapshot.error;
          return ErrorState(
            error is ApiError ? error : const ApiError('server_error'),
            onRetry: () => setState(() {
              _version++;
              _tree = widget.session.api.catalogTree(_language!);
            }),
          );
        }
        if (!snapshot.hasData) return const Skeleton(cards: 2);
        final names = {
          for (final c in snapshot.data!)
            for (final s in c.children) s.id: '${c.name} · ${s.name}',
        };
        final tree = [
          for (final c in snapshot.data!)
            (
              c,
              [
                for (final s in c.children)
                  if (!widget.hide.contains(s.id) &&
                      (term.isEmpty ||
                          s.name.toLowerCase().contains(term) ||
                          c.name.toLowerCase().contains(term)))
                    s,
              ],
            ),
        ].where((e) => e.$2.isNotEmpty).toList();
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            AppField(
              label: context.tr(T.searchSpecialties),
              controller: _search,
              icon: Icons.search,
              onChanged: (_) => setState(() {}),
            ),
            Text(
              context.tr(T.selectedCount, widget.selected.length),
              style: styles.titleSmall,
            ),
            if (widget.selected.isNotEmpty)
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final id in widget.selected)
                    InputChip(
                      label: Text(names[id] ?? '#$id'),
                      onDeleted: () => _toggle([id], false),
                    ),
                ],
              ),
            if (tree.isEmpty)
              MessageState(
                icon: Icons.search_off,
                title: context.tr(T.noSpecialtiesFound),
              ),
            for (final (category, children) in tree)
              Card(
                clipBehavior: Clip.antiAlias,
                child: ExpansionTile(
                  key: PageStorageKey('c${category.id}$term'),
                  initiallyExpanded: term.isNotEmpty,
                  shape: const Border(),
                  collapsedShape: const Border(),
                  leading: Checkbox(
                    tristate: true,
                    value: _state(children.map((s) => s.id)),
                    onChanged: (_) => _toggle(
                      children.map((s) => s.id),
                      _state(children.map((s) => s.id)) != true,
                    ),
                  ),
                  title: Text(category.name, style: styles.titleSmall),
                  children: [
                    for (final s in children)
                      CheckboxListTile(
                        dense: true,
                        controlAffinity: ListTileControlAffinity.leading,
                        activeColor: Palette.primary,
                        title: Text(s.name),
                        value: widget.selected.contains(s.id),
                        onChanged: (on) => _toggle([s.id], on ?? false),
                      ),
                  ],
                ),
              ),
          ],
        );
      },
    );
  }

  bool? _state(Iterable<int> ids) {
    final chosen = ids.where(widget.selected.contains).length;
    return chosen == 0 ? false : (chosen == ids.length ? true : null);
  }
}
