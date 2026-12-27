import os
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field

from app.errors import fail
from app.models import Input, Point
from app.security import issue
from db import connect, rows

router = APIRouter()
Count = Annotated[int, Field(ge=0, le=1000, strict=True)]


class Seed(Input):
    riders: Count = 0
    restaurants: Count = 0
    customers: Count = 0
    near: Point
    rider_capacity: int = Field(default=1, ge=1, le=10, strict=True)


@router.post("/api/eval/actors")
async def seed(data: Seed):
    if os.getenv("EVAL_ENABLED", "").lower() != "true":
        fail(404, "NOT_FOUND", "Not found.")
    result = {}
    async with connect() as conn:
        for role in ("customer", "restaurant", "rider"):
            group = role + "s"
            actors = await rows(
                conn,
                """
                INSERT INTO actors(role) SELECT %s FROM generate_series(1,%s) RETURNING id
            """,
                (role, getattr(data, group)),
            )
            ids = [a["id"] for a in actors]
            if role == "restaurant":
                await conn.execute(
                    """
                    INSERT INTO restaurants
                    SELECT id, ST_Point(%s,%s,4326)::geography FROM unnest(%s::uuid[]) id
                """,
                    (data.near.lng, data.near.lat, ids),
                )
            if role == "rider":
                await conn.execute(
                    """
                    INSERT INTO rider_slots
                    SELECT id, slot FROM unnest(%s::uuid[]) id CROSS JOIN generate_series(1,%s) slot
                """,
                    (ids, data.rider_capacity),
                )
            result[group] = [dict(id=i, token=issue(i, role)) for i in ids]
        for rider in result["riders"]:
            rider["capacity"] = data.rider_capacity
    return result
