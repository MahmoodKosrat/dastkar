/// Stage 12.5 on a device or emulator, against a disposable server: a Customer reports a product and a review from the
/// real app, meets the duplicate and cooldown refusals, reads My reports and withdraws one; the Super Admin closes the
/// review report by hiding the review in the same step and restores it from the review list; the reporter and the author
/// are told and the notices open the right screens; the next account on the same session sees none of it. In the
/// languages named by `--dart-define=LANGS=en,ckb,ar` (run one at a time: the server throttles registration).
///
/// Needs a disposable server whose Super Admin is `root@example.test`, with the catalog seeded, and
/// `--dart-define=DEMO_PASSWORD=...` (the password of every account used). Use only a disposable database.
library;

import 'package:dastkar/api.dart';
import 'package:dastkar/l10n.dart';
import 'package:dastkar/main.dart';
import 'package:dastkar/screens/notifications.dart' show NotificationsScreen;
import 'package:dastkar/screens/product_public.dart' show PublicProductScreen;
import 'package:dastkar/screens/reporting.dart' show MyReportsScreen, ReportFormScreen;
import 'package:dastkar/screens/reviews.dart' show MyReviewsScreen;
import 'package:dastkar/session.dart';
import 'package:dastkar/storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:material_ui/material_ui.dart';

import 'marketplace_emulator_test.dart' show openSection, tap, until;
import 'reports_setup.dart';

const _password = String.fromEnvironment('DEMO_PASSWORD');
const _languages = String.fromEnvironment('LANGS', defaultValue: 'en');

class Memory implements KeyValueStore {
  Memory(String language) {
    values['language'] = language;
  }

  final values = <String, String>{};
  @override
  Future<String?> read(String key) async => values[key];
  @override
  Future<void> write(String key, String value) async => values[key] = value;
  @override
  Future<void> delete(String key) async => values.remove(key);
}

Future<void> settle(WidgetTester tester) async {
  await tester.pump(const Duration(milliseconds: 600));
  await tester.pump(const Duration(milliseconds: 600));
  expect(tester.takeException(), isNull);
}

/// A confirmation bar floats over the bottom of the page for a few seconds; wait until it is gone.
Future<void> afterBar(WidgetTester tester) async {
  await tester.pump(const Duration(seconds: 5));
  await settle(tester);
}

/// Like `until`, and on failure names what the screen did show, so a wrong expectation is easy to see.
Future<void> untilText(WidgetTester tester, String text) async {
  try {
    await until(tester, find.text(text));
  } on TestFailure {
    final shown = [for (final e in find.byType(Text).evaluate()) (e.widget as Text).data ?? ''];
    debugPrint('SCREEN SHOWS: $shown');
    rethrow;
  }
}

/// Back from the screen on top: the tooltip of the back button is in the language of the app.
Future<void> back(WidgetTester tester) async {
  Navigator.of(tester.element(find.byType(Scaffold).last)).pop();
  await tester.pump(const Duration(seconds: 1));
}

Future<Session> signIn(WidgetTester tester, String email, AppLanguage language) async {
  final store = Memory(language.code);
  final session = Session(ApiClient(store: store), store);
  await session.start();
  await session.login(email, _password);
  await session.setLanguage(language);
  await tester.pumpWidget(DastkarApp(session: session));
  await tester.pump(const Duration(seconds: 1));
  await until(tester, find.byType(NavigationBar));
  return session;
}

NavigatorState rootNavigator(WidgetTester tester) => Navigator.of(tester.element(find.byType(NavigationBar)));

