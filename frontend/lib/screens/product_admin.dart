/// Super Admin: product attribute definitions, and moderation of products.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'product_public.dart';
import 'product_studio.dart' show statusTag, statusTone2;
import 'users.dart' show Pager;

T typeLabel(String type) => switch (type) {
  'long_text' => T.attrTypeLong,
  'number' => T.attrTypeNumber,
  'measurement' => T.attrTypeMeasure,
  'boolean' => T.attrTypeBool,
  'single' => T.attrTypeSingle,
  'multiple' => T.attrTypeMultiple,
  _ => T.attrTypeShort,
};

const _types = ['short_text', 'long_text', 'number', 'measurement', 'boolean', 'single', 'multiple'];

// --- Attribute definitions ---------------------------------------------------------------------------

class AttributesView extends StatefulWidget {
  const AttributesView({super.key, required this.session});

  final Session session;

  @override
  State<AttributesView> createState() => _AttributesViewState();
}

class _AttributesViewState extends State<AttributesView> {
  String? _status;
  int? _category;
  int _page = 1;
  int _version = 0;

  Future<void> _open(AttrDefinition? d, List<CategoryTree> tree) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => AttributeForm(session: widget.session, definition: d, tree: tree)),
    );
    if (mounted) setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    final language = context.appLanguage.code;
    return Loader<List<CategoryTree>>(
      key: ValueKey(language),
      session: session,
      load: () => session.api.catalogTree(language),
      builder: (context, tree, _) {
        String scope(AttrDefinition d) {
          if (d.category != null) {
            return [for (final c in tree) if (c.id == d.category) c.name].join();
          }
          for (final c in tree) {
            for (final s in c.children) {
              if (s.id == d.subcategory) return '${c.name} · ${s.name}';
            }
          }
          return '';
        }

        return PageBody(
          maxWidth: 900,
          children: [
            FilledButton.icon(
              onPressed: () => _open(null, tree),
              icon: const Icon(Icons.add),
              label: Text(context.tr(T.attrAdd)),
            ),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final (code, label) in [(null, T.all), ('active', T.active), ('inactive', T.inactive), ('archived', T.archived)])
                  ChoiceChip(
                    label: Text(context.tr(label)),
                    selected: _status == code,
                    onSelected: (_) => setState(() {
                      _status = code;
                      _page = 1;
                    }),
                  ),
              ],
            ),
            DropdownButtonFormField<int?>(
              key: ValueKey('category $_category'),
              initialValue: _category,
              isExpanded: true,
              decoration: InputDecoration(labelText: context.tr(T.attrScopeCategory)),
              items: [
                DropdownMenuItem(value: null, child: Text(context.tr(T.all))),
                for (final c in tree) DropdownMenuItem(value: c.id, child: Text(c.name)),
              ],
              onChanged: (v) => setState(() {
                _category = v;
                _page = 1;
              }),
            ),
            Loader<Paged<AttrDefinition>>(
              key: ValueKey('$_status|$_category|$_page|$_version'),
              session: session,
              load: () => session.api.attributes(status: _status, category: _category, page: _page),
              builder: (context, data, _) => data.results.isEmpty
                  ? MessageState(icon: Icons.tune, title: context.tr(T.attrNone))
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 8,
                      children: [
                        for (final d in data.results)
                          Card(
                            clipBehavior: Clip.antiAlias,
                            child: ListTile(
                              onTap: () => _open(d, tree),
                              title: Text('${d.labelEn}  (${d.key})'),
                              subtitle: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text('${context.tr(typeLabel(d.type))} · ${scope(d)}'),
                                  Wrap(
                                    spacing: 6,
                                    children: [
                                      if (d.required) Tag(context.tr(T.prodRequiredStar), tone: Tone.saffron),
                                      if (d.archived)
                                        Tag(context.tr(T.archived))
                                      else
                                        Tag(context.tr(d.active ? T.active : T.inactive), tone: d.active ? Tone.success : Tone.neutral),
                                      if (d.inUse) Tag(context.tr(T.attrInUse)),
                                    ],
                                  ),
                                ],
                              ),
                              isThreeLine: true,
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
      },
    );
  }
}

class AttributeForm extends StatefulWidget {
  const AttributeForm({super.key, required this.session, required this.tree, this.definition});

  final Session session;
  final List<CategoryTree> tree;
  final AttrDefinition? definition;

  @override
  State<AttributeForm> createState() => _AttributeFormState();
}

