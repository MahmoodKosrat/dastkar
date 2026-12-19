# UI design: authentication and administration

**Status: revision 2, approved on 28 November 2026, and implemented in Flutter.** The marketplace concept is not built.

Differences in the app:

- Icons are Flutter's built-in outlined Material icons.
- The role drawn as Seller in the approved mockups is now named Artisan (4 December 2026). The review PDF below keeps the old name because it was not regenerated.
- The backend gained `permissions` in `auth/me/`, error `codes` for translated messages, and a readable `Retry-After` header.

- PDF for review: [ui-design-review.pdf](ui-design-review.pdf) (38 pages; the identity pages are English, every screen is in English, Kurdish Sorani and Arabic)

The Kurdish and Arabic wording is a draft and needs review by a native speaker.

## What changed in revision 2

- Warmer customer app: textile-inspired identity, serif headings, one icon set, restyled buttons and inputs, less empty space.
- Guest entry from Welcome, and a guest home that shows only what exists today.
- A concept of the future marketplace homepage, labelled as not built.
- Friendly messages instead of technical codes.
- Language saved to the account.
- Western digits throughout.
- Six user types, including Driver. Administration layouts are essentially unchanged.

## Visual identity

| Token | Value | Use |
|---|---|---|
| Primary | `#0F5E5A` | Main buttons, links, hero panels |
| Primary dark | `#0A4542` | Admin side menu, textile band |
| Saffron | `#E8A33D` | Band, stitching, highlight buttons; dark text only |
| Warm ground | `#FDF9F1` | Customer app background |
| Admin ground / surface | `#F5F6F4` / `#FFFFFF` | Administration / cards |
| Ink / muted | `#17201F` / `#505C5A` | Text / secondary text |
| Success / danger | `#196B3C` / `#A8231C` | Feedback |

- **Motifs:** a stepped kilim lozenge (logo), a diamond band under headers and a stitched inner edge on feature cards. No flag or sun symbols. The logo is a proposal, not an approved brand mark.
- **Type:** Fraunces (Latin) and Noto Naskh Arabic for customer headings; Vazirmatn for text, controls and all of administration. Bundle the fonts in the app.
- **Spacing:** 4, 8, 12, 16, 20, 24. **Radius:** 14 controls, 20 customer cards, 22 dialogs.
- **Controls:** at least 44 px, normally 48 to 50 px. One primary button per view. Destructive actions are red and ask for confirmation.
- **Icons:** one outline set; back, next and log-out icons mirror in right-to-left.

## Navigation flow

```mermaid
flowchart TD
  Start([App start]) -->|saved session| Home{roles}
  Start -->|no session| Welcome
  Welcome --> Guest[Guest home]
  Welcome --> Login
  Welcome --> Register
  Guest --> Login
  Guest --> Register
  Login <--> Register
  Register -->|success| Home
  Login -->|success| Home
  Home -->|customer / artisan / driver| Market[Role tabs: Home, Artisan Studio, Deliveries]
  Home -->|admin| AdminDash[Admin dashboard]
  Home -->|super_admin| SuperDash[Super Admin dashboard]
  Market --> Profile
  AdminDash --> Profile
  SuperDash --> Profile
  Profile --> LogoutDialog[Log out dialog]
  LogoutDialog -->|confirm| Welcome
  LogoutDialog -->|stay| Profile
  AdminDash --> Users[User list]
  SuperDash --> Users
  Users --> Details[User details]
  Users --> Create[Create user]
  Create -->|created| Details
  Details --> Edit[Edit user]
  Edit -->|saved| Details
  Details --> Roles[Role management]
  Roles --> Details
  Details --> Delete[Delete dialog]
  Delete -->|deleted| Users
  Delete -->|keep| Details
  SuperDash --> Admins[Admins: user list filtered to admin]
  Admins --> Roles
  SuperDash --> Audit[Audit log]
```

### Navigation by role

