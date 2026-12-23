/// The user list: search, filters, pages. Also the Super Admin's admin list.
library;

import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../l10n.dart';
import '../models.dart';
import '../session.dart';
import '../theme.dart';
import '../widgets.dart';
import 'user_detail.dart';
import 'user_form.dart';

const pageSize = 25;

class Pager extends StatelessWidget {
  const Pager({
    super.key,
    required this.page,
    required this.shown,
    required this.total,
    required this.hasNext,
    required this.onPage,
  });

  final int page;
  final int shown;
  final int total;
  final bool hasNext;
  final ValueChanged<int> onPage;

  @override
  Widget build(BuildContext context) {
    final first = (page - 1) * pageSize + 1;
    return Wrap(
      alignment: WrapAlignment.spaceBetween,
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 10,
      runSpacing: 10,
      children: [
        Text(
          context.tr(T.showing, '$first–${first + shown - 1} / $total'),
          style: Theme.of(context).textTheme.bodySmall,
        ),
        Wrap(
          spacing: 10,
          children: [
            OutlinedButton(
              onPressed: page > 1 ? () => onPage(page - 1) : null,
              child: Text(context.tr(T.previous)),
            ),
            OutlinedButton(
              onPressed: hasNext ? () => onPage(page + 1) : null,
              child: Text(context.tr(T.next)),
            ),
          ],
        ),
      ],
    );
  }
}

class UsersView extends StatefulWidget {
  const UsersView({
    super.key,
    required this.session,
    this.admins = false,
    this.initialStatus,
    this.initialRole,
  });

  final Session session;
  final bool admins;
  final String? initialStatus;
  final String? initialRole;

  @override
  State<UsersView> createState() => _UsersViewState();
}

class _UsersViewState extends State<UsersView> {
  final _search = TextEditingController();
  Timer? _debounce;
  String _query = '';
  late String? _role = widget.initialRole;
  late String? _status = widget.initialStatus;
  int _page = 1;
  int _version = 0;
  T? _notice;

  @override
  void dispose() {
    _debounce?.cancel();
    _search.dispose();
    super.dispose();
  }

  void _filter(VoidCallback change) => setState(() {
    change();
    _page = 1;
    _notice = null;
  });

