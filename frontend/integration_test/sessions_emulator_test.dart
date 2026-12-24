/// Phase A.5b on a device or emulator, against a disposable server: the signed-in devices in the real app, signing one
/// out with the password, and the app itself signed out from elsewhere; in the language of `LANGS` (one per run).
///
/// Needs a disposable server and `--dart-define=DEMO_PASSWORD=...`. It registers an account, so use only a
/// disposable database. With `SHOTS=true` a line `SHOT <name>` is printed where a screenshot is taken by `adb`.
library;

import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'account_emulator_test.dart' show alive;
import 'marketplace_emulator_test.dart' show openSection, tap, until;
import 'reviews_emulator_test.dart' show send, shot;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _code = String.fromEnvironment('LANGS', defaultValue: 'en');

/// A sign-in from somewhere else, naming itself as [platform].
Future<Map<String, dynamic>> signInElsewhere(String email, String platform) async {
  final response = await http.post(
    Uri.parse('$apiBaseUrl/auth/login/'),
    headers: {'content-type': 'application/json', 'x-dastkar-platform': platform},
    body: jsonEncode({'email': email, 'password': _password}),
  );
  expect(response.statusCode, 200, reason: response.body);
  return jsonDecode(response.body) as Map<String, dynamic>;
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('signed-in devices in the real app ($_code)', (tester) async {
    final language = AppLanguage.fromCode(_code);
    String tr(T key) => key.text(language);
    Finder card(T device) => find.ancestor(of: find.text(tr(device)), matching: find.byType(Card));
    Finder signOut(T device) => find.descendant(of: card(device), matching: find.byType(OutlinedButton));
    Future<void> pause([int seconds = 1]) async {
      await tester.runAsync(() => Future<void>.delayed(Duration(seconds: seconds)));
      await tester.pump(const Duration(milliseconds: 600));
    }

    /// Types the password and sends it. Tapped first: after the keyboard is dismissed `enterText` types into nothing.
    Future<void> send_(String password) async {
      await tester.tap(find.byType(TextFormField));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.enterText(find.byType(TextFormField), password);
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump(const Duration(milliseconds: 500));
      await tap(tester, find.byType(FilledButton));
    }

    String typed() => tester.widget<TextFormField>(find.byType(TextFormField)).controller!.text;
    void rightToLeftUnlessEnglish(Finder finder) => expect(
      Directionality.of(tester.element(finder)),
      language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl,
    );

    final stamp = DateTime.now().millisecondsSinceEpoch;
    final digits = '$stamp'.substring('$stamp'.length - 7);
    final email = 'a5-$stamp@example.test';
    // Registering here, without naming a platform, leaves the "unknown device" an older app would.
    final (registered, answer) = await send('POST', 'auth/register/', body: {
      'full_name': 'Sara Device',
      'email': email,
      'phone_number': '0755$digits',
      'password': _password,
      'preferred_language': language.code,
    });
    expect(registered, 201, reason: '$answer');

    final store = SecureStore();
    await store.delete('access');
    await store.delete('refresh');
    await store.write('language', language.code);
    final session = Session(ApiClient(store: SecureStore()), SecureStore());
    await session.start();
    await tester.pumpWidget(DastkarApp(session: session));
    await pause();
    final web = await signInElsewhere(email, 'web');
    await session.login(email, _password);
    await pause(2);

    // The list: this phone marked and without a button, the two others with one.
    await openSection(tester, tr(T.profile));
    await tap(tester, find.text(tr(T.sessTitle)));
    await until(tester, find.text(tr(T.sessThis)));
    rightToLeftUnlessEnglish(find.text(tr(T.sessNote)));
    expect(find.descendant(of: card(T.sessAndroid), matching: find.text(tr(T.sessThis))), findsOneWidget);
    expect(signOut(T.sessAndroid), findsNothing);
    expect(signOut(T.sessWeb), findsOneWidget);
    expect(signOut(T.sessUnknown), findsOneWidget);
    expect(tester.takeException(), isNull);
    await shot(tester, '${_code}_1_devices');

    // Signing one out: a wrong password changes nothing and empties the field.
    await tap(tester, signOut(T.sessWeb));
    await until(tester, find.text(tr(T.sessEndExplain)));
    rightToLeftUnlessEnglish(find.byType(Form));
    await shot(tester, '${_code}_2_sign_out');
    await send_('wrong-password');
    await until(tester, find.text(tr(T.accWrongPassword)));
    expect(typed(), isEmpty);
    expect((await send('GET', 'auth/me/', token: web['access'] as String)).$1, 200);
    await shot(tester, '${_code}_3_wrong_password');
    await send_(_password);
    await until(tester, find.text(tr(T.sessEnded)));
    await shot(tester, '${_code}_4_signed_it_out');
    await pause(5); // the message leaves the bottom of the page
    await until(tester, find.text(tr(T.sessThis)));
    expect(find.text(tr(T.sessWeb)), findsNothing);
    expect(await alive(web), isFalse);
    expect(session.status, SessionStatus.signedIn);

    // The other way: this phone's session is ended from elsewhere, and its next request signs it out.
    final other = await signInElsewhere(email, 'ios');
    final (_, listed) = await send('GET', 'auth/sessions/', token: other['access'] as String);
    final mine = [for (final d in listed['results'] as List<dynamic>) d as Map<String, dynamic>]
        .singleWhere((d) => d['platform'] == 'android');
    final (ended, refusal) = await send(
      'POST',
      'auth/sessions/${mine['ref']}/end/',
      token: other['access'] as String,
      body: {'current_password': _password},
    );
    expect(ended, 204, reason: '$refusal');
    await session.refreshUser();
    await pause(2);
    await until(tester, find.text(tr(T.sessionEnded)));
    expect(session.status, SessionStatus.signedOut);
    expect(await SecureStore().read('refresh'), isNull);
    expect(tester.takeException(), isNull);
    await shot(tester, '${_code}_5_signed_out');

    await tester.pumpWidget(const SizedBox());
  }, timeout: const Timeout(Duration(minutes: 8)));
}
