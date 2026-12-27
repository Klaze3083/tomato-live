"""Queue-only dispatch. Every decision and its next timer commit together."""

import os

from app.orders import event, locked
from app.outbox import publish
from db import connect, one


async def nearest(conn, order):
    # Untried riders first. After exhaustion rotate least-recently-tried first.
    # Lock a physical slot, then recheck under a new READ COMMITTED snapshot.
    return await one(
        conn,
        """
        SELECT s.rider_id,s.slot_no
        FROM restaurants r
        JOIN rider_locations l ON ST_DWithin(l.position,r.pickup,%s)
        JOIN rider_slots s ON s.rider_id=l.rider_id
        LEFT JOIN LATERAL (
            SELECT max(created_at) tried FROM offers
            WHERE order_id=%s AND rider_id=l.rider_id
        ) history ON true
        WHERE r.actor_id=%s AND l.seen_at>statement_timestamp()-interval '60 seconds'
        AND NOT EXISTS (
            SELECT 1 FROM offers o WHERE o.rider_id=s.rider_id AND o.slot_no=s.slot_no
            AND o.state IN ('PENDING','ACCEPTED')
        )
        ORDER BY tried NULLS FIRST, ST_Distance(l.position,r.pickup),s.rider_id,s.slot_no
        LIMIT 1 FOR UPDATE OF s SKIP LOCKED
    """,
        (int(os.getenv("DISPATCH_RADIUS_M", "5000")), order["id"], order["restaurant_id"]),
    )


async def schedule(conn, oid, offer=None):
    if offer:
        return await one(
            conn,
            """
            INSERT INTO outbox(order_id,offer_id,due_at) VALUES (%s,%s,%s) RETURNING id
        """,
            (oid, offer["id"], offer["expires_at"]),
        )
    # Under local supply pressure, give the oldest waiting orders more
    # frequent chances at released slots. Never widen the allowed radius.
    return await one(
        conn,
        """
        WITH waiting AS (
            SELECT o.id, row_number() OVER (ORDER BY o.ready_at,o.id) AS priority,
                   count(*) OVER () AS demand
            FROM orders o
            WHERE o.restaurant_id=(SELECT restaurant_id FROM orders WHERE id=%s)
              AND o.status='READY' AND NOT EXISTS (
                SELECT 1 FROM offers f WHERE f.order_id=o.id AND f.state IN ('PENDING','ACCEPTED')
              )
        )
        INSERT INTO outbox(order_id,due_at)
        SELECT id,clock_timestamp()+CASE
            WHEN demand<5 THEN interval '3 seconds'
            WHEN priority<=3 THEN interval '1 second'
            ELSE interval '5 seconds' END
        FROM waiting WHERE id=%s RETURNING id
    """,
        (oid, oid),
    )


async def match(conn, order):
    oid = order["id"]
    slot = await nearest(conn, order)
    if not slot:
        return await schedule(conn, oid)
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
    return await schedule(conn, oid, offer)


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
            return await schedule(conn, oid, live)
        await event(conn, oid, "EXPIRED", expired["rider_id"])
    elif live:
        return
    return await match(conn, order)


async def run(job_id):
    async with connect() as conn:
        follow_up = await process(conn, job_id)
    if follow_up:
        await publish(follow_up["id"])
