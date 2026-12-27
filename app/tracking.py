import asyncio
import json
import math
import time
from uuid import UUID

from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse

from app.errors import fail
from app.security import User
from db import connect, one, rows

router = APIRouter()
TERMINAL = ("DELIVERED", "CANCELLED")


async def snapshot(oid, customer, after=None):
    # One statement captures the order, location and event watermark consistently.
    async with connect() as conn:
        state = await one(
            conn,
            """
            SELECT o.id,o.status,o.total,o.paid,o.created_at,o.ready_at,a.rider_id,
                   (SELECT max(id) FROM order_events WHERE order_id=o.id) AS version,
                   ST_Y(l.position::geometry) lat, ST_X(l.position::geometry) lng, l.seen_at,
                   l.seen_at<=statement_timestamp()-interval '60 seconds' AS stale,
                   CASE WHEN o.status='PICKED_UP' THEN ST_Distance(l.position,o.destination)
                        ELSE ST_Distance(l.position,r.pickup)+ST_Distance(r.pickup,o.destination)
                   END AS meters
            FROM orders o JOIN restaurants r ON o.restaurant_id=r.actor_id
            LEFT JOIN offers a ON a.order_id=o.id AND a.state='ACCEPTED'
            LEFT JOIN rider_locations l ON a.rider_id=l.rider_id
            WHERE o.id=%s AND o.customer_id=%s
        """,
            (oid, customer),
        )
        if not state:
            fail(404, "NOT_FOUND", "Order not found.")
        events = []
        if after is not None and after < state["version"]:
            events = await rows(
                conn,
                """
                SELECT id,kind,status,rider_id,created_at FROM order_events
                WHERE order_id=%s AND id>%s AND id<=%s ORDER BY id
            """,
                (oid, after, state["version"]),
            )
    meters = state.pop("meters")
    eta = None
    if state["status"] == "DELIVERED":
        eta = 0
    elif meters is not None and not state["stale"]:
        eta = math.ceil(1.25 * meters * 3600 / 20000)
        if state["status"] == "READY":
            eta += 120
    state["eta_seconds"] = eta
    return state, events


def frame(kind, data, version=None):
    prefix = "" if version is None else f"id: {version}\n"
    return f"{prefix}event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"


async def stream(state, events, customer):
    start = heartbeat = time.monotonic()
    first = True
    previous = None
    while time.monotonic() - start < 240:
        for change in events:
            yield frame("order", change, change["id"])
        if state != previous:
            yield frame("snapshot" if first else "update", state, state["version"])
            first = False
        elif time.monotonic() - heartbeat >= 15:
            yield ": heartbeat\n\n"
            heartbeat = time.monotonic()
        if state["status"] in TERMINAL:
            return
        previous = state
        await asyncio.sleep(1)
        state, events = await snapshot(state["id"], customer, state["version"])


@router.get(
    "/api/orders/{id}/track",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def track(
    id: UUID,
    user: User,
    last_event_id: int | None = Header(default=None, ge=0, le=9223372036854775807),
):
    user.require("customer")
    state, events = await snapshot(id, user.id, last_event_id)
    return StreamingResponse(
        stream(state, events, user.id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )
