\pset footer off
-- The refusals at the end are expected errors. Keep the rows they name, password hashes included, out of the
-- output and out of the server log (the second needs a superuser; without one it only reports that it could not).
\set VERBOSITY terse
SET log_error_verbosity = terse;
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
  -- Custom orders
  UNION ALL SELECT 'ordered requests and accepted quotations disagree', count(*), 0 FROM customorders_customrequest r
    WHERE (r.status = 'ordered') <> EXISTS (SELECT 1 FROM customorders_quote q WHERE q.request_id = r.id AND q.status = 'accepted' AND q.order_id IS NOT NULL)
  -- Messaging
  UNION ALL SELECT 'empty conversations', count(*), 0 FROM messaging_conversation c
    WHERE NOT EXISTS (SELECT 1 FROM messaging_message m WHERE m.conversation_id = c.id)
  UNION ALL SELECT 'two general conversations for a pair', count(*), 0 FROM
    (SELECT 1 FROM messaging_conversation WHERE kind = 'shop' GROUP BY customer_id, shop_id HAVING count(*) > 1) d
  UNION ALL SELECT 'two conversations for a request', count(*), 0 FROM
    (SELECT 1 FROM messaging_conversation WHERE request_id IS NOT NULL GROUP BY request_id HAVING count(*) > 1) d
  UNION ALL SELECT 'conversations with oneself', count(*), 0 FROM messaging_conversation c
    JOIN artisans_businessprofile s ON s.id = c.shop_id WHERE s.user_id = c.customer_id
  UNION ALL SELECT 'conversation context does not match its request', count(*), 0 FROM messaging_conversation c
    LEFT JOIN customorders_customrequest r ON r.id = c.request_id
    WHERE (c.kind = 'custom') <> (c.request_id IS NOT NULL)
      OR (c.kind = 'custom' AND (r.status = 'draft' OR r.customer_id <> c.customer_id OR r.shop_id <> c.shop_id))
  UNION ALL SELECT 'messages from the wrong account for their side', count(*), 0 FROM messaging_message m
    JOIN messaging_conversation c ON c.id = m.conversation_id JOIN artisans_businessprofile s ON s.id = c.shop_id
    WHERE m.sender_id <> CASE m.side WHEN 'customer' THEN c.customer_id WHEN 'shop' THEN s.user_id END OR m.side NOT IN ('customer', 'shop')
  UNION ALL SELECT 'sequences with gaps or counters that differ from the messages', count(*), 0 FROM messaging_conversation c
    CROSS JOIN LATERAL (SELECT count(*) AS n, min(seq) AS low, max(seq) AS high,
        coalesce(max(seq) FILTER (WHERE side = 'customer'), 0) AS customer, coalesce(max(seq) FILTER (WHERE side = 'shop'), 0) AS shop
      FROM messaging_message m WHERE m.conversation_id = c.id) x
    WHERE x.n <> c.last_seq OR x.high <> c.last_seq OR x.low <> 1 OR x.customer <> c.last_customer_seq OR x.shop <> c.last_shop_seq
  UNION ALL SELECT 'read markers out of range', count(*), 0 FROM messaging_conversation
    WHERE customer_read_seq NOT BETWEEN 0 AND last_seq OR shop_read_seq NOT BETWEEN 0 AND last_seq
  UNION ALL SELECT 'latest side or activity differs from the latest message', count(*), 0 FROM messaging_conversation c
    LEFT JOIN messaging_message m ON m.conversation_id = c.id AND m.seq = c.last_seq
    WHERE m.id IS NULL OR m.side <> c.last_side OR m.created_at <> c.last_activity_at
  UNION ALL SELECT 'product references outside the conversation', count(*), 0 FROM messaging_message m
    JOIN messaging_conversation c ON c.id = m.conversation_id JOIN artisans_product p ON p.id = m.product_id
    WHERE p.profile_id <> c.shop_id OR c.kind <> 'shop' OR m.order_id IS NOT NULL
  UNION ALL SELECT 'order references outside the conversation', count(*), 0 FROM messaging_message m
    JOIN messaging_conversation c ON c.id = m.conversation_id JOIN orders_order o ON o.id = m.order_id
    WHERE o.customer_id <> c.customer_id OR o.shop_id <> c.shop_id
      OR (c.kind = 'shop' AND EXISTS (SELECT 1 FROM customorders_quote q WHERE q.order_id = o.id))
      OR (c.kind = 'custom' AND NOT EXISTS (SELECT 1 FROM customorders_quote q WHERE q.order_id = o.id AND q.request_id = c.request_id))
  UNION ALL SELECT 'an idempotency key used twice by one sender', count(*), 0 FROM
    (SELECT 1 FROM messaging_message GROUP BY sender_id, idempotency_key HAVING count(*) > 1) d
  -- Notifications
  UNION ALL SELECT 'two unread message notices for one conversation', count(*), 0 FROM
    (SELECT 1 FROM artisans_notification WHERE read_at IS NULL AND target_type = 'conversation' GROUP BY user_id, target_id HAVING count(*) > 1) d
  UNION ALL SELECT 'message notices with a wrong recipient, target or text', count(*), 0 FROM artisans_notification n
    LEFT JOIN messaging_conversation c ON c.id = n.target_id LEFT JOIN artisans_businessprofile s ON s.id = c.shop_id
    WHERE n.kind IN ('message_new', 'shop_message_new') AND (n.target_type IS DISTINCT FROM 'conversation' OR c.id IS NULL
      OR n.user_id <> CASE n.kind WHEN 'message_new' THEN c.customer_id ELSE s.user_id END OR n.message <> '')
  UNION ALL SELECT 'unread message notices that disagree with the read markers', count(*), 0 FROM (
      SELECT c.id, c.customer_id AS user_id, c.last_shop_seq > c.customer_read_seq AS unread FROM messaging_conversation c
      UNION ALL SELECT c.id, s.user_id, c.last_customer_seq > c.shop_read_seq
        FROM messaging_conversation c JOIN artisans_businessprofile s ON s.id = c.shop_id
    ) side WHERE side.unread <> EXISTS (SELECT 1 FROM artisans_notification n
      WHERE n.user_id = side.user_id AND n.target_type = 'conversation' AND n.target_id = side.id AND n.read_at IS NULL)
  UNION ALL SELECT 'order notices pointing at another account''s order', count(*), 0 FROM artisans_notification n
    LEFT JOIN orders_order o ON o.id = n.target_id LEFT JOIN artisans_businessprofile s ON s.id = o.shop_id
    WHERE n.target_type = 'order' AND (o.id IS NULL OR n.message <> 'DK-' || lpad(o.id::text, greatest(6, length(o.id::text)), '0')
      OR n.user_id <> CASE WHEN n.kind LIKE 'shop\_%' THEN s.user_id ELSE o.customer_id END)
  UNION ALL SELECT 'request notices pointing at another account''s request', count(*), 0 FROM artisans_notification n
    LEFT JOIN customorders_customrequest r ON r.id = n.target_id LEFT JOIN artisans_businessprofile s ON s.id = r.shop_id
    WHERE n.target_type = 'custom_request' AND (r.id IS NULL OR n.message <> 'CR-' || lpad(r.id::text, greatest(6, length(r.id::text)), '0')
      OR n.user_id <> CASE WHEN n.kind LIKE 'shop\_%' THEN s.user_id ELSE r.customer_id END)
  UNION ALL SELECT 'product notices pointing at another account''s product', count(*), 0 FROM artisans_notification n
    LEFT JOIN artisans_product p ON p.id = n.target_id LEFT JOIN artisans_businessprofile s ON s.id = p.profile_id
    WHERE n.target_type = 'product' AND (p.id IS NULL OR n.user_id <> s.user_id)
  -- Deliveries
  UNION ALL SELECT 'lost stock without a written-off delivery, or the reverse', count(*), 0 FROM orders_order o
    WHERE (o.stock_state = 'lost') <> EXISTS (SELECT 1 FROM deliveries_delivery d WHERE d.order_id = o.id AND d.outcome = 'lost')
  UNION ALL SELECT 'delivered delivery on an undelivered order', count(*), 0 FROM deliveries_delivery d
    JOIN orders_order o ON o.id = d.order_id WHERE d.outcome = 'delivered' AND o.status <> 'delivered'
  UNION ALL SELECT 'finished order with an open delivery', count(*), 0 FROM deliveries_delivery d
    JOIN orders_order o ON o.id = d.order_id WHERE d.closed_at IS NULL AND o.status IN ('delivered', 'rejected', 'cancelled')
  UNION ALL SELECT 'goods with a driver on an order not out for delivery', count(*), 0 FROM deliveries_delivery d
    JOIN orders_order o ON o.id = d.order_id WHERE d.closed_at IS NULL AND d.collected_at IS NOT NULL AND o.status <> 'out_for_delivery'
  UNION ALL SELECT 'confirmed cash differs from the order total', count(*), 0 FROM deliveries_delivery d
    JOIN orders_order o ON o.id = d.order_id
    WHERE d.outcome = 'delivered' AND d.cash_confirmed_iqd IS DISTINCT FROM CASE WHEN o.payment_method = 'cod' THEN o.total_iqd END
  UNION ALL SELECT 'two open deliveries for one order', count(*), 0 FROM
    (SELECT 1 FROM deliveries_delivery WHERE closed_at IS NULL GROUP BY order_id HAVING count(*) > 1) d
  -- Reviews
  UNION ALL SELECT 'reviews whose line is not the Customer''s, the product''s or an ordinary delivered one', count(*), 0 FROM reviews_review r
    LEFT JOIN orders_orderitem i ON i.id = r.order_item_id LEFT JOIN orders_order o ON o.id = i.order_id
    WHERE i.id IS NULL OR i.product_id IS DISTINCT FROM r.product_id OR i.custom IS NOT NULL OR o.customer_id <> r.customer_id OR o.status <> 'delivered'
  UNION ALL SELECT 'reviews by the owner of the shop they review', count(*), 0 FROM reviews_review r
    JOIN artisans_product p ON p.id = r.product_id JOIN artisans_businessprofile s ON s.id = p.profile_id WHERE s.user_id = r.customer_id
  UNION ALL SELECT 'reviews whose delivery time is not the delivery event''s', count(*), 0 FROM reviews_review r
    JOIN orders_orderitem i ON i.id = r.order_item_id
    WHERE r.anchor_delivered_at IS DISTINCT FROM (SELECT min(e.created_at) FROM orders_orderevent e WHERE e.order_id = i.order_id AND e.to_status = 'delivered')
  UNION ALL SELECT 'renewed windows whose source is not a later delivery of the same purchase', count(*), 0 FROM reviews_review r
    LEFT JOIN orders_orderitem i ON i.id = r.epoch_source_id LEFT JOIN orders_order o ON o.id = i.order_id
    WHERE r.epoch_source_id IS NOT NULL AND (i.product_id <> r.product_id OR o.customer_id <> r.customer_id OR o.status <> 'delivered'
      OR r.epoch_start IS DISTINCT FROM (SELECT min(e.created_at) FROM orders_orderevent e WHERE e.order_id = o.id AND e.to_status = 'delivered'))
  UNION ALL SELECT 'two reviews for one Customer and product', count(*), 0 FROM
    (SELECT 1 FROM reviews_review GROUP BY customer_id, product_id HAVING count(*) > 1) d
  UNION ALL SELECT 'delivered orders without a delivered event', count(*), 0 FROM orders_order o
    WHERE o.status = 'delivered' AND NOT EXISTS (SELECT 1 FROM orders_orderevent e WHERE e.order_id = o.id AND e.to_status = 'delivered')
  UNION ALL SELECT 'reports without exactly one target', count(*), 0 FROM moderation_report WHERE num_nonnulls(product_id, shop_id, review_id) <> 1
  UNION ALL SELECT 'reports whose reason is not one of their target''s', count(*), 0 FROM moderation_report
    WHERE NOT ((product_id IS NOT NULL AND reason IN ('misleading', 'not_handmade', 'unsafe', 'inappropriate', 'other'))
            OR (shop_id IS NOT NULL AND reason IN ('fraud', 'impersonation', 'not_handmade', 'inappropriate', 'other'))
            OR (review_id IS NOT NULL AND reason IN ('abusive', 'spam_or_fake', 'off_topic', 'personal_info', 'other')))
  UNION ALL SELECT 'two open reports by one reporter on one target', count(*), 0 FROM
    (SELECT 1 FROM moderation_report WHERE status = 'open' GROUP BY reporter_id, product_id, shop_id, review_id HAVING count(*) > 1) d
  UNION ALL SELECT 'reports by staff, or by the owner or author of what they report', count(*), 0 FROM moderation_report r
    JOIN accounts_user u ON u.id = r.reporter_id
    LEFT JOIN artisans_product p ON p.id = r.product_id LEFT JOIN artisans_businessprofile ps ON ps.id = p.profile_id
    LEFT JOIN artisans_businessprofile s ON s.id = r.shop_id LEFT JOIN reviews_review v ON v.id = r.review_id
    WHERE u.is_staff OR ps.user_id = r.reporter_id OR s.user_id = r.reporter_id OR v.customer_id = r.reporter_id
  UNION ALL SELECT 'reports whose lifecycle fields disagree with their status', count(*), 0 FROM moderation_report
    WHERE (status = 'open' AND (closed_at IS NOT NULL OR resolver_id IS NOT NULL OR evidence_id IS NOT NULL OR resolution_note <> '' OR action <> ''))
       OR (status = 'withdrawn' AND (closed_at IS NULL OR resolver_id IS NOT NULL OR evidence_id IS NOT NULL OR action <> ''))
       OR (status IN ('dismissed', 'action_taken') AND (closed_at IS NULL OR resolver_id IS NULL OR resolution_note = '' OR resolution_fingerprint = ''))
       OR (status = 'dismissed' AND (evidence_id IS NOT NULL OR action <> ''))
       OR (status = 'action_taken' AND (evidence_id IS NULL OR action = ''))
       OR status NOT IN ('open', 'dismissed', 'action_taken', 'withdrawn')
  UNION ALL SELECT 'administrative closures not made by the Super Admin, or by the reporter', count(*), 0 FROM moderation_report r
    LEFT JOIN accounts_user u ON u.id = r.resolver_id
    WHERE r.status IN ('dismissed', 'action_taken') AND (u.id IS NULL OR NOT u.is_superuser OR r.resolver_id = r.reporter_id)
  UNION ALL SELECT 'action taken without an audit entry of the matching action on the reported object', count(*), 0 FROM moderation_report r
    LEFT JOIN accounts_auditlog a ON a.id = r.evidence_id
    LEFT JOIN artisans_product p ON p.id = r.product_id LEFT JOIN artisans_businessprofile ps ON ps.id = p.profile_id
    LEFT JOIN artisans_businessprofile s ON s.id = r.shop_id
    WHERE r.status = 'action_taken' AND NOT (
         (r.action = 'hide_review' AND r.review_id IS NOT NULL AND a.action = 'review_hidden' AND a.object_type = 'review' AND a.object_id = r.review_id)
      OR (r.action = 'remove_product' AND r.product_id IS NOT NULL AND a.action = 'product_removed' AND a.object_type = 'product' AND a.object_id = r.product_id)
      OR (r.action = 'restrict_shop' AND r.shop_id IS NOT NULL AND a.action = 'selling_restricted' AND a.object_type = 'business_profile' AND a.object_id = r.shop_id)
      OR (r.action = 'sanction_owner' AND a.action IN ('account_updated', 'account_deleted') AND a.target_id = COALESCE(ps.user_id, s.user_id)))
  UNION ALL SELECT 'reports on a review whose snapshot is newer than the review', count(*), 0 FROM moderation_report r
    JOIN reviews_review v ON v.id = r.review_id WHERE r.snapshot_version > v.version
  UNION ALL SELECT 'more than ten reports by one reporter in a rolling 24 hours', count(*), 0 FROM
    (SELECT r.id FROM moderation_report r JOIN moderation_report s ON s.reporter_id = r.reporter_id
       AND s.created_at <= r.created_at AND s.created_at > r.created_at - interval '24 hours' GROUP BY r.id HAVING count(*) > 10) q
  UNION ALL SELECT 'a new report on a target inside the seven days after the same reporter''s closure', count(*), 0 FROM moderation_report r
    JOIN moderation_report s ON s.reporter_id = r.reporter_id AND s.id <> r.id AND s.closed_at IS NOT NULL
      AND s.product_id IS NOT DISTINCT FROM r.product_id AND s.shop_id IS NOT DISTINCT FROM r.shop_id AND s.review_id IS NOT DISTINCT FROM r.review_id
    WHERE r.created_at >= s.closed_at AND r.created_at < s.closed_at + interval '7 days'
  UNION ALL SELECT 'hidden reviews without the Super Admin, a reason or a raised version', count(*), 0 FROM reviews_review v
    LEFT JOIN accounts_user u ON u.id = v.hidden_by_id WHERE v.hidden_at IS NOT NULL AND (u.id IS NULL OR NOT u.is_superuser OR v.hidden_reason = '' OR v.version < 2)
  UNION ALL SELECT 'stored refresh tokens', count(*), 0 FROM token_blacklist_outstandingtoken WHERE token <> ''
) checks;
SELECT (SELECT count(*) FROM messaging_conversation) AS conversations, (SELECT count(*) FROM messaging_message) AS messages,
  (SELECT count(*) FROM artisans_notification) AS notices, (SELECT count(*) FROM orders_order) AS orders;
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
