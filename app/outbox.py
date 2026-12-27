import asyncio
import logging
import os
import secrets
from uuid import UUID

from fastapi import APIRouter, Header
from pydantic import BaseModel
from vercel.queue import DuplicateIdempotencyKeyError, Topic

from app.errors import fail
from db import connect, one, rows
from queues.publisher import send

router = APIRouter()


class Job(BaseModel):
    id: UUID


dispatch = Topic[Job]("tomato-dispatch")


async def publish(job_id):
    # Never hold a transaction over a network send. Cron can repeat this safely.
    try:
        async with connect() as conn:
            job = await one(
                conn,
                """
                SELECT greatest(0,ceil(extract(epoch FROM due_at-clock_timestamp())))::int delay
                FROM outbox WHERE id=%s AND published_at IS NULL AND processed_at IS NULL
            """,
                (job_id,),
            )
        if not job:
            return False
        try:
            async with asyncio.timeout(5):
                await send(
                    dispatch, Job(id=job_id), delay=job["delay"], idempotency_key=str(job_id)
                )
        except DuplicateIdempotencyKeyError:
            pass
        async with connect() as conn:
            await conn.execute(
                "UPDATE outbox SET published_at=clock_timestamp() WHERE id=%s", (job_id,)
            )
        return True
    except Exception as exc:  # noqa: BLE001 - preserve the committed outbox for Cron
        logging.getLogger(__name__).warning(
            "Outbox %s needs recovery (%s)", job_id, type(exc).__name__
        )
        return False


@router.post("/_internal/recover", include_in_schema=False)
async def recover(authorization: str = Header(default="")):
    token = os.getenv("OUTBOX_RECOVERY_TOKEN", "")
    if len(token) < 32 or not secrets.compare_digest(
        authorization.encode(), ("Bearer " + token).encode()
    ):
        fail(404, "NOT_FOUND", "Not found.")
    async with connect() as conn:
        batch = await rows(
            conn,
            """
            SELECT id FROM outbox WHERE processed_at IS NULL AND published_at IS NULL
            AND created_at < clock_timestamp()-interval '5 seconds' ORDER BY created_at LIMIT 50
        """,
        )
    sent = await asyncio.gather(*(publish(row["id"]) for row in batch))
    return {"published": sum(sent)}
