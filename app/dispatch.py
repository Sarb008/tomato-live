"""Durable dispatch queue. Lock order: job -> order -> rider.
Rider-row lock serializes reservation/assignment across independent orders.
"""
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.locations import get_location, nearby_online
from app.models import Actor, DispatchJob, DispatchOffer, Order

OFFER_SECONDS = 30
ACTIVE_STATES = ('READY', 'PICKED_UP')


def utcnow():
    return datetime.now(timezone.utc)


async def available_capacity(session, rider, now, exclude_offer=None):
    active = await session.scalar(select(func.count()).select_from(Order).where(
        Order.rider_id == rider.id, Order.status.in_(ACTIVE_STATES)))
    query = select(func.count()).select_from(DispatchOffer).where(
        DispatchOffer.rider_id == rider.id, DispatchOffer.status == 'PENDING',
        DispatchOffer.expires_at > now)
    if exclude_offer is not None:
        query = query.where(DispatchOffer.id != exclude_offer)
    reserved = await session.scalar(query)
    return rider.capacity - active - reserved


async def process_job(engine, redis):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        async with session.begin():
            job = (await session.execute(select(DispatchJob).where(
                DispatchJob.available_at <= utcnow()).order_by(DispatchJob.available_at,
                DispatchJob.order_id).limit(1).with_for_update(skip_locked=True))).scalar_one_or_none()
            if job is None:
                return False
            order = await session.get(Order, job.order_id, with_for_update=True)
            if order is None or order.status != 'READY' or order.rider_id is not None:
                await session.delete(job)
                return True
            now = utcnow()
            pending = (await session.execute(select(DispatchOffer).where(
                DispatchOffer.order_id == order.id, DispatchOffer.status == 'PENDING'))).scalar_one_or_none()
            if pending is not None:
                if pending.expires_at > now:
                    job.available_at = pending.expires_at
                    return True
                pending.status = 'EXPIRED'
                await session.flush()
            restaurant = await session.get(Actor, order.restaurant_id)
            if restaurant.lat is None or restaurant.lng is None:
                job.available_at = now + timedelta(seconds=5)
                return True
            candidates = await nearby_online(redis, restaurant.lat, restaurant.lng,
                                              float(os.getenv('DISPATCH_RADIUS_KM', '5')))
            # Try other nearby riders before retrying a previously expired offer.
            previous = dict((await session.execute(select(DispatchOffer.rider_id,
                func.max(DispatchOffer.expires_at)).where(DispatchOffer.order_id == order.id)
                .group_by(DispatchOffer.rider_id))).all())
            # Untried riders first, in GEO distance order. After exhausting eligible
            # untried riders, retry least-recently-offered riders after a cooldown.
            candidates.sort(key=lambda rid: (rid in previous, previous.get(rid, now)))
            for rider_id in candidates:
                if rider_id in previous and previous[rider_id] > now - timedelta(seconds=30):
                    continue
                # Do not wait behind another worker while holding this order lock.
                rider = (await session.execute(select(Actor).where(Actor.id == rider_id,
                    Actor.role == 'rider').with_for_update(skip_locked=True))).scalar_one_or_none()
                if rider is None:
                    continue
                now = utcnow()
                if await available_capacity(session, rider, now) <= 0:
                    continue
                if await get_location(redis, rider.id) is None:
                    continue
                expiry = utcnow() + timedelta(seconds=OFFER_SECONDS)
                session.add(DispatchOffer(order_id=order.id, rider_id=rider.id,
                                          status='PENDING', expires_at=expiry))
                job.available_at = expiry
                job.attempts += 1
                return True
            job.available_at = utcnow() + timedelta(seconds=2)
            return True
