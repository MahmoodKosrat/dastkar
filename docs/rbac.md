# Roles and permissions

The backend enforces every rule below. The Flutter app may hide controls based on `roles`, but that is not a security check.

## Roles

| Role | Stored as | `roles` in the API | How it is granted |
|---|---|---|---|
| Guest | No account | none | Anyone not signed in |
| Customer | No flags | `["customer"]` | Public registration |
| Artisan | `is_artisan` | adds `"artisan"` | An admin approves the account |
| Driver | `is_driver` | adds `"driver"` | An admin assigns it |
| Admin | `is_staff` | `["admin"]` | A Super Admin |
| Super Admin (exactly one) | `is_superuser` and `is_staff` | `["super_admin"]` | `manage.py createsuperuser` on the server only |

- **Artisan** is the official name of the role that was called Seller until 4 December 2026. An artisan is a small or home-based business owner who sells handmade, homemade, artistic or personalized products, including homemade food. Migration `0006_seller_to_artisan` renamed the `is_seller` column to `is_artisan` and the `manage_sellers` permission to `manage_artisans` in place, so existing accounts and grants carried over. API names: role `artisan`, field `is_artisan`, filter `?role=artisan`, permission `manage_artisans`. The old names are refused.
- Audit entries written before the rename keep the old names `is_seller` and `manage_sellers`. They are history and are not edited; the Flutter audit screen shows them as Artisan.
- The `is_artisan` flag is only the account role. Selling eligibility needs an approved business profile and approved, active specialties as well ([artisans.md](artisans.md)); an administrator granting the flag by hand does not create eligibility.
- A customer can be an artisan, a driver or both, on one account.
- Staff accounts are never customers, artisans or drivers. Remove those roles before promoting an account.
- Inactive accounts have no access, whatever their roles.
- Roles are read from the database on each request, so a change applies at once, even to tokens already issued.

## Permission matrix

"Own" means only the user's own records.

