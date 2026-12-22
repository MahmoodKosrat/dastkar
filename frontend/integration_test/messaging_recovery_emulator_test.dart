/// Stage 10.7: recovery of two hard cases against a real disposable server, after
/// `messaging_emulator_test.dart` (same `DEMO_PASSWORD`, `STAMP` and `LANG_CODE`). The refusals are
/// the server's own; only their timing is arranged by the HTTP client, so no network is cut:
///   - the key of a send already holds another message (`idempotency_conflict`): the words are kept
///     under a new key, never reported as delivered, and go once only when sent again;
///   - the composer is edited while a send is on its way and the shop closes the conversation: the
///     refused words stay whole beside the new ones.
library;

import 'dart:async';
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

import 'marketplace_emulator_test.dart' show call, login, tap, until;
import 'messaging_emulator_test.dart' show get, history, language, shot, tr;
import 'orders_emulator_test.dart' show settle;

const _stamp = String.fromEnvironment('STAMP');
const _password = String.fromEnvironment('DEMO_PASSWORD');
const _mine = 'Mine, whose key was taken $_stamp';
const _other = 'Another message under that key $_stamp';
const _refused = 'Sent just before the shop closed $_stamp';
const _newer = 'Something newer $_stamp';

class _Arranged extends http.BaseClient {
  final _inner = http.Client();
  bool conflicted = false;
  Completer<void>? held;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final body = request is http.Request ? request.body : '';
    if (body.contains(_mine) && !conflicted) {
      conflicted = true;
      // The server stores a different message under the same key first.
      final first = http.Request(request.method, request.url)
        ..headers.addAll(request.headers)
        ..body = jsonEncode({'body': _other});
      // No `expect` here: this runs while the tester is pumping.
      final stored = (await _inner.send(first)).statusCode;
      if (stored != 201) {
        throw StateError('the other message was not stored: $stored');
      }
    }
    if (body.contains(_refused) && held != null) await held!.future;
    return _inner.send(request);
  }
}

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('a taken key and a refusal after the field changed', (
    tester,
  ) async {
    final store = SecureStore();
    const email = 'mb$_stamp@example.test';
    final token = await login(email);
    final artisan = await login('ma$_stamp@example.test');
    final rows =
        ((await get(token, 'messages/conversations/'))['results']
                as List<dynamic>)
            .cast<Map<String, dynamic>>();
    final general =
        rows.firstWhere((r) => r['kind'] == 'shop')['ref'] as String;
    Future<int> count(String text) async =>
        (await history(token, general)).where((m) => m['body'] == text).length;

    final client = _Arranged();
    final session = Session(ApiClient(store: store, client: client), store);
    await session.start();
    await session.login(email, _password);
    await session.setLanguage(language);
    await tester.pumpWidget(DastkarApp(session: session));
    await tester.pump(const Duration(seconds: 1));
    await tap(tester, find.byTooltip(tr(T.chatTitle)));
    final preview = (await history(token, general)).last['body'] as String;
    await tap(tester, find.text(preview));
    await until(tester, find.byType(TextField));

    String composed() =>
        tester.widget<TextField>(find.byType(TextField)).controller!.text;

    Future<void> type(String text) async {
      // enterText alone does not focus a field again after it was unfocused.
      await tester.tap(find.byType(TextField));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.enterText(find.byType(TextField), text);
      await tester.pump(const Duration(milliseconds: 500));
      expect(composed(), text);
    }

    // --- The key holds another message ----------------------------------------------------------
    await type(_mine);
    await tap(tester, find.byIcon(Icons.send));
    await until(tester, find.text(tr(T.chatPendingTitle)));
    expect(find.text(tr(T.chatErrKey)), findsWidgets);
    expect(composed(), _mine, reason: 'the words are kept');
    expect((await count(_mine), await count(_other)), (0, 1));
    final saved = jsonDecode(
      (await store.read('messaging_${session.user!.id}'))!,
    ) as List<dynamic>;
    expect((saved.single as Map)['refused'], false);
    await shot(tester, 'key-conflict');
    await tap(tester, find.text(tr(T.chatSendAgain)));
    for (
      var i = 0;
      i < 40 && session.messaging.pending(false).isNotEmpty;
      i++
    ) {
      await tester.pump(const Duration(milliseconds: 500));
    }
    expect(session.messaging.pending(false), isEmpty);
    expect((await count(_mine), await count(_other)), (1, 1));

    // --- Refused after the field was changed ----------------------------------------------------
    FocusManager.instance.primaryFocus?.unfocus();
    await settle(tester);
    await type('');
    client.held = Completer<void>();
    await type(_refused);
    await tester.tap(find.byIcon(Icons.send));
    await tester.pump(const Duration(milliseconds: 500));
    await type(_newer);
    expect(
      (await call(
        'POST',
        'messages/conversations/$general/close/',
        token: artisan,
        body: {},
      )).$1,
      200,
    );
    client.held!.complete();
    client.held = null;
    await until(tester, find.text(tr(T.chatNotSentTitle)));
    FocusManager.instance.primaryFocus?.unfocus();
    await settle(tester);
    expect(find.text(_refused), findsOneWidget, reason: 'kept whole');
    expect(await count(_refused), 0);
    await shot(tester, 'not-sent');
    expect(
      (await call(
        'POST',
        'messages/conversations/$general/reopen/',
        token: artisan,
        body: {},
      )).$1,
      200,
    );
    await until(tester, find.byType(TextField));
    expect(composed(), _newer, reason: 'what was being written stays');
    await tap(tester, find.text(tr(T.chatSendAgain)));
    for (var i = 0; i < 40 && await count(_refused) == 0; i++) {
      await tester.pump(const Duration(milliseconds: 500));
    }
    expect(await count(_refused), 1);
    expect(await count(_newer), 0, reason: 'never sent without being asked');
    expect(await store.read('messaging_${session.user!.id}'), isNull);
    await session.logout();
    await tester.pumpWidget(const SizedBox());
  });
}
