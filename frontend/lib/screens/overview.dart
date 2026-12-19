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

/// The label of each item the overview may list. A key this version does not know is not listed at all: naming it after
/// another item would send the person to the wrong screen.
T? _attention(String key) => switch (key) {
  'pending_applications' => T.attnPendingApplications,
  'pending_specialty_requests' => T.attnPendingSpecialtyRequests,
  'restricted_artisans' => T.attnRestrictedArtisans,
  'suspended_accounts' => T.attnSuspendedAccounts,
  'published_not_visible' => T.attnPublishedNotVisible,
  'stuck_orders' => T.attnStuckOrders,
  'approved_shops_not_public' => T.attnApprovedShopsNotPublic,
  'open_reports' => T.attnOpenReports,
  _ => null,
};

(String, Map<String, String>) _attentionTarget(String key) => switch (key) {
  'pending_applications' || 'pending_specialty_requests' => ('applications', {'status': 'pending'}),
  'restricted_artisans' => ('shops', {'filter': 'restricted'}),
  'suspended_accounts' => ('users', {'status': 'suspended'}),
  'published_not_visible' => ('products', {'status': 'published', 'visible': 'false'}),
  'stuck_orders' => ('orders', {'attention': '1'}),
  'open_reports' => ('reports', {'status': 'open'}),
  _ => ('shops', {'filter': 'notpublic'}),
};

class OverviewView extends StatefulWidget {
  const OverviewView({super.key, required this.session, required this.nav, required this.actions});

  final Session session;
  final Nav nav;

  /// Shortcuts shown under what needs attention.
  final Widget actions;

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
        Stat stat(String label, int value, {VoidCallback? onTap, Tone tone = Tone.teal}) =>
            (label: label, value: ltr('$value'), tone: tone, onTap: onTap);

        Widget group(String title, List<Stat> stats, {String? note}) => Section(
          title: title,
          children: [
            StatGrid(stats),
            if (note != null) Text(note, style: styles.bodySmall),
          ],
        );

        /// A catalog total with its breakdown on one wrapping line.
        Widget catalog(T label, String key, VoidCallback onTap) {
          Widget part(T state, String code, Tone tone) => Tag('${context.tr(state)} ${ltr('${o.n('$key.$code')}')}', tone: tone);
          return InkWell(
            onTap: onTap,
            borderRadius: BorderRadius.circular(12),
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 6,
                children: [
                  Row(
                    spacing: 8,
                    children: [
                      Expanded(child: Text(context.tr(label), style: styles.labelLarge)),
                      Text(ltr('${o.n('$key.total')}'), style: styles.titleMedium?.copyWith(color: Palette.primary)),
                    ],
                  ),
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    children: [
                      part(T.active, 'active', Tone.success),
                      part(T.ovInactive, 'inactive', Tone.neutral),
                      part(T.ovArchived, 'archived', Tone.neutral),
                    ],
                  ),
                ],
              ),
            ),
          );
        }

        int byStatus(String code) => o.n('products.by_status.$code');
        final attention = [for (final a in o.attentionAll) if (_attention(a.key) != null) a];
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 12,
          children: [
            Card(
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16),
                side: BorderSide(color: attention.isEmpty ? Palette.success : Palette.saffron, width: 1.5),
              ),
              child: Padding(
                padding: const EdgeInsetsDirectional.fromSTEB(14, 4, 6, 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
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
                    if (attention.isEmpty)
                      Row(
                        spacing: 8,
                        children: [
                          const Icon(Icons.check_circle_outline, color: Palette.success, size: 20),
                          Expanded(child: Text(context.tr(T.ovNothing))),
                        ],
                      )
                    else
                      for (final a in attention)
                        ListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          leading: const Icon(Icons.flag_outlined, color: Palette.warning),
                          title: Text(context.tr(_attention(a.key)!), style: styles.bodyMedium),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Tag(ltr('${a.count}'), tone: Tone.saffron),
                              const Icon(Icons.chevron_right, color: Palette.muted),
                            ],
                          ),
                          onTap: () {
                            final (section, args) = _attentionTarget(a.key);
                            widget.nav(section, args);
                          },
                        ),
                  ],
                ),
              ),
            ),
            widget.actions,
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
            if (o.has('reports.open'))
              group(context.tr(T.ovModerationTitle), [
                stat(context.tr(T.ovReportsOpen), o.n('reports.open'), tone: Tone.saffron, onTap: () => widget.nav('reports', {'status': 'open'})),
                stat(context.tr(T.ovReportsClosed), o.n('reports.closed'), onTap: () => widget.nav('reports')),
                stat(context.tr(T.ovReportsWithdrawn), o.n('reports.withdrawn'), onTap: () => widget.nav('reports', {'status': 'withdrawn'})),
                if (o.has('reviews.total')) ...[
                  stat(context.tr(T.ovReviewsTotal), o.n('reviews.total'), onTap: () => widget.nav('reviews')),
                  stat(context.tr(T.ovReviewsHidden), o.n('reviews.hidden'), tone: Tone.saffron, onTap: () => widget.nav('reviews', {'state': 'hidden'})),
                  stat(context.tr(T.ovReviewsWithdrawn), o.n('reviews.withdrawn'), onTap: () => widget.nav('reviews', {'state': 'withdrawn'})),
                ],
              ], note: o.when('reports.oldest_open_at') == null ? null : context.tr(T.ovOldestOpen, formatDate(o.when('reports.oldest_open_at')!))),
            if (o.raw['custom_requests'] case final Map<String, dynamic> custom)
              CustomStatsSection(CustomStats.fromJson(custom), onStatus: (status) => widget.nav('custom', {'status': ?status})),
            Section(
              title: context.tr(T.ovCatalogTitle),
              children: [
                catalog(T.ovCategories, 'categories', () => widget.nav('categories')),
                const Divider(height: 1, color: Palette.line),
                catalog(T.ovSubcategories, 'subcategories', () => widget.nav('categories')),
                const Divider(height: 1, color: Palette.line),
                catalog(T.ovAttributes, 'attributes', () => widget.nav('attributes')),
              ],
            ),
            group(context.tr(T.ovFavoritesTitle), [
              stat(context.tr(T.ovSavedProducts), o.n('favorites.products')),
              stat(context.tr(T.ovSavedShops), o.n('favorites.shops')),
            ]),
            Section(
              children: [
                Wrap(
                  alignment: WrapAlignment.spaceBetween,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(context.tr(T.recentActivity), style: styles.titleMedium),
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
