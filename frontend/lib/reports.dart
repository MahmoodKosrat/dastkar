/// The reports store (Stage 12.5): what the app does between a person's tap and the server's answer for reports and
/// moderation. It keeps no report text and no moderation data: only an epoch and a revision (both raised when the
/// account changes, so a late answer is dropped and every list reads again) and, for filing, the minimal metadata that
/// makes an unanswered request safe to send again: the `Idempotency-Key` and a fingerprint of the request.
///
/// Filing. The key and the fingerprint are written to the device (per account) *before* the request goes out, and
/// removed when the server gives a definite answer. If the answer is lost, the next submission of the **same** request
/// (same target, reason and details) sends the **same** key, and the server answers with the original report instead of
/// making another. A different request never reuses a key, and one account never sees another's pending request: the slot
/// is named after the account and checked against it. The report's details are never stored, only their fingerprint.
///
/// Moderation. A Super Admin's resolution, hide or restore is never sent again by the app with changed parameters or a
/// newer version. When its answer is lost the store reads the authoritative state: if that shows the action was applied
/// the result is that state; if not, the screen keeps the original parameters and the person decides.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'api.dart';
import 'models.dart';
import 'reviews.dart';
import 'storage.dart';

/// What a filing is: the target as the person chose it, the reason and the details (already trimmed).
class ReportDraft {
  const ReportDraft({required this.type, required this.target, required this.reason, required this.details});

  final String type; // product, shop or review
  final Object target; // a product id, a shop slug or a review reference
  final String reason;
  final String details;
}

/// The unanswered filing, as far as it is remembered: no text of the report.
typedef PendingFiling = ({String key, String fingerprint, String type, String target});

class ReportResult {
  const ReportResult.ok(MyReport this.report) : error = null, stale = false;
  const ReportResult.failed(ApiError this.error) : report = null, stale = false;
  const ReportResult.stale() : report = null, error = null, stale = true;

  final MyReport? report;
  final ApiError? error;
  final bool stale; // the account changed while the request was out: nothing of it belongs on screen

  bool get ok => report != null;

  /// The server may or may not have made the report. The same request can safely be sent again.
  bool get uncertain => error != null && isUncertain(error!);
}

/// A lost connection or a server fault: whether the server acted is not known.
bool isUncertain(ApiError error) =>
    error.code == ApiError.network || error.code == 'server_error' || (error.status ?? 0) >= 500;

/// The outcome of a Super Admin's change. [value] is the authoritative state afterwards when it is known.
class ModResult<R> {
  const ModResult.ok(R this.value, {this.reconciled = false}) : error = null, stale = false, notApplied = false;
  const ModResult.failed(ApiError this.error, {this.notApplied = false})
    : value = null,
      reconciled = false,
      stale = false;
  const ModResult.stale() : value = null, error = null, reconciled = false, stale = true, notApplied = false;

  final R? value;
  final ApiError? error;
  final bool stale;

  /// The answer was lost; the state was read again and shows the change was applied.
  final bool reconciled;

  /// The answer was lost; the state was read again and shows the change was **not** applied (sending it again, unchanged,
  /// is up to the person). False with an uncertain [error] means the state could not be read either.
  final bool notApplied;

  bool get ok => value != null;
}

class ReportsStore extends RevisionStore {
  ReportsStore(this._api, this._store);

  final ApiClient _api;
  final KeyValueStore _store;

  int _epoch = 0;
  int _revision = 0;
  int? _user;
  PendingFiling? _pending;

  @override
  int get epoch => _epoch;

  /// Raised after every change the server accepted, so lists and counts read again.
  @override
  int get revision => _revision;

  /// The filing whose answer was lost, if there is one (for this account only).
  PendingFiling? get pending => _pending;

  static String _slot(int user) => 'report_$user';

  /// Everything the screens may have fetched, and the account the pending filing belongs to, are forgotten. The slot on
  /// the device is kept: the same account finds its unanswered filing again after signing back in or restarting.
  void clear() {
    _epoch++;
    _revision++;
    _user = null;
    _pending = null;
    notifyListeners();
  }

  Future<void> restore(int user) async {
    _user = user;
    try {
      final saved = await _store.read(_slot(user));
      if (saved == null || _user != user) return;
      final json = jsonDecode(saved) as Map<String, dynamic>;
      _pending = (
        key: json['k'] as String,
        fingerprint: json['f'] as String,
        type: json['t'] as String,
        target: json['g'] as String,
      );
    } on Object {
      _pending = null; // unreadable: treated as nothing pending
    }
    notifyListeners();
  }

  Future<void> _remember(int? user, PendingFiling? filing) async {
    if (user == null) return;
    try {
      filing == null
          ? await _store.delete(_slot(user))
          : await _store.write(
              _slot(user),
              jsonEncode({'k': filing.key, 'f': filing.fingerprint, 't': filing.type, 'g': filing.target}),
            );
    } on Object {
      // Not being able to remember only costs the retry across a restart.
    }
  }

  /// A 128-bit random key of letters and digits (the server accepts 16 to 64 of `A-Za-z0-9_-`).
  static String newKey() {
    const alphabet = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
    final random = Random.secure();
    return List.generate(32, (_) => alphabet[random.nextInt(alphabet.length)]).join();
  }

  /// Equal requests have equal fingerprints. FNV-1a twice with different offsets: a client-side equality check only (the
  /// server decides what is a replay), built from integer steps that stay exact on every platform.
  static String fingerprint(ReportDraft d) {
    final text = jsonEncode([d.type, '${d.target}', d.reason, d.details]);
    String hash(int basis) {
      var h = basis;
      for (final unit in text.codeUnits) {
        h ^= unit;
        h =
            (h * 0x193 + ((h & 0xFF) << 24)) &
            0xFFFFFFFF; // multiplication by the 32-bit FNV prime, without a wide product
      }
      return h.toRadixString(16).padLeft(8, '0');
    }

    return '${hash(0x811c9dc5)}${hash(0x9747b28c)}';
  }

