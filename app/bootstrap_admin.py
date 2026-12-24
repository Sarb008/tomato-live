"""Operator-only command: docker compose exec api python -m app.bootstrap_admin.
Prints a short-lived bearer token; treat output as a credential.
"""
import asyncio
from sqlalchemy.ext.asyncio import AsyncSession
from app.infrastructure import create_database_engine
from app.models import Actor
from app.security import create_access_token

async def main():
    engine=create_database_engine()
    try:
        async with AsyncSession(engine,expire_on_commit=False) as session:
            async with session.begin():
                actor=Actor(role='admin');session.add(actor);await session.flush()
                token=create_access_token(actor)
        print(f'Admin ID: {actor.id}\nBearer token: {token}')
    finally:
        await engine.dispose()

if __name__=='__main__': asyncio.run(main())
