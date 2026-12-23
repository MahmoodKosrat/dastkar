/// Shared building blocks.
library;

import 'dart:async';
import 'dart:ui' show Codec, ImmutableBuffer;

import 'package:flutter/foundation.dart' show SynchronousFuture;

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'catalog_icons.dart';
import 'l10n.dart';
import 'messages.dart';
import 'models.dart';
import 'session.dart';
import 'theme.dart';

// --- Brand ------------------------------------------------------------------

/// A stepped kilim lozenge. A proposal, not a registered mark.
class Lozenge extends StatelessWidget {
  const Lozenge({super.key, this.size = 96});

  final double size;

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: CustomPaint(size: Size.square(size), painter: _LozengePainter()),
  );
}

class _LozengePainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 96);
    Path polygon(List<double> xy) {
      final path = Path()..moveTo(xy[0], xy[1]);
      for (var i = 2; i < xy.length; i += 2) {
        path.lineTo(xy[i], xy[i + 1]);
      }
      return path..close();
    }

    Paint fill(Color color) => Paint()..color = color;
    canvas.drawPath(
      polygon([48, 2, 94, 48, 48, 94, 2, 48]),
      fill(Palette.primaryDark),
    );
    canvas.drawPath(
      polygon([
        48,
        22,
        56,
        22,
        56,
        31,
        65,
        31,
        65,
        40,
        74,
        40,
        74,
        56,
        65,
        56,
        65,
        65,
        56,
        65,
        56,
        74,
        40,
        74,
        40,
        65,
        31,
        65,
        31,
        56,
        22,
        56,
        22,
        40,
        31,
        40,
        31,
        31,
        40,
        31,
        40,
        22,
      ]),
      fill(Palette.saffron),
    );
    canvas.drawPath(
      polygon([48, 34, 62, 48, 48, 62, 34, 48]),
      fill(Palette.primaryDark),
    );
    canvas.drawPath(
      polygon([48, 42, 54, 48, 48, 54, 42, 48]),
      fill(Palette.surface),
    );
  }

  @override
  bool shouldRepaint(_LozengePainter oldDelegate) => false;
}

/// The woven diamond band under customer headers.
class KilimBand extends StatelessWidget implements PreferredSizeWidget {
  const KilimBand({super.key});

  @override
  Size get preferredSize => const Size.fromHeight(14);

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: CustomPaint(
      size: const Size(double.infinity, 14),
      painter: _KilimPainter(),
    ),
  );
}

class _KilimPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    canvas.clipRect(Offset.zero & size);
    canvas.drawRect(Offset.zero & size, Paint()..color = Palette.primaryDark);
    final paint = Paint()..color = Palette.saffron;
    const step = 14.0;
    for (var x = 0.0; x < size.width; x += step) {
      for (final top in [true, false]) {
        final edge = top ? 0.0 : size.height;
        canvas.drawPath(
          Path()
            ..moveTo(x, edge)
            ..lineTo(x + step, edge)
            ..lineTo(x + step / 2, size.height / 2)
            ..close(),
          paint,
        );
      }
    }
  }

  @override
  bool shouldRepaint(_KilimPainter oldDelegate) => false;
}

