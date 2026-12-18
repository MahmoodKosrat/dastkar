/// The customer marketplace: home sections, product discovery, product cards, hearts and the
/// Favorites screen. Guests and Customers see the same screens; only saving needs an account.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'cart.dart';
import 'entry.dart' show LoginScreen, RegisterScreen;
import 'product_public.dart';
import 'ratings.dart';
import 'shop.dart';

const _pageSize = 20;

void openProduct(BuildContext context, Session session, int id) => Navigator.of(context).push<void>(
  MaterialPageRoute(builder: (_) => PublicProductScreen(session: session, id: id)),
);

void openShop(BuildContext context, Session session, String slug) =>
    Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => ShopScreen(session: session, slug: slug)));

void openProducts(BuildContext context, Session session, {int? category, bool focusSearch = false}) =>
    Navigator.of(context).push<void>(
      MaterialPageRoute(builder: (_) => ProductsScreen(session: session, category: category, focusSearch: focusSearch)),
    );

/// Favorites need an account. Guests get a friendly prompt.
void openFavorites(BuildContext context, Session session) {
  if (session.user == null) {
    unawaited(signInPrompt(context, session));
    return;
  }
  Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => FavoritesScreen(session: session)));
}

/// Guests are invited to sign in; the words say what for (favorites unless told otherwise).
Future<void> signInPrompt(BuildContext context, Session session, {T title = T.favSignInTitle, T text = T.favSignInText}) => showDialog<void>(
  context: context,
  builder: (dialog) => AlertDialog(
    title: Text(context.tr(title)),
    content: Text(context.tr(text)),
    actions: [
      TextButton(onPressed: () => Navigator.of(dialog).pop(), child: Text(context.tr(T.cancel))),
      OutlinedButton(
        onPressed: () {
          Navigator.of(dialog).pop();
          Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => RegisterScreen(session: session)));
        },
        child: Text(context.tr(T.createAccount)),
      ),
      FilledButton(
        onPressed: () {
          Navigator.of(dialog).pop();
          Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => LoginScreen(session: session)));
        },
        child: Text(context.tr(T.signIn)),
      ),
    ],
  ),
);

// --- The heart --------------------------------------------------------------------------------

/// Saves a product (give [productId]) or a shop (give [shopSlug]). Every heart for the same
/// item shows the same state because they all read the session's store.
class FavoriteButton extends StatelessWidget {
  const FavoriteButton({super.key, required this.session, this.productId, this.shopSlug})
    : assert((productId == null) != (shopSlug == null));

  final Session session;
  final int? productId;
  final String? shopSlug;

  @override
  Widget build(BuildContext context) {
    // Administrative accounts cannot save favorites, so they get no heart.
    if (session.user?.isAdmin ?? false) return const SizedBox.shrink();
    if (session.user != null) session.favorites.ensureLoaded();
    return ListenableBuilder(
      listenable: session.favorites,
      builder: (context, _) {
        final saved = productId != null ? session.favorites.hasProduct(productId!) : session.favorites.hasShop(shopSlug!);
        return IconButton(
          tooltip: context.tr(T.favSave),
          isSelected: saved,
          icon: const Icon(Icons.favorite_border),
          selectedIcon: const Icon(Icons.favorite, color: Palette.primary),
          onPressed: () async {
            if (session.user == null) {
              await signInPrompt(context, session);
              return;
            }
            final messenger = ScaffoldMessenger.of(context);
            final message = context.tr(T.favFailed);
            final failure = productId != null
                ? await session.favorites.setProduct(productId!, !saved)
                : await session.favorites.setShop(shopSlug!, !saved);
            if (failure != null) messenger.showSnackBar(SnackBar(content: Text(message)));
          },
        );
      },
    );
  }
}

// --- Cards ----------------------------------------------------------------------------------------

class ProductCard extends StatelessWidget {
  const ProductCard({super.key, required this.session, required this.row});

