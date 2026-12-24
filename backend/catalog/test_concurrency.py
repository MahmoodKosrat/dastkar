"""Category suggestions on separate PostgreSQL connections: the limit and the name hold, one answer wins,
the row locks taken (the foreign keys' too) are the audited ones, and reversing the migration refuses."""

import threading
import time

from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from accounts import services as accounts
from accounts.models import AuditLog, User
from accounts.test_rbac import account
from artisans import test_products as tp  # a module import, so its tests are not collected again

from . import services
from .models import CategorySuggestion

MODES = ("FOR UPDATE", "FOR NO KEY UPDATE", "FOR SHARE", "FOR KEY SHARE")


def held_on(table, pk):
    """The row lock another transaction holds, told by how many of the four modes are refused to us."""
    refused = 0
    for mode in MODES:
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(f"SELECT 1 FROM {table} WHERE id = %s {mode} NOWAIT", [pk])
        except DatabaseError:
            refused += 1
    return (None, "KEY SHARE", "SHARE", "NO KEY UPDATE", "UPDATE")[refused]


def code(result):
    """The first error code of a refusal, or the result itself."""
    if not isinstance(result, Exception):
        return result
    codes = getattr(result, "get_codes", lambda: type(result).__name__)()
    return next(iter(codes.values()))[0] if isinstance(codes, dict) else codes


class Case(TransactionTestCase):
    def setUp(self):
        self.boss = account("super_admin")
        self.manager = account("admin", grants=("manage_categories",))
        self.artisan = account("artisan")

    run_threads = tp.ProductConcurrencyTests.run_threads

    def suggest(self, name="Soap", user=None):
        return services.suggest(user or self.artisan, name, "because")

    def decide(self, row, decision="approved", note="", admin=None):
        return services.decide_suggestion(admin or self.boss, row.pk, decision, note)

    def hold(self, first, second):
        """Runs `second` while `first` is done but not committed, its foreign keys already checked.
        Returns whether `second` had to wait for a lock, and what it returned or raised."""
        held, release, results = threading.Event(), threading.Event(), {}

        def holder():
            try:
                with transaction.atomic():
                    first()
                    with connection.cursor() as cursor:  # the foreign-key locks the commit would take
                        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
                    held.set()
                    release.wait(30)
            except Exception as e:  # noqa: BLE001
                results["first"] = e
            finally:
                held.set()
                connection.close()

        def waiter():
            try:
                results["second"] = second()
            except Exception as e:  # noqa: BLE001
                results["second"] = e
            finally:
                connection.close()

        a, b = threading.Thread(target=holder), threading.Thread(target=waiter)
        a.start()
        self.assertTrue(held.wait(30))
        b.start()
        blocked = False
        for _ in range(200):
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")
                blocked = cursor.fetchone()[0] > 0
            if blocked or not b.is_alive():
                break
            time.sleep(0.05)
        release.set()
        a.join(30)
        b.join(30)
        self.assertFalse(a.is_alive() or b.is_alive(), "a deadlock")
        self.assertNotIn("first", results)
        return blocked, results["second"]


class RaceTests(Case):
    def test_simultaneous_suggestions_stop_at_five_waiting(self):
        results = self.run_threads(*[lambda n=n: self.suggest(f"n{n}") for n in range(8)])
        self.assertEqual(CategorySuggestion.objects.count(), 5, results)
        self.assertEqual([code(r) for r in results if isinstance(r, Exception)], ["suggestion_limit"] * 3)

    def test_simultaneous_suggestions_for_the_last_place(self):
        for n in range(4):
            self.suggest(f"old{n}")
        results = self.run_threads(*[lambda n=n: self.suggest(f"new{n}") for n in range(3)])
        self.assertEqual(CategorySuggestion.objects.count(), 5, results)

    def test_the_same_name_sent_at_once_is_kept_once(self):
        results = self.run_threads(*[lambda n=n: self.suggest(n) for n in ("Soap", "soap", "SOAP", "Soap")])
        self.assertEqual(CategorySuggestion.objects.count(), 1, results)
        self.assertEqual([code(r) for r in results if isinstance(r, Exception)], ["already_suggested"] * 3)

    def test_opposite_answers_at_once_give_one_answer_and_one_audit_entry(self):
        row = self.suggest()
        results = self.run_threads(lambda: self.decide(row), lambda: self.decide(row, "rejected", "No", self.manager))
        self.assertEqual([code(r) for r in results if isinstance(r, Exception)], ["already_decided"], results)
        winner = CategorySuggestion.objects.get(pk=row.pk)
        entry = AuditLog.objects.get(object_type="categorysuggestion")
        self.assertEqual((entry.actor_id, entry.changes["status"][1]), (winner.decided_by_id, winner.status))

    def test_the_same_answer_sent_twice_at_once_is_recorded_once(self):
        row = self.suggest()
        results = self.run_threads(*[lambda: self.decide(row, "rejected", "No")] * 2)
        self.assertEqual([r.status for r in results], ["rejected"] * 2, results)
        self.assertEqual(AuditLog.objects.filter(object_type="categorysuggestion").count(), 1)


