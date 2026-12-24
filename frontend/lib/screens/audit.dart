/// The Super Admin's history of administrative changes.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../widgets.dart';
import 'orders.dart' show orderPayment, orderStatus;
import 'product_public.dart' show iqd;
import 'users.dart';

T _actionLabel(String action) => switch (action) {
  'super_admin_created' => T.actionSuperCreated,
  'super_admin_password_recovered' => T.actionSuperRecovered,
  'admin_created' => T.actionAdminCreated,
  'admin_role_set' => T.actionAdminSet,
  'admin_role_revoked' => T.actionAdminRevoked,
  'account_created' => T.actionCreated,
  'account_deleted' => T.actionDeleted,
  'selling_restricted' => T.actionRestricted,
  'selling_restored' => T.actionSellingRestored,
  'product_removed' => T.actionProductRemoved,
  'product_restored' => T.actionProductRestored,
  'order_cancelled' => T.actionOrderCancelled,
  'category_suggestion_decided' => T.actionSuggestion,
  'delivery_offered' => T.actionDlvOffered,
  'delivery_withdrawn' => T.actionDlvWithdrawn,
  'delivery_returned' => T.actionDlvReturned,
  'delivery_recorded' => T.evRecorded,
  'delivery_written_off' => T.actionDlvWrittenOff,
  final String a when a.startsWith('attribute_') => T.actionAttribute,
  _ => T.actionUpdated,
};

/// Verification and account recovery (Phase A.4a) are written as `account_updated`, told apart by what changed. A
/// password set with an emailed code keeps the general title: its lines say what happened.
T? _accountEvent(Map<String, dynamic> changes) {
  if (changes['recovery'] case [_, final Object? state]) {
    return switch (state) {
      'started' => T.auditRecoveryStarted,
      'disputed' => T.auditRecoveryDisputed,
      'cancelled' => T.auditRecoveryCancelled,
      'finished' => T.auditRecoveryFinished,
      _ => T.auditRecovery,
    };
  }
  return changes.containsKey('email_verified') && !changes.containsKey('credentials_reset') ? T.emailVerified : null;
}

/// The identity checks of a recovery: the kinds the server accepts, never what was seen.
String _checks(BuildContext context, List<dynamic> kinds) => [
  for (final kind in kinds)
    switch (kind) {
      'photo-id' => context.tr(T.auditPhotoId),
      'phone-call' => context.tr(T.auditPhoneCall),
      'order-facts' => context.tr(T.auditOrderFacts),
      _ => ltr('$kind'),
    },
].join(context.appLanguage == AppLanguage.en ? ', ' : '، ');

/// Artisan review actions: `application_approved`, `specialty_request_rejected`, ...
(T, T)? _artisanAction(String action) {
  final match = RegExp(r'^(application|specialty_request)_(\w+)$').firstMatch(action);
  if (match == null) return null;
  final what = match[1] == 'application' ? T.actionReview : T.actionSpecialty;
  final verb = switch (match[2]) {
    'approved' => T.actionApproved,
    'rejected' => T.actionRejected,
    _ => T.actionChanges,
  };
  return (what, verb);
}

/// Catalog actions are `category_created`, `subcategories_reordered` and so on.
(T, T)? _catalogAction(String action) {
  if (action == 'category_suggestion_decided') return null; // worded by _actionLabel
  final match = RegExp(r'^(category|subcategory|categories|subcategories)_(\w+)$')
      .firstMatch(action);
  if (match == null) return null;
  final what = match[1]!.startsWith('sub') ? T.subcategory : T.category;
  final verb = switch (match[2]) {
    'created' => T.created,
    'status_changed' => T.actionStatusChanged,
    'archived' => T.actionArchived,
    'restored' => T.actionRestored,
    'reordered' => T.actionReordered,
    _ => T.updated,
  };
  return (what, verb);
}

const _fields = {
  'full_name': T.fullName,
  'email': T.email,
  'phone_number': T.phone,
  'preferred_language': T.preferredLanguage,
  'status': T.status,
  'is_artisan': T.artisan,
  // Entries written before Seller was renamed to Artisan keep the old key.
  'is_seller': T.artisan,
  'is_driver': T.driver,
  'is_staff': T.admin,
  'is_superuser': T.superAdmin,
  'permissions': T.adminAccess,
  'is_active': T.active,
  'archived': T.archived,
  'display_order': T.displayOrder,
  'icon': T.icon,
  'image': T.image,
  'credentials_reset': T.password,
  'email_verified': T.emailVerified,
  'order_status': T.auditOrderStatus,
  'payment_status': T.auditPayment,
  'stock_state': T.auditStock,
};

