/// The signed-in frame: navigation built from the account's roles.
library;

import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'account.dart' show DisputeRecoveryScreen;
import 'admin_home.dart';
import 'artisan_admin.dart';
import 'artisan_studio.dart';
import 'audit.dart';
import 'categories.dart';
import 'chat.dart';
import 'custom_admin.dart';
import 'driver.dart';
import 'home.dart';
import 'notifications.dart';
import 'moderation.dart';
import 'orders_admin.dart';
import 'product_admin.dart';
import 'shops_admin.dart';
import 'profile.dart';
import 'users.dart';

enum AppSection {
  home,
  studio,
  deliveries,
  dashboard,
  users,
  categories,
  applications,
  shops,
  attributes,
  productsAdmin,
  ordersAdmin,
  customAdmin,
  reportsAdmin,
  reviewsAdmin,
  admins,
  audit,
  profile,
}

/// What this account may open. The server enforces the same rules.
List<AppSection> sectionsFor(Account user) => [
  if (user.isAdmin) ...[
    AppSection.dashboard,
    AppSection.users,
    if (user.can(Permission.categories)) AppSection.categories,
    if (user.can(Permission.artisans)) ...[AppSection.applications, AppSection.shops],
    if (user.isSuperAdmin) ...[AppSection.attributes, AppSection.productsAdmin, AppSection.ordersAdmin, AppSection.customAdmin, AppSection.reportsAdmin, AppSection.reviewsAdmin, AppSection.admins, AppSection.audit],
  ] else ...[
    AppSection.home,
    if (user.isArtisan) AppSection.studio,
    if (user.isDriver) AppSection.deliveries,
  ],
  AppSection.profile,
];

(IconData, T) _look(AppSection section) => switch (section) {
  AppSection.home => (Icons.home_outlined, T.home),
  AppSection.studio => (Icons.storefront_outlined, T.artisanStudio),
  AppSection.deliveries => (Icons.local_shipping_outlined, T.deliveries),
  AppSection.dashboard => (Icons.grid_view_outlined, T.overview),
  AppSection.shops => (Icons.storefront_outlined, T.shopsAdminTitle),
  AppSection.users => (Icons.group_outlined, T.users),
  AppSection.categories => (Icons.category_outlined, T.categories),
  AppSection.applications => (Icons.assignment_ind_outlined, T.manageApplications),
  AppSection.attributes => (Icons.tune, T.attrTitle),
  AppSection.productsAdmin => (Icons.inventory_2_outlined, T.adminProducts),
  AppSection.ordersAdmin => (Icons.receipt_long_outlined, T.adminOrders),
  AppSection.customAdmin => (Icons.brush_outlined, T.csTitle),
  AppSection.reportsAdmin => (Icons.flag_outlined, T.modReports),
  AppSection.reviewsAdmin => (Icons.rate_review_outlined, T.modReviews),
  AppSection.admins => (Icons.shield_outlined, T.admins),
  AppSection.audit => (Icons.list_alt, T.auditLog),
  AppSection.profile => (Icons.person_outline, T.profile),
};

/// The staff menu: every administrative section under its heading. A new section joins a group here.
const _staffGroups = <(T, List<AppSection>)>[
  (T.dashboard, [AppSection.dashboard]),
  (T.navUsers, [AppSection.users, AppSection.admins]),
  (T.navArtisans, [AppSection.applications, AppSection.shops]),
  (T.navMarketplace, [AppSection.categories, AppSection.attributes, AppSection.productsAdmin]),
  (T.navTransactions, [AppSection.ordersAdmin, AppSection.customAdmin]),
  (T.navModeration, [AppSection.reportsAdmin, AppSection.reviewsAdmin]),
  (T.navSecurity, [AppSection.audit]),
  (T.navAccount, [AppSection.profile]),
];

/// The staff bottom bar holds the first three of these the account may open, then Menu.
const _staffPrimary = [
  AppSection.dashboard,
  AppSection.users,
  AppSection.ordersAdmin,
  AppSection.applications,
  AppSection.categories,
  AppSection.profile,
];

class RoleShell extends StatefulWidget {
  const RoleShell({super.key, required this.session});

