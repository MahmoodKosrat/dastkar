/// Artisan Studio: approval status, My Specialties and requesting more.
library;

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../messages.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'artisan_apply.dart';
import 'home.dart';
import 'specialties.dart';

typedef _Studio = ({ArtisanMe me, List<SpecialtyRequestRow> requests});

class ArtisanStudio extends StatefulWidget {
  const ArtisanStudio({
    super.key,
    required this.session,
    required this.onProfile,
  });

  final Session session;
  final VoidCallback onProfile;

  @override
  State<ArtisanStudio> createState() => _ArtisanStudioState();
}

class _ArtisanStudioState extends State<ArtisanStudio> {
  int _version = 0;
  T? _notice;

  Future<_Studio> _load() async {
    final api = widget.session.api;
    final me = await api.artisanMe();
    final requests = me.profile == null
        ? <SpecialtyRequestRow>[]
        : await api.specialtyRequestHistory();
    return (me: me, requests: requests);
  }

  Future<void> _request(ArtisanProfile profile, List<SpecialtyRequestRow> requests) async {
    final hide = {
      for (final s in profile.specialties) s.subcategory,
      for (final r in requests)
        if (r.status == 'pending') r.specialty.subcategory,
    };
    final sent = await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => RequestSpecialtiesScreen(session: widget.session, hide: hide),
      ),
    );
    if (sent == true && mounted) {
      setState(() {
        _notice = T.requestSent;
        _version++;
      });
    }
  }

  @override
  Widget build(BuildContext context) => PageBody(
    children: [
      if (_notice != null) Notice.success(context.tr(_notice!)),
      Loader<_Studio>(
        key: ValueKey(_version),
        session: widget.session,
        load: _load,
        builder: (context, data, _) => _body(context, data),
      ),
      accountCard(context, widget.onProfile),
    ],
  );

  Widget _body(BuildContext context, _Studio data) {
    final me = data.me;
    final profile = me.profile;
    final styles = Theme.of(context).textTheme;
    final language = context.appLanguage.code;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 14,
      children: [
        if (profile == null) ...[
          FeatureCard(
            badge: Tag(context.tr(T.approvedArtisan), tone: Tone.neutral, icon: Icons.info_outline),
            title: context.tr(T.onboardingTitle),
            text: context.tr(T.onboardingSub),
          ),
          ApplyCard(
            session: widget.session,
            me: me,
            onChanged: () => setState(() => _version++),
          ),
        ] else ...[
          FeatureCard(
            badge: Tag(context.tr(T.statusApproved), tone: Tone.success, icon: Icons.check),
            title: profile.businessName,
            text: context.tr(T.businessApproved),
          ),
          if (me.unread > 0)
            ApplyCard(
              session: widget.session,
              me: me,
              onChanged: () => setState(() => _version++),
            ),
          if (profile.restricted)
            Notice.error(
              '${context.tr(T.sellingRestricted)}'
              '${profile.restrictionReason.isEmpty ? '' : ' ${profile.restrictionReason}'}',
            ),
          Section(
            title: context.tr(T.mySpecialties),
            children: [
              Text(context.tr(T.approvedSpecialties), style: styles.titleSmall),
              for (final s in profile.specialties)
                Row(
                  spacing: 8,
                  children: [
                    Expanded(child: Text('${s.categoryName(language)} · ${s.name(language)}')),
                    s.available
                        ? Tag(context.tr(T.statusApproved), tone: Tone.success, icon: Icons.check)
                        : Tag(context.tr(T.unavailableNow), tone: Tone.neutral, icon: Icons.pause),
                  ],
                ),
              ..._requests(context, data.requests, 'pending', T.pendingRequests, language),
              ..._requests(context, data.requests, 'rejected', T.rejectedRequests, language),
              FilledButton.icon(
                onPressed: profile.restricted ? null : () => _request(profile, data.requests),
                icon: const Icon(Icons.add),
                label: Text(context.tr(T.requestMore)),
              ),
            ],
          ),
        ],
        for (final (icon, title, text) in [
          (Icons.storefront_outlined, T.shop, T.shopSub),
          (Icons.shopping_bag_outlined, T.products, T.productsSub),
          (Icons.list_alt, T.orders, T.ordersSub),
        ])
          InfoCard(
            icon: icon,
            title: context.tr(title),
            text: context.tr(text),
            trailing: Tag(context.tr(T.comingSoon), tone: Tone.neutral),
          ),
      ],
    );
  }

  List<Widget> _requests(
    BuildContext context,
    List<SpecialtyRequestRow> all,
    String status,
    T title,
    String language,
  ) {
    final rows = all.where((r) => r.status == status).toList();
    if (rows.isEmpty) return const [];
    return [
      Text(context.tr(title), style: Theme.of(context).textTheme.titleSmall),
      for (final r in rows)
        Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('${r.specialty.categoryName(language)} · ${r.specialty.name(language)}'),
            if (r.reason.isNotEmpty)
              Text(r.reason, style: Theme.of(context).textTheme.bodySmall),
          ],
        ),
    ];
  }
}

/// Choosing more specialties from the catalog, except those already held or waiting.
class RequestSpecialtiesScreen extends StatefulWidget {
  const RequestSpecialtiesScreen({super.key, required this.session, required this.hide});

  final Session session;
  final Set<int> hide;

  @override
  State<RequestSpecialtiesScreen> createState() => _RequestSpecialtiesScreenState();
}

class _RequestSpecialtiesScreenState extends State<RequestSpecialtiesScreen> {
  Set<int> _chosen = {};
  bool _busy = false;
  ApiError? _error;

  Future<void> _send() async {
    if (_chosen.isEmpty) {
      setState(() => _error = const ApiError('validation_error', fieldCodes: {'specialties': ['required']}));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final navigator = Navigator.of(context);
    try {
      await widget.session.api.requestSpecialties(_chosen.toList());
      navigator.pop(true);
    } on ApiError catch (error) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = error;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(context.tr(T.requestMore))),
    body: SafeArea(
      top: false,
      child: PageBody(
        maxWidth: 620,
        children: [
          if (_error != null)
            Notice.error(
              _error!.fieldCodes['specialties']?.first == 'required'
                  ? context.tr(T.pickOne)
                  : errorText(context, _error!),
            ),
          SpecialtyPicker(
            session: widget.session,
            selected: _chosen,
            hide: widget.hide,
            onChanged: (v) => setState(() => _chosen = v),
          ),
          BusyButton(label: context.tr(T.requestMore), busy: _busy, onPressed: _send),
        ],
      ),
    ),
  );
}
