from django.db import migrations, models

OLD_PERMISSION = ("manage_sellers", "Can approve and remove sellers")
NEW_PERMISSION = ("manage_artisans", "Can approve and remove artisans")


def _rename_permission(apps, old, new):
    # Renames the row in place, so every account's grant keeps pointing at it. Without
    # this, post_migrate would add a second permission and orphan the first.
    # Does nothing on a new database, where the row does not exist yet.
    Permission = apps.get_model("auth", "Permission")
    Permission.objects.filter(
        content_type__app_label="accounts", codename=old[0]
    ).update(codename=new[0], name=new[1])


def seller_to_artisan(apps, schema_editor):
    _rename_permission(apps, OLD_PERMISSION, NEW_PERMISSION)


def artisan_to_seller(apps, schema_editor):
    _rename_permission(apps, NEW_PERMISSION, OLD_PERMISSION)


class Migration(migrations.Migration):
    # AuditLog.changes is deliberately not touched: old entries keep the field name
    # `is_seller` and the permission `manage_sellers` they were written with.
    dependencies = [
        ("accounts", "0005_protect_super_admin"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        # The check constraint names the column, so it is replaced around the rename.
        migrations.RemoveConstraint(model_name="user", name="user_staff_is_not_seller"),
        migrations.RenameField(
            model_name="user", old_name="is_seller", new_name="is_artisan"
        ),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.CheckConstraint(
                condition=models.Q(("is_staff", False), ("is_artisan", False), _connector="OR"),
                name="user_staff_is_not_artisan",
                violation_error_message="Staff accounts cannot be artisans.",
            ),
        ),
        migrations.AlterModelOptions(
            name="user",
            options={
                "permissions": [
                    ("manage_users", "Can create, edit, suspend and delete ordinary accounts"),
                    NEW_PERMISSION,
                    ("manage_drivers", "Can assign and remove drivers"),
                ]
            },
        ),
        migrations.RunPython(seller_to_artisan, artisan_to_seller),
    ]
