/// Firebase Cloud Messaging on Android, registered by Firebase installation ID: AndroidManifest.xml turns that on
/// and auto-initialisation off, so Firebase hears of the phone only once the person turns notifications on. The only
/// file that imports Firebase. It needs android/app/google-services.json; without it there is no push.
library;

import 'dart:async';

import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import 'push.dart';

const _patience = Duration(seconds: 30);

class FirebasePush implements PushProvider {
  // Buffered: the tap that started the app is kept until the app listens.
  final _renewed = StreamController<String>();
  final _tapped = StreamController<String>();
  final _received = StreamController<void>();

  @override
  String get platform => 'android';

  @override
  Future<bool> start() async {
    // iOS push waits for Apple signing and a check on a real iPhone.
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return false;
    try {
      await Firebase.initializeApp();
      final messaging = FirebaseMessaging.instance;
      messaging.onRegistered.listen(_renewed.add);
      FirebaseMessaging.onMessage.listen((_) => _received.add(null));
      FirebaseMessaging.onMessageOpenedApp.listen(_open);
      if (await messaging.getInitialMessage() case final first?) _open(first);
      return true;
    } catch (_) {
      return false; // no configuration in this build, or no Google services on the phone
    }
  }

  void _open(RemoteMessage message) {
    if (message.data['ref'] case final String reference) _tapped.add(reference);
  }

  @override
  Future<bool> permitted({bool ask = false}) async {
    final messaging = FirebaseMessaging.instance;
    final settings = ask ? await messaging.requestPermission() : await messaging.getNotificationSettings();
    return settings.authorizationStatus == AuthorizationStatus.authorized ||
        settings.authorizationStatus == AuthorizationStatus.provisional;
  }

  @override
  Future<String> register() async {
    final messaging = FirebaseMessaging.instance;
    final id = Completer<String>();
    final listening = messaging.onRegistered.listen((value) {
      if (!id.isCompleted) id.complete(value);
    });
    try {
      await messaging.register().timeout(_patience);
      return await id.future.timeout(_patience);
    } finally {
      await listening.cancel();
    }
  }

  @override
  // No time limit here: the store limits its own waiting, and must know when the call has really ended.
  Future<void> unregister() => FirebaseMessaging.instance.unregister();

  @override
  Stream<String> get renewed => _renewed.stream;

  @override
  Stream<String> get tapped => _tapped.stream;

  @override
  Stream<void> get received => _received.stream;
}
