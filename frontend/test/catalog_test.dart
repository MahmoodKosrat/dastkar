/// Category administration, against a fake server.
library;

import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/models.dart';
import 'package:dastkar/picker.dart' as picker;
import 'package:dastkar/screens/audit.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart'
    show adminAccount, menu, openSection, phone, pumpApp, openStaffMenu, tapText;
import 'fakes.dart';
import 'flows_test.dart' as flows show fill;
import 'flows_test.dart' show tapButton;

Map<String, Object?> item(
  int id,
  String en, {
  String ckb = '',
  String ar = '',
  String status = 'active',
  int order = 0,
  int? category,
  List<Map<String, Object?>> subs = const [],
  bool isPublic = true,
}) => {
  'id': id,
  'slug': en.toLowerCase().replaceAll(' ', '-'),
  'status': status,
  'is_active': status != 'inactive',
  'is_public': isPublic && status == 'active',
  'archived_at': status == 'archived' ? '2026-12-04T10:00:00+03:00' : null,
  'display_order': order,
  'name_en': en,
  'name_ckb': ckb,
  'name_ar': ar,
  'description_en': '',
  'description_ckb': '',
  'description_ar': '',
  'icon': 'cake',
  'image': null,
  'created_at': '2026-12-04T10:00:00+03:00',
  'updated_at': '2026-12-04T11:00:00+03:00',
  'category': ?category,
  if (category == null) 'subcategory_count': subs.length,
  if (category == null) 'subcategories': subs,
};

Map<String, Object?> counts(int total, int active, int inactive, int archived) =>
    {
      'total': total,
      'active': active,
      'inactive': inactive,
      'archived': archived,
    };

final food = item(1, 'Homemade Food', ckb: 'خواردن', ar: 'طعام', order: 0);
final art = item(2, 'Art', ckb: 'هونەر', ar: 'فن', order: 1);
final cakes = item(
  11,
  'Cakes',
  ckb: 'کێک',
  ar: 'كيك',
  category: 1,
);
final candles = item(
  12,
  'Candles',
  ckb: 'مۆم',
  ar: 'شموع',
  status: 'inactive',
  category: 1,
);

/// Answers the catalog endpoints; [log] records every request.
Handler catalogServer(
  List<http.Request> log, {
  List<Map<String, Object?>>? categories,
  http.Response? Function(http.Request)? onWrite,
}) {
  final list = categories ?? [food, art];
  return (request) async {
    log.add(request);
    if (request.url.path.startsWith('/api/admin/artisans/') ||
        request.url.path.startsWith('/api/artisans/')) {
      return failure('not_found', 404); // not part of these tests
    }
    if (!request.url.path.startsWith('/api/admin/catalog/')) {
      return json(page([])); // the dashboard's own counts and audit entries
    }
    final path = request.url.path.replaceFirst('/api/admin/catalog/', '');
    if (request.method != 'GET' && onWrite != null) {
      final answer = onWrite(request);
      if (answer != null) return answer;
    }
    if (path == 'summary/') {
      return json({
        'categories': counts(7, 5, 1, 1),
        'subcategories': counts(37, 30, 4, 3),
      });
    }
    if (path == 'categories/' && request.method == 'GET') {
      return json(page(list));
    }
    if (path.startsWith('categories/') && request.method == 'GET') {
      return json({
        ...food,
        'subcategories': [cakes, candles],
        'subcategory_count': 2,
      });
    }
    if (path == 'categories/' && request.method == 'POST') {
      return json(item(9, 'New'), 201);
    }
    if (path.endsWith('/image/')) return json({...food});
    if (request.method == 'POST' && path.endsWith('/subcategories/')) {
      return json({...cakes, 'id': 13}, 201);
    }
    if (request.method == 'POST') return http.Response('', 204);
    return json({...food});
  };
}

final superAdmin = account(id: 1, roles: ['super_admin'], name: 'Boss');