class _LatticePainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    canvas.clipRect(Offset.zero & size);
    final paint = Paint()
      ..color = const Color(0x12FFFFFF)
      ..strokeWidth = 1.5;
    for (var x = -size.height; x < size.width + size.height; x += 34) {
      canvas.drawLine(
        Offset(x, 0),
        Offset(x + size.height, size.height),
        paint,
      );
      canvas.drawLine(
        Offset(x, size.height),
        Offset(x + size.height, 0),
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(_LatticePainter oldDelegate) => false;
}

/// A teal panel with a faint woven lattice.
class HeroPanel extends StatelessWidget {
  const HeroPanel({super.key, required this.children, this.padding = 24});

  final List<Widget> children;
  final double padding;

  @override
  Widget build(BuildContext context) => ColoredBox(
    color: Palette.primary,
    child: CustomPaint(
      painter: _LatticePainter(),
      child: Padding(
        padding: EdgeInsets.all(padding),
        child: SizedBox(
          width: double.infinity,
          child: DefaultTextStyle.merge(
            style: const TextStyle(color: Palette.surface),
            textAlign: TextAlign.center,
            child: Column(spacing: 10, children: children),
          ),
        ),
      ),
    ),
  );
}

/// A teal card with a stitched inner edge.
class FeatureCard extends StatelessWidget {
  const FeatureCard({
    super.key,
    required this.title,
    required this.text,
    this.badge,
  });

  final String title;
  final String text;
  final Widget? badge;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: Palette.primary,
        borderRadius: BorderRadius.circular(20),
      ),
      padding: const EdgeInsets.all(6),
      child: CustomPaint(
        painter: _StitchPainter(),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 8,
            children: [
              ?badge,
              Text(
                title,
                style: styles.titleLarge?.copyWith(color: Palette.surface),
              ),
              Text(
                text,
                style: styles.bodyMedium?.copyWith(color: Palette.primarySoft),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _StitchPainter extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = Palette.saffron
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.2;
    final outline = Path()
      ..addRRect(
        RRect.fromRectAndRadius(Offset.zero & size, const Radius.circular(15)),
      );
    for (final metric in outline.computeMetrics()) {
      for (var d = 0.0; d < metric.length; d += 9) {
        canvas.drawPath(metric.extractPath(d, d + 5), paint);
      }
    }
  }

  @override
  bool shouldRepaint(_StitchPainter oldDelegate) => false;
}

// --- Layout -------------------------------------------------------------------

/// A scrolling column that stays readable on wide screens.
class PageBody extends StatelessWidget {
  const PageBody({
    super.key,
    required this.children,
    this.maxWidth = 560,
    this.padding = 20,
    this.physics,
  });

  final List<Widget> children;
  final double maxWidth;
  final double padding;
  final ScrollPhysics? physics;

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
    physics: physics,
    padding: EdgeInsets.all(padding),
    child: Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 14,
          children: children,
        ),
      ),
    ),
  );
}

class Section extends StatelessWidget {
  const Section({super.key, required this.children, this.title});

  final String? title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Card(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: [
          if (title != null)
            Text(title!, style: Theme.of(context).textTheme.titleMedium),
          ...children,
        ],
      ),
    ),
  );
}

/// A count with its name and, when it leads somewhere, where a tap goes.
typedef Stat = ({String label, String value, Tone tone, VoidCallback? onTap});

/// Counts in even columns, as many as fit at the person's text size.
class StatGrid extends StatelessWidget {
  const StatGrid(this.stats, {super.key});

  final List<Stat> stats;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
    Widget tile(Stat s) => Material(
      color: Palette.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12), side: const BorderSide(color: Palette.line)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: s.onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              FittedBox(
                fit: BoxFit.scaleDown,
                alignment: AlignmentDirectional.centerStart,
                child: Text(s.value, style: styles.titleLarge?.copyWith(color: s.tone.strong)),
              ),
              Text(s.label, style: styles.bodySmall),
            ],
          ),
        ),
      ),
    );
    return LayoutBuilder(
      builder: (context, box) {
        var columns = (box.maxWidth / (108 * scale)).floor().clamp(1, 4);
        // Four counts read better as two pairs than as three and one.
        if (columns > 2 && stats.length % columns == 1 && stats.length % (columns - 1) != 1) columns--;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 8,
          children: [
            for (var i = 0; i < stats.length; i += columns)
              IntrinsicHeight(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 8,
                  children: [
                    for (var j = i; j < i + columns; j++)
                      Expanded(child: j < stats.length ? tile(stats[j]) : const SizedBox()),
                  ],
                ),
              ),
          ],
        );
      },
    );
  }
}

/// Filter chips on one scrolling line. A choice made elsewhere (an overview card) is brought into view.
class ChipRow extends StatefulWidget {
  const ChipRow({super.key, required this.children});

  final List<Widget> children;

  @override
  State<ChipRow> createState() => _ChipRowState();
}

class _ChipRowState extends State<ChipRow> {
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      void visit(Element element) {
        if (element.widget case ChoiceChip(selected: true)) {
          _scroll.position.ensureVisible(element.renderObject!, alignment: 0.5);
        } else {
          element.visitChildren(visit);
        }
      }

      if (mounted && _scroll.hasClients) context.visitChildElements(visit);
    });
  }

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
    controller: _scroll,
    scrollDirection: Axis.horizontal,
    child: Row(spacing: 8, children: widget.children),
  );
}

