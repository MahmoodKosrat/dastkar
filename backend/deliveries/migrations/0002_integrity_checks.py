"""Two rules kept against raw SQL (deferred from Phase 11). The order's total and payment method are frozen by
`orders` 0002, so the cash rule needs no trigger on the order. Refuses to apply over rows that break either rule."""

from django.db import migrations

FORWARD = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM deliveries_delivery d JOIN orders_order o ON o.id = d.order_id
            WHERE d.outcome = 'delivered'
                AND d.cash_confirmed_iqd IS DISTINCT FROM (CASE WHEN o.payment_method = 'cod' THEN o.total_iqd END)) THEN
        RAISE EXCEPTION 'delivered attempts with a wrong cash amount exist';
    END IF;
END $$;

CREATE FUNCTION delivery_cash_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.outcome = 'delivered' AND NEW.cash_confirmed_iqd IS DISTINCT FROM
            (SELECT CASE WHEN payment_method = 'cod' THEN total_iqd END FROM orders_order WHERE id = NEW.order_id) THEN
        RAISE EXCEPTION 'the cash of a delivered attempt must be the order''s cash total'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_cash_check BEFORE INSERT OR UPDATE ON deliveries_delivery
    FOR EACH ROW EXECUTE FUNCTION delivery_cash_check();

CREATE FUNCTION delivery_failure_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.failure_count = OLD.failure_count
            AND ROW(OLD.failure_reason, OLD.failed_at) IS DISTINCT FROM ROW(NEW.failure_reason, NEW.failed_at) THEN
        RAISE EXCEPTION 'a recorded delivery failure cannot be rewritten' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_failure_frozen BEFORE UPDATE ON deliveries_delivery
    FOR EACH ROW EXECUTE FUNCTION delivery_failure_frozen();
"""

REVERSE = """
DROP TRIGGER delivery_cash_check ON deliveries_delivery;
DROP TRIGGER delivery_failure_frozen ON deliveries_delivery;
DROP FUNCTION delivery_cash_check();
DROP FUNCTION delivery_failure_frozen();
"""


class Migration(migrations.Migration):
    dependencies = [("deliveries", "0001_initial"), ("orders", "0006_delivery_foundation")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
