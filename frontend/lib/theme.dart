/// The approved identity (docs/ui-design.md).
library;

import 'package:material_ui/material_ui.dart';

abstract final class Palette {
  static const primary = Color(0xFF0F5E5A);
  static const primaryDark = Color(0xFF0A4542);
  static const primarySoft = Color(0xFFE3F0EE);
  static const saffron = Color(0xFFE8A33D);
  static const saffronSoft = Color(0xFFFCF0DA);
  static const ink = Color(0xFF17201F);
  static const muted = Color(0xFF505C5A);
  static const line = Color(0xFFD8DEDC);
  static const warmLine = Color(0xFFEADFC8);
  static const field = Color(0xFF7C8987);
  static const ground = Color(0xFFF5F6F4);
  static const warm = Color(0xFFFDF9F1);
  static const surface = Color(0xFFFFFFFF);
  static const danger = Color(0xFFA8231C);
  static const dangerSoft = Color(0xFFFCEBEA);
  static const success = Color(0xFF196B3C);
  static const successSoft = Color(0xFFE4F3E9);
  static const warning = Color(0xFF7A4E00);
  static const neutralSoft = Color(0xFFE4E8E6);
}

const _body = 'Vazirmatn';

/// The bundled fonts are variable, so the weight axis is set explicitly.
TextStyle _style(
  double size,
  int weight, {
  bool display = false,
  Color? color,
}) => TextStyle(
  fontFamily: display ? 'Fraunces' : _body,
  fontFamilyFallback: display ? const ['NotoNaskhArabic', _body] : const [],
  fontSize: size,
  height: 1.4,
  fontWeight: FontWeight.values[weight ~/ 100 - 1],
  fontVariations: [FontVariation('wght', weight.toDouble())],
  color: color ?? Palette.ink,
);

/// [warm] is the customer app: warm ground and serif headings.
ThemeData appTheme({required bool warm}) {
  final scheme = ColorScheme.fromSeed(seedColor: Palette.primary).copyWith(
    primary: Palette.primary,
    onPrimary: Palette.surface,
    secondary: Palette.saffron,
    onSecondary: Palette.ink,
    surface: Palette.surface,
    onSurface: Palette.ink,
    onSurfaceVariant: Palette.muted,
    outline: Palette.field,
    error: Palette.danger,
  );
  final ground = warm ? Palette.warm : Palette.ground;
  final buttonShape = RoundedRectangleBorder(
    borderRadius: BorderRadius.circular(14),
  );
  const buttonSize = Size(64, 50);
  final buttonText = _style(15, 600);
  OutlineInputBorder border(Color color, [double width = 1]) =>
      OutlineInputBorder(
        borderRadius: BorderRadius.circular(14),
        borderSide: BorderSide(color: color, width: width),
      );

  return ThemeData(
    colorScheme: scheme,
    scaffoldBackgroundColor: ground,
    fontFamily: _body,
    textTheme: TextTheme(
      displaySmall: _style(34, 700, display: warm),
      headlineMedium: _style(28, 700, display: warm),
      titleLarge: _style(21, 700, display: warm),
      titleMedium: _style(17, 700, display: warm),
      bodyLarge: _style(15, 400),
      bodyMedium: _style(15, 400),
      bodySmall: _style(13, 400, color: Palette.muted),
      labelLarge: _style(14, 600),
      labelMedium: _style(13, 600),
      labelSmall: _style(12, 600),
    ),
    appBarTheme: AppBarTheme(
      backgroundColor: warm ? Palette.warm : Palette.surface,
      foregroundColor: Palette.ink,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleTextStyle: _style(warm ? 22 : 18, 700, display: warm),
    ),
    cardTheme: CardThemeData(
      color: Palette.surface,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(warm ? 20 : 16),
        side: BorderSide(color: warm ? Palette.warmLine : Palette.line),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: buttonSize,
        shape: buttonShape,
        textStyle: buttonText,
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: buttonSize,
        shape: buttonShape,
        backgroundColor: Palette.surface,
        side: const BorderSide(color: Palette.primary, width: 1.5),
        textStyle: buttonText,
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(
        minimumSize: const Size(48, 48),
        shape: buttonShape,
        textStyle: buttonText,
      ),
    ),
    inputDecorationTheme: InputDecorationThemeData(
      filled: true,
      fillColor: Palette.surface,
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
      border: border(Palette.field),
      enabledBorder: border(Palette.field),
      focusedBorder: border(Palette.primary, 2),
      errorBorder: border(Palette.danger, 2),
      focusedErrorBorder: border(Palette.danger, 2),
      errorMaxLines: 3,
      helperMaxLines: 3,
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: Palette.surface,
      indicatorColor: Palette.saffronSoft,
      labelTextStyle: WidgetStatePropertyAll(_style(12, 600)),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: Palette.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
    ),
  );
}
