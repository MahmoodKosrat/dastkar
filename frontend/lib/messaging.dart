/// In-app messages: unread badges, both inboxes, the open conversation, unanswered sends and the
/// polling they share. Every rule is the server's; this only shows what it answers and never
/// guesses a counter, a read marker or whether a message was sent.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/widgets.dart';

import 'api.dart';
import 'models.dart';
import 'storage.dart';

const chatSummaryEvery = Duration(seconds: 30);
const chatInboxEvery = Duration(seconds: 20);
const chatOpenEvery = Duration(seconds: 5);
const chatQuietEvery = Duration(seconds: 15);
const chatQuietAfter = Duration(minutes: 3);
const chatMaxBackoff = Duration(seconds: 60);

/// Returning after longer than this reloads an inbox from the top.
const chatReloadAfter = Duration(minutes: 2);

/// An unanswered send is kept this long, then dropped from the phone.
const chatPendingLife = Duration(hours: 24);

const chatMaxLength = 2000;

/// How many history pages one catch-up reads before the next tick goes on.
const _catchUpPages = 10;

/// Runs one request at a time, again after [every]. A failure waits longer (up to a minute, with
/// jitter) or as long as the server asks; a paused poller sends nothing.
class Poller {
  Poller(this._task, this._every, this._random);

  final Future<void> Function() _task;
  final Duration Function() _every;
  final Random _random;
  Timer? _timer;
  bool _running = false;
  bool _again = false;
  bool _paused = false;
  bool _done = false;
  int _failures = 0;

  /// Runs now; while a run is under way, once more when it ends.
  void now() => unawaited(_run());

  void pause() {
    _paused = true;
    _timer?.cancel();
  }

  void resume() {
    if (!_paused) return;
    _paused = false;
    now();
  }

  void dispose() {
    _done = true;
    _timer?.cancel();
  }

  Future<void> _run() async {
    _timer?.cancel();
    if (_done || _paused) return;
    if (_running) {
      _again = true;
      return;
    }
    _running = true;
    Duration? wait;
    try {
      await _task();
      _failures = 0;
    } on ApiError catch (error) {
      wait = _backoff(error.retryAfter);
    } catch (_) {
      wait = _backoff(
        null,
      ); // nothing is logged: an answer may hold message text
    }
    _running = false;
    if (_done || _paused) return;
    final again = _again;
    _again = false;
    if (again && wait == null) return _run();
    _timer = Timer(wait ?? _every(), () => unawaited(_run()));
  }

  Duration _backoff(int? retryAfter) {
    if (retryAfter != null) {
      final asked = Duration(seconds: retryAfter);
      return asked > _every() ? asked : _every();
    }
    _failures++;
    var wait = _every() * (1 << min(_failures, 5));
    if (wait > chatMaxBackoff) wait = chatMaxBackoff;
    return wait * (0.75 + _random.nextDouble() * 0.25);
  }
}

/// One side's conversations, newest activity first.
class ChatInbox {
  List<ChatRow> rows = [];
  String? next;
  bool loaded = false;
  bool stale = false; // the next refresh replaces everything
  ApiError? error;
}

/// A send whose answer has not arrived. [body] is posted again exactly as it is, under the same
/// [key], so the server can never store the message twice.
class PendingMessage {
  PendingMessage({
    required this.key,
    required this.shop,
    required this.ref,
    required this.body,
    required this.created,
    this.tries = 0,
    this.refused = false,
  });

  factory PendingMessage.fromJson(Map<String, dynamic> json) => PendingMessage(
    key: json['key'] as String,
    shop: json['shop'] as bool,
    ref: json['ref'] as String?,
    body: json['body'] as Map<String, dynamic>,
    created: DateTime.parse(json['created'] as String),
    tries: max(json['tries'] as int, 1),
    refused: json['refused'] == true,
  );

  /// Replaced only when the server holds another message under it.
  String key;

  /// Written from the shop's side.
  final bool shop;

