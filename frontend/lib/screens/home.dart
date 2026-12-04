/// Customer, artisan and driver homes. They show only what exists today.
library;

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';

InfoCard _accountCard(BuildContext context, VoidCallback onTap) => InfoCard(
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
  @override
  void dispose() {
    widget.session.notice = null; // the welcome message is shown once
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
        FeatureCard(
          title: context.tr(T.marketSoon),
          text: context.tr(T.marketSoonCustomer),
          badge: Tag(
            context.tr(T.comingSoon),
            tone: Tone.saffron,
            icon: Icons.schedule,
          ),
        ),
        CategoryGrid(api: widget.session.api),
        if (!user.isArtisan)
          InfoCard(
            icon: Icons.storefront_outlined,
            tone: Tone.saffron,
            title: context.tr(T.sellTitle),
            text: context.tr(T.sellSub),
          ),
        _accountCard(context, widget.onProfile),
      ],
    );
  }
}

class ArtisanHome extends StatelessWidget {
  const ArtisanHome({super.key, required this.onProfile});

  final VoidCallback onProfile;

  @override
  Widget build(BuildContext context) => PageBody(
    children: [
      FeatureCard(
        badge: Tag(
          context.tr(T.approvedArtisan),
          tone: Tone.success,
          icon: Icons.check,
        ),
        title: context.tr(T.craftHome),
        text: context.tr(T.approvedSub),
      ),
      Text(
        context.tr(T.preparing),
        style: Theme.of(context).textTheme.titleMedium,
      ),
      for (final (icon, title, text) in [
        (Icons.storefront_outlined, T.shop, T.shopSub),
        (Icons.shopping_bag_outlined, T.products, T.productsSub),
        (Icons.list_alt, T.orders, T.ordersSub),
      ])
        InfoCard(
          icon: icon,
          title: context.tr(title),
          text: context.tr(text),
          trailing: Tag(context.tr(T.comingSoon), tone: Tone.neutral),
        ),
      _accountCard(context, onProfile),
    ],
  );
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
      _accountCard(context, onProfile),
    ],
  );
}
