import asyncio
from uuid import uuid4

import pytest

from app.security import issue
from tests.helpers import auth, pay, post_order, seed


@pytest.mark.asyncio
async def test_support(client):
    actors = await seed(client)
    owner, other = actors["customers"]
    oid = (await post_order(client, actors)).json()["id"]

    async def ask(question="Why is it late?", who=owner):
        return await client.post(
            "/api/support/ask", headers=auth(who), json=dict(order_id=oid, question=question)
        )

    assert (await ask(who=other)).status_code == 404
    assert (await ask()).json()["delay_code"] == "PAYMENT_PENDING"
    assert (await pay(client, oid)).is_success
    unknown = (await ask()).json()
    assert unknown["delay_code"] == "UNKNOWN" and unknown["source"] == "fallback"
    where = (await ask("Where is my order?")).json()
    assert where["order"]["status"] == "PLACED" and where["order"]["paid"]
    url = "/api/admin/delays"
    assert (await client.get(url, headers=auth(owner))).status_code == 403
    admin = {"token": issue(uuid4(), "admin")}
    assert len((await client.get(url, headers=auth(admin))).json()["reports"]) == 2
    results = await asyncio.gather(*(ask() for _ in range(9)))
    assert sorted(r.status_code for r in results) == [200] * 7 + [429] * 2
