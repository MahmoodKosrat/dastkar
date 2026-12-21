"""No refresh token is kept in the database: a trigger empties the library's `token` column on every write, and the
rows already there are emptied once (that text cannot be brought back; the reverse only removes the trigger).
Revocation uses `jti`, so sessions and sign-outs are unaffected."""

from django.db import migrations

FORWARD = """
CREATE FUNCTION accounts_blank_outstanding_token() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.token := '';
    RETURN NEW;
END $$;
CREATE TRIGGER accounts_blank_outstanding_token BEFORE INSERT OR UPDATE ON token_blacklist_outstandingtoken
    FOR EACH ROW EXECUTE FUNCTION accounts_blank_outstanding_token();
UPDATE token_blacklist_outstandingtoken SET token = '' WHERE token <> '';
"""

REVERSE = """
DROP TRIGGER accounts_blank_outstanding_token ON token_blacklist_outstandingtoken;
DROP FUNCTION accounts_blank_outstanding_token();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0014_moderation_audit_actions"),
        ("token_blacklist", "0013_alter_blacklistedtoken_options_and_more"),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
