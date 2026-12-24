import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_session
from app.models import Actor
from app.security import create_access_token


router = APIRouter(
    prefix="/api/eval",
    tags=["evaluation"],
)


class Coordinates(BaseModel):
    lat: float = Field(
        ge=-85.05112878,
        le=85.05112878,
    )
    lng: float = Field(ge=-180, le=180)


class ActorCreateRequest(BaseModel):
    riders: int = Field(ge=0, le=500)
    restaurants: int = Field(ge=0, le=500)
    customers: int = Field(ge=0, le=500)
    near: Coordinates
    rider_capacity: int = Field(ge=1, le=20)


@router.post("/actors")
async def create_actors(
    body: ActorCreateRequest,
    session: AsyncSession = Depends(get_session),
):
    enabled = os.getenv(
        "ENABLE_EVAL_ACTORS", "false"
    ).lower() == "true"

    if not enabled:
        raise HTTPException(
            status_code=404,
            detail="Not found",
        )

    groups = {
        "riders": [
            Actor(
                role="rider",
                capacity=body.rider_capacity,
                lat=body.near.lat,
                lng=body.near.lng,
            )
            for _ in range(body.riders)
        ],
        "restaurants": [
            Actor(
                role="restaurant",
                lat=body.near.lat,
                lng=body.near.lng,
            )
            for _ in range(body.restaurants)
        ],
        "customers": [
            Actor(
                role="customer",
                lat=body.near.lat,
                lng=body.near.lng,
            )
            for _ in range(body.customers)
        ],
    }

    result = {}

    async with session.begin():
        for actors in groups.values():
            session.add_all(actors)

        await session.flush()

        for group, actors in groups.items():
            result[group] = []

            for actor in actors:
                item = {
                    "id": str(actor.id),
                    "token": create_access_token(actor),
                }

                if actor.role == "rider":
                    item["capacity"] = actor.capacity

                result[group].append(item)

    return result