  final Session session;

  @override
  State<RoleShell> createState() => _RoleShellState();
}

class _RoleShellState extends State<RoleShell> {
  final _scaffold = GlobalKey<ScaffoldState>();
  AppSection? _selected;
  Map<String, String> _args = const {}; // filters a card or link preselects for the next screen
  int _visit = 0;

  // Roles changed by an admin appear when the person returns to the app.
  late final AppLifecycleListener _lifecycle;
  late final bool _messaging; // staff have none

  @override
  void initState() {
    super.initState();
    _lifecycle = AppLifecycleListener(onResume: widget.session.refreshUser);
    widget.session.push.addListener(_push);
    WidgetsBinding.instance.addPostFrameCallback((_) => _push());
    _messaging = !widget.session.user!.isAdmin;
    if (_messaging) {
      widget.session.messaging.watch();
      widget.session.notices.watch();
    }
  }

  @override
  void dispose() {
    if (_messaging) {
      widget.session.notices.unwatch();
      widget.session.messaging.unwatch();
    }
    _lifecycle.dispose();
    widget.session.push.removeListener(_push);
    super.dispose();
  }

  bool _asking = false;

  /// The one question after sign-in, and a tapped push: both wait for this signed-in frame.
  void _push() {
    if (!mounted) return;
    if (widget.session.push.tap != null) unawaited(_openTap());
    if (widget.session.push.ask && !_asking) unawaited(_askPush());
  }

  Future<void> _askPush() async {
    _asking = true;
    final yes = await confirm(
      context,
      icon: Icons.notifications_active_outlined,
      destructive: false,
      title: context.tr(T.pushAskTitle),
      text: context.tr(T.pushExplain),
      action: context.tr(T.pushTurnOn),
      keep: context.tr(T.pushNotNow),
    );
    if (!mounted) return;
    unawaited(yes ? widget.session.push.turnOn() : widget.session.push.turnOff());
    _asking = false;
  }

  Future<void> _openTap() async {
    final session = widget.session;
    final reference = session.push.takeTap();
    if (reference == null) return;
    final account = session.user?.id;
    AppNotice? notice;
    try {
      notice = await session.api.openPush(reference);
    } on ApiError {
      // Another account's, gone, or out of reach: the centre shows what there is for this account.
    }
    if (!mounted || session.user?.id != account) return;
    openNotifications(context, session, side: notice?.side ?? NoticeSide.customer, open: notice);
  }

  void _go(AppSection section, {String? userStatus, Map<String, String>? args}) => setState(() {
    _selected = section;
    _args = args ?? {'status': ?userStatus};
    _visit++;
  });

  /// Overview cards and shop screens name a section and filters; the server still decides access.
  void _nav(String name, [Map<String, String> args = const {}]) {
    final section = switch (name) {
      'users' => AppSection.users,
      'admins' => AppSection.admins,
      'applications' => AppSection.applications,
      'shops' => AppSection.shops,
      'products' => AppSection.productsAdmin,
      'orders' => AppSection.ordersAdmin,
      'custom' => AppSection.customAdmin,
      'reports' => AppSection.reportsAdmin,
      'reviews' => AppSection.reviewsAdmin,
      'categories' => AppSection.categories,
      'attributes' => AppSection.attributes,
      _ => AppSection.audit,
    };
    if (!sectionsFor(widget.session.user!).contains(section)) return;
    _go(section, args: args);
  }

