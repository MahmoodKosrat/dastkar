/// Exercises the reporting and moderation client, models and retry behaviour against a running Django server.
///
/// Skipped unless the password of a *disposable* database's Super Admin (`root@example.test`) is supplied:
/// `flutter test test/live_reports_test.dart --dart-define=LIVE_PASSWORD=... --dart-define=API_URL=http://127.0.0.1:8001/api`.
/// It creates accounts, shops, orders, reviews and reports: never use a real database.
library;

import 'package:dastkar/api.dart';
import 'package:dastkar/models.dart';
import 'package:dastkar/reports.dart';
import 'package:flutter_test/flutter_test.dart';

import '../integration_test/reports_setup.dart';
import 'fakes.dart';

const _password = String.fromEnvironment('LIVE_PASSWORD');

final _png = solidPng();

Future<ApiClient> client(String email) async {
  final api = ApiClient(store: MemoryStore());
  await api.login(email, _password);
  return api;
}

ApiError? caught;

Matcher refused(String code, [int? status]) => throwsA(
  isA<ApiError>()
      .having((e) => e.code, 'code', code)
      .having((e) => status == null || e.status == status, 'status', true),
);

Future<List<String>> kinds(ApiClient api) async => [
  for (final n in (await api.notices(side: NoticeSide.customer)).rows) n.kind,
];

