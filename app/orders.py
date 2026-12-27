from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header
from psycopg.types.json import Jsonb
from pydantic import Field

from app.errors import fail
from app.models import Input, Point
from app.security import User
from db import connect, one

router = APIRouter()
PRICES = {"meal": 100}


class Item(Input):
    item_id: Literal["meal"]
    quantity: int = Field(ge=1, le=100, strict=True)


class Order(Input):
    restaurant_id: UUID
    items: list[Item] = Field(min_length=1, max_length=100)
    delivery_location: Point


class Change(Input):
    status: Literal["ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]


async def event(conn, order_id, kind, rider=None):
    # Writers already hold the order lock, so IDs order commits for each order.
    await conn.execute(
        """
        INSERT INTO order_events(order_id,kind,status,rider_id)
        SELECT id,%s,status,%s FROM orders WHERE id=%s
    """,
        (kind, rider, order_id),
    )


async def locked(conn, order_id):
    order = await one(conn, "SELECT * FROM orders WHERE id=%s FOR UPDATE", (order_id,))
    if not order:
        fail(404, "NOT_FOUND", "Order not found.")
    return order


@router.post("/api/orders")
async def create(
    data: Order,
    user: User,
    key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=1, max_length=200, pattern=r"^\S+$")
    ],
):
    user.require("customer")
    body = data.model_dump(mode="json")
    total = sum(PRICES[item.item_id] * item.quantity for item in data.items)
    point = data.delivery_location
    async with connect() as conn:
        order = await one(
            conn,
            """
            INSERT INTO orders(customer_id,restaurant_id,idempotency_key,request,destination,total)
            SELECT %s,actor_id,%s,%s,ST_Point(%s,%s,4326)::geography,%s
            FROM restaurants WHERE actor_id=%s
            ON CONFLICT (customer_id,idempotency_key) DO NOTHING RETURNING id
        """,
            (user.id, key, Jsonb(body), point.lng, point.lat, total, data.restaurant_id),
        )
        if order:
            await event(conn, order["id"], "STATUS")
        else:
            order = await one(
                conn,
                """
                SELECT id, request, total FROM orders WHERE customer_id=%s AND idempotency_key=%s
            """,
                (user.id, key),
            )
            if not order:
                fail(404, "NOT_FOUND", "Restaurant not found.")
            if order["request"] != body:
                fail(409, "KEY_REUSED", "Key already used with another order.")
            total = order["total"]
        return dict(id=order["id"], status="PLACED", total=total)


@router.get("/api/orders/{id}")
async def get_order(id: UUID, user: User):
    async with connect() as conn:
        order = await one(
            conn,
            """
            SELECT o.id,o.status,o.total,o.paid,o.refund_required,o.restaurant_id,
                   o.request->'delivery_location' delivery_location,a.rider_id
            FROM orders o LEFT JOIN offers a ON a.order_id=o.id AND a.state='ACCEPTED'
            WHERE o.id=%s AND (%s OR %s=o.customer_id OR %s=o.restaurant_id OR %s=a.rider_id)
        """,
            (
                id,
                user.role == "admin",
                user.id if user.role == "customer" else None,
                user.id if user.role == "restaurant" else None,
                user.id if user.role == "rider" else None,
            ),
        )
        if not order:
            fail(404, "NOT_FOUND", "Order not found.")
        return order


@router.post("/api/orders/{id}/status")
async def change(id: UUID, data: Change, user: User):
    target = data.status
    job = None
    async with connect() as conn:
        order = await locked(conn, id)
        current = order["status"]
        if target == "CANCELLED":
            allowed = ("PLACED", "ACCEPTED", "READY")
            if user.role == "customer":
                user.require("customer", order["customer_id"])
                allowed = ("PLACED",)
            elif user.role != "admin":
                user.require("restaurant", order["restaurant_id"])
        elif target in ("ACCEPTED", "READY"):
            user.require("restaurant", order["restaurant_id"])
            allowed = ("PLACED",) if target == "ACCEPTED" else ("ACCEPTED",)
            if not order["paid"]:
                fail(409, "UNPAID", "Payment required.")
        else:
            user.require("rider")
            if not await one(
                conn,
                """
                SELECT id FROM offers WHERE order_id=%s AND rider_id=%s AND state='ACCEPTED'
            """,
                (id, user.id),
            ):
                fail(403, "UNASSIGNED", "Only the assigned rider can do that.")
            allowed = ("READY",) if target == "PICKED_UP" else ("PICKED_UP",)
        if current not in allowed:
            fail(409, "TRANSITION", "Illegal order transition.")
        await conn.execute("UPDATE orders SET status=%s WHERE id=%s", (target, id))
        await event(conn, id, "STATUS")
        if target == "READY":
            await conn.execute("UPDATE orders SET ready_at=clock_timestamp() WHERE id=%s", (id,))
            job = await one(conn, "INSERT INTO outbox(order_id) VALUES (%s) RETURNING id", (id,))
        if target in ("DELIVERED", "CANCELLED"):
            await conn.execute(
                """
                UPDATE offers SET state=%s,released_at=clock_timestamp()
                WHERE order_id=%s AND state IN ('PENDING','ACCEPTED')
            """,
                (target, id),
            )
    if job:
        from app.outbox import publish

        await publish(job["id"])
    return dict(id=id, status=target, total=order["total"])
