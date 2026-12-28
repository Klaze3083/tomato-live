import asyncio
import os

import pytest

from app.dispatch import process
from db import connect, one, rows
from tests.helpers import accept, auth, ping, ready, seed, status, wait_offer
from tools.tomato_sim import CENTER

pytestmark = pytest.mark.asyncio


async def test_delivery(client, queue):
    a = await seed(client, riders=4)
    stale, winner, far, _outside = a["riders"]
    for i, r in enumerate(a["riders"]):
        await ping(client, r, CENTER | {"lat": CENTER["lat"] + [0, 0.001, 0.002, 1][i]})
    async with connect() as conn:
        await conn.execute(
            "UPDATE rider_locations SET seen_at=clock_timestamp()-interval '60s' WHERE rider_id=%s",
            (stale["id"],),
        )
    url = f"/api/riders/{winner['id']}"
    assert (
        await client.post(url + "/location", json=CENTER, headers=auth(stale))
    ).status_code == 403
    assert (await client.get(url + "/offers", headers=auth(far))).status_code == 403
    assert (
        await client.post(url + "/location", json=dict(lat=91, lng=0), headers=auth(winner))
    ).status_code == 422
    oid = await ready(client, a)
    offer = await wait_offer(client, winner)
    assert (await status(client, oid, winner, "PICKED_UP")).status_code == 403
    assert (await accept(client, far, offer)).status_code == 404
    results = await asyncio.gather(*(accept(client, winner, offer) for _ in range(5)))
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409, 409]
    assert (await status(client, oid, winner, "DELIVERED")).status_code == 409
    assert (await status(client, oid, winner, "PICKED_UP")).is_success
    assert (await status(client, oid, a["restaurants"][0], "CANCELLED")).status_code == 409
    assert (await status(client, oid, winner, "DELIVERED")).is_success
    async with connect() as conn:
        assert (await one(conn, "SELECT released_at FROM offers"))["released_at"]


async def worker(job):
    async with connect() as conn:
        return await process(conn, job)


async def jobs(count):
    # Emulate a crash immediately after the READY transaction committed.
    async with connect() as conn:
        return await rows(
            conn,
            """
            WITH customer AS (SELECT id FROM actors WHERE role='customer' LIMIT 1),
                 new_orders AS (
                INSERT INTO orders(customer_id,restaurant_id,idempotency_key,request,destination,total,status,paid,ready_at)
                SELECT id,actor_id,i::text,'{}',pickup,100,'READY',true,
                       statement_timestamp()+i*interval '1 microsecond'
                FROM customer,restaurants,generate_series(1,%s) i RETURNING id
            )
            INSERT INTO outbox(order_id) SELECT id FROM new_orders RETURNING id,order_id
        """,
            (count,),
        )


@pytest.mark.parametrize("capacity", [1, 2])
async def test_contention(client, capacity):
    a = await seed(client, restaurants=1, riders=1, rider_capacity=capacity)
    await ping(client, a["riders"][0])
    batch = await jobs(10)
    async with connect() as conn:
        duplicate = await one(
            conn, "INSERT INTO outbox(order_id) VALUES(%s) RETURNING id", (batch[0]["order_id"],)
        )
    await asyncio.gather(*(worker(j["id"]) for j in batch + batch + [duplicate]))
    async with connect() as conn:
        offers = await rows(conn, "SELECT order_id FROM offers")
        assert len(offers) == len(set(o["order_id"] for o in offers)) == capacity
        assert (await one(conn, "SELECT count(*) n FROM outbox WHERE processed_at IS NULL"))[
            "n"
        ] == 10


async def test_expiry(client):
    a = await seed(client, restaurants=1)
    first, second = a["riders"]
    await ping(client, first)
    await ping(client, second, CENTER | {"lat": 30.965})
    (job,) = await jobs(1)
    timer = await worker(job["id"])
    early = await worker(timer["id"])
    offer = await wait_offer(client, first)
    async with connect() as conn:
        await conn.execute("UPDATE offers SET created_at=clock_timestamp()-interval '29.8 seconds'")
        blocked = asyncio.create_task(accept(client, first, offer))
        await asyncio.sleep(0.35)
        assert not blocked.done()
    assert (await blocked).status_code == 409
    await asyncio.gather(worker(early["id"]), worker(early["id"]))
    replacement = await wait_offer(client, second)
    assert (await accept(client, second, replacement)).is_success
    async with connect() as conn:
        stale = await one(conn, "SELECT id FROM outbox WHERE processed_at IS NULL")
    await worker(stale["id"])
    async with connect() as conn:
        assert [
            o["state"] for o in await rows(conn, "SELECT state FROM offers ORDER BY created_at")
        ] == ["EXPIRED", "ACCEPTED"]