  bool _busyFiling = false;

  /// Files the report. A second call while one is out does nothing (the form also disables its button).
  Future<ReportResult?> file(ReportDraft draft) async {
    if (_busyFiling) return null;
    _busyFiling = true;
    final epoch = _epoch;
    final user = _user;
    try {
      final fp = fingerprint(draft);
      final earlier = _pending;
      // The same request keeps its key; any other gets a new one, so one key never carries two different requests.
      final attempt = earlier != null && earlier.fingerprint == fp
          ? earlier
          : (key: newKey(), fingerprint: fp, type: draft.type, target: '${draft.target}');
      _pending = attempt;
      await _remember(user, attempt);
      try {
        final report = await _api.fileReport(
          attempt.key,
          type: draft.type,
          target: draft.target,
          reason: draft.reason,
          details: draft.details,
        );
        if (epoch != _epoch) return const ReportResult.stale();
        await _forget(user, attempt);
        _revision++;
        notifyListeners();
        return ReportResult.ok(report);
      } on ApiError catch (error) {
        if (epoch != _epoch) return const ReportResult.stale();
        // A definite refusal ends the attempt. An unanswered one keeps the key for the same request.
        if (!isUncertain(error)) await _forget(user, attempt);
        notifyListeners();
        return ReportResult.failed(error);
      }
    } finally {
      _busyFiling = false;
    }
  }

  Future<void> _forget(int? user, PendingFiling attempt) async {
    if (_pending?.key == attempt.key) _pending = null;
    await _remember(user, null);
  }

  /// The person chose to sign out: unlike a session the server ended, nothing about their filing stays on the device.
  /// Sending the same report again later is still safe: the server keeps one open report per target, its cooldown and
  /// the daily quota.
  Future<void> signOut(int account) async {
    _pending = null;
    await _remember(account, null);
  }

  /// Gives up an unanswered filing (the person chose not to send it again).
  Future<void> dropPending() async {
    final user = _user;
    _pending = null;
    await _remember(user, null);
    notifyListeners();
  }

  /// The reporter withdraws an open report of theirs. The server treats a repeat as a replay.
  Future<ReportResult> withdraw(String ref) async {
    final epoch = _epoch;
    try {
      final report = await _api.withdrawReport(ref);
      if (epoch != _epoch) return const ReportResult.stale();
      _revision++;
      notifyListeners();
      return ReportResult.ok(report);
    } on ApiError catch (error) {
      if (epoch != _epoch) return const ReportResult.stale();
      if (!isUncertain(error)) {
        _revision++; // the report is not what the list last showed
        notifyListeners();
      }
      return ReportResult.failed(error);
    }
  }

  // --- The Super Admin -----------------------------------------------------------------------------------------

  /// Closes a report with exactly [body]. A lost answer is reconciled against the report itself: closed means it was
  /// applied (the closed report is the result); still open means it was not, and nothing is sent again from here.
  Future<ModResult<AdminReportDetail>> resolve(int id, Map<String, Object?> body) async {
    final epoch = _epoch;
    try {
      final done = await _api.resolveReport(id, body);
      if (epoch != _epoch) return const ModResult.stale();
      _revision++;
      notifyListeners();
      return ModResult.ok(done);
    } on ApiError catch (error) {
      if (epoch != _epoch) return const ModResult.stale();
      if (isUncertain(error)) {
        try {
          final now = await _api.adminReport(id);
          if (epoch != _epoch) return const ModResult.stale();
          if (!now.row.isOpen) {
            _revision++;
            notifyListeners();
            return ModResult.ok(now, reconciled: true);
          }
          return ModResult.failed(error, notApplied: true);
        } on ApiError {
          // Still not known: the original error says so.
        }
      } else if (error.status == 409) {
        _revision++; // a conflict means the state moved on: the lists must read again
        notifyListeners();
      }
      return ModResult.failed(error);
    }
  }

  Future<ModResult<AdminReview>> hideReview(AdminReview review, String reason) => _change(
    review,
    () => _api.hideReview(review.id, review.version, reason),
    (now) => now.isHidden && now.version > review.version,
  );

  Future<ModResult<AdminReview>> restoreReview(AdminReview review) => _change(
    review,
    () => _api.restoreReview(review.id, review.version),
    (now) => !now.isHidden && now.version > review.version,
  );

  /// One hide or restore, sent once with the version the person saw. [applied] says whether the state read after a lost
  /// answer is the one this change would have made.
  Future<ModResult<AdminReview>> _change(
    AdminReview review,
    Future<AdminReview> Function() send,
    bool Function(AdminReview now) applied,
  ) async {
    final epoch = _epoch;
    try {
      final done = await send();
      if (epoch != _epoch) return const ModResult.stale();
      _revision++;
      notifyListeners();
      return ModResult.ok(done);
    } on ApiError catch (error) {
      if (epoch != _epoch) return const ModResult.stale();
      if (isUncertain(error)) {
        try {
          final now = await _api.adminReview(review.id);
          if (epoch != _epoch) return const ModResult.stale();
          if (applied(now)) {
            _revision++;
            notifyListeners();
            return ModResult.ok(now, reconciled: true);
          }
          return ModResult.failed(error, notApplied: true);
        } on ApiError {
          // Not known: the screen says so and keeps what was typed.
        }
      } else if (error.status == 409) {
        _revision++;
        notifyListeners();
      }
      return ModResult.failed(error);
    }
  }
}
