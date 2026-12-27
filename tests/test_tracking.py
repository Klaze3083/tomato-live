import json

import pytest

from app.tracking import snapshot
from db import connect
from tests.helpers import accept, auth, ping, ready, seed, status, wait_offer
from tools.tomato_sim import create_body

pytestmark = pytest.mark.asyncio


async def test_tracking(client, queue):
    a = await seed(client)
    customer, other = a["customers"]
    rider = a["riders"][0]
    await ping(client, rider)
    oid = await ready(client, a)
    url = f"/api/orders/{oid}/track"
    assert (await client.get(url, headers=auth(other))).status_code == 404
    assert (await client.get(url, headers=auth(rider))).status_code == 403

    async def read():
        return (await snapshot(oid, customer["id"]))[0]

    assert (await read())["eta_seconds"] is None
    offer = await wait_offer(client, rider)
    assert (await accept(client, rider, offer)).is_success
    before = await read()
    assert before["eta_seconds"] > 120
    await status(client, oid, rider, "PICKED_UP")
    pickup = await read()
    assert 0 < pickup["eta_seconds"] < before["eta_seconds"]
    await ping(client, rider, create_body(a["restaurants"][0]["id"], 0)["delivery_location"])
    assert (await read())["eta_seconds"] == 0
    async with connect() as conn:
        await conn.execute(
            "UPDATE rider_locations SET seen_at=clock_timestamp()-interval '60 seconds'"
        )
    stale = await read()
    assert stale["stale"] and stale["eta_seconds"] is None
    await status(client, oid, rider, "DELIVERED")
    response = await client.get(
        url, headers=auth(customer) | {"Last-Event-ID": str(before["version"])}
    )
    assert response.headers["content-type"].startswith("text/event-stream")
    frames = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert [f["status"] for f in frames] == ["PICKED_UP", "DELIVERED", "DELIVERED"]
    assert frames[-1]["eta_seconds"] == 0
