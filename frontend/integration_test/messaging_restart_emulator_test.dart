/// Recovery of unanswered messages across a real app restart, on a device or emulator, against a
/// disposable server, after `messaging_emulator_test.dart` (same `DEMO_PASSWORD`, `STAMP` and
/// `LANG_CODE`).
/// Run it twice, as two separate app launches (`--no-uninstall` for the first):
///   STAGE=a  sends two messages: the server stores one and its answer is lost; the other never
///            leaves the phone. The process then ends;
///   STAGE=b  starts the app again from its secure storage: the first is found and cleared by
///            looking it up, the second is offered, and "Send again" delivers it once.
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

import 'marketplace_emulator_test.dart' show login, tap, until;
import 'messaging_emulator_test.dart' show get, history, language, shot, tr;

const _stage = String.fromEnvironment('STAGE');
const _stamp = String.fromEnvironment('STAMP');
const _password = String.fromEnvironment('DEMO_PASSWORD');
const _lostAnswer = 'Stored, but the answer was lost $_stamp';
const _neverSent = 'This one never left the phone $_stamp';

/// Forwards everything except the two sends under test.
class _Losing extends http.BaseClient {
  final _inner = http.Client();

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final body = request is http.Request ? request.body : '';
    if (body.contains(_neverSent)) throw http.ClientException('no network');
    final response = await _inner.send(request);
    if (body.contains(_lostAnswer)) {
      await response.stream.drain<void>();
      throw http.ClientException('the answer was lost');
    }
    return response;
  }
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('stage $_stage', (tester) async {
    final store = SecureStore();
    const email = 'mb$_stamp@example.test';
    final token = await login(email);
    final rows =
        ((await get(token, 'messages/conversations/'))['results']
                as List<dynamic>)
            .cast<Map<String, dynamic>>();
    final general =
        rows.firstWhere((r) => r['kind'] == 'shop')['ref'] as String;
    final custom =
        rows.firstWhere((r) => r['kind'] == 'custom')['ref'] as String;
    Future<int> count(String ref, String text) async =>
        (await history(token, ref)).where((m) => m['body'] == text).length;

    if (_stage == 'a') {
      final session = Session(
        ApiClient(store: store, client: _Losing()),
        store,
      );
      await session.start();
      await session.login(email, _password);
      await session.setLanguage(language);
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      for (final (ref, text) in [
        (general, _lostAnswer),
        (custom, _neverSent),
      ]) {
        await tap(tester, find.byTooltip(tr(T.chatTitle)));
        final preview = (await history(token, ref)).last['body'] as String;
        await tap(tester, find.text(preview));
        await until(tester, find.byType(TextField));
        await tester.enterText(find.byType(TextField), text);
        await tester.pump(const Duration(milliseconds: 500));
        await tap(tester, find.byIcon(Icons.send));
        await until(tester, find.text(tr(T.chatPendingTitle)));
        expect(
          tester.widget<TextField>(find.byType(TextField)).controller!.text,
          text,
          reason: 'the words are kept',
        );
        tester
            .state<NavigatorState>(find.byType(Navigator).first)
            .popUntil((r) => r.isFirst);
        await tester.pump(const Duration(seconds: 1));
      }
      expect(
        await count(general, _lostAnswer),
        1,
        reason: 'the server has the first',
      );
      expect(await count(custom, _neverSent), 0, reason: 'and not the second');
      final saved = jsonDecode(
        (await store.read('messaging_${session.user!.id}'))!,
      ) as List<dynamic>;
      expect(saved, hasLength(2));
    } else {
      final session = Session(ApiClient(store: store), store);
      await session.start();
      expect(
        session.user?.email,
        email,
        reason: 'the sign-in survived the restart',
      );
      await tester.pumpWidget(DastkarApp(session: session));
      await tester.pump(const Duration(seconds: 1));
      await tap(tester, find.byTooltip(tr(T.chatTitle)));
      await until(tester, find.text(_neverSent));
      await until(
        tester,
        find.text(_lostAnswer),
      ); // now simply the conversation's preview
      expect(
        find.text(tr(T.chatPendingTitle)),
        findsOneWidget,
        reason: 'only the one that did not arrive',
      );
      expect(session.messaging.pending(false).single.text, _neverSent);
      await shot(tester, 'restart-unconfirmed');
      expect(
        await count(custom, _neverSent),
        0,
        reason: 'nothing was sent by itself',
      );
      await tap(tester, find.text(tr(T.chatSendAgain)));
      for (
        var i = 0;
        i < 40 && session.messaging.pending(false).isNotEmpty;
        i++
      ) {
        await tester.pump(const Duration(milliseconds: 500));
      }
      expect(session.messaging.pending(false), isEmpty);
      expect(await count(custom, _neverSent), 1);
      expect(await count(general, _lostAnswer), 1);
      expect(await store.read('messaging_${session.user!.id}'), isNull);
      await session.logout();
    }
    await tester.pumpWidget(const SizedBox());
  });
}