  /// The conversation sent to; null when this message would start one.
  final String? ref;
  final Map<String, Object?> body;
  final DateTime created;
  int tries;
  bool sending = false;

  /// The server answered the last try with a refusal: this text was not sent.
  bool refused;

  String get text => body['body'] as String;
  String get target => chatTarget(
    ref: ref,
    shopSlug: body['shop'] as String?,
    order: body['order'] as int?,
    request: body['request'] as int?,
  );

  Map<String, Object?> toJson() => {
    'key': key,
    'shop': shop,
    'ref': ref,
    'body': body,
    'created': created.toIso8601String(),
    'tries': tries,
    'refused': refused,
  };
}

/// What a message is written to: a conversation, or what would start one.
String chatTarget({String? ref, String? shopSlug, int? order, int? request}) =>
    ref != null
    ? 'ref:$ref'
    : shopSlug != null
    ? 'shop:$shopSlug'
    : request != null
    ? 'request:$request'
    : 'order:$order';

class MessagingStore extends ChangeNotifier {
  MessagingStore(
    this.api,
    this._store, {
    required this.onRoleRefused,
    DateTime Function()? now,
    Random? random,
  }) : now = now ?? DateTime.now,
       _random = random ?? Random.secure();

  final ApiClient api;
  final KeyValueStore _store;

  /// The server refused the shop side: the account's roles are read again.
  final Future<void> Function() onRoleRefused;
  DateTime Function() now;
  final Random _random;

  int? _user;
  int _epoch =
      0; // changes with the account: answers for an earlier one are dropped
  int get epoch => _epoch;

  int customerUnread = 0;
  int shopUnread = 0;
  ChatInbox _customer = ChatInbox();
  ChatInbox _shop = ChatInbox();
  ChatInbox inbox(bool shop) => shop ? _shop : _customer;

  final _pending = <String, PendingMessage>{};
  Future<void> _disk = Future.value();

  final _pollers = <Poller>{};
  Poller? _summary;
  int _watchers = 0;
  AppLifecycleListener? _lifecycle;
  DateTime? _hiddenAt;
  bool foreground = true;

  /// How often the app came back after more than [chatReloadAfter]: lists then reload from the top.
  int longAbsences = 0;

  /// How many acknowledgements the server took: whatever counts message notices asks again, even
  /// when the conversation counts did not change.
  int reads = 0;

  // --- Polling --------------------------------------------------------------

  Poller poll(Future<void> Function() task, Duration Function() every) {
    _lifecycle ??= AppLifecycleListener(onHide: _hide, onShow: _show);
    final poller = Poller(task, every, _random);
    _pollers.add(poller);
    if (!foreground) poller.pause();
    poller.now();
    return poller;
  }

  void stop(Poller? poller) {
    poller?.dispose();
    _pollers.remove(poller);
  }

  void _hide() {
    foreground = false;
    _hiddenAt = now();
    for (final p in _pollers) {
      p.pause();
    }
  }

  void _show() {
    final since = _hiddenAt;
    foreground = true;
    _hiddenAt = null;
    if (since != null && now().difference(since) > chatReloadAfter) {
      _customer.stale = true;
      _shop.stale = true;
      longAbsences++;
      notifyListeners();
    }
    _expire();
    for (final p in [..._pollers]) {
      p.resume();
    }
  }

  /// The unread badges are polled while anything that shows them is on screen.
  void watch() {
    _watchers++;
    if (_user != null) {
      _summary ??= poll(refreshSummary, () => chatSummaryEvery);
    }
  }

  void unwatch() {
    if (--_watchers > 0) return;
    stop(_summary);
    _summary = null;
  }

  void summaryNow() => _summary?.now();

  void _noteRead() {
    reads++;
    summaryNow();
    notifyListeners();
  }

  Future<void> refreshSummary() async {
    final epoch = _epoch;
    final answer = await api.messageSummary();
    if (epoch != _epoch ||
        (answer.customer == customerUnread && answer.shop == shopUnread)) {
      return;
    }
    customerUnread = answer.customer;
    shopUnread = answer.shop;
    notifyListeners();
  }

