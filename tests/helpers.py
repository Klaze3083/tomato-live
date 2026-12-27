from tools.tomato_sim import CENTER


def auth(actor):
    return {"Authorization": "Bearer " + actor["token"]}


async def seed(client, **counts):
    body = dict(near=CENTER, customers=2, restaurants=2, riders=2, rider_capacity=1)
    response = await client.post("/api/eval/actors", json=body | counts)
    assert response.status_code == 200
    return response.json()


async def post_order(client, actors, key="first", quantity=1):
    from tools.tomato_sim import create_body

    body = create_body(actors["restaurants"][0]["id"], 0)
    body["items"][0]["quantity"] = quantity
    return await client.post(
        "/api/orders", headers=auth(actors["customers"][0]) | {"Idempotency-Key": key}, json=body
    )


async def status(client, oid, actor, state):
    return await client.post(
        f"/api/orders/{oid}/status", headers=auth(actor), json={"status": state}
    )


async def pay(client, oid, amount=100, event_id="evt", offset=0, alter=False):
    import os
    import time

    from tools.tomato_sim import encode, sign

    raw = encode(
        dict(id=event_id, type="payment.succeeded", data=dict(order_id=oid, amount=amount))
    )
    sig = sign(os.environ["PAYMENT_WEBHOOK_SECRET"].encode(), raw, int(time.time()) + offset)
    return await client.post(
        "/api/payments/webhook", content=raw + b" " * alter, headers={"X-Signature": sig}
    )


async def ping(client, actor, point=CENTER):
    response = await client.post(
        f"/api/riders/{actor['id']}/location", headers=auth(actor), json=point
    )
    assert response.is_success


async def ready(client, actors, key="first"):
    oid = (await post_order(client, actors, key)).json()["id"]
    assert (await pay(client, oid, event_id=key)).is_success
    for state in ("ACCEPTED", "READY"):
        assert (await status(client, oid, actors["restaurants"][0], state)).is_success
    return oid


async def wait_offer(client, rider):
    import asyncio

    for _ in range(100):
        response = await client.get(f"/api/riders/{rider['id']}/offers", headers=auth(rider))
        if response.json()["offers"]:
            return response.json()["offers"][0]["offer_id"]
        await asyncio.sleep(0.05)
    raise AssertionError("No pending offer")


async def accept(client, rider, offer):
    return await client.post(
        f"/api/riders/{rider['id']}/offers/{offer}/accept", headers=auth(rider)
    )
