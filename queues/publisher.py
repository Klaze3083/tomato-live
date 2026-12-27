"""Use the hosted SDK by default. Only the local runner sets a development client."""

import vercel.queue

local_client = None


async def send(topic, message, **options):
    sender = local_client or vercel.queue
    return await sender.send(topic, message, **options)
