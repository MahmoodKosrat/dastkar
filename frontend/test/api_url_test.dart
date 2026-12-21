import 'package:dastkar/api.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  String url(String override, {bool release = true, bool android = false}) =>
      resolveApiUrl(override, release: release, android: android);

  test('a release build talks to the address it was given, over HTTPS only', () {
    expect(url('https://pilot.example.org/api'), 'https://pilot.example.org/api');
    for (final bad in ['', 'http://pilot.example.org/api', 'http://10.0.2.2:8000/api', 'pilot.example.org/api', 'https:///api']) {
      expect(() => url(bad), throwsStateError, reason: bad);
    }
  });

  test('development keeps the computer as its default', () {
    expect(url('', release: false, android: true), 'http://10.0.2.2:8000/api');
    expect(url('', release: false), 'http://127.0.0.1:8000/api');
    expect(url('http://192.168.1.5:8001/api', release: false), 'http://192.168.1.5:8001/api');
  });
}
