import os
import secrets
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
import pytest_asyncio
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from db import close_pool
from main import app


@pytest_asyncio.fixture
async def client(monkeypatch):
    """One disposable database per test. Never migrate the supplied server's existing DB."""
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for real PostGIS integration tests")
    assert conninfo_to_dict(url)["host"] in ("127.0.0.1", "localhost", "::1")
    name = "tomato_pytest_" + uuid4().hex
    dsn = make_conninfo(url, dbname=name)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
        try:
            with psycopg.connect(dsn, autocommit=True) as conn:
                for migration in sorted(Path("sql").glob("[0-9]*.sql")):
                    conn.execute(migration.read_text())
            monkeypatch.setenv("DATABASE_URL", dsn)
            monkeypatch.setenv("EVAL_ENABLED", "true")
            monkeypatch.delenv("OPENAI_API_KEY", raising=False)
            for key in ("JWT_SECRET", "PAYMENT_WEBHOOK_SECRET", "OUTBOX_RECOVERY_TOKEN"):
                monkeypatch.setenv(key, secrets.token_hex(32))
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as session:
                yield session
        finally:
            await close_pool()
            admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest_asyncio.fixture
async def queue(client, monkeypatch):
    import asyncio

    from vercel.queue.embedded import embedded_queue_service

    from queues import dispatch, publisher  # noqa: F401 - registers the subscriber

    # AnyIO task groups must open and close in the same task.
    started = asyncio.get_running_loop().create_future()
    stop = asyncio.Event()

    async def serve():
        async with embedded_queue_service() as service:
            monkeypatch.setattr(publisher, "local_client", service.get_async_client())
            started.set_result(service)
            await stop.wait()

    task = asyncio.create_task(serve())
    try:
        yield await asyncio.wait_for(started, 5)
    finally:
        stop.set()
        await task
