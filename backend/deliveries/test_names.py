"""Orders and delivery attempts keep the names used at the time (accounts/names.py): a later rename rewrites neither."""

from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts import services as accounts
from accounts.models import AuditLog, User
from customorders import test_conversion as cc  # module imports, so their tests are not collected again
from orders import test_checkout as tc

from . import test_fulfillment as ff

ME = "/api/auth/me/"
SHOP, ADMIN = "/api/artisans/orders/", "/api/admin/orders/"


def rename(case, user, name):
    r = case.call("patch", ME, User.objects.get(pk=user.pk), {"full_name": name})
    case.assertEqual(r.status_code, 200, r.content)


def names(case, pk):
    """The customer's name as the shop and as the Super Admin see it, in the order and in their lists."""
    seen = {
        case.call("get", f"{SHOP}{pk}/", case.artisan).json()["customer_name"],
        case.call("get", f"{ADMIN}{pk}/", case.boss).json()["customer_name"],
    }
    for url, user in ((SHOP, case.artisan), (ADMIN, case.boss)):
        rows = case.call("get", url, user).json()["results"]
        seen.add(next(row["customer_name"] for row in rows if row["id"] == pk))
    case.assertEqual(len(seen), 1, seen)  # one order, one name, wherever it is read
    return seen.pop()


class OrderNameTests(ff.FulfillCase):
    def test_each_pickup_order_keeps_the_name_it_was_placed_under(self):
        original = self.me.full_name
        first = self.order(how="pickup")
        rename(self, self.me, "Second Name")
        second = self.order(how="pickup")
        boss = User.objects.get(pk=self.boss.pk)  # a correction by the Super Admin is a rename too
        accounts.change_account(boss, self.me.pk, AuditLog.Action.ACCOUNT_UPDATED, {"full_name": "Third Name"})
        third = self.order(how="pickup")
        rename(self, self.me, "Fourth Name")
        self.assertEqual(
            [names(self, pk) for pk in (first, second, third)], [original, "Second Name", "Third Name"]
        )

    def test_a_delivery_order_shows_its_recipient_to_the_shop_and_the_account_name_of_then_to_the_admin(self):
        original = self.me.full_name
        pk = self.order()
        rename(self, self.me, "Renamed Later")
        self.assertEqual(self.call("get", f"{SHOP}{pk}/", self.artisan).json()["customer_name"], "Zhiyan Recipient")
        self.assertEqual(self.call("get", f"{ADMIN}{pk}/", self.boss).json()["customer_name"], original)

    def test_a_list_reads_the_history_once_however_many_orders_it_has(self):
        def reads(url, user):
            with CaptureQueriesContext(connection) as seen:
                self.assertEqual(self.call("get", url, user).status_code, 200)
            return sum("accounts_auditlog" in query["sql"] for query in seen.captured_queries)

        self.order(how="pickup")
        rename(self, self.me, "Second Name")
        for _ in range(3):
            self.order(how="pickup")
        self.assertEqual((reads(SHOP, self.artisan), reads(ADMIN, self.boss)), (1, 1))


class AttemptNameTests(ff.FulfillCase):
    def shown(self, pk):
        """The Driver's name on the order's attempts, as the shop and the Super Admin see them."""
        both = [[a["driver"]["name"] for a in self.attempts(pk, admin=admin)["results"]] for admin in (False, True)]
        self.assertEqual(both[0], both[1])
        return both[0]

    def customer_sees(self, pk):
        return self.call("get", f"{tc.ORDERS}{pk}/delivery/", self.me).json()["delivery"]["driver"]["name"]

    def test_a_live_delivery_and_a_finished_one_keep_the_drivers_name(self):
        original = self.driver.full_name
        pk, row = self.collected()
        rename(self, self.driver, "Renamed Driver")
        self.assertEqual((self.shown(pk), self.customer_sees(pk)), ([original], original))
        self.ok(self.drive(row, "deliver", {"cash_iqd": self.the(pk).total_iqd}))
        self.assertEqual(self.shown(pk), [original])

    def test_a_closed_attempt_keeps_its_name_and_the_next_one_takes_the_new(self):
        original = self.driver.full_name
        pk, _ = self.offered("confirm")
        self.ok(self.withdraw(pk))
        rename(self, self.driver, "Renamed Driver")
        self.assertEqual([d["name"] for d in self.directory(pk).json()["results"]], ["Renamed Driver"])  # who they are now
        self.ok(self.offer(pk, attempt=2), 201)
        self.assertEqual(self.shown(pk), [original, "Renamed Driver"])


class CustomOrderNameTests(cc.ConversionCase):
    def test_an_order_made_from_a_quotation_keeps_the_name_of_then(self):
        original = self.me.full_name
        pk = self.accepted(fulfillment="pickup")["id"]
        rename(self, self.me, "Renamed Later")
        self.assertEqual(names(self, pk), original)
