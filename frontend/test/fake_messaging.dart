/// An in-memory stand-in for `/api/messages/`, shaped like the documented Stage 10.3 contract,
/// for one signed-in viewer. It decides nothing the app should decide.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/session.dart';
import 'package:http/http.dart' as http;

import 'fakes.dart';

class FakeChat {
  FakeChat(
    this.ref, {
    this.shop = false,
    this.custom = false,
    this.name = "Sara's Clay",
    this.code = 'saras-clay',
    this.writable = true,
    this.reason,
    this.orderException = false,
    this.requestId,
    this.requestStatus = 'submitted',
  });

  final String ref;
  final bool shop; // the viewer's side
  final bool custom;
  final String? name;
  final String code;
  bool writable;
  String? reason;
  bool orderException;
  final int? requestId;
  final String requestStatus;

  /// (mine, body, reference), numbered from 1.
  final messages =
      <({bool mine, String body, Map<String, Object?>? reference})>[];
  int read = 0;
  bool closedByMe = false;
  bool closedByOther = false;
  int activity = 0;

  int get last => messages.length;

  void receive(String body, {Map<String, Object?>? reference}) =>
      messages.add((mine: false, body: body, reference: reference));
  void mine(String body) =>
      messages.add((mine: true, body: body, reference: null));

  Map<String, Object?> message(int seq) {
    final m = messages[seq - 1];
    return {
      'seq': seq,
      'side': m.mine == shop ? 'shop' : 'customer',
      'mine': m.mine,
      'body': m.body,
      'created_at': '2026-12-12T10:00:00+03:00',
      'reference': m.reference,
    };
  }

  int? get firstUnread {
    for (var i = read; i < messages.length; i++) {
      if (!messages[i].mine) return i + 1;
    }
    return null;
  }

  int get unread => [
    for (var i = read; i < messages.length; i++)
      if (!messages[i].mine) i,
  ].length;

  Map<String, Object?> get state => {
    'read_seq': read,
    'last_seq': last,
    'first_unread_seq': firstUnread,
    'unread': unread > 0,
    'closed_by_me': closedByMe,
    'closed_by_other': closedByOther,
  };

  Map<String, Object?> get _counterpart => {
    'kind': shop ? 'customer' : 'shop',
    'name': shop ? null : name,
    'code': code,
  };

  bool get _open => writable && !closedByMe && !closedByOther;

  Map<String, Object?> get header => {
    'ref': ref,
    'kind': custom ? 'custom' : 'shop',
    'side': shop ? 'shop' : 'customer',
    'counterpart': _counterpart,
    'context': custom
        ? {
            'type': 'custom',
            'request': {
              'id': requestId ?? 4,
              'number': 'CR-000004',
              'status': requestStatus,
            },
            'order': null,
          }
        : {
            'type': 'shop',
            'shop': shop ? null : {'slug': code, 'name': name},
          },
    'writable': _open,
    'read_only_reason': closedByMe || closedByOther
        ? 'conversation_closed'
        : reason,
    'order_exception': orderException,
    'created_at': '2026-12-12T09:00:00+03:00',
    'last_activity_at': '2026-12-12T10:00:00+03:00',
    ...state,
  };

  Map<String, Object?> get row => {
    'ref': ref,
    'kind': custom ? 'custom' : 'shop',
    'side': shop ? 'shop' : 'customer',
    'counterpart': _counterpart,
    'preview': messages.lastOrNull?.body ?? '',
    'last_from_me': messages.lastOrNull?.mine ?? false,
    'last_activity_at': DateTime.utc(
      2026,
      12,
      12,
      10,
    ).add(Duration(seconds: activity)).toIso8601String(),
    'last_seq': last,
    'unread': unread > 0,
    'unread_count': unread,
    'writable': _open,
    'read_only_reason': reason,
    'closed_by_me': closedByMe,
    'closed_by_other': closedByOther,
  };
}

class FakeMessaging {
  FakeMessaging([List<FakeChat> chats = const []]) {
    for (final c in chats) {
      add(c);
    }
  }

