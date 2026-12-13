import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'fakes.dart';

void phone(WidgetTester tester, [Size size = const Size(390, 844)]) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

Future<void> tapText(WidgetTester tester, String text) async {
  final finder = find.text(text).last;
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

/// A navigation entry: in the open staff menu, else in the bottom bar or the side menu.
Finder menu(WidgetTester tester, String label) {
  if (find.byType(Drawer).evaluate().isNotEmpty) {
    return find.descendant(
      of: find.byType(Drawer),
      matching: find.widgetWithText(ListTile, label),
    );
  }
  final bar = find.byType(NavigationBar);
  return bar.evaluate().isEmpty
      ? find.widgetWithText(ListTile, label)
      : find.descendant(of: bar, matching: find.text(label));
}

/// Opens the staff menu where there is one; other accounts have only the bar.
Future<void> openStaffMenu(WidgetTester tester) async {
  final button = find.descendant(
    of: find.byType(NavigationBar),
    matching: find.byIcon(Icons.menu),
  );
  if (find.byType(Drawer).evaluate().isEmpty && button.evaluate().isNotEmpty) {
    await tester.tap(button);
    await tester.pumpAndSettle();
  }
}

/// Goes to a section, through the staff menu when the bottom bar does not hold it.
Future<void> openSection(WidgetTester tester, String label) async {
  if (menu(tester, label).evaluate().isEmpty) await openStaffMenu(tester);
  await tester.ensureVisible(menu(tester, label)); // a long menu scrolls
  await tester.pumpAndSettle();
  await tester.tap(menu(tester, label));
  await tester.pumpAndSettle();
}

Future<void> pumpApp(WidgetTester tester, Session session) async {
  await tester.pumpWidget(DastkarApp(session: session));
  await tester.pumpAndSettle();
}

/// Answers the admin screens with a list of [users].
Handler adminServer(
  List<Map<String, Object?>> users, {
  List<http.Request>? log,
}) => (request) async {
  log?.add(request);
  final path = request.url.path;
  if (path == '/api/admin/users/') return json(page(users));
  if (path == '/api/admin/admins/' || path == '/api/admin/audit-logs/') {
    return json(page([]));
  }
  final id = RegExp(r'/api/admin/users/(\d+)/').firstMatch(path)?.group(1);
  if (id != null) {
    if (request.method == 'DELETE') return http.Response('', 204);
    return json(users.firstWhere((u) => '${u['id']}' == id));
  }
  return failure('not_found', 404);
};

final account7 = account(id: 7, name: 'Omer Hassan', email: 'omer@example.com');

Map<String, Object?> adminAccount([
  List<String> permissions = const [
    'manage_users',
    'manage_artisans',
    'manage_drivers',
  ],
]) => account(
  id: 2,
  roles: ['admin'],
  permissions: permissions,
  name: 'Mod',
  email: 'mod@example.com',
);

void main() {
  group('roles and navigation', () {
    for (final (name, roles, shown, hidden) in [
      ('customer', ['customer'], ['Home', 'Profile'], ['Artisan Studio', 'Users']),
      (
        'artisan',
        ['customer', 'artisan'],
        ['Home', 'Artisan Studio'],
        ['Deliveries', 'Users'],
      ),
      (
        'driver',
        ['customer', 'driver'],
        ['Home', 'Deliveries'],
        ['Artisan Studio', 'Users'],
      ),
      ('admin', ['admin'], ['Overview', 'Users'], ['Home', 'Audit log']),
      (
        'super admin',
        ['super_admin'],
        ['Users', 'Admins', 'Audit log'],
        ['Home', 'Artisan Studio'],
      ),
    ]) {
      testWidgets('$name sees its own navigation', (tester) async {
        phone(tester);
        final session = await fakeSession(
          adminServer([account7]),
          user: account(roles: roles),
        );
        await pumpApp(tester, session);
        await openStaffMenu(tester);
        for (final label in shown) {
          await openStaffMenu(tester);
          expect(menu(tester, label), findsOneWidget, reason: label);
        }
        for (final label in hidden) {
          await openStaffMenu(tester);
          expect(menu(tester, label), findsNothing, reason: label);
        }
      });
    }

    testWidgets('a wide window uses the side menu', (tester) async {
      phone(tester, const Size(1280, 900));
      final session = await fakeSession(
        adminServer([account7]),
        user: adminAccount(),
      );
      await pumpApp(tester, session);
      expect(find.byType(NavigationBar), findsNothing);
      await tester.tap(find.widgetWithText(ListTile, 'Users'));
      await tester.pumpAndSettle();
      expect(find.byType(DataTable), findsOneWidget);
    });

    testWidgets('losing the session removes open admin screens', (
      tester,
    ) async {
      phone(tester);
      var revoked = false;
      final session = await fakeSession((request) async {
        if (revoked) return failure('password_changed', 401);
        return adminServer([account7])(request);
      }, user: adminAccount());
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      await tapText(tester, 'Omer Hassan');
      expect(find.text('User details'), findsOneWidget);

      revoked = true;
      await tapText(tester, 'Suspend');
      await tapText(tester, 'Suspend');

      expect(find.text('User details'), findsNothing);
      expect(
        find.text('For your safety, please sign in again.'),
        findsOneWidget,
      );
      expect(find.text('Browse as guest'), findsOneWidget);
    });
  });

  group('entry screens', () {
    testWidgets('a guest sees only what exists', (tester) async {
      phone(tester);
      final session = await fakeSession(guestServer);
      await pumpApp(tester, session);
      await tapText(tester, 'Browse as guest');
      expect(find.text('The marketplace is getting ready'), findsOneWidget); // no products or shops yet
      // The tiles are whatever the server says guests may see.
      expect(find.text('Homemade Food'), findsOneWidget);
      expect(find.text('Art'), findsOneWidget);
    });

    testWidgets('sign in opens the role home', (tester) async {
      phone(tester);
      final session = await fakeSession(
        (r) async => json({
          'user': account(roles: ['customer', 'driver']),
          'access': 'a',
          'refresh': 'r',
        }),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Sign in');
      await tester.enterText(find.byType(TextFormField).at(0), 's@example.com');
      await tester.enterText(find.byType(TextFormField).at(1), 'a password');
      await tapText(tester, 'Sign in');
      expect(find.text('Deliveries'), findsOneWidget);
    });

    for (final language in AppLanguage.values) {
      testWidgets('wrong password message in ${language.code}', (tester) async {
        phone(tester);
        final session = await fakeSession(
          (r) async => failure('invalid_credentials', 401),
          language: language.code,
        );
        await pumpApp(tester, session);
        await tapText(tester, T.signIn.text(language));
        await tester.enterText(
          find.byType(TextFormField).at(0),
          's@example.com',
        );
        await tester.enterText(find.byType(TextFormField).at(1), 'wrong');
        await tapText(tester, T.signIn.text(language));
        expect(find.text(T.badLogin.text(language)), findsOneWidget);
        expect(find.textContaining('server text'), findsNothing);
        expect(
          Directionality.of(tester.element(find.byType(Form))),
          language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl,
        );
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('throttling disables the button and counts down', (
      tester,
    ) async {
      phone(tester);
      final session = await fakeSession(
        (r) async => json(
          {
            'error': {'code': 'throttled', 'message': 'x'},
          },
          429,
          {'retry-after': '3'},
        ),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Sign in');
      await tester.enterText(find.byType(TextFormField).at(0), 's@example.com');
      await tester.enterText(find.byType(TextFormField).at(1), 'pw');
      await tester.ensureVisible(find.byType(FilledButton));
      await tester.tap(find.byType(FilledButton));
      await tester.pump();
      await tester.pump();
      expect(find.textContaining('Please wait'), findsOneWidget);
      expect(
        tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNull,
      );
      await tester.pump(const Duration(seconds: 4));
      expect(
        tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNotNull,
      );
    });

    testWidgets('registration checks fields, then shows server codes', (
      tester,
    ) async {
      phone(tester);
      var requests = 0;
      final session = await fakeSession((r) async {
        // The welcome screen's public category tiles are not form requests.
        if (r.url.path.startsWith('/api/catalog/')) return json({'results': []});
        requests++;
        return failure(
          'validation_error',
          400,
          codes: {
            'email': ['unique'],
            'password': ['password_too_common'],
          },
        );
      });
      await pumpApp(tester, session);
      await tapText(tester, 'Create account');
      await tapText(tester, 'Customer'); // the account type
      final submit = find.widgetWithText(FilledButton, 'Create account');
      await tester.ensureVisible(submit);
      await tester.tap(submit);
      await tester.pumpAndSettle();
      expect(find.text('This is required.'), findsWidgets);
      expect(requests, 0);

      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'Sara');
      await tester.enterText(fields.at(1), 'sara@example.com');
      await tester.enterText(fields.at(2), '٠٧٥٠١٢٣٤٥٦٧');
      await tester.enterText(fields.at(3), 'password123');
      expect(find.text('07501234567'), findsOneWidget);
      await tester.ensureVisible(submit);
      await tester.tap(submit);
      await tester.pumpAndSettle();

      expect(requests, 1);
      expect(find.text('This email already has an account.'), findsOneWidget);
      expect(find.text('This password is too easy to guess.'), findsOneWidget);
    });
  });

  group('profile', () {
    testWidgets('logout asks first', (tester) async {
      phone(tester);
      final session = await fakeSession(
        (r) async => http.Response('', 204),
        user: account(),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Profile');
      await tapText(tester, 'Log out');
      await tapText(tester, 'Stay signed in');
      expect(session.status, SessionStatus.signedIn);
      await tapText(tester, 'Log out');
      await tapText(tester, 'Log out');
      expect(session.status, SessionStatus.signedOut);
      expect(find.text('Browse as guest'), findsOneWidget);
    });

    testWidgets('choosing Kurdish saves it and flips the layout', (
      tester,
    ) async {
      phone(tester);
      final sent = <String>[];
      final session = await fakeSession((r) async {
        if (r.url.path == '/api/products/' || r.url.path == '/api/shops/') return json(page([]));
        if (r.url.path.startsWith('/api/catalog/') ||
            r.url.path.startsWith('/api/artisans/') ||
            r.url.path.startsWith('/api/messages/') ||
            r.url.path.startsWith('/api/notifications/')) {
          return json({'results': []});
        }
        sent.add('${r.method} ${r.body}');
        return json(account(language: 'ckb'));
      }, user: account());
      await pumpApp(tester, session);
      await tapText(tester, 'Profile');
      await tapText(tester, 'کوردی');
      expect(sent, ['PATCH {"preferred_language":"ckb"}']);
      expect(find.text(T.languageSaved.ckb), findsOneWidget);
      expect(
        Directionality.of(tester.element(find.byType(NavigationBar))),
        TextDirection.rtl,
      );
      expect(tester.takeException(), isNull);
    });
  });

  group('user management', () {
    testWidgets('delete asks first and can be cancelled', (tester) async {
      phone(tester);
      final log = <http.Request>[];
      final session = await fakeSession(
        adminServer([account7], log: log),
        user: adminAccount(),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      await tapText(tester, 'Omer Hassan');
      await tapText(tester, 'Delete account');
      expect(find.text('Delete this account?'), findsOneWidget);
      await tapText(tester, 'Keep account');
      expect(log.where((r) => r.method == 'DELETE'), isEmpty);

      await tapText(tester, 'Delete account');
      await tapText(tester, 'Delete account');
      expect(log.where((r) => r.method == 'DELETE'), hasLength(1));
      expect(find.text('The account was deleted.'), findsOneWidget);
    });

    testWidgets('search and filters are sent to the server', (tester) async {
      phone(tester);
      final log = <http.Request>[];
      final session = await fakeSession(
        adminServer([account7], log: log),
        user: adminAccount(),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      await tester.enterText(find.byType(TextFormField), 'omer');
      await tester.pump(const Duration(milliseconds: 500));
      await tester.pumpAndSettle();
      expect(log.last.url.queryParameters, {'search': 'omer'});
      await tapText(tester, 'All except deleted');
      await tapText(tester, 'Suspended');
      expect(log.last.url.queryParameters, {
        'search': 'omer',
        'status': 'suspended',
      });
    });

    testWidgets('editing sends only changed fields', (tester) async {
      phone(tester);
      final log = <http.Request>[];
      final session = await fakeSession(
        adminServer([account7], log: log),
        user: adminAccount(),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      await tapText(tester, 'Omer Hassan');
      await tapText(tester, 'Edit');
      await tester.enterText(find.byType(TextFormField).at(0), 'Omer H');
      await tapText(tester, 'Save changes');
      final patch = log.singleWhere((r) => r.method == 'PATCH');
      expect(jsonDecode(patch.body), {'full_name': 'Omer H'});
    });

    testWidgets('missing permissions disable the controls', (tester) async {
      phone(tester);
      final session = await fakeSession(
        adminServer([account7]),
        user: adminAccount(['manage_artisans']),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      expect(
        tester.widget<FilledButton>(find.byType(FilledButton)).onPressed,
        isNull,
      );
      await tapText(tester, 'Omer Hassan');
      final delete = find.ancestor(
        of: find.text('Delete account'),
        matching: find.bySubtype<OutlinedButton>(),
      );
      expect(tester.widget<OutlinedButton>(delete).onPressed, isNull);
      await tapText(tester, 'Manage roles');
      final boxes = tester
          .widgetList<CheckboxListTile>(find.byType(CheckboxListTile))
          .toList();
      expect(boxes[1].onChanged, isNotNull, reason: 'artisan');
      expect(boxes[2].onChanged, isNull, reason: 'driver');
      expect(find.text('Make admin'), findsNothing);
    });

    testWidgets('the Super Admin account offers no actions', (tester) async {
      phone(tester);
      final root = account(id: 1, roles: ['super_admin'], name: 'Root');
      final session = await fakeSession(adminServer([root]), user: root);
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      await tapText(tester, 'Root');
      expect(find.textContaining('Only one exists'), findsOneWidget);
      expect(find.text('Delete account'), findsNothing);
      expect(find.text('Manage roles'), findsNothing);
    });

    testWidgets('an empty search offers to clear filters', (tester) async {
      phone(tester);
      final session = await fakeSession(adminServer([]), user: adminAccount());
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      expect(find.text('No users found'), findsOneWidget);
      expect(find.text('Clear filters'), findsOneWidget);
    });

    testWidgets('a refused list explains the missing permission', (
      tester,
    ) async {
      phone(tester);
      final session = await fakeSession(
        (r) async => failure('permission_denied', 403),
        user: adminAccount(),
      );
      await pumpApp(tester, session);
      await tapText(tester, 'Users');
      expect(find.text('You don’t have permission'), findsOneWidget);
    });
  });

  group('layout', () {
    // Every main screen, in every language, narrow and wide, without overflow.
    for (final language in AppLanguage.values) {
      for (final size in const [Size(360, 740), Size(1280, 900)]) {
        testWidgets('${language.code} at ${size.width.toInt()}', (
          tester,
        ) async {
          phone(tester, size);
          for (final user in [
            account(language: language.code),
            account(
              language: language.code,
              roles: ['customer', 'artisan', 'driver'],
            ),
            adminAccount()..['preferred_language'] = language.code,
            account(language: language.code, roles: ['super_admin'], id: 1),
          ]) {
            final session = await fakeSession(
              adminServer([account7]),
              user: user,
            );
            await tester.pumpWidget(const SizedBox());
            await pumpApp(tester, session);
            expect(tester.takeException(), isNull);
            final roles = (user['roles']! as List).cast<String>();
            final labels = [
              if (roles.contains('artisan')) T.artisanStudio,
              if (roles.contains('driver')) T.deliveries,
              if (roles.contains('admin') || roles.contains('super_admin'))
                T.users,
              if (roles.contains('super_admin')) ...[T.admins, T.auditLog],
              T.profile,
            ];
            for (final label in labels) {
              await openSection(tester, label.text(language));
              await tester.pumpAndSettle();
              expect(tester.takeException(), isNull, reason: '$roles $label');
            }
            if (roles.contains('super_admin')) {
              await openSection(tester, T.users.text(language));
              await tester.pumpAndSettle();
              await tapText(
                tester,
                size.width > 900 ? T.view.text(language) : 'Omer Hassan',
              );
              expect(find.text(T.userDetails.text(language)), findsOneWidget);
              await tapText(tester, T.manageRoles.text(language));
              expect(tester.takeException(), isNull, reason: 'roles');
              await tester.tap(find.byType(BackButton));
              await tester.pumpAndSettle();
              await tapText(tester, T.edit.text(language));
              expect(tester.takeException(), isNull, reason: 'edit');
            }
          }
          for (final screen in [T.createAccount, T.signIn, T.browseGuest]) {
            final session = await fakeSession(
              guestServer,
              language: language.code,
            );
            await tester.pumpWidget(const SizedBox());
            await pumpApp(tester, session);
            await tapText(tester, screen.text(language));
            expect(tester.takeException(), isNull, reason: screen.name);
          }
        });
      }
    }

    test('every text has all three languages', () {
      for (final key in T.values) {
        for (final language in AppLanguage.values) {
          expect(key.text(language).trim(), isNotEmpty, reason: key.name);
        }
        expect(
          RegExp('[٠-٩۰-۹]').hasMatch('${key.ckb}${key.ar}'),
          isFalse,
          reason: '${key.name} must use Western digits',
        );
      }
    });

    test('digits are converted to Western ones', () {
      expect(WesternDigits.convert('٠٧٥٠۱۲۳'), '0750123');
    });
  });
}
