"""Redis geospatial index and expiring location snapshots."""
import json
import time
from uuid import UUID

from pydantic import BaseModel, Field

GEO_KEY = 'tomato:riders:geo'
PRESENCE_SECONDS = 60


class RiderLocationUpdate(BaseModel):
    lat: float = Field(ge=-85.05112878, le=85.05112878)
    lng: float = Field(ge=-180, le=180)
    speed: float = Field(default=0, ge=0, le=150)
    heading: float = Field(default=0, ge=0, lt=360)


def location_key(rider_id):
    return f'tomato:rider:{rider_id}:location'


async def save_location(redis, rider_id: UUID, body: RiderLocationUpdate):
    data = {**body.model_dump(), 'timestamp': time.time()}
    async with redis.pipeline(transaction=True) as pipe:
        pipe.geoadd(GEO_KEY, (body.lng, body.lat, str(rider_id)))
        pipe.set(location_key(rider_id), json.dumps(data), ex=PRESENCE_SECONDS)
        await pipe.execute()
    return data


async def get_location(redis, rider_id):
    raw = await redis.get(location_key(rider_id))
    if raw is None:
        return None
    data = json.loads(raw)
    return data if time.time() - data['timestamp'] < PRESENCE_SECONDS else None


async def nearby_online(redis, lat, lng, radius_km):
    members = await redis.geosearch(GEO_KEY, longitude=lng, latitude=lat,
                                    radius=radius_km, unit='km', sort='ASC')
    if not members:
        return []
    values = await redis.mget([location_key(member) for member in members])
    now = time.time()
    return [UUID(member) for member, raw in zip(members, values)
            if raw and now - json.loads(raw)['timestamp'] < PRESENCE_SECONDS]
