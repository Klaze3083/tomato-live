-- Single run scoped to a fresh simulator pickup point. Bind longitude, latitude.
-- Audit history across all orders before filtering, so competing slots are visible.
WITH cohort AS (
    SELECT o.* FROM tomato.orders o
    JOIN tomato.restaurants r ON r.actor_id=o.restaurant_id
    WHERE extensions.ST_DWithin(r.pickup, extensions.ST_Point(%s,%s,4326)::extensions.geography, 1)
), history AS (
    SELECT f.*, max(coalesce(released_at,'infinity'::timestamptz)) OVER (
        PARTITION BY order_id ORDER BY created_at,id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    ) AS previous_order, max(coalesce(released_at,'infinity'::timestamptz)) OVER (
        PARTITION BY rider_id,slot_no ORDER BY created_at,id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
    ) AS previous_slot
    FROM tomato.offers f
), changes AS (
    SELECT f.created_at AS at_time, 1 AS delta
    FROM tomato.offers f JOIN cohort o ON f.order_id=o.id
    UNION ALL
    SELECT f.released_at, -1
    FROM tomato.offers f JOIN cohort o ON f.order_id=o.id WHERE f.released_at IS NOT NULL
), occupancy AS (
    SELECT sum(delta) OVER (ORDER BY at_time) AS held FROM changes
), per_order AS (
    SELECT o.id,o.status,o.paid,o.created_at,o.ready_at,
           extract(epoch FROM min(f.created_at)-o.ready_at) AS latency,
           count(f.accepted_at) AS accepts,
           count(*) FILTER (WHERE f.state='EXPIRED') AS expiries,
           count(*) FILTER (WHERE f.state IN ('PENDING','ACCEPTED')) AS live,
           count(*) FILTER (WHERE previous_order>f.created_at) AS order_overlaps,
           count(*) FILTER (WHERE previous_slot>f.created_at) AS slot_overlaps
    FROM cohort o LEFT JOIN history f ON f.order_id=o.id
    GROUP BY o.id,o.status,o.paid,o.created_at,o.ready_at
)
SELECT count(*) AS orders, count(*) FILTER (WHERE paid) AS paid, count(ready_at) AS ready,
       count(latency) AS offered, count(*) FILTER (WHERE accepts>0) AS accepted,
       count(*) FILTER (WHERE status='DELIVERED') AS delivered,
       count(*) FILTER (WHERE accepts>1) AS multiple_accepts,
       sum(expiries) AS expiries, sum(live) AS live, sum(order_overlaps) AS order_overlaps,
       sum(slot_overlaps) AS slot_overlaps,
       (SELECT max(held) FROM occupancy) AS peak_simultaneous_reservations,
       count(*) FILTER (WHERE latency>1) AS over_one_second,
       count(*) FILTER (WHERE latency>3) AS over_three_seconds,
       round(extract(epoch FROM max(created_at)-min(created_at)),3) AS creation_span_s,
       round(extract(epoch FROM max(ready_at)-min(ready_at)),3) AS ready_span_s,
       percentile_cont(ARRAY[0.5,0.95,0.99,1.0]) WITHIN GROUP (ORDER BY latency) AS offer_seconds_p50_p95_p99_max,
       (SELECT count(*) FROM tomato.outbox b JOIN cohort o ON o.id=b.order_id
        WHERE b.processed_at IS NULL AND b.due_at<now()-interval '10 seconds') AS overdue_jobs
FROM per_order;
