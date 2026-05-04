"""
Posts router — Redis cache bilan to'liq CRUD
"""
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, update
from pydantic import BaseModel
from datetime import datetime

from ..database import get_db
from ..models import Post, Comment, Tag
from ..cache import cache
from ..auth import get_current_user, get_current_user_optional

router = APIRouter()


# ── Schemas ────────────────────────────────────────────────────────────────────

class TagOut(BaseModel):
    id: int
    name: str
    slug: str
    model_config = {"from_attributes": True}


class AuthorOut(BaseModel):
    id: int
    username: str
    first_name: str
    last_name: str
    model_config = {"from_attributes": True}


class CategoryOut(BaseModel):
    id: int
    name: str
    slug: str
    model_config = {"from_attributes": True}


class CommentOut(BaseModel):
    id: int
    content: str
    author: AuthorOut
    created_at: datetime
    model_config = {"from_attributes": True}


class PostOut(BaseModel):
    id: int
    title: str
    slug: str
    excerpt: str
    cover_image: str
    status: str
    views: int
    created_at: datetime
    author: AuthorOut
    category: Optional[CategoryOut]
    tags: List[TagOut]
    comment_count: int = 0
    model_config = {"from_attributes": True}


class PostDetailOut(PostOut):
    content: str
    comments: List[CommentOut]
    updated_at: datetime


class PostCreate(BaseModel):
    title: str
    slug: str
    content: str
    excerpt: str = ""
    cover_image: str = ""
    status: str = "draft"
    category_id: Optional[int] = None
    tag_ids: List[int] = []


class CommentCreate(BaseModel):
    content: str


class PaginatedPosts(BaseModel):
    total: int
    page: int
    page_size: int
    results: List[PostOut]


# ── Helpers ────────────────────────────────────────────────────────────────────

async def get_post_or_404(slug: str, db: AsyncSession) -> Post:
    result = await db.execute(
        select(Post).where(Post.slug == slug, Post.status == "published")
    )
    post = result.scalar_one_or_none()
    if not post:
        raise HTTPException(status_code=404, detail="Post topilmadi")
    return post


# ── Routes ─────────────────────────────────────────────────────────────────────

@router.get("", response_model=PaginatedPosts)
async def list_posts(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    category: str = Query(""),
    tag: str = Query(""),
    search: str = Query(""),
    db: AsyncSession = Depends(get_db),
):
    """Post ro'yxati — 5 daqiqa Redis cache"""
    # Try cache
    cached = await cache.get_post_list(page, category, tag, search)
    if cached:
        return cached

    # Build query
    q = select(Post).where(Post.status == "published")
    if category:
        q = q.join(Post.category).where(Post.category.has(slug=category))
    if tag:
        q = q.join(Post.tags).where(Tag.slug == tag)
    if search:
        q = q.where(
            Post.title.ilike(f"%{search}%") | Post.content.ilike(f"%{search}%")
        )

    total_result = await db.execute(select(func.count()).select_from(q.subquery()))
    total = total_result.scalar()

    q = q.offset((page - 1) * page_size).limit(page_size).order_by(Post.created_at.desc())
    result = await db.execute(q)
    posts = result.scalars().all()

    # Load relationships
    await db.run_sync(lambda s: [
        (s.refresh(p, ["author", "category", "tags", "comments"]) for p in posts)
    ])

    data = {
        "total": total,
        "page": page,
        "page_size": page_size,
        "results": [
            {
                **PostOut.model_validate(p).model_dump(),
                "comment_count": len(p.comments),
            }
            for p in posts
        ],
    }
    await cache.set_post_list(data, page, category, tag, search)
    return data


@router.get("/popular", response_model=List[PostOut])
async def popular_posts(db: AsyncSession = Depends(get_db)):
    """Ko'p ko'rilgan postlar — 15 daqiqa cache"""
    cached = await cache.get("blog:posts:popular")
    if cached:
        return cached

    result = await db.execute(
        select(Post)
        .where(Post.status == "published")
        .order_by(Post.views.desc())
        .limit(10)
    )
    posts = result.scalars().all()
    data = [PostOut.model_validate(p).model_dump() for p in posts]
    await cache.set("blog:posts:popular", data, 900)
    return data


@router.get("/{slug}", response_model=PostDetailOut)
async def get_post(
    slug: str,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user_optional),
):
    """Post detail — 10 daqiqa cache, ko'rishlar soni Redis counter"""
    cached = await cache.get_post(slug)
    if cached:
        return cached

    post = await get_post_or_404(slug, db)
    await db.refresh(post, ["author", "category", "tags", "comments"])

    # Redis counter orqali ko'rishlar sonini oshirish
    views = await cache.increment_views(slug)
    if views % 10 == 0:  # Har 10 ko'rishda DB ga yozish
        await db.execute(
            update(Post).where(Post.slug == slug).values(views=views)
        )
        await db.commit()

    data = {
        **PostDetailOut.model_validate(post).model_dump(),
        "comment_count": len(post.comments),
    }
    await cache.set_post(slug, data)
    return data


@router.post("", response_model=PostDetailOut, status_code=status.HTTP_201_CREATED)
async def create_post(
    payload: PostCreate,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    post = Post(**payload.model_dump(exclude={"tag_ids"}), author_id=current_user.id)
    if payload.tag_ids:
        result = await db.execute(select(Tag).where(Tag.id.in_(payload.tag_ids)))
        post.tags = result.scalars().all()
    db.add(post)
    await db.commit()
    await db.refresh(post)
    await cache.invalidate_post(post.slug)
    return PostDetailOut.model_validate(post)


@router.put("/{slug}", response_model=PostDetailOut)
async def update_post(
    slug: str,
    payload: PostCreate,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    post = await get_post_or_404(slug, db)
    if post.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")

    for field, value in payload.model_dump(exclude={"tag_ids"}).items():
        setattr(post, field, value)
    if payload.tag_ids is not None:
        result = await db.execute(select(Tag).where(Tag.id.in_(payload.tag_ids)))
        post.tags = result.scalars().all()

    await db.commit()
    await db.refresh(post)
    await cache.invalidate_post(slug)
    return PostDetailOut.model_validate(post)


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_post(
    slug: str,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    post = await get_post_or_404(slug, db)
    if post.author_id != current_user.id:
        raise HTTPException(status_code=403, detail="Ruxsat yo'q")
    await db.delete(post)
    await db.commit()
    await cache.invalidate_post(slug)


@router.post("/{slug}/comments", response_model=CommentOut, status_code=201)
async def add_comment(
    slug: str,
    payload: CommentCreate,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    post = await get_post_or_404(slug, db)
    comment = Comment(content=payload.content, post_id=post.id, author_id=current_user.id)
    db.add(comment)
    await db.commit()
    await db.refresh(comment)
    await cache.invalidate_post(slug)  # Cache ni yangilash
    return CommentOut.model_validate(comment)
