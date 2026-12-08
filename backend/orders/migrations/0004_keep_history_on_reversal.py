"""Makes `migrate orders 0002` safe. Reversing 0003 drops the payment columns of the events and
the abandoned keys, and cannot make `actor` required again while expiry events (no actor) exist.
Unapplying this migration first copies all of that into side tables and removes the actorless
events; applying it again puts everything back and drops the side tables. Applying it to a
database that was never reversed does nothing."""

from django.db import migrations

RESTORE = """
DO $$
BEGIN
    IF to_regclass('orders_kept_event') IS NOT NULL THEN
        -- Delete and insert: events refuse updates.
        DELETE FROM orders_orderevent WHERE id IN (SELECT id FROM orders_kept_event);
        INSERT INTO orders_orderevent (id, order_id, actor_id, from_status, to_status, reason, from_payment, to_payment, created_at)
            OVERRIDING SYSTEM VALUE
            SELECT id, order_id, actor_id, from_status, to_status, reason, from_payment, to_payment, created_at FROM orders_kept_event;
        DROP TABLE orders_kept_event;
    END IF;
    IF to_regclass('orders_kept_abandoned') IS NOT NULL THEN
        INSERT INTO orders_abandonedcheckout (id, user_id, key, created_at) OVERRIDING SYSTEM VALUE
            SELECT id, user_id, key, created_at FROM orders_kept_abandoned;
        PERFORM setval(pg_get_serial_sequence('orders_abandonedcheckout', 'id'), max(id)) FROM orders_abandonedcheckout;
        DROP TABLE orders_kept_abandoned;
    END IF;
END $$;
"""

SET_ASIDE = """
CREATE TABLE orders_kept_event AS
    SELECT * FROM orders_orderevent WHERE actor_id IS NULL OR from_payment <> '' OR to_payment <> '';
CREATE TABLE orders_kept_abandoned AS SELECT * FROM orders_abandonedcheckout;
DELETE FROM orders_orderevent WHERE actor_id IS NULL;
"""


class Migration(migrations.Migration):

    dependencies = [("orders", "0003_payments_and_expiry")]

    operations = [migrations.RunSQL(RESTORE, SET_ASIDE)]
