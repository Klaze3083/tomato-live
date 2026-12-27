"""Short transactions for the deployment probe only. Add a bounded pool for the business API."""
import os
from contextlib import asynccontextmanager

import psycopg
from psycopg.rows import dict_row


@asynccontextmanager
async def connect():
    async with await psycopg.AsyncConnection.connect(
        os.environ["DATABASE_URL"],
        prepare_threshold=None,
        connect_timeout=5,
        row_factory=dict_row,
    ) as connection:
        yield connection