enum Tone {
  teal(Palette.primary, Palette.primarySoft),
  saffron(Palette.warning, Palette.saffronSoft),
  danger(Palette.danger, Palette.dangerSoft),
  success(Palette.success, Palette.successSoft),
  neutral(Palette.muted, Palette.neutralSoft);

  const Tone(this.strong, this.soft);

  final Color strong;
  final Color soft;
}

class Medal extends StatelessWidget {
  const Medal(this.icon, {super.key, this.tone = Tone.teal});

  final IconData icon;
  final Tone tone;

  @override
  Widget build(BuildContext context) => Container(
    width: 56,
    height: 56,
    decoration: BoxDecoration(
      color: tone.soft,
      borderRadius: BorderRadius.circular(18),
    ),
    child: Icon(icon, color: tone.strong, size: 28),
  );
}

class InfoCard extends StatelessWidget {
  const InfoCard({
    super.key,
    required this.icon,
    required this.title,
    required this.text,
    this.tone = Tone.teal,
    this.trailing,
    this.onTap,
  });

  final IconData icon;
  final String title;
  final String text;
  final Tone tone;
  final Widget? trailing;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Row(
            spacing: 14,
            children: [
              Medal(icon, tone: tone),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(title, style: styles.titleMedium),
                    Text(text, style: styles.bodySmall),
                  ],
                ),
              ),
              if (trailing != null)
                // Long translations wrap instead of pushing the row wider.
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 104),
                  child: trailing,
                )
              else if (onTap != null)
                const Icon(Icons.arrow_forward),
            ],
          ),
        ),
      ),
    );
  }
}

/// The categories guests can see, from the server. Shows nothing while loading
/// or when the server cannot be reached, so the screen around it stays usable.
class CategoryGrid extends StatefulWidget {
  const CategoryGrid({super.key, required this.api, this.heading, this.onTap})
    : compact = false;

  /// Four categories in one row, for the welcome screen.
  const CategoryGrid.compact({super.key, required this.api})
    : compact = true,
      heading = null,
      onTap = null;

  final ApiClient api;
  final bool compact;

  /// Makes the tiles tappable (browse that category).
  final void Function(PublicCategory category)? onTap;

  /// Shown above the tiles, only when there are tiles.
  final String? heading;

  @override
  State<CategoryGrid> createState() => _CategoryGridState();
}

class _CategoryGridState extends State<CategoryGrid> {
  List<PublicCategory> _items = const [];
  String? _loaded;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final language = context.appLanguage.code;
    if (language != _loaded) {
      _loaded = language;
      _load(language);
    }
  }

  Future<void> _load(String language) async {
    try {
      final items = await widget.api.publicCategories(language);
      if (mounted && language == _loaded) setState(() => _items = items);
    } on ApiError {
      if (mounted) setState(() => _items = const []);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_items.isEmpty) return const SizedBox.shrink();
    final items = widget.compact ? _items.take(4).toList() : _items;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        if (widget.heading != null)
          Text(widget.heading!, style: Theme.of(context).textTheme.titleMedium),
        LayoutBuilder(
          builder: (context, box) {
            final columns = widget.compact ? 4 : 3;
            final width = (box.maxWidth - 10 * (columns - 1)) / columns;
            return Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                for (final category in items)
                  SizedBox(
                    width: width,
                    child: Card(
                      clipBehavior: Clip.antiAlias,
                      child: InkWell(
                        onTap: widget.onTap == null ? null : () => widget.onTap!(category),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 6,
                            vertical: 12,
                          ),
                          child: Column(
                            spacing: 6,
                            children: [
                              Icon(iconFor(category.icon), color: Palette.primary),
                              Text(
                                category.name,
                                textAlign: TextAlign.center,
                                style: Theme.of(context).textTheme.labelSmall,
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
              ],
            );
          },
        ),
      ],
    );
  }
}

// --- Messages and states ------------------------------------------------------

class Notice extends StatelessWidget {
  const Notice(this.text, {super.key, this.tone = Tone.teal, this.icon});

  const Notice.error(this.text, {super.key})
    : tone = Tone.danger,
      icon = Icons.error_outline;

  const Notice.success(this.text, {super.key})
    : tone = Tone.success,
      icon = Icons.check_circle_outline;

  final String text;
  final Tone tone;
  final IconData? icon;

