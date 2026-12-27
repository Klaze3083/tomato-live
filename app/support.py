import json
import os
import re
from uuid import UUID

from fastapi import APIRouter
from openai import AsyncOpenAI, OpenAIError
from psycopg.types.json import Jsonb
from pydantic import Field

from app.errors import fail
from app.models import Input
from app.security import User
from app.tracking import snapshot
from db import connect, one, rows

router = APIRouter()
TOOLS = {
    "get_order_status": "Read the order's status, last rider position and estimated arrival.",
    "get_delay_reason": "Explain delays, late delivery or waiting using recorded order events.",
}


class Question(Input):
    order_id: UUID
    question: str = Field(min_length=1, max_length=500)


async def authorize_and_limit(oid, customer):
    async with connect() as conn:
        if not await one(
            conn, "SELECT id FROM orders WHERE id=%s AND customer_id=%s", (oid, customer)
        ):
            fail(404, "NOT_FOUND", "Order not found.")
        allowed = await one(
            conn,
            """
            INSERT INTO support_limits AS s VALUES (%s,date_trunc('minute',statement_timestamp()),1)
            ON CONFLICT(customer_id) DO UPDATE SET window_start=excluded.window_start,
                requests=CASE WHEN s.window_start=excluded.window_start THEN s.requests+1 ELSE 1 END
            WHERE s.requests<10 OR s.window_start<>excluded.window_start RETURNING requests
        """,
            (customer,),
        )
        if not allowed:
            fail(429, "RATE_LIMIT", "Ten support questions per minute. Try again next minute.")


async def choose(question):
    model = os.getenv("OPENAI_MODEL")
    if model and os.getenv("OPENAI_API_KEY"):
        try:
            async with AsyncOpenAI(timeout=4, max_retries=0) as provider:
                result = await provider.chat.completions.create(
                    model=model,
                    store=False,
                    tool_choice="required",
                    parallel_tool_calls=False,
                    messages=[
                        {
                            "role": "system",
                            "content": "Choose the relevant order tool. "
                            "The server has authorized and bound the order. Never request an ID.",
                        },
                        {"role": "user", "content": question},
                    ],
                    tools=[
                        {
                            "type": "function",
                            "function": {
                                "name": name,
                                "description": description,
                                "strict": True,
                                "parameters": {
                                    "type": "object",
                                    "properties": {},
                                    "required": [],
                                    "additionalProperties": False,
                                },
                            },
                        }
                        for name, description in TOOLS.items()
                    ],
                )
            calls = result.choices[0].message.tool_calls
            if calls and len(calls) == 1 and calls[0].type == "function":
                call = calls[0].function
                if call.name in TOOLS and json.loads(call.arguments) == {}:
                    return call.name, "model"
        except (OpenAIError, IndexError, ValueError, TypeError):
            pass
    delay = re.search(r"\b(why|late|delays?|delayed|waiting)\b", question, re.I)
    return ("get_delay_reason" if delay else "get_order_status"), "fallback"


async def get_order_status(oid, customer):
    state, _ = await snapshot(oid, customer)
    answer = f"Your order is {state['status']}."
    if state["stale"]:
        answer += " The rider's last location is stale."
    if state["eta_seconds"] is not None:
        answer += f" Estimated time remaining: {state['eta_seconds']} seconds."
    elif state["status"] != "CANCELLED":
        answer += " No current arrival estimate is available."
    return {"order": state, "answer": answer}


async def get_delay_reason(oid, customer):
    state, _ = await snapshot(oid, customer)
    async with connect() as conn:
        evidence = await one(
            conn,
            """
            SELECT count(*) FILTER (WHERE kind='EXPIRED') expired_offers
            FROM order_events WHERE order_id=%s AND id<=%s
        """,
            (oid, state["version"]),
        )
        evidence.update(status=state["status"], version=state["version"], stale=state["stale"])
        code, reason = "UNKNOWN", "There is no confirmed reason for a delay."
        if state["stale"]:
            code, reason = "STALE_GPS", "The rider has not sent a location for at least 60 seconds."
        elif evidence["expired_offers"] and state["status"] == "READY" and not state["rider_id"]:
            code, reason = "OFFER_EXPIRED", "An offer expired without acceptance. Awaiting a rider."
        elif state["status"] == "PLACED" and not state["paid"]:
            code, reason = (
                "PAYMENT_PENDING",
                "Payment has not been confirmed. Acceptance requires payment.",
            )
        await conn.execute(
            "INSERT INTO delay_reports(order_id,code,evidence) VALUES (%s,%s,%s)",
            (oid, code, Jsonb(evidence)),
        )
    return dict(order=state, delay_code=code, evidence=evidence, answer=reason)


@router.post("/api/support/ask")
async def ask(data: Question, user: User):
    user.require("customer")
    await authorize_and_limit(data.order_id, user.id)
    name, source = await choose(data.question)
    tool = {"get_order_status": get_order_status, "get_delay_reason": get_delay_reason}[name]
    result = await tool(data.order_id, user.id)
    return dict(tool=name, source=source, **result)


@router.get("/api/admin/delays")
async def reports(user: User):
    user.require("admin")
    async with connect() as conn:
        return {
            "reports": await rows(conn, "SELECT * FROM delay_reports ORDER BY id DESC LIMIT 100")
        }
