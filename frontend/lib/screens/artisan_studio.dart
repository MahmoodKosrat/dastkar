/// Artisan Studio: approval status, My Specialties and requesting more.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'artisan_apply.dart';
import 'chat.dart';
import 'home.dart';
import 'notifications.dart';
import 'delivery_panel.dart' show PickupPointScreen;
import 'shop_custom.dart' show ShopCustomRequestsScreen;
import 'orders.dart';
import 'product_studio.dart';
import 'shop.dart';
import 'shop_studio.dart';
import 'specialties.dart';
import 'suggestions.dart';

typedef _Studio = ({ArtisanMe me, List<SpecialtyRequestRow> requests, Shop? shop});

class ArtisanStudio extends StatefulWidget {
  const ArtisanStudio({
    super.key,
    required this.session,
    required this.onProfile,
  });

  final Session session;
  final VoidCallback onProfile;

  @override
  State<ArtisanStudio> createState() => _ArtisanStudioState();
}

class _ArtisanStudioState extends State<ArtisanStudio> {
  int _version = 0;
  T? _notice;
  late int _marks = widget.session.notices.changes;

  /// Its banners count the same rows as the notification centre.
  void _noticed() {
    if (_marks == widget.session.notices.changes) return;
    setState(() {
      _marks = widget.session.notices.changes;
      _version++;
    });
  }

  @override
  void initState() {
    super.initState();
    _marks = widget.session.notices.changes;
    widget.session.notices.addListener(_noticed);
  }

  @override
  void dispose() {
    widget.session.notices.removeListener(_noticed);
    super.dispose();
  }

  Future<_Studio> _load() async {
    final api = widget.session.api;
    final me = await api.artisanMe();
    final requests = me.profile == null
        ? <SpecialtyRequestRow>[]
        : await api.specialtyRequestHistory();
    Shop? shop;
    if (me.profile != null) {
      try {
        shop = await api.myShop();
      } on ApiError {
        shop = null; // the rest of the studio still works
      }
    }
    return (me: me, requests: requests, shop: shop);
  }

  Future<void> _manage(Widget page) async {
    final saved = await Navigator.of(context).push<bool>(MaterialPageRoute(builder: (_) => page));
    if (saved == true && mounted) {
      setState(() {
        _notice = T.saved;
        _version++;
      });
    } else if (mounted) {
      setState(() => _version++); // pictures upload as they happen
    }
  }

