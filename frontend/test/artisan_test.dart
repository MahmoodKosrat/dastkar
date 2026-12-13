/// Artisan registration, application, specialties and review, against a fake server.
library;

import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/picker.dart' as picker;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart'
    show adminAccount, menu, openSection, phone, pumpApp, openStaffMenu, tapText;
import 'fakes.dart';
import 'flows_test.dart' show tapButton;

Map<String, Object?> names(String en, [String ckb = '', String ar = '']) => {
  'en': en,
  'ckb': ckb,
  'ar': ar,
};

Map<String, Object?> specialty(
  int id,
  String en, {
  int category = 1,
  String category_ = 'Food',
  bool available = true,
  String? decision,
  String reason = '',
}) => {
  'subcategory': id,
  'category': category,
  'names': names(en, '$en-ku', '$en-ar'),
  'category_names': names(category_, '$category_-ku', '$category_-ar'),
  'available': available,
  'decision': ?decision,
  'reason': reason,
};

Map<String, Object?> appJson({
  int id = 5,
  String status = 'draft',
  String name = '',
  List<Map<String, Object?>> specialties = const [],
  String message = '',
  List<Map<String, Object?>> history = const [],
  Map<String, Object?>? applicant,
  int? profileId,
}) => {
  'profile_id': ?profileId,
  'id': id,
  'status': status,
  'slug': '',
  'business_name': name,
  'description': name.isEmpty ? '' : 'Pottery from home',
  'years_experience': null,
  'social_links': <String, Object?>{},
  'operates_from': name.isEmpty ? '' : 'home',
  'city': '',
  'district': '',
  'address_detail': '',
  'public_phone': '',
  'offers_delivery': false,
  'offers_pickup': false,
  'accepts_custom_orders': false,
  'public_phone_consent': false,
  'terms_accepted': false,
  'logo': null,
  'cover': null,
  'portfolio': <Object?>[],
  'specialties': specialties,
  'applicant_message': message,
  'submitted_at': status == 'draft' ? null : '2026-12-05T10:00:00+03:00',
  'decided_at': null,
  'editable': status == 'draft' || status == 'changes_requested',
  'can_withdraw': const {'draft', 'pending', 'changes_requested'}.contains(status),
  'history': history,
  'applicant': ?applicant,
};

Map<String, Object?> meJson({
  Map<String, Object?>? app,
  Map<String, Object?>? profile,
  bool canApply = true,
  int unread = 0,
}) => {
  'profile': profile,
  'application': app,
  'can_apply': canApply,
  'unread_notifications': unread,
};

Map<String, Object?> profileJson({List<Map<String, Object?>>? specialties}) => {
  'id': 1,
  'business_name': "Sara's Clay",
  'restricted': false,
  'restriction_reason': '',
  'eligible_to_publish': true,
  'specialties': specialties ?? [specialty(11, 'Cakes')],
};

final tree = [
  {'id': 1, 'name': 'Food', 'icon': 'cake', 'subcategories': [
    {'id': 11, 'name': 'Cakes'},
    {'id': 12, 'name': 'Bread'},
  ]},
  {'id': 2, 'name': 'Craft', 'icon': 'handyman', 'subcategories': [
    {'id': 21, 'name': 'Pottery'},
  ]},
];

/// Answers the artisan and catalog endpoints. [log] records every request.
Handler artisanServer(
  List<http.Request> log, {
  Map<String, Object?>? me,
  Map<String, Object?>? current,
  http.Response? Function(http.Request)? override,
}) {
  var open = current ?? appJson();
  return (request) async {
    log.add(request);
    final answer = override?.call(request);
    if (answer != null) return answer;
    final path = request.url.path;
    if (path == '/api/catalog/categories/') {
      return json(page([
        for (final c in tree) {'id': c['id'], 'slug': 'c', 'name': c['name'], 'icon': c['icon'], 'description': '', 'image': null, 'display_order': 0},
      ]));
    }
    final detail = RegExp(r'/api/catalog/categories/(\d+)/').firstMatch(path);
    if (detail != null) {
      return json(tree.firstWhere((c) => '${c['id']}' == detail.group(1)));
    }
    if (path == '/api/artisans/me/') {
      return json(me ?? meJson(app: current == null ? null : open));
    }
    if (path == '/api/artisans/notifications/') return http.Response('', 204);
    if (path == '/api/artisans/application/') {
      if (request.method == 'PATCH') {
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        open = {...open, ...body}
          ..['specialties'] = [
            for (final id in (body['specialties'] as List<dynamic>? ?? const []))
              specialty(id as int, 'S$id'),
          ];
      }
      return json(open);
    }
    if (path == '/api/artisans/application/submit/') {
      open = {...open, 'status': 'pending', 'editable': false};
      return json(open);
    }
    if (path == '/api/artisans/application/withdraw/') {
      open = {...open, 'status': 'withdrawn', 'editable': false, 'can_withdraw': false};
      return json(open);
    }
    if (path == '/api/artisans/specialties/requests/') {
      return request.method == 'POST' ? json([], 201) : json([
        {...specialty(12, 'Bread'), 'id': 1, 'status': 'pending', 'reason': ''},
        {...specialty(21, 'Pottery', category: 2, category_: 'Craft'), 'id': 2, 'status': 'rejected', 'reason': 'Needs photos'},
      ]);
    }
    return failure('not_found', 404);
  };
}