  final Session session;
  final ProductRow row;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => openProduct(context, session, row.id),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Stack(
              children: [
                PublicImage(row.cover, height: 130, width: double.infinity, icon: Icons.image_outlined, round: 0),
                PositionedDirectional(
                  top: 2,
                  end: 2,
                  child: DecoratedBox(
                    decoration: const BoxDecoration(color: Colors.white70, shape: BoxShape.circle),
                    child: FavoriteButton(session: session, productId: row.id),
                  ),
                ),
              ],
            ),
            Padding(
              padding: const EdgeInsets.all(10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 4,
                children: [
                  Text(row.title, maxLines: 2, overflow: TextOverflow.ellipsis),
                  PriceText(price: row.price, effective: row.effective),
                  RatingLine(row.rating),
                  if (row.shopName != null)
                    Text(row.shopName!, maxLines: 1, overflow: TextOverflow.ellipsis, style: styles.bodySmall),
                  if (!row.available)
                    Text(context.tr(T.prodUnavailable), style: styles.bodySmall)
                  else if (!row.inStock)
                    Text(context.tr(T.prodOutOfStock), style: styles.bodySmall)
                  else if (row.shopState != null && row.shopState != 'open')
                    Text(context.tr(stateLabel(row.shopState!)), style: styles.bodySmall),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Cards laid out in as many columns as the width allows.
class ProductGrid extends StatelessWidget {
  const ProductGrid({super.key, required this.session, required this.rows});

  final Session session;
  final List<ProductRow> rows;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final columns = (box.maxWidth / 190).floor().clamp(2, 5);
      final width = (box.maxWidth - 10 * (columns - 1)) / columns;
      return Wrap(
        spacing: 10,
        runSpacing: 10,
        children: [for (final row in rows) SizedBox(width: width, child: ProductCard(session: session, row: row))],
      );
    },
  );
}

// --- Home sections ---------------------------------------------------------------------------------

/// What guests and Customers see on their home: search, categories, latest products, shops.
class MarketplaceSection extends StatelessWidget {
  const MarketplaceSection({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    final styles = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        InkWell(
          onTap: () => openProducts(context, session, focusSearch: true),
          borderRadius: BorderRadius.circular(12),
          child: InputDecorator(
            decoration: const InputDecoration(prefixIcon: Icon(Icons.search)),
            child: Text(context.tr(T.marketSearchHint), style: styles.bodyMedium),
          ),
        ),
        CategoryGrid(
          api: session.api,
          heading: context.tr(T.categories),
          onTap: (c) => openProducts(context, session, category: c.id),
        ),
        InfoCard(
          icon: Icons.storefront_outlined,
          title: context.tr(T.shopDirectory),
          text: context.tr(T.shopDirectorySub),
          onTap: () => Navigator.of(context).push<void>(
            MaterialPageRoute(builder: (_) => ShopDirectoryScreen(session: session)),
          ),
        ),
        Loader<(Paged<ProductRow>, Paged<ShopRow>)>(
          key: ValueKey('market $language ${session.user?.id}'),
          session: session,
          load: () async {
            final products = await session.api.products(ProductFilters(), language, pageSize: 8);
            final shops = await session.api.shops();
            return (products, shops);
          },
          builder: (context, data, _) {
            final (products, shops) = data;
            if (products.results.isEmpty && shops.results.isEmpty) {
              return MessageState(
                icon: Icons.storefront_outlined,
                title: context.tr(T.marketEmptyTitle),
                text: context.tr(T.marketEmptyText),
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 14,
              children: [
                if (products.results.isNotEmpty) ...[
                  _Heading(context.tr(T.marketLatest), () => openProducts(context, session)),
                  SizedBox(
                    height: 330, // room for the rating line of each card
                    child: ListView(
                      scrollDirection: Axis.horizontal,
                      children: [
                        for (final row in products.results)
                          Padding(
                            padding: const EdgeInsetsDirectional.only(end: 10),
                            child: SizedBox(width: 170, child: ProductCard(session: session, row: row)),
                          ),
                      ],
                    ),
                  ),
                ],
                if (shops.results.isNotEmpty) ...[
                  _Heading(
                    context.tr(T.marketShopsTitle),
                    () => Navigator.of(context).push<void>(
                      MaterialPageRoute(builder: (_) => ShopDirectoryScreen(session: session)),
                    ),
                  ),
                  for (final shop in shops.results.take(5)) ShopTile(session: session, row: shop),
                ],
              ],
            );
          },
        ),
      ],
    );
  }
}

class _Heading extends StatelessWidget {
  const _Heading(this.title, this.onAll);

  final String title;
  final VoidCallback onAll;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Expanded(child: Text(title, style: Theme.of(context).textTheme.titleMedium)),
      TextButton(onPressed: onAll, child: Text(context.tr(T.marketSeeAll))),
    ],
  );
}

