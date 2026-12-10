"""The order made from a quotation (Phase 9.5).

`Quote.order` is a one-to-one link (so one quotation makes at most one order), set exactly when the
quotation is accepted (`custom_quote_accepted_has_order`), at most one accepted quotation per request
(`custom_quote_one_accepted`). An accepted quotation is closed, so the 0001 guard keeps the link from
ever changing. Checked when the transaction commits:
- an accepted quotation's request is `ordered`, its order is the request's Customer's with the request's
  shop, and that order has exactly one line: the custom line copying this quotation (price, quantity,
  days, terms) and nothing else;
- a request is `ordered` exactly while one of its quotations is accepted;
- a custom order line exists only on the order of an accepted quotation, and no line is ever added to
  such an order.

Reversible without losing a link: unapplying this migration copies the links into
`customorders_kept_quote_order`; applying it again writes them back (the 0001 guard, which refuses any
change to a closed quotation, is switched off for that one statement only) and drops that table.
"""

import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q

RESTORE = """
DO $$
BEGIN
    IF to_regclass('customorders_kept_quote_order') IS NOT NULL THEN
        SET CONSTRAINTS ALL IMMEDIATE;  -- no pending trigger event may remain when the guard is switched back on
        ALTER TABLE customorders_quote DISABLE TRIGGER custom_quote_guard;
        UPDATE customorders_quote q SET order_id = k.order_id FROM customorders_kept_quote_order k WHERE q.id = k.quote_id;
        ALTER TABLE customorders_quote ENABLE TRIGGER custom_quote_guard;
        DROP TABLE customorders_kept_quote_order;
    END IF;
END $$;
"""

SET_ASIDE = """
CREATE TABLE customorders_kept_quote_order AS SELECT id AS quote_id, order_id FROM customorders_quote WHERE order_id IS NOT NULL;
"""

LINK = """
CREATE FUNCTION custom_agreement_check(quote_id bigint) RETURNS void LANGUAGE plpgsql AS $$
-- Judged on the rows as they are when the transaction ends.
DECLARE q customorders_quote%ROWTYPE; r customorders_customrequest%ROWTYPE; o orders_order%ROWTYPE; lines integer; agreed integer;
BEGIN
    SELECT * INTO q FROM customorders_quote WHERE id = quote_id;
    IF q.status <> 'accepted' THEN
        RETURN;
    END IF;
    SELECT * INTO r FROM customorders_customrequest WHERE id = q.request_id;
    SELECT * INTO o FROM orders_order WHERE id = q.order_id;
    IF r.status <> 'ordered' OR o.customer_id <> r.customer_id OR o.shop_id <> r.shop_id
            OR o.subtotal_iqd <> q.unit_price_iqd::bigint * q.quantity THEN
        RAISE EXCEPTION 'an accepted quotation belongs to an order of its own request' USING ERRCODE = 'check_violation';
    END IF;
    SELECT count(*), count(*) FILTER (WHERE production_mode = 'custom' AND unit_price_iqd = q.unit_price_iqd
            AND quantity = q.quantity AND (custom->>'quote')::bigint = q.id AND (custom->>'request')::bigint = q.request_id
            AND (custom->>'completion_days')::integer = q.completion_days AND custom->>'terms' = q.terms)
        INTO lines, agreed FROM orders_orderitem WHERE order_id = q.order_id;
    IF lines <> 1 OR agreed <> 1 THEN
        RAISE EXCEPTION 'the order of a quotation has exactly its one agreed line' USING ERRCODE = 'check_violation';
    END IF;
END $$;

CREATE FUNCTION custom_quote_order_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM custom_agreement_check(NEW.id);
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER custom_quote_order_check AFTER INSERT OR UPDATE ON customorders_quote
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION custom_quote_order_check();

CREATE FUNCTION custom_request_order_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE now_status text; accepted boolean;
BEGIN
    SELECT status INTO now_status FROM customorders_customrequest WHERE id = NEW.id;
    SELECT EXISTS (SELECT 1 FROM customorders_quote WHERE request_id = NEW.id AND status = 'accepted') INTO accepted;
    IF (now_status = 'ordered') <> accepted THEN
        RAISE EXCEPTION 'a request is ordered exactly while a quotation is accepted' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER custom_request_order_check AFTER UPDATE ON customorders_customrequest
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION custom_request_order_check();

CREATE FUNCTION custom_item_origin_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE made_by bigint;
BEGIN
    SELECT id INTO made_by FROM customorders_quote WHERE order_id = NEW.order_id AND status = 'accepted';
    IF made_by IS NULL THEN
        IF NEW.production_mode = 'custom' THEN
            RAISE EXCEPTION 'a custom order line comes only from an accepted quotation' USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        PERFORM custom_agreement_check(made_by);  -- no second line on an order made from a quotation
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER custom_item_origin_check AFTER INSERT ON orders_orderitem
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION custom_item_origin_check();
"""

UNLINK = """
DROP TRIGGER custom_item_origin_check ON orders_orderitem;
DROP FUNCTION custom_item_origin_check();
DROP TRIGGER custom_request_order_check ON customorders_customrequest;
DROP FUNCTION custom_request_order_check();
DROP TRIGGER custom_quote_order_check ON customorders_quote;
DROP FUNCTION custom_quote_order_check();
DROP FUNCTION custom_agreement_check(bigint);
"""


class Migration(migrations.Migration):

    dependencies = [("customorders", "0001_custom_requests"), ("orders", "0005_custom_items")]

    operations = [
        migrations.AddField(
            model_name="quote",
            name="order",
            field=models.OneToOneField(
                blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="orders.order"
            ),
        ),
        migrations.RunSQL(RESTORE, SET_ASIDE),
        migrations.AddConstraint(
            model_name="quote",
            constraint=models.CheckConstraint(
                condition=Q(status="accepted", order__isnull=False) | (~Q(status="accepted") & Q(order__isnull=True)),
                name="custom_quote_accepted_has_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="quote",
            constraint=models.UniqueConstraint(fields=["request"], condition=Q(status="accepted"), name="custom_quote_one_accepted"),
        ),
        migrations.RunSQL(LINK, UNLINK),
    ]
