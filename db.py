"""Bounded pool per runtime event loop. Never hold a connection across SSE sleeps."""

import asyncio
import os
from contextlib import asynccontextmanager

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

_pools = {}


async def close_pool():
    pool = _pools.pop(asyncio.get_running_loop(), None)
    if pool:
        await pool.close()


@asynccontextmanager
async def connect():
    loop = asyncio.get_running_loop()
    pool = _pools.get(loop)
    if pool is None:
        pool = AsyncConnectionPool(
            os.environ["DATABASE_URL"],
            min_size=0,
            max_size=2,
            open=False,
            timeout=6,
            max_idle=10,
            max_waiting=64,
            check=AsyncConnectionPool.check_connection,
            kwargs=dict(prepare_threshold=None, connect_timeout=5, row_factory=dict_row),
        )
        _pools[loop] = pool
        await pool.open()
    async with pool.connection() as conn:
        await conn.execute("SET LOCAL search_path = tomato, extensions")
        yield conn


async def one(conn, sql, params=()):
    return await (await conn.execute(sql, params)).fetchone()


async def rows(conn, sql, params=()):
    return await (await conn.execute(sql, params)).fetchall()
