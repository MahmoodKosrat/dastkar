import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import 'models.dart';
import 'storage.dart';

/// Override with `--dart-define=API_URL=http://host:8000/api` (no trailing slash).
const _apiUrlOverride = String.fromEnvironment('API_URL');

String get apiBaseUrl => resolveApiUrl(
  _apiUrlOverride,
  release: kReleaseMode,
  android: !kIsWeb && defaultTargetPlatform == TargetPlatform.android,
);

/// A release build has no default and accepts only HTTPS. In development the Android emulator reaches the computer
/// through 10.0.2.2; web, desktop and the iOS simulator use the loopback address.
String resolveApiUrl(String override, {required bool release, required bool android}) {
  if (release) {
    final uri = Uri.tryParse(override);
    if (uri == null || uri.scheme != 'https' || uri.host.isEmpty) {
      throw StateError('A release build needs --dart-define=API_URL=https://...');
    }
  }
  if (override.isNotEmpty) return override;
  return 'http://${android ? '10.0.2.2' : '127.0.0.1'}:8000/api';
}

/// A failed request, described by the API's machine-readable codes. The
/// server's English messages are never shown to people.
class ApiError implements Exception {
  const ApiError(
    this.code, {
    this.status,
    this.fieldCodes = const {},
    this.retryAfter,
    this.review,
    this.report,
  });

  /// The server could not be reached.
  static const network = 'network';

  final String code;
  final int? status;
  final Map<String, List<String>> fieldCodes;
  final int? retryAfter;

  /// A refused review change carries the author's current review (only they ever receive it).
  final Map<String, dynamic>? review;

  /// A refusal that concerns a report carries it: the reporter's own report for `already_reported`, the Super Admin's
  /// report for a refused resolution (only those accounts ever receive it).
  final Map<String, dynamic>? report;

  /// The server answered with a refusal, so nothing happened. A lost answer or a server failure leaves that open.
  /// A server without email refuses before doing anything, with a 503.
  bool get refused => code == 'email_unavailable' || (status != null && status! >= 400 && status! < 500);

  @override
  String toString() => 'ApiError($status, $code, $fieldCodes)';
}

class ApiClient {
  ApiClient({required this._store, http.Client? client})
    : _client = client ?? http.Client();

  final KeyValueStore _store;
  final http.Client _client;

  /// Called when the server no longer accepts this session.
  void Function()? onSessionEnded;

  String? _access;
  String? _refresh;
  Future<void>? _refreshing;
  Future<void>? _replacing; // a change of tokens in flight: see [_newTokens]
  bool _passwordUncertain = false;
  Future<void> _storing = Future.value();
  int _generation = 0; // changes whenever the signed-in session changes

  bool get hasSession => _refresh != null;

  Future<void> restore() async {
    _access = await _store.read('access');
    _refresh = await _store.read('refresh');
  }

  // --- Authentication -------------------------------------------------------

  Future<Account> login(String email, String password) =>
      _signIn('auth/login/', {'email': email, 'password': password});

  Future<Account> register(Map<String, Object?> fields) =>
      _signIn('auth/register/', fields);

  /// What the list of signed-in devices calls this one: claimed by the app, for display only. None on a desktop.
  String? get _platform => kIsWeb
      ? 'web'
      : switch (defaultTargetPlatform) {
          TargetPlatform.android => 'android',
          TargetPlatform.iOS => 'ios',
          _ => null,
        };

  Future<Account> _signIn(String path, Map<String, Object?> body) async {
    final json = await _send('POST', path, body: body, auth: false, headers: {'x-dastkar-platform': ?_platform});
    _generation++;
    _passwordUncertain = false;
    await _saveTokens(json['access'] as String, json['refresh'] as String);
    return Account.fromJson(json['user'] as Map<String, dynamic>);
  }

  /// Always signs out locally; revoking on the server is best effort.
  Future<void> logout() async {
    final token = _refresh;
    await _clear();
    if (token != null) await _revoke(token);
  }

  Future<void> _revoke(String refresh) async {
    try {
      await _send(
        'POST',
        'auth/logout/',
        body: {'refresh': refresh},
        auth: false,
      );
    } on ApiError {
      // Offline, or already revoked. Nothing more can be done here.
    }
  }

  Future<Account> me() async => _account(await _send('GET', 'auth/me/'));

  Future<Account> saveLanguage(String code) async => _account(
    await _send('PATCH', 'auth/me/', body: {'preferred_language': code}),
  );

  /// The caller's own name, email and phone. Send only what changed: each sensitive field counts against the limit
  /// on password checks.
  Future<Account> updateMe(Map<String, Object?> changes) async =>
      _account(await _send('PATCH', 'auth/me/', body: changes));

  Future<Account> changePassword(String current, String next) =>
      _newTokens('auth/password/', {'current_password': current, 'new_password': next});

  Future<Account> signOutOthers(String current) =>
      _newTokens('auth/logout-others/', {'current_password': current});

  /// The server ends every token of the account and answers with new ones. While that runs no other signed-in
  /// request is sent, and one refused on an old token is sent again instead of ending the session. It is not a new
  /// sign-in: the generation stays, so answers already on their way are still applied.
  Future<Account> _newTokens(String path, Map<String, Object?> body) async {
    final generation = _generation;
    while (_replacing != null) {
      await _replacing; // inline: nothing may run between this check and closing below
    }
    final done = Completer<void>();
    _replacing = done.future; // closed before waiting, so that no refresh starts after the running one
    try {
      try {
        await _refreshing; // its answer must not arrive after the new tokens
      } on ApiError {
        // It has dealt with the session itself.
      }
      if (generation != _generation) throw const ApiError('session_expired', status: 401);
      final Map<String, dynamic> json;
      try {
        json = await _send('POST', path, body: body, replacing: true);
      } on ApiError catch (error) {
        // Never sent again. Without a clear refusal the tokens may already be replaced: asking with the old one
        // settles it, and ends the session if so. Not for a session that has ended: a later one is not touched.
        if (!error.refused && generation == _generation) {
          if (body.containsKey('new_password')) _passwordUncertain = true;
          try {
            await _send('GET', 'auth/me/', replacing: true);
          } on ApiError {
            // The session ended, or the server cannot be reached.
          }
        }
        rethrow;
      }
      if (generation != _generation) {
        // Signed out meanwhile: the new session must not stay usable.
        await _revoke(json['refresh'] as String);
        throw const ApiError('session_expired', status: 401);
      }
      _passwordUncertain = false;
      await _saveTokens(json['access'] as String, json['refresh'] as String);
      return Account.fromJson(json['user'] as Map<String, dynamic>);
    } finally {
      _replacing = null;
      done.complete();
    }
  }

  /// A password change got no clear answer: if the session now ends, the password may already be the new one.
  bool get passwordUncertain => _passwordUncertain;

  // --- Signed-in devices ----------------------------------------------------

  /// The account's own sign-ins that still work, the one used last first.
  Future<Paged<DeviceSession>> sessions({int page = 1}) async =>
      _paged(await _send('GET', 'auth/sessions/', query: {if (page > 1) 'page': '$page'}), DeviceSession.fromJson);

  /// Ends another of them. A lost answer leaves it open: nothing sends it again by itself.
  Future<void> endSession(String ref, String currentPassword) =>
      _send('POST', 'auth/sessions/$ref/end/', body: {'current_password': currentPassword});

  // --- Email: verification, forgotten passwords, activation -----------------

  Future<void> sendEmailCode() => _send('POST', 'auth/email/send-code/');

  Future<Account> verifyEmail(String code, String currentPassword) async =>
      _account(await _send('POST', 'auth/email/verify/', body: {'code': code, 'current_password': currentPassword}));

  /// The same answer for every address, with the number that goes with the emailed code to [resetPassword].
  Future<String> forgotPassword(String email) async =>
      (await _send('POST', 'auth/password/forgot/', body: {'email': email}, auth: false))['request'] as String;

