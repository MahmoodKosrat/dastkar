\pset footer off
SELECT check_name, found, expected, CASE WHEN found = expected THEN 'PASS' ELSE 'FAIL' END AS result FROM (
  SELECT 'super admins' AS check_name, count(*) FILTER (WHERE is_superuser) AS found, 1::bigint AS expected FROM accounts_user
  UNION ALL SELECT 'staff holding artisan or driver', count(*), 0 FROM accounts_user WHERE is_staff AND (is_artisan OR is_driver)
  UNION ALL SELECT 'suspended or deleted but active', count(*), 0 FROM accounts_user WHERE is_active AND (suspended_at IS NOT NULL OR deleted_at IS NOT NULL)
  UNION ALL SELECT 'deleted with usable password', count(*), 0 FROM accounts_user WHERE deleted_at IS NOT NULL AND password NOT LIKE '!%'
  UNION ALL SELECT 'duplicate emails ignoring case', count(*), 0 FROM (SELECT lower(email) FROM accounts_user GROUP BY 1 HAVING count(*) > 1) d
  UNION ALL SELECT 'duplicate phone numbers', count(*), 0 FROM (SELECT phone_number FROM accounts_user GROUP BY 1 HAVING count(*) > 1) d
  UNION ALL SELECT 'plain text passwords', count(*), 0 FROM accounts_user WHERE password NOT LIKE 'pbkdf2_sha256$%' AND password NOT LIKE '!%'
  UNION ALL SELECT 'live refresh tokens of inactive users', count(*), 0
    FROM token_blacklist_outstandingtoken o JOIN accounts_user u ON u.id = o.user_id
    LEFT JOIN token_blacklist_blacklistedtoken b ON b.token_id = o.id
    WHERE NOT u.is_active AND o.expires_at > now() AND b.id IS NULL
  UNION ALL SELECT 'reserved stock differs from held orders', count(*), 0 FROM artisans_product p
    WHERE p.reserved_quantity <> COALESCE((SELECT sum(i.quantity) FROM orders_orderitem i JOIN orders_order o ON o.id = i.order_id
      WHERE i.product_id = p.id AND i.production_mode = 'ready_made' AND o.stock_state = 'held'), 0)
  UNION ALL SELECT 'audit log is empty', CASE WHEN count(*) = 0 THEN 1 ELSE 0 END, 0 FROM accounts_auditlog
) checks;
SELECT count(*) AS accounts, count(*) FILTER (WHERE deleted_at IS NOT NULL) AS deleted, count(*) FILTER (WHERE suspended_at IS NOT NULL) AS suspended FROM accounts_user;
-- The database itself must refuse these.
\set ON_ERROR_STOP off
BEGIN;
DELETE FROM accounts_user WHERE is_superuser;
ROLLBACK;
BEGIN;
UPDATE accounts_user SET is_active = false WHERE is_superuser;
ROLLBACK;
BEGIN;
UPDATE accounts_user SET is_staff = true, is_superuser = true WHERE id = (SELECT max(id) FROM accounts_user);
ROLLBACK;