  Future<void> _request(ArtisanProfile profile, List<SpecialtyRequestRow> requests) async {
    final hide = {
      for (final s in profile.specialties) s.subcategory,
      for (final r in requests)
        if (r.status == 'pending') r.specialty.subcategory,
    };
    final sent = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => RequestSpecialtiesScreen(session: widget.session, hide: hide),
      ),
    );
    if (sent == true && mounted) {
      setState(() {
        _notice = T.requestSent;
        _version++;
      });
    }
  }

  @override
  Widget build(BuildContext context) => PageBody(
    children: [
      if (_notice != null) Notice.success(context.tr(_notice!)),
      Loader<_Studio>(
        key: ValueKey(_version),
        session: widget.session,
        load: _load,
        builder: (context, data, _) => _body(context, data),
      ),
      accountCard(context, widget.onProfile),
    ],
  );

  List<Widget> _shopPanel(BuildContext context, Shop shop) {
    final styles = Theme.of(context).textTheme;
    final session = widget.session;
    Widget action(IconData icon, T label, Widget? page, {VoidCallback? onTap}) => ListTile(
      leading: Icon(icon),
      title: Text(context.tr(label)),
      trailing: const Icon(Icons.chevron_right),
      onTap: onTap ?? () => _manage(page!),
    );
    return [
      Section(
        children: [
          Row(
            spacing: 12,
            children: [
              PublicImage(shop.logo, width: 64, height: 64, icon: Icons.storefront_outlined),
              Expanded(child: Text(shop.name, style: styles.titleLarge)),
            ],
          ),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              Tag(context.tr(T.statusApproved), tone: Tone.success, icon: Icons.check),
              Tag(context.tr(stateLabel(shop.state)), tone: stateTone(shop.state)),
              Tag(context.tr(shop.visible ? T.shopPublicVisible : T.shopPublicHidden), tone: shop.visible ? Tone.success : Tone.neutral),
            ],
          ),
          Text(context.tr(shop.visible ? T.shopVisibleNow : T.shopHiddenNow), style: styles.bodySmall),
          Text('${context.tr(T.mySpecialties)}: ${ltr('${shop.specialtyCount}')} · '
              '${context.tr(T.portfolio)}: ${ltr('${shop.publishedImages}')}'),
          if (shop.percent != null) ...[
            Text('${context.tr(T.completenessLabel)}: ${ltr('${shop.percent}%')}', style: styles.bodySmall),
            LinearProgressIndicator(value: shop.percent! / 100),
          ],
        ],
      ),
      Card(
        child: Column(
          children: [
            action(Icons.visibility_outlined, T.shopView, null,
                onTap: shop.visible
                    ? () => Navigator.of(context).push<void>(
                        MaterialPageRoute(builder: (_) => ShopScreen(session: session, slug: shop.slug)),
                      )
                    : null),
            ListTile(
              leading: ListenableBuilder(
                listenable: session.messaging,
                builder: (context, _) => unreadBadge(session.messaging.shopUnread, const Icon(Icons.chat_bubble_outline)),
              ),
              title: Text(context.tr(T.chatShopTitle)),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => openInbox(context, session, shop: true),
            ),
            ListTile(
              leading: ListenableBuilder(
                listenable: session.notices,
                builder: (context, _) => unreadBadge(session.notices.counts.shop, const Icon(Icons.notifications_outlined)),
              ),
              title: Text(context.tr(T.notifTitle)),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => openNotifications(context, session, side: NoticeSide.shop),
            ),
            action(Icons.receipt_long_outlined, T.ordShopTitle, OrdersScreen(session: session, artisan: true)),
            action(Icons.brush_outlined, T.csTitle, ShopCustomRequestsScreen(session: session)),
            action(Icons.location_on_outlined, T.pickupTitle, PickupPointScreen(session: session)),
            action(Icons.inventory_2_outlined, T.myProducts, MyProductsScreen(session: session)),
            action(Icons.category_outlined, T.sugTitle, SuggestionsScreen(session: session)),
            action(Icons.edit_outlined, T.shopEditProfile, EditShopScreen(session: session, shop: shop)),
            action(Icons.photo_library_outlined, T.shopManagePortfolio, PortfolioScreen(session: session)),
            action(Icons.place_outlined, T.shopContact, ContactScreen(session: session, shop: shop)),
            action(Icons.schedule_outlined, T.shopHours, HoursScreen(session: session, shop: shop)),
            action(Icons.local_shipping_outlined, T.shopDelivery, DeliveryScreen(session: session, shop: shop)),
            action(Icons.policy_outlined, T.shopPolicies, PoliciesScreen(session: session, shop: shop)),
            action(Icons.beach_access_outlined, T.shopAvailability, AvailabilityScreen(session: session, shop: shop)),
          ],
        ),
      ),
    ];
  }

  Widget _body(BuildContext context, _Studio data) {
    final me = data.me;
    final profile = me.profile;
    final styles = Theme.of(context).textTheme;
    final language = context.appLanguage.code;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        if (profile == null) ...[
          FeatureCard(
            badge: Tag(context.tr(T.approvedArtisan), tone: Tone.neutral, icon: Icons.info_outline),
            title: context.tr(T.onboardingTitle),
            text: context.tr(T.onboardingSub),
          ),
          ApplyCard(
            session: widget.session,
            me: me,
            onChanged: () => setState(() => _version++),
          ),
        ] else ...[
          if (data.shop == null)
            FeatureCard(
              badge: Tag(context.tr(T.statusApproved), tone: Tone.success, icon: Icons.check),
              title: profile.businessName,
              text: context.tr(T.businessApproved),
            )
          else
            ..._shopPanel(context, data.shop!),
          if (me.unread > 0)
            ApplyCard(
              session: widget.session,
              me: me,
              onChanged: () => setState(() => _version++),
            ),
          if (profile.restricted)
            Notice.error(
              '${context.tr(T.sellingRestricted)}'
              '${profile.restrictionReason.isEmpty ? '' : ' ${profile.restrictionReason}'}',
            ),
          Section(
            title: context.tr(T.mySpecialties),
            children: [
              Text(context.tr(T.approvedSpecialties), style: styles.titleSmall),
              for (final s in profile.specialties)
                Row(
                  spacing: 8,
                  children: [
                    Expanded(child: Text('${s.categoryName(language)} · ${s.name(language)}')),
                    s.available
                        ? Tag(context.tr(T.statusApproved), tone: Tone.success, icon: Icons.check)
                        : Tag(context.tr(T.unavailableNow), tone: Tone.neutral, icon: Icons.pause),
                  ],
                ),
              ..._requests(context, data.requests, 'pending', T.pendingRequests, language),
              ..._requests(context, data.requests, 'rejected', T.rejectedRequests, language),
              FilledButton.icon(
                onPressed: profile.restricted ? null : () => _request(profile, data.requests),
                icon: const Icon(Icons.add),
                label: Text(context.tr(T.requestMore)),
              ),
            ],
          ),
        ],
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
      ],
    );
  }

  List<Widget> _requests(
    BuildContext context,
    List<SpecialtyRequestRow> all,
    String status,
    T title,
    String language,
  ) {
    final rows = all.where((r) => r.status == status).toList();
    if (rows.isEmpty) return const [];
    return [
      Text(context.tr(title), style: Theme.of(context).textTheme.titleSmall),
      for (final r in rows)
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('${r.specialty.categoryName(language)} · ${r.specialty.name(language)}'),
            if (r.reason.isNotEmpty)
              Text(r.reason, style: Theme.of(context).textTheme.bodySmall),
          ],
        ),
    ];
  }
}

/// Choosing more specialties from the catalog, except those already held or waiting.
class RequestSpecialtiesScreen extends StatefulWidget {
  const RequestSpecialtiesScreen({super.key, required this.session, required this.hide});

  final Session session;
  final Set<int> hide;

  @override
  State<RequestSpecialtiesScreen> createState() => _RequestSpecialtiesScreenState();
}

class _RequestSpecialtiesScreenState extends State<RequestSpecialtiesScreen> {
  Set<int> _chosen = {};
  bool _busy = false;
  ApiError? _error;

  Future<void> _send() async {
    if (_chosen.isEmpty) {
      setState(() => _error = const ApiError('validation_error', fieldCodes: {'specialties': ['required']}));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.session.api.requestSpecialties(_chosen.toList());
      if (mounted) closePage(context, true);
    } on ApiError catch (error) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = error;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.requestMore))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 620,
        children: [
          if (_error != null)
            Notice.error(
              _error!.fieldCodes['specialties']?.first == 'required'
                  ? context.tr(T.pickOne)
                  : errorText(context, _error!),
            ),
          SpecialtyPicker(
            session: widget.session,
            selected: _chosen,
            hide: widget.hide,
            onChanged: (v) => setState(() => _chosen = v),
          ),
          BusyButton(label: context.tr(T.requestMore), busy: _busy, onPressed: _send),
        ],
      ),
    ),
  );
}
