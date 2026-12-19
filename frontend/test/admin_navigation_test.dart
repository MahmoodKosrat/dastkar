/// The staff navigation and dashboard: the grouped menu and bottom bar on a phone, what each
/// account is offered, and no overflow on a small screen with large text in all three languages.
library;

import 'package:dastkar/l10n.dart';
import 'package:dastkar/screens/shell.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'admin_center_test.dart' show Admin, superAdmin;
import 'app_test.dart'
    show
        adminAccount,
        menu,
        openSection,
        openStaffMenu,
        phone,
        pumpApp,
        tapText;
import 'fakes.dart';

/// Screens the small fake does not know show their own error state instead of failing.
Handler _server(Admin admin) => (http.Request r) async {
  try {
    return await admin.call(r);
  } on StateError {
    return failure('not_found', 404);
  }
};

List<String> _bar(WidgetTester tester) => [
  for (final d
      in tester.widget<NavigationBar>(find.byType(NavigationBar)).destinations)
    (d as NavigationDestination).label,
];

int _lit(WidgetTester tester) =>
    tester.widget<NavigationBar>(find.byType(NavigationBar)).selectedIndex;

String _title(WidgetTester tester) =>
    (tester.widget<AppBar>(find.byType(AppBar).first).title! as Text).data!;

const _sections = [
  T.overview,
  T.users,
  T.admins,
  T.manageApplications,
  T.shopsAdminTitle,
  T.categories,
  T.attrTitle,
  T.adminProducts,
  T.adminOrders,
  T.csTitle,
  T.modReports,
  T.modReviews,
  T.auditLog,
  T.profile,
];

const _headings = [
  T.dashboard,
  T.navUsers,
  T.navArtisans,
  T.navMarketplace,
  T.navTransactions,
  T.navModeration,
  T.navSecurity,
  T.navAccount,
];

void main() {
  testWidgets('a Super Admin reaches every section from three tabs and Menu', (
    tester,
  ) async {
    phone(tester);
    final session = await fakeSession(_server(Admin()), user: superAdmin());
    await pumpApp(tester, session);
    expect(_bar(tester), ['Overview', 'Users', 'Orders', 'Menu']);
    expect(sectionsFor(session.user!), hasLength(_sections.length));

    await openStaffMenu(tester);
    for (final heading in _headings) {
      expect(
        find.descendant(
          of: find.byType(Drawer),
          matching: find.text(heading.en),
        ),
        findsOneWidget,
        reason: heading.name,
      );
    }
    tester.state<ScaffoldState>(find.byType(Scaffold).first).closeDrawer();
    await tester.pumpAndSettle();

    for (final section in _sections) {
      await openSection(tester, section.en);
      expect(find.byType(Drawer), findsNothing, reason: 'the menu closes');
      expect(_title(tester), section.en);
      final tab = _bar(tester).indexOf(section.en);
      expect(_lit(tester), tab < 0 ? 3 : tab, reason: section.name);
      expect(tester.takeException(), isNull, reason: section.name);
    }
  });

  for (final language in AppLanguage.values) {
    testWidgets('${language.code}: searches say what they match', (
      tester,
    ) async {
      phone(tester);
      await pumpApp(
        tester,
        await fakeSession(
          _server(Admin()),
          user: superAdmin(language: language.code),
        ),
      );
      for (final (section, hint) in [
        (T.categories, T.categorySearchHint),
        (T.adminProducts, T.adminProductSearchHint),
      ]) {
        await openSection(tester, section.text(language));
        expect(find.text(hint.text(language)), findsOneWidget);
        expect(find.text(T.searchHint.text(language)), findsNothing);
      }
    });
  }

  testWidgets('a dashboard shortcut opens its screen', (tester) async {
    phone(tester);
    final admin = Admin();
    await pumpApp(
      tester,
      await fakeSession(_server(admin), user: superAdmin()),
    );
    await tapText(tester, T.manageApplications.en);
    expect(_title(tester), T.manageApplications.en);
    expect(
      admin.queries['/api/admin/artisans/applications/']!.last['status'],
      'pending',
    );
  });

  for (final (permissions, tabs, offered, headings) in [
    (
      ['manage_users'],
      ['Overview', 'Users', 'Profile', 'Menu'],
      [T.overview, T.users, T.profile],
      [T.dashboard, T.navUsers, T.navAccount],
    ),
    (
      ['manage_users', 'manage_artisans'],
      ['Overview', 'Users', 'Artisan Applications', 'Menu'],
      [T.overview, T.users, T.manageApplications, T.shopsAdminTitle, T.profile],
      [T.dashboard, T.navUsers, T.navArtisans, T.navAccount],
    ),
    (
      ['manage_categories'],
      ['Overview', 'Users', 'Categories', 'Menu'],
      [T.overview, T.users, T.categories, T.profile],
      [T.dashboard, T.navUsers, T.navMarketplace, T.navAccount],
    ),
  ]) {
    testWidgets('an Admin with $permissions is offered only that', (
      tester,
    ) async {
      phone(tester);
      await pumpApp(
        tester,
        await fakeSession(_server(Admin()), user: adminAccount(permissions)),
      );
      expect(_bar(tester), tabs);
      await openStaffMenu(tester);
      for (final section in _sections) {
        expect(
          menu(tester, section.en),
          offered.contains(section) ? findsOneWidget : findsNothing,
          reason: section.name,
        );
      }
      for (final heading in _headings) {
        expect(
          find.descendant(
            of: find.byType(Drawer),
            matching: find.text(heading.en),
          ),
          headings.contains(heading) ? findsOneWidget : findsNothing,
          reason: heading.name,
        );
      }
    });
  }

  testWidgets('a Customer keeps the plain bottom bar and has no menu', (
    tester,
  ) async {
    phone(tester);
    await pumpApp(tester, await fakeSession(_server(Admin()), user: account()));
    expect(_bar(tester), ['Home', 'Profile']);
    expect(tester.widget<Scaffold>(find.byType(Scaffold).first).drawer, isNull);
  });

  for (final language in AppLanguage.values) {
    testWidgets(
      '${language.code}: a 320 wide phone with double text size does not overflow',
      (tester) async {
        phone(tester, const Size(320, 568));
        tester.platformDispatcher.textScaleFactorTestValue = 2.0;
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        await pumpApp(
          tester,
          await fakeSession(
            _server(Admin()),
            user: superAdmin(language: language.code),
          ),
        );
        // Overflow is reported when a part is painted, so every screen is scrolled through.
        Future<void> through(String reason) async {
          for (var i = 0; i < 24; i++) {
            expect(tester.takeException(), isNull, reason: reason);
            await tester.drag(
              find.byType(SingleChildScrollView).hitTestable().first,
              const Offset(0, -350),
              warnIfMissed: false,
            );
            await tester.pumpAndSettle();
          }
          expect(tester.takeException(), isNull, reason: reason);
        }

        await through('overview');
        await openStaffMenu(tester);
        expect(tester.takeException(), isNull, reason: 'menu');
        tester.state<ScaffoldState>(find.byType(Scaffold).first).closeDrawer();
        await tester.pumpAndSettle();
        for (final section in _sections) {
          await openSection(tester, section.text(language));
          expect(tester.takeException(), isNull, reason: section.name);
        }
      },
    );
  }
}
