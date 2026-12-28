import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse, StreamingResponse

from app import (
    batches,
    errors,
    eval,
    orders,
    outbox,
    payments,
    riders,
    support,
    tracking,
)
from db import close_pool, connect
from queues.probe import Probe, probes
from queues.publisher import send


@asynccontextmanager
async def lifespan(app):
    yield
    await close_pool()


app = FastAPI(title="Tomato Live", version="0.1.0", lifespan=lifespan)
errors.install(app)
app.include_router(eval.router)
app.include_router(orders.router)
app.include_router(payments.router)
app.include_router(outbox.router)
app.include_router(riders.router)
app.include_router(tracking.router)
app.include_router(support.router)
app.include_router(batches.router)


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse("/docs")


@app.get("/health")
async def health():
    return {"status": "up", "scope": "http"}


def require_probe(authorization: str = Header(default="")):
    token = os.getenv("PROBE_TOKEN", "")
    if (
        os.getenv("VERCEL_ENV") == "production"
        or len(token) < 32
        or not secrets.compare_digest(authorization.encode(), ("Bearer " + token).encode())
    ):
        raise HTTPException(status_code=404, detail="Not found")


@app.post("/_probe/start", dependencies=[Depends(require_probe)], include_in_schema=False)
async def start():
    probe_id = uuid4()
    async with connect() as conn:
        await conn.execute("INSERT INTO tomato.probes (id) VALUES (%s)", (probe_id,))
    for kind, delay in (("immediate", 0), ("delayed", 30)):
        await send(
            probes,
            Probe(probe_id=probe_id, kind=kind),
            delay=delay,
            idempotency_key=f"probe-{probe_id}-{kind}",
        )
    return {"probe_id": str(probe_id)}


async def read_times(probe_id: UUID):
    async with connect() as conn:
        result = await conn.execute(
            """SELECT round(extract(epoch FROM immediate_at - started_at)::numeric, 3)::float8 AS immediate_s,
                      round(extract(epoch FROM delayed_at - started_at)::numeric, 3)::float8 AS delayed_s
               FROM tomato.probes WHERE id = %s""",
            (probe_id,),
        )
        return await result.fetchone()


@app.get("/_probe/{probe_id}", dependencies=[Depends(require_probe)], include_in_schema=False)
async def watch(probe_id: UUID):
    row = await read_times(probe_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")

    async def stream():
        started = time.monotonic()
        snapshot = row
        while time.monotonic() - started < 75:
            yield "event: probe\ndata: " + json.dumps(snapshot) + "\n\n"
            if all(value is not None for value in snapshot.values()):
                return
            await asyncio.sleep(1)
            snapshot = await read_times(probe_id)
            if snapshot is None:
                return

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform"},
    )
