from fastapi import APIRouter, Depends

from app.models import Actor
from app.security import get_current_actor

router = APIRouter(prefix="/api", tags=["actors"])

@router.get("/me")
async def get_me(actor: Actor = Depends(get_current_actor)):
    return {
        "id": str(actor.id),
        "role": actor.role
    }
