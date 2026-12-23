/// Phase A.3 on a device or emulator, against a disposable server: a Customer edits their details, changes the
/// password and signs out another session in the real app, stays signed in through it, and is still signed in when
/// the app's session is opened again from the phone's own secure storage; in the language of `LANGS` (one per run).
///
/// Needs a disposable server and `--dart-define=DEMO_PASSWORD=...`. It registers an account, so use only a
/// disposable database. With `SHOTS=true` a line `SHOT <name>` is printed where a screenshot is taken by `adb`.
library;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:dastkar/widgets.dart' show AppField;
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show openSection, tap, until;
import 'reviews_emulator_test.dart' show send, shot;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _code = String.fromEnvironment('LANGS', defaultValue: 'en');

Future<Map<String, dynamic>> signIn(String email, String password) async {
  final (status, body) = await send('POST', 'auth/login/', body: {'email': email, 'password': password});
  expect(status, 200, reason: '$body');
  return body as Map<String, dynamic>;
}

/// Whether the server still accepts either token of a session opened elsewhere.
Future<bool> alive(Map<String, dynamic> session) async {
  final (me, _) = await send('GET', 'auth/me/', token: session['access'] as String);
  final (refresh, _) = await send('POST', 'auth/refresh/', body: {'refresh': session['refresh']});
  return me == 200 || refresh == 200;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('own details, password and other sessions in the real app ($_code)', (tester) async {
    final language = AppLanguage.fromCode(_code);
    String tr(T key) => key.text(language);
    Finder field(T key) => find.descendant(
      of: find.byWidgetPredicate((widget) => widget is AppField && widget.label == tr(key)),
      matching: find.byType(TextFormField),
    );
    Finder button(T key) => find.widgetWithText(FilledButton, tr(key));
    Future<void> pause([int seconds = 1]) async {
      await tester.runAsync(() => Future<void>.delayed(Duration(seconds: seconds)));
      await tester.pump(const Duration(milliseconds: 600));
    }

    Future<void> fill(T key, String text) async {
      await until(tester, field(key));
      await tester.ensureVisible(field(key));
      await tester.pump(const Duration(milliseconds: 300));
      // Tapped first: once the keyboard is dismissed, `enterText` on the same field again types into nothing.
      await tester.tap(field(key));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.enterText(field(key), text);
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump(const Duration(milliseconds: 500));
    }

    /// Waits for the message, and then for it to leave the bottom of the page.
    Future<void> done(T message) async {
      await until(tester, find.text(tr(message)));
      await pause(5);
    }

    void rightToLeftUnlessEnglish() => expect(
      Directionality.of(tester.element(find.byType(Form))),
      language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl,
    );

    final stamp = DateTime.now().millisecondsSinceEpoch;
    final digits = '$stamp'.substring('$stamp'.length - 7);
    final email = 'a3-$stamp@example.test', moved = 'a3-moved-$stamp@example.test';
    final next = '$_password-next';
    final (registered, answer) = await send('POST', 'auth/register/', body: {
      'full_name': 'Sara Device',
      'email': email,
      'phone_number': '0752$digits',
      'password': _password,
      'preferred_language': language.code,
    });
    expect(registered, 201, reason: '$answer');
    final elsewhere = await signIn(email, _password);

    final store = SecureStore();
    await store.delete('access');
    await store.delete('refresh');
    await store.write('language', language.code);

    /// The app as it starts: everything it knows comes from the phone's secure storage and the server.
    Future<Session> start() async {
      final session = Session(ApiClient(store: SecureStore()), SecureStore());
      await session.start();
      await tester.pumpWidget(DastkarApp(session: session));
      await pause();
      return session;
    }

    var session = await start();
    await session.login(email, _password);
    await pause(2);
    await openSection(tester, tr(T.profile));
    await until(tester, find.text(tr(T.accEdit)));
    await shot(tester, '${language.code}_1_profile');

    // A name alone asks for no password.
    await tap(tester, find.text(tr(T.accEdit)));
    await fill(T.fullName, 'Sara Renamed');
    expect(field(T.accCurrentPassword), findsNothing);
    rightToLeftUnlessEnglish();
    await tap(tester, button(T.save));
    await done(T.saved);
    expect(find.text('Sara Renamed'), findsOneWidget);

    // A new email does; a wrong password is said under the field.
    await tap(tester, find.text(tr(T.accEdit)));
    await fill(T.email, moved);
    await fill(T.accCurrentPassword, 'wrong-password');
    await tap(tester, button(T.save));
    await until(tester, find.text(tr(T.accWrongPassword)));
    await shot(tester, '${language.code}_2_details');
    await fill(T.accCurrentPassword, _password);
    await tap(tester, button(T.save));
    await done(T.saved);
    expect(session.user!.email, moved);
    expect(await alive(await signIn(moved, _password)), isTrue);

    // The password: a mistake is caught, then this phone stays signed in and the other session ends.
    await tap(tester, find.text(tr(T.accPassword)));
    await fill(T.accCurrentPassword, _password);
    await fill(T.accNewPassword, next);
    await fill(T.accRepeatPassword, '$next-typo');
    rightToLeftUnlessEnglish();
    await tap(tester, button(T.accPassword));
    await until(tester, find.text(tr(T.accMismatch)));
    await shot(tester, '${language.code}_3_password');
    await fill(T.accRepeatPassword, next);
    await tap(tester, button(T.accPassword));
    await done(T.accPasswordChanged);
    expect(session.status, SessionStatus.signedIn);
    expect((await session.api.me()).email, moved);
    expect(await alive(elsewhere), isFalse);

    // Signing out other devices.
    final third = await signIn(moved, next);
    await tap(tester, find.text(tr(T.accSignOutOthers)));
    await fill(T.accCurrentPassword, next);
    rightToLeftUnlessEnglish();
    await shot(tester, '${language.code}_4_sign_out_others');
    await tap(tester, button(T.accSignOutOthers));
    await done(T.accOthersDone);
    expect(session.status, SessionStatus.signedIn);
    expect(await alive(third), isFalse);

    // Opened again, the app finds the tokens the last change left on the phone.
    await tester.pumpWidget(const SizedBox());
    session = await start();
    await pause(2);
    expect(session.status, SessionStatus.signedIn);
    expect((session.user!.fullName, session.user!.email), ('Sara Renamed', moved));
    await openSection(tester, tr(T.profile));
    await until(tester, find.text('Sara Renamed'));
    await shot(tester, '${language.code}_5_restarted');

    await session.logout();
    await tester.pumpWidget(const SizedBox());
  }, timeout: const Timeout(Duration(minutes: 8)));
}