/// [cash]: the entry records cash handed over, so "paid" was not the simulation.
String _value(BuildContext context, String field, Object? value, {bool cash = false}) {
  if (value == null) return '—';
  if (value is bool) return context.tr(value ? T.yes : T.no);
  if (value is List) {
    return value.isEmpty
        ? '—'
        : value
              .map(
                (code) => context.tr(switch (code) {
                  Permission.users => T.manageUsers,
                  // 'manage_sellers' is the name in entries written before the rename.
                  Permission.artisans || 'manage_sellers' => T.manageArtisans,
                  Permission.categories => T.manageCategories,
                  _ => T.manageDrivers,
                }),
              )
              .join('، ');
  }
  if (field == 'order_status') return context.tr(orderStatus('$value'));
  if (field == 'payment_status') return context.tr(orderPayment('$value', !cash));
  if (field == 'stock_state') {
    return context.tr(switch (value) {
      'released' => T.heldReleased,
      'consumed' => T.heldConsumed,
      'lost' => T.dlvLost,
      _ => T.heldReserved,
    });
  }
  if (field == 'status') {
    return context.tr(switch (value) {
      'pending' => T.statusPending,
      'approved' => T.statusApproved,
      'rejected' => T.statusRejected,
      'inactive' => T.inactive,
      'suspended' => T.suspended,
      'deleted' => T.deleted,
      _ => T.active,
    });
  }
  return ltr('$value');
}

String _fieldLabel(BuildContext context, String field) {
  if (field.startsWith('name_')) {
    final language = AppLanguage.fromCode(field.substring(5));
    return context.tr(T.nameIn, language.label);
  }
  return context.tr(_fields[field]!);
}

class AuditTile extends StatelessWidget {
  const AuditTile(this.entry, {super.key});

  final AuditEntry entry;

  @override
  Widget build(BuildContext context) {
    final styles = Theme.of(context).textTheme;
    // A mirrored character: it points along the reading direction by itself.
    const arrow = '»';
    final catalog = _catalogAction(entry.action) ?? _artisanAction(entry.action);
    final changes = [
      for (final change in entry.changes.entries)
        if ((_fields[change.key] != null || change.key.startsWith('name_')) &&
            change.value is List)
          change,
    ];
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            catalog == null
                ? context.tr(_accountEvent(entry.changes) ?? _actionLabel(entry.action))
                : '${context.tr(catalog.$1)} · ${context.tr(catalog.$2)}',
            style: styles.titleMedium,
          ),
          Text(
            '${entry.actorEmail == null ? context.tr(T.server) : ltr(entry.actorEmail!)}'
            ' $arrow ${entry.targetEmail != null ? ltr(entry.targetEmail!) : ltr('${entry.changes['slug'] ?? entry.objectId}')}',
          ),
          for (final change in changes)
            Text(
              // A payment's words already begin with "Payment".
              '${change.key == 'payment_status' ? '' : '${_fieldLabel(context, change.key)}: '}'
              '${_value(context, change.key, (change.value as List)[0])} $arrow '
              '${_value(context, change.key, (change.value as List)[1], cash: entry.changes['cash_iqd'] != null)}',
              style: styles.bodySmall,
            ),
          if (entry.changes['suggestion'] case final String name) Text('${context.tr(T.sugName)}: ${isolated(name)}', style: styles.bodySmall),
          // A delivery step: which attempt, which Driver (by number only) and the cash confirmed.
          if (entry.changes['attempt'] case final int attempt) Text(context.tr(T.dlvAttempt, attempt), style: styles.bodySmall),
          if (entry.changes['driver'] case final int driver)
            Text('${context.tr(T.auditDriverNo)}: ${ltr('$driver')}', style: styles.bodySmall),
          if (entry.changes['cash_iqd'] case final int cash)
            Text('${context.tr(T.dlvCashConfirmed)}: ${iqd(context, cash)}', style: styles.bodySmall),
          // Only a recovery's `evidence`: moderation entries use the same key for something else.
          if (entry.changes['recovery'] != null) ...[
            if (entry.changes['evidence'] case final List<dynamic> kinds)
              Text('${context.tr(T.auditChecks)}: ${_checks(context, kinds)}', style: styles.bodySmall),
            if (entry.changes['no_verified_address'] == true) Text(context.tr(T.auditNoWarning), style: styles.bodySmall),
            if (entry.changes['dispute_reviewed'] == true) Text(context.tr(T.auditCheckedAgain), style: styles.bodySmall),
          ],
          if (entry.changes['reason'] is String && (entry.changes['reason'] as String).isNotEmpty)
            // A suggestion's note may be in another language than the screen: it keeps its own direction.
            Text(
              '${context.tr(T.auditReason)}: ${entry.changes['suggestion'] == null ? entry.changes['reason'] : isolated(entry.changes['reason'] as String)}',
              style: styles.bodySmall,
            ),
          Text(ltr(formatDateTime(entry.createdAt)), style: styles.bodySmall),
        ],
      ),
    );
  }
}

