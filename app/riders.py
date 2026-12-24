from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_session
from app.dispatch import available_capacity, utcnow
from app.locations import RiderLocationUpdate, get_location, save_location
from app.models import Actor, DispatchJob, DispatchOffer, Order
from app.orders import serialize_order
from app.security import get_current_actor

router = APIRouter(prefix='/api/riders', tags=['riders'])


def require_rider(actor, rider_id):
    if actor.role != 'rider' or actor.id != rider_id:
        raise HTTPException(403, 'Only the identified rider may perform this action')


@router.post('/{rider_id}/location')
async def location(rider_id: UUID, body: RiderLocationUpdate, request: Request,
                   actor: Actor = Depends(get_current_actor)):
    require_rider(actor, rider_id)
    data = await save_location(request.app.state.redis, rider_id, body)
    return {'rider_id': str(rider_id), **data, 'status': 'received'}


@router.get('/{rider_id}/offers')
async def offers(rider_id: UUID, actor: Actor = Depends(get_current_actor),
                 session: AsyncSession = Depends(get_session)):
    require_rider(actor, rider_id)
    rows = (await session.scalars(select(DispatchOffer).where(
        DispatchOffer.rider_id == rider_id, DispatchOffer.status == 'PENDING',
        DispatchOffer.expires_at > utcnow()).order_by(DispatchOffer.created_at))).all()
    return {'offers': [{'offer_id': str(o.id), 'order_id': str(o.order_id),
                        'expires_at': o.expires_at.isoformat()} for o in rows]}


@router.post('/{rider_id}/offers/{offer_id}/accept')
async def accept_offer(rider_id: UUID, offer_id: UUID, request: Request,
                       actor: Actor = Depends(get_current_actor),
                       session: AsyncSession = Depends(get_session)):
    require_rider(actor, rider_id)
    async with session.begin():
        # Read identifier without loading an ORM instance that could become stale.
        ref = (await session.execute(select(DispatchOffer.order_id, DispatchOffer.rider_id)
               .where(DispatchOffer.id == offer_id))).one_or_none()
        if ref is None:
            raise HTTPException(404, 'Offer not found')
        if ref.rider_id != rider_id:
            raise HTTPException(403, 'Offer belongs to another rider')
        job = await session.get(DispatchJob, ref.order_id, with_for_update=True)
        order = await session.get(Order, ref.order_id, with_for_update=True)
        offer = await session.get(DispatchOffer, offer_id, with_for_update=True)
        if offer.status == 'ACCEPTED' and order.rider_id == rider_id:
            return {'offer_id': str(offer.id), 'order_id': str(order.id),
                    'status': 'accepted', 'order': serialize_order(order)}
        if (job is None or offer.status != 'PENDING' or offer.expires_at <= utcnow()
                or order.status != 'READY' or order.rider_id is not None):
            raise HTTPException(409, 'Offer is expired or no longer available')
        rider = await session.get(Actor, rider_id, with_for_update=True)
        now = utcnow()
        if offer.expires_at <= now or await available_capacity(session, rider, now, offer.id) <= 0:
            raise HTTPException(409, 'Offer expired or rider capacity exhausted')
        if await get_location(request.app.state.redis, rider_id) is None:
            raise HTTPException(409, 'Rider is offline')
        now = utcnow()
        if offer.expires_at <= now:
            raise HTTPException(409, 'Offer expired')
        order.rider_id = rider_id
        offer.status = 'ACCEPTED'
        offer.accepted_at = now
        await session.delete(job)
        await session.flush()
        return {'offer_id': str(offer.id), 'order_id': str(order.id),
                'status': 'accepted', 'order': serialize_order(order)}
