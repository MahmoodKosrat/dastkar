/// Category and subcategory administration: dashboard, details and forms.
/// Everything shown comes from the server; nothing about the taxonomy is built in.
library;

import 'dart:async';
import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../catalog_icons.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../picker.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';

const _statuses = [
  (null, T.all),
  ('active', T.active),
  ('inactive', T.inactive),
  ('archived', T.archived),
];

/// Shows the state with a symbol and a word, never colour alone.
class CatalogStatusTag extends StatelessWidget {
  const CatalogStatusTag(this.item, {super.key});

  final CatalogItem item;

  @override
  Widget build(BuildContext context) {
    final (label, tone, icon) = switch (item.status) {
      'archived' => (T.archived, Tone.neutral, Icons.inventory_2_outlined),
      'inactive' => (T.inactive, Tone.saffron, Icons.pause),
      _ => (T.active, Tone.success, Icons.check),
    };
    return Tag(context.tr(label), tone: tone, icon: icon);
  }
}

/// The picture, or the chosen icon while there is none.
class CatalogThumb extends StatelessWidget {
  const CatalogThumb(this.item, {super.key, this.size = 52});

  final CatalogItem item;
  final double size;

  @override
  Widget build(BuildContext context) {
    final fallback = Container(
      width: size,
      height: size,
      color: Palette.primarySoft,
      child: Icon(iconFor(item.icon), color: Palette.primary),
    );
    return ClipRRect(
      borderRadius: BorderRadius.circular(12),
      child: item.imageUrl == null
          ? fallback
          : Image.network(
              item.imageUrl!,
              width: size,
              height: size,
              fit: BoxFit.cover,
              errorBuilder: (_, _, _) => fallback,
            ),
    );
  }
}

/// Runs an action, then calls [done]. A refusal is shown above the page.
mixin _Acting<S extends StatefulWidget> on State<S> {
  bool busy = false;
  ApiError? failure;
  T? notice;

  Session get session;

  Future<void> act(Future<void> Function() action, T success) async {
    if (busy) return;
    setState(() {
      busy = true;
      failure = null;
      notice = null;
    });
    try {
      await action();
      if (!mounted) return;
      setState(() {
        busy = false;
        notice = success;
      });
      reload();
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        busy = false;
        failure = error;
      });
      if (error.code == 'permission_denied') {
        unawaited(session.refreshUser());
      }
      reload(); // another administrator may have changed it first
    }
  }

  void reload();

  List<Widget> messages(BuildContext context) => [
    if (failure != null) Notice.error(errorText(context, failure!)),
    if (notice != null) Notice.success(context.tr(notice!)),
  ];
}

Future<bool> _confirmToggle(
  BuildContext context,
  CatalogItem item, {
  required bool category,
}) {
  final hide = item.isActive;
  return confirm(
    context,
    title: context.tr(hide ? T.deactivateQ : T.activateQ),
    subject: item.name(context.appLanguage.code),
    text: context.tr(
      hide
          ? (category ? T.deactivateCategorySub : T.deactivateSubSub)
          : (category ? T.activateCategorySub : T.activateSub),
    ),
    action: context.tr(hide ? T.deactivate : T.activate),
    keep: context.tr(T.cancel),
    icon: hide ? Icons.visibility_off_outlined : Icons.visibility_outlined,
    destructive: hide,
  );
}

Future<bool> _confirmArchive(BuildContext context, CatalogItem item) {
  final archive = !item.isArchived;
  return confirm(
    context,
    title: context.tr(archive ? T.archiveQ : T.restoreQ),
    subject: item.name(context.appLanguage.code),
    text: context.tr(archive ? T.archiveSub : T.restoreSub),
    action: context.tr(archive ? T.archive : T.restore),
    keep: context.tr(T.cancel),
    icon: archive ? Icons.inventory_2_outlined : Icons.unarchive_outlined,
    destructive: archive,
  );
}

/// Moves [id] one place and returns every id in the new order, or null.
List<int>? _moved(List<CatalogItem> items, int index, int by) {
  final to = index + by;
  if (to < 0 || to >= items.length) return null;
  final ids = [for (final item in items) item.id];
  ids.insert(to, ids.removeAt(index));
  return ids;
}

class _MoveButtons extends StatelessWidget {
  const _MoveButtons({required this.onUp, required this.onDown});

