from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Float,
    Integer,
    String,
    Uuid,
)

from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
)

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    UniqueConstraint,
    false,
    func,
    text,
)

class Base(DeclarativeBase):
    pass

class Actor(Base):
    __tablename__ = "actors"

    __table_args__ = (
        CheckConstraint(
            "role IN ('customer', 'restaurant', 'rider', 'admin')",
            name="ck_actor_role",
        ),
        CheckConstraint(
            "(role = 'rider' AND capacity IS NOT NULL "
            "AND capacity > 0) OR "
            "(role <> 'rider' AND capacity IS NULL)",
            name="ck_actor_capacity",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid,
        primary_key=True,
        default=uuid4,
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
    )

    capacity: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    lat: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

    lng: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
    )

class Order(Base):
    __tablename__ = "orders"

    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "idempotency_key",
            name="uq_order_customer_idempotency",
        ),
        CheckConstraint(
            "total > 0",
            name="ck_order_total",
        ),
        CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'READY', "
            "'PICKED_UP', 'DELIVERED', 'CANCELLED')",
            name="ck_order_status",
        ),
        CheckConstraint(
            "status NOT IN ('ACCEPTED', 'READY', "
            "'PICKED_UP', 'DELIVERED') OR paid",
            name="ck_order_payment",
        ),
        CheckConstraint(
            "status NOT IN ('PICKED_UP', 'DELIVERED') "
            "OR rider_id IS NOT NULL",
            name="ck_order_assigned_rider",
        ),
        Index(
            "ix_orders_rider_status",
            "rider_id",
            "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid4
    )

    customer_id: Mapped[UUID] = mapped_column(
        ForeignKey("actors.id"), index=True
    )

    restaurant_id: Mapped[UUID] = mapped_column(
        ForeignKey("actors.id"), index=True
    )

    rider_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("actors.id"), nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(20), default="PLACED", index=True
    )

    total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2)
    )

    paid: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(128)
    )

    request_hash: Mapped[str] = mapped_column(
        String(64)
    )

    delivery_lat: Mapped[float] = mapped_column(Float)
    delivery_lng: Mapped[float] = mapped_column(Float)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class PaymentEvent(Base):
    __tablename__ = "payment_events"

    id: Mapped[str] = mapped_column(
        String(128), primary_key=True
    )

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id"), index=True
    )

    amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2)
    )

    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class DispatchJob(Base):
    __tablename__ = "dispatch_jobs"

    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("orders.id"), primary_key=True
    )

    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )

    attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )

class DispatchOffer(Base):
    __tablename__ = "dispatch_offers"
    __table_args__ = (
        CheckConstraint("status IN ('PENDING','ACCEPTED','EXPIRED')", name="ck_offer_status"),
        Index("ix_offers_rider_status", "rider_id", "status", "expires_at"),
        Index("uq_offer_pending_order", "order_id", unique=True,
              postgresql_where=text("status = 'PENDING'")),
        Index("uq_offer_accepted_order", "order_id", unique=True,
              postgresql_where=text("status = 'ACCEPTED'")),
    )
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    rider_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id"))
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