  /// Also how an account made by an Admin gets its first password.
  Future<void> resetPassword(String request, String code, String newPassword) => _send(
    'POST',
    'auth/password/reset/',
    body: {'request': request, 'code': code, 'new_password': newPassword},
    auth: false,
  );

  /// The holder objects to a recovery of their account. False: none was open.
  Future<bool> disputeRecovery(String currentPassword) async =>
      (await _send('POST', 'auth/recovery/dispute/', body: {'current_password': currentPassword}))['disputed'] == true;

  // --- Administration -------------------------------------------------------

  Future<Paged<Account>> users({
    String search = '',
    String? role,
    String? status,
    int page = 1,
    int? pageSize,
  }) async => Paged.fromJson(
    await _send(
      'GET',
      'admin/users/',
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        'role': ?role,
        'status': ?status,
        if (page > 1) 'page': '$page',
        if (pageSize != null) 'page_size': '$pageSize',
      },
    ),
    Account.fromJson,
  );

  Future<Account> user(int id) async =>
      _account(await _send('GET', 'admin/users/$id/'));

  Future<Account> createUser(Map<String, Object?> fields) async =>
      _account(await _send('POST', 'admin/users/', body: fields));

  Future<Account> updateUser(int id, Map<String, Object?> changes) async =>
      _account(await _send('PATCH', 'admin/users/$id/', body: changes));

  Future<void> deleteUser(int id) => _send('DELETE', 'admin/users/$id/');

  Future<Paged<Account>> admins({int page = 1, int? pageSize}) async =>
      Paged.fromJson(
        await _send(
          'GET',
          'admin/admins/',
          query: {
            if (page > 1) 'page': '$page',
            if (pageSize != null) 'page_size': '$pageSize',
          },
        ),
        Account.fromJson,
      );

  Future<Account> createAdmin(Map<String, Object?> fields) async =>
      _account(await _send('POST', 'admin/admins/', body: fields));

  Future<Account> setAdmin(int id, List<String> permissions) async => _account(
    await _send('PUT', 'admin/admins/$id/', body: {'permissions': permissions}),
  );

  Future<void> revokeAdmin(int id) => _send('DELETE', 'admin/admins/$id/');

  Future<Paged<AuditEntry>> auditLogs({
    int page = 1,
    int? pageSize,
    String? action,
    String search = '',
    String dateFrom = '',
    String dateTo = '',
  }) async =>
      Paged.fromJson(
        await _send(
          'GET',
          'admin/audit-logs/',
          query: {
            if (page > 1) 'page': '$page',
            if (pageSize != null) 'page_size': '$pageSize',
            'action': ?action,
            if (search.trim().isNotEmpty) 'search': search.trim(),
            if (dateFrom.isNotEmpty) 'date_from': dateFrom,
            if (dateTo.isNotEmpty) 'date_to': dateTo,
          },
        ),
        AuditEntry.fromJson,
      );

  Future<Paged<CategorySuggestion>> mySuggestions({int page = 1}) async => _paged(
    await _send('GET', 'catalog/suggestions/', query: {if (page > 1) 'page': '$page'}),
    CategorySuggestion.fromJson,
  );

  Future<void> suggestCategory(String name, String reason) =>
      _send('POST', 'catalog/suggestions/', body: {'name': name, 'reason': reason});

  Future<Paged<CategorySuggestion>> adminSuggestions({int page = 1}) async => _paged(
    await _send('GET', 'admin/catalog/suggestions/', query: {if (page > 1) 'page': '$page'}),
    CategorySuggestion.fromJson,
  );

  Future<void> decideSuggestion(int id, {required bool approve, String note = ''}) => _send(
    'POST',
    'admin/catalog/suggestions/$id/decide/',
    body: {'decision': approve ? 'approved' : 'rejected', 'note': note},
  );

  Account _account(Map<String, dynamic> json) => Account.fromJson(json);

  /// The categories guests may see, named in [language]. Needs no sign-in.
  Future<List<PublicCategory>> publicCategories(String language) async {
    final json = await _send(
      'GET',
      'catalog/categories/',
      query: {'lang': language, 'page_size': '100'},
      auth: false,
    );
    return [
      for (final item in json['results'] as List<dynamic>? ?? const [])
        PublicCategory.fromJson(item as Map<String, dynamic>),
    ];
  }

  /// Every visible category with its subcategories (the public catalog API).
  Future<List<CategoryTree>> catalogTree(String language) async {
    final list = await _send(
      'GET',
      'catalog/categories/',
      query: {'lang': language, 'page_size': '100'},
      auth: false,
    );
    return Future.wait([
      for (final c in list['results'] as List<dynamic>)
        _send(
          'GET',
          'catalog/categories/${(c as Map<String, dynamic>)['id']}/',
          query: {'lang': language},
          auth: false,
        ).then(CategoryTree.fromJson),
    ]);
  }

  /// Headers for private pictures. Refreshes the sign-in first if it has expired.
  Future<Map<String, String>> imageHeaders() async {
    while (_replacing != null) {
      await _replacing;
    }
    final fresh = _headersAt;
    if (fresh == null ||
        DateTime.now().difference(fresh) > const Duration(minutes: 10)) {
      await me();
      _headersAt = DateTime.now();
    }
    return {'authorization': 'Bearer $_access'};
  }

  DateTime? _headersAt;

  /// Which signed-in session this is; it changes on every sign-in and sign-out.
  int get generation => _generation;

  /// A private picture's bytes, for the session that asked. The token goes only to the API's own
  /// origin, and an answer that arrives after the session changed is refused: one account's picture
  /// is never shown to, or cached for, the next.
  Future<Uint8List> privateBytes(String url) async {
    final generation = _generation;
    final uri = Uri.parse(url);
    if (uri.origin != Uri.parse(apiBaseUrl).origin) throw const ApiError('not_found', status: 404);
    final headers = await imageHeaders();
    final http.Response response;
    try {
      response = await _client.get(uri, headers: headers).timeout(const Duration(seconds: 15));
    } on Exception {
      throw const ApiError(ApiError.network);
    }
    if (generation != _generation) throw const ApiError('session_expired', status: 401);
    if (response.statusCode != 200) throw ApiError('not_found', status: response.statusCode);
    return response.bodyBytes;
  }

  // --- Artisan applications and specialties ---------------------------------

  Future<ArtisanMe> artisanMe() async {
    final json = await _send('GET', 'artisans/me/');
    try {
      return ArtisanMe.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error'); // not the API's answer
    }
  }

  ArtisanApplication _application(Map<String, dynamic> json) =>
      ArtisanApplication.fromJson(json);

  /// The open application, or a new draft ([copyFrom]: an earlier application of
  /// this account whose business details pre-fill it).
  Future<ArtisanApplication> startApplication({int? copyFrom}) async =>
      _application(
        await _send(
          'POST',
          'artisans/application/',
          body: copyFrom == null ? null : {'copy_from': copyFrom},
        ),
      );

  Future<List<MyApplicationRow>> myApplications() async => [
    for (final a in (await _send('GET', 'artisans/applications/'))['items'] as List<dynamic>)
      MyApplicationRow.fromJson(a as Map<String, dynamic>),
  ];

  Future<SellingStatus> sellingStatus(int profileId) async => SellingStatus.fromJson(
    await _send('GET', 'admin/artisans/profiles/$profileId/restriction/'),
  );

  /// A [reason] restricts selling; null lifts the restriction.
  Future<SellingStatus> setSelling(int profileId, {String? reason}) async =>
      SellingStatus.fromJson(
        await _send(
          reason == null ? 'DELETE' : 'POST',
          'admin/artisans/profiles/$profileId/restriction/',
          body: reason == null ? null : {'reason': reason},
        ),
      );

  Future<ArtisanApplication> saveApplication(
    Map<String, Object?> fields,
  ) async => _application(
    await _send('PATCH', 'artisans/application/', body: fields),
  );

  Future<ArtisanApplication> submitApplication() async =>
      _application(await _send('POST', 'artisans/application/submit/'));

  Future<ArtisanApplication> withdrawApplication() async =>
      _application(await _send('POST', 'artisans/application/withdraw/'));

  /// [kind] is `logo`, `cover` or `portfolio`.
  Future<ArtisanApplication> uploadApplicationImage(
    String kind,
    List<int> bytes,
    String filename,
  ) async => _application(
    await _send(
      kind == 'portfolio' ? 'POST' : 'PUT',
      'artisans/application/$kind/',
      upload: (bytes: bytes, name: filename),
    ),
  );

  Future<ArtisanApplication> removeApplicationImage(
    String kind, [
    int? id,
  ]) async => _application(
    await _send(
      'DELETE',
      id == null
          ? 'artisans/application/$kind/'
          : 'artisans/application/portfolio/$id/',
    ),
  );

  Future<ArtisanProfile> mySpecialties() async =>
      ArtisanProfile.fromJson(await _send('GET', 'artisans/specialties/'));

  Future<List<SpecialtyRequestRow>> specialtyRequestHistory() async => [
    for (final r
        in (await _send('GET', 'artisans/specialties/requests/'))['items']
            as List<dynamic>)
      SpecialtyRequestRow.fromJson(r as Map<String, dynamic>),
  ];

  Future<void> requestSpecialties(List<int> subcategories) => _send(
    'POST',
    'artisans/specialties/requests/',
    body: {'subcategories': subcategories},
  );

  // --- The shop ---------------------------------------------------------------

  Shop _shop(Map<String, dynamic> json) {
    try {
      return Shop.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error'); // not the API's answer
    }
  }

  Future<Shop> myShop() async => _shop(await _send('GET', 'artisans/shop/'));

  Future<Shop> saveShop(Map<String, Object?> fields) async =>
      _shop(await _send('PATCH', 'artisans/shop/', body: fields));

  /// [kind] is `logo` or `cover`.
  Future<Shop> uploadShopPicture(String kind, List<int> bytes, String name) async =>
      _shop(await _send('PUT', 'artisans/shop/$kind/', upload: (bytes: bytes, name: name)));

  Future<Shop> removeShopPicture(String kind) async =>
      _shop(await _send('DELETE', 'artisans/shop/$kind/'));

  Future<Shop> addShopImage(List<int> bytes, String name, String caption) async => _shop(
    await _send(
      'POST',
      'artisans/shop/portfolio/',
      upload: (bytes: bytes, name: name),
      fields: {if (caption.trim().isNotEmpty) 'caption': caption.trim()},
    ),
  );

  Future<Shop> editShopImage(int id, Map<String, Object?> fields) async =>
      _shop(await _send('PATCH', 'artisans/shop/portfolio/$id/', body: fields));

  Future<Shop> deleteShopImage(int id) async =>
      _shop(await _send('DELETE', 'artisans/shop/portfolio/$id/'));

  Future<Shop> reorderShopImages(List<int> ids) async =>
      _shop(await _send('POST', 'artisans/shop/portfolio/order/', body: {'ids': ids}));

  /// Copies one of the Artisan's own application pictures into the public shop.
  Future<Shop> publishApplicationPicture(String kind, {int? id}) async => _shop(
    await _send(
      'POST',
      'artisans/shop/publish-application-picture/',
      body: {'kind': kind, 'id': ?id, 'confirm': true},
    ),
  );

  Future<Paged<ShopRow>> shops({
    String search = '',
    String city = '',
    int? specialty,
    int page = 1,
  }) async => _paged(
    await _send(
      'GET',
      'shops/',
      auth: false,
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        if (city.trim().isNotEmpty) 'city': city.trim(),
        if (specialty != null) 'specialty': '$specialty',
        if (page > 1) 'page': '$page',
      },
    ),
    ShopRow.fromJson,
  );

  Future<Shop> shop(String slug) async =>
      _shop(await _send('GET', 'shops/$slug/', auth: false));

  // --- Products (Artisan) -------------------------------------------------------

  Product _product(Map<String, dynamic> json) {
    try {
      return Product.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<ProductSetup> productSetup() async =>
      ProductSetup.fromJson(await _send('GET', 'artisans/products/schema/'));

  Future<Paged<Product>> myProducts({String? status, int page = 1}) async => Paged.fromJson(
    await _send('GET', 'artisans/products/', query: {'status': ?status, if (page > 1) 'page': '$page'}),
    _product,
  );

  Future<Product> product(int id) async => _product(await _send('GET', 'artisans/products/$id/'));

  Future<Product> createProduct(Map<String, Object?> fields) async =>
      _product(await _send('POST', 'artisans/products/', body: fields));

  Future<Product> saveProduct(int id, Map<String, Object?> fields) async =>
      _product(await _send('PATCH', 'artisans/products/$id/', body: fields));

  /// [action] is `publish`, `hide`, `archive` or `duplicate`.
  Future<Product> productAction(int id, String action) async =>
      _product(await _send('POST', 'artisans/products/$id/$action/'));

  Future<Product> addProductImage(int id, List<int> bytes, String name) async => _product(
    await _send('POST', 'artisans/products/$id/images/', upload: (bytes: bytes, name: name)),
  );

  Future<Product> deleteProductImage(int id, int imageId) async =>
      _product(await _send('DELETE', 'artisans/products/$id/images/$imageId/'));

  Future<Product> setProductCover(int id, int imageId) async =>
      _product(await _send('POST', 'artisans/products/$id/images/$imageId/cover/'));

  Future<Product> reorderProductImages(int id, List<int> ids) async =>
      _product(await _send('POST', 'artisans/products/$id/images/order/', body: {'ids': ids}));

  // --- Products (public) ----------------------------------------------------------

  Future<Paged<ProductRow>> shopProducts(String slug, String language, {int page = 1}) async =>
      Paged.fromJson(
        await _send(
          'GET',
          'shops/$slug/products/',
          auth: false,
          query: {'lang': language, if (page > 1) 'page': '$page'},
        ),
        ProductRow.fromJson,
      );

  Future<PublicProduct> publicProduct(int id, String language) async {
    final json = await _send('GET', 'products/$id/', auth: false, query: {'lang': language});
    try {
      return PublicProduct.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  // --- Reviews and ratings (Phase 12) ---------------------------------------------------

  /// The public reviews of a public product, newest first. A product that is not public is a 404.
  Future<Paged<PublicReview>> productReviews(int product, {int page = 1}) async =>
      _paged(await _send('GET', 'products/$product/reviews/', auth: false, query: {if (page > 1) 'page': '$page'}), PublicReview.fromJson);

  /// The Customer's products that may still be reviewed, one line per product.
  Future<Paged<PendingReview>> pendingReviews({int page = 1}) async =>
      _paged(await _send('GET', 'reviews/pending/', query: {if (page > 1) 'page': '$page'}), PendingReview.fromJson);

  /// The author's own reviews in every state; [state] may be `published`, `withdrawn` or `hidden`.
  Future<Paged<OwnReview>> myReviews({String? state, int page = 1}) async => _paged(
    await _send('GET', 'reviews/mine/', query: {'state': ?state, if (page > 1) 'page': '$page'}),
    OwnReview.fromJson,
  );

  OwnReview _review(Map<String, dynamic> json) {
    try {
      return OwnReview.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// Creates the review, or answers with it again when the same one already stands (a repeat is safe).
  Future<OwnReview> createReview({required int product, required int rating, required String body}) async =>
      _review(await _send('POST', 'reviews/', body: {'product': product, 'rating': rating, if (body.isNotEmpty) 'body': body}));

  /// Always sends the version the change was made from; a stale one is refused, never replayed.
  Future<OwnReview> editReview(String ref, int version, {required int rating, required String body}) async => _review(
    await _send('PATCH', 'reviews/$ref/', body: {'expected_version': version, 'rating': rating, 'body': body}),
  );

  Future<OwnReview> withdrawReview(String ref, int version) async =>
      _review(await _send('POST', 'reviews/$ref/withdraw/', body: {'expected_version': version}));

  Future<OwnReview> republishReview(String ref, int version) async =>
      _review(await _send('POST', 'reviews/$ref/republish/', body: {'expected_version': version}));


  // --- Reports and review moderation (Stage 12.5) --------------------------------------------

  MyReport _myReport(Map<String, dynamic> json) {
    try {
      return MyReport.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// Files a report. The same [key] with the same request is answered with the original report, so an unanswered
  /// request may be sent again unchanged; the server never makes a second report from a repeat.
  Future<MyReport> fileReport(String key, {required String type, required Object target, required String reason, required String details}) async =>
      _myReport(
        await _send(
          'POST',
          'reports/',
          body: {'target_type': type, 'target': target, 'reason': reason, if (details.isNotEmpty) 'details': details},
          headers: {'idempotency-key': key},
        ),
      );

  /// The Customer's own reports, newest first; [status] may be `open`, `closed` or `withdrawn`.
  Future<Paged<MyReport>> myReports({String? status, int page = 1}) async =>
      _paged(await _send('GET', 'reports/mine/', query: {'status': ?status, if (page > 1) 'page': '$page'}), MyReport.fromJson);

  Future<MyReport> withdrawReport(String ref) async => _myReport(await _send('POST', 'reports/$ref/withdraw/', body: const {}));

  AdminReportDetail _adminReport(Map<String, dynamic> json) {
    try {
      return AdminReportDetail.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  AdminReview _adminReview(Map<String, dynamic> json) {
    try {
      return AdminReview.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// The Super Admin's queue: open reports oldest first, then closed ones by latest closure.
  Future<Paged<AdminReportRow>> adminReports({String? status, String? type, int page = 1}) async => _paged(
    await _send('GET', 'admin/reports/', query: {'status': ?status, 'target_type': ?type, if (page > 1) 'page': '$page'}),
    AdminReportRow.fromJson,
  );

  Future<AdminReportDetail> adminReport(int id) async => _adminReport(await _send('GET', 'admin/reports/$id/'));

  /// The audit entries that would show an action on the report's target now. Advisory: resolving checks again.
  Future<List<EvidenceItem>> reportEvidence(int id) async {
    final json = await _send('GET', 'admin/reports/$id/evidence/');
    try {
      return [for (final e in json['results'] as List<dynamic>) EvidenceItem.fromJson(e as Map<String, dynamic>)];
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// Closes a report. [body] is exactly what was decided (outcome, note, action, evidence or the review's version and a
  /// hide reason); the same body again is a replay, any other against a closed report is refused.
  Future<AdminReportDetail> resolveReport(int id, Map<String, Object?> body) async =>
      _adminReport(await _send('POST', 'admin/reports/$id/resolve/', body: body));

  Future<Paged<AdminReview>> adminReviews({String? state, int? product, String search = '', int page = 1}) async => _paged(
    await _send(
      'GET',
      'admin/reviews/',
      query: {'state': ?state, if (product != null) 'product': '$product', if (search.isNotEmpty) 'q': search, if (page > 1) 'page': '$page'},
    ),
    AdminReview.fromJson,
  );

  Future<AdminReview> adminReview(int id) async => _adminReview(await _send('GET', 'admin/reviews/$id/'));

  /// Always sends the version the Super Admin was looking at: a stale one is refused, never sent again with a newer one.
  Future<AdminReview> hideReview(int id, int version, String reason) async =>
      _adminReview(await _send('POST', 'admin/reviews/$id/hide/', body: {'expected_version': version, 'reason': reason}));

  Future<AdminReview> restoreReview(int id, int version) async =>
      _adminReview(await _send('POST', 'admin/reviews/$id/restore/', body: {'expected_version': version}));

  // --- Marketplace --------------------------------------------------------------

  /// A malformed answer is a server error, like for the other parsed responses.
  Paged<R> _paged<R>(Map<String, dynamic> json, R Function(Map<String, dynamic>) item) {
    try {
      return Paged.fromJson(json, item);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<Paged<ProductRow>> products(ProductFilters filters, String language, {int page = 1, int pageSize = 20}) async =>
      _paged(
        await _send('GET', 'products/', auth: false, query: filters.query(language, page, pageSize)),
        ProductRow.fromJson,
      );

  Future<List<FilterDef>> productFilters(int? category, int? subcategory, String language) async {
    final json = await _send(
      'GET',
      'products/filters/',
      auth: false,
      query: {
        'lang': language,
        if (subcategory != null) 'subcategory': '$subcategory' else if (category != null) 'category': '$category',
      },
    );
    return [for (final d in json['attributes'] as List<dynamic>) FilterDef.fromJson(d as Map<String, dynamic>)];
  }

  Future<({Set<int> products, Set<String> shops})> favoriteIds() async {
    final json = await _send('GET', 'favorites/ids/');
    return (
      products: {for (final id in json['products'] as List<dynamic>) id as int},
      shops: {for (final slug in json['shops'] as List<dynamic>) slug as String},
    );
  }

  Future<Paged<SavedProduct>> savedProducts(String language, {int page = 1}) async => _paged(
    await _send('GET', 'favorites/products/', query: {'lang': language, if (page > 1) 'page': '$page'}),
    SavedProduct.fromJson,
  );

  Future<Paged<SavedShop>> savedShops({int page = 1}) async => _paged(
    await _send('GET', 'favorites/shops/', query: {if (page > 1) 'page': '$page'}),
    SavedShop.fromJson,
  );

  Future<void> setFavoriteProduct(int id, bool saved) =>
      _send(saved ? 'PUT' : 'DELETE', 'favorites/products/$id/');

  Future<void> setFavoriteShop(String slug, bool saved) =>
      _send(saved ? 'PUT' : 'DELETE', 'favorites/shops/$slug/');

  // --- Cart and addresses -------------------------------------------------------

  Future<CartData> _cart(String method, String path, [Map<String, Object?>? body]) async {
    final json = await _send(method, path, body: body);
    try {
      return CartData.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<CartData> cart() => _cart('GET', 'cart/');
  Future<CartData> addToCart(int product, {int quantity = 1, bool replace = false}) =>
      _cart('POST', 'cart/items/', {'product': product, 'quantity': quantity, 'replace': replace});
  Future<CartData> setCartQuantity(int product, int quantity) =>
      _cart('PUT', 'cart/items/$product/', {'quantity': quantity});
  Future<CartData> removeFromCart(int product) => _cart('DELETE', 'cart/items/$product/');
  Future<CartData> clearCart() => _cart('DELETE', 'cart/');

  Future<OrderSummary> _order(String method, String path, {Map<String, Object?>? body, String? key}) async =>
      _summary(await _send(method, path, body: body, headers: key == null ? null : {'idempotency-key': key}));

  OrderSummary _summary(Map<String, dynamic> json) {
    try {
      return OrderSummary.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<OrderSummary> previewOrder(Map<String, Object?> choice) => _order('POST', 'orders/preview/', body: choice);

  /// The same [key] with the same [body] always answers with the same order.
  Future<OrderSummary> placeOrder(String key, Map<String, Object?> body) =>
      _order('POST', 'orders/', body: body, key: key);

  /// The order this key made; `not_found` when it made none. Creates nothing.
  Future<OrderSummary> lookupOrder(String key) => _order('GET', 'orders/lookup/', key: key);

  /// Gives the key up. Answers with the order when one was already made, else null.
  Future<OrderSummary?> abandonOrder(String key) async {
    final json = await _send('POST', 'orders/abandon/', headers: {'idempotency-key': key});
    return json.isEmpty ? null : _summary(json);
  }

  Future<OrderSummary> order(int id) => _order('GET', 'orders/$id/');

  /// The account's own orders, newest first.
  Future<Paged<OrderSummary>> orders({required bool past, int page = 1}) async => _paged(
    await _send('GET', 'orders/', query: {'state': past ? 'past' : 'active', if (page > 1) 'page': '$page'}),
    OrderSummary.fromJson,
  );

  Future<OrderSummary> cancelOrder(int id) => _order('POST', 'orders/$id/cancel/');

  /// The orders the signed-in Artisan's shop received; [state] is new, active or past.
  Future<Paged<OrderSummary>> shopOrders(String state, {int page = 1}) async => _paged(
    await _send('GET', 'artisans/orders/', query: {'state': state, if (page > 1) 'page': '$page'}),
    OrderSummary.fromJson,
  );

  Future<Paged<OrderSummary>> adminOrders({
    String search = '',
    String? status,
    String? payment,
    int? shop,
    bool attention = false,
    String? from,
    String? to,
    int page = 1,
  }) async => _paged(
    await _send(
      'GET',
      'admin/orders/',
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        'status': ?status,
        'payment_status': ?payment,
        if (shop != null) 'shop': '$shop',
        if (attention) 'attention': '1',
        'from': ?from,
        'to': ?to,
        if (page > 1) 'page': '$page',
      },
    ),
    OrderSummary.fromJson,
  );

  Future<OrderSummary> adminOrder(int id) => _order('GET', 'admin/orders/$id/');

  Future<OrderSummary> adminCancelOrder(int id, String reason) =>
      _order('POST', 'admin/orders/$id/cancel/', body: {'reason': reason});

  Future<OrderSummary> shopOrder(int id) => _order('GET', 'artisans/orders/$id/');

  Future<OrderSummary> shopOrderAction(int id, String action, [String? reason]) =>
      _order('POST', 'artisans/orders/$id/$action/', body: reason == null ? const {} : {'reason': reason});

  /// Simulated payment: `success` or `decline`. Repeating it changes nothing.
  Future<OrderSummary> payOrder(int id, String outcome) =>
      _order('POST', 'orders/$id/pay/', body: {'outcome': outcome});

  Future<List<Address>> addresses() async {
    final json = await _send('GET', 'addresses/');
    try {
      return [for (final a in json['results'] as List<dynamic>) Address.fromJson(a as Map<String, dynamic>)];
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<void> saveAddress(int? id, Map<String, Object?> fields) =>
      _send(id == null ? 'POST' : 'PATCH', id == null ? 'addresses/' : 'addresses/$id/', body: fields);
  Future<void> deleteAddress(int id) => _send('DELETE', 'addresses/$id/');

  // --- Super Admin: attributes and products -------------------------------------------

  AttrDefinition _definition(Map<String, dynamic> json) => AttrDefinition.fromJson(json);

  Future<Paged<AttrDefinition>> attributes({String? status, int? category, int page = 1}) async =>
      Paged.fromJson(
        await _send(
          'GET',
          'admin/catalog/attributes/',
          query: {'status': ?status, if (category != null) 'category': '$category', if (page > 1) 'page': '$page'},
        ),
        _definition,
      );

  Future<AttrDefinition> createAttribute(Map<String, Object?> fields) async =>
      _definition(await _send('POST', 'admin/catalog/attributes/', body: fields));

  Future<AttrDefinition> updateAttribute(int id, Map<String, Object?> fields) async =>
      _definition(await _send('PATCH', 'admin/catalog/attributes/$id/', body: fields));

  Future<AttrDefinition> setAttributeArchived(int id, bool archived) async => _definition(
    await _send('POST', 'admin/catalog/attributes/$id/${archived ? 'archive' : 'restore'}/'),
  );

  Future<AttrDefinition> addAttributeOption(int id, Map<String, Object?> fields) async =>
      _definition(await _send('POST', 'admin/catalog/attributes/$id/options/', body: fields));

  Future<AttrDefinition> setOptionArchived(int optionId, bool archived) async => _definition(
    await _send('POST', 'admin/catalog/attribute-options/$optionId/${archived ? 'archive' : 'restore'}/'),
  );

  String _shown(Object? value, String unit) {
    final text = value is List ? value.join(', ') : '$value';
    return unit.isEmpty ? text : '$text $unit';
  }

  Future<AdminOverview> adminOverview() async {
    try {
      return AdminOverview.fromJson(await _send('GET', 'admin/overview/'));
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<Paged<ShopAdminRow>> adminShops({String search = '', String? filter, int page = 1}) async => _paged(
    await _send(
      'GET',
      'admin/artisans/profiles/',
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        // filter: restricted, public or notpublic
        if (filter == 'restricted') 'restricted': 'true',
        if (filter == 'public') 'public': 'true',
        if (filter == 'notpublic') 'public': 'false',
        if (page > 1) 'page': '$page',
      },
    ),
    ShopAdminRow.fromJson,
  );

  Future<({List<ModerationEntry> history, List<({String label, String value})> attributes})> adminProductExtras(int id, String language) async {
    final json = await _send('GET', 'admin/artisans/products/$id/', query: {'lang': language});
    try {
      return (
        history: [for (final e in json['moderation_history'] as List<dynamic>) ModerationEntry.fromJson(e as Map<String, dynamic>)],
        attributes: [
          for (final a in json['attribute_view'] as List<dynamic>)
            (label: (a as Map<String, dynamic>)['label'] as String, value: _shown(a['value'], a['unit'] as String? ?? '')),
        ],
      );
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<Paged<AdminProductRow>> adminProducts({String? status, String search = '', int? shop, String? visible, int page = 1}) async =>
      Paged.fromJson(
        await _send(
          'GET',
          'admin/artisans/products/',
          query: {
            'status': ?status,
            if (shop != null) 'shop': '$shop',
            'visible': ?visible,
            if (search.trim().isNotEmpty) 'search': search.trim(),
            if (page > 1) 'page': '$page',
          },
        ),
        AdminProductRow.fromJson,
      );

  Future<Product> adminProduct(int id) async =>
      _product(await _send('GET', 'admin/artisans/products/$id/'));

  Future<Product> removeProduct(int id, String reason) async =>
      _product(await _send('POST', 'admin/artisans/products/$id/remove/', body: {'reason': reason}));

  Future<Product> restoreProduct(int id) async =>
      _product(await _send('POST', 'admin/artisans/products/$id/restore/'));

  /// [scope]: orders (as a Customer), shop_orders (as the shop's owner); none: decisions and product moderation.
  Future<void> markNotificationsRead({String? scope}) async {
    await _send('POST', 'artisans/notifications/', query: {'scope': ?scope});
  }

  // --- Artisan applications (reviewers) ---------------------------------------

  Future<ReviewCounts> reviewCounts() async =>
      ReviewCounts.fromJson(await _send('GET', 'admin/artisans/summary/'));

  Future<Paged<ApplicationRow>> applications({
    String search = '',
    String? status,
    int? category,
    int? subcategory,
    bool oldestFirst = false,
    int page = 1,
  }) async => Paged.fromJson(
    await _send(
      'GET',
      'admin/artisans/applications/',
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        'status': ?status,
        if (category != null) 'category': '$category',
        if (subcategory != null) 'subcategory': '$subcategory',
        if (oldestFirst) 'ordering': 'submitted_at',
        if (page > 1) 'page': '$page',
      },
    ),
    ApplicationRow.fromJson,
  );

  Future<ArtisanApplication> reviewApplication(int id) async =>
      _application(await _send('GET', 'admin/artisans/applications/$id/'));

  /// [action] is `approve`, `reject`, `request-changes` or `note`.
  Future<ArtisanApplication> decideApplication(
    int id,
    String action,
    Map<String, Object?> body,
  ) async => _application(
    await _send('POST', 'admin/artisans/applications/$id/$action/', body: body),
  );

  Future<Paged<SpecialtyRequestRow>> specialtyRequests({
    String? status,
    int page = 1,
  }) async => Paged.fromJson(
    await _send(
      'GET',
      'admin/artisans/specialty-requests/',
      query: {'status': ?status, if (page > 1) 'page': '$page'},
    ),
    SpecialtyRequestRow.fromJson,
  );

  Future<void> decideSpecialtyRequest(
    int id,
    bool approve,
    String message,
  ) => _send(
    'POST',
    'admin/artisans/specialty-requests/$id/${approve ? 'approve' : 'reject'}/',
    body: {'message': message},
  );

  // --- Categories (administration) -------------------------------------------

  Future<CatalogSummary> catalogSummary() async {
    final json = await _send('GET', 'admin/catalog/summary/');
    return (
      categories: CatalogCounts.fromJson(
        json['categories'] as Map<String, dynamic>,
      ),
      subcategories: CatalogCounts.fromJson(
        json['subcategories'] as Map<String, dynamic>,
      ),
    );
  }

  /// One page of categories, in display order. [status] is `active`,
  /// `inactive` or `archived`.
  Future<Paged<CatalogItem>> categories({
    String search = '',
    String? status,
    int page = 1,
    int pageSize = 100,
  }) async => Paged.fromJson(
    await _send(
      'GET',
      'admin/catalog/categories/',
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        'status': ?status,
        if (page > 1) 'page': '$page',
        'page_size': '$pageSize',
      },
    ),
    CatalogItem.fromJson,
  );

  /// A category with all of its subcategories.
  Future<CatalogItem> category(int id) async => CatalogItem.fromJson(
    await _send('GET', 'admin/catalog/categories/$id/'),
  );

  Future<CatalogItem> createCategory(Map<String, Object?> fields) async =>
      CatalogItem.fromJson(
        await _send('POST', 'admin/catalog/categories/', body: fields),
      );

  Future<CatalogItem> updateCategory(
    int id,
    Map<String, Object?> changes,
  ) async => CatalogItem.fromJson(
    await _send('PATCH', 'admin/catalog/categories/$id/', body: changes),
  );

  Future<CatalogItem> createSubcategory(
    int categoryId,
    Map<String, Object?> fields,
  ) async => CatalogItem.fromJson(
    await _send(
      'POST',
      'admin/catalog/categories/$categoryId/subcategories/',
      body: fields,
    ),
  );

  Future<CatalogItem> updateSubcategory(
    int id,
    Map<String, Object?> changes,
  ) async => CatalogItem.fromJson(
    await _send('PATCH', 'admin/catalog/subcategories/$id/', body: changes),
  );

  /// Archives or restores. [kind] is `categories` or `subcategories`.
  Future<void> setArchived(String kind, int id, bool archived) => _send(
    'POST',
    'admin/catalog/$kind/$id/${archived ? 'archive' : 'restore'}/',
  );

  /// [ids] lists every record of the group, in the new order.
  Future<void> reorderCategories(List<int> ids) =>
      _send('POST', 'admin/catalog/categories/reorder/', body: {'ids': ids});

  Future<void> reorderSubcategories(int categoryId, List<int> ids) => _send(
    'POST',
    'admin/catalog/categories/$categoryId/subcategories/reorder/',
    body: {'ids': ids},
  );

  Future<void> uploadImage(
    String kind,
    int id,
    List<int> bytes,
    String filename,
  ) => _send(
    'PUT',
    'admin/catalog/$kind/$id/image/',
    upload: (bytes: bytes, name: filename),
  );

  Future<void> removeImage(String kind, int id) =>
      _send('DELETE', 'admin/catalog/$kind/$id/image/');

  // --- Custom requests (the Customer's) ---------------------------------------

  CustomRequestData _custom(Map<String, dynamic> json) {
    try {
      return CustomRequestData.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// The account's own requests, newest first: drafts and open ones, or the closed ones.
  Future<Paged<CustomRequestData>> customRequests({required bool closed, int page = 1}) async => _paged(
    await _send('GET', 'custom/requests/', query: {'state': closed ? 'closed' : 'open', if (page > 1) 'page': '$page'}),
    CustomRequestData.fromJson,
  );

  Future<CustomRequestData> customRequest(int id) async => _custom(await _send('GET', 'custom/requests/$id/'));

  /// A new draft; [fields] name the shop by its slug.
  Future<CustomRequestData> createCustomRequest(Map<String, Object?> fields) async =>
      _custom(await _send('POST', 'custom/requests/', body: fields));

  Future<CustomRequestData> saveCustomRequest(int id, Map<String, Object?> fields) async =>
      _custom(await _send('PATCH', 'custom/requests/$id/', body: fields));

  Future<void> deleteCustomRequest(int id) => _send('DELETE', 'custom/requests/$id/');

  /// Repeating it on a request already submitted changes nothing.
  Future<CustomRequestData> submitCustomRequest(int id) async =>
      _custom(await _send('POST', 'custom/requests/$id/submit/', body: const {}));

  Future<CustomRequestData> withdrawCustomRequest(int id) async =>
      _custom(await _send('POST', 'custom/requests/$id/withdraw/', body: const {}));

  Future<CustomRequestData> addCustomImage(int id, List<int> bytes, String name) async =>
      _custom(await _send('POST', 'custom/requests/$id/images/', upload: (bytes: bytes, name: name)));

  Future<CustomRequestData> deleteCustomImage(int id, int imageId) async =>
      _custom(await _send('DELETE', 'custom/requests/$id/images/$imageId/'));

  /// The Customer turns the quotation on offer down, with an optional note for the shop.
  Future<CustomRequestData> declineQuote(int id, int quoteId, String note) async =>
      _custom(await _send('POST', 'custom/requests/$id/quotes/$quoteId/decline/', body: {if (note.isNotEmpty) 'note': note}));

  /// What accepting would make now (`fulfillment`, `address`, `payment_method`): the same shape as a
  /// checkout review. Reads only.
  Future<OrderSummary> previewAcceptQuote(int id, int quoteId, Map<String, Object?> choice) =>
      _order('POST', 'custom/requests/$id/quotes/$quoteId/accept/preview/', body: choice);

  /// Accepts with what the Customer reviewed. The server keys it by the quotation, so sending the same
  /// body again returns the same order and can never make a second one.
  Future<OrderSummary> acceptQuote(int id, int quoteId, Map<String, Object?> body) =>
      _order('POST', 'custom/requests/$id/quotes/$quoteId/accept/', body: body);

  // --- Custom requests (the shop's) -------------------------------------------

  /// Requests to the signed-in Artisan's shop; [state] is new, quoted or closed.
  Future<Paged<CustomRequestData>> shopCustomRequests(String state, {int page = 1}) async => _paged(
    await _send('GET', 'custom/shop/requests/', query: {'state': state, if (page > 1) 'page': '$page'}),
    CustomRequestData.fromJson,
  );

  Future<CustomRequestData> shopCustomRequest(int id) async => _custom(await _send('GET', 'custom/shop/requests/$id/'));

  // --- Custom requests (the Super Admin's, read only) ----------------------------

  Future<Paged<CustomRequestData>> adminCustomRequests({
    String search = '',
    String? status,
    int? shop,
    String? from,
    String? to,
    int page = 1,
  }) async => _paged(
    await _send(
      'GET',
      'admin/custom/requests/',
      query: {
        if (search.trim().isNotEmpty) 'search': search.trim(),
        'status': ?status,
        if (shop != null) 'shop': '$shop',
        'from': ?from,
        'to': ?to,
        if (page > 1) 'page': '$page',
      },
    ),
    CustomRequestData.fromJson,
  );

  Future<CustomRequestData> adminCustomRequest(int id) async => _custom(await _send('GET', 'admin/custom/requests/$id/'));

  Future<CustomStats> adminCustomStatistics() async {
    try {
      return CustomStats.fromJson(await _send('GET', 'admin/custom/statistics/'));
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// A new version; [seen] is the number of versions the Artisan saw, so a repeat cannot make two.
  Future<CustomRequestData> offerQuote(int id, Map<String, Object?> fields, int seen) async =>
      _custom(await _send('POST', 'custom/shop/requests/$id/quote/', body: {...fields, 'expected_revision': seen}));

  Future<CustomRequestData> withdrawQuote(int id, int quoteId) async =>
      _custom(await _send('POST', 'custom/shop/requests/$id/quotes/$quoteId/withdraw/', body: const {}));

  Future<CustomRequestData> declineCustomRequest(int id, String reason) async =>
      _custom(await _send('POST', 'custom/shop/requests/$id/decline/', body: {'reason': reason}));

  // --- Messaging --------------------------------------------------------------

  /// An answer that is not the API's shape says nothing about a send: it is a server error.
  Future<V> _chat<V>(
    String method,
    String path,
    V Function(Map<String, dynamic>) read, {
    Map<String, Object?>? body,
    Map<String, Object>? query,
    Map<String, String>? headers,
  }) async {
    final json = await _send(method, 'messages/$path', body: body, query: query, headers: headers);
    try {
      return read(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// Unread conversations (not messages) on each side.
  Future<({int customer, int shop})> messageSummary() => _chat(
    'GET',
    'summary/',
    (j) => (customer: j['customer_unread_conversations'] as int, shop: j['shop_unread_conversations'] as int),
  );

  Future<({List<ChatRow> rows, String? next})> chatInbox({required bool shop, String? cursor}) => _chat(
    'GET',
    'conversations/',
    (j) => (rows: [for (final r in j['results'] as List<dynamic>) ChatRow.fromJson(r as Map<String, dynamic>)], next: j['next'] as String?),
    query: {'audience': shop ? 'shop' : 'customer', 'cursor': ?cursor},
  );

  /// The conversation this account already has, or null. It never creates one.
  Future<ChatHeader?> chatLookup({String? shopSlug, int? order, int? request}) => _chat(
    'GET',
    'conversations/lookup/',
    (j) => j['conversation'] == null ? null : ChatHeader.fromJson(j['conversation'] as Map<String, dynamic>),
    query: {
      'shop': ?shopSlug,
      if (order != null) 'order': '$order',
      if (request != null) 'request': '$request',
    },
  );

  /// The first message, which makes the conversation when there is none. [key] identifies this
  /// submission: sending it again returns the same message and writes nothing.
  Future<ChatSent> startChat(String key, Map<String, Object?> body) =>
      _chat('POST', 'conversations/', ChatSent.fromJson, body: body, headers: {'Idempotency-Key': key});

  Future<ChatHeader> chat(String ref) => _chat('GET', 'conversations/$ref/', ChatHeader.fromJson);

  /// The newest page, or the one below [before] or above [after]; always ascending.
  Future<ChatPage> chatMessages(String ref, {int? before, int? after}) => _chat(
    'GET',
    'conversations/$ref/messages/',
    ChatPage.fromJson,
    query: {if (before != null) 'before': '$before', if (after != null) 'after': '$after'},
  );

  Future<ChatSent> sendChat(String ref, String key, Map<String, Object?> body) =>
      _chat('POST', 'conversations/$ref/messages/', ChatSent.fromJson, body: body, headers: {'Idempotency-Key': key});

  Future<ChatHeader> chatRead(String ref, int through) =>
      _chat('POST', 'conversations/$ref/read/', ChatHeader.fromJson, body: {'through': through});

  Future<ChatHeader> chatToggle(String ref, {required bool close}) =>
      _chat('POST', 'conversations/$ref/${close ? 'close' : 'reopen'}/', ChatHeader.fromJson);

  /// What became of a submission of this account; `not_found` when there is no record to show.
  Future<ChatSent> chatSubmission(String key) => _chat('GET', 'submissions/$key/', ChatSent.fromJson);

  // --- Push notifications -----------------------------------------------------

  /// Ties this installation to the signed-in account and this sign-in; the answer names the registration.
  Future<String> registerDevice({required String installationId, required String secret, required String platform}) async {
    final json = await _send('POST', 'push/devices/', body: {'installation_id': installationId, 'secret': secret, 'platform': platform});
    final value = json['registration'];
    if (value is! String) throw const ApiError('server_error');
    return value;
  }

  /// Needs no sign-in: also used after signing out, by a phone that was offline then.
  Future<void> releaseDevice(String registration, String secret) =>
      _send('POST', 'push/release/', body: {'registration': registration, 'secret': secret}, auth: false);

  /// The notice a tapped push was about, if this account may see it.
  Future<AppNotice> openPush(String reference) async {
    final json = await _send('GET', 'push/open/$reference/');
    try {
      return AppNotice.fromJson(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  // --- Notification centre ----------------------------------------------------

  Future<V> _notices<V>(
    String method,
    String path,
    V Function(Map<String, dynamic>) read, {
    Map<String, Object?>? body,
    Map<String, Object>? query,
  }) async {
    final json = await _send(method, 'notifications/$path', body: body, query: query);
    try {
      return read(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  /// One audience, newest activity first.
  Future<({List<AppNotice> rows, String? next})> notices({required NoticeSide side, String? cursor}) => _notices(
    'GET',
    '',
    (j) => (rows: [for (final n in j['results'] as List<dynamic>) AppNotice.fromJson(n as Map<String, dynamic>)], next: j['next'] as String?),
    query: {'audience': side.name, 'cursor': ?cursor},
  );

  Future<NoticeCounts> noticeCounts() => _notices('GET', 'summary/', NoticeCounts.fromJson);

  /// Not for message notices: the server refuses them.
  Future<AppNotice> readNotice(int id) => _notices('POST', '$id/read/', AppNotice.fromJson);

  /// Every notice of one audience except message notices; answers the counts as they now are.
  Future<NoticeCounts> readAllNotices({required NoticeSide side}) =>
      _notices('POST', 'read/', NoticeCounts.fromJson, body: {'audience': side.name});

  // --- Delivery (Phase 11) ----------------------------------------------------

  Future<V> _delivery<V>(
    String method,
    String path,
    V Function(Map<String, dynamic>) read, {
    Map<String, Object?>? body,
    Map<String, Object>? query,
  }) async {
    final json = await _send(method, path, body: body, query: query);
    try {
      return read(json);
    } on TypeError {
      throw const ApiError('server_error');
    }
  }

  Future<DriverProfileData> driverProfile() => _delivery('GET', 'driver/profile/', DriverProfileData.fromJson);

  Future<DriverProfileData> saveDriverProfile(Map<String, Object?> changes) =>
      _delivery('PATCH', 'driver/profile/', DriverProfileData.fromJson, body: changes);

  /// [state] is offers, active or history.
  Future<Paged<DriverDelivery>> driverDeliveries(String state, {int page = 1}) => _delivery(
    'GET',
    'driver/deliveries/',
    (j) => Paged.fromJson(j, DriverDelivery.fromJson),
    query: {'state': state, if (page > 1) 'page': '$page'},
  );

  Future<DriverDelivery> driverDelivery(int id) => _delivery('GET', 'driver/deliveries/$id/', DriverDelivery.fromJson);

  /// accept, decline, release, collect, deliver or fail. Repeating a step changes nothing.
  Future<DriverDelivery> driverStep(int id, String action, [Map<String, Object?> body = const {}]) =>
      _delivery('POST', 'driver/deliveries/$id/$action/', DriverDelivery.fromJson, body: body);

  Future<Map<String, dynamic>?> pickupPoint() =>
      _delivery('GET', 'artisans/pickup-point/', (j) => j['pickup_point'] as Map<String, dynamic>?);

  Future<void> savePickupPoint(Map<String, Object?> fields) => _send('PUT', 'artisans/pickup-point/', body: fields);

  /// The shop's own order, or with [admin] any order.
  String _assignment(int order, bool admin) => '${admin ? 'admin' : 'artisans'}/orders/$order';

  Future<DeliveryAttempts> deliveryAttempts(int order, {bool admin = false}) =>
      _delivery('GET', '${_assignment(order, admin)}/driver/', DeliveryAttempts.fromJson);

  /// A name and an opaque reference; nothing else is known about a Driver.
  Future<List<({String ref, String name})>> driverDirectory(int order, {bool admin = false, String search = ''}) => _delivery(
    'GET',
    '${_assignment(order, admin)}/drivers/',
    (j) => [
      for (final d in j['results'] as List<dynamic>)
        (ref: (d as Map<String, dynamic>)['driver'] as String, name: d['name'] as String),
    ],
    query: {if (search.trim().isNotEmpty) 'search': search.trim()},
  );

  Future<void> offerDelivery(int order, String driver, int attempt, {bool admin = false}) =>
      _send('POST', '${_assignment(order, admin)}/driver/', body: {'driver': driver, 'attempt': attempt});

  /// withdraw, ready (the shop), returned, delivered or write-off (the Super Admin's two).
  Future<void> deliveryStep(int order, String action, Map<String, Object?> body, {bool admin = false}) =>
      _send('POST', '${_assignment(order, admin)}/driver/$action/', body: body);

  Future<CustomerDelivery?> customerDelivery(int order) => _delivery(
    'GET',
    'orders/$order/delivery/',
    (j) => j['delivery'] == null ? null : CustomerDelivery.fromJson(j['delivery'] as Map<String, dynamic>),
  );

  // --- Transport ------------------------------------------------------------

  Future<Map<String, dynamic>> _send(
    String method,
    String path, {
    Map<String, Object?>? body,
    Map<String, Object>? query,
    ({List<int> bytes, String name})? upload,
    Map<String, String>? fields,
    Map<String, String>? headers,
    bool auth = true,
    bool retried = false,
    bool replacing = false, // part of a change of tokens: it does not wait for one
  }) async {
    final generation = _generation;
    if (auth) {
      while (!replacing && _replacing != null) {
        await _replacing;
      }
      if (_access == null) await _refreshTokens();
      // Signed out, or someone else signed in, while this waited: it is not theirs to send.
      if (generation != _generation) throw const ApiError('session_expired', status: 401);
    }
    final sentToken = _access;

    var uri = Uri.parse('$apiBaseUrl/$path');
    if (query != null && query.isNotEmpty) {
      uri = uri.replace(queryParameters: query);
    }
    final http.BaseRequest request;
    if (upload != null) {
      request = http.MultipartRequest(method, uri)
        ..fields.addAll(fields ?? const {})
        ..files.add(
          http.MultipartFile.fromBytes(
            'image',
            upload.bytes,
            filename: upload.name,
          ),
        );
    } else {
      final plain = http.Request(method, uri);
      if (body != null) {
        plain.headers['content-type'] = 'application/json';
        plain.body = jsonEncode(body);
      }
      request = plain;
    }
    request.headers['accept'] = 'application/json';
    request.headers.addAll(headers ?? const {});
    if (auth) request.headers['authorization'] = 'Bearer $sentToken';

    final http.Response response;
    try {
      response = await http.Response.fromStream(
        await _client.send(request).timeout(const Duration(seconds: 15)),
      ).timeout(const Duration(seconds: 15));
    } on Exception {
      throw const ApiError(ApiError.network);
    }
    // An answer for an earlier session must not be applied to the current one. ([_newTokens] checks its own.)
    if (auth && !replacing && generation != _generation) {
      throw const ApiError('session_expired', status: 401);
    }

    final json = _decode(response);
    if (response.statusCode >= 200 && response.statusCode < 300) {
      return json ?? const {};
    }
    final error = _error(response, json);
    // Refused before the server did anything, so sending it again repeats nothing.
    if (auth && response.statusCode == 401) {
      // The old tokens end when the server makes new ones, which may be before its answer arrives.
      while (!replacing && _replacing != null) {
        await _replacing;
      }
      if (generation != _generation) throw const ApiError('session_expired', status: 401);
      // Another request or a change may already have replaced the token, whatever code the old one now gets.
      final replaced = sentToken != _access;
      if (replaced || (error.code == 'token_not_valid' && !retried)) {
        if (!replaced) await _refreshTokens();
        if (generation != _generation) throw const ApiError('session_expired', status: 401);
        return _send(
          method,
          path,
          body: body,
          query: query,
          upload: upload,
          fields: fields,
          headers: headers,
          auth: auth,
          retried: retried || !replaced,
          replacing: replacing,
        );
      }
      await _endSession();
    }
    throw error;
  }

  Map<String, dynamic>? _decode(http.Response response) {
    if (response.bodyBytes.isEmpty) return null;
    try {
      final value = jsonDecode(utf8.decode(response.bodyBytes));
      if (value is Map<String, dynamic>) return value;
      if (value is List<dynamic>) return {'items': value};
    } on FormatException {
      // Fall through: not the API's JSON.
    }
    throw ApiError('server_error', status: response.statusCode);
  }

  ApiError _error(http.Response response, Map<String, dynamic>? json) {
    final error = json?['error'];
    if (error is! Map<String, dynamic>) {
      return ApiError('server_error', status: response.statusCode);
    }
    final codes = error['codes'];
    return ApiError(
      error['code'] as String,
      status: response.statusCode,
      fieldCodes: {
        if (codes is Map<String, dynamic>)
          for (final entry in codes.entries)
            entry.key: _flatten(entry.value).toList(),
      },
      retryAfter: int.tryParse(response.headers['retry-after'] ?? ''),
      review: error['review'] is Map<String, dynamic> ? error['review'] as Map<String, dynamic> : null,
      report: error['report'] is Map<String, dynamic> ? error['report'] as Map<String, dynamic> : null,
    );
  }

  Iterable<String> _flatten(Object? value) => switch (value) {
    final String code => [code],
    final List<dynamic> list => list.expand(_flatten),
    final Map<dynamic, dynamic> map => map.values.expand(_flatten),
    _ => const [],
  };

  /// Refresh tokens work once, so concurrent callers share one refresh.
  Future<void> _refreshTokens() =>
      _refreshing ??= _doRefresh().whenComplete(() => _refreshing = null);

  Future<void> _doRefresh() async {
    final token = _refresh;
    final generation = _generation;
    if (token == null) {
      throw const ApiError('session_expired', status: 401);
    }
    final Map<String, dynamic> json;
    try {
      json = await _send(
        'POST',
        'auth/refresh/',
        body: {'refresh': token},
        auth: false,
      );
    } on ApiError catch (error) {
      if (error.status == 401 && generation == _generation) await _endSession();
      rethrow;
    }
    if (generation != _generation) {
      // Signed out while refreshing: the replacement must not stay usable.
      await _revoke(json['refresh'] as String);
      throw const ApiError('session_expired', status: 401);
    }
    await _saveTokens(json['access'] as String, json['refresh'] as String);
  }

  Future<void> _saveTokens(String access, String refresh) {
    _access = access;
    _refresh = refresh;
    return _inOrder(() async {
      await _store.write('refresh', refresh);
      await _store.write('access', access);
    });
  }

  Future<void> _clear() {
    _generation++;
    _access = null;
    _refresh = null;
    return _inOrder(() async {
      await _store.delete('access');
      await _store.delete('refresh');
    });
  }

  /// Storage changes run one after another, so a slow save cannot finish after
  /// a later logout and leave credentials behind.
  Future<void> _inOrder(Future<void> Function() change) =>
      _storing = _storing.then((_) => change(), onError: (_) => change());

  Future<void> _endSession() async {
    if (_refresh == null) return;
    await _clear();
    onSessionEnded?.call();
  }
}
