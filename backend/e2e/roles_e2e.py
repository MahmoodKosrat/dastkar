"""What each database role of deploy/roles.sql can and cannot do, against the rehearsal's disposable database. Run inside the
rehearsal's `cli` container (deploy/rehearse.sh test), which holds the server's own password; the others come in as
OWNER_PW, BACKUP_PW, PUSH_PW and MAIL_PW. Every attempt that could change something runs in a transaction that is always rolled back."""

import os
import sys

import psycopg

HOST, DB = os.environ["POSTGRES_HOST"], os.environ["POSTGRES_DB"]
assert DB.startswith("dastkar_demo_"), "REFUSED: not a disposable database"
PASSWORDS = {"dastkar_app": os.environ["DJANGO_DB_PASSWORD"], "dastkar_owner": os.environ["OWNER_PW"], "dastkar_backup": os.environ["BACKUP_PW"], "dastkar_push": os.environ["PUSH_PW"], "dastkar_mail": os.environ["MAIL_PW"]}
results = []


def check(name, got, expected=True):
    results.append(got == expected)
    print(f"{'PASS' if got == expected else 'FAIL'}  {name}: {got!r}" + ("" if got == expected else f" (expected {expected!r})"))


def connect(role):
    return psycopg.connect(host=HOST, dbname=DB, user=role, password=PASSWORDS[role], connect_timeout=5)


def attempt(role, sql, autocommit=False):
    """The error's SQLSTATE, or None when the statement was accepted. Nothing is ever kept (unless it must run outside a
    transaction, which is only ever tried to show it is refused)."""
    with connect(role) as conn:
        conn.autocommit = autocommit
        try:
            conn.execute(sql)
            return None
        except psycopg.Error as error:
            return error.sqlstate
        finally:
            conn.rollback()


def probe(role, sql):
    """(SQLSTATE or None, rows changed). Nothing is kept."""
    with connect(role) as conn:
        try:
            return None, conn.execute(sql).rowcount
        except psycopg.Error as error:
            return error.sqlstate, 0
        finally:
            conn.rollback()


def scalar(role, sql, *params):
    with connect(role) as conn:
        return conn.execute(sql, params).fetchone()[0]


app = "dastkar_app"
print("-- the server's role is not a superuser and holds nothing but row rights")
check("app role flags", scalar(app, "select rolsuper or rolcreaterole or rolcreatedb or rolreplication or rolbypassrls from pg_roles where rolname = current_user"), False)
check("owner is not a superuser either", scalar(app, "select rolsuper from pg_roles where rolname = 'dastkar_owner'"), False)
check("every object is the owner's", scalar(app, """select count(*) from (
    select tableowner o from pg_tables where schemaname = 'public' union all
    select sequenceowner from pg_sequences where schemaname = 'public' union all
    select pg_get_userbyid(proowner) from pg_proc where pronamespace = 'public'::regnamespace and prokind = 'f') x
    where o <> 'dastkar_owner'"""), 0)
check("the database is the owner's", scalar(app, "select pg_get_userbyid(datdba) from pg_database where datname = current_database()"), "dastkar_owner")

print("-- signed in as the migration owner, as a restore is: no way up")
superuser = scalar(app, "select rolname from pg_roles where rolsuper order by oid limit 1")
with connect("dastkar_owner") as conn:
    conn.execute("RESET SESSION AUTHORIZATION")
    conn.execute("RESET ROLE")
    check("resetting the session and the role leaves the owner, not a superuser",
          conn.execute("select session_user::text, current_user::text, current_setting('is_superuser')").fetchone(), ("dastkar_owner", "dastkar_owner", "off"))
    conn.rollback()
for name, sql in [
    ("take the superuser's role", f'SET ROLE "{superuser}"'),
    ("sign in again as the superuser", f'SET SESSION AUTHORIZATION "{superuser}"'),
    ("promote itself", "ALTER ROLE dastkar_owner SUPERUSER"),
    ("create a role", "CREATE ROLE rehearsal_r"),
    ("run a program", "COPY (SELECT 1) TO PROGRAM 'id'"),
    ("read a server file", "SELECT pg_read_file('/etc/passwd')"),
    ("read the database roles' own password hashes", "SELECT rolpassword FROM pg_authid"),
    ("load native code", "CREATE FUNCTION public.rehearsal_f() RETURNS void LANGUAGE c AS 'plpgsql', 'x'"),
    ("create an extension that reaches outside", "CREATE EXTENSION dblink"),
    ("make an event trigger", "CREATE FUNCTION public.rehearsal_e() RETURNS event_trigger LANGUAGE plpgsql AS 'begin end';"
                              "CREATE EVENT TRIGGER rehearsal_t ON ddl_command_start EXECUTE FUNCTION public.rehearsal_e()"),
]:
    check(f"owner: {name}", attempt("dastkar_owner", sql), "42501")

