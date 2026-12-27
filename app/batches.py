"""Optional shared pickup for two accepted orders. Each keeps its reserved slot."""

from uuid import UUID

from fastapi import APIRouter
from pydantic import Field

from app.errors import fail
from app.models import Input
from app.orders import event
from app.security import User
from db import connect, rows

router = APIRouter(prefix="/api/riders")


class Pair(Input):
    order_ids: list[UUID] = Field(min_length=2, max_length=2)


async def routes(conn, rider):
    # Visit the nearer customer first. Limit both separation and extra travel
    # for the second customer. Geography distances are in metres.
    return await rows(
        conn,
        """
        WITH trips AS (
            SELECT o.id,o.restaurant_id,o.destination,
                   ST_Distance(r.pickup,o.destination) direct
            FROM offers f JOIN orders o ON f.order_id=o.id
            JOIN restaurants r ON o.restaurant_id=r.actor_id
            WHERE f.rider_id=%s AND f.state='ACCEPTED' AND o.status='READY'
        ), pairs AS (
            SELECT a.id first_id,b.id second_id,a.restaurant_id,b.direct,
                   ST_Distance(a.destination,b.destination) gap,a.direct first_leg
            FROM trips a JOIN trips b ON a.restaurant_id=b.restaurant_id
            WHERE (a.direct,a.id)<(b.direct,b.id)
        )
        SELECT ARRAY[first_id,second_id] AS order_ids, restaurant_id,
               first_leg+gap AS route_m, greatest(first_leg+gap-direct,0) AS detour_m
        FROM pairs WHERE gap<=500 AND first_leg+gap<=1.2*direct
        ORDER BY detour_m,route_m
    """,
        (rider,),
    )


@router.get("/{id}/batches")
async def batches(id: UUID, user: User):
    user.require("rider", id)
    async with connect() as conn:
        return {"batches": await routes(conn, id)}


@router.post("/{id}/batches/pickup")
async def pickup(id: UUID, data: Pair, user: User):
    user.require("rider", id)
    async with connect() as conn:
        # Consistent order prevents overlapping pair requests from deadlocking.
        held = await rows(
            conn,
            """
            SELECT o.id FROM orders o JOIN offers f ON f.order_id=o.id
            WHERE o.id=ANY(%s) AND f.rider_id=%s AND f.state='ACCEPTED'
            ORDER BY o.id FOR UPDATE OF o
        """,
            (data.order_ids, id),
        )
        if len(held) != 2:
            fail(409, "INCOMPATIBLE_BATCH", "Both orders must be assigned to this rider.")
        for pair in await routes(conn, id):
            if set(pair["order_ids"]) == set(data.order_ids):
                await conn.execute(
                    "UPDATE orders SET status='PICKED_UP' WHERE id=ANY(%s)", (data.order_ids,)
                )
                for oid in data.order_ids:
                    await event(conn, oid, "STATUS", id)
                return pair | {"status": "PICKED_UP"}
        fail(409, "INCOMPATIBLE_BATCH", "Both orders must still be eligible for shared pickup.")
