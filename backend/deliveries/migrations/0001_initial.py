"""Delivery attempts, Driver work profiles, private pickup points, and the triggers that hold them to their orders.

Locks: only the offer guard locks rows of other tables (the order, then the Driver's account, both shared, the
order the services lock in). Every other check is a plain read. The account trigger writes only the delivery
tables, never an order, its events or notices, so an account change never waits for an order.

The order guards are in place before any path can create an attempt: until Stages 11.3 and 11.4 teach the order
services to close attempts, the database refuses an order change that would contradict one.

Reversing is refused while any delivery record exists or an order is `lost`: these tables are not thrown away.
"""

import deliveries.models
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


CREATE = """
-- A new attempt is a plain offer of a disclosed delivery order whose goods the shop holds.
CREATE FUNCTION delivery_offer_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE o record; d record; owner_id bigint;
BEGIN
    IF NEW.accepted_at IS NOT NULL OR NEW.ready_at IS NOT NULL OR NEW.collected_at IS NOT NULL
            OR NEW.failed_at IS NOT NULL OR NEW.revoked_at IS NOT NULL OR NEW.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a new delivery attempt is an offer' USING ERRCODE = 'check_violation';
    END IF;
    SELECT customer_id, shop_id, fulfillment, driver_disclosure, status INTO o
        FROM orders_order WHERE id = NEW.order_id FOR SHARE;
    SELECT is_driver, is_active, is_staff INTO d FROM accounts_user WHERE id = NEW.driver_id FOR SHARE;
    SELECT user_id INTO owner_id FROM artisans_businessprofile WHERE id = o.shop_id;
    IF o.fulfillment IS DISTINCT FROM 'delivery' OR o.driver_disclosure = ''
            OR o.status NOT IN ('confirmed', 'preparing', 'out_for_delivery')
            OR (o.status = 'out_for_delivery' AND coalesce((SELECT outcome FROM deliveries_delivery
                    WHERE order_id = NEW.order_id AND collected_at IS NOT NULL ORDER BY attempt_no DESC LIMIT 1), '')
                <> 'returned') THEN
        RAISE EXCEPTION 'this order cannot be given to a Driver' USING ERRCODE = 'check_violation';
    END IF;
    IF d.is_driver IS NOT TRUE OR d.is_active IS NOT TRUE OR d.is_staff
            OR NEW.driver_id = o.customer_id OR NEW.driver_id = owner_id
            OR EXISTS (SELECT 1 FROM deliveries_delivery WHERE driver_id = NEW.driver_id
                AND revoked_at IS NOT NULL AND closed_at IS NULL) THEN
        RAISE EXCEPTION 'this Driver may not take the delivery' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_offer_guard BEFORE INSERT ON deliveries_delivery
    FOR EACH ROW EXECUTE FUNCTION delivery_offer_guard();

-- Attempts are history: identity fixed, steps recorded once, closed rows frozen.
CREATE FUNCTION delivery_attempt_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'delivery attempts are history' USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.closed_at IS NOT NULL THEN
        RAISE EXCEPTION 'a closed delivery attempt is frozen' USING ERRCODE = 'check_violation';
    END IF;
    IF ROW(OLD.id, OLD.order_id, OLD.attempt_no, OLD.driver_id, OLD.offered_by_id, OLD.offered_at,
                OLD.pickup_city, OLD.pickup_district, OLD.pickup_address, OLD.pickup_directions)
            IS DISTINCT FROM ROW(NEW.id, NEW.order_id, NEW.attempt_no, NEW.driver_id, NEW.offered_by_id, NEW.offered_at,
                NEW.pickup_city, NEW.pickup_district, NEW.pickup_address, NEW.pickup_directions) THEN
        RAISE EXCEPTION 'the identity of a delivery attempt cannot be changed' USING ERRCODE = 'check_violation';
    END IF;
    IF (OLD.accepted_at IS NOT NULL AND NEW.accepted_at IS DISTINCT FROM OLD.accepted_at)
            OR (OLD.ready_at IS NOT NULL AND NEW.ready_at IS DISTINCT FROM OLD.ready_at)
            OR (OLD.collected_at IS NOT NULL AND NEW.collected_at IS DISTINCT FROM OLD.collected_at)
            OR (OLD.revoked_at IS NOT NULL AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at)
            OR NEW.failure_count < OLD.failure_count THEN
        RAISE EXCEPTION 'a recorded delivery step cannot be changed' USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.revoked_at IS NOT NULL AND ROW(OLD.accepted_at, OLD.ready_at, OLD.collected_at, OLD.failed_at, OLD.failure_count,
                OLD.failure_reason)
            IS DISTINCT FROM ROW(NEW.accepted_at, NEW.ready_at, NEW.collected_at, NEW.failed_at, NEW.failure_count,
                NEW.failure_reason) THEN
        RAISE EXCEPTION 'a revoked delivery attempt gains nothing' USING ERRCODE = 'check_violation';
    END IF;
    -- No lock here: a revocation running at the same time waits for this row and then closes it.
    IF OLD.accepted_at IS NULL AND NEW.accepted_at IS NOT NULL AND NEW.closed_at IS NULL AND (
            NOT EXISTS (SELECT 1 FROM accounts_user WHERE id = NEW.driver_id AND is_driver AND is_active AND NOT is_staff)
            OR EXISTS (SELECT 1 FROM deliveries_delivery WHERE driver_id = NEW.driver_id
                AND revoked_at IS NOT NULL AND closed_at IS NULL)) THEN
        RAISE EXCEPTION 'this Driver may not take the delivery' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_attempt_guard BEFORE UPDATE OR DELETE ON deliveries_delivery
    FOR EACH ROW EXECUTE FUNCTION delivery_attempt_guard();

-- A profile starts only for an account that is a Driver now; it outlives the role.
CREATE FUNCTION delivery_profile_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM accounts_user WHERE id = NEW.user_id AND is_driver AND is_active AND NOT is_staff) THEN
        RAISE EXCEPTION 'only an eligible Driver has a work profile' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_profile_guard BEFORE INSERT ON deliveries_driverprofile
    FOR EACH ROW EXECUTE FUNCTION delivery_profile_guard();

-- Availability only for a current Driver without unresolved custody.
CREATE FUNCTION delivery_availability_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM accounts_user WHERE id = NEW.user_id AND is_driver AND is_active AND NOT is_staff)
            OR EXISTS (SELECT 1 FROM deliveries_delivery WHERE driver_id = NEW.user_id
                AND revoked_at IS NOT NULL AND closed_at IS NULL) THEN
        RAISE EXCEPTION 'this Driver cannot be available' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_availability_guard BEFORE INSERT OR UPDATE ON deliveries_driverprofile
    FOR EACH ROW WHEN (NEW.available) EXECUTE FUNCTION delivery_availability_guard();

-- Losing the role or the account revokes for good: profile first, then attempts. One UPDATE per row, no key
-- column changed, so no foreign key is rechecked and nothing outside these two tables is locked.
CREATE FUNCTION delivery_revoke_driver() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE deliveries_driverprofile SET available = false, updated_at = now() WHERE user_id = NEW.id AND available;
    UPDATE deliveries_delivery SET revoked_at = now(),
            closed_at = CASE WHEN collected_at IS NULL THEN now() END,
            outcome = CASE WHEN collected_at IS NULL THEN 'revoked' ELSE '' END
        WHERE driver_id = NEW.id AND closed_at IS NULL AND revoked_at IS NULL;
    RETURN NULL;
END $$;
CREATE TRIGGER delivery_revoke_driver AFTER UPDATE OF is_driver, is_active ON accounts_user
    FOR EACH ROW WHEN (OLD.is_driver AND OLD.is_active AND NOT (NEW.is_driver AND NEW.is_active))
    EXECUTE FUNCTION delivery_revoke_driver();

-- An order and its attempts agree when the transaction commits.
CREATE FUNCTION delivery_order_check(checked bigint) RETURNS void LANGUAGE plpgsql AS $$
DECLARE o record;
BEGIN
    SELECT status, stock_state INTO o FROM orders_order WHERE id = checked;
    IF o.status <> 'out_for_delivery' AND EXISTS (SELECT 1 FROM deliveries_delivery
            WHERE order_id = checked AND closed_at IS NULL AND collected_at IS NOT NULL) THEN
        RAISE EXCEPTION 'goods with a Driver keep the order out for delivery: a delivery attempt is open'
            USING ERRCODE = 'check_violation';
    END IF;
    IF o.status NOT IN ('confirmed', 'preparing', 'out_for_delivery') AND EXISTS (SELECT 1 FROM deliveries_delivery
            WHERE order_id = checked AND closed_at IS NULL) THEN
        RAISE EXCEPTION 'this order cannot keep an open delivery attempt' USING ERRCODE = 'check_violation';
    END IF;
    IF o.status <> 'delivered' AND EXISTS (SELECT 1 FROM deliveries_delivery
            WHERE order_id = checked AND outcome = 'delivered') THEN
        RAISE EXCEPTION 'a delivery attempt says delivered but the order is not delivered' USING ERRCODE = 'check_violation';
    END IF;
    IF (o.stock_state = 'lost') IS DISTINCT FROM EXISTS (SELECT 1 FROM deliveries_delivery
            WHERE order_id = checked AND outcome = 'lost') THEN
        RAISE EXCEPTION 'lost stock and a written-off delivery attempt go together' USING ERRCODE = 'check_violation';
    END IF;
END $$;
CREATE FUNCTION delivery_row_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM delivery_order_check(NEW.order_id);
    RETURN NULL;
END $$;
CREATE FUNCTION delivery_order_row_check() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM delivery_order_check(NEW.id);
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER delivery_row_check AFTER INSERT OR UPDATE ON deliveries_delivery
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION delivery_row_check();
CREATE CONSTRAINT TRIGGER delivery_order_changed AFTER UPDATE OF status, stock_state ON orders_order
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status OR OLD.stock_state IS DISTINCT FROM NEW.stock_state)
    EXECUTE FUNCTION delivery_order_row_check();
CREATE CONSTRAINT TRIGGER delivery_order_born_lost AFTER INSERT ON orders_order
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.stock_state = 'lost')
    EXECUTE FUNCTION delivery_order_row_check();

-- Only the Driver's collection dispatches an order that is offered to a Driver.
CREATE FUNCTION delivery_dispatch_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM deliveries_delivery WHERE order_id = NEW.id AND closed_at IS NULL AND collected_at IS NULL) THEN
        RAISE EXCEPTION 'only the Driver''s collection dispatches an order with an open delivery attempt'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER delivery_dispatch_guard BEFORE UPDATE OF status ON orders_order FOR EACH ROW
    WHEN (OLD.status = 'preparing' AND NEW.status = 'out_for_delivery') EXECUTE FUNCTION delivery_dispatch_guard();
"""

DROP = """
DROP TRIGGER delivery_dispatch_guard ON orders_order;
DROP TRIGGER delivery_order_born_lost ON orders_order;
DROP TRIGGER delivery_order_changed ON orders_order;
DROP TRIGGER delivery_row_check ON deliveries_delivery;
DROP TRIGGER delivery_revoke_driver ON accounts_user;
DROP TRIGGER delivery_availability_guard ON deliveries_driverprofile;
DROP TRIGGER delivery_profile_guard ON deliveries_driverprofile;
DROP TRIGGER delivery_attempt_guard ON deliveries_delivery;
DROP TRIGGER delivery_offer_guard ON deliveries_delivery;
DROP FUNCTION delivery_dispatch_guard();
DROP FUNCTION delivery_order_row_check();
DROP FUNCTION delivery_row_check();
DROP FUNCTION delivery_order_check(bigint);
DROP FUNCTION delivery_revoke_driver();
DROP FUNCTION delivery_availability_guard();
DROP FUNCTION delivery_profile_guard();
DROP FUNCTION delivery_attempt_guard();
DROP FUNCTION delivery_offer_guard();
"""

REFUSE_REVERSAL = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM deliveries_delivery) OR EXISTS (SELECT 1 FROM deliveries_driverprofile)
            OR EXISTS (SELECT 1 FROM deliveries_pickuppoint)
            OR EXISTS (SELECT 1 FROM orders_order WHERE stock_state = 'lost') THEN
        RAISE EXCEPTION 'deliveries 0001 cannot be reversed: delivery records or lost-stock orders exist';
    END IF;
