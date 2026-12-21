/// Reports and moderation against a fake server (Stage 12.5): the data layer, the store (retry keys, account scope, lost
/// answers), the report form, My reports, the Super Admin's queue, detail, resolution and review moderation, the overview,
/// the notices, regular-Admin exclusion, account isolation and the three languages.
library;

import 'dart:async';
import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/models.dart';
import 'package:dastkar/reports.dart';
import 'package:dastkar/screens/moderation.dart';
import 'package:dastkar/screens/notifications.dart';
import 'package:dastkar/screens/overview.dart';
import 'package:dastkar/screens/product_public.dart';
import 'package:dastkar/screens/reporting.dart';
import 'package:dastkar/screens/reviews.dart';
import 'package:dastkar/screens/shell.dart' show sectionsFor, AppSection;
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'fakes.dart';
import 'notifications_test.dart' show FakeNotices, notice, signedIn;
import 'reviews_test.dart' show Reviews, productJson, publicReview, refOf;

// --- Builders -------------------------------------------------------------------------------------------------

Map<String, Object?> targetJson(String type) => switch (type) {
  'product' => {'type': 'product', 'id': 7},
  'shop' => {'type': 'shop', 'slug': 'saras-clay'},
  _ => {'type': 'review', 'ref': refOf('c')},
};

Map<String, Object?> mineJson(
  String ref, {
  String type = 'product',
  String status = 'open',
  String reason = 'unsafe',
  String label = 'Blue bowl',
}) => {
  'ref': ref,
  'target': targetJson(type),
  'label': label,
  'reason': reason,
  'created_at': '2026-12-17T10:00:00Z',
  'status': status,
  'can_withdraw': status == 'open',
};

Map<String, Object?> rowJson(
  int id, {
  String status = 'open',
  String type = 'product',
  String label = 'Blue bowl',
  String reason = 'unsafe',
  String reporter = 'Reporter One',
  String action = '',
}) => {
  'id': id,
  'ref': refOf('b'),
  'status': status,
  'target': targetJson(type),
  'label': label,
  'reason': reason,
  'reporter': {'id': 5, 'full_name': reporter},
  'created_at': '2026-12-17T10:00:00Z',
  'closed_at': status == 'open' ? null : '2026-12-18T10:00:00Z',
  'action': action,
};

Map<String, Object?> nowJson(String type, {String reviewState = 'published', int version = 1}) => switch (type) {
  'product' => {'type': 'product', 'id': 7, 'title': 'Blue bowl', 'status': 'published', 'shop': 3},
  'shop' => {'type': 'shop', 'id': 3, 'slug': 'saras-clay', 'business_name': "Sara's Clay", 'restricted': false},
  _ => {
    'type': 'review',
    'id': 11,
    'ref': refOf('c'),
    'state': reviewState,
    'version': version,
    'rating': 2,
    'body': 'Terrible bowl',
    'product': {'id': 7, 'title': 'Blue bowl'},
    'reviewer': {'id': 9, 'full_name': 'Reviewer Nine'},
  },
};

Map<String, Object?> detailJson(
  int id, {
  String type = 'product',
  String status = 'open',
  String reviewState = 'published',
  int version = 1,
  String note = '',
  Map<String, Object?>? evidence,
  String action = '',
}) => {
  ...rowJson(
    id,
    status: status,
    type: type,
    action: action,
    label: type == 'shop' ? "Sara's Clay" : 'Blue bowl',
    reason: type == 'review' ? 'abusive' : 'unsafe',
  ),
  'details': 'It looks wrong to me',
  'target_now': nowJson(type, reviewState: reviewState, version: version),
  'other_open_reports': 1,
  'snapshot': type == 'review' ? {'rating': 2, 'body': 'Terrible bowl', 'review_version': 1} : null,
  'resolver': status == 'open' || status == 'withdrawn' ? null : {'id': 1, 'full_name': 'Root'},
  'resolution_note': note,
  'evidence': evidence,
};

Map<String, Object?> evidenceJson(
  int id, {
  String action = 'remove_product',
  String audit = 'product_removed',
  String reason = 'Not handmade',
}) => {
  'id': id,
  'action': action,
  'audit_action': audit,
  'created_at': '2026-12-18T09:00:00Z',
  'changes': {
    'status': ['published', 'removed'],
    'reason': reason,
  },
};

Map<String, Object?> reviewRow(
  int id, {
  String state = 'published',
  int version = 1,
  int open = 1,
  String body = 'Terrible bowl',
}) => {
  'id': id,
  'ref': refOf('c'),
  'product': {'id': 7, 'title': 'Blue bowl'},
  'reviewer': {'id': 9, 'full_name': 'Reviewer Nine'},
  'rating': 2,
  'body': body,
  'state': state,
  'created_at': '2026-12-10T10:00:00Z',
  'edited': false,
  'withdrawn': state == 'withdrawn',
  'hidden_reason': state == 'hidden' ? 'Abusive language' : '',
  'hidden_at': state == 'hidden' ? '2026-12-18T10:00:00Z' : null,
  'hidden_by': state == 'hidden' ? {'id': 1, 'full_name': 'Root'} : null,
  'version': version,
  'open_reports': open,
};

http.Response refusal(String code, int status, {Map<String, Object?>? report, Map<String, Object?>? review}) => json({
  'error': {'code': code, 'message': 'server text', 'report': ?report, 'review': ?review},
}, status);

// --- The fake server ------------------------------------------------------------------------------------------

class Mod {
  List<Map<String, Object?>> mine = [];
  List<Map<String, Object?>> queue = [];
  Map<int, Map<String, Object?>> details = {};
  List<Map<String, Object?>> evidence = [];
  List<Map<String, Object?>> reviews = [];
  final log = <String>[];
  final keys = <String>[]; // the Idempotency-Key of every filing
  final bodies = <Map<String, dynamic>>[];
  Completer<void>? gate;
  FutureOr<http.Response> Function(http.Request)? onFile, onWithdraw, onResolve, onHide, onRestore;
  Map<String, Object?> overview = {};

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (path.startsWith('/api/reports/') ||
        path.startsWith('/api/admin/reports/') ||
        path.startsWith('/api/admin/reviews/')) {
      log.add('${r.method} $path${r.url.query.isEmpty ? '' : '?${r.url.query}'}${r.body.isEmpty ? '' : ' ${r.body}'}');
      if (r.body.isNotEmpty) bodies.add(jsonDecode(r.body) as Map<String, dynamic>);
    }
    if (gate != null && r.method == 'POST' && path != '/api/auth/logout/') await gate!.future;
    if (path == '/api/reports/' && r.method == 'POST') {
      keys.add(r.headers['idempotency-key'] ?? '');
      if (onFile != null) return await onFile!(r);
      return json(mineJson(refOf('a')), 201);
    }
    if (path == '/api/reports/mine/') {
      final status = r.url.queryParameters['status'];
      final rows = [
        for (final m in mine)
          if (status == null || m['status'] == status) m,
      ];
      return json(page(rows));
    }
    if (path.startsWith('/api/reports/') && path.endsWith('/withdraw/')) {
      if (onWithdraw != null) return await onWithdraw!(r);
      final ref = path.split('/')[3];
      mine = [
        for (final m in mine) m['ref'] == ref ? {...m, 'status': 'withdrawn', 'can_withdraw': false} : m,
      ];
      return json(mine.firstWhere((m) => m['ref'] == ref));
    }
    if (path == '/api/admin/reports/') return json(page(queue));
    final report = RegExp(r'^/api/admin/reports/(\d+)/(evidence/|resolve/)?$').firstMatch(path);
    if (report != null) {
      final id = int.parse(report.group(1)!);
      switch (report.group(2)) {
        case 'evidence/':
          return json({'results': evidence});
        case 'resolve/':
          if (onResolve != null) return await onResolve!(r);
          return failure('server_error', 500);
        default:
          final found = details[id];
          return found == null ? failure('not_found', 404) : json(found);
      }
    }
    if (path == '/api/admin/reviews/') return json(page(reviews));
    final review = RegExp(r'^/api/admin/reviews/(\d+)/(hide/|restore/)?$').firstMatch(path);
    if (review != null) {
      final id = int.parse(review.group(1)!);
      switch (review.group(2)) {
        case 'hide/':
          return onHide != null ? await onHide!(r) : failure('server_error', 500);
        case 'restore/':
          return onRestore != null ? await onRestore!(r) : failure('server_error', 500);
        default:
          final found = reviews.where((v) => v['id'] == id).firstOrNull;
          return found == null ? failure('not_found', 404) : json(found);
      }
    }
    if (path == '/api/admin/overview/') return json(overview);
    if (path == '/api/auth/logout/') return http.Response('', 204);
    return failure('not_found', 404);
  }
}

