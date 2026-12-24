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