  final chats = <String, FakeChat>{};
  final log = <String>[];
  final requests = <http.Request>[];
  final keys = <String, ({String ref, int seq})>{};

  /// What a lookup finds, by `shop=slug`, `order=id` or `request=id`.
  final lookups = <String, String>{};
  int pageSize = 30;
  int inboxSize = 30;

  /// Every request fails to arrive.
  bool down = false;

  /// The next send is stored but its answer is lost.
  bool loseAnswer = false;

  /// The next send never reaches the server.
  bool loseRequest = false;

  /// The next send is refused: (status, code, field codes).
  (int, String, Map<String, Object>?)? refuse;
  int? retryAfter;

  /// Stores text the way the server normalises it.
  bool tidy = false;

  /// Status of the shop inbox, for a role that was removed.
  int? shopStatus;

  /// Answers wait until this completes.
  Completer<void>? gate;

  /// The next request whose log line starts with [holdOf] is answered now and delivered only when
  /// this completes: an answer that was computed before something changed.
  Completer<void>? hold;
  String holdOf = '';

  void add(FakeChat chat) {
    chat.activity = chats.length;
    chats[chat.ref] = chat;
  }

  int count(String prefix) => log.where((l) => l.startsWith(prefix)).length;

  List<String> get posts => log.where((l) => l.startsWith('POST')).toList();

  int _unreadConversations(bool shop) =>
      chats.values.where((c) => c.shop == shop && c.unread > 0).length;

  Future<http.Response> call(http.Request r) async {
    final line = '${r.method} ${r.url.path.replaceFirst('/api/messages/', '')}';
    final waiting = hold != null && line.startsWith(holdOf) ? hold : null;
    if (waiting != null) hold = null;
    final answer = await _answer(r);
    if (waiting != null) await waiting.future;
    return answer;
  }

  Future<http.Response> _answer(http.Request r) async {
    var path = r.url.path.replaceFirst('/api/messages/', '');
    final query = r.url.query.isEmpty ? '' : '?${r.url.query}';
    log.add('${r.method} $path$query');
    requests.add(r);
    if (gate != null) await gate!.future;
    if (down) throw http.ClientException('offline');
    final q = r.url.queryParameters;
    final body = r.body.isEmpty
        ? <String, dynamic>{}
        : jsonDecode(r.body) as Map<String, dynamic>;
    final parts = path.split('/').where((s) => s.isNotEmpty).toList();

    if (path == 'summary/') {
      return json({
        'customer_unread_conversations': _unreadConversations(false),
        'shop_unread_conversations': _unreadConversations(true),
      });
    }
    if (path == 'conversations/lookup/') {
      final ref = lookups['${q.keys.single}=${q.values.single}'];
      return json({'conversation': ref == null ? null : chats[ref]!.header});
    }
    if (path == 'conversations/' && r.method == 'GET') {
      final shop = q['audience'] == 'shop';
      if (shop && shopStatus != null) {
        return failure('permission_denied', shopStatus!);
      }
      final all = chats.values.where((c) => c.shop == shop).toList()
        ..sort((a, b) => b.activity.compareTo(a.activity));
      final from = int.tryParse(q['cursor'] ?? '') ?? 0;
      final to = from + inboxSize;
      return json({
        'results': [for (final c in all.skip(from).take(inboxSize)) c.row],
        'next': to < all.length ? '$to' : null,
      });
    }
    if (parts.first == 'submissions') {
      final found = keys[parts[1]];
      if (found == null) return failure('not_found', 404);
      final chat = chats[found.ref]!;
      return json({
        'message': {...chat.message(found.seq), 'prev_seq': found.seq - 1},
        'replayed': true,
        'conversation': chat.header,
      });
    }
    final sending =
        r.method == 'POST' &&
        (path == 'conversations/' || path.endsWith('/messages/'));
    if (sending) return _send(r, parts, body);

    final chat = chats[parts[1]];
    if (chat == null) return failure('not_found', 404);
    if (parts.length == 2) return json(chat.header);
    switch (parts[2]) {
      case 'messages':
        final after = int.tryParse(q['after'] ?? '');
        final before = int.tryParse(q['before'] ?? '');
        final all = [for (var s = 1; s <= chat.last; s++) s];
        final wanted = after != null
            ? all.where((s) => s > after).take(pageSize).toList()
            : all
                  .where((s) => before == null || s < before)
                  .toList()
                  .reversed
                  .take(pageSize)
                  .toList()
                  .reversed
                  .toList();
        return json({
          'results': [for (final s in wanted) chat.message(s)],
          'has_older': wanted.isNotEmpty && wanted.first > 1,
          'has_newer': wanted.isNotEmpty && wanted.last < chat.last,
          'before': null,
          'after': wanted.lastOrNull,
          'state': chat.state,
        });
      case 'read':
        final through = body['through'] as int;
        if (through > chat.read) chat.read = through;
        return json(chat.header);
      case 'close':
        chat.closedByMe = true;
        return json(chat.header);
      case 'reopen':
        chat.closedByMe = false;
        return json(chat.header);
    }
    return failure('not_found', 404);
  }