print("-- refused to the server's role")
DENIED = [
    ("change the audit history", "UPDATE accounts_auditlog SET action = action"),
    ("delete the audit history", "DELETE FROM accounts_auditlog"),
    ("truncate the audit history", "TRUNCATE accounts_auditlog"),
    ("truncate accounts", "TRUNCATE accounts_user CASCADE"),
    ("delete the migration record", "DELETE FROM django_migrations"),
    ("add to the migration record", "INSERT INTO django_migrations (app, name, applied) VALUES ('x', 'y', now())"),
    ("change permissions", "UPDATE auth_permission SET name = name"),
    ("delete content types", "DELETE FROM django_content_type"),
    ("create a table", "CREATE TABLE rehearsal_x (a int)"),
    ("create a temporary table", "CREATE TEMP TABLE rehearsal_x (a int)"),
    ("drop a table", "DROP TABLE accounts_user CASCADE"),
    ("add a column", "ALTER TABLE accounts_user ADD COLUMN rehearsal_x int"),
    ("create an index", "CREATE INDEX rehearsal_i ON accounts_user (email)"),
    ("disable every trigger", "ALTER TABLE accounts_user DISABLE TRIGGER ALL"),
    ("create a trigger", "CREATE TRIGGER rehearsal_t BEFORE INSERT ON accounts_user FOR EACH ROW EXECUTE FUNCTION accounts_auth_version()"),
    ("switch triggers off for the session", "SET session_replication_role = replica"),
    ("become the owner", "SET ROLE dastkar_owner"),
    ("create a role", "CREATE ROLE rehearsal_r"),
    ("become a superuser", "ALTER ROLE dastkar_app SUPERUSER"),
    ("read a server file", "SELECT pg_read_file('/etc/passwd')"),
    ("list a server folder", "SELECT pg_ls_dir('/')"),
    ("run a program", "COPY (SELECT 1) TO PROGRAM 'id'"),
    ("write a server file", "COPY (SELECT 1) TO '/tmp/rehearsal.txt'"),
    ("read the database roles' own password hashes (PostgreSQL logins, not Django accounts)", "SELECT rolpassword FROM pg_authid"),
    ("change a server setting", "ALTER SYSTEM SET log_statement = 'all'"),
    ("create an extension", "CREATE EXTENSION pgcrypto"),
]
for name, sql in DENIED:
    check(name, attempt(app, sql, autocommit=sql.startswith("ALTER SYSTEM")), "42501")

with connect(app) as conn:
    triggers = conn.execute("""select c.relname, g.tgname, g.tgenabled from pg_trigger g join pg_class c on c.oid = g.tgrelid
        where not g.tgisinternal order by 1, 2""").fetchall()
    functions = [r[0] for r in conn.execute("""select p.oid::regprocedure::text from pg_proc p where p.pronamespace = 'public'::regnamespace
        and p.prokind = 'f' order by 1""")]
check("the database has triggers", len(triggers) >= 38, True)
refused = [(t, n) for t, n, _ in triggers if attempt(app, f'ALTER TABLE "{t}" DISABLE TRIGGER "{n}"') != "42501"
           or attempt(app, f'DROP TRIGGER "{n}" ON "{t}"') != "42501"]
check(f"no one of {len(triggers)} triggers can be disabled or dropped by the server's role", refused, [])
check("every trigger is enabled for ordinary sessions", [(t, n) for t, n, s in triggers if s != "O"], [])
kept = [f for f in functions if attempt(app, f"DROP FUNCTION {f} CASCADE") != "42501"]
check(f"no one of {len(functions)} functions can be dropped by the server's role", kept, [])
check("the new migrations' triggers are there", {"accounts_blank_outstanding_token", "delivery_cash_check", "delivery_failure_frozen"} <= {n for _, n, _ in triggers}, True)

