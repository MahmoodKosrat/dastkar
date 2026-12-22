/// The notification centre: the bell and one list for the Customer side and one for the Artisan
/// and applicant side. A tap opens the normal screen, which checks access itself. Message
/// notices are never marked read here: reading the conversation does that.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../messaging.dart';
import '../models.dart';
import '../notices.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'artisan_apply.dart' show ApplicationStatusScreen;
import 'artisan_studio.dart' show ArtisanStudio;
import 'chat.dart';
import 'custom_requests.dart';
import 'driver.dart';
import 'orders.dart' show OrderScreen, OrdersScreen, orderStatus;
import 'product_studio.dart' show MyProductsScreen, ProductScreen;
import 'profile.dart' show ProfileView;
import 'reporting.dart' show MyReportsScreen;
import 'reviews.dart' show MyReviewsScreen;
import 'shop_custom.dart';

void openNotifications(
  BuildContext context,
  Session session, {
  NoticeSide side = NoticeSide.customer,
  AppNotice? open,
}) => Navigator.of(context).push<void>(
  MaterialPageRoute(
    builder: (_) => NotificationsScreen(session: session, side: side, open: open),
  ),
);

/// The app bar bell: everything unread on every side.
class NotificationBell extends StatelessWidget {
  const NotificationBell({super.key, required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session.notices,
    builder: (context, _) {
      final counts = session.notices.counts;
      return IconButton(
        tooltip: context.tr(T.notifTitle),
        icon: unreadBadge(
          counts.total,
          const Icon(Icons.notifications_outlined),
        ),
        onPressed: () => openNotifications(
          context,
          session,
          // Opens where something is unread.
          side: NoticeSide.values.firstWhere((s) => counts.of(s) > 0, orElse: () => NoticeSide.customer),
        ),
      );
    },
  );
}

/// The icon, title and one line that name a notice. Nothing comes from the server but its kind
/// and, for orders and requests, their number.
(IconData, String, String) noticeText(BuildContext context, AppNotice n) =>
    _knownText(context, n) ??
    (
      Icons.notifications_outlined,
      context.tr(T.notifOther),
      context.tr(T.notifOtherText),
    );

/// Null for a kind this version of the app does not know: it is named generically and opens
/// nothing.
(IconData, String, String)? _knownText(BuildContext context, AppNotice n) {
  final kind = n.kind;
  final number = n.number ?? '';
  String t(T key) => context.tr(key);
  String order(String status) => t(orderStatus(status));
  (IconData, String, String)? entry(
    IconData icon,
    T title,
    String? line, [
    String? n,
  ]) => line == null ? null : (icon, context.tr(title, n), line);
  String? line(T? key) => key == null ? null : t(key);
  if (n.isMessage) {
    return entry(
      Icons.chat_bubble_outline,
      T.notifMessages,
      t(T.notifMessagesText),
    );
  }
  if (kind.startsWith('shop_order_')) {
    final key = switch (kind) {
      'shop_order_placed' => T.notifNewOrder,
      'shop_order_paid' => T.coPaid,
      'shop_order_expired' => T.crExpired,
      'shop_order_cancelled' => T.notifCustomerCancelled,
      'shop_order_admin' => T.notifAdminCancelled,
      'shop_order_driver_accepted' => T.notifShopAccepted,
      'shop_order_driver_declined' => T.notifShopDeclined,
      'shop_order_driver_released' => T.notifShopReleased,
      'shop_order_driver_revoked' => T.notifShopRevoked,
      'shop_order_collected' => T.notifShopCollected,
      'shop_order_delivered' => T.ordDelivered,
      'shop_order_delivery_failed' => T.evFailed,
      'shop_order_admin_offer' => T.notifShopAdminOffer,
      'shop_order_admin_withdraw' => T.actionDlvWithdrawn,
      'shop_order_admin_return' => T.actionDlvReturned,
      _ => null,
    };
    return entry(
      Icons.receipt_long_outlined,
      T.notifShopOrder,
      line(key),
      number,
    );
  }
  if (kind.startsWith('order_')) {
    final text = switch (kind) {
      'order_confirmed' => order('confirmed'),
      'order_preparing' => order('preparing'),
      'order_out' => order('out_for_delivery'),
      'order_ready' => order('ready_for_pickup'),
      'order_delivered' => order('delivered'),
      'order_rejected' => order('rejected'),
      'order_cancelled' => t(T.notifShopCancelled),
      'order_admin_cancelled' => t(T.notifAdminCancelled),
      'order_expired' => t(T.crExpired),
      'order_refunded' => t(T.coRefunded),
      'order_delivery_failed' => t(T.dlvCustFailed),
      'order_delivery_returned' => t(T.evReturned),
      'order_delivery_interrupted' => t(T.dlvCustInterrupted),
      _ => null,
    };
    return entry(Icons.shopping_bag_outlined, T.notifOrder, text, number);
  }
  if (kind.startsWith('delivery_')) {
    final key = switch (kind) {
      'delivery_offered' => T.notifDrvOffer,
      'delivery_withdrawn' => T.notifDrvWithdrawn,
      'delivery_cancelled' => T.notifDrvCancelled,
      'delivery_ready' => T.dlvReadyNow,
      'delivery_returned' => T.notifDrvReturned,
      'delivery_recorded' => T.evRecorded,
      'delivery_written_off' => T.notifDrvWrittenOff,
      _ => null,
    };
    return entry(Icons.local_shipping_outlined, T.notifDelivery, line(key), number);
  }
  if (kind.startsWith('shop_custom_') || kind.startsWith('custom_')) {
    final key = switch (kind) {
      'custom_quoted' => T.notifQuoted,
      'custom_quote_revised' => T.notifQuoteRevised,
      'custom_quote_withdrawn' => T.notifQuoteWithdrawn,
      'custom_quote_expired' ||
      'shop_custom_quote_expired' => T.notifQuoteExpired,
      'custom_declined' => T.crDeclined,
      'custom_expired' || 'shop_custom_expired' => T.crExpired,
      'shop_custom_new' => T.notifNewRequest,
      'shop_custom_quote_declined' => T.notifQuoteDeclined,
      'shop_custom_withdrawn' => T.notifRequestWithdrawn,
      _ => null,
    };
    return entry(Icons.brush_outlined, T.notifRequest, line(key), number);
  }
  const application = Icons.assignment_ind_outlined;
  const specialty = Icons.workspace_premium_outlined;
  const product = Icons.inventory_2_outlined;
  return switch (kind) {
    'application_approved' => entry(
      application,
      T.notifApplication,
      t(T.statusApproved),
    ),
    'application_rejected' => entry(
      application,
      T.notifApplication,
      t(T.statusRejected),
    ),
    'application_changes_requested' => entry(
      application,
      T.notifApplication,
      t(T.statusChanges),
    ),
    'specialty_approved' => entry(
      specialty,
      T.notifSpecialty,
      t(T.statusApproved),
    ),
    'specialty_rejected' => entry(
      specialty,
      T.notifSpecialty,
      t(T.statusRejected),
    ),
    'selling_restricted' => entry(
      Icons.block,
      T.notifSelling,
      t(T.notifRestricted),
    ),
    'selling_restored' => entry(
      Icons.storefront_outlined,
      T.notifSelling,
      t(T.notifRestored),
    ),
    'product_removed' => entry(product, T.notifProduct, t(T.notifRemoved)),
    'product_restored' => entry(
      product,
      T.notifProduct,
      t(T.notifProductRestored),
    ),
    // Review moderation and report closure (Stage 12.5): no text from the server, only the kind.
    'review_hidden' => entry(Icons.visibility_off_outlined, T.notifReviewHidden, t(T.notifReviewHiddenText)),
    'review_restored' => entry(Icons.visibility_outlined, T.notifReviewRestored, t(T.notifReviewRestoredText)),
    'report_closed' => entry(Icons.flag_outlined, T.notifReportClosed, t(T.notifReportClosedText)),
    _ => null,
  };
}

class NotificationsScreen extends StatefulWidget {
  const NotificationsScreen({
    super.key,
    required this.session,
    this.side = NoticeSide.customer,
    this.open,
  });

