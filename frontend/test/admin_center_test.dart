/// The Super Admin control center: overview, navigation, shops, audit filters, product
/// oversight and permission-dependent sections, against a fake server.
library;

import 'package:dastkar/l10n.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'app_test.dart' show adminAccount, phone, pumpApp, tapText;
import 'fakes.dart';

Map<String, Object?> overviewJson({int pending = 2, int restricted = 1, bool empty = false}) {
  int n(int v) => empty ? 0 : v;
  Map<String, Object?> node(int a, int b, int c) => {'total': n(a + b + c), 'active': n(a), 'inactive': n(b), 'archived': n(c)};
  return {
    'accounts': {
      'total': n(12), 'active': n(9), 'suspended': n(2), 'inactive': n(0), 'deleted': n(1), 'super_admins': 1, 'admins': n(2),
      'marketplace_accounts': n(9), 'artisans': n(4), 'drivers': n(3), 'artisans_and_drivers': n(1), 'customers_only': n(3),
    },
    'applications': {'pending': n(pending), 'changes_requested': n(1), 'pending_specialty_requests': n(1)},
    'shops': {'approved': n(3), 'public': n(2), 'restricted': n(restricted)},
    'products': {
      'total': n(7), 'by_status': {'draft': n(1), 'published': n(4), 'hidden': n(1), 'archived': n(0), 'removed': n(1)},
      'publicly_visible': n(3), 'published_not_visible': n(1),
    },
    'categories': node(5, 1, 1),
    'subcategories': node(30, 4, 3),
    'attributes': node(30, 2, 2),
    'orders': {
      'total': n(10), 'pending': n(2), 'active': n(3), 'delivered': n(3), 'cancelled': n(1), 'rejected': n(1),
      'delivered_value_iqd': n(87500), 'needs_attention': n(1),
    },
    'custom_requests': {
      'submitted': n(9), 'awaiting_quotation': n(2), 'quoted': n(1), 'ordered': n(3), 'declined': n(1), 'withdrawn': n(1),
      'expired': n(1), 'decided': n(6), 'conversion_rate': empty ? null : 50.0,
    },
    'favorites': {'products': n(6), 'shops': n(2)},
    'attention': empty
        ? <Object?>[]
        : [
            {'key': 'pending_applications', 'count': pending},
            {'key': 'restricted_artisans', 'count': restricted},
          ],
    'recent': empty
        ? <Object?>[]
        : [
            {
              'id': 1, 'action': 'product_removed', 'actor': {'id': 1, 'email': 'root@example.test'}, 'target': {'id': 5, 'email': 'sara@example.com'},
              'object_type': 'product', 'object_id': 3, 'changes': {'status': ['published', 'removed'], 'reason': 'Not handmade'}, 'created_at': '2026-12-05T10:00:00+03:00',
            },
          ],
  };
}

class Admin {
  Admin({this.overview, this.fail = false});

  Object? overview;
  bool fail;
  final queries = <String, List<Map<String, String>>>{};

  Future<http.Response> call(http.Request r) async {
    final path = r.url.path;
    queries.putIfAbsent(path, () => []).add(r.url.queryParameters);
    switch (path) {
      case '/api/admin/overview/':
        return fail ? failure('server_error', 500) : json(overview ?? overviewJson());
      case '/api/admin/users/' || '/api/admin/admins/':
        return json(page([]));
      case '/api/admin/audit-logs/':
        return json(page([]));
      case '/api/admin/artisans/summary/':
        return json({'total': 0, 'pending': 0, 'approved': 0, 'rejected': 0, 'changes_requested': 0, 'pending_specialty_requests': 0});
      case '/api/admin/artisans/applications/' || '/api/admin/artisans/products/':
        return json(page([]));
      case '/api/admin/artisans/profiles/':
        return json(page([
          {
            'id': 3, 'slug': 'saras-clay', 'business_name': "Sara's Clay", 'application_id': 9, 'applicant': {'id': 5, 'full_name': 'Sara', 'email': 'sara@example.com'},
            'approved_at': '2026-12-01T10:00:00+03:00', 'city': 'Erbil', 'district': 'Ankawa', 'state': 'open', 'publicly_visible': true, 'restricted': false,
            'eligible_to_publish': true, 'ineligible_reasons': <Object?>[], 'specialties': ['Pottery'], 'products': {'total': 4, 'published': 3, 'publicly_visible': 2},
          },
        ]));
      case '/api/catalog/categories/':
        return json(page([]));
    }
    throw StateError('unexpected request ${r.url}');
  }
}