END $$;
"""


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('artisans', '0006_notice_targets'),
        ('accounts', '0010_order_cancelled_audit_action'),
        ('orders', '0006_delivery_foundation'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Delivery',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('attempt_no', models.PositiveSmallIntegerField()),
                ('pickup_city', models.CharField(max_length=100)),
                ('pickup_district', models.CharField(max_length=100)),
                ('pickup_address', models.CharField(max_length=255)),
                ('pickup_directions', models.CharField(blank=True, max_length=300)),
                ('offered_at', models.DateTimeField(auto_now_add=True)),
                ('accepted_at', models.DateTimeField(blank=True, null=True)),
                ('ready_at', models.DateTimeField(blank=True, null=True)),
                ('collected_at', models.DateTimeField(blank=True, null=True)),
                ('failed_at', models.DateTimeField(blank=True, null=True)),
                ('failure_reason', models.CharField(blank=True, max_length=20)),
                ('failure_count', models.PositiveSmallIntegerField(default=0)),
                ('revoked_at', models.DateTimeField(blank=True, null=True)),
                ('closed_at', models.DateTimeField(blank=True, null=True)),
                ('outcome', models.CharField(blank=True, max_length=16)),
                ('cash_confirmed_iqd', models.PositiveBigIntegerField(blank=True, null=True)),
                ('driver', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('offered_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('order', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='deliveries', to='orders.order')),
            ],
            options={
                'ordering': ['order', 'attempt_no'],
                'indexes': [models.Index(condition=models.Q(('closed_at', None)), fields=['driver'], name='delivery_driver_open_idx')],
                'constraints': [models.UniqueConstraint(fields=('order', 'attempt_no'), name='delivery_attempt_unique'), models.UniqueConstraint(condition=models.Q(('closed_at', None)), fields=('order',), name='delivery_one_open_per_order'), models.CheckConstraint(condition=models.Q(('attempt_no__gte', 1)), name='delivery_attempt_positive'), models.CheckConstraint(condition=models.Q(('pickup_city__regex', '\\S'), ('pickup_district__regex', '\\S'), ('pickup_address__regex', '\\S')), name='delivery_pickup_filled'), models.CheckConstraint(condition=models.Q(models.Q(('closed_at__isnull', True), ('outcome', '')), models.Q(('closed_at__isnull', False), models.Q(('outcome', ''), _negated=True)), _connector='OR'), name='delivery_closed_has_outcome'), models.CheckConstraint(condition=models.Q(models.Q(('collected_at__isnull', True), ('outcome__in', ['', 'declined', 'released', 'withdrawn', 'order_cancelled', 'revoked'])), models.Q(('collected_at__isnull', False), ('outcome__in', ['', 'delivered', 'returned', 'lost'])), _connector='OR'), name='delivery_outcome_matches_custody'), models.CheckConstraint(condition=models.Q(models.Q(('ready_at__isnull', True), ('accepted_at__isnull', False), _connector='OR'), models.Q(('collected_at__isnull', True), models.Q(('accepted_at__isnull', False), ('ready_at__isnull', False)), _connector='OR')), name='delivery_steps_in_order'), models.CheckConstraint(condition=models.Q(models.Q(('failed_at__isnull', True), ('failure_count', 0), ('failure_reason', '')), models.Q(('collected_at__isnull', False), ('failed_at__isnull', False), ('failure_count__gte', 1), models.Q(('failure_reason', ''), _negated=True)), _connector='OR'), name='delivery_failure_complete'), models.CheckConstraint(condition=models.Q(('cash_confirmed_iqd__isnull', True), ('outcome', 'delivered'), _connector='OR'), name='delivery_cash_only_when_delivered'), models.CheckConstraint(condition=models.Q(models.Q(('collected_at__isnull', True), ('outcome', 'revoked'), ('revoked_at__isnull', False)), models.Q(models.Q(('outcome', 'revoked'), _negated=True), models.Q(('revoked_at__isnull', True), ('collected_at__isnull', False), _connector='OR')), _connector='OR'), name='delivery_revocation_consistent')],
            },
        ),
        migrations.CreateModel(
            name='DriverProfile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(default=deliveries.models.new_ref, editable=False, max_length=24, unique=True)),
                ('available', models.BooleanField(default=False)),
                ('work_phone', models.CharField(blank=True, max_length=16)),
                ('consent_version', models.CharField(blank=True, max_length=40)),
                ('consent_at', models.DateTimeField(blank=True, null=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(models.Q(('consent_at__isnull', True), ('consent_version', ''), ('work_phone', '')), models.Q(models.Q(('work_phone', ''), _negated=True), models.Q(('consent_version', ''), _negated=True), ('consent_at__isnull', False)), _connector='OR'), name='driver_phone_needs_consent'), models.CheckConstraint(condition=models.Q(('available', False), models.Q(('work_phone', ''), _negated=True), _connector='OR'), name='driver_available_needs_phone')],
            },
        ),
        migrations.CreateModel(
            name='PickupPoint',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('city', models.CharField(max_length=100)),
                ('district', models.CharField(max_length=100)),
                ('address', models.CharField(max_length=255)),
                ('directions', models.CharField(blank=True, max_length=300)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('shop', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='+', to='artisans.businessprofile')),
            ],
            options={
                'constraints': [models.CheckConstraint(condition=models.Q(('city__regex', '\\S'), ('district__regex', '\\S'), ('address__regex', '\\S')), name='pickup_point_filled')],
            },
        ),
        migrations.RunSQL(CREATE, DROP),
        migrations.RunSQL(migrations.RunSQL.noop, REFUSE_REVERSAL),  # last, so it is the first thing reversed
    ]
