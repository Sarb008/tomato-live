import hashlib
import hmac
import os
import re
import time

from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
)
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_session
from app.models import Order, PaymentEvent

router = APIRouter(
    prefix="/api/payments",
    tags=["payments"],
)

class PaymentData(BaseModel):
    order_id: UUID

    amount: Decimal = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
    )

class PaymentWebhook(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    type: Literal["payment.succeeded"]
    data: PaymentData

def verify_signature(
    raw_body: bytes,
    signature: str | None,
) -> None:
    match = re.fullmatch(
        r"t=(\d{1,12}),v1=([0-9a-fA-F]{64})",
        signature or "",
    )

    if match is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature",
        )

    timestamp, supplied_digest = match.groups()

    if abs(time.time() - int(timestamp)) > 300:
        raise HTTPException(
            status_code=401,
            detail="Webhook timestamp expired",
        )

    secret = os.environ["PAYMENT_WEBHOOK_SECRET"]

    signed_message = (
        timestamp.encode("ascii")
        + b"."
        + raw_body
    )

    expected_digest = hmac.new(
        secret.encode("utf-8"),
        signed_message,
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(
        expected_digest,
        supplied_digest.lower(),
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid webhook signature",
        )

@router.post("/webhook")
async def payment_webhook(
    request: Request,
    signature: str | None = Header(
        default=None,
        alias="X-Signature",
    ),
    session: AsyncSession = Depends(get_session),
):
    raw_body = await request.body()

    verify_signature(raw_body, signature)

    try:
        event = PaymentWebhook.model_validate_json(
            raw_body
        )
    except ValidationError:
        raise HTTPException(
            status_code=422,
            detail="Invalid payment event",
        )

    async with session.begin():
        order = (
            await session.execute(
                select(Order)
                .where(Order.id == event.data.order_id)
                .with_for_update()
            )
        ).scalar_one_or_none()

        if order is None:
            raise HTTPException(
                status_code=404,
                detail="Order not found",
            )

        if event.data.amount != order.total:
            raise HTTPException(
                status_code=409,
                detail="Payment amount mismatch",
            )

        statement = (
            insert(PaymentEvent)
            .values(
                id=event.id,
                order_id=order.id,
                amount=event.data.amount,
            )
            .on_conflict_do_nothing(
                index_elements=[PaymentEvent.id]
            )
            .returning(PaymentEvent.id)
        )

        inserted = (
            await session.execute(statement)
        ).scalar_one_or_none()

        if inserted is None:
            previous = await session.get(
                PaymentEvent, event.id
            )

            if (
                previous.order_id != order.id
                or previous.amount != event.data.amount
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Conflicting payment event",
                )

            return {
                "status": "duplicate",
                "processed": False,
            }

        if order.status == "CANCELLED":
            raise HTTPException(
                status_code=409,
                detail="Order is cancelled",
            )

        order.paid = True

        await session.flush()

        return {
            "status": "processed",
            "processed": True,
            "order_id": str(order.id),
        }
