"""Migration 0006 keeps every seller as an artisan, with their grant and history."""

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("accounts", "0005_protect_super_admin")]
AFTER = [("accounts", "0006_seller_to_artisan")]
HISTORY = {"is_seller": [None, True], "permissions": [[], ["manage_sellers"]]}


class ArtisanMigrationTests(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.migrate(targets)
        return MigrationExecutor(connection).loader.project_state(targets).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_sellers_become_artisans_and_nothing_else_changes(self):
        old = self.migrate(BEFORE)
        User = old.get_model("accounts", "User")
        user = User.objects.create(
            email="s@example.com",
            full_name="Old Seller",
            phone_number="+9647501234567",
            is_seller=True,
        )
        permission = old.get_model("auth", "Permission").objects.get(
            content_type__app_label="accounts", codename="manage_sellers"
        )
        user.user_permissions.add(permission)
        entry = old.get_model("accounts", "AuditLog").objects.create(
            target=user, action="account_updated", changes=HISTORY
        )

        new = self.migrate(AFTER)

        user = new.get_model("accounts", "User").objects.get(pk=user.pk)
        self.assertTrue(user.is_artisan)
        # The same permission row, renamed: the grant still points at it.
        self.assertEqual(
            [(p.pk, p.codename) for p in user.user_permissions.all()],
            [(permission.pk, "manage_artisans")],
        )
        Permission = new.get_model("auth", "Permission")
        names = Permission.objects.filter(
            content_type__app_label="accounts", codename__in=["manage_sellers", "manage_artisans"]
        ).values_list("codename", flat=True)
        self.assertEqual(list(names), ["manage_artisans"])  # renamed, not duplicated
        # Audit history is kept exactly as it was written.
        audit = new.get_model("accounts", "AuditLog").objects.get(pk=entry.pk)
        self.assertEqual(audit.changes, HISTORY)
        with self.assertRaises(IntegrityError), transaction.atomic():
            new.get_model("accounts", "User").objects.filter(pk=user.pk).update(
                is_staff=True
            )

        old = self.migrate(BEFORE)  # and it can be undone
        self.assertTrue(old.get_model("accounts", "User").objects.get(pk=user.pk).is_seller)
        self.assertEqual(
            old.get_model("auth", "Permission").objects.get(pk=permission.pk).codename,
            "manage_sellers",
        )
