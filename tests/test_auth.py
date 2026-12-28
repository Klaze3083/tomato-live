from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.security import authenticate, issue, secret
from db import connect, one
from tests.helpers import seed
from tools.tomato_sim import CENTER

pytestmark = pytest.mark.asyncio


async def test_production_probe_disabled_even_with_matching_token(client, monkeypatch):
    token = uuid4().hex
    monkeypatch.setenv("PROBE_TOKEN", token)
    monkeypatch.setenv("VERCEL_ENV", "production")
    headers = {"Authorization": "Bearer " + token}
    assert (await client.post("/_probe/start", headers=headers)).status_code == 404
    async with connect() as conn:
        assert not await one(conn, "SELECT id FROM probes")


async def test_actors(client, monkeypatch):
    url = "/api/eval/actors"
    assert (await client.post(url, json=dict(near=CENTER, admins=1))).status_code == 422
    data = await seed(client, customers=0, rider_capacity=2)
    assert data["customers"] == [] and len(data["restaurants"]) == 2
    assert [r["capacity"] for r in data["riders"]] == [2, 2]
    async with connect() as conn:
        assert (await one(conn, "SELECT count(*) n FROM rider_slots"))["n"] == 4
    monkeypatch.setenv("EVAL_ENABLED", "false")
    assert (await client.post(url, json=dict(near=CENTER))).status_code == 404


async def test_tokens(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", uuid4().hex)
    subject = uuid4()
    token = issue(subject, "admin")

    async def read(value):
        return await authenticate(HTTPAuthorizationCredentials(scheme="Bearer", credentials=value))

    assert (await read(token)).id == subject
    claims = jwt.decode(token, options={"verify_signature": False})
    for field, value in [("exp", 1), ("iss", "other"), ("aud", "other"), ("role", "root")]:
        with pytest.raises(HTTPException):
            await read(jwt.encode(claims | {field: value}, secret(), algorithm="HS256"))


async def test_route_contract():
    from main import app
    from tools.check_contract import compare

    assert compare(app.openapi()) == ([], [])
