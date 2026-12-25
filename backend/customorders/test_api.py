"""The Customer's custom-request API (Stage 9.3): ownership, validation, limits, pictures, notices."""

from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import User
from accounts.test_rbac import account
from artisans import services as artisan_services
from artisans.models import BusinessProfile, Notification
from artisans.tests import picture, upload

from . import services
from .models import CustomEvent, CustomRequest
from .tests import QUOTE, CustomCase

API = "/api/custom/requests/"
ME = "/api/artisans/me/"
NOTES = "/api/artisans/notifications/"


class ApiCase(CustomCase):
    def body(self, **fields):
        return {**self.data(**fields), "shop": self.shop.slug}

    def create(self, user=None, **fields):
        r = self.call("post", API, user or self.me, self.body(**fields))
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def act(self, rid, what, user=None):
        return self.call("post", f"{API}{rid}/{what}/", user or self.me)

    def codes(self, response):
        error = response.json()["error"]
        return {**error.get("codes", {}), "_": error["code"]}

    def picture(self, rid, user=None):
        return self.call("post", f"{API}{rid}/images/", user or self.me, {"image": upload(picture())}, format="multipart")


class DraftTests(ApiCase):
    def test_create_edit_submit_withdraw(self):
        made = self.create(budget_iqd=40000, instructions="Gift")
        self.assertEqual((made["status"], made["shop"]["slug"], made["budget_iqd"], made["can_edit"]), ("draft", self.shop.slug, 40000, True))
        self.assertEqual(made["subcategory"]["names"]["en"], "Pottery")
        self.assertEqual((made["timeline"], made["quotes"], made["images"]), ([], [], []))
        r = self.call("patch", f"{API}{made['id']}/", self.me, {"title": "Two bowls", "quantity": 4})
        self.assertEqual((r.status_code, r.json()["title"], r.json()["quantity"]), (200, "Two bowls", 4))
        r = self.act(made["id"], "submit")
        self.assertEqual((r.status_code, r.json()["status"], r.json()["can_edit"], r.json()["can_withdraw"]), (200, "submitted", False, True))
        self.assertEqual([(e["status"], e["by"]) for e in r.json()["timeline"]], [("submitted", "customer")])
        self.assertEqual(self.act(made["id"], "submit").json()["status"], "submitted")  # a repeat changes nothing
        self.assertEqual(CustomEvent.objects.count(), 1)
        r = self.call("patch", f"{API}{made['id']}/", self.me, {"title": "x"})
        self.assertEqual((r.status_code, self.codes(r)["_"]), (409, "not_a_draft"))  # frozen once submitted
        self.assertEqual(self.call("delete", f"{API}{made['id']}/", self.me).status_code, 409)
        r = self.act(made["id"], "withdraw")
        self.assertEqual((r.status_code, r.json()["status"], r.json()["can_withdraw"]), (200, "withdrawn", False))
        self.assertEqual(self.act(made["id"], "withdraw").status_code, 200)
        self.assertEqual(self.codes(self.act(made["id"], "submit"))["_"], "request_withdrawn")

    def test_a_draft_is_deleted(self):
        made = self.create()
        self.assertEqual(self.call("delete", f"{API}{made['id']}/", self.me).status_code, 204)
        self.assertEqual(self.call("get", f"{API}{made['id']}/", self.me).status_code, 404)

    def test_what_the_api_refuses(self):
        cases = [
            ({"colour": "red"}, "colour", "unknown_field"),
            ({"quantity": 0}, "quantity", "out_of_range"),
            ({"quantity": "2"}, "quantity", "invalid"),
            ({"title": ""}, "title", "required"),
            ({"budget_iqd": 0}, "budget_iqd", "out_of_range"),
            ({"preferred_date": "2001-01-01"}, "preferred_date", "in_the_past"),
            ({"subcategory": self.cakes.pk}, "subcategory", "specialty_not_approved"),
            ({"shop": "no-such-shop"}, "shop", "unknown"),
            ({"shop": 5}, "shop", "unknown"),  # an id is not how the app knows a shop
            ({"product": self.live(is_customizable=False)}, "product", "not_customizable"),
        ]
        for fields, field, code in cases:
            r = self.call("post", API, self.me, {**self.body(), **fields})
            self.assertEqual((r.status_code, self.codes(r).get(field)), (400, [code]), fields)
        r = self.call("post", API, self.me, {**self.body(), "status": "submitted"})
        self.assertEqual(r.status_code, 400)  # a state is never set through a field
        self.assertEqual(CustomRequest.objects.count(), 0)
        made = self.create()
        r = self.call("patch", f"{API}{made['id']}/", self.me, {"shop": self.shop.slug})
        self.assertEqual(self.codes(r).get("shop"), ["unchangeable"])
        r = self.call("post", f"{API}{made['id']}/submit/", self.me, {"status": "x"})
        self.assertEqual(self.codes(r).get("status"), ["unknown_field"])

    def test_ineligible_shops(self):
        self.expect_shop = lambda code: self.assertEqual(self.codes(self.call("post", API, self.me, self.body()))["shop"], [code])
        BusinessProfile.objects.filter(pk=self.shop.pk).update(accepts_custom_orders=False)
        self.expect_shop("custom_orders_off")
        BusinessProfile.objects.filter(pk=self.shop.pk).update(accepts_custom_orders=True, availability="vacation")
        self.expect_shop("shop_closed")
        BusinessProfile.objects.filter(pk=self.shop.pk).update(availability="open")
        artisan_services.set_restriction(User.objects.get(pk=self.boss.pk), self.shop.pk, "x")
        self.expect_shop("unknown")  # a restricted shop is not public: not even its existence is confirmed
        BusinessProfile.objects.filter(pk=self.shop.pk).update(restricted_at=None)
        self.assertEqual(self.codes(self.call("post", API, self.artisan, self.body()))["shop"], ["own_shop"])

    def test_limits(self):
        for _ in range(3):
            self.create()
        r = self.call("post", API, self.me, self.body())
        self.assertEqual((r.status_code, self.codes(r)["_"]), (409, "draft_limit"))
        ids = list(CustomRequest.objects.filter(customer=self.me).order_by("pk").values_list("pk", flat=True))
        self.assertEqual(self.act(ids[0], "submit").status_code, 200)
        self.assertEqual(self.act(ids[1], "submit").status_code, 200)
        r = self.act(ids[2], "submit")
        self.assertEqual((r.status_code, self.codes(r)["_"]), (409, "shop_request_limit"))


