/// The notification centre's state: the bell's counts and one list per audience. The server owns
/// every number. It runs on the messaging store's pollers, so it pauses in the background, resumes,
/// backs off and stops with the session like everything else; messaging stays the only authority on
/// conversations, and a change in its unread counts makes the bell ask again.
library;

import 'dart:async';

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'messaging.dart';
import 'models.dart';

/// Notices are not urgent and chats have their own badge, so the bell asks once a minute and an
/// open list twice; both also refresh after anything the person does that changes them.
const noticeSummaryEvery = Duration(seconds: 60);
const noticeListEvery = Duration(seconds: 30);

class NoticeFeed {
  List<AppNotice> rows = [];
  String? next;
  bool loaded = false;
  bool stale = false; // the next refresh replaces everything
  ApiError? error;
}

class NotificationStore extends ChangeNotifier {
  NotificationStore(this.api, this.messaging) {
    messaging.addListener(_messagingChanged);
  }

  final ApiClient api;
  final MessagingStore messaging;

  int _epoch =
      0; // changes with the account: answers for an earlier one are dropped
  int get epoch => _epoch;
  NoticeCounts counts = const NoticeCounts();
  final _feeds = <NoticeSide, NoticeFeed>{};
  NoticeFeed feed(NoticeSide side) => _feeds[side] ??= NoticeFeed();

  Poller? _summary;
  int _watchers = 0;
  (int, int) _conversations = (0, 0);
  int _reads = 0;

  /// Marks made here. An answer asked before one is out of date and is dropped; screens that show
  /// the older counters of the same rows reload them.
  int changes = 0;
  int _returns = 0;

  /// A conversation was read or a message arrived; or the app was away for a while.
  void _messagingChanged() {
    final now = (messaging.customerUnread, messaging.shopUnread);
    if (_returns != messaging.longAbsences) {
      _returns = messaging.longAbsences;
      for (final box in _feeds.values) {
        box.stale = true;
      }
    }
    if (now == _conversations && _reads == messaging.reads) return;
    _conversations = now;
    _reads = messaging.reads;
    summaryNow();
  }

  /// The bell is polled while something that shows it is on screen.
  void watch() {
    _watchers++;
    _summary ??= messaging.poll(refreshSummary, () => noticeSummaryEvery);
  }

  void unwatch() {
    if (--_watchers > 0) return;
    messaging.stop(_summary);
    _summary = null;
  }

  void summaryNow() => _summary?.now();

  void _setCounts(NoticeCounts next) {
    if (next.fields == counts.fields) return;
    counts = next;
    notifyListeners();
  }

  Future<void> refreshSummary() async {
    final epoch = _epoch;
    final asked = changes;
    final next = await api.noticeCounts();
    if (epoch == _epoch && asked == changes) _setCounts(next);
  }

  /// Reads the first page again. It replaces its own range, so what the server no longer returns
  /// there disappears and a bumped notice moves up once; older pages stay until a [full] reload.
  Future<void> refresh(NoticeSide side, {bool full = false}) async {
    final epoch = _epoch;
    final asked = changes;
    final box = feed(side);
    final ({List<AppNotice> rows, String? next}) page;
    try {
      page = await api.notices(side: side);
    } on ApiError catch (error) {
      if (epoch != _epoch || !identical(box, feed(side))) return;
      box.error = error;
      notifyListeners();
      rethrow;
    }
    if (epoch != _epoch || asked != changes || !identical(box, feed(side))) {
      return;
    }
    final seen = {for (final n in page.rows) n.id};
    var deeper = const <AppNotice>[];
    // Older rows are kept only when the page overlaps what is held: otherwise some could be missed.
    if (!full &&
        !box.stale &&
        page.next != null &&
        box.rows.any((n) => seen.contains(n.id))) {
      final last = page.rows.last;
      deeper = [
        for (final n in box.rows)
          if (!seen.contains(n.id) && n.after(last)) n,
      ];
    }
    final rows = [...page.rows, ...deeper];
    final next = deeper.isEmpty ? page.next : box.next;
    final changed =
        !box.loaded ||
        box.error != null ||
        next != box.next ||
        !listEquals(
          [for (final n in rows) n.fields],
          [for (final n in box.rows) n.fields],
        );
    box
      ..rows = rows
      ..next = next
      ..loaded = true
      ..stale = false
      ..error = null;
    if (changed) notifyListeners();
  }

  Future<void> loadMore(NoticeSide side) async {
    final epoch = _epoch;
    final asked = changes;
    final box = feed(side);
    final cursor = box.next;
    if (cursor == null) return;
    final page = await api.notices(side: side, cursor: cursor);
    if (epoch != _epoch || asked != changes || !identical(box, feed(side))) {
      return;
    }
    if (cursor != box.next) return;
    final held = {for (final n in box.rows) n.id};
    box
      ..rows = [
        ...box.rows,
        for (final n in page.rows)
          if (!held.contains(n.id)) n,
      ]
      ..next = page.next;
    notifyListeners();
  }

  /// One notice, never a message notice.
  Future<void> markRead(AppNotice notice) async {
    if (!notice.canMarkRead || notice.read) return;
    final epoch = _epoch;
    final box = feed(notice.side);
    final updated = await api.readNotice(notice.id);
    if (epoch != _epoch) return;
    changes++;
    box.rows = [for (final n in box.rows) n.id == updated.id ? updated : n];
    notifyListeners();
    summaryNow();
  }

  Future<void> markAllRead(NoticeSide side) async {
    final epoch = _epoch;
    final next = await api.readAllNotices(side: side);
    if (epoch != _epoch) return;
    changes++;
    _setCounts(next);
    await refresh(side, full: true);
  }

  /// The account's roles changed: what the Artisan side may show is asked again. Applicants and
  /// former Artisans keep their decisions, so the side is reloaded, not removed.
  void rolesChanged() {
    _feeds.remove(NoticeSide.shop);
    _feeds.remove(NoticeSide.driver);
    notifyListeners();
    summaryNow();
  }

  /// A session ended or changed: everything goes. The pollers are stopped by the messaging store.
  void reset() {
    _epoch++;
    messaging.stop(_summary);
    _summary = null;
    counts = const NoticeCounts();
    _feeds.clear();
    _conversations = (0, 0);
    notifyListeners();
  }
}
