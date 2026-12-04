# Artisan applications and specialties

Phase 2 (5 December 2026). Django app `artisans`. It builds on [accounts](rbac.md) and the [catalog](catalog.md). Shops and products come later; nothing here publishes anything.

## Four different things

| Term | Meaning | Where it lives |
|---|---|---|
| **Artisan role** | The account may use Artisan Studio | `User.is_artisan` (set by an approved application, or by an administrator on an older account) |
| **Business profile** | Approved business information | `BusinessProfile` (one per account) |
| **Approved specialties** | The subcategories this Artisan may sell in | `ApprovedSpecialty` rows |
| **Publishing eligibility** | Role + active account + profile + an approved specialty whose subcategory and category are active + no selling restriction | `artisans/eligibility.py`, `publishing_eligibility(user, subcategory=None)` |

Giving someone the role by hand (`PATCH admin/users/<id>/` with `manage_artisans`, as before) grants **only the role**: such an account has no profile, so it is **not eligible** to publish and has an onboarding path (it can apply like anyone else). Removing the role also ends eligibility. Existing accounts and grants were not touched. The future product phase must call `publishing_eligibility`, never `is_artisan` alone.

## Models (`artisans/models.py`)

- `Application`: one account's request. Draft business fields, location, consents, status, review fields. Constraint: **one open application** (draft, pending or changes requested) per account; statuses are checked by the database; the slug is reserved when the business name is first saved, unique, never changed (display names may repeat).
- `ApplicationSpecialty`: the requested subcategory (FK, the authority) plus a label snapshot, with the reviewer's `decision` and a reason for the applicant. Parent categories are not stored: they follow from the subcategory.
- `PortfolioImage`: a past-work picture, private (`is_public` is the applicant's choice for later; nothing public reads it).
- `ApplicationReview`: the history: actor, action, statuses, a `message` for the applicant and an `internal_note` for reviewers.
- `BusinessProfile`: the approved copy of the business data (name, description, links, place, address, public phone with consent version and time, options, `restricted_at`). The source application and its pictures stay.
- `ApprovedSpecialty`: unique per (profile, subcategory); never deleted; who approved and from where (`application` or `request`).
- `SpecialtyRequest`: an Artisan's request for another subcategory; one pending request per subcategory.
- `Notification`: in-app notice of a decision (applications and specialty requests only).

Migrations: `accounts` 0008 (new audit actions) and `artisans` 0001, new and reversible; rehearsed on a restored backup before the real database was migrated.

## Lifecycle

`draft → pending → approved | rejected | changes_requested`; `changes_requested → pending` (resubmit); `draft | pending | changes_requested → withdrawn`. Approved, rejected and withdrawn are final: a rejected or withdrawn applicant may start a new application (an approved account cannot). The applicant edits only in draft and changes requested. Every move is written to the history; the transition table is `Application.TRANSITIONS`.

## History and starting again

Nothing is deleted. Rejected and withdrawn applications stay in the applicant's own list (`GET applications/`, with the message they were sent) and in the reviewers' list and detail (history, decisions, private notes). A new application can start from an earlier one: `POST application/` with `{"copy_from": <id>}` (an earlier, submitted application of the same account; anything else is refused with `not_found`) copies only the business details (`REUSED` in `services.py`) and the specialties that are still available. It never copies status, decisions, review history, pictures, the slug, **or consent**: terms and the public phone must be accepted again. The old record is untouched. In the app, "Apply again" does this, and the wizard says the details came from the earlier application.

## Selling restriction

A reviewer with `manage_artisans` (or the Super Admin) can stop an approved Artisan from publishing without touching the account.

- **Restrict** (`POST profiles/<id>/restriction/`, a non-blank `reason` of up to 500 characters is required) sets `restricted_at` and the reason. **Restore** (`DELETE`) clears them. Doing either twice is `invalid_transition`.
- Only the flag changes: the account stays active and signed in, `is_artisan` stays, Customer functions work, specialties and the profile are kept. Specialty requests are refused while restricted (`selling_restricted`).
- **Restoring only lifts the flag.** `publishing_eligibility` still decides: a suspended account, a missing profile or no available approved specialty keep the Artisan ineligible, and the response lists the remaining reasons.
- `GET profiles/<id>/restriction/` returns the profile, `eligible_to_publish`, `ineligible_reasons`, `account_active` and the history of restrictions and restorations (who, when, reason), read from the audit log. The reviewer's application detail carries `profile_id` once the application is approved; that is how the app reaches it.
- Every change writes an audit entry (`selling_restricted` with the reason, `selling_restored`) and an in-app notice to the Artisan (`selling_restricted` with the reason, `selling_restored`); Artisan Studio shows the restriction and its reason. Nobody can restrict their own account.
- App: the review screen of an approved application has a **Selling status** section (eligible or not and why, Restrict, Restore, history). Restricting asks for the reason in a dialog that says what will happen; restoring asks for confirmation.

## Specialty rules

- At least one **active** subcategory (in an active, non-archived category) is needed to submit, and it is checked again when saving, submitting and approving.
- Approval decides **every** requested specialty (approve or reject with a reason); at least one must be approved and active. Only approved subcategories are granted. A category-wide permission never exists.
- A deactivated or archived subcategory, or one whose category is deactivated or archived, is **unavailable**: the approval stays in the database and is shown as "Unavailable now"; eligibility fails for it. **Restoring** it makes the same approval work again, nothing needs approving twice.
- More specialties are requested later from Artisan Studio (active subcategories not already held or waiting). A rejected one may be requested again. Approval adds an `ApprovedSpecialty`; no new account.

## Approval (one transaction)

`services.approve` locks the application row (a second reviewer gets `invalid_transition`), refuses the applicant's own application, requires an active, non-staff applicant without a profile, revalidates the specialties, then creates the profile and approved specialties, sets `is_artisan` **through `accounts.services.change_account`** (so it is locked, validated and audited as `account_updated`), records the decision and history, writes the audit entry `application_approved` (no phone, address or other personal values) and a notification. Any failure rolls everything back.

## API

Applicant (`/api/artisans/`, active non-staff accounts; others get 401/403):

| Method | Path | Does |
|---|---|---|
| GET | `me/` | profile, latest application, `can_apply`, unread count, terms versions |
| GET, POST, PATCH | `application/` | read the open application; start a draft (returns the existing one; optional `copy_from`); save (any subset of fields; unknown or server fields are refused) |
| GET | `applications/` | your submitted applications, newest first, any status |
| POST | `application/submit/`, `application/withdraw/` | |
| PUT, DELETE | `application/logo/`, `application/cover/` | multipart field `image` |
| POST | `application/portfolio/` | add a picture (at most `ARTISAN_PORTFOLIO_MAX_IMAGES`, default 8) |
| PATCH, DELETE | `application/portfolio/<id>/` | `{"is_public": bool}` (the owner, any time); remove (editable only) |
| GET | `applications/<id>/` | one of your own |
| GET | `applications/<id>/logo\|cover/`, `.../portfolio/<pid>/` | the picture: owner, or a reviewer once submitted; everyone else 404 |
| GET | `specialties/` | the profile with approved specialties and availability |
| GET, POST | `specialties/requests/` | history; `{"subcategories": [ids]}` |
| GET, POST | `notifications/` | list; POST marks all read |

Editable fields: `business_name`, `description`, `years_experience`, `social_links` (instagram, facebook, tiktok, website; URLs), `operates_from` (`home`/`commercial`), `city`, `district`, `address_detail`, `public_phone`, `offers_delivery`, `offers_pickup`, `accepts_custom_orders`, `accept_terms`, `accept_public_phone`, `specialties` (subcategory ids). Submission needs the business name, description, place, city, district, public phone, both acceptances and at least one valid specialty.

Reviewers (`/api/admin/artisans/`, Super Admin, or an Admin with `manage_artisans`; others 403):

| Method | Path | Does |
|---|---|---|
| GET | `summary/` | total, pending, approved, rejected, changes_requested, pending_specialty_requests |
| GET | `applications/` | submitted applications (never drafts); `search`, `status`, `category`, `subcategory`, `ordering=submitted_at\|-submitted_at`, paginated |
| GET | `applications/<id>/` | everything: applicant contact, address, pictures, history with private notes |
| POST | `applications/<id>/approve/` | `{"specialties": [{"subcategory", "approved", "reason"}], "message", "note"}` |
| POST | `applications/<id>/reject/`, `request-changes/` | `{"message" (required), "note"}` |
| POST | `applications/<id>/note/` | `{"note"}` private |
| GET | `specialty-requests/` | `status` filter, paginated |
| POST | `specialty-requests/<id>/approve\|reject/` | `{"message", "note"}` (message required to reject) |
| GET, POST, DELETE | `profiles/<id>/restriction/` | status, eligibility and history; `{"reason"}` (required) restricts selling; DELETE restores it ([Selling restriction](#selling-restriction)) |

Error codes (field `codes`): `required`, `unavailable_specialty`, `not_editable`, `invalid_transition`, `already_approved`, `decision_mismatch`, `none_approved`, `applicant_unavailable`, `duplicate_request`, `not_an_artisan`, `selling_restricted`, `too_many_images`, plus the image codes of [catalog.md](catalog.md#pictures).

## Privacy and consent

- The personal account phone stays private. The **public business phone** is stored only with the applicant's consent: the accepted text version (`public-phone-2026-12-draft-1`) and time are saved, and unticking clears them. The **terms** version (`artisan-terms-2026-12-draft-1`) and time are saved too. **These texts are drafts and have not been legally reviewed.**
- `address_detail` is private: only the applicant and reviewers get it; no public endpoint exists. Internal notes and the reviewer's identity never reach the applicant.
- Pictures go through `dastkar/images.py` (content checks, re-encoding, no metadata, limits `IMAGE_*`) and are stored in `PRIVATE_MEDIA_ROOT` (`backend/private_media/`, or `DJANGO_PRIVATE_MEDIA_ROOT`), outside the public `/media/` folder and with no URL; only the API streams them with `Cache-Control: private, no-store`. Only images are accepted. **Back this folder up with the database** (and `media/`): see [backup](database-backup.md#uploaded-pictures-are-not-in-the-dump).
- Who may fetch a picture: the owner at any time; reviewers with `manage_artisans` once the application has been **submitted** (`submitted_at` set, so a draft withdrawn unsent stays private, and the same rule hides it from the reviewers' list, detail, summary and notes); everyone else gets 404 (401 without a token). Tests cover guests, other Customers, other Artisans, Admins without the permission and Drivers, the cache headers, the removal of EXIF data, and that Django's debug media server (which serves only `MEDIA_ROOT`) cannot reach a private file. Picture uploads, portfolio additions and removals are cleaned first, then run on the row-locked open application (status re-checked, only the picture field saved), so a submit or decision happening at the same moment is respected and a refused upload stores nothing. The application wizard keeps what was typed: Back saves the step before leaving it, and leaving with unsaved changes asks whether to save the draft, discard or keep editing; a failed save keeps the applicant on the step with everything typed.
- Audit entries (`application_approved`, `application_rejected`, `application_changes_requested`, `specialty_request_approved`, `specialty_request_rejected`, `selling_restricted`, `selling_restored`) name the actor, the applicant and ids and statuses only.

## Registration

Public registration is unchanged and only creates Customers. The app's account-type screen offers Customer or Artisan; the Artisan choice registers a Customer and then opens the application wizard. Customers apply from their home screen ("Become an Artisan"); an unfinished draft is resumed from the same card. An approved Artisan keeps all Customer functions on the same account.

## Tests

```powershell
.venv\Scripts\python manage.py test artisans
```