  // --- Inboxes --------------------------------------------------------------

  /// Reads the first page again. It replaces its own range, so rows the server no longer returns
  /// there disappear; older pages already loaded stay until a [full] reload.
  Future<void> refreshInbox(bool shop, {bool full = false}) async {
    final epoch = _epoch;
    final asked = reads;
    final box = inbox(shop);
    final ({List<ChatRow> rows, String? next}) page;
    try {
      page = await api.chatInbox(shop: shop);
    } on ApiError catch (error) {
      if (epoch != _epoch || !identical(box, inbox(shop))) return;
      if (shop && error.status == 403) return _shopRefused();
      box.error = error;
      notifyListeners();
      rethrow;
    }
    if (epoch != _epoch || !identical(box, inbox(shop))) return;
    // Something was acknowledged while this was on its way: its unread counts are old.
    if (asked != reads) return refreshInbox(shop, full: full);
    final seen = {for (final r in page.rows) r.ref};
    var deeper = const <ChatRow>[];
    // Older rows are kept only when the page overlaps what is held: otherwise some could be missed.
    if (!full &&
        !box.stale &&
        page.next != null &&
        box.rows.any((r) => seen.contains(r.ref))) {
      final last = page.rows.last;
      deeper = [
        for (final r in box.rows)
          if (!seen.contains(r.ref) && r.after(last)) r,
      ];
    }
    final rows = [...page.rows, ...deeper];
    final next = deeper.isEmpty ? page.next : box.next;
    final changed =
        !box.loaded ||
        box.error != null ||
        next != box.next ||
        !_sameRows(rows, box.rows);
    box
      ..rows = rows
      ..next = next
      ..loaded = true
      ..stale = false
      ..error = null;
    if (changed) notifyListeners();
  }

  static bool _sameRows(List<ChatRow> a, List<ChatRow> b) {
    if (a.length != b.length) return false;
    for (var i = 0; i < a.length; i++) {
      if (a[i].fields != b[i].fields) return false;
    }
    return true;
  }

  Future<void> loadMore(bool shop) async {
    final epoch = _epoch;
    final box = inbox(shop);
    final cursor = box.next;
    if (cursor == null) return;
    final page = await api.chatInbox(shop: shop, cursor: cursor);
    if (epoch != _epoch || !identical(box, inbox(shop)) || cursor != box.next) {
      return;
    }
    final held = {for (final r in box.rows) r.ref};
    box
      ..rows = [
        ...box.rows,
        for (final r in page.rows)
          if (!held.contains(r.ref)) r,
      ]
      ..next = page.next;
    notifyListeners();
  }

  /// The explicit action of the inbox menu: everything in this conversation is read.
  Future<void> markRead(ChatRow row) async {
    final epoch = _epoch;
    await api.chatRead(row.ref, row.lastSeq);
    if (epoch != _epoch) return;
    _noteRead();
    await refreshInbox(row.shop);
  }

  /// A conversation the server no longer shows: nothing about it stays.
  void forgetConversation(String ref, {required bool shop}) {
    final box = inbox(shop);
    box
      ..rows = [
        for (final r in box.rows)
          if (r.ref != ref) r,
      ]
      ..stale = true;
    summaryNow();
    notifyListeners();
    if (shop) unawaited(onRoleRefused());
  }

  void _shopRefused() {
    dropShop();
    unawaited(onRoleRefused());
  }

  /// The account is no longer an Artisan: the shop side goes, the Customer side stays.
  void dropShop() {
    _shop = ChatInbox();
    shopUnread = 0;
    final had = _pending.length;
    _pending.removeWhere((_, p) => p.shop);
    if (had != _pending.length) unawaited(_persist());
    notifyListeners();
  }

  // --- Sending and recovery -------------------------------------------------

  Iterable<PendingMessage> pending(bool shop) =>
      _pending.values.where((p) => p.shop == shop && _fresh(p));

