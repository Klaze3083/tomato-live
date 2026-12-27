-- Run on a dedicated evaluation database, after the drain window.
SET search_path = tomato, extensions;
WITH first_offer AS (
    SELECT order_id,min(created_at) AS first_at FROM offers GROUP BY order_id
)
SELECT count(*) orders, count(first_at) offered,
       count(*) FILTER (WHERE status='DELIVERED') delivered,
       count(*) FILTER (WHERE status NOT IN ('DELIVERED','CANCELLED')) pending,
       percentile_cont(ARRAY[0.5,0.95]) WITHIN GROUP
          (ORDER BY extract(epoch FROM first_at-ready_at)) AS ready_to_offer_seconds
FROM orders LEFT JOIN first_offer ON orders.id=order_id;

WITH intervals AS (
    SELECT order_id,rider_id,slot_no,created_at,
           coalesce(released_at,'infinity'::timestamptz) AS finish,id FROM offers
), history AS (
    SELECT created_at,
        max(finish) OVER (PARTITION BY order_id ORDER BY created_at,id
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) previous_order,
        max(finish) OVER (PARTITION BY rider_id,slot_no ORDER BY created_at,id
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) previous_slot
    FROM intervals
)
SELECT count(*) FILTER (WHERE previous_order>created_at) order_overlaps,
       count(*) FILTER (WHERE previous_slot>created_at) slot_overlaps FROM history;
