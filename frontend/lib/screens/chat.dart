/// Messages: the two inboxes, one conversation with its composer, and the buttons that lead
/// there. The server decides who may read or write; this screen never names a Customer to a shop
/// and marks nothing read that was not on screen.
library;

import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../messaging.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'custom_requests.dart' show CustomRequestScreen, requestStatus;
import 'marketplace.dart' show signInPrompt;
import 'orders.dart' show OrderScreen, orderStatus;
import 'product_public.dart' show PublicProductScreen, iqd;
import 'shop.dart' show ShopScreen;
import 'shop_custom.dart' show ShopCustomRequestScreen;

/// The translated reason for a refusal; the server's English is never shown.
String chatError(BuildContext context, ApiError error) {
  bool field(String name, String code) =>
      error.fieldCodes[name]?.contains(code) ?? false;
  final key = switch (error.code) {
    'conversation_closed' => T.chatErrClosed,
    'read_only' => T.chatErrReadOnly,
    'awaiting_reply' => T.chatErrAwaiting,
    'message_limit' => T.chatErrLimit,
    'conversation_limit' => T.chatErrStartLimit,
    'idempotency_conflict' => T.chatErrKey,
    'try_again' => T.chatErrBusy,
    'not_found' => T.chatGone,
    _ when field('shop', 'own_shop') => T.chatErrOwnShop,
    _ when field('body', 'invalid_characters') => T.chatBadChars,
    _ when field('body', 'required') => T.chatNeedText,
    _ when field('body', 'too_long') => T.chatTooLong,
    _
        when error.fieldCodes.containsKey('order') ||
            error.fieldCodes.containsKey('product') =>
      T.chatErrReference,
    _ => null,
  };
  if (key == null) return errorText(context, error);
  return context.tr(key, key == T.chatTooLong ? chatMaxLength : null);
}

/// The direction of a person's own words, from the first letter; null leaves the screen's.
TextDirection? directionOf(String text) {
  final letter = RegExp(r'\p{L}', unicode: true).firstMatch(text)?[0];
  if (letter == null) return null;
  final c = letter.codeUnitAt(0);
  return (c >= 0x0590 && c <= 0x08FF) || (c >= 0xFB1D && c <= 0xFEFF)
      ? TextDirection.rtl
      : TextDirection.ltr;
}

/// What the other side is called. The shop only ever sees "Customer" and this conversation's code.
String chatName(
  BuildContext context, {
  required bool shop,
  required String? name,
  required String code,
}) => shop ? context.tr(T.chatCustomer, code) : name ?? code;

/// A count of unread conversations on an icon.
Widget unreadBadge(int count, Widget child) =>
    Badge(isLabelVisible: count > 0, label: Text('$count'), child: child);

void openInbox(BuildContext context, Session session, {bool shop = false}) =>
    Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => InboxScreen(session: session, shop: shop),
      ),
    );

Future<void> openChat(
  BuildContext context,
  Session session,
  ChatTarget target,
) => Navigator.of(context).push<void>(
  MaterialPageRoute(
    builder: (_) => ChatScreen(session: session, target: target),
  ),
);

/// A product or an order to mention with the next message.
typedef ChatAttach = ({bool product, int id, String label});

/// Where a conversation screen starts from: a conversation, or what would have one.
class ChatTarget {
  const ChatTarget.conversation(String this.ref, {required this.shop})
    : shopSlug = null,
      order = null,
      request = null,
      attach = null,
      title = null,
      canStart = true;
  const ChatTarget.shop(String this.shopSlug, {this.attach, this.title})
    : ref = null,
      order = null,
      request = null,
      shop = false,
      canStart = true;
  const ChatTarget.order(
    int this.order, {
    required this.shop,
    this.attach,
    this.title,
    this.canStart = true,
  }) : ref = null,
       shopSlug = null,
       request = null;
  const ChatTarget.request(
    int this.request, {
    required this.shop,
    this.title,
    this.canStart = true,
  }) : ref = null,
       shopSlug = null,
       order = null,
       attach = null;

  final String? ref;
  final String? shopSlug;
  final int? order;
  final int? request;
  final bool shop;
  final ChatAttach? attach;

  /// Shown while there is no conversation yet.
  final String? title;

  /// False where the server would refuse a first message: nothing is offered then.
  final bool canStart;
}

/// The way in from a product, a shop, an order or a request. Staff have no messaging.
class ChatButton extends StatelessWidget {
  const ChatButton({
    super.key,
    required this.session,
    required this.label,
    required this.target,
  });

  final Session session;
  final T label;
  final ChatTarget target;

  @override
  Widget build(BuildContext context) => (session.user?.isAdmin ?? false)
      ? const SizedBox.shrink()
      : OutlinedButton.icon(
          onPressed: () => session.user == null
              ? unawaited(
                  signInPrompt(
                    context,
                    session,
                    title: T.chatSignInTitle,
                    text: T.chatSignInText,
                  ),
                )
              : unawaited(openChat(context, session, target)),
          icon: const Icon(Icons.chat_bubble_outline),
          label: Text(context.tr(label)),
        );
}