  /// Every entry for [target], refused texts included.
  Iterable<PendingMessage> entriesFor(String target) =>
      _pending.values.where((p) => p.target == target && _fresh(p));

  /// The one for [target] whose fate is not known.
  PendingMessage? pendingFor(String target) =>
      entriesFor(target).where((p) => !p.refused).firstOrNull;

  bool _fresh(PendingMessage p) =>
      p.sending || now().difference(p.created) < chatPendingLife;

  /// Drops what has waited past its day, from memory and from the phone.
  void _expire() {
    final held = _pending.length;
    _pending.removeWhere((_, p) => !_fresh(p));
    if (held == _pending.length) return;
    unawaited(_persist());
    notifyListeners();
  }

  PendingMessage draft({
    required bool shop,
    required String? ref,
    required Map<String, Object?> body,
  }) => PendingMessage(
    key: _newKey(),
    shop: shop,
    ref: ref,
    body: body,
    created: now(),
  );

  String _newKey() => [
    for (var i = 0; i < 16; i++)
      _random.nextInt(256).toRadixString(16).padLeft(2, '0'),
  ].join();

  /// Sends a new or unanswered submission under its own key. Returns null when it is already on
  /// its way or the account changed. After a refusal the entry is dropped only while [composer]
  /// says a field still holds the text; otherwise it stays, marked as not sent.
  Future<ChatSent?> submit(
    PendingMessage p, {
    bool Function()? composer,
  }) async {
    if (p.sending) return null;
    final epoch = _epoch;
    final unanswered = p.tries > 0 && !p.refused;
    p
      ..sending = true
      ..refused = false
      ..tries += 1;
    _pending[p.key] = p;
    notifyListeners();
    try {
      await _persist(); // before sending: the app may not live to see the answer
      if (epoch != _epoch) return null;
      final sent = p.ref == null
          ? await api.startChat(p.key, p.body)
          : await api.sendChat(p.ref!, p.key, p.body);
      if (epoch != _epoch) return null;
      _arrived(p.key);
      return sent;
    } on ApiError catch (error) {
      if (epoch != _epoch) return null;
      if (error.code == 'idempotency_conflict') {
        // Some other message is stored under this key, so it can never deliver this one, and a
        // lookup would wrongly report it as delivered. A discarded entry stays discarded.
        if (_pending.remove(p.key) != null) {
          p.key = _newKey();
          _pending[p.key] = p;
          unawaited(_persist());
        }
      } else if (!_uncertain(error, unanswered)) {
        if (composer?.call() ?? false) {
          _remove(p.key);
        } else {
          p.refused = true;
          unawaited(_persist());
        }
      }
      rethrow;
    } finally {
      p.sending = false;
      if (epoch == _epoch) notifyListeners();
    }
  }

  /// The refusals the server gives only after finding nothing under the key, and `validation_error`,
  /// which judges the same bytes every try sends.
  static const _refusals = {
    'validation_error',
    'read_only',
    'conversation_closed',
    'awaiting_reply',
    'message_limit',
    'conversation_limit',
  };

  /// No answer, a server fault or a refused session says nothing about the message. Any other
  /// answer settles a first try. While an earlier try is unanswered only [_refusals] do: a rate
  /// limit, a lost role or conversation, `try_again` or an unread body refuses this try alone.
  static bool _uncertain(ApiError error, bool unanswered) {
    final status = error.status ?? 0;
    return status == 0 ||
        status >= 500 ||
        status == 401 ||
        error.code == 'server_error' ||
        (unanswered && !_refusals.contains(error.code));
  }

  /// "Send again": asks first whether the message is already there, and sends only when it is not.
  Future<ChatSent?> sendAgain(
    PendingMessage p, {
    bool Function()? composer,
  }) async {
    if (!_fresh(p)) {
      _expire();
      return null;
    }
    final epoch = _epoch;
    final found = await check(p);
    if (found != null || epoch != _epoch || !_pending.containsKey(p.key)) {
      return found;
    }
    return submit(p, composer: composer);
  }