print("-- the rights, table by table")
tables = [r[0] for r in connect(app).execute("select tablename from pg_tables where schemaname = 'public' order by 1")]
READ_ONLY = {"django_migrations", "django_content_type", "auth_permission"}
for role, expect in (
    (app, lambda t: {"SELECT": True, "INSERT": t not in READ_ONLY, "UPDATE": t not in READ_ONLY | {"accounts_auditlog"},
                     "DELETE": t not in READ_ONLY | {"accounts_auditlog"}, "TRUNCATE": False, "REFERENCES": False, "TRIGGER": False}),
    ("dastkar_backup", lambda t: {"SELECT": True, "INSERT": False, "UPDATE": False, "DELETE": False, "TRUNCATE": False, "TRIGGER": False}),
):
    wrong = []
    with connect(role) as conn:
        for table in tables:
            for privilege, wanted in expect(table).items():
                if conn.execute("select has_table_privilege(current_user, %s, %s)", (f"public.{table}", privilege)).fetchone()[0] != wanted:
                    wrong.append((table, privilege))
    check(f"{role}: {len(tables)} tables have exactly the intended rights", wrong, [])
check("the server's role can use every sequence", scalar(app, "select bool_and(has_sequence_privilege(current_user, schemaname || '.' || sequencename, 'USAGE')) from pg_sequences where schemaname = 'public'"), True)
# The accounts' Django password hashes are ordinary data: signing in and changing a password need them, so the server's
# role reads and writes them (their protection is the hashing); the backup role reads them (the dump holds them).
check("the server's role reads and changes accounts' Django password hashes (it must)",
      scalar(app, "select has_column_privilege(current_user, 'public.accounts_user', 'password', 'SELECT') and has_column_privilege(current_user, 'public.accounts_user', 'password', 'UPDATE')"), True)
check("the backup role reads them and cannot change them",
      (scalar("dastkar_backup", "select has_column_privilege(current_user, 'public.accounts_user', 'password', 'SELECT')"), scalar("dastkar_backup", "select has_column_privilege(current_user, 'public.accounts_user', 'password', 'UPDATE')")), (True, False))
check("the new rate-limit table is writable by the server", scalar(app, "select has_table_privilege(current_user, 'public.dastkar_throttlebucket', 'INSERT, UPDATE, DELETE')"), True)

print("-- the backup role reads and cannot write")
for name, sql in [("write a row", "DELETE FROM accounts_user"), ("write a throttle row", "INSERT INTO dastkar_throttlebucket (key, hits, expires) VALUES ('x', '[]', 0)"),
                  ("create a table", "CREATE TABLE rehearsal_x (a int)")]:
    check(f"backup role: {name}", attempt("dastkar_backup", sql) in ("42501", "25006"), True)
check("backup role reads the audit history", scalar("dastkar_backup", "select count(*) >= 0 from accounts_auditlog"), True)

print("-- the database's own rules hold for the server's role (rows from the running rehearsal)")
others = scalar(app, "select count(*) from accounts_user where not is_superuser")
admins = scalar(app, "select count(*) from accounts_user where is_superuser")
check("exactly one Super Admin", admins, 1)
for name, sql in [
    ("delete the Super Admin", "DELETE FROM accounts_user WHERE is_superuser"),
    ("deactivate the Super Admin", "UPDATE accounts_user SET is_active = false WHERE is_superuser"),
    ("make a second Super Admin", "UPDATE accounts_user SET is_staff = true, is_superuser = true WHERE NOT is_superuser"),
]:
    state, changed = probe(app, sql)
    check(f"{name} (SQLSTATE {state}, {changed} rows; {others} other accounts)", state is not None or changed == 0, True)
with connect(app) as conn:  # an account's authentication version never goes down
    row = conn.execute("select id, auth_version from accounts_user order by id limit 1").fetchone()
    conn.execute("update accounts_user set auth_version = auth_version - 5 where id = %s", (row[0],))
    check("the authentication version cannot be lowered", conn.execute("select auth_version from accounts_user where id = %s", (row[0],)).fetchone()[0] >= row[1], True)
    conn.rollback()
with connect(app) as conn:
    conn.execute("insert into accounts_auditlog (actor_id, target_id, object_type, object_id, action, changes, created_at) "
                 "select id, id, '', null, 'account_updated', '{}', now() from accounts_user where is_superuser")  # the app may add to it
    check("the server may add an audit entry", True)
    conn.rollback()

