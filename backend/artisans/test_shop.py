import json
from datetime import date, datetime, timezone as tz
from pathlib import Path

from django.test import override_settings
from PIL import Image

from accounts.models import User
from accounts.test_rbac import account

from . import shop
from .eligibility import publishing_eligibility
from .models import Application, BusinessProfile, ShopImage
from .tests import ADMIN, API, ArtisanTestCase, picture, upload

SHOP = API + "shop/"
PUBLIC = "/api/shops/"


class ShopTestCase(ArtisanTestCase):
    def put_image(self, user, kind, data=None):
        return self.call("put", f"{SHOP}{kind}/", user, {"image": upload(data or picture())}, format="multipart")

    def add(self, user, data=None, **form):
        return self.call("post", SHOP + "portfolio/", user, {"image": upload(data or picture()), **form}, format="multipart")

    def profile(self, user):
        return BusinessProfile.objects.get(user=user)

    def public_files(self):
        return sorted(p for p in Path(self.dirs[0]).rglob("*.*"))

    def patch(self, who, **fields):
        return self.call("patch", SHOP, who, fields)

    def hours(self, **days):
        return {"working_hours": days}


class OwnerAccessTests(ShopTestCase):
    def test_only_an_approved_artisan_reaches_the_shop(self):
        manual = account("customer")
        User.objects.filter(pk=manual.pk).update(is_artisan=True)  # role without an approved profile
        manual.refresh_from_db()
        for who, code in [(None, 401), (account("customer"), 403), (manual, 403), (self.reviewer, 403), (self.boss, 403)]:
            self.assertEqual(self.call("get", SHOP, who).status_code, code)
            self.assertEqual(self.patch(who, bio="x").status_code, code)
        self.assertEqual(self.call("get", SHOP, self.approved_artisan()).status_code, 200)

    def test_the_shop_starts_from_the_application_and_updates_validate(self):
        user = self.approved_artisan(years_experience=3)
        d = self.call("get", SHOP, user).json()
        self.assertEqual((d["business_name"], d["city"], d["years_experience"], d["address_detail"]), ("Sara's Clay", "Erbil", 3, "House 12, street 3 (private)"))
        self.assertEqual((d["address_public"], d["specialty_count"], d["publicly_visible"]), (False, 2, True))
        r = self.patch(user, business_name="Clay & Co", bio="Potter for ten years", accepts_custom_orders=True, social_links={"instagram": "https://instagram.com/sara"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["business_name"], r.json()["slug"]), ("Clay & Co", d["slug"]))  # the slug never changes
        for bad in ({"business_name": " "}, {"social_links": {"x": "https://a.b"}}, {"social_links": {"website": "nope"}}, {"years_experience": 200}, {}):
            self.assertEqual(self.patch(user, **bad).status_code, 400, bad)

    def test_the_owner_cannot_change_approval_role_slug_or_restriction(self):
        user = self.approved_artisan()
        for field, value in [("slug", "mine"), ("is_artisan", False), ("is_staff", True), ("restricted_at", None), ("restriction_reason", ""),
                             ("specialties", [self.cakes.pk]), ("status", "approved"), ("user", 1), ("approved_at", "2020-01-01")]:
            self.assertEqual(self.patch(user, **{field: value}).status_code, 400, field)
        self.assertEqual(self.call("get", SHOP, user).json()["specialty_count"], 2)

    def test_artisans_cannot_touch_each_others_shops(self):
        a, b = self.approved_artisan(), self.approved_artisan()
        self.assertEqual(self.patch(a, bio="A only").status_code, 200)
        self.assertEqual(self.profile(b).bio, "")
        pic = self.add(a).json()["portfolio"][0]["id"]
        self.assertEqual(self.call("patch", f"{SHOP}portfolio/{pic}/", b, {"caption": "x"}).status_code, 404)
        self.assertEqual(self.call("delete", f"{SHOP}portfolio/{pic}/", b).status_code, 404)
        self.assertEqual(ShopImage.objects.count(), 1)


