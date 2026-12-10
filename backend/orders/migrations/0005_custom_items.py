"""Order lines without a catalog product, for orders made from a custom quotation (Phase 9.5).

`product` becomes nullable and `custom` holds what was agreed; `order_item_custom_shape` allows a null
product only on a "custom" line, which always has `custom` (and never holds stock: only ready_made lines
do). Items already refuse every UPDATE (0002), so the copy is immutable.

Reversible without losing an order line: unapplying this migration moves the custom lines into
`orders_kept_custom_item` (the product column cannot be required again while they exist); applying it
again puts them back with their ids and drops that table. While rolled back, custom orders have no lines.
"""

from django.db import migrations, models
from django.db.models import Q

RESTORE = """
DO $$
BEGIN
    IF to_regclass('orders_kept_custom_item') IS NOT NULL THEN
        SET CONSTRAINTS ALL IMMEDIATE;  -- checked now: no pending trigger event may block the constraint added next
        INSERT INTO orders_orderitem (id, order_id, product_id, title, subcategory_names, list_price_iqd, unit_price_iqd, quantity,
                line_total_iqd, production_mode, prep_time_value, prep_time_unit, custom)
            OVERRIDING SYSTEM VALUE
            SELECT id, order_id, NULL, title, subcategory_names, list_price_iqd, unit_price_iqd, quantity, line_total_iqd,
                production_mode, prep_time_value, prep_time_unit, custom
            FROM orders_kept_custom_item;
        DROP TABLE orders_kept_custom_item;
    END IF;
END $$;
"""

SET_ASIDE = """
CREATE TABLE orders_kept_custom_item AS SELECT * FROM orders_orderitem WHERE product_id IS NULL;
DELETE FROM orders_orderitem WHERE product_id IS NULL;
"""


class Migration(migrations.Migration):

    dependencies = [("artisans", "0005_businessprofile_delivery_fee_iqd_and_more"), ("orders", "0004_keep_history_on_reversal")]

    operations = [
        migrations.AddField(model_name="orderitem", name="custom", field=models.JSONField(null=True)),
        migrations.AlterField(
            model_name="orderitem",
            name="product",
            field=models.ForeignKey(null=True, on_delete=models.deletion.PROTECT, related_name="+", to="artisans.product"),
        ),
        migrations.RunSQL(RESTORE, SET_ASIDE),
        migrations.AddConstraint(
            model_name="orderitem",
            constraint=models.CheckConstraint(
                condition=Q(production_mode="custom", product__isnull=True, custom__isnull=False)
                | (~Q(production_mode="custom") & Q(product__isnull=False, custom__isnull=True)),
                name="order_item_custom_shape",
            ),
        ),
    ]
