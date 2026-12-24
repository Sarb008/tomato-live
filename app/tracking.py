"""SSE snapshots sourced from committed PostgreSQL state and live Redis locations."""
import asyncio
import json
import math
import time
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.locations import get_location
from app.models import Actor, Order
from app.orders import can_access_order, serialize_order
from app.security import get_current_actor

router = APIRouter(prefix='/api/orders', tags=['tracking'])


def distance_km(lat1, lng1, lat2, lng2):
    a, b = math.radians(lat1), math.radians(lat2)
    dlat, dlng = b-a, math.radians(lng2-lng1)
    h = math.sin(dlat/2)**2 + math.cos(a)*math.cos(b)*math.sin(dlng/2)**2
    return 6371 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


async def snapshot(engine, redis, order_id, actor):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        order = await session.get(Order, order_id)
        if order is None:
            raise HTTPException(404, 'Order not found')
        if not can_access_order(actor, order):
            raise HTTPException(403, 'Access denied')
        result = serialize_order(order)
        result['updated_at'] = order.updated_at.isoformat()
        restaurant = await session.get(Actor, order.restaurant_id)
        pickup = (restaurant.lat, restaurant.lng)
    location = None
    if result['rider_id'] and result['status'] not in ('DELIVERED','CANCELLED'):
        location = await get_location(redis, result['rider_id'])
    result['rider_location'] = location
    result['location'] = location
    result['rider_online'] = location is not None
    result['eta_seconds'] = None
    result['eta_minutes'] = None
    result['eta_method'] = None
    if result['status'] == 'DELIVERED':
        result['eta_seconds'] = 0
        result['eta_minutes'] = 0
    elif location is not None:
        dest = (result['delivery_lat'], result['delivery_lng'])
        pos = (location['lat'], location['lng'])
        if result['status'] == 'READY' and all(v is not None for v in pickup):
            km = distance_km(*pos, *pickup) + distance_km(*pickup, *dest)
        else:
            km = distance_km(*pos, *dest)
        # Approximation, not a routing-provider prediction: 25 km/h assumed.
        seconds = max(0, round(km * 1.3 / 25 * 3600))
        result['eta_seconds'] = seconds
        result['eta_minutes'] = round(seconds / 60, 1)
        result['eta_method'] = 'great_circle_x1.3_at_25_kmh'
    return result


@router.get('/{order_id}/track')
async def track(order_id: UUID, request: Request, actor: Actor = Depends(get_current_actor)):
    engine, redis = request.app.state.db, request.app.state.redis
    initial = await snapshot(engine, redis, order_id, actor)

    async def events():
        last = None
        heartbeat = time.monotonic()
        current = initial
        while not await request.is_disconnected():
            encoded = json.dumps(current, separators=(',', ':'))
            if encoded != last:
                yield f'data: {encoded}\n\n'
                last = encoded
                heartbeat = time.monotonic()
            if current['status'] in ('DELIVERED', 'CANCELLED'):
                return
            if time.monotonic() - heartbeat >= 15:
                yield ': heartbeat\n\n'
                heartbeat = time.monotonic()
            await asyncio.sleep(1)
            try:
                current = await snapshot(engine, redis, order_id, actor)
            except HTTPException:
                return
            except Exception:
                # Reconnect to obtain a fresh authoritative snapshot.
                yield 'event: unavailable\ndata: {"status":"temporarily_unavailable"}\n\n'
                return

    return StreamingResponse(events(), media_type='text/event-stream', headers={
        'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no'})
