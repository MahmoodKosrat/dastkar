/// My Products: the list, the product page with its lifecycle actions, and the editor.
/// The server decides what is allowed; nothing is reported done until it says so.
library;

import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../picker.dart';
import '../reports.dart' show isUncertain;
import '../session.dart';
import '../widgets.dart';
import 'product_public.dart';
import 'users.dart' show Pager;

T statusTag(String status) => switch (status) {
  'published' => T.prodPublishedTag,
  'hidden' => T.prodHiddenTag,
  'archived' => T.prodArchivedTag,
  'removed' => T.prodRemovedTag,
  _ => T.statusDraft,
};

Tone statusTone2(String status) => switch (status) {
  'published' => Tone.success,
  'removed' => Tone.danger,
  'hidden' => Tone.saffron,
  _ => Tone.neutral,
};

const _filters = [
  (null, T.all),
  ('draft', T.statusDraft),
  ('published', T.prodPublishedTag),
  ('hidden', T.prodHiddenTag),
  ('archived', T.prodArchivedTag),
  ('removed', T.prodRemovedTag),
];

// --- The list -------------------------------------------------------------------------------------

class MyProductsScreen extends StatefulWidget {
  const MyProductsScreen({super.key, required this.session});

  final Session session;

  @override
  State<MyProductsScreen> createState() => _MyProductsScreenState();
}

class _MyProductsScreenState extends State<MyProductsScreen> {
  String? _status;
  int _page = 1;
  int _version = 0;