  Widget _page(AppSection section, Account user) => switch (section) {
    AppSection.home => CustomerHome(
      session: widget.session,
      onProfile: () => _go(AppSection.profile),
    ),
    AppSection.studio => ArtisanStudio(
      key: ValueKey('studio $_visit'),
      session: widget.session,
      onProfile: () => _go(AppSection.profile),
    ),
    AppSection.deliveries => DriverHome(
      session: widget.session,
      onProfile: () => _go(AppSection.profile),
    ),
    AppSection.dashboard => AdminHome(
      session: widget.session,
      onUsers: ({status}) => _go(AppSection.users, userStatus: status),
      onAudit: () => _go(AppSection.audit),
      onCategories: () => _go(AppSection.categories),
      nav: _nav,
    ),
    AppSection.users => UsersView(
      key: ValueKey('users $_visit'),
      session: widget.session,
      initialStatus: _args['status'],
      initialRole: _args['role'],
    ),
    AppSection.categories => CategoriesView(
      key: ValueKey('categories $_visit'),
      session: widget.session,
    ),
    AppSection.applications => ArtisanAdminView(
      key: ValueKey('applications $_visit'),
      session: widget.session,
      initialStatus: _args['status'],
    ),
    AppSection.shops => ShopsAdminView(
      key: ValueKey('shops $_visit'),
      session: widget.session,
      initialFilter: _args['filter'],
      onProducts: (id) => _nav('products', {'shop': '$id'}),
    ),
    AppSection.attributes => AttributesView(session: widget.session),
    AppSection.productsAdmin => ProductsAdminView(
      key: ValueKey('products $_visit'),
      session: widget.session,
      initialStatus: _args['status'],
      initialVisible: _args['visible'],
      initialShop: int.tryParse(_args['shop'] ?? ''),
    ),
    AppSection.ordersAdmin => OrdersAdminView(
      key: ValueKey('orders $_visit'),
      session: widget.session,
      initialStatus: _args['status'],
      initialAttention: _args['attention'] == '1',
    ),
    AppSection.customAdmin => CustomRequestsAdminView(
      key: ValueKey('custom $_visit'),
      session: widget.session,
      initialStatus: _args['status'],
      initialShop: int.tryParse(_args['shop'] ?? ''),
    ),
    AppSection.reportsAdmin => ReportsAdminView(
      key: ValueKey('reports $_visit'),
      session: widget.session,
      nav: _nav,
      initialStatus: _args['status'],
      initialType: _args['type'],
    ),
    AppSection.reviewsAdmin => ReviewsAdminView(
      key: ValueKey('reviews $_visit'),
      session: widget.session,
      initialState: _args['state'],
      initialProduct: int.tryParse(_args['product'] ?? ''),
    ),
    AppSection.admins => UsersView(
      key: ValueKey('admins $_visit'),
      session: widget.session,
      admins: true,
    ),
    AppSection.audit => AuditView(
      key: ValueKey('audit $_visit'),
      session: widget.session,
    ),
    AppSection.profile => ProfileView(session: widget.session),
  };

  /// The Studio's icon also counts the shop's unread conversations.
  Widget _icon(AppSection section) => section == AppSection.studio
      ? unreadBadge(widget.session.messaging.shopUnread, Icon(_look(section).$1))
      : Icon(_look(section).$1);

  /// Rebuilds only what shows an unread count.
  Widget _unread(WidgetBuilder builder) => ListenableBuilder(listenable: widget.session.messaging, builder: (context, _) => builder(context));

