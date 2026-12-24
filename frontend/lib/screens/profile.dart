import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../push.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'account.dart';
import 'addresses.dart';
import 'custom_requests.dart' show openCustomRequests;
import 'orders.dart';
import 'reporting.dart' show openMyReports;
import 'reviews.dart' show openMyReviews;

Future<void> confirmLogout(BuildContext context, Session session) async {
  final yes = await confirm(
    context,
    icon: Icons.logout,
    destructive: false,
    title: context.tr(T.logOutQuestion),
    text: context.tr(T.logOutSub),
    action: context.tr(T.logOut),
    keep: context.tr(T.staySignedIn),
  );
  if (yes) await session.logout();
}

enum _Saving { idle, busy, saved, failed }

class ProfileView extends StatefulWidget {
  const ProfileView({super.key, required this.session});

  final Session session;

  @override
  State<ProfileView> createState() => _ProfileViewState();
}

class _ProfileViewState extends State<ProfileView> {
  _Saving _saving = _Saving.idle;
  AppLanguage? _wanted;

  Future<void> _save(AppLanguage language) async {
    setState(() {
      _saving = _Saving.busy;
      _wanted = language;
    });
    try {
      await widget.session.setLanguage(language);
      if (mounted) setState(() => _saving = _Saving.saved);
    } on ApiError {
      if (mounted) setState(() => _saving = _Saving.failed);
    }
  }

