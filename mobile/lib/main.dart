import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_native_splash/flutter_native_splash.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:intl/date_symbol_data_local.dart';

import 'config/firebase_init.dart';
import 'core/api/api_client.dart';
import 'features/notifications/data/services/notification_service.dart';
import 'app.dart';

// Register background message handler (must be top-level)
@pragma('vm:entry-point')
Future<void> firebaseMessagingBackgroundHandler(RemoteMessage message) async {
  await initializeFirebaseApp();
  if (kDebugMode) debugPrint('Background message: ${message.messageId}');

  // If the message is data-only (no notification payload), show a local
  // notification so the user sees it in the system notification bar.
  // Messages WITH a notification payload are auto-displayed by the OS.
  if (message.notification == null && message.data.isNotEmpty) {
    final plugin = FlutterLocalNotificationsPlugin();

    // Ensure the channel exists (idempotent on Android 8+).
    await plugin
        .resolvePlatformSpecificImplementation<
            AndroidFlutterLocalNotificationsPlugin>()
        ?.createNotificationChannel(const AndroidNotificationChannel(
          'kms_connect_channel',
          'KMS Connect Notifications',
          description: 'Notifications for job applications, chat and updates',
          importance: Importance.high,
        ));

    // Must initialize before calling show() — background isolate has a
    // fresh plugin instance that hasn't been set up yet.
    const androidSettings = AndroidInitializationSettings('@mipmap/ic_launcher');
    const iosSettings = DarwinInitializationSettings();
    await plugin.initialize(
      settings: const InitializationSettings(
        android: androidSettings,
        iOS: iosSettings,
      ),
    );

    final title = message.data['title'] ?? 'KMS Connect';
    final body = message.data['body'] ?? 'Anda memiliki pesan baru';

    await plugin.show(
      id: message.hashCode,
      title: title,
      body: body,
      notificationDetails: const NotificationDetails(
        android: AndroidNotificationDetails(
          'kms_connect_channel',
          'KMS Connect Notifications',
          channelDescription: 'Notifications for job applications, chat and updates',
          importance: Importance.high,
          priority: Priority.high,
        ),
        iOS: DarwinNotificationDetails(),
      ),
      payload: message.data.containsKey('type')
          ? jsonEncode(message.data)
          : null,
    );
  }
}

void main() async {
  final widgetsBinding = WidgetsFlutterBinding.ensureInitialized();

  // Keep the native splash screen visible while we initialise.
  FlutterNativeSplash.preserve(widgetsBinding: widgetsBinding);

  // Prevent google_fonts from downloading fonts at runtime.
  // Fonts are resolved from the theme's textTheme which is cached as a static
  // final — this flag avoids network fetches that cause first-render jank.
  GoogleFonts.config.allowRuntimeFetching = false;

  // Limit the Flutter image cache to prevent excessive memory usage when
  // users scroll through long lists of job/news cards with images.
  // Default is 1000 images / 100 MB — reduced for mobile.
  PaintingBinding.instance.imageCache.maximumSizeBytes = 50 * 1024 * 1024; // 50 MB
  PaintingBinding.instance.imageCache.maximumSize = 200; // max 200 decoded images

  // Nothing below may keep the app on the native splash: every step is
  // guarded and time-boxed so runApp() is always reached.

  // Initialize locale data for intl date formatting (e.g. 'id_ID')
  try {
    await initializeDateFormatting('id_ID', null);
  } catch (e) {
    if (kDebugMode) debugPrint('Date formatting init failed: $e');
  }

  // Initialize API client before Firebase / notifications — FCM registration calls Dio.
  // ApiClient.initialize() builds Dio before any fallible work, so the client
  // is usable even if this throws or times out.
  try {
    await ApiClient().initialize().timeout(const Duration(seconds: 8));
  } catch (e) {
    if (kDebugMode) debugPrint('ApiClient initialization failed: $e');
  }

  // Initialize Firebase
  var firebaseReady = false;
  try {
    await initializeFirebaseApp().timeout(const Duration(seconds: 8));
    // Register background message handler
    FirebaseMessaging.onBackgroundMessage(firebaseMessagingBackgroundHandler);
    firebaseReady = true;
  } catch (e) {
    if (kDebugMode) debugPrint('Firebase initialization failed: $e');
    // Continue without Firebase if initialization fails
  }

  // Set preferred orientations
  try {
    await SystemChrome.setPreferredOrientations([
      DeviceOrientation.portraitUp,
      DeviceOrientation.portraitDown,
    ]);
  } catch (e) {
    if (kDebugMode) debugPrint('Orientation lock failed: $e');
  }

  // All blocking init is done — remove the native splash.
  FlutterNativeSplash.remove();

  runApp(
    const ProviderScope(
      child: MyApp(),
    ),
  );

  // Notification setup shows the OS permission prompt, fetches the FCM token
  // and calls the backend — none of that may delay the first frame, so it
  // runs after runApp() and is never awaited.
  if (firebaseReady) {
    unawaited(
      NotificationService().initialize().catchError((Object e) {
        if (kDebugMode) debugPrint('Notification initialization failed: $e');
      }),
    );
  }
}

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) {
    // A single MaterialApp.router is created inside App().
    // Do NOT wrap it in another MaterialApp here — that creates
    // duplicate Navigators/Overlays and breaks toast visibility.
    return const App();
  }
}
