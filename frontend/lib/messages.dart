/// Turns API codes into the approved, translated messages.
library;

import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'l10n.dart';

/// Delivery refusals (Phase 11), by the API's code.
const _deliveryErrors = {
  'amount_mismatch': T.errAmountMismatch,
  'confirmation_required': T.errConfirm,
  'delivery_changed': T.errDlvChanged,
  'delivery_closed': T.errDlvClosed,
  'delivery_limit': T.errDlvLimit,
  'driver_assigned': T.errDriverAssigned,
  'driver_unavailable': T.errDriverUnavailable,
  'failure_limit': T.errFailureLimit,
  'goods_with_driver': T.errGoodsWithDriver,
  'invalid_transition': T.errStepInvalid,
  'not_ready': T.errNotReady,
  'offer_limit': T.errOfferLimit,
  'order_not_assignable': T.errNotAssignable,
  'pickup_point_required': T.dlvPickupMissing,
  'resolution_not_allowed': T.errResolution,
  'shop_must_confirm': T.errShopConfirm,
  'shop_unavailable': T.errShopUnavailable,
  'unresolved_delivery': T.errUnresolved,
  'work_phone_in_use': T.errPhoneInUse,
  'work_phone_required': T.errPhoneRequired,
};

/// Review refusals (Phase 12), by the API's code. `invalid_transition` keeps its general wording.
const _reviewErrors = {
  'review_not_eligible': T.revErrNotEligible,
  'review_window_closed': T.revErrClosed,
  'review_exists': T.revErrExists,
  'review_changed': T.revErrChanged,
  'review_hidden': T.revErrHidden,
  'review_withdrawn': T.revErrWithdrawn,
  'edit_window_closed': T.revErrWindow,
  'edit_limit': T.revErrLimit,
  'request_too_large': T.revErrTooLarge,
};

/// Report and moderation refusals (Stage 12.5), by the API's code. `report_closed` and `review_changed` are worded by the
/// screen that meets them (the reporter and the Super Admin are told different things).
const _reportErrors = {
  'already_reported': T.rptErrAlready,
  'report_cooldown': T.rptErrCooldown,
  'report_limit': T.rptErrLimit,
  'own_content': T.rptErrOwn,
  'idempotency_conflict': T.rptErrKey,
  'evidence_invalid': T.modErrEvidence,
  'review_under_report': T.revErrUnderReport,
};

/// The same words for a refusal code the server only names (why nothing can be offered now).
T deliveryCode(String code) => _deliveryErrors[code] ?? T.errNotAssignable;

String errorText(BuildContext context, ApiError error) {
  final general = error.fieldCodes['non_field_errors'] ?? const [];
  if (_deliveryErrors[error.code] case final key?) return context.tr(key);
  if (_reviewErrors[error.code] case final key?) return context.tr(key);
  if (_reportErrors[error.code] case final key?) return context.tr(key);
  if (error.fieldCodes['work_phone']?.contains('required') == true) {
    return context.tr(T.errPhoneRequired);
  }
  if (error.fieldCodes['accept_work_phone'] != null) return context.tr(T.errPhoneShare);
  return switch (error.code) {
    'invalid_credentials' => context.tr(T.badLogin),
    'throttled' => switch (error.retryAfter) {
      null => context.tr(T.throttledLater),
      // The hourly and daily limits: a count of seconds, or of a day's minutes, would mean nothing.
      final seconds when seconds >= 7200 => context.tr(T.throttledHours, (seconds / 3600).ceil()),
      final seconds when seconds >= 120 => context.tr(T.throttledMinutes, (seconds / 60).ceil()),
      final seconds => context.tr(T.throttled, seconds),
    },
    'permission_denied' => context.tr(T.noPermission),
    'email_unavailable' => context.tr(T.emailUnavailable),
    'recovery_required' => context.tr(T.errOwnerCheck),
    'stock_changed' => context.tr(T.errStockChanged),
    'stock_maybe_saved' => context.tr(T.errStockMaybeSaved), // the product editor's own: the server never sends it
    'validation_error' when general.contains('already_verified') => context.tr(T.errAlreadyVerified),
    'validation_error' when general.contains('activation_required') => context.tr(T.errActivation),
    'not_found' => context.tr(T.notFound),
    ApiError.network => context.tr(T.offline),
    'validation_error' when general.contains('account_deleted') => context.tr(
      T.accountDeleted,
    ),
    'validation_error' when general.contains('role_conflict') => context.tr(
      T.roleConflict,
    ),
    'validation_error' when general.contains('archived') => context.tr(
      T.archivedEdit,
    ),
    'validation_error' when general.contains('parent_archived') ||
        (error.fieldCodes['category'] ?? const []).contains(
          'parent_archived',
        ) => context.tr(T.parentArchived),
    'validation_error' when _anyField(error, 'already_approved') => context.tr(
      T.alreadyApproved,
    ),
    'validation_error' when _anyField(error, 'selling_restricted') => context.tr(
      T.sellingRestricted,
    ),
    'validation_error' when _anyField(error, 'duplicate_request') => context.tr(
      T.requestExists,
    ),
    'validation_error' when _anyField(error, 'unavailable_specialty') => context.tr(
      T.specialtyUnavailable,
    ),
    'validation_error' when _anyField(error, 'specialty_not_approved') ||
        _anyField(error, 'specialty_unavailable') => context.tr(T.errNotApproved),
    'validation_error' when _anyField(error, 'last_image') => context.tr(T.errLastImage),
    'validation_error' when _anyField(error, 'discount_not_lower') => context.tr(T.errDiscount),
    'validation_error' when error.fieldCodes.keys.any((k) => k.startsWith('attributes.')) ||
        error.fieldCodes.containsKey('images') => context.tr(T.errProductInvalid),
    'validation_error' when _anyField(error, 'consent_required') => context.tr(
      T.errConsent,
    ),
    'validation_error' when _anyField(error, 'confirmation_required') => context.tr(
      T.errConfirm,
    ),
    'validation_error' when const {
      'invalid_interval',
      'overlapping_intervals',
      'too_many_intervals',
      'invalid_time',
    }.any((c) => _anyField(error, c)) => context.tr(T.errHours),
    'validation_error' when _anyField(error, 'end_before_start') ||
        _anyField(error, 'date_in_past') => context.tr(T.errDates),
    'validation_error' when _anyField(error, 'too_many_images') => context.tr(
      T.portfolioFull,
    ),
    'validation_error' when _anyField(error, 'not_an_artisan') => context.tr(
      T.noPermission,
    ),
    'validation_error' when const {
      'not_editable',
      'invalid_transition',
      'applicant_unavailable',
      'conflict',
      'already_archived',
      'not_archived',
      'order_mismatch',
    }.any((c) => general.contains(c) || _anyField(error, c)) => context.tr(
      T.catalogConflict,
    ),
    'validation_error' => context.tr(T.checkFields),
    _ when error.status == 401 => context.tr(T.sessionEnded),
    _ => context.tr(T.serverError),
  };
}