  /// Looks a submission up; it never sends. Null: the server has no record of it, or it is gone.
  Future<ChatSent?> check(PendingMessage p) async {
    if (p.sending) return null;
    final epoch = _epoch;
    try {
      final found = await api.chatSubmission(p.key);
      if (epoch != _epoch) return null;
      _arrived(p.key);
      notifyListeners();
      return found;
    } on ApiError catch (error) {
      if (error.code == 'not_found' || epoch != _epoch) return null;
      rethrow;
    }
  }

  void discard(String key) {
    _remove(key);
    notifyListeners();
  }

  void _arrived(String key) {
    _remove(key);
    summaryNow();
  }

  void _remove(String key) {
    if (_pending.remove(key) != null) unawaited(_persist());
  }

  static String _slot(int user) => 'messaging_$user';

  /// The account last signed in, so that signing out also works when it could not be checked.
  static const _owner = 'messaging_owner';

  /// Storage changes run one after another; one asked for by an earlier account is skipped.
  Future<void> _onDisk(Future<void> Function() change) =>
      _disk = _disk.then((_) async {
        try {
          await change();
        } catch (_) {
          // Messaging still works; only recovery after a restart is lost.
        }
      });

  Future<void> _persist() {
    final user = _user;
    final epoch = _epoch;
    if (user == null) return Future.value();
    final text = _pending.isEmpty
        ? null
        : jsonEncode([for (final p in _pending.values) p.toJson()]);
    return _onDisk(() async {
      if (epoch != _epoch) return;
      text == null
          ? await _store.delete(_slot(user))
          : await _store.write(_slot(user), text);
    });
  }

  // --- The session ----------------------------------------------------------

  /// On signing in: brings back this account's unanswered sends and asks what became of them.
  /// Nothing is sent again without the person asking.
  Future<void> restore(
    int user, {
    required bool artisan,
    bool staff = false,
  }) async {
    reset();
    if (!staff) _user = user;
    final epoch = _epoch;
    await _onDisk(() => _store.write(_owner, '$user'));
    if (staff || epoch != _epoch) return; // staff have no messaging
    try {
      final saved = await _store.read(_slot(user));
      if (saved == null || epoch != _epoch) return;
      final all = [
        for (final p in jsonDecode(saved) as List<dynamic>)
          PendingMessage.fromJson(p as Map<String, dynamic>),
      ];
      for (final p in all) {
        // A message written for the shop goes with the Artisan role.
        if (now().difference(p.created) < chatPendingLife &&
            (artisan || !p.shop)) {
          _pending[p.key] = p;
        }
      }
      if (_pending.length != all.length) unawaited(_persist());
      notifyListeners();
    } catch (_) {
      return; // unreadable storage must not block signing in
    }
    unawaited(_recover(epoch));
  }

  Future<void> _recover(int epoch) async {
    for (final p in [..._pending.values]) {
      if (epoch != _epoch) return;
      try {
        await check(p);
      } catch (_) {
        // Offline: it stays unconfirmed, with "Send again".
      }
    }
  }

  /// A session ended or changed: everything in memory goes. Stored sends stay for their own account.
  void reset() {
    _epoch++;
    _user = null;
    for (final p in _pollers) {
      p.dispose();
    }
    _pollers.clear();
    _summary = null;
    _lifecycle?.dispose();
    _lifecycle = null;
    foreground = true;
    _hiddenAt = null;
    customerUnread = 0;
    shopUnread = 0;
    _customer = ChatInbox();
    _shop = ChatInbox();
    _pending.clear();
    notifyListeners();
  }

  /// An explicit sign-out also removes the stored sends from the phone.
  Future<void> signOut() {
    final signedIn = _user;
    reset();
    return _onDisk(() async {
      final user = signedIn ?? int.tryParse(await _store.read(_owner) ?? '');
      if (user != null) await _store.delete(_slot(user));
      await _store.delete(_owner);
    });
  }
}

