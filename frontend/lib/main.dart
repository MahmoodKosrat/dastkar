import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'l10n.dart';
import 'messages.dart';
import 'push_firebase.dart';
import 'screens/entry.dart';
import 'screens/shell.dart';
import 'session.dart';
import 'storage.dart';
import 'theme.dart';
import 'widgets.dart';

void main() {
  apiBaseUrl; // a release build without an HTTPS address stops here, not at its first request
  final store = SecureStore();
  final session = Session(ApiClient(store: store), store, push: FirebasePush());
  runApp(DastkarApp(session: session));
  session.start();
}

class DastkarApp extends StatefulWidget {
  const DastkarApp({super.key, required this.session});

  final Session session;

  @override
  State<DastkarApp> createState() => _DastkarAppState();
}

class _DastkarAppState extends State<DastkarApp> {
  Session get session => widget.session;

  // Here and not in the signed-in frame: a sign-out made offline is finished at the welcome screen too.
  late final AppLifecycleListener _lifecycle;

  @override
  void initState() {
    super.initState();
    _lifecycle = AppLifecycleListener(onResume: () => session.push.resumed());
  }

  @override
  void dispose() {
    _lifecycle.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: session,
    builder: (context, _) {
      final user = session.user;
      return MaterialApp(
        // The navigation guard: a different person, role or permission set gets
        // a fresh navigator, so no earlier screen stays reachable.
        key: ValueKey(
          '${session.status.name} ${user?.id} ${user?.roles} '
          '${user?.permissions}',
        ),
        debugShowCheckedModeBanner: false,
        onGenerateTitle: (context) => context.tr(T.brand),
        locale: session.language.locale,
        supportedLocales: [for (final l in AppLanguage.values) l.locale],
        localizationsDelegates: appLocalizationsDelegates,
        theme: appTheme(warm: !(user?.isAdmin ?? false)).copyWith(pageTransitionsTheme: RecoveryWarningPages(session)),
        home: switch (session.status) {
          SessionStatus.loading => const _Splash(),
          SessionStatus.offline => _Offline(session: session),
          SessionStatus.signedOut => WelcomeScreen(session: session),
          SessionStatus.signedIn => RoleShell(session: session),
        },
      );
    },
  );
}

class _Splash extends StatelessWidget {
  const _Splash();

  @override
  Widget build(BuildContext context) => Scaffold(
    body: Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        spacing: 24,
        children: [
          const Lozenge(),
          CircularProgressIndicator(semanticsLabel: context.tr(T.loading)),
        ],
      ),
    ),
  );
}

/// A saved session exists but the server cannot be reached to check it.
class _Offline extends StatelessWidget {
  const _Offline({required this.session});

  final Session session;

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Center(
        child: PageBody(
          maxWidth: 440,
          children: [
            MessageState(
              icon: Icons.wifi_off,
              tone: Tone.danger,
              title: context.tr(T.loadFailed),
              text: errorText(context, session.startError!),
              action: context.tr(T.retry),
              onAction: session.start,
            ),
            TextButton(
              onPressed: session.logout,
              child: Text(context.tr(T.logOut)),
            ),
          ],
        ),
      ),
    ),
  );
}
