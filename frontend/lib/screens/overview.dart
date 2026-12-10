/// The Super Admin overview: real counts from one server call, each card a way into the
/// matching management screen. Nothing is estimated or compared over time.
library;

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'audit.dart';
import 'custom_admin.dart' show CustomStatsSection;
import 'product_studio.dart' show statusTag;

/// Where a card leads: a section name (`users`, `applications`, `shops`, `products`, `orders`, `custom`,
/// `categories`, `attributes`, `audit`) and optional filters for it.
typedef Nav = void Function(String section, [Map<String, String> args]);

T _attention(String key) => switch (key) {
  'pending_applications' => T.attnPendingApplications,
  'pending_specialty_requests' => T.attnPendingSpecialtyRequests,
  'restricted_artisans' => T.attnRestrictedArtisans,
  'suspended_accounts' => T.attnSuspendedAccounts,
  'published_not_visible' => T.attnPublishedNotVisible,
  'stuck_orders' => T.attnStuckOrders,
  _ => T.attnApprovedShopsNotPublic,
};

(String, Map<String, String>) _attentionTarget(String key) => switch (key) {
  'pending_applications' || 'pending_specialty_requests' => ('applications', {'status': 'pending'}),
  'restricted_artisans' => ('shops', {'filter': 'restricted'}),
  'suspended_accounts' => ('users', {'status': 'suspended'}),
  'published_not_visible' => ('products', {'status': 'published', 'visible': 'false'}),
  'stuck_orders' => ('orders', {'attention': '1'}),
  _ => ('shops', {'filter': 'notpublic'}),
};

class OverviewView extends StatefulWidget {
  const OverviewView({super.key, required this.session, required this.nav});

  final Session session;
  final Nav nav;

  @override
  State<OverviewView> createState() => _OverviewViewState();
}

