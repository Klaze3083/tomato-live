import asyncio
import json
from uuid import uuid4

import httpx2
import pytest
from openai.types.chat import ChatCompletion

from app.security import issue
from app.support import selected_tool
from db import connect, one
from tests.helpers import accept, auth, pay, ping, post_order, ready, seed, status, wait_offer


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
    assert (await ask(who=actors["riders"][0])).status_code == 403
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


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["timeout", "success", "quota"])
async def test_luna_sdk_contract(client, monkeypatch, caplog, outcome):
    # Inspect the SDK's serialized request and stop it before network I/O.
    requests = []

    async def respond(self, request):
        requests.append(json.loads(request.content))
        if outcome == "timeout":
            raise httpx2.ReadTimeout("Provider unavailable", request=request)
        if outcome == "quota":
            return httpx2.Response(
                429, json={"error": {"code": "insufficient_quota", "message": "private detail"}}
            )
        # Only the tool selection should survive. The actual order is unpaid.
        completion = tool_response("get_delay_reason", "{}", 1, "tool_calls")
        completion.choices[0].message.content = "Your order is DELIVERED."
        return httpx2.Response(200, json=completion.model_dump(mode="json"))

    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    monkeypatch.setenv("OPENAI_API_KEY", uuid4().hex)
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6-luna")
    actors = await seed(client)
    owner, other = actors["customers"]
    oid = (await post_order(client, actors)).json()["id"]
    body = dict(order_id=oid, question="Why is it late?")
    url = "/api/support/ask"
    assert (await client.post(url, headers=auth(other), json=body)).status_code == 404
    assert not requests
    result = (await client.post(url, headers=auth(owner), json=body)).raise_for_status().json()
    assert result["source"] == ("model" if outcome == "success" else "fallback")
    if outcome == "quota":
        assert "code=insufficient_quota" in caplog.text
        assert "private detail" not in caplog.text
    assert result["delay_code"] == "PAYMENT_PENDING"
    assert "PLACED" in result["answer"] and "DELIVERED" not in result["answer"]
    (request,) = requests
    assert request["model"] == "gpt-6-luna" and request["reasoning_effort"] == "none"
    assert request["tool_choice"] == "required" and request["parallel_tool_calls"] is False
    assert request["store"] is False and oid not in json.dumps(request)
    assert {tool["function"]["name"] for tool in request["tools"]} == {
        "get_order_status", "get_delay_reason"
    }


@pytest.mark.parametrize(
    "name, arguments, count, finish, expected",
    [
        ("get_order_status", "{}", 1, "tool_calls", "get_order_status"),
        ("get_delay_reason", "{}", 1, "tool_calls", "get_delay_reason"),
        ("cancel_order", "{}", 1, "tool_calls", None),
        ("get_order_status", '{"order_id":"other"}', 1, "tool_calls", None),
        ("get_delay_reason", "{", 1, "tool_calls", None),
        ("get_order_status", "{}", 2, "tool_calls", None),
        ("get_order_status", "{}", 1, "length", None),
        ("get_order_status", "{}", 0, "stop", None),
    ],
)
def test_tool_call_validation(name, arguments, count, finish, expected):
    assert selected_tool(tool_response(name, arguments, count, finish)) == expected


def tool_response(name, arguments, count, finish):
    # SDK response fixtures exercise the parser without sending a paid request.
    calls = [
        dict(id=str(i), type="function", function=dict(name=name, arguments=arguments))
        for i in range(count)
    ]
    return ChatCompletion.model_validate(
        dict(
            id="test",
            created=0,
            model="gpt-6-luna",
            object="chat.completion",
            choices=[
                dict(index=0, finish_reason=finish, message=dict(role="assistant", tool_calls=calls))
            ],
        )
    )


@pytest.mark.asyncio
async def test_delay_tracks_expired_offer_until_acceptance(client, queue):
    from app.dispatch import process

    actors = await seed(client)
    rider = actors["riders"][0]
    await ping(client, rider)
    oid = await ready(client, actors)
    first = await wait_offer(client, rider)
    async with connect() as conn:
        await conn.execute(
            "UPDATE offers SET created_at=clock_timestamp()-interval '30 seconds' WHERE id=%s",
            (first,),
        )
        timer = await one(conn, "SELECT id FROM outbox WHERE offer_id=%s", (first,))
        await process(conn, timer["id"])

    async def delay():
        response = await client.post(
            "/api/support/ask",
            headers=auth(actors["customers"][0]),
            json=dict(order_id=oid, question="Why is it late?"),
        )
        return response.raise_for_status().json()

    waiting = await delay()
    assert waiting["delay_code"] == "OFFER_EXPIRED"
    assert waiting["evidence"]["expired_offers"] == 1
    assert (await accept(client, rider, await wait_offer(client, rider))).is_success
    assert (await delay())["delay_code"] == "UNKNOWN"


@pytest.mark.asyncio
async def test_support_tracks_assignment_and_stale_gps(client, queue):
    actors = await seed(client)
    rider = actors["riders"][0]
    await ping(client, rider)
    oid = await ready(client, actors)
    headers = auth(actors["customers"][0])

    async def ask(question):
        response = await client.post(
            "/api/support/ask", headers=headers, json=dict(order_id=oid, question=question)
        )
        return response.raise_for_status().json()

    assert (await accept(client, rider, await wait_offer(client, rider))).is_success
    assert (await status(client, oid, rider, "PICKED_UP")).is_success
    current = await ask("Where is my order?")
    order = current["order"]
    assert order["rider_id"] == rider["id"] and order["eta_seconds"] > 0
    assert "PICKED_UP" in current["answer"]
    assert f"{order['lat']:.5f}" in current["answer"]
    assert f"{order['eta_seconds']} seconds" in current["answer"]
    async with connect() as conn:
        await conn.execute(
            "UPDATE rider_locations SET seen_at=clock_timestamp()-interval '60 seconds'"
        )
    stale = await ask("Where is my order?")
    assert stale["order"]["eta_seconds"] is None and "stale" in stale["answer"]
    delay = await ask("Why is it late?")
    assert delay["delay_code"] == "STALE_GPS" and delay["evidence"]["stale"]
    async with connect() as conn:
        report = await one(conn, "SELECT code,evidence FROM delay_reports WHERE order_id=%s", (oid,))
    assert report == dict(code="STALE_GPS", evidence=delay["evidence"])
    assert (await status(client, oid, rider, "DELIVERED")).is_success
    assert (await ask("Why is it late?"))["delay_code"] == "UNKNOWN"