  Future<void> _open(Widget page) async {
    await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => page));
    if (mounted) setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    final session = widget.session;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.myProducts))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 760,
          children: [
            FilledButton.icon(
              onPressed: () => _open(ProductEditor(session: session)),
              icon: const Icon(Icons.add),
              label: Text(context.tr(T.addProduct)),
            ),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final (code, label) in _filters)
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
            Loader<Paged<Product>>(
              key: ValueKey('$_status|$_page|$_version'),
              session: session,
              load: () => session.api.myProducts(status: _status, page: _page),
              builder: (context, data, _) => data.results.isEmpty
                  ? MessageState(
                      icon: Icons.inventory_2_outlined,
                      title: context.tr(_status == null ? T.prodEmpty : T.prodEmptyFilter),
                    )
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 8,
                      children: [
                        for (final p in data.results)
                          Card(
                            clipBehavior: Clip.antiAlias,
                            child: ListTile(
                              onTap: () => _open(ProductScreen(session: session, id: p.id)),
                              leading: PrivateImage(p.cover, api: session.api, size: 56),
                              title: Text(p.title.isEmpty ? '—' : p.title),
                              subtitle: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(p.specialty(language)),
                                  if (p.effective != null) PriceText(price: p.price, effective: p.effective),
                                  Wrap(
                                    spacing: 6,
                                    runSpacing: 4,
                                    children: [
                                      Tag(context.tr(statusTag(p.status)), tone: statusTone2(p.status)),
                                      Tag(
                                        context.tr(p.visible ? T.prodVisible : T.prodNotVisible),
                                        tone: p.visible ? Tone.success : Tone.neutral,
                                      ),
                                      if (p.issues.isNotEmpty) Tag(context.tr(T.prodNeedsUpdate), tone: Tone.saffron),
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
        ),
      ),
    );
  }
}

// --- One product: preview and lifecycle ---------------------------------------------------------------

/// What a missing or invalid field is called for the Artisan.
String issueLabel(BuildContext context, String field, List<AttrField> schema) {
  if (field.startsWith('attributes.')) {
    final key = field.substring('attributes.'.length);
    for (final f in schema) {
      if (f.key == key) return f.label(context.appLanguage.code);
    }
    return key;
  }
  return context.tr(switch (field) {
    'title' => T.prodTitle,
    'description' => T.prodDescription,
    'price_iqd' => T.prodPrice,
    'stock_quantity' => T.prodStock,
    'prep_time_value' => T.prodPrep,
    'images' => T.prodIssuePictures,
    _ => T.fieldInvalid,
  });
}

class ProductScreen extends StatefulWidget {
  const ProductScreen({super.key, required this.session, required this.id, this.notice});

  final Session session;
  final int id;
  final T? notice;

  @override
  State<ProductScreen> createState() => _ProductScreenState();
}

class _ProductScreenState extends State<ProductScreen> {
  int _version = 0;
  bool _busy = false;
  ApiError? _error;
  late T? _notice = widget.notice;
  List<AttrField> _schema = const []; // of the loaded product, to name what a refused publish lacks

  ApiClient get _api => widget.session.api;

  Future<void> _edit(int id) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => ProductEditor(session: widget.session, productId: id)),
    );
    if (mounted) setState(() => _version++);
  }

  Future<void> _do(String action, T question, T text, T done, {bool destructive = false}) async {
    final yes = await confirm(
      context,
      title: context.tr(question),
      text: context.tr(text),
      action: context.tr(switch (action) {
        'publish' => T.prodPublish,
        'hide' => T.prodHide,
        'archive' => T.prodArchive,
        _ => T.prodDuplicate,
      }),
      keep: context.tr(T.cancel),
      icon: Icons.help_outline,
      destructive: destructive,
    );
    if (!yes || !mounted) return;
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final product = await _api.productAction(widget.id, action); // success is what the server answers
      if (!mounted) return;
      if (action == 'duplicate') {
        await replacePage<void>(
          context,
          MaterialPageRoute(builder: (_) => ProductScreen(session: widget.session, id: product.id, notice: done)),
        );
        return;
      }
      setState(() {
        _notice = done;
        _version++;
      });
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.myProducts))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 720,
        children: [
          if (_notice != null) Notice.success(context.tr(_notice!)),
          if (_error != null) Notice.error(errorText(context, _error!)),
          if (_error != null && _error!.fieldCodes.isNotEmpty) _issues(_error!.fieldCodes.keys.toList(), _schema),
          Loader<Product>(
            key: ValueKey(_version),
            session: widget.session,
            load: () => _api.product(widget.id),
            builder: (context, p, _) => _body(context, p),
          ),
        ],
      ),
    ),
  );

  Widget _issues(List<String> fields, List<AttrField> schema) => Notice(
    '${context.tr(T.prodIssues)}\n${fields.map((f) => '• ${issueLabel(context, f, schema)}').join('\n')}',
    tone: Tone.saffron,
  );

  Widget _body(BuildContext context, Product p) {
    _schema = p.schema;
    final language = context.appLanguage.code;
    final styles = Theme.of(context).textTheme;
    Widget button(T label, VoidCallback onTap, {bool filled = false}) => filled
        ? FilledButton(onPressed: _busy ? null : onTap, child: Text(context.tr(label)))
        : OutlinedButton(onPressed: _busy ? null : onTap, child: Text(context.tr(label)));
    final live = p.status == 'published';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            Tag(context.tr(statusTag(p.status)), tone: statusTone2(p.status)),
            Tag(context.tr(p.visible ? T.prodVisible : T.prodNotVisible), tone: p.visible ? Tone.success : Tone.neutral),
            if (!p.available) Tag(context.tr(T.prodUnavailable), tone: Tone.saffron),
          ],
        ),
        if (p.status == 'removed')
          Notice.error('${context.tr(T.productRemovedNote)}: ${p.removedReason}')
        else if (p.issues.isNotEmpty)
          _issues(p.issues.keys.toList(), p.schema),
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            if (const {'draft', 'published', 'hidden'}.contains(p.status)) button(T.prodEdit2, () => _edit(p.id)),
            if (p.status == 'draft') button(T.prodPublish, () => _do('publish', T.prodPublishQ, T.prodPublishSub, T.prodDonePublished), filled: true),
            if (p.status == 'hidden') button(T.prodRepublish, () => _do('publish', T.prodPublishQ, T.prodPublishSub, T.prodDonePublished), filled: true),
            if (live) button(T.prodHide, () => _do('hide', T.prodHideQ, T.prodHideSub, T.prodDoneHidden)),
            if (const {'draft', 'published', 'hidden'}.contains(p.status))
              button(T.prodArchive, () => _do('archive', T.prodArchiveQ, T.prodArchiveSub, T.prodDoneArchived)),
            if (p.status != 'removed')
              button(T.prodDuplicate, () => _do('duplicate', T.prodDuplicateQ, T.prodDuplicateSub, T.prodDoneDuplicated)),
          ],
        ),
        Text(p.specialty(language), style: styles.bodySmall),
        if (p.preview != null) ...[
          Text(context.tr(T.prodPreviewNote), style: styles.bodySmall),
          ProductView(
            product: p.preview!,
            imageBuilder: (url, size) => PrivateImage(url, api: _api, size: size),
          ),
        ],
      ],
    );
  }
}