class ContactAndPrivacyTests(ShopTestCase):
    def test_changing_the_public_phone_needs_a_fresh_acknowledgement(self):
        user = self.approved_artisan()
        before = self.profile(user)
        r = self.patch(user, public_phone="07709998877")
        self.assertCode(r, "consent_required", "accept_public_phone")
        self.assertEqual(self.profile(user).public_phone, before.public_phone)
        self.assertEqual(self.patch(user, public_phone="07709998877", accept_public_phone=True).status_code, 200)
        after = self.profile(user)
        self.assertEqual(after.public_phone, "+9647709998877" if after.public_phone.startswith("+") else "07709998877")
        self.assertGreater(after.public_phone_consent_at, before.public_phone_consent_at)
        self.assertEqual(self.patch(user, bio="no phone change").status_code, 200)  # unchanged number: nothing to accept

    def test_nothing_private_is_public_by_default(self):
        user = self.approved_artisan()
        self.patch(user, pickup_instructions="Ring the blue door", offers_pickup=True, delivery_info="Erbil only")
        body = self.call("get", f"{PUBLIC}{self.profile(user).slug}/").content.decode()
        for secret in (user.email, user.phone_number, "House 12", "blue door", "restriction", "internal"):
            self.assertNotIn(secret, body)
        d = json.loads(body)
        self.assertEqual((d["address"], d["pickup_instructions"], d["city"], d["district"]), ("", "", "Erbil", "Ankawa"))
        self.assertIn("Erbil only", body)

    def test_the_exact_address_is_public_only_after_an_explicit_confirmation(self):
        user = self.approved_artisan()
        self.patch(user, pickup_instructions="Ring the blue door")
        self.assertCode(self.patch(user, address_public=True), "confirmation_required", "confirm_address_public")
        r = self.patch(user, address_public=True, confirm_address_public=True)
        self.assertEqual(r.status_code, 200, r.content)
        slug = self.profile(user).slug
        d = self.call("get", f"{PUBLIC}{slug}/").json()
        self.assertEqual((d["address"], d["pickup_instructions"]), ("House 12, street 3 (private)", "Ring the blue door"))
        self.assertIsNotNone(self.profile(user).address_public_at)
        self.patch(user, address_public=False)
        self.assertEqual(self.call("get", f"{PUBLIC}{slug}/").json()["address"], "")
        self.assertCode(self.patch(user, address_detail="", address_public=True, confirm_address_public=True), "required", "address_detail")


