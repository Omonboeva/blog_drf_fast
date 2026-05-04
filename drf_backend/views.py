from django.db.models import Count
from rest_framework import viewsets, filters, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend

from drf_backend.models import Post, Category, Tag, Comment
from drf_backend.serializers import (
    PostListSerializer, PostDetailSerializer, PostCreateSerializer,
    CategorySerializer, TagSerializer, CommentSerializer,
)
from drf_backend.cache_service import cache_service


class PostViewSet(viewsets.ModelViewSet):
    queryset = Post.objects.filter(status="published").select_related(
        "author", "category"
    ).prefetch_related("tags", "comments").annotate(comment_count=Count("comments"))
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["category__slug", "tags__slug", "author__username"]
    search_fields = ["title", "content", "excerpt"]
    ordering_fields = ["created_at", "views", "comment_count"]
    ordering = ["-created_at"]
    lookup_field = "slug"

    def get_serializer_class(self):
        if self.action == "list":
            return PostListSerializer
        if self.action in ("create", "update", "partial_update"):
            return PostCreateSerializer
        return PostDetailSerializer

    def get_permissions(self):
        if self.action in ("create", "update", "partial_update", "destroy"):
            return [permissions.IsAuthenticated()]
        return [permissions.AllowAny()]


    def list(self, request, *args, **kwargs):
        page = request.query_params.get("page", 1)
        category = request.query_params.get("category__slug", "")
        tag = request.query_params.get("tags__slug", "")
        search = request.query_params.get("search", "")

        cached = cache_service.get_post_list(page, category, tag, search)
        if cached:
            return Response(cached)

        response = super().list(request, *args, **kwargs)
        cache_service.set_post_list(response.data, page, category, tag, search)
        return response


    def retrieve(self, request, *args, **kwargs):
        slug = kwargs.get("slug")
        cached = cache_service.get_post_detail(slug)
        if cached:
            return Response(cached)

        response = super().retrieve(request, *args, **kwargs)


        views = cache_service.increment_views(slug)
        Post.objects.filter(slug=slug).update(views=views)

        cache_service.set_post_detail(slug, response.data)
        return response


    def perform_create(self, serializer):
        post = serializer.save(author=self.request.user)
        cache_service.invalidate_post(post.slug)

    def perform_update(self, serializer):
        post = serializer.save()
        cache_service.invalidate_post(post.slug)

    def perform_destroy(self, instance):
        cache_service.invalidate_post(instance.slug)
        instance.delete()


    @action(detail=False, methods=["get"], url_path="popular")
    def popular(self, request):
        cached = cache_service.get(cache_service.KEY["popular_posts"] if hasattr(cache_service, "KEY") else "blog:posts:popular")
        if cached:
            return Response(cached)

        posts = Post.objects.filter(status="published").order_by("-views")[:10]
        data = PostListSerializer(posts, many=True).data
        cache_service.set("blog:posts:popular", data, 60 * 15)
        return Response(data)

    @action(detail=True, methods=["post"], permission_classes=[permissions.IsAuthenticated])
    def comment(self, request, slug=None):
        post = self.get_object()
        serializer = CommentSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save(author=request.user, post=post)
            cache_service.invalidate_post(slug)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.annotate(post_count=Count("posts"))
    serializer_class = CategorySerializer
    lookup_field = "slug"

    def list(self, request, *args, **kwargs):
        cached = cache_service.get_categories()
        if cached:
            return Response(cached)
        response = super().list(request, *args, **kwargs)
        cache_service.set_categories(response.data)
        return response


class TagViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Tag.objects.all()
    serializer_class = TagSerializer
    lookup_field = "slug"