class OwnershipTests(ApiCase):
    def test_another_accounts_request_is_a_404(self):
        made = self.create()
        image = self.picture(made["id"]).json()["images"][0]
        stranger, artisan = account("customer"), account("artisan")
        for who in (stranger, artisan, self.artisan):  # the shop does not see a draft
            for method, url, body in (
                ("get", f"{API}{made['id']}/", None), ("patch", f"{API}{made['id']}/", {"title": "x"}),
                ("delete", f"{API}{made['id']}/", None), ("post", f"{API}{made['id']}/submit/", None),
                ("post", f"{API}{made['id']}/withdraw/", None), ("get", f"{API}{made['id']}/images/{image['id']}/", None),
                ("delete", f"{API}{made['id']}/images/{image['id']}/", None),
            ):  # fmt: skip
                self.assertEqual(self.call(method, url, who, body).status_code, 404, (who, method, url))
            self.assertEqual(self.picture(made["id"], who).status_code, 404)
            self.assertEqual(self.call("get", API, who).json()["results"], [])
        for who in (self.boss, self.reviewer):  # staff have no Customer API
            self.assertEqual(self.call("get", API, who).status_code, 403)
            self.assertEqual(self.call("get", f"{API}{made['id']}/images/{image['id']}/", who).status_code, 403)
        self.assertEqual(self.call("get", API).status_code, 401)
        self.assertEqual(CustomRequest.objects.get().title, "A named bowl")


