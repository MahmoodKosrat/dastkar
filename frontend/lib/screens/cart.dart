/// The shopping cart: the badge, the product page's Add button and the cart screen. Prices and
/// problems come from the server every time; adding reserves nothing.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'addresses.dart';
import 'checkout.dart';
import 'marketplace.dart' show openProduct, openShop, signInPrompt;
import 'product_public.dart' show iqd;
import 'shop.dart' show PublicImage;

T _cartFailure(ApiError error) {
  final codes = error.fieldCodes.values.expand((c) => c).toSet();
  if (codes.contains('own_product')) return T.cartOwnProduct;
  if (codes.contains('unavailable')) return T.prodUnavailable;
  if (codes.contains('insufficient_stock')) return T.prodOutOfStock;
  if (codes.contains('cart_full')) return T.cartFull;
  if (codes.contains('max_quantity')) return T.cartMaxQuantity;
  return error.code == 'not_found' ? T.cartItemGone : T.cartFailed;
}

Future<void> openCart(BuildContext context, Session session) async {
  if (session.user == null) return signInPrompt(context, session, title: T.cartSignInTitle, text: T.cartSignInText);
  await Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => CartScreen(session: session)));
}

/// The cart icon with the number of units. Administrators have no cart.
class CartButton extends StatelessWidget {
  const CartButton({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) {
    if (session.user?.isAdmin ?? false) return const SizedBox.shrink();
    if (session.user != null) session.cart.ensureLoaded();
    return ListenableBuilder(
      listenable: session.cart,
      builder: (context, _) => IconButton(
        tooltip: context.tr(T.cartTitle),
        icon: Badge(
          // '!': an unanswered order waits here, even when the cart itself is empty.
          isLabelVisible: session.cart.count > 0 || session.cart.unconfirmed != null,
          label: Text(session.cart.unconfirmed != null ? '!' : '${session.cart.count}'),
          child: const Icon(Icons.shopping_cart_outlined),
        ),
        onPressed: () => openCart(context, session),
      ),
    );
  }
}

/// The product page's Add button. A product of another shop asks before replacing the cart.
class AddToCartButton extends StatelessWidget {
  const AddToCartButton({super.key, required this.session, required this.product});

  final Session session;
  final PublicProduct product;

  Future<void> _add(BuildContext context) async {
    if (session.user == null) {
      return signInPrompt(context, session, title: T.cartSignInTitle, text: T.cartSignInText);
    }
    final messenger = ScaffoldMessenger.of(context);
    void say(T key) => messenger.showSnackBar(SnackBar(content: Text(key.text(session.language))));
    final user = session.user!.id;
    var failure = await session.cart.add(product.id);
    if (failure?.code == 'different_shop') {
      if (!context.mounted) return;
      final yes = await confirm(
        context,
        title: context.tr(T.cartReplaceTitle),
        text: context.tr(T.cartReplaceText),
        action: context.tr(T.cartReplace),
        keep: context.tr(T.cancel),
        icon: Icons.shopping_cart_outlined,
      );
      if (!yes || session.user?.id != user) return;
      failure = await session.cart.add(product.id, replace: true);
    }
    if (session.user?.id != user) return; // another account by now: nothing to tell it
    say(failure == null ? T.cartAdded : _cartFailure(failure));
  }

  @override
  Widget build(BuildContext context) {
    if (session.user?.isAdmin ?? false) return const SizedBox.shrink();
    final possible = product.available && product.inStock;
    return ListenableBuilder(
      listenable: session.cart,
      builder: (context, _) => FilledButton.icon(
        onPressed: possible && !session.cart.busy ? () => _add(context) : null,
        icon: const Icon(Icons.add_shopping_cart),
        label: Text(context.tr(T.cartAdd)),
      ),
    );
  }
}

class CartScreen extends StatefulWidget {
  const CartScreen({super.key, required this.session});

  final Session session;

  @override
  State<CartScreen> createState() => _CartScreenState();
}

class _CartScreenState extends State<CartScreen> {
  Session get session => widget.session;

  @override
  void initState() {
    super.initState();
    session.cart.load(); // prices and availability are live: ask on every visit
  }

  Future<void> _do(Future<ApiError?> Function() action) async {
    final messenger = ScaffoldMessenger.of(context);
    final failure = await action();
    if (failure != null && mounted) {
      messenger.showSnackBar(SnackBar(content: Text(context.tr(_cartFailure(failure)))));
      await session.cart.load(); // show what the server has now
    }
  }

