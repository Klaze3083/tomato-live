import asyncio

import pytest

from db import connect
from tools.tomato_sim import CENTER


@pytest.mark.asyncio
async def test_pool_overload_and_recovery(client):
    async def request():
        return await client.post("/api/eval/actors", json={"near": CENTER})

    # Hold both connections while the queue fills. No request should open a third.
    async with connect(), connect():
        burst = [asyncio.create_task(request()) for _ in range(65)]
        done, waiting = await asyncio.wait(burst, timeout=2, return_when=asyncio.FIRST_COMPLETED)
        assert len(waiting) == 64
        response = done.pop().result()
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "UNAVAILABLE"
    assert all(response.status_code == 200 for response in await asyncio.gather(*waiting))
    assert (await request()).status_code == 200