class _AttributeFormState extends State<AttributeForm> {
  AttrDefinition? _d;
  ApiError? _error;
  bool _busy = false;
  late String _type = _d?.type ?? 'short_text';
  late bool _bySub = _d?.subcategory != null;
  int? _category;
  int? _subcategory;
  late bool _required = _d?.required ?? false;
  late bool _active = _d?.active ?? false;
  final _key = TextEditingController();
  final _en = TextEditingController();
  final _ckb = TextEditingController();
  final _ar = TextEditingController();
  final _unit = TextEditingController();
  final _min = TextEditingController();
  final _max = TextEditingController();
  final _length = TextEditingController();
  final _order = TextEditingController();
  final _optKey = TextEditingController();
  final _optEn = TextEditingController();
  final _optCkb = TextEditingController();
  final _optAr = TextEditingController();

  ApiClient get _api => widget.session.api;

  @override
  void initState() {
    super.initState();
    _d = widget.definition;
    final d = _d;
    if (d != null) {
      _type = d.type;
      _bySub = d.subcategory != null;
      _category = d.category;
      _subcategory = d.subcategory;
      _required = d.required;
      _active = d.active;
      _key.text = d.key;
      _en.text = d.labelEn;
      _ckb.text = d.labelCkb;
      _ar.text = d.labelAr;
      _unit.text = d.unit;
      _min.text = d.minValue?.toString() ?? '';
      _max.text = d.maxValue?.toString() ?? '';
      _length.text = d.maxLength?.toString() ?? '';
      _order.text = '${d.order}';
    } else {
      _order.text = '0';
    }
  }

  @override
  void dispose() {
    for (final c in [_key, _en, _ckb, _ar, _unit, _min, _max, _length, _order, _optKey, _optEn, _optCkb, _optAr]) {
      c.dispose();
    }
    super.dispose();
  }

  num? _num(String t) => t.trim().isEmpty ? null : num.tryParse(WesternDigits.convert(t.trim()));

  bool get _numeric => _type == 'number' || _type == 'measurement';
  bool get _text => _type == 'short_text' || _type == 'long_text';
  bool get _choice => _type == 'single' || _type == 'multiple';

  Future<void> _run(Future<AttrDefinition> Function() action, {bool close = false}) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final d = await action();
      if (!mounted) return;
      if (close) {
        Navigator.of(context).pop();
        return;
      }
      setState(() => _d = d);
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Map<String, Object?> _body() => {
    'label_en': _en.text.trim(),
    'label_ckb': _ckb.text.trim(),
    'label_ar': _ar.text.trim(),
    'is_required': _required,
    'is_active': _active,
    'display_order': int.tryParse(WesternDigits.convert(_order.text.trim())) ?? 0,
    if (_type == 'measurement') 'unit': _unit.text.trim(),
    if (_numeric) ...{'min_value': _num(_min.text), 'max_value': _num(_max.text)},
    if (_text) 'max_length': _num(_length.text)?.toInt(),
  };

  Future<void> _save() {
    final d = _d;
    if (d == null) {
      return _run(() => _api.createAttribute({
        'key': _key.text.trim(),
        'type': _type,
        if (_bySub) 'subcategory': _subcategory else 'category': _category,
        ..._body(),
      }), close: true);
    }
    return _run(() => _api.updateAttribute(d.id, {'type': _type, ..._body()}), close: true);
  }

  Future<void> _archive(bool archived) async {
    final d = _d!;
    final yes = await confirm(
      context,
      title: context.tr(archived ? T.attrArchiveQ : T.attrRestoreQ),
      subject: d.labelEn,
      text: context.tr(archived ? T.attrArchiveSub : T.attrRestoreSub),
      action: context.tr(archived ? T.archive : T.restore),
      keep: context.tr(T.cancel),
      icon: archived ? Icons.archive_outlined : Icons.unarchive_outlined,
      destructive: archived,
    );
    if (yes && mounted) await _run(() => _api.setAttributeArchived(d.id, archived));
  }

  Future<void> _addOption() async {
    final d = _d!;
    await _run(() async {
      final updated = await _api.addAttributeOption(d.id, {
        'key': _optKey.text.trim(),
        'label_en': _optEn.text.trim(),
        'label_ckb': _optCkb.text.trim(),
        'label_ar': _optAr.text.trim(),
      });
      for (final c in [_optKey, _optEn, _optCkb, _optAr]) {
        c.clear();
      }
      return updated;
    });
  }