/// One shop in a list, with its heart.
class ShopTile extends StatelessWidget {
  const ShopTile({super.key, required this.session, required this.row});

  final Session session;
  final ShopRow row;

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    final where = [row.district, row.city].where((s) => s.isNotEmpty).join(' · ');
    final specialties = row.specialties.map((s) => s[language]?.isNotEmpty == true ? s[language]! : s['en']!).join(', ');
    return Card(
      clipBehavior: Clip.antiAlias,
      child: ListTile(
        onTap: () => openShop(context, session, row.slug),
        leading: PublicImage(row.logo, width: 48, height: 48, icon: Icons.storefront_outlined),
        title: Text(row.name),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 4,
          children: [
            Text([where, specialties].where((s) => s.isNotEmpty).join('\n')),
            if (row.state != 'open') Tag(context.tr(stateLabel(row.state)), tone: stateTone(row.state)),
          ],
        ),
        trailing: FavoriteButton(session: session, shopSlug: row.slug),
      ),
    );
  }
}

// --- Product discovery -----------------------------------------------------------------------------

class ProductsScreen extends StatefulWidget {
  const ProductsScreen({super.key, required this.session, this.category, this.focusSearch = false});

  final Session session;
  final int? category;
  final bool focusSearch;

  @override
  State<ProductsScreen> createState() => _ProductsScreenState();
}