class LockTests(Case):
    """What is really locked, foreign keys included, and who waits for whom."""

    def test_a_suggestion_holds_only_the_suggesters_account(self):
        _, locks = self.hold(
            lambda: self.suggest(),
            lambda: {"artisan": held_on("accounts_user", self.artisan.pk), "admin": held_on("accounts_user", self.boss.pk)},
        )
        self.assertEqual(locks, {"artisan": "NO KEY UPDATE", "admin": None})

    def test_a_decision_holds_the_suggestion_and_only_shares_the_administrators_key(self):
        row = self.suggest()
        _, locks = self.hold(
            lambda: self.decide(row),
            lambda: {
                "suggestion": held_on("catalog_categorysuggestion", row.pk),
                "artisan": held_on("accounts_user", self.artisan.pk),
                "admin": held_on("accounts_user", self.boss.pk),
            },
        )
        self.assertEqual(locks, {"suggestion": "UPDATE", "artisan": None, "admin": "KEY SHARE"})

    def test_a_decision_does_not_wait_for_a_change_to_the_artisans_account(self):
        row = self.suggest()
        blocked, result = self.hold(
            lambda: User.objects.select_for_update().get(pk=self.artisan.pk), lambda: self.decide(row).status
        )
        self.assertEqual((blocked, result), (False, "approved"))

    def test_a_decision_waits_at_commit_for_a_full_lock_on_the_administrator(self):
        row = self.suggest()  # an email change takes this lock: the column is unique
        blocked, result = self.hold(
            lambda: User.objects.select_for_update().get(pk=self.boss.pk), lambda: self.decide(row).status
        )
        self.assertEqual((blocked, result), (True, "approved"))

    def test_a_second_answer_waits_for_the_first_and_is_then_refused(self):
        row = self.suggest()
        blocked, result = self.hold(lambda: self.decide(row), lambda: self.decide(row, "rejected", "No", self.manager))
        self.assertEqual((blocked, code(result)), (True, "already_decided"))

    def test_a_suggestion_during_a_decision_does_not_wait(self):
        row = self.suggest()
        blocked, result = self.hold(lambda: self.decide(row), lambda: self.suggest())
        self.assertEqual((blocked, code(result)), (False, "already_suggested"))  # never reaches the unique index
        wool = self.suggest("Wool")
        blocked, result = self.hold(lambda: self.decide(wool), lambda: self.suggest("Wax").name)
        self.assertEqual((blocked, result), (False, "Wax"))

    def test_an_account_stopped_while_the_suggestion_waits_is_refused(self):
        for changes in ({"status": "suspended"}, {"is_artisan": False}):
            artisan = account("artisan")
            blocked, result = self.hold(
                lambda: accounts.change_account(self.boss, artisan.pk, AuditLog.Action.ACCOUNT_UPDATED, changes),
                lambda: self.suggest(user=artisan),
            )
            self.assertEqual((blocked, code(result)), (True, "permission_denied"), changes)
        self.assertFalse(CategorySuggestion.objects.exists())


class ReversalTests(Case):
    def test_reversing_the_migration_is_refused_while_a_suggestion_exists(self):
        leaves = MigrationExecutor(connection).loader.graph.leaf_nodes()
        row = self.suggest()
        try:
            with self.assertRaisesMessage(DatabaseError, "cannot be reversed: category suggestions exist"):
                MigrationExecutor(connection).migrate([("catalog", "0002_products")])
            self.assertEqual(CategorySuggestion.objects.get().pk, row.pk)
            CategorySuggestion.objects.all().delete()  # a test database: with none left it may go
            MigrationExecutor(connection).migrate([("catalog", "0002_products")])
            self.assertNotIn("catalog_categorysuggestion", connection.introspection.table_names())
        finally:
            MigrationExecutor(connection).migrate(leaves)
        self.assertIn("catalog_categorysuggestion", connection.introspection.table_names())
