/// The real Firebase adapter on an Android device, without registering anything: it starts only when the build
/// carries a google-services.json, and answers that notifications are not yet allowed.
///
/// `flutter test integration_test/push_adapter_emulator_test.dart -d <device> --dart-define=FIREBASE_CONFIGURED=true`
/// (omit the define for a build without the file).
library;

import 'package:dastkar/push_firebase.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('the adapter starts exactly when Firebase is configured', (tester) async {
    const configured = bool.fromEnvironment('FIREBASE_CONFIGURED');
    final push = FirebasePush();
    expect(await push.start(), configured);
    if (configured) expect(await push.permitted(), false);
  });
}
