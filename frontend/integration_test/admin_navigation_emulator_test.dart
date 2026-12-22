/// The staff interface on a device or emulator, against a disposable server: every Super Admin
/// destination is opened from the navigation and photographed, then an Admin with two permissions
/// sees only what those allow. It changes nothing but the two accounts' language.
///
/// Needs a disposable server with the Super Admin `root@example.test` and an Admin
/// `admin@example.test` holding `manage_users` and `manage_artisans`, both with `DEMO_PASSWORD`.
/// `--dart-define=LANG_CODE=en|ckb|ar` picks the language; `SHOT <name>` lines mark screens.
library;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'messaging_emulator_test.dart' show language, shot, tr;
import 'orders_emulator_test.dart' show settle;

const _password = String.fromEnvironment('DEMO_PASSWORD');

/// Every Super Admin destination, in the order of the navigation.
const _superAdmin = [
  (T.overview, 'overview'),
  (T.users, 'users'),
  (T.admins, 'admins'),
  (T.manageApplications, 'applications'),
  (T.shopsAdminTitle, 'shops'),
  (T.categories, 'categories'),
  (T.attrTitle, 'attributes'),
  (T.adminProducts, 'products'),
  (T.adminOrders, 'orders'),
  (T.csTitle, 'custom'),
  (T.auditLog, 'audit'),
  (T.profile, 'profile'),
];

/// Waits out requests; a screen with a spinner never "settles".
Future<void> _wait(WidgetTester tester) async {
  for (var i = 0; i < 4; i++) {
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 300)),
    );
    await tester.pump(const Duration(milliseconds: 300));
  }
}

/// The entry in the bottom bar when it is there, otherwise in the menu.
Future<void> _go(WidgetTester tester, String label) async {
  var found = find.descendant(
    of: find.byType(NavigationBar),
    matching: find.text(label),
  );
  if (found.evaluate().isEmpty) {
    await tester.tap(find.byIcon(Icons.menu).first);
    await _wait(tester);
    found = find.widgetWithText(ListTile, label);
    await tester.scrollUntilVisible(
      found,
      120,
      scrollable: find
          .descendant(
            of: find.byType(Drawer),
            matching: find.byType(Scrollable),
          )
          .first,
    );
  }
  await tester.tap(found.last);
  await _wait(tester);
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('the staff interface', (tester) async {
    final store = SecureStore();
    final session = Session(ApiClient(store: store), store);
    await session.start();

    Future<void> signIn(String email) async {
      if (session.user != null) await session.logout();
      await tester.pump(const Duration(seconds: 1));
      await session.login(email, _password);
      await session.setLanguage(language);
      await _wait(tester);
    }

    await tester.pumpWidget(DastkarApp(session: session));
    await signIn('root@example.test');
    for (final (label, name) in _superAdmin) {
      await _go(tester, tr(label));
      expect(tester.takeException(), isNull, reason: name);
      await shot(tester, 'super-$name');
    }

    // The lower half of the overview, and the open menu where there is one.
    await _go(tester, tr(T.overview));
    await tester.drag(
      find.byType(SingleChildScrollView).first,
      const Offset(0, -700),
    );
    await _wait(tester);
    await shot(tester, 'super-overview-more');
    if (find.byIcon(Icons.menu).evaluate().isNotEmpty) {
      await tester.tap(find.byIcon(Icons.menu).first);
      await _wait(tester);
      await shot(tester, 'super-menu');
      tester.state<ScaffoldState>(find.byType(Scaffold).first).closeDrawer();
      await settle(tester);
    }

    // An Admin with two permissions: nothing of the Super Admin's, and no categories.
    await signIn('admin@example.test');
    await shot(tester, 'admin-dashboard');
    final hidden = [
      T.categories,
      T.attrTitle,
      T.adminProducts,
      T.adminOrders,
      T.csTitle,
      T.admins,
      T.auditLog,
    ];
    if (find.byIcon(Icons.menu).evaluate().isNotEmpty) {
      await tester.tap(find.byIcon(Icons.menu).first);
      await _wait(tester);
      await shot(tester, 'admin-menu');
    }
    for (final label in hidden) {
      expect(
        find.widgetWithText(ListTile, tr(label)),
        findsNothing,
        reason: label.name,
      );
      expect(
        find.descendant(
          of: find.byType(NavigationBar),
          matching: find.text(tr(label)),
        ),
        findsNothing,
        reason: label.name,
      );
    }
    final scaffold = tester.state<ScaffoldState>(find.byType(Scaffold).first);
    if (scaffold.isDrawerOpen) scaffold.closeDrawer();
    await settle(tester);
    for (final label in [
      T.users,
      T.manageApplications,
      T.shopsAdminTitle,
      T.profile,
    ]) {
      await _go(tester, tr(label));
      expect(tester.takeException(), isNull, reason: label.name);
    }
    await session.logout();
    await tester.pumpWidget(const SizedBox());
  }, timeout: const Timeout(Duration(minutes: 10)));
}
