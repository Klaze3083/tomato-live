"""Loopback server with Vercel Queue SDK's embedded development service."""

import asyncio

import uvicorn
from vercel.queue.embedded import embedded_queue_service

from main import app
from queues import dispatch as dispatch  # Register subscriber with the SDK.
from queues import publisher


async def run():
    async with embedded_queue_service() as service:
        publisher.local_client = service.get_async_client()
        config = uvicorn.Config(app, host="127.0.0.1", port=8080, access_log=False)
        await uvicorn.Server(config).serve()


if __name__ == "__main__":
    asyncio.run(run())
