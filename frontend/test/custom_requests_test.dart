/// My custom requests and the request form against a fake server: drafts, pictures, submission,
/// withdrawal, quotations, refusals, lost answers and account safety.
library;

import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart' show ltr;
import 'package:dastkar/widgets.dart' show PrivateImage, PrivateNetworkImage;
import 'package:dastkar/picker.dart' as picker;
import 'package:dastkar/screens/custom_requests.dart';
import 'package:dastkar/screens/shop.dart';
import 'package:dastkar/session.dart';

import 'app_test.dart' show phone, tapText;
import 'cart_test.dart' show open;
import 'fakes.dart';
import 'shop_test.dart' show shopJson;

class Server {
  String status = 'draft';
  bool exists = false;
  int pages = 1; // pages of open requests
  bool down = false;
  bool loseCreate = false; // the draft is made but its answer never arrives
  Completer<void>? gate;
  http.Response? refuse; // the next submit, create or withdraw answers this
  final images = <int>[];
  List<Map<String, Object?>> quotes = const [];
  final calls = <String>[];
  final bodies = <String>[];
  final reads = <String>[];

  Map<String, Object?> request({int id = 5}) => {
    'id': id,
    'number': 'CR-${'$id'.padLeft(6, '0')}',
    'status': status,
    'shop': {'slug': 'saras-clay', 'business_name': "Sara's Clay"},
    'subcategory': {'id': 21, 'names': {'en': 'Pottery', 'ckb': 'گۆزە', 'ar': 'فخار'}},
    'product': null,
    'title': 'A named bowl',
    'description': 'Blue, with my name',
    'quantity': 2,
    'budget_iqd': 40000,
    'preferred_date': null,
    'instructions': '',
    'created_at': '2026-12-10T10:00:00Z',
    'submitted_at': status == 'draft' ? null : '2026-12-10T11:00:00Z',
    'expires_at': status == 'draft' ? null : '2026-12-24T11:00:00Z',
    'decided_at': null,
    'decline_reason': '',
    'can_edit': status == 'draft',
    'can_withdraw': status == 'submitted' || status == 'quoted',
    'actions': status == 'quoted' ? ['decline_quote'] : [],
    'images': [for (final i in images) {'id': i, 'position': i, 'url': '$apiBaseUrl/custom/requests/$id/images/$i/'}],
    'quotes': quotes,
    'timeline': [
      if (status != 'draft') {'at': '2026-12-10T11:00:00Z', 'subject': 'request', 'from_status': 'draft', 'status': 'submitted', 'revision': null, 'note': '', 'by': 'customer'},
      for (final q in quotes)
        {'at': '2026-12-11T09:00:00Z', 'subject': 'quote', 'from_status': '', 'status': 'offered', 'revision': q['revision'], 'note': '', 'by': 'shop'},
    ],
  };

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    if (path == '/api/artisans/notifications/') {
      reads.add(r.url.query);
      return http.Response('', 204);
    }
    if (path == '/api/shops/saras-clay/') return json(shopJson(owner: false));
    if (path == '/api/auth/logout/') return http.Response('', 204);
    if (!path.startsWith('/api/custom/')) return failure('not_found', 404);
    final query = r.url.query.isEmpty ? '' : '?${r.url.query}';
    calls.add('${r.method} ${path.substring(12)}$query');
    if (r.method != 'GET' && r.headers['content-type']?.startsWith('application/json') == true) bodies.add(r.body);
    if (gate != null) await gate!.future;
    if (down) throw http.ClientException('down');
    if (r.method != 'GET' && refuse != null) {
      final answer = refuse!;
      refuse = null;
      return answer;
    }
    if (path == '/api/custom/requests/' && r.method == 'GET') {
      final closed = r.url.queryParameters['state'] == 'closed';
      final at = int.parse(r.url.queryParameters['page'] ?? '1');
      final mine = exists && closed == (status == 'withdrawn');
      return json(page([if (mine) request(id: at == 1 ? 5 : 6)], next: !closed && at < pages));
    }
    if (path == '/api/custom/requests/' && r.method == 'POST') {
      exists = true;
      if (loseCreate) throw http.ClientException('answer lost');
      return json(request(), 201);
    }
    if (path.contains('/images/')) {
      if (r.method == 'POST') images.add(images.length + 1);
      if (r.method == 'DELETE') images.remove(int.parse(path.split('/')[6]));
      return json(request(), r.method == 'POST' ? 201 : 200);
    }
    if (path.endsWith('/submit/')) status = 'submitted';
    if (path.endsWith('/decline/')) {
      status = 'submitted';
      quotes = [for (final q in quotes) {...q, 'status': q['status'] == 'offered' ? 'declined' : q['status']}];
    }
    if (path.endsWith('/withdraw/')) status = 'withdrawn';
    if (r.method == 'DELETE') {
      exists = false;
      return http.Response('', 204);
    }
    return json(request());
  }
}

