"""Root URL routing for Baladiya-Trust backend."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from apps.graphql.schema import schema
from apps.graphql.views import JwtGraphQLView
from config.health import liveness_view, readiness_view

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", liveness_view, name="health-liveness"),
    path("api/ready/", readiness_view, name="health-readiness"),
    path("api/auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.api.urls")),
    path("graphql/", JwtGraphQLView.as_view(schema=schema), name="graphql"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