print("-- the push worker's role: reads what a push is decided from, writes the push tables only")
push = "dastkar_push"
check("push role flags", scalar(push, "select rolsuper or rolcreaterole or rolcreatedb or rolreplication or rolbypassrls from pg_roles where rolname = current_user"), False)
for name, sql in [
    ("read a password", "SELECT password FROM accounts_user"), ("read an email address", "SELECT email FROM accounts_user"),
    ("read a telephone number", "SELECT phone_number FROM accounts_user"), ("read a name", "SELECT full_name FROM accounts_user"),
    ("read the audit history", "SELECT 1 FROM accounts_auditlog"), ("read messages", "SELECT 1 FROM messaging_message"),
    ("read a conversation's last message", "SELECT last_preview FROM messaging_conversation"),
    ("read a shop's telephone number", "SELECT public_phone FROM artisans_businessprofile"),
    ("read a notice's words", "SELECT message FROM artisans_notification"),
    ("change an account", "UPDATE accounts_user SET is_active = is_active"), ("remove a notice", "DELETE FROM artisans_notification"),
    ("change an order", "UPDATE orders_order SET status = status"), ("create a table", "CREATE TABLE public.rehearsal_p (x int)"),
    ("read a session's public name", "SELECT ref FROM accounts_usersession"), ("read a session's platform", "SELECT platform FROM accounts_usersession"),
    ("read when a session was used", "SELECT signed_in_at, last_used_at FROM accounts_usersession"),
    ("end a session", "DELETE FROM accounts_usersession"), ("change a session", "UPDATE accounts_usersession SET expires_at = expires_at"),
]:
    check(f"push: {name}", attempt(push, sql), "42501")
for name, sql in [
    ("the account columns a push is decided from", "SELECT id, is_active, is_staff, is_superuser, is_artisan, is_driver, auth_version, preferred_language FROM accounts_user"),
    ("claim and record its own work", "SELECT id FROM push_delivery FOR UPDATE SKIP LOCKED; DELETE FROM push_outbox"),
    ("whether a phone's session still works", "SELECT sid, user_id, auth_version, expires_at FROM accounts_usersession"),
]:
    check(f"push: {name}", attempt(push, sql), None)

print("-- the mail worker's role: reads what decides an email, locks an account, writes the email tables only")
mail = "dastkar_mail"
check("mail role flags", scalar(mail, "select rolsuper or rolcreaterole or rolcreatedb or rolreplication or rolbypassrls from pg_roles where rolname = current_user"), False)
for name, sql in [
    ("read a password", "SELECT password FROM accounts_user"), ("read a telephone number", "SELECT phone_number FROM accounts_user"),
    ("read a name", "SELECT full_name FROM accounts_user"), ("read the audit history", "SELECT 1 FROM accounts_auditlog"),
    ("read recoveries", "SELECT 1 FROM accounts_accountrecovery"), ("read sessions", "SELECT 1 FROM token_blacklist_outstandingtoken"),
    ("change an address", "UPDATE accounts_user SET email = email"), ("change a password", "UPDATE accounts_user SET password = password"),
    ("mark an address verified", "UPDATE accounts_user SET email_verified_at = now()"),
    ("activate an account", "UPDATE accounts_user SET email_claim = ''"), ("make a queued email of its own", "INSERT INTO accounts_emailrequest (kind) VALUES ('password')"),
    ("delete a queued email", "DELETE FROM accounts_emailrequest"), ("create a table", "CREATE TABLE public.rehearsal_m (x int)"),
    ("read a phone's registration", "SELECT 1 FROM push_device"), ("read a session", "SELECT sid FROM accounts_usersession"),
]:
    check(f"mail: {name}", attempt(mail, sql), "42501")
for name, sql in [
    ("the account columns an email is decided from, locked", "SELECT id, email, is_active, is_staff, is_superuser, email_verified_at, email_claim, recovery_version, recovery_changed_at, preferred_language FROM accounts_user FOR NO KEY UPDATE"),
    ("claim and record its own work", "SELECT id FROM accounts_emailrequest FOR UPDATE SKIP LOCKED; UPDATE accounts_emailrequest SET due_at = due_at"),
    ("count the day's budget", "INSERT INTO accounts_emailbudget (day, key, used) VALUES (current_date, 'rehearsal', 1)"),
]:
    check(f"mail: {name}", attempt(mail, sql), None)
with connect(mail) as conn:  # the one column it may write can only be raised: at worst it ends emailed codes
    row = conn.execute("select id, recovery_version from accounts_user order by id limit 1").fetchone()
    conn.execute("update accounts_user set recovery_version = 0 where id = %s", (row[0],))
    check("mail: the recovery version cannot be lowered", conn.execute("select recovery_version from accounts_user where id = %s", (row[0],)).fetchone()[0] >= row[1], True)
    conn.rollback()

print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
sys.exit(0 if all(results) else 1)
