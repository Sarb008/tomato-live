import asyncio
import logging
import os

from app.dispatch import process_job
from app.infrastructure import create_database_engine, create_redis_client

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def consume(engine, redis):
    while True:
        try:
            worked = await process_job(engine, redis)
            if not worked:
                await asyncio.sleep(0.15)
        except Exception:
            logger.exception('Dispatch attempt rolled back; retrying')
            await asyncio.sleep(1)


async def main():
    engine = create_database_engine()
    redis = create_redis_client()
    try:
        await asyncio.gather(*(consume(engine, redis) for _ in range(
            max(1, min(8, int(os.getenv('DISPATCH_CONCURRENCY', '4')))))))
    finally:
        await redis.aclose()
        await engine.dispose()


if __name__ == '__main__':
    asyncio.run(main())