bool _anyField(ApiError error, String code) =>
    error.fieldCodes.values.any((codes) => codes.contains(code));

const phoneExample = '0750 123 4567';

/// The message for one form field, or null when the server accepted it.
String? fieldError(BuildContext context, ApiError? error, String field) {
  final codes = error?.fieldCodes[field];
  if (codes == null || codes.isEmpty) return null;
  final code = codes.first;
  if (const {'required', 'blank', 'null'}.contains(code)) {
    return context.tr(T.required);
  }
  if (code == 'max_length') return context.tr(T.tooLong);
  if (code == 'below_reserved') return context.tr(T.errBelowReserved);
  if (code == 'has_reservations') return context.tr(T.errHasReservations);
  if (code == 'duplicate') return context.tr(T.nameTaken);
  if (code == 'required_to_activate') return context.tr(T.requiredToActivate);
  if (code == 'invalid_code') return context.tr(T.errCode);
  if (code == 'recovery_pending') return context.tr(T.errRecoveryPending);
  if (code == 'already_suggested') return context.tr(T.sugDuplicate);
  if (code == 'suggestion_limit') return context.tr(T.sugLimit);
  if (code == 'already_decided') return context.tr(T.sugDecided);
  return switch (field) {
    'image' => context.tr(switch (code) {
      'image_too_large' => T.imageTooLarge,
      'invalid_image' => T.imageInvalid,
      'unsupported_image_format' => T.imageUnsupported,
      'image_dimensions' => T.imageDimensions,
      'too_many_images' => T.portfolioFull,
      _ => T.fieldInvalid,
    }),
    'email' => context.tr(code == 'unique' ? T.emailTaken : T.emailInvalid),
    'phone_number' =>
      code == 'unique'
          ? context.tr(T.phoneTaken)
          : context.tr(T.phoneInvalid, phoneExample),
    'current_password' => context.tr(code == 'wrong_password' ? T.accWrongPassword : T.fieldInvalid),
    'password' || 'new_password' => context.tr(switch (code) {
      'password_unchanged' => T.accSamePassword,
      'password_too_short' => T.passwordShort,
      'password_too_common' => T.passwordCommon,
      'password_entirely_numeric' => T.passwordNumeric,
      'password_too_similar' => T.passwordSimilar,
      _ => T.fieldInvalid,
    }),
    _ => context.tr(T.fieldInvalid),
  };
}

// --- Client-side checks. The server checks everything again. -----------------

String? validateRequired(BuildContext context, String? value) =>
    (value ?? '').trim().isEmpty ? context.tr(T.required) : null;

String? validateEmail(BuildContext context, String? value) {
  final text = (value ?? '').trim();
  if (text.isEmpty) return context.tr(T.required);
  return RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(text)
      ? null
      : context.tr(T.emailInvalid);
}

/// Iraqi mobile (07...) or international (+...) numbers, as the API accepts.
String? validatePhone(BuildContext context, String? value) {
  final text = (value ?? '').replaceAll(RegExp(r'[ ()-]'), '');
  if (text.isEmpty) return context.tr(T.required);
  return RegExp(r'^(07[0-9]{9}|\+[1-9][0-9]{7,14})$').hasMatch(text)
      ? null
      : context.tr(T.phoneInvalid, phoneExample);
}

String? validateNewPassword(BuildContext context, String? value) {
  final text = value ?? '';
  if (text.isEmpty) return context.tr(T.required);
  if (text.length < 8) return context.tr(T.passwordShort);
  return text.length > 128 ? context.tr(T.tooLong) : null;
}
