/// The public side of a shop: the directory and the storefront. No sign-in needed.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'users.dart' show Pager;

const dayKeys = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const dayNames = [T.dayMon, T.dayTue, T.dayWed, T.dayThu, T.dayFri, T.daySat, T.daySun];

T stateLabel(String state) => switch (state) {
  'vacation' => T.stateVacation,
  'temporarily_closed' => T.stateClosed,
  'restricted' => T.stateRestricted,
  _ => T.stateOpen,
};

Tone stateTone(String state) => switch (state) {
  'open' => Tone.success,
  'restricted' => Tone.danger,
  _ => Tone.saffron,
};

/// A public picture (no sign-in header), with a quiet fallback.
class PublicImage extends StatelessWidget {
  const PublicImage(this.url, {super.key, this.width, this.height, this.icon = Icons.image_outlined, this.round = 12});

  final String? url;
  final double? width;
  final double? height;
  final IconData icon;
  final double round;

  @override
  Widget build(BuildContext context) {
    final box = Container(
      width: width,
      height: height,
      color: Palette.primarySoft,
      child: Icon(icon, color: Palette.primary),
    );
    return ClipRRect(
      borderRadius: BorderRadius.circular(round),
      child: url == null
          ? box
          : Image.network(
              url!,
              width: width,
              height: height,
              fit: BoxFit.cover,
              errorBuilder: (_, _, _) => box,
            ),
    );
  }
}

String _where(String city, String district) => [district, city].where((s) => s.isNotEmpty).join(' · ');

// --- Directory --------------------------------------------------------------------------

class ShopDirectoryScreen extends StatefulWidget {
  const ShopDirectoryScreen({super.key, required this.session});

  final Session session;

  @override
  State<ShopDirectoryScreen> createState() => _ShopDirectoryScreenState();
}

class _ShopDirectoryScreenState extends State<ShopDirectoryScreen> {
  final _search = TextEditingController();
  final _city = TextEditingController();
  Timer? _debounce;
  String _query = '';
  String _place = '';
  int? _specialty;
  int _page = 1;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    _city.dispose();
    super.dispose();
  }

  void _typed() {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      if (!mounted) return;
      if (_search.text.trim() != _query || _city.text.trim() != _place) {
        setState(() {
          _query = _search.text.trim();
          _place = _city.text.trim();
          _page = 1;
        });
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final language = context.appLanguage.code;
    final api = widget.session.api;
    return Scaffold(
      appBar: AppBar(title: Text(context.tr(T.shopDirectory))),
      body: SafeArea(
        top: false,
        child: PageBody(
          maxWidth: 760,
          children: [
            Text(context.tr(T.shopDirectorySub)),
            AppField(
              label: context.tr(T.search),
              hint: context.tr(T.searchHint),
              icon: Icons.search,
              controller: _search,
              onChanged: (_) => _typed(),
            ),
            AppField(label: context.tr(T.cityFilter), controller: _city, onChanged: (_) => _typed()),
            Loader<List<CategoryTree>>(
              key: ValueKey(language),
              session: widget.session,
              load: () => api.catalogTree(language),
              builder: (context, tree, _) => DropdownButtonFormField<int?>(
                key: ValueKey('specialty $_specialty'),
                initialValue: _specialty,
                isExpanded: true,
                decoration: InputDecoration(labelText: context.tr(T.stepSpecialties)),
                items: [
                  DropdownMenuItem(value: null, child: Text(context.tr(T.all))),
                  for (final cat in tree)
                    for (final s in cat.children)
                      DropdownMenuItem(value: s.id, child: Text('${cat.name} · ${s.name}')),
                ],
                onChanged: (v) => setState(() {
                  _specialty = v;
                  _page = 1;
                }),
              ),
            ),
            Loader<Paged<ShopRow>>(
              key: ValueKey('$_query|$_place|$_specialty|$_page'),
              session: widget.session,
              load: () => api.shops(search: _query, city: _place, specialty: _specialty, page: _page),
              builder: (context, data, _) => data.results.isEmpty
                  ? MessageState(icon: Icons.storefront_outlined, title: context.tr(T.shopsEmpty))
                  : Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 8,
                      children: [
                        for (final row in data.results)
                          Card(
                            clipBehavior: Clip.antiAlias,
                            child: ListTile(
                              onTap: () => Navigator.of(context).push<void>(
                                MaterialPageRoute(
                                  builder: (_) => ShopScreen(session: widget.session, slug: row.slug),
                                ),
                              ),
                              leading: PublicImage(row.logo, width: 48, height: 48, icon: Icons.storefront_outlined),
                              title: Text(row.name),
                              subtitle: Text(
                                [
                                  _where(row.city, row.district),
                                  row.specialties
                                      .map((s) => s[language]?.isNotEmpty == true ? s[language]! : s['en']!)
                                      .join(', '),
                                ].where((s) => s.isNotEmpty).join('\n'),
                              ),
                              isThreeLine: row.specialties.isNotEmpty,
                              trailing: row.state == 'open' ? null : Tag(context.tr(stateLabel(row.state)), tone: stateTone(row.state)),
                            ),
                          ),
                        Pager(
                          page: _page,
                          shown: data.results.length,
                          total: data.count,
                          hasNext: data.hasNext,
                          onPage: (p) => setState(() => _page = p),
                        ),
                      ],
                    ),
            ),
          ],
        ),
      ),
    );
  }
}