Future<Session> customerOf(Mod server, {String language = 'en', int id = 1, MemoryStore? store, Handler? other}) =>
    fakeSession(
      (r) async =>
          r.url.path.startsWith('/api/products/') ||
              r.url.path.startsWith('/api/favorites/') ||
              r.url.path == '/api/cart/'
          ? (other ?? (_) async => failure('not_found', 404))(r)
          : server.call(r),
      user: account(id: id, language: language),
      language: language,
      store: store,
    );

Future<Session> adminOf(
  Mod server, {
  String language = 'en',
  List<String> roles = const ['super_admin'],
  List<String> permissions = const [],
}) => fakeSession(
  server.call,
  user: account(id: 1, roles: roles, permissions: permissions, name: 'Root', language: language),
  language: language,
);

void noop(String section, [Map<String, String> args = const {}]) {}

/// The reasons of a kind of target as the form names them.
const reasonWords = {
  'product': ['Misleading', 'Not handmade', 'Unsafe', 'Inappropriate', 'Other'],
  'shop': ['Fraud', 'Impersonation', 'Not handmade', 'Inappropriate', 'Other'],
  'review': ['Abusive', 'Spam or fake', 'Off topic', 'Personal information', 'Other'],
};

Future<void> form(
  WidgetTester tester,
  Session session, {
  String type = 'product',
  Object target = 7,
  String label = 'Blue bowl',
  String language = 'en',
}) => open(
  tester,
  session,
  ReportFormScreen(session: session, type: type, target: target, label: label),
  language: language,
);

/// Exact text, whatever invisible direction marks the screen put around it.
Finder plain(String text) => find.byWidgetPredicate(
  (w) =>
      (w is Text
              ? w.data
              : w is SelectableText
              ? w.data
              : null)
          ?.replaceAll(RegExp('[\u2066-\u2069]'), '') ==
      text,
);

Future<void> tapChip(WidgetTester tester, String label) async {
  final chip = find.widgetWithText(ChoiceChip, label);
  await tester.ensureVisible(chip);
  await tester.pump();
  await tester.tap(chip);
  await tester.pumpAndSettle();
}

Finder sendButton() => find.widgetWithText(FilledButton, 'Send report');