class _ProductsScreenState extends State<ProductsScreen> {
  final _search = TextEditingController();
  late final ProductFilters _filters = ProductFilters(category: widget.category);
  Timer? _debounce;
  List<ProductRow> _rows = [];
  int _page = 1;
  bool _more = false;
  bool _loading = true;
  bool _loadingMore = false;
  ApiError? _error;
  int _token = 0; // only the newest request may change the screen
  List<CategoryTree>? _tree;
  String? _language;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final language = context.appLanguage.code;
    if (language != _language) {
      _language = language;
      unawaited(_loadTree(language));
      unawaited(_reload());
    }
  }

  Future<void> _loadTree(String language) async {
    try {
      final tree = await widget.session.api.catalogTree(language);
      if (mounted && language == _language) setState(() => _tree = tree);
    } on ApiError {
      // Browsing by category is optional; search and filters still work.
    }
  }

  Future<void> _reload() async {
    final token = ++_token;
    setState(() {
      _loading = true;
      _loadingMore = false;
      _error = null;
    });
    try {
      final data = await widget.session.api.products(_filters, _language!, pageSize: _pageSize);
      if (!mounted || token != _token) return;
      setState(() {
        _rows = data.results;
        _more = data.hasNext;
        _page = 1;
        _loading = false;
      });
    } on ApiError catch (error) {
      if (!mounted || token != _token) return;
      setState(() {
        _error = error;
        _rows = [];
        _loading = false;
      });
    }
  }

  Future<void> _loadMore() async {
    final token = _token;
    setState(() {
      _loadingMore = true;
      _error = null;
    });
    try {
      final data = await widget.session.api.products(_filters, _language!, page: _page + 1, pageSize: _pageSize);
      if (!mounted || token != _token) return;
      setState(() {
        final seen = _rows.map((r) => r.id).toSet();
        _rows = [..._rows, ...data.results.where((r) => !seen.contains(r.id))];
        _more = data.hasNext;
        _page++;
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

  void _typed(String text) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      if (!mounted || text.trim() == _filters.search) return;
      _filters.search = text.trim();
      unawaited(_reload());
    });
  }

  void _chooseCategory(int? category, [int? subcategory]) {
    _filters
      ..category = category
      ..subcategory = subcategory
      ..attributes.clear(); // category-specific filters belong to one category
    unawaited(_reload());
  }

  Future<void> _openFilters() async {
    final chosen = await showModalBottomSheet<ProductFilters>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _FilterSheet(session: widget.session, start: _filters.copy(), language: _language!),
    );
    if (chosen == null || !mounted) return;
    _filters
      ..minPrice = chosen.minPrice
      ..maxPrice = chosen.maxPrice
      ..city = chosen.city
      ..mode = chosen.mode
      ..customizable = chosen.customizable
      ..available = chosen.available
      ..minRating = chosen.minRating
      ..attributes = chosen.attributes;
    unawaited(_reload());
  }

  void _clearAll() {
    _search.clear();
    _filters
      ..search = ''
      ..category = null
      ..subcategory = null
      ..minPrice = ''
      ..maxPrice = ''
      ..city = ''
      ..mode = null
      ..customizable = false
      ..available = false
      ..sort = 'newest'
      ..minRating = 0
      ..attributes.clear();
    unawaited(_reload());
  }

  @override
  Widget build(BuildContext context) {
    final tree = _tree ?? const <CategoryTree>[];
    final selected = tree.where((c) => c.id == _filters.category).firstOrNull;
    return Scaffold(
      appBar: AppBar(
        title: Text(context.tr(T.marketLatest)),
        actions: [
          CartButton(session: widget.session),
          if (!(widget.session.user?.isAdmin ?? false))
            IconButton(
              tooltip: context.tr(T.favTitle),
              icon: const Icon(Icons.favorite_border),
              onPressed: () => openFavorites(context, widget.session),
            ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 960,
          children: [
            TextField(
              controller: _search,
              autofocus: widget.focusSearch,
              onChanged: _typed,
              decoration: InputDecoration(prefixIcon: const Icon(Icons.search), hintText: context.tr(T.marketSearchHint)),
            ),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                OutlinedButton.icon(
                  onPressed: _openFilters,
                  icon: const Icon(Icons.tune),
                  label: Text(
                    _filters.applied == 0 ? context.tr(T.filters) : '${context.tr(T.filters)} (${_filters.applied})',
                  ),
                ),
                for (final (key, label) in [
                  ('newest', T.sortNewest),
                  ('price_asc', T.sortPriceAsc),
                  ('price_desc', T.sortPriceDesc),
                  ('rating', T.sortRating),
                ])
                  ChoiceChip(
                    label: Text(context.tr(label)),
                    selected: _filters.sort == key,
                    onSelected: (_) {
                      _filters.sort = key;
                      unawaited(_reload());
                    },
                  ),
                if (!_filters.isEmpty) TextButton(onPressed: _clearAll, child: Text(context.tr(T.filtersClearAll))),
              ],
            ),
            if (tree.isNotEmpty)
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  ChoiceChip(
                    label: Text(context.tr(T.allCategories)),
                    selected: _filters.category == null,
                    onSelected: (_) => _chooseCategory(null),
                  ),
                  for (final c in tree)
                    ChoiceChip(
                      label: Text(c.name),
                      selected: _filters.category == c.id,
                      onSelected: (_) => _chooseCategory(c.id),
                    ),
                ],
              ),
            if (selected != null && selected.children.isNotEmpty)
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  ChoiceChip(
                    label: Text(context.tr(T.all)),
                    selected: _filters.subcategory == null,
                    onSelected: (_) => _chooseCategory(selected.id),
                  ),
                  for (final s in selected.children)
                    ChoiceChip(
                      label: Text(s.name),
                      selected: _filters.subcategory == s.id,
                      onSelected: (_) => _chooseCategory(selected.id, s.id),
                    ),
                ],
              ),
            if (_filters.applied > 0) _AppliedChips(filters: _filters, onChanged: () => unawaited(_reload())),
            if (_loading)
              const Skeleton()
            else if (_error != null && _rows.isEmpty)
              ErrorState(_error!, onRetry: _reload)
            else if (_rows.isEmpty)
              MessageState(
                icon: Icons.search_off,
                title: context.tr(_filters.isEmpty ? T.marketEmptyTitle : T.marketNoResults),
                text: context.tr(_filters.isEmpty ? T.marketEmptyText : T.marketNoResultsText),
                action: _filters.isEmpty ? null : context.tr(T.filtersClearAll),
                onAction: _clearAll,
              )
            else ...[
              ProductGrid(session: widget.session, rows: _rows),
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
      ),
    );
  }
}

/// One removable chip per chosen filter.
class _AppliedChips extends StatelessWidget {
  const _AppliedChips({required this.filters, required this.onChanged});

  final ProductFilters filters;
  final VoidCallback onChanged;