| Operation | Guest | Customer | Artisan | Driver | Admin | Super Admin |
|---|---|---|---|---|---|---|
| Health check | yes | yes | yes | yes | yes | yes |
| Register, log in | yes | yes | yes | yes | log in | log in |
| Refresh, log out, view own profile, save own language | no | yes | yes | yes | yes | yes |
| Change own name, email or phone ([own account](api-auth.md#change-your-own-account)) | no | own | own | own | no | no |
| Change own password; sign out everywhere else | no | own | own | own | own | no |
| Verify own email; reset a forgotten password ([email](api-auth.md#email-verification-and-forgotten-passwords)) | no | own | own | own | no | no |
| Dispute a recovery of one's own account | no | own | own | own | no | no |
| Browse the public categories ([catalog](catalog.md)) | yes | yes | yes | yes | yes | yes |
| Browse the product catalog | yes | yes | yes | yes | yes | yes |
| Cart, addresses, orders, custom requests, favorites | no | own | own | own | no | no |
| Read public reviews and ratings | yes | yes | yes | yes | yes | yes |
| Write, edit, withdraw, republish own review of a delivered purchase (never of own shop; [reviews](artisans.md#reviews-phase-12)) | no | own | own | own | no | no |
| File, list and withdraw own reports on public products, shops and reviews ([reports](artisans.md#reports-and-review-moderation-phase-12-stage-124)) | no | own | own | own | no | no |
| Hide or restore a review; list, read and close reports | no | no | no | no | no (no delegated permission exists) | yes |
| Shop, products, shop orders, quotations | no | no | own | no | no | no |
| See who is delivering your own order | no | own | own | own | no | no |
| Delivery work profile (availability, work phone) | no | no | no | own | no | no |
| Private shop pickup point | no | no | own | no | no | no |
| Offer or withdraw a delivery | no | no | own shop | no | no | any order |
| Accept, decline, release a delivery | no | no | no | own attempt | no | no |
| Confirm a package ready | no | no | own shop | no | no | no |
| Collect, deliver, report a failure | no | no | no | own attempt | no | no |
| Confirm returned goods | no | no | own shop | no | no | shop unavailable |
| Record a delivery, write off goods | no | no | no | no | no | yes |
| List and view ordinary accounts | no | no | no | no | yes | yes |
| View admin and Super Admin accounts | no | no | no | no | no | yes |
| Create, edit and delete ordinary accounts | no | no | no | no | `manage_users` | yes |
| Activate, deactivate or suspend ordinary accounts | no | no | no | no | `manage_users` | yes |
| Approve or remove artisans (role flag only) | no | no | no | no | `manage_artisans` | yes |
| Apply to become an Artisan ([application](artisans.md)) | no | yes | yes (to finish onboarding) | yes | no | no |
| Review Artisan applications and specialty requests | no | no | no | no | `manage_artisans` | yes |
| Assign or remove drivers | no | no | no | no | `manage_drivers` | yes |
| Manage categories and subcategories | no | no | no | no | `manage_categories` | yes |
| [Suggest a category](catalog.md#category-suggestions), also while selling is restricted | no | no | own | no | no | no |
| Read and answer category suggestions | no | no | no | no | `manage_categories` | yes |
| Edit, suspend or delete admins | no | no | no | no | no | yes |
| Create admins, set permissions, revoke | no | no | no | no | no | yes |
| Read the audit log | no | no | no | no | no | yes |
| Change the Super Admin through the API | no | no | no | no | no | no |
| Change own role or status | no | no | no | no | no | no |

Artisan and driver columns include customer abilities. An account with both roles gets both columns.

## Using the permission classes

In `accounts/permissions.py`:

| Class | Allows (active accounts only) |
|---|---|
| `IsCustomer` | Any non-staff account |
| `IsApprovedArtisan` | Accounts holding the Artisan role (`is_artisan`), not staff. It checks the role only, despite its name: no approval record, business profile, specialty or selling restriction. Where those matter use `artisans.eligibility.publishing_eligibility` and the shop rules |
| `IsDriver` | Drivers |
| `IsAdmin` | Admins and Super Admins |
| `IsSuperAdmin` | Super Admins |

```python
from accounts.permissions import IsApprovedArtisan

class MyProductsView(generics.ListAPIView):
    permission_classes = [IsApprovedArtisan]

    def get_queryset(self):
        return Product.objects.filter(shop__owner=self.request.user)
```

A class says who may use a view. **Each view must also limit records to their owner**, as `get_queryset` does above.

- New views require a signed-in account by default. A guest view must set `permission_classes = [AllowAny]`.
- For public views, also set `authentication_classes = []`, so a stale token cannot cause a `401`. A view that shows extra data to signed-in users should keep authentication.

## Admin API

Listing, creating, editing, status changes and deletion are described in [user-management.md](user-management.md). Admin roles are managed as follows (Super Admin only).

### Create an admin

`POST admins/` takes the registration fields plus `permissions`, and returns `201`:

```json
{
  "email": "mod@example.com",
  "full_name": "Moderator",
  "phone_number": "07501234567",
  "password": "<temporary password>",
  "permissions": ["manage_users", "manage_artisans"]
}
```

The Super Admin knows this first password; the Admin can [change it](api-auth.md#change-the-password). Or let the person register themselves and promote them with `PUT`. Admin accounts never verify or reset by email. An account staff make for anyone else gets no password: its holder [activates it by email](user-management.md#create).

### Promote, change or revoke

`PUT admins/<id>/` with `{"permissions": ["manage_drivers"]}`. The list replaces all current permissions and group memberships; `[]` leaves an admin who can only view ordinary accounts.

`DELETE admins/<id>/` removes the role, permissions and groups. The account stays as a customer with its current status; use `DELETE users/<id>/` to delete it.

## Audit log

Each entry records the action, the actor, the target, the old and new values, and the time:

```json
{
  "id": 2,
  "action": "account_updated",
  "actor": { "id": 3, "email": "mod@example.com" },
  "target": { "id": 5, "email": "sara@example.com" },
  "changes": { "is_artisan": [false, true] },
  "created_at": "2026-11-28T14:00:00+03:00"
}
```

Catalog changes ([details](catalog.md#audit-log)) have no `target`; they carry `object_type` and `object_id` instead. Actions: `category_*`, `subcategory_*`, `categories_reordered` and `subcategories_reordered`, and `super_admin_created` and `super_admin_password_recovered` (no actor), `account_created`, `account_deleted`, `admin_created`, `admin_role_set`, `admin_role_revoked`, `account_updated`.

- Written in the same transaction as the change. Refused requests and changes that alter nothing are not recorded.
- Accounts that appear in the log cannot be erased from the database. `DELETE users/<id>/` is a soft delete, so it still works.
- **Not recorded:** changes made with `manage.py shell` or SQL, `changepassword`, and public registration. Anyone with server or database access can also edit the log.

## Tests

```powershell
.venv\Scripts\python manage.py test accounts.test_rbac
```