Future<List<http.Request>> openApp(
  WidgetTester tester, {
  Map<String, Object?>? user,
  Map<String, Object?>? me,
  Map<String, Object?>? current,
  String language = 'en',
  Size size = const Size(390, 844),
  http.Response? Function(http.Request)? override,
}) async {
  phone(tester, size);
  await tester.pumpWidget(const SizedBox());
  final log = <http.Request>[];
  final session = await fakeSession(
    artisanServer(log, me: me, current: current, override: override),
    user: {...(user ?? account()), 'preferred_language': language},
  );
  await pumpApp(tester, session);
  return log;
}

final _marks = RegExp('[\u2066-\u2069]');

/// A Text containing [part], ignoring the invisible direction marks around numbers.
Finder textLike(String part) => find.byWidgetPredicate(
  (w) => w is Text && (w.data ?? '').replaceAll(_marks, '').contains(part),
);

/// The step heading, ignoring the invisible direction marks around the numbers.
Finder stepText(String text) => find.byWidgetPredicate(
  (w) => w is Text && (w.data ?? '').replaceAll(_marks, '') == text,
);

Map<String, dynamic> body(http.Request r) => jsonDecode(r.body) as Map<String, dynamic>;

Iterable<http.Request> sent(List<http.Request> log, String method, [String? path]) =>
    log.where((r) => r.method == method && (path == null || r.url.path == path));

Future<void> fillFields(WidgetTester tester, Map<int, String> values) async {
  for (final e in values.entries) {
    await tester.enterText(find.byType(TextFormField).at(e.key), e.value);
  }
  FocusManager.instance.primaryFocus?.unfocus();
  await tester.pumpAndSettle();
}