  @override
  Widget build(BuildContext context) {
    Widget chip(String label, VoidCallback clear) => InputChip(
      label: Text(label),
      onDeleted: () {
        clear();
        onChanged();
      },
    );
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        if (filters.minPrice.isNotEmpty || filters.maxPrice.isNotEmpty)
          chip(
            '${filters.minPrice.isEmpty ? '' : '${context.tr(T.rangeMin)} ${ltr(filters.minPrice)} '}'
            '${filters.maxPrice.isEmpty ? '' : '${context.tr(T.rangeMax)} ${ltr(filters.maxPrice)}'}',
            () {
              filters.minPrice = '';
              filters.maxPrice = '';
            },
          ),
        if (filters.city.isNotEmpty) chip(filters.city, () => filters.city = ''),
        if (filters.mode != null)
          chip(context.tr(filters.mode == 'ready_made' ? T.modeReady : T.modeOrder), () => filters.mode = null),
        if (filters.customizable) chip(context.tr(T.filterCustom), () => filters.customizable = false),
        if (filters.available) chip(context.tr(T.filterAvailable), () => filters.available = false),
        if (filters.minRating > 0)
          chip(context.tr(T.filterRatingUp, filters.minRating), () => filters.minRating = 0),
        if (filters.attributes.isNotEmpty)
          chip('${context.tr(T.filters)} (${filters.attributes.length})', () => filters.attributes.clear()),
      ],
    );
  }
}

/// The filter sheet: fixed controls, then the controls the server describes for this category.
class _FilterSheet extends StatefulWidget {
  const _FilterSheet({required this.session, required this.start, required this.language});

  final Session session;
  final ProductFilters start;
  final String language;

  @override
  State<_FilterSheet> createState() => _FilterSheetState();
}

class _FilterSheetState extends State<_FilterSheet> {
  late final ProductFilters f = widget.start;
  late final _min = TextEditingController(text: f.minPrice);
  late final _max = TextEditingController(text: f.maxPrice);
  late final _city = TextEditingController(text: f.city);
  Future<List<FilterDef>>? _defs;

  @override
  void initState() {
    super.initState();
    if (f.category != null || f.subcategory != null) {
      _defs = widget.session.api.productFilters(f.category, f.subcategory, widget.language);
    }
  }

  @override
  void dispose() {
    _min.dispose();
    _max.dispose();
    _city.dispose();
    super.dispose();
  }

  void _apply() {
    f
      ..minPrice = _min.text.trim()
      ..maxPrice = _max.text.trim()
      ..city = _city.text.trim();
    Navigator.of(context).pop(f);
  }

  void _clear() {
    f
      ..minPrice = ''
      ..maxPrice = ''
      ..city = ''
      ..mode = null
      ..customizable = false
      ..available = false
      ..minRating = 0
      ..attributes.clear();
    Navigator.of(context).pop(f);
  }