Map<String, Object?> quote({int revision = 1, String status = 'offered'}) => {
  'id': revision,
  'revision': revision,
  'status': status,
  'unit_price_iqd': 25000,
  'quantity': 2,
  'total_iqd': 50000,
  'completion_days': 10,
  'terms': 'Paint included',
  'valid_until': '2026-12-13T09:00:00Z',
  'created_at': '2026-12-11T09:00:00Z',
  'decided_at': null,
};

void main() {
  Future<Session> start(WidgetTester tester, Server server, Widget Function(Session) screen, {String language = 'en'}) async {
    phone(tester, const Size(390, 2400));
    final session = await fakeSession(server.call, user: account());
    await open(tester, session, screen(session), language: language);
    return session;
  }

  Future<void> confirmWith(WidgetTester tester, String action) async {
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text(action)));
    await tester.pumpAndSettle();
  }

  testWidgets('open and closed tabs, pages, and opening marks only custom updates seen', (tester) async {
    final server = Server()
      ..exists = true
      ..pages = 2;
    await start(tester, server, (s) => CustomRequestsScreen(session: s));
    expect(server.reads, ['scope=custom']);
    expect(find.text('A named bowl'), findsOneWidget);
    expect(find.text("Sara's Clay"), findsOneWidget);
    expect(find.text('Draft'), findsOneWidget);
    await tapText(tester, 'Load more');
    expect(server.calls, ['GET requests/?state=open', 'GET requests/?state=open&page=2']); // the closed tab loads when opened
    expect(find.text('A named bowl'), findsNWidgets(2)); // CR-000005 and CR-000006
    await tapText(tester, 'Closed');
    expect(find.text('No closed requests.'), findsOneWidget);
  });

  testWidgets('a new draft is saved once, then pictures are added and removed', (tester) async {
    final server = Server();
    final original = picker.pickImage;
    addTearDown(() => picker.pickImage = original);
    picker.pickImage = () async => (bytes: [137, 80], name: 'ref.png');
    await start(tester, server, (s) => CustomRequestForm(session: s, shopSlug: 'saras-clay'));
    expect(find.textContaining('Do not include phone numbers'), findsOneWidget);
    expect(find.textContaining('can no longer be changed'), findsOneWidget);
    expect(find.text('Save the draft first, then add up to 5 pictures.'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField).at(0), 'A named bowl');
    await tester.enterText(find.byType(TextFormField).at(1), 'Blue, with my name');
    await tester.tap(find.byType(DropdownButtonFormField<int>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Pottery').last);
    await tester.pumpAndSettle();
    server.gate = Completer<void>();
    await tester.ensureVisible(find.text('Save draft'));
    await tester.tap(find.text('Save draft'));
    await tester.pump();
    await tester.tap(find.byType(FilledButton).first, warnIfMissed: false); // a second tap while saving
    server.gate!.complete();
    server.gate = null;
    await tester.pumpAndSettle();
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST requests/']);
    expect(server.bodies.single, contains('"shop":"saras-clay"'));
    expect(server.bodies.single, contains('"subcategory":21'));
    expect(server.bodies.single, isNot(contains('status')));
    expect(find.text('Draft saved.'), findsOneWidget);
    await tapText(tester, 'Add picture');
    expect(find.text('Reference pictures (${ltr('1')} of 5)'), findsOneWidget);
    await tester.tap(find.byTooltip('Remove picture'));
    await tester.pumpAndSettle();
    expect(server.calls, containsAllInOrder(['POST requests/5/images/', 'DELETE requests/5/images/1/']));
    expect(server.images, isEmpty);
    await tapText(tester, 'Save draft'); // the second save edits the same draft
    expect(server.calls.last, 'PATCH requests/5/');
  });

  testWidgets('a lost answer on creating does not invite a blind second draft', (tester) async {
    final server = Server()..down = true;
    await start(tester, server, (s) => CustomRequestForm(session: s, shopSlug: 'saras-clay'));
    await tester.enterText(find.byType(TextFormField).at(0), 'A named bowl');
    await tester.enterText(find.byType(TextFormField).at(1), 'Blue');
    await tester.tap(find.byType(DropdownButtonFormField<int>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Pottery').last);
    await tester.pumpAndSettle();
    await tapText(tester, 'Save draft');
    expect(find.textContaining('could not confirm that your draft was saved'), findsOneWidget);
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST requests/']); // nothing retried by itself
  });

  testWidgets('after a lost answer the draft is found through My custom requests, never retried', (tester) async {
    final server = Server()..loseCreate = true;
    await start(tester, server, (s) => CustomRequestForm(session: s, shopSlug: 'saras-clay'));
    await tester.enterText(find.byType(TextFormField).at(0), 'A named bowl');
    await tester.enterText(find.byType(TextFormField).at(1), 'Blue');
    await tester.tap(find.byType(DropdownButtonFormField<int>));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Pottery').last);
    await tester.pumpAndSettle();
    await tapText(tester, 'Save draft');
    expect(find.textContaining('could not confirm that your draft was saved'), findsOneWidget);
    await tapText(tester, 'Open My custom requests');
    expect(find.text('My custom requests'), findsOneWidget);
    expect(find.text('A named bowl'), findsOneWidget); // the draft the lost answer made
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST requests/']);
    expect(find.text('Save draft'), findsNothing); // the form was replaced, so nothing invites a second draft
  });

  testWidgets('submitting asks first, warns about freezing and sends once', (tester) async {
    final server = Server()..exists = true;
    await start(tester, server, (s) => CustomRequestScreen(session: s, id: 5));
    await tapText(tester, 'Submit request');
    expect(find.descendant(of: find.byType(AlertDialog), matching: find.textContaining('can no longer be changed')), findsOneWidget);
    await confirmWith(tester, 'Keep editing');
    expect(server.calls, ['GET requests/5/']);
    await tapText(tester, 'Submit request');
    server.gate = Completer<void>();
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Submit request')));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.text('Submit request').first, warnIfMissed: false);
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST requests/5/submit/']);
    expect(find.text('Waiting for a quotation'), findsOneWidget);
    expect(find.textContaining('You submitted the request'), findsOneWidget);
    expect(find.text('Edit draft'), findsNothing);
    await tapText(tester, 'Withdraw request');
    await confirmWith(tester, 'Withdraw request');
    expect(server.calls.last, 'POST requests/5/withdraw/');
    expect(find.text('Withdrawn'), findsOneWidget);
    expect(find.text('Withdraw request'), findsNothing);
  });

  testWidgets('a refusal is explained and the request read again', (tester) async {
    final server = Server()
      ..exists = true
      ..refuse = failure('conflict', 409);
    final codes = failure('shop_request_limit', 409);
    server.refuse = codes;
    await start(tester, server, (s) => CustomRequestScreen(session: s, id: 5));
    await tapText(tester, 'Submit request');
    await confirmWith(tester, 'Submit request');
    expect(find.text('You already have 2 open requests with this shop.'), findsOneWidget);
    expect(server.calls, ['GET requests/5/', 'POST requests/5/submit/', 'GET requests/5/']);
  });

  testWidgets('quotations are shown, newest first, without an accept button yet', (tester) async {
    final server = Server()
      ..exists = true
      ..status = 'quoted'
      ..quotes = [quote(revision: 2), quote(revision: 1, status: 'superseded')];
    await start(tester, server, (s) => CustomRequestScreen(session: s, id: 5));
    expect(find.text('Quotation received'), findsOneWidget);
    expect(find.text('Version ${ltr('2')}'), findsOneWidget);
    expect(find.text('Replaced by a newer version'), findsOneWidget);
    expect(find.textContaining('50,000'), findsNWidgets(2));
    expect(find.textContaining('later version of the app'), findsOneWidget);
    expect(find.byType(FilledButton), findsNothing); // nothing to accept with yet
  });

  testWidgets('the Customer declines the quotation on offer with a note, once', (tester) async {
    final server = Server()
      ..exists = true
      ..status = 'quoted'
      ..quotes = [quote()];
    await start(tester, server, (s) => CustomRequestScreen(session: s, id: 5));
    expect(find.textContaining('Ready in'), findsOneWidget);
    expect(find.textContaining('Paint included'), findsOneWidget);
    expect(find.textContaining('Valid until'), findsOneWidget);
    await tapText(tester, 'Decline quotation');
    await tester.enterText(find.descendant(of: find.byType(AlertDialog), matching: find.byType(TextFormField)), 'A little lower');
    server.gate = Completer<void>();
    await tester.tap(find.descendant(of: find.byType(AlertDialog), matching: find.text('Decline quotation')));
    await tester.pump(const Duration(milliseconds: 500));
    await tester.tap(find.text('Decline quotation').first, warnIfMissed: false); // a second tap while sending
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(server.calls.where((c) => c.startsWith('POST')), ['POST requests/5/quotes/1/decline/']);
    expect(server.bodies.last, '{"note":"A little lower"}');
    expect(find.text('Waiting for a quotation'), findsOneWidget);
    expect(find.text('You declined it'), findsOneWidget);
    expect(find.text('Decline quotation'), findsNothing);
  });

  testWidgets('an answer for the previous account is not shown', (tester) async {
    final server = Server()
      ..exists = true
      ..gate = Completer<void>();
    final session = await start(tester, server, (s) => CustomRequestScreen(session: s, id: 5));
    unawaited(session.logout());
    await tester.pump();
    server.gate!.complete();
    await tester.pumpAndSettle();
    expect(find.text('A named bowl'), findsNothing);
    expect(find.text('Blue, with my name'), findsNothing);
  });

  testWidgets('signing out forgets cached private pictures', (tester) async {
    final server = Server();
    final session = await start(tester, server, (s) => CustomRequestsScreen(session: s));
    final cache = PaintingBinding.instance.imageCache;
    cache.putIfAbsent('private picture', () => OneFrameImageStreamCompleter(Completer<ImageInfo>().future));
    expect(cache.containsKey('private picture'), isTrue);
    await session.logout();
    await tester.pumpAndSettle();
    expect(cache.containsKey('private picture'), isFalse);
  });

  testWidgets('a shop that takes custom requests offers the form; a guest is asked to sign in', (tester) async {
    final server = Server();
    phone(tester, const Size(390, 2400));
    final guest = await fakeSession(server.call);
    await open(tester, guest, ShopScreen(session: guest, slug: 'saras-clay'));
    await tapText(tester, 'Request a custom order');
    expect(find.text('Sign in to request a custom order'), findsOneWidget);
    await tester.pumpWidget(const SizedBox()); // a fresh app, without the dialog
    final session = await fakeSession(server.call, user: account());
    await open(tester, session, ShopScreen(session: session, slug: 'saras-clay'));
    await tapText(tester, 'Request a custom order');
    expect(find.text('New custom request'), findsOneWidget);
  });

  testWidgets('Kurdish and Arabic lay out without overflow', (tester) async {
    for (final language in ['ckb', 'ar']) {
      final server = Server()
        ..exists = true
        ..status = 'quoted'
        ..quotes = [quote()];
      await start(tester, server, (s) => CustomRequestScreen(session: s, id: 5), language: language);
      expect(tester.takeException(), isNull);
      await start(tester, Server(), (s) => CustomRequestForm(session: s, shopSlug: 'saras-clay'), language: language);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox());
    }
  });

  group('private pictures across accounts', () {
    const url = 'custom/requests/5/images/1/';

    Future<({Session session, Completer<void> gate, List<String> sent})> signedIn() async {
      final gate = Completer<void>();
      final sent = <String>[];
      final session = await fakeSession((r) async {
        if (r.url.path == '/api/auth/logout/') return http.Response('', 204);
        sent.add('${r.url} ${r.headers['authorization']}');
        await gate.future;
        return http.Response.bytes([137, 80, 78, 71], 200, headers: {'content-type': 'image/png'});
      }, user: account());
      return (session: session, gate: gate, sent: sent);
    }

    testWidgets('an answer that arrives after sign-out is refused', (tester) async {
      final s = await signedIn();
      final loading = s.session.api.privateBytes('$apiBaseUrl/$url');
      await tester.pump();
      await s.session.logout();
      s.gate.complete();
      await expectLater(loading, throwsA(isA<ApiError>().having((e) => e.code, 'code', 'session_expired')));
      expect(s.sent.single, '$apiBaseUrl/$url Bearer access-1');
    });

    testWidgets('the same session gets the bytes, and the token never leaves the API origin', (tester) async {
      final s = await signedIn();
      s.gate.complete();
      expect(await s.session.api.privateBytes('$apiBaseUrl/$url'), [137, 80, 78, 71]);
      await expectLater(s.session.api.privateBytes('https://elsewhere.test/$url'), throwsA(isA<ApiError>()));
      expect(s.sent, hasLength(1)); // nothing was sent to the other host
    });

    testWidgets('the cache identity holds the session, so another account never finds a picture', (tester) async {
      final s = await signedIn();
      final before = PrivateNetworkImage('$apiBaseUrl/$url', s.session.api);
      expect(before, PrivateNetworkImage('$apiBaseUrl/$url', s.session.api));
      await s.session.logout();
      final after = PrivateNetworkImage('$apiBaseUrl/$url', s.session.api);
      expect(after == before, isFalse);
    });

    testWidgets('a picture still loading at sign-out is neither shown nor cached', (tester) async {
      final s = await signedIn();
      await open(tester, s.session, Scaffold(body: PrivateImage('$apiBaseUrl/$url', api: s.session.api)));
      final provider = (tester.widget<Image>(find.byType(Image)).image) as PrivateNetworkImage;
      await s.session.logout();
      s.gate.complete();
      await tester.pumpAndSettle();
      final cache = PaintingBinding.instance.imageCache;
      expect(cache.containsKey(provider), isFalse);
      expect(tester.widgetList<RawImage>(find.byType(RawImage)).where((r) => r.image != null), isEmpty);
      expect(find.byIcon(Icons.image_outlined), findsOneWidget); // the empty box instead
    });
  });
}
