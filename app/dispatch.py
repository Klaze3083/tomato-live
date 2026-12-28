"""Queue-only dispatch. Every decision and its next timer commit together."""

import os

from app.orders import event, locked
from app.outbox import publish
from db import connect, one

SURGE_THRESHOLD = 5


async def backlog(conn, order):
    return await one(
        conn,
        """
        SELECT count(*) AS demand,
               count(*) FILTER (
                   WHERE (o.ready_at,o.id)<(%(ready_at)s,%(id)s)
               ) AS ahead
        FROM orders o
        WHERE o.restaurant_id=%(restaurant_id)s AND o.status='READY'
          AND NOT EXISTS (
              SELECT 1 FROM offers f WHERE f.order_id=o.id AND f.state IN ('PENDING','ACCEPTED')
          )
        """,
        order,
    )


async def nearest(conn, order, slots_for_older_orders):
    # Untried riders first. After exhaustion rotate least-recently-tried first.
    # Lock a physical slot, then recheck under a new READ COMMITTED snapshot.
    return await one(
        conn,
        """
        WITH available AS (
            SELECT s.rider_id,s.slot_no,l.position,r.pickup
            FROM restaurants r
            JOIN rider_locations l ON ST_DWithin(l.position,r.pickup,%(radius)s)
            JOIN rider_slots s ON s.rider_id=l.rider_id
            WHERE r.actor_id=%(restaurant_id)s
              AND l.seen_at>statement_timestamp()-interval '60 seconds'
              AND NOT EXISTS (
                  SELECT 1 FROM offers o WHERE o.rider_id=s.rider_id AND o.slot_no=s.slot_no
                  AND o.state IN ('PENDING','ACCEPTED')
              )
        )
        SELECT s.rider_id,s.slot_no
        FROM available a
        JOIN rider_slots s USING (rider_id,slot_no)
        LEFT JOIN LATERAL (
            SELECT max(created_at) tried FROM offers
            WHERE order_id=%(id)s AND rider_id=a.rider_id
        ) history ON true
        -- Leave capacity for older orders only when supply is scarce.
        WHERE %(ahead)s=0 OR EXISTS (SELECT 1 FROM available OFFSET %(ahead)s)
        ORDER BY tried NULLS FIRST, ST_Distance(a.position,a.pickup),s.rider_id,s.slot_no
        LIMIT 1 FOR UPDATE OF s SKIP LOCKED
    """,
        {
            "radius": int(os.getenv("DISPATCH_RADIUS_M", "5000")),
            "id": order["id"],
            "restaurant_id": order["restaurant_id"],
            "ahead": slots_for_older_orders,
        },
    )


async def schedule_expiry(conn, oid, offer):
    return await one(
        conn,
        """
        INSERT INTO outbox(order_id,offer_id,due_at) VALUES (%s,%s,%s) RETURNING id
        """,
        (oid, offer["id"], offer["expires_at"]),
    )


async def schedule_retry(conn, oid, waiting):
    delay = 3
    if waiting["demand"] >= SURGE_THRESHOLD:
        delay = 1 if waiting["ahead"] < 3 else 5
    return await one(
        conn,
        """
        INSERT INTO outbox(order_id,due_at)
        VALUES (%s,clock_timestamp()+%s*interval '1 second') RETURNING id
        """,
        (oid, delay),
    )


async def match(conn, order):
    oid = order["id"]
    # Dispatchers at this pickup make decisions one at a time. Restaurant
    # foreign-key checks can still proceed, and other pickups lock independently.
    await conn.execute(
        "SELECT 1 FROM restaurants WHERE actor_id=%s FOR NO KEY UPDATE",
        (order["restaurant_id"],),
    )
    waiting = await backlog(conn, order)
    surge = waiting["demand"] >= SURGE_THRESHOLD
    slot = await nearest(conn, order, waiting["ahead"] if surge else 0)
    if not slot:
        return await schedule_retry(conn, oid, waiting)
    rider = slot["rider_id"]
    offer = await one(
        conn,
        """
        INSERT INTO offers(order_id,rider_id,slot_no)
        SELECT %s,l.rider_id,%s FROM rider_locations l,restaurants r
        WHERE l.rider_id=%s AND l.seen_at>clock_timestamp()-interval '60 seconds'
        AND r.actor_id=%s AND ST_DWithin(l.position,r.pickup,%s)
        ON CONFLICT DO NOTHING RETURNING id,expires_at
    """,
        (
            oid,
            slot["slot_no"],
            rider,
            order["restaurant_id"],
            int(os.getenv("DISPATCH_RADIUS_M", "5000")),
        ),
    )
    if offer:
        await event(conn, oid, "OFFERED", rider)
        return await schedule_expiry(conn, oid, offer)
    return await schedule_retry(conn, oid, waiting)


async def process(conn, job_id):
    job = await one(conn, "SELECT * FROM outbox WHERE id=%s FOR UPDATE", (job_id,))
    if not job or job["processed_at"]:
        return
    oid = job["order_id"]
    order = await locked(conn, oid)
    await conn.execute("UPDATE outbox SET processed_at=clock_timestamp() WHERE id=%s", (job_id,))
    if order["status"] != "READY":
        return
    live = await one(
        conn,
        """
        SELECT * FROM offers WHERE order_id=%s AND state IN ('PENDING','ACCEPTED') FOR UPDATE
    """,
        (oid,),
    )
    if job["offer_id"]:
        if not live or live["id"] != job["offer_id"] or live["state"] != "PENDING":
            return
        expired = await one(
            conn,
            """
            UPDATE offers SET state='EXPIRED',released_at=clock_timestamp()
            WHERE id=%s AND expires_at<=clock_timestamp() RETURNING rider_id
        """,
            (live["id"],),
        )
        if not expired:
            return await schedule_expiry(conn, oid, live)
        await event(conn, oid, "EXPIRED", expired["rider_id"])
    elif live:
        return
    return await match(conn, order)


async def run(job_id):
    async with connect() as conn:
        follow_up = await process(conn, job_id)
    if follow_up:
        await publish(follow_up["id"])