async def test_recovery(client, queue):
    a = await seed(client, restaurants=1)
    await ping(client, a["riders"][0])
    await jobs(1)
    async with connect() as conn:
        await conn.execute("UPDATE outbox SET created_at=clock_timestamp()-interval '6 seconds'")
    url = "/_internal/recover"
    assert (await client.post(url)).status_code == 404
    headers = auth(dict(token=os.environ["OUTBOX_RECOVERY_TOKEN"]))
    assert (await client.post(url, headers=headers)).json()["published"] == 1
    await wait_offer(client, a["riders"][0])
    assert (await client.post(url, headers=headers)).json()["published"] == 0


async def test_outside_radius_and_surge(client):
    a = await seed(client, restaurants=1)
    await ping(client, a["riders"][0], CENTER | {"lng": 77.5})
    batch = await jobs(6)
    for j in batch:
        await worker(j["id"])
    async with connect() as conn:
        assert not await one(conn, "SELECT * FROM offers")
        delays = await rows(
            conn,
            """
            SELECT round(extract(epoch FROM j.due_at-j.created_at))::int AS seconds
            FROM outbox j JOIN orders o ON o.id=j.order_id
            WHERE j.processed_at IS NULL ORDER BY o.ready_at,o.id
        """,
        )
        assert [d["seconds"] for d in delays] == [1, 1, 1, 5, 5, 5]


@pytest.mark.parametrize("capacity", [1, 5])
async def test_surge_matches_scarce_slots_to_older_orders(client, capacity):
    actors = await seed(client, restaurants=1, riders=1, rider_capacity=capacity)
    rider = actors["riders"][0]
    await ping(client, rider)
    await jobs(5)
    async with connect() as conn:
        pending = await rows(
            conn,
            """
            SELECT j.id,j.order_id FROM outbox j JOIN orders o ON o.id=j.order_id
            ORDER BY o.ready_at,o.id
            """,
        )
    oldest, *newer = pending
    await worker(newer[-1]["id"])
    async with connect() as conn:
        offers = await rows(conn, "SELECT order_id FROM offers")
    assert offers == ([{"order_id": newer[-1]["order_id"]}] if capacity == 5 else [])
    await worker(oldest["id"])
    async with connect() as conn:
        assert await one(conn, "SELECT id FROM offers WHERE order_id=%s", (oldest["order_id"],))


async def test_surge_racing_jobs_preserve_two_oldest_slots(client):
    actors = await seed(client, restaurants=1, riders=1, rider_capacity=2)
    await ping(client, actors["riders"][0])
    await jobs(10)
    async with connect() as conn:
        pending = await rows(
            conn,
            """
            SELECT j.id,j.order_id FROM outbox j JOIN orders o ON o.id=j.order_id
            ORDER BY o.ready_at,o.id
            """,
        )
    await asyncio.gather(*(worker(job["id"]) for job in reversed(pending)))
    async with connect() as conn:
        offers = await rows(conn, "SELECT order_id FROM offers")
    assert {o["order_id"] for o in offers} == {o["order_id"] for o in pending[:2]}


async def test_accept_vs_cancel(client, queue):
    a = await seed(client)
    rider = a["riders"][0]
    await ping(client, rider)
    oid = await ready(client, a)
    offer = await wait_offer(client, rider)
    accepted, cancelled = await asyncio.gather(
        accept(client, rider, offer), status(client, oid, a["restaurants"][0], "CANCELLED")
    )
    assert accepted.status_code in (200, 409) and cancelled.is_success
    async with connect() as conn:
        assert (await one(conn, "SELECT state FROM offers"))["state"] == "CANCELLED"
        assert not await one(conn, "SELECT id FROM offers WHERE released_at IS NULL")


async def test_expiry_vs_accept(client):
    a = await seed(client, restaurants=1)
    rider, other = a["riders"]
    await ping(client, rider)
    await ping(client, other, CENTER | {"lat": 30.965})
    (job,) = await jobs(1)
    timer = await worker(job["id"])
    offer = await wait_offer(client, rider)
    async with connect() as conn:
        await conn.execute("UPDATE offers SET created_at=clock_timestamp()-interval '30 seconds'")
    accepted, _ = await asyncio.gather(accept(client, rider, offer), worker(timer["id"]))
    assert accepted.status_code == 409
    assert await wait_offer(client, other) != offer


async def test_database_guards(client):
    from psycopg.errors import ForeignKeyViolation, UniqueViolation

    a = await seed(client, restaurants=1)
    first, second = await jobs(2)
    rider, other = [r["id"] for r in a["riders"]]
    insert = "INSERT INTO offers(order_id,rider_id,slot_no) VALUES (%s,%s,%s)"
    async with connect() as conn:
        await conn.execute(insert, (first["order_id"], rider, 1))
    for error, values in [
        (UniqueViolation, (first["order_id"], other, 1)),
        (UniqueViolation, (second["order_id"], rider, 1)),
        (ForeignKeyViolation, (second["order_id"], other, 2)),
    ]:
        with pytest.raises(error):
            async with connect() as conn:
                await conn.execute(insert, values)