class PictureTests(ShopTestCase):
    def test_logo_and_cover_are_public_cleaned_and_kept_apart_from_private_media(self):
        user = self.approved_artisan()
        r = self.put_image(user, "logo", picture(exif=True))
        self.assertEqual(r.status_code, 200, r.content)
        self.put_image(user, "cover", picture("PNG"))
        files = self.public_files()
        self.assertEqual(len(files), 2)
        for f in files:
            self.assertIn("shops", f.parts)
            self.assertNotIn(b"SecretPhone", f.read_bytes())
            self.assertEqual(dict(Image.open(f).getexif()), {})
        private_before = list(Path(self.dirs[1]).rglob("*.*"))
        self.assertTrue(r.json()["logo"].startswith("http://testserver/media/shops/logo/"))
        old = files[0]
        self.put_image(user, "logo")  # replace: the old file goes
        self.assertEqual(len(self.public_files()), 2)
        self.assertEqual(self.call("delete", SHOP + "cover/", user).status_code, 200)
        self.assertEqual(len(self.public_files()), 1)
        self.assertEqual(list(Path(self.dirs[1]).rglob("*.*")), private_before)

    def test_bad_images_are_refused_and_store_nothing(self):
        user = self.approved_artisan()
        for data in (b"MZ not an image", b"<svg/>", b"%PDF-1.4", picture("GIF")):
            self.assertEqual(self.put_image(user, "logo", data).status_code, 400)
            self.assertEqual(self.add(user, data).status_code, 400)
        with self.settings(IMAGE_MAX_BYTES=100):
            self.assertEqual(self.put_image(user, "cover", picture(size=(300, 300))).json()["error"]["codes"]["image"], ["image_too_large"])
        self.assertEqual(self.public_files(), [])
        self.assertEqual(self.call("put", SHOP + "logo/", user, {}, format="multipart").status_code, 400)

    def test_application_pictures_never_become_public_by_themselves(self):
        user, app_id = self.submitted()
        self.call("post", API + "application/portfolio/", user, {"image": upload(picture())}, format="multipart")
        self.call("put", API + "application/logo/", user, {"image": upload(picture(exif=True))}, format="multipart")
        self.approve(app_id)
        self.assertEqual(self.public_files(), [])
        d = self.call("get", f"{PUBLIC}{self.profile(user).slug}/").content.decode()
        self.assertNotIn("private", d)
        self.assertNotIn("/applications/", d)

    def test_publishing_an_application_picture_makes_an_independent_public_copy(self):
        user = self.prepared = account("customer")
        self.draft(user, specialties=[self.pottery.pk])
        self.call("post", API + "application/portfolio/", user, {"image": upload(picture(exif=True))}, format="multipart")
        self.call("put", API + "application/logo/", user, {"image": upload(picture())}, format="multipart")
        app = Application.objects.get(user=user)
        pid = app.portfolio.get().pk
        self.call("post", API + "application/submit/", user)
        self.assertEqual(self.approve(app.pk, [self.pottery.pk]).status_code, 200)
        user.refresh_from_db()
        private_before = sorted(Path(self.dirs[1]).rglob("*.*"))
        url = SHOP + "publish-application-picture/"
        self.assertCode(self.call("post", url, user, {"kind": "portfolio", "id": pid}), "confirmation_required", "confirm")
        self.assertEqual(self.public_files(), [])
        for body in ({"kind": "portfolio", "id": 99999, "confirm": True}, {"kind": "cover", "confirm": True}):
            self.assertEqual(self.call("post", url, user, body).status_code, 400 if body["kind"] == "cover" else 404)
        r = self.call("post", url, user, {"kind": "portfolio", "id": pid, "confirm": True})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.call("post", url, user, {"kind": "logo", "confirm": True}).status_code, 200)
        copies = self.public_files()
        self.assertEqual(len(copies), 2)
        for f in copies:
            self.assertEqual(dict(Image.open(f).getexif()), {})
            self.assertNotIn(b"SecretPhone", f.read_bytes())
        self.assertEqual(sorted(Path(self.dirs[1]).rglob("*.*")), private_before)  # originals untouched
        self.assertEqual(app.portfolio.count(), 1)
        self.assertFalse(app.portfolio.get().is_public)
        self.assertEqual(self.call("delete", f"{SHOP}portfolio/{r.json()['portfolio'][0]['id']}/", user).status_code, 200)
        self.assertEqual(app.portfolio.count(), 1)  # removing the public copy leaves the history alone
        self.assertEqual(sorted(Path(self.dirs[1]).rglob("*.*")), private_before)
        other = self.approved_artisan()
        self.assertEqual(self.call("post", url, other, {"kind": "portfolio", "id": pid, "confirm": True}).status_code, 404)  # not theirs


class PortfolioTests(ShopTestCase):
    def test_add_caption_hide_reorder_remove(self):
        user = self.approved_artisan()
        ids = []
        for caption in ("First", "Second", "Third"):
            r = self.add(user, caption=caption)
            self.assertEqual(r.status_code, 201, r.content)
            ids.append(r.json()["portfolio"][-1]["id"])
        slug = self.profile(user).slug
        pub = lambda: [i["caption"] for i in self.call("get", f"{PUBLIC}{slug}/portfolio/").json()]
        self.assertEqual(pub(), ["First", "Second", "Third"])
        self.assertEqual(self.call("post", SHOP + "portfolio/order/", user, {"ids": ids[::-1]}).status_code, 200)
        self.assertEqual(pub(), ["Third", "Second", "First"])
        for bad in ({"ids": ids[:2]}, {"ids": ids + [999]}, {"ids": [ids[0]] * 3}):
            self.assertCode(self.call("post", SHOP + "portfolio/order/", user, bad), "invalid_order", "ids")
        self.call("patch", f"{SHOP}portfolio/{ids[1]}/", user, {"is_published": False, "caption": " Hidden "})
        self.assertEqual(pub(), ["Third", "First"])  # a hidden picture is not public
        owner = self.call("get", SHOP, user).json()["portfolio"]
        self.assertEqual([(i["caption"], i["is_published"]) for i in owner], [("Third", True), ("Hidden", False), ("First", True)])
        self.assertEqual(self.call("delete", f"{SHOP}portfolio/{ids[0]}/", user).status_code, 200)
        self.assertEqual(len(self.public_files()), 2)
        self.assertEqual(self.call("patch", f"{SHOP}portfolio/{ids[2]}/", user, {"position": 5}).status_code, 400)

    def test_the_limit_applies_and_refusals_leave_no_file(self):
        user = self.approved_artisan()
        with override_settings(SHOP_PORTFOLIO_MAX_IMAGES=2):
            self.assertEqual(self.add(user).status_code, 201)
            self.assertEqual(self.add(user).status_code, 201)
            kept = self.public_files()
            r = self.add(user)
            self.assertEqual(r.json()["error"]["codes"]["image"], ["too_many_images"])
            self.assertEqual(self.public_files(), kept)
        self.assertEqual(self.add(user, caption="x" * 200).status_code, 400)


