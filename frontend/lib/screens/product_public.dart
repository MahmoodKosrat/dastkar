/// Products as customers see them: the shop's product list and the product page. No sign-in.
library;

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'shop.dart';

/// 15000 -> "15,000 IQD", with Western digits, kept left to right inside RTL text.
String iqd(BuildContext context, int value) {
  final digits = value.toString();
  final grouped = StringBuffer();
  for (var i = 0; i < digits.length; i++) {
    if (i > 0 && (digits.length - i) % 3 == 0) grouped.write(',');
    grouped.write(digits[i]);
  }
  return ltr('$grouped ${context.tr(T.currencyIqd)}');
}

/// The price line: the discount (if any) next to the struck-through regular price.
class PriceText extends StatelessWidget {
  const PriceText({super.key, required this.price, required this.effective, this.large = false});

  final int? price;
  final int? effective;
  final bool large;

  @override
  Widget build(BuildContext context) {
    if (effective == null) return const SizedBox.shrink();
    final styles = Theme.of(context).textTheme;
    final discounted = price != null && price != effective;
    return Wrap(
      spacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(
          iqd(context, effective!),
          style: (large ? styles.titleLarge : styles.titleMedium)?.copyWith(color: Palette.primary),
        ),
        if (discounted)
          Text(
            iqd(context, price!),
            style: styles.bodyMedium?.copyWith(decoration: TextDecoration.lineThrough),
          ),
      ],
    );
  }
}

String prepText(BuildContext context, int value, String unit) =>
    '${ltr('$value')} ${context.tr(unit == 'hours' ? T.prodHours : T.prodDays)}';

String attributeValue(BuildContext context, Object? value, String unit) {
  if (value is bool) return context.tr(value ? T.yes : T.no);
  if (value is List) return value.join('، ');
  final text = '$value';
  return unit.isEmpty ? text : ltr('$text $unit');
}

// --- A shop's products -----------------------------------------------------------------------------

class ProductsSection extends StatelessWidget {
  const ProductsSection({super.key, required this.session, required this.slug});

  final Session session;
  final String slug;

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    return Section(
      title: context.tr(T.productsTitle),
      children: [
        Loader<Paged<ProductRow>>(
          key: ValueKey('$slug $language'),
          session: session,
          load: () => session.api.shopProducts(slug, language),
          builder: (context, data, _) => data.results.isEmpty
              ? MessageState(icon: Icons.inventory_2_outlined, title: context.tr(T.prodNoProducts))
              : Wrap(
                  spacing: 10,
                  runSpacing: 10,
                  children: [
                    for (final p in data.results)
                      SizedBox(
                        width: 160,
                        child: Card(
                          clipBehavior: Clip.antiAlias,
                          child: InkWell(
                            onTap: () => Navigator.of(context).push<void>(
                              MaterialPageRoute(builder: (_) => PublicProductScreen(session: session, id: p.id)),
                            ),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                PublicImage(p.cover, height: 120, icon: Icons.image_outlined, round: 0),
                                Padding(
                                  padding: const EdgeInsets.all(10),
                                  child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    spacing: 4,
                                    children: [
                                      Text(p.title, maxLines: 2, overflow: TextOverflow.ellipsis),
                                      PriceText(price: p.price, effective: p.effective),
                                      if (!p.available)
                                        Text(context.tr(T.prodUnavailable), style: Theme.of(context).textTheme.bodySmall)
                                      else if (!p.inStock)
                                        Text(context.tr(T.prodOutOfStock), style: Theme.of(context).textTheme.bodySmall),
                                    ],
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
        ),
      ],
    );
  }
}

// --- The product page -----------------------------------------------------------------------------------

class PublicProductScreen extends StatelessWidget {
  const PublicProductScreen({super.key, required this.session, required this.id});

  final Session session;
  final int id;

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.productsTitle))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 720,
          children: [
            Loader<PublicProduct>(
              key: ValueKey('$id $language'),
              session: session,
              load: () => session.api.publicProduct(id, language),
              builder: (context, product, _) => ProductView(
                product: product,
                onShop: () => Navigator.of(context).push<void>(
                  MaterialPageRoute(builder: (_) => ShopScreen(session: session, slug: product.shopSlug)),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The product as customers see it. The same widget renders the owner's private preview,
/// which passes [imageBuilder] to load its pictures with the sign-in header.
class ProductView extends StatefulWidget {
  const ProductView({super.key, required this.product, this.onShop, this.imageBuilder});

  final PublicProduct product;
  final VoidCallback? onShop;
  final Widget Function(String url, double size)? imageBuilder;

  @override
  State<ProductView> createState() => _ProductViewState();
}

class _ProductViewState extends State<ProductView> {
  final _page = PageController();
  int _index = 0;

  @override
  void dispose() {
    _page.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.product;
    final styles = Theme.of(context).textTheme;
    Widget picture(String url) =>
        widget.imageBuilder?.call(url, 280) ?? PublicImage(url, width: double.infinity, height: 280, round: 16);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        if (p.images.isEmpty)
          const PublicImage(null, width: double.infinity, height: 200, round: 16)
        else ...[
          SizedBox(
            height: 280,
            child: PageView(
              controller: _page,
              onPageChanged: (i) => setState(() => _index = i),
              children: [for (final i in p.images) picture(i.url)],
            ),
          ),
          if (p.images.length > 1)
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              spacing: 6,
              children: [
                for (var i = 0; i < p.images.length; i++)
                  Icon(Icons.circle, size: 8, color: i == _index ? Palette.primary : Palette.primarySoft),
              ],
            ),
        ],
        Text(p.title, style: styles.headlineSmall),
        PriceText(price: p.price, effective: p.effective, large: true),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            Tag('${p.category} · ${p.subcategory}'),
            if (!p.available)
              Tag(context.tr(T.prodUnavailable), tone: Tone.saffron)
            else if (p.mode == 'ready_made')
              Tag(context.tr(p.inStock ? T.prodInStock : T.prodOutOfStock), tone: p.inStock ? Tone.success : Tone.saffron),
            if (p.mode == 'made_to_order' && p.prepValue != null)
              Tag(context.tr(T.prodReadyIn, prepText(context, p.prepValue!, p.prepUnit)), icon: Icons.schedule),
            if (p.customizable) Tag(context.tr(T.prodCustomOk), icon: Icons.brush_outlined),
          ],
        ),
        Text(p.description),
        if (p.attributes.isNotEmpty)
          Section(
            title: context.tr(T.prodDetails),
            children: [
              for (final a in p.attributes)
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(a.label, style: styles.bodySmall),
                    Text(attributeValue(context, a.value, a.unit)),
                  ],
                ),
            ],
          ),
        Section(
          title: context.tr(T.prodSoldBy),
          children: [
            Text(p.shopName, style: styles.titleMedium),
            Text([p.district, p.city].where((s) => s.isNotEmpty).join(' · ')),
            Wrap(
              spacing: 6,
              children: [
                Tag(context.tr(stateLabel(p.shopState)), tone: stateTone(p.shopState)),
                if (p.delivery) Tag(context.tr(T.deliveryOffered), icon: Icons.local_shipping_outlined),
                if (p.pickup) Tag(context.tr(T.pickupOffered), icon: Icons.shopping_bag_outlined),
              ],
            ),
            if (p.shopMessage.isNotEmpty) Text(p.shopMessage, style: styles.bodySmall),
            if (widget.onShop != null)
              OutlinedButton(onPressed: widget.onShop, child: Text(context.tr(T.prodOpenShop))),
          ],
        ),
      ],
    );
  }
}