  @override
  Widget build(BuildContext context) => Semantics(
    liveRegion: true,
    child: Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: tone.soft,
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 10,
        children: [
          Icon(icon ?? Icons.info_outline, color: tone.strong, size: 20),
          Expanded(
            child: Text(
              text,
              style: Theme.of(context).textTheme.labelLarge
                  ?.copyWith(color: tone.strong),
            ),
          ),
        ],
      ),
    ),
  );
}

class MessageState extends StatelessWidget {
  const MessageState({
    super.key,
    required this.icon,
    required this.title,
    this.text,
    this.action,
    this.onAction,
    this.tone = Tone.teal,
  });

  final IconData icon;
  final String title;
  final String? text;
  final String? action;
  final VoidCallback? onAction;
  final Tone tone;

  @override
  Widget build(BuildContext context) => Section(
    children: [
      Center(child: Medal(icon, tone: tone)),
      Text(
        title,
        textAlign: TextAlign.center,
        style: Theme.of(context).textTheme.titleMedium,
      ),
      if (text != null) Text(text!, textAlign: TextAlign.center),
      if (action != null)
        Center(
          child: OutlinedButton(onPressed: onAction, child: Text(action!)),
        ),
    ],
  );
}

/// A failed load, with the matching explanation and a way forward.
class ErrorState extends StatelessWidget {
  const ErrorState(this.error, {super.key, required this.onRetry});

  final ApiError error;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) => switch (error.code) {
    'permission_denied' => MessageState(
      icon: Icons.lock_outline,
      tone: Tone.saffron,
      title: context.tr(T.noPermission),
      text: context.tr(T.noPermissionSub),
    ),
    'not_found' => MessageState(
      icon: Icons.person_off_outlined,
      tone: Tone.neutral,
      title: context.tr(T.notFound),
    ),
    _ => MessageState(
      icon: Icons.warning_amber_outlined,
      tone: Tone.danger,
      title: context.tr(T.loadFailed),
      text: errorText(context, error),
      action: context.tr(T.retry),
      onAction: onRetry,
    ),
  };
}

class Skeleton extends StatelessWidget {
  const Skeleton({super.key, this.cards = 3});

  final int cards;