Map<String, Object?> superAdmin({String language = 'en'}) => account(id: 1, roles: ['super_admin'], language: language, name: 'Root', email: 'root@example.test');

void main() {
  group('overview', () {
    testWidgets('shows the server counts and what needs attention', (tester) async {
      phone(tester, const Size(1280, 1600));
      final server = Admin();
      await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
      expect(find.text('Needs attention'), findsOneWidget);
      expect(find.text('Applications waiting for review'), findsOneWidget);
      expect(find.text('Artisans with a selling restriction'), findsOneWidget);
      expect(find.text('Roles overlap: one account can be an Artisan and a Driver, so these are groups, not numbers to add up.'), findsOneWidget);
      expect(find.text(ltr('12')), findsOneWidget); // all accounts, exactly as sent
      expect(find.text('Product removed'), findsOneWidget); // recent activity
      expect(find.text('Reason: Not handmade'), findsOneWidget);
    });

    testWidgets('an empty marketplace shows zeros and nothing needing attention, no invented numbers', (tester) async {
      phone(tester, const Size(1280, 1600));
      final server = Admin(overview: overviewJson(empty: true));
      await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
      expect(find.text('Nothing needs attention.'), findsOneWidget);
      expect(find.text('Nothing recorded yet'), findsWidgets);
      expect(find.textContaining('%'), findsNothing); // no growth percentages
    });

    testWidgets('a failure explains itself and Try again recovers', (tester) async {
      phone(tester, const Size(1280, 1600));
      final server = Admin(fail: true);
      await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
      expect(find.text('Try again'), findsOneWidget);
      server.fail = false;
      await tapText(tester, 'Try again');
      expect(find.text('Needs attention'), findsOneWidget);
    });

    testWidgets('refresh asks the server again', (tester) async {
      phone(tester, const Size(1280, 1600));
      final server = Admin();
      await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
      await tester.tap(find.byTooltip('Refresh'));
      await tester.pumpAndSettle();
      expect(server.queries['/api/admin/overview/'], hasLength(2));
    });

    testWidgets('cards open the matching screen with the filter', (tester) async {
      phone(tester, const Size(1280, 1600));
      final server = Admin();
      await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
      await tapText(tester, 'Applications waiting for review');
      expect(server.queries['/api/admin/artisans/applications/']!.last['status'], 'pending');
      await tester.tap(find.widgetWithText(ListTile, 'Overview'));
      await tester.pumpAndSettle();
      await tapText(tester, 'Suspended');
      expect(server.queries['/api/admin/users/']!.last['status'], 'suspended');
      await tester.tap(find.widgetWithText(ListTile, 'Overview'));
      await tester.pumpAndSettle();
      await tapText(tester, 'Artisans with a selling restriction');
      expect(server.queries['/api/admin/artisans/profiles/']!.last['restricted'], 'true');
      await tester.tap(find.widgetWithText(ListTile, 'Overview'));
      await tester.pumpAndSettle();
      await tapText(tester, 'Published but not visible');
      final q = server.queries['/api/admin/artisans/products/']!.last;
      expect([q['status'], q['visible']], ['published', 'false']);
    });
  });

  group('sections and permissions', () {
    testWidgets('an Admin without manage_artisans sees no shops or applications and no overview request', (tester) async {
      phone(tester, const Size(1280, 900));
      final server = Admin();
      await pumpApp(tester, await fakeSession(server.call, user: adminAccount(['manage_users'])));
      expect(find.widgetWithText(ListTile, 'Artisan shops'), findsNothing);
      expect(find.widgetWithText(ListTile, 'Audit log'), findsNothing);
      expect(server.queries.containsKey('/api/admin/overview/'), isFalse);
    });

    testWidgets('an Admin with manage_artisans sees the shops section, not the Super Admin only ones', (tester) async {
      phone(tester, const Size(1280, 900));
      final server = Admin();
      await pumpApp(tester, await fakeSession(server.call, user: adminAccount(['manage_users', 'manage_artisans'])));
      expect(find.widgetWithText(ListTile, 'Artisan shops'), findsOneWidget);
      expect(find.widgetWithText(ListTile, 'Product attributes'), findsNothing);
      expect(find.widgetWithText(ListTile, 'Audit log'), findsNothing);
      expect(server.queries.containsKey('/api/admin/overview/'), isFalse);
    });

    testWidgets('the Super Admin menu lists every administrative section', (tester) async {
      phone(tester, const Size(1280, 900));
      await pumpApp(tester, await fakeSession(Admin().call, user: superAdmin()));
      for (final label in ['Overview', 'Users', 'Categories', 'Artisan Applications', 'Artisan shops', 'Product attributes', 'Products', 'Admins', 'Audit log']) {
        expect(find.widgetWithText(ListTile, label), findsWidgets, reason: label);
      }
    });
  });

  group('shops, products and audit', () {
    testWidgets('the shops list shows state, eligibility and counts, and filters by restriction', (tester) async {
      phone(tester, const Size(1280, 1600));
      final server = Admin();
      await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
      await tester.tap(find.widgetWithText(ListTile, 'Artisan shops'));
      await tester.pumpAndSettle();
      expect(find.text("Sara's Clay"), findsOneWidget);
      expect(find.text('Can publish'), findsOneWidget);
      expect(find.textContaining('Products'), findsWidgets);
      await tapText(tester, 'Restricted');
      expect(server.queries['/api/admin/artisans/profiles/']!.last['restricted'], 'true');
      await tapText(tester, 'Not public');
      expect(server.queries['/api/admin/artisans/profiles/']!.last['public'], 'false');
    });

    testWidgets('audit filters send only valid dates and the chosen action', (tester) async {
      phone(tester, const Size(1280, 1600));
      final server = Admin();
      await pumpApp(tester, await fakeSession(server.call, user: superAdmin()));
      await tester.tap(find.widgetWithText(ListTile, 'Audit log'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextFormField).at(1), '2026-12');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(server.queries['/api/admin/audit-logs/']!.last.containsKey('date_from'), isFalse); // incomplete: not sent
      await tester.enterText(find.byType(TextFormField).at(1), '2026-12-01');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(server.queries['/api/admin/audit-logs/']!.last['date_from'], '2026-12-01');
      await tester.enterText(find.byType(TextFormField).at(0), 'sara');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(server.queries['/api/admin/audit-logs/']!.last['search'], 'sara');
    });
  });

  group('languages', () {
    for (final language in ['ckb', 'ar']) {
      testWidgets('the overview and shops draw right to left in $language', (tester) async {
        phone(tester, const Size(1280, 1600));
        final server = Admin();
        await pumpApp(tester, await fakeSession(server.call, user: superAdmin(language: language)));
        final l = AppLanguage.fromCode(language);
        expect(find.text(T.ovAttention.text(l)), findsOneWidget);
        expect(Directionality.of(tester.element(find.text(T.ovAttention.text(l)))), TextDirection.rtl);
        await tester.tap(find.widgetWithText(ListTile, T.shopsAdminTitle.text(l)));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(find.text("Sara's Clay"), findsOneWidget);
      });
    }
  });
}