// --- The editor ---------------------------------------------------------------------------------------

const _steps = [
  T.prodStepSpecialty,
  T.prodStepDetails,
  T.prodStepImages,
  T.prodStepPricing,
  T.prodStepAttributes,
  T.prodStepPreview,
];

class ProductEditor extends StatefulWidget {
  const ProductEditor({super.key, required this.session, this.productId});

  final Session session;
  final int? productId;

  @override
  State<ProductEditor> createState() => _ProductEditorState();
}

class _ProductEditorState extends State<ProductEditor> {
  ProductSetup? _setup;
  Product? _product;
  ApiError? _loadError;
  ApiError? _error;
  bool _busy = false;
  bool _saveFailed = false;
  int _step = 0;
  int? _specialty;
  String _mode = 'ready_made';
  String _unit = 'days';
  bool _custom = false;
  bool _available = true;
  final _title = TextEditingController();
  final _description = TextEditingController();
  final _price = TextEditingController();
  final _discount = TextEditingController();
  final _stock = TextEditingController();
  // The figure that filled the field. It goes with a change of stock, so the server can tell it is old: never
  // take it from `_product`, which later answers replace while the field stays.
  int? _stockSeen;
  // A save that carried stock got no real answer, so it may have been stored: the product is read before anything is
  // sent again. The figure alone cannot show it, as deliveries may have brought the stock back to the old number.
  bool _unconfirmed = false;
  bool _noAnswer = false; // the save just made got none
  final _prep = TextEditingController();
  final _text = <String, TextEditingController>{};
  final _values = <String, Object?>{}; // booleans and choices
  final _saved = <int, String>{};
  final _form = GlobalKey<FormState>();

