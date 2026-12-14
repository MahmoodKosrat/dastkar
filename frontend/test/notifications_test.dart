/// The notification centre (Stage 10.5) against a fake server: the calls, the bell, both lists,
/// read state, where a tap leads, paging, sessions, polling and layout.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/models.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/notices.dart';
import 'package:dastkar/screens/artisan_apply.dart';
import 'package:dastkar/screens/chat.dart';
import 'package:dastkar/screens/custom_requests.dart';
import 'package:dastkar/screens/notifications.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/screens/shop_custom.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, tapText;
import 'custom_requests_test.dart' as cr show Server;
import 'fake_messaging.dart';
import 'fakes.dart';
import 'messaging_test.dart' show background, foreground, host, settle;
import 'orders_test.dart' as ord show Server;
import 'shop_custom_test.dart' show ShopServer;

Map<String, Object?> notice(
  int id,
  String kind, {
  bool shop = false,
  bool read = false,
  int? at,
  Map<String, Object?>? target,
  String? number,
}) => {
  'id': id,
  'kind': kind,
  'audience': shop ? 'shop' : 'customer',
  'created_at': '2026-12-13T09:00:00+03:00',
  'activity_at': DateTime.utc(
    2026,
    12,
    13,
    6,
  ).add(Duration(minutes: at ?? id)).toIso8601String(),
  'read': read,
  'can_mark_read': !kind.endsWith('message_new'),
  'target': target,
  'number': number,
};

/// Shaped like the documented `/api/notifications/` contract.
class FakeNotices {
  FakeNotices([List<Map<String, Object?>> rows = const []]) : rows = [...rows];

  List<Map<String, Object?>> rows;
  final log = <String>[];
  int pageSize = 20;
  bool down = false;
  Completer<void>? gate;

  /// Holds the next summary and list requests, then answers them with [held]: an answer that was
  /// computed before something changed.
  Completer<void>? hold;
  (Map<String, Object?>, List<Map<String, Object?>>)? held;

  int count(String prefix) => log.where((l) => l.startsWith(prefix)).length;

  Map<String, Object?> counts() {
    Map<String, int> side(String audience) {
      final unread = rows
          .where((r) => r['audience'] == audience && r['read'] == false)
          .toList();
      return {
        'unread': unread.length,
        'unread_messages': unread
            .where((r) => r['can_mark_read'] == false)
            .length,
      };
    }

    return {'customer': side('customer'), 'shop': side('shop')};
  }

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path.replaceFirst('/api/notifications/', '');
    log.add(
      '${r.method} $path${r.url.query.isEmpty ? '' : '?${r.url.query}'}${r.body.isEmpty ? '' : ' ${r.body}'}',
    );
    if (gate != null) await gate!.future;
    if (down) throw http.ClientException('offline');
    if (hold != null && r.method == 'GET') {
      final waiting = hold!;
      await waiting.future;
      if (held case (final counted, final listed)?) {
        return path == 'summary/'
            ? json(counted)
            : json({'results': listed, 'next': null});
      }
    }
    if (path == 'summary/') return json(counts());
    if (path == 'read/') {
      final audience = (jsonDecode(r.body) as Map<String, dynamic>)['audience'];
      rows = [
        for (final n in rows)
          n['audience'] == audience && n['can_mark_read'] == true
              ? {...n, 'read': true}
              : n,
      ];
      return json(counts());
    }
    if (path.endsWith('/read/')) {
      final id = int.parse(path.split('/').first);
      final found = rows.where((n) => n['id'] == id).firstOrNull;
      if (found == null) return failure('not_found', 404);
      if (found['can_mark_read'] == false) {
        return failure('message_notice', 409);
      }
      rows = [
        for (final n in rows) n['id'] == id ? {...n, 'read': true} : n,
      ];
      return json(rows.firstWhere((n) => n['id'] == id));
    }
    final audience = r.url.queryParameters['audience'];
    final all = rows.where((n) => n['audience'] == audience).toList()
      ..sort((a, b) {
        final time = (b['activity_at']! as String).compareTo(
          a['activity_at']! as String,
        );
        return time != 0 ? time : (b['id']! as int).compareTo(a['id']! as int);
      });
    final from = int.tryParse(r.url.queryParameters['cursor'] ?? '') ?? 0;
    final to = from + pageSize;
    return json({
      'results': all.skip(from).take(pageSize).toList(),
      'next': to < all.length ? '$to' : null,
    });
  }
}

