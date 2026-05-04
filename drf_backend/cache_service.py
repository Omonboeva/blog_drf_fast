import json
import logging
from functools import wraps

from django.core.cache import cache
from django.conf import settings

logger = logging.getLogger(__name__)

CACHE_TTL = {
    "post_list": 60 * 5,
    "post_detail": 60 * 10,
    "category_list": 60 * 60,
    "tag_list": 60 * 60,
    "popular_posts": 60 * 15,
}


KEY = {
    "post_list": "blog:posts:list:{page}:{category}:{tag}:{search}",
    "post_detail": "blog:posts:detail:{slug}",
    "category_list": "blog:categories:list",
    "tag_list": "blog:tags:list",
    "popular_posts": "blog:posts:popular",
    "post_views": "blog:posts:views:{slug}",
}


class CacheService:

    @staticmethod
    def get(key: str):
        try:
            data = cache.get(key)
            if data:
                logger.debug(f"Cache HIT: {key}")
            else:
                logger.debug(f"Cache MISS: {key}")
            return data
        except Exception as e:
            logger.error(f"Cache GET error for {key}: {e}")
            return None

    @staticmethod
    def set(key: str, value, timeout: int = 300):
        try:
            cache.set(key, value, timeout)
            logger.debug(f"Cache SET: {key} (TTL={timeout}s)")
        except Exception as e:
            logger.error(f"Cache SET error for {key}: {e}")

    @staticmethod
    def delete(key: str):
        try:
            cache.delete(key)
            logger.debug(f"Cache DELETE: {key}")
        except Exception as e:
            logger.error(f"Cache DELETE error for {key}: {e}")

    @staticmethod
    def delete_pattern(pattern: str):
        try:
            cache.delete_pattern(pattern)
            logger.debug(f"Cache DELETE PATTERN: {pattern}")
        except Exception as e:
            logger.error(f"Cache DELETE_PATTERN error for {pattern}: {e}")

    @staticmethod
    def incr(key: str, amount: int = 1) -> int:
        try:
            return cache.incr(key, amount)
        except ValueError:
            cache.set(key, amount, CACHE_TTL["post_detail"])
            return amount

    @classmethod
    def get_post_list(cls, page=1, category="", tag="", search=""):
        key = KEY["post_list"].format(
            page=page, category=category, tag=tag, search=search
        )
        return cls.get(key)

    @classmethod
    def set_post_list(cls, data, page=1, category="", tag="", search=""):
        key = KEY["post_list"].format(
            page=page, category=category, tag=tag, search=search
        )
        cls.set(key, data, CACHE_TTL["post_list"])

    @classmethod
    def get_post_detail(cls, slug: str):
        return cls.get(KEY["post_detail"].format(slug=slug))

    @classmethod
    def set_post_detail(cls, slug: str, data):
        cls.set(KEY["post_detail"].format(slug=slug), data, CACHE_TTL["post_detail"])

    @classmethod
    def invalidate_post(cls, slug: str):
        cls.delete(KEY["post_detail"].format(slug=slug))
        cls.delete_pattern("blog:posts:list:*")
        cls.delete(KEY["popular_posts"])

    @classmethod
    def get_categories(cls):
        return cls.get(KEY["category_list"])

    @classmethod
    def set_categories(cls, data):
        cls.set(KEY["category_list"], data, CACHE_TTL["category_list"])

    @classmethod
    def increment_views(cls, slug: str) -> int:
        key = KEY["post_views"].format(slug=slug)
        return cls.incr(key)


cache_service = CacheService()