/// The open conversation: a gapless run of messages, the header, and what was actually shown.
class ChatController extends ChangeNotifier {
  ChatController(this.store, this.ref, {required this.shop})
    : _epoch = store.epoch;

  final MessagingStore store;
  final String ref;
  final bool shop;
  final int _epoch;

  ChatHeader? header;

  /// Ascending and without holes.
  final messages = <ChatMessage>[];
  bool hasOlder = false;
  ApiError? error;

  /// The server no longer shows this conversation to this account.
  bool gone = false;

  /// The first message that was unread when the conversation was opened.
  int? unreadFrom;

  ChatState? state;
  Duration _quiet = Duration.zero;
  int _ticks = 0;
  bool _loadingOlder = false;
  bool _acking = false;
  int _refused = 0; // an acknowledgement that failed waits for the next tick
  int _toggles = 0; // closed or reopened: an answer asked before is out of date
  final _seen = <int>{};
  bool _disposed = false;

  bool get _stale => _disposed || _epoch != store.epoch;

  Duration get interval =>
      _quiet >= chatQuietAfter ? chatQuietEvery : chatOpenEvery;

  /// Something happened here: typing, scrolling, sending. True when the slow pace ends.
  bool touched() {
    final slow = _quiet >= chatQuietAfter;
    _quiet = Duration.zero;
    return slow;
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  /// One tick: opens the conversation the first time, then fetches only what is new.
  Future<void> refresh() async {
    if (_stale || gone) return;
    try {
      messages.isEmpty ? await _open() : await _update();
    } on ApiError catch (e) {
      if (_stale) return;
      if (_lost(e)) return;
      error = e;
      notifyListeners();
      rethrow;
    }
  }

  bool _lost(ApiError e) {
    if (e.status != 404 && e.status != 403) return false;
    gone = true;
    header = null;
    state = null;
    messages.clear();
    error = e;
    store.forgetConversation(ref, shop: shop);
    notifyListeners();
    return true;
  }

  Future<void> _open() async {
    final opened = await store.api.chat(ref);
    if (_stale) return;
    final unread = opened.state.firstUnread;
    final List<ChatMessage> found;
    var older = false;
    if (unread == null) {
      final page = await store.api.chatMessages(ref);
      found = page.messages;
      older = page.hasOlder;
    } else {
      // The unread run from its start, then some of what came before it.
      final forward = <ChatMessage>[];
      var after = unread - 1;
      for (var i = 0; i < _catchUpPages; i++) {
        final page = await store.api.chatMessages(ref, after: after);
        forward.addAll(page.messages);
        if (!page.hasNewer || page.messages.isEmpty) break;
        after = page.messages.last.seq;
      }
      final before = unread > 1
          ? await store.api.chatMessages(ref, before: unread)
          : null;
      found = [...?before?.messages, ...forward];
      older = before?.hasOlder ?? false;
    }
    if (_stale) return;
    header = opened;
    state = opened.state;
    unreadFrom = unread;
    hasOlder = older;
    error = null;
    messages
      ..clear()
      ..addAll(found);
    notifyListeners();
  }

  Future<void> _update() async {
    final wasError = error != null;
    final before = messages.length;
    final old = state;
    await _catchUp();
    if (_stale || gone) return;
    _quiet = messages.length == before ? _quiet + interval : Duration.zero;
    _refused = 0;
    _ticks++;
    final flags =
        state?.closedByMe != old?.closedByMe ||
        state?.closedByOther != old?.closedByOther;
    // Writability can change without a message, so the header is read again now and then.
    final toggles = _toggles;
    final header = flags || _ticks % 6 == 0 ? await store.api.chat(ref) : null;
    if (_stale) return;
    var changed =
        wasError ||
        flags ||
        messages.length != before ||
        state?.fields != old?.fields;
    if (header != null && toggles == _toggles) {
      changed = changed || header.fields != this.header?.fields;
      this.header = header;
    }
    error = null;
    if (changed) notifyListeners();
    unawaited(_acknowledge());
  }

  /// Fetches after the newest message held until nothing newer is left.
  Future<void> _catchUp() async {
    for (var i = 0; i < _catchUpPages && messages.isNotEmpty; i++) {
      final toggles = _toggles;
      final page = await store.api.chatMessages(ref, after: messages.last.seq);
      if (_stale) return;
      _add(page.messages);
      if (toggles == _toggles) _apply(page.state);
      if (!page.hasNewer) return;
    }
  }

  void _add(List<ChatMessage> newer) {
    for (final m in newer) {
      if (messages.isEmpty || m.seq == messages.last.seq + 1) messages.add(m);
    }
  }

  void _apply(ChatState next) {
    // A read marker only moves forward; an older answer must not move it back.
    if (state == null || next.readSeq >= state!.readSeq) state = next;
  }

  Future<void> older() async {
    if (_loadingOlder || !hasOlder || messages.isEmpty) return;
    _loadingOlder = true;
    touched();
    try {
      final page = await store.api.chatMessages(
        ref,
        before: messages.first.seq,
      );
      if (_stale) return;
      final first = messages.first.seq;
      messages.insertAll(0, page.messages.where((m) => m.seq < first));
      hasOlder = page.hasOlder;
      notifyListeners();
    } on ApiError catch (e) {
      if (!_stale && !_lost(e)) rethrow;
    } finally {
      _loadingOlder = false;
    }
  }

  /// A message of ours the server accepted. Anything that arrived before it is fetched first.
  Future<void> accept(ChatSent sent) async {
    if (_stale) return;
    touched();
    final m = sent.message;
    final last = messages.lastOrNull?.seq;
    // A send's answer may be older than a closure: it never changes the viewer's own flag.
    if (sent.state != null && sent.state!.closedByMe == state?.closedByMe) {
      _apply(sent.state!);
    }
    if (last != null && (m.prevSeq ?? m.seq - 1) > last) {
      try {
        await _catchUp();
      } on ApiError {
        // The next tick fetches the gap; the marker cannot pass it meanwhile.
      }
    } else if (m.seq > (last ?? 0)) {
      _add([m]);
    }
    if (!_stale) notifyListeners();
  }

  Future<void> setClosed(bool closed) async {
    try {
      final next = await store.api.chatToggle(ref, close: closed);
      if (_stale) return;
      _toggles++;
      header = next;
      state = next.state;
      notifyListeners();
    } on ApiError catch (e) {
      if (!_stale && !_lost(e)) rethrow;
    }
  }

  /// The screen reports the incoming messages that are really visible.
  void seen(Iterable<int> seqs) {
    _seen.addAll(seqs);
    unawaited(_acknowledge());
  }

  /// The highest sequence of the unbroken run that was shown, from the read marker on. Null when
  /// that run holds nothing unread.
  int? get _readable {
    final now = state;
    if (now == null) return null;
    // Between the marker and the first unread message there are only the viewer's own messages.
    var through = max(now.readSeq, (now.firstUnread ?? 0) - 1);
    var incoming = false;
    for (final m in messages) {
      if (m.seq <= through) continue;
      if (m.seq != through + 1 || (!m.mine && !_seen.contains(m.seq))) break;
      through = m.seq;
      incoming = incoming || !m.mine;
    }
    return incoming ? through : null;
  }

  Future<void> _acknowledge() async {
    final through = _readable;
    if (_acking || _stale || gone || through == null || through <= _refused) {
      return;
    }
    _acking = true;
    final toggles = _toggles;
    try {
      final next = await store.api.chatRead(ref, through);
      if (_stale) return;
      if (toggles == _toggles) {
        header = next;
        _apply(next.state);
      }
      store._noteRead();
      notifyListeners();
    } on ApiError catch (e) {
      _refused = through;
      if (!_stale) _lost(e);
    } finally {
      _acking = false;
    }
    if (!_stale) unawaited(_acknowledge());
  }
}
