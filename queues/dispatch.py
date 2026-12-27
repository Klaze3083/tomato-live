from vercel.queue import subscribe

from app.dispatch import run
from app.outbox import Job, dispatch


@subscribe(topic=dispatch, consumer_group="rider-matching", retry_after=2, max_concurrency=8)
async def handle(job: Job) -> None:
    await run(job.id)
