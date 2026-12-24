import os

from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from app.infrastructure import (
    create_database_engine,
    create_redis_client,
)

import asyncio
import logging
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from redis.exceptions import RedisError

from app.actors import router as actors_router
from app.evaluation import router as evaluation_router
from app.errors import register_error_handlers
from app.security import signing_secret
from app.orders import router as orders_router
from app.payments import router as payments_router
from app.riders import router as riders_router
from app.tracking import router as tracking_router
from app.support import router as support_router


logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    signing_secret()
    if (os.getenv("PAYMENT_WEBHOOK_SECRET") is None) or (len(os.getenv("PAYMENT_WEBHOOK_SECRET")) == 0):
        raise RuntimeError("Payment webhook secret is missing")
    app.state.db = create_database_engine()
    try:
        app.state.redis = create_redis_client()
        try:
            yield
        finally:
            await app.state.redis.aclose()
    finally:
        await app.state.db.dispose()

app = FastAPI(
    title="Tomato Live",
    version="0.1.0",
    lifespan=lifespan,
)

register_error_handlers(app)

app.include_router(actors_router)
app.include_router(evaluation_router)
app.include_router(orders_router)
app.include_router(payments_router)
app.include_router(riders_router)
app.include_router(tracking_router)
app.include_router(support_router)

@app.get("/")
async def root():
    return {
        "service": "tomato-live",
        "version": "0.1.0"
    }

@app.get("/ready")
async def readiness(request: Request):
    try:
        async with asyncio.timeout(3):
            async with request.app.state.db.connect() as conn:
                await conn.execute(text("SELECT 1"))

            await request.app.state.redis.ping()
    except (SQLAlchemyError, RedisError, TimeoutError, OSError):
        logger.warning("Infrastructure readiness check failed")

        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "Infrastructure unavailable"
                }
            },
        )

    return {"status": "ready"}


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "tomato-live"
    }
