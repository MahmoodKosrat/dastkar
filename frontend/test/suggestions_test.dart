/// Category suggestions: what the two screens send, and what they show of the server's answers.
library;

import 'dart:convert';

import 'package:dastkar/l10n.dart';
import 'package:dastkar/models.dart';
import 'package:dastkar/screens/audit.dart';
import 'package:dastkar/screens/suggestions.dart';
import 'package:dastkar/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';

import 'account_test.dart' show fill, submit, typed;
import 'app_test.dart' show phone, tapText;
import 'fakes.dart';
import 'messaging_test.dart' show host;

Map<String, Object?> row(int id, String name, {String status = 'pending', String note = '', String? artisan}) => {
  'id': id,
  'name': name,
  'reason': 'I make $name',
  'status': status,
  'note': note,
  'created_at': '2026-12-24T10:00:00+03:00',
  'decided_at': null,
  'artisan_name': ?artisan,
};

void main() {
  testWidgets('an Artisan sends a suggestion and sees it listed', (tester) async {
    phone(tester);
    final rows = <Map<String, Object?>>[];
    final sent = <Object?>[];
    final session = await fakeSession((request) async {
      if (request.method == 'POST') {
        sent.add(jsonDecode(request.body));
        rows.add(row(1, 'Soap'));
        return json(rows.last, 201);
      }
      return json(page(rows));
    }, user: account(roles: ['customer', 'artisan']));

    await host(tester, session, SuggestionsScreen(session: session));
    expect(find.text(T.sugNone.en), findsOneWidget);
    await fill(tester, T.sugName, 'Soap');
    await fill(tester, T.sugReason, 'I make soap');
    await submit(tester, T.sugSend);

    expect(sent, [
      {'name': 'Soap', 'reason': 'I make soap'},
    ]);
    expect(find.text(T.sugSent.en), findsOneWidget);
    expect(find.text(T.statusPending.en), findsOneWidget);
  });

  testWidgets('a repeated name is explained under the field', (tester) async {
    phone(tester);
    final session = await fakeSession((request) async {
      if (request.method == 'POST') return failure('validation_error', 400, codes: {'name': ['already_suggested']});
      return json(page(const []));
    }, user: account(roles: ['customer', 'artisan']));

    await host(tester, session, SuggestionsScreen(session: session));
    await fill(tester, T.sugName, 'Soap');
    await fill(tester, T.sugReason, 'x');
    await submit(tester, T.sugSend);

    expect(find.text(T.sugDuplicate.en), findsOneWidget);
  });

  testWidgets('a manager approves once, with a note, and is told to add the category', (tester) async {
    phone(tester);
    var status = 'pending';
    final decisions = <http.Request>[];
    final session = await fakeSession((request) async {
      if (request.method == 'POST') {
        decisions.add(request);
        status = 'approved';
        return json(row(4, 'Soap', status: status, artisan: 'Nazdar Ali'));
      }
      return json(page([row(4, 'Soap', status: status, artisan: 'Nazdar Ali')]));
    }, user: account(roles: ['super_admin']));

    await host(tester, session, SuggestionReviewScreen(session: session));
    expect(find.text('${T.sugBy.en}: ${isolated('Nazdar Ali')}'), findsOneWidget);
    await tapText(tester, T.approve.en);
    await fill(tester, T.sugNoteHint, ' Good idea ');
    await tapText(tester, T.approve.en); // the dialog's button is the last one

    expect(decisions.single.url.path, '/api/admin/catalog/suggestions/4/decide/');
    expect(jsonDecode(decisions.single.body), {'decision': 'approved', 'note': 'Good idea'});
    expect(find.text(T.sugAddNext.en), findsOneWidget);
    expect(find.widgetWithText(FilledButton, T.approve.en), findsNothing);
  });

  testWidgets('an Artisan keeps the typed text when sending fails', (tester) async {
    phone(tester);
    var tries = 0;
    final session = await fakeSession((request) async {
      if (request.method != 'POST') return json(page(const []));
      return switch (++tries) {
        1 => throw http.ClientException('offline'),
        2 => failure('validation_error', 400, codes: {'reason': ['max_length']}),
        _ => json(row(1, 'Soap'), 201),
      };
    }, user: account(roles: ['customer', 'artisan']));

    await host(tester, session, SuggestionsScreen(session: session));
    await fill(tester, T.sugName, 'Soap');
    await fill(tester, T.sugReason, 'I make soap');
    for (final said in [T.offline, T.tooLong]) {
      await submit(tester, T.sugSend);
      expect(find.text(said.en), findsOneWidget);
      expect((typed(tester, T.sugName), typed(tester, T.sugReason)), ('Soap', 'I make soap'));
    }
    await submit(tester, T.sugSend);
    expect((typed(tester, T.sugName), typed(tester, T.sugReason)), ('', ''));
  });

  testWidgets('rejecting needs a reason: nothing is sent without one', (tester) async {
    phone(tester);
    final sent = <Object?>[];
    final session = await fakeSession((request) async {
      if (request.method != 'POST') return json(page([row(4, 'Soap')]));
      sent.add(jsonDecode(request.body));
      return json(row(4, 'Soap', status: 'rejected'));
    }, user: account(roles: ['super_admin']));

    await host(tester, session, SuggestionReviewScreen(session: session));
    await tapText(tester, T.reject.en);
    await submit(tester, T.reject);
    expect(find.text(T.required.en), findsOneWidget);
    await fill(tester, T.sugRejectHint, '   ');
    await submit(tester, T.reject);
    expect(sent, isEmpty);

    await fill(tester, T.sugRejectHint, ' Candles covers it ');
    await submit(tester, T.reject);
    expect(sent, [
      {'decision': 'rejected', 'note': 'Candles covers it'},
    ]);
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('a manager keeps the typed reason when the request fails', (tester) async {
    phone(tester);
    var tries = 0;
    final notes = <Object?>[];
    final session = await fakeSession((request) async {
      if (request.method != 'POST') return json(page([row(4, 'Soap')]));
      notes.add((jsonDecode(request.body) as Map)['note']);
      return switch (++tries) {
        1 => throw http.ClientException('offline'),
        2 => failure('validation_error', 400, codes: {'note': ['max_length']}),
        _ => json(row(4, 'Soap', status: 'rejected')),
      };
    }, user: account(roles: ['super_admin']));

    await host(tester, session, SuggestionReviewScreen(session: session));
    await tapText(tester, T.reject.en);
    await fill(tester, T.sugRejectHint, 'A long reason');
    for (final said in [T.offline, T.tooLong]) {
      await submit(tester, T.reject);
      expect(find.text(said.en), findsOneWidget);
      expect(typed(tester, T.sugRejectHint), 'A long reason');
    }
    await submit(tester, T.reject);
    expect(notes, ['A long reason', 'A long reason', 'A long reason']);
    expect(find.byType(AlertDialog), findsNothing);
  });

  testWidgets('answered by someone else: the note stays, and closing reads the list again', (tester) async {
    phone(tester);
    var status = 'pending';
    final session = await fakeSession((request) async {
      if (request.method != 'POST') return json(page([row(4, 'Soap', status: status)]));
      status = 'rejected';
      return failure('validation_error', 400, codes: {'decision': ['already_decided']});
    }, user: account(roles: ['super_admin']));

    await host(tester, session, SuggestionReviewScreen(session: session));
    await tapText(tester, T.approve.en);
    await fill(tester, T.sugNoteHint, 'Mine');
    await tapText(tester, T.approve.en);
    expect(find.text(T.sugDecided.en), findsOneWidget);
    expect(typed(tester, T.sugNoteHint), 'Mine');
    await tapText(tester, T.cancel.en);
    expect(find.text(T.statusRejected.en), findsOneWidget);
    expect(find.text(T.sugAddNext.en), findsNothing);
  });

  testWidgets('what people wrote keeps its own direction inside the other language', (tester) async {
    phone(tester);
    final session = await fakeSession(
      (request) async => json(page([row(1, 'Soap', status: 'rejected', note: 'We have it.', artisan: 'Nazdar Ali')])),
      user: account(roles: ['super_admin'], language: 'ar'),
      language: 'ar',
    );
    await host(tester, session, SuggestionReviewScreen(session: session));
    final written = [isolated('Soap'), isolated('I make Soap'), '${T.sugNote.ar}: ${isolated('We have it.')}', '${T.sugBy.ar}: ${isolated('Nazdar Ali')}'];
    for (final text in written) {
      expect(find.text(text), findsOneWidget, reason: text);
    }
  });

  testWidgets('leaving the box with Back after a lost answer reads the list again', (tester) async {
    phone(tester);
    var status = 'pending';
    final session = await fakeSession((request) async {
      if (request.method != 'POST') return json(page([row(4, 'Soap', status: status)]));
      status = 'approved'; // the server took it, but the answer never arrived
      throw http.ClientException('lost');
    }, user: account(roles: ['super_admin']));

    await host(tester, session, SuggestionReviewScreen(session: session));
    await tapText(tester, T.approve.en);
    await tapText(tester, T.approve.en);
    expect(find.text(T.offline.en), findsOneWidget);
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.text(T.statusApproved.en), findsOneWidget);
    expect(find.text(T.sugAddNext.en), findsNothing);
  });

  testWidgets('an Artisan whose answer was lost sees the stored suggestion on trying again', (tester) async {
    phone(tester);
    final rows = <Map<String, Object?>>[];
    final session = await fakeSession((request) async {
      if (request.method != 'POST') return json(page(rows));
      if (rows.isEmpty) {
        rows.add(row(1, 'Soap'));
        throw http.ClientException('lost');
      }
      return failure('validation_error', 400, codes: {'name': ['already_suggested']});
    }, user: account(roles: ['customer', 'artisan']));

    await host(tester, session, SuggestionsScreen(session: session));
    await fill(tester, T.sugName, 'Soap');
    await fill(tester, T.sugReason, 'I make soap');
    await submit(tester, T.sugSend);
    await submit(tester, T.sugSend);
    expect(find.text(T.sugDuplicate.en), findsOneWidget);
    expect(find.text(T.statusPending.en), findsOneWidget);
    expect(typed(tester, T.sugName), 'Soap');
  });

  testWidgets('the audit log shows a suggestion and its note in their own direction', (tester) async {
    phone(tester);
    final entry = AuditEntry.fromJson({
      'id': 1,
      'action': 'category_suggestion_decided',
      'actor': {'id': 1, 'email': 'boss@example.com'},
      'target': null,
      'object_type': 'categorysuggestion',
      'object_id': 4,
      'changes': {'suggestion': 'Soap', 'status': ['pending', 'rejected'], 'reason': 'We have it.'},
      'created_at': '2026-12-24T10:00:00+03:00',
    });
    await tester.pumpWidget(MaterialApp(
      locale: const Locale('en'),
      localizationsDelegates: appLocalizationsDelegates,
      supportedLocales: [for (final l in AppLanguage.values) l.locale],
      home: Scaffold(body: AuditTile(entry)),
    ));
    expect(find.text('${T.sugName.en}: ${isolated('Soap')}'), findsOneWidget);
    expect(find.text('${T.auditReason.en}: ${isolated('We have it.')}'), findsOneWidget);
  });

  testWidgets('the Arabic screen reads right to left', (tester) async {
    phone(tester);
    final session = await fakeSession(
      (request) async => json(page([row(1, 'Soap')])),
      user: account(roles: ['customer', 'artisan'], language: 'ar'),
      language: 'ar',
    );
    await host(tester, session, SuggestionsScreen(session: session));
    expect(find.text(T.sugTitle.ar), findsOneWidget);
    expect(Directionality.of(tester.element(find.byType(AppField).first)), TextDirection.rtl);
  });
}