class AuditView extends StatefulWidget {
  const AuditView({super.key, required this.session});

  final Session session;

  @override
  State<AuditView> createState() => _AuditViewState();
}

/// The actions worth filtering by; the server accepts every action it knows.
const _filterActions = [
  'account_updated',
  'admin_role_set',
  'application_approved',
  'application_rejected',
  'selling_restricted',
  'selling_restored',
  'product_removed',
  'product_restored',
  'order_cancelled',
  'delivery_offered',
  'delivery_withdrawn',
  'delivery_returned',
  'delivery_recorded',
  'delivery_written_off',
];

final _date = RegExp(r'^\d{4}-\d{2}-\d{2}$');

class _AuditViewState extends State<AuditView> {
  final _search = TextEditingController();
  final _from = TextEditingController();
  final _to = TextEditingController();
  Timer? _debounce;
  String? _action;
  String _query = '';
  String _fromDate = '';
  String _toDate = '';
  int _page = 1;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    _from.dispose();
    _to.dispose();
    super.dispose();
  }

  void _typed() {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      if (!mounted) return;
      final from = _from.text.trim(), to = _to.text.trim();
      // Only a complete, well-formed date is sent; anything else waits.
      final nextFrom = _date.hasMatch(from) ? from : '';
      final nextTo = _date.hasMatch(to) ? to : '';
      if (_search.text.trim() != _query || nextFrom != _fromDate || nextTo != _toDate) {
        setState(() {
          _query = _search.text.trim();
          _fromDate = nextFrom;
          _toDate = nextTo;
          _page = 1;
        });
      }
    });
  }

  @override
  Widget build(BuildContext context) => PageBody(
    maxWidth: 760,
    children: [
      AppField(
        label: context.tr(T.search),
        hint: context.tr(T.searchHint),
        icon: Icons.search,
        controller: _search,
        onChanged: (_) => _typed(),
      ),
      Row(
        spacing: 10,
        children: [
          Expanded(child: AppField(label: context.tr(T.auditFrom), controller: _from, keyboard: TextInputType.datetime, onChanged: (_) => _typed())),
          Expanded(child: AppField(label: context.tr(T.auditTo), controller: _to, keyboard: TextInputType.datetime, onChanged: (_) => _typed())),
        ],
      ),
      DropdownButtonFormField<String?>(
        initialValue: _action,
        isExpanded: true,
        decoration: InputDecoration(labelText: context.tr(T.auditAction)),
        items: [
          DropdownMenuItem(value: null, child: Text(context.tr(T.all))),
          for (final a in _filterActions)
            DropdownMenuItem(
              value: a,
              child: Text(() {
                final grouped = _artisanAction(a);
                return grouped == null ? context.tr(_actionLabel(a)) : '${context.tr(grouped.$1)} · ${context.tr(grouped.$2)}';
              }()),
            ),
        ],
        onChanged: (v) => setState(() {
          _action = v;
          _page = 1;
        }),
      ),
      Loader<Paged<AuditEntry>>(
        key: ValueKey('$_page|$_action|$_query|$_fromDate|$_toDate'),
        session: widget.session,
        load: () => widget.session.api.auditLogs(
          page: _page,
          action: _action,
          search: _query,
          dateFrom: _fromDate,
          dateTo: _toDate,
        ),
        builder: (context, data, _) => data.results.isEmpty
            ? MessageState(icon: Icons.list_alt, title: context.tr(T.noEntries))
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 12,
                children: [
                  for (final entry in data.results) Section(children: [AuditTile(entry)]),
                  Pager(
                    page: _page,
                    shown: data.results.length,
                    total: data.count,
                    hasNext: data.hasNext,
                    onPage: (page) => setState(() => _page = page),
                  ),
                ],
              ),
      ),
    ],
  );
}
