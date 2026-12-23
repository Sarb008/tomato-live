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


logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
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
        logger.warning("Infrastructure readiness check faled")
        
        return JSONResponse(
            status_code=503,
            content={
                "error": {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "Infrastructure unavailable"
                }
            },
        )
    
    return {"status": "ok"}

    
@app.get("/health")
async def health():
    return {
        "status": "ok",
        "service": "tomato-live"
    }
    