  Widget _range(FilterDef d) {
    final parts = (f.attributes[d.id] ?? '~').split('~');
    final low = TextEditingController(text: parts.first);
    final high = TextEditingController(text: parts.length > 1 ? parts[1] : '');
    void commit() {
      final a = low.text.trim(), b = high.text.trim();
      if (a.isEmpty && b.isEmpty) {
        f.attributes.remove(d.id);
      } else {
        f.attributes[d.id] = '$a~$b';
      }
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(d.unit.isEmpty ? d.label : '${d.label} (${d.unit})'),
        Row(
          spacing: 10,
          children: [
            Expanded(
              child: TextField(
                controller: low,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(labelText: context.tr(T.rangeMin)),
                onChanged: (_) => commit(),
              ),
            ),
            Expanded(
              child: TextField(
                controller: high,
                keyboardType: TextInputType.number,
                decoration: InputDecoration(labelText: context.tr(T.rangeMax)),
                onChanged: (_) => commit(),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _control(FilterDef d) => switch (d.type) {
    'boolean' => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(d.label),
        Wrap(
          spacing: 8,
          children: [
            for (final (value, label) in [(null, T.all), ('true', T.yes), ('false', T.no)])
              ChoiceChip(
                label: Text(context.tr(label)),
                selected: f.attributes[d.id] == value,
                onSelected: (_) => setState(() {
                  if (value == null) {
                    f.attributes.remove(d.id);
                  } else {
                    f.attributes[d.id] = value;
                  }
                }),
              ),
          ],
        ),
      ],
    ),
    'single' || 'multiple' => Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(d.label),
        Wrap(
          spacing: 8,
          children: [
            for (final o in d.options)
              FilterChip(
                label: Text(o.label),
                selected: (f.attributes[d.id] ?? '').split(',').contains('${o.id}'),
                onSelected: (on) => setState(() {
                  final ids = (f.attributes[d.id] ?? '').split(',').where((s) => s.isNotEmpty).toSet();
                  if (on) {
                    ids.add('${o.id}');
                  } else {
                    ids.remove('${o.id}');
                  }
                  if (ids.isEmpty) {
                    f.attributes.remove(d.id);
                  } else {
                    f.attributes[d.id] = ids.join(',');
                  }
                }),
              ),
          ],
        ),
      ],
    ),
    _ => _range(d),
  };

  @override
  Widget build(BuildContext context) => Padding(
    padding: EdgeInsets.only(bottom: MediaQuery.of(context).viewInsets.bottom),
    child: SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 14,
        children: [
          Text(context.tr(T.filters), style: Theme.of(context).textTheme.titleLarge),
          Row(
            spacing: 10,
            children: [
              Expanded(
                child: TextField(
                  controller: _min,
                  keyboardType: TextInputType.number,
                  decoration: InputDecoration(labelText: context.tr(T.priceMin)),
                ),
              ),
              Expanded(
                child: TextField(
                  controller: _max,
                  keyboardType: TextInputType.number,
                  decoration: InputDecoration(labelText: context.tr(T.priceMax)),
                ),
              ),
            ],
          ),
          TextField(controller: _city, decoration: InputDecoration(labelText: context.tr(T.cityFilter))),
          Wrap(
            spacing: 8,
            children: [
              for (final (value, label) in [(null, T.all), ('ready_made', T.modeReady), ('made_to_order', T.modeOrder)])
                ChoiceChip(
                  label: Text(context.tr(label)),
                  selected: f.mode == value,
                  onSelected: (_) => setState(() => f.mode = value),
                ),
            ],
          ),
          SwitchListTile(
            title: Text(context.tr(T.filterCustom)),
            value: f.customizable,
            onChanged: (v) => setState(() => f.customizable = v),
          ),
          SwitchListTile(
            title: Text(context.tr(T.filterAvailable)),
            value: f.available,
            onChanged: (v) => setState(() => f.available = v),
          ),
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 6,
            children: [
              Text(context.tr(T.filterMinRating)),
              Wrap(
                spacing: 8,
                children: [
                  ChoiceChip(
                    label: Text(context.tr(T.all)),
                    selected: f.minRating == 0,
                    onSelected: (_) => setState(() => f.minRating = 0),
                  ),
                  for (final n in [2, 3, 4, 5])
                    ChoiceChip(
                      avatar: const Icon(Icons.star, size: 16, color: Palette.saffron),
                      label: Text(context.tr(T.filterRatingUp, n)),
                      selected: f.minRating == n,
                      onSelected: (_) => setState(() => f.minRating = n),
                    ),
                ],
              ),
            ],
          ),
          if (_defs != null)
            FutureBuilder<List<FilterDef>>(
              future: _defs,
              builder: (context, snapshot) => Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 12,
                children: [for (final d in snapshot.data ?? const <FilterDef>[]) _control(d)],
              ),
            ),
          Row(
            spacing: 10,
            children: [
              Expanded(child: OutlinedButton(onPressed: _clear, child: Text(context.tr(T.filtersClearAll)))),
              Expanded(child: FilledButton(onPressed: _apply, child: Text(context.tr(T.filtersShow)))),
            ],
          ),
        ],
      ),
    ),
  );
}

// --- Favorites -----------------------------------------------------------------------------------------

class FavoritesScreen extends StatelessWidget {
  const FavoritesScreen({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) => DefaultTabController(
    length: 2,
    child: Scaffold(
      appBar: AppBar(
        title: Text(context.tr(T.favTitle)),
        bottom: TabBar(tabs: [Tab(text: context.tr(T.favProducts)), Tab(text: context.tr(T.favShops))]),
      ),
      body: SafeArea(
        top: false,
        child: TabBarView(children: [_SavedProducts(session: session), _SavedShops(session: session)]),
      ),
    ),
  );
}

/// Pages of saved items. An item whose heart was turned off disappears at once; a retained
/// one (its target is no longer public) stays, without details, until the person removes it.
class _SavedList<S extends Object> extends StatefulWidget {
  const _SavedList({
    required this.session,
    required this.load,
    required this.keep,
    required this.learn,
    required this.item,
    required this.emptyTitle,
    required this.emptyIcon,
  });

