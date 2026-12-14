from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path
from drf_yasg import openapi
from drf_yasg.views import get_schema_view
from rest_framework import permissions

from library.auth_views import get_me, login_user, logout_user, refresh_token_view, register_user
from library.google_auth import google_callback, google_login
from library.views import get_projects, project_detail, upload_project_cover

schema_view = get_schema_view(
    openapi.Info(
        title="Task Tracker / Library API",
        default_version='v1',
        description="Интерактивная OpenAPI документация для API",
    ),
    public=True,
    permission_classes=(permissions.AllowAny,),
)

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/projects/', get_projects),
    path('api/projects/<int:pk>/', project_detail),
    path('api/projects/<int:pk>/cover/', upload_project_cover),
    path('swagger/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    path('redoc/', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),
    path('swagger.json', schema_view.without_ui(cache_timeout=0), name='schema-json'),
    path('api/auth/register', register_user),
    path('api/auth/login', login_user),
    path('api/auth/refresh', refresh_token_view),
    path('api/auth/me', get_me),
    path('api/auth/logout', logout_user),
    path('api/auth/google/login', google_login),
    path('api/auth/google/callback', google_callback),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)