| Role | Navigation |
|---|---|
| Guest (no account) | Home, Sign in |
| Customer | Home, Profile |
| Artisan | Home, Artisan Studio, Profile |
| Driver | Home, Deliveries, Profile |
| Artisan and driver | Home, Artisan Studio, Deliveries, Profile |
| Admin | Bottom bar: the first three of Overview, Users, Applications, Categories, Profile the account may open, then Menu |
| Super Admin | Bottom bar: Overview, Users, Orders, Menu |

Staff reach every section through one grouped menu (a drawer on a phone, a side menu from 900 wide): Dashboard; User management; Artisan management; Marketplace management; Transaction management; Security; Account; Log out. Only sections the account may open are listed, and an empty group is left out. A new section joins a group in `screens/shell.dart`.

Build tabs from `roles`. Hiding a control is only convenience; the server enforces permissions.

## Screens, APIs and states

| Screen | API | States shown or specified |
|---|---|---|
| Welcome | none | language choice, guest entry |
| Guest home | none | catalog marked coming soon |
| Marketplace homepage | none | concept only, placeholder content |
| Login | `POST auth/login/` | wrong details, throttled, session ended, loading, offline |
| Register | `POST auth/register/` | field validation, success |
| Profile | `GET auth/me/`, `PATCH auth/me/` (language) | saving, saved, failed, loading, load error |
| Customer, Artisan, Driver dashboards | `GET auth/me/` | honest empty states; the Driver's is the delivery workspace |
| Admin dashboard | `GET admin/users/` counts with filters and `page_size=1` | sample data |
| Super Admin dashboard | the above, `admin/admins/`, `admin/audit-logs/` | sample data |
| User list | `GET admin/users/` | loading, empty search, 403, offline, success banner, pagination |
| User details | `GET admin/users/<id>/` | status actions |
| Create user | `POST admin/users/` | validation, disabled role without permission |
| Edit user | `PATCH admin/users/<id>/` | saved, saving, deleted account |
| Role management | `PATCH admin/users/<id>/`, `PUT` / `DELETE admin/admins/<id>/` | missing permission, protected Super Admin |
| Delete dialog | `DELETE admin/users/<id>/` | confirm or keep |
| Log out dialog | `POST auth/logout/` | confirm or cancel |

### Messages

People never see status numbers or error codes. Show translated text chosen from the API's `code` and field names, not the server's English `message`.

| API result | What the app says or does |
|---|---|
| `invalid_credentials` | "The email or password is not correct. Please try again." |
| `validation_error` | "A few details need attention", with a translated message beside each field |
| `throttled` | "Too many tries. Please wait N seconds" (from `Retry-After`); button disabled until then |
| `token_not_valid`, `password_changed`, `no_active_account`, `user_inactive` | Try one refresh where it can help; otherwise clear tokens, show Sign in with "For your safety, please sign in again" |
| `permission_denied` | "You don't have permission" |
| `not_found` | "This account is not available", with a way back |
| `server_error` | "Something went wrong on our side. Please try again" |
| No connection | "No connection. Check your internet and try again"; keep typed values. Logging out offline still clears local tokens |

The API returns field messages in English, so the app needs its own wording for each field error.

### Language synchronisation

1. Before sign-in the choice is stored on the device (default: the device language if supported, else English).
2. Registration sends it as `preferred_language`.
3. After sign-in, or on start with a saved session, the account's `preferred_language` wins and is applied.
4. Changing it in Profile calls `PATCH auth/me/`. Show saving, then saved. On failure, revert and offer to try again.
5. A guest's change stays on the device. Logging out keeps the current language.

### Other states not drawn separately

- **Loading:** skeletons for content; a disabled button with a spinner for actions.
- **Status changes:** Suspend and Deactivate ask for confirmation using the delete dialog's layout, then show a success banner. Reactivate needs no confirmation.
- **Create admin (Super Admin):** the Create user form without the role boxes, plus the three admin permission boxes (`POST admin/admins/`).
- **Your own account and the Super Admin:** no edit, status, role or delete actions. Admins change their own language in Profile like everyone else.

### Delivery (Phase 11.5)