  final VoidCallback? onUp;
  final VoidCallback? onDown;

  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      IconButton(
        tooltip: context.tr(T.moveUp),
        onPressed: onUp,
        icon: const Icon(Icons.arrow_upward),
      ),
      IconButton(
        tooltip: context.tr(T.moveDown),
        onPressed: onDown,
        icon: const Icon(Icons.arrow_downward),
      ),
    ],
  );
}

// --- Dashboard ----------------------------------------------------------------

typedef _Dashboard = ({CatalogSummary summary, Paged<CatalogItem> list});

class CategoriesView extends StatefulWidget {
  const CategoriesView({super.key, required this.session});

  final Session session;

  @override
  State<CategoriesView> createState() => _CategoriesViewState();
}

class _CategoriesViewState extends State<CategoriesView> with _Acting {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  String? _status;
  int _version = 0;

  @override
  Session get session => widget.session;

  @override
  void reload() => setState(() => _version++);

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  void _typed(String text) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      final query = WesternDigits.convert(text.trim());
      if (query != _query && mounted) {
        setState(() {
          _query = query;
          notice = null;
        });
      }
    });
  }

  void _clear() {
    _debounce?.cancel();
    _search.clear();
    setState(() {
      _query = '';
      _status = null;
    });
  }

  Future<_Dashboard> _load() async {
    final api = widget.session.api;
    final results = await Future.wait([
      api.catalogSummary(),
      api.categories(search: _query, status: _status),
    ]);
    return (
      summary: results[0] as CatalogSummary,
      list: results[1] as Paged<CatalogItem>,
    );
  }

  Future<void> _open(int id) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) =>
            CategoryDetailScreen(session: widget.session, categoryId: id),
      ),
    );
    if (mounted) reload();
  }

  Future<void> _create() async {
    final made = await Navigator.of(context).push<CatalogItem>(
      MaterialPageRoute(
        builder: (_) => CatalogFormScreen(session: widget.session),
      ),
    );
    if (made == null || !mounted) return;
    setState(() => notice = T.createdOk);
    await _open(made.id);
  }

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final filtering = _query.isNotEmpty || _status != null;
    return PageBody(
      maxWidth: 1000,
      children: [
        ...messages(context),
        ..._controls(context),
        Loader<_Dashboard>(
          key: ValueKey('$_query|$_status|$_version'),
          session: widget.session,
          load: _load,
          builder: (context, data, _) {
            final counts = data.summary;
            final cards = [
              (T.categories, counts.categories.total),
              (T.subcategories, counts.subcategories.total),
              (T.active, counts.categories.active),
              (T.inactive, counts.categories.inactive),
              (T.archived, counts.categories.archived),
            ];
            final list = data.list.results;
            // Moving needs every category in view, so only the unfiltered list.
            final canMove = !filtering && !data.list.hasNext;
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 12,
              children: [
                LayoutBuilder(
                  builder: (context, box) {
                    final columns = box.maxWidth >= 760 ? 5 : 2;
                    final width = (box.maxWidth - 12 * (columns - 1)) / columns;
                    return Wrap(
                      spacing: 12,
                      runSpacing: 12,
                      children: [
                        for (final (label, value) in cards)
                          SizedBox(
                            width: width,
                            child: Section(
                              children: [
                                Text(context.tr(label), style: styles.bodySmall),
                                Text('$value', style: styles.headlineMedium),
                              ],
                            ),
                          ),
                      ],
                    );
                  },
                ),
                if (list.isEmpty)
                  MessageState(
                    icon: Icons.category_outlined,
                    title: context.tr(T.noCategories),
                    text: context.tr(T.noCategoriesSub),
                    action: filtering ? context.tr(T.clearFilters) : null,
                    onAction: filtering ? _clear : null,
                  ),
                if (list.isNotEmpty && !canMove)
                  Text(context.tr(T.reorderHint), style: styles.bodySmall),
                for (var i = 0; i < list.length; i++)
                  _CategoryCard(
                    list[i],
                    onOpen: () => _open(list[i].id),
                    onUp: canMove && i > 0
                        ? () => act(
                            () => widget.session.api.reorderCategories(
                              _moved(list, i, -1)!,
                            ),
                            T.doneOk,
                          )
                        : null,
                    onDown: canMove && i < list.length - 1
                        ? () => act(
                            () => widget.session.api.reorderCategories(
                              _moved(list, i, 1)!,
                            ),
                            T.doneOk,
                          )
                        : null,
                  ),
              ],
            );
          },
        ),
      ],
    );
  }

  List<Widget> _controls(BuildContext context) => [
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
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        for (final (code, label) in _statuses)
          ChoiceChip(
            label: Text(context.tr(label)),
            selected: _status == code,
            onSelected: (_) => setState(() {
              _status = code;
              notice = null;
            }),
          ),
        FilledButton.icon(
          onPressed: busy ? null : _create,
          icon: const Icon(Icons.add),
          label: Text(context.tr(T.createCategory)),
        ),
      ],
    ),
  ];
}