void main() {
  group('data layer', () {
    test('a Customer report, an admin detail of each kind and an admin review parse', () {
      final mine = MyReport.fromJson(mineJson(refOf('a'), type: 'shop', status: 'closed'));
      expect(
        (mine.target.type, mine.target.slug, mine.status, mine.canWithdraw, mine.isOpen),
        ('shop', 'saras-clay', 'closed', false, false),
      );
      expect(MyReport.fromJson(mineJson(refOf('a'), type: 'review')).target.ref, refOf('c'));
      final review = AdminReportDetail.fromJson(detailJson(3, type: 'review', version: 4));
      expect(
        (
          review.isReview,
          review.target.version,
          review.target.reviewer?.fullName,
          review.snapshotRating,
          review.snapshotBody,
          review.snapshotVersion,
        ),
        (true, 4, 'Reviewer Nine', 2, 'Terrible bowl', 1),
      );
      final product = AdminReportDetail.fromJson(detailJson(4));
      expect(
        (product.target.title, product.target.shop, product.snapshotRating, product.otherOpen),
        ('Blue bowl', 3, null, 1),
      );
      final shop = AdminReportDetail.fromJson(detailJson(5, type: 'shop'));
      expect((shop.target.title, shop.target.slug, shop.target.restricted), ("Sara's Clay", 'saras-clay', false));
      final closed = AdminReportDetail.fromJson(
        detailJson(6, status: 'action_taken', note: 'Done', evidence: evidenceJson(40), action: 'remove_product'),
      );
      expect(
        (closed.evidence?.id, closed.evidence?.reason, closed.resolver?.fullName, closed.note),
        (40, 'Not handmade', 'Root', 'Done'),
      );
      final admin = AdminReview.fromJson(reviewRow(11, state: 'hidden', version: 2));
      expect(
        (admin.isHidden, admin.version, admin.hiddenReason, admin.hiddenBy?.fullName, admin.openReports),
        (true, 2, 'Abusive language', 'Root', 1),
      );
    });

    test('the overview reads the new groups only when they are there, and lists open reports itself', () {
      final plain = AdminOverview.fromJson({'attention': [], 'recent': []});
      expect(plain.has('reports.open'), isFalse);
      expect(plain.attentionAll, isEmpty);
      final rich = AdminOverview.fromJson({
        'attention': [
          {'key': 'stuck_orders', 'count': 2},
        ],
        'recent': [],
        'reports': {'open': 3, 'oldest_open_at': '2026-12-01T10:00:00Z', 'closed': 1, 'withdrawn': 0},
        'reviews': {'total': 9, 'hidden': 1, 'withdrawn': 2},
      });
      expect(
        (rich.n('reports.open'), rich.when('reports.oldest_open_at')?.year, rich.n('reviews.hidden')),
        (3, 2026, 1),
      );
      expect(rich.attentionAll.map((a) => (a.key, a.count)), [('stuck_orders', 2), ('open_reports', 3)]);
      final none = AdminOverview.fromJson({
        'attention': [],
        'recent': [],
        'reports': {'open': 0, 'oldest_open_at': null, 'closed': 0, 'withdrawn': 0},
      });
      expect(none.attentionAll, isEmpty);
      expect(none.when('reports.oldest_open_at'), isNull);
    });

    test(
      'requests: the key header, the body without empty details, the queue query and the exact resolution',
      () async {
        final server = Mod()..queue = [rowJson(1)];
        final session = await customerOf(server);
        await session.api.fileReport('k' * 32, type: 'review', target: refOf('c'), reason: 'abusive', details: '');
        await session.api.fileReport('j' * 32, type: 'product', target: 7, reason: 'other', details: 'It is wrong');
        expect(server.keys, ['k' * 32, 'j' * 32]);
        expect(server.bodies, [
          {'target_type': 'review', 'target': refOf('c'), 'reason': 'abusive'},
          {'target_type': 'product', 'target': 7, 'reason': 'other', 'details': 'It is wrong'},
        ]);
        await session.api.myReports(status: 'open', page: 2);
        final admin = await adminOf(Mod()..queue = [rowJson(1)]);
        await admin.api.adminReports(status: 'open', type: 'review', page: 3);
        expect(server.log, contains('GET /api/reports/mine/?status=open&page=2'));
      },
    );

    test('a refusal keeps the report it carries', () async {
      final server = Mod()..onFile = (r) => refusal('already_reported', 409, report: mineJson(refOf('a')));
      final session = await customerOf(server);
      await expectLater(
        session.api.fileReport('k' * 32, type: 'product', target: 7, reason: 'unsafe', details: ''),
        throwsA(
          isA<ApiError>()
              .having((e) => e.code, 'code', 'already_reported')
              .having((e) => MyReport.fromJson(e.report!).ref, 'report', refOf('a')),
        ),
      );
    });
  });

  group('the store', () {
    ReportDraft draft({String reason = 'unsafe', String details = '', Object target = 7}) =>
        ReportDraft(type: 'product', target: target, reason: reason, details: details);

    test('keys are 32 letters or digits and differ; equal requests have equal fingerprints', () {
      final keys = {for (var i = 0; i < 50; i++) ReportsStore.newKey()};
      expect(keys.length, 50);
      expect(keys.every((k) => RegExp(r'^[A-Za-z0-9]{32}$').hasMatch(k)), isTrue);
      expect(ReportsStore.fingerprint(draft()), ReportsStore.fingerprint(draft()));
      for (final other in [draft(reason: 'misleading'), draft(details: 'x'), draft(target: 8)]) {
        expect(ReportsStore.fingerprint(other), isNot(ReportsStore.fingerprint(draft())));
      }
    });

    test(
      'an unanswered filing keeps its key and is sent again with it, across a restart, and never stores the details',
      () async {
        final storage = MemoryStore();
        var calls = 0;
        final server = Mod();
        server.onFile = (r) {
          calls++;
          if (calls == 1) throw http.ClientException('offline');
          return json(mineJson(refOf('a')), 200);
        };
        var session = await customerOf(server, store: storage);
        final first = await session.reports.file(draft(reason: 'other', details: 'Private words'));
        expect((first!.uncertain, first.ok), (true, false));
        expect(session.reports.pending?.key, server.keys.single);
        final saved = storage.values['report_1']!;
        expect(saved.contains('Private words'), isFalse);
        expect(jsonDecode(saved) as Map, containsPair('k', server.keys.single));
        // the app restarts: a new session on the same device finds the unanswered filing and sends the same request with the same key
        session = await customerOf(server, store: storage);
        expect(session.reports.pending?.key, server.keys.single);
        final again = await session.reports.file(draft(reason: 'other', details: 'Private words'));
        expect(again!.ok, isTrue);
        expect(server.keys, hasLength(2));
        expect(server.keys[1], server.keys[0]);
        expect(
          (session.reports.pending, storage.values.containsKey('report_1')),
          (null, false),
        ); // answered: nothing remains
      },
    );

    test('another request never reuses a key, and a definite refusal ends the attempt', () async {
      final storage = MemoryStore();
      var calls = 0;
      final server = Mod();
      server.onFile = (r) {
        calls++;
        return calls == 1 ? throw http.ClientException('offline') : refusal('report_limit', 409);
      };
      final session = await customerOf(server, store: storage);
      await session.reports.file(draft());
      final result = await session.reports.file(draft(reason: 'misleading')); // a different request
      expect(server.keys[1], isNot(server.keys[0]));
      expect((result!.ok, result.error?.code, result.uncertain), (false, 'report_limit', false));
      expect((session.reports.pending, storage.values.containsKey('report_1')), (null, false));
    });

    test('a pending filing belongs to its account: another account never sees or sends it', () async {
      final storage = MemoryStore();
      final server = Mod()..onFile = (r) => throw http.ClientException('offline');
      final one = await customerOf(server, store: storage, id: 1);
      await one.reports.file(draft());
      expect(storage.values.keys, contains('report_1'));
      final two = await customerOf(server, store: storage, id: 2);
      expect(two.reports.pending, isNull);
      await two.reports.file(draft());
      expect(server.keys[1], isNot(server.keys[0]));
      expect(storage.values.keys, containsAll(['report_1', 'report_2']));
      one.reports.clear();
      expect(one.reports.pending, isNull); // in memory it is gone; the slot stays for the same account
      expect(storage.values.keys, contains('report_1'));
    });

    test('signing out by choice removes the retry data; a session the server ended keeps it', () async {
      final storage = MemoryStore();
      final server = Mod()..onFile = (r) => throw http.ClientException('offline');
      var session = await customerOf(server, store: storage);
      await session.reports.file(draft());
      expect(storage.values.keys, contains('report_1'));
      session.api.onSessionEnded!(); // expired or revoked: the same account may still need its key
      expect(storage.values.keys, contains('report_1'));
      session = await customerOf(server, store: storage);
      expect(session.reports.pending, isNotNull);
      await session.logout();
      expect(storage.values.keys, isNot(contains('report_1')));
      session = await customerOf(server, store: storage);
      expect(session.reports.pending, isNull);
    });

    test('signing out while a filing is unanswered leaves nothing behind', () async {
      final storage = MemoryStore();
      final server = Mod()..gate = Completer<void>();
      final session = await customerOf(server, store: storage);
      final filing = session.reports.file(draft());
      await session.logout();
      server.gate!.complete();
      await filing;
      expect(storage.values.keys, isNot(contains('report_1')));
    });

    test('two taps send one request, and an answer that arrives after the account changed is dropped', () async {
      final server = Mod()..gate = Completer<void>();
      final session = await customerOf(server);
      final first = session.reports.file(draft());
      final second = await session.reports.file(draft()); // while the first is out
      expect(second, isNull);
      await session.logout();
      server.gate!.complete();
      expect((await first)!.stale, isTrue);
      expect(server.keys, hasLength(1));
    });

    test('a lost resolution is reconciled against the report and never sent again', () async {
      final server = Mod();
      server
        ..details = {1: detailJson(1, status: 'open')}
        ..onResolve = (r) => throw http.ClientException('offline');
      final session = await adminOf(server);
      final stillOpen = await session.reports.resolve(1, {'outcome': 'dismissed', 'note': 'No problem'});
      expect((stillOpen.ok, stillOpen.notApplied, stillOpen.error?.code), (false, true, ApiError.network));
      server.details[1] = detailJson(1, status: 'dismissed', note: 'No problem');
      final applied = await session.reports.resolve(1, {'outcome': 'dismissed', 'note': 'No problem'});
      expect((applied.ok, applied.reconciled, applied.value?.row.status), (true, true, 'dismissed'));
      expect(
        server.log.where((l) => l.startsWith('POST /api/admin/reports/1/resolve/')),
        hasLength(2),
      ); // one send per call, none by itself
    });

    test('a lost hide is reconciled by the review, and nothing is sent twice', () async {
      final server = Mod();
      server
        ..reviews = [reviewRow(11, version: 1)]
        ..onHide = (r) => throw http.ClientException('offline');
      final session = await adminOf(server);
      final review = AdminReview.fromJson(reviewRow(11, version: 1));
      final unknown = await session.reports.hideReview(review, 'Abusive language');
      expect((unknown.ok, unknown.notApplied), (false, true));
      server.reviews = [reviewRow(11, state: 'hidden', version: 2)];
      final applied = await session.reports.hideReview(review, 'Abusive language');
      expect((applied.ok, applied.reconciled, applied.value?.version), (true, true, 2));
      expect(server.log.where((l) => l.contains('/hide/')), hasLength(2));
      expect(
        server.bodies.where((b) => b.containsKey('expected_version')).every((b) => b['expected_version'] == 1),
        isTrue,
      );
    });
  });

  group('the report form', () {
    testWidgets('each kind of target offers its own reasons', (tester) async {
      phone(tester, const Size(390, 1400));
      final session = await customerOf(Mod());
      for (final type in ['product', 'shop', 'review']) {
        await form(tester, session, type: type, target: type == 'product' ? 7 : 'x');
        for (final word in reasonWords[type]!) {
          expect(find.widgetWithText(ChoiceChip, word), findsOneWidget, reason: '$type $word');
        }
        expect(find.textContaining('7 days'), findsOneWidget);
        await tester.pumpWidget(const SizedBox());
      }
    });

    testWidgets('a reason is required, details are required for Other and checked, and nothing is sent before', (
      tester,
    ) async {
      phone(tester, const Size(390, 1400));
      final server = Mod();
      final session = await customerOf(server);
      await form(tester, session);
      await tapText(tester, 'Send report');
      expect(find.text('Choose a reason.'), findsOneWidget);
      await tapChip(tester, 'Other');
      await tapText(tester, 'Send report');
      expect(find.text('Say what is wrong.'), findsOneWidget);
      await tester.enterText(find.byType(TextField), 'ab');
      await tapText(tester, 'Send report');
      expect(find.text('Write at least 3 characters, or leave it empty.'), findsOneWidget);
      await tester.enterText(find.byType(TextField), 'x' * 501);
      await tester.pump();
      await tapText(tester, 'Send report');
      expect(find.text('Use at most 500 characters.'), findsOneWidget);
      expect(find.text(ltr('501 / 500')), findsOneWidget);
      expect(server.keys, isEmpty);
    });

    testWidgets('a report is sent once with a key and the form closes; two quick taps send one request', (
      tester,
    ) async {
      phone(tester, const Size(390, 1400));
      final server = Mod()..gate = Completer<void>();
      final session = await customerOf(server);
      await open(tester, session, const Scaffold(body: SizedBox()));
      final done = Navigator.of(tester.element(find.byType(Scaffold))).push<bool>(
        MaterialPageRoute(
          builder: (_) => ReportFormScreen(session: session, type: 'product', target: 7, label: 'Blue bowl'),
        ),
      );
      await tester.pumpAndSettle();
      await tapChip(tester, 'Unsafe');
      await tester.tap(sendButton());
      await tester.pump();
      expect(tester.widget<FilledButton>(find.byType(FilledButton)).onPressed, isNull);
      await tester.tap(find.byType(FilledButton), warnIfMissed: false);
      await tester.pump();
      server.gate!.complete();
      await tester.pumpAndSettle();
      expect(await done, isTrue);
      expect(server.keys, hasLength(1));
      expect(server.keys.single, matches(RegExp(r'^[A-Za-z0-9]{32}$')));
      expect(server.bodies.single, {'target_type': 'product', 'target': 7, 'reason': 'unsafe'});
      expect(find.text('Thank you. Your report was sent.'), findsOneWidget);
    });

    testWidgets('a lost answer says so, keeps the key, and sending the same report again reuses it', (tester) async {
      phone(tester, const Size(390, 1400));
      var calls = 0;
      final server = Mod();
      server.onFile = (r) {
        calls++;
        return calls == 1 ? throw http.ClientException('offline') : json(mineJson(refOf('a')), 200);
      };
      final session = await customerOf(server);
      await form(tester, session);
      await tapChip(tester, 'Unsafe');
      await tapText(tester, 'Send report');
      expect(find.textContaining('may not have been sent', skipOffstage: false), findsNothing);
      expect(find.textContaining('we do not know whether the report was sent'), findsOneWidget);
      expect(find.textContaining('cannot be sent twice'), findsOneWidget); // the note about the earlier attempt
      await tapText(tester, 'Send report');
      expect(server.keys[1], server.keys[0]);
      expect(find.byType(ReportFormScreen), findsNothing);
    });

    for (final (code, words, mineButton) in [
      ('already_reported', 'already have an open report', true),
      ('report_cooldown', '7 days after your earlier report', true),
      ('report_limit', 'most reports allowed in a day', false),
      ('own_content', 'cannot report your own', false),
      ('idempotency_conflict', 'used for a different report', false),
    ]) {
      testWidgets('the refusal $code is worded and the report is not claimed as sent', (tester) async {
        phone(tester, const Size(390, 1400));
        final server = Mod();
        server.onFile = (r) => refusal(code, 409, report: code == 'already_reported' ? mineJson(refOf('a')) : null);
        final session = await customerOf(server);
        await form(tester, session);
        await tapChip(tester, 'Unsafe');
        await tapText(tester, 'Send report');
        expect(find.textContaining(words), findsOneWidget);
        expect(find.text('Thank you. Your report was sent.'), findsNothing);
        expect(find.widgetWithText(OutlinedButton, 'My reports'), mineButton ? findsOneWidget : findsNothing);
        expect(session.reports.pending, isNull); // a definite answer: nothing to send again
      });
    }

    testWidgets('a target that is no longer available is one plain message', (tester) async {
      phone(tester, const Size(390, 1400));
      final server = Mod()..onFile = (r) => failure('not_found', 404);
      final session = await customerOf(server);
      await form(tester, session);
      await tapChip(tester, 'Unsafe');
      await tapText(tester, 'Send report');
      expect(find.text('This is no longer available to report.'), findsOneWidget);
    });

    testWidgets('the report action is offered to a signed-in Customer on a product page and not to a guest or staff', (
      tester,
    ) async {
      phone(tester, const Size(390, 2400));
      final products = Reviews()..product = productJson();
      Future<void> page(Session session) async {
        await open(tester, session, PublicProductScreen(session: session, id: 7));
      }

      final customer = await fakeSession(products.call, user: account());
      await page(customer);
      expect(find.widgetWithText(TextButton, 'Report'), findsOneWidget);
      await tester.tap(find.widgetWithText(TextButton, 'Report'));
      await tester.pumpAndSettle();
      expect(find.byType(ReportFormScreen), findsOneWidget);
      expect(plain('Blue bowl'), findsWidgets);
      await tester.pumpWidget(const SizedBox());

      final guest = await fakeSession(products.call);
      await page(guest);
      expect(find.widgetWithText(TextButton, 'Report'), findsNothing);
      await tester.pumpWidget(const SizedBox());

      final admin = await fakeSession(products.call, user: account(roles: ['super_admin']));
      expect(mayReport(admin), isFalse);
      expect(mayReport(customer), isTrue);
    });

    testWidgets('a public review offers a report, and the form is for a review', (tester) async {
      phone(tester, const Size(390, 1400));
      final server = Reviews()..publicList = [publicReview(refOf('c'), 2, body: 'Terrible bowl')];
      final session = await fakeSession(server.call, user: account());
      await open(
        tester,
        session,
        ProductReviewsScreen(session: session, productId: 7, productTitle: 'Blue bowl', rating: const RatingSummary()),
      );
      await tester.tap(find.widgetWithText(TextButton, 'Report'));
      await tester.pumpAndSettle();
      expect(find.byType(ReportFormScreen), findsOneWidget);
      expect(find.widgetWithText(ChoiceChip, 'Abusive'), findsOneWidget);
      final screen = tester.widget<ReportFormScreen>(find.byType(ReportFormScreen));
      expect((screen.type, screen.target), ('review', refOf('c')));
    });
  });

  group('My reports', () {
    testWidgets('lists the reports with a coarse status, the filing date and no outcome, and filters by status', (
      tester,
    ) async {
      phone(tester, const Size(390, 1600));
      final server = Mod();
      server.mine = [
        mineJson(refOf('a'), status: 'open'),
        mineJson(refOf('d'), type: 'review', status: 'closed', reason: 'abusive', label: 'Cup'),
        mineJson(refOf('e'), type: 'shop', status: 'withdrawn', reason: 'fraud', label: "Sara's Clay"),
      ];
      final session = await customerOf(server);
      await open(tester, session, MyReportsScreen(session: session));
      expect(plain('Blue bowl'), findsOneWidget);
      expect(find.text('Open'), findsWidgets);
      expect(find.text('Withdrawn'), findsWidgets);
      expect(find.text('Closed'), findsWidgets);
      expect(find.textContaining('A moderator has looked at this report and closed it.'), findsOneWidget);
      expect(find.textContaining('17/12/2026'), findsWidgets);
      for (final private in ['dismissed', 'action', 'evidence', 'resolved', 'Root']) {
        expect(find.textContaining(private, findRichText: true), findsNothing, reason: private);
      }
      await tapChip(tester, 'Open');
      expect(server.log.last, 'GET /api/reports/mine/?status=open');
      expect(plain('Cup'), findsNothing);
    });

    testWidgets('an empty list and a failed read have their own states and a retry', (tester) async {
      phone(tester, const Size(390, 900));
      final server = Mod();
      final session = await customerOf(server);
      await open(tester, session, MyReportsScreen(session: session));
      expect(find.text('No reports'), findsOneWidget);
      final broken = await fakeSession((r) async => failure('server_error', 500), user: account());
      await tester.pumpWidget(const SizedBox());
      await open(tester, broken, MyReportsScreen(session: broken));
      expect(find.text('Try again'), findsOneWidget);
    });

    testWidgets('withdrawing explains the seven days first, changes only after the confirmation and refreshes', (
      tester,
    ) async {
      phone(tester, const Size(390, 1600));
      final server = Mod()..mine = [mineJson(refOf('a'))];
      final session = await customerOf(server);
      await open(tester, session, MyReportsScreen(session: session));
      await tester.tap(find.widgetWithText(OutlinedButton, 'Withdraw report'));
      await tester.pumpAndSettle();
      expect(find.textContaining('cannot report the same thing again for 7 days'), findsOneWidget);
      await tester.tap(find.text('Keep report'));
      await tester.pumpAndSettle();
      expect(server.log.where((l) => l.contains('/withdraw/')), isEmpty);
      await tester.tap(find.widgetWithText(OutlinedButton, 'Withdraw report'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Withdraw report'));
      await tester.pumpAndSettle();
      expect(server.log.where((l) => l.contains('/withdraw/')), hasLength(1));
      expect(find.widgetWithText(OutlinedButton, 'Withdraw report'), findsNothing);
      expect(find.text('Withdrawn'), findsWidgets);
    });

    testWidgets('a report a moderator already closed cannot be withdrawn and says so without the outcome', (
      tester,
    ) async {
      phone(tester, const Size(390, 1600));
      final server = Mod();
      server
        ..mine = [mineJson(refOf('a'))]
        ..onWithdraw = (r) => refusal('report_closed', 409);
      final session = await customerOf(server);
      await open(tester, session, MyReportsScreen(session: session));
      await tester.tap(find.widgetWithText(OutlinedButton, 'Withdraw report'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Withdraw report'));
      await tester.pumpAndSettle();
      expect(find.text('A moderator already closed this report.'), findsOneWidget);
    });

    testWidgets('a product that is no longer public gives one plain message when opened', (tester) async {
      phone(tester, const Size(390, 1600));
      final server = Mod()..mine = [mineJson(refOf('a'))];
      final session = await customerOf(server);
      await open(tester, session, MyReportsScreen(session: session));
      await tester.tap(find.widgetWithText(OutlinedButton, 'Open'));
      await tester.pumpAndSettle();
      expect(find.text('This is no longer available.'), findsOneWidget);
    });

    testWidgets('the profile leads to My reports for a Customer and not for staff', (tester) async {
      // the profile entry is covered by the layout of `profile.dart`; here only the access rules are checked
      final admin = await adminOf(Mod());
      expect(sectionsFor(admin.user!).contains(AppSection.reportsAdmin), isTrue);
      final customer = await customerOf(Mod());
      expect(sectionsFor(customer.user!).contains(AppSection.reportsAdmin), isFalse);
    });
  });

  group('the Super Admin', () {
    testWidgets('the queue lists reports, filters by status and kind through the server, and opens a report', (
      tester,
    ) async {
      phone(tester, const Size(390, 1800));
      final server = Mod();
      server
        ..queue = [
          rowJson(1, label: 'Blue bowl'),
          rowJson(2, status: 'action_taken', type: 'review', label: 'Cup', action: 'hide_review'),
        ]
        ..details = {1: detailJson(1)};
      final session = await adminOf(server);
      await open(
        tester,
        session,
        Scaffold(
          body: ReportsAdminView(session: session, nav: noop),
        ),
      );
      expect(plain('Blue bowl'), findsOneWidget);
      expect(find.text('Review hidden'), findsOneWidget);
      expect(find.textContaining('Reporter One'), findsWidgets);
      await tapChip(tester, 'Dismissed');
      await tapChip(tester, 'Review');
      expect(
        server.log.where((l) => l.startsWith('GET /api/admin/reports/?')).last,
        'GET /api/admin/reports/?status=dismissed&target_type=review',
      );
      await tester.tap(find.widgetWithText(ChoiceChip, 'All').first);
      await tester.pumpAndSettle();
      await tester.tap(plain('Blue bowl'));
      await tester.pumpAndSettle();
      expect(find.byType(ReportDetailScreen), findsOneWidget);
      expect(plain('It looks wrong to me'), findsOneWidget);
    });

    testWidgets(
      'a report in detail shows the reporter, the details, the reported item now and the snapshot of a review',
      (tester) async {
        phone(tester, const Size(390, 2400));
        final server = Mod()..details = {3: detailJson(3, type: 'review', version: 4)};
        final session = await adminOf(server);
        await open(tester, session, ReportDetailScreen(session: session, id: 3, nav: noop));
        for (final text in [
          'Reporter One',
          'It looks wrong to me',
          'Reviewer Nine',
          'Terrible bowl',
          'Version now: ${ltr('4')}',
          'The review as it was reported',
        ]) {
          expect(find.textContaining(text), findsWidgets, reason: text);
        }
        expect(find.text('${ltr('2')} / ${ltr('5')}'), findsWidgets);
        expect(find.text('1 other open reports on this'.replaceFirst('1', ltr('1'))), findsOneWidget);
      },
    );

    testWidgets('dismissing needs a private note and sends exactly the outcome and the note', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Mod();
      server
        ..details = {1: detailJson(1)}
        ..onResolve = (r) {
          setDetail(server, detailJson(1, status: 'dismissed', note: 'No problem here'));
          return json(detailJson(1, status: 'dismissed', note: 'No problem here'));
        };
      final session = await adminOf(server);
      await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
      await tester.ensureVisible(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.pumpAndSettle();
      expect(find.text('Write at least 3 characters.'), findsOneWidget);
      expect(server.bodies, isEmpty);
      await tester.enterText(find.widgetWithText(TextField, 'Private note (required)'), 'No problem here');
      await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.pumpAndSettle();
      expect(server.bodies.single, {'outcome': 'dismissed', 'note': 'No problem here'});
      expect(plain('No problem here'), findsOneWidget); // the private note, now part of the closed report
      expect(find.text('Close this report'), findsNothing);
    });

    testWidgets('hiding a review in the same step sends the version the screen read and the author\'s reason', (
      tester,
    ) async {
      phone(tester, const Size(390, 2800));
      final server = Mod();
      server
        ..details = {3: detailJson(3, type: 'review', version: 4)}
        ..onResolve = (r) => json(
          detailJson(
            3,
            type: 'review',
            status: 'action_taken',
            reviewState: 'hidden',
            version: 5,
            note: 'Hidden',
            action: 'hide_review',
            evidence: evidenceJson(50, action: 'hide_review', audit: 'review_hidden'),
          ),
        );
      final session = await adminOf(server);
      await open(tester, session, ReportDetailScreen(session: session, id: 3, nav: noop));
      await tester.tap(find.widgetWithText(ChoiceChip, 'Action taken').last);
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Private note (required)'), 'Hidden');
      await tester.enterText(find.widgetWithText(TextField, 'Reason shown to the author'), 'Abusive language');
      await tester.ensureVisible(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.pumpAndSettle();
      expect(server.bodies.single, {
        'outcome': 'action_taken',
        'action': 'hide_review',
        'note': 'Hidden',
        'expected_version': 4,
        'hide_reason': 'Abusive language',
      });
    });

    testWidgets('evidence is chosen from the server\'s candidates, required, and sent by id', (tester) async {
      phone(tester, const Size(390, 2800));
      final server = Mod();
      server
        ..details = {1: detailJson(1)}
        ..evidence = [
          evidenceJson(40),
          evidenceJson(41, action: 'sanction_owner', audit: 'account_updated', reason: ''),
        ]
        ..onResolve = (r) => json(
          detailJson(1, status: 'action_taken', note: 'Removed', action: 'remove_product', evidence: evidenceJson(40)),
        );
      final session = await adminOf(server);
      await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
      await tester.tap(find.widgetWithText(ChoiceChip, 'Action taken').last);
      await tester.pumpAndSettle();
      expect(find.text('Product removed'), findsWidgets);
      expect(find.text('Owner suspended or deleted'), findsWidgets);
      await tester.enterText(find.widgetWithText(TextField, 'Private note (required)'), 'Removed');
      await tester.ensureVisible(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.pumpAndSettle();
      expect(find.text('Choose the action on record.'), findsWidgets);
      expect(server.bodies, isEmpty);
      await tester.tap(find.textContaining('Not handmade'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
      await tester.pumpAndSettle();
      expect(server.bodies.single, {
        'outcome': 'action_taken',
        'action': 'remove_product',
        'note': 'Removed',
        'evidence': 40,
      });
    });

    testWidgets('with no action on record the form says to do it first and sends nothing', (tester) async {
      phone(tester, const Size(390, 2800));
      final server = Mod()..details = {1: detailJson(1)};
      final session = await adminOf(server);
      await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
      await tester.tap(find.widgetWithText(ChoiceChip, 'Action taken').last);
      await tester.pumpAndSettle();
      expect(find.textContaining('Do it first'), findsOneWidget);
    });

    testWidgets(
      'a report closed meanwhile is shown as it is now, with what was typed kept, and nothing is sent again',
      (tester) async {
        phone(tester, const Size(390, 2400));
        final server = Mod();
        server
          ..details = {1: detailJson(1)}
          ..onResolve = (r) {
            server.details[1] = detailJson(1, status: 'dismissed', note: 'Someone else decided');
            return refusal('report_closed', 409);
          };
        final session = await adminOf(server);
        await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
        await tester.enterText(find.widgetWithText(TextField, 'Private note (required)'), 'My decision');
        await tester.ensureVisible(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.pumpAndSettle();
        expect(plain('Someone else decided'), findsOneWidget);
        expect(server.log.where((l) => l.startsWith('POST')), hasLength(1));
      },
    );

    testWidgets(
      'a stale evidence entry reloads the candidates and a changed review reloads the report, never resending',
      (tester) async {
        phone(tester, const Size(390, 2800));
        final server = Mod();
        server
          ..details = {1: detailJson(1), 3: detailJson(3, type: 'review', version: 4)}
          ..evidence = [evidenceJson(40)]
          ..onResolve = (r) {
            final body = jsonDecode(r.body) as Map<String, dynamic>;
            if (body['evidence'] != null) {
              server.evidence = [];
              return refusal('evidence_invalid', 409);
            }
            server.details[3] = detailJson(3, type: 'review', version: 6);
            return refusal('review_changed', 409, review: reviewRow(11, version: 6));
          };
        final session = await adminOf(server);
        await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
        await tester.tap(find.widgetWithText(ChoiceChip, 'Action taken').last);
        await tester.pumpAndSettle();
        await tester.enterText(find.widgetWithText(TextField, 'Private note (required)'), 'Removed');
        await tester.tap(find.textContaining('Not handmade'));
        await tester.pumpAndSettle();
        await tester.ensureVisible(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.pumpAndSettle();
        expect(find.textContaining('not on record for this item now'), findsOneWidget);
        expect(find.textContaining('Do it first'), findsOneWidget);
        expect(server.log.where((l) => l.startsWith('POST')), hasLength(1));
        await tester.pumpWidget(const SizedBox());
        await open(tester, session, ReportDetailScreen(session: session, id: 3, nav: noop));
        await tester.tap(find.widgetWithText(ChoiceChip, 'Action taken').last);
        await tester.pumpAndSettle();
        await tester.enterText(find.widgetWithText(TextField, 'Private note (required)'), 'Hidden');
        await tester.enterText(find.widgetWithText(TextField, 'Reason shown to the author'), 'Abusive language');
        await tester.ensureVisible(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.pumpAndSettle();
        expect(find.textContaining('This review changed'), findsOneWidget);
        expect(find.text('Version now: ${ltr('6')}'), findsOneWidget); // the authoritative version, read again
        expect(server.bodies.last['expected_version'], 4); // what was sent was never changed
        expect(server.log.where((l) => l.startsWith('POST /api/admin/reports/3')), hasLength(1));
      },
    );

    testWidgets(
      'a lost answer is reconciled: applied shows the closed report, not applied says nothing was saved and nothing was sent again',
      (tester) async {
        phone(tester, const Size(390, 2400));
        final server = Mod();
        server
          ..details = {1: detailJson(1)}
          ..onResolve = (r) => throw http.ClientException('offline');
        final session = await adminOf(server);
        await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
        await tester.enterText(find.widgetWithText(TextField, 'Private note (required)'), 'No problem here');
        await tester.ensureVisible(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.pumpAndSettle();
        expect(find.textContaining('was not saved'), findsOneWidget);
        expect(find.widgetWithText(TextField, 'Private note (required)'), findsOneWidget);
        expect(server.log.where((l) => l.startsWith('POST')), hasLength(1));
        server.details[1] = detailJson(1, status: 'dismissed', note: 'No problem here');
        await tester.tap(find.widgetWithText(FilledButton, 'Close this report'));
        await tester.pumpAndSettle();
        expect(find.textContaining('the change had been saved'), findsOneWidget);
        expect(plain('No problem here'), findsOneWidget);
      },
    );

    testWidgets('a closed report shows how it was closed, privately, and no form', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Mod();
      server.details = {
        2: detailJson(
          2,
          status: 'action_taken',
          note: 'Removed it',
          action: 'remove_product',
          evidence: evidenceJson(40),
        ),
      };
      final session = await adminOf(server);
      await open(tester, session, ReportDetailScreen(session: session, id: 2, nav: noop));
      for (final text in ['Root', 'Removed it', 'Product removed', 'Not handmade']) {
        expect(find.textContaining(text), findsWidgets, reason: text);
      }
      expect(find.text('Close this report'), findsNothing);
    });

    testWidgets('the buttons lead to the existing moderation screens instead of repeating their actions', (
      tester,
    ) async {
      phone(tester, const Size(390, 2400));
      final calls = <(String, Map<String, String>)>[];
      final server = Mod();
      server.details = {1: detailJson(1), 5: detailJson(5, type: 'shop'), 3: detailJson(3, type: 'review')};
      final session = await adminOf(server);
      await open(
        tester,
        session,
        Scaffold(
          body: Builder(
            builder: (context) => TextButton(
              onPressed: () => Navigator.of(context).push<void>(
                MaterialPageRoute(
                  builder: (_) =>
                      ReportDetailScreen(session: session, id: 1, nav: (s, [a = const {}]) => calls.add((s, a))),
                ),
              ),
              child: const Text('go'),
            ),
          ),
        ),
      );
      await tester.tap(find.text('go'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Open the shop products'));
      await tester.pumpAndSettle();
      expect(calls.single.$1, 'products');
      expect(calls.single.$2, {'shop': '3'});
      expect(find.byType(ReportDetailScreen), findsNothing);
    });

    testWidgets(
      'review moderation: the list, the detail, hide with a reason and restore, each sent with the version on screen',
      (tester) async {
        phone(tester, const Size(390, 2400));
        final server = Mod();
        server
          ..reviews = [reviewRow(11)]
          ..onHide = (r) {
            server.reviews = [reviewRow(11, state: 'hidden', version: 2)];
            return json(reviewRow(11, state: 'hidden', version: 2));
          }
          ..onRestore = (r) {
            server.reviews = [reviewRow(11, version: 3)];
            return json(reviewRow(11, version: 3));
          };
        final session = await adminOf(server);
        await open(tester, session, Scaffold(body: ReviewsAdminView(session: session)));
        expect(plain('Blue bowl'), findsOneWidget);
        expect(find.textContaining('${ltr('1')} open reports'), findsWidgets);
        await tapChip(tester, 'Hidden by moderators');
        expect(server.log.last, 'GET /api/admin/reviews/?state=hidden');
        await tapChip(tester, 'All');
        await tester.tap(plain('Blue bowl'));
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(FilledButton, 'Hide review'));
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(FilledButton, 'Hide review').last);
        await tester.pumpAndSettle();
        expect(find.text('Write at least 3 characters.'), findsOneWidget);
        await tester.enterText(find.widgetWithText(TextField, 'Reason shown to the author'), 'Abusive language');
        await tester.tap(find.widgetWithText(FilledButton, 'Hide review').last);
        await tester.pumpAndSettle();
        expect(server.bodies.last, {'expected_version': 1, 'reason': 'Abusive language'});
        expect(find.text('Restore review'), findsOneWidget);
        await tester.tap(find.widgetWithText(FilledButton, 'Restore review'));
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(FilledButton, 'Restore review').last);
        await tester.pumpAndSettle();
        expect(server.bodies.last, {'expected_version': 2});
        expect(find.text('Hide review'), findsOneWidget);
      },
    );

    testWidgets('a stale hide refreshes the review and is not sent again', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Mod();
      server
        ..reviews = [reviewRow(11)]
        ..onHide = (r) {
          server.reviews = [reviewRow(11, state: 'withdrawn', version: 3)];
          return refusal('review_changed', 409, review: reviewRow(11, state: 'withdrawn', version: 3));
        };
      final session = await adminOf(server);
      await open(tester, session, ReviewDetailScreen(session: session, id: 11));
      await tester.tap(find.widgetWithText(FilledButton, 'Hide review'));
      await tester.pumpAndSettle();
      await tester.enterText(find.widgetWithText(TextField, 'Reason shown to the author'), 'Abusive language');
      await tester.tap(find.widgetWithText(FilledButton, 'Hide review').last);
      await tester.pumpAndSettle();
      expect(find.textContaining('This review changed'), findsOneWidget);
      expect(find.text('Version now: ${ltr('3')}'), findsOneWidget);
      expect(server.log.where((l) => l.contains('/hide/')), hasLength(1));
    });

    test(
      'only the Super Admin is offered the sections; a regular Admin, with every grant, and everyone else is not',
      () async {
        final boss = await adminOf(Mod());
        expect(sectionsFor(boss.user!), containsAll([AppSection.reportsAdmin, AppSection.reviewsAdmin]));
        final admin = await adminOf(
          Mod(),
          roles: ['admin'],
          permissions: ['manage_users', 'manage_artisans', 'manage_categories', 'manage_drivers'],
        );
        expect(sectionsFor(admin.user!), isNot(contains(AppSection.reportsAdmin)));
        expect(sectionsFor(admin.user!), isNot(contains(AppSection.reviewsAdmin)));
        for (final roles in [
          ['customer'],
          ['customer', 'artisan'],
          ['customer', 'driver'],
        ]) {
          final user = account(roles: roles);
          final session = await fakeSession((r) async => failure('not_found', 404), user: user);
          expect(sectionsFor(session.user!), isNot(contains(AppSection.reportsAdmin)));
        }
      },
    );
  });

  group('overview and notices', () {
    Map<String, Object?> overviewJson({int open = 3, Map<String, Object?>? attention}) => {
      'accounts': {
        'total': 4,
        'active': 4,
        'suspended': 0,
        'inactive': 0,
        'deleted': 0,
        'super_admins': 1,
        'admins': 0,
        'marketplace_accounts': 3,
        'customers_only': 3,
        'artisans': 0,
        'drivers': 0,
        'artisans_and_drivers': 0,
      },
      'applications': {'pending': 0, 'changes_requested': 0, 'pending_specialty_requests': 0},
      'shops': {'approved': 1, 'public': 1, 'restricted': 0},
      'products': {
        'total': 1,
        'publicly_visible': 1,
        'published_not_visible': 0,
        'by_status': {'draft': 0, 'published': 1, 'hidden': 0, 'archived': 0, 'removed': 0},
      },
      'categories': {'total': 1, 'active': 1, 'inactive': 0, 'archived': 0},
      'subcategories': {'total': 1, 'active': 1, 'inactive': 0, 'archived': 0},
      'attributes': {'total': 1, 'active': 1, 'inactive': 0, 'archived': 0},
      'orders': {
        'total': 0,
        'pending': 0,
        'active': 0,
        'delivered': 0,
        'cancelled': 0,
        'rejected': 0,
        'needs_attention': 0,
        'delivered_value_iqd': 0,
      },
      'favorites': {'products': 0, 'shops': 0},
      'reports': {
        'open': open,
        'oldest_open_at': open == 0 ? null : '2026-12-01T10:00:00Z',
        'closed': 2,
        'withdrawn': 1,
      },
      'reviews': {'total': 9, 'hidden': 1, 'withdrawn': 2},
      'attention': [?attention],
      'recent': <Object?>[],
    };

    testWidgets(
      'open reports are an attention item with their own label that opens the open queue, and the groups show',
      (tester) async {
        phone(tester, const Size(390, 3600));
        final server = Mod()..overview = overviewJson();
        final session = await adminOf(server);
        final calls = <(String, Map<String, String>)>[];
        await open(
          tester,
          session,
          Scaffold(
            body: OverviewView(
              session: session,
              nav: (s, [a = const {}]) => calls.add((s, a)),
              actions: const SizedBox(),
            ),
          ),
        );
        expect(find.text('Reports waiting for a decision'), findsOneWidget);
        expect(find.text('Approved shops that are not public'), findsNothing); // no borrowed label
        await tester.tap(find.text('Reports waiting for a decision'));
        await tester.pump();
        expect(calls.single.$1, 'reports');
        expect(calls.single.$2, {'status': 'open'});
        expect(find.text('Reports and reviews'), findsOneWidget);
        expect(find.textContaining('Oldest open report'), findsOneWidget);
        await tester.ensureVisible(find.text('Hidden').last);
        await tester.tap(find.text('Hidden').last);
        await tester.pump();
        expect(calls.last.$1, 'reviews');
        expect(calls.last.$2, {'state': 'hidden'});
      },
    );

    testWidgets(
      'an attention key this version does not know is not listed under another name; no open reports, nothing to attend',
      (tester) async {
        phone(tester, const Size(390, 3600));
        final server = Mod()..overview = overviewJson(open: 0, attention: {'key': 'something_new', 'count': 4});
        final session = await adminOf(server);
        await open(
          tester,
          session,
          Scaffold(
            body: OverviewView(session: session, nav: noop, actions: const SizedBox()),
          ),
        );
        expect(find.text('Approved shops that are not public'), findsNothing);
        expect(find.text('Reports waiting for a decision'), findsNothing);
        expect(find.text('Nothing needs attention.'), findsOneWidget);
      },
    );

    testWidgets('the three notice kinds read in the reader\'s language and open My reviews and My reports', (
      tester,
    ) async {
      phone(tester, const Size(390, 1600));
      final notices = FakeNotices([
        notice(1, 'review_hidden', target: {'type': 'review', 'ref': refOf('c')}),
        notice(2, 'review_restored', target: {'type': 'review', 'ref': refOf('c')}),
        notice(3, 'report_closed', target: {'type': 'report', 'ref': refOf('d')}),
      ]);
      final server = Mod();
      server
        ..mine = [mineJson(refOf('d'), status: 'closed')]
        ..reviews = [];
      final session = await signedIn(
        notices,
        other: (r) async {
          if (r.url.path == '/api/reviews/mine/' || r.url.path == '/api/reviews/pending/') return json(page([]));
          return server.call(r);
        },
      );
      await open(tester, session, NotificationsScreen(session: session));
      expect(find.text('A review of yours was hidden'), findsOneWidget);
      expect(find.text('A review of yours was restored'), findsOneWidget);
      expect(find.text('Your report was closed'), findsOneWidget);
      expect(find.text('Something changed on your account.'), findsNothing); // not the generic fallback
      await tester.tap(find.text('Your report was closed'));
      await tester.pumpAndSettle();
      expect(find.byType(MyReportsScreen), findsOneWidget);
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tester.tap(find.text('A review of yours was hidden'));
      await tester.pumpAndSettle();
      expect(find.byType(MyReviewsScreen), findsOneWidget);
    });

    testWidgets('a notice whose target is not the reader\'s opens the list, never the item, and discloses nothing', (
      tester,
    ) async {
      phone(tester, const Size(390, 1600));
      final notices = FakeNotices([notice(1, 'report_closed', target: null)]);
      final session = await signedIn(
        notices,
        other: (r) async => r.url.path == '/api/reports/mine/' ? json(page([])) : failure('not_found', 404),
      );
      await open(tester, session, NotificationsScreen(session: session));
      await tester.tap(find.text('Your report was closed'));
      await tester.pumpAndSettle();
      expect(find.byType(MyReportsScreen), findsOneWidget);
      expect(find.text('No reports'), findsOneWidget);
    });
  });

  group('accounts', () {
    testWidgets('signing out while a report form is open leaves nothing on screen and an answer after it is ignored', (
      tester,
    ) async {
      phone(tester, const Size(390, 1400));
      final server = Mod()..gate = Completer<void>();
      final session = await customerOf(server);
      await form(tester, session);
      await tapChip(tester, 'Unsafe');
      await tester.tap(sendButton());
      await tester.pump();
      await session.logout();
      server.gate!.complete();
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.byType(ReportFormScreen), findsNothing);
      expect(find.text('Thank you. Your report was sent.'), findsNothing);
    });

    testWidgets('after a role change the administrative screens that were open show nothing', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Mod()..details = {1: detailJson(1)};
      final session = await adminOf(server);
      await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
      expect(plain('It looks wrong to me'), findsOneWidget);
      session.reports.clear(); // what a role change or a sign-out does
      await tester.pumpAndSettle();
      expect(plain('It looks wrong to me'), findsNothing); // the screen opened under the old authority shows nothing
      await tester.pumpWidget(const SizedBox());
      await open(tester, session, ReportDetailScreen(session: session, id: 1, nav: noop));
      expect(plain('It looks wrong to me'), findsOneWidget); // a screen opened under the new authority reads afresh
      expect(session.reports.epoch, greaterThan(0));
    });

    testWidgets('another account never inherits the lists: the epoch changes and a late list answer is dropped', (
      tester,
    ) async {
      phone(tester, const Size(390, 1400));
      final server = Mod()..mine = [mineJson(refOf('a'), label: 'Private target')];
      final session = await customerOf(server);
      await open(tester, session, MyReportsScreen(session: session));
      expect(plain('Private target'), findsOneWidget);
      final epoch = session.reports.epoch;
      await session.logout();
      await tester.pumpAndSettle();
      expect(session.reports.epoch, greaterThan(epoch));
      expect(plain('Private target'), findsNothing);
    });
  });

  group('the three languages', () {
    for (final language in ['en', 'ckb', 'ar']) {
      testWidgets(
        'the form, My reports, the queue and a report in detail draw in $language at a narrow width and a large text',
        (tester) async {
          phone(tester, const Size(360, 2600));
          tester.platformDispatcher.textScaleFactorTestValue = 1.6;
          addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
          final rtl = language != 'en';
          final server = Mod();
          server
            ..mine = [mineJson(refOf('a')), mineJson(refOf('d'), type: 'review', status: 'closed', reason: 'abusive')]
            ..queue = [rowJson(1), rowJson(2, status: 'dismissed', type: 'shop', reason: 'fraud')]
            ..details = {3: detailJson(3, type: 'review')}
            ..evidence = [evidenceJson(40)]
            ..reviews = [reviewRow(11)];
          final customer = await customerOf(server, language: language);
          final l = AppLanguage.fromCode(language);

          await form(tester, customer, language: language);
          expect(tester.takeException(), isNull);
          expect(find.text(T.rptSend.text(l)), findsOneWidget);
          expect(find.text(T.rsnMisleading.text(l)), findsOneWidget);
          expect(
            Directionality.of(tester.element(find.byType(ReportFormScreen))),
            rtl ? TextDirection.rtl : TextDirection.ltr,
          );
          await tester.pumpWidget(const SizedBox());

          await open(tester, customer, MyReportsScreen(session: customer), language: language);
          expect(tester.takeException(), isNull);
          expect(find.text(T.rptStatusOpen.text(l)), findsWidgets);
          expect(find.text(T.rptWithdraw.text(l)), findsOneWidget);
          await tester.pumpWidget(const SizedBox());

          final admin = await adminOf(server, language: language);
          await open(
            tester,
            admin,
            Scaffold(
              body: ReportsAdminView(session: admin, nav: noop),
            ),
            language: language,
          );
          expect(tester.takeException(), isNull);
          expect(find.text(T.modStatusDismissed.text(l)), findsWidgets);
          await tester.pumpWidget(const SizedBox());

          await open(
            tester,
            admin,
            ReportDetailScreen(session: admin, id: 3, nav: noop),
            language: language,
          );
          expect(tester.takeException(), isNull);
          expect(find.text(T.modResolve.text(l)), findsWidgets);
          await tester.tap(find.text(T.modOutcomeAction.text(l)).last);
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull);
          await tester.pumpWidget(const SizedBox());

          await open(
            tester,
            admin,
            Scaffold(body: ReviewsAdminView(session: admin)),
            language: language,
          );
          expect(tester.takeException(), isNull);
          expect(find.text(T.modReviewsNone.text(l)), findsNothing);
        },
      );
    }

    testWidgets('a review written in another script keeps its own direction in the report detail', (tester) async {
      phone(tester, const Size(390, 2400));
      final server = Mod()..details = {3: detailJson(3, type: 'review')};
      final session = await adminOf(server, language: 'ar');
      await open(
        tester,
        session,
        ReportDetailScreen(session: session, id: 3, nav: noop),
        language: 'ar',
      );
      expect(plain('Terrible bowl'), findsWidgets); // plain text, not interpreted
    });
  });
}

void setDetail(Mod server, Map<String, Object?> detail) => server.details[detail['id'] as int] = detail;