  @override
  Widget build(BuildContext context) {
    final d = _d;
    final language = context.appLanguage.code;
    final locked = d?.inUse == true;
    final archived = d?.archived == true;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(d == null ? T.attrAdd : T.attrEdit))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 640,
          children: [
            if (_error != null) Notice.error(errorText(context, _error!)),
            IgnorePointer(
              ignoring: d != null, // the key never changes
              child: Opacity(
                opacity: d == null ? 1 : 0.6,
                child: AppField(
                  label: context.tr(T.attrKey),
                  controller: _key,
                  latin: true,
                  errorText: fieldError(context, _error, 'key'),
                ),
              ),
            ),
            Text(context.tr(T.attrType), style: Theme.of(context).textTheme.labelLarge),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final t in _types)
                  ChoiceChip(
                    label: Text(context.tr(typeLabel(t))),
                    selected: _type == t,
                    onSelected: locked || archived ? null : (_) => setState(() => _type = t),
                  ),
              ],
            ),
            if (fieldError(context, _error, 'type') != null) Notice.error(fieldError(context, _error, 'type')!),
            if (d == null) ...[
              Text(context.tr(T.attrScope), style: Theme.of(context).textTheme.labelLarge),
              Wrap(
                spacing: 8,
                children: [
                  ChoiceChip(label: Text(context.tr(T.attrScopeCategory)), selected: !_bySub, onSelected: (_) => setState(() => _bySub = false)),
                  ChoiceChip(label: Text(context.tr(T.attrScopeSub)), selected: _bySub, onSelected: (_) => setState(() => _bySub = true)),
                ],
              ),
              DropdownButtonFormField<int>(
                key: ValueKey('scope $_bySub'),
                isExpanded: true,
                decoration: InputDecoration(labelText: context.tr(_bySub ? T.attrScopeSub : T.attrScopeCategory)),
                items: [
                  if (!_bySub)
                    for (final c in widget.tree) DropdownMenuItem(value: c.id, child: Text(c.name))
                  else
                    for (final c in widget.tree)
                      for (final s in c.children) DropdownMenuItem(value: s.id, child: Text('${c.name} · ${s.name}')),
                ],
                onChanged: (v) => _bySub ? _subcategory = v : _category = v,
              ),
            ],
            AppField(label: context.tr(T.attrLabelEn), controller: _en, errorText: fieldError(context, _error, 'label_en')),
            AppField(label: context.tr(T.attrLabelCkb), controller: _ckb, errorText: fieldError(context, _error, 'label_ckb')),
            AppField(label: context.tr(T.attrLabelAr), controller: _ar, errorText: fieldError(context, _error, 'label_ar')),
            if (_type == 'measurement')
              AppField(label: context.tr(T.attrUnit), controller: _unit, latin: true, errorText: fieldError(context, _error, 'unit')),
            if (_numeric) ...[
              AppField(label: context.tr(T.attrMin), controller: _min, latin: true, errorText: fieldError(context, _error, 'min_value')),
              AppField(label: context.tr(T.attrMax), controller: _max, latin: true, errorText: fieldError(context, _error, 'max_value')),
            ],
            if (_text)
              AppField(label: context.tr(T.attrMaxLength), controller: _length, latin: true, errorText: fieldError(context, _error, 'max_length')),
            AppField(label: context.tr(T.displayOrder), controller: _order, latin: true, keyboard: TextInputType.number),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(context.tr(T.attrRequired)),
              value: _required,
              onChanged: archived ? null : (v) => setState(() => _required = v),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(context.tr(T.active)),
              value: _active,
              onChanged: archived ? null : (v) => setState(() => _active = v),
            ),
            if (fieldError(context, _error, 'is_active') != null) Notice.error(fieldError(context, _error, 'is_active')!),
            if (!archived) BusyButton(label: context.tr(T.save), busy: _busy, onPressed: _save),
            if (d != null && _choice)
              Section(
                title: context.tr(T.attrOptions),
                children: [
                  for (final o in d.options)
                    Row(
                      children: [
                        Expanded(child: Text('${language == 'ckb' ? o.labelCkb : language == 'ar' ? o.labelAr : o.labelEn} (${o.key})')),
                        TextButton(
                          onPressed: _busy ? null : () => _run(() => _api.setOptionArchived(o.id, !o.archived)),
                          child: Text(context.tr(o.archived ? T.restore : T.archive)),
                        ),
                      ],
                    ),
                  AppField(label: context.tr(T.attrOptionKey), controller: _optKey, latin: true),
                  AppField(label: context.tr(T.attrLabelEn), controller: _optEn),
                  AppField(label: context.tr(T.attrLabelCkb), controller: _optCkb),
                  AppField(label: context.tr(T.attrLabelAr), controller: _optAr),
                  OutlinedButton.icon(
                    onPressed: _busy || archived ? null : _addOption,
                    icon: const Icon(Icons.add),
                    label: Text(context.tr(T.attrAddOption)),
                  ),
                ],
              ),
            if (d != null)
              OutlinedButton(
                onPressed: _busy ? null : () => _archive(!archived),
                child: Text(context.tr(archived ? T.restore : T.archive)),
              ),
          ],
        ),
      ),
    );
  }
}

