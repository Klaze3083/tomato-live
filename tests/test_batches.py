import asyncio

import pytest

from tests.helpers import accept, auth, ping, ready, seed, wait_offer


@pytest.mark.asyncio
async def test_shared_pickup(client, queue):
    actors = await seed(client, rider_capacity=2)
    rider, other = actors["riders"]
    await ping(client, rider)
    ids = []
    for key in ["one", "two"]:
        ids.append(await ready(client, actors, key))
        assert (await accept(client, rider, await wait_offer(client, rider))).is_success
    url = f"/api/riders/{rider['id']}/batches"
    assert (await client.get(url, headers=auth(other))).status_code == 403
    (pair,) = (await client.get(url, headers=auth(rider))).json()["batches"]
    assert set(pair["order_ids"]) == set(ids) and pair["detour_m"] == 0

    async def pickup(order_ids):
        return await client.post(
            url + "/pickup", headers=auth(rider), json={"order_ids": order_ids}
        )

    assert (await pickup([ids[0], ids[0]])).status_code == 409
    results = await asyncio.gather(pickup(ids), pickup(ids[::-1]))
    assert sorted(r.status_code for r in results) == [200, 409]
    for oid in ids:
        assert (await client.get("/api/orders/" + oid, headers=auth(rider))).json()[
            "status"
        ] == "PICKED_UP"


@pytest.mark.asyncio
async def test_reject_detour(client, queue):
    from db import connect

    actors = await seed(client, rider_capacity=2)
    rider = actors["riders"][0]
    await ping(client, rider)
    ids = []
    for key in ("A", "B"):
        ids.append(await ready(client, actors, key))
        assert (await accept(client, rider, await wait_offer(client, rider))).is_success
    async with connect() as conn:
        # Equal-distance destinations on opposite sides of pickup violate the detour bound.
        await conn.execute(
            """
            UPDATE orders o SET destination=ST_Project(r.pickup,200,
                CASE WHEN o.id=%s THEN pi() ELSE 0 END)
            FROM restaurants r WHERE r.actor_id=o.restaurant_id
        """,
            (ids[0],),
        )
    url = f"/api/riders/{rider['id']}/batches"
    assert (await client.get(url, headers=auth(rider))).json()["batches"] == []
    assert (
        await client.post(url + "/pickup", headers=auth(rider), json={"order_ids": ids})
    ).status_code == 409