Future<void> press(WidgetTester tester, String label) async {
  final plain = find.widgetWithText(FilledButton, label);
  // FilledButton.icon is a subclass, which a type finder does not match.
  final finder = plain.evaluate().isNotEmpty ? plain.last : find.text(label).last;
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> flip(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

void main() {
  group('account type and entry points', () {
    testWidgets('create account offers Customer and Artisan', (tester) async {
      phone(tester);
      final session = await fakeSession((r) async => failure('not_found', 404));
      await pumpApp(tester, session);
      await tapText(tester, 'Create account');
      expect(find.text('Choose your account type'), findsOneWidget);
      expect(find.text('Customer'), findsWidgets);
      expect(find.text('Artisan'), findsWidgets);
      await tapText(tester, 'Artisan');
      expect(find.text('Full name'), findsOneWidget); // the sign-up form
    });

    testWidgets('signing up as an Artisan continues to the application', (tester) async {
      phone(tester);
      final log = <http.Request>[];
      final server = artisanServer(log, me: meJson(app: appJson()));
      final session = await fakeSession((r) async {
        if (r.url.path == '/api/auth/register/') {
          return json({'user': account(), 'access': 'a', 'refresh': 'r'}, 201);
        }
        return server(r);
      });
      await pumpApp(tester, session);
      await tapText(tester, 'Create account');
      await tapText(tester, 'Artisan');
      await fillFields(tester, {0: 'Sara Ahmed', 1: 'sara@example.com', 2: '07501234567', 3: 'Str0ng-pass-9'});
      await press(tester, 'Create account');
      final register = sent(log, 'POST', '/api/auth/register/');
      expect(register, isEmpty); // handled above the log; check the screen instead
      expect(stepText('Step 1 / 5 · Personal details'), findsOneWidget);
      expect(sent(log, 'POST', '/api/artisans/application/'), isNotEmpty);
    });

    testWidgets('a Customer is offered Become an Artisan and an old draft resumes', (tester) async {
      await openApp(tester);
      expect(find.text('Become an Artisan'), findsOneWidget);
      await tapText(tester, 'Become an Artisan');
      expect(stepText('Step 1 / 5 · Personal details'), findsOneWidget);

      await openApp(tester, me: meJson(app: appJson(name: 'Draft Co')));
      expect(find.text('Resume your application'), findsOneWidget);
    });

    testWidgets('an unread decision is announced', (tester) async {
      await openApp(tester, me: meJson(app: appJson(status: 'approved', name: 'X'), unread: 1, canApply: false));
      expect(find.text('You have a new decision on your application.'), findsOneWidget);
    });
  });

  group('wizard', () {
    testWidgets('validates each step and saves only that step', (tester) async {
      final log = await openApp(tester);
      await tapText(tester, 'Become an Artisan');
      await press(tester, 'Continue'); // personal details
      expect(stepText('Step 2 / 5 · Your business'), findsOneWidget);

      await press(tester, 'Continue'); // nothing entered
      expect(find.text('This is required.'), findsWidgets);
      expect(sent(log, 'PATCH'), isEmpty);

      await fillFields(tester, {0: "Sara's Clay", 1: 'Pottery from home'});
      await tapText(tester, 'Home');
      await press(tester, 'Continue');
      final first = body(sent(log, 'PATCH').first);
      expect(first['business_name'], "Sara's Clay");
      expect(first['operates_from'], 'home');
      expect(first.containsKey('specialties'), isFalse);
      expect(stepText('Step 3 / 5 · Specialties'), findsOneWidget);
    });

    testWidgets('specialties come from the catalog, across categories, with search', (tester) async {
      final log = await openApp(tester, current: appJson(name: 'X'));
      await tapText(tester, 'Resume your application');
      await press(tester, 'Continue');
      await press(tester, 'Continue'); // business filled by the draft... needs a place
      expect(stepText('Step 3 / 5 · Specialties'), findsOneWidget);
      expect(find.text('Food'), findsOneWidget);
      expect(find.text('Craft'), findsOneWidget);

      await press(tester, 'Continue');
      expect(find.text('Choose at least one specialty.'), findsOneWidget); // none picked
      await flip(tester, find.text('Food'));
      await flip(tester, find.text('Cakes'));
      await flip(tester, find.text('Craft'));
      await flip(tester, find.text('Pottery'));
      expect(textLike('2 selected'), findsOneWidget);
      expect(find.byType(InputChip), findsNWidgets(2)); // the review of what is chosen

      await tester.enterText(find.byType(TextFormField).first, 'pott');
      await tester.pumpAndSettle();
      expect(find.text('Cakes'), findsNothing); // filtered
      await tester.enterText(find.byType(TextFormField).first, 'zzz');
      await tester.pumpAndSettle();
      expect(find.text('No specialties found'), findsOneWidget);
      await tester.enterText(find.byType(TextFormField).first, '');
      await tester.pumpAndSettle();

      await press(tester, 'Continue');
      final saved = sent(log, 'PATCH').map(body).firstWhere((b) => b.containsKey('specialties'));
      expect((saved['specialties'] as List<dynamic>).toSet(), {11, 21});
      expect(stepText('Step 4 / 5 · Location and contact'), findsOneWidget);
    });

    testWidgets('public phone consent is required, then the review needs the terms', (tester) async {
      final log = await openApp(tester, current: appJson(name: 'X', specialties: [specialty(11, 'Cakes')]));
      await tapText(tester, 'Resume your application');
      for (var i = 0; i < 3; i++) {
        await press(tester, 'Continue');
      }
      expect(stepText('Step 4 / 5 · Location and contact'), findsOneWidget);
      await fillFields(tester, {1: 'Ankawa', 3: '07501234567'});
      await press(tester, 'Continue');
      expect(find.text('This is required.'), findsWidgets); // consent missing
      expect(sent(log, 'PATCH').map(body).where((b) => b.containsKey('city')), isEmpty);

      await flip(tester, find.text('I understand this number will be shown to customers.'));
      await flip(tester, find.text('I can deliver'));
      await press(tester, 'Continue');
      final location = sent(log, 'PATCH').map(body).firstWhere((b) => b.containsKey('city'));
      expect(location['accept_public_phone'], isTrue);
      expect(location['offers_delivery'], isTrue);
      expect(location['city'], 'Erbil'); // a suggestion, editable

      expect(stepText('Step 5 / 5 · Review and submit'), findsOneWidget);
      expect(find.text('I accept the Artisan terms (draft).'), findsOneWidget);
      expect(find.text('These terms are a draft and have not been legally reviewed.'), findsOneWidget);
      await press(tester, 'Submit application');
      expect(sent(log, 'POST', '/api/artisans/application/submit/'), isEmpty); // terms not accepted
      await flip(tester, find.text('I accept the Artisan terms (draft).'));
      await press(tester, 'Submit application');
      expect(sent(log, 'POST', '/api/artisans/application/submit/'), hasLength(1));
      expect(find.text('Application status'), findsOneWidget);
      expect(find.textContaining('Application submitted'), findsOneWidget);
    });

    testWidgets('a picture chosen for the portfolio is uploaded', (tester) async {
      final original = picker.pickImage;
      addTearDown(() => picker.pickImage = original);
      picker.pickImage = () async => (bytes: [137, 80], name: 'a.png');
      final log = await openApp(tester, current: appJson(name: 'X', specialties: [specialty(11, 'Cakes')]));
      await tapText(tester, 'Resume your application');
      for (var i = 0; i < 3; i++) {
        await press(tester, 'Continue');
      }
      await flip(tester, find.text('Add a photo'));
      final upload = sent(log, 'POST', '/api/artisans/application/portfolio/').single;
      expect(upload.headers['content-type'], startsWith('multipart/form-data'));
      expect(utf8.decode(upload.bodyBytes, allowMalformed: true), contains('filename="a.png"'));
    });

    testWidgets('the server\'s refusal is explained', (tester) async {
      await openApp(
        tester,
        current: appJson(name: 'X'),
        override: (r) => r.method == 'PATCH' && r.body.contains('specialties')
            ? failure('validation_error', 400, codes: {'specialties': ['unavailable_specialty']})
            : null,
      );
      await tapText(tester, 'Resume your application');
      await press(tester, 'Continue');
      await press(tester, 'Continue');
      await flip(tester, find.text('Food'));
      await flip(tester, find.text('Cakes'));
      await press(tester, 'Continue');
      expect(find.text('A chosen specialty is no longer available.'), findsOneWidget);
    });
  });

  group('wizard keeps what was typed', () {
    Future<List<http.Request>> atBusinessStep(WidgetTester tester, {http.Response? Function(http.Request)? override}) async {
      final log = await openApp(tester, current: appJson(name: 'X'), override: override);
      await tapText(tester, 'Resume your application');
      await press(tester, 'Continue'); // personal details
      expect(stepText('Step 2 / 5 · Your business'), findsOneWidget);
      return log;
    }

    testWidgets('an untouched form leaves without asking', (tester) async {
      await atBusinessStep(tester);
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('Leave without saving?'), findsNothing);
      expect(find.text('Resume your application'), findsOneWidget);
    });

    testWidgets('unsaved typing asks first: keep editing, discard or save', (tester) async {
      final log = await atBusinessStep(tester);
      await tester.enterText(find.byType(TextFormField).first, 'New name');
      await tester.pumpAndSettle();
      await tester.pageBack();
      await tester.pumpAndSettle();
      expect(find.text('Leave without saving?'), findsOneWidget);

      await tester.tap(find.text('Keep editing'));
      await tester.pumpAndSettle();
      expect(find.text('New name'), findsOneWidget); // still there
      expect(sent(log, 'PATCH'), isEmpty);

      await tester.pageBack();
      await tester.pumpAndSettle();
      await tester.tap(find.text('Save draft and leave'));
      await tester.pumpAndSettle();
      expect(body(sent(log, 'PATCH').single)['business_name'], 'New name');
      expect(find.text('Resume your application'), findsOneWidget); // left

      // discarding sends nothing
      final again = await atBusinessStep(tester);
      await tester.enterText(find.byType(TextFormField).first, 'Other');
      await tester.pageBack();
      await tester.pumpAndSettle();
      await tester.tap(find.text('Discard changes'));
      await tester.pumpAndSettle();
      expect(sent(again, 'PATCH'), isEmpty);
      expect(find.text('Resume your application'), findsOneWidget);
    });

    testWidgets('Back saves the step it leaves', (tester) async {
      final log = await atBusinessStep(tester);
      await fillFields(tester, {0: 'Changed'});
      await flip(tester, find.widgetWithText(OutlinedButton, 'Back'));
      expect(body(sent(log, 'PATCH').single)['business_name'], 'Changed');
      expect(stepText('Step 1 / 5 · Personal details'), findsOneWidget);
      await press(tester, 'Continue');
      expect(find.text('Changed'), findsOneWidget); // preserved when coming back
    });

    testWidgets('a failed save keeps the applicant and the typing in place', (tester) async {
      await atBusinessStep(tester, override: (r) => r.method == 'PATCH' ? failure('server_error', 500) : null);
      await fillFields(tester, {0: 'Precious text'});
      await flip(tester, find.widgetWithText(OutlinedButton, 'Back'));
      expect(stepText('Step 2 / 5 · Your business'), findsOneWidget); // did not move
      expect(find.text('Precious text'), findsOneWidget);
      expect(find.text('Your draft could not be saved. What you typed is still here.'), findsOneWidget);

      await tester.pageBack(); // and leaving still warns
      await tester.pumpAndSettle();
      expect(find.text('Leave without saving?'), findsOneWidget);
      await tester.tap(find.text('Save draft and leave'));
      await tester.pumpAndSettle();
      expect(find.text('Precious text'), findsOneWidget); // the save failed again: still here
      expect(stepText('Step 2 / 5 · Your business'), findsOneWidget);
    });
  });

  group('application history', () {
    testWidgets('earlier applications are listed and Apply again reuses the last one', (tester) async {
      final log = await openApp(
        tester,
        me: meJson(app: appJson(id: 7, status: 'rejected', name: 'Sara', message: 'Photos are unclear')),
        override: (r) => r.url.path == '/api/artisans/applications/'
            ? json([
                {'id': 7, 'status': 'rejected', 'business_name': 'Sara', 'submitted_at': '2026-12-05T10:00:00+03:00', 'decided_at': null, 'applicant_message': 'Photos are unclear'},
                {'id': 6, 'status': 'withdrawn', 'business_name': 'Sara Old', 'submitted_at': '2026-11-20T10:00:00+03:00', 'decided_at': null, 'applicant_message': ''},
              ])
            : null,
      );
      await tapText(tester, 'Application status');
      expect(find.text('Earlier applications'), findsOneWidget);
      expect(find.text('Sara Old'), findsOneWidget); // the withdrawn one; the shown one is not repeated
      await press(tester, 'Apply again');
      expect(body(sent(log, 'POST', '/api/artisans/application/').single)['copy_from'], 7);
      expect(find.text('Your earlier business details are filled in. Check them and accept the terms again.'), findsOneWidget);
    });
  });

  group('status', () {
    testWidgets('changes requested shows the message and offers to edit', (tester) async {
      await openApp(
        tester,
        me: meJson(
          app: appJson(
            status: 'changes_requested',
            name: 'Sara',
            message: 'Add a clearer description',
            specialties: [specialty(11, 'Cakes', decision: 'pending')],
            history: [
              {'id': 1, 'action': 'submitted', 'from_status': 'draft', 'to_status': 'pending', 'message': '', 'created_at': '2026-12-05T10:00:00+03:00'},
              {'id': 2, 'action': 'changes_requested', 'from_status': 'pending', 'to_status': 'changes_requested', 'message': 'Add a clearer description', 'created_at': '2026-12-05T11:00:00+03:00'},
            ],
          ),
          canApply: false,
        ),
      );
      await tapText(tester, 'Application status');
      expect(find.text('Changes requested'), findsWidgets);
      expect(find.text('Add a clearer description'), findsWidgets);
      expect(find.text('Message from the reviewers'), findsOneWidget);
      expect(find.text('Edit and resubmit'), findsOneWidget);
      expect(find.text('History'), findsOneWidget);
    });

    testWidgets('withdrawing asks first', (tester) async {
      final log = await openApp(
        tester,
        me: meJson(app: appJson(status: 'pending', name: 'Sara', specialties: [specialty(11, 'Cakes', decision: 'pending')]), canApply: false),
      );
      await tapText(tester, 'Application status');
      await tapButton<OutlinedButton>(tester, 'Withdraw application');
      expect(find.text('Withdraw this application?'), findsOneWidget);
      expect(sent(log, 'POST', '/api/artisans/application/withdraw/'), isEmpty);
      await tapButton<FilledButton>(tester, 'Withdraw application');
      expect(sent(log, 'POST', '/api/artisans/application/withdraw/'), hasLength(1));
    });
  });

  group('artisan studio', () {
    Map<String, Object?> artisan() => account(roles: ['customer', 'artisan']);

    testWidgets('shows approved, unavailable and requested specialties', (tester) async {
      await openApp(
        tester,
        user: artisan(),
        me: meJson(
          profile: profileJson(specialties: [specialty(11, 'Cakes'), specialty(21, 'Pottery', category: 2, category_: 'Craft', available: false)]),
          canApply: false,
        ),
      );
      await openSection(tester, 'Artisan Studio');
      await tester.pumpAndSettle();
      expect(find.text('My specialties'), findsOneWidget);
      expect(find.text('Food · Cakes'), findsOneWidget);
      expect(find.text('Unavailable now'), findsOneWidget);
      expect(find.text('Waiting for review'), findsWidgets);
      expect(find.text('Needs photos'), findsOneWidget);
    });

    testWidgets('requesting more hides what is already held or waiting', (tester) async {
      final log = await openApp(
        tester,
        user: artisan(),
        me: meJson(profile: profileJson(), canApply: false),
      );
      await openSection(tester, 'Artisan Studio');
      await tester.pumpAndSettle();
      await press(tester, 'Request additional specialties');
      expect(find.text('Food'), findsNothing); // Cakes held, Bread waiting: nothing left to ask
      expect(find.text('Cakes'), findsNothing);
      expect(find.text('Bread'), findsNothing);
      await flip(tester, find.text('Craft'));
      await flip(tester, find.text('Pottery'));
      await press(tester, 'Request additional specialties');
      expect(body(sent(log, 'POST', '/api/artisans/specialties/requests/').single), {'subcategories': [21]});
      expect(find.text('Request sent.'), findsOneWidget);
    });

    testWidgets('an Artisan role without a business profile is guided to apply', (tester) async {
      await openApp(tester, user: artisan(), me: meJson(canApply: true));
      await openSection(tester, 'Artisan Studio');
      await tester.pumpAndSettle();
      expect(find.text('Finish your Artisan setup'), findsOneWidget);
      expect(find.text('Become an Artisan'), findsOneWidget);
    });
  });

  group('review', () {
    Map<String, Object?> reviewer([List<String> grants = const ['manage_artisans']]) => adminAccount(grants);

    Handler adminServer(List<http.Request> log, {String status = 'pending'}) {
      var restricted = false;
      var why = '';
      final history = <Map<String, Object?>>[];
      return (request) async {
      log.add(request);
      final path = request.url.path;
      if (path == '/api/admin/artisans/profiles/3/restriction/') {
        if (request.method == 'POST') {
          restricted = true;
          why = body(request)['reason'] as String;
          history.insert(0, {'id': history.length + 1, 'restricted': true, 'reason': why, 'actor': 'r@example.com', 'created_at': '2026-12-05T11:00:00+03:00'});
        } else if (request.method == 'DELETE') {
          restricted = false;
          history.insert(0, {'id': history.length + 1, 'restricted': false, 'reason': '', 'actor': 'r@example.com', 'created_at': '2026-12-05T12:00:00+03:00'});
        }
        return json({
          'id': 3, 'restricted': restricted, 'restriction_reason': restricted ? why : '',
          'eligible_to_publish': !restricted,
          'ineligible_reasons': restricted ? ['selling_restricted'] : <String>[],
          'history': history,
        });
      }
      if (path == '/api/admin/artisans/summary/') {
        return json({'total': 4, 'pending': 2, 'approved': 1, 'rejected': 0, 'changes_requested': 1, 'pending_specialty_requests': 3});
      }
      if (path == '/api/admin/artisans/applications/') {
        return json(page([
          {'id': 5, 'status': 'pending', 'business_name': "Sara's Clay", 'applicant': {'full_name': 'Sara Ahmed', 'email': 's@example.com'}, 'submitted_at': '2026-12-05T10:00:00+03:00', 'decided_at': null},
        ]));
      }
      if (path == '/api/admin/artisans/applications/5/') {
        return json(appJson(
          status: status,
          profileId: status == 'approved' ? 3 : null,
          name: "Sara's Clay",
          specialties: [specialty(11, 'Cakes', decision: 'pending'), specialty(21, 'Pottery', category: 2, category_: 'Craft', decision: 'pending')],
          applicant: {'id': 7, 'full_name': 'Sara Ahmed', 'email': 's@example.com', 'phone_number': '+9647501234567', 'is_artisan': false, 'is_active': true},
          history: [
            {'id': 1, 'action': 'submitted', 'from_status': 'draft', 'to_status': 'pending', 'message': '', 'internal_note': '', 'actor': 's@example.com', 'created_at': '2026-12-05T10:00:00+03:00'},
          ],
        ));
      }
      if (path.startsWith('/api/admin/artisans/applications/5/')) return json(appJson(status: 'approved', name: 'X', applicant: {'id': 7, 'full_name': 'S', 'email': 's@example.com', 'phone_number': '+9647501234567', 'is_artisan': true, 'is_active': true}));
      if (path == '/api/admin/artisans/specialty-requests/') {
        return json(page([
          {...specialty(12, 'Bread'), 'id': 9, 'status': 'pending', 'reason': '', 'business_name': "Sara's Clay", 'applicant': {'id': 7, 'full_name': 'Sara Ahmed', 'email': 's@example.com'}, 'internal_note': ''},
        ]));
      }
      if (path.startsWith('/api/admin/artisans/specialty-requests/')) return json({});
      if (path.startsWith('/api/catalog/categories/')) {
        if (path == '/api/catalog/categories/') {
          return json(page([for (final c in tree) {'id': c['id'], 'name': c['name'], 'icon': 'cake'}]));
        }
        return json(tree.firstWhere((c) => path.contains('/${c['id']}/')));
      }
      if (path.startsWith('/api/admin/')) return json(page([]));
      return failure('not_found', 404);
      };
    }

    Future<List<http.Request>> openReview(WidgetTester tester, {Map<String, Object?>? user, String status = 'pending', String language = 'en', Size size = const Size(390, 844)}) async {
      phone(tester, size);
      final log = <http.Request>[];
      final session = await fakeSession(adminServer(log, status: status), user: {...(user ?? reviewer()), 'preferred_language': language});
      await pumpApp(tester, session);
      await openSection(tester, T.manageApplications.text(AppLanguage.fromCode(language)));
      await tester.pumpAndSettle();
      return log;
    }

    testWidgets('only people with manage_artisans see the section', (tester) async {
      phone(tester);
      final without = await fakeSession(adminServer([]), user: adminAccount(['manage_users']));
      await pumpApp(tester, without);
      await openStaffMenu(tester);
      expect(menu(tester, 'Artisan Applications'), findsNothing);
      final root = await fakeSession(adminServer([]), user: account(id: 1, roles: ['super_admin']));
      await tester.pumpWidget(const SizedBox());
      await pumpApp(tester, root);
      await openStaffMenu(tester);
      expect(menu(tester, 'Artisan Applications'), findsOneWidget);
    });

    testWidgets('the dashboard shows server counts and sends filters, search and sort', (tester) async {
      final log = await openReview(tester);
      expect(find.text('Total'), findsOneWidget);
      expect(find.text('Specialty requests'), findsWidgets);
      expect(find.text('3'), findsOneWidget);
      expect(find.text("Sara's Clay"), findsOneWidget);
      await tester.tap(find.widgetWithText(ChoiceChip, 'Waiting for review'));
      await tester.pumpAndSettle();
      expect(sent(log, 'GET', '/api/admin/artisans/applications/').last.url.queryParameters['status'], 'pending');
      await flip(tester, find.text('Oldest first'));
      expect(sent(log, 'GET', '/api/admin/artisans/applications/').last.url.queryParameters['ordering'], 'submitted_at');
      await tester.enterText(find.byType(TextField).first, 'sara');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(sent(log, 'GET', '/api/admin/artisans/applications/').last.url.queryParameters['search'], 'sara');
    });

    testWidgets('approving sends a decision for every specialty and asks first', (tester) async {
      final log = await openReview(tester);
      await flip(tester, find.text("Sara's Clay"));
      expect(find.text('Sara Ahmed'), findsOneWidget); // contact
      expect(find.text('Food · Cakes'), findsWidgets);
      await flip(tester, find.byType(Switch).last); // turn Pottery off
      await tester.enterText(find.byType(TextFormField).first, 'Needs photos'); // reason for Pottery
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pumpAndSettle();
      await press(tester, 'Approve');
      expect(find.text('Approve this application?'), findsOneWidget);
      expect(sent(log, 'POST'), isEmpty);
      await tapButton<FilledButton>(tester, 'Approve');
      final post = sent(log, 'POST', '/api/admin/artisans/applications/5/approve/').single;
      final decisions = (body(post)['specialties'] as List<dynamic>).cast<Map<String, dynamic>>();
      expect({for (final d in decisions) d['subcategory']: d['approved']}, {11: true, 21: false});
      expect(find.text('Decision saved.'), findsOneWidget);
    });

    testWidgets('rejecting and requesting changes need a message', (tester) async {
      final log = await openReview(tester);
      await flip(tester, find.text("Sara's Clay"));
      await tapButton<OutlinedButton>(tester, 'Reject');
      expect(find.text('Write a message for the applicant.'), findsOneWidget);
      expect(sent(log, 'POST'), isEmpty);
      await tester.enterText(find.byType(TextFormField).first, 'Please add photos');
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pumpAndSettle();
      await tapButton<OutlinedButton>(tester, 'Request changes');
      final post = sent(log, 'POST', '/api/admin/artisans/applications/5/request-changes/').single;
      expect(body(post)['message'], 'Please add photos');
    });

    testWidgets('selling can be restricted with a reason and restored after a confirmation', (tester) async {
      final log = await openReview(tester, status: 'approved');
      await flip(tester, find.text("Sara's Clay"));
      expect(find.text('Selling status'), findsOneWidget);
      expect(find.text('Eligible to publish'), findsOneWidget);
      expect(find.text('Restrict selling'), findsOneWidget);

      await flip(tester, find.widgetWithText(OutlinedButton, 'Restrict selling'));
      expect(find.text('Reason (shown to the Artisan)'), findsOneWidget);
      await tester.tap(find.widgetWithText(FilledButton, 'Restrict selling'));
      await tester.pumpAndSettle();
      expect(find.text('This is required.'), findsOneWidget); // no reason, nothing sent
      expect(sent(log, 'POST', '/api/admin/artisans/profiles/3/restriction/'), isEmpty);

      await flip(tester, find.widgetWithText(OutlinedButton, 'Restrict selling'));
      await tester.enterText(find.byType(TextFormField).last, 'Complaints under review');
      await tester.tap(find.widgetWithText(FilledButton, 'Restrict selling'));
      await tester.pumpAndSettle();
      expect(body(sent(log, 'POST', '/api/admin/artisans/profiles/3/restriction/').single)['reason'], 'Complaints under review');
      expect(find.text('Not eligible to publish'), findsOneWidget);
      expect(textLike('Selling is restricted on your account.'), findsOneWidget); // the reason code, in words
      expect(find.text('Restriction history'), findsOneWidget);
      expect(textLike('Complaints under review'), findsWidgets);

      await flip(tester, find.widgetWithText(FilledButton, 'Restore selling'));
      expect(find.text('Restore selling for this Artisan?'), findsOneWidget);
      expect(sent(log, 'DELETE'), isEmpty); // asks first
      await tapButton<FilledButton>(tester, 'Restore selling');
      expect(sent(log, 'DELETE', '/api/admin/artisans/profiles/3/restriction/'), hasLength(1));
      expect(find.text('Eligible to publish'), findsOneWidget);
    });

    testWidgets('a pending application has no selling controls', (tester) async {
      await openReview(tester);
      await flip(tester, find.text("Sara's Clay"));
      expect(find.text('Selling status'), findsNothing);
    });

    testWidgets('specialty requests can be approved or rejected with a reason', (tester) async {
      final log = await openReview(tester);
      await flip(tester, find.text('Specialty requests').last);
      expect(find.text('Food · Bread'), findsOneWidget);
      await tapButton<FilledButton>(tester, 'Approve');
      expect(sent(log, 'POST', '/api/admin/artisans/specialty-requests/9/approve/'), hasLength(1));
      await tapButton<OutlinedButton>(tester, 'Reject');
      await tester.enterText(find.byType(TextFormField).last, 'Not now');
      await tester.tap(find.widgetWithText(FilledButton, 'Reject').last);
      await tester.pumpAndSettle();
      expect(body(sent(log, 'POST', '/api/admin/artisans/specialty-requests/9/reject/').single)['message'], 'Not now');
    });
  });

  group('languages and layout', () {
    for (final language in AppLanguage.values) {
      for (final size in const [Size(360, 740), Size(1280, 900)]) {
        testWidgets('${language.code} at ${size.width.toInt()}', (tester) async {
          // Customer: entry point, wizard steps, status.
          await openApp(tester, language: language.code, size: size, current: appJson(name: 'X', specialties: [specialty(11, 'Cakes')]));
          expect(tester.takeException(), isNull);
          await tester.ensureVisible(find.text(T.resumeApplication.text(language)).last); // below the directory card
          await tester.pumpAndSettle();
          await tester.tap(find.text(T.resumeApplication.text(language)).last);
          await tester.pumpAndSettle();
          for (var step = 0; step < 4; step++) {
            expect(tester.takeException(), isNull, reason: 'step $step');
            expect(Directionality.of(tester.element(find.byType(Scaffold).last)), language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl);
            final next = find.widgetWithText(FilledButton, T.continueLabel.text(language)).last;
            await tester.ensureVisible(next);
            await tester.pumpAndSettle();
            await tester.tap(next);
            await tester.pumpAndSettle();
          }
          expect(tester.takeException(), isNull, reason: 'review');
        });
      }
    }
  });
}