// --- Product moderation -------------------------------------------------------------------------------

class ProductsAdminView extends StatefulWidget {
  const ProductsAdminView({super.key, required this.session, this.initialStatus, this.initialVisible, this.initialShop});

  final Session session;
  final String? initialStatus;
  final String? initialVisible; // 'true' or 'false'
  final int? initialShop;

  @override
  State<ProductsAdminView> createState() => _ProductsAdminViewState();
}

class _ProductsAdminViewState extends State<ProductsAdminView> {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  late String? _status = widget.initialStatus;
  late String? _visible = widget.initialVisible;
  late int? _shop = widget.initialShop;
  int _page = 1;
  int _version = 0;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  Future<void> _open(int id) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => AdminProductScreen(session: widget.session, id: id)),
    );
    if (mounted) setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    return PageBody(
      maxWidth: 900,
      children: [
        AppField(
          label: context.tr(T.search),
          hint: context.tr(T.searchHint),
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
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final (code, label) in [
              (null, T.all), ('draft', T.statusDraft), ('published', T.prodPublishedTag),
              ('hidden', T.prodHiddenTag), ('archived', T.prodArchivedTag), ('removed', T.prodRemovedTag),
            ])
              ChoiceChip(
                label: Text(context.tr(label)),
                selected: _status == code,
                onSelected: (_) => setState(() {
                  _status = code;
                  _page = 1;
                }),
              ),
          ],
        ),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final (code, label) in [(null, T.all), ('true', T.prodVisible), ('false', T.prodNotVisible)])
              ChoiceChip(
                label: Text(context.tr(label)),
                selected: _visible == code,
                onSelected: (_) => setState(() {
                  _visible = code;
                  _page = 1;
                }),
              ),
            if (_shop != null)
              InputChip(
                label: Text(context.tr(T.shopFilterOn)),
                onDeleted: () => setState(() {
                  _shop = null;
                  _page = 1;
                }),
              ),
          ],
        ),
        Loader<Paged<AdminProductRow>>(
          key: ValueKey('$_query|$_status|$_visible|$_shop|$_page|$_version'),
          session: session,
          load: () => session.api.adminProducts(status: _status, search: _query, shop: _shop, visible: _visible, page: _page),
          builder: (context, data, _) => data.results.isEmpty
              ? MessageState(icon: Icons.inventory_2_outlined, title: context.tr(T.adminProductsEmpty))
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 8,
                  children: [
                    for (final p in data.results)
                      Card(
                        clipBehavior: Clip.antiAlias,
                        child: ListTile(
                          onTap: () => _open(p.id),
                          title: Text(p.title.isEmpty ? '—' : p.title),
                          subtitle: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(p.shopName),
                              Wrap(
                                spacing: 6,
                                runSpacing: 4,
                                children: [
                                  Tag(context.tr(statusTag(p.status)), tone: statusTone2(p.status)),
                                  if (p.visible) Tag(context.tr(T.prodVisible), tone: Tone.success),
                                  if (!p.available) Tag(context.tr(T.prodUnavailable), tone: Tone.saffron)
                                  else if (!p.inStock) Tag(context.tr(T.prodOutOfStock), tone: Tone.saffron),
                                ],
                              ),
                            ],
                          ),
                          isThreeLine: true,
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

class AdminProductScreen extends StatefulWidget {
  const AdminProductScreen({super.key, required this.session, required this.id});

  final Session session;
  final int id;

  @override
  State<AdminProductScreen> createState() => _AdminProductScreenState();
}

class _AdminProductScreenState extends State<AdminProductScreen> {
  int _version = 0;
  bool _busy = false;
  ApiError? _error;
  T? _notice;

  ApiClient get _api => widget.session.api;

  Future<void> _remove(Product p) async {
    final reason = await showDialog<String>(context: context, builder: (_) => const _ReasonDialog());
    if (reason == null || !mounted) return;
    if (reason.trim().isEmpty) {
      setState(() => _error = const ApiError('validation_error', fieldCodes: {'reason': ['required']}));
      return;
    }
    final yes = await confirm(
      context,
      title: context.tr(T.removeProductQ),
      subject: p.title,
      text: context.tr(T.removeProductSub),
      action: context.tr(T.removeProduct),
      keep: context.tr(T.cancel),
      icon: Icons.block,
    );
    if (yes && mounted) await _act(() => _api.removeProduct(p.id, reason.trim()));
  }

  Future<void> _act(Future<Product> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
      if (mounted) {
        setState(() {
          _notice = T.decisionSaved;
          _version++;
        });
      }
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.adminProducts))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 720,
        children: [
          if (_notice != null) Notice.success(context.tr(_notice!)),
          if (_error != null)
            Notice.error(fieldError(context, _error, 'reason') != null ? context.tr(T.reasonRequired) : errorText(context, _error!)),
          Loader<Product>(
            key: ValueKey(_version),
            session: widget.session,
            load: () => _api.adminProduct(widget.id),
            builder: (context, p, _) {
              final language = context.appLanguage.code;
              final styles = Theme.of(context).textTheme;
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 12,
                children: [
                  Text(p.title.isEmpty ? '—' : p.title, style: styles.headlineSmall),
                  Text('${p.shopName ?? ''} · ${p.specialty(language)}'),
                  Wrap(
                    spacing: 8,
                    children: [
                      Tag(context.tr(statusTag(p.status)), tone: statusTone2(p.status)),
                      Tag(context.tr(p.visible ? T.prodVisible : T.prodNotVisible), tone: p.visible ? Tone.success : Tone.neutral),
                    ],
                  ),
                  PriceText(price: p.price, effective: p.effective),
                  if (p.status == 'removed') Notice.error('${context.tr(T.productRemovedNote)}: ${p.removedReason}'),
                  if (p.images.isNotEmpty)
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [for (final i in p.images) PrivateImage(i.url, api: _api, size: 96)],
                    ),
                  Text(p.description),
                  _ModerationHistory(session: widget.session, id: p.id, version: _version),
                  if (p.status == 'removed')
                    OutlinedButton(
                      onPressed: _busy ? null : () => _act(() => _api.restoreProduct(p.id)),
                      child: Text(context.tr(T.restoreProductHidden)),
                    )
                  else
                    FilledButton(
                      onPressed: _busy ? null : () => _remove(p),
                      child: Text(context.tr(T.removeProduct)),
                    ),
                ],
              );
            },
          ),
        ],
      ),
    ),
  );
}