  @override
  Widget build(BuildContext context) => Semantics(
    label: context.tr(T.loading),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        for (var i = 0; i < cards; i++)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 10,
                children: [
                  for (final width in [0.6, 0.85])
                    FractionallySizedBox(
                      widthFactor: width,
                      child: Container(
                        height: 14,
                        decoration: BoxDecoration(
                          color: Palette.neutralSoft,
                          borderRadius: BorderRadius.circular(7),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
      ],
    ),
  );
}

/// Loads a value and shows the loading, error and content states.
/// Change [key] to load again from scratch.
class Loader<V> extends StatefulWidget {
  const Loader({
    super.key,
    required this.session,
    required this.load,
    required this.builder,
  });

  final Session session;
  final Future<V> Function() load;
  final Widget Function(BuildContext context, V value, VoidCallback reload)
  builder;

  @override
  State<Loader<V>> createState() => _LoaderState<V>();
}

class _LoaderState<V> extends State<Loader<V>> {
  V? _value;
  ApiError? _error;
  int _request = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final request = ++_request;
    setState(() => _error = null);
    try {
      final value = await widget.load();
      if (mounted && request == _request) setState(() => _value = value);
    } on ApiError catch (error) {
      if (!mounted || request != _request) return;
      setState(() => _error = error);
      // A refusal can mean this person's permissions have changed.
      if (error.code == 'permission_denied') {
        unawaited(widget.session.refreshUser());
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) return ErrorState(_error!, onRetry: _load);
    final value = _value;
    return value == null
        ? const Skeleton()
        : widget.builder(context, value, _load);
  }
}

// --- Controls -----------------------------------------------------------------

/// A primary button that shows progress and cannot be pressed twice.
class BusyButton extends StatelessWidget {
  const BusyButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.busy = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final bool busy;

  @override
  Widget build(BuildContext context) => FilledButton(
    onPressed: busy ? null : onPressed,
    child: busy
        ? SizedBox.square(
            dimension: 20,
            child: CircularProgressIndicator(
              strokeWidth: 2.5,
              semanticsLabel: context.tr(T.loading),
            ),
          )
        : Text(label),
  );
}

/// Turns Arabic-Indic digits into the Western digits the API accepts.
class WesternDigits extends TextInputFormatter {
  const WesternDigits();

  static String convert(String text) => String.fromCharCodes(
    text.runes.map(
      (r) => switch (r) {
        >= 0x0660 && <= 0x0669 => r - 0x0660 + 0x30,
        >= 0x06F0 && <= 0x06F9 => r - 0x06F0 + 0x30,
        _ => r,
      },
    ),
  );

  @override
  TextEditingValue formatEditUpdate(
    TextEditingValue oldValue,
    TextEditingValue newValue,
  ) => newValue.copyWith(text: convert(newValue.text));
}

/// A text field with its label above it. [latin] keeps emails, phone numbers
/// and passwords left to right, aligned to the reading start.
class AppField extends StatefulWidget {
  const AppField({
    super.key,
    required this.label,
    required this.controller,
    this.icon,
    this.validator,
    this.errorText,
    this.helper,
    this.hint,
    this.latin = false,
    this.secret = false,
    this.westernDigits = false,
    this.keyboard,
    this.autofill,
    this.onChanged,
    this.onSubmitted,
    this.maxLines = 1,
  });

  final String label;
  final int maxLines;
  final TextEditingController controller;
  final IconData? icon;
  final String? Function(String?)? validator;
  final String? errorText;
  final String? helper;
  final String? hint;
  final bool latin;
  final bool secret;

  /// Arabic-Indic digits become Western ones as they are typed, as in a phone number.
  final bool westernDigits;
  final TextInputType? keyboard;
  final Iterable<String>? autofill;
  final ValueChanged<String>? onChanged;
  final VoidCallback? onSubmitted;

  @override
  State<AppField> createState() => _AppFieldState();
}

class _AppFieldState extends State<AppField> {
  bool _hidden = true;

  @override
  Widget build(BuildContext context) {
    final rtl = Directionality.of(context) == TextDirection.rtl;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 6,
      children: [
        ExcludeSemantics(
          child: Text(
            widget.label,
            style: Theme.of(context).textTheme.labelLarge,
          ),
        ),
        Semantics(
          label: widget.label,
          child: TextFormField(
            controller: widget.controller,
            validator: widget.validator,
            obscureText: widget.secret && _hidden,
            enableSuggestions: !widget.secret,
            autocorrect: false,
            keyboardType: widget.maxLines > 1
                ? TextInputType.multiline
                : widget.keyboard,
            minLines: widget.maxLines > 1 ? (widget.maxLines < 3 ? widget.maxLines : 3) : null,
            maxLines: widget.secret ? 1 : widget.maxLines,
            autofillHints: widget.autofill,
            inputFormatters: widget.westernDigits || widget.keyboard == TextInputType.phone
                ? const [WesternDigits()]
                : null,
            textDirection: widget.latin ? TextDirection.ltr : null,
            textAlign: widget.latin && rtl ? TextAlign.right : TextAlign.start,
            onChanged: widget.onChanged,
            onFieldSubmitted: (_) => widget.onSubmitted?.call(),
            decoration: InputDecoration(
              errorText: widget.errorText,
              helperText: widget.helper,
              hintText: widget.hint,
              hintTextDirection: widget.latin ? TextDirection.ltr : null,
              prefixIcon: widget.icon == null ? null : Icon(widget.icon),
              suffixIcon: !widget.secret
                  ? null
                  : IconButton(
                      tooltip: context.tr(
                        _hidden ? T.showPassword : T.hidePassword,
                      ),
                      onPressed: () => setState(() => _hidden = !_hidden),
                      icon: Icon(
                        _hidden
                            ? Icons.visibility_outlined
                            : Icons.visibility_off_outlined,
                      ),
                    ),
            ),
          ),
        ),
      ],
    );
  }
}

/// Closes the page [context] is on, also when another page was opened over it while it waited (the recovery warning
/// offers one from every page): a plain pop would close that one and leave this page stuck. For every close that
/// follows an `await`.
void closePage<T extends Object?>(BuildContext context, [T? result]) {
  final route = ModalRoute.of(context)!;
  final navigator = Navigator.of(context);
  route.isCurrent ? navigator.pop(result) : navigator.removeRoute(route, result);
}

/// [next] in the place of the page [context] is on, with the same care as [closePage].
Future<T?> replacePage<T extends Object?>(BuildContext context, Route<T> next) {
  final route = ModalRoute.of(context)!;
  final navigator = Navigator.of(context);
  if (route.isCurrent) return navigator.pushReplacement<T, Object?>(next);
  navigator.replace(oldRoute: route, newRoute: next);
  return next.popped;
}

/// The 8 digits of an emailed code, typed in any digits, with spaces or without.
class CodeField extends StatelessWidget {
  const CodeField({super.key, required this.controller, this.errorText});

