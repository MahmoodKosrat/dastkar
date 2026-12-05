/// Approved Artisan shops for reviewers: one list with state, eligibility and product counts,
/// and a detail screen that reuses the existing selling restriction and application review.
/// Shop content written by the Artisan is shown, never edited, here.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'artisan_admin.dart';
import 'shop.dart' show stateLabel, stateTone;
import 'users.dart' show Pager;

class ShopsAdminView extends StatefulWidget {
  const ShopsAdminView({super.key, required this.session, this.initialFilter, required this.onProducts});

  final Session session;
  final String? initialFilter; // restricted, public or notpublic

  /// Opens the Products section limited to one shop.
  final void Function(int shopId) onProducts;

  @override
  State<ShopsAdminView> createState() => _ShopsAdminViewState();
}

class _ShopsAdminViewState extends State<ShopsAdminView> {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  late String? _filter = widget.initialFilter;
  int _page = 1;
  int _version = 0;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  Future<void> _open(ShopAdminRow row) async {
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => ShopAdminScreen(session: widget.session, row: row, onProducts: widget.onProducts),
      ),
    );
    if (mounted) setState(() => _version++);
  }

  @override
  Widget build(BuildContext context) => PageBody(
    maxWidth: 900,
    children: [
      AppField(
        label: context.tr(T.search),
        hint: context.tr(T.searchHint),
        icon: Icons.search,
        controller: _search,
        onChanged: (text) {
          _debounce?.cancel();
          _debounce = Timer(const Duration(milliseconds: 400), () {
            if (mounted && text.trim() != _query) {
              setState(() {
                _query = text.trim();
                _page = 1;
              });
            }
          });
        },
      ),
      Wrap(
        spacing: 8,
        runSpacing: 8,
        children: [
          for (final (code, label) in [
            (null, T.all),
            ('public', T.shopFilterPublic),
            ('notpublic', T.shopFilterNotPublic),
            ('restricted', T.shopFilterRestricted),
          ])
            ChoiceChip(
              label: Text(context.tr(label)),
              selected: _filter == code,
              onSelected: (_) => setState(() {
                _filter = code;
                _page = 1;
              }),
            ),
        ],
      ),
      Loader<Paged<ShopAdminRow>>(
        key: ValueKey('$_query|$_filter|$_page|$_version'),
        session: widget.session,
        load: () => widget.session.api.adminShops(search: _query, filter: _filter, page: _page),
        builder: (context, data, _) => data.results.isEmpty
            ? MessageState(icon: Icons.storefront_outlined, title: context.tr(T.shopsAdminEmpty))
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 8,
                children: [
                  for (final row in data.results) _ShopCard(row: row, onTap: () => _open(row)),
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
  );
}

String _counts(BuildContext context, Map<String, dynamic> p) =>
    '${context.tr(T.productsTitle)} ${ltr('${p['total']}')} · ${context.tr(T.prodPublishedTag)} ${ltr('${p['published']}')} · '
    '${context.tr(T.prodVisible)} ${ltr('${p['publicly_visible']}')}';

class _ShopCard extends StatelessWidget {
  const _ShopCard({required this.row, required this.onTap});

  final ShopAdminRow row;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Card(
    clipBehavior: Clip.antiAlias,
    child: ListTile(
      onTap: onTap,
      isThreeLine: true,
      title: Text(row.name),
      subtitle: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 4,
        children: [
          Text(ltr(row.applicant)),
          if (row.specialties.isNotEmpty) Text(row.specialties.join(', ')),
          Text(_counts(context, row.products), style: Theme.of(context).textTheme.bodySmall),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: [
              Tag(context.tr(row.visible ? T.shopFilterPublic : T.shopFilterNotPublic), tone: row.visible ? Tone.success : Tone.neutral),
              Tag(context.tr(stateLabel(row.state)), tone: stateTone(row.state)),
              Tag(context.tr(row.eligible ? T.shopCanPublish : T.shopCannotPublish), tone: row.eligible ? Tone.success : Tone.saffron),
            ],
          ),
        ],
      ),
    ),
  );
}

class ShopAdminScreen extends StatelessWidget {
  const ShopAdminScreen({super.key, required this.session, required this.row, required this.onProducts});

  final Session session;
  final ShopAdminRow row;
  final void Function(int shopId) onProducts;

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.shopsAdminTitle))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 760,
        children: [
          Text(row.name, style: Theme.of(context).textTheme.headlineSmall),
          _ShopCard(row: row, onTap: () {}),
          // Restricting and restoring use the existing validated action (reason, audit, notice).
          if (session.user!.can(Permission.artisans)) SellingSection(session: session, profileId: row.id),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: [
              if (row.applicationId != null)
                OutlinedButton(
                  onPressed: () => Navigator.of(context).push<void>(
                    MaterialPageRoute(
                      builder: (_) => ApplicationReviewScreen(session: session, applicationId: row.applicationId!),
                    ),
                  ),
                  child: Text(context.tr(T.shopOpenApplication)),
                ),
              if (session.user!.isSuperAdmin)
                OutlinedButton(
                  onPressed: () {
                    Navigator.of(context).pop();
                    onProducts(row.id);
                  },
                  child: Text(context.tr(T.shopViewProducts)),
                ),
            ],
          ),
        ],
      ),
    ),
  );
}