class _OverviewViewState extends State<OverviewView> {
  int _version = 0;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Loader<AdminOverview>(
      key: ValueKey(_version),
      session: widget.session,
      load: () => widget.session.api.adminOverview(),
      builder: (context, o, _) {
        Widget stat(String label, int value, {VoidCallback? onTap, Tone tone = Tone.teal}) => InkWell(
          onTap: onTap,
          borderRadius: BorderRadius.circular(12),
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 4),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(ltr('$value'), style: styles.headlineSmall?.copyWith(color: tone.strong)),
                Text(label, style: styles.bodySmall),
              ],
            ),
          ),
        );

        Widget group(String title, List<Widget> stats, {String? note}) => Section(
          title: title,
          children: [
            LayoutBuilder(
              builder: (context, box) {
                final columns = box.maxWidth >= 520 ? 4 : 2;
                final width = (box.maxWidth - 12 * (columns - 1)) / columns;
                return Wrap(
                  spacing: 12,
                  runSpacing: 8,
                  children: [for (final s in stats) SizedBox(width: width, child: s)],
                );
              },
            ),
            if (note != null) Text(note, style: styles.bodySmall),
          ],
        );

        int byStatus(String code) => o.n('products.by_status.$code');
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 14,
          children: [
            Row(
              children: [
                Expanded(child: Text(context.tr(T.ovAttention), style: styles.titleMedium)),
                IconButton(
                  tooltip: context.tr(T.ovRefresh),
                  icon: const Icon(Icons.refresh),
                  onPressed: () => setState(() => _version++),
                ),
              ],
            ),
            if (o.attention.isEmpty)
              Notice.success(context.tr(T.ovNothing))
            else
              Section(
                children: [
                  for (final a in o.attention)
                    ListTile(
                      contentPadding: EdgeInsets.zero,
                      leading: const Icon(Icons.flag_outlined, color: Palette.primary),
                      title: Text(context.tr(_attention(a.key))),
                      trailing: Tag(ltr('${a.count}'), tone: Tone.saffron),
                      onTap: () {
                        final (section, args) = _attentionTarget(a.key);
                        widget.nav(section, args);
                      },
                    ),
                ],
              ),
            group(context.tr(T.ovAccountsTitle), [
              stat(context.tr(T.allAccounts), o.n('accounts.total'), onTap: () => widget.nav('users')),
              stat(context.tr(T.active), o.n('accounts.active'), tone: Tone.success, onTap: () => widget.nav('users', {'status': 'active'})),
              stat(context.tr(T.suspended), o.n('accounts.suspended'), tone: Tone.saffron, onTap: () => widget.nav('users', {'status': 'suspended'})),
              stat(context.tr(T.inactive), o.n('accounts.inactive'), onTap: () => widget.nav('users', {'status': 'inactive'})),
              stat(context.tr(T.deleted), o.n('accounts.deleted'), onTap: () => widget.nav('users', {'status': 'deleted'})),
              stat(context.tr(T.superAdmin), o.n('accounts.super_admins')),
              stat(context.tr(T.admins), o.n('accounts.admins'), onTap: () => widget.nav('admins')),
              stat(context.tr(T.ovMarketplaceAccounts), o.n('accounts.marketplace_accounts'), onTap: () => widget.nav('users')),
              stat(context.tr(T.ovCustomersOnly), o.n('accounts.customers_only')),
              stat(context.tr(T.artisans), o.n('accounts.artisans'), onTap: () => widget.nav('users', {'role': 'artisan'})),
              stat(context.tr(T.drivers), o.n('accounts.drivers'), onTap: () => widget.nav('users', {'role': 'driver'})),
              stat(context.tr(T.ovArtisanDriver), o.n('accounts.artisans_and_drivers')),
            ], note: context.tr(T.ovRolesNote)),
            group(context.tr(T.ovApplicationsTitle), [
              stat(context.tr(T.ovPendingApps), o.n('applications.pending'), tone: Tone.saffron, onTap: () => widget.nav('applications', {'status': 'pending'})),
              stat(context.tr(T.ovChangesRequested), o.n('applications.changes_requested'), onTap: () => widget.nav('applications', {'status': 'changes_requested'})),
              stat(context.tr(T.ovPendingRequests), o.n('applications.pending_specialty_requests'), tone: Tone.saffron, onTap: () => widget.nav('applications', {'status': 'pending'})),
            ]),
            group(context.tr(T.ovShopsTitle), [
              stat(context.tr(T.ovApprovedProfiles), o.n('shops.approved'), onTap: () => widget.nav('shops')),
              stat(context.tr(T.ovPublicShops), o.n('shops.public'), tone: Tone.success, onTap: () => widget.nav('shops', {'filter': 'public'})),
              stat(context.tr(T.ovRestricted), o.n('shops.restricted'), tone: Tone.saffron, onTap: () => widget.nav('shops', {'filter': 'restricted'})),
            ]),
            group(context.tr(T.ovProductsTitle), [
              stat(context.tr(T.ovProductsTitle), o.n('products.total'), onTap: () => widget.nav('products')),
              stat(context.tr(T.ovVisible), o.n('products.publicly_visible'), tone: Tone.success, onTap: () => widget.nav('products', {'visible': 'true'})),
              stat(context.tr(T.ovPublishedHidden), o.n('products.published_not_visible'), tone: Tone.saffron, onTap: () => widget.nav('products', {'status': 'published', 'visible': 'false'})),
              for (final code in ['draft', 'published', 'hidden', 'archived', 'removed'])
                stat(context.tr(statusTag(code)), byStatus(code), onTap: () => widget.nav('products', {'status': code})),
            ]),
            group(context.tr(T.adminOrders), [
              stat(context.tr(T.ovOrdersTotal), o.n('orders.total'), onTap: () => widget.nav('orders')),
              stat(context.tr(T.ordPending), o.n('orders.pending'), tone: Tone.saffron, onTap: () => widget.nav('orders', {'status': 'pending'})),
              stat(context.tr(T.ordActive), o.n('orders.active'), onTap: () => widget.nav('orders', {'status': 'confirmed'})),
              stat(context.tr(T.ordDelivered), o.n('orders.delivered'), tone: Tone.success, onTap: () => widget.nav('orders', {'status': 'delivered'})),
              stat(context.tr(T.ordCancelledState), o.n('orders.cancelled'), onTap: () => widget.nav('orders', {'status': 'cancelled'})),
              stat(context.tr(T.ordRejected), o.n('orders.rejected'), onTap: () => widget.nav('orders', {'status': 'rejected'})),
              stat(context.tr(T.ovNeedsAttention), o.n('orders.needs_attention'), tone: Tone.saffron, onTap: () => widget.nav('orders', {'attention': '1'})),
              stat(context.tr(T.ovDeliveredValue), o.n('orders.delivered_value_iqd')),
            ], note: context.tr(T.ovOrdersNote)),
            if (o.raw['custom_requests'] case final Map<String, dynamic> custom)
              CustomStatsSection(CustomStats.fromJson(custom), onStatus: (status) => widget.nav('custom', {'status': ?status})),
            group(context.tr(T.ovCatalogTitle), [
              stat(context.tr(T.ovCategories), o.n('categories.total'), onTap: () => widget.nav('categories')),
              stat('${context.tr(T.ovCategories)} · ${context.tr(T.active)}', o.n('categories.active')),
              stat('${context.tr(T.ovCategories)} · ${context.tr(T.ovInactive)}', o.n('categories.inactive')),
              stat('${context.tr(T.ovCategories)} · ${context.tr(T.ovArchived)}', o.n('categories.archived')),
              stat(context.tr(T.ovSubcategories), o.n('subcategories.total'), onTap: () => widget.nav('categories')),
              stat('${context.tr(T.ovSubcategories)} · ${context.tr(T.active)}', o.n('subcategories.active')),
              stat('${context.tr(T.ovSubcategories)} · ${context.tr(T.ovInactive)}', o.n('subcategories.inactive')),
              stat('${context.tr(T.ovSubcategories)} · ${context.tr(T.ovArchived)}', o.n('subcategories.archived')),
              stat(context.tr(T.ovAttributes), o.n('attributes.total'), onTap: () => widget.nav('attributes')),
              stat('${context.tr(T.ovAttributes)} · ${context.tr(T.active)}', o.n('attributes.active')),
              stat('${context.tr(T.ovAttributes)} · ${context.tr(T.ovInactive)}', o.n('attributes.inactive')),
              stat('${context.tr(T.ovAttributes)} · ${context.tr(T.ovArchived)}', o.n('attributes.archived')),
            ]),
            group(context.tr(T.ovFavoritesTitle), [
              stat(context.tr(T.ovSavedProducts), o.n('favorites.products')),
              stat(context.tr(T.ovSavedShops), o.n('favorites.shops')),
            ]),
            Section(
              children: [
                Row(
                  children: [
                    Expanded(child: Text(context.tr(T.recentActivity), style: styles.titleMedium)),
                    TextButton(onPressed: () => widget.nav('audit'), child: Text(context.tr(T.viewAll))),
                  ],
                ),
                if (o.recent.isEmpty) Text(context.tr(T.noEntries)),
                for (final entry in o.recent) AuditTile(entry),
              ],
            ),
          ],
        );
      },
    );
  }
}