class PictureTests(ApiCase):
    def test_upload_view_and_remove(self):
        made = self.create()
        r = self.picture(made["id"])
        self.assertEqual(r.status_code, 201, r.content)
        [image] = r.json()["images"]
        self.assertTrue(image["url"].startswith(f"http://testserver/api/custom/requests/{made['id']}/images/"))
        self.assertNotIn("customorders/requests", r.content.decode())  # never a storage path
        got = self.call("get", image["url"], self.me)
        self.assertEqual((got.status_code, got["Cache-Control"], got["X-Content-Type-Options"]), (200, "private, no-store", "nosniff"))
        self.assertEqual(b"".join(got.streaming_content)[:2], b"\xff\xd8")
        self.assertEqual(self.call("get", image["url"], self.artisan).status_code, 404)  # not before submission
        bad = self.call("post", f"{API}{made['id']}/images/", self.me, {"image": upload(b"<svg/>")}, format="multipart")
        self.assertEqual(self.codes(bad).get("image"), ["invalid_image"])
        none = self.call("post", f"{API}{made['id']}/images/", self.me, {}, format="multipart")
        self.assertEqual(self.codes(none).get("image"), ["required"])
        self.assertEqual(self.act(made["id"], "submit").status_code, 200)
        self.assertEqual(self.call("get", image["url"], self.artisan).status_code, 200)  # the addressed shop, once submitted
        self.assertEqual(self.codes(self.picture(made["id"]))["_"], "not_a_draft")
        self.assertEqual(self.call("delete", image["url"], self.me).status_code, 409)

    def test_five_pictures_and_removal(self):
        made = self.create()
        for _ in range(5):
            self.assertEqual(self.picture(made["id"]).status_code, 201)
        r = self.picture(made["id"])
        self.assertEqual(self.codes(r).get("image"), ["too_many_images"])
        first = self.call("get", f"{API}{made['id']}/", self.me).json()["images"][0]
        r = self.call("delete", first["url"], self.me)
        self.assertEqual((r.status_code, len(r.json()["images"])), (200, 4))
        self.assertEqual(self.call("get", first["url"], self.me).status_code, 404)


class ListTests(ApiCase):
    def test_tabs_pages_and_no_query_per_row(self):
        open_ = self.create()
        closed = self.create()
        self.act(closed["id"], "submit")
        self.act(closed["id"], "withdraw")
        self.assertEqual([r["id"] for r in self.call("get", f"{API}?state=open", self.me).json()["results"]], [open_["id"]])
        self.assertEqual([r["id"] for r in self.call("get", f"{API}?state=closed", self.me).json()["results"]], [closed["id"]])
        self.assertEqual(self.call("get", f"{API}?state=bad", self.me).status_code, 400)
        page = self.call("get", f"{API}?state=closed&page_size=1", self.me).json()
        self.assertEqual((page["count"], page["next"]), (1, None))
        with CaptureQueriesContext(connection) as few:
            self.call("get", f"{API}?state=open", self.me)
        for _ in range(2):
            self.picture(self.create()["id"])
        with CaptureQueriesContext(connection) as more:
            self.assertEqual(len(self.call("get", f"{API}?state=open", self.me).json()["results"]), 3)
        self.assertEqual(len(few), len(more))

    def test_a_list_applies_due_deadlines(self):
        made = self.create()
        self.act(made["id"], "submit")
        later = timezone.now() + timedelta(days=15)
        with mock.patch("customorders.services.timezone.now", return_value=later):
            self.assertEqual(self.call("get", f"{API}?state=open", self.me).json()["results"], [])
        r = self.call("get", f"{API}{made['id']}/", self.me).json()
        self.assertEqual((r["status"], r["timeline"][-1]["by"]), ("expired", "system"))


