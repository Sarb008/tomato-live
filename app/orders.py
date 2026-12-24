import hashlib
import json

from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Response,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_session
from app.models import Actor, DispatchJob, Order
from app.security import get_current_actor
from app.state_machine import can_transition

router = APIRouter(
    prefix="/api/orders",
    tags=["orders"],
)

class OrderCreate(BaseModel):
    restaurant_id: UUID

    total: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
    )

    delivery_lat: float | None = Field(
        default=None,
        ge=-85.05112878,
        le=85.05112878,
    )

    delivery_lng: float | None = Field(
        default=None,
        ge=-180,
        le=180,
    )

class OrderStatusUpdate(BaseModel):
    status: Literal[
        "PLACED",
        "ACCEPTED",
        "READY",
        "PICKED_UP",
        "DELIVERED",
        "CANCELLED",
    ]

def serialize_order(order: Order) -> dict:
    return {
        "id": str(order.id),
        "customer_id": str(order.customer_id),
        "restaurant_id": str(order.restaurant_id),
        "rider_id": (
            str(order.rider_id)
            if order.rider_id is not None
            else None
        ),
        "status": order.status,
        "total": float(order.total),
        "paid": order.paid,
        "delivery_lat": order.delivery_lat,
        "delivery_lng": order.delivery_lng,
    }

def request_fingerprint(body: OrderCreate) -> str:
    data = body.model_dump(mode="json")
    data["total"] = format(body.total, ".2f")

    canonical = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()

def can_access_order(actor: Actor, order: Order) -> bool:
    return (
        actor.role == "admin"
        or (
            actor.role == "customer"
            and actor.id == order.customer_id
        )
        or (
            actor.role == "restaurant"
            and actor.id == order.restaurant_id
        )
        or (
            actor.role == "rider"
            and actor.id == order.rider_id
        )
    )

def replay_order(
    order: Order,
    fingerprint: str,
    response: Response,
) -> dict:
    if order.request_hash != fingerprint:
        raise HTTPException(
            status_code=409,
            detail="Idempotency key reused with different data",
        )

    response.status_code = 200
    return serialize_order(order)

@router.post("", status_code=201)
async def create_order(
    body: OrderCreate,
    response: Response,
    idempotency_key: str = Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
    ),
    actor: Actor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
):
    if actor.role != "customer":
        raise HTTPException(
            status_code=403,
            detail="Only customers can create orders",
        )

    if not idempotency_key.strip():
        raise HTTPException(
            status_code=400,
            detail="Invalid idempotency key",
        )

    fingerprint = request_fingerprint(body)

    lookup = select(Order).where(
        Order.customer_id == actor.id,
        Order.idempotency_key == idempotency_key,
    )

    async with session.begin():
        existing = (
            await session.execute(lookup)
        ).scalar_one_or_none()

        if existing is not None:
            return replay_order(
                existing, fingerprint, response
            )

        restaurant = await session.get(
            Actor, body.restaurant_id
        )

        if (
            restaurant is None
            or restaurant.role != "restaurant"
        ):
            raise HTTPException(
                status_code=404,
                detail="Restaurant not found",
            )

        if (
            (body.delivery_lat is None)
            != (body.delivery_lng is None)
        ):
            raise HTTPException(
                status_code=422,
                detail="Both delivery coordinates are required",
            )

        lat = (
            body.delivery_lat
            if body.delivery_lat is not None
            else actor.lat
        )

        lng = (
            body.delivery_lng
            if body.delivery_lng is not None
            else actor.lng
        )

        if lat is None or lng is None:
            raise HTTPException(
                status_code=422,
                detail="Delivery coordinates required",
            )

        statement = (
            insert(Order)
            .values(
                id=uuid4(),
                customer_id=actor.id,
                restaurant_id=restaurant.id,
                status="PLACED",
                total=body.total,
                paid=False,
                delivery_lat=lat,
                delivery_lng=lng,
                idempotency_key=idempotency_key,
                request_hash=fingerprint,
            )
            .on_conflict_do_nothing(
                constraint="uq_order_customer_idempotency"
            )
            .returning(Order)
        )

        order = (
            await session.execute(statement)
        ).scalar_one_or_none()

        if order is None:
            existing = (
                await session.execute(lookup)
            ).scalar_one()

            return replay_order(
                existing, fingerprint, response
            )

        return serialize_order(order)

@router.get("/{order_id}")
async def get_order(
    order_id: UUID,
    actor: Actor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
):
    order = await session.get(Order, order_id)

    if order is None:
        raise HTTPException(
            status_code=404,
            detail="Order not found",
        )

    if not can_access_order(actor, order):
        raise HTTPException(
            status_code=403,
            detail="Access denied",
        )

    return serialize_order(order)

@router.post("/{order_id}/status")
async def update_order_status(
    order_id: UUID,
    body: OrderStatusUpdate,
    actor: Actor = Depends(get_current_actor),
    session: AsyncSession = Depends(get_session),
):
    async with session.begin():
        statement = (
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )

        order = (
            await session.execute(statement)
        ).scalar_one_or_none()

        if order is None:
            raise HTTPException(
                status_code=404,
                detail="Order not found",
            )

        if not can_access_order(actor, order):
            raise HTTPException(
                status_code=403,
                detail="Access denied",
            )

        allowed_actions = {
            "customer": {"CANCELLED"},
            "restaurant": {
                "ACCEPTED", "READY", "CANCELLED"
            },
            "rider": {"PICKED_UP", "DELIVERED"},
            "admin": {
                "ACCEPTED", "READY",
                "PICKED_UP", "DELIVERED",
                "CANCELLED",
            },
        }

        if body.status not in allowed_actions.get(
            actor.role, set()
        ):
            raise HTTPException(
                status_code=403,
                detail="Role cannot perform this action",
            )

        if not can_transition(
            order.status, body.status
        ):
            raise HTTPException(
                status_code=409,
                detail="Illegal order status transition",
            )

        if body.status == "ACCEPTED" and not order.paid:
            raise HTTPException(
                status_code=409,
                detail="Payment has not succeeded",
            )

        if (
            body.status in {"PICKED_UP", "DELIVERED"}
            and order.rider_id is None
        ):
            raise HTTPException(
                status_code=409,
                detail="Order has no assigned rider",
            )

        order.status = body.status

        if body.status == "READY":
            session.add(
                DispatchJob(order_id=order.id)
            )

        await session.flush()

        return serialize_order(order)
