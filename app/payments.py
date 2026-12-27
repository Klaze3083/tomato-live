import hmac
import os
import re
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Header, Request
from pydantic import BaseModel, Field, ValidationError

from app.errors import fail
from app.orders import event, locked
from db import connect, one

router = APIRouter()


class Amount(BaseModel):
    order_id: UUID
    amount: int = Field(gt=0, strict=True)


class Payment(BaseModel):
    id: str = Field(min_length=1, max_length=200, pattern=r"^\S+$")
    type: Literal["payment.succeeded"]
    data: Amount


@router.post(
    "/api/payments/webhook",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "example": {
                        "id": "event-01",
                        "type": "payment.succeeded",
                        "data": {"order_id": "00000000-0000-4000-8000-000000000000", "amount": 100},
                    }
                }
            },
        }
    },
)
async def payment(request: Request, x_signature: str = Header()):
    secret = os.getenv("PAYMENT_WEBHOOK_SECRET")
    if not secret or secret == os.getenv("JWT_SECRET"):
        fail(503, "CONFIGURATION", "Payments unavailable.")
    raw = await request.body()
    match = re.fullmatch(r"t=([0-9]{1,12}),v1=([a-fA-F0-9]{64})", x_signature)
    if not match or abs(int(time.time()) - int(match[1])) > 300:
        fail(401, "SIGNATURE", "Invalid or stale signature.")
    digest = hmac.digest(secret.encode(), match[1].encode() + b"." + raw, "sha256")
    if not hmac.compare_digest(digest, bytes.fromhex(match[2])):
        fail(401, "SIGNATURE", "Invalid signature.")
    try:
        data = Payment.model_validate_json(raw)
    except ValidationError:
        fail(422, "INVALID_EVENT", "Invalid payment event.")
    oid = data.data.order_id
    async with connect() as conn:
        order = await locked(conn, oid)
        if order["paid"] or order["status"] != "PLACED" or order["total"] != data.data.amount:
            fail(409, "PAYMENT_CONFLICT", "Check order state, amount and prior payment.")
        if not await one(
            conn,
            """
            INSERT INTO payment_events VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING order_id
        """,
            (data.id, oid),
        ):
            fail(409, "REPLAY", "Event already used.")
        await conn.execute("UPDATE orders SET paid=true WHERE id=%s", (oid,))
        await event(conn, oid, "PAID")
    return {"order_id": oid, "paid": True}
