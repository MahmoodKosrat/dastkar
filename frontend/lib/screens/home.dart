/// Customer, artisan and driver homes. They show only what exists today.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'artisan_apply.dart';
import 'cart.dart';
import 'marketplace.dart';

InfoCard accountCard(BuildContext context, VoidCallback onTap) => InfoCard(
  icon: Icons.person_outline,
  title: context.tr(T.yourAccount),
  text: context.tr(T.yourAccountSub),
  onTap: onTap,
);

class CustomerHome extends StatefulWidget {
  const CustomerHome({
    super.key,
    required this.session,
    required this.onProfile,
  });

  final Session session;
  final VoidCallback onProfile;

  @override
  State<CustomerHome> createState() => _CustomerHomeState();
}

class _CustomerHomeState extends State<CustomerHome> {
  ArtisanMe? _me;
  late int _marks = widget.session.notices.changes;

  /// The banners count the same rows as the notification centre: marked there, asked again here.
  void _noticed() {
    if (_marks == widget.session.notices.changes) return;
    _marks = widget.session.notices.changes;
    _loadMe();
  }

  @override
  void initState() {
    super.initState();
    _marks = widget.session.notices.changes;
    widget.session.notices.addListener(_noticed);
    _loadMe();
    if (widget.session.applyAfterSignIn) {
      widget.session.applyAfterSignIn = false;
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        if (!mounted) return;
        await Navigator.of(context).push<void>(
          MaterialPageRoute(
            builder: (_) => ArtisanWizard(session: widget.session),
          ),
        );
        _loadMe();
      });
    }
  }

  Future<void> _loadMe() async {
    try {
      final me = await widget.session.api.artisanMe();
      if (mounted) setState(() => _me = me);
    } on ApiError {
      // The card is optional: the rest of the home screen still works.
    }
  }

  @override
  void dispose() {
    widget.session.notices.removeListener(_noticed);
    // The welcome message is shown once. A notice set because the session ended (status already
    // signed out) belongs to the next screen and must stay.
    if (widget.session.status == SessionStatus.signedIn) widget.session.notice = null;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user!;
    final styles = Theme.of(context).textTheme;
    final firstName = user.fullName.split(' ').first;
    return PageBody(
      children: [
        if (widget.session.notice != null)
          Notice.success(context.tr(widget.session.notice!)),
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            // A name may be in either direction, so it is isolated, not forced.
            Text(
              T.hello
                  .text(context.appLanguage)
                  .replaceAll('{n}', '\u2068$firstName\u2069'),
              style: styles.headlineMedium,
            ),
            Text(context.tr(T.helloSub), style: styles.bodySmall),
          ],
        ),
        MarketplaceSection(session: widget.session),
        InfoCard(
          icon: Icons.shopping_cart_outlined,
          title: context.tr(T.cartTitle),
          text: context.tr(T.cartEmptyText),
          onTap: () => openCart(context, widget.session),
        ),
        InfoCard(
          icon: Icons.favorite_border,
          title: context.tr(T.favTitle),
          text: context.tr(T.favEmptyText),
          onTap: () => openFavorites(context, widget.session),
        ),
        if (_me != null && !user.isArtisan)
          ApplyCard(session: widget.session, me: _me!, onChanged: _loadMe),
        accountCard(context, widget.onProfile),
      ],
    );
  }
}

class DriverHome extends StatelessWidget {
  const DriverHome({super.key, required this.user, required this.onProfile});

  final Account user;
  final VoidCallback onProfile;

  @override
  Widget build(BuildContext context) => PageBody(
    children: [
      RoleTags(user),
      FeatureCard(
        title: context.tr(T.driverActive),
        text: context.tr(T.driverActiveSub),
      ),
      MessageState(
        icon: Icons.local_shipping_outlined,
        title: context.tr(T.noDeliveries),
        text: context.tr(T.noDeliveriesSub),
      ),
      Notice(context.tr(T.driverNote)),
      accountCard(context, onProfile),
    ],
  );
}