  final TextEditingController controller;
  final String? errorText;

  /// What the server takes: the field's text in Western digits.
  static String digits(String text) => WesternDigits.convert(text).replaceAll(RegExp(r'\s'), '');

  @override
  Widget build(BuildContext context) => AppField(
    label: context.tr(T.codeLabel),
    controller: controller,
    icon: Icons.pin_outlined,
    latin: true,
    westernDigits: true,
    keyboard: TextInputType.number,
    autofill: const [AutofillHints.oneTimeCode],
    helper: context.tr(T.codeHelp),
    validator: (v) => RegExp(r'^[0-9]{8}$').hasMatch(digits(v ?? '')) ? null : context.tr(T.codeFormat),
    errorText: errorText,
  );
}

class LanguagePicker extends StatelessWidget {
  const LanguagePicker({
    super.key,
    required this.value,
    required this.onChanged,
    this.onDark = false,
  });

  final AppLanguage value;
  final ValueChanged<AppLanguage>? onChanged;
  final bool onDark;

  @override
  Widget build(BuildContext context) => SegmentedButton<AppLanguage>(
    showSelectedIcon: false,
    style: SegmentedButton.styleFrom(
      minimumSize: const Size(48, 48),
      foregroundColor: onDark ? Palette.surface : Palette.primary,
      selectedForegroundColor: onDark ? Palette.ink : Palette.surface,
      selectedBackgroundColor: onDark ? Palette.saffron : Palette.primary,
    ),
    segments: [
      for (final language in AppLanguage.values)
        ButtonSegment(value: language, label: Text(language.label)),
    ],
    selected: {value},
    onSelectionChanged: onChanged == null
        ? null
        : (selected) => onChanged!(selected.first),
  );
}

/// Asks before an action. Returns true only if it was confirmed.
Future<bool> confirm(
  BuildContext context, {
  required String title,
  required String action,
  required String keep,
  String? subject,
  String? text,
  List<String> points = const [],
  String? warning,
  IconData icon = Icons.help_outline,
  bool destructive = true,
}) async {
  final result = await showDialog<bool>(
    context: context,
    builder: (context) => AlertDialog(
      icon: Center(
        child: Medal(icon, tone: destructive ? Tone.danger : Tone.saffron),
      ),
      title: Text(title, textAlign: TextAlign.center),
      content: SizedBox(
        width: 400,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 10,
            children: [
              if (subject != null)
                Text(
                  subject,
                  textDirection: TextDirection.ltr,
                  textAlign: TextAlign.center,
                ),
              if (text != null) Text(text, textAlign: TextAlign.center),
              for (final point in points)
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 8,
                  children: [
                    const Text('•'),
                    Expanded(child: Text(point)),
                  ],
                ),
              if (warning != null)
                Notice(
                  warning,
                  tone: Tone.saffron,
                  icon: Icons.warning_amber_outlined,
                ),
              FilledButton(
                style: destructive
                    ? FilledButton.styleFrom(backgroundColor: Palette.danger)
                    : null,
                onPressed: () => Navigator.pop(context, true),
                child: Text(action),
              ),
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: Text(keep),
              ),
            ],
          ),
        ),
      ),
    ),
  );
  return result ?? false;
}

// --- Accounts -----------------------------------------------------------------

class Tag extends StatelessWidget {
  const Tag(this.label, {super.key, this.tone = Tone.teal, this.icon});

  final String label;
  final Tone tone;
  final IconData? icon;

  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
    decoration: BoxDecoration(
      color: tone.soft,
      borderRadius: BorderRadius.circular(99),
    ),
    child: Row(
      mainAxisSize: MainAxisSize.min,
      spacing: 5,
      children: [
        if (icon != null) Icon(icon, size: 14, color: tone.strong),
        Flexible(
          child: Text(
            label,
            style: Theme.of(context).textTheme.labelMedium
                ?.copyWith(color: tone.strong),
          ),
        ),
      ],
    ),
  );
}