class HoursAndAvailabilityTests(ShopTestCase):
    def test_working_hours_are_validated_and_normalised(self):
        user = self.approved_artisan()
        good = {"mon": [["16:00", "20:00"], ["09:00", "13:00"]], "fri": [], "sat": [["10:00", "14:00"]]}
        r = self.patch(user, working_hours=good)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["working_hours"], {"mon": [["09:00", "13:00"], ["16:00", "20:00"]], "sat": [["10:00", "14:00"]]})
        for bad in ({"mon": [["13:00", "09:00"]]}, {"mon": [["09:00", "09:00"]]}, {"mon": [["09:00", "13:00"], ["12:00", "15:00"]]},
                    {"mon": [["9", "13:00"]]}, {"mon": [["24:00", "25:00"]]}, {"funday": [["09:00", "10:00"]]},
                    {"mon": [["01:00", "02:00"], ["03:00", "04:00"], ["05:00", "06:00"], ["07:00", "08:00"]]}, {"mon": "open"}, {"mon": [["22:00", "02:00"]]}):
            self.assertEqual(self.patch(user, working_hours=bad).status_code, 400, bad)
        self.assertEqual(self.profile(user).working_hours, r.json()["working_hours"])
        self.assertEqual(self.patch(user, by_arrangement=True).json()["by_arrangement"], True)

    def test_state_is_separate_from_hours_and_restrictions(self):
        user = self.approved_artisan()
        p = self.profile(user)
        sat_noon = datetime(2026, 12, 5, 9, 0, tzinfo=tz.utc)  # 12:00 in Baghdad (UTC+3), a Saturday
        p.working_hours = {"sat": [["10:00", "14:00"]]}
        self.assertEqual(shop.shop_state(p, sat_noon)["within_hours"], True)
        self.assertEqual(shop.shop_state(p, datetime(2026, 12, 5, 12, 0, tzinfo=tz.utc))["within_hours"], False)  # 15:00 local
        self.assertEqual(shop.shop_state(p, sat_noon + (datetime(2026, 12, 6, 9, 0, tzinfo=tz.utc) - sat_noon))["within_hours"], False)  # Sunday: closed day
        p.by_arrangement = True
        self.assertIsNone(shop.shop_state(p, sat_noon)["within_hours"])
        p.availability, p.availability_message = "closed", "Back soon"
        s = shop.shop_state(p, sat_noon)
        self.assertEqual((s["state"], s["message"], s["accepting_orders"]), ("temporarily_closed", "Back soon", False))
        p.availability, p.vacation_start, p.vacation_end = "vacation", date(2026, 12, 10), date(2026, 12, 20)
        self.assertEqual(shop.shop_state(p, sat_noon)["state"], "open")  # not started yet
        self.assertTrue(shop.shop_state(p, sat_noon)["vacation_scheduled"])
        self.assertEqual(shop.shop_state(p, datetime(2026, 12, 15, 9, 0, tzinfo=tz.utc))["state"], "vacation")
        self.assertEqual(shop.shop_state(p, datetime(2026, 12, 20, 20, 59, tzinfo=tz.utc))["state"], "vacation")  # last day, Baghdad
        self.assertEqual(shop.shop_state(p, datetime(2026, 12, 20, 21, 0, tzinfo=tz.utc))["state"], "open")  # 21 Dec local
        p.restricted_at = datetime(2026, 1, 1, tzinfo=tz.utc)
        self.assertEqual(shop.shop_state(p, datetime(2026, 12, 15, 9, 0, tzinfo=tz.utc))["state"], "restricted")

    def test_vacation_mode_through_the_api(self):
        user = self.approved_artisan()
        slug = self.profile(user).slug
        r = self.patch(user, availability="vacation", availability_message="Eid break", vacation_start="2026-01-01", vacation_end="2099-01-01")
        self.assertEqual(r.status_code, 200, r.content)
        d = self.call("get", f"{PUBLIC}{slug}/").json()
        self.assertEqual((d["availability"]["state"], d["availability"]["message"], d["availability"]["accepting_orders"]), ("vacation", "Eid break", False))
        self.assertEqual(self.call("get", PUBLIC).json()["results"][0]["state"], "vacation")  # listed, not hidden
        self.assertCode(self.patch(user, vacation_start="2099-02-01", vacation_end="2099-01-01"), "end_before_start", "vacation_end")
        self.assertCode(self.patch(user, vacation_start="2020-01-01", vacation_end="2020-02-01"), "date_in_past", "vacation_end")
        self.assertEqual(self.patch(user, vacation_start="not a date").status_code, 400)
        self.assertEqual(self.patch(user, availability="open").status_code, 200)
        self.assertEqual(self.call("get", f"{PUBLIC}{slug}/").json()["availability"]["state"], "open")
        self.assertEqual(self.profile(user).restricted_at, None)
        self.assertEqual(len(self.profile(user).specialties.all()), 2)  # pausing deletes nothing

    def test_an_artisan_cannot_override_an_administrative_restriction(self):
        user = self.approved_artisan()
        profile = self.profile(user)
        self.call("post", f"{ADMIN}profiles/{profile.pk}/restriction/", self.reviewer, {"reason": "Review"})
        self.assertEqual(self.patch(user, availability="open", availability_message="We are open!").status_code, 200)  # allowed, but...
        d = self.call("get", SHOP, user).json()
        self.assertEqual((d["availability"]["state"], d["availability"]["accepting_orders"], d["publicly_visible"]), ("restricted", False, False))
        self.assertEqual(self.call("get", f"{PUBLIC}{profile.slug}/").status_code, 404)
        self.assertEqual(self.call("get", PUBLIC).json()["results"], [])
        self.assertTrue(self.profile(user).restricted_at)
        self.assertFalse(shop.can_accept_orders(self.profile(user)))
        self.assertEqual(self.patch(user, restricted_at=None).status_code, 400)

    def test_can_accept_orders_needs_eligibility_and_an_open_shop(self):
        p = self.profile(self.approved_artisan())
        self.assertTrue(shop.can_accept_orders(p))
        p.availability = "closed"
        self.assertFalse(shop.can_accept_orders(p))