/// The report form of the open screen: choose [reason], send.
Future<void> fileFromForm(WidgetTester tester, AppLanguage language, T reason) async {
  await until(tester, find.byType(ReportFormScreen));
  await tap(tester, find.text(reason.text(language)));
  await tap(tester, find.widgetWithText(FilledButton, T.rptSend.text(language)));
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('report, withdraw, moderate, notify and isolate accounts in the real app', (tester) async {
    final stamp = DateTime.now().millisecondsSinceEpoch.toString();
    final digits = (int.parse(stamp) % 100000000).toString().padLeft(8, '0');
    final shop = await makeShop(stamp, _password, solidPng());

    for (final (index, code) in _languages.split(',').indexed) {
      final language = AppLanguage.fromCode(code);
      final bowl = await shop.publish('Bowl ${language.code} $stamp');
      final bodyText = 'Rough and rude $stamp';
      String email(String name) => '$name$index$stamp@example.test';
      final tokens = <String, String>{};
      for (final (n, name) in ['bob', 'alice', 'carol'].indexed) {
        await register(email(name), '$name person', '07$digits${index * 3 + n + 2}', _password);
        tokens[name] = await login(email(name), _password);
      }
      // Bob's review is older, Alice's is newest: Alice's heads the list the app shows.
      await shop.deliver(tokens['bob']!, bowl);
      await send(
        'POST',
        'reviews/',
        token: tokens['bob'],
        body: {'product': bowl, 'rating': 4, 'body': 'Lovely bowl $stamp'},
      );
      await shop.deliver(tokens['alice']!, bowl);
      final (_, made) = await send(
        'POST',
        'reviews/',
        token: tokens['alice'],
        body: {'product': bowl, 'rating': 2, 'body': bodyText},
      );
      final reviewRef = (made as Map<String, dynamic>)['ref'] as String;

      // --- 1. Carol, a Customer, reports the product and the review from the product page.
      var session = await signIn(tester, email('carol'), language);
      final nav = rootNavigator(tester); // the home route is offstage once a screen is pushed
      nav.push<void>(
        MaterialPageRoute(
          builder: (_) => PublicProductScreen(session: session, id: bowl),
        ),
      );
      await until(tester, find.text(bodyText));
      await tester.pump(const Duration(seconds: 1));
      final reportAction = find.text(T.rptAction.text(language));
      expect(reportAction, findsWidgets);

      await tap(tester, reportAction.last); // the product's own action, after its reviews
      await fileFromForm(tester, language, T.rsnMisleading);
      await until(tester, find.text(T.rptSent.text(language)));
      await afterBar(tester);

      await tap(tester, find.text(T.rptAction.text(language)).last); // the same product again: one open report only
      await fileFromForm(tester, language, T.rsnUnsafe);
      await until(tester, find.text(T.rptErrAlready.text(language)));
      expect(find.byType(ReportFormScreen), findsOneWidget);
      await back(tester);

      await tap(tester, find.text(T.rptAction.text(language)).first); // the newest public review: Alice's
      await fileFromForm(tester, language, T.rsnAbusive);
      await until(tester, find.text(T.rptSent.text(language)));
      await afterBar(tester);
      final (_, mine) = await send('GET', 'reports/mine/', token: tokens['carol']);
      final rows = ((mine as Map<String, dynamic>)['results'] as List<dynamic>).cast<Map<String, dynamic>>();
      expect(rows.map((r) => (r['target'] as Map<String, dynamic>)['type']).toSet(), {'product', 'review'});
      expect(
        rows.firstWhere((r) => (r['target'] as Map<String, dynamic>)['type'] == 'review')['target']['ref'],
        reviewRef,
      );

      // --- 2. My reports, from the profile: both are open; the product report is withdrawn after the explanation.
      nav.pop();
      await tester.pump(const Duration(seconds: 1));
      await openSection(tester, T.profile.text(language));
      await tap(tester, find.text(T.rptMine.text(language)));
      await until(tester, find.byType(MyReportsScreen));
      await until(tester, find.text(T.rptStatusOpen.text(language)));
      expect(find.text(T.rptWithdraw.text(language)), findsNWidgets(2));
      await tap(
        tester,
        find.text(T.rptWithdraw.text(language)).last,
      ); // newest first: the product report is the older one
      await until(tester, find.text(T.rptWithdrawTitle.text(language)));
      await tap(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(FilledButton, T.rptWithdraw.text(language)),
        ),
      );
      await until(tester, find.text(T.rptStatusWithdrawn.text(language)));
      await afterBar(tester);

      // The same product, so soon after: the cooldown is explained, nothing is sent.
      await back(tester);
      nav.push<void>(
        MaterialPageRoute(
          builder: (_) => PublicProductScreen(session: session, id: bowl),
        ),
      );
      await until(tester, find.text(bodyText));
      await tap(tester, find.text(T.rptAction.text(language)).last);
      await fileFromForm(tester, language, T.rsnMisleading);
      await untilText(tester, T.rptErrCooldown.text(language));
      await back(tester);
      await tester.pumpWidget(const SizedBox());

      // --- 3. The Super Admin closes the review report by hiding the review in the same step.
      final admin = await signIn(tester, 'root@example.test', language);
      await openSection(tester, T.modReports.text(language));
      await until(tester, find.text(T.modStatusOpen.text(language)));
      await tap(tester, find.widgetWithText(ChoiceChip, T.modStatusOpen.text(language)));
      await tester.pump(const Duration(seconds: 1));
      await tap(tester, find.text(T.rsnAbusive.text(language)));
      await until(tester, find.text(T.modResolve.text(language)));
      await tap(tester, find.widgetWithText(ChoiceChip, T.modOutcomeAction.text(language)));
      await until(tester, find.text(T.modHideNow.text(language)));
      await tester.enterText(find.widgetWithText(TextField, T.modHideReason.text(language)), 'Abusive language');
      await tester.enterText(find.widgetWithText(TextField, T.modNoteLabel.text(language)), 'Checked the text');
      FocusManager.instance.primaryFocus?.unfocus();
      await tester.pump(const Duration(milliseconds: 300));
      await tap(tester, find.widgetWithText(FilledButton, T.modResolve.text(language)));
      await until(tester, find.text(T.modResolution.text(language)));
      await settle(tester);
      final (_, product) = await send('GET', 'products/$bowl/');
      expect(((product as Map<String, dynamic>)['rating'] as Map<String, dynamic>)['average'], 4.0); // only Bob's now
      await back(tester);

      // The reviews list shows it hidden; restoring it from there brings the review and the average back.
      await openSection(tester, T.modReviews.text(language));
      await until(tester, find.text(bodyText));
      await tap(tester, find.text(bodyText));
      await until(tester, find.widgetWithText(FilledButton, T.modRestore.text(language)));
      await tap(tester, find.widgetWithText(FilledButton, T.modRestore.text(language)));
      await until(tester, find.byType(AlertDialog));
      await tap(
        tester,
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(FilledButton, T.modRestore.text(language)),
        ),
      );
      await until(tester, find.widgetWithText(FilledButton, T.modHide.text(language)));
      await settle(tester);
      final (_, afterRestore) = await send('GET', 'products/$bowl/');
      expect(((afterRestore as Map<String, dynamic>)['rating'] as Map<String, dynamic>)['average'], 3.0);
      await tester.pumpWidget(const SizedBox());
      await admin.logout();

      // --- 4. Carol is told her report was closed, with nothing of the outcome, and the notice opens My reports.
      session = await signIn(tester, email('carol'), language);
      await tap(tester, find.byTooltip(T.notifTitle.text(language)));
      await until(tester, find.byType(NotificationsScreen));
      await until(tester, find.text(T.notifReportClosed.text(language)));
      await tap(tester, find.text(T.notifReportClosed.text(language)));
      await until(tester, find.byType(MyReportsScreen));
      await until(tester, find.text(T.rptStatusClosed.text(language)));
      expect(find.text(T.rptClosedNote.text(language)), findsOneWidget);
      expect(find.text(T.modActionHide.text(language)), findsNothing);
      await settle(tester);

      // --- 5. Alice is told her review was hidden and then restored; the notice opens My reviews.
      await tester.pumpWidget(const SizedBox());
      final author = await signIn(tester, email('alice'), language);
      await tap(tester, find.byTooltip(T.notifTitle.text(language)));
      await until(tester, find.text(T.notifReviewHidden.text(language)));
      expect(find.text(T.notifReviewRestored.text(language)), findsOneWidget);
      await tap(tester, find.text(T.notifReviewHidden.text(language)));
      await until(tester, find.byType(MyReviewsScreen));
      await settle(tester);
      await tester.pumpWidget(const SizedBox());
      await author.logout();

      // --- 6. Isolation: after Carol signs out, the next account on the same session sees none of her reports.
      session = await signIn(tester, email('carol'), language);
      await tester.pumpWidget(const SizedBox());
      await session.logout();
      await session.login(email('bob'), _password);
      await session.setLanguage(language); // the next account has its own preferred language
      await tester.pumpWidget(DastkarApp(session: session));
      await until(tester, find.byType(NavigationBar));
      await openSection(tester, T.profile.text(language));
      await tap(tester, find.text(T.rptMine.text(language)));
      await until(tester, find.text(T.rptNone.text(language)));
      expect(find.textContaining('Bowl ${language.code} $stamp'), findsNothing); // Carol's report of the bowl
      await settle(tester);
      await tester.pumpWidget(const SizedBox());
      await session.logout();
    }
  });
}