Future<Session> signedIn(
  FakeNotices server, {
  FakeMessaging? messages,
  List<String> roles = const ['customer'],
  String language = 'en',
  Handler? other,
  MemoryStore? store,
}) {
  final chats = messages ?? FakeMessaging();
  return fakeSession(
    (r) async {
      final path = r.url.path;
      if (path.startsWith('/api/notifications/')) return server(r);
      if (path.startsWith('/api/messages/')) return chats(r);
      if (path == '/api/auth/logout/') return http.Response('', 204);
      if (other != null) return other(r);
      return failure('not_found', 404);
    },
    user: account(roles: roles, language: language),
    store: store,
  );
}

Future<void> centre(
  WidgetTester tester,
  Session session, {
  bool shop = false,
}) => host(tester, session, NotificationsScreen(session: session, side: shop ? NoticeSide.shop : NoticeSide.customer));

Future<void> finish(WidgetTester tester, Session session) async {
  await tester.pumpWidget(const SizedBox());
  session.notices.reset();
  session.messaging.reset();
  await tester.pump(const Duration(seconds: 1));
}

/// Unread notices have the heavier title.
bool bold(WidgetTester tester, String title) =>
    tester.widget<Text>(find.text(title)).style?.fontWeight == FontWeight.w700;

void main() {
  testWidgets('the four endpoints are called as documented', (tester) async {
    final server = FakeNotices([notice(1, 'order_confirmed')]);
    final session = await signedIn(server);
    server.log.clear();
    await session.api.notices(side: NoticeSide.customer);
    await session.api.notices(side: NoticeSide.shop, cursor: '20');
    expect((await session.api.noticeCounts()).customer, 1);
    expect((await session.api.readNotice(1)).read, isTrue);
    await session.api.readAllNotices(side: NoticeSide.shop);
    expect(server.log, [
      'GET ?audience=customer',
      'GET ?audience=shop&cursor=20',
      'GET summary/',
      'POST 1/read/',
      'POST read/ {"audience":"shop"}',
    ]);
    await finish(tester, session);
  });

  testWidgets(
    'the bell counts both sides and opens the one with something new',
    (tester) async {
      phone(tester);
      final server = FakeNotices([
        notice(1, 'product_removed', shop: true),
        notice(2, 'application_approved', shop: true),
      ]);
      final session = await signedIn(server, roles: ['customer', 'artisan']);
      await tester.pumpWidget(DastkarApp(session: session));
      await settle(tester);
      expect(
        find.descendant(
          of: find.byType(NotificationBell),
          matching: find.text('2'),
        ),
        findsOneWidget,
      );
      await tester.tap(find.byTooltip(T.notifTitle.en));
      await settle(tester);
      expect(
        find.text(T.notifRemoved.en),
        findsOneWidget,
        reason: 'opened on the Artisan side',
      );
      await finish(tester, session);
    },
  );

  testWidgets(
    'each side has its own list, with localized titles and unread marks',
    (tester) async {
      phone(tester);
      final server = FakeNotices([
        notice(1, 'order_confirmed', number: 'DK-000001'),
        notice(2, 'custom_quoted', number: 'CR-000002', read: true),
        notice(
          3,
          'message_new',
          target: {'type': 'conversation', 'ref': 'abc'},
        ),
        notice(4, 'shop_order_placed', shop: true, number: 'DK-000009'),
        notice(5, 'something_new', shop: true),
      ]);
      final session = await signedIn(server, roles: ['customer', 'artisan']);
      await centre(tester, session);
      expect(find.text('Order ${ltr('DK-000001')}'), findsOneWidget);
      expect(find.text(T.ordConfirmed.en), findsOneWidget);
      expect(find.text(T.notifQuoted.en), findsOneWidget);
      expect(find.text(T.notifMessages.en), findsOneWidget);
      expect(
        find.textContaining('DK-000009'),
        findsNothing,
        reason: 'the shop side is separate',
      );
      expect(bold(tester, 'Order ${ltr('DK-000001')}'), isTrue);
      expect(bold(tester, 'Custom request ${ltr('CR-000002')}'), isFalse);
      // Only the unread order notice can be marked: not the read one, never the message one.
      expect(find.byType(PopupMenuButton<void>), findsOneWidget);
      expect(find.text(T.notifMessagesNote.en), findsOneWidget);

      await tapText(tester, T.artisan.en);
      await settle(tester);
      expect(find.text('Shop order ${ltr('DK-000009')}'), findsOneWidget);
      expect(find.text(T.notifNewOrder.en), findsOneWidget);
      expect(
        find.text(T.notifOtherText.en),
        findsOneWidget,
        reason: 'an unknown kind has a safe fallback',
      );
      expect(find.textContaining('something_new'), findsNothing);
      await finish(tester, session);
    },
  );

  testWidgets('marking one and marking all never clear a message notice', (
    tester,
  ) async {
    phone(tester);
    final server = FakeNotices([
      notice(1, 'order_confirmed', number: 'A'),
      notice(2, 'order_ready', number: 'B'),
      notice(3, 'message_new', target: {'type': 'conversation', 'ref': 'abc'}),
      notice(4, 'shop_order_placed', shop: true),
    ]);
    final session = await signedIn(server, roles: ['customer', 'artisan']);
    await centre(tester, session);
    expect(session.notices.counts.customer, 3);
    await tester.tap(find.byType(PopupMenuButton<void>).first);
    await settle(tester);
    await tester.tap(find.text(T.chatMarkRead.en));
    await settle(tester);
    expect(session.notices.counts.customer, 2);
    await tapText(tester, T.notifMarkAll.en);
    await settle(tester);
    expect(server.log, contains('POST read/ {"audience":"customer"}'));
    expect(session.notices.counts.customer, 1);
    expect(session.notices.counts.customerMessages, 1);
    expect(
      session.notices.counts.shop,
      1,
      reason: 'the other side is untouched',
    );
    expect(bold(tester, T.notifMessages.en), isTrue);
    expect(
      tester
          .widget<TextButton>(
            find.ancestor(
              of: find.text(T.notifMarkAll.en),
              matching: find.byWidgetPredicate((w) => w is TextButton),
            ),
          )
          .onPressed,
      isNull,
      reason: 'nothing left that it could clear',
    );
    await finish(tester, session);
  });

  testWidgets(
    'a message notice opens the conversation, which is what reads it',
    (tester) async {
      phone(tester);
      final chats = FakeMessaging([
        FakeChat('abc')..receive('the private words'),
      ]);
      final server = FakeNotices([
        notice(
          1,
          'message_new',
          target: {'type': 'conversation', 'ref': 'abc'},
        ),
      ]);
      final session = await signedIn(server, messages: chats);
      await centre(tester, session);
      expect(find.textContaining('private'), findsNothing);
      expect(chats.posts, isEmpty);
      await tester.tap(find.text(T.notifMessages.en));
      // The real server marks the notice in the acknowledging transaction.
      server.rows = [
        for (final n in server.rows) {...n, 'read': true},
      ];
      await settle(tester);
      expect(find.byType(ChatScreen), findsOneWidget);
      expect(
        server.log.where((l) => l.startsWith('POST')),
        isEmpty,
        reason: 'the tap marks nothing',
      );
      expect(chats.posts, ['POST conversations/abc/read/']);
      tester.state<NavigatorState>(find.byType(Navigator)).pop();
      await tester.pumpAndSettle();
      await settle(tester);
      expect(session.notices.counts.customer, 0);
      expect(bold(tester, T.notifMessages.en), isFalse);
      await finish(tester, session);
    },
  );

  testWidgets('reading a conversation anywhere updates the bell at once', (
    tester,
  ) async {
    phone(tester);
    final chats = FakeMessaging([FakeChat('abc')..receive('hi')]);
    final server = FakeNotices([
      notice(1, 'message_new', target: {'type': 'conversation', 'ref': 'abc'}),
    ]);
    final session = await signedIn(server, messages: chats);
    await tester.pumpWidget(DastkarApp(session: session));
    await settle(tester);
    server.log.clear();
    unawaited(
      openChat(
        tester.element(find.byType(NavigationBar)),
        session,
        const ChatTarget.conversation('abc', shop: false),
      ),
    );
    server.rows = [
      for (final n in server.rows) {...n, 'read': true},
    ];
    await settle(tester);
    expect(
      server.count('GET summary/'),
      greaterThanOrEqualTo(1),
      reason: 'well before the next minute',
    );
    expect(session.notices.counts.total, 0);
    await finish(tester, session);
  });

  testWidgets('each notice opens its own screen', (tester) async {
    phone(tester);
    Future<http.Response> pages(http.Request r) async {
      final path = r.url.path;
      if (path == '/api/orders/7/' || path == '/api/artisans/orders/7/') {
        return json({...ord.Server().order(), 'actions': <String>[]});
      }
      if (path == '/api/custom/requests/5/') {
        return json((cr.Server()..status = 'submitted').request());
      }
      if (path == '/api/custom/shop/requests/5/') {
        return json(ShopServer().request());
      }
      if (path.startsWith('/api/orders/') ||
          path.startsWith('/api/artisans/orders/') ||
          path.startsWith('/api/custom/')) {
        return json(page([]));
      }
      return failure('not_found', 404);
    }

    final cases = <(Map<String, Object?>, Type)>[
      (
        notice(1, 'order_ready', target: {'type': 'order', 'id': 7}),
        OrderScreen,
      ),
      (notice(2, 'order_ready'), OrdersScreen),
      (
        notice(3, 'custom_quoted', target: {'type': 'custom_request', 'id': 5}),
        CustomRequestScreen,
      ),
      (notice(4, 'custom_expired'), CustomRequestsScreen),
      (
        notice(
          5,
          'shop_order_placed',
          shop: true,
          target: {'type': 'order', 'id': 7},
        ),
        OrderScreen,
      ),
      (notice(6, 'shop_order_paid', shop: true), OrdersScreen),
      (
        notice(
          7,
          'shop_custom_new',
          shop: true,
          target: {'type': 'custom_request', 'id': 5},
        ),
        ShopCustomRequestScreen,
      ),
      (
        notice(8, 'shop_custom_withdrawn', shop: true),
        ShopCustomRequestsScreen,
      ),
      (notice(9, 'application_rejected', shop: true), ApplicationStatusScreen),
      (notice(10, 'message_new'), InboxScreen),
    ];
    for (final (row, screen) in cases) {
      final server = FakeNotices([row]);
      final session = await signedIn(
        server,
        roles: ['customer', 'artisan'],
        other: pages,
      );
      await centre(tester, session, shop: row['audience'] == 'shop');
      await tester.tap(
        find
            .descendant(of: find.byType(Card), matching: find.byType(InkWell))
            .first,
      );
      await settle(tester);
      expect(
        find.byType(screen),
        findsOneWidget,
        reason: '${row['kind']} ${row['target']}',
      );
      await finish(tester, session);
    }
  });

  testWidgets('what can no longer be opened says so, and the notice stays', (
    tester,
  ) async {
    phone(tester);
    for (final (row, roles) in [
      (
        notice(1, 'order_ready', target: {'type': 'order', 'id': 99}),
        ['customer'],
      ),
      (
        notice(
          2,
          'shop_order_placed',
          shop: true,
          target: {'type': 'order', 'id': 7},
        ),
        ['customer'],
      ),
      (
        notice(
          3,
          'product_removed',
          shop: true,
          target: {'type': 'product', 'id': 4},
        ),
        ['customer'],
      ),
      (notice(4, 'specialty_rejected', shop: true), ['customer']),
      (
        notice(
          5,
          'product_removed',
          shop: true,
          target: {'type': 'product', 'id': 4},
        ),
        ['customer', 'artisan'],
      ),
    ]) {
      final server = FakeNotices([row]);
      final session = await signedIn(server, roles: roles);
      await centre(tester, session, shop: row['audience'] == 'shop');
      await tester.tap(
        find
            .descendant(of: find.byType(Card), matching: find.byType(InkWell))
            .first,
      );
      await settle(tester);
      expect(
        find.text(T.notifGoneTitle.en),
        findsOneWidget,
        reason: '${row['kind']}',
      );
      await tester.tap(find.text(T.notifOk.en));
      await tester.pumpAndSettle();
      expect(find.byType(Card), findsOneWidget);
      expect(server.rows, hasLength(1));
      await finish(tester, session);
    }
  });

  testWidgets('paging, a bumped notice and a removed one, without duplicates', (
    tester,
  ) async {
    final server = FakeNotices([
      for (var i = 1; i <= 6; i++) notice(i, 'order_confirmed'),
    ])..pageSize = 3;
    final session = await signedIn(server);
    final store = session.notices;
    List<int> ids() => [for (final n in store.feed(NoticeSide.customer).rows) n.id];
    await store.refresh(NoticeSide.customer, full: true);
    expect(ids(), [6, 5, 4]);
    await store.loadMore(NoticeSide.customer);
    expect(ids(), [6, 5, 4, 3, 2, 1]);
    server.rows = [
      for (final n in server.rows)
        if (n['id'] != 5)
          n['id'] == 2 ? notice(2, 'order_confirmed', at: 100) : n,
    ];
    await store.refresh(NoticeSide.customer);
    expect(ids(), [2, 6, 4, 3, 1]);
    var changes = 0;
    store.addListener(() => changes++);
    await store.refresh(NoticeSide.customer);
    expect(changes, 0, reason: 'an unchanged answer rebuilds nothing');
    await store.refresh(NoticeSide.customer, full: true);
    expect(ids(), [2, 6, 4]);
    await finish(tester, session);
  });

  testWidgets('a new session starts empty and late answers are dropped', (
    tester,
  ) async {
    phone(tester);
    final server = FakeNotices([notice(1, 'order_confirmed', number: 'A')]);
    final session = await signedIn(server);
    await tester.pumpWidget(DastkarApp(session: session));
    await settle(tester);
    await session.notices.refresh(NoticeSide.customer, full: true);
    expect(session.notices.counts.total, 1);
    server.gate = Completer<void>();
    final late_ = session.notices.refresh(NoticeSide.customer).then((_) {}, onError: (_) {});
    final counting = session.notices.refreshSummary().then(
      (_) {},
      onError: (_) {},
    );
    await session.logout();
    server.gate!.complete();
    server.gate = null;
    await late_;
    await counting;
    await settle(tester);
    expect(session.notices.counts.total, 0);
    expect(session.notices.feed(NoticeSide.customer).rows, isEmpty);
    server.log.clear();
    await tester.pump(const Duration(minutes: 5));
    expect(server.log, isEmpty, reason: 'nothing polls after sign-out');
    await finish(tester, session);
  });

  testWidgets(
    'a conversation read before messaging counted it still clears the bell',
    (tester) async {
      phone(tester);
      final chat = FakeChat('abc')..mine('hi');
      final chats = FakeMessaging([chat]);
      final server = FakeNotices();
      final session = await signedIn(server, messages: chats);
      await tester.pumpWidget(DastkarApp(session: session));
      await settle(tester);
      unawaited(
        openChat(
          tester.element(find.byType(NavigationBar)),
          session,
          const ChatTarget.conversation('abc', shop: false),
        ),
      );
      await settle(tester);
      // It arrives, the bell hears of it, and the open conversation reads it: messaging's own counts
      // never changed.
      server.rows = [
        notice(
          1,
          'message_new',
          target: {'type': 'conversation', 'ref': 'abc'},
        ),
      ];
      await session.notices.refreshSummary();
      expect(session.notices.counts.total, 1);
      chat.receive('an answer');
      server.rows = [
        for (final n in server.rows) {...n, 'read': true},
      ];
      await tester.pump(const Duration(seconds: 5));
      await settle(tester);
      expect(chats.posts, ['POST conversations/abc/read/']);
      expect(session.notices.counts.total, 0);
      await finish(tester, session);
    },
  );

  testWidgets(
    'an answer asked before marking does not bring the notices back',
    (tester) async {
      phone(tester);
      final server = FakeNotices([
        notice(1, 'order_confirmed'),
        notice(2, 'order_ready'),
      ]);
      final session = await signedIn(server);
      final store = session.notices;
      await store.refresh(NoticeSide.customer, full: true);
      await store.refreshSummary();
      final stale = server.counts();
      final staleRows = [...server.rows];
      final release = server.hold = Completer<void>();
      final counting = store.refreshSummary();
      final listing = store.refresh(NoticeSide.customer);
      await tester.pump();
      // Only those two are held; what follows is answered at once.
      server
        ..hold = null
        ..held = (stale, staleRows);
      await store.markAllRead(NoticeSide.customer);
      expect(store.counts.total, 0);
      release.complete();
      await counting;
      await listing;
      expect(store.counts.total, 0);
      expect([for (final n in store.feed(NoticeSide.customer).rows) n.read], [true, true]);
      await finish(tester, session);
    },
  );

  testWidgets('an older page asked before mark all is not added as unread', (
    tester,
  ) async {
    final server = FakeNotices([
      for (var i = 1; i <= 6; i++) notice(i, 'order_confirmed'),
    ])..pageSize = 3;
    final session = await signedIn(server);
    final store = session.notices;
    await store.refresh(NoticeSide.customer, full: true);
    final older = [for (var i = 3; i >= 1; i--) notice(i, 'order_confirmed')];
    final release = server.hold = Completer<void>();
    final loading = store.loadMore(NoticeSide.customer);
    await tester.pump();
    server
      ..hold = null
      ..held = (server.counts(), older);
    await store.markAllRead(NoticeSide.customer);
    release.complete();
    await loading;
    expect(store.feed(NoticeSide.customer).rows.where((n) => !n.read), isEmpty);
    await finish(tester, session);
  });

  testWidgets('marking in the centre clears the home screen banner too', (
    tester,
  ) async {
    phone(tester);
    final server = FakeNotices([notice(1, 'order_ready')]);
    final session = await signedIn(
      server,
      other: (r) async {
        if (r.url.path == '/api/artisans/me/') {
          final unread = server.rows.where((n) => n['read'] == false).length;
          return json({
            'profile': null,
            'application': null,
            'can_apply': true,
            'unread_notifications': 0,
            'unread_order_notices': unread,
            'terms': <String, Object?>{},
          });
        }
        return json(page([]));
      },
    );
    await tester.pumpWidget(DastkarApp(session: session));
    await settle(tester);
    final banner = T.ordNewUpdates.en.replaceAll('{n}', ltr('1'));
    expect(find.text(banner), findsOneWidget);
    await tester.tap(find.byTooltip(T.notifTitle.en));
    await settle(tester);
    await tapText(tester, T.notifMarkAll.en);
    await settle(tester);
    tester.state<NavigatorState>(find.byType(Navigator).first).pop();
    await tester.pumpAndSettle();
    await settle(tester);
    expect(find.text(banner), findsNothing);
    await finish(tester, session);
  });

  testWidgets('an unknown kind is generic and opens nothing', (tester) async {
    phone(tester);
    for (final kind in [
      'order_new_thing',
      'shop_new_thing',
      'shop_order_new_thing',
      'custom_new_thing',
      'brand_new',
    ]) {
      final shop = kind.startsWith('shop_') || kind == 'brand_new';
      final server = FakeNotices([notice(1, kind, shop: shop)]);
      final session = await signedIn(
        server,
        roles: ['customer', 'artisan'],
        other: (r) async => json(page([])),
      );
      await centre(tester, session, shop: shop);
      expect(find.text(T.notifOther.en), findsOneWidget, reason: kind);
      expect(find.text(T.notifOtherText.en), findsOneWidget, reason: kind);
      await tester.tap(find.byType(Card));
      await settle(tester);
      expect(find.byType(NotificationsScreen), findsOneWidget);
      expect(
        tester.state<NavigatorState>(find.byType(Navigator)).canPop(),
        isFalse,
        reason: '$kind opens nothing',
      );
      await finish(tester, session);
    }
  });

  testWidgets(
    'the bell and an open centre share one summary request at a time',
    (tester) async {
      phone(tester);
      final server = FakeNotices([notice(1, 'order_ready')]);
      final session = await signedIn(server);
      await tester.pumpWidget(DastkarApp(session: session));
      await settle(tester);
      server.gate = Completer<void>(); // nothing is answered from here on
      server.log.clear();
      openNotifications(tester.element(find.byType(NavigationBar)), session);
      await tester.pump(const Duration(seconds: 2));
      for (var i = 0; i < 3; i++) {
        session.notices.summaryNow();
        await tester.pump(const Duration(seconds: 2));
      }
      expect(server.count('GET summary/'), 1);
      expect(server.count('GET ?audience=customer'), 1);
      server.gate!.complete();
      server.gate = null;
      await finish(tester, session);
    },
  );

  testWidgets('an applicant without the Artisan role reaches the decision', (
    tester,
  ) async {
    phone(tester);
    final server = FakeNotices([
      notice(1, 'application_changes_requested', shop: true),
    ]);
    final session = await signedIn(server);
    await tester.pumpWidget(DastkarApp(session: session));
    await settle(tester);
    await tester.tap(find.byTooltip(T.notifTitle.en));
    await settle(tester);
    // Opens on the second tab, the only one with something new.
    expect(find.text(T.statusChanges.en), findsOneWidget);
    await tapText(tester, T.notifApplication.en);
    await settle(tester);
    expect(find.byType(ApplicationStatusScreen), findsOneWidget);
    await finish(tester, session);
  });

  for (final language in AppLanguage.values) {
    testWidgets(
      '${language.code}: the app bar with the bell fits a 320 wide phone',
      (tester) async {
        phone(tester, const Size(320, 560));
        final chats = FakeMessaging([FakeChat('abc')..receive('hi')]);
        final server = FakeNotices([
          for (var i = 1; i <= 12; i++) notice(i, 'order_ready'),
        ]);
        for (final roles in [
          ['customer'],
          ['customer', 'artisan', 'driver'],
        ]) {
          final session = await signedIn(
            server,
            messages: chats,
            language: language.code,
            roles: roles,
          );
          await tester.pumpWidget(DastkarApp(session: session));
          await settle(tester);
          expect(
            find.descendant(
              of: find.byType(NotificationBell),
              matching: find.text('12'),
            ),
            findsOneWidget,
          );
          expect(tester.takeException(), isNull, reason: '$roles');
          await finish(tester, session);
        }
      },
    );
  }

  testWidgets('an expired session clears the centre and stops asking', (
    tester,
  ) async {
    phone(tester);
    final server = FakeNotices([notice(1, 'order_confirmed')]);
    var ended = false;
    final storage = MemoryStore()
      ..values.addAll({'access': 'a', 'refresh': 'r'});
    final session = await fakeSession((r) async {
      if (r.url.path == '/api/auth/refresh/' ||
          (ended && r.url.path.startsWith('/api/notifications/'))) {
        return failure('not_authenticated', 401);
      }
      if (r.url.path == '/api/auth/me/') return json(account());
      if (r.url.path.startsWith('/api/notifications/')) return server(r);
      return failure('not_found', 404);
    }, store: storage);
    await tester.pumpWidget(DastkarApp(session: session));
    await settle(tester);
    await session.notices.refresh(NoticeSide.customer, full: true);
    ended = true;
    await tester.pump(noticeSummaryEvery);
    await settle(tester);
    expect(session.status, SessionStatus.signedOut);
    expect(session.notices.counts.total, 0);
    expect(session.notices.feed(NoticeSide.customer).rows, isEmpty);
    server.log.clear();
    await tester.pump(const Duration(minutes: 3));
    expect(server.log, isEmpty);
    await finish(tester, session);
  });

  testWidgets(
    'losing the Artisan role reloads the Artisan side and keeps the Customer side',
    (tester) async {
      final server = FakeNotices([
        notice(1, 'order_confirmed'),
        notice(2, 'shop_order_placed', shop: true),
        notice(3, 'application_approved', shop: true),
      ]);
      var roles = ['customer', 'artisan'];
      final storage = MemoryStore()
        ..values.addAll({'access': 'a', 'refresh': 'r'});
      final session = await fakeSession(
        (r) async => r.url.path == '/api/auth/me/'
            ? json(account(roles: roles))
            : r.url.path.startsWith('/api/notifications/')
            ? server(r)
            : failure('not_found', 404),
        store: storage,
      );
      await session.notices.refresh(NoticeSide.customer, full: true);
      await session.notices.refresh(NoticeSide.shop, full: true);
      expect(session.notices.feed(NoticeSide.shop).rows, hasLength(2));
      roles = ['customer'];
      server.rows.removeWhere(
        (n) => n['kind'] == 'shop_order_placed',
      ); // the server hides it
      await session.refreshUser();
      expect(
        session.notices.feed(NoticeSide.shop).rows,
        isEmpty,
        reason: 'nothing of the shop stays on the phone',
      );
      expect(session.notices.feed(NoticeSide.customer).rows, hasLength(1));
      await session.notices.refresh(NoticeSide.shop);
      expect(
        [for (final n in session.notices.feed(NoticeSide.shop).rows) n.kind],
        ['application_approved'],
      );
      await finish(tester, session);
    },
  );

  testWidgets('staff have no bell and ask for nothing', (tester) async {
    phone(tester);
    final server = FakeNotices();
    final session = await signedIn(
      server,
      roles: ['super_admin'],
      other: (r) async => json(page([])),
    );
    await tester.pumpWidget(DastkarApp(session: session));
    await tester.pump(const Duration(minutes: 3));
    expect(find.byType(NotificationBell), findsNothing);
    expect(server.log, isEmpty);
    await finish(tester, session);
  });

  testWidgets(
    'the bell asks once a minute, the open list twice, and nothing in the background',
    (tester) async {
      phone(tester);
      final server = FakeNotices([notice(1, 'order_confirmed')]);
      final session = await signedIn(server);
      var clock = DateTime(2026, 12, 13, 10);
      session.messaging.now = () => clock;
      await tester.pumpWidget(DastkarApp(session: session));
      await settle(tester);
      server.log.clear();
      for (var i = 0; i < 180; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      expect(server.count('GET summary/'), inInclusiveRange(2, 3));
      expect(noticeSummaryEvery, const Duration(seconds: 60));

      openNotifications(tester.element(find.byType(NavigationBar)), session);
      await tester.pumpAndSettle();
      server.log.clear();
      for (var i = 0; i < 90; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      expect(server.count('GET ?audience=customer'), inInclusiveRange(2, 3));
      expect(
        server.count('GET ?audience=shop'),
        0,
        reason: 'only the side in front',
      );
      expect(
        server.log.length,
        lessThan(10),
        reason: 'well inside 120 a minute',
      );

      server.log.clear();
      background(tester);
      clock = clock.add(const Duration(minutes: 3));
      await tester.pump(const Duration(minutes: 3));
      expect(server.log, isEmpty);
      foreground(tester);
      await settle(tester);
      expect(server.count('GET ?audience=customer'), 1);
      expect(server.count('GET summary/'), greaterThanOrEqualTo(1));

      final navigator = tester.state<NavigatorState>(
        find.byType(Navigator).first,
      );
      unawaited(
        navigator.push<void>(
          MaterialPageRoute(builder: (_) => const Scaffold()),
        ),
      );
      await settle(tester);
      server.log.clear();
      await tester.pump(const Duration(seconds: 40));
      expect(
        server.count('GET ?audience='),
        0,
        reason: 'a covered list is not asked',
      );
      await finish(tester, session);
    },
  );

  testWidgets('loading, empty, offline and retry states, and pull to refresh', (
    tester,
  ) async {
    phone(tester);
    final server = FakeNotices()..down = true;
    final session = await signedIn(server);
    await centre(tester, session);
    expect(find.text(T.loadFailed.en), findsOneWidget);
    server.down = false;
    await tapText(tester, T.retry.en);
    await settle(tester);
    expect(find.text(T.notifEmpty.en), findsOneWidget);
    server.log.clear();
    await tester.fling(find.text(T.notifEmpty.en), const Offset(0, 400), 1000);
    await tester.pump(const Duration(seconds: 1));
    await settle(tester);
    expect(server.count('GET ?audience=customer'), 1);
    server.down = true;
    await tester.pump(noticeListEvery);
    await settle(tester);
    expect(find.text(T.offline.en), findsOneWidget);
    expect(find.text(T.notifEmpty.en), findsOneWidget);
    await finish(tester, session);
  });

  for (final language in AppLanguage.values) {
    for (final size in const [Size(320, 560), Size(1280, 800)]) {
      testWidgets(
        '${language.code} at ${size.width.toInt()}: the centre fits and reads the right way',
        (tester) async {
          phone(tester, size);
          final server = FakeNotices([
            notice(
              1,
              'shop_custom_quote_declined',
              shop: true,
              number: 'CR-000000000000000000001',
            ),
            notice(
              2,
              'order_admin_cancelled',
              number: 'DK-000000000000000000002',
            ),
            notice(
              3,
              'message_new',
              target: {'type': 'conversation', 'ref': 'abc'},
            ),
          ]);
          final session = await signedIn(
            server,
            language: language.code,
            roles: ['customer', 'artisan'],
          );
          await centre(tester, session);
          expect(tester.takeException(), isNull);
          expect(find.text(T.notifMessagesNote.text(language)), findsOneWidget);
          expect(
            find.text(T.notifAdminCancelled.text(language)),
            findsOneWidget,
          );
          final direction = Directionality.of(
            tester.element(find.text(T.notifMessages.text(language))),
          );
          expect(
            direction,
            language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl,
          );
          await tester.tap(find.text(T.artisan.text(language)).first);
          await settle(tester);
          expect(
            find.text(T.notifQuoteDeclined.text(language)),
            findsOneWidget,
          );
          expect(tester.takeException(), isNull);
          await finish(tester, session);
        },
      );
    }
  }

  testWidgets('marking in the centre clears the Artisan Studio banner too', (
    tester,
  ) async {
    phone(tester, const Size(420, 900));
    final server = FakeNotices([notice(1, 'shop_order_placed', shop: true)]);
    var asked = 0;
    final session = await signedIn(
      server,
      roles: ['customer', 'artisan'],
      other: (r) async {
        if (r.url.path == '/api/artisans/me/') {
          asked++;
          final unread = server.rows.where((n) => n['read'] == false).length;
          return json({
            'profile': null,
            'application': null,
            'can_apply': true,
            'unread_notifications': 0,
            'unread_shop_order_notices': unread,
            'terms': <String, Object?>{},
          });
        }
        return json(page([]));
      },
    );
    await tester.pumpWidget(DastkarApp(session: session));
    await settle(tester);
    await tester.tap(find.text(T.artisanStudio.en).last);
    await settle(tester);
    final banner = T.ordNewShopUpdates.en.replaceAll('{n}', ltr('1'));
    expect(find.text(banner), findsOneWidget);
    final before = asked;
    await tester.tap(find.byTooltip(T.notifTitle.en));
    await settle(tester);
    await tapText(tester, T.notifMarkAll.en);
    await settle(tester);
    tester.state<NavigatorState>(find.byType(Navigator).first).pop();
    await tester.pumpAndSettle();
    await settle(tester);
    expect(asked, greaterThan(before));
    expect(find.text(banner), findsNothing);
    await finish(tester, session);
  });
}