// --- The inbox ------------------------------------------------------------------------------------------

class InboxScreen extends StatefulWidget {
  const InboxScreen({super.key, required this.session, this.shop = false});

  final Session session;
  final bool shop;

  @override
  State<InboxScreen> createState() => _InboxScreenState();
}

class _InboxScreenState extends State<InboxScreen> {
  MessagingStore get store => widget.session.messaging;
  late final int _epoch = store.epoch;
  late final Poller _poller;
  ModalRoute<Object?>? _route;
  bool _first = true;
  bool _loadingMore = false;

  @override
  void initState() {
    super.initState();
    _poller = store.poll(_tick, () => chatInboxEvery);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _route = ModalRoute.of(context);
  }

  @override
  void dispose() {
    store.stop(_poller);
    super.dispose();
  }

  Future<void> _tick() async {
    if (!(_route?.isCurrent ?? true) || _epoch != store.epoch) return;
    await store.refreshInbox(widget.shop, full: _first);
    _first = false;
  }

  Future<void> _reload() async {
    try {
      await store.refreshInbox(widget.shop, full: true);
    } on ApiError {
      // The inbox shows the failure itself.
    }
  }

  void _say(ApiError error) {
    if (mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(chatError(context, error))));
    }
  }

  Future<void> _more() async {
    setState(() => _loadingMore = true);
    try {
      await store.loadMore(widget.shop);
    } on ApiError catch (error) {
      _say(error);
    }
    if (mounted) setState(() => _loadingMore = false);
  }

  Future<void> _open(ChatTarget target) async {
    await openChat(context, widget.session, target);
    if (mounted) _poller.now();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: Text(context.tr(widget.shop ? T.chatShopTitle : T.chatTitle)),
    ),
    body: SafeArea(
      top: false,
      child: RefreshIndicator(
        onRefresh: _reload,
        child: ListenableBuilder(
          listenable: store,
          builder: (context, _) {
            final box = store.inbox(widget.shop);
            final pending = store.pending(widget.shop).toList();
            return PageBody(
              maxWidth: 720,
              // A short inbox can still be pulled down.
              physics: const AlwaysScrollableScrollPhysics(),
              children: _epoch != store.epoch
                  ? const []
                  : [
                      if (box.error != null && box.loaded)
                        Notice.error(chatError(context, box.error!)),
                      for (final p in pending)
                        PendingCard(
                          key: ObjectKey(p),
                          session: widget.session,
                          message: p,
                          onSent: (_) => _poller.now(),
                        ),
                      if (!box.loaded)
                        box.error == null
                            ? const Skeleton()
                            : ErrorState(box.error!, onRetry: _poller.now)
                      else if (box.rows.isEmpty && pending.isEmpty)
                        MessageState(
                          icon: Icons.chat_bubble_outline,
                          title: context.tr(T.chatEmpty),
                          text: context.tr(T.chatEmptyText),
                        )
                      else
                        for (final row in box.rows) _row(context, row),
                      if (box.next != null)
                        Center(
                          child: OutlinedButton(
                            onPressed: _loadingMore ? null : _more,
                            child: Text(context.tr(T.loadMore)),
                          ),
                        ),
                    ],
            );
          },
        ),
      ),
    ),
  );

  Widget _row(BuildContext context, ChatRow row) {
    final styles = Theme.of(context).textTheme;
    final unread = row.unreadCount > 0;
    return Card(
      key: ValueKey(row.ref),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () => _open(ChatTarget.conversation(row.ref, shop: row.shop)),
        child: Padding(
          padding: const EdgeInsetsDirectional.fromSTEB(14, 12, 6, 12),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 8,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 4,
                  children: [
                    Row(
                      spacing: 8,
                      children: [
                        Flexible(
                          child: Text(
                            chatName(
                              context,
                              shop: row.shop,
                              name: row.name,
                              code: row.code,
                            ),
                            style: styles.titleMedium,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        if (unread)
                          Semantics(
                            label: context.tr(T.chatUnread),
                            child: Badge(
                              backgroundColor: Palette.primary,
                              label: Text('${row.unreadCount}'),
                            ),
                          ),
                      ],
                    ),
                    Text(
                      context.tr(
                        row.custom ? T.chatCustomContext : T.chatGeneralContext,
                      ),
                      style: styles.bodySmall,
                    ),
                    Row(
                      spacing: 6,
                      children: [
                        if (row.lastFromMe)
                          Icon(
                            Icons.reply,
                            size: 16,
                            color: Palette.muted,
                            semanticLabel: context.tr(T.chatYou),
                          ),
                        Expanded(
                          child: Text(
                            row.preview,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            textDirection: directionOf(row.preview),
                            style: unread
                                ? styles.bodyMedium?.copyWith(
                                    fontWeight: FontWeight.w600,
                                  )
                                : styles.bodyMedium,
                          ),
                        ),
                      ],
                    ),
                    Wrap(
                      spacing: 8,
                      runSpacing: 4,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        Text(
                          ltr(formatDateTime(row.lastActivity)),
                          style: styles.bodySmall,
                        ),
                        if (row.closedByMe || row.closedByOther)
                          Tag(
                            context.tr(T.chatClosed),
                            tone: Tone.neutral,
                            icon: Icons.lock_outline,
                          )
                        else if (!row.writable)
                          Tag(
                            context.tr(T.chatReadOnly),
                            tone: Tone.neutral,
                            icon: Icons.visibility_outlined,
                          ),
                      ],
                    ),
                  ],
                ),
              ),
              if (unread)
                PopupMenuButton<void>(
                  itemBuilder: (_) => [
                    PopupMenuItem<void>(
                      onTap: () async {
                        try {
                          await store.markRead(row);
                        } on ApiError catch (error) {
                          _say(error);
                        }
                      },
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

/// A message whose answer never arrived: send it again under the same key, or drop it.
class PendingCard extends StatefulWidget {
  const PendingCard({
    super.key,
    required this.session,
    required this.message,
    required this.onSent,
    this.onEdit,
  });

  final Session session;
  final PendingMessage message;
  final ValueChanged<ChatSent> onSent;

  /// Puts a refused text back into a composer, where there is one.
  final VoidCallback? onEdit;

  @override
  State<PendingCard> createState() => _PendingCardState();
}

class _PendingCardState extends State<PendingCard> {
  ApiError? _error;

  Future<void> _again() async {
    final store = widget.session.messaging;
    final onSent = widget.onSent;
    setState(() => _error = null);
    try {
      final sent = await store.sendAgain(widget.message);
      if (sent != null) onSent(sent);
    } on ApiError catch (error) {
      if (mounted) setState(() => _error = error);
    }
  }

  Future<void> _discard() async {
    final store = widget.session.messaging;
    final key = widget.message.key;
    final yes = await confirm(
      context,
      title: context.tr(T.chatDiscardQ),
      // A refused message never arrived, so there is nothing to warn about.
      text: widget.message.refused ? null : context.tr(T.chatDiscardText),
      action: context.tr(T.chatDiscard),
      keep: context.tr(T.cancel),
      icon: Icons.delete_outline,
    );
    if (yes) store.discard(key);
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.message;
    return Section(
      title: context.tr(
        p.sending
            ? T.chatSending
            : p.refused
            ? T.chatNotSentTitle
            : T.chatPendingTitle,
      ),
      children: [
        // A refused text is shown whole and can be copied.
        if (p.refused)
          SelectableText(p.text, textDirection: directionOf(p.text))
        else
          Text(
            p.text,
            maxLines: 4,
            overflow: TextOverflow.ellipsis,
            textDirection: directionOf(p.text),
          ),
        if (_error != null) Notice.error(chatError(context, _error!)),
        BusyButton(
          label: context.tr(T.chatSendAgain),
          busy: p.sending,
          onPressed: _again,
        ),
        if (p.refused && widget.onEdit != null)
          OutlinedButton(
            onPressed: p.sending ? null : widget.onEdit,
            child: Text(context.tr(T.edit)),
          ),
        TextButton(
          onPressed: p.sending ? null : _discard,
          child: Text(context.tr(T.chatDiscard)),
        ),
      ],
    );
  }
}

// --- One conversation ---------------------------------------------------------------------------------

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, required this.session, required this.target});

  final Session session;
  final ChatTarget target;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  Session get session => widget.session;
  ChatTarget get target => widget.target;
  MessagingStore get store => session.messaging;
  late final int _epoch = store.epoch;

  ChatController? _chat;
  Poller? _poller;
  ModalRoute<Object?>? _route;
  ApiError? _lookupError;
  bool _looking = false;

  final _text = TextEditingController();
  final _scroll = ScrollController();
  final _viewKey = GlobalKey();
  final _centerKey = GlobalKey();
  final _bubbles = <int, GlobalKey>{};
  ChatAttach? _attach;
  ApiError? _sendError;
  bool _sending = false;

  /// Fixed when the messages first appear: older ones grow upwards from here, newer downwards.
  int? _anchor;

  /// The anchor is at the top: the first unread message opens there.
  bool _fromTop = false;
  int _last = 0;
  bool _atBottom = true;

  @override
  void initState() {
    super.initState();
    _attach = target.attach;
    _text.addListener(_typed);
    store.addListener(
      _rebuild,
    ); // unconfirmed messages come and go in the store
    if (target.ref != null) {
      _show(target.ref!);
    } else {
      unawaited(_lookup());
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _route = ModalRoute.of(context);
    _checkAfterFrame(); // the keyboard or the screen changed what is visible
  }

  @override
  void dispose() {
    store.stop(_poller);
    store.removeListener(_rebuild);
    _chat?.removeListener(_changed);
    _chat?.dispose();
    _text.dispose();
    _scroll.dispose();
    super.dispose();
  }

  bool get _mine => mounted && _epoch == store.epoch;

  void _rebuild() {
    if (mounted) setState(() {});
  }

  Future<void> _lookup() async {
    if (_looking) return;
    _looking = true;
    setState(() => _lookupError = null);
    try {
      final found = await session.api.chatLookup(
        shopSlug: target.shopSlug,
        order: target.order,
        request: target.request,
      );
      if (_mine && found != null) _show(found.ref);
    } on ApiError catch (error) {
      if (_mine) setState(() => _lookupError = error);
    }
    _looking = false;
    if (mounted) setState(() {});
  }

  void _show(String ref) {
    final chat = ChatController(store, ref, shop: target.shop)
      ..addListener(_changed);
    _chat = chat;
    _poller = store.poll(_tick, () => chat.interval);
  }

  /// Nothing is asked while another screen covers this one.
  Future<void> _tick() async {
    final chat = _chat;
    if (chat == null || !_mine || !(_route?.isCurrent ?? true)) return;
    await chat.refresh();
    _check();
  }

  void _changed() {
    if (!mounted) return;
    final chat = _chat!;
    if (chat.gone) store.stop(_poller);
    // What a custom conversation may mention is only its own request.
    if (chat.header?.custom ?? false) _attach = null;
    final last = chat.messages.lastOrNull?.seq ?? 0;
    // Opening places the list; only later messages may move it.
    final first = _anchor == null;
    if (first && chat.messages.isNotEmpty) {
      _anchor = chat.unreadFrom ?? last + 1;
      _fromTop = chat.unreadFrom != null;
    }
    final follow = !first && _atBottom && last > _last;
    _last = last;
    setState(() {});
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      if (follow) _toBottom();
      if (first && _scroll.hasClients) {
        // Everything unread fits on the screen: rest it at the bottom, with what came before above.
        if (_fromTop && _scroll.position.maxScrollExtent <= 0) {
          setState(() {
            _anchor = last + 1;
            _fromTop = false;
          });
          _checkAfterFrame();
        }
        _atBottom =
            _scroll.position.pixels >= _scroll.position.maxScrollExtent - 48;
      }
      _check();
    });
  }

  void _toBottom() {
    if (_scroll.hasClients) _scroll.jumpTo(_scroll.position.maxScrollExtent);
  }

  void _typed() {
    if (_chat?.touched() ?? false) _poller?.now();
    setState(() {});
  }

  bool _scrolled(ScrollNotification notification) {
    final metrics = notification.metrics;
    if (metrics.axis != Axis.vertical) return false;
    _atBottom = metrics.pixels >= metrics.maxScrollExtent - 48;
    if (_chat?.touched() ?? false) _poller?.now();
    _checkAfterFrame(); // a scroll can be reported while the list is still being laid out
    return false;
  }

  /// Each call gets its own check: one already waiting may run before the next layout.
  void _checkAfterFrame() => WidgetsBinding.instance
    ..addPostFrameCallback((_) => _check())
    ..ensureVisualUpdate();

  /// Reports the incoming messages a person can actually see now.
  void _check() {
    final chat = _chat;
    final life = WidgetsBinding.instance.lifecycleState;
    // Behind a system panel or in the app switcher nothing is being read.
    if (life != null && life != AppLifecycleState.resumed) return;
    if (!_mine ||
        chat == null ||
        !store.foreground ||
        !(_route?.isCurrent ?? true)) {
      return;
    }
    final view = _viewKey.currentContext?.findRenderObject();
    if (view is! RenderBox || !view.hasSize) return;
    final seen = <int>[];
    for (final m in chat.messages) {
      if (m.mine) continue;
      final box = _bubbles[m.seq]?.currentContext?.findRenderObject();
      if (box is! RenderBox || !box.attached || !box.hasSize) continue;
      final top = box.localToGlobal(Offset.zero, ancestor: view).dy;
      final bottom = top + box.size.height;
      final shown =
          (bottom < view.size.height ? bottom : view.size.height) -
          (top > 0 ? top : 0);
      final whole = box.size.height < view.size.height
          ? box.size.height
          : view.size.height;
      // With the keyboard up and only a sliver of list left, a tall message is not being read.
      final squeezed =
          MediaQuery.viewInsetsOf(context).bottom > 0 && view.size.height < 96;
      final need = squeezed ? box.size.height : whole;
      if (shown > 0 && shown >= need * 0.6) seen.add(m.seq);
    }
    if (seen.isNotEmpty) chat.seen(seen);
  }

  // --- Sending ---------------------------------------------------------------

  String get _sendTarget => chatTarget(
    ref: _chat?.ref,
    shopSlug: target.shopSlug,
    order: target.order,
    request: target.request,
  );

  Map<String, Object?> _body(String text) {
    final attach = _attach;
    return {
      if (_chat == null) ...{
        'kind': target.request != null ? 'custom' : 'shop',
        'shop': ?target.shopSlug,
        'order': ?target.order,
        'request': ?target.request,
      },
      'body': text,
      // An order is its own reference when the message is the one that starts from it.
      if (attach != null && !(_chat == null && target.order != null))
        attach.product ? 'product' : 'order': attach.id,
    };
  }

  Future<void> _send() async {
    final text = _text.text.trim();
    if (_sending || text.isEmpty || text.runes.length > chatMaxLength) return;
    final body = _body(text);
    // A refused text being sent again from the field needs no second copy. A different message
    // leaves it where it is.
    for (final p in store.entriesFor(_sendTarget).toList()) {
      if (p.refused && mapEquals(p.body, body)) store.discard(p.key);
    }
    var pending = store.pendingFor(_sendTarget);
    if (pending != null && !mapEquals(pending.body, body)) {
      final yes = await confirm(
        context,
        title: context.tr(T.chatEditedQ),
        text: context.tr(T.chatEditedText),
        action: context.tr(T.chatSendNew),
        keep: context.tr(T.cancel),
        icon: Icons.warning_amber_outlined,
        destructive: false,
      );
      if (!yes || !_mine) return;
      store.discard(pending.key);
      pending = null;
    }
    final message =
        pending ?? store.draft(shop: target.shop, ref: _chat?.ref, body: body);
    setState(() {
      _sending = true;
      _sendError = null;
    });
    _atBottom = true;
    try {
      // Only while the field still shows these words may a refusal drop the stored copy.
      bool held() => _mine && _text.text.trim() == message.text;
      final sent = pending == null
          ? await store.submit(message, composer: held)
          : await store.sendAgain(message, composer: held);
      if (_mine && sent != null) await _accepted(sent, message.text);
    } on ApiError catch (error) {
      if (_mine) {
        setState(() => _sendError = error);
        if (error.status == 409) _poller?.now(); // the header may say why
      }
    }
    if (mounted) setState(() => _sending = false);
  }

  /// [typed] is what was sent; the server may have normalised it.
  Future<void> _accepted(ChatSent sent, String typed) async {
    if (_text.text.trim() == typed) _text.clear();
    _sendError = null;
    _attach = null;
    _atBottom = true;
    final chat = _chat;
    if (chat == null) {
      final ref = sent.conversation?.ref;
      if (ref != null) _show(ref);
    } else {
      await chat.accept(sent);
    }
    if (!mounted) return;
    final last = _chat?.messages.lastOrNull?.seq;
    // Anchored below the newest, offset zero is exactly the bottom, however far up the reader was.
    setState(() {
      if (_anchor != null && last != null) {
        _anchor = last + 1;
        _fromTop = false;
      }
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _scroll.hasClients) _scroll.jumpTo(0);
    });
  }

  Future<void> _close(bool closed) async {
    final chat = _chat!;
    if (closed) {
      final yes = await confirm(
        context,
        title: context.tr(T.chatCloseQ),
        text: context.tr(T.chatCloseText),
        action: context.tr(T.chatCloseAction),
        keep: context.tr(T.cancel),
        icon: Icons.lock_outline,
      );
      if (!yes || !_mine) return;
    }
    try {
      await chat.setClosed(closed);
    } on ApiError catch (error) {
      if (_mine) setState(() => _sendError = error);
    }
  }

  /// Active orders of this conversation, each confirmed by the server; the list shows numbers and
  /// states only, never who an order is for.
  Future<List<OrderSummary>> _activeOrders(ChatHeader header) async {
    final orders = header.shop
        ? [
            ...(await session.api.shopOrders('new')).results,
            ...(await session.api.shopOrders('active')).results,
          ]
        : (await session.api.orders(past: false))
              .results; // lookup tells which are this shop's
    final mine = <OrderSummary>[];
    // shortcut: the newest 15 are checked; others are reached from the order screen itself.
    for (final order
        in orders.where((o) => !o.custom && o.id != null).take(15)) {
      if ((await session.api.chatLookup(order: order.id))?.ref == header.ref) {
        mine.add(order);
      }
    }
    return mine;
  }

  Future<void> _chooseOrder(ChatHeader header) async {
    FocusManager.instance.primaryFocus?.unfocus();
    // Asked once: the sheet rebuilds often, and each search costs several requests.
    final search = _activeOrders(header);
    final chosen = await showModalBottomSheet<OrderSummary>(
      context: context,
      builder: (sheet) => SafeArea(
        child: FutureBuilder<List<OrderSummary>>(
          future: search,
          builder: (context, found) => switch (found) {
            AsyncSnapshot(hasError: true) => Padding(
              padding: const EdgeInsets.all(20),
              child: Notice.error(context.tr(T.loadFailed)),
            ),
            AsyncSnapshot(data: final orders?) when orders.isEmpty => Padding(
              padding: const EdgeInsets.all(20),
              child: Text(context.tr(T.chatNoOrders)),
            ),
            AsyncSnapshot(data: final orders?) => ListView(
              shrinkWrap: true,
              children: [
                for (final o in orders)
                  ListTile(
                    leading: const Icon(Icons.receipt_long_outlined),
                    title: Text(ltr(o.number!)),
                    subtitle: Text(context.tr(orderStatus(o.status))),
                    onTap: () => Navigator.of(sheet).pop(o),
                  ),
              ],
            ),
            _ => const Padding(
              padding: EdgeInsets.all(20),
              child: LinearProgressIndicator(),
            ),
          },
        ),
      ),
    );
    if (chosen != null && _mine) {
      setState(
        () => _attach = (
          product: false,
          id: chosen.id!,
          label: ltr(chosen.number!),
        ),
      );
    }
  }

  // --- The screen -------------------------------------------------------------

  @override
  Widget build(BuildContext context) {
    final chat = _chat;
    final header = chat?.header;
    final state = chat?.state;
    final title = header == null
        ? target.title ??
              context.tr(target.shop ? T.chatShopTitle : T.chatTitle)
        : chatName(
            context,
            shop: header.shop,
            name: header.name,
            code: header.code,
          );
    return Scaffold(
      appBar: AppBar(
        title: Text(title),
        actions: [
          if (state != null)
            PopupMenuButton<bool>(
              onSelected: _close,
              itemBuilder: (context) => [
                PopupMenuItem<bool>(
                  value: !state.closedByMe,
                  child: Text(
                    context.tr(
                      state.closedByMe ? T.chatReopen : T.chatCloseAction,
                    ),
                  ),
                ),
              ],
            ),
        ],
      ),
      body: SafeArea(
        top: false,
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 720),
            child: _epoch != store.epoch
                ? const SizedBox.shrink()
                : _content(context),
          ),
        ),
      ),
    );
  }

  Widget _scrollable(List<Widget> children) =>
      PageBody(padding: 16, children: children);

  Widget _content(BuildContext context) {
    final chat = _chat;
    if (chat == null) {
      if (_lookupError != null) {
        return _scrollable([
          ErrorState(_lookupError!, onRetry: () => unawaited(_lookup())),
        ]);
      }
      if (_looking) return _scrollable(const [Skeleton()]);
      return _draft(context);
    }
    if (chat.gone) {
      return _scrollable([
        MessageState(
          icon: Icons.chat_bubble_outline,
          tone: Tone.neutral,
          title: context.tr(T.chatGone),
        ),
      ]);
    }
    final header = chat.header;
    final state = chat.state;
    if (header == null || state == null) {
      return _scrollable([
        chat.error == null
            ? const Skeleton()
            : ErrorState(chat.error!, onRetry: () => _poller?.now()),
      ]);
    }
    final closed = state.closedByMe || state.closedByOther;
    final orderOnly = !closed && !header.writable && header.orderException;
    final canWrite = !closed && (header.writable || orderOnly);
    return _layout(
      above: [
        // With the keyboard up on a small screen the messages need the room.
        if (!_cramped(context)) _context(context, header),
        if (chat.error != null) Notice.error(chatError(context, chat.error!)),
      ],
      body: _messages(context, chat, header),
      below: [
        if (state.closedByMe) ...[
          Notice(context.tr(T.chatClosedByMe), tone: Tone.saffron),
          OutlinedButton(
            onPressed: () => _close(false),
            child: Text(context.tr(T.chatReopen)),
          ),
        ] else if (state.closedByOther)
          Notice(context.tr(T.chatClosedByOther), tone: Tone.saffron)
        else if (orderOnly) ...[
          Notice(context.tr(T.chatOrderOnly), tone: Tone.saffron),
          if (_attach?.product != false)
            OutlinedButton.icon(
              onPressed: () => _chooseOrder(header),
              icon: const Icon(Icons.receipt_long_outlined),
              label: Text(context.tr(T.chatChooseOrder)),
            ),
        ] else if (!header.writable)
          Notice(
            context.tr(_readOnly(header.readOnlyReason)),
            tone: Tone.saffron,
          ),
        ..._pendingCards(editable: canWrite),
        if (canWrite)
          _composer(context, ready: !orderOnly || _attach?.product == false),
      ],
    );
  }

  bool _cramped(BuildContext context) {
    final media = MediaQuery.of(context);
    return media.viewInsets.bottom > 0 &&
        media.size.height - media.viewInsets.bottom < 400;
  }

  static T _readOnly(String? reason) => switch (reason) {
    'participant_unavailable' => T.chatUnavailable,
    'shop_not_public' => T.chatShopHidden,
    'not_eligible' => T.chatNotEligible,
    'context_closed' => T.chatContextClosed,
    'conversation_closed' => T.chatErrClosed,
    _ => T.chatErrReadOnly,
  };

  Widget _draft(BuildContext context) => _layout(
    above: const [],
    body: _scrollable([
      MessageState(
        icon: Icons.chat_bubble_outline,
        title: context.tr(T.chatEmpty),
        text: context.tr(target.canStart ? T.chatStartHint : T.chatCannotStart),
      ),
    ]),
    below: [
      ..._pendingCards(editable: target.canStart),
      if (target.canStart) _composer(context, ready: true),
    ],
  );

  List<Widget> _pendingCards({required bool editable}) => [
    for (final p in store.entriesFor(_sendTarget))
      // While the composer is sending one, its own button shows that.
      if (!(_sending && p.sending))
        PendingCard(
          key: ObjectKey(p),
          session: session,
          message: p,
          onSent: (sent) => unawaited(_accepted(sent, p.text)),
          // Never over something else the person has started to write.
          onEdit: editable && _text.text.trim().isEmpty
              ? () {
                  _text.text = p.text;
                  store.discard(p.key);
                }
              : null,
        ),
  ];

  /// Context on top, messages in the middle, writing at the bottom. A small screen with the
  /// keyboard up scrolls the bottom part instead of overflowing.
  Widget _layout({
    required List<Widget> above,
    required Widget body,
    required List<Widget> below,
  }) => LayoutBuilder(
    builder: (context, box) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (above.isNotEmpty)
          ConstrainedBox(
            constraints: BoxConstraints(maxHeight: box.maxHeight * 0.25),
            child: PageBody(padding: 8, maxWidth: 720, children: above),
          ),
        Expanded(child: body),
        ConstrainedBox(
          constraints: BoxConstraints(maxHeight: box.maxHeight * 0.65),
          child: SingleChildScrollView(
            reverse: true,
            padding: const EdgeInsets.fromLTRB(12, 6, 12, 10),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 8,
              children: below,
            ),
          ),
        ),
      ],
    ),
  );

  Widget _context(BuildContext context, ChatHeader header) {
    final styles = Theme.of(context).textTheme;
    void push(Widget page) => unawaited(
      Navigator.of(context)
          .push<void>(MaterialPageRoute(builder: (_) => page))
          .then((_) => _poller?.now()),
    );
    return Wrap(
      spacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        if (header.custom) ...[
          Text(
            '${context.tr(T.chatCustomContext)} ${ltr(header.requestNumber!)} · ${context.tr(requestStatus(header.requestStatus!))}',
            style: styles.bodySmall,
          ),
          TextButton(
            onPressed: () => push(
              header.shop
                  ? ShopCustomRequestScreen(
                      session: session,
                      id: header.requestId!,
                    )
                  : CustomRequestScreen(
                      session: session,
                      id: header.requestId!,
                    ),
            ),
            child: Text(context.tr(T.chatViewRequest)),
          ),
          if (header.orderId != null)
            TextButton(
              onPressed: () => push(
                OrderScreen(
                  session: session,
                  id: header.orderId!,
                  artisan: header.shop,
                ),
              ),
              child: Text(context.tr(T.crViewOrder, header.orderNumber)),
            ),
        ] else ...[
          Text(context.tr(T.chatGeneralContext), style: styles.bodySmall),
          if (header.shopSlug != null)
            TextButton(
              onPressed: () =>
                  push(ShopScreen(session: session, slug: header.shopSlug!)),
              child: Text(context.tr(T.prodOpenShop)),
            ),
        ],
      ],
    );
  }

  Widget _messages(
    BuildContext context,
    ChatController chat,
    ChatHeader header,
  ) {
    final anchor = _anchor;
    if (anchor == null) return _scrollable(const [Skeleton()]);
    final before = [
      for (final m in chat.messages.reversed)
        if (m.seq < anchor) m,
    ];
    final from = [
      for (final m in chat.messages)
        if (m.seq >= anchor) m,
    ];
    Widget item(ChatMessage m) => Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
      child: _bubble(context, m, header),
    );
    return NotificationListener<ScrollNotification>(
      onNotification: _scrolled,
      child: CustomScrollView(
        key: _viewKey,
        controller: _scroll,
        center: _centerKey,
        anchor: _fromTop ? 0 : 1,
        slivers: [
          SliverList(
            delegate: SliverChildBuilderDelegate(
              (context, i) => i < before.length
                  ? item(before[i])
                  : Center(
                      child: TextButton(
                        onPressed: () async {
                          try {
                            await chat.older();
                          } on ApiError catch (error) {
                            if (_mine) setState(() => _sendError = error);
                          }
                        },
                        child: Text(context.tr(T.chatOlder)),
                      ),
                    ),
              childCount: before.length + (chat.hasOlder ? 1 : 0),
            ),
          ),
          SliverList(
            key: _centerKey,
            delegate: SliverChildBuilderDelegate(
              (context, i) => item(from[i]),
              childCount: from.length,
            ),
          ),
        ],
      ),
    );
  }

  Widget _bubble(BuildContext context, ChatMessage m, ChatHeader header) {
    final styles = Theme.of(context).textTheme;
    final who = m.mine
        ? context.tr(T.chatYou)
        : chatName(
            context,
            shop: header.shop,
            name: header.name,
            code: header.code,
          );
    return Align(
      alignment: m.mine
          ? AlignmentDirectional.centerEnd
          : AlignmentDirectional.centerStart,
      child: FractionallySizedBox(
        widthFactor: 0.86,
        child: Align(
          alignment: m.mine
              ? AlignmentDirectional.centerEnd
              : AlignmentDirectional.centerStart,
          child: Semantics(
            container: true,
            label: who,
            child: Container(
              key: _bubbles.putIfAbsent(m.seq, GlobalKey.new),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: m.mine ? Palette.primarySoft : Palette.surface,
                border: Border.all(color: Palette.line),
                borderRadius: BorderRadius.circular(14),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  if (m.reference != null)
                    _reference(context, m.reference!, header),
                  // A person's own words: plain text, in their own direction, never translated.
                  Text(m.body, textDirection: directionOf(m.body)),
                  Text(
                    ltr(formatDateTime(m.createdAt)),
                    style: styles.bodySmall,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  /// Only what the server says this viewer may see now; a card opens the normal, authorized screen.
  Widget _reference(
    BuildContext context,
    ChatReference reference,
    ChatHeader header,
  ) {
    if (!reference.available) {
      return Text(
        context.tr(reference.product ? T.chatProductGone : T.chatOrderGone),
        style: Theme.of(context).textTheme.bodySmall,
      );
    }
    final page = reference.product
        ? PublicProductScreen(session: session, id: reference.id!) as Widget
        : OrderScreen(
            session: session,
            id: reference.id!,
            artisan: header.shop,
          );
    return InkWell(
      onTap: () => unawaited(
        Navigator.of(context)
            .push<void>(MaterialPageRoute(builder: (_) => page))
            .then((_) => _poller?.now()),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: 8,
        children: [
          Icon(
            reference.product
                ? Icons.inventory_2_outlined
                : Icons.receipt_long_outlined,
            size: 18,
            color: Palette.primary,
          ),
          Flexible(
            child: Text(
              reference.product
                  ? '${reference.title}\n${iqd(context, reference.price!)}'
                  : '${ltr(reference.number!)} · ${context.tr(orderStatus(reference.status))}',
              style: Theme.of(context).textTheme.labelLarge
                  ?.copyWith(color: Palette.primary),
            ),
          ),
        ],
      ),
    );
  }

  Widget _composer(BuildContext context, {required bool ready}) {
    final styles = Theme.of(context).textTheme;
    final text = _text.text.trim();
    final length = text.runes.length;
    final over = length > chatMaxLength;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 6,
      children: [
        // Before a conversation exists, "not found" means this shop, order or request takes no new one.
        if (_sendError != null)
          Notice.error(
            _chat == null && _sendError!.status == 404
                ? context.tr(T.chatCannotStart)
                : chatError(context, _sendError!),
          ),
        if (_attach != null)
          Align(
            alignment: AlignmentDirectional.centerStart,
            child: InputChip(
              label: Text(
                '${context.tr(T.chatAbout)}: ${_attach!.label}',
                overflow: TextOverflow.ellipsis,
              ),
              // A conversation started from an order is about that order.
              onDeleted: _chat == null && target.order != null
                  ? null
                  : () => setState(() => _attach = null),
            ),
          ),
        Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          spacing: 8,
          children: [
            Expanded(
              child: TextField(
                controller: _text,
                minLines: 1,
                maxLines: 5,
                keyboardType: TextInputType.multiline,
                textDirection: directionOf(_text.text),
                decoration: InputDecoration(hintText: context.tr(T.chatWrite)),
              ),
            ),
            IconButton.filled(
              tooltip: context.tr(T.chatSend),
              onPressed: _sending || !ready || text.isEmpty || over
                  ? null
                  : _send,
              icon: _sending
                  ? SizedBox.square(
                      dimension: 20,
                      child: CircularProgressIndicator(
                        strokeWidth: 2.5,
                        semanticsLabel: context.tr(T.loading),
                      ),
                    )
                  : const Icon(Icons.send),
            ),
          ],
        ),
        if (over)
          Text(
            context.tr(T.chatTooLong, chatMaxLength),
            style: styles.bodySmall?.copyWith(color: Palette.danger),
          ),
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 8,
          children: [
            Expanded(
              child: Text(context.tr(T.chatPrivacy), style: styles.bodySmall),
            ),
            Text(
              ltr('$length/$chatMaxLength'),
              style: styles.bodySmall?.copyWith(
                color: over ? Palette.danger : null,
              ),
            ),
          ],
        ),
      ],
    );
  }
}