  void _typed(String text) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () {
      final query = WesternDigits.convert(text.trim());
      if (query != _query) _filter(() => _query = query);
    });
  }

  void _clear() {
    _debounce?.cancel();
    _search.clear();
    _filter(() {
      _query = '';
      _role = null;
      _status = null;
    });
  }

  Future<Paged<Account>> _load() async {
    try {
      return await widget.session.api.users(
        search: _query,
        role: widget.admins ? 'admin' : _role,
        status: _status,
        page: _page,
      );
    } on ApiError catch (error) {
      // The last item of a later page can disappear; step back one page.
      if (error.code != 'not_found' || _page == 1) rethrow;
      _page--;
      return _load();
    }
  }

  Future<void> _open(Account account, {T? notice}) async {
    final result = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => UserDetailScreen(
          session: widget.session,
          userId: account.id,
          notice: notice,
        ),
      ),
    );
    if (!mounted) return;
    setState(() {
      _notice = result == 'deleted' ? T.deletedOk : null;
      _version++;
    });
  }

  Future<void> _create() async {
    final created = await Navigator.of(context).push<Account>(
      MaterialPageRoute(
        builder: (_) =>
            UserFormScreen(session: widget.session, asAdmin: widget.admins),
      ),
    );
    if (created != null && mounted) {
      await _open(created, notice: widget.admins ? T.userCreated : T.userInvited);
    }
  }

  Widget _dropdown(
    T label,
    String? value,
    List<(String?, T)> options,
    ValueChanged<String?> onChanged,
  ) => SizedBox(
    width: 220,
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 6,
      children: [
        Text(context.tr(label), style: Theme.of(context).textTheme.labelLarge),
        DropdownButtonFormField<String?>(
          // Rebuild when filters are cleared from outside.
          key: ValueKey('$label $value'),
          initialValue: value,
          isExpanded: true,
          items: [
            for (final (code, text) in options)
              DropdownMenuItem(value: code, child: Text(context.tr(text))),
          ],
          onChanged: onChanged,
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) {
    final me = widget.session.user!;
    final canCreate = widget.admins
        ? me.isSuperAdmin
        : me.can(Permission.users);
    return PageBody(
      maxWidth: 1100,
      children: [
        if (_notice != null) Notice.success(context.tr(_notice!)),
        AppField(
          label: context.tr(T.search),
          hint: context.tr(T.searchHint),
          icon: Icons.search,
          controller: _search,
          onChanged: _typed,
        ),
        Wrap(
          spacing: 12,
          runSpacing: 12,
          crossAxisAlignment: WrapCrossAlignment.end,
          children: [
            if (!widget.admins)
              _dropdown(T.role, _role, [
                (null, T.all),
                ('customer', T.customer),
                ('artisan', T.artisan),
                ('driver', T.driver),
                if (me.isSuperAdmin) ('admin', T.admin),
                if (me.isSuperAdmin) ('super_admin', T.superAdmin),
              ], (v) => _filter(() => _role = v)),
            _dropdown(T.status, _status, [
              (null, T.allButDeleted),
              ('active', T.active),
              ('inactive', T.inactive),
              ('suspended', T.suspended),
              ('deleted', T.deleted),
            ], (v) => _filter(() => _status = v)),
            FilledButton.icon(
              onPressed: canCreate ? _create : null,
              icon: const Icon(Icons.add),
              label: Text(
                context.tr(widget.admins ? T.createAdmin : T.createUser),
              ),
            ),
          ],
        ),
        if (!canCreate)
          Text(
            context.tr(T.needsPermission),
            style: Theme.of(context).textTheme.bodySmall,
          ),
        Loader<Paged<Account>>(
          key: ValueKey('$_query|$_role|$_status|$_page|$_version'),
          session: widget.session,
          load: _load,
          builder: (context, data, _) {
            if (data.results.isEmpty) {
              return MessageState(
                icon: Icons.search,
                title: context.tr(T.noUsers),
                text: context.tr(T.noUsersSub),
                action: context.tr(T.clearFilters),
                onAction: _clear,
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 12,
              children: [
                LayoutBuilder(
                  builder: (context, box) => box.maxWidth >= 760
                      ? _Table(data.results, _open)
                      : _Cards(data.results, _open),
                ),
                Pager(
                  page: _page,
                  shown: data.results.length,
                  total: data.count,
                  hasNext: data.hasNext,
                  onPage: (page) => setState(() {
                    _page = page;
                    _notice = null;
                  }),
                ),
              ],
            );
          },
        ),
      ],
    );
  }
}

class _Table extends StatelessWidget {
  const _Table(this.accounts, this.onOpen);

  final List<Account> accounts;
  final void Function(Account) onOpen;

  @override
  Widget build(BuildContext context) => Card(
    clipBehavior: Clip.antiAlias,
    child: LayoutBuilder(
      builder: (context, box) => SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: ConstrainedBox(
          constraints: BoxConstraints(minWidth: box.maxWidth),
          child: DataTable(
            columnSpacing: 20,
            dataRowMinHeight: 56,
            dataRowMaxHeight: 72,
            headingTextStyle: Theme.of(context).textTheme.labelMedium
                ?.copyWith(color: Palette.muted),
            columns: [
              for (final label in [
                T.fullName,
                T.email,
                T.phone,
                T.role,
                T.status,
              ])
                DataColumn(label: Text(context.tr(label))),
              const DataColumn(label: SizedBox.shrink()),
            ],
            rows: [
              for (final account in accounts)
                DataRow(
                  cells: [
                    DataCell(Text(account.fullName)),
                    DataCell(Latin(account.email)),
                    DataCell(Latin(account.phoneNumber)),
                    DataCell(RoleTags(account)),
                    DataCell(StatusTag(account.status ?? 'active')),
                    DataCell(
                      TextButton(
                        onPressed: () => onOpen(account),
                        child: Text(context.tr(T.view)),
                      ),
                    ),
                  ],
                ),
            ],
          ),
        ),
      ),
    ),
  );
}

class _Cards extends StatelessWidget {
  const _Cards(this.accounts, this.onOpen);

  final List<Account> accounts;
  final void Function(Account) onOpen;

  @override
  Widget build(BuildContext context) => Column(
    spacing: 10,
    children: [
      for (final account in accounts)
        Card(
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: () => onOpen(account),
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 6,
                children: [
                  Row(
                    spacing: 8,
                    children: [
                      Expanded(
                        child: Text(
                          account.fullName,
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                      ),
                      StatusTag(account.status ?? 'active'),
                    ],
                  ),
                  Latin(
                    account.email,
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                  RoleTags(account),
                ],
              ),
            ),
          ),
        ),
    ],
  );
}