// --- Storefront -----------------------------------------------------------------------------

/// The public shop of [slug], or [preview] (the owner's own data).
class ShopScreen extends StatelessWidget {
  const ShopScreen({super.key, required this.session, required this.slug});

  final Session session;
  final String slug;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.shopView))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 760,
        children: [
          Loader<Shop>(
            session: session,
            load: () => session.api.shop(slug),
            builder: (context, shop, _) => ShopView(shop: shop),
          ),
        ],
      ),
    ),
  );
}

class ShopView extends StatelessWidget {
  const ShopView({super.key, required this.shop});

  final Shop shop;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    final language = context.appLanguage.code;
    Widget line(IconData icon, String text) => text.isEmpty
        ? const SizedBox.shrink()
        : Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 8,
            children: [Icon(icon, size: 18, color: Palette.primary), Expanded(child: Text(text))],
          );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 12,
      children: [
        Stack(
          clipBehavior: Clip.none,
          children: [
            PublicImage(shop.cover, height: 150, width: double.infinity, icon: Icons.landscape_outlined, round: 16),
            PositionedDirectional(
              start: 16,
              bottom: -32,
              child: DecoratedBox(
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(color: Colors.white, width: 3),
                ),
                child: ClipOval(child: PublicImage(shop.logo, width: 72, height: 72, icon: Icons.storefront_outlined, round: 36)),
              ),
            ),
          ],
        ),
        const SizedBox(height: 28),
        Text(shop.name, style: styles.headlineSmall),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            Tag(context.tr(T.approvedArtisanTag), tone: Tone.success, icon: Icons.verified_outlined),
            Tag(context.tr(stateLabel(shop.state)), tone: stateTone(shop.state)),
            if (shop.state == 'open' && shop.withinHours != null)
              Tag(context.tr(shop.withinHours! ? T.openNowSchedule : T.outsideHoursNow), tone: Tone.neutral),
          ],
        ),
        if (shop.stateMessage.isNotEmpty) Notice(shop.stateMessage, tone: Tone.saffron),
        if (shop.bio.isNotEmpty || shop.description.isNotEmpty)
          Section(
            title: context.tr(T.shopBio),
            children: [
              if (shop.bio.isNotEmpty) Text(shop.bio),
              if (shop.description.isNotEmpty) Text(shop.description),
              if (shop.years != null) Text('${context.tr(T.yearsExperience)}: ${ltr('${shop.years}')}', style: styles.bodySmall),
            ],
          ),
        if (shop.specialties.isNotEmpty)
          Section(
            title: context.tr(T.stepSpecialties),
            children: [
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final s in shop.specialties) Tag('${s.categoryName(language)} · ${s.name(language)}'),
                ],
              ),
            ],
          ),
        Section(
          title: context.tr(T.shopContact),
          children: [
            line(Icons.place_outlined, _where(shop.city, shop.district)),
            line(Icons.home_outlined, shop.address),
            if (shop.phone.isNotEmpty) line(Icons.phone_outlined, ltr(shop.phone)),
            for (final e in shop.social.entries) Latin('${e.key}: ${e.value}'),
          ],
        ),
        Section(
          title: context.tr(T.shopHours),
          children: [
            if (shop.byArrangement) Text(context.tr(T.byArrangement)),
            if (!shop.byArrangement && shop.hours.isEmpty) Text(context.tr(T.closedDay)),
            if (!shop.byArrangement && shop.hours.isNotEmpty)
              for (var i = 0; i < 7; i++)
                Row(
                  children: [
                    SizedBox(width: 110, child: Text(context.tr(dayNames[i]))),
                    Expanded(
                      child: Text(
                        (shop.hours[dayKeys[i]] ?? const []).isEmpty
                            ? context.tr(T.closedDay)
                            : (shop.hours[dayKeys[i]]!).map((p) => ltr('${p[0]} - ${p[1]}')).join('  '),
                      ),
                    ),
                  ],
                ),
          ],
        ),
        Section(
          title: context.tr(T.shopDelivery),
          children: [
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                if (shop.delivery) Tag(context.tr(T.deliveryOffered), icon: Icons.local_shipping_outlined),
                if (shop.pickup) Tag(context.tr(T.pickupOffered), icon: Icons.shopping_bag_outlined),
                if (shop.custom) Tag(context.tr(T.customOffered), icon: Icons.brush_outlined),
              ],
            ),
            if (shop.serviceAreas.isNotEmpty) line(Icons.map_outlined, shop.serviceAreas.join('، ')),
            line(Icons.local_shipping_outlined, shop.deliveryInfo),
            line(Icons.info_outline, shop.pickupInstructions),
            line(Icons.timer_outlined, shop.preparationInfo),
          ],
        ),
        if (shop.policies.isNotEmpty)
          Section(
            title: context.tr(T.shopPolicies),
            children: [
              for (final (key, label) in [
                ('preparation', T.policyPreparation),
                ('custom', T.policyCustom),
                ('cancellation', T.policyCancellation),
                ('returns', T.policyReturns),
                ('delivery', T.policyDelivery),
              ])
                if ((shop.policies[key] ?? '').isNotEmpty)
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [Text(context.tr(label), style: styles.titleSmall), Text(shop.policies[key]!)],
                  ),
              Text(context.tr(T.policiesPublicNote), style: styles.bodySmall),
            ],
          ),
        Section(
          title: context.tr(T.portfolio),
          children: [
            if (shop.portfolio.isEmpty)
              Text(context.tr(T.portfolioEmpty))
            else
              Wrap(
                spacing: 10,
                runSpacing: 10,
                children: [
                  for (final p in shop.portfolio)
                    InkWell(
                      onTap: () => showDialog<void>(
                        context: context,
                        builder: (_) => Dialog(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              PublicImage(p.url, width: 340, height: 340),
                              if (p.caption.isNotEmpty) Padding(padding: const EdgeInsets.all(12), child: Text(p.caption)),
                            ],
                          ),
                        ),
                      ),
                      child: Tooltip(message: p.caption, child: PublicImage(p.url, width: 104, height: 104)),
                    ),
                ],
              ),
          ],
        ),
        Section(
          title: context.tr(T.productsTitle),
          children: [MessageState(icon: Icons.inventory_2_outlined, title: context.tr(T.productsEmpty))],
        ),
        Section(
          title: context.tr(T.shopLink),
          children: [SelectableText('/shops/${shop.slug}', textDirection: TextDirection.ltr)],
        ),
      ],
    );
  }
}