  Future<void> _clear() async {
    final yes = await confirm(
      context,
      title: context.tr(T.cartClearQ),
      action: context.tr(T.cartClear),
      keep: context.tr(T.cancel),
      icon: Icons.delete_outline,
    );
    if (yes && mounted) await _do(session.cart.clear);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.cartTitle))),
    body: SafeArea(
      top: false,
      child: ListenableBuilder(
        listenable: session.cart,
        builder: (context, _) {
          final cart = session.cart.data;
          final error = session.cart.loadError;
          return PageBody(
            maxWidth: 720,
            children: [
              if (session.cart.unconfirmed != null) ...[
                Notice(context.tr(T.coUnconfirmed), tone: Tone.saffron),
                FilledButton(onPressed: () => _checkout(context), child: Text(context.tr(T.coCheckStatus))),
              ],
              if (cart == null && error != null)
                ErrorState(error, onRetry: () => session.cart.load())
              else if (cart == null)
                const Skeleton()
              else if (cart.items.isEmpty)
                MessageState(
                  icon: Icons.shopping_cart_outlined,
                  title: context.tr(T.cartEmpty),
                  text: context.tr(T.cartEmptyText),
                )
              else
                ..._filled(context, cart),
              OutlinedButton.icon(
                onPressed: () => Navigator.of(context).push<void>(
                  MaterialPageRoute(builder: (_) => AddressesScreen(session: session)),
                ),
                icon: const Icon(Icons.location_on_outlined),
                label: Text(context.tr(T.addrTitle)),
              ),
            ],
          );
        },
      ),
    ),
  );

  Future<void> _checkout(BuildContext context) =>
      Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => CheckoutScreen(session: session)));

  List<Widget> _filled(BuildContext context, CartData cart) {
    final styles = Theme.of(context).textTheme;
    Widget total(String label, int value, {bool strong = false}) => Row(
      children: [
        Expanded(child: Text(label)),
        Text(iqd(context, value), style: strong ? styles.titleMedium?.copyWith(color: Palette.primary) : null),
      ],
    );
    return [
      if (cart.shopName != null)
        InfoCard(
          icon: Icons.storefront_outlined,
          title: cart.shopName!,
          text: context.tr(T.prodSoldBy),
          onTap: () => openShop(context, session, cart.shopSlug!),
        ),
      if (cart.accepting == false) Notice(context.tr(T.cartShopClosed), tone: Tone.saffron),
      if (cart.items.any((i) => i.issues.isNotEmpty)) Notice(context.tr(T.cartNeedsFix), tone: Tone.saffron),
      for (final line in cart.items) _line(context, line),
      Section(
        children: [
          total(context.tr(T.cartSubtotal), cart.subtotal),
          if (cart.totalDelivery != null) ...[
            total(context.tr(T.cartDeliveryFee), cart.deliveryFee!),
            total(context.tr(T.cartTotalDelivery), cart.totalDelivery!, strong: true),
          ],
          if (cart.totalPickup != null) total(context.tr(T.cartTotalPickup), cart.totalPickup!, strong: true),
          FilledButton(
            onPressed: cart.ready && !session.cart.busy && session.cart.unconfirmed == null ? () => _checkout(context) : null,
            child: Text(context.tr(T.coTitle)),
          ),
        ],
      ),
      TextButton.icon(
        onPressed: session.cart.busy ? null : _clear,
        icon: const Icon(Icons.delete_outline),
        label: Text(context.tr(T.cartClear)),
      ),
    ];
  }

  Widget _line(BuildContext context, CartLine line) {
    final styles = Theme.of(context).textTheme;
    final busy = session.cart.busy;
    final gone = line.title == null;
    String issue(String code) => switch (code) {
      'unavailable' => context.tr(T.prodUnavailable),
      'out_of_stock' => context.tr(T.prodOutOfStock),
      'insufficient_stock' => context.tr(T.cartOnlyLeft, line.maxQuantity),
      'own_product' => context.tr(T.cartOwnProduct),
      _ => context.tr(T.cartItemGone),
    };
    return Card(
      key: ValueKey('line ${line.productId}'),
      clipBehavior: Clip.antiAlias,
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 8,
          children: [
            ListTile(
              contentPadding: EdgeInsets.zero,
              onTap: gone ? null : () => openProduct(context, session, line.productId),
              leading: PublicImage(line.cover, width: 56, height: 56, icon: Icons.image_outlined),
              title: Text(line.title ?? context.tr(T.cartItemGone)),
              subtitle: gone ? null : Text(iqd(context, line.unitPrice!)),
              trailing: gone ? null : Text(iqd(context, line.lineTotal!), style: styles.titleMedium),
            ),
            for (final code in line.issues)
              if (!gone) Text(issue(code), style: styles.bodySmall?.copyWith(color: Palette.danger)),
            Row(
              children: [
                if (!gone) ...[
                  IconButton(
                    tooltip: context.tr(T.cartLess),
                    icon: const Icon(Icons.remove_circle_outline),
                    onPressed: busy || line.quantity <= 1
                        ? null
                        : () => _do(() => session.cart.setQuantity(line.productId, line.quantity - 1)),
                  ),
                  Text(ltr('${line.quantity}'), semanticsLabel: '${context.tr(T.cartQuantity)} ${line.quantity}'),
                  IconButton(
                    tooltip: context.tr(T.cartMore),
                    icon: const Icon(Icons.add_circle_outline),
                    onPressed: busy || line.quantity >= (line.maxQuantity ?? 0)
                        ? null
                        : () => _do(() => session.cart.setQuantity(line.productId, line.quantity + 1)),
                  ),
                ],
                const Spacer(),
                TextButton(
                  onPressed: busy ? null : () => _do(() => session.cart.remove(line.productId)),
                  child: Text(context.tr(T.favRemove)),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