Built with the existing cards, notices, dialogs and order screen; no new component or dependency. A Driver's Deliveries section holds availability, the work phone and three lists (offers, active, history). The shop and the Super Admin act in one "Driver delivery" section of the order screen; the Customer sees a "Delivery" card there. Destructive steps are confirmed in red, and the Super Admin's exceptions list their consequences and need a reason. API and rules: [artisans.md](artisans.md#delivery-phase-11).

### Reviews and ratings (Phase 12.3)

Built with the existing cards, tags, notices, dialogs and tabs; no new package. A rating line sits under the price on every product card and on the product page; an unrated product says "No ratings yet". The product page adds the average with its five-star distribution (stacked, so it fits 360 px at 1.6x text), three public reviews and "See all". The star picker has five 48 px targets with tooltips and a spoken label. The review form shows the product, the stars, an optional text with its limit and, when editing, a note on the edits left, the date the window ends and that republishing uses one edit. My Reviews (profile) has two tabs, "To review" and "Written"; a written review shows its state (published, withdrawn, hidden), the moderator's reason when hidden, and only the buttons the server allows; withdrawing and publishing again ask for confirmation. Review text takes the direction of its first strong letter, so a Latin review stays left to right inside an Arabic page. Numbers use Western digits, isolated for bidirectional text.

## Responsive layout

| Width | Layout |
|---|---|
| Under 600 | One column, bottom tabs, user cards, full-width buttons |
| 600 to 1023 | Navigation rail, two-column forms, user cards in a grid |
| 1024 and up | Side menu, user table, content up to about 1200 wide |

Phone and wide layouts are drawn; the middle range is specified here only. Content must scroll, and layouts must survive 200% text size.

## Languages and direction

- Kurdish Sorani (`ckb`) and Arabic (`ar`) are right to left; English left to right.
- Use start and end rather than left and right. Mirror back arrows and navigation order.
- Email, phone and password fields stay left to right, aligned to the reading start.
- The local Flutter 3.50.1 SDK has no `ckb` translations, and its right-to-left list (`ar`, `fa`, `he`, `ps`, `sd`, `ur`) omits it. The app needs its own localization delegates for `ckb`, and its widgets delegate must return `TextDirection.rtl`, or Kurdish will display left to right.
- Digits are Western (0-9) in all three languages; the API accepts only these in phone numbers.
- Keep numbers, phone numbers and dates left to right inside right-to-left sentences (Unicode isolates), or their groups appear in reverse order.

## Accessibility

Text contrast of at least 4.5:1, status shown with a symbol and word as well as colour, visible labels on inputs, error text beside its field and announced, and labels on icon-only buttons.

## Gaps in the current API

| Design need | Today |
|---|---|
| Admin screens must know the signed-in admin's permissions | Added: `auth/me/` returns `permissions` |
| Change own name, email or phone | No endpoint; only the language can be saved (`PATCH auth/me/`) |
| Forgot or change password | No endpoint |
| Apply to become an artisan | No endpoint; an admin sets the role |
| Shop and product content | Built in Phases 3 and 4 (shop profile, My Products, public storefront and product pages); delivery screens were built in Phase 11.5 (below) |
| Reporting a product, shop or review; My reports; the Super Admin's queue and review moderation | API in Stage 12.4 ([docs/artisans.md](artisans.md#reports-and-review-moderation-phase-12-stage-124)), screens in Stage 12.5 ([docs/artisans.md](artisans.md#reporting-and-moderation-screens-phase-12-stage-125)): complete and owner-approved (19 December 2026); visual inspection, a native-speaker review of the drafts and screen-reader checks are Stage 12.6 |

## Review checklist

1. Does the textile identity (lozenge, band, stitching, serif headings) feel right for Dastkar?
2. Is the future marketplace concept the direction you want? It is not part of this stage's build.
3. Should administration live in the Flutter app (phone and web), as drawn? `DastKar.md` leaves this undecided.
4. Is the Kurdish and Arabic wording correct?
5. Are Western digits right for Kurdish and Arabic?
