import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.errors import fail

ISSUER = "tomato-live"
AUDIENCE = "tomato-api"


def secret():
    value = os.getenv("JWT_SECRET", "")
    if len(value) < 32 or value == os.getenv("PAYMENT_WEBHOOK_SECRET"):
        fail(503, "CONFIGURATION", "Signing is unavailable.")
    return value


def issue(actor_id, role):
    now = datetime.now(UTC)
    return jwt.encode(
        dict(
            sub=str(actor_id),
            role=role,
            iss=ISSUER,
            aud=AUDIENCE,
            iat=now,
            exp=now + timedelta(hours=4),
        ),
        secret(),
        algorithm="HS256",
    )


@dataclass(frozen=True)
class Actor:
    id: UUID
    role: str

    def require(self, role, owner=None):
        if self.role != role or (owner is not None and self.id != owner):
            fail(403, "FORBIDDEN", "Action not permitted.")


async def authenticate(
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
):
    if auth:
        try:
            data = jwt.decode(
                auth.credentials,
                secret(),
                algorithms=["HS256"],
                audience=AUDIENCE,
                issuer=ISSUER,
                options={"require": ["exp", "iat", "sub", "role"]},
            )
            if data["role"] in ("customer", "rider", "restaurant", "admin"):
                return Actor(UUID(data["sub"]), data["role"])
        except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
            pass
    fail(401, "UNAUTHORIZED", "A valid bearer token is required.")


User = Annotated[Actor, Depends(authenticate)]
