from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel
from typing import List
from ..database import get_db
from ..models import Tag

router = APIRouter()

class TagOut(BaseModel):
    id: int
    name: str
    slug: str
    model_config = {"from_attributes": True}

@router.get("", response_model=List[TagOut])
async def list_tags(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Tag))
    return result.scalars().all()
