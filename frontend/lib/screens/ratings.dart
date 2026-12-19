/// The pieces every rating is drawn with: stars, the line on a card, the distribution on the product page,
/// the picker of the review form and the public review itself. They show what the server sent and calculate
/// nothing about it: an unrated product has no average, and is never drawn as zero stars.
library;

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../theme.dart';
import '../widgets.dart';

/// "1 review", "2 reviews", with the Arabic dual, few and many forms.
String reviewCountText(BuildContext context, int n) {
  if (n == 1) return context.tr(T.revCountOne);
  if (context.appLanguage != AppLanguage.ar) return context.tr(T.revCountMany, n);
  if (n == 2) return context.tr(T.revCountTwo);
  final tail = n % 100;
  return context.tr(tail >= 3 && tail <= 10 ? T.revCountFew : T.revCountMany, n);
}

/// The average as shown: one decimal, Western digits.
String averageText(double average) => average.toStringAsFixed(1);

/// Five stars filled to the nearest half. Drawn only; a screen reader gets the whole rating from the parent.
class RatingStars extends StatelessWidget {
  const RatingStars(this.value, {super.key, this.size = 16});

  final double value;
  final double size;

  @override
  Widget build(BuildContext context) {
    final halves = (value * 2).round();
    return ExcludeSemantics(
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (var i = 1; i <= 5; i++)
            Icon(
              halves >= i * 2
                  ? Icons.star
                  : halves == i * 2 - 1
                  ? Icons.star_half
                  : Icons.star_border,
              size: size,
              color: Palette.saffron,
            ),
        ],
      ),
    );
  }
}

/// The compact rating line of a card or a heading: average and count, or "No ratings yet".
class RatingLine extends StatelessWidget {
  const RatingLine(this.rating, {super.key, this.large = false});

  final RatingSummary rating;
  final bool large;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final small = (large ? styles.bodyMedium : styles.bodySmall)?.copyWith(color: Palette.muted);
    if (!rating.rated) {
      return Text(context.tr(T.ratingNone), style: small, maxLines: 1, overflow: TextOverflow.ellipsis);
    }
    return Semantics(
      label: '${context.tr(T.ratingOutOf, averageText(rating.average!))}, ${reviewCountText(context, rating.count)}',
      excludeSemantics: true,
      child: Wrap(
        spacing: 4,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Icon(Icons.star, size: large ? 20 : 16, color: Palette.saffron),
          Text(ltr(averageText(rating.average!)), style: (large ? styles.titleMedium : styles.labelLarge)),
          Text(ltr('(${rating.count})'), style: small),
        ],
      ),
    );
  }
}

/// The product page's rating: the big average with its stars and count, and under it a bar for each of 5 to 1
/// stars. Stacked, so it fits a narrow phone at a large text size.
class RatingDistribution extends StatelessWidget {
  const RatingDistribution(this.rating, {super.key});

  final RatingSummary rating;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final counts = rating.distribution;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 10,
      children: [
        Wrap(
          spacing: 12,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(ltr(averageText(rating.average!)), style: styles.displaySmall?.copyWith(color: Palette.primary)),
            Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                RatingStars(rating.average!, size: 18),
                Text(reviewCountText(context, rating.count), style: styles.bodySmall),
              ],
            ),
          ],
        ),
        if (counts != null)
          for (var n = 5; n >= 1; n--)
            Semantics(
              label: '${context.tr(n == 1 ? T.ratingStarOne : T.ratingStarsShort, n)}: ${counts[n] ?? 0}',
              excludeSemantics: true,
              child: Row(
                spacing: 8,
                children: [
                  SizedBox(
                    width: 14,
                    child: Text(ltr('$n'), style: styles.labelSmall, textAlign: TextAlign.center),
                  ),
                  const Icon(Icons.star, size: 12, color: Palette.saffron),
                  Expanded(
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(99),
                      child: LinearProgressIndicator(
                        minHeight: 8,
                        value: rating.count == 0 ? 0 : (counts[n] ?? 0) / rating.count,
                        backgroundColor: Palette.neutralSoft,
                        color: Palette.saffron,
                      ),
                    ),
                  ),
                  SizedBox(
                    width: 36,
                    child: Text(ltr('${counts[n] ?? 0}'), style: styles.labelSmall, textAlign: TextAlign.end),
                  ),
                ],
              ),
            ),
      ],
    );
  }
}

/// Choosing 1 to 5 stars. Every star is its own 48 pixel target with its own spoken name.
class StarPicker extends StatelessWidget {
  const StarPicker({super.key, required this.value, required this.onChanged, this.enabled = true});

  final int value; // 0: none chosen yet
  final ValueChanged<int> onChanged;
  final bool enabled;

  @override
  Widget build(BuildContext context) => Semantics(
    container: true,
    label: context.tr(T.revPicker),
    child: Wrap(
      children: [
        for (var n = 1; n <= 5; n++)
          Semantics(
            selected: n == value,
            inMutuallyExclusiveGroup: true,
            child: IconButton(
              key: ValueKey('star-$n'),
              constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
              tooltip: context.tr(n == 1 ? T.ratingStarOne : T.ratingStarsShort, n),
              onPressed: enabled ? () => onChanged(n) : null,
              icon: Icon(n <= value ? Icons.star : Icons.star_border, size: 36, color: Palette.saffron),
            ),
          ),
      ],
    ),
  );
}

/// The text direction a review's own words read in, from its first letter: a Kurdish review in an English
/// interface still starts at its own side. Null (digits only, emoji) keeps the interface's direction.
TextDirection? contentDirection(String text) {
  for (final r in text.runes) {
    if ((r >= 0x0590 && r <= 0x08FF) || (r >= 0xFB1D && r <= 0xFDFF) || (r >= 0xFE70 && r <= 0xFEFF)) {
      return TextDirection.rtl;
    }
    if ((r >= 0x41 && r <= 0x5A) || (r >= 0x61 && r <= 0x7A) || (r >= 0xC0 && r <= 0x24F)) return TextDirection.ltr;
  }
  return null;
}

/// A buyer's words as plain text: nothing is interpreted as markup, and mixed scripts keep their own direction.
class ReviewText extends StatelessWidget {
  const ReviewText(this.body, {super.key});

  final String body;

  @override
  Widget build(BuildContext context) {
    final direction = contentDirection(body);
    final text = Text(body, textAlign: TextAlign.start);
    return direction == null ? text : Directionality(textDirection: direction, child: text);
  }
}

/// One public review: the rating, "Verified buyer", the day, "Edited" and the words, if there are any.
class ReviewTile extends StatelessWidget {
  const ReviewTile(this.review, {super.key, this.onReport});

  final PublicReview review;

  /// Shown for an account that may report; the server decides whether this one may (not its own review).
  final VoidCallback? onReport;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    return Semantics(
      container: true,
      label: '${context.tr(T.ratingOutOf, review.rating)}, ${context.tr(T.revVerified)}',
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 8,
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  RatingStars(review.rating.toDouble()),
                  Tag(context.tr(T.revVerified), icon: Icons.verified_outlined),
                  Text(ltr(formatDate(review.createdOn)), style: styles.bodySmall),
                  if (review.edited) Text(context.tr(T.revEdited), style: styles.bodySmall),
                ],
              ),
              if (review.body.isNotEmpty) ReviewText(review.body),
              if (onReport != null)
                Align(
                  alignment: AlignmentDirectional.centerEnd,
                  child: TextButton.icon(
                    onPressed: onReport,
                    icon: const Icon(Icons.flag_outlined, size: 18),
                    label: Text(context.tr(T.rptAction)),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
