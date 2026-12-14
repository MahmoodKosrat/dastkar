"""The account's authentication version, carried by every session token (`accounts/tokens.py`).

The database raises it whenever an account stops being active, on any path, and never lets it go down, so
reactivating cannot revive a session. The column must never be unique or indexed for a foreign key: updating it
would then lock the row fully (see `services.change_account`).

After applying it everyone signs in again: earlier tokens carry no version. Reversing is refused once any version
has been raised, because the earlier code would accept those tokens again.
"""

from django.db import migrations, models

CREATE = """
CREATE FUNCTION accounts_auth_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.auth_version := GREATEST(OLD.auth_version, NEW.auth_version)
        + CASE WHEN OLD.is_active AND NOT NEW.is_active THEN 1 ELSE 0 END;
    RETURN NEW;
END $$;
CREATE TRIGGER accounts_auth_version BEFORE UPDATE ON accounts_user
    FOR EACH ROW EXECUTE FUNCTION accounts_auth_version();
"""

DROP = """
DROP TRIGGER accounts_auth_version ON accounts_user;
DROP FUNCTION accounts_auth_version();
"""

REFUSE_REVERSAL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM accounts_user WHERE auth_version > 0) THEN
        RAISE EXCEPTION 'accounts 0013 cannot be reversed: ended sessions would work again';
    END IF;
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [("accounts", "0012_delivery_resolution_audit_actions")]

    operations = [
        migrations.AddField(
            model_name="user",
            name="auth_version",
            field=models.PositiveIntegerField(db_default=0, default=0, editable=False),
        ),
        migrations.RunSQL(CREATE, DROP),
        migrations.RunSQL(migrations.RunSQL.noop, REFUSE_REVERSAL),  # last, so it is the first thing reversed
    ]
