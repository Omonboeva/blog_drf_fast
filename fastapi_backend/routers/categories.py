from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from pydantic import BaseModel
from typing import List
from ..database import get_db
from ..models import Category
from ..cache import cache

router = APIRouter()

class CategoryOut(BaseModel):
    id: int
    name: str
    slug: str
    post_count: int = 0
    model_config = {"from_attributes": True}

@router.get("", response_model=List[CategoryOut])
async def list_categories(db: AsyncSession = Depends(get_db)):
    cached = await cache.get_categories()
    if cached:
        return cached
    result = await db.execute(select(Category))
    cats = result.scalars().all()
    data = [{"id": c.id, "name": c.name, "slug": c.slug, "post_count": len(c.posts)} for c in cats]
    await cache.set_categories(data)
    return data