  final Session session;
  final Future<Paged<S>> Function(int page) load;
  final bool Function(S saved) keep;
  final void Function(List<S> loaded) learn;
  final Widget Function(BuildContext context, S saved, VoidCallback removed) item;
  final T emptyTitle;
  final IconData emptyIcon;

  @override
  State<_SavedList<S>> createState() => _SavedListState<S>();
}

class _SavedListState<S extends Object> extends State<_SavedList<S>> {
  final _items = <S>[];
  final _gone = <S>{};
  bool _more = false;
  int _page = 0;
  bool _loading = true;
  ApiError? _error;

  @override
  void initState() {
    super.initState();
    widget.session.favorites.ensureLoaded(); // the hearts decide what stays listed
    unawaited(_next());
  }

  Future<void> _next() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final epoch = widget.session.favorites.epoch;
    try {
      final data = await widget.load(_page + 1);
      if (!mounted || epoch != widget.session.favorites.epoch) return; // a page for a previous account
      widget.learn(data.results);
      setState(() {
        _items.addAll(data.results);
        _more = data.hasNext;
        _page++;
        _loading = false;
      });
    } on ApiError catch (error) {
      if (!mounted) return;
      setState(() {
        _error = error;
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.session.favorites,
    builder: (context, _) {
      final shown = [
        for (final s in _items)
          if (!_gone.contains(s) && widget.keep(s)) s,
      ];
      return PageBody(
        maxWidth: 760,
        children: [
          for (final s in shown) widget.item(context, s, () => setState(() => _gone.add(s))),
          if (_loading && _items.isEmpty) const Skeleton(),
          if (_error != null) ErrorState(_error!, onRetry: _next),
          if (!_loading && _error == null && shown.isEmpty && !_more)
            MessageState(icon: widget.emptyIcon, title: context.tr(widget.emptyTitle), text: context.tr(T.favEmptyText)),
          if (_more)
            Center(child: OutlinedButton(onPressed: _loading ? null : _next, child: Text(context.tr(T.loadMore)))),
        ],
      );
    },
  );
}

Future<void> _removeRetained(BuildContext context, Future<void> Function() remove, VoidCallback removed) async {
  final messenger = ScaffoldMessenger.of(context);
  final failed = context.tr(T.favFailed);
  try {
    await remove();
    removed();
  } on ApiError {
    messenger.showSnackBar(SnackBar(content: Text(failed)));
  }
}

class _SavedProducts extends StatelessWidget {
  const _SavedProducts({required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    return _SavedList<SavedProduct>(
      session: session,
      load: (page) => session.api.savedProducts(language, page: page),
      keep: (s) => !s.available || session.favorites.hasProduct(s.id),
      learn: (items) => session.favorites.learn(products: [for (final s in items) if (s.available) s.id]),
      emptyTitle: T.favEmptyProducts,
      emptyIcon: Icons.favorite_border,
      item: (context, s, removed) => s.available
          ? ProductCard(session: session, row: s.row!)
          : _Gone(onRemove: () => _removeRetained(context, () => session.api.setFavoriteProduct(s.id, false), removed)),
    );
  }
}

class _SavedShops extends StatelessWidget {
  const _SavedShops({required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) => _SavedList<SavedShop>(
    session: session,
    load: (page) => session.api.savedShops(page: page),
    keep: (s) => !s.available || session.favorites.hasShop(s.slug),
    learn: (items) => session.favorites.learn(shops: [for (final s in items) if (s.available) s.slug]),
    emptyTitle: T.favEmptyShops,
    emptyIcon: Icons.storefront_outlined,
    item: (context, s, removed) => s.available
        ? ShopTile(session: session, row: s.row!)
        : _Gone(onRemove: () => _removeRetained(context, () => session.api.setFavoriteShop(s.slug, false), removed)),
  );
}

/// A saved item whose target is no longer public: nothing about it is shown, only a way out.
class _Gone extends StatelessWidget {
  const _Gone({required this.onRemove});

  final VoidCallback onRemove;

  @override
  Widget build(BuildContext context) => Card(
    child: ListTile(
      leading: const Icon(Icons.visibility_off_outlined),
      title: Text(context.tr(T.favGone)),
      trailing: TextButton(onPressed: onRemove, child: Text(context.tr(T.favRemove))),
    ),
  );
}
