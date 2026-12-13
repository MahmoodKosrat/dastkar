/// Messaging (Stage 10.4) against a fake server: the API calls, inboxes, the conversation,
/// read markers, unanswered sends, sessions, polling and layout.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/messaging.dart';
import 'package:dastkar/screens/chat.dart';
import 'package:dastkar/screens/custom_requests.dart';
import 'package:dastkar/screens/orders.dart';
import 'package:dastkar/screens/product_public.dart';
import 'package:dastkar/screens/shop.dart';
import 'package:dastkar/screens/shop_custom.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/theme.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, pumpApp, tapText;
import 'custom_requests_test.dart' as cr show Server;
import 'fake_messaging.dart';
import 'fakes.dart';
import 'orders_test.dart' as ord show Server;
import 'shop_custom_test.dart' show ShopServer;
import 'shop_test.dart' show shopJson;

/// Lets requests and their rebuilds finish without waiting for the next poll.
Future<void> settle(WidgetTester tester) async {
  for (var i = 0; i < 6; i++) {
    await tester.pump(const Duration(milliseconds: 100));
  }
}

Future<void> host(WidgetTester tester, Session session, Widget home) async {
  await tester.pumpWidget(
    MaterialApp(
      locale: session.language.locale,
      supportedLocales: [for (final l in AppLanguage.values) l.locale],
      localizationsDelegates: appLocalizationsDelegates,
      theme: appTheme(warm: true),
      home: home,
    ),
  );
  await settle(tester);
}

Future<void> chat(WidgetTester tester, Session session, ChatTarget target) =>
    host(tester, session, ChatScreen(session: session, target: target));

/// Removes every screen (their pollers stop with them) and the session's own.
Future<void> finish(WidgetTester tester, Session session) async {
  await tester.pumpWidget(const SizedBox());
  session.messaging.reset();
  await tester.pump(const Duration(seconds: 1));
}

FakeChat talk(
  String ref, {
  int incoming = 0,
  int own = 0,
  bool shop = false,
  String? text,
  String? name = "Sara's Clay",
  String code = 'saras-clay',
}) {
  final c = FakeChat(ref, shop: shop, name: name, code: code);
  for (var i = 1; i <= own; i++) {
    c.mine('mine $i');
  }
  for (var i = 1; i <= incoming; i++) {
    c.receive(text ?? 'theirs $i');
  }
  return c;
}

/// The platform passes through `inactive` on the way out of the app and back.
void background(WidgetTester tester) {
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
}

void foreground(WidgetTester tester) {
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
  tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
}

Finder get sendButton => find.widgetWithIcon(IconButton, Icons.send);
Finder get field => find.byType(TextField);

Future<void> write(WidgetTester tester, String text) async {
  await tester.enterText(field, text);
  await tester.pump();
  await tester.tap(sendButton);
  await settle(tester);
}

Map<String, dynamic> sentBody(FakeMessaging server, [int fromEnd = 0]) {
  final sends = server.requests
      .where(
        (r) =>
            r.method == 'POST' &&
            (r.url.path.endsWith('/conversations/') ||
                r.url.path.endsWith('/messages/')),
      )
      .toList();
  return jsonDecode(sends[sends.length - 1 - fromEnd].body)
      as Map<String, dynamic>;
}

List<String> sendKeys(FakeMessaging server) => [
  for (final r in server.requests)
    if (r.method == 'POST' && r.headers.containsKey('Idempotency-Key'))
      r.headers['Idempotency-Key']!,
];

/// A failure a polled task can raise.
class ApiErrorFor {
  const ApiErrorFor.network() : retryAfter = null;
  const ApiErrorFor.throttled(int this.retryAfter);

  final int? retryAfter;

  Never raise() => throw retryAfter == null
      ? const ApiError(ApiError.network)
      : ApiError('throttled', status: 429, retryAfter: retryAfter);
}

/// Storage whose writes can be held back.
class SlowStore extends MemoryStore {
  Completer<void>? hold;

  @override
  Future<void> write(String key, String value) async {
    if (key.startsWith('messaging_') && hold != null) await hold!.future;
    await super.write(key, value);
  }
}