class PublicShopTests(ShopTestCase):
    def test_guests_see_eligible_shops_only(self):
        a = self.approved_artisan()
        b = self.approved_artisan()
        c = self.approved_artisan()
        d = self.approved_artisan()
        e = self.approved_artisan()
        self.patch(e, availability="closed", availability_message="Pause")
        self.call("post", f"{ADMIN}profiles/{self.profile(b).pk}/restriction/", self.reviewer, {"reason": "x"})
        User.objects.filter(pk=c.pk).update(is_active=False)
        User.objects.filter(pk=d.pk).update(is_artisan=False)
        slugs = lambda: {r["slug"] for r in self.call("get", PUBLIC).json()["results"]}
        self.assertEqual(slugs(), {self.profile(a).slug, self.profile(e).slug})
        for hidden in (b, c, d):
            self.assertEqual(self.call("get", f"{PUBLIC}{self.profile(hidden).slug}/").status_code, 404)
            self.assertEqual(self.call("get", f"{PUBLIC}{self.profile(hidden).slug}/portfolio/").status_code, 404)
        closed = self.call("get", f"{PUBLIC}{self.profile(e).slug}/").json()
        self.assertEqual((closed["availability"]["state"], closed["availability"]["message"]), ("temporarily_closed", "Pause"))
        self.assertTrue(closed["approved_artisan"])
        self.assertEqual(self.call("get", PUBLIC, account("customer")).status_code, 200)  # customers too
        # losing every available specialty hides the shop
        Subcategory = self.pottery.__class__
        Subcategory.objects.filter(pk__in=[self.pottery.pk, self.candles.pk]).update(is_active=False)
        self.assertEqual(slugs(), set())
        Subcategory.objects.filter(pk__in=[self.pottery.pk, self.candles.pk]).update(is_active=True)
        self.assertEqual(len(slugs()), 2)

    def test_search_and_filters(self):
        for subs, fields in (([self.pottery.pk], dict(business_name="Blue Pots", city="Erbil", district="Ankawa")),
                             ([self.cakes.pk], dict(business_name="Sweet Home", city="Duhok", district="Center"))):
            _, app_id = self.submitted(specialties=subs, **fields)
            self.assertEqual(self.approve(app_id, subs).status_code, 200)
        names = lambda q: {r["business_name"] for r in self.call("get", PUBLIC + q).json()["results"]}
        self.assertEqual(names(""), {"Blue Pots", "Sweet Home"})
        self.assertEqual(names("?search=blue"), {"Blue Pots"})
        self.assertEqual(names("?city=duhok"), {"Sweet Home"})
        self.assertEqual(names("?city=ankawa"), {"Blue Pots"})
        self.assertEqual(names(f"?specialty={self.cakes.pk}"), {"Sweet Home"})
        self.assertEqual(names(f"?category={self.craft.pk}"), {"Blue Pots"})
        self.assertEqual(names("?specialty=999"), set())
        self.assertEqual(names("?search=blue&city=duhok"), set())
        row = self.call("get", PUBLIC).json()["results"][0]
        self.assertEqual(set(row), {"slug", "business_name", "logo", "city", "district", "state", "specialties"})

    def test_only_available_specialties_show_and_the_empty_state_is_data_free(self):
        user = self.approved_artisan()
        d = self.call("get", f"{PUBLIC}{self.profile(user).slug}/").json()
        self.assertEqual({s["subcategory"] for s in d["specialties"]}, {self.pottery.pk, self.candles.pk})
        self.pottery.__class__.objects.filter(pk=self.candles.pk).update(is_active=False)
        d = self.call("get", f"{PUBLIC}{self.profile(user).slug}/").json()
        self.assertEqual([s["subcategory"] for s in d["specialties"]], [self.pottery.pk])
        self.assertNotIn("products", d)  # Phase 4

    def test_the_public_shop_carries_hours_delivery_and_policies(self):
        user = self.approved_artisan()
        self.patch(user, working_hours={"sun": [["09:00", "17:00"]]}, offers_delivery=True, service_areas=["Erbil", " ", "Soran"],
                   policies={"returns": "No returns on food", "cancellation": ""}, preparation_info="2 days")
        d = self.call("get", f"{PUBLIC}{self.profile(user).slug}/").json()
        self.assertEqual((d["working_hours"], d["service_areas"], d["policies"], d["timezone"]), ({"sun": [["09:00", "17:00"]]}, ["Erbil", "Soran"], {"returns": "No returns on food"}, "Asia/Baghdad"))
        self.assertEqual(self.patch(user, policies={"refunds": "x"}).status_code, 400)


