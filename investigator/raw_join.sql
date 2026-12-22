SELECT date(o.order_date, 'start of month') AS start_date,
       date(o.order_date, 'start of month', '+1 month') AS end_date,
       SUM(o.amount_cents) AS gross_cents,
       COALESCE(SUM(r.amount_cents), 0) AS refunds_cents
FROM orders o
LEFT JOIN refunds r ON r.order_id = o.order_id
GROUP BY start_date
ORDER BY start_date
