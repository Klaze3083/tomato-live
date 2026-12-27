"""No connections, environment lookups or network calls at import time."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from vercel.queue import Topic, subscribe

from db import connect


class Probe(BaseModel):
    probe_id: UUID
    kind: Literal["immediate", "delayed"]


probes = Topic[Probe]("tomato-probes")


@subscribe(topic=probes, consumer_group="probe-writer", retry_after=2, max_concurrency=4)
async def record_delivery(event: Probe) -> None:
    # The first committed delivery wins, even when the message is retried.
    sql = (
        "UPDATE tomato.probes SET immediate_at = clock_timestamp() "
        "WHERE id = %s AND immediate_at IS NULL"
        if event.kind == "immediate" else
        "UPDATE tomato.probes SET delayed_at = clock_timestamp() "
        "WHERE id = %s AND delayed_at IS NULL"
    )
    async with connect() as conn:
        await conn.execute(sql, (event.probe_id,))