Future<List<http.Request>> openCategories(
  WidgetTester tester, {
  Map<String, Object?>? me,
  Handler Function(List<http.Request>)? server,
  Size size = const Size(390, 844),
  String language = 'en',
}) async {
  phone(tester, size);
  final log = <http.Request>[];
  final session = await fakeSession(
    server?.call(log) ?? catalogServer(log),
    user: {...(me ?? superAdmin), 'preferred_language': language},
  );
  await pumpApp(tester, session);
  await openSection(tester, T.categories.text(AppLanguage.fromCode(language)));
  await tester.pumpAndSettle();
  return log;
}

Map<String, dynamic> body(http.Request request) =>
    jsonDecode(request.body) as Map<String, dynamic>;

Iterable<http.Request> sent(List<http.Request> log, String method) =>
    log.where((r) => r.method == method);

/// Types into the form's fields, then drops the focus: a focused field keeps
/// scrolling itself back into view and would undo later scrolling.
Future<void> fill(WidgetTester tester, List<String> values) async {
  await flows.fill(tester, values);
  FocusManager.instance.primaryFocus?.unfocus();
  await tester.pumpAndSettle();
}

Future<void> flip(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> open(WidgetTester tester, String name) async {
  await tester.ensureVisible(find.text(name).first); // clear of the navigation bar
  await tester.pumpAndSettle();
  await tester.tap(find.text(name).first);
  await tester.pumpAndSettle();
}

void main() {
  group('api client', () {
    test('lists with search and status, and reads the summary', () async {
      final log = <http.Request>[];
      final session = await fakeSession(catalogServer(log), user: superAdmin);
      final api = session.api;
      final summary = await api.catalogSummary();
      expect(summary.categories.total, 7);
      expect(summary.subcategories.archived, 3);
      final categories = await api.categories(search: ' دار ', status: 'archived');
      expect(categories.results.first.name('ckb'), 'خواردن');
      final query = log.last.url.queryParameters;
      expect(query, {'search': 'دار', 'status': 'archived', 'page_size': '100'});
    });

    test('names fall back to English while a translation is blank', () {
      final draft = CatalogItem.fromJson(item(5, 'Draft', status: 'inactive'));
      expect((draft.name('ckb'), draft.name('en')), ('Draft', 'Draft'));
    });

    test('an image goes up as multipart with the right field', () async {
      final log = <http.Request>[];
      final session = await fakeSession(catalogServer(log), user: superAdmin);
      await session.api.uploadImage('categories', 1, [1, 2, 3], 'pic.png');
      final request = log.last;
      expect(request.method, 'PUT');
      expect(request.url.path, '/api/admin/catalog/categories/1/image/');
      expect(request.headers['content-type'], startsWith('multipart/form-data'));
      expect(request.body, contains('name="image"'));
      expect(request.body, contains('filename="pic.png"'));
    });

    test('a refusal carries its codes', () async {
      final session = await fakeSession(
        user: superAdmin,
        (r) async => failure(
          'validation_error',
          400,
          codes: {
            'name_en': ['duplicate'],
          },
        ),
      );
      await expectLater(
        session.api.createCategory({'name_en': 'x'}),
        throwsA(
          isA<ApiError>().having(
            (e) => e.fieldCodes['name_en'],
            'codes',
            ['duplicate'],
          ),
        ),
      );
    });
  });

  group('dashboard', () {
    testWidgets('shows server counts and categories in the server order', (
      tester,
    ) async {
      await openCategories(tester);
      expect(find.text('37'), findsOneWidget); // subcategories, never counted here
      expect(find.text('7'), findsOneWidget);
      expect(find.text('Homemade Food'), findsOneWidget);
      expect(find.textContaining('subcategories'), findsNWidgets(2));
      final first = tester.getTopLeft(find.text('Homemade Food')).dy;
      final second = tester.getTopLeft(find.text('Art')).dy;
      expect(first < second, isTrue);
    });

    testWidgets('search and status filters are sent to the server', (
      tester,
    ) async {
      final log = await openCategories(tester);
      await tester.enterText(find.byType(TextField).first, 'pott');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(log.last.url.queryParameters['search'], 'pott');
      await tester.ensureVisible(find.widgetWithText(ChoiceChip, 'Archived'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(ChoiceChip, 'Archived'));
      await tester.pumpAndSettle();
      expect(log.last.url.queryParameters['status'], 'archived');
      expect(find.text('To reorder, clear the search and filters first.'), findsOneWidget);
    });

    testWidgets('an empty result offers to clear the filters', (tester) async {
      await openCategories(
        tester,
        server: (log) => catalogServer(log, categories: []),
      );
      expect(find.text('No categories found'), findsOneWidget);
    });

    testWidgets('offline shows the explanation and retry works', (tester) async {
      var online = false;
      await openCategories(
        tester,
        server: (log) => (request) async {
          if (!online) throw http.ClientException('down');
          return catalogServer(log)(request);
        },
      );
      expect(find.text('Try again'), findsOneWidget);
      online = true;
      await tester.tap(find.text('Try again'));
      await tester.pumpAndSettle();
      expect(find.text('Homemade Food'), findsOneWidget);
    });

    testWidgets('a refusal shows the permission message', (tester) async {
      await openCategories(
        tester,
        server: (log) => (request) async => failure('permission_denied', 403),
      );
      expect(find.text('You don’t have permission'), findsOneWidget);
    });

    testWidgets('only people with the grant see the section', (tester) async {
      phone(tester);
      final session = await fakeSession(
        catalogServer([]),
        user: adminAccount(['manage_users']),
      );
      await pumpApp(tester, session);
      await openStaffMenu(tester);
      expect(menu(tester, 'Categories'), findsNothing);

      final granted = await fakeSession(
        catalogServer([]),
        user: adminAccount(['manage_categories']),
      );
      await tester.pumpWidget(const SizedBox());
      await pumpApp(tester, granted);
      await openStaffMenu(tester);
      expect(menu(tester, 'Categories'), findsOneWidget);
    });

    testWidgets('reorder arrows send every id in the new order', (tester) async {
      final log = await openCategories(tester);
      await tester.tap(find.byTooltip('Move down').first);
      await tester.pumpAndSettle();
      final request = sent(log, 'POST').last;
      expect(request.url.path, '/api/admin/catalog/categories/reorder/');
      expect(body(request), {
        'ids': [2, 1],
      });
      expect(find.text('Done.'), findsOneWidget);
    });
  });

  group('forms', () {
    testWidgets('creating sends every translation, then opens the details', (
      tester,
    ) async {
      final log = await openCategories(tester);
      await tester.tap(find.text('Create category').last);
      await tester.pumpAndSettle();
      await fill(tester, ['Pottery', 'گڵکاری', 'فخار', 'Clay']);
      await flip(tester, find.byType(Switch));
      await tapButton<FilledButton>(tester, 'Create category');
      final request = sent(log, 'POST').first;
      expect(request.url.path, '/api/admin/catalog/categories/');
      expect(body(request), {
        'name_en': 'Pottery',
        'name_ckb': 'گڵکاری',
        'name_ar': 'فخار',
        'description_en': 'Clay',
        'is_active': true,
      });
      expect(find.text('Subcategories'), findsOneWidget); // now on the details
    });

    testWidgets('activating without translations is stopped on the device', (
      tester,
    ) async {
      final log = await openCategories(tester);
      await tester.tap(find.text('Create category').last);
      await tester.pumpAndSettle();
      await fill(tester, ['Pottery']);
      await flip(tester, find.byType(Switch));
      await tapButton<FilledButton>(tester, 'Create category');
      expect(find.text('Required before activating.'), findsNWidgets(2));
      expect(sent(log, 'POST'), isEmpty);
    });

    testWidgets('the server\'s field errors appear under the fields', (
      tester,
    ) async {
      await openCategories(
        tester,
        server: (log) => catalogServer(
          log,
          onWrite: (r) => failure(
            'validation_error',
            400,
            codes: {
              'name_en': ['duplicate'],
            },
          ),
        ),
      );
      await tester.tap(find.text('Create category').last);
      await tester.pumpAndSettle();
      await fill(tester, ['Pottery']);
      await tapButton<FilledButton>(tester, 'Create category');
      expect(find.text('This name is already used.'), findsOneWidget);
      expect(find.text('A few details need attention.'), findsOneWidget);
    });

    testWidgets('a chosen picture is uploaded after the record is saved', (
      tester,
    ) async {
      final original = picker.pickImage;
      addTearDown(() => picker.pickImage = original);
      picker.pickImage = () async => (bytes: [137, 80, 78, 71], name: 'a.png');
      final log = await openCategories(tester);
      await tester.tap(find.text('Create category').last);
      await tester.pumpAndSettle();
      await fill(tester, ['Pottery']);
      await flip(tester, find.text('Choose image'));
      await tapButton<FilledButton>(tester, 'Create category');
      final methods = [for (final r in log) '${r.method} ${r.url.path}'];
      final post = methods.indexOf('POST /api/admin/catalog/categories/');
      final put = methods.indexOf('PUT /api/admin/catalog/categories/9/image/');
      expect(post, greaterThanOrEqualTo(0));
      expect(put, greaterThan(post));
    });

    testWidgets('an image the server refuses is explained', (tester) async {
      final original = picker.pickImage;
      addTearDown(() => picker.pickImage = original);
      picker.pickImage = () async => (bytes: [1], name: 'a.png');
      await openCategories(
        tester,
        server: (log) => catalogServer(
          log,
          onWrite: (r) => r.method == 'PUT'
              ? failure(
                  'validation_error',
                  400,
                  codes: {
                    'image': ['image_too_large'],
                  },
                )
              : null,
        ),
      );
      await tester.tap(find.text('Create category').last);
      await tester.pumpAndSettle();
      await fill(tester, ['Pottery']);
      await flip(tester, find.text('Choose image'));
      await tapButton<FilledButton>(tester, 'Create category');
      expect(find.text('The image is too large.'), findsOneWidget);
    });
  });

  group('details', () {
    Future<List<http.Request>> details(
      WidgetTester tester, {
      String language = 'en',
      Size size = const Size(390, 844),
    }) async {
      final log = await openCategories(tester, language: language, size: size);
      await open(tester, 'Homemade Food');
      return log;
    }

    testWidgets('lists subcategories with their states', (tester) async {
      await details(tester);
      expect(find.text('Cakes'), findsOneWidget);
      expect(find.text('Candles'), findsOneWidget);
      expect(find.text('Inactive'), findsOneWidget);
      expect(find.text('Visible to guests'), findsOneWidget);
    });

    testWidgets('hiding asks first and sends only the change', (tester) async {
      final log = await details(tester);
      await tapButton<OutlinedButton>(tester, 'Deactivate');
      expect(find.text('Hide from guests?'), findsOneWidget);
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(sent(log, 'PATCH'), isEmpty);
      await tapButton<OutlinedButton>(tester, 'Deactivate');
      await tapButton<FilledButton>(tester, 'Deactivate');
      final patch = sent(log, 'PATCH').single;
      expect(patch.url.path, '/api/admin/catalog/categories/1/');
      expect(body(patch), {'is_active': false});
    });

    testWidgets('archiving asks first', (tester) async {
      final log = await details(tester);
      await tapButton<OutlinedButton>(tester, 'Archive');
      expect(find.text('Archive this item?'), findsOneWidget);
      expect(sent(log, 'POST').where((r) => r.url.path.contains('archive')), isEmpty);
      await tapButton<FilledButton>(tester, 'Archive');
      expect(
        sent(log, 'POST').last.url.path,
        '/api/admin/catalog/categories/1/archive/',
      );
    });

    testWidgets('a subcategory is added under this category', (tester) async {
      final log = await details(tester);
      await tester.tap(find.text('Add subcategory'));
      await tester.pumpAndSettle();
      expect(find.text('Category: Homemade Food'), findsOneWidget);
      await fill(tester, ['Bowls', 'قاپ', 'أوعية']);
      await tapButton<FilledButton>(tester, 'Add subcategory');
      final post = sent(log, 'POST').last;
      expect(post.url.path, '/api/admin/catalog/categories/1/subcategories/');
      expect(body(post)['name_en'], 'Bowls');
    });

    testWidgets('subcategories reorder inside their category', (tester) async {
      final log = await details(tester);
      await flip(tester, find.byTooltip('Move down').first);
      final post = sent(log, 'POST').last;
      expect(
        post.url.path,
        '/api/admin/catalog/categories/1/subcategories/reorder/',
      );
      expect(body(post), {
        'ids': [12, 11],
      });
    });

    testWidgets('a subcategory can be switched off after confirming', (
      tester,
    ) async {
      final log = await details(tester);
      await flip(tester, find.widgetWithText(TextButton, 'Deactivate').first);
      expect(find.text('Guests will no longer see this subcategory.'), findsOneWidget);
      await tapButton<FilledButton>(tester, 'Deactivate');
      final patch = sent(log, 'PATCH').single;
      expect(patch.url.path, '/api/admin/catalog/subcategories/11/');
      expect(body(patch), {'is_active': false});
    });

    testWidgets('a clash with another administrator is explained', (
      tester,
    ) async {
      await openCategories(
        tester,
        server: (log) => catalogServer(
          log,
          onWrite: (r) => failure(
            'validation_error',
            400,
            codes: {
              'non_field_errors': ['already_archived'],
            },
          ),
        ),
      );
      await open(tester, 'Homemade Food');
      await tapButton<OutlinedButton>(tester, 'Archive');
      await tapButton<FilledButton>(tester, 'Archive');
      expect(
        find.text('Something changed in the meantime. Reload and try again.'),
        findsOneWidget,
      );
    });
  });

  group('languages and layout', () {
    for (final language in AppLanguage.values) {
      for (final size in const [Size(360, 740), Size(1280, 900)]) {
        testWidgets('${language.code} at ${size.width.toInt()}', (tester) async {
          await openCategories(tester, language: language.code, size: size);
          expect(tester.takeException(), isNull);
          final rtl = language != AppLanguage.en;
          expect(
            Directionality.of(tester.element(find.byType(Scaffold).first)),
            rtl ? TextDirection.rtl : TextDirection.ltr,
          );
          await open(tester, food['name_${language.code}']! as String);
          expect(tester.takeException(), isNull);
          await tester.tap(find.byType(FilledButton).first);
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull, reason: 'edit form');
          await tester.tap(find.byType(BackButton));
          await tester.pumpAndSettle();
          await tester.tap(find.byType(FilledButton).last);
          await tester.pumpAndSettle();
          expect(tester.takeException(), isNull, reason: 'subcategory form');
        });
      }
    }
  });

  group('guest category tiles', () {
    testWidgets('come from the public API in the chosen language', (
      tester,
    ) async {
      phone(tester);
      final log = <http.Request>[];
      final session = await fakeSession(
        (r) async {
          log.add(r);
          return guestServer(r);
        },
        language: 'ckb',
      );
      await pumpApp(tester, session);
      expect(log.single.url.queryParameters['lang'], 'ckb');
      expect(log.single.headers.containsKey('authorization'), isFalse);
      expect(find.text('Homemade Food'), findsOneWidget);
    });

    testWidgets('an unreachable server leaves the screen without tiles', (
      tester,
    ) async {
      phone(tester);
      final session = await fakeSession(
        (r) async => throw http.ClientException('down'),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Browse as guest');
      expect(tester.takeException(), isNull);
      expect(find.text('Categories'), findsNothing); // no dangling heading
      expect(find.text('Try again'), findsWidgets); // the market section offers a retry
    });
  });

  group('audit', () {
    testWidgets('catalog entries read well and have no account target', (
      tester,
    ) async {
      final entry = AuditEntry.fromJson({
        'id': 1,
        'action': 'subcategory_status_changed',
        'actor': {'id': 1, 'email': 'boss@example.com'},
        'target': null,
        'object_type': 'subcategory',
        'object_id': 11,
        'changes': {
          'slug': 'cakes',
          'is_active': [true, false],
        },
        'created_at': '2026-12-04T10:00:00+03:00',
      });
      await tester.pumpWidget(
        MaterialApp(
          locale: const Locale('en'),
          localizationsDelegates: appLocalizationsDelegates,
          supportedLocales: [for (final l in AppLanguage.values) l.locale],
          home: Scaffold(body: AuditTile(entry)),
        ),
      );
      expect(find.text('Subcategory · Visibility changed'), findsOneWidget);
      expect(find.textContaining('cakes'), findsOneWidget);
      expect(find.textContaining('Yes'), findsOneWidget);
    });
  });
}
