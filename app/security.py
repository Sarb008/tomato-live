import os

from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt

from fastapi import Depends, HTTPException, Request
from fastapi.security import (
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Actor


bearer = HTTPBearer(auto_error=False)


def signing_secret() -> str:
    secret = os.environ["JWT_SECRET"]

    if len(secret) < 32:
        raise RuntimeError("JWT secret is too short")

    return secret


def create_access_token(actor: Actor) -> str:
    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(actor.id),
        "role": actor.role,
        "iss": "tomato-live",
        "aud": "tomato-live-api",
        "iat": now,
        "exp": now + timedelta(hours=24),
    }

    return jwt.encode(
        payload,
        signing_secret(),
        algorithm="HS256",
    )


def invalid_credentials() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="Invalid or missing credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_actor(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> Actor:
    if credentials is None:
        raise invalid_credentials()

    try:
        payload = jwt.decode(
            credentials.credentials,
            signing_secret(),
            algorithms=["HS256"],
            issuer="tomato-live",
            audience="tomato-live-api",
            options={
                "require": [
                    "sub", "role", "iat", "exp",
                    "iss", "aud",
                ]
            },
        )

        actor_id = UUID(payload["sub"])

    except (jwt.InvalidTokenError, ValueError):
        raise invalid_credentials()

    async with AsyncSession(
        request.app.state.db,
        expire_on_commit=False,
    ) as session:
        actor = await session.get(Actor, actor_id)

        if actor is None or actor.role != payload["role"]:
            raise invalid_credentials()

        session.expunge(actor)

    return actor
