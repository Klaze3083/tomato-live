from uuid import UUID

from fastapi import APIRouter

from app.errors import fail
from app.models import Point
from app.orders import event, locked
from app.security import User
from db import connect, one, rows

router = APIRouter(prefix="/api/riders")


@router.post("/{id}/location")
async def location(id: UUID, data: Point, user: User):
    user.require("rider", id)
    async with connect() as conn:
        return await one(
            conn,
            """
            INSERT INTO rider_locations(rider_id,position)
            VALUES (%s,ST_Point(%s,%s,4326)::geography)
            ON CONFLICT(rider_id) DO UPDATE
            SET position=excluded.position, seen_at=clock_timestamp()
            RETURNING rider_id,seen_at
        """,
            (id, data.lng, data.lat),
        )


@router.get("/{id}/offers")
async def offers(id: UUID, user: User):
    user.require("rider", id)
    async with connect() as conn:
        return {
            "offers": await rows(
                conn,
                """
            SELECT id offer_id,order_id,expires_at FROM offers
            WHERE rider_id=%s AND state='PENDING' AND expires_at>clock_timestamp()
            ORDER BY created_at
        """,
                (id,),
            )
        }


@router.post("/{id}/offers/{offerId}/accept")
async def accept(id: UUID, offerId: UUID, user: User):
    user.require("rider", id)
    async with connect() as conn:
        offer = await one(
            conn, "SELECT order_id FROM offers WHERE id=%s AND rider_id=%s", (offerId, id)
        )
        if not offer:
            fail(404, "NOT_FOUND", "Offer not found.")
        oid = offer["order_id"]
        order = await locked(conn, oid)
        await conn.execute("SELECT id FROM offers WHERE id=%s FOR UPDATE", (offerId,))
        await conn.execute(
            "SELECT rider_id FROM rider_locations WHERE rider_id=%s FOR SHARE", (id,)
        )
        # Capture a single instant AFTER all waits, including a racing cancellation.
        accepted = await one(
            conn,
            """
            WITH instant AS MATERIALIZED (SELECT clock_timestamp() AS t)
            UPDATE offers SET state='ACCEPTED', accepted_at=t
            FROM instant, rider_locations l
            WHERE offers.id=%s AND state='PENDING' AND %s AND expires_at>t
              AND l.rider_id=offers.rider_id AND l.seen_at>t-interval '60 seconds'
            RETURNING offers.order_id,offers.id offer_id,accepted_at
        """,
            (offerId, order["status"] == "READY"),
        )
        if not accepted:
            fail(409, "OFFER_UNAVAILABLE", "Offer inactive, expired or rider offline.")
        await event(conn, oid, "ASSIGNED", id)
        return accepted