  @override
  Widget build(BuildContext context) {
    final user = widget.session.user!;
    final sections = sectionsFor(user);
    final selected = sections.contains(_selected) ? _selected! : sections.first;
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final title = selected == AppSection.home ? T.brand : _look(selected).$2;
    final staff = user.isAdmin;

    Widget menu({required ValueChanged<AppSection> onSelected, double? width}) => _unread(
      (_) => _SideMenu(
        user: user,
        sections: sections,
        selected: selected,
        width: width ?? (staff ? 248 : 236),
        onSelected: onSelected,
        shopUnread: widget.session.messaging.shopUnread,
        onLogout: () {
          _scaffold.currentState?.closeDrawer();
          confirmLogout(context, widget.session);
        },
      ),
    );

    final content = Scaffold(
      key: _scaffold,
      drawer: staff && !wide
          ? Drawer(
              width: 300,
              backgroundColor: Palette.primaryDark,
              child: menu(
                width: 300,
                onSelected: (section) {
                  _scaffold.currentState!.closeDrawer();
                  _go(section);
                },
              ),
            )
          : null,
      appBar: AppBar(
        automaticallyImplyLeading: false,
        title: Text(context.tr(title)),
        bottom: user.isAdmin ? null : const KilimBand(),
        actions: [
          // A narrow bar keeps the room for the title; the menu shows the role too.
          if (user.isAdmin && MediaQuery.sizeOf(context).width >= 360)
            Padding(
              padding: const EdgeInsetsDirectional.only(end: 8),
              child: Tag(
                context.tr(user.isSuperAdmin ? T.superAdmin : T.admin),
                tone: user.isSuperAdmin ? Tone.saffron : Tone.teal,
              ),
            ),
          if (!user.isAdmin) NotificationBell(session: widget.session),
          if (!user.isAdmin)
            _unread(
              (context) => IconButton(
                tooltip: context.tr(T.chatTitle),
                icon: unreadBadge(widget.session.messaging.customerUnread, const Icon(Icons.chat_bubble_outline)),
                onPressed: () => openInbox(context, widget.session),
              ),
            ),
          Padding(
            padding: const EdgeInsetsDirectional.only(end: 16),
            child: Avatar(user, radius: 18),
          ),
        ],
      ),
      body: SafeArea(top: false, child: _page(selected, user)),
      bottomNavigationBar: wide
          ? null
          : staff
          ? _staffBar(sections, selected)
          : _unread(
              (context) => NavigationBar(
                selectedIndex: sections.indexOf(selected),
                onDestinationSelected: (i) => _go(sections[i]),
                destinations: [
                  for (final section in sections)
                    NavigationDestination(
                      icon: _icon(section),
                      label: context.tr(_look(section).$2),
                    ),
                ],
              ),
            ),
    );
    if (!wide) return content;

    return Row(
      children: [
        menu(onSelected: _go),
        Expanded(child: content),
      ],
    );
  }

  /// Three everyday sections and Menu; a section that is only in the menu lights Menu.
  Widget _staffBar(List<AppSection> sections, AppSection selected) {
    final primary = _staffPrimary.where(sections.contains).take(3).toList();
    final at = primary.indexOf(selected);
    return NavigationBar(
      selectedIndex: at < 0 ? primary.length : at,
      onDestinationSelected: (i) => i == primary.length ? _scaffold.currentState!.openDrawer() : _go(primary[i]),
      destinations: [
        for (final section in primary)
          NavigationDestination(icon: Icon(_look(section).$1), label: context.tr(_look(section).$2)),
        NavigationDestination(icon: const Icon(Icons.menu), label: context.tr(T.navMenu)),
      ],
    );
  }
}

/// The recovery warning above every page of the signed-in app. It is part of each page, not of the frame around them,
/// so that dialogs, sheets and menus cover it like the rest of the page.
class RecoveryWarningPages extends PageTransitionsTheme {
  const RecoveryWarningPages(this.session);

  final Session session;

  @override
  Widget buildTransitions<T>(
    PageRoute<T> route,
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) => super.buildTransitions(
    route,
    context,
    animation,
    secondaryAnimation,
    _WarnedPage(session: session, objectable: route.settings.name != DisputeRecoveryScreen.route, child: child),
  );

  // The session is part of the theme: one kept from before must not go on showing another session's state.
  @override
  bool operator ==(Object other) => other is RecoveryWarningPages && other.session == session;

  @override
  int get hashCode => session.hashCode;
}

class _WarnedPage extends StatelessWidget {
  const _WarnedPage({required this.session, required this.objectable, required this.child});

  final Session session;
  final bool objectable;
  final Widget child;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    child: child,
    builder: (context, page) {
      final user = session.user;
      final warn = user != null && !user.isAdmin && user.recoveryOpen;
      final media = MediaQuery.of(context);
      // The page keeps its place in the tree with or without the warning, so nothing typed into it is lost.
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          warn ? _RecoveryBanner(session: session, objectable: objectable) : const SizedBox.shrink(),
          Expanded(child: MediaQuery(data: warn ? media.removePadding(removeTop: true) : media, child: page!)),
        ],
      );
    },
  );
}

/// While a recovery of the account is open: an account that never verified an address gets no email about it, so this
/// is its only warning. It cannot be dismissed, and keeps offering the objection until the owner closes the recovery:
/// objecting twice changes nothing, and the app cannot tell one recovery from the next.
class _RecoveryBanner extends StatelessWidget {
  const _RecoveryBanner({required this.session, required this.objectable});

  final Session session;

  /// Not on the objection screen itself.
  final bool objectable;

  @override
  Widget build(BuildContext context) {
    final media = MediaQuery.of(context);
    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SystemUiOverlayStyle.dark,
      child: Material(
        color: Theme.of(context).scaffoldBackgroundColor,
        child: SafeArea(
          bottom: false,
          child: ConstrainedBox(
            // The page keeps its room: on a small phone, with large text, and with the keyboard up.
            constraints: BoxConstraints(maxHeight: (media.size.height - media.viewInsets.bottom) * 0.35),
            child: SingleChildScrollView(
              padding: const EdgeInsets.fromLTRB(12, 12, 12, 4),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 8,
                children: [
                  Notice.error(context.tr(T.recoveryBanner)),
                  if (objectable)
                    FilledButton(
                      onPressed: () => Navigator.of(context).push<void>(
                        MaterialPageRoute(
                          settings: const RouteSettings(name: DisputeRecoveryScreen.route),
                          builder: (_) => DisputeRecoveryScreen(session: session),
                        ),
                      ),
                      child: Text(context.tr(T.recoveryObject)),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// The side menu of a wide window, and the staff drawer on a phone.
class _SideMenu extends StatelessWidget {
  const _SideMenu({
    required this.user,
    required this.sections,
    required this.selected,
    required this.onSelected,
    required this.shopUnread,
    required this.onLogout,
    required this.width,
  });

  final Account user;
  final double width;
  final List<AppSection> sections;
  final AppSection selected;
  final ValueChanged<AppSection> onSelected;
  final int shopUnread;
  final VoidCallback onLogout;

  @override
  Widget build(BuildContext context) {
    Widget item(IconData icon, T label, bool on, VoidCallback onTap, [int unread = 0]) => Padding(
      padding: EdgeInsets.only(bottom: user.isAdmin ? 2 : 6),
      child: ListTile(
        dense: user.isAdmin,
        selected: on,
        selectedTileColor: Palette.surface,
        selectedColor: Palette.primaryDark,
        textColor: Palette.surface,
        iconColor: Palette.surface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        leading: unreadBadge(unread, Icon(icon)),
        title: Text(context.tr(label)),
        onTap: onTap,
      ),
    );

    Widget entry(AppSection section) => item(
      _look(section).$1,
      _look(section).$2,
      section == selected,
      () => onSelected(section),
      section == AppSection.studio ? shopUnread : 0,
    );
    final styles = Theme.of(context).textTheme;

    return Material(
      color: Palette.primaryDark,
      child: SafeArea(
        child: SizedBox(
          width: width,
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(
                  child: SingleChildScrollView(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Padding(
                          padding: const EdgeInsets.fromLTRB(10, 4, 10, 12),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            spacing: 4,
                            children: [
                              Text(context.tr(T.brand), style: styles.titleLarge?.copyWith(color: Palette.surface)),
                              if (user.isAdmin) ...[
                                Text(user.fullName, style: styles.bodyMedium?.copyWith(color: Palette.surface)),
                                Tag(
                                  context.tr(user.isSuperAdmin ? T.superAdmin : T.admin),
                                  tone: user.isSuperAdmin ? Tone.saffron : Tone.teal,
                                ),
                              ],
                            ],
                          ),
                        ),
                        if (user.isAdmin) ...[
                          const KilimBand(),
                          for (final (heading, group) in _staffGroups)
                            if (group.any(sections.contains)) ...[
                              Padding(
                                padding: const EdgeInsets.fromLTRB(16, 16, 16, 6),
                                child: Semantics(
                                  header: true,
                                  child: Text(context.tr(heading), style: styles.labelSmall?.copyWith(color: Palette.saffron)),
                                ),
                              ),
                              for (final section in group)
                                if (sections.contains(section)) entry(section),
                            ],
                        ] else
                          for (final section in sections) entry(section),
                      ],
                    ),
                  ),
                ),
                item(Icons.logout, T.logOut, false, onLogout),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