/// Asks for the reason shown to the Artisan. Owns its field, so closing it is safe.
class _ReasonDialog extends StatefulWidget {
  const _ReasonDialog();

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
    title: Text(context.tr(T.removeProduct)),
    content: AppField(label: context.tr(T.removeReason), controller: _reason, maxLines: 3),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: Text(context.tr(T.cancel))),
      FilledButton(onPressed: () => Navigator.pop(context, _reason.text), child: Text(context.tr(T.removeProduct))),
    ],
  );
}

/// Who removed or restored the product and why, newest first (from the audit log).
class _ModerationHistory extends StatelessWidget {
  const _ModerationHistory({required this.session, required this.id, required this.version});

  final Session session;
  final int id;
  final int version;

  @override
  Widget build(BuildContext context) => Loader<({List<ModerationEntry> history, List<({String label, String value})> attributes})>(
    key: ValueKey('history $version'),
    session: session,
    load: () => session.api.adminProductExtras(id, context.appLanguage.code),
    builder: (context, extras, _) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        if (extras.attributes.isNotEmpty)
          Section(
            title: context.tr(T.prodDetails),
            children: [for (final a in extras.attributes) Text('${a.label}: ${a.value}')],
          ),
        Section(
      title: context.tr(T.modHistory),
      children: [
        if (extras.history.isEmpty) Text(context.tr(T.noModeration)),
        for (final e in extras.history)
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(context.tr(e.removed ? T.modRemoved : T.modRestored)),
              if (e.reason.isNotEmpty) Text('${context.tr(T.auditReason)}: ${e.reason}'),
              Text(
                '${e.actor == null ? '' : '${ltr(e.actor!)} · '}${ltr(formatDateTime(e.at))}',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ],
          ),
      ],
    ),
      ],
    ),
  );
}