  ApiClient get _api => widget.session.api;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    for (final c in [_title, _description, _price, _discount, _stock, _prep, ..._text.values]) {
      c.dispose();
    }
    super.dispose();
  }

  TextEditingController _ctl(String key) => _text.putIfAbsent(key, TextEditingController.new);

  Future<void> _load() async {
    setState(() => _loadError = null);
    try {
      final setup = await _api.productSetup();
      final product = widget.productId == null ? null : await _api.product(widget.productId!);
      if (!mounted) return;
      setState(() {
        _setup = setup;
        _adopt(product);
      });
    } on ApiError catch (e) {
      if (mounted) setState(() => _loadError = e);
    }
  }

  /// Puts a server answer into the fields, and remembers it as saved.
  void _adopt(Product? p) {
    _product = p;
    if (p != null) {
      _specialty = p.subcategoryId;
      _title.text = p.title;
      _description.text = p.description;
      _price.text = p.price?.toString() ?? '';
      _discount.text = p.discount?.toString() ?? '';
      _showStock(p.stock);
      _prep.text = p.prepValue?.toString() ?? '';
      _mode = p.mode;
      _unit = p.prepUnit.isEmpty ? 'days' : p.prepUnit;
      _custom = p.customizable;
      _available = p.available;
      for (final f in _schema) {
        final v = p.attributes[f.key];
        if (f.type == 'boolean' || f.type == 'single' || f.type == 'multiple') {
          v == null ? _values.remove(f.key) : _values[f.key] = v;
        } else {
          _ctl(f.key).text = v == null ? '' : '$v';
        }
      }
    }
    for (var s = 0; s <= 4; s++) {
      _saved[s] = _snapshot(s);
    }
  }

  List<AttrField> get _schema {
    for (final s in _setup?.specialties ?? const <SellableSpecialty>[]) {
      if (s.id == _specialty) return s.schema;
    }
    return _product?.schema ?? const [];
  }

  int? _int(String text) => int.tryParse(WesternDigits.convert(text.trim()));

  Map<String, Object?> _attributes() {
    final out = <String, Object?>{};
    for (final f in _schema) {
      switch (f.type) {
        case 'boolean' || 'single' || 'multiple':
          if (_values.containsKey(f.key)) out[f.key] = _values[f.key];
        case 'number' || 'measurement':
          final raw = WesternDigits.convert(_ctl(f.key).text.trim());
          out[f.key] = raw.isEmpty ? null : (num.tryParse(raw) ?? raw);
        default:
          final t = _ctl(f.key).text.trim();
          out[f.key] = t.isEmpty ? null : t;
      }
    }
    return out;
  }

  Map<String, Object?> _fields(int step) => switch (step) {
    0 => {'subcategory': ?_specialty},
    1 => {'title': _title.text.trim(), 'description': _description.text.trim()},
    3 => {
      'price_iqd': _int(_price.text),
      'discount_price_iqd': _int(_discount.text),
      'production_mode': _mode,
      if (_mode == 'ready_made') ...{
        'stock_quantity': _int(_stock.text),
        'prep_time_value': null,
        'prep_time_unit': '',
      } else ...{
        'stock_quantity': null,
        'prep_time_value': _int(_prep.text),
        'prep_time_unit': _unit,
      },
      'is_customizable': _custom,
      'is_available': _available,
    },
    4 => {'attributes': _attributes()},
    _ => const {},
  };

  String _snapshot(int step) => jsonEncode(_fields(step));
  bool get _dirty => _product != null && (_unconfirmed || [for (var s = 0; s <= 4; s++) s].any((s) => _saved[s] != _snapshot(s)));

  void _showStock(int? stock) {
    _stock.text = stock?.toString() ?? '';
    _stockSeen = stock;
  }

  /// [fields] as the server takes them: an unedited stock is left out; a sent one (also the null of made to order,
  /// which clears it) carries the figure that was on screen.
  Map<String, Object?> _toSend(Map<String, Object?> fields) {
    if (!fields.containsKey('stock_quantity')) return fields;
    if (_mode == 'ready_made' && fields['stock_quantity'] == _stockSeen) return {...fields}..remove('stock_quantity');
    return {...fields, 'expected_stock_quantity': _stockSeen};
  }

  /// The product as it is now, with its stock (and the mode that shows it) on screen; the rest typed stays.
  void _takeCurrent(Product current) {
    _product = current;
    _mode = current.mode;
    _showStock(current.stock);
  }

  /// Saves the fields of [step]; false if they were not saved, or are not known to be. Everything typed stays, except
  /// a stock figure that is no longer true: the current one takes its place, so it is not sent again unseen.
  Future<bool> _save(int step) async {
    final fields = _fields(step);
    if (fields.isEmpty) return true;
    if (_product == null && step != 0) return true;
    final sent = _snapshot(step);
    final body = _toSend(fields);
    setState(() {
      _busy = true;
      _error = null;
      _saveFailed = false;
    });
    try {
      if (_unconfirmed) {
        final current = await _api.product(_product!.id);
        if (!mounted) return false;
        // Saved since the screen was filled, perhaps by the unanswered save: show it and send nothing.
        if (current.updatedAt != _product!.updatedAt) {
          setState(() {
            _takeCurrent(current);
            _unconfirmed = false;
            _error = const ApiError('stock_maybe_saved');
          });
          return false;
        }
      }
      final product = _product == null ? await _api.createProduct(body) : await _api.saveProduct(_product!.id, body);
      if (!mounted) return true;
      setState(() {
        _product = product;
        // What was sent is what the field shows. The answer may already be lower (a delivery after the save).
        if (body.containsKey('stock_quantity')) _stockSeen = body['stock_quantity'] as int?;
        _unconfirmed = false;
        _saved[step] = sent;
        if (step == 0) _saved[0] = _snapshot(0);
      });
      return true;
    } on ApiError catch (e) {
      final noAnswer = isUncertain(e);
      if (noAnswer && body.containsKey('stock_quantity')) _unconfirmed = true;
      var said = e;
      Product? current;
      if (e.code == 'stock_changed') {
        // The figure that differs may be this person's own, from a save whose answer was lost.
        if (_unconfirmed) said = const ApiError('stock_maybe_saved');
        try {
          current = await _api.product(_product!.id);
        } on ApiError catch (unread) {
          said = unread; // the old figure stays, so the next try is refused too
        }
      }
      if (mounted) {
        setState(() {
          _error = said;
          _saveFailed = current == null;
          _noAnswer = noAnswer;
          if (current != null) {
            _takeCurrent(current);
            _unconfirmed = false;
          }
        });
      }
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _goTo(int step) async {
    if (_busy) return;
    // Unconfirmed: read before leaving, though the old number typed back makes the step look unchanged.
    if ((_unconfirmed || _saved[_step] != _snapshot(_step)) && !await _save(_step)) return;
    if (mounted) setState(() => _step = step);
  }

  Future<void> _next() async {
    if (_busy) return;
    if (_step == 0 && _specialty == null) {
      setState(() => _error = const ApiError('validation_error', fieldCodes: {'subcategory': ['required']}));
      return;
    }
    if (_step == 1 && !(_form.currentState?.validate() ?? true)) return;
    if (_step == 0 && _product != null && _specialty != _product!.subcategoryId) {
      final yes = await confirm(
        context,
        title: context.tr(T.prodChangeSubQ),
        text: context.tr(T.prodChangeSubText),
        action: context.tr(T.continueLabel),
        keep: context.tr(T.cancel),
        icon: Icons.swap_horiz,
        destructive: false,
      );
      if (!yes || !mounted) return;
    }
    if (await _save(_step) && mounted) setState(() => _step++);
  }

  Future<void> _askLeave() async {
    final choice = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        icon: const Icon(Icons.edit_note),
        title: Text(context.tr(T.leaveTitle)),
        content: Text(context.tr(T.leaveText)),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, 'keep'), child: Text(context.tr(T.leaveKeep))),
          TextButton(onPressed: () => Navigator.pop(context, 'discard'), child: Text(context.tr(T.leaveDiscard))),
          FilledButton(onPressed: () => Navigator.pop(context, 'save'), child: Text(context.tr(T.leaveSave))),
        ],
      ),
    );
    if (!mounted) return;
    if (choice == 'discard') Navigator.of(context).pop();
    if (choice == 'save') await _saveAndLeave();
  }

  Future<void> _saveAndLeave() async {
    if (_busy) return;
    if (await _save(_step) && mounted) closePage(context);
  }

  Future<void> _publish() async {
    if (_busy || _product == null) return;
    if (!await _save(_step) || !mounted) return;
    final yes = await confirm(
      context,
      title: context.tr(T.prodPublishQ),
      text: context.tr(T.prodPublishSub),
      action: context.tr(T.prodPublish),
      keep: context.tr(T.cancel),
      icon: Icons.public,
      destructive: false,
    );
    if (!yes || !mounted) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _api.productAction(_product!.id, 'publish');
      if (!mounted) return;
      await replacePage<void>(
        context,
        MaterialPageRoute(
          builder: (_) => ProductScreen(session: widget.session, id: _product!.id, notice: T.prodDonePublished),
        ),
      );
    } on ApiError catch (e) {
      if (mounted) {
        setState(() {
          _error = e;
          _busy = false;
        });
        await _refresh();
      }
    }
  }

  Future<void> _refresh() async {
    try {
      final p = await _api.product(_product!.id);
      if (mounted) setState(() => _product = p);
    } on ApiError {
      // keep what is on screen
    }
  }

  // --- pictures ---

  Future<void> _picture(Future<Product> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final p = await action();
      if (mounted) setState(() => _product = p);
    } on ApiError catch (e) {
      if (mounted) setState(() => _error = e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _addPicture() async {
    final image = await pickImage();
    if (image == null || !mounted || _product == null) return;
    await _picture(() => _api.addProductImage(_product!.id, image.bytes, image.name));
  }

  Future<void> _move(int index, int by) {
    final ids = [for (final i in _product!.images) i.id];
    ids.insert(index + by, ids.removeAt(index));
    return _picture(() => _api.reorderProductImages(_product!.id, ids));
  }

  // --- widgets ---

  Widget _specialtyStep() {
    final setup = _setup!;
    final language = context.appLanguage.code;
    if (setup.specialties.isEmpty) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          Notice(context.tr(T.prodNoSpecialty), tone: Tone.saffron),
          if (setup.reasons.contains('selling_restricted')) Notice.error(context.tr(T.sellingRestricted)),
        ],
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(context.tr(T.prodChooseSpecialty), style: Theme.of(context).textTheme.titleMedium),
        RadioGroup<int>(
          groupValue: _specialty,
          onChanged: (v) => setState(() => _specialty = v),
          child: Column(
            children: [
              for (final s in setup.specialties)
                RadioListTile<int>(contentPadding: EdgeInsets.zero, value: s.id, title: Text(s.label(language))),
            ],
          ),
        ),
        if (fieldError(context, _error, 'subcategory') != null) Notice.error(fieldError(context, _error, 'subcategory')!),
      ],
    );
  }

  Widget _detailsStep() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    spacing: 12,
    children: [
      AppField(
        label: context.tr(T.prodTitle),
        controller: _title,
        validator: (v) => validateRequired(context, v),
        errorText: fieldError(context, _error, 'title'),
      ),
      AppField(
        label: context.tr(T.prodDescription),
        controller: _description,
        maxLines: 6,
        validator: (v) => validateRequired(context, v),
        errorText: fieldError(context, _error, 'description'),
      ),
    ],
  );

  Widget _imagesStep() {
    final p = _product;
    if (p == null) return const SizedBox.shrink();
    final max = _setup!.maxImages;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        Text(context.tr(T.prodPicturesHelp, max)),
        for (var i = 0; i < p.images.length; i++)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(10),
              child: Row(
                spacing: 10,
                children: [
                  PrivateImage(p.images[i].url, api: _api, size: 72),
                  Expanded(
                    child: Wrap(
                      spacing: 6,
                      runSpacing: 6,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        if (p.images[i].isCover)
                          Tag(context.tr(T.prodCover), tone: Tone.success, icon: Icons.star)
                        else
                          TextButton(
                            onPressed: _busy ? null : () => _picture(() => _api.setProductCover(p.id, p.images[i].id)),
                            child: Text(context.tr(T.prodSetCover)),
                          ),
                      ],
                    ),
                  ),
                  Column(
                    children: [
                      IconButton(
                        tooltip: context.tr(T.moveUp),
                        onPressed: _busy || i == 0 ? null : () => _move(i, -1),
                        icon: const Icon(Icons.arrow_upward),
                      ),
                      IconButton(
                        tooltip: context.tr(T.moveDown),
                        onPressed: _busy || i == p.images.length - 1 ? null : () => _move(i, 1),
                        icon: const Icon(Icons.arrow_downward),
                      ),
                    ],
                  ),
                  IconButton(
                    tooltip: context.tr(T.removeImage),
                    onPressed: _busy ? null : () => _picture(() => _api.deleteProductImage(p.id, p.images[i].id)),
                    icon: const Icon(Icons.delete_outline),
                  ),
                ],
              ),
            ),
          ),
        OutlinedButton.icon(
          onPressed: _busy || p.images.length >= max ? null : _addPicture,
          icon: const Icon(Icons.add_photo_alternate_outlined),
          label: Text(context.tr(T.prodAddPicture)),
        ),
        if (fieldError(context, _error, 'image') != null) Notice.error(fieldError(context, _error, 'image')!),
      ],
    );
  }

  Widget _pricingStep() => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    spacing: 12,
    children: [
      AppField(
        label: context.tr(T.prodPrice),
        controller: _price,
        latin: true,
        keyboard: TextInputType.number,
        errorText: fieldError(context, _error, 'price_iqd'),
      ),
      AppField(
        label: context.tr(T.prodDiscount),
        controller: _discount,
        latin: true,
        keyboard: TextInputType.number,
        errorText: fieldError(context, _error, 'discount_price_iqd'),
      ),
      Text(context.tr(T.prodMode), style: Theme.of(context).textTheme.labelLarge),
      Wrap(
        spacing: 8,
        children: [
          for (final (code, label) in [('ready_made', T.prodReadyMade), ('made_to_order', T.prodMadeToOrder)])
            ChoiceChip(
              label: Text(context.tr(label)),
              selected: _mode == code,
              onSelected: (_) => setState(() => _mode = code),
            ),
        ],
      ),
      if (_mode == 'ready_made')
        AppField(
          label: context.tr(T.prodStock),
          helper: (_product?.reserved ?? 0) > 0 ? context.tr(T.stockReserved, _product!.reserved) : null,
          controller: _stock,
          latin: true,
          keyboard: TextInputType.number,
          errorText: fieldError(context, _error, 'stock_quantity'),
        )
      else ...[
        AppField(
          label: context.tr(T.prodPrep),
          controller: _prep,
          latin: true,
          keyboard: TextInputType.number,
          errorText: fieldError(context, _error, 'prep_time_value'),
        ),
        Wrap(
          spacing: 8,
          children: [
            for (final (code, label) in [('hours', T.prodHours), ('days', T.prodDays)])
              ChoiceChip(
                label: Text(context.tr(label)),
                selected: _unit == code,
                onSelected: (_) => setState(() => _unit = code),
              ),
          ],
        ),
      ],
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(context.tr(T.prodCustomizable)),
        value: _custom,
        onChanged: (v) => setState(() => _custom = v),
      ),
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(context.tr(T.prodAvailableNow)),
        subtitle: Text(context.tr(T.prodAvailableHelp)),
        value: _available,
        onChanged: (v) => setState(() => _available = v),
      ),
    ],
  );

  /// One input per field of the server's schema; nothing here knows a category.
  Widget _attributesStep() {
    final language = context.appLanguage.code;
    final schema = _schema;
    if (schema.isEmpty) return Text(context.tr(T.prodDetails));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        for (final f in schema) _attributeField(f, language),
      ],
    );
  }

  Widget _attributeField(AttrField f, String language) {
    final label = f.label(language) + (f.required ? ' *' : '');
    final help = [
      if (f.helpText(language).isNotEmpty) f.helpText(language),
      if (f.unit.isNotEmpty) context.tr(T.prodMeasureUnit, f.unit),
    ].join(' · ');
    final problem = fieldError(context, _error, 'attributes.${f.key}');
    switch (f.type) {
      case 'boolean':
        return SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(label),
          subtitle: help.isEmpty ? null : Text(help),
          value: _values[f.key] == true,
          onChanged: (v) => setState(() => _values[f.key] = v),
        );
      case 'single':
        return DropdownButtonFormField<String?>(
          key: ValueKey('${f.key} ${_values[f.key]}'),
          initialValue: _values[f.key] as String?,
          isExpanded: true,
          decoration: InputDecoration(labelText: label, helperText: help.isEmpty ? null : help, errorText: problem),
          items: [
            const DropdownMenuItem<String?>(value: null, child: Text('—')),
            for (final o in f.options) DropdownMenuItem<String?>(value: o.key, child: Text(f.optionLabel(o.key, language))),
          ],
          onChanged: (v) => setState(() => v == null ? _values.remove(f.key) : _values[f.key] = v),
        );
      case 'multiple':
        final chosen = List<String>.from((_values[f.key] as List<dynamic>?) ?? const []);
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: Theme.of(context).textTheme.labelLarge),
            Wrap(
              spacing: 8,
              runSpacing: 4,
              children: [
                for (final o in f.options)
                  FilterChip(
                    label: Text(f.optionLabel(o.key, language)),
                    selected: chosen.contains(o.key),
                    onSelected: (on) => setState(() {
                      on ? chosen.add(o.key) : chosen.remove(o.key);
                      chosen.isEmpty ? _values.remove(f.key) : _values[f.key] = chosen;
                    }),
                  ),
              ],
            ),
            if (problem != null) Text(problem, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
        );
      default:
        final numeric = f.type == 'number' || f.type == 'measurement';
        return AppField(
          label: label,
          controller: _ctl(f.key),
          helper: help.isEmpty ? null : help,
          latin: numeric,
          keyboard: numeric ? const TextInputType.numberWithOptions(decimal: true) : null,
          maxLines: f.type == 'long_text' ? 4 : 1,
          errorText: problem,
        );
    }
  }

  Widget _previewStep() {
    final p = _product;
    final styles = Theme.of(context).textTheme;
    if (p == null) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        if (p.issues.isNotEmpty)
          Notice(
            '${context.tr(T.prodIssues)}\n${p.issues.keys.map((f) => '• ${issueLabel(context, f, p.schema)}').join('\n')}',
            tone: Tone.saffron,
          ),
        Text(context.tr(T.prodPreviewNote), style: styles.bodySmall),
        if (p.preview != null)
          ProductView(product: p.preview!, imageBuilder: (url, size) => PrivateImage(url, api: _api, size: size)),
        FilledButton.icon(
          onPressed: _busy ? null : _publish,
          icon: const Icon(Icons.public),
          label: Text(context.tr(p.status == 'hidden' ? T.prodRepublish : T.prodPublish)),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final last = _step == _steps.length - 1;
    final setup = _setup;
    return PopScope(
      canPop: false, // typing does not rebuild this widget, so the route is always held and asked here
      onPopInvokedWithResult: (didPop, _) {
        if (didPop) return;
        _dirty ? _askLeave() : Navigator.of(context).pop();
      },
      child: Scaffold(
        appBar: AppBar(title: Text(context.tr(widget.productId == null ? T.addProduct : T.prodEdit2))),
        body: SafeArea(
          top: false,
          child: _loadError != null
              ? PageBody(children: [ErrorState(_loadError!, onRetry: _load)])
              : setup == null
              ? const PageBody(children: [Skeleton()])
              : PageBody(
                  maxWidth: 620,
                  children: [
                    Text(
                      '${context.tr(T.stepOf, '${_step + 1} / ${_steps.length}')} · ${context.tr(_steps[_step])}',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    LinearProgressIndicator(value: (_step + 1) / _steps.length),
                    if (_saveFailed) Notice.error(context.tr(_noAnswer ? T.saveUnconfirmed : T.saveFailedKeep)),
                    if (_error != null && _error!.fieldCodes.isEmpty) Notice.error(errorText(context, _error!)),
                    if (_error != null && _error!.fieldCodes.isNotEmpty && !_saveFailed) Notice.error(errorText(context, _error!)),
                    if (_error != null && _saveFailed && _error!.fieldCodes.isNotEmpty) Notice.error(errorText(context, _error!)),
                    Form(
                      key: _form,
                      child: switch (_step) {
                        0 => _specialtyStep(),
                        1 => _detailsStep(),
                        2 => _imagesStep(),
                        3 => _pricingStep(),
                        4 => _attributesStep(),
                        _ => _previewStep(),
                      },
                    ),
                    Row(
                      spacing: 12,
                      children: [
                        if (_step > 0)
                          Expanded(
                            child: OutlinedButton(
                              onPressed: _busy ? null : () => _goTo(_step - 1),
                              child: Text(context.tr(T.back)),
                            ),
                          ),
                        if (!last)
                          Expanded(
                            child: BusyButton(
                              label: context.tr(T.continueLabel),
                              busy: _busy,
                              onPressed: setup.specialties.isEmpty && _step == 0 ? null : _next,
                            ),
                          ),
                      ],
                    ),
                    if (_product != null)
                      TextButton(onPressed: _busy ? null : _saveAndLeave, child: Text(context.tr(T.saveDraft))),
                  ],
                ),
        ),
      ),
    );
  }
}
