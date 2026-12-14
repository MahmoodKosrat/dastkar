"""What Driver delivery (Phase 11) needs on orders.

`stock_state` may be `lost` on a cancelled order: units written off with a Driver, which leave the stock
and are never sold again. No service writes it until Stage 11.4, and `deliveries` 0001 refuses it without a
written-off delivery attempt, so apply both together. `driver_disclosure` records the delivery notice shown
at placement and is frozen: earlier orders stay blank and can never be given to a Driver. `actor_role` is the
capacity an event's actor acted in; blank means inferred, as before.

Reversing is refused once an order is `lost` or carries a disclosure. It discards `actor_role`.
"""

from django.conf import settings
from django.db import migrations, models
from django.db.models import Q

FREEZE = """
CREATE TRIGGER orders_order_disclosure_frozen BEFORE UPDATE ON orders_order FOR EACH ROW
    WHEN (OLD.driver_disclosure IS DISTINCT FROM NEW.driver_disclosure) EXECUTE FUNCTION orders_refuse_rewrite();
"""
THAW = "DROP TRIGGER orders_order_disclosure_frozen ON orders_order;"

REFUSE_REVERSAL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM orders_order WHERE stock_state = 'lost' OR driver_disclosure <> '') THEN
        RAISE EXCEPTION 'orders 0006 cannot be reversed: lost-stock or disclosed orders exist';
    END IF;
END $$;
"""

HELD = ["pending", "confirmed", "preparing", "out_for_delivery", "ready_for_pickup"]


class Migration(migrations.Migration):

    dependencies = [
        ("artisans", "0006_notice_targets"),
        ("orders", "0005_custom_items"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(model_name="order", name="order_status_matches_stock"),
        migrations.AddField(
            model_name="order",
            name="driver_disclosure",
            field=models.CharField(blank=True, db_default="", default="", max_length=8),
        ),
        migrations.AddField(
            model_name="orderevent",
            name="actor_role",
            field=models.CharField(blank=True, db_default="", default="", max_length=8),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.CheckConstraint(
                condition=Q(status__in=HELD, stock_state="held")
                | Q(status__in=["rejected", "cancelled"], stock_state="released")
                | Q(status="cancelled", stock_state="lost")
                | Q(status="delivered", stock_state="consumed"),
                name="order_status_matches_stock",
            ),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.CheckConstraint(
                condition=Q(driver_disclosure="") | Q(fulfillment="delivery"), name="order_disclosure_delivery_only"
            ),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.CheckConstraint(condition=Q(driver_disclosure__in=["", "v1"]), name="order_disclosure_supported"),
        ),
        migrations.AddConstraint(
            model_name="orderevent",
            constraint=models.CheckConstraint(
                condition=Q(actor_role__in=["", "customer", "shop", "driver", "admin", "system"]), name="event_actor_role_known"
            ),
        ),
        migrations.RunSQL(FREEZE, THAW),
        migrations.RunSQL(migrations.RunSQL.noop, REFUSE_REVERSAL),  # last, so it is the first thing reversed
    ]