  /// Nothing on a build or phone without push, and for staff.
  Widget _pushSwitch(BuildContext context) {
    final push = widget.session.push;
    if (!push.available) return const SizedBox.shrink();
    return Section(
      children: [
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text(context.tr(T.pushTitle)),
          subtitle: Text(
            context.tr(switch (push.state) {
              PushState.blocked => T.pushBlocked,
              PushState.failed => push.error?.code == 'push_unavailable' ? T.pushServerOff : T.pushFailed,
              _ => T.pushExplain,
            }),
          ),
          value: push.on,
          onChanged: push.busy ? null : (wanted) => wanted ? push.turnOn() : push.turnOff(),
        ),
      ],
    );
  }

  /// Whether the address is verified. Not for staff, whom the server does not verify.
  List<Widget> _verification(BuildContext context) => switch (widget.session.user!.emailStatus) {
    'verified' => [Notice.success(context.tr(T.emailVerified))],
    'unchecked' => [Notice(context.tr(T.errOwnerCheck))],
    'unverified' => [
      Notice(context.tr(T.emailUnverified)),
      _open(context, Icons.mark_email_unread_outlined, T.verifyEmail, VerifyEmailScreen(session: widget.session)),
    ],
    _ => const [],
  };

  Widget _open(BuildContext context, IconData icon, T label, Widget screen) => OutlinedButton.icon(
    onPressed: () => Navigator.of(context).push<void>(MaterialPageRoute(builder: (_) => screen)),
    icon: Icon(icon),
    label: Text(context.tr(label)),
  );

  /// Redrawn after a change to the account, also where this is a page of its own (from the notification centre).
  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: widget.session,
    builder: (context, _) => widget.session.user == null ? const SizedBox.shrink() : _page(context),
  );

  Widget _page(BuildContext context) {
    final user = widget.session.user!;
    final styles = Theme.of(context).textTheme;
    Widget detail(IconData icon, String value) => Row(
      spacing: 12,
      children: [
        Icon(icon, size: 20),
        Expanded(child: Text(value)),
      ],
    );

    return SingleChildScrollView(
      child: Column(
        children: [
          HeroPanel(
            padding: 18,
            children: [
              Avatar(user, radius: 34),
              Text(
                user.fullName,
                style: styles.titleLarge?.copyWith(color: Palette.surface),
              ),
              Wrap(
                spacing: 6,
                children: [
                  for (final role in user.roles)
                    Tag(context.tr(roleLabel(role)), tone: Tone.saffron),
                ],
              ),
            ],
          ),
          PageBody(
            children: [
              Section(
                children: [
                  detail(Icons.mail_outline, ltr(user.email)),
                  detail(Icons.phone_android, ltr(user.phoneNumber)),
                  detail(
                    Icons.schedule,
                    '${context.tr(T.memberSince)} '
                    '${ltr(formatDate(user.createdAt))}',
                  ),
                ],
              ),
              if (user.isAdmin)
                Text(
                  context.tr(user.isSuperAdmin ? T.profileServer : T.profileReadOnly),
                  style: styles.bodySmall,
                ),
              // Left out where the server would refuse.
              if (!user.isAdmin) ...[
                ..._verification(context),
                _open(context, Icons.edit_outlined, T.accEdit, EditDetailsScreen(session: widget.session)),
              ],
              if (!user.isSuperAdmin)
                _open(context, Icons.lock_reset, T.accPassword, ChangePasswordScreen(session: widget.session)),
              _open(context, Icons.important_devices, T.sessTitle, DevicesScreen(session: widget.session)),
              if (!user.isSuperAdmin)
                _open(context, Icons.devices_outlined, T.accSignOutOthers, SignOutOthersScreen(session: widget.session)),
              Text(context.tr(T.language), style: styles.titleMedium),
              LanguagePicker(
                value: widget.session.language,
                onChanged: _saving == _Saving.busy ? null : _save,
              ),
              switch (_saving) {
                _Saving.idle => const SizedBox.shrink(),
                _Saving.busy => Notice(
                  context.tr(T.languageSaving),
                  icon: Icons.schedule,
                ),
                _Saving.saved => Notice.success(context.tr(T.languageSaved)),
                _Saving.failed => Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  spacing: 10,
                  children: [
                    Notice.error(context.tr(T.languageFailed)),
                    OutlinedButton(
                      onPressed: () => _save(_wanted!),
                      child: Text(context.tr(T.retry)),
                    ),
                  ],
                ),
              },
              ListenableBuilder(listenable: widget.session.push, builder: (context, _) => _pushSwitch(context)),
              if (!(widget.session.user?.isAdmin ?? false))
                OutlinedButton.icon(
                  onPressed: () => Navigator.of(context).push<void>(
                    MaterialPageRoute(builder: (_) => AddressesScreen(session: widget.session)),
                  ),
                  icon: const Icon(Icons.location_on_outlined),
                  label: Text(context.tr(T.addrTitle)),
                ),
              if (!(widget.session.user?.isAdmin ?? false))
                OutlinedButton.icon(
                  onPressed: () => openOrders(context, widget.session),
                  icon: const Icon(Icons.receipt_long_outlined),
                  label: Text(context.tr(T.ordTitle)),
                ),
              if (!(widget.session.user?.isAdmin ?? false))
                OutlinedButton.icon(
                  onPressed: () => openMyReviews(context, widget.session),
                  icon: const Icon(Icons.rate_review_outlined),
                  label: Text(context.tr(T.revMine)),
                ),
              if (!(widget.session.user?.isAdmin ?? false))
                OutlinedButton.icon(
                  onPressed: () => openMyReports(context, widget.session),
                  icon: const Icon(Icons.flag_outlined),
                  label: Text(context.tr(T.rptMine)),
                ),
              if (!(widget.session.user?.isAdmin ?? false))
                OutlinedButton.icon(
                  onPressed: () => openCustomRequests(context, widget.session),
                  icon: const Icon(Icons.brush_outlined),
                  label: Text(context.tr(T.crTitle)),
                ),
              OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                  foregroundColor: Palette.danger,
                  side: const BorderSide(color: Palette.danger, width: 1.5),
                ),
                onPressed: () => confirmLogout(context, widget.session),
                icon: const Icon(Icons.logout),
                label: Text(context.tr(T.logOut)),
              ),
            ],
          ),
        ],
      ),
    );
  }
}