class AdminShopTests(ShopTestCase):
    def test_reviewers_see_profiles_and_the_restriction_controls_still_work(self):
        user = self.approved_artisan()
        profile = self.profile(user)
        self.patch(user, availability="closed")
        for who, code in [(None, 401), (account("customer"), 403), (user, 403), (account("admin", grants=["manage_users"]), 403)]:
            self.assertEqual(self.call("get", ADMIN + "profiles/", who).status_code, code)
            self.assertEqual(self.call("get", f"{ADMIN}profiles/{profile.pk}/", who).status_code, code)
        for who in (self.reviewer, self.boss):
            rows = self.call("get", ADMIN + "profiles/", who).json()["results"]
            self.assertEqual((rows[0]["state"], rows[0]["publicly_visible"]), ("temporarily_closed", True))
        d = self.call("get", f"{ADMIN}profiles/{profile.pk}/", self.reviewer).json()
        self.assertEqual((d["shop"]["address_detail"], d["eligible_to_publish"], d["public_preview"]["slug"]), ("House 12, street 3 (private)", True, profile.slug))
        self.assertEqual(self.call("post", f"{ADMIN}profiles/{profile.pk}/restriction/", self.reviewer, {"reason": "Why"}).status_code, 200)
        d = self.call("get", f"{ADMIN}profiles/{profile.pk}/", self.reviewer).json()
        self.assertEqual((d["restricted"], d["public_preview"], d["history"][0]["reason"]), (True, None, "Why"))
        self.assertEqual(self.call("get", ADMIN + "profiles/?restricted=true", self.reviewer).json()["count"], 1)
        self.assertEqual(self.call("get", ADMIN + "profiles/?search=sara", self.reviewer).json()["count"], 1)
        self.assertEqual(self.call("get", f"{ADMIN}profiles/99999/", self.reviewer).status_code, 404)