  Future<http.Response> _send(
    http.Request r,
    List<String> parts,
    Map<String, dynamic> body,
  ) async {
    final key = r.headers['Idempotency-Key']!;
    if (loseRequest) {
      loseRequest = false;
      throw http.ClientException('offline');
    }
    if (refuse case final refusal?) {
      refuse = null;
      final (status, code, codes) = refusal;
      return json(
        {
          'error': {'code': code, 'message': 'server text', 'codes': ?codes},
        },
        status,
        {if (retryAfter != null) 'retry-after': '$retryAfter'},
      );
    }
    final replayed = keys.containsKey(key);
    late final FakeChat chat;
    if (replayed) {
      chat = chats[keys[key]!.ref]!;
    } else {
      if (parts.length == 1) {
        final target = body['shop'] != null
            ? 'shop=${body['shop']}'
            : body['request'] != null
            ? 'request=${body['request']}'
            : 'order=${body['order']}';
        final ref = lookups[target] ??= 'new${chats.length}';
        if (!chats.containsKey(ref)) {
          add(FakeChat(ref, custom: body['kind'] == 'custom'));
        }
        chat = chats[ref]!;
      } else {
        chat = chats[parts[1]]!;
      }
      final product = body['product'] as int?;
      final order = body['order'] as int?;
      chat.messages.add((
        mine: true,
        body: tidy
            ? (body['body'] as String).replaceAll(RegExp(r'\n{3,}'), '\n\n')
            : body['body'] as String,
        reference: product != null
            ? {
                'type': 'product',
                'available': true,
                'id': product,
                'title': 'Blue bowl',
                'price_iqd': 10000,
              }
            : order != null
            ? {
                'type': 'order',
                'available': true,
                'id': order,
                'number': 'DK-000009',
                'status': 'pending',
              }
            : null,
      ));
      keys[key] = (ref: chat.ref, seq: chat.last);
    }
    if (loseAnswer) {
      loseAnswer = false;
      throw http.ClientException('lost');
    }
    final seq = keys[key]!.seq;
    return json({
      'message': {...chat.message(seq), 'prev_seq': seq - 1},
      'replayed': replayed,
      if (parts.length == 1)
        'conversation': chat.header
      else
        'state': chat.state,
    }, replayed ? 200 : 201);
  }
}

/// A signed-in app whose messaging requests go to [server]; anything else goes to [other].
Future<Session> messagingSession(
  FakeMessaging server, {
  List<String> roles = const ['customer'],
  int id = 1,
  MemoryStore? store,
  String? language,
  Handler? other,
  Map<String, Object?>? user,
}) => fakeSession(
  (r) async {
    if (r.url.path.startsWith('/api/messages/')) return server(r);
    if (r.url.path == '/api/auth/logout/') return http.Response('', 204);
    if (other != null) return other(r);
    return failure('not_found', 404);
  },
  user: user ?? account(id: id, roles: roles, language: language ?? 'en'),
  store: store,
);
