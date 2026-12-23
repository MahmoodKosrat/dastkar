/// Phase A.4b on a device or emulator, against a disposable server with email on, its mail worker and Mailpit; in the
/// language of `LANGS` (one per run). Run it twice, as two app launches, with the same `--dart-define` values:
///   STAGE=a  (with `--no-uninstall`) verifies an address from Profile, then asks for a password code and ends;
///   STAGE=b  opens the app again: the request is still there and the reset is finished; an Admin makes an account,
///            which is activated; a recovery is announced and objected to, and the banner goes once it is closed.
///
/// Also needs `DEMO_PASSWORD`, the password of `root@example.test`, and for stage b `RECOVERY_EMAIL`: an account with
/// that password for which `manage.py recover_account start` was run. When the line `HOST cancel <email>` is printed,
/// the host cancels that recovery. With `SHOTS=true` a line `SHOT <name>` is printed where `adb` takes a screenshot.
library;

import 'dart:convert';

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:dastkar/widgets.dart' show AppField;
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show openSection, tap, until;
import 'reviews_emulator_test.dart' show send, shot;

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _code = String.fromEnvironment('LANGS', defaultValue: 'en');
const _stage = String.fromEnvironment('STAGE', defaultValue: 'a');
const _recovery = String.fromEnvironment('RECOVERY_EMAIL');
const _mailpit = String.fromEnvironment('MAILPIT', defaultValue: 'http://10.0.2.2:8025');
const _next = '$_password-next';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('email journeys, stage $_stage ($_code)', (tester) async {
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

    void reads(Finder finder) {
      expect(
        Directionality.of(tester.element(finder.first)),
        language == AppLanguage.en ? TextDirection.ltr : TextDirection.rtl,
      );
      expect(tester.takeException(), isNull);
    }

    /// The code in the newest email to [address] that has one, once there are [count] emails to it.
    Future<String> mailed(String address, int count) async {
      for (var i = 0; i < 80; i++) {
        final codes = <String>[];
        var total = 0;
        await tester.runAsync(() async {
          final list = jsonDecode((await http.get(Uri.parse('$_mailpit/api/v1/messages?limit=200'))).body) as Map;
          for (final m in list['messages'] as List) {
            if (!(m['To'] as List).any((to) => to['Address'] == address)) continue;
            total++;
            final message = await http.get(Uri.parse('$_mailpit/api/v1/message/${m['ID']}'));
            final text = (jsonDecode(utf8.decode(message.bodyBytes)) as Map)['Text'] as String;
            if (RegExp(r'^(\d{8})\r?$', multiLine: true).firstMatch(text) case final found?) codes.add(found[1]!);
          }
        });
        if (total >= count && codes.isNotEmpty) return codes.first; // newest first
        await pause();
      }
      throw StateError('no code arrived for $address');
    }

    /// The code as someone with an Arabic keyboard would type it.
    String typedAs(String code) => language == AppLanguage.en
        ? code
        : String.fromCharCodes(code.codeUnits.map((c) => c - 0x30 + 0x0660));

    final store = SecureStore();

    /// The app as it starts: everything it knows comes from the phone's secure storage and the server.
    Future<Session> start() async {
      final session = Session(ApiClient(store: store), store);
      await session.start();
      await tester.pumpWidget(DastkarApp(session: session));
      await pause(2);
      return session;
    }

    Future<void> openSignIn() => tap(tester, find.widgetWithText(OutlinedButton, tr(T.signIn)));

    Future<void> signInHere(String email, String password) async {
      await fill(T.email, email);
      await fill(T.password, password);
      await tap(tester, button(T.signIn));
      await until(tester, find.byType(NavigationBar));
    }

    final stamp = DateTime.now().millisecondsSinceEpoch;
    final digits = '$stamp'.substring('$stamp'.length - 7);

    if (_stage == 'a') {
      final email = 'a4b-$_code-$stamp@example.test';
      final (registered, answer) = await send('POST', 'auth/register/', body: {
        'full_name': 'Sara Device',
        'email': email,
        'phone_number': '0753$digits',
        'password': _password,
        'preferred_language': language.code,
      });
      expect(registered, 201, reason: '$answer');
      for (final key in ['access', 'refresh', 'password_reset']) {
        await store.delete(key);
      }
      await store.write('language', language.code);

      final session = await start();
      await openSignIn();
      await signInHere(email, _password);
      await openSection(tester, tr(T.profile));
      await until(tester, find.text(tr(T.emailUnverified)));
      reads(find.text(tr(T.emailUnverified)));
      await shot(tester, '${_code}_1_unverified');

      await tap(tester, find.text(tr(T.verifyEmail)));
      await tap(tester, find.text(tr(T.resetSendCode)));
      await until(tester, find.textContaining(email));
      final code = await mailed(email, 1);
      await fill(T.codeLabel, typedAs(code));
      await fill(T.accCurrentPassword, _password);
      reads(find.byType(Form));
      await shot(tester, '${_code}_2_verify');
      await tap(tester, button(T.verifyEmail));
      await done(T.verifyDone);
      await until(tester, find.text(tr(T.emailVerified)));
      await tester.ensureVisible(find.text(tr(T.emailVerified)));
      await shot(tester, '${_code}_3_verified');

      await session.logout();
      await pause(2);
      await openSignIn();
      await tap(tester, find.text(tr(T.forgotPassword)));
      await until(tester, field(T.email));
      reads(find.byType(Form));
      await shot(tester, '${_code}_4_forgot');
      await fill(T.email, email);
      await tap(tester, button(T.resetSendCode));
      await until(tester, field(T.codeLabel));
      await mailed(email, 2); // it arrives, and the app is closed before it is typed
      expect((await session.pendingReset())!.email, email);
      return;
    }

    // Stage b: a new launch.
    await store.write('language', language.code);
    var session = await start();
    final pending = await session.pendingReset();
    expect(pending, isNotNull, reason: 'the request survived the restart');
    final email = pending!.email;
    await openSignIn();
    await tap(tester, find.text(tr(T.forgotPassword)));
    await until(tester, field(T.codeLabel));
    reads(find.byType(Form));
    await shot(tester, '${_code}_5_resumed');

    final code = await mailed(email, 2);
    await fill(T.codeLabel, code == '00000000' ? '00000001' : '00000000');
    await fill(T.accNewPassword, _next);
    await fill(T.accRepeatPassword, _next);
    await tap(tester, button(T.resetSubmit));
    await until(tester, find.text(tr(T.errCode)));
    await shot(tester, '${_code}_6_wrong_code');
    await fill(T.codeLabel, typedAs(code));
    await tap(tester, button(T.resetSubmit));
    await until(tester, find.text(tr(T.resetDone)));
    expect(await session.pendingReset(), isNull);
    await shot(tester, '${_code}_7_reset_done');
    await signInHere(email, _next);
    expect(session.user!.emailStatus, 'verified');
    await session.logout();
    await pause(2);

    // An Admin makes an account, with no password.
    await session.login('root@example.test', _password);
    await session.setLanguage(language);
    await pause(2);
    await openSection(tester, tr(T.users));
    await tap(tester, find.text(tr(T.createUser)));
    await until(tester, find.text(tr(T.inviteExplain)));
    expect(field(T.initialPassword), findsNothing);
    final invited = 'a4b-invited-$_code-$stamp@example.test';
    await fill(T.fullName, 'Invited Device');
    await fill(T.email, invited);
    await fill(T.phone, '0754$digits');
    reads(find.byType(Form));
    await shot(tester, '${_code}_8_create');
    await tap(tester, button(T.createUser));
    await until(tester, find.text(tr(T.userInvited)));
    await shot(tester, '${_code}_9_created');
    await session.logout();
    await pause(2);

    // Its holder activates it with the same two steps.
    await openSignIn();
    await tap(tester, find.text(tr(T.forgotPassword)));
    await fill(T.email, invited);
    await tap(tester, button(T.resetSendCode));
    await until(tester, field(T.codeLabel));
    await fill(T.codeLabel, await mailed(invited, 2)); // the invitation itself has no code
    await fill(T.accNewPassword, _next);
    await fill(T.accRepeatPassword, _next);
    await tap(tester, button(T.resetSubmit));
    await until(tester, find.text(tr(T.resetDone)));
    await signInHere(invited, _next);
    expect(session.user!.emailStatus, 'verified');
    await session.logout();
    await pause(2);

    // A recovery the owner started: announced, objected to, and gone once the owner closes it.
    expect(_recovery, isNotEmpty);
    await session.login(_recovery, _password);
    await session.setLanguage(language);
    await until(tester, find.text(tr(T.recoveryBanner)));
    reads(find.text(tr(T.recoveryBanner)));
    await shot(tester, '${_code}_10_banner');
    await openSection(tester, tr(T.profile));
    await tap(tester, button(T.recoveryObject));
    await fill(T.accCurrentPassword, _password);
    await shot(tester, '${_code}_11_object');
    await tap(tester, button(T.recoveryObject));
    await done(T.recoveryObjected); // the snack bar
    expect(find.text(tr(T.recoveryBanner)), findsOneWidget); // still open, so still announced and objectable
    expect(button(T.recoveryObject), findsOneWidget);
    await shot(tester, '${_code}_12_objected');

    // Closed by the owner on the server: the banner goes when the profile is read again.
    debugPrint('HOST cancel $_recovery');
    for (var i = 0; i < 40 && session.user!.recoveryOpen; i++) {
      await pause();
      await session.refreshUser();
    }
    expect(session.user!.recoveryOpen, isFalse, reason: 'the host cancelled it');
    await pause(1);
    expect(find.text(tr(T.recoveryBanner)), findsNothing);
    expect(button(T.recoveryObject), findsNothing);

    await session.logout();
    await tester.pumpWidget(const SizedBox());
  }, timeout: const Timeout(Duration(minutes: 10)));
}