void main() {
  test('reports, withdrawal, moderation, notices and the public effects match the Django API end to end', () async {
    final stamp = DateTime.now().millisecondsSinceEpoch.toString();
    final digits = (int.parse(stamp) % 100000000).toString().padLeft(8, '0');
    final shop = await makeShop(stamp, _password, _png);
    final bowl = await shop.publish('Report bowl $stamp');
    final plate = await shop.publish('Report plate $stamp');

    final people = <String, ApiClient>{};
    for (final (index, name) in ['alice', 'bob', 'carol'].indexed) {
      final email = '$name$stamp@example.test';
      await register(email, '${name[0].toUpperCase()}${name.substring(1)} Live', '07$digits${index + 2}', _password);
      people[name] = await client(email);
    }
    final alice = people['alice']!, bob = people['bob']!, carol = people['carol']!;
    final root = await client('root@example.test');
    final maker = await client('maker$stamp@example.test');

    // Two verified buyers review the bowl: 2 and 4 stars, an average of 3.
    await shop.deliver(await login('alice$stamp@example.test', _password), bowl);
    await shop.deliver(await login('bob$stamp@example.test', _password), bowl);
    final rude = await alice.createReview(product: bowl, rating: 2, body: 'Rude and rough');
    await bob.createReview(product: bowl, rating: 4, body: 'Lovely bowl');
    expect((await carol.publicProduct(bowl, 'en')).rating!.average, 3.0);

    // 1. Filing: one request, one report; the same key replays; a different request on the same key is refused.
    final key = ReportsStore.newKey();
    final first = await carol.fileReport(key, type: 'product', target: bowl, reason: 'unsafe', details: '');
    expect(
      (first.status, first.canWithdraw, first.target.type, first.target.id, first.reason),
      ('open', true, 'product', bowl, 'unsafe'),
    );
    final again = await carol.fileReport(key, type: 'product', target: bowl, reason: 'unsafe', details: '');
    expect(again.ref, first.ref);
    await expectLater(
      carol.fileReport(key, type: 'product', target: bowl, reason: 'misleading', details: ''),
      refused('idempotency_conflict'),
    );
    await expectLater(
      carol.fileReport(ReportsStore.newKey(), type: 'product', target: bowl, reason: 'misleading', details: ''),
      throwsA(
        isA<ApiError>()
            .having((e) => e.code, 'code', 'already_reported')
            .having((e) => MyReport.fromJson(e.report!).ref, 'report', first.ref),
      ),
    );
    expect((await carol.myReports()).count, 1);

    // Refusals the form words: details are required for Other, own content, a missing target, staff.
    await expectLater(
      carol.fileReport(ReportsStore.newKey(), type: 'product', target: plate, reason: 'other', details: ''),
      throwsA(isA<ApiError>().having((e) => e.fieldCodes['details'], 'details', contains('required'))),
    );
    await expectLater(
      alice.fileReport(ReportsStore.newKey(), type: 'review', target: rude.ref, reason: 'abusive', details: ''),
      refused('own_content', 403),
    );
    await expectLater(
      maker.fileReport(ReportsStore.newKey(), type: 'shop', target: shop.slug, reason: 'fraud', details: ''),
      refused('own_content', 403),
    );
    await expectLater(
      carol.fileReport(ReportsStore.newKey(), type: 'product', target: 999999999, reason: 'unsafe', details: ''),
      refused('not_found', 404),
    );
    await expectLater(
      root.fileReport(ReportsStore.newKey(), type: 'product', target: plate, reason: 'unsafe', details: ''),
      throwsA(isA<ApiError>().having((e) => e.status, 'status', 403)),
    );

    // 2. A shop report, withdrawn; the same thing cannot be reported again for the cooldown.
    final shopReport = await carol.fileReport(
      ReportsStore.newKey(),
      type: 'shop',
      target: shop.slug,
      reason: 'fraud',
      details: 'Not what it says',
    );
    expect(shopReport.target.slug, shop.slug);
    final withdrawn = await carol.withdrawReport(shopReport.ref);
    expect((withdrawn.status, withdrawn.canWithdraw), ('withdrawn', false));
    expect((await carol.withdrawReport(shopReport.ref)).status, 'withdrawn'); // a repeat is a replay
    await expectLater(
      carol.fileReport(ReportsStore.newKey(), type: 'shop', target: shop.slug, reason: 'fraud', details: ''),
      refused('report_cooldown'),
    );
    expect((await carol.myReports(status: 'withdrawn')).count, 1);

    // The reporter's own list never carries the outcome or anyone's identity.
    final (_, raw) = await send('GET', 'reports/mine/', token: await login('carol$stamp@example.test', _password));
    for (final row in (raw as Map<String, dynamic>)['results'] as List<dynamic>) {
      expect((row as Map<String, dynamic>).keys.toSet(), {
        'ref',
        'target',
        'label',
        'reason',
        'created_at',
        'status',
        'can_withdraw',
      });
    }

    // 3. Bob reports Alice's review; the Super Admin's queue holds both open reports and filters by kind.
    final reviewReport = await bob.fileReport(
      ReportsStore.newKey(),
      type: 'review',
      target: rude.ref,
      reason: 'abusive',
      details: '',
    );
    final queue = await root.adminReports(status: 'open');
    expect({for (final r in queue.results) r.target.type}.containsAll(['product', 'review']), isTrue);
    final onlyReviews = await root.adminReports(status: 'open', type: 'review');
    expect(onlyReviews.results.every((r) => r.target.type == 'review'), isTrue);
    final row = onlyReviews.results.firstWhere((r) => r.ref == reviewReport.ref);
    final detail = await root.adminReport(row.id);
    expect(
      (
        detail.isReview,
        detail.snapshotRating,
        detail.snapshotBody,
        detail.target.version,
        detail.row.reporter?.fullName,
      ),
      (true, 2, 'Rude and rough', 1, 'Bob Live'),
    );
    expect(detail.target.status, 'published');

    // A stale version is refused with the review as it is now; the lost-answer check reads the report, never resends.
    await expectLater(
      root.hideReview(detail.target.id, 99, 'Abusive language'),
      throwsA(
        isA<ApiError>()
            .having((e) => e.code, 'code', 'review_changed')
            .having((e) => AdminReview.fromJson(e.review!).version, 'version', 1),
      ),
    );
    await expectLater(
      root.resolveReport(row.id, {'outcome': 'action_taken', 'action': 'hide_review', 'note': 'x'}),
      throwsA(isA<ApiError>().having((e) => e.status, 'status', 400)),
    );

    // 4. Hiding the review in the resolving step: the review leaves the public list and the average, the closed report
    //    answers an exact retry, and anything else on it is refused.
    final body = {
      'outcome': 'action_taken',
      'action': 'hide_review',
      'note': 'Abusive language',
      'expected_version': detail.target.version,
      'hide_reason': 'Abusive language',
    };
    final closed = await root.resolveReport(row.id, body);
    expect(
      (closed.row.status, closed.row.action, closed.evidence?.action, closed.note),
      ('action_taken', 'hide_review', 'hide_review', 'Abusive language'),
    );
    final replay = await root.resolveReport(row.id, body);
    expect(replay.row.status, 'action_taken');
    await expectLater(
      root.resolveReport(row.id, {'outcome': 'dismissed', 'note': 'Changed my mind'}),
      refused('report_closed', 409),
    );
    expect((await carol.productReviews(bowl)).results.map((r) => r.body), ['Lovely bowl']);
    expect((await carol.publicProduct(bowl, 'en')).rating!.average, 4.0);
    final hidden = await root.adminReview(detail.target.id);
    expect((hidden.isHidden, hidden.hiddenReason, hidden.version), (true, 'Abusive language', 2));
    expect((await root.adminReviews(state: 'hidden')).results.map((r) => r.id), contains(hidden.id));

    // Alice (the author) and Bob (the reporter) are told, with the review or report to open and no outcome.
    expect(await kinds(alice), contains('review_hidden'));
    expect(await kinds(bob), contains('report_closed'));
    final bobReports = await bob.myReports();
    expect((bobReports.results.single.status, bobReports.results.single.canWithdraw), ('closed', false));
    await expectLater(bob.withdrawReport(reviewReport.ref), refused('report_closed', 409));
    final ownNow = (await alice.myReviews()).results.single;
    expect(ownNow.actions, isNot(contains('republish'))); // hidden by a moderator: the author cannot bring it back

    // 5. Restoring needs the version read; the review and the average come back, and the author is told.
    await expectLater(
      root.restoreReview(hidden.id, 1),
      throwsA(isA<ApiError>().having((e) => e.code, 'code', 'review_changed')),
    );
    final restored = await root.restoreReview(hidden.id, hidden.version);
    expect((restored.isHidden, restored.version), (false, 3));
    expect((await carol.publicProduct(bowl, 'en')).rating!.average, 3.0);
    expect(await kinds(alice), contains('review_restored'));

    // 6. Dismissal, and an action taken with evidence: the product is removed first, then the report names that action.
    final dismissed = await carol.fileReport(
      ReportsStore.newKey(),
      type: 'product',
      target: plate,
      reason: 'misleading',
      details: '',
    );
    final dismissedId = (await root.adminReports(status: 'open')).results.firstWhere((r) => r.ref == dismissed.ref).id;
    await expectLater(
      root.resolveReport(dismissedId, {'outcome': 'dismissed', 'note': 'ok'}),
      throwsA(isA<ApiError>().having((e) => e.status, 'status', 400)),
    ); // too short
    expect(
      (await root.resolveReport(dismissedId, {'outcome': 'dismissed', 'note': 'No problem found'})).row.status,
      'dismissed',
    );
    expect(await kinds(carol), contains('report_closed'));

    final stranger = bob; // a second reporter of the plate (the first one's cooldown does not apply to Bob)
    final second = await stranger.fileReport(
      ReportsStore.newKey(),
      type: 'product',
      target: plate,
      reason: 'not_handmade',
      details: 'Looks factory made',
    );
    final secondId = (await root.adminReports(status: 'open')).results.firstWhere((r) => r.ref == second.ref).id;
    expect((await root.reportEvidence(secondId)), isEmpty); // nothing has been done to the plate yet
    final (removed, _) = await send(
      'POST',
      'admin/artisans/products/$plate/remove/',
      token: shop.root,
      body: {'reason': 'Not handmade'},
    );
    expect(removed, 200);
    final evidence = await root.reportEvidence(secondId);
    expect((evidence.single.action, evidence.single.reason), ('remove_product', 'Not handmade'));
    final done = await root.resolveReport(secondId, {
      'outcome': 'action_taken',
      'action': 'remove_product',
      'note': 'Removed it',
      'evidence': evidence.single.id,
    });
    expect((done.row.status, done.evidence?.id), ('action_taken', evidence.single.id));
    await expectLater(
      carol.publicProduct(plate, 'en'),
      throwsA(isA<ApiError>().having((e) => e.status, 'status', 404)),
    );

    // 7. Only the Super Admin reaches moderation.
    await expectLater(carol.adminReports(), refused('permission_denied', 403));
    await expectLater(carol.adminReviews(), refused('permission_denied', 403));
    final overview = await root.adminOverview();
    expect(
      (overview.has('reports.open'), overview.n('reports.closed') >= 3, overview.has('reviews.hidden')),
      (true, true, true),
    );
    expect(overview.attentionAll.any((a) => a.key == 'open_reports'), overview.n('reports.open') > 0);
  }, skip: _password.isEmpty ? 'needs a disposable server and LIVE_PASSWORD' : false);
}
