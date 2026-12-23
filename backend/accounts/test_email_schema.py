"""Phase A.4a: what the database itself guarantees about email trust and recovery (migration 0016)."""

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from .models import AccountRecovery, User
from .test_rbac import account


def fresh(user):
    return User.objects.get(pk=user.pk)


def change(user, **fields):
    User.objects.filter(pk=user.pk).update(**fields)
    return fresh(user)


class TriggerTests(TestCase):
    def setUp(self):
        self.user = change(account("customer"), email_verified_at=timezone.now())

    def test_a_new_address_is_unverified_even_when_changed_in_a_server_shell(self):
        with connection.cursor() as cursor:
            cursor.execute("UPDATE accounts_user SET email = %s WHERE id = %s", ["other@example.com", self.user.pk])
        self.assertIsNone(fresh(self.user).email_verified_at)

    def test_going_back_to_an_old_address_does_not_bring_its_verification_back(self):
        original = self.user.email
        change(self.user, email="other@example.com")
        self.assertIsNone(change(self.user, email=original).email_verified_at)

    def test_every_change_that_must_end_a_code_raises_the_recovery_version(self):
        before = self.user
        for fields in (
            {"email": "new@example.com"}, {"password": "!unusable"}, {"auth_version": 7},
            {"is_active": False}, {"is_active": True}, {"is_staff": True},
        ):  # fmt: skip
            with self.subTest(fields=fields):
                after = change(before, **fields)
                self.assertGreater(after.recovery_version, before.recovery_version)
                self.assertIsNotNone(after.recovery_changed_at)
                before = after

    def test_other_changes_leave_it_alone(self):
        before = self.user
        after = change(before, full_name="Renamed", preferred_language="ar", last_login=timezone.now())
        self.assertEqual((after.recovery_version, after.recovery_changed_at), (before.recovery_version, before.recovery_changed_at))
        self.assertIsNotNone(after.email_verified_at)

    def test_it_is_never_lowered(self):
        raised = change(self.user, password="!unusable")
        self.assertEqual(change(raised, recovery_version=0).recovery_version, raised.recovery_version)


class ConstraintTests(TestCase):
    def refused(self, user, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            change(user, **fields)

    def test_an_account_waiting_for_activation_has_no_password(self):
        user = account("customer")
        for claim in ("invited", "recovered"):
            self.refused(user, email_claim=claim)
        self.assertEqual(change(user, email_claim="invited", password="!unusable").email_claim, "invited")

    def test_staff_are_never_waiting_for_activation(self):
        user = change(account("customer"), email_claim="invited", password="!unusable")
        self.refused(user, is_staff=True)

    def test_only_an_account_whose_holder_proved_it_can_be_verified(self):
        user = account("customer")
        change(user, email_claim="unchecked")
        self.refused(user, email_verified_at=timezone.now())

    def test_a_recovery_keeps_only_the_kinds_of_evidence_and_one_is_open_at_a_time(self):
        user = account("customer")
        fields = {"user": user, "new_email": "n@example.com", "recovery_version": 0, "ready_at": timezone.now()}
        for evidence in ("phone-call", "photo-id", "photo-id,passport 1234567", "photo-id,order-facts,note"):
            with self.subTest(evidence=evidence), self.assertRaises(IntegrityError), transaction.atomic():
                AccountRecovery.objects.create(evidence=evidence, **fields)
        AccountRecovery.objects.create(evidence="photo-id,phone-call,order-facts", **fields)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccountRecovery.objects.create(evidence="photo-id,order-facts", **fields)


class MigrationTests(TransactionTestCase):
    BEFORE = [("accounts", "0015_blank_outstanding_tokens")]
    AFTER = [("accounts", "0016_email_recovery")]

    def migrate(self, targets):
        MigrationExecutor(connection).migrate(targets)
        return MigrationExecutor(connection).loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_accounts_made_by_staff_are_flagged_and_it_reverses_and_reapplies(self):
        old = self.migrate(self.BEFORE)
        User, AuditLog = old.get_model("accounts", "User"), old.get_model("accounts", "AuditLog")
        made, admin, demoted, signed_up = [
            User.objects.create(email=f"m{n}@example.com", full_name="A", phone_number=f"+96475012345{n:02d}", password="!x")
            for n in range(4)
        ]
        for target, action in ((made, "account_created"), (admin, "admin_created"), (demoted, "admin_created"),
                               (signed_up, "account_updated")):  # fmt: skip
            AuditLog.objects.create(target=target, action=action, changes={})

        new = self.migrate(self.AFTER)

        claims = dict(new.get_model("accounts", "User").objects.values_list("pk", "email_claim"))
        self.assertEqual(claims, {made.pk: "unchecked", admin.pk: "unchecked", demoted.pk: "unchecked", signed_up.pk: ""})
        self.assertFalse(new.get_model("accounts", "User").objects.exclude(email_verified_at=None).exists())
        self.migrate(self.BEFORE)
        self.migrate(self.AFTER)

    def test_it_does_not_reverse_while_an_account_waits_for_activation(self):
        new = self.migrate(self.AFTER)
        User = new.get_model("accounts", "User")
        User.objects.create(email="p@example.com", full_name="A", phone_number="+9647501234599", password="!x", email_claim="invited")
        with self.assertRaisesMessage(RuntimeError, "activation"):
            self.migrate(self.BEFORE)
        self.assertTrue(User.objects.filter(email_claim="invited").exists())
        User.objects.all().delete()
