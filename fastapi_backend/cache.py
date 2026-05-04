import json
import logging
from typing import Any, Optional

import redis.asyncio as aioredis
from functools import wraps

logger = logging.getLogger(__name__)

CACHE_TTL = {
    "post_list": 300,
    "post_detail": 600,
    "categories": 3600,
    "tags": 3600,
    "popular": 900,
}


class RedisClient:
    def __init__(self, url: str = "redis://localhost:6379/0"):
        self.url = url
        self._client: Optional[aioredis.Redis] = None

    async def connect(self):
        self._client = aioredis.from_url(
            self.url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
            retry_on_timeout=True,
            max_connections=100,
        )
        logger.info("Redis connected")

    async def disconnect(self):
        if self._client:
            await self._client.aclose()
            logger.info("Redis disconnected")

    async def ping(self) -> bool:
        try:
            return await self._client.ping()
        except Exception:
            return False

    @property
    def client(self) -> aioredis.Redis:
        if not self._client:
            raise RuntimeError("Redis not connected. Call connect() first.")
        return self._client


class CacheService:
    def __init__(self, redis: RedisClient):
        self.redis = redis

    async def get(self, key: str) -> Optional[Any]:
        try:
            raw = await self.redis.client.get(key)
            if raw:
                logger.debug(f"Cache HIT: {key}")
                return json.loads(raw)
            logger.debug(f"Cache MISS: {key}")
            return None
        except Exception as e:
            logger.error(f"Cache GET error [{key}]: {e}")
            return None

    async def set(self, key: str, value: Any, ttl: int = 300):
        try:
            await self.redis.client.setex(key, ttl, json.dumps(value, default=str))
            logger.debug(f"Cache SET: {key} (TTL={ttl}s)")
        except Exception as e:
            logger.error(f"Cache SET error [{key}]: {e}")

    async def delete(self, key: str):
        try:
            await self.redis.client.delete(key)
            logger.debug(f"Cache DELETE: {key}")
        except Exception as e:
            logger.error(f"Cache DELETE error [{key}]: {e}")

    async def delete_pattern(self, pattern: str):
        try:
            keys = await self.redis.client.keys(pattern)
            if keys:
                await self.redis.client.delete(*keys)
                logger.debug(f"Cache DELETE PATTERN: {pattern} ({len(keys)} keys)")
        except Exception as e:
            logger.error(f"Cache DELETE PATTERN error [{pattern}]: {e}")

    async def incr(self, key: str, ttl: int = 3600) -> int:
        try:
            pipe = self.redis.client.pipeline()
            pipe.incr(key)
            pipe.expire(key, ttl)
            results = await pipe.execute()
            return results[0]
        except Exception as e:
            logger.error(f"Cache INCR error [{key}]: {e}")
            return 0



    def _post_list_key(self, page: int, category: str, tag: str, search: str) -> str:
        return f"blog:posts:list:{page}:{category}:{tag}:{search}"

    async def get_post_list(self, page=1, category="", tag="", search=""):
        return await self.get(self._post_list_key(page, category, tag, search))

    async def set_post_list(self, data, page=1, category="", tag="", search=""):
        await self.set(
            self._post_list_key(page, category, tag, search),
            data,
            CACHE_TTL["post_list"],
        )

    async def get_post(self, slug: str):
        return await self.get(f"blog:posts:detail:{slug}")

    async def set_post(self, slug: str, data):
        await self.set(f"blog:posts:detail:{slug}", data, CACHE_TTL["post_detail"])

    async def invalidate_post(self, slug: str):
        await self.delete(f"blog:posts:detail:{slug}")
        await self.delete_pattern("blog:posts:list:*")
        await self.delete("blog:posts:popular")

    async def get_categories(self):
        return await self.get("blog:categories:all")

    async def set_categories(self, data):
        await self.set("blog:categories:all", data, CACHE_TTL["categories"])

    async def increment_views(self, slug: str) -> int:
        return await self.incr(f"blog:views:{slug}", ttl=86400)


redis_client = RedisClient()
cache = CacheService(redis_client)