void main() {
  group('the API client', () {
    testWidgets('calls the eleven endpoints as documented', (tester) async {
      final server = FakeMessaging([talk('abc', incoming: 1)]);
      final session = await messagingSession(server);
      final api = session.api;
      server.log.clear();
      expect((await api.messageSummary()).customer, 1);
      await api.chatInbox(shop: false);
      await api.chatInbox(shop: true, cursor: '30');
      expect(await api.chatLookup(shopSlug: 'saras-clay'), isNull);
      await api.chatLookup(order: 9);
      await api.chatLookup(request: 4);
      await api.startChat('k' * 32, {
        'kind': 'shop',
        'shop': 'saras-clay',
        'body': 'hi',
      });
      expect((await api.chat('abc')).state.firstUnread, 1);
      await api.chatMessages('abc', before: 5);
      await api.chatMessages('abc', after: 0);
      await api.sendChat('abc', 'm' * 32, {'body': 'yo'});
      await api.chatRead('abc', 1);
      await api.chatToggle('abc', close: true);
      await api.chatToggle('abc', close: false);
      expect((await api.chatSubmission('k' * 32)).message.body, 'hi');
      expect(server.log, [
        'GET summary/',
        'GET conversations/?audience=customer',
        'GET conversations/?audience=shop&cursor=30',
        'GET conversations/lookup/?shop=saras-clay',
        'GET conversations/lookup/?order=9',
        'GET conversations/lookup/?request=4',
        'POST conversations/',
        'GET conversations/abc/',
        'GET conversations/abc/messages/?before=5',
        'GET conversations/abc/messages/?after=0',
        'POST conversations/abc/messages/',
        'POST conversations/abc/read/',
        'POST conversations/abc/close/',
        'POST conversations/abc/reopen/',
        'GET submissions/${'k' * 32}/',
      ]);
      expect(sendKeys(server), ['k' * 32, 'm' * 32]);
      await finish(tester, session);
    });
  });

  group('the inbox', () {
    testWidgets(
      'a Customer sees shop names; a shop sees only a label per conversation',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([
          talk('one', incoming: 2),
          talk(
            'a1b2c3xxxx',
            incoming: 1,
            shop: true,
            name: null,
            code: 'a1b2c3',
          ),
        ]);
        final session = await messagingSession(
          server,
          roles: ['customer', 'artisan'],
        );
        await host(tester, session, InboxScreen(session: session));
        expect(find.text("Sara's Clay"), findsOneWidget);
        expect(find.textContaining('a1b2c3'), findsNothing);
        expect(server.log, contains('GET conversations/?audience=customer'));

        await host(
          tester,
          session,
          InboxScreen(
            key: const ValueKey('shop'),
            session: session,
            shop: true,
          ),
        );
        expect(find.textContaining('a1b2c3'), findsOneWidget);
        expect(find.text("Sara's Clay"), findsNothing);
        expect(find.textContaining('Sara Ahmed'), findsNothing);
        expect(server.log, contains('GET conversations/?audience=shop'));
        await finish(tester, session);
      },
    );

    testWidgets(
      'a refresh replaces the first page, keeps older pages and drops what is gone',
      (tester) async {
        final server = FakeMessaging([
          for (var i = 0; i < 6; i++) talk('c$i', incoming: 1),
        ])..inboxSize = 3;
        final session = await messagingSession(server);
        final store = session.messaging;
        List<String> refs() => [for (final r in store.inbox(false).rows) r.ref];
        await store.refreshInbox(false, full: true);
        expect(refs(), ['c5', 'c4', 'c3']);
        await store.loadMore(false);
        expect(refs(), ['c5', 'c4', 'c3', 'c2', 'c1', 'c0']);

        server.chats.remove('c4'); // no longer readable
        server.chats['c1']!
          ..receive('newest')
          ..activity = 100;
        await store.refreshInbox(false);
        // c1 moved up once, c4 left the refreshed range, the older rows stayed.
        expect(refs(), ['c1', 'c5', 'c3', 'c2', 'c0']);
        expect(store.inbox(false).rows.first.preview, 'newest');
        expect(store.inbox(false).rows.first.unreadCount, 2);

        var notified = 0;
        store.addListener(() => notified++);
        await store.refreshInbox(false);
        expect(notified, 0, reason: 'an unchanged answer rebuilds nothing');

        await store.refreshInbox(false, full: true);
        expect(refs(), ['c1', 'c5', 'c3']);
        await finish(tester, session);
      },
    );

    testWidgets(
      'Mark as read acknowledges through the last message and the badge follows',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([talk('one', incoming: 3)]);
        final session = await messagingSession(server);
        await pumpApp(tester, session);
        await settle(tester);
        expect(
          find.descendant(of: find.byType(AppBar), matching: find.text('1')),
          findsOneWidget,
        );
        await tester.tap(find.byTooltip(T.chatTitle.en));
        await settle(tester);
        await tester.tap(find.byType(PopupMenuButton<void>));
        await settle(tester);
        await tester.tap(find.text(T.chatMarkRead.en));
        await settle(tester);
        expect(
          jsonDecode(
            server.requests
                .firstWhere((r) => r.url.path.endsWith('/read/'))
                .body,
          ),
          {'through': 3},
        );
        expect(session.messaging.customerUnread, 0);
        expect(find.text('3'), findsNothing);
        await finish(tester, session);
      },
    );

    testWidgets(
      'a refused shop inbox removes the shop side and reads the roles again',
      (tester) async {
        final server = FakeMessaging([
          talk('one'),
          talk('two', shop: true, incoming: 1),
        ]);
        final session = await messagingSession(
          server,
          roles: ['customer', 'artisan'],
        );
        await session.messaging.refreshInbox(false);
        await session.messaging.refreshInbox(true);
        expect(session.messaging.inbox(true).rows, hasLength(1));
        server.shopStatus = 403;
        await session.messaging.refreshInbox(true);
        await settle(tester);
        expect(session.messaging.inbox(true).rows, isEmpty);
        expect(session.messaging.shopUnread, 0);
        expect(session.messaging.inbox(false).rows, hasLength(1));
        await finish(tester, session);
      },
    );

    testWidgets('pulling down reloads, even with nothing to scroll', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging();
      final session = await messagingSession(server);
      await host(tester, session, InboxScreen(session: session));
      server.log.clear();
      await tester.fling(find.text(T.chatEmpty.en), const Offset(0, 400), 1000);
      await tester.pump(const Duration(seconds: 1));
      await settle(tester);
      expect(server.count('GET conversations/?'), 1);
      await finish(tester, session);
    });

    testWidgets('loading, empty and offline states', (tester) async {
      phone(tester);
      final server = FakeMessaging()..down = true;
      final session = await messagingSession(server);
      await host(tester, session, InboxScreen(session: session));
      expect(find.text(T.loadFailed.en), findsOneWidget);
      server.down = false;
      await tapText(tester, T.retry.en);
      expect(find.text(T.chatEmpty.en), findsOneWidget);
      server.down = true;
      await tester.pump(chatInboxEvery);
      await settle(tester);
      expect(find.text(T.offline.en), findsOneWidget);
      expect(find.text(T.chatEmpty.en), findsOneWidget);
      await finish(tester, session);
    });
  });

  group('a conversation', () {
    testWidgets(
      'a lookup creates nothing; the first message does, and the next one reuses it',
      (tester) async {
        phone(tester);
        final server = FakeMessaging();
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.shop(
            'saras-clay',
            attach: (product: true, id: 7, label: 'Blue bowl'),
            title: "Sara's Clay",
          ),
        );
        expect(server.chats, isEmpty);
        expect(server.posts, isEmpty);
        expect(find.text(T.chatStartHint.en), findsOneWidget);
        expect(find.text(T.chatPrivacy.en), findsOneWidget);
        await write(tester, '  Is this dishwasher safe?  ');
        expect(sentBody(server), {
          'kind': 'shop',
          'shop': 'saras-clay',
          'body': 'Is this dishwasher safe?',
          'product': 7,
        });
        expect(tester.widget<TextField>(field).controller!.text, isEmpty);
        expect(find.text('Is this dishwasher safe?'), findsOneWidget);
        await write(tester, 'Thanks');
        expect(
          server.posts.where((p) => p == 'POST conversations/'),
          hasLength(1),
        );
        expect(sentBody(server), {'body': 'Thanks'});
        expect(server.chats, hasLength(1));
        await finish(tester, session);
      },
    );

    testWidgets(
      'an existing conversation is opened, with the product to mention',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([talk('one', own: 1)])
          ..lookups['shop=saras-clay'] = 'one';
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.shop(
            'saras-clay',
            attach: (product: true, id: 7, label: 'Blue bowl'),
          ),
        );
        expect(find.text('mine 1'), findsOneWidget);
        await write(tester, 'And this one?');
        expect(sentBody(server), {'body': 'And this one?', 'product': 7});
        expect(server.posts, ['POST conversations/one/messages/']);
        await finish(tester, session);
      },
    );

    testWidgets('orders and requests start with their own target', (
      tester,
    ) async {
      phone(tester);
      for (final (target, expected) in [
        (
          const ChatTarget.order(
            9,
            shop: false,
            attach: (product: false, id: 9, label: 'DK-000009'),
          ),
          {'kind': 'shop', 'order': 9, 'body': 'hello'},
        ),
        (
          const ChatTarget.order(9, shop: true),
          {'kind': 'shop', 'order': 9, 'body': 'hello'},
        ),
        (
          const ChatTarget.request(4, shop: false),
          {'kind': 'custom', 'request': 4, 'body': 'hello'},
        ),
        (
          const ChatTarget.request(4, shop: true),
          {'kind': 'custom', 'request': 4, 'body': 'hello'},
        ),
      ]) {
        final server = FakeMessaging();
        final session = await messagingSession(
          server,
          roles: ['customer', 'artisan'],
        );
        await chat(tester, session, target);
        await write(tester, 'hello');
        expect(sentBody(server), expected);
        await finish(tester, session);
      }
    });

    testWidgets('a place that cannot start a conversation offers no composer', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging();
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.order(9, shop: false, canStart: false),
      );
      expect(find.text(T.chatCannotStart.en), findsOneWidget);
      expect(field, findsNothing);
      await finish(tester, session);
    });

    testWidgets(
      'opens at the unread boundary and acknowledges only what was on screen',
      (tester) async {
        phone(tester);
        final c = talk(
          'one',
          own: 5,
          incoming: 40,
          text: 'line one\nline two\nline three\nline four',
        );
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        expect(server.log, contains('GET conversations/one/messages/?after=5'));
        expect(
          c.read,
          greaterThan(5),
          reason: 'the first unread messages are visible',
        );
        expect(c.read, lessThan(45), reason: 'the ones below the fold are not');
        expect(
          find.text('mine 5'),
          findsNothing,
          reason: 'the first unread message is at the top',
        );
        final firstAck = c.read;
        await settle(tester);
        expect(c.read, firstAck, reason: 'waiting reads nothing more');

        for (var i = 0; i < 80 && c.read < 45; i++) {
          await tester.drag(
            find.byType(CustomScrollView),
            const Offset(0, -150),
          );
          await settle(tester);
        }
        expect(c.read, 45);
        final acks = [
          for (final r in server.requests)
            if (r.url.path.endsWith('/read/'))
              (jsonDecode(r.body) as Map)['through'] as int,
        ];
        expect(
          acks,
          [...acks]..sort(),
          reason: 'the marker only moves forward',
        );
        await finish(tester, session);
      },
    );

    testWidgets(
      'a few unread messages rest at the bottom under what came before',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 2, incoming: 1);
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        expect(find.text('mine 1'), findsOneWidget);
        expect(
          tester.getTopLeft(find.text('theirs 1')).dy,
          greaterThan(tester.getSize(find.byType(CustomScrollView)).height / 2),
        );
        expect(c.read, 3);
        await finish(tester, session);
      },
    );

    testWidgets(
      'acknowledges nothing while the app is in the background or covered',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 1);
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        background(tester);
        c.receive('while away');
        await tester.pump(const Duration(minutes: 1));
        expect(c.read, 0);
        foreground(tester);
        await settle(tester);
        expect(find.text('while away'), findsOneWidget);
        expect(c.read, 2);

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
        c.receive('behind another screen');
        await tester.pump(const Duration(seconds: 30));
        expect(
          server.count('GET conversations/one'),
          0,
          reason: 'a covered conversation is not polled',
        );
        expect(c.read, 2);
        navigator.pop();
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(c.read, 3);
        await finish(tester, session);
      },
    );

    testWidgets(
      'loading older messages keeps the place, and new ones do not pull the reader down',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 70)..read = 0;
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        expect(
          find.text('mine 70'),
          findsOneWidget,
          reason: 'opens at the newest',
        );
        for (
          var i = 0;
          i < 40 && find.text(T.chatOlder.en).evaluate().isEmpty;
          i++
        ) {
          await tester.drag(
            find.byType(CustomScrollView),
            const Offset(0, 500),
          );
          await settle(tester);
        }
        final before = tester.getTopLeft(find.text('mine 42')).dy;
        await tester.tap(find.text(T.chatOlder.en));
        await settle(tester);
        expect(
          server.log,
          contains('GET conversations/one/messages/?before=41'),
        );
        expect(tester.getTopLeft(find.text('mine 42')).dy, before);

        c.receive('while you read');
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(tester.getTopLeft(find.text('mine 42')).dy, before);
        expect(find.text('while you read'), findsNothing);
        expect(c.read, 0);
        await finish(tester, session);
      },
    );

    testWidgets(
      'a send that skipped messages fetches them before anything is acknowledged',
      (tester) async {
        final c = talk('one', own: 2);
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        final controller = ChatController(
          session.messaging,
          'one',
          shop: false,
        );
        await controller.refresh();
        c.receive('arrived meanwhile');
        final sent = await session.api.sendChat('one', 'k' * 32, {
          'body': 'mine now',
        });
        server.log.clear();
        await controller.accept(sent);
        expect(server.log, ['GET conversations/one/messages/?after=2']);
        expect([for (final m in controller.messages) m.seq], [1, 2, 3, 4]);
        controller.seen([4]); // not 3: the run is broken there
        await tester.pump();
        expect(server.count('POST conversations/one/read/'), 0);
        controller.seen([3]);
        await tester.pump();
        expect(c.read, 4);
        controller.dispose();
        await finish(tester, session);
      },
    );

    testWidgets('a long run of one’s own messages does not stop the marker', (
      tester,
    ) async {
      phone(tester);
      final c = talk('one', own: 60);
      final server = FakeMessaging([c]);
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      c.receive('at last, a reply');
      await tester.pump(chatOpenEvery);
      await settle(tester);
      expect(find.text('at last, a reply'), findsOneWidget);
      expect(c.read, 61);
      await finish(tester, session);
    });

    testWidgets('text the server tidies up still leaves the composer empty', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)])..tidy = true;
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      await write(tester, 'first\n\n\n\nsecond');
      expect(tester.widget<TextField>(field).controller!.text, isEmpty);
      await finish(tester, session);
    });

    testWidgets(
      'closing blocks both sides, each reopens only its own, and history stays',
      (tester) async {
        phone(tester);
        final c = talk('one', incoming: 1);
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        await tester.tap(find.byType(PopupMenuButton<bool>));
        await settle(tester);
        await tapText(tester, T.chatCloseAction.en);
        expect(find.text(T.chatCloseText.en), findsOneWidget);
        await tapText(tester, T.chatCloseAction.en);
        await settle(tester);
        expect(c.closedByMe, isTrue);
        expect(field, findsNothing);
        expect(find.text(T.chatClosedByMe.en), findsOneWidget);
        expect(find.text('theirs 1'), findsOneWidget);
        await tapText(tester, T.chatReopen.en);
        await settle(tester);
        expect(field, findsOneWidget);

        c.closedByOther = true;
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(field, findsNothing);
        expect(find.text(T.chatClosedByOther.en), findsOneWidget);
        expect(find.text(T.chatReopen.en), findsNothing);
        await finish(tester, session);
      },
    );

    testWidgets('read-only reasons are explained', (tester) async {
      phone(tester);
      for (final (reason, text) in [
        ('participant_unavailable', T.chatUnavailable),
        ('shop_not_public', T.chatShopHidden),
        ('not_eligible', T.chatNotEligible),
        ('context_closed', T.chatContextClosed),
      ]) {
        final server = FakeMessaging([
          talk('one', incoming: 1)
            ..writable = false
            ..reason = reason,
        ]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        expect(find.text(text.en), findsOneWidget);
        expect(field, findsNothing);
        await finish(tester, session);
      }
    });

    testWidgets(
      'a hidden shop takes only a message about an active order of this conversation',
      (tester) async {
        phone(tester);
        final c = talk('one', incoming: 1)
          ..writable = false
          ..reason = 'shop_not_public'
          ..orderException = true;
        final server = FakeMessaging([c, talk('other')])
          ..lookups['order=9'] = 'one'
          ..lookups['order=10'] = 'other';
        Map<String, Object?> order(int id) => {
          'id': id,
          'number': 'DK-0000$id',
          'status': 'preparing',
          'payment_method': 'cash',
          'payment_status': 'unpaid',
          'shop': {'business_name': "Sara's Clay"},
          'items': <Object?>[],
          'subtotal_iqd': 1,
          'delivery_fee_iqd': 0,
          'total_iqd': 1,
          'custom': false,
        };
        final session = await messagingSession(
          server,
          other: (r) async => json(page([order(9), order(10)])),
        );
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        expect(find.text(T.chatOrderOnly.en), findsOneWidget);
        await tester.enterText(field, 'where is it?');
        await tester.pump();
        expect(tester.widget<IconButton>(sendButton).onPressed, isNull);
        await tapText(tester, T.chatChooseOrder.en);
        await settle(tester);
        expect(find.textContaining('DK-00009'), findsOneWidget);
        expect(find.textContaining('DK-000010'), findsNothing);
        await tester.tap(find.textContaining('DK-00009'));
        await settle(tester);
        await tester.tap(sendButton);
        await settle(tester);
        expect(sentBody(server), {'body': 'where is it?', 'order': 9});

        c.closedByOther = true;
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(
          field,
          findsNothing,
          reason: 'the order exception never beats closing',
        );
        expect(find.text(T.chatChooseOrder.en), findsNothing);
        await finish(tester, session);
      },
    );

    testWidgets('a restricted shop picks its order by number, never by name', (
      tester,
    ) async {
      phone(tester);
      final c = talk('one', incoming: 1, shop: true, name: null, code: 'a1b2c3')
        ..writable = false
        ..reason = 'shop_not_public'
        ..orderException = true;
      final server = FakeMessaging([c])..lookups['order=9'] = 'one';
      final asked = <String>[];
      final session = await messagingSession(
        server,
        roles: ['customer', 'artisan'],
        other: (r) async {
          asked.add('${r.url.path}?${r.url.query}');
          final order = {
            'id': 9,
            'number': 'DK-000009',
            'status': 'preparing',
            'payment_method': 'cod',
            'payment_status': 'unpaid',
            'customer_name': 'Very Private Name',
            'items': <Object?>[],
            'subtotal_iqd': 1,
            'delivery_fee_iqd': 0,
            'total_iqd': 1,
            'custom': false,
          };
          return json(page([if (r.url.query == 'state=active') order]));
        },
      );
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: true),
      );
      await tester.enterText(field, 'ready tomorrow');
      await tester.pump();
      await tapText(tester, T.chatChooseOrder.en);
      await settle(tester);
      expect(find.textContaining('DK-000009'), findsOneWidget);
      expect(find.textContaining('Very Private'), findsNothing);
      expect(asked, [
        '/api/artisans/orders/?state=new',
        '/api/artisans/orders/?state=active',
      ]);
      await tester.tap(find.textContaining('DK-000009'));
      await settle(tester);
      await tester.tap(sendButton);
      await settle(tester);
      expect(sentBody(server), {'body': 'ready tomorrow', 'order': 9});
      await finish(tester, session);
    });

    testWidgets(
      'references show what the server allows now, and text stays plain',
      (tester) async {
        phone(tester);
        final c = FakeChat('one')
          ..receive(
            '<b>not bold</b>',
            reference: {'type': 'product', 'available': false},
          )
          ..receive(
            'مرحبا، is it ready?',
            reference: {'type': 'order', 'available': false},
          )
          ..receive(
            'look',
            reference: {
              'type': 'product',
              'available': true,
              'id': 7,
              'title': 'Blue bowl',
              'price_iqd': 10000,
            },
          );
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        expect(find.text('<b>not bold</b>'), findsOneWidget);
        expect(find.text(T.chatProductGone.en), findsOneWidget);
        expect(find.text(T.chatOrderGone.en), findsOneWidget);
        expect(
          tester.widget<Text>(find.text('مرحبا، is it ready?')).textDirection,
          TextDirection.rtl,
        );
        await tester.tap(find.textContaining('Blue bowl'));
        await settle(tester);
        expect(find.byType(PublicProductScreen), findsOneWidget);
        await finish(tester, session);
      },
    );

    testWidgets('a lost conversation leaves nothing of itself on screen', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', incoming: 1)]);
      final session = await messagingSession(server);
      await session.messaging.refreshInbox(false);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      server.chats.clear();
      await tester.pump(chatOpenEvery);
      await settle(tester);
      expect(find.text(T.chatGone.en), findsOneWidget);
      expect(find.text('theirs 1'), findsNothing);
      expect(find.text("Sara's Clay"), findsNothing);
      expect(session.messaging.inbox(false).rows, isEmpty);
      server.log.clear();
      await tester.pump(const Duration(seconds: 40));
      expect(server.count('GET conversations/one'), 0);
      await finish(tester, session);
    });
  });

  group('the real screens', () {
    Map<String, Object?> product() => {
      'id': 7,
      'title': 'Blue bowl',
      'description': 'd',
      'subcategory': {'id': 1, 'name': 'Pottery', 'category': 'Craft'},
      'price_iqd': 10000,
      'discount_price_iqd': null,
      'effective_price_iqd': 10000,
      'production_mode': 'ready_made',
      'stock_quantity': 5,
      'in_stock': true,
      'prep_time': null,
      'is_customizable': false,
      'is_available': true,
      'images': <Object?>[],
      'attributes': <Object?>[],
      'shop': {
        'slug': 'saras-clay',
        'business_name': "Sara's Clay",
        'city': 'Erbil',
        'district': '',
        'offers_delivery': true,
        'offers_pickup': false,
        'availability': {'state': 'open', 'message': ''},
      },
    };

    Future<http.Response> pages(http.Request r) async {
      final path = r.url.path;
      final order = ord.Server().order();
      if (path == '/api/orders/7/' || path == '/api/admin/orders/7/') {
        return json(order);
      }
      if (path == '/api/artisans/orders/7/') {
        return json({
          ...order,
          'customer_name': 'Very Private Name',
          'actions': <String>[],
        });
      }
      if (path == '/api/products/7/') return json(product());
      if (path == '/api/shops/saras-clay/') return json(shopJson(owner: false));
      if (path == '/api/custom/requests/5/') {
        return json((cr.Server()..status = 'submitted').request());
      }
      if (path == '/api/custom/shop/requests/5/') {
        return json(ShopServer().request());
      }
      return failure('not_found', 404);
    }

    testWidgets('offer messaging where approved, and never to staff', (
      tester,
    ) async {
      phone(tester);
      Future<Session> signedIn(List<String> roles) =>
          messagingSession(FakeMessaging(), roles: roles, other: pages);

      var session = await signedIn(['customer', 'artisan']);
      for (final (screen, label) in [
        (
          PublicProductScreen(session: session, id: 7) as Widget,
          T.chatAskArtisan,
        ),
        (ShopScreen(session: session, slug: 'saras-clay'), T.chatMessageShop),
        (OrderScreen(session: session, id: 7), T.chatMessageShop),
        (
          OrderScreen(session: session, id: 7, artisan: true),
          T.chatMessageCustomer,
        ),
        (CustomRequestScreen(session: session, id: 5), T.chatMessageShop),
        (
          ShopCustomRequestScreen(session: session, id: 5),
          T.chatMessageCustomer,
        ),
      ]) {
        await host(
          tester,
          session,
          KeyedSubtree(key: UniqueKey(), child: screen),
        );
        expect(find.text(label.en), findsOneWidget, reason: '$screen');
      }
      await finish(tester, session);

      session = await signedIn(['super_admin']);
      for (final screen in <Widget>[
        OrderScreen(session: session, id: 7, admin: true),
        PublicProductScreen(session: session, id: 7),
        ShopScreen(session: session, slug: 'saras-clay'),
      ]) {
        await host(
          tester,
          session,
          KeyedSubtree(key: UniqueKey(), child: screen),
        );
        expect(find.byIcon(Icons.chat_bubble_outline), findsNothing);
      }
      await finish(tester, session);
    });

    testWidgets(
      'a shop reaching the chat from an order sees no Customer name',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([
          talk(
            'a1b2c3zzzz',
            incoming: 1,
            shop: true,
            name: null,
            code: 'a1b2c3',
          ),
        ])..lookups['order=7'] = 'a1b2c3zzzz';
        final session = await messagingSession(
          server,
          roles: ['customer', 'artisan'],
          other: pages,
        );
        await host(
          tester,
          session,
          OrderScreen(session: session, id: 7, artisan: true),
        );
        expect(find.textContaining('Very Private'), findsWidgets);
        await tapText(tester, T.chatMessageCustomer.en);
        await settle(tester);
        expect(find.textContaining('a1b2c3'), findsWidgets);
        expect(find.textContaining('Very Private'), findsNothing);
        await write(tester, 'On its way');
        expect(sentBody(server), {'body': 'On its way', 'order': 7});
        await finish(tester, session);
      },
    );

    testWidgets('a guest on a product is asked to sign in', (tester) async {
      phone(tester);
      final session = await fakeSession(pages);
      await host(tester, session, PublicProductScreen(session: session, id: 7));
      await tapText(tester, T.chatAskArtisan.en);
      expect(find.text(T.chatSignInTitle.en), findsOneWidget);
      await finish(tester, session);
    });
  });

  group('read markers with a long message', () {
    final long = 'word ' * 398; // near the 2,000 limit

    testWidgets(
      'a sliver beside the keyboard reads nothing, and it is never stuck',
      (tester) async {
        phone(tester, const Size(320, 560));
        final c = FakeChat('one')
          ..mine('hi')
          ..receive(long)
          ..receive('after it');
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        tester.view.viewInsets = const FakeViewPadding(bottom: 300);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        await tester.enterText(field, 'typing a reply');
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(tester.takeException(), isNull);
        expect(
          tester.getSize(find.byType(CustomScrollView)).height,
          inExclusiveRange(48, 96),
          reason: 'the context row gives its room to the messages',
        );
        expect(c.read, 0);

        tester.view.resetViewInsets();
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(c.read, 2, reason: 'the long message fills the list');

        for (var i = 0; i < 80 && c.read < 3; i++) {
          expect(c.read, 2, reason: 'never past what was not on screen');
          await tester.drag(
            find.byType(CustomScrollView),
            const Offset(0, -150),
          );
          await settle(tester);
        }
        expect(c.read, 3);
        await finish(tester, session);
      },
    );

    testWidgets('nothing is read while inactive, covered or after leaving', (
      tester,
    ) async {
      phone(tester);
      final c = talk('one', own: 1);
      final server = FakeMessaging([c]);
      final session = await messagingSession(server);
      await host(tester, session, const Scaffold());
      final navigator = tester.state<NavigatorState>(find.byType(Navigator));
      unawaited(
        openChat(
          tester.element(find.byType(Scaffold)),
          session,
          const ChatTarget.conversation('one', shop: false),
        ),
      );
      await settle(tester);

      // A system panel over the app: inactive, not hidden.
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      c.receive('under the panel');
      await tester.pump(chatOpenEvery);
      await settle(tester);
      expect(find.text('under the panel'), findsOneWidget);
      expect(c.read, 0);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump(chatOpenEvery);
      await settle(tester);
      expect(c.read, 2);

      unawaited(
        showDialog<void>(
          context: navigator.context,
          builder: (_) => const AlertDialog(),
        ),
      );
      await settle(tester);
      c.receive('behind a dialog');
      await tester.pump(chatOpenEvery);
      await settle(tester);
      expect(c.read, 2);
      navigator.pop();
      await tester.pumpAndSettle();
      navigator.pop(); // leaves the conversation
      await tester.pumpAndSettle();
      server.log.clear();
      c.receive('after leaving');
      await tester.pump(const Duration(seconds: 30));
      expect(server.count('GET conversations/one'), 0);
      expect(server.count('POST conversations/one/read/'), 0);
      await finish(tester, session);
    });

    testWidgets(
      'sending from the unread boundary does not read what it jumps over',
      (tester) async {
        phone(tester);
        final c = talk(
          'one',
          own: 1,
          incoming: 40,
          text: 'one\ntwo\nthree\nfour',
        );
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        final read = c.read;
        expect(read, lessThan(41));
        await write(tester, 'answering');
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(
          find.text('answering'),
          findsOneWidget,
          reason: 'the list is at the bottom',
        );
        expect(c.read, read);
        await finish(tester, session);
      },
    );
  });

  group('recovery details', () {
    testWidgets(
      'the saved entry keeps every input, and a restart repeats them exactly',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([talk('one', own: 1)])
          ..lookups['order=9'] = 'one';
        for (final (target, extra) in <(ChatTarget, Map<String, Object>)>[
          (
            const ChatTarget.shop(
              'saras-clay',
              attach: (product: true, id: 7, label: 'Bowl'),
            ),
            {'kind': 'shop', 'shop': 'saras-clay', 'product': 7},
          ),
          (
            const ChatTarget.order(
              9,
              shop: false,
              attach: (product: false, id: 9, label: 'DK-9'),
            ),
            {'order': 9},
          ),
        ]) {
          final store = MemoryStore();
          var session = await messagingSession(server, store: store);
          await chat(tester, session, target);
          server.loseRequest = true;
          await write(tester, 'with context');
          final saved =
              (jsonDecode(store.values['messaging_1']!) as List).single
                  as Map<String, dynamic>;
          expect(saved['body'], {...extra, 'body': 'with context'});
          expect(saved.keys, containsAll(['key', 'ref', 'body', 'created']));
          expect(saved['ref'], extra.containsKey('kind') ? null : 'one');
          final key = saved['key'] as String;
          await finish(tester, session);

          session = await messagingSession(server, store: store);
          final entry = session.messaging.pending(false).single;
          await session.messaging.sendAgain(entry);
          expect(sentBody(server), {...extra, 'body': 'with context'});
          expect(sendKeys(server).last, key);
          expect(session.messaging.pending(false), isEmpty);
          await finish(tester, session);
        }
      },
    );

    testWidgets(
      'a refusal settles a retry only when the server looked under the key',
      (tester) async {
        final server = FakeMessaging([talk('one', own: 1)]);
        final session = await messagingSession(server);
        final store = session.messaging;
        for (final (status, code, settles, settlesFirst) in [
          (400, 'validation_error', true, true),
          (409, 'read_only', true, true),
          (409, 'conversation_closed', true, true),
          (409, 'awaiting_reply', true, true),
          (409, 'message_limit', true, true),
          (409, 'conversation_limit', true, true),
          (409, 'try_again', false, true),
          (400, 'parse_error', false, true),
          (403, 'permission_denied', false, true),
          (404, 'not_found', false, true),
          (429, 'throttled', false, true),
          (500, 'server_error', false, false),
        ]) {
          // The first and only try.
          var message = store.draft(
            shop: false,
            ref: 'one',
            body: {'body': 'x'},
          );
          server.refuse = (status, code, null);
          await expectLater(store.submit(message), throwsA(anything));
          expect(message.refused, settlesFirst, reason: 'first $status');
          store.discard(message.key);
          // A retry after an unanswered try.
          message = store.draft(shop: false, ref: 'one', body: {'body': 'x'});
          server.loseRequest = true;
          await expectLater(store.submit(message), throwsA(anything));
          expect(message.refused, isFalse);
          server.refuse = (status, code, null);
          await expectLater(store.sendAgain(message), throwsA(anything));
          expect(message.refused, settles, reason: 'retry $status');
          store.discard(message.key);
        }
        await finish(tester, session);
      },
    );

    testWidgets('a key conflict does not bring back a discarded entry', (
      tester,
    ) async {
      final server = FakeMessaging([talk('one', own: 1)]);
      final storage = MemoryStore();
      final session = await messagingSession(server, store: storage);
      final store = session.messaging;
      final message = store.draft(shop: false, ref: 'one', body: {'body': 'x'});
      server
        ..gate = Completer<void>()
        ..refuse = (409, 'idempotency_conflict', null);
      final sending = store.submit(message).then((_) {}, onError: (_) {});
      await tester.pump();
      store.discard(message.key);
      server.gate!.complete();
      server.gate = null;
      await sending;
      await settle(tester);
      expect(store.pending(false), isEmpty);
      expect(storage.values.containsKey('messaging_1'), isFalse);
      await finish(tester, session);
    });

    testWidgets(
      'a key the server holds for another message proves nothing about this one',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 1);
        final server = FakeMessaging([c]);
        final storage = MemoryStore();
        final session = await messagingSession(server, store: storage);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        server.loseRequest = true;
        await write(tester, 'the words');
        final first = sendKeys(server).single;
        await tester.enterText(field, '');
        await tester.pump();
        server.refuse = (409, 'idempotency_conflict', null);
        await tapText(tester, T.chatSendAgain.en);
        await settle(tester);
        expect(find.text(T.chatPendingTitle.en), findsOneWidget);
        expect(find.text(T.chatNotSentTitle.en), findsNothing);
        expect(find.text(T.chatErrKey.en), findsOneWidget);
        final entry = session.messaging.pending(false).single;
        expect((entry.text, entry.refused), ('the words', false));
        expect(
          entry.key,
          isNot(first),
          reason: 'a lookup of the old key would find the other message',
        );
        expect(
          (jsonDecode(storage.values['messaging_1']!) as List).single['key'],
          entry.key,
        );
        await tester.pump(const Duration(minutes: 1));
        expect(
          server.posts,
          hasLength(2),
          reason: 'the lost try and the one asked for, no more',
        );
        await tapText(tester, T.chatSendAgain.en);
        await settle(tester);
        expect(server.log, contains('GET submissions/${entry.key}/'));
        expect(sendKeys(server).last, entry.key);
        expect(c.messages.map((m) => m.body), ['mine 1', 'the words']);
        expect(session.messaging.pending(false), isEmpty);
        await finish(tester, session);
      },
    );

    testWidgets(
      'a refused retry says it was not sent, and can be edited or discarded',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 1);
        final server = FakeMessaging([c]);
        final store = MemoryStore();
        final session = await messagingSession(server, store: store);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        server.loseRequest = true;
        await write(tester, 'the words');
        expect(find.text(T.chatPendingTitle.en), findsOneWidget);
        await tester.enterText(field, '');
        await tester.pump();
        server.refuse = (409, 'awaiting_reply', null);
        await tapText(tester, T.chatSendAgain.en);
        await settle(tester);
        expect(find.text(T.chatNotSentTitle.en), findsOneWidget);
        expect(find.text(T.chatPendingTitle.en), findsNothing);
        expect(find.text(T.chatErrAwaiting.en), findsOneWidget);
        expect(
          (jsonDecode(store.values['messaging_1']!) as List).single['refused'],
          isTrue,
        );
        await tapText(tester, T.edit.en);
        await settle(tester);
        expect(tester.widget<TextField>(field).controller!.text, 'the words');
        expect(session.messaging.pending(false), isEmpty);

        // Changed after a refusal: a new message, with no warning about the old one.
        server.refuse = (409, 'read_only', null);
        server.loseRequest = true;
        await write(tester, 'the words');
        await tapText(tester, T.chatSendAgain.en);
        await settle(tester);
        await tester.enterText(field, '');
        await tester.pump();
        await tapText(tester, T.chatDiscard.en);
        expect(find.text(T.chatDiscardText.en), findsNothing);
        await tapText(tester, T.chatDiscard.en);
        await settle(tester);
        expect(session.messaging.pending(false), isEmpty);
        expect(c.last, 1);
        await finish(tester, session);
      },
    );

    testWidgets('a refusal after the field was changed keeps both texts', (
      tester,
    ) async {
      phone(tester);
      final c = talk('one', own: 1);
      final server = FakeMessaging([c]);
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      await tester.enterText(field, 'first words');
      await tester.pump();
      server
        ..gate = Completer<void>()
        ..refuse = (409, 'awaiting_reply', null);
      await tester.tap(sendButton);
      await tester.pump();
      await tester.enterText(field, 'second words');
      await tester.pump();
      server.gate!.complete();
      server.gate = null;
      await settle(tester);
      expect(find.text(T.chatNotSentTitle.en), findsOneWidget);
      expect(find.text('first words'), findsOneWidget);
      expect(tester.widget<TextField>(field).controller!.text, 'second words');
      expect(
        find.text(T.edit.en),
        findsNothing,
        reason: 'it would overwrite the new text',
      );

      await tester.tap(
        sendButton,
      ); // the other message goes; the refused one stays
      await settle(tester);
      expect(c.messages.last.body, 'second words');
      expect(find.text(T.chatNotSentTitle.en), findsOneWidget);
      await tapText(tester, T.edit.en);
      await settle(tester);
      expect(tester.widget<TextField>(field).controller!.text, 'first words');
      await tester.tap(sendButton);
      await settle(tester);
      expect(c.messages.last.body, 'first words');
      expect(session.messaging.pending(false), isEmpty);
      await finish(tester, session);
    });

    testWidgets('a refusal that arrives after leaving keeps the words', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)]);
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      await tester.enterText(field, 'sent and left');
      await tester.pump();
      server
        ..gate = Completer<void>()
        ..refuse = (409, 'conversation_closed', null);
      await tester.tap(sendButton);
      await tester.pump();
      await tester.pumpWidget(const SizedBox());
      server.gate!.complete();
      server.gate = null;
      await settle(tester);
      final kept = session.messaging.pending(false).single;
      expect((kept.text, kept.refused), ('sent and left', true));
      await finish(tester, session);
    });

    testWidgets('after a day it is neither shown nor sent, without a restart', (
      tester,
    ) async {
      final server = FakeMessaging([talk('one', own: 1)]);
      final storage = MemoryStore();
      final session = await messagingSession(server, store: storage);
      final store = session.messaging;
      var clock = DateTime(2026, 12, 13, 9);
      store.now = () => clock;
      final message = store.draft(shop: false, ref: 'one', body: {'body': 'x'});
      server.loseRequest = true;
      await expectLater(store.submit(message), throwsA(anything));
      clock = clock.add(const Duration(hours: 23, minutes: 59));
      expect(store.pending(false), hasLength(1));
      clock = clock.add(const Duration(minutes: 2));
      expect(store.pending(false), isEmpty);
      server.log.clear();
      expect(await store.sendAgain(message), isNull);
      expect(server.log, isEmpty);
      await settle(tester);
      expect(storage.values.containsKey('messaging_1'), isFalse);
      await finish(tester, session);
    });

    testWidgets('signing out from the offline start screen removes it too', (
      tester,
    ) async {
      final server = FakeMessaging([talk('one', own: 1)]);
      final storage = MemoryStore();
      final session = await messagingSession(server, store: storage);
      server.loseRequest = true;
      await expectLater(
        session.messaging.submit(
          session.messaging.draft(shop: false, ref: 'one', body: {'body': 'x'}),
        ),
        throwsA(anything),
      );
      await finish(tester, session);
      final offline = await fakeSession(
        (r) async => throw http.ClientException('offline'),
        store: storage,
        user: null,
      );
      storage.values.addAll({'access': 'a', 'refresh': 'r'});
      await offline.start();
      expect(offline.status, SessionStatus.offline);
      await offline.logout();
      expect(
        storage.values.keys.where((k) => k.startsWith('messaging_')),
        isEmpty,
      );
      await finish(tester, offline);
    });

    testWidgets(
      'a save still waiting when the account changes writes nothing for the next',
      (tester) async {
        final server = FakeMessaging([talk('one', own: 1)]);
        final storage = SlowStore();
        final session = await messagingSession(server, store: storage);
        storage.hold = Completer<void>();
        final messaging = session.messaging;
        final sending = messaging.submit(
          messaging.draft(shop: false, ref: 'one', body: {'body': 'private'}),
        );
        await tester.pump();
        messaging.reset(); // the session ends without a sign-out
        final next = messaging.restore(2, artisan: false);
        storage.hold!.complete();
        await next;
        expect(await sending, isNull);
        expect(storage.values.containsKey('messaging_2'), isFalse);
        expect(messaging.pending(false), isEmpty);
        expect(server.posts, isEmpty);
        await finish(tester, session);
      },
    );
  });

  testWidgets('an order beyond the picker is written to from its own screen', (
    tester,
  ) async {
    phone(tester);
    final c = talk('one', incoming: 1, shop: true, name: null, code: 'a1b2c3')
      ..writable = false
      ..reason = 'shop_not_public'
      ..orderException = true;
    final server = FakeMessaging([c, talk('other', shop: true)]);
    for (var id = 1; id <= 20; id++) {
      server.lookups['order=$id'] = id == 20 ? 'one' : 'other';
    }
    Map<String, Object?> order(int id) => {
      ...ord.Server().order(),
      'id': id,
      'number': 'DK-${'$id'.padLeft(6, '0')}',
      'status': 'preparing',
      'custom': false,
      'actions': <String>[],
      'customer_name': 'Very Private Name',
    };
    final session = await messagingSession(
      server,
      roles: ['customer', 'artisan'],
      other: (r) async {
        if (r.url.path == '/api/artisans/orders/20/') return json(order(20));
        return json(
          page([
            if (r.url.query == 'state=active')
              for (var id = 1; id <= 20; id++) order(id),
          ]),
        );
      },
    );
    await chat(
      tester,
      session,
      const ChatTarget.conversation('one', shop: true),
    );
    await tapText(tester, T.chatChooseOrder.en);
    await settle(tester);
    expect(server.count('GET conversations/lookup/'), 15);
    expect(
      find.text(T.chatNoOrders.en),
      findsOneWidget,
      reason: 'the message says where else to go',
    );
    await tester.tapAt(const Offset(20, 20)); // closes the sheet
    await settle(tester);

    await host(
      tester,
      session,
      OrderScreen(session: session, id: 20, artisan: true),
    );
    await tapText(tester, T.chatMessageCustomer.en);
    await settle(tester);
    await write(tester, 'ready tomorrow');
    expect(sentBody(server), {'body': 'ready tomorrow', 'order': 20});

    c.closedByOther = true;
    await tester.pump(chatOpenEvery);
    await settle(tester);
    expect(field, findsNothing, reason: 'closing beats the order exception');
    await finish(tester, session);
  });

  group('the composer', () {
    testWidgets('counts characters as the server does and refuses too many', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)]);
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      await tester.enterText(field, '👨‍👩‍👧‍👦 سڵاو‌');
      await tester.pump();
      expect(
        find.text(ltr('13/2000')),
        findsOneWidget,
      ); // code points, as the server counts
      await tester.enterText(field, 'a' * 2001);
      await tester.pump();
      expect(tester.widget<IconButton>(sendButton).onPressed, isNull);
      expect(find.textContaining('at most'), findsOneWidget);
      await tester.enterText(field, '   ');
      await tester.pump();
      expect(tester.widget<IconButton>(sendButton).onPressed, isNull);
      await finish(tester, session);
    });

    testWidgets(
      'sends once however often it is tapped, and keeps the text until it succeeds',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([talk('one', own: 1)]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        server.gate = Completer<void>();
        await tester.enterText(field, 'once');
        await tester.pump();
        await tester.tap(sendButton);
        await tester.pump();
        await tester.tap(find.byType(IconButton).last);
        await tester.pump();
        expect(tester.widget<TextField>(field).controller!.text, 'once');
        server.gate!.complete();
        server.gate = null;
        await settle(tester);
        expect(server.posts, ['POST conversations/one/messages/']);
        expect(tester.widget<TextField>(field).controller!.text, isEmpty);
        await finish(tester, session);
      },
    );

    testWidgets(
      'shows each refusal in the app’s words and keeps what was typed',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([talk('one', own: 1)]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        for (final (refusal, text) in [
          ((409, 'conversation_closed', null), T.chatErrClosed.en),
          ((409, 'read_only', null), T.chatErrReadOnly.en),
          ((409, 'awaiting_reply', null), T.chatErrAwaiting.en),
          ((409, 'message_limit', null), T.chatErrLimit.en),
          ((409, 'try_again', null), T.chatErrBusy.en),
          (
            (
              400,
              'validation_error',
              <String, Object>{
                'body': ['invalid_characters'],
              },
            ),
            T.chatBadChars.en,
          ),
        ]) {
          server.refuse = refusal;
          await write(tester, 'kept');
          expect(find.text(text), findsOneWidget, reason: refusal.$2);
          expect(tester.widget<TextField>(field).controller!.text, 'kept');
          expect(
            session.messaging.pending(false),
            isEmpty,
            reason: 'a definite refusal leaves nothing behind',
          );
        }
        server
          ..refuse = (429, 'throttled', null)
          ..retryAfter = 17;
        await write(tester, 'kept');
        expect(find.textContaining('17'), findsOneWidget);
        expect(session.messaging.pending(false), isEmpty);
        await finish(tester, session);
      },
    );
  });

  group('unanswered messages', () {
    testWidgets('a lost answer is looked up, never sent twice', (tester) async {
      phone(tester);
      final c = talk('one', own: 1);
      final server = FakeMessaging([c]);
      final store = MemoryStore();
      final session = await messagingSession(server, store: store);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      server.loseAnswer = true;
      await write(tester, 'did you get this?');
      expect(find.text(T.chatPendingTitle.en), findsOneWidget);
      expect(
        tester.widget<TextField>(field).controller!.text,
        'did you get this?',
      );
      final saved =
          (jsonDecode(store.values['messaging_1']!) as List).single as Map;
      expect(saved['body'], {'body': 'did you get this?'});
      expect(saved['ref'], 'one');
      expect(saved['key'], sendKeys(server).single);
      await tapText(tester, T.chatSendAgain.en);
      await settle(tester);
      expect(server.posts.where((p) => p.endsWith('/messages/')), hasLength(1));
      expect(c.last, 2);
      expect(store.values.containsKey('messaging_1'), isFalse);
      expect(find.text(T.chatPendingTitle.en), findsNothing);
      expect(tester.widget<TextField>(field).controller!.text, isEmpty);
      await finish(tester, session);
    });

    testWidgets(
      'one that never arrived is sent again with the same key and body',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 1);
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        server.loseRequest = true;
        await write(tester, 'first try');
        expect(c.last, 1);
        await tester.tap(sendButton); // unchanged text: the same submission
        await settle(tester);
        expect(c.last, 2);
        expect(sendKeys(server).toSet(), hasLength(1));
        expect(sentBody(server), sentBody(server, 1));
        expect(session.messaging.pending(false), isEmpty);
        await finish(tester, session);
      },
    );

    testWidgets(
      'an edited text is a new message, and the person is told what may happen',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 1);
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        server.loseAnswer = true;
        await write(tester, 'at five');
        await write(tester, 'at six');
        expect(find.text(T.chatEditedText.en), findsOneWidget);
        await tapText(tester, T.chatSendNew.en);
        await settle(tester);
        expect(sendKeys(server).toSet(), hasLength(2));
        expect(c.messages.map((m) => m.body), ['mine 1', 'at five', 'at six']);
        expect(session.messaging.pending(false), isEmpty);
        await finish(tester, session);
      },
    );

    testWidgets('discarding explains that the message may still have arrived', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)]);
      final store = MemoryStore();
      final session = await messagingSession(server, store: store);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      server.loseRequest = true;
      await write(tester, 'never mind');
      await tapText(tester, T.chatDiscard.en);
      expect(
        find.text(
          'Removing this only deletes it from this phone. If it was already sent, it may still appear in the conversation.',
        ),
        findsOneWidget,
      );
      await tapText(tester, T.chatDiscard.en);
      await settle(tester);
      expect(find.text(T.chatPendingTitle.en), findsNothing);
      expect(store.values.containsKey('messaging_1'), isFalse);
      expect(server.count('POST'), 1);
      await finish(tester, session);
    });

    /// A phone with one unanswered message saved by account 1.
    Future<MemoryStore> leftBehind(
      WidgetTester tester,
      FakeMessaging server, {
      bool arrived = false,
      MemoryStore? store,
    }) async {
      final phoneStore = store ?? MemoryStore();
      final session = await messagingSession(server, store: phoneStore);
      arrived ? server.loseAnswer = true : server.loseRequest = true;
      final messaging = session.messaging;
      await expectLater(
        messaging.submit(
          messaging.draft(
            shop: false,
            ref: 'one',
            body: {'body': 'left behind'},
          ),
          composer: () => true,
        ),
        throwsA(anything),
      );
      await finish(tester, session);
      return phoneStore;
    }

    testWidgets(
      'after a restart one that arrived is cleared by looking it up',
      (tester) async {
        final server = FakeMessaging([talk('one', own: 1)]);
        final store = await leftBehind(tester, server, arrived: true);
        expect(store.values.containsKey('messaging_1'), isTrue);
        server.log.clear();
        final session = await messagingSession(server, store: store);
        await settle(tester);
        expect(session.messaging.pending(false), isEmpty);
        expect(server.posts, isEmpty);
        expect(server.count('GET submissions/'), 1);
        expect(store.values.containsKey('messaging_1'), isFalse);
        await finish(tester, session);
      },
    );

    testWidgets(
      'after a restart one that did not arrive waits for the person',
      (tester) async {
        phone(tester);
        final c = talk('one', own: 1);
        final server = FakeMessaging([c]);
        final store = await leftBehind(tester, server);
        server.log.clear();
        final session = await messagingSession(server, store: store);
        await host(tester, session, InboxScreen(session: session));
        await tester.pump(const Duration(minutes: 2));
        expect(server.posts, isEmpty, reason: 'nothing is ever sent by itself');
        expect(find.text('left behind'), findsOneWidget);
        await tapText(tester, T.chatSendAgain.en);
        await settle(tester);
        expect(c.messages.last.body, 'left behind');
        expect(find.text(T.chatPendingTitle.en), findsNothing);
        await finish(tester, session);
      },
    );

    testWidgets(
      'restored offline it stays unconfirmed, and after a day it is dropped',
      (tester) async {
        final server = FakeMessaging([talk('one', own: 1)]);
        final store = await leftBehind(tester, server);
        server.down = true;
        final offline = await messagingSession(server, store: store);
        await settle(tester);
        expect(offline.messaging.pending(false), hasLength(1));
        await finish(tester, offline);
        server.down = false;

        final saved =
            (jsonDecode(store.values['messaging_1']!) as List).single
                as Map<String, dynamic>;
        saved['created'] = DateTime.now()
            .subtract(const Duration(hours: 25))
            .toIso8601String();
        store.values['messaging_1'] = jsonEncode([saved]);
        final later = await messagingSession(server, store: store);
        await settle(tester);
        expect(later.messaging.pending(false), isEmpty);
        expect(store.values.containsKey('messaging_1'), isFalse);
        await finish(tester, later);
      },
    );

    testWidgets(
      'signing out removes it; an expired session and another account keep their own',
      (tester) async {
        final server = FakeMessaging([talk('one', own: 1)]);
        final store = await leftBehind(tester, server);
        // Another account on the same phone neither sees nor touches it.
        final other = await messagingSession(server, store: store, id: 2);
        await settle(tester);
        expect(other.messaging.pending(false), isEmpty);
        await other.logout();
        expect(store.values.containsKey('messaging_1'), isTrue);
        // The server ends account 1's session: the message stays for when they sign in again.
        var ended = false;
        final expiring = await fakeSession(
          (r) async =>
              ended && r.url.path.endsWith('/summary/') ||
                  r.url.path == '/api/auth/refresh/'
              ? failure('not_authenticated', 401)
              : server(r),
          user: account(),
          store: store,
        );
        await settle(tester);
        ended = true;
        await expectLater(expiring.api.messageSummary(), throwsA(anything));
        expect(expiring.status, SessionStatus.signedOut);
        expect(store.values.containsKey('messaging_1'), isTrue);
        await finish(tester, expiring);
        // Signing out on purpose removes it.
        final again = await messagingSession(server, store: store);
        await settle(tester);
        expect(again.messaging.pending(false), hasLength(1));
        await again.logout();
        await settle(tester);
        expect(store.values.containsKey('messaging_1'), isFalse);
        await finish(tester, again);
      },
    );

    testWidgets(
      'a slow save cannot bring a message back after sign-out, and nothing is sent',
      (tester) async {
        final server = FakeMessaging([talk('one', own: 1)]);
        final store = SlowStore();
        final session = await messagingSession(server, store: store);
        final messaging = session.messaging;
        store.hold = Completer<void>();
        final sending = messaging.submit(
          messaging.draft(shop: false, ref: 'one', body: {'body': 'private'}),
          composer: () => true,
        );
        await tester.pump();
        final leaving = session.logout();
        await tester.pump();
        store.hold!.complete();
        await leaving;
        expect(await sending, isNull);
        await settle(tester);
        expect(
          store.values.keys.where((k) => k.startsWith('messaging_')),
          isEmpty,
        );
        expect(server.posts, isEmpty);
        await finish(tester, session);
      },
    );
  });

  group('sessions', () {
    testWidgets('a shop message left by a former Artisan stays gone', (
      tester,
    ) async {
      final server = FakeMessaging([talk('shop', shop: true, incoming: 1)]);
      final store = MemoryStore();
      final artisan = await messagingSession(
        server,
        store: store,
        roles: ['customer', 'artisan'],
      );
      server.loseRequest = true;
      final messaging = artisan.messaging;
      await expectLater(
        messaging.submit(
          messaging.draft(shop: true, ref: 'shop', body: {'body': 'x'}),
          composer: () => true,
        ),
        throwsA(anything),
      );
      await finish(tester, artisan);
      server.log.clear();
      final later = await messagingSession(server, store: store);
      await settle(tester);
      expect(later.messaging.pending(true), isEmpty);
      expect(server.count('GET submissions/'), 0);
      await finish(tester, later);
    });

    testWidgets(
      'answers for an earlier account are dropped and polling stops',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([talk('one', incoming: 1)]);
        final session = await messagingSession(server);
        await pumpApp(tester, session);
        await settle(tester);
        expect(session.messaging.customerUnread, 1);
        server.gate = Completer<void>();
        final pendingAnswer = session.messaging
            .refreshInbox(false)
            .then((_) {}, onError: (_) {});
        await session.logout();
        server.gate!.complete();
        server.gate = null;
        await pendingAnswer;
        await settle(tester);
        expect(session.messaging.customerUnread, 0);
        expect(session.messaging.inbox(false).rows, isEmpty);
        server.log.clear();
        await tester.pump(const Duration(minutes: 5));
        expect(server.log, isEmpty);
        await finish(tester, session);
      },
    );

    testWidgets('losing the Artisan role keeps the Customer side', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([
        talk('mine', incoming: 1),
        talk('shop', shop: true, incoming: 1),
      ]);
      var roles = ['customer', 'artisan'];
      final storage = MemoryStore()
        ..values.addAll({'access': 'a', 'refresh': 'r'});
      final session = await fakeSession(
        (r) async => r.url.path == '/api/auth/me/'
            ? json(account(roles: roles))
            : r.url.path.startsWith('/api/messages/')
            ? server(r)
            : failure('not_found', 404),
        store: storage,
      );
      await settle(tester);
      final messaging = session.messaging;
      await messaging.refreshSummary();
      await messaging.refreshInbox(false);
      await messaging.refreshInbox(true);
      server.loseRequest = true;
      await expectLater(
        messaging.submit(
          messaging.draft(shop: true, ref: 'shop', body: {'body': 'x'}),
          composer: () => true,
        ),
        throwsA(anything),
      );
      expect(messaging.shopUnread, 1);
      roles = ['customer'];
      await session.refreshUser();
      expect(messaging.shopUnread, 0);
      expect(messaging.inbox(true).rows, isEmpty);
      expect(messaging.pending(true), isEmpty);
      expect(messaging.customerUnread, 1);
      expect(messaging.inbox(false).rows, hasLength(1));
      await finish(tester, session);
    });

    testWidgets('staff have no messaging and no messaging requests', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging();
      final session = await messagingSession(
        server,
        roles: ['admin'],
        other: (r) async => json(page([])),
      );
      await pumpApp(tester, session);
      await tester.pump(const Duration(minutes: 2));
      expect(find.byTooltip(T.chatTitle.en), findsNothing);
      expect(server.log, isEmpty);
      await host(
        tester,
        session,
        Scaffold(
          body: ChatButton(
            session: session,
            label: T.chatMessageShop,
            target: const ChatTarget.shop('s'),
          ),
        ),
      );
      expect(find.text(T.chatMessageShop.en), findsNothing);
      await finish(tester, session);
    });

    testWidgets('a guest is invited to sign in', (tester) async {
      phone(tester);
      final session = await fakeSession((r) async => http.Response('', 404));
      await host(
        tester,
        session,
        Scaffold(
          body: ChatButton(
            session: session,
            label: T.chatAskArtisan,
            target: const ChatTarget.shop('s'),
          ),
        ),
      );
      await tapText(tester, T.chatAskArtisan.en);
      expect(find.text(T.chatSignInTitle.en), findsOneWidget);
      await finish(tester, session);
    });
  });

  group('polling', () {
    testWidgets('keeps the approved pace and slows down when nothing happens', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)]);
      final session = await messagingSession(server);
      final store = session.messaging..watch();
      await settle(tester);
      server.log.clear();
      await tester.pump(const Duration(seconds: 90));
      expect(server.count('GET summary/'), 3);
      store.unwatch();

      await host(tester, session, InboxScreen(session: session));
      server.log.clear();
      for (var i = 0; i < 60; i++) {
        await tester.pump(const Duration(seconds: 1));
      }
      expect(server.count('GET conversations/?'), inInclusiveRange(2, 3));

      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      Future<int> polls(int seconds) async {
        server.log.clear();
        for (var i = 0; i < seconds; i++) {
          await tester.pump(const Duration(seconds: 1));
        }
        return server.count('GET conversations/one/messages/');
      }

      expect(await polls(60), inInclusiveRange(11, 12));
      await polls(150);
      expect(
        await polls(60),
        inInclusiveRange(4, 5),
        reason: 'quiet for three minutes: every 15 seconds',
      );
      await tester.enterText(field, 'typing');
      expect(
        await polls(60),
        inInclusiveRange(11, 13),
        reason: 'activity brings back every 5 seconds',
      );
      // Within the shared read budget even with everything running.
      store.watch();
      await polls(60);
      expect(server.log.length, lessThan(40));
      store.unwatch();
      await finish(tester, session);
    });

    testWidgets('sends nothing in the background and reads again on return', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)]);
      final session = await messagingSession(server);
      var clock = DateTime(2026, 12, 12, 10);
      session.messaging.now = () => clock;
      await host(tester, session, InboxScreen(session: session));
      server.log.clear();
      background(tester);
      clock = clock.add(const Duration(minutes: 3));
      await tester.pump(const Duration(minutes: 3));
      expect(server.log, isEmpty);
      foreground(tester);
      await settle(tester);
      expect(server.count('GET conversations/?'), 1);
      expect(
        session.messaging.inbox(false).stale,
        isFalse,
        reason: 'reloaded from the top',
      );
      await finish(tester, session);
    });

    testWidgets(
      'waits longer after failures, up to a minute, and as long as the server asks',
      (tester) async {
        var calls = 0;
        ApiErrorFor? failWith = const ApiErrorFor.network();
        final server = FakeMessaging();
        final session = await messagingSession(server);
        final poller = session.messaging.poll(() async {
          calls++;
          failWith?.raise();
        }, () => const Duration(seconds: 5));
        Future<int> after(Duration time) async {
          final before = calls;
          for (var i = 0; i < time.inSeconds; i++) {
            await tester.pump(const Duration(seconds: 1));
          }
          return calls - before;
        }

        expect(calls, 1);
        expect(
          await after(const Duration(seconds: 7)),
          0,
          reason: 'backing off',
        );
        expect(
          await after(const Duration(minutes: 10)),
          inInclusiveRange(9, 16),
          reason: 'never slower than a minute',
        );
        failWith = const ApiErrorFor.throttled(90);
        final seen = calls;
        while (calls == seen) {
          await tester.pump(const Duration(seconds: 1));
        }
        expect(
          await after(const Duration(seconds: 85)),
          0,
          reason: 'Retry-After is respected',
        );
        failWith = null;
        await after(const Duration(seconds: 10));
        expect(
          await after(const Duration(seconds: 60)),
          inInclusiveRange(11, 12),
          reason: 'back to the normal pace',
        );
        session.messaging.stop(poller);
        expect(await after(const Duration(minutes: 1)), 0);
        await finish(tester, session);
      },
    );

    testWidgets('never runs two requests of one kind at once', (tester) async {
      final server = FakeMessaging();
      final session = await messagingSession(server);
      server.gate = Completer<void>();
      final poller = session.messaging.poll(
        session.messaging.refreshSummary,
        () => const Duration(seconds: 5),
      );
      poller.now();
      poller.now();
      await tester.pump(const Duration(seconds: 12));
      expect(server.count('GET summary/'), 1);
      server.gate!.complete();
      server.gate = null;
      await settle(tester);
      expect(
        server.count('GET summary/'),
        2,
        reason: 'asked again once, after the first ended',
      );
      session.messaging.stop(poller);
      await finish(tester, session);
    });
  });

  group('languages and layout', () {
    for (final language in AppLanguage.values) {
      for (final size in const [Size(320, 560), Size(1280, 800)]) {
        testWidgets(
          '${language.code} at ${size.width.toInt()}: inbox and conversation fit',
          (tester) async {
            phone(tester, size);
            const long =
                'Sara’s extraordinarily long handmade ceramics and homemade preserves workshop of Erbil';
            final c = FakeChat('one', name: long)
              ..receive(
                'A long message مع نص عربي و کوردی تێکەڵ، 12345 https://example.com/${'x' * 80} ' *
                    4,
              )
              ..mine('👨‍👩‍👧‍👦 سڵاو');
            final shop = FakeChat('two', shop: true, name: null, code: 'a1b2c3')
              ..receive('hello');
            final server = FakeMessaging([c, shop]);
            final session = await messagingSession(
              server,
              language: language.code,
              roles: ['customer', 'artisan'],
            );
            final rtl = language != AppLanguage.en;
            await host(tester, session, InboxScreen(session: session));
            expect(tester.takeException(), isNull);
            expect(
              Directionality.of(tester.element(find.text(long))),
              rtl ? TextDirection.rtl : TextDirection.ltr,
            );
            await host(
              tester,
              session,
              InboxScreen(
                key: const ValueKey('shop'),
                session: session,
                shop: true,
              ),
            );
            expect(
              find.textContaining(
                T.chatCustomer.text(language).split(' ').first,
              ),
              findsOneWidget,
            );

            await chat(
              tester,
              session,
              const ChatTarget.conversation('one', shop: false),
            );
            expect(tester.takeException(), isNull);
            expect(find.text(T.chatPrivacy.text(language)), findsOneWidget);
            // The keyboard covers most of the screen.
            tester.view.viewInsets = const FakeViewPadding(bottom: 300);
            await tester.pump();
            await tester.enterText(field, 'long ' * 60);
            await settle(tester);
            expect(tester.takeException(), isNull);
            c.closedByOther = true;
            server.down = false;
            await tester.pump(chatOpenEvery);
            await settle(tester);
            expect(
              find.text(T.chatClosedByOther.text(language)),
              findsOneWidget,
            );
            server.down = true;
            await tester.pump(chatOpenEvery);
            await settle(tester);
            expect(find.text(T.offline.text(language)), findsOneWidget);
            expect(tester.takeException(), isNull);
            await finish(tester, session);
          },
        );
      }
    }
  });

  testWidgets(
    'the app bar and the Studio show unread conversations to an Artisan',
    (tester) async {
      phone(tester);
      final server = FakeMessaging([
        talk('a', incoming: 1),
        talk('b', incoming: 1),
        talk('c', shop: true, incoming: 1),
      ]);
      final session = await messagingSession(
        server,
        roles: ['customer', 'artisan'],
      );
      await tester.pumpWidget(DastkarApp(session: session));
      await settle(tester);
      expect(
        find.descendant(of: find.byType(AppBar), matching: find.text('2')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byType(NavigationBar),
          matching: find.text('1'),
        ),
        findsOneWidget,
      );
      await finish(tester, session);
    },
  );

  group('answers that arrive late', () {
    testWidgets('a send answered after closing cannot reopen the composer', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)]);
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      final late_ = Completer<void>();
      server
        ..hold = late_
        ..holdOf = 'POST conversations/one/messages/';
      await write(tester, 'just before closing');
      await tester.tap(find.byType(PopupMenuButton<bool>));
      await tester.pumpAndSettle();
      await tester.tap(find.text(T.chatCloseAction.en));
      await tester.pumpAndSettle();
      await tapText(tester, T.chatCloseAction.en);
      await settle(tester);
      late_.complete();
      await settle(tester);
      session.messaging.discard('none');
      await settle(tester);
      expect(field, findsNothing);
      expect(find.text(T.chatClosedByMe.en), findsOneWidget);
      await finish(tester, session);
    });

    testWidgets(
      'an inbox asked before mark as read cannot bring the badge back',
      (tester) async {
        phone(tester);
        final server = FakeMessaging([talk('one', incoming: 2)]);
        final session = await messagingSession(server);
        await host(tester, session, InboxScreen(session: session));
        final late_ = Completer<void>();
        server
          ..hold = late_
          ..holdOf = 'GET conversations/';
        await tester.pump(
          chatInboxEvery,
        ); // asked while the conversation was unread
        await tester.tap(find.byType(PopupMenuButton<void>));
        await tester.pumpAndSettle();
        await tester.tap(find.text(T.chatMarkRead.en));
        await settle(tester);
        expect(session.messaging.inbox(false).rows.single.unreadCount, 0);
        late_.complete();
        await settle(tester);
        expect(session.messaging.inbox(false).rows.single.unreadCount, 0);
        expect(find.byType(PopupMenuButton<void>), findsNothing);
        await finish(tester, session);
      },
    );

    testWidgets('a page asked before closing cannot reopen the composer', (
      tester,
    ) async {
      phone(tester);
      final server = FakeMessaging([talk('one', own: 1)]);
      final session = await messagingSession(server);
      await chat(
        tester,
        session,
        const ChatTarget.conversation('one', shop: false),
      );
      final late_ = Completer<void>();
      server
        ..hold = late_
        ..holdOf = 'GET conversations/one/messages/';
      await tester.pump(chatOpenEvery); // asked while the conversation was open
      await tester.tap(find.byType(PopupMenuButton<bool>));
      await tester.pumpAndSettle();
      await tester.tap(find.text(T.chatCloseAction.en));
      await tester.pumpAndSettle();
      await tapText(tester, T.chatCloseAction.en);
      await settle(tester);
      expect(field, findsNothing);
      late_.complete();
      await settle(tester);
      session.messaging.discard(
        'none',
      ); // any rebuild shows what the screen now holds
      await settle(tester);
      expect(field, findsNothing);
      expect(find.text(T.chatClosedByMe.en), findsOneWidget);
      await finish(tester, session);
    });
  });

  group('a message area too small to read in, keyboard down', () {
    for (final (name, size, scale, refused) in [
      ('landscape at double text size', const Size(640, 320), 2.0, false),
      (
        'landscape with a refused message card',
        const Size(640, 360),
        1.0,
        true,
      ),
    ]) {
      testWidgets('$name: nothing is marked read until there is room', (
        tester,
      ) async {
        phone(tester, size);
        tester.platformDispatcher.textScaleFactorTestValue = scale;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        final c = talk('one', own: 1);
        final server = FakeMessaging([c]);
        final session = await messagingSession(server);
        await chat(
          tester,
          session,
          const ChatTarget.conversation('one', shop: false),
        );
        if (refused) {
          server.refuse = (409, 'awaiting_reply', null);
          await write(tester, 'word ' * 300);
          await tester.enterText(field, 'other');
          await settle(tester);
        }
        expect(
          tester.getSize(find.byType(CustomScrollView)).height,
          lessThan(96),
        );
        c.receive(
          'short',
        ); // one line: more than half of it can fit in the sliver
        await tester.pump(chatOpenEvery);
        await settle(tester);
        c.receive('long ' * 60); // taller than the sliver, not than a phone
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect((c.read, server.count('POST conversations/one/read/')), (0, 0));

        tester.platformDispatcher.textScaleFactorTestValue = 1.0;
        phone(tester, const Size(412, 915));
        await tester.pump(chatOpenEvery);
        await settle(tester);
        expect(c.read, c.last, reason: 'with room, reading works as before');
        await finish(tester, session);
      });
    }
  });
}
