import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

/// Xcode does not run here, so the files are read as text: a strings file that
/// the project does not list is not copied into the app.
void main() {
  const languages = ['en', 'ar', 'ckb'];

  test('the photo permission is explained in all three languages', () {
    final texts = <String>[];
    for (final language in languages) {
      final file = File('ios/Runner/$language.lproj/InfoPlist.strings').readAsStringSync();
      final text = RegExp('"NSPhotoLibraryUsageDescription" = "([^"]+)";').firstMatch(file)?[1];
      expect(text, isNotNull, reason: language);
      texts.add(text!);
    }

    expect(texts.toSet(), hasLength(languages.length));
    // Info.plist holds the English text for a phone set to any other language.
    expect(File('ios/Runner/Info.plist').readAsStringSync(), contains(texts.first));
  });

  test('the Xcode project copies them into the app', () {
    final project = File('ios/Runner.xcodeproj/project.pbxproj').readAsStringSync();
    for (final language in languages) {
      expect(project, contains('path = $language.lproj/InfoPlist.strings;'), reason: language);
    }
    final regions = RegExp(r'knownRegions = \(([^)]*)\)').firstMatch(project)![1]!;
    expect(regions.split(',').map((region) => region.trim()), containsAll(languages));
    // The resources of the app, not of its test bundle.
    final resources = RegExp(r'97C146EC1CF9000F007C117D /\* Resources \*/ = \{[^}]*\}').firstMatch(project)![0];
    expect(resources, contains('InfoPlist.strings in Resources'));
  });
}
