"""Issue an operator token into a new private file, never stdout."""

import asyncio
import os
from pathlib import Path

from app.security import issue
from db import close_pool, connect, one


async def main():
    path = Path("secrets/admin.token")
    path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        async with connect() as conn:
            admin = await one(conn, "INSERT INTO actors(role) VALUES ('admin') RETURNING id")
            token = issue(admin["id"], "admin")
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                file.write(token)
    finally:
        await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