class _CategoryCard extends StatelessWidget {
  const _CategoryCard(
    this.item, {
    required this.onOpen,
    required this.onUp,
    required this.onDown,
  });

  final CatalogItem item;
  final VoidCallback onOpen;
  final VoidCallback? onUp;
  final VoidCallback? onDown;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onOpen,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            spacing: 12,
            children: [
              CatalogThumb(item),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 4,
                  children: [
                    Text(
                      item.name(context.appLanguage.code),
                      style: styles.titleMedium,
                    ),
                    Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        CatalogStatusTag(item),
                        Text(
                          context.tr(T.subcategoryCount, item.subcategoryCount),
                          style: styles.bodySmall,
                        ),
                      ],
                    ),
                  ],
                ),
              ),
              _MoveButtons(onUp: onUp, onDown: onDown),
            ],
          ),
        ),
      ),
    );
  }
}

// --- Details ------------------------------------------------------------------

class CategoryDetailScreen extends StatefulWidget {
  const CategoryDetailScreen({
    super.key,
    required this.session,
    required this.categoryId,
  });

  final Session session;
  final int categoryId;

  @override
  State<CategoryDetailScreen> createState() => _CategoryDetailScreenState();
}

class _CategoryDetailScreenState extends State<CategoryDetailScreen>
    with _Acting {
  int _version = 0;

  @override
  Session get session => widget.session;

  @override
  void reload() => setState(() => _version++);

  ApiClient get _api => widget.session.api;

  Future<void> _edit(CatalogItem category, {CatalogItem? sub}) async {
    final saved = await Navigator.of(context).push<CatalogItem>(
      MaterialPageRoute(
        builder: (_) => CatalogFormScreen(
          session: widget.session,
          existing: sub ?? category,
          parent: sub == null ? null : category,
        ),
      ),
    );
    if (saved != null && mounted) {
      setState(() => notice = T.saved);
      reload();
    }
  }

  Future<void> _addSub(CatalogItem category) async {
    final made = await Navigator.of(context).push<CatalogItem>(
      MaterialPageRoute(
        builder: (_) =>
            CatalogFormScreen(session: widget.session, parent: category),
      ),
    );
    if (made != null && mounted) {
      setState(() => notice = T.createdOk);
      reload();
    }
  }

  Future<void> _toggle(CatalogItem item, {required bool category}) async {
    if (!await _confirmToggle(context, item, category: category)) return;
    await act(
      () async {
        if (category) {
          await _api.updateCategory(item.id, {'is_active': !item.isActive});
        } else {
          await _api.updateSubcategory(item.id, {'is_active': !item.isActive});
        }
      },
      T.saved,
    );
  }

  Future<void> _archive(CatalogItem item, {required bool category}) async {
    if (!await _confirmArchive(context, item)) return;
    await act(
      () => _api.setArchived(
        category ? 'categories' : 'subcategories',
        item.id,
        !item.isArchived,
      ),
      T.doneOk,
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.category))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 900,
        children: [
          ...messages(context),
          Loader<CatalogItem>(
            key: ValueKey(_version),
            session: widget.session,
            load: () => _api.category(widget.categoryId),
            builder: (context, category, _) => _body(context, category),
          ),
        ],
      ),
    ),
  );

  Widget _body(BuildContext context, CatalogItem category) {
    final styles = Theme.of(context).textTheme;
    final language = context.appLanguage.code;
    final subs = category.children;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        Section(
          children: [
            Row(
              spacing: 12,
              children: [
                CatalogThumb(category, size: 72),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    spacing: 6,
                    children: [
                      Text(category.name(language), style: styles.titleLarge),
                      Wrap(
                        spacing: 6,
                        runSpacing: 6,
                        children: [
                          CatalogStatusTag(category),
                          Tag(
                            context.tr(
                              category.isPublic
                                  ? T.visibleToGuests
                                  : T.hiddenFromGuests,
                            ),
                            tone: category.isPublic
                                ? Tone.success
                                : Tone.neutral,
                            icon: category.isPublic
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ],
            ),
            for (final lang in AppLanguage.values) ...[
              _Line(
                context.tr(T.nameIn, lang.label),
                category.names[lang.code]!,
              ),
              if (category.descriptions[lang.code]!.isNotEmpty)
                _Line(
                  context.tr(T.descriptionIn, lang.label),
                  category.descriptions[lang.code]!,
                ),
            ],
            _Line(context.tr(T.identifier), ltr(category.slug)),
            _Line(context.tr(T.displayOrder), ltr('${category.displayOrder}')),
            _Line(context.tr(T.created), ltr(formatDateTime(category.createdAt))),
            _Line(context.tr(T.updated), ltr(formatDateTime(category.updatedAt))),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                FilledButton.icon(
                  onPressed: busy || category.isArchived
                      ? null
                      : () => _edit(category),
                  icon: const Icon(Icons.edit_outlined),
                  label: Text(context.tr(T.editCategory)),
                ),
                OutlinedButton(
                  onPressed: busy || category.isArchived
                      ? null
                      : () => _toggle(category, category: true),
                  child: Text(
                    context.tr(category.isActive ? T.deactivate : T.activate),
                  ),
                ),
                OutlinedButton(
                  onPressed: busy ? null : () => _archive(category, category: true),
                  child: Text(
                    context.tr(category.isArchived ? T.restore : T.archive),
                  ),
                ),
              ],
            ),
          ],
        ),
        Row(
          children: [
            Expanded(
              child: Text(context.tr(T.subcategories), style: styles.titleMedium),
            ),
            FilledButton.icon(
              onPressed: busy || category.isArchived
                  ? null
                  : () => _addSub(category),
              icon: const Icon(Icons.add),
              label: Text(context.tr(T.createSubcategory)),
            ),
          ],
        ),
        if (subs.isEmpty)
          MessageState(
            icon: Icons.account_tree_outlined,
            title: context.tr(T.noSubcategories),
          ),
        for (var i = 0; i < subs.length; i++)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 8,
                children: [
                  Row(
                    spacing: 12,
                    children: [
                      CatalogThumb(subs[i], size: 44),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          spacing: 4,
                          children: [
                            Text(
                              subs[i].name(language),
                              style: styles.titleSmall,
                            ),
                            Wrap(
                              spacing: 6,
                              runSpacing: 4,
                              children: [
                                CatalogStatusTag(subs[i]),
                                if (!subs[i].isPublic && subs[i].isActive &&
                                    !subs[i].isArchived)
                                  Tag(
                                    context.tr(T.hiddenFromGuests),
                                    tone: Tone.neutral,
                                    icon: Icons.visibility_off_outlined,
                                  ),
                              ],
                            ),
                          ],
                        ),
                      ),
                      _MoveButtons(
                        onUp: !busy && i > 0
                            ? () => act(
                                () => _api.reorderSubcategories(
                                  category.id,
                                  _moved(subs, i, -1)!,
                                ),
                                T.doneOk,
                              )
                            : null,
                        onDown: !busy && i < subs.length - 1
                            ? () => act(
                                () => _api.reorderSubcategories(
                                  category.id,
                                  _moved(subs, i, 1)!,
                                ),
                                T.doneOk,
                              )
                            : null,
                      ),
                    ],
                  ),
                  if (!subs[i].isPublic && subs[i].isActive && !category.isPublic)
                    Text(context.tr(T.hiddenByParent), style: styles.bodySmall),
                  Text(
                    '${context.tr(T.created)}: '
                    '${ltr(formatDateTime(subs[i].createdAt))} · '
                    '${context.tr(T.updated)}: '
                    '${ltr(formatDateTime(subs[i].updatedAt))}',
                    style: styles.bodySmall,
                  ),
                  Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    children: [
                      TextButton(
                        onPressed: busy || subs[i].isArchived
                            ? null
                            : () => _edit(category, sub: subs[i]),
                        child: Text(context.tr(T.edit)),
                      ),
                      TextButton(
                        onPressed: busy || subs[i].isArchived
                            ? null
                            : () => _toggle(subs[i], category: false),
                        child: Text(
                          context.tr(subs[i].isActive ? T.deactivate : T.activate),
                        ),
                      ),
                      TextButton(
                        onPressed: busy
                            ? null
                            : () => _archive(subs[i], category: false),
                        child: Text(
                          context.tr(subs[i].isArchived ? T.restore : T.archive),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _Line extends StatelessWidget {
  const _Line(this.label, this.value);

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(label, style: Theme.of(context).textTheme.bodySmall),
      Text(value.isEmpty ? '—' : value),
    ],
  );
}

// --- Create and edit ----------------------------------------------------------

/// One form for both levels. Pass [parent] to work on a subcategory; the parent
/// of an existing subcategory is fixed.
class CatalogFormScreen extends StatefulWidget {
  const CatalogFormScreen({
    super.key,
    required this.session,
    this.existing,
    this.parent,
  });

  final Session session;
  final CatalogItem? existing;
  final CatalogItem? parent;

  @override
  State<CatalogFormScreen> createState() => _CatalogFormScreenState();
}

class _CatalogFormScreenState extends State<CatalogFormScreen> {
  final _form = GlobalKey<FormState>();
  late CatalogItem? _saved = widget.existing; // set once the first save worked
  late final _names = {
    for (final l in AppLanguage.values)
      l.code: TextEditingController(text: _saved?.names[l.code]),
  };
  late final _descriptions = {
    for (final l in AppLanguage.values)
      l.code: TextEditingController(text: _saved?.descriptions[l.code]),
  };
  late final _order = TextEditingController(
    text: _saved == null ? '' : '${_saved!.displayOrder}',
  );
  late String _icon = _saved?.icon ?? '';
  late bool _active = _saved?.isActive ?? false;
  PickedImage? _picked;
  bool _removeImage = false;
  bool _busy = false;
  ApiError? _error;
  bool _pickFailed = false;

  bool get _isSub => widget.parent != null;

  @override
  void dispose() {
    for (final c in [..._names.values, ..._descriptions.values, _order]) {
      c.dispose();
    }
    super.dispose();
  }

  String get _kind => _isSub ? 'subcategories' : 'categories';

  Future<void> _choose() async {
    try {
      final image = await pickImage();
      if (image == null || !mounted) return;
      setState(() {
        _picked = image;
        _removeImage = false;
        _pickFailed = false;
      });
    } on Exception {
      if (mounted) setState(() => _pickFailed = true);
    }
  }

  String? _missingTranslation(String code) =>
      _active && _names[code]!.text.trim().isEmpty
      ? context.tr(T.requiredToActivate)
      : null;

  /// Only what changed is sent, so editing needs no more than it changes.
  Map<String, Object?> _changes(CatalogItem? old) {
    String text(TextEditingController c) => c.text.trim();
    final order = int.tryParse(WesternDigits.convert(text(_order)));
    return {
      for (final l in AppLanguage.values) ...{
        if (old == null || text(_names[l.code]!) != old.names[l.code])
          'name_${l.code}': text(_names[l.code]!),
        if (old == null
            ? text(_descriptions[l.code]!).isNotEmpty
            : text(_descriptions[l.code]!) != old.descriptions[l.code])
          'description_${l.code}': text(_descriptions[l.code]!),
      },
      if (_icon != (old?.icon ?? '') && (old != null || _icon.isNotEmpty))
        'icon': _icon,
      if (order != null && order != old?.displayOrder) 'display_order': order,
      if (_active != (old?.isActive ?? false) || (old == null && _active))
        'is_active': _active,
    };
  }

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = widget.session.api;
    final navigator = Navigator.of(context);
    try {
      final old = _saved;
      final changes = _changes(old);
      var item = old;
      if (old == null) {
        item = _isSub
            ? await api.createSubcategory(widget.parent!.id, changes)
            : await api.createCategory(changes);
        _saved = item;
      } else if (changes.isNotEmpty) {
        item = _isSub
            ? await api.updateSubcategory(old.id, changes)
            : await api.updateCategory(old.id, changes);
        _saved = item;
      }
      final id = item!.id;
      final picked = _picked;
      if (picked != null) {
        await api.uploadImage(_kind, id, picked.bytes, picked.name);
        _picked = null;
      } else if (_removeImage && item.imageUrl != null) {
        await api.removeImage(_kind, id);
        _removeImage = false;
      }
      if (mounted) navigator.pop(item);
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = error;
      });
      if (error.code == 'permission_denied') {
        unawaited(widget.session.refreshUser());
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final editing = widget.existing != null;
    final title = _isSub
        ? (editing ? T.editSubcategory : T.createSubcategory)
        : (editing ? T.editCategory : T.createCategory);
    final styles = Theme.of(context).textTheme;
    final shown = _removeImage ? null : (_saved?.imageUrl);
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(title))),
      body: SafeArea(
        top: false,
        child: Form(
          key: _form,
          child: PageBody(
            maxWidth: 820,
            children: [
              if (_error != null) Notice.error(errorText(context, _error!)),
              if (_isSub)
                Text(
                  '${context.tr(T.category)}: '
                  '${widget.parent!.name(context.appLanguage.code)}',
                  style: styles.titleMedium,
                ),
              LayoutBuilder(
                builder: (context, box) {
                  final columns = box.maxWidth >= 700 ? 3 : 1;
                  final width = (box.maxWidth - 14 * (columns - 1)) / columns;
                  return Wrap(
                    spacing: 14,
                    runSpacing: 14,
                    children: [
                      for (final l in AppLanguage.values)
                        SizedBox(
                          width: width,
                          child: AppField(
                            label: context.tr(T.nameIn, l.label),
                            controller: _names[l.code]!,
                            validator: (v) => l.code == 'en'
                                ? validateRequired(context, v)
                                : _missingTranslation(l.code),
                            errorText: fieldError(
                              context,
                              _error,
                              'name_${l.code}',
                            ),
                          ),
                        ),
                    ],
                  );
                },
              ),
              for (final l in AppLanguage.values)
                AppField(
                  label: context.tr(T.descriptionIn, l.label),
                  controller: _descriptions[l.code]!,
                  errorText: fieldError(
                    context,
                    _error,
                    'description_${l.code}',
                  ),
                ),
              Section(
                title: context.tr(T.image),
                children: [
                  Row(
                    spacing: 14,
                    children: [
                      if (_picked != null)
                        ClipRRect(
                          borderRadius: BorderRadius.circular(12),
                          child: Image.memory(
                            Uint8List.fromList(_picked!.bytes),
                            width: 72,
                            height: 72,
                            fit: BoxFit.cover,
                            errorBuilder: (_, _, _) =>
                                const SizedBox.square(dimension: 72),
                          ),
                        )
                      else if (shown != null)
                        CatalogThumb(_saved!, size: 72)
                      else
                        Container(
                          width: 72,
                          height: 72,
                          decoration: BoxDecoration(
                            color: Palette.primarySoft,
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: Icon(iconFor(_icon), color: Palette.primary),
                        ),
                      Expanded(
                        child: Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [
                            OutlinedButton.icon(
                              onPressed: _busy ? null : _choose,
                              icon: const Icon(Icons.image_outlined),
                              label: Text(context.tr(T.chooseImage)),
                            ),
                            if (_picked != null || shown != null)
                              TextButton(
                                onPressed: _busy
                                    ? null
                                    : () => setState(() {
                                        _picked = null;
                                        _removeImage = true;
                                      }),
                                child: Text(context.tr(T.removeImage)),
                              ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  Text(context.tr(T.imageHelp), style: styles.bodySmall),
                  if (_pickFailed) Notice.error(context.tr(T.pickFailed)),
                  if (fieldError(context, _error, 'image') != null)
                    Notice.error(fieldError(context, _error, 'image')!),
                ],
              ),
              Section(
                title: context.tr(T.icon),
                children: [
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      for (final entry in catalogIcons.entries)
                        ChoiceChip(
                          key: ValueKey('icon ${entry.key}'),
                          avatar: Icon(entry.value, size: 18),
                          label: Text(entry.key.replaceAll('_', ' ')),
                          selected: _icon == entry.key,
                          onSelected: (on) =>
                              setState(() => _icon = on ? entry.key : ''),
                        ),
                    ],
                  ),
                ],
              ),
              AppField(
                label: context.tr(T.displayOrder),
                controller: _order,
                latin: true,
                keyboard: TextInputType.number,
                helper: context.tr(T.displayOrderHelp),
                validator: (v) {
                  final text = WesternDigits.convert((v ?? '').trim());
                  return text.isEmpty || int.tryParse(text) != null
                      ? null
                      : context.tr(T.fieldInvalid);
                },
                errorText: fieldError(context, _error, 'display_order'),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: Text(context.tr(T.activeSwitch)),
                subtitle: Text(context.tr(T.activeNeedsNames)),
                value: _active,
                onChanged: _busy ? null : (v) => setState(() => _active = v),
              ),
              BusyButton(
                label: context.tr(editing ? T.save : title),
                busy: _busy,
                onPressed: _submit,
              ),
              TextButton(
                onPressed: () => Navigator.of(context).pop(),
                child: Text(context.tr(T.cancel)),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