class NoticeTests(ApiCase):
    def kinds(self, user=None):
        return list(Notification.objects.filter(user=user or self.me).order_by("id").values_list("kind", flat=True))

    def test_the_customer_hears_about_the_shop_and_the_clock_once(self):
        request, quote = self.mkquoted()
        services.withdraw_quote(self.artisan, request.pk, quote.pk)
        services.withdraw_quote(self.artisan, request.pk, quote.pk)  # a repeat makes no second notice
        second = services.offer_quote(self.artisan, request.pk, QUOTE, 1)
        services.lapse(request.pk, now=second.valid_until + timedelta(seconds=1))
        third = services.offer_quote(self.artisan, request.pk, QUOTE, 2)
        services.decline_quote(self.me, request.pk, third.pk)  # the Customer's own step: no notice
        services.decline_request(self.artisan, request.pk, "Not this month")
        services.decline_request(self.artisan, request.pk, "Not this month")
        other = self.mksubmitted()
        services.lapse(other.pk, now=other.expires_at + timedelta(seconds=1))
        self.assertEqual(
            self.kinds(),
            ["custom_quoted", "custom_quote_withdrawn", "custom_quote_revised", "custom_quote_expired", "custom_quote_revised",
             "custom_declined", "custom_expired"],
        )  # fmt: skip
        shop = [k for k in self.kinds(self.artisan) if "custom" in k]
        self.assertEqual(shop, ["shop_custom_new", "shop_custom_quote_expired", "shop_custom_quote_declined", "shop_custom_new", "shop_custom_expired"])
        self.assertEqual(set(Notification.objects.filter(kind__contains="custom_").values_list("message", flat=True)), {request.number, other.number})

    def test_withdrawing_tells_only_the_shop(self):
        request, _ = self.mkquoted()
        Notification.objects.all().delete()
        services.withdraw(self.me, request.pk)
        services.withdraw(self.me, request.pk)  # a repeat makes no second notice
        self.assertEqual(list(Notification.objects.values_list("user_id", "kind")), [(self.artisan.pk, "shop_custom_withdrawn")])

    def test_a_rolled_back_step_leaves_no_notice(self):
        from django.db import transaction

        request = self.mksubmitted()
        before = Notification.objects.count()
        with self.assertRaises(RuntimeError), transaction.atomic():
            services.offer_quote(self.artisan, request.pk, QUOTE, 0)
            raise RuntimeError("a later step failed")
        self.assertEqual(Notification.objects.count(), before)

    def test_the_counter_and_the_scope(self):
        request, _ = self.mkquoted()
        me = self.call("get", ME, self.me).json()
        self.assertEqual((me["unread_custom_notices"], me["unread_notifications"], me["unread_order_notices"]), (1, 0, 0))
        self.assertEqual([n["kind"] for n in self.call("get", f"{NOTES}?scope=custom", self.me).json()], ["custom_quoted"])
        self.assertEqual(self.call("get", NOTES, self.me).json(), [])  # not mixed into review decisions
        self.assertEqual(self.call("post", f"{NOTES}?scope=custom", self.me).status_code, 204)
        self.assertEqual(self.call("get", ME, self.me).json()["unread_custom_notices"], 0)


class ThrottleTests(ApiCase):
    def test_reference_pictures_also_draw_on_the_minute_of_every_upload(self):
        from rest_framework.throttling import SimpleRateThrottle

        made = self.create()
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"picture_minute": "1/min"}):
            self.assertEqual(self.picture(made["id"]).status_code, 201)
            r = self.picture(made["id"])
            self.assertEqual((r.status_code, self.codes(r)["_"]), (429, "throttled"))

    def test_a_refused_upload_is_never_decoded(self):
        from PIL import Image

        made = self.create()
        with mock.patch("PIL.Image.open", wraps=Image.open) as opened:
            self.assertEqual(self.picture(made["id"], account("customer")).status_code, 404)  # not theirs
            with mock.patch("customorders.images.MAX_IMAGES", 0):
                self.assertEqual(self.picture(made["id"]).status_code, 400)  # full
            self.assertEqual(self.act(made["id"], "submit").status_code, 200)
            self.assertEqual(self.picture(made["id"]).status_code, 409)  # no longer a draft
        self.assertFalse(opened.called)

    def test_uploads_past_the_rate_are_refused_and_store_nothing(self):
        from pathlib import Path

        from dastkar.throttling import prune
        from rest_framework.throttling import SimpleRateThrottle

        from .models import RequestImage

        made = self.create()
        prune(everything=True)
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {"custom_images": "2/hour"}):
            self.assertEqual([self.picture(made["id"]).status_code for _ in range(2)], [201, 201])
            r = self.picture(made["id"])
            self.assertEqual((r.status_code, self.codes(r)["_"]), (429, "throttled"))
            self.assertTrue(r.has_header("Retry-After"))
            other = self.create(account("customer"))  # per account: another Customer still uploads
            self.assertEqual(self.picture(other["id"], CustomRequest.objects.get(pk=other["id"]).customer).status_code, 201)
            self.assertEqual(self.call("get", f"{API}{made['id']}/", self.me).status_code, 200)  # only uploads are limited
        self.assertEqual(RequestImage.objects.filter(request_id=made["id"]).count(), 2)
        self.assertEqual(len([p for p in Path(self.dirs[1]).rglob("customorders/requests/*") if p.is_file()]), 3)
        self.assertEqual(SimpleRateThrottle.THROTTLE_RATES["custom_images"], "60/hour")  # the configured rate
