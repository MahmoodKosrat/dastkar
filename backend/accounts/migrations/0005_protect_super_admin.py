from django.db import migrations

# One Super Admin may exist (a unique constraint), it is always active (a check
# constraint), and these triggers stop it being deleted or demoted, even by SQL.
CREATE = """
CREATE FUNCTION accounts_protect_super_admin() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'The Super Admin account cannot be deleted or demoted'
        USING ERRCODE = 'integrity_constraint_violation';
END
$$ LANGUAGE plpgsql;

CREATE TRIGGER accounts_super_admin_no_delete
    BEFORE DELETE ON accounts_user
    FOR EACH ROW WHEN (OLD.is_superuser)
    EXECUTE FUNCTION accounts_protect_super_admin();

CREATE TRIGGER accounts_super_admin_no_demotion
    BEFORE UPDATE ON accounts_user
    FOR EACH ROW WHEN (OLD.is_superuser AND NOT NEW.is_superuser)
    EXECUTE FUNCTION accounts_protect_super_admin();
"""

DROP = """
DROP TRIGGER accounts_super_admin_no_delete ON accounts_user;
DROP TRIGGER accounts_super_admin_no_demotion ON accounts_user;
DROP FUNCTION accounts_protect_super_admin();
"""


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_status_and_single_super_admin")]

    # No parameters, so the % signs and $$ body reach PostgreSQL unchanged.
    operations = [migrations.RunSQL(CREATE, DROP)]
