import asyncio

import pytest

from db import connect, one
from tests.helpers import auth, pay, post_order, seed, status

pytestmark = pytest.mark.asyncio


async def test_concurrent_create_and_ownership(client):
    a = await seed(client)
    responses = await asyncio.gather(*(post_order(client, a) for _ in range(20)))
    order = responses[0].json()
    assert order["total"] == 100 and all(r.json() == order for r in responses)
    assert (await post_order(client, a, quantity=2)).status_code == 409
    async with connect() as conn:
        assert (await one(conn, "SELECT count(*) n FROM order_events"))["n"] == 1
    url = "/api/orders/" + order["id"]
    assert (await client.get(url)).status_code == 401
    for actor in (a["customers"][1], a["restaurants"][1], a["riders"][0]):
        assert (await client.get(url, headers=auth(actor))).status_code == 404
    assert (await status(client, order["id"], a["customers"][0], "CANCELLED")).is_success
    assert (await post_order(client, a)).json() == order
    assert (await pay(client, order["id"])).status_code == 409


async def test_payment_gate_and_replay(client):
    a = await seed(client)
    oid = (await post_order(client, a)).json()["id"]
    owner, other = a["restaurants"]
    assert (await status(client, oid, other, "ACCEPTED")).status_code == 403
    assert (await status(client, oid, owner, "ACCEPTED")).status_code == 409
    for offset in (-301, 320):
        assert (await pay(client, oid, offset=offset)).status_code == 401
    assert (await pay(client, oid, alter=True)).status_code == 401
    assert (await pay(client, oid, amount=101)).status_code == 409
    replies = await asyncio.gather(pay(client, oid), pay(client, oid))
    assert sorted(r.status_code for r in replies) == [200, 409]
    assert (await pay(client, oid, event_id="new")).status_code == 409
    second = (await post_order(client, a, "second")).json()["id"]
    assert (await pay(client, second)).status_code == 409
    assert (await status(client, oid, owner, "READY")).status_code == 409
    assert (await status(client, oid, owner, "ACCEPTED")).is_success
    assert (await status(client, oid, a["customers"][0], "CANCELLED")).status_code == 409
    assert (await status(client, oid, owner, "CANCELLED")).is_success
    detail = await client.get("/api/orders/" + oid, headers=auth(owner))
    assert detail.json()["refund_required"]
