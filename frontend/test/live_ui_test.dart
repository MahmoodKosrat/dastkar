/// The real screens against a real server: only the token storage is faked.
///
/// Skipped unless a Super Admin of a *disposable* database is supplied, with the
/// same `--dart-define` values as `live_api_test.dart`. It creates accounts, and the server must have email on.
library;

import 'dart:io';

import 'package:dastkar/api.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'fakes.dart';

const _email = String.fromEnvironment('LIVE_EMAIL');
const _password = String.fromEnvironment('LIVE_PASSWORD');

/// Waits for real network answers until [finder] appears.
Future<void> until(WidgetTester tester, Finder finder) async {
  for (var i = 0; i < 200; i++) {
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 50)),
    );
    await tester.pump(const Duration(milliseconds: 300));
    if (finder.evaluate().isNotEmpty) return;
  }
  fail('Did not appear: $finder');
}

Future<void> tap(WidgetTester tester, Finder finder) async {
  await until(tester, finder);
  await tester.ensureVisible(finder.last);
  await tester.pump(const Duration(milliseconds: 500));
  await tester.tap(finder.last);
  await tester.pump(const Duration(milliseconds: 500));
}

Finder button<B extends Widget>(String label) => find.widgetWithText(B, label);

Finder menu(String label) =>
    find.descendant(of: find.byType(NavigationBar), matching: find.text(label));

Future<void> fill(WidgetTester tester, List<String> values) async {
  await until(tester, find.byType(TextFormField));
  for (var i = 0; i < values.length; i++) {
    await tester.enterText(find.byType(TextFormField).at(i), values[i]);
  }
}

Future<void> signIn(WidgetTester tester, String email) async {
  await tap(tester, find.text('Sign in'));
  await until(tester, find.text('Welcome back'));
  await fill(tester, [email, _password]);
  await tap(tester, button<FilledButton>('Sign in'));
}

Future<void> logOut(WidgetTester tester) async {
  if (menu('Profile').evaluate().isEmpty) {
    await tap(
      tester,
      find.byIcon(Icons.menu),
    ); // staff keep their profile in the menu
    await tap(tester, find.widgetWithText(ListTile, 'Profile'));
  } else {
    await tap(tester, menu('Profile'));
  }
  await tap(tester, find.text('Log out'));
  await until(tester, find.text('Stay signed in'));
  await tap(tester, button<FilledButton>('Log out'));
  await until(tester, find.text('Browse as guest'));
}

void main() {
  testWidgets(
    'register, administer and delete through the screens',
    (tester) async {
      HttpOverrides.global = null; // allow real requests
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);

      final stamp = DateTime.now().millisecondsSinceEpoch % 100000000;
      final digits = stamp.toString().padLeft(8, '0');
      final email = 'ui$stamp@example.test';
      final made = 'made$stamp@example.test';
      final store = MemoryStore();
      Future<Session> start() async {
        final session = Session(ApiClient(store: store), store);
        await tester.pumpWidget(const SizedBox());
        await tester.pumpWidget(DastkarApp(session: session));
        await tester.runAsync(session.start);
        await tester.pump(const Duration(milliseconds: 500));
        return session;
      }

      await start();

      // Register, then register the same details again.
      await tap(tester, find.text('Create account'));
      await tap(tester, find.text('Customer')); // the account-type screen
      await until(tester, find.byType(TextFormField));
      await fill(tester, [
        'UI Customer',
        email,
        '07$digits'
            '1',
        _password,
      ]);
      await tap(tester, button<FilledButton>('Create account'));
      await until(tester, find.text('Your account is ready. Welcome!'));

      // A restart with the same storage is still signed in.
      await start();
      await until(tester, menu('Home'));
      await logOut(tester);
      expect(store.values.keys, ['language']);

      await tap(tester, find.text('Create account'));
      await tap(tester, find.text('Customer'));
      await fill(tester, [
        'UI Customer',
        email,
        '07$digits'
            '1',
        _password,
      ]);
      await tap(tester, button<FilledButton>('Create account'));
      await until(tester, find.text('This email already has an account.'));
      expect(
        find.text('This phone number already has an account.'),
        findsOneWidget,
      );
      await tester.pageBack(); // the form, then the account-type screen
      await tester.pump(const Duration(seconds: 1));
      await tester.pump(const Duration(seconds: 1));
      await tester.pageBack();
      await tester.pump(const Duration(seconds: 1));

      // Wrong, then right, Super Admin password.
      await tap(tester, find.text('Sign in'));
      await until(tester, find.text('Welcome back'));
      await fill(tester, [_email, 'not-the-password']);
      await tap(tester, button<FilledButton>('Sign in'));
      await until(tester, find.textContaining('not correct'));
      await fill(tester, [_email, _password]);
      await tap(tester, button<FilledButton>('Sign in'));
      await until(tester, menu('Orders'));

      // Create, edit, assign a role, suspend, activate and delete.
      await tap(tester, menu('Users'));
      await tap(tester, find.text('Create user'));
      await until(tester, find.textContaining('You set no password'));
      await fill(tester, [
        'UI Made',
        made,
        '07$digits'
            '2',
      ]);
      await tap(tester, button<FilledButton>('Create user'));
      await until(tester, find.textContaining('They choose a password'));

      await tap(tester, find.text('Edit'));
      await until(tester, find.text('Edit user'));
      await fill(tester, ['UI Renamed']);
      await tap(tester, button<FilledButton>('Save changes'));
      await until(tester, find.text('UI Renamed'));

      await tap(tester, find.text('Manage roles'));
      await tap(tester, find.text('Artisan: approved to sell'));
      await tap(tester, button<FilledButton>('Save changes'));
      await until(tester, find.text('Changes saved.'));
      await tap(tester, find.byType(BackButton));

      await tap(tester, find.text('Suspend'));
      await until(tester, find.text('Suspend this account?'));
      await tap(tester, button<FilledButton>('Suspend'));
      await until(tester, find.text('Suspended'));
      await tap(tester, find.text('Activate'));
      await until(tester, find.text('Active'));

      await tap(tester, find.text('Delete account'));
      await until(tester, find.text('Delete this account?'));
      await tap(tester, button<FilledButton>('Delete account'));
      await until(tester, find.text('The account was deleted.'));
      await logOut(tester);

      // The customer sees only customer screens.
      await signIn(tester, email);
      await until(tester, menu('Home'));
      expect(menu('Users'), findsNothing);
      await logOut(tester);
      // Let the client's request timeouts expire before the test ends.
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(seconds: 1)),
      );
      await tester.pump(const Duration(seconds: 20));
    },
    skip: _email.isEmpty,
    timeout: const Timeout(Duration(minutes: 3)),
  );
}