T roleLabel(String role) => switch (role) {
  'artisan' => T.artisan,
  'driver' => T.driver,
  'admin' => T.admin,
  'super_admin' => T.superAdmin,
  _ => T.customer,
};

class RoleTags extends StatelessWidget {
  const RoleTags(this.account, {super.key});

  final Account account;

  @override
  Widget build(BuildContext context) => Wrap(
    spacing: 6,
    runSpacing: 6,
    children: [
      for (final role in account.roles) Tag(context.tr(roleLabel(role))),
    ],
  );
}

/// Status is shown with a symbol and a word, never colour alone.
class StatusTag extends StatelessWidget {
  const StatusTag(this.status, {super.key});

  final String status;

  @override
  Widget build(BuildContext context) {
    final (label, tone, icon) = switch (status) {
      'inactive' => (T.inactive, Tone.neutral, Icons.circle_outlined),
      'suspended' => (T.suspended, Tone.saffron, Icons.pause),
      'deleted' => (T.deleted, Tone.danger, Icons.close),
      _ => (T.active, Tone.success, Icons.check),
    };
    return Tag(context.tr(label), tone: tone, icon: icon);
  }
}

class Avatar extends StatelessWidget {
  const Avatar(this.account, {super.key, this.radius = 22});

  final Account account;
  final double radius;

  @override
  Widget build(BuildContext context) => ExcludeSemantics(
    child: CircleAvatar(
      radius: radius,
      backgroundColor: Palette.saffronSoft,
      foregroundColor: Palette.warning,
      child: Text(
        account.initial,
        style: TextStyle(fontSize: radius * 0.8, fontWeight: FontWeight.w700),
      ),
    ),
  );
}

/// An email, phone number or other value that always reads left to right.
class Latin extends StatelessWidget {
  const Latin(this.value, {super.key, this.style});

  final String value;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) => Text(ltr(value), style: style);
}

String formatDate(DateTime date) {
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(date.day)}/${two(date.month)}/${date.year}';
}

String formatDateTime(DateTime date) {
  String two(int n) => n.toString().padLeft(2, '0');
  return '${formatDate(date)} ${two(date.hour)}:${two(date.minute)}';
}

/// A picture that needs the signed-in person's token (private application, product and custom-request
/// pictures). Its cache identity holds the session, so a picture loaded for one account can never be
/// found for the next, and an answer that arrives after a sign-out is refused before it is cached.
class PrivateImage extends StatelessWidget {
  const PrivateImage(
    this.url, {
    super.key,
    required this.api,
    this.size = 72,
    this.fallback = Icons.image_outlined,
  });

  final String? url;
  final ApiClient api;
  final double size;
  final IconData fallback;

  @override
  Widget build(BuildContext context) {
    final box = Container(
      width: size,
      height: size,
      color: Palette.primarySoft,
      child: Icon(fallback, color: Palette.primary),
    );
    return ClipRRect(
      borderRadius: BorderRadius.circular(12),
      child: url == null
          ? box
          : Image(
              image: PrivateNetworkImage(url!, api),
              width: size,
              height: size,
              fit: BoxFit.cover,
              frameBuilder: (_, child, frame, sync) => frame == null && !sync ? box : child,
              errorBuilder: (_, _, _) => box,
            ),
    );
  }
}

/// Loads through [ApiClient.privateBytes]; equal only for the same address in the same session.
class PrivateNetworkImage extends ImageProvider<PrivateNetworkImage> {
  PrivateNetworkImage(this.url, this.api) : session = api.generation;

  final String url;
  final ApiClient api;
  final int session;

  @override
  Future<PrivateNetworkImage> obtainKey(ImageConfiguration configuration) => SynchronousFuture(this);

  @override
  ImageStreamCompleter loadImage(PrivateNetworkImage key, ImageDecoderCallback decode) =>
      MultiFrameImageStreamCompleter(codec: _load(key, decode), scale: 1);

  Future<Codec> _load(PrivateNetworkImage key, ImageDecoderCallback decode) async {
    if (api.generation != key.session) throw const ApiError('session_expired', status: 401);
    final bytes = await api.privateBytes(key.url); // refuses an answer for an earlier session
    return decode(await ImmutableBuffer.fromUint8List(bytes));
  }

  @override
  bool operator ==(Object other) => other is PrivateNetworkImage && other.url == url && other.session == session;

  @override
  int get hashCode => Object.hash(url, session);
}
