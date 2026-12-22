/// The simulated push service for tests: no Firebase, no phone. It keeps what was asked of it and lets a test
/// deliver a tap, a new installation ID or an arrival.
library;

import 'dart:async';

import 'package:dastkar/push.dart';

class FakePush implements PushProvider {
  FakePush({this.works = true, this.granted = false, this.grantsWhenAsked = true});

  /// False: a build without Firebase configuration, or an iPhone.
  bool works;
  bool granted;
  bool grantsWhenAsked;
  Object? registerError;
  Object? unregisterError;

  /// Whether the push service holds this phone: an unregistration takes it away only when it completes.
  bool registered = false;

  /// Keeps unregister() running, as a slow network does.
  Completer<void>? hold;

  /// The tap that started the app: like the real adapter, it is announced only once the service is started.
  String? launchTap;
  String id = 'fid-phone-000000000001';
  int asks = 0;
  int registrations = 0;
  int unregistrations = 0;

  // Buffered like the real one: a tap that started the app is kept until the app listens.
  final _renewed = StreamController<String>();
  final _tapped = StreamController<String>();
  final _received = StreamController<void>();

  void renew(String next) => _renewed.add(id = next);
  void tap(String ref) => _tapped.add(ref);
  void arrive() => _received.add(null);

  @override
  String get platform => 'android';

  @override
  Future<bool> start() async {
    if (launchTap case final reference?) _tapped.add(reference);
    launchTap = null;
    return works;
  }

  @override
  Future<bool> permitted({bool ask = false}) async {
    if (ask) {
      asks++;
      granted = grantsWhenAsked;
    }
    return granted;
  }

  @override
  Future<String> register() async {
    registrations++;
    if (registerError case final error?) throw error;
    registered = true;
    return id;
  }

  @override
  Future<void> unregister() async {
    unregistrations++;
    if (hold case final running?) await running.future;
    if (unregisterError case final error?) throw error;
    registered = false;
  }

  @override
  Stream<String> get renewed => _renewed.stream;

  @override
  Stream<String> get tapped => _tapped.stream;

  @override
  Stream<void> get received => _received.stream;
}