  final Session session;

  /// The list it opens on.
  final NoticeSide side;

  /// The notice a tapped push was about: opened once, as a tap on its row would.
  final AppNotice? open;

  @override
  State<NotificationsScreen> createState() => _NotificationsScreenState();
}

class _NotificationsScreenState extends State<NotificationsScreen>
    with SingleTickerProviderStateMixin {
  Session get session => widget.session;
  NotificationStore get store => session.notices;
  MessagingStore get messaging => session.messaging;
  late final int _epoch = store.epoch;
  late final List<NoticeSide> _sides = [
    NoticeSide.customer,
    NoticeSide.shop,
    if (session.user?.isDriver ?? false) NoticeSide.driver,
  ];
  late final TabController _tabs = TabController(
    length: _sides.length,
    vsync: this,
    initialIndex: _sides.contains(widget.side) ? _sides.indexOf(widget.side) : 0,
  );
  late final Poller _poller;
  ModalRoute<Object?>? _route;
  final _opened = <NoticeSide>{}; // sides already read in full
  bool _busy = false;
  bool _loadingMore = false;

  NoticeSide get _side => _sides[_tabs.index];

  @override
  void initState() {
    super.initState();
    store.watch(); // the tabs and "mark all" need the counts
    _poller = messaging.poll(_tick, () => noticeListEvery);
    _tabs.addListener(_switched);
    if (widget.open case final notice?) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(_open(notice));
      });
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _route = ModalRoute.of(context);
  }

  @override
  void dispose() {
    messaging.stop(_poller);
    store.unwatch();
    _tabs.dispose();
    super.dispose();
  }

  void _switched() {
    if (!_tabs.indexIsChanging) _poller.now();
  }

  /// Only the list in front is asked, and none while another screen covers it.
  Future<void> _tick() async {
    if (!(_route?.isCurrent ?? true) || _epoch != store.epoch) return;
    final side = _side;
    await store.refresh(side, full: !_opened.contains(side));
    _opened.add(side);
    store.summaryNow();
  }

  void _say(ApiError error) {
    if (mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(errorText(context, error))));
    }
  }

  Future<void> _reload(NoticeSide side) async {
    try {
      await store.refresh(side, full: true);
      store.summaryNow(); // through its poller: never a second summary request beside it
    } on ApiError {
      // The list shows the failure itself.
    }
  }

  Future<void> _markAll(NoticeSide side) async {
    setState(() => _busy = true);
    try {
      await store.markAllRead(side);
    } on ApiError catch (error) {
      _say(error);
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _more(NoticeSide side) async {
    setState(() => _loadingMore = true);
    try {
      await store.loadMore(side);
    } on ApiError catch (error) {
      _say(error);
    }
    if (mounted) setState(() => _loadingMore = false);
  }

  Future<void> _mark(AppNotice n) async {
    try {
      await store.markRead(n);
    } on ApiError catch (error) {
      _say(error);
    }
  }

  Future<void> _show(Widget page) async {
    await Navigator.of(context)
        .push<void>(MaterialPageRoute(builder: (_) => page));
    if (mounted) _poller.now(); // what happened there may have changed the list
  }

  Future<void> _gone() => showDialog<void>(
    context: context,
    builder: (dialog) => AlertDialog(
      title: Text(context.tr(T.notifGoneTitle)),
      content: Text(context.tr(T.notifGoneText)),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(dialog).pop(),
          child: Text(context.tr(T.notifOk)),
        ),
      ],
    ),
  );

  /// Opens [page] only if the server still shows the target to this account.
  Future<void> _ifThere(Future<Object?> Function() fetch, Widget page) async {
    try {
      await fetch();
    } on ApiError catch (error) {
      if (!mounted || _epoch != store.epoch) return;
      if (error.status == 403 || error.status == 404) {
        await _gone();
      } else {
        _say(error);
      }
      return;
    }
    if (mounted && _epoch == store.epoch) await _show(page);
  }

  Future<void> _open(AppNotice n) async {
    final api = session.api;
    final artisan = session.user?.isArtisan ?? false;
    final id = n.targetId;
    final kind = n.kind;
    if (n.canMarkRead && !n.read) {
      unawaited(store.markRead(n).catchError((_) {}));
    }
    if (_knownText(context, n) == null) {
      return; // a kind this app does not know leads nowhere
    }
    if (n.isMessage) {
      // Nothing is read by the tap: the conversation acknowledges what it shows.
      await _show(
        n.targetRef == null
            ? InboxScreen(session: session, shop: n.shop)
            : ChatScreen(
                session: session,
                target: ChatTarget.conversation(n.targetRef!, shop: n.shop),
              ),
      );
    } else if (kind.startsWith('delivery_')) {
      if (!(session.user?.isDriver ?? false)) {
        await _gone(); // these screens belong to the Driver role
      } else if (id == null) {
        await _show(_workspace()); // withdrawn, revoked or cancelled: nothing of that one to show
      } else {
        await _ifThere(() => api.driverDelivery(id), DriverDeliveryScreen(session: session, id: id));
      }
    } else if (kind.startsWith('order_')) {
      id == null
          ? await _show(OrdersScreen(session: session))
          : await _ifThere(
              () => api.order(id),
              OrderScreen(session: session, id: id),
            );
    } else if (kind.startsWith('custom_')) {
      id == null
          ? await _show(CustomRequestsScreen(session: session))
          : await _ifThere(
              () => api.customRequest(id),
              CustomRequestScreen(session: session, id: id),
            );
    } else if (kind == 'review_hidden' || kind == 'review_restored') {
      // Only the reader's own reviews are listed there, so a notice whose target is not theirs shows nothing of it.
      await _show(MyReviewsScreen(session: session));
    } else if (kind == 'report_closed') {
      await _show(MyReportsScreen(session: session));
    } else if (kind.startsWith('application_')) {
      await _show(ApplicationStatusScreen(session: session));
    } else if (kind.startsWith('shop_') ||
        kind.startsWith('product_') ||
        kind.startsWith('specialty_') ||
        kind.startsWith('selling_')) {
      if (!artisan) {
        await _gone(); // these screens belong to the Artisan role
      } else if (kind.startsWith('shop_order_')) {
        id == null
            ? await _show(OrdersScreen(session: session, artisan: true))
            : await _ifThere(
                () => api.shopOrder(id),
                OrderScreen(session: session, id: id, artisan: true),
              );
      } else if (kind.startsWith('shop_custom_')) {
        id == null
            ? await _show(ShopCustomRequestsScreen(session: session))
            : await _ifThere(
                () => api.shopCustomRequest(id),
                ShopCustomRequestScreen(session: session, id: id),
              );
      } else if (kind.startsWith('product_')) {
        id == null
            ? await _show(MyProductsScreen(session: session))
            : await _ifThere(
                () => api.product(id),
                ProductScreen(session: session, id: id),
              );
      } else {
        await _show(_studio());
      }
    }
  }

  Widget _workspace() => Builder(
    builder: (context) => Scaffold(
      appBar: AppBar(title: Text(context.tr(T.deliveries))),
      body: SafeArea(
        top: false,
        child: DriverHome(session: session, onProfile: () => Navigator.of(context).push<void>(_profilePage())),
      ),
    ),
  );

  Route<void> _profilePage() => MaterialPageRoute(
    builder: (context) => Scaffold(
      appBar: AppBar(title: Text(context.tr(T.profile))),
      body: SafeArea(top: false, child: ProfileView(session: session)),
    ),
  );

  Widget _studio() => Builder(
    builder: (context) => Scaffold(
      appBar: AppBar(title: Text(context.tr(T.artisanStudio))),
      body: SafeArea(
        top: false,
        child: ArtisanStudio(session: session, onProfile: () => Navigator.of(context).push<void>(_profilePage())),
      ),
    ),
  );

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: store,
    builder: (context, _) {
      Widget tab(T label, int unread) => Tab(
        child: Row(
          mainAxisSize: MainAxisSize.min,
          spacing: 8,
          children: [
            Flexible(
              child: Text(context.tr(label), overflow: TextOverflow.ellipsis),
            ),
            if (unread > 0) Badge(label: Text('$unread')),
          ],
        ),
      );
      return Scaffold(
        appBar: AppBar(
          title: Text(context.tr(T.notifTitle)),
          bottom: TabBar(
            labelPadding: const EdgeInsets.symmetric(horizontal: 4), // three tabs fit a narrow phone
            controller: _tabs,
            tabs: [
              for (final side in _sides)
                tab(
                  switch (side) {
                    NoticeSide.customer => T.customer,
                    NoticeSide.shop => T.artisan,
                    NoticeSide.driver => T.driver,
                  },
                  store.counts.of(side),
                ),
            ],
          ),
        ),
        body: SafeArea(
          top: false,
          child: _epoch != store.epoch
              ? const SizedBox.shrink()
              : TabBarView(
                  controller: _tabs,
                  children: [for (final side in _sides) _feed(context, side)],
                ),
        ),
      );
    },
  );

  Widget _feed(BuildContext context, NoticeSide side) {
    final box = store.feed(side);
    final styles = Theme.of(context).textTheme;
    return RefreshIndicator(
      onRefresh: () => _reload(side),
      child: PageBody(
        maxWidth: 720,
        padding: 16,
        physics: const AlwaysScrollableScrollPhysics(), // a short list can still be pulled down
        children: [
          if (box.error != null && box.loaded)
            Notice.error(errorText(context, box.error!)),
          Text(context.tr(T.notifMessagesNote), style: styles.bodySmall),
          Align(
            alignment: AlignmentDirectional.centerEnd,
            child: TextButton.icon(
              onPressed: _busy || store.counts.markable(side) <= 0
                  ? null
                  : () => _markAll(side),
              icon: const Icon(Icons.done_all),
              label: Text(context.tr(T.notifMarkAll)),
            ),
          ),
          if (!box.loaded)
            box.error == null
                ? const Skeleton()
                : ErrorState(box.error!, onRetry: _poller.now)
          else if (box.rows.isEmpty)
            MessageState(
              icon: Icons.notifications_none,
              title: context.tr(T.notifEmpty),
            )
          else
            for (final n in box.rows) _row(context, n),
          if (box.next != null)
            Center(
              child: OutlinedButton(
                onPressed: _loadingMore ? null : () => _more(side),
                child: Text(context.tr(T.loadMore)),
              ),
            ),
        ],
      ),
    );
  }

  Widget _row(BuildContext context, AppNotice n) {
    final styles = Theme.of(context).textTheme;
    final (icon, title, text) = noticeText(context, n);
    return Card(
      key: ValueKey(n.id),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => _open(n),
        child: Padding(
          padding: const EdgeInsetsDirectional.fromSTEB(14, 12, 6, 12),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 12,
            children: [
              Badge(
                isLabelVisible: !n.read,
                smallSize: 10,
                child: Icon(
                  icon,
                  color: n.read ? Palette.muted : Palette.primary,
                ),
              ),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 2,
                  children: [
                    Text(
                      title,
                      style: n.read
                          ? styles.titleSmall
                          : styles.titleSmall?.copyWith(
                              fontWeight: FontWeight.w700,
                            ),
                    ),
                    Text(text, style: styles.bodyMedium),
                    Text(
                      ltr(formatDateTime(n.activityAt)),
                      style: styles.bodySmall,
                    ),
                    if (!n.read)
                      Semantics(
                        label: context.tr(T.chatUnread),
                        child: const SizedBox.shrink(),
                      ),
                  ],
                ),
              ),
              if (!n.read && n.canMarkRead)
                PopupMenuButton<void>(
                  itemBuilder: (_) => [
                    PopupMenuItem<void>(
                      onTap: () => _mark(n),
                      child: Text(context.tr(T.chatMarkRead)),
                    ),
                  ],
                ),
            ],
          ),
        ),
      ),
    );
  }
